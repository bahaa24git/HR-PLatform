"""Workflow automation engine.

Deterministic rules detect predictable conditions (overdue work, missing evaluations,
stale leads, overdue invoices). The engine never changes contractual deadlines,
assignments, evaluation scores or financial records by itself: it produces
recommendations and notifications for an authorized person, who may turn a
suggested action into a confirmed proposal that runs through the normal services.

Reliability features: idempotent run keys, duplicate-safe recommendations,
bounded retries, savepoint isolation per run, loop prevention for event triggers
and an execution log without sensitive payloads.
"""
import contextvars
import hashlib
import json
import threading
import time
from datetime import date, datetime, timedelta
from .db import rows, one, insert
from .service import require, Problem, settings, scheduled_day, company_today, company_now, notify

DONE = ('Done', 'Completed', 'Approved')
MAX_ATTEMPTS = 3
_RUNNING = contextvars.ContextVar('northstar_automation_running', default=False)
SCHEDULER = {'started': None, 'last_tick': None, 'last_error': '', 'ticks': 0, 'enabled': False}

DEFINITIONS = [
    dict(key='project_deadline_risk', name='Project deadline risk', trigger='schedule+event', interval_minutes=60,
         description='Detects overdue, blocked or under-capacity project work, explains the contributing tasks and recommends corrective actions to the project manager. Deadlines and assignments are never changed automatically.',
         permitted_actions=['notify', 'recommend', 'propose:reassign_task', 'propose:update_task_priority']),
    dict(key='evaluation_readiness', name='Evaluation period readiness', trigger='schedule', interval_minutes=1440,
         description='Identifies employees needing evaluation, missing factors or results, pending approvals and approaching appeal deadlines. Sends reminders only; never scores, publishes or decides appeals.',
         permitted_actions=['notify', 'recommend']),
    dict(key='crm_follow_up', name='CRM follow-up', trigger='schedule', interval_minutes=1440,
         description='Finds open leads without recent activity or with a missed follow-up date, suggests a follow-up date and a draft message, and offers to create a planned activity. Nothing is sent externally.',
         permitted_actions=['notify', 'recommend', 'propose:create_follow_up']),
    dict(key='overdue_invoices', name='Overdue customer invoices', trigger='schedule', interval_minutes=1440,
         description='Alerts finance to issued invoices past their due date with an outstanding balance. Payments are never recorded automatically.',
         permitted_actions=['notify', 'recommend']),
]


def ensure_defaults(db):
    for d in DEFINITIONS:
        db.execute('INSERT OR IGNORE INTO automations(key,name,description,trigger,interval_minutes,permitted_actions) VALUES(?,?,?,?,?,?)',
                   (d['key'], d['name'], d['description'], d['trigger'], d['interval_minutes'], json.dumps(d['permitted_actions'])))
        db.execute('UPDATE automations SET name=?,description=?,trigger=?,permitted_actions=? WHERE key=?', (d['name'], d['description'], d['trigger'], json.dumps(d['permitted_actions']), d['key']))


# ---------------------------------------------------------------- analysis

def _working_days(db, start, end):
    days, current = 0, start
    while current <= end:
        days += bool(scheduled_day(db, current))
        current += timedelta(days=1)
    return days


def _remaining(task):
    return max(0.0, float(task['estimated_hours'] or 0) - float(task['actual_hours'] or 0))


