"""Formal performance evaluation workflow built on the existing weighted KPI factors.

Rules enforced here (server-side, independent of the UI):
1. Only the employee's assigned team leader can draft and submit an evaluation.
2. Nobody evaluates, approves, publishes or reviews an appeal of their own evaluation.
3. Weighted scores use the single shared formula in ``weighted_score``.
4. A different authorized manager (department manager or HR) approves before publication.
5. Employees see only their own *published* evaluations.
6. Employees may appeal once per published version, inside the configured window.
7. Appeals go to an independent reviewer who is neither evaluator nor approver.
8. A reevaluation is a new version; the original factors, weights and score are never rewritten.
9. Every transition is audited. No function here is exposed to the AI agent.
"""
import json
from datetime import timedelta
from .db import rows, one, insert
from .service import require, Problem, scope_ids, settings, notify, company_today, company_now

ACTIVE_STATES = ('Submitted', 'Approved', 'Published', 'Under appeal')
EMPLOYEE_VISIBLE = ('Published', 'Under appeal', 'Under reevaluation', 'Superseded')
REVIEW_ROLES = ('hr', 'manager', 'sales_manager')


def weighted_score(factors):
    """Approved weighted calculation shared by dashboards, insights and evaluations.

    Each factor contributes min(1, achievement) * weight. Achievement is actual/target
    for higher-is-better factors and target/actual for lower-is-better factors.
    Returns a 0-100 score rounded to one decimal, or None when no weight exists.
    """
    factors = [f for f in factors if f.get('weight') and f.get('target')]
    total = sum(float(f['weight']) for f in factors)
    if not total:
        return None
    achieved = 0.0
    for f in factors:
        target, actual = float(f['target']), float(f.get('actual') or 0)
        ratio = actual / target if f.get('direction', 'higher') != 'lower' else target / max(actual, .001)
        achieved += min(1.0, max(0.0, ratio)) * float(f['weight'])
    return round(achieved / total * 100, 1)


def _audit(db, u, ident, action, before=None, after=None, reason=''):
    from .business import audit
    audit(db, u, 'evaluations', ident, action, before, after, reason)


def _evaluation(db, ident):
    ev = one(db, 'SELECT * FROM evaluations WHERE id=?', (int(ident),))
    require(ev is not None, 'Evaluation not found.', 404)
    return ev


def _assigned_leader(db, u, eid):
    from .people_policy import assigned_leader
    return assigned_leader(db, u, eid)


def can_review(db, u, ev):
    """Independent approver: HR, or a manager supervising the employee, never a party to the evaluation."""
    if u['role'] == 'admin' or u['employee_id'] in (ev['employee_id'], ev['evaluator_id']):
        return False
    if u['role'] == 'hr':
        return True
    return u['role'] in ('manager', 'sales_manager') and int(ev['employee_id']) in scope_ids(db, u)


def visible(db, u, ev):
    if u['role'] in ('admin', 'owner'):
        return False
    if ev['employee_id'] == u['employee_id']:
        return ev['status'] in EMPLOYEE_VISIBLE and bool(ev['published_at'])
    if u['role'] == 'hr' or ev['evaluator_id'] == u['employee_id']:
        return True
    appeal = one(db, 'SELECT reviewer_id FROM evaluation_appeals WHERE evaluation_id=?', (ev['id'],))
    if appeal and appeal['reviewer_id'] == u['employee_id']:
        return True
    return u['role'] in ('manager', 'leader', 'sales_leader', 'sales_manager') and ev['employee_id'] in scope_ids(db, u)


