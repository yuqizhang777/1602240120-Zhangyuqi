"""Read models for the patient mini program, scoped to one care recipient."""
import json

from .core import Error, one, rows, patient_access, visit_access, command, add, version
from .queries import list_data, permitted_patients, detail


def project(record, fields):
    return {key: record[key] for key in fields.split() if key in record}


def all_records(c, u, cfg, kind, patient_id=0):
    """Financial totals must not silently stop at the first list page."""
    first = list_data(c, u, cfg, kind, patient_id=patient_id, size=100)
    result = first['items']
    for page in range(2, (first['total'] + 99) // 100 + 1):
        result.extend(list_data(c, u, cfg, kind, patient_id=patient_id, size=100, page=page)['items'])
    return result


FIELDS = {
    'appointments': 'id number patient_id doctor_id clinic_id room_id service_id stage_id starts ends status reason channel notice arrived_at version doctor_name clinic_name room_name',
    'plans': 'id patient_id doctor_id clinic_id title status current_version version created_at doctor_name clinic_name quote_cents version_status stage_count done_count',
    'tasks': 'id kind patient_id clinic_id doctor_id stage_id visit_id title due_date status version created_at closed_at doctor_name',
    'invoices': 'id number visit_id patient_id clinic_id doctor_id ended_at first_issued_at current_version version doctor_name total_cents allocated_cents due_cents overpaid_cents needs_reissue',
    'payments': 'id patient_id clinic_id invoice_id kind amount_cents method reference status happened_at verified_at available_cents',
    'refunds': 'id patient_id clinic_id payment_id invoice_id amount_cents reason status at executed_at reference original_reference version',
    'visits': 'id appointment_id patient_id doctor_id clinic_id stage_id arrived_at started_at ended_at confirmed_at status revision version doctor_name clinic_name',
    'complaints': 'id patient_id clinic_id visit_id category content due_date status result version at',
}


def selected_patient(c, u, cfg, patient_id):
    if u['role'] != 'patient':
        raise Error('患者小程序仅供患者账号使用。', 403)
    if patient_id < 0:
        raise Error('就诊人编号不能为负数。')
    permitted = permitted_patients(c, u, cfg)
    selected = patient_id or u['patient_id'] or (permitted[0] if permitted else 0)
    return patient_access(c, u, selected, cfg)


def appointments(c, u, cfg, patient_id=0, page=1, status=''):
    patient = selected_patient(c, u, cfg, patient_id)
    if status not in ['', 'requested', 'confirmed', 'history']:
        raise Error('预约筛选状态无效。')
    items = [project(x, FIELDS['appointments']) for x in all_records(c, u, cfg, 'appointments', patient['id'])]
    if status == 'history':
        terminal = {'completed', 'cancelled_patient', 'cancelled_clinic', 'rescheduled', 'missed', 'declined'}
        items = [x for x in items if x['status'] in terminal or (x['status'] != 'arrived' and x['ends'] <= cfg.stamp())]
    elif status:
        items = [x for x in items if x['status'] == status]
    items.sort(key=lambda x: (x['starts'], x['id']), reverse=status in ['', 'history'])
    total = len(items)
    page = min(max(page, 1), max(1, (total + 19) // 20))
    return {'items': items[(page - 1) * 20:page * 20], 'total': total, 'page': page, 'size': 20}


def patient_detail(c, u, cfg, kind, record_id, patient_id=0):
    patient = selected_patient(c, u, cfg, patient_id)
    if kind not in ['appointment', 'plan', 'visit', 'invoice', 'task', 'complaint'] or record_id < 1:
        raise Error('记录不存在，或当前账号无权访问。', 404)
    raw = one(c, 'SELECT * FROM complaint WHERE id=?', (record_id,)) if kind == 'complaint' else detail(c, u, cfg, kind, record_id)
    if raw['patient_id'] != patient['id']:
        raise Error('该记录不属于当前选择的就诊人。', 404)
    result = project(raw, FIELDS[kind + 's'])
    result['now'] = cfg.stamp()
    result['patient_name'] = patient['name']
    if raw.get('doctor_id'):
        result['doctor_name'] = one(c, 'SELECT name FROM doctor WHERE id=?', (raw['doctor_id'],))['name']
    if raw.get('clinic_id'):
        clinic = one(c, 'SELECT name,address,phone FROM clinic WHERE id=?', (raw['clinic_id'],))
        result.update(clinic_name=clinic['name'], clinic_address=clinic['address'], clinic_phone=clinic['phone'])
    if kind == 'appointment':
        result['service_name'] = one(c, 'SELECT name FROM service WHERE id=?', (raw['service_id'],))['name']
        result['events'] = [project(e, 'id action at') for e in raw['events']]
        result['reschedule_links'] = []
        for relation, related in [('previous', one(c,'SELECT id,number,patient_id,starts,status FROM appointment WHERE id=?',(raw.get('replaces'),),False)),
                                  ('next', one(c,'SELECT id,number,patient_id,starts,status FROM appointment WHERE replaces=?',(raw['id'],),False))]:
            if related and related['patient_id']==patient['id']:
                result['reschedule_links'].append({**project(related,'id number starts status'),'relation':relation})
    elif kind == 'plan':
        if raw['status'] == 'draft':
            raise Error('该方案尚未发布。', 404)
        version_fields = 'id number goal explanation expires_on status quote_cents created_at'
        result['versions'] = [project(v, version_fields) for v in raw['versions']]
        result['current'] = project(raw['current'], version_fields)
        result.update(quote_cents=raw['current']['quote_cents'], version_status=raw['current']['status'],
                      plan_version_id=raw['current']['id'], expires_on=raw['current']['expires_on'],
                      stage_count=len(raw['stages']), done_count=sum(s['status'] == 'done' for s in raw['stages']))
        result['alternative_group'] = raw['alternative_group']
        result['consents'] = [project(x, 'id plan_version_id decision method reference at') for x in raw['consents'] if x['actor_id'] == u['id']]
        result['stages'] = []
        for stage in raw['stages']:
            public = project(stage, 'id plan_id version_id position title doctor_id clinic_id due_date status needs_lab completed_at version doctor_name clinic_name')
            public['items'] = [project(x, 'id service_id tooth quantity_milli unit_cents label unit performed_milli') for x in stage['items']]
            public['appointment'] = stage['appointment']
            public['lab'] = stage['lab']
            result['stages'].append(public)
    elif kind == 'visit':
        if not raw['confirmed_at']:
            raise Error('该就诊记录尚未由医生确认。', 404)
        result['guidance'] = raw['guidance']
        result['items'] = [project(x, 'id service_id tooth quantity_milli unit_cents label unit total_cents at') for x in raw['items']]
        result['invoice'] = raw['invoice']
        result['allergies'] = [project(x, 'name source') for x in raw['allergies']]
    elif kind == 'invoice':
        result['versions'] = []
        for invoice_version in raw['versions']:
            public = project(invoice_version, 'id number clinical_revision total_cents at public_reason')
            public['public_reason'] = public.get('public_reason') or '此历史版本未单独登记公开说明，可向门诊申请费用核对。'
            public['lines'] = [project(x, 'id service_id tooth quantity_milli unit_cents label unit total_cents discount_cents net_cents') for x in invoice_version['lines']]
            result['versions'].append(public)
        result['current'] = next(x for x in result['versions'] if x['number'] == raw['current_version'])
        result['needs_reissue'] = raw['current']['clinical_revision'] != one(c, 'SELECT revision FROM visit WHERE id=?', (raw['visit_id'],))['revision']
        result['allocations'] = [project(x, 'id payment_id invoice_id amount_cents reverses at method reference kind') for x in raw['allocations']]
        result['payments'] = [project(x, FIELDS['payments']) for x in raw['payments']]
        result['refunds'] = [project(x, FIELDS['refunds']) for x in raw['refunds']]
        result['installments'] = [project(x, 'id number amount_cents due_date active covered_cents remaining_cents progress_status') for x in raw['installments']]
        result['installment_summary'] = raw['installment_summary']
        result['discounts'] = [project(x, 'id amount_cents at reversed_at') for x in raw['discounts']]
    elif kind == 'task':
        result['contacts'] = [{**project(x, 'id outcome note at public'), 'is_self': x['actor_id'] == u['id']} for x in raw['contacts']]
    elif kind == 'complaint':
        result['reply_unread'] = reply_unread(c,u,raw)
    return result


def reply_unread(c,u,complaint):
    if not complaint['result'].strip():return False
    receipt=one(c,"SELECT version FROM patient_read_receipt WHERE account_id=? AND patient_id=? AND kind='complaint' AND record_id=?",(u['id'],complaint['patient_id'],complaint['id']),False)
    return not receipt or receipt['version']<complaint['version']


@command('patient.notice_read','patient','patient_id,id,version')
def notice_read(c,u,d,cfg):
    patient=selected_patient(c,u,cfg,d.i('patient_id'))
    item=one(c,'SELECT * FROM complaint WHERE id=?',(d.i('id'),))
    if item['patient_id']!=patient['id']:raise Error('该答复不属于当前选择的就诊人。',404)
    version(item,d.i('version'))
    if not item['result'].strip():raise Error('该服务事项尚无公开答复。',409)
    c.execute("INSERT INTO patient_read_receipt VALUES(?,?,'complaint',?,?,?) ON CONFLICT(account_id,patient_id,kind,record_id) DO UPDATE SET version=MAX(version,excluded.version),read_at=excluded.read_at",(u['id'],patient['id'],item['id'],item['version'],cfg.stamp()))
    return {'id':item['id'],'version':item['version']}


def home(c, u, cfg, patient_id=0):
    if u['role'] != 'patient':
        raise Error('患者小程序仅供患者账号使用。', 403)
    if patient_id < 0:
        raise Error('就诊人编号不能为负数。')

    patients = []
    for pid in permitted_patients(c, u, cfg):
        p = patient_access(c, u, pid, cfg)
        if any(x['id'] == p['id'] for x in patients):
            continue
        is_self = p['id'] == u['patient_id']
        guardian = None if is_self else one(c, 'SELECT relationship,expires_on FROM guardian WHERE account_id=? AND patient_id=? AND active=1 AND expires_on>=? ORDER BY expires_on DESC LIMIT 1', (u['id'], p['id'], cfg.today()))
        patients.append({**project(p, 'id number name birth_date'), 'is_self': is_self,
                         'relationship': '本人' if is_self else guardian['relationship'],
                         'expires_on': None if is_self else guardian['expires_on']})
    patients.sort(key=lambda x: (not x['is_self'], x['id']))
    selected = patient_id or u['patient_id'] or (patients[0]['id'] if patients else 0)
    patient = patient_access(c, u, selected, cfg)
    selected = patient['id']
    patient = project(patient, 'id number name birth_date phone address email emergency_name emergency_phone allergy_status allergy_verified_at version')
    patient['allergies'] = rows(c, 'SELECT name,source FROM allergy WHERE patient_id=? AND active=1 ORDER BY id', (selected,))
    patient['clinic_ids'] = [r['clinic_id'] for r in rows(c, 'SELECT clinic_id FROM patient_clinic WHERE patient_id=? ORDER BY clinic_id', (selected,))]

    data = {kind: [project(x, fields) for x in all_records(c, u, cfg, kind, selected)]
            for kind, fields in FIELDS.items()}
    data['visits'] = [v for v in data['visits'] if v['confirmed_at']]
    data['plans'] = [p for p in data['plans'] if p['status'] != 'draft']
    for plan in data['plans']:
        current = one(c, 'SELECT id,expires_on FROM plan_version WHERE plan_id=? AND number=?', (plan['id'], plan['current_version']))
        plan.update(plan_version_id=current['id'], expires_on=current['expires_on'])
    clinics = {x['id']: x for x in rows(c, 'SELECT id,name,address,phone FROM clinic')}
    for invoice in data['invoices']:
        invoice['clinic_name'] = clinics.get(invoice['clinic_id'], {}).get('name', '')
    for appointment in data['appointments']:
        clinic = clinics.get(appointment['clinic_id'], {})
        appointment.update(clinic_address=clinic.get('address', ''), clinic_phone=clinic.get('phone', ''))
    upcoming = sorted((a for a in data['appointments'] if a['status'] == 'arrived' or (a['status'] in ['requested', 'confirmed'] and a['ends'] > cfg.stamp())), key=lambda a: (a['starts'], a['id']))

    reminders = []
    def remind(kind, record, title, date_value, status=None):
        reminders.append({'type': kind, 'id': record['id'], 'title': title, 'date': date_value, 'status': status or record.get('status', '')})
    for a in upcoming:
        remind('appointment', a, ('预约申请待确认' if a['status'] == 'requested' else '就诊安排') + ' · ' + a['clinic_name'], a['starts'])
    for p in data['plans']:
        if p['status'] == 'awaiting' and p['version_status'] == 'published':
            expired = p['expires_on'] < cfg.today()
            remind('plan', p, ('方案已过期，请联系门诊' if expired else '方案待您确认') + ' · ' + p['title'], p['expires_on'], 'expired' if expired else p['status'])
    for t in data['tasks']:
        if t['status'] not in ['closed', 'terminated']:
            remind('task', t, t['title'], t['due_date'])
    for i in data['invoices']:
        if i['due_cents']:
            remind('invoice', i, '待结算账单 · ' + i['number'], i['first_issued_at'], 'unpaid')
    for complaint in data['complaints']:
        complaint['reply_unread']=reply_unread(c,u,complaint)
        if complaint['reply_unread']:
            remind('complaint',complaint,'门诊有新答复 · '+complaint['category'],complaint['due_date'],'reply_unread')
        elif complaint['status'] != 'closed':
            remind('complaint', complaint, '服务申请处理中 · ' + complaint['category'], complaint['due_date'])
    for refund in data['refunds']:
        if refund['status'] in ['pending', 'approved', 'failed']:
            remind('refund', refund, '退款办理进度', refund['at'])
    reminders.sort(key=lambda x: (x['date'] or '', x['type'], x['id']))
    return {'now': cfg.stamp(), 'selected_patient_id': selected, 'patient': patient,
            'patients': patients, 'next_appointment': upcoming[0] if upcoming else None,
            **data, 'counts': {kind: len(value) for kind, value in data.items()},
            'wallet_cents': sum(p['available_cents'] for p in data['payments']),
            'due_cents': sum(i['due_cents'] for i in data['invoices']),
            'reminders': reminders}


@command('patient.followup', 'patient', 'visit_id,note')
def followup(c, u, d, cfg):
    """Send patient-reported clinical concerns to the original treating doctor."""
    visit = visit_access(c, u, d.i('visit_id'), cfg)
    if not visit['confirmed_at']:
        raise Error('就诊尚未由医生确认，请联系门诊核实后再提交诊后反馈。', 409)
    note = d.s('note')
    doctor = one(c, 'SELECT a.id,a.roles,a.clinic_ids,d.active FROM account a JOIN doctor d ON d.id=a.doctor_id WHERE a.doctor_id=? AND a.enabled=1', (visit['doctor_id'],), False)
    if not doctor or not doctor['active'] or 'doctor' not in json.loads(doctor['roles']) or visit['clinic_id'] not in json.loads(doctor['clinic_ids']):
        raise Error('原负责医生暂不可受理，请联系门诊完成人工交接后再提交。', 409)
    current = one(c, "SELECT * FROM task WHERE kind='followup' AND visit_id=? AND status NOT IN('closed','terminated') ORDER BY CASE WHEN status='needs_doctor' THEN 0 ELSE 1 END,id DESC LIMIT 1", (visit['id'],), False)
    if current:
        if current['patient_id'] != visit['patient_id'] or current['doctor_id'] != visit['doctor_id'] or current['clinic_id'] != visit['clinic_id']:
            raise Error('关联随访的负责范围已变化，请联系门诊核实交接。', 409)
        task_id = current['id']
        c.execute("UPDATE task SET status='needs_doctor',owner_id=?,due_date=MIN(due_date,?),version=version+1 WHERE id=?", (doctor['id'], cfg.today(), task_id))
    else:
        # Commands run under BEGIN IMMEDIATE: allocating a new event sequence is
        # atomic, and never reopens a closed historical visit-followup task.
        sequence = c.execute("SELECT COALESCE(MAX(source_id),0)+1 FROM task WHERE source_type='patient_followup'").fetchone()[0]
        task_id = add(c, 'task', kind='followup', patient_id=visit['patient_id'],
                      clinic_id=visit['clinic_id'], doctor_id=visit['doctor_id'],
                      stage_id=visit['stage_id'], visit_id=visit['id'],
                      source_type='patient_followup', source_id=sequence,
                      title='患者诊后反馈：请原负责医生核实', owner_id=doctor['id'],
                      due_date=cfg.today(), status='needs_doctor', created_at=cfg.stamp())
    add(c, 'contact', task_id=task_id, actor_id=u['id'], outcome='patient_feedback',
        note=note, public=1, at=cfg.stamp())
    return {'id': task_id}