def project_risk(db, project, today=None):
    """Explainable deadline-risk assessment for one project (facts + calculations, no prediction model)."""
    today = today or company_today(db)
    from .planner import daily_hours
    hours_per_day = daily_hours(db)
    tasks = rows(db, 'SELECT * FROM tasks WHERE project_id=?', (project['id'],))
    open_tasks = [t for t in tasks if t['status'] not in DONE]
    try:
        deadline = date.fromisoformat(str(project['deadline'])[:10])
    except ValueError:
        deadline = today
    signals, contributing, suggestions = [], {}, []
    score = 0
    overdue = [t for t in open_tasks if str(t['due'])[:10] < today.isoformat()]
    if overdue:
        score += min(40, 10 * len(overdue))
        signals.append(f'{len(overdue)} open task(s) are past their due date.')
        for t in overdue:
            contributing[t['id']] = 'Overdue since ' + str(t['due'])[:10]
    blocked = [t for t in open_tasks if t['status'] == 'Blocked']
    if blocked:
        score += 10 * len(blocked)
        signals.append(f'{len(blocked)} task(s) are blocked.')
        for t in blocked:
            contributing[t['id']] = 'Blocked' + (f': {t["delay_context"][:200]}' if t['delay_context'] else ' (no blocker documented)')
            if not t['delay_context']:
                suggestions.append({'kind': 'request_information', 'label': f'Ask the assignee of task #{t["id"]} to document the blocker', 'task_id': t['id']})
    for t in open_tasks:
        waiting = one(db, "SELECT COUNT(*) AS n FROM task_dependencies d JOIN tasks x ON x.id=d.depends_on_id WHERE d.task_id=? AND x.status NOT IN ('Done','Completed','Approved')", (t['id'],))['n']
        if waiting and str(t['due'])[:10] <= (today + timedelta(days=3)).isoformat():
            score += 5
            contributing.setdefault(t['id'], f'Waiting on {waiting} incomplete dependency task(s) and due within 3 days')
    late_milestones = rows(db, "SELECT id,title,due FROM milestones WHERE project_id=? AND status!='Completed' AND due<?", (project['id'], today.isoformat()))
    if late_milestones:
        score += 8 * len(late_milestones)
        signals.append(f'{len(late_milestones)} milestone(s) are past due.')
    high_risks = rows(db, "SELECT id,title FROM project_risks WHERE project_id=? AND severity IN ('High','Critical') AND status NOT IN ('Closed','Resolved','Mitigated')", (project['id'],))
    if high_risks:
        score += 8 * len(high_risks)
        signals.append(f'{len(high_risks)} open high-severity risk(s) are recorded.')
    remaining = sum(_remaining(t) for t in open_tasks)
    days_left = _working_days(db, today, deadline) if deadline >= today else 0
    if project['status'] not in ('Completed', 'Cancelled') and deadline < today and open_tasks:
        score += 30
        signals.append(f'The project deadline ({deadline.isoformat()}) has passed with open work.')
    # Assignee capacity until the deadline, considering all of their open work and approved leave.
    from .planner import _leave_days, _demand
    overloaded = []
    for eid in sorted({t['employee_id'] for t in open_tasks}):
        all_open = [t for t in rows(db, 'SELECT * FROM tasks WHERE employee_id=?', (eid,)) if t['status'] not in DONE]
        horizon_end = max(deadline, today)
        days = []
        current = today
        while current <= horizon_end:
            if scheduled_day(db, current):
                days.append(current)
            current += timedelta(days=1)
        approved, _ = _leave_days(db, eid, days)
        capacity = max(0, len(days) - approved) * hours_per_day
        demand = sum(_demand(t, today, horizon_end) for t in all_open)
        if demand > capacity:
            overloaded.append((eid, demand, capacity))
    if overloaded:
        score += 10 * len(overloaded)
        signals.append(f'{len(overloaded)} assignee(s) have more open estimated work than available hours before the deadline.')
    if days_left and remaining > days_left * hours_per_day * max(1, len({t["employee_id"] for t in open_tasks})):
        score += 15
        signals.append(f'Remaining estimated work ({remaining:.0f}h) exceeds the assignees\' combined working time until the deadline.')
    level = 'High' if score >= 40 else 'Medium' if score >= 15 else 'Low' if score > 0 else 'None'
    members = {r['employee_id'] for r in rows(db, 'SELECT employee_id FROM project_members WHERE project_id=?', (project['id'],))}
    overloaded_ids = {o[0] for o in overloaded}
    if overloaded_ids or overdue:
        from .planner import skill_levels, norm, as_list
        loads = {}
        for eid in members - overloaded_ids:
            employee = one(db, "SELECT id,name,team_id,status FROM employees WHERE id=?", (eid,))
            if not employee or employee['status'] == 'Archived' or not employee['team_id'] or one(db, "SELECT 1 FROM users WHERE employee_id=? AND role IN ('owner','admin')", (eid,)):
                continue
            loads[eid] = (sum(_remaining(t) for t in rows(db, 'SELECT * FROM tasks WHERE employee_id=?', (eid,)) if t['status'] not in DONE), employee['name'])
        for t in sorted([t for t in open_tasks if t['employee_id'] in overloaded_ids or t in overdue], key=lambda x: str(x['due']))[:5]:
            if one(db, 'SELECT id FROM deliverables WHERE task_id=?', (t['id'],)):
                continue
            needed = {norm(s) for s in as_list(t['required_skills'])}
            options = [(load, eid, name) for eid, (load, name) in loads.items() if not needed or needed <= set(skill_levels(db, eid))]
            if options:
                load, eid, name = sorted(options)[0]
                suggestions.append({'kind': 'reassign_task', 'label': f'Reassign task #{t["id"]} "{t["title"]}" to {name} (lowest open workload among qualified project members, {load:.0f}h)', 'tool': 'reassign_task', 'arguments': {'task_id': t['id'], 'employee_id': eid, 'reason': 'Deadline-risk recommendation: rebalance overloaded or overdue work.'}})
            if t['priority'] in ('Low', 'Medium') and t in overdue:
                suggestions.append({'kind': 'update_task_priority', 'label': f'Raise priority of overdue task #{t["id"]} "{t["title"]}" to High', 'tool': 'update_task_priority', 'arguments': {'task_id': t['id'], 'priority': 'High'}})
    if level in ('High', 'Medium'):
        suggestions.append({'kind': 'review_meeting', 'label': 'Schedule a delivery review with the project team and notify stakeholders of any agreed changes'})
    return {'project_id': project['id'], 'project': project['name'], 'deadline': str(project['deadline']), 'manager_id': project['manager_id'],
            'risk_level': level, 'risk_score': score, 'signals': signals, 'remaining_hours': round(remaining, 1), 'working_days_left': days_left,
            'contributing_tasks': [{'task_id': k, 'reason': v, 'title': next((t['title'] for t in tasks if t['id'] == k), '')} for k, v in contributing.items()][:15],
            'suggestions': suggestions[:8],
            'method': 'Rule-based signals: overdue/blocked tasks, dependency waits, overdue milestones, open high risks, assignee capacity (approved leave deducted) and remaining estimate vs working days. Not a statistical prediction.'}


