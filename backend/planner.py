"""Skill development and workload planning.

Everything here is *advisory*. The planner reads authorized HR, ERP and CRM records,
explains its evidence, and only changes data through existing scoped services after
an authorized human explicitly applies a recommendation.

Principles:
- A skill that has never been assessed is "unknown", not a weakness.
- Not having worked on a kind of task is not evidence of a gap.
- Approved leave reduces available capacity; it is never a performance signal.
- Speculative CRM pipeline is reported in money and probability, never as staffed hours.
"""
import json
from datetime import date, timedelta
from .db import rows, one, insert
from .service import require, Problem, scope_ids, settings, scheduled_day, company_today, company_now, notify, check_employee

DONE = ('Done', 'Completed', 'Approved')
DEFAULT_TARGET = 70.0


def norm(value):
    return ' '.join(str(value or '').split()).casefold()


def as_list(value):
    if isinstance(value, list):
        return [str(v) for v in value if str(v).strip()]
    try:
        data = json.loads(value or '[]')
        return [str(v) for v in data if str(v).strip()] if isinstance(data, list) else []
    except (TypeError, ValueError):
        return [s.strip() for s in str(value or '').split(',') if s.strip()]


def daily_hours(db):
    s = settings(db)
    return max(1, int(s['end_hour']) - int(s['start_hour']))


def excluded_people(db):
    return {r['employee_id'] for r in rows(db, "SELECT employee_id FROM users WHERE role IN ('owner','admin')")}


def planning_scope(db, u):
    """People whose workload/skills this user may plan for."""
    require(u['role'] != 'admin', 'System administrators do not have workforce planning access.')
    if u['role'] in ('owner', 'executive'):
        ids = {r['id'] for r in rows(db, 'SELECT id FROM employees')}
    else:
        ids = set(scope_ids(db, u))
    if u['role'] == 'project_manager' or one(db, 'SELECT id FROM projects WHERE manager_id=? LIMIT 1', (u['employee_id'],)):
        managed = {r['id'] for r in rows(db, 'SELECT id FROM projects WHERE manager_id=?', (u['employee_id'],))}
        ids |= {r['employee_id'] for r in rows(db, 'SELECT project_id,employee_id FROM project_members') if r['project_id'] in managed}
    return ids - excluded_people(db) | ({u['employee_id']} - excluded_people(db))


def individual_access(u):
    """Owners/executives get department aggregates, not individual skill files."""
    return u['role'] not in ('owner', 'executive')


def vocabulary(db):
    words = {}
    def add(name):
        if str(name).strip():
            words.setdefault(norm(name), str(name).strip())
    for r in rows(db, 'SELECT required_skills FROM positions'):
        for s in as_list(r['required_skills']):
            add(s)
    for r in rows(db, 'SELECT skills FROM jobs'):
        for s in as_list(r['skills']):
            add(s)
    for r in rows(db, 'SELECT DISTINCT name FROM employee_skills'):
        add(r['name'])
    for r in rows(db, 'SELECT skills FROM employees'):
        for s in as_list(r['skills']):
            add(s)
    for r in rows(db, "SELECT skill FROM courses"):
        add(r['skill'])
    for r in rows(db, 'SELECT required_skills FROM tasks'):
        for s in as_list(r['required_skills']):
            add(s)
    for r in rows(db, 'SELECT required_skills FROM career_paths'):
        for s in as_list(r['required_skills']):
            add(s)
    return words


def skill_levels(db, eid):
    """{normalized skill: {'name','proficiency' (None when only declared),'assessed_at','source'}}"""
    result = {}
    employee = one(db, 'SELECT skills FROM employees WHERE id=?', (eid,))
    for name in as_list(employee['skills'] if employee else '[]'):
        result[norm(name)] = {'name': name, 'proficiency': None, 'assessed_at': None, 'source': 'Declared on profile (not assessed)'}
    for r in rows(db, 'SELECT name,proficiency,assessed_at FROM employee_skills WHERE employee_id=? ORDER BY assessed_at,id', (eid,)):
        result[norm(r['name'])] = {'name': r['name'], 'proficiency': r['proficiency'], 'assessed_at': r['assessed_at'], 'source': 'Skill assessment'}
    return result


def _published_evaluations(db, eid):
    return rows(db, "SELECT id,period_id,strengths,development_areas,weighted_score,published_at FROM evaluations WHERE employee_id=? AND status IN ('Published','Under appeal','Superseded') AND published_at IS NOT NULL ORDER BY published_at DESC", (eid,))


def _mentions(text, vocab):
    lowered = norm(text)
    return {key for key in vocab if key and len(key) > 2 and key in lowered}


