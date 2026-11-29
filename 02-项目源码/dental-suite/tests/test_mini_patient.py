import json

import pytest
from fastapi.testclient import TestClient

from suite.core import add, js


def guard(h, expires='2026-11-07', active=1):
    with h.db.connect(True) as c:
        return add(c, 'guardian', account_id=11, patient_id=2, relationship='监护人',
                   proof='隔离测试核实依据', expires_on=expires, active=active, approved_by=2)


def published(h, patient_id=1):
    return h.cmd('doctor_lin', 'plan.publish', {
        'patient_id': patient_id, 'clinic_id': 1, 'title': '患者端确认测试方案', 'goal': '分阶段复诊',
        'explanation': '患者可见说明', 'stages': [{'title': '复诊检查', 'due_date': '2026-11-10',
        'items': [{'service_id': 1, 'quantity_milli': 1000, 'tooth': '全口'}]}]})


def test_home_requires_patient_session_and_positive_context(h):
    assert TestClient(h.app).get('/api/mini/home').status_code == 401
    for who in ['admin', 'frontdesk', 'doctor_lin', 'finance']:
        h.get(who, '/mini/home', 403)
    h.get('patient_lin', '/mini/home?patient_id=-1', 400)
    h.get('patient_lin', '/mini/home?patient_id=2', 404)
    h.get('patient_lin', '/mini/home?patient_id=999999', 404)
    data = h.get('patient_lin', '/mini/home')
    assert data['selected_patient_id'] == data['patient']['id'] == 1
    assert data['patients'] == [{'id': 1, 'number': 'PX-00001', 'name': '林晓',
                               'birth_date': '1991-06-12', 'is_self': True,
                               'relationship': '本人', 'expires_on': None}]
    assert data['patient']['clinic_ids'] == [1]
    assert all(x['patient_id'] == 1 for kind in data['counts'] for x in data[kind])
    assert all(set(x) == {'type', 'id', 'title', 'date', 'status'} for x in data['reminders'])
    assert data['next_appointment']['patient_id'] == 1
    assert data['next_appointment']['clinic_address']
    assert all(x['clinic_name'] for x in data['invoices'])
    assert h.get('patient_lin', '/mini/detail/visit/1')['now'] == data['now']


def test_guardian_can_switch_without_mixing_context_and_revocation_takes_effect(h):
    gid = guard(h)
    data = h.get('patient_lin', '/mini/home?patient_id=2')
    assert data['selected_patient_id'] == 2
    assert {x['id'] for x in data['patients']} == {1, 2}
    assert data['patient']['allergies'][0]['name'].startswith('乳胶')
    assert all(x['patient_id'] == 2 for kind in data['counts'] for x in data[kind])
    h.get('patient_lin', '/mini/detail/plan/2', 404)
    assert h.get('patient_lin', '/mini/detail/plan/2?patient_id=2')['patient_id'] == 2
    h.get('patient_lin', '/mini/detail/plan/1?patient_id=2', 404)
    h.sql('UPDATE guardian SET active=0 WHERE id=?', (gid,))
    h.get('patient_lin', '/mini/home?patient_id=2', 404)
    h.get('patient_lin', '/mini/detail/plan/2?patient_id=2', 404)
    assert len(h.get('patient_lin', '/mini/home')['patients']) == 1


def test_expired_guardian_never_appears_or_grants_detail_access(h):
    guard(h, expires='2026-11-06')
    assert [x['id'] for x in h.get('patient_lin', '/mini/home')['patients']] == [1]
    h.get('patient_lin', '/mini/home?patient_id=2', 404)
    h.get('patient_lin', '/mini/detail/invoice/2?patient_id=2', 404)