def _present(db, u, ev):
    result = dict(ev)
    result['factors'] = json.loads(ev['factors'] or '[]')
    names = {r['id']: r['name'] for r in rows(db, 'SELECT id,name FROM employees WHERE id IN (?,?,?,?)', (ev['employee_id'], ev['evaluator_id'], ev['approver_id'] or 0, ev['published_by'] or 0))}
    result['employee'] = names.get(ev['employee_id'])
    result['evaluator'] = names.get(ev['evaluator_id'])
    result['approver'] = names.get(ev['approver_id'])
    period = one(db, 'SELECT name,start,end FROM performance_periods WHERE id=?', (ev['period_id'],))
    result['period'] = period
    appeal = one(db, 'SELECT * FROM evaluation_appeals WHERE evaluation_id=?', (ev['id'],))
    if appeal and (appeal['employee_id'] == u['employee_id'] or u['role'] == 'hr' or appeal['reviewer_id'] == u['employee_id'] or ev['evaluator_id'] == u['employee_id'] or can_review(db, u, ev)):
        appeal = dict(appeal)
        appeal['reviewer'] = one(db, 'SELECT name FROM employees WHERE id=?', (appeal['reviewer_id'],))['name']
        result['appeal'] = appeal
    today = company_today(db).isoformat()
    result['can'] = {
        'edit': ev['status'] in ('Draft', 'Returned') and ev['evaluator_id'] == u['employee_id'],
        'submit': ev['status'] in ('Draft', 'Returned') and ev['evaluator_id'] == u['employee_id'],
        'approve': ev['status'] == 'Submitted' and can_review(db, u, ev),
        'publish': ev['status'] == 'Approved' and can_review(db, u, ev),
        'appeal': ev['status'] == 'Published' and ev['employee_id'] == u['employee_id'] and bool(ev['appeal_deadline']) and today <= ev['appeal_deadline'] and not one(db, 'SELECT id FROM evaluation_appeals WHERE evaluation_id=?', (ev['id'],)),
        'decide_appeal': bool(appeal and appeal['status'] == 'Submitted' and _independent_reviewer(db, u, ev, appeal)),
    }
    return result


def list_evaluations(db, u, filters=None):
    require(u['role'] not in ('admin',), 'System administrators do not have evaluation access.')
    filters = filters or {}
    data = rows(db, 'SELECT * FROM evaluations ORDER BY period_id DESC, employee_id, version DESC')
    result = [_present(db, u, ev) for ev in data if visible(db, u, ev)]
    if filters.get('status'):
        result = [r for r in result if r['status'] == filters['status']]
    if filters.get('employee_id'):
        result = [r for r in result if str(r['employee_id']) == str(filters['employee_id'])]
    return result


def get_evaluation(db, u, ident):
    ev = _evaluation(db, ident)
    require(visible(db, u, ev), 'Evaluation not found or outside your scope.', 404)
    return _present(db, u, ev)


def _period_kpis(db, eid, period_id):
    return rows(db, 'SELECT id,title,target,actual,weight,direction,status FROM kpis WHERE employee_id=? AND period_id=? ORDER BY id', (eid, period_id))


def frozen(db, eid, period_id):
    """KPI factors are locked while an evaluation for that period is under formal review or published."""
    if not period_id:
        return False
    return bool(one(db, "SELECT id FROM evaluations WHERE employee_id=? AND period_id=? AND status IN ('Submitted','Approved','Published','Under appeal')", (eid, period_id)))


def create_evaluation(db, u, p):
    eid = int(p.get('employee_id') or 0)
    period_id = int(p.get('period_id') or 0)
    require(eid and period_id, 'Choose an employee and an evaluation period.', 400)
    require(eid != u['employee_id'], 'Employees cannot evaluate themselves.')
    require(_assigned_leader(db, u, eid), 'Only the assigned team leader can evaluate this employee.')
    require(one(db, 'SELECT id FROM performance_periods WHERE id=?', (period_id,)), 'Evaluation period not found.', 400)
    require(not one(db, "SELECT id FROM evaluations WHERE employee_id=? AND period_id=? AND status!='Superseded'", (eid, period_id)), 'An evaluation already exists for this employee and period. Use the existing record or an appeal-ordered reevaluation.', 409)
    values = dict(employee_id=eid, period_id=period_id, evaluator_id=u['employee_id'], version=1, **_narrative(p))
    ident = insert(db, 'evaluations', values)
    _audit(db, u, ident, 'Evaluation drafted', after=values)
    return {'id': ident, 'message': 'Evaluation draft created. Record KPI results, then submit for independent approval.'}


def _narrative(p):
    result = {}
    for key in ('summary', 'strengths', 'development_areas'):
        if key in p:
            value = str(p.get(key) or '').strip()
            require(len(value) <= 10000, 'Narrative fields are limited to 10,000 characters.', 400)
            result[key] = value
    return result