def skill_profile(db, u, eid):
    eid = int(eid)
    require(individual_access(u) or eid == u['employee_id'], 'Individual skill records are restricted. Use department aggregates.')
    if eid != u['employee_id']:
        require(eid in planning_scope(db, u), 'This employee is outside your planning scope.')
    employee = one(db, 'SELECT e.id,e.name,e.position_id,e.department_id,e.team_id,e.joined,p.title AS position,p.required_skills FROM employees e LEFT JOIN positions p ON p.id=e.position_id WHERE e.id=?', (eid,))
    require(employee is not None, 'Employee not found.', 404)
    vocab = vocabulary(db)
    levels = skill_levels(db, eid)
    evaluations = _published_evaluations(db, eid)
    strengths, development = [], []
    for ev in evaluations[:3]:
        for key in _mentions(ev['strengths'], vocab):
            strengths.append({'skill': vocab[key], 'source': f'Published evaluation #{ev["id"]}', 'date': ev['published_at']})
        for key in _mentions(ev['development_areas'], vocab):
            development.append({'skill': vocab[key], 'source': f'Published evaluation #{ev["id"]}', 'date': ev['published_at'], 'excerpt': ev['development_areas'][:300]})
    plans = rows(db, "SELECT * FROM development_plans WHERE employee_id=? ORDER BY id DESC", (eid,))
    if eid == u['employee_id'] and u['role'] not in ('hr',):
        plans = [p for p in plans if p['status'] in ('Approved', 'Completed')]
    training = rows(db, 'SELECT l.id,l.objective,l.due,l.progress,l.status,c.title AS course,c.skill FROM learning_plans l JOIN courses c ON c.id=l.course_id WHERE l.employee_id=? ORDER BY l.due', (eid,))
    return {
        'employee': {k: employee[k] for k in ('id', 'name', 'position', 'department_id', 'team_id')},
        'skills': sorted(levels.values(), key=lambda s: (s['proficiency'] is None, -(s['proficiency'] or 0), s['name'])),
        'position_requirements': as_list(employee['required_skills']),
        'documented_strengths': strengths,
        'documented_development_areas': development,
        'development_plans': [dict(p, evidence=json.loads(p['evidence'] or '[]')) for p in plans],
        'training': training,
        'gaps': skill_gaps(db, u, eid, _checked=True),
        'caution': 'Unassessed skills are unknown, not weaknesses. Recommendations use documented evidence and require human approval.',
    }


def skill_gaps(db, u, eid, _checked=False):
    eid = int(eid)
    if not _checked:
        require(individual_access(u) or eid == u['employee_id'], 'Individual skill records are restricted. Use department aggregates.')
        if eid != u['employee_id']:
            require(eid in planning_scope(db, u), 'This employee is outside your planning scope.')
    employee = one(db, 'SELECT e.*,p.required_skills AS position_skills,p.title AS position FROM employees e LEFT JOIN positions p ON p.id=e.position_id WHERE e.id=?', (eid,))
    require(employee is not None, 'Employee not found.', 404)
    vocab = vocabulary(db)
    levels = skill_levels(db, eid)
    gaps = {}

    def gap(skill, target, evidence, kind):
        key = norm(skill)
        level = levels.get(key)
        current = level['proficiency'] if level else None
        entry = gaps.setdefault(key, {'skill': vocab.get(key, skill), 'current_proficiency': current, 'assessed_at': level['assessed_at'] if level else None,
                                      'target_proficiency': target, 'evidence': [], 'kinds': set(), 'demand': []})
        entry['target_proficiency'] = max(entry['target_proficiency'], target)
        entry['evidence'].append(evidence)
        entry['kinds'].add(kind)

    for skill in as_list(employee['position_skills']):
        level = levels.get(norm(skill))
        if level is None or level['proficiency'] is None:
            gap(skill, DEFAULT_TARGET, f'Required for position "{employee["position"]}"; no recorded assessment — proficiency unknown.', 'unassessed requirement')
        elif level['proficiency'] < DEFAULT_TARGET:
            gap(skill, DEFAULT_TARGET, f'Required for position "{employee["position"]}"; assessed {level["proficiency"]:.0f}/100 on {level["assessed_at"]}.', 'documented gap')
    for ev in _published_evaluations(db, eid)[:2]:
        for key in _mentions(ev['development_areas'], vocab):
            gap(vocab[key], DEFAULT_TARGET, f'Named as a development area in published evaluation #{ev["id"]}.', 'documented gap')
    for path in rows(db, 'SELECT c.*,p.title AS next_position FROM career_paths c JOIN positions p ON p.id=c.to_position_id WHERE c.from_position_id=?', (employee['position_id'],)):
        for skill in as_list(path['required_skills']):
            level = levels.get(norm(skill))
            if level is None or level['proficiency'] is None or level['proficiency'] < path['minimum_proficiency']:
                gap(skill, float(path['minimum_proficiency']), f'Career path to "{path["next_position"]}" requires {path["minimum_proficiency"]:.0f}/100.', 'career goal')
    for plan in rows(db, "SELECT skill,target_proficiency,id FROM development_plans WHERE employee_id=? AND status='Approved'", (eid,)):
        gap(plan['skill'], float(plan['target_proficiency']), f'Approved development plan #{plan["id"]}.', 'approved goal')
    # Upcoming demand only strengthens gaps that are already evidenced; it never creates one.
    projects = {r['project_id'] for r in rows(db, 'SELECT project_id FROM project_members WHERE employee_id=?', (eid,))}
    for task in rows(db, "SELECT id,title,project_id,team_id,due,required_skills FROM tasks WHERE status NOT IN ('Done','Completed','Approved') AND due>=?", (company_today(db).isoformat(),)):
        if task['project_id'] not in projects and task['team_id'] != employee['team_id']:
            continue
        for skill in as_list(task['required_skills']):
            if norm(skill) in gaps:
                gaps[norm(skill)]['demand'].append({'task_id': task['id'], 'title': task['title'], 'due': task['due']})
    result = []
    for entry in gaps.values():
        entry['kinds'] = sorted(entry['kinds'])
        entry['demand'] = entry['demand'][:5]
        entry['evidence_strength'] = 'documented' if 'documented gap' in entry['kinds'] or entry['current_proficiency'] is not None else 'unknown — assessment needed'
        entry['priority'] = (2 if 'documented gap' in entry['kinds'] else 1 if entry['kinds'] != ['unassessed requirement'] else 0) + (1 if entry['demand'] else 0)
        result.append(entry)
    return sorted(result, key=lambda g: (-g['priority'], g['skill']))