def test_financial_totals_cover_all_pages_and_one_selected_patient(h):
    baseline = h.get('patient_lin', '/mini/home')
    guard(h)
    with h.db.connect(True) as c:
        payment_ids = [add(c, 'payment', patient_id=1, clinic_id=1, kind='deposit',
                           amount_cents=100, method='现金', reference=f'MINI-{n}', status='verified',
                           actor_id=2, verified_by=5, happened_at='2026-11-07 10:00:00') for n in range(101)]
        add(c, 'payment', patient_id=1, clinic_id=1, kind='deposit', amount_cents=999999,
            method='现金', reference='MINI-PENDING', status='pending', actor_id=2,
            happened_at='2026-11-07 10:00:00')
        add(c, 'payment', patient_id=2, clinic_id=1, kind='deposit', amount_cents=888888,
            method='现金', reference='MINI-FAMILY', status='verified', actor_id=2, verified_by=5,
            happened_at='2026-11-07 10:00:00')
        for status, amount in [('approved', 40), ('verified', 30)]:
            add(c, 'refund', payment_id=payment_ids[0], amount_cents=amount, reason='测试退款',
                requested_by=2, approved_by=5, status=status, at='2026-11-07 10:00:00')
        for n in range(101):
            vid = add(c, 'visit', patient_id=1, doctor_id=1, clinic_id=1,
                      arrived_at='2026-11-06 10:00:00', confirmed_at='2026-11-06 11:00:00',
                      ended_at='2026-11-06 11:00:00', status='confirmed', revision=1)
            iid = add(c, 'invoice', number=f'MINI-INV-{n}', visit_id=vid,
                      first_issued_at='2026-11-06 11:00:00')
            add(c, 'invoice_version', invoice_id=iid, number=1, clinical_revision=1,
                total_cents=300, lines=js([]), reason='测试已出具账单', actor_id=2,
                at='2026-11-06 11:00:00')
    data = h.get('patient_lin', '/mini/home')
    assert data['wallet_cents'] == baseline['wallet_cents'] + 10100 - 70
    assert data['due_cents'] == baseline['due_cents'] + 30300
    assert data['counts']['invoices'] == baseline['counts']['invoices'] + 101
    assert data['counts']['payments'] == baseline['counts']['payments'] + 102
    own = data['wallet_cents']
    assert h.get('patient_lin', '/mini/home?patient_id=2')['wallet_cents'] >= 888888
    assert h.get('patient_lin', '/mini/home?patient_id=1')['wallet_cents'] == own


def test_clinical_drafts_and_internal_metadata_are_not_exposed(h):
    secret = '仅内部使用的临床备注和管理备注'
    h.sql('UPDATE visit SET note=? WHERE patient_id=1', (secret,))
    h.sql('UPDATE task SET result=? WHERE patient_id=1', (secret,))
    h.sql('UPDATE plan_version SET reason=? WHERE plan_id=1', (secret,))
    with h.db.connect(True) as c:
        previous = dict(c.execute('SELECT * FROM invoice_version WHERE invoice_id=1 AND number=1').fetchone())
        add(c, 'invoice_version', **{**{k: v for k, v in previous.items() if k != 'id'}, 'number': 2, 'reason': secret})
        c.execute('UPDATE invoice SET current_version=2 WHERE id=1')
        vid = add(c, 'visit', patient_id=1, doctor_id=1, clinic_id=1, arrived_at='2026-11-07 11:00:00',
                  status='active', note=secret, guidance=secret)
        add(c, 'draft', visit_id=vid, items=js([]), note=secret, guidance=secret, version=1)
        draft = add(c, 'plan', patient_id=1, doctor_id=1, clinic_id=1,
                    title=secret, status='draft', created_at='2026-11-07 11:00:00')
        add(c, 'plan_version', plan_id=draft, number=1, goal=secret, expires_on='2026-11-20',
            quote_cents=50000, created_at='2026-11-07 11:00:00')
    home = h.get('patient_lin', '/mini/home')
    assert vid not in [v['id'] for v in home['visits']]
    assert draft not in [p['id'] for p in home['plans']]
    h.get('patient_lin', f'/mini/detail/visit/{vid}', 404)
    h.get('patient_lin', f'/mini/detail/plan/{draft}', 404)
    assert secret not in json.dumps(home, ensure_ascii=False)
    for kind in ['plan', 'visit', 'invoice']:
        data = h.get('patient_lin', f'/mini/detail/{kind}/1')
        assert secret not in json.dumps(data, ensure_ascii=False)
        assert not {'note', 'draft', 'history', 'events', 'actor_id', 'approved_by'} & data.keys()
    h.get('patient_lin', '/mini/detail/visit/2', 404)
    h.get('patient_lin', '/mini/detail/visit/1?patient_id=-1', 400)
    h.get('patient_lin', '/mini/detail/account/1', 404)
    h.get('frontdesk', '/mini/detail/visit/1', 403)