def stale_leads(db, leads, today=None, days=14):
    today = today or company_today(db)
    cutoff = (today - timedelta(days=days)).isoformat()
    result = []
    for lead in leads:
        if lead.get('converted_deal_id') or lead.get('status') in ('Won', 'Lost'):
            continue
        last = one(db, 'SELECT MAX(COALESCE(due,created_at)) AS last FROM activities WHERE lead_id=? AND status!=\'Cancelled\'', (lead['id'],))['last']
        followup = str(lead.get('next_followup') or '')[:10]
        missed = bool(followup) and followup < today.isoformat()
        inactive = (last is None and str(lead.get('created_at') or '')[:10] <= cutoff) or (last is not None and str(last)[:10] <= cutoff)
        if not (missed or inactive):
            continue
        suggested = today + timedelta(days=1)
        while not scheduled_day(db, suggested):
            suggested += timedelta(days=1)
        services = ', '.join(json.loads(lead['interested_services'] or '[]')) if str(lead.get('interested_services') or '').startswith('[') else str(lead.get('interested_services') or '')
        contact = lead.get('contact_name') or 'there'
        draft = (f'Hello {contact},\n\nI wanted to follow up on our conversation about {services or "your marketing goals"} for {lead["company_name"]}. '
                 'Would a short call this week be useful to agree next steps?\n\nBest regards')
        result.append({'lead_id': lead['id'], 'name': lead['name'], 'company': lead['company_name'], 'owner_id': lead['owner_id'], 'status': lead['status'],
                       'last_activity': str(last)[:10] if last else None, 'missed_followup': followup if missed else None,
                       'reason': ('Planned follow-up date ' + followup + ' has passed.') if missed else (f'No recorded activity since {str(last)[:10]}.' if last else f'No recorded activity since the lead was created on {str(lead.get("created_at"))[:10]}.'),
                       'suggested_followup': suggested.isoformat() + 'T10:00', 'draft_message': draft})
    return result