def update_evaluation(db, u, ident, p):
    ev = _evaluation(db, ident)
    require(ev['evaluator_id'] == u['employee_id'] and _assigned_leader(db, u, ev['employee_id']), 'Only the assigned evaluator can edit this evaluation.')
    require(ev['status'] in ('Draft', 'Returned'), 'Submitted, approved and published evaluations cannot be edited.', 409)
    values = _narrative(p)
    require(bool(values), 'No editable fields supplied.', 400)
    values['updated_at'] = company_now(db).isoformat(timespec='seconds')
    db.execute('UPDATE evaluations SET ' + ','.join(k + '=?' for k in values) + ' WHERE id=?', list(values.values()) + [ev['id']])
    _audit(db, u, ev['id'], 'Evaluation narrative updated', {k: ev[k] for k in values if k in ev}, values)
    return {'message': 'Evaluation draft saved.'}


def _reviewers(db, ev):
    """Employees who may approve/publish: HR users and managers supervising the employee."""
    people = set()
    for user in rows(db, "SELECT u.id,u.employee_id,u.role,e.department_id FROM users u JOIN employees e ON e.id=u.employee_id WHERE u.role IN ('hr','manager','sales_manager') AND e.status!='Archived'"):
        if can_review(db, user, ev):
            people.add(user['employee_id'])
    return people


def submit_evaluation(db, u, ident):
    ev = _evaluation(db, ident)
    require(ev['evaluator_id'] == u['employee_id'] and _assigned_leader(db, u, ev['employee_id']), 'Only the assigned evaluator can submit this evaluation.')
    require(ev['status'] in ('Draft', 'Returned'), 'Only draft or returned evaluations can be submitted.', 409)
    factors = _period_kpis(db, ev['employee_id'], ev['period_id'])
    require(bool(factors), 'Add the weighted evaluation factors (KPIs) for this period before submitting.', 409)
    require(all(f['weight'] > 0 and f['target'] > 0 for f in factors), 'Every factor needs a positive target and weight.', 409)
    require(str(ev['summary']).strip(), 'Write an evaluation summary before submitting.', 400)
    score = weighted_score(factors)
    db.execute("UPDATE evaluations SET factors=?,weighted_score=?,status='Submitted',return_reason='',updated_at=? WHERE id=?", (json.dumps(factors), score, company_now(db).isoformat(timespec='seconds'), ev['id']))
    for reviewer in _reviewers(db, ev):
        notify(db, reviewer, 'Evaluation awaiting approval', f'Evaluation #{ev["id"]} was submitted for independent approval.')
    _audit(db, u, ev['id'], 'Evaluation submitted', {'status': ev['status']}, {'status': 'Submitted', 'weighted_score': score, 'factors': factors})
    return {'message': 'Evaluation submitted. Factor weights and results are now locked for independent approval.', 'weighted_score': score}


def review_evaluation(db, u, ident, p):
    ev = _evaluation(db, ident)
    require(can_review(db, u, ev), 'Only an independent authorized manager may approve or return this evaluation.')
    require(ev['status'] == 'Submitted', 'Only submitted evaluations can be reviewed.', 409)
    decision = p.get('decision')
    require(decision in ('approve', 'return'), 'Choose approve or return.', 400)
    reason = str(p.get('reason', '')).strip()
    if decision == 'return':
        require(reason, 'Explain what the evaluator must revise.', 400)
        db.execute("UPDATE evaluations SET status='Returned',return_reason=?,updated_at=? WHERE id=?", (reason[:5000], company_now(db).isoformat(timespec='seconds'), ev['id']))
        notify(db, ev['evaluator_id'], 'Evaluation returned', reason[:150])
        _audit(db, u, ev['id'], 'Evaluation returned', {'status': 'Submitted'}, {'status': 'Returned'}, reason)
        return {'message': 'Evaluation returned to the evaluator.'}
    require(p.get('confirmed') is True, 'Confirm the approval explicitly.', 409)
    now = company_now(db).isoformat(timespec='seconds')
    db.execute("UPDATE evaluations SET status='Approved',approver_id=?,approved_at=?,updated_at=? WHERE id=?", (u['employee_id'], now, now, ev['id']))
    notify(db, ev['evaluator_id'], 'Evaluation approved', f'Evaluation #{ev["id"]} is approved and awaiting publication.')
    _audit(db, u, ev['id'], 'Evaluation approved', {'status': 'Submitted'}, {'status': 'Approved'}, reason)
    return {'message': 'Evaluation approved. It is not visible to the employee until published.'}