def test_patient_visible_contacts_and_service_request_lifecycle(h):
    task = next(x for x in h.get('patient_lin', '/mini/home')['tasks'] if x['kind'] == 'followup')
    with h.db.connect(True) as c:
        add(c, 'contact', task_id=task['id'], actor_id=9, outcome='contacted',
            note='仅员工可见', public=0, at='2026-11-07 10:30:00')
        add(c, 'contact', task_id=task['id'], actor_id=9, outcome='contacted',
            note='门诊公开回复', public=1, at='2026-11-07 10:31:00')
    h.cmd('patient_lin', 'task.feedback', {'id': task['id'], 'note': '患者反馈需要回电'})
    contacts = h.get('patient_lin', f"/mini/detail/task/{task['id']}")['contacts']
    assert {x['note'] for x in contacts} == {'门诊公开回复', '患者反馈需要回电'}
    assert next(x for x in contacts if x['note'] == '患者反馈需要回电')['is_self']
    complaint = h.cmd('patient_lin', 'complaint.create', {
        'patient_id': 1, 'clinic_id': 1, 'category': '服务', 'content': '申请调整预约时间'})
    data = h.get('patient_lin', f"/mini/detail/complaint/{complaint['id']}")
    assert data['content'] == '申请调整预约时间' and data['due_date'] == '2026-11-10'
    assert 'owner_id' not in data and 'actor_id' not in data
    h.cmd('admin', 'complaint.resolve', {'id': complaint['id'], 'version': 1,
          'status': 'review', 'result': '已收到诉求，门诊将联系核实'})
    data = h.get('patient_lin', f"/mini/detail/complaint/{complaint['id']}")
    assert data['status'] == 'review' and data['result'].startswith('已收到诉求')


@pytest.mark.parametrize('decision', ['accepted', 'deferred', 'rejected'])
def test_mini_consent_is_patient_only_and_preserves_real_decisions(h, decision):
    plan = published(h)
    data = {'id': plan['id'], 'version': 1, 'plan_version_id': plan['plan_version_id'],
            'decision': decision, 'method': '微信小程序确认', 'reference': '患者阅读后确认'}
    h.cmd('frontdesk', 'plan.decide', data, 400)
    h.cmd('patient_chen', 'plan.decide', data, 404)
    h.cmd('patient_lin', 'plan.decide', {**data, 'method': '现场见证'}, 400)
    assert h.cmd('patient_lin', 'plan.decide', data)['decision'] == decision
    detail = h.get('patient_lin', f"/mini/detail/plan/{plan['id']}")
    assert detail['consents'][0]['method'] == '微信小程序确认'
    assert detail['consents'][0]['decision'] == decision
    assert detail['status'] == {'accepted': 'active', 'deferred': 'awaiting', 'rejected': 'declined'}[decision]