def evaluation_findings(db, today=None):
    """Reminders around evaluation periods. Never computes or changes scores."""
    today = today or company_today(db)
    findings = []
    excluded = {r['employee_id'] for r in rows(db, "SELECT employee_id FROM users WHERE role IN ('owner','admin')")}
    periods = rows(db, 'SELECT * FROM performance_periods WHERE end>=? AND end<=? ORDER BY end', ((today - timedelta(days=30)).isoformat(), (today + timedelta(days=14)).isoformat()))
    for period in periods:
        for e in rows(db, "SELECT e.id,e.name,e.team_id,e.leader_id,t.leader_id AS team_leader FROM employees e LEFT JOIN teams t ON t.id=e.team_id WHERE e.status IN ('Active','Onboarding','Notice')"):
            if e['id'] in excluded:
                continue
            leader = e['team_leader'] or e['leader_id']
            if not leader or leader == e['id']:
                findings.append({'kind': 'no_evaluator', 'period_id': period['id'], 'employee_id': e['id'], 'recipient_role': 'hr', 'message': f'{e["name"]} has no assigned team leader to evaluate {period["name"]}.'})
                continue
            ev = one(db, "SELECT id,status FROM evaluations WHERE employee_id=? AND period_id=? AND status!='Superseded' ORDER BY version DESC LIMIT 1", (e['id'], period['id']))
            kpis = rows(db, 'SELECT id,actual,status FROM kpis WHERE employee_id=? AND period_id=?', (e['id'], period['id']))
            if not ev or ev['status'] in ('Draft', 'Returned'):
                if not kpis:
                    findings.append({'kind': 'missing_factors', 'period_id': period['id'], 'employee_id': e['id'], 'recipient': leader, 'message': f'{e["name"]}: no weighted evaluation factors are recorded for {period["name"]}.'})
                elif any(k['status'] == 'Proposed' and not k['actual'] for k in kpis):
                    findings.append({'kind': 'missing_evidence', 'period_id': period['id'], 'employee_id': e['id'], 'recipient': leader, 'message': f'{e["name"]}: {sum(k["status"] == "Proposed" and not k["actual"] for k in kpis)} factor(s) for {period["name"]} have no recorded result.'})
                findings.append({'kind': 'evaluation_due', 'period_id': period['id'], 'employee_id': e['id'], 'recipient': leader, 'message': f'Evaluation for {e["name"]} ({period["name"]}, ends {period["end"]}) has not been submitted.'})
    for ev in rows(db, "SELECT e.id,e.employee_id,e.updated_at,emp.name FROM evaluations e JOIN employees emp ON emp.id=e.employee_id WHERE e.status='Submitted' AND e.updated_at<=?", ((company_now(db) - timedelta(days=3)).isoformat(timespec='seconds'),)):
        findings.append({'kind': 'approval_pending', 'evaluation_id': ev['id'], 'employee_id': ev['employee_id'], 'recipient_role': 'reviewers', 'message': f'Evaluation #{ev["id"]} for {ev["name"]} has awaited approval for more than 3 days.'})
    for ev in rows(db, "SELECT id,employee_id,appeal_deadline FROM evaluations WHERE status='Published' AND appeal_deadline BETWEEN ? AND ?", (today.isoformat(), (today + timedelta(days=3)).isoformat())):
        if not one(db, 'SELECT id FROM evaluation_appeals WHERE evaluation_id=?', (ev['id'],)):
            findings.append({'kind': 'appeal_window_closing', 'evaluation_id': ev['id'], 'employee_id': ev['employee_id'], 'recipient': ev['employee_id'], 'message': f'The appeal window for your published evaluation #{ev["id"]} closes on {ev["appeal_deadline"]}.'})
    for appeal in rows(db, "SELECT id,reviewer_id,created_at FROM evaluation_appeals WHERE status='Submitted' AND created_at<=?", ((datetime.utcnow() - timedelta(days=7)).isoformat(sep=' ', timespec='seconds'),)):
        findings.append({'kind': 'appeal_pending', 'appeal_id': appeal['id'], 'recipient': appeal['reviewer_id'], 'message': f'Evaluation appeal #{appeal["id"]} has awaited an independent decision for more than 7 days.'})
    return findings


# ---------------------------------------------------------------- recommendations