def publish_evaluation(db, u, ident, p):
    ev = _evaluation(db, ident)
    require(can_review(db, u, ev), 'Only an independent authorized manager may publish this evaluation.')
    require(ev['status'] == 'Approved', 'Only approved evaluations can be published.', 409)
    require(p.get('confirmed') is True, 'Confirm publication explicitly.', 409)
    window = int(settings(db).get('appeal_window_days', 14))
    today = company_today(db)
    deadline = (today + timedelta(days=window)).isoformat()
    now = company_now(db).isoformat(timespec='seconds')
    db.execute("UPDATE evaluations SET status='Published',published_by=?,published_at=?,appeal_deadline=?,updated_at=? WHERE id=?", (u['employee_id'], now, deadline, now, ev['id']))
    if ev['parent_id']:
        db.execute("UPDATE evaluations SET status='Superseded',updated_at=? WHERE id=?", (now, ev['parent_id']))
    notify(db, ev['employee_id'], 'Your evaluation is published', f'You can review it and appeal until {deadline}.')
    _audit(db, u, ev['id'], 'Evaluation published', {'status': 'Approved'}, {'status': 'Published', 'appeal_deadline': deadline})
    return {'message': f'Evaluation published. The appeal window closes on {deadline}.', 'appeal_deadline': deadline}


def _independent_reviewer(db, u, ev, appeal):
    excluded = {ev['employee_id'], ev['evaluator_id'], ev['approver_id']}
    if u['employee_id'] in excluded or u['role'] == 'admin':
        return False
    return appeal['reviewer_id'] == u['employee_id'] or u['role'] == 'hr'


def _choose_reviewer(db, ev):
    excluded = {ev['employee_id'], ev['evaluator_id'], ev['approver_id'], ev['published_by']}
    for role in ('hr', 'manager', 'owner'):
        for user in rows(db, "SELECT u.id,u.employee_id,u.role,e.department_id FROM users u JOIN employees e ON e.id=u.employee_id WHERE u.role=? AND e.status!='Archived' ORDER BY u.id", (role,)):
            if user['employee_id'] in excluded:
                continue
            if role == 'manager' and int(ev['employee_id']) not in scope_ids(db, user):
                continue
            return user['employee_id']
    # Fall back to an HR publisher only if no other independent person exists, never the evaluator/approver.
    for user in rows(db, "SELECT u.employee_id FROM users u JOIN employees e ON e.id=u.employee_id WHERE u.role='hr' AND e.status!='Archived' ORDER BY u.id"):
        if user['employee_id'] not in {ev['employee_id'], ev['evaluator_id'], ev['approver_id']}:
            return user['employee_id']
    return None


def appeal_evaluation(db, u, ident, p):
    ev = _evaluation(db, ident)
    require(ev['employee_id'] == u['employee_id'], 'Only the evaluated employee can appeal this evaluation.')
    require(ev['status'] == 'Published', 'Only published evaluations can be appealed.', 409)
    require(ev['appeal_deadline'] and company_today(db).isoformat() <= ev['appeal_deadline'], 'The appeal window for this evaluation has closed.', 409)
    require(not one(db, 'SELECT id FROM evaluation_appeals WHERE evaluation_id=?', (ev['id'],)), 'An appeal already exists for this evaluation.', 409)
    reason = str(p.get('reason', '')).strip()
    require(20 <= len(reason) <= 10000, 'Explain the grounds for your appeal (at least 20 characters).', 400)
    reviewer = _choose_reviewer(db, ev)
    require(reviewer is not None, 'No independent reviewer is configured. Ask HR to assign an independent manager.', 409)
    ident_appeal = insert(db, 'evaluation_appeals', dict(evaluation_id=ev['id'], employee_id=u['employee_id'], reason=reason, reviewer_id=reviewer))
    db.execute("UPDATE evaluations SET status='Under appeal',updated_at=? WHERE id=?", (company_now(db).isoformat(timespec='seconds'), ev['id']))
    notify(db, reviewer, 'Evaluation appeal assigned', f'Appeal #{ident_appeal} requires an independent decision.')
    _audit(db, u, ev['id'], 'Appeal submitted', {'status': 'Published'}, {'status': 'Under appeal', 'appeal_id': ident_appeal, 'reviewer_id': reviewer})
    return {'id': ident_appeal, 'message': 'Appeal submitted to an independent reviewer. Your original evaluation is preserved.'}