def test_mini_consent_expiry_and_csrf_are_enforced(h):
    plan = published(h)
    data = {'id': plan['id'], 'version': 1, 'plan_version_id': plan['plan_version_id'],
            'decision': 'accepted', 'method': '微信小程序确认', 'reference': '阅读确认'}
    client = h.as_user('patient_lin')
    csrf = client.headers.pop('X-CSRF-Token')
    try:
        assert client.post('/api/commands/plan.decide', json={'key': 'mini-no-csrf-01', 'data': data}).status_code == 403
    finally:
        client.headers['X-CSRF-Token'] = csrf
    h.sql('UPDATE plan_version SET expires_on=? WHERE id=?', ('2026-11-06', plan['plan_version_id']))
    h.cmd('patient_lin', 'plan.decide', data, 409)
    reminder = next(x for x in h.get('patient_lin', '/mini/home')['reminders'] if x['type'] == 'plan' and x['id'] == plan['id'])
    assert reminder['status'] == 'expired'


def test_appointments_history_filter_is_applied_before_paging(h):
    with h.db.connect(True) as c:
        original = dict(c.execute('SELECT * FROM appointment WHERE id=1').fetchone())
        for n in range(25):
            values = {k: v for k, v in original.items() if k != 'id'}
            values.update(number=f'MINI-HISTORY-{n}', status='cancelled_patient',
                          starts=f'2026-11-{10 + n // 15:02d} {9 + n % 15:02d}:00:00',
                          ends=f'2026-11-{10 + n // 15:02d} {9 + n % 15:02d}:30:00',
                          occupied_until=f'2026-11-{10 + n // 15:02d} {9 + n % 15:02d}:30:00')
            add(c, 'appointment', **values)
        values = {k: v for k, v in original.items() if k != 'id'}
        values.update(number='MINI-ARRIVED-OLD', status='arrived')
        arrived = add(c, 'appointment', **values)
    first = h.get('patient_lin', '/mini/appointments?status=history')
    second = h.get('patient_lin', '/mini/appointments?status=history&page=2')
    assert first['total'] == second['total'] == 26
    assert len(first['items']) == 20 and len(second['items']) == 6
    assert not {x['id'] for x in first['items']} & {x['id'] for x in second['items']}
    assert arrived not in {x['id'] for x in first['items'] + second['items']}
    assert h.get('patient_lin', '/mini/home')['next_appointment']['id'] == arrived
    assert all(x['status'] == 'requested' for x in h.get('patient_lin', '/mini/appointments?status=requested')['items'])
    h.get('patient_lin', '/mini/appointments?status=invalid', 400)
    h.get('patient_lin', '/mini/appointments?patient_id=2', 404)


def test_patient_clinical_followup_reuses_open_task_and_requires_original_doctor(h):
    existing = next(x for x in h.get('patient_lin', '/mini/home')['tasks'] if x['kind'] == 'followup' and x['visit_id'] == 1)
    result = h.cmd('patient_lin', 'patient.followup', {'visit_id': 1, 'note': '希望原负责医生核实诊后情况'}, key='mini-followup-idempotent')
    assert result['id'] == existing['id']
    audit_row = h.sql("SELECT entity_type,entity_id FROM audit WHERE action='patient.followup' ORDER BY id DESC LIMIT 1")[0]
    assert audit_row[0] == 'task' and audit_row[1] == str(result['id'])
    task = h.one('task', result['id'])
    assert task['status'] == 'needs_doctor' and task['doctor_id'] == 1 and task['owner_id'] == 3
    assert task['version'] == existing['version'] + 1
    replay = h.cmd('patient_lin', 'patient.followup', {'visit_id': 1, 'note': '希望原负责医生核实诊后情况'}, key='mini-followup-idempotent')
    assert replay['id'] == result['id'] and replay['replayed']
    contacts = h.get('patient_lin', f"/mini/detail/task/{result['id']}")['contacts']
    assert len(contacts) == 1 and contacts[0]['note'] == '希望原负责医生核实诊后情况'
    for outcome in ['good', 'resolve', 'terminate']:
        h.cmd('frontdesk', 'task.contact', {'id': task['id'], 'version': task['version'],
              'outcome': outcome, 'note': '前台不能代替医生结案', 'public': True}, 403)
    h.cmd('doctor_xu', 'task.contact', {'id': task['id'], 'version': task['version'],
          'outcome': 'resolve', 'note': '非负责医生不能结案', 'public': True}, 404)
    second = h.cmd('patient_lin', 'patient.followup', {'visit_id': 1, 'note': '补充新的情况'})
    assert second['id'] == task['id']
    current = h.one('task', task['id'])
    h.cmd('doctor_lin', 'task.contact', {'id': task['id'], 'version': current['version'],
          'outcome': 'resolve', 'note': '已核实反馈并联系患者安排复查', 'public': True})
    assert h.one('task', task['id'])['status'] == 'closed'