def suggest_plan(db, u, eid, skill):
    """Deterministic development-plan draft from evidence. Never saved without a human."""
    eid = int(eid)
    gaps = {norm(g['skill']): g for g in skill_gaps(db, u, eid)}
    entry = gaps.get(norm(skill))
    require(entry is not None, 'No documented evidence supports a development plan for this skill yet. Record an assessment or development area first.', 409)
    today = company_today(db)
    course = one(db, "SELECT * FROM courses WHERE lower(skill)=lower(?) AND status='Active' ORDER BY difficulty,id LIMIT 1", (entry['skill'],))
    employee = one(db, 'SELECT department_id,team_id FROM employees WHERE id=?', (eid,))
    visible = planning_scope(db, u) if individual_access(u) else set()
    mentor = None
    for r in rows(db, "SELECT s.employee_id,s.proficiency,e.name,e.department_id FROM employee_skills s JOIN employees e ON e.id=s.employee_id WHERE lower(s.name)=lower(?) AND s.proficiency>=80 AND e.status!='Archived' AND s.employee_id!=? ORDER BY (e.department_id=?) DESC, s.proficiency DESC", (entry['skill'], eid, employee['department_id'])):
        if r['employee_id'] in visible or r['department_id'] == employee['department_id']:
            mentor = r
            break
    projects = {r['project_id'] for r in rows(db, 'SELECT project_id FROM project_members WHERE employee_id=?', (eid,))}
    assignment = None
    for task in rows(db, "SELECT id,title,project_id,complexity,required_skills,due FROM tasks WHERE status IN ('To do','In progress') AND complexity<=3 AND due>=? ORDER BY due", (today.isoformat(),)):
        if task['project_id'] in projects and norm(entry['skill']) in {norm(s) for s in as_list(task['required_skills'])}:
            assignment = task
            break
    weeks = 8
    if course and course['duration_hours']:
        weeks = min(26, max(4, int(course['duration_hours'] // 4) + 2))
    current = entry['current_proficiency']
    target = entry['target_proficiency']
    criteria = [f'Reassessed {entry["skill"]} proficiency of at least {target:.0f}/100 (currently {"%.0f" % current if current is not None else "not assessed"}).']
    if course:
        criteria.append(f'Complete "{course["title"]}" with a post-assessment of at least 70.')
    criteria.append('Deliver the practical assignment with reviewed quality of at least 80/100.')
    return {
        'employee_id': eid,
        'skill': entry['skill'],
        'evidence': entry['evidence'] + [f'Upcoming demand: task #{d["task_id"]} {d["title"]} (due {d["due"]})' for d in entry['demand'][:3]],
        'current_proficiency': current,
        'target_proficiency': target,
        'course_id': course['id'] if course else None,
        'learning_activity': (f'Course: {course["title"]} ({course["provider"] or "internal"}, {course["duration_hours"]}h)' if course else f'Structured self-study and coaching in {entry["skill"]}; no matching active course exists in the library.'),
        'practical_assignment': (f'Contribute to task #{assignment["id"]} "{assignment["title"]}" under supervision.' if assignment else f'Supervised practical assignment on the next suitable project task requiring {entry["skill"]}.'),
        'mentor_id': mentor['employee_id'] if mentor else None,
        'mentor_name': mentor['name'] if mentor else None,
        'start': today.isoformat(),
        'end': (today + timedelta(weeks=weeks)).isoformat(),
        'success_criteria': ' '.join(criteria),
        'method': 'Rule-based recommendation from recorded assessments, published evaluations, career paths, course library and scheduled work.',
        'status': 'Unsaved recommendation',
    }


def _can_propose_plan(db, u, eid):
    from .people_policy import assigned_leader
    if eid == u['employee_id']:
        return False
    return u['role'] == 'hr' or assigned_leader(db, u, eid) or (u['role'] == 'manager' and eid in scope_ids(db, u))


def _can_approve_plan(db, u, eid):
    if eid == u['employee_id'] or u['role'] == 'admin':
        return False
    return u['role'] == 'hr' or (u['role'] == 'manager' and eid in scope_ids(db, u))


def list_plans(db, u, filters=None):
    require(u['role'] not in ('admin', 'owner', 'executive'), 'Individual development plans are restricted to HR, the line manager and the employee.')
    filters = filters or {}
    scope = set(planning_scope(db, u)) if u['role'] in ('hr', 'manager', 'leader', 'sales_leader', 'sales_manager') else {u['employee_id']}
    data = []
    for plan in rows(db, 'SELECT d.*,e.name AS employee,m.name AS mentor FROM development_plans d JOIN employees e ON e.id=d.employee_id LEFT JOIN employees m ON m.id=d.mentor_id ORDER BY d.id DESC'):
        if plan['employee_id'] == u['employee_id']:
            if plan['status'] not in ('Approved', 'Completed'):
                continue
        elif plan['employee_id'] not in scope:
            continue
        plan['evidence'] = json.loads(plan['evidence'] or '[]')
        plan['can_approve'] = plan['status'] == 'Pending approval' and _can_approve_plan(db, u, plan['employee_id'])
        plan['can_submit'] = plan['status'] in ('Draft', 'Rejected') and _can_propose_plan(db, u, plan['employee_id'])
        data.append(plan)
    if filters.get('status'):
        data = [p for p in data if p['status'] == filters['status']]
    return data


def create_plan(db, u, p, origin='manual'):
    eid = int(p.get('employee_id') or 0)
    require(_can_propose_plan(db, u, eid), 'Only HR, the assigned team leader or the department manager may propose a development plan.')
    skill = str(p.get('skill', '')).strip()
    require(1 <= len(skill) <= 120, 'Name the skill to develop.', 400)
    try:
        target = float(p.get('target_proficiency'))
    except (TypeError, ValueError):
        raise Problem('Target proficiency must be a number between 0 and 100.', 400)
    require(0 <= target <= 100, 'Target proficiency must be between 0 and 100.', 400)
    start, end = str(p.get('start') or company_today(db).isoformat()), str(p.get('end') or '')
    try:
        date.fromisoformat(start); date.fromisoformat(end)
    except ValueError:
        raise Problem('Enter a valid development period.', 400)
    require(end >= start, 'The development period must end after it starts.', 400)
    criteria = str(p.get('success_criteria', '')).strip()
    require(10 <= len(criteria) <= 5000, 'Define measurable success criteria.', 400)
    mentor = int(p['mentor_id']) if p.get('mentor_id') else None
    if mentor:
        require(mentor != eid and one(db, "SELECT id FROM employees WHERE id=? AND status!='Archived'", (mentor,)), 'Choose an active mentor other than the employee.', 400)
    course = int(p['course_id']) if p.get('course_id') else None
    if course:
        require(one(db, 'SELECT id FROM courses WHERE id=?', (course,)), 'Course not found.', 400)
    evidence = p.get('evidence') or []
    require(isinstance(evidence, list) and all(isinstance(e, str) for e in evidence) and len(evidence) <= 30, 'Evidence must be a list of short statements.', 400)
    current = p.get('current_proficiency')
    values = dict(employee_id=eid, skill=skill, evidence=json.dumps([e[:500] for e in evidence], ensure_ascii=False),
                  current_proficiency=float(current) if current not in (None, '') else None, target_proficiency=target,
                  learning_activity=str(p.get('learning_activity', ''))[:3000], course_id=course,
                  practical_assignment=str(p.get('practical_assignment', ''))[:3000], mentor_id=mentor, start=start, end=end,
                  success_criteria=criteria, status='Pending approval' if p.get('submit') else 'Draft',
                  origin=origin if origin in ('manual', 'recommended', 'ai-assisted') else 'manual', created_by=u['id'])
    ident = insert(db, 'development_plans', values)
    from .business import audit
    audit(db, u, 'development_plans', ident, 'Development plan proposed', after=values)
    if values['status'] == 'Pending approval':
        _notify_approvers(db, ident, eid)
    return {'id': ident, 'message': 'Development plan saved. It becomes official only after HR or the department manager approves it.'}


def _notify_approvers(db, ident, eid):
    for user in rows(db, "SELECT u.id,u.employee_id,u.role,e.department_id FROM users u JOIN employees e ON e.id=u.employee_id WHERE u.role IN ('hr','manager') AND e.status!='Archived'"):
        if _can_approve_plan(db, user, eid):
            notify(db, user['employee_id'], 'Development plan awaiting approval', f'Development plan #{ident} needs a decision.')


def plan_action(db, u, ident, p):
    plan = one(db, 'SELECT * FROM development_plans WHERE id=?', (int(ident),))
    require(plan is not None, 'Development plan not found.', 404)
    action = p.get('action')
    from .business import audit
    if action == 'submit':
        require(_can_propose_plan(db, u, plan['employee_id']), 'You cannot submit this plan.')
        require(plan['status'] in ('Draft', 'Rejected'), 'Only draft or rejected plans can be submitted.', 409)
        db.execute("UPDATE development_plans SET status='Pending approval' WHERE id=?", (plan['id'],))
        _notify_approvers(db, plan['id'], plan['employee_id'])
    elif action in ('approve', 'reject'):
        require(_can_approve_plan(db, u, plan['employee_id']), 'Only HR or the department manager can approve development plans.')
        require(plan['status'] == 'Pending approval', 'This plan is not awaiting approval.', 409)
        reason = str(p.get('reason', '')).strip()
        if action == 'reject':
            require(reason, 'Document why the plan is rejected.', 400)
        else:
            require(p.get('confirmed') is True, 'Confirm the approval explicitly.', 409)
        status = 'Approved' if action == 'approve' else 'Rejected'
        db.execute('UPDATE development_plans SET status=?,approved_by=?,approved_at=?,decision_reason=? WHERE id=?', (status, u['id'], company_now(db).isoformat(timespec='seconds'), reason[:3000], plan['id']))
        if status == 'Approved':
            if plan['course_id'] and not one(db, 'SELECT id FROM learning_plans WHERE employee_id=? AND course_id=? AND progress<100', (plan['employee_id'], plan['course_id'])):
                insert(db, 'learning_plans', dict(employee_id=plan['employee_id'], course_id=plan['course_id'], objective=f'Development plan #{plan["id"]}: {plan["skill"]}', due=plan['end'], pre_score=plan['current_proficiency'] or 0))
            notify(db, plan['employee_id'], 'Development plan approved', f'Your plan for {plan["skill"]} is now official.')
    elif action == 'complete':
        require(_can_approve_plan(db, u, plan['employee_id']) or _can_propose_plan(db, u, plan['employee_id']), 'Only the plan owner managers can mark it complete.')
        require(plan['status'] == 'Approved', 'Only approved plans can be completed.', 409)
        db.execute("UPDATE development_plans SET status='Completed' WHERE id=?", (plan['id'],))
    else:
        raise Problem('Unknown development plan action.', 400)
    audit(db, u, 'development_plans', plan['id'], 'Development plan ' + action, {'status': plan['status']}, {'action': action}, str(p.get('reason', ''))[:2000])
    return {'message': 'Development plan updated.'}


def _working_days(db, start, end):
    days = []
    current = start
    while current <= end:
        if scheduled_day(db, current):
            days.append(current)
        current += timedelta(days=1)
    return days


def _leave_days(db, eid, days):
    approved = pending = 0
    for day in days:
        iso = day.isoformat()
        leave = one(db, "SELECT l.status FROM leave_requests l JOIN leave_types t ON t.id=l.type_id WHERE l.employee_id=? AND l.status IN ('Approved','Pending') AND l.start<=? AND l.end>=? AND t.unit='days' ORDER BY l.status='Approved' DESC LIMIT 1", (eid, iso, iso))
        if leave:
            if leave['status'] == 'Approved':
                approved += 1
            else:
                pending += 1
    return approved, pending


def _demand(task, today, horizon_end):
    remaining = max(0.0, float(task['estimated_hours'] or 0) - float(task['actual_hours'] or 0))
    try:
        due = date.fromisoformat(str(task['due'])[:10])
    except ValueError:
        return remaining
    if due <= horizon_end:
        return remaining
    span = (due - today).days
    return remaining * ((horizon_end - today).days + 1) / max(1, span + 1)


def workload(db, u, filters=None, people=None):
    filters = filters or {}
    horizon = int(filters.get('horizon_days') or 14)
    require(1 <= horizon <= 90, 'Use a planning horizon between 1 and 90 days.', 400)
    ids = planning_scope(db, u) if people is None else set(people)
    for key, column in (('team_id', 'team_id'), ('department_id', 'department_id'), ('employee_id', 'id')):
        if filters.get(key):
            ids &= {r['id'] for r in rows(db, f'SELECT id FROM employees WHERE {column}=?', (int(filters[key]),))}
    today = company_today(db)
    end = today + timedelta(days=horizon - 1)
    days = _working_days(db, today, end)
    hours = daily_hours(db)
    names = {r['id']: r for r in rows(db, "SELECT e.id,e.name,e.team_id,e.department_id,e.status,p.title AS position FROM employees e LEFT JOIN positions p ON p.id=e.position_id")}
    open_tasks = [t for t in rows(db, 'SELECT id,employee_id,title,due,complexity,estimated_hours,actual_hours,status,project_id FROM tasks') if t['status'] not in DONE]
    result = []
    for eid in sorted(ids):
        person = names.get(eid)
        if not person or person['status'] == 'Archived':
            continue
        mine = [t for t in open_tasks if t['employee_id'] == eid]
        demand = sum(_demand(t, today, end) for t in mine)
        approved, pending = _leave_days(db, eid, days)
        capacity = max(0, len(days) - approved) * hours
        utilization = round(demand / capacity * 100, 1) if capacity else None
        status = 'No capacity in horizon' if not capacity else 'Overloaded' if utilization > 100 else 'High' if utilization >= 85 else 'Balanced' if utilization >= 50 else 'Available'
        result.append({
            'employee_id': eid, 'name': person['name'], 'position': person['position'], 'team_id': person['team_id'], 'department_id': person['department_id'],
            'open_tasks': len(mine), 'overdue_tasks': sum(str(t['due'])[:10] < today.isoformat() for t in mine),
            'high_complexity_open': sum((t['complexity'] or 0) >= 4 for t in mine),
            'demand_hours': round(demand, 1), 'capacity_hours': capacity, 'available_hours': round(max(0, capacity - demand), 1),
            'utilization_percent': utilization, 'status': status, 'approved_leave_days': approved, 'pending_leave_days': pending,
        })
    if not individual_access(u):
        return {'horizon_days': horizon, 'people': [], 'departments': _aggregate(db, result), 'note': 'Department aggregates only for company oversight roles.'}
    return {'horizon_days': horizon, 'start': today.isoformat(), 'end': end.isoformat(), 'working_days': len(days), 'daily_hours': hours,
            'people': result, 'departments': _aggregate(db, result),
            'method': 'Demand = remaining estimated hours of open tasks due in the horizon (overdue included) plus a pro-rated share of later tasks. Capacity = scheduled working days minus approved full-day leave × configured daily hours.',
            'note': 'Approved leave is a scheduling constraint only and never a performance signal. Pending leave is shown but not deducted.'}


def _aggregate(db, people):
    departments = {r['id']: r['name'] for r in rows(db, 'SELECT id,name FROM departments')}
    groups = {}
    for p in people:
        g = groups.setdefault(p['department_id'], {'department_id': p['department_id'], 'department': departments.get(p['department_id'], '—'), 'people': 0, 'demand_hours': 0.0, 'capacity_hours': 0.0, 'overloaded': 0})
        g['people'] += 1
        g['demand_hours'] += p['demand_hours']
        g['capacity_hours'] += p['capacity_hours']
        g['overloaded'] += p['status'] == 'Overloaded'
    for g in groups.values():
        g['demand_hours'] = round(g['demand_hours'], 1)
        g['utilization_percent'] = round(g['demand_hours'] / g['capacity_hours'] * 100, 1) if g['capacity_hours'] else None
    return sorted(groups.values(), key=lambda g: g['department'])


def _manages(db, u, pid):
    from .work_access import manages_project
    return manages_project(db, u, pid)


def recommend_allocation(db, u, p):
    """Recommend who should take each unit of upcoming work. Nothing is assigned here."""
    from .business import record
    pid = int(p.get('project_id') or 0)
    project = record(db, u, 'projects', pid)
    require(_manages(db, u, pid) or u['role'] in ('leader', 'manager', 'hr'), 'Only the project manager or an authorized supervisor can plan this project.')
    items = p.get('items')
    require(isinstance(items, list) and 1 <= len(items) <= 50, 'Describe 1–50 work items.', 400)
    units = []
    for index, item in enumerate(items):
        require(isinstance(item, dict), 'Invalid work item.', 400)
        title = str(item.get('title', '')).strip()
        require(1 <= len(title) <= 200, 'Each work item needs a title.', 400)
        try:
            quantity = int(item.get('quantity', 1)); hours = float(item.get('estimated_hours', 0)); complexity = int(item.get('complexity', 3))
        except (TypeError, ValueError):
            raise Problem('Quantity, hours and complexity must be numbers.', 400)
        require(1 <= quantity <= 50 and 0 < hours <= 200 and 1 <= complexity <= 5, 'Use quantity 1–50, hours above 0 and complexity 1–5.', 400)
        due = str(item.get('due') or project['deadline'])
        try:
            date.fromisoformat(due)
        except ValueError:
            raise Problem('Enter valid due dates.', 400)
        skills = as_list(item.get('required_skills') or [])
        for n in range(quantity):
            units.append({'item': index, 'title': title + (f' ({n + 1}/{quantity})' if quantity > 1 else ''), 'estimated_hours': hours, 'complexity': complexity, 'due': due, 'required_skills': skills, 'priority': str(item.get('priority') or 'Medium')})
    require(len(units) <= 200, 'Plan at most 200 work units at once.', 400)
    members = {r['employee_id'] for r in rows(db, 'SELECT employee_id FROM project_members WHERE project_id=?', (pid,))} | {project['manager_id']}
    candidates = (members & planning_scope(db, u)) - excluded_people(db)
    if not _manages(db, u, pid):
        candidates &= set(scope_ids(db, u))
    candidates = {c for c in candidates if one(db, "SELECT id FROM employees WHERE id=? AND status!='Archived' AND team_id IS NOT NULL", (c,))}
    require(bool(candidates), 'No authorized project members are available. Add members to the project first.', 409)
    today = company_today(db)
    last_due = max(date.fromisoformat(x['due']) for x in units)
    horizon = max(1, min(90, (last_due - today).days + 1))
    base = {p_['employee_id']: p_ for p_ in workload(db, u, {'horizon_days': horizon}, people=candidates)['people']}
    levels = {c: skill_levels(db, c) for c in candidates}
    goals = {c: {norm(r['skill']) for r in rows(db, "SELECT skill FROM development_plans WHERE employee_id=? AND status='Approved'", (c,))} for c in candidates}
    position_skills = {c: {norm(s) for s in as_list((one(db, 'SELECT p.required_skills FROM employees e LEFT JOIN positions p ON p.id=e.position_id WHERE e.id=?', (c,)) or {}).get('required_skills'))} for c in candidates}
    added = {c: 0.0 for c in candidates}
    hard = {c: 0 for c in candidates}
    days_cache = {}
    assignments, unassigned = [], []
    for unit in sorted(units, key=lambda x: (-x['complexity'], x['due'], x['item'])):
        due = date.fromisoformat(unit['due'])
        if due not in days_cache:
            days_cache[due] = _working_days(db, today, due) if due >= today else []
        best = None
        for c in sorted(candidates):
            info = base.get(c)
            if not info:
                continue
            fits, reasons = [], []
            for skill in unit['required_skills']:
                level = levels[c].get(norm(skill))
                if level and level['proficiency'] is not None:
                    fits.append(level['proficiency'] / 100); reasons.append(f'{level["name"]}: assessed {level["proficiency"]:.0f}/100')
                elif level:
                    fits.append(0.6); reasons.append(f'{level["name"]}: declared, not assessed')
                elif norm(skill) in goals[c] and unit['complexity'] <= 2:
                    fits.append(0.35); reasons.append(f'{skill}: approved development goal (supervised opportunity)')
                else:
                    fits.append(0.0)
            skill_fit = sum(fits) / len(fits) if fits else 0.5
            if unit['required_skills'] and min(fits) == 0:
                continue
            approved, _ = _leave_days(db, c, days_cache[due])
            capacity_until_due = max(0, len(days_cache[due]) - approved) * daily_hours(db)
            due_demand = sum(_demand(t, today, due) for t in rows(db, 'SELECT due,estimated_hours,actual_hours,status FROM tasks WHERE employee_id=?', (c,)) if t['status'] not in DONE)
            available = capacity_until_due - due_demand - added[c]
            if available < unit['estimated_hours']:
                continue
            capacity = info['capacity_hours'] or 1
            util_after = (info['demand_hours'] + added[c] + unit['estimated_hours']) / capacity
            specialization = 1.0 if any(norm(s) in position_skills[c] for s in unit['required_skills']) else 0.0
            development = 0.1 if unit['complexity'] <= 2 and any(norm(s) in goals[c] for s in unit['required_skills']) else 0.0
            score = 0.55 * skill_fit + 0.30 * (1 - min(1.0, util_after)) + 0.15 * specialization + development - (0.08 * hard[c] if unit['complexity'] >= 4 else 0)
            key = (round(score, 6), -util_after, -c)
            if best is None or key > best[0]:
                best = (key, c, skill_fit, util_after, reasons, available)
        if best is None:
            unassigned.append({**unit, 'reason': 'No authorized member has the required skill and enough available hours before the due date.'})
            continue
        _, c, fit, util_after, reasons, available = best
        added[c] += unit['estimated_hours']
        hard[c] += unit['complexity'] >= 4
        assignments.append({**unit, 'employee_id': c, 'name': base[c]['name'], 'team_id': base[c]['team_id'], 'skill_fit': round(fit, 2),
                            'utilization_after_percent': round(util_after * 100, 1), 'available_hours_before_due': round(available, 1),
                            'reasons': reasons + [f'Workload after assignment {util_after * 100:.0f}% of horizon capacity']})
    summary = [{'employee_id': c, 'name': base[c]['name'], 'added_hours': round(added[c], 1), 'utilization_before_percent': base[c]['utilization_percent'],
                'utilization_after_percent': round((base[c]['demand_hours'] + added[c]) / base[c]['capacity_hours'] * 100, 1) if base[c]['capacity_hours'] else None}
               for c in sorted(candidates) if c in base]
    return {'project_id': pid, 'assignments': sorted(assignments, key=lambda a: (a['item'], a['title'])), 'unassigned': unassigned, 'summary': summary,
            'method': 'Deterministic scoring: 55% recorded skill fit, 30% remaining capacity, 15% role specialization, with a penalty for stacking complex work on one person and a small bonus for approved development goals on low-complexity work. Approved leave reduces capacity.',
            'status': 'Recommendation only — review and apply explicitly.'}


def apply_allocation(db, u, p):
    """Create tasks for reviewed assignments through the standard task service (all rules apply)."""
    require(p.get('confirmed') is True, 'Review the proposed distribution and confirm it explicitly.', 409)
    pid = int(p.get('project_id') or 0)
    from .business import record
    record(db, u, 'projects', pid)
    assignments = p.get('assignments')
    require(isinstance(assignments, list) and 1 <= len(assignments) <= 200, 'Provide the reviewed assignments.', 400)
    from .service import create_resource
    created = []
    for a in assignments:
        require(isinstance(a, dict), 'Invalid assignment.', 400)
        eid = int(a.get('employee_id') or 0)
        employee = one(db, 'SELECT team_id FROM employees WHERE id=?', (eid,))
        require(employee is not None and employee['team_id'], 'Assignee must belong to a team.', 400)
        skills = as_list(a.get('required_skills') or [])
        payload = dict(project_id=pid, team_id=employee['team_id'], employee_id=eid, title=str(a.get('title', ''))[:200], due=str(a.get('due', '')),
                       priority=a.get('priority') if a.get('priority') in ('Low', 'Medium', 'High', 'Urgent') else 'Medium',
                       complexity=int(a.get('complexity', 3)), estimated_hours=float(a.get('estimated_hours', 0)))
        if skills:
            payload['required_skills'] = skills
        created.append(create_resource(db, u, 'tasks', payload)['id'])
    from .business import audit
    audit(db, u, 'projects', pid, 'Planner allocation applied', after={'tasks': created})
    return {'message': f'{len(created)} tasks created after your review.', 'task_ids': created}


def capacity_forecast(db, u, filters=None):
    require(u['role'] in ('owner', 'executive', 'hr', 'manager', 'leader', 'project_manager', 'sales_manager'), 'Capacity forecasting is available to management roles.')
    filters = filters or {}
    weeks = int(filters.get('weeks') or 8)
    require(1 <= weeks <= 26, 'Use a forecast horizon of 1–26 weeks.', 400)
    horizon = weeks * 7
    people = planning_scope(db, u)
    load = workload(db, {**u, 'role': u['role']}, {'horizon_days': horizon}, people=people)
    departments = {d['department_id']: d for d in load['departments']}
    today = company_today(db)
    end = today + timedelta(days=horizon)
    from .business import allowed_module, records
    projects = [p for p in rows(db, "SELECT p.*,c.status AS contract_status FROM projects p LEFT JOIN client_contracts c ON c.id=p.contract_id WHERE p.status IN ('Planning','Active')")]
    visible_projects = {p['id'] for p in records(db, u, 'projects')} if allowed_module(db, u, 'projects') else set()
    unplanned = []
    for project in projects:
        if project['id'] not in visible_projects:
            continue
        planned = one(db, 'SELECT COALESCE(SUM(estimated_hours),0) AS h FROM tasks WHERE project_id=?', (project['id'],))['h']
        gap_hours = max(0.0, float(project['estimated_hours'] or 0) - float(planned))
        if gap_hours > 0:
            depts = [r['name'] for r in rows(db, 'SELECT d.name FROM project_departments x JOIN departments d ON d.id=x.department_id WHERE x.project_id=?', (project['id'],))]
            unplanned.append({'project_id': project['id'], 'project': project['name'], 'deadline': project['deadline'], 'unplanned_hours': round(gap_hours, 1), 'departments': depts,
                              'confirmed': project['contract_status'] == 'Approved'})
    speculative = []
    if allowed_module(db, u, 'deals'):
        stages = {s['id']: s for s in rows(db, 'SELECT * FROM pipeline_stages')}
        for deal in records(db, u, 'deals'):
            stage = stages.get(deal['stage_id'])
            if stage and stage['outcome'] == 'Open' and today.isoformat() <= str(deal['expected_close']) <= end.isoformat():
                speculative.append({'deal_id': deal['id'], 'name': deal['name'], 'services': as_list(deal['services']), 'value_cents': deal['value_cents'], 'currency': deal['currency'], 'probability': deal['probability'], 'expected_close': deal['expected_close']})
    confirmed_contracts = []
    if allowed_module(db, u, 'client_contracts'):
        for contract in records(db, u, 'client_contracts'):
            if contract['status'] == 'Approved' and not one(db, 'SELECT id FROM projects WHERE contract_id=?', (contract['id'],)):
                confirmed_contracts.append({'contract_id': contract['id'], 'name': contract['name'], 'services': as_list(contract['services']), 'start': contract['start']})
    warnings = []
    for dep in departments.values():
        util = dep['utilization_percent']
        if util is not None and util >= 90:
            warnings.append({'department': dep['department'], 'utilization_percent': util,
                             'message': f'{dep["department"]} confirmed task demand is {util:.0f}% of capacity over {weeks} weeks.',
                             'options': ['Redistribute tasks across teams with capacity', 'Adjust project schedules with the client where contractually possible', 'Arrange targeted training to widen skill coverage', 'Request temporary support', 'Recommend a staffing review to HR'],
                             'kind': 'Calculated from assigned tasks (confirmed)'})
    for contract in confirmed_contracts:
        warnings.append({'department': ', '.join(contract['services']) or 'Unspecified services', 'message': f'Approved contract "{contract["name"]}" has no project yet; its workload is not yet estimated.', 'kind': 'Confirmed work, hours unknown', 'options': ['Create the delivery project and estimate hours']})
    return {'weeks': weeks, 'start': today.isoformat(), 'end': end.isoformat(), 'departments': list(departments.values()), 'unplanned_project_hours': unplanned,
            'confirmed_contracts_without_projects': confirmed_contracts, 'speculative_pipeline': speculative, 'warnings': warnings,
            'note': 'Confirmed demand uses assigned tasks and approved-contract projects. Open pipeline is speculative: it is shown as value and probability and is never converted into staffed hours. No hiring or employment action is initiated.'}


def skills_matrix(db, u, filters=None):
    filters = filters or {}
    require(individual_access(u), 'Use department aggregates for company oversight.')
    require(u['role'] not in ('employee', 'sales', 'accountant'), 'Team skill matrices are available to supervisors.')
    ids = planning_scope(db, u) - {u['employee_id']} if u['role'] != 'hr' else planning_scope(db, u)
    for key, column in (('team_id', 'team_id'), ('department_id', 'department_id')):
        if filters.get(key):
            ids &= {r['id'] for r in rows(db, f'SELECT id FROM employees WHERE {column}=?', (int(filters[key]),))}
    people = [r for r in rows(db, "SELECT id,name,team_id,department_id FROM employees WHERE status!='Archived' ORDER BY name") if r['id'] in ids]
    levels = {p['id']: skill_levels(db, p['id']) for p in people}
    skills = sorted({s['name'] for lv in levels.values() for s in lv.values()}, key=str.casefold)[:40]
    return {'skills': skills, 'people': [{'employee_id': p['id'], 'name': p['name'], 'levels': {s: (levels[p['id']].get(norm(s)) or {}).get('proficiency', 'declared' if norm(s) in levels[p['id']] else None) for s in skills}} for p in people],
            'legend': 'Numbers are assessed proficiency (0–100). "declared" means listed on the profile but not assessed. Blank means no record (unknown).'}


def department_shortages(db, u, filters=None):
    require(u['role'] in ('owner', 'executive', 'hr', 'manager', 'leader'), 'Department skill analysis is available to management roles.')
    filters = filters or {}
    people = planning_scope(db, u)
    result = []
    for dep in rows(db, 'SELECT id,name FROM departments ORDER BY name'):
        if filters.get('department_id') and str(dep['id']) != str(filters['department_id']):
            continue
        members = [r for r in rows(db, "SELECT e.id,p.required_skills FROM employees e LEFT JOIN positions p ON p.id=e.position_id WHERE e.department_id=? AND e.status!='Archived'", (dep['id'],)) if r['id'] in people]
        if not members:
            continue
        required = {}
        for m in members:
            for s in as_list(m['required_skills']):
                required.setdefault(norm(s), s)
        open_tasks = rows(db, "SELECT required_skills FROM tasks WHERE department_id=? AND status NOT IN ('Done','Completed','Approved')", (dep['id'],))
        demand = {}
        for t in open_tasks:
            for s in as_list(t['required_skills']):
                required.setdefault(norm(s), s)
                demand[norm(s)] = demand.get(norm(s), 0) + 1
        skills = []
        for key, name in sorted(required.items()):
            proficient = assessed = 0
            for m in members:
                level = skill_levels(db, m['id']).get(key)
                if level and level['proficiency'] is not None:
                    assessed += 1
                    proficient += level['proficiency'] >= DEFAULT_TARGET
            skills.append({'skill': name, 'members': len(members), 'assessed': assessed, 'proficient': proficient, 'open_tasks_requiring': demand.get(key, 0),
                           'status': 'Not assessed' if not assessed else 'Shortage' if proficient < max(1, demand.get(key, 0) and 2 or 1) else 'Covered'})
        result.append({'department_id': dep['id'], 'department': dep['name'], 'people': len(members), 'skills': skills,
                       'shortages': [s['skill'] for s in skills if s['status'] == 'Shortage'], 'unassessed': [s['skill'] for s in skills if s['status'] == 'Not assessed']})
    return {'departments': result, 'note': 'A shortage means too few people with an assessed proficiency of at least 70 for current role requirements and open work. Unassessed skills are reported separately as unknown.'}


def route(db, u, method, parts, p, query):
    """/api/planner/..."""
    sub = parts[1] if len(parts) > 1 else ''
    if sub == 'workload' and method == 'GET':
        return workload(db, u, query)
    if sub == 'capacity' and method == 'GET':
        return capacity_forecast(db, u, query)
    if sub == 'matrix' and method == 'GET':
        return skills_matrix(db, u, query)
    if sub == 'shortages' and method == 'GET':
        return department_shortages(db, u, query)
    if sub == 'profile' and method == 'GET':
        return skill_profile(db, u, query.get('employee_id') or u['employee_id'])
    if sub == 'suggest-plan' and method == 'GET':
        return suggest_plan(db, u, query.get('employee_id') or 0, query.get('skill', ''))
    if sub == 'allocation' and method == 'POST':
        return recommend_allocation(db, u, p)
    if sub == 'allocation-apply' and method == 'POST':
        return apply_allocation(db, u, p)
    if sub == 'plans':
        if len(parts) == 2:
            if method == 'GET':
                return list_plans(db, u, query)
            if method == 'POST':
                return create_plan(db, u, p, p.get('origin', 'manual'))
        if len(parts) == 3 and method == 'POST':
            return plan_action(db, u, int(parts[2]), p)
    raise Problem('Endpoint not found.', 404)