def decide_appeal(db, u, appeal_id, p):
    appeal = one(db, 'SELECT * FROM evaluation_appeals WHERE id=?', (int(appeal_id),))
    require(appeal is not None, 'Appeal not found.', 404)
    ev = _evaluation(db, appeal['evaluation_id'])
    require(_independent_reviewer(db, u, ev, appeal), 'Only the independent reviewer may decide this appeal.')
    require(appeal['status'] == 'Submitted', 'This appeal has already been decided.', 409)
    decision = p.get('decision')
    require(decision in ('Upheld', 'Reevaluation ordered'), 'Choose to uphold the evaluation or order a reevaluation.', 400)
    reason = str(p.get('reason', '')).strip()
    require(10 <= len(reason) <= 10000, 'Document the reasoning for this decision.', 400)
    require(p.get('confirmed') is True, 'Confirm the appeal decision explicitly.', 409)
    now = company_now(db).isoformat(timespec='seconds')
    db.execute('UPDATE evaluation_appeals SET status=?,decision=?,decided_by=?,decided_at=? WHERE id=?', (decision, reason, u['employee_id'], now, appeal['id']))
    result = {'message': 'Appeal decided.'}
    if decision == 'Upheld':
        db.execute("UPDATE evaluations SET status='Published',updated_at=? WHERE id=?", (now, ev['id']))
    else:
        db.execute("UPDATE evaluations SET status='Under reevaluation',updated_at=? WHERE id=?", (now, ev['id']))
        version = one(db, 'SELECT MAX(version) AS v FROM evaluations WHERE employee_id=? AND period_id=?', (ev['employee_id'], ev['period_id']))['v'] + 1
        new_id = insert(db, 'evaluations', dict(employee_id=ev['employee_id'], period_id=ev['period_id'], evaluator_id=ev['evaluator_id'], version=version, parent_id=ev['id'], summary=ev['summary'], strengths=ev['strengths'], development_areas=ev['development_areas']))
        notify(db, ev['evaluator_id'], 'Reevaluation ordered', f'Prepare version {version} of evaluation #{ev["id"]}. The original remains on record.')
        result['reevaluation_id'] = new_id
    notify(db, ev['employee_id'], 'Appeal decided', decision)
    _audit(db, u, ev['id'], 'Appeal decided', {'appeal_status': 'Submitted'}, {'appeal_status': decision, **({'reevaluation_id': result['reevaluation_id']} if 'reevaluation_id' in result else {})}, reason)
    return result


def evaluation_overview(db, u):
    """Counts for dashboards and automation; scoped to what the user may see."""
    data = list_evaluations(db, u)
    counts = {}
    for ev in data:
        counts[ev['status']] = counts.get(ev['status'], 0) + 1
    awaiting_me = [e['id'] for e in data if e['can']['approve'] or e['can']['publish']]
    appeals = [e['appeal']['id'] for e in data if e.get('appeal') and e['can']['decide_appeal']]
    return {'counts': counts, 'awaiting_my_review': awaiting_me, 'appeals_awaiting_me': appeals,
            'distribution': _distribution([e['weighted_score'] for e in data if e['status'] in ('Published', 'Under appeal') and e['weighted_score'] is not None])}


def _distribution(scores):
    bands = [('0-49', 0, 50), ('50-69', 50, 70), ('70-84', 70, 85), ('85-100', 85, 101)]
    return [{'band': label, 'count': sum(lo <= s < hi for s in scores)} for label, lo, hi in bands]


def route(db, u, method, parts, p, query):
    """/api/evaluations[...]"""
    if len(parts) == 1:
        if method == 'GET':
            return list_evaluations(db, u, query)
        if method == 'POST':
            return create_evaluation(db, u, p)
    if len(parts) == 2 and parts[1] == 'overview' and method == 'GET':
        return evaluation_overview(db, u)
    if len(parts) >= 2 and parts[1] == 'appeals' and len(parts) == 4 and parts[3] == 'decision' and method == 'POST':
        return decide_appeal(db, u, int(parts[2]), p)
    if len(parts) >= 2 and parts[1].isdigit():
        ident = int(parts[1])
        if len(parts) == 2:
            if method == 'GET':
                return get_evaluation(db, u, ident)
            if method == 'PATCH':
                return update_evaluation(db, u, ident, p)
        if len(parts) == 3 and method == 'POST':
            action = parts[2]
            if action == 'submit':
                return submit_evaluation(db, u, ident)
            if action == 'review':
                return review_evaluation(db, u, ident, p)
            if action == 'publish':
                return publish_evaluation(db, u, ident, p)
            if action == 'appeal':
                return appeal_evaluation(db, u, ident, p)
    raise Problem('Endpoint not found.', 404)