def test_new_patient_followup_preserves_closed_history_and_uses_new_event(h):
    original = next(x for x in h.get('patient_lin', '/mini/home')['tasks'] if x['kind'] == 'followup' and x['visit_id'] == 1)
    h.cmd('followup', 'task.contact', {'id': original['id'], 'version': original['version'],
          'outcome': 'good', 'note': '此前随访已完成', 'public': True})
    closed_before = h.one('task', original['id'])
    created = h.cmd('patient_lin', 'patient.followup', {'visit_id': 1, 'note': '原随访结束后出现新的情况'})
    assert created['id'] != original['id']
    first = h.one('task', created['id'])
    assert first['source_type'] == 'patient_followup' and first['visit_id'] == 1
    assert first['status'] == 'needs_doctor' and first['owner_id'] == 3
    assert h.one('task', original['id']) == closed_before
    h.cmd('doctor_lin', 'task.contact', {'id': first['id'], 'version': first['version'],
          'outcome': 'resolve', 'note': '本次反馈已核实', 'public': True})
    closed_first = h.one('task', first['id'])
    another = h.cmd('patient_lin', 'patient.followup', {'visit_id': 1, 'note': '另一次新的反馈'})
    second = h.one('task', another['id'])
    assert second['id'] != first['id'] and second['source_id'] != first['source_id']
    assert h.one('task', first['id']) == closed_first
    assert h.one('task', original['id']) == closed_before


def test_patient_followup_enforces_patient_scope_confirmation_and_guardian_expiry(h):
    h.cmd('patient_chen', 'patient.followup', {'visit_id': 1, 'note': '跨患者'}, 404)
    h.cmd('frontdesk', 'patient.followup', {'visit_id': 1, 'note': '前台冒充患者'}, 403)
    with h.db.connect(True) as c:
        unconfirmed = add(c, 'visit', patient_id=1, doctor_id=1, clinic_id=1, arrived_at='2026-11-07 11:00:00')
    h.cmd('patient_lin', 'patient.followup', {'visit_id': unconfirmed, 'note': '尚未确认'}, 409)
    guardian = guard(h)
    result = h.cmd('patient_lin', 'patient.followup', {'visit_id': 2, 'note': '授权监护人反馈'})
    task = h.one('task', result['id'])
    assert task['patient_id'] == 2 and task['doctor_id'] == 2 and task['owner_id'] == 4
    h.sql('UPDATE guardian SET expires_on=? WHERE id=?', ('2026-11-06', guardian))
    h.cmd('patient_lin', 'patient.followup', {'visit_id': 2, 'note': '授权已过期'}, 404)


@pytest.mark.parametrize('sql', [
    'UPDATE account SET enabled=0 WHERE id=3',
    "UPDATE account SET roles='[\"front\"]' WHERE id=3",
    "UPDATE account SET clinic_ids='[3]' WHERE id=3",
    'UPDATE doctor SET active=0 WHERE id=1',
])
def test_patient_followup_does_not_route_to_unavailable_original_doctor(h, sql):
    before = h.sql('SELECT COUNT(*) FROM contact')[0][0]
    h.sql(sql)
    error = h.cmd('patient_lin', 'patient.followup', {'visit_id': 1, 'note': '需要诊后联系'}, 409)
    assert '人工交接' in error['detail']
    assert h.sql('SELECT COUNT(*) FROM contact')[0][0] == before