def recommend(db, automation_id, kind, entity, record_id, recipient, title, explanation, evidence, actions, dedupe_key, method='rule'):
    cur = db.execute('INSERT OR IGNORE INTO recommendations(automation_id,kind,entity,record_id,recipient_id,title,explanation,evidence,suggested_actions,method,dedupe_key) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                     (automation_id, kind, entity, record_id, recipient, title[:300], explanation[:5000], json.dumps(evidence, ensure_ascii=False, default=str), json.dumps(actions, ensure_ascii=False, default=str), method, dedupe_key))
    if cur.rowcount:
        notify_once(db, recipient, 'rec:' + dedupe_key, title[:200], explanation[:300])
        return 1
    return 0


def notify_once(db, eid, reference, title, detail):
    if db.execute('INSERT OR IGNORE INTO notification_keys(employee_id,reference) VALUES(?,?)', (eid, reference[:300])).rowcount:
        notify(db, eid, title, detail)
        return True
    return False


def _signature(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _week(today):
    year, week, _ = today.isocalendar()
    return f'{year}W{week:02}'


# ---------------------------------------------------------------- handlers

def handle_project_risk(db, auto, event=None):
    today = company_today(db)
    query = "SELECT * FROM projects WHERE status IN ('Planning','Active')"
    args = ()
    if event and event.get('project_id'):
        query += ' AND id=?'
        args = (int(event['project_id']),)
    created = assessed = 0
    for project in rows(db, query, args):
        assessed += 1
        risk = project_risk(db, project, today)
        if risk['risk_level'] not in ('High', 'Medium') or not project['manager_id']:
            continue
        key = f'project_risk:{project["id"]}:{_week(today)}:{_signature(risk["risk_level"], sorted(t["task_id"] for t in risk["contributing_tasks"]))}'
        actions = [s for s in risk['suggestions']]
        explanation = ' '.join(risk['signals']) + ' Recommended corrective actions are listed for your review; nothing has been changed.'
        created += recommend(db, auto['id'], 'project_deadline_risk', 'projects', project['id'], project['manager_id'],
                             f'{risk["risk_level"]} delivery risk: {project["name"]}', explanation,
                             [{'entity': 'tasks', 'id': t['task_id'], 'label': t['title'], 'detail': t['reason']} for t in risk['contributing_tasks']] + [{'entity': 'projects', 'id': project['id'], 'label': project['name'], 'detail': f'Deadline {risk["deadline"]}; {risk["remaining_hours"]}h remaining; {risk["working_days_left"]} working days left'}],
                             actions, key)
    return f'{assessed} project(s) assessed; {created} new recommendation(s).'


def _reviewer_ids(db, employee_id):
    from .evaluations import can_review
    ev = {'employee_id': employee_id, 'evaluator_id': -1}
    return [u['employee_id'] for u in rows(db, "SELECT u.id,u.employee_id,u.role,e.department_id FROM users u JOIN employees e ON e.id=u.employee_id WHERE u.role IN ('hr','manager','sales_manager') AND e.status!='Archived'") if can_review(db, u, ev)]


def handle_evaluation_readiness(db, auto, event=None):
    today = company_today(db)
    sent = 0
    hr_people = [r['employee_id'] for r in rows(db, "SELECT u.employee_id FROM users u JOIN employees e ON e.id=u.employee_id WHERE u.role='hr' AND e.status!='Archived'")]
    grouped = {}
    for finding in evaluation_findings(db, today):
        recipients = [finding['recipient']] if finding.get('recipient') else hr_people if finding.get('recipient_role') == 'hr' else _reviewer_ids(db, finding['employee_id']) if finding.get('recipient_role') == 'reviewers' else []
        for recipient in recipients:
            grouped.setdefault((recipient, finding['kind']), []).append(finding)
    titles = {'evaluation_due': 'Evaluations awaiting submission', 'missing_factors': 'Evaluation factors missing', 'missing_evidence': 'Evaluation results missing',
              'approval_pending': 'Evaluations awaiting approval', 'appeal_window_closing': 'Appeal window closing', 'appeal_pending': 'Appeal awaiting decision', 'no_evaluator': 'Employees without an evaluator'}
    for (recipient, kind), items in grouped.items():
        key = f'evaluation:{kind}:{recipient}:{today.isoformat()}:{_signature([i.get("employee_id") or i.get("appeal_id") for i in items])}'
        sent += recommend(db, auto['id'], kind, 'evaluations', None, recipient, titles.get(kind, 'Evaluation reminder') + f' ({len(items)})',
                          ' '.join(i['message'] for i in items[:10]) + (' …' if len(items) > 10 else ''),
                          [{'entity': 'employees', 'id': i.get('employee_id'), 'label': i['message']} for i in items[:25]], [], key)
    return f'{sum(len(v) for v in grouped.values())} evaluation finding(s); {sent} new reminder(s).'


def handle_crm_follow_up(db, auto, event=None):
    today = company_today(db)
    leads = rows(db, 'SELECT * FROM leads')
    created = 0
    for item in stale_leads(db, leads, today):
        if not one(db, "SELECT id FROM employees WHERE id=? AND status!='Archived'", (item['owner_id'],)):
            continue
        key = f'crm_follow_up:{item["lead_id"]}:{_week(today)}'
        action = {'kind': 'create_follow_up', 'label': f'Create a planned follow-up for {item["suggested_followup"].replace("T", " ")}', 'tool': 'create_follow_up',
                  'arguments': {'lead_id': item['lead_id'], 'title': f'Follow up: {item["company"]}', 'due': item['suggested_followup'], 'notes': item['draft_message']}}
        created += recommend(db, auto['id'], 'crm_follow_up', 'leads', item['lead_id'], item['owner_id'], f'Follow up with {item["company"]}',
                             item['reason'] + ' A draft message and follow-up date are suggested. Nothing is sent automatically.',
                             [{'entity': 'leads', 'id': item['lead_id'], 'label': item['name'], 'detail': item['reason']}], [action], key)
    return f'{created} new follow-up recommendation(s).'


def handle_overdue_invoices(db, auto, event=None):
    today = company_today(db)
    recipients = [r['employee_id'] for r in rows(db, "SELECT u.employee_id FROM users u JOIN employees e ON e.id=u.employee_id WHERE u.role='accountant' AND e.status!='Archived'")] or [r['employee_id'] for r in rows(db, "SELECT employee_id FROM users WHERE role='owner'")]
    overdue = []
    for invoice in rows(db, "SELECT i.*,c.currency,c.name AS contract FROM invoices i JOIN client_contracts c ON c.id=i.contract_id WHERE i.status='Issued' AND i.due<?", (today.isoformat(),)):
        received = one(db, 'SELECT COALESCE(SUM(amount_cents),0) AS n FROM payments WHERE invoice_id=?', (invoice['id'],))['n']
        if invoice['amount_cents'] - received > 0:
            overdue.append({**invoice, 'outstanding_cents': invoice['amount_cents'] - received})
    created = 0
    if overdue:
        key = f'overdue_invoices:{_week(today)}:{_signature(sorted(i["id"] for i in overdue))}'
        for recipient in recipients:
            created += recommend(db, auto['id'], 'overdue_invoices', 'invoices', None, recipient, f'{len(overdue)} overdue customer invoice(s)',
                                 'Issued invoices are past due with an outstanding balance. Review collections; no payment has been recorded automatically.',
                                 [{'entity': 'invoices', 'id': i['id'], 'label': i['number'], 'detail': f'Due {i["due"]}; outstanding {i["outstanding_cents"] / 100:.2f} {i["currency"]}'} for i in overdue[:25]], [], key + f':{recipient}')
    return f'{len(overdue)} overdue invoice(s); {created} new alert(s).'


HANDLERS = {'project_deadline_risk': handle_project_risk, 'evaluation_readiness': handle_evaluation_readiness,
            'crm_follow_up': handle_crm_follow_up, 'overdue_invoices': handle_overdue_invoices}


# ---------------------------------------------------------------- engine

def _bucket(auto, now):
    minutes = max(5, int(auto['interval_minutes']))
    slot = int(now.timestamp() // (minutes * 60))
    return f'slot:{minutes}:{slot}'


def run(db, key, trigger_ref=None, event=None):
    auto = one(db, 'SELECT * FROM automations WHERE key=?', (key,))
    require(auto is not None, 'Automation not found.', 404)
    if not auto['enabled']:
        return {'status': 'Skipped', 'summary': 'Automation is disabled.'}
    now = company_now(db)
    ref = trigger_ref or _bucket(auto, now)
    idem = f'{key}:{ref}'
    existing = one(db, 'SELECT * FROM automation_runs WHERE idempotency_key=?', (idem,))
    if existing and existing['status'] in ('Succeeded', 'Skipped', 'Running'):
        return {'status': existing['status'], 'summary': 'Already processed (duplicate trigger ignored).', 'run_id': existing['id'], 'duplicate': True}
    if existing and existing['attempts'] >= MAX_ATTEMPTS:
        return {'status': 'Failed', 'summary': 'Retry limit reached.', 'run_id': existing['id']}
    if existing:
        db.execute("UPDATE automation_runs SET status='Running',attempts=attempts+1,error='',started_at=? WHERE id=?", (now.isoformat(timespec='seconds'), existing['id']))
        run_id = existing['id']
    else:
        run_id = insert(db, 'automation_runs', dict(automation_id=auto['id'], idempotency_key=idem, trigger_ref=ref[:200], status='Running'))
    token = _RUNNING.set(True)
    db.execute('SAVEPOINT automation_run')
    try:
        summary = HANDLERS[key](db, auto, event)
        db.execute('RELEASE automation_run')
        status, error = 'Succeeded', ''
    except Exception as ex:  # isolate failures: no partial business writes survive
        db.execute('ROLLBACK TO automation_run')
        db.execute('RELEASE automation_run')
        status, summary = 'Failed', ''
        error = (str(ex) if isinstance(ex, Problem) else type(ex).__name__)[:300]
    finally:
        _RUNNING.reset(token)
    finished = company_now(db)
    db.execute('UPDATE automation_runs SET status=?,summary=?,error=?,finished_at=? WHERE id=?', (status, summary[:1000], error, finished.isoformat(timespec='seconds'), run_id))
    if not (event or (trigger_ref or '').startswith('event:')):
        db.execute('UPDATE automations SET last_run_at=?,next_run_at=? WHERE id=?', (finished.isoformat(timespec='seconds'), (finished + timedelta(minutes=auto['interval_minutes'])).isoformat(timespec='seconds'), auto['id']))
    return {'status': status, 'summary': summary, 'error': error, 'run_id': run_id}


def run_due(db):
    now = company_now(db).isoformat(timespec='seconds')
    results = {}
    for auto in rows(db, "SELECT * FROM automations WHERE enabled=1 AND trigger IN ('schedule','schedule+event') AND (next_run_at IS NULL OR next_run_at<=?)", (now,)):
        results[auto['key']] = run(db, auto['key'])
    return results


def on_event(db, name, payload):
    """Event trigger hook. Ignored while an automation is running (prevents loops)."""
    if _RUNNING.get():
        return None
    if name == 'task.changed' and payload.get('project_id'):
        auto = one(db, "SELECT enabled,trigger FROM automations WHERE key='project_deadline_risk'")
        if not auto or not auto['enabled'] or 'event' not in auto['trigger']:
            return None
        ref = 'event:task:' + _signature(payload.get('id'), payload.get('status'), payload.get('due'), payload.get('employee_id'))
        return run(db, 'project_deadline_risk', ref, {'project_id': payload['project_id']})
    return None


def retry(db, u, run_id):
    _manage_guard(u)
    r = one(db, 'SELECT r.*,a.key FROM automation_runs r JOIN automations a ON a.id=r.automation_id WHERE r.id=?', (int(run_id),))
    require(r is not None, 'Run not found.', 404)
    require(r['status'] == 'Failed', 'Only failed runs can be retried.', 409)
    require(r['attempts'] < MAX_ATTEMPTS, 'The retry limit for this run has been reached.', 409)
    result = run(db, r['key'], r['trigger_ref'])
    from .business import audit
    audit(db, u, 'system', r['id'], 'Automation run retried', after={'automation': r['key'], 'status': result['status']})
    return result


def _view_guard(u):
    require(u['role'] in ('admin', 'owner', 'hr'), 'Automation administration is restricted to administrators.')


def _manage_guard(u):
    require(u['role'] in ('admin', 'owner'), 'Only system administrators or the owner may change automations.')


def list_automations(db, u):
    _view_guard(u)
    data = []
    for auto in rows(db, 'SELECT * FROM automations ORDER BY id'):
        auto['permitted_actions'] = json.loads(auto['permitted_actions'] or '[]')
        auto['runs'] = rows(db, 'SELECT id,trigger_ref,status,attempts,summary,error,started_at,finished_at FROM automation_runs WHERE automation_id=? ORDER BY id DESC LIMIT 15', (auto['id'],))
        auto['failed_runs'] = one(db, "SELECT COUNT(*) AS n FROM automation_runs WHERE automation_id=? AND status='Failed'", (auto['id'],))['n']
        data.append(auto)
    return {'automations': data, 'scheduler': dict(SCHEDULER), 'can_manage': u['role'] in ('admin', 'owner')}


def update_automation(db, u, ident, p):
    _manage_guard(u)
    auto = one(db, 'SELECT * FROM automations WHERE id=?', (int(ident),))
    require(auto is not None, 'Automation not found.', 404)
    values = {}
    if 'enabled' in p:
        require(type(p['enabled']) is bool, 'Enabled must be true or false.', 400)
        values['enabled'] = int(p['enabled'])
    if 'interval_minutes' in p:
        require(type(p['interval_minutes']) is int and 5 <= p['interval_minutes'] <= 10080, 'Use an interval between 5 minutes and 7 days.', 400)
        values['interval_minutes'] = p['interval_minutes']
    if 'ai_assisted' in p:
        require(type(p['ai_assisted']) is bool, 'AI assistance must be true or false.', 400)
        values['ai_assisted'] = int(p['ai_assisted'])
    require(bool(values), 'No changes supplied.', 400)
    db.execute('UPDATE automations SET ' + ','.join(k + '=?' for k in values) + ' WHERE id=?', list(values.values()) + [auto['id']])
    from .business import audit
    audit(db, u, 'system', auto['id'], 'Automation updated', {k: auto[k] for k in values}, values, str(p.get('reason', ''))[:500])
    return {'message': 'Automation updated.'}


def list_recommendations(db, u, filters=None):
    require(u['role'] != 'admin', 'System administrators do not receive business recommendations.')
    filters = filters or {}
    status = filters.get('status') or 'Open'
    data = rows(db, 'SELECT r.*,a.name AS automation FROM recommendations r LEFT JOIN automations a ON a.id=r.automation_id WHERE r.recipient_id=? AND (?=\'all\' OR r.status=?) ORDER BY r.id DESC LIMIT 200', (u['employee_id'], status, status))
    for r in data:
        r['evidence'] = json.loads(r['evidence'] or '[]')
        r['suggested_actions'] = json.loads(r['suggested_actions'] or '[]')
        r['source'] = (r['automation'] or 'Automation') + ' · ' + ('rule-based' if r['method'] == 'rule' else 'AI-assisted')
    return data


def recommendation_action(db, u, ident, p):
    rec = one(db, 'SELECT * FROM recommendations WHERE id=?', (int(ident),))
    require(rec is not None and rec['recipient_id'] == u['employee_id'], 'Recommendation not found.', 404)
    action = p.get('action')
    now = company_now(db).isoformat(timespec='seconds')
    if action in ('acknowledge', 'dismiss'):
        status = 'Acknowledged' if action == 'acknowledge' else 'Dismissed'
        db.execute('UPDATE recommendations SET status=?,decided_by=?,updated_at=? WHERE id=?', (status, u['id'], now, rec['id']))
        return {'message': 'Recommendation ' + status.lower() + '.'}
    if action == 'propose':
        actions = json.loads(rec['suggested_actions'] or '[]')
        index = p.get('index')
        require(type(index) is int and 0 <= index < len(actions) and actions[index].get('tool'), 'Choose a suggested action that can be prepared.', 400)
        suggestion = actions[index]
        from .ai_tools import propose
        proposal = propose(db, u, suggestion['tool'], suggestion['arguments'], source='automation', recommendation_id=rec['id'])
        return proposal
    raise Problem('Unknown recommendation action.', 400)


def route(db, u, method, parts, p, query):
    if parts[0] == 'automations':
        if len(parts) == 1 and method == 'GET':
            return list_automations(db, u)
        if len(parts) == 4 and parts[1] == 'runs' and parts[3] == 'retry' and method == 'POST':
            return retry(db, u, int(parts[2]))
        if len(parts) == 2 and method == 'PATCH':
            return update_automation(db, u, int(parts[1]), p)
        if len(parts) == 3 and parts[2] == 'run' and method == 'POST':
            _manage_guard(u)
            auto = one(db, 'SELECT key FROM automations WHERE id=?', (int(parts[1]),))
            require(auto is not None, 'Automation not found.', 404)
            result = run(db, auto['key'], 'manual:' + company_now(db).strftime('%Y%m%d%H%M'))
            from .business import audit
            audit(db, u, 'system', int(parts[1]), 'Automation run manually', after={'status': result['status']})
            return result
    if parts[0] == 'recommendations':
        if len(parts) == 1 and method == 'GET':
            return list_recommendations(db, u, query)
        if len(parts) == 2 and method == 'POST':
            return recommendation_action(db, u, int(parts[1]), p)
    raise Problem('Endpoint not found.', 404)


def start_scheduler(connect, interval_seconds=60):
    """Background scheduler. Each tick uses its own immediate transaction."""
    if SCHEDULER['enabled']:
        return
    SCHEDULER.update(enabled=True, started=datetime.now().isoformat(timespec='seconds'))

    def loop():
        while True:
            db = None
            try:
                db = connect()
                db.execute('BEGIN IMMEDIATE')
                run_due(db)
                db.commit()
                SCHEDULER.update(last_tick=datetime.now().isoformat(timespec='seconds'), ticks=SCHEDULER['ticks'] + 1, last_error='')
            except Exception as ex:  # keep the scheduler alive; record only the error class
                if db is not None:
                    try:
                        db.rollback()
                    except Exception:
                        pass
                SCHEDULER['last_error'] = type(ex).__name__
            finally:
                if db is not None:
                    db.close()
            time.sleep(interval_seconds)

    threading.Thread(target=loop, name='northstar-automation', daemon=True).start()
