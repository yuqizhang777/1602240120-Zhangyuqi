const api = require('../../utils/api');
const fmt = require('../../utils/format');
const ui = require('../../utils/ui');

function positiveId(value) {
  const id = Number(value);
  return /^\d+$/.test(String(value || '')) && Number.isSafeInteger(id) && id > 0 ? id : 0;
}
function validDay(value) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value || '')) return false;
  const date = new Date(value + 'T00:00:00Z');
  return !Number.isNaN(date.getTime()) && date.toISOString().slice(0, 10) === value;
}
function chinaTimestamp(value) {
  return Date.parse(String(value || '').replace(' ', 'T') + '+08:00');
}
function dayChoices(today) {
  const result = [];
  const start = Date.parse(today + 'T00:00:00Z');
  for (let i = 0; i < 7; i++) {
    const date = new Date(start + i * 86400000);
    const day = date.toISOString().slice(0, 10);
    result.push({day, label: i === 0 ? '今天' : i === 1 ? '明天' : ['周日','周一','周二','周三','周四','周五','周六'][date.getUTCDay()], date: (date.getUTCMonth() + 1) + '/' + date.getUTCDate()});
  }
  return result;
}
function message(error) { return error && error.message ? error.message : '暂时无法读取，请稍后重试。'; }

Page({
  data: {
    loading: true, loadError: '', error: '', patient: null,
    clinics: [], doctors: [], services: [], clinicIndex: 0, doctorIndex: 0, serviceIndex: 0,
    clinic: null, doctor: null, service: null, today: '', day: '', dayText: '', days: [],
    stageLocked: false, stageTitle: '', planTitle: '', stageId: 0, existingAppointmentId: 0,
    slotsLoading: false, slotsLoaded: false, slotError: '', slotGroups: [], slotCount: 0,
    selectedStarts: '', selectedTime: '', selectedDayText: '', reason: '',
    submitting: false, pendingRetry: false, canSubmit: false, success: false, resultId: 0, submittedSummary: null
  },

  onLoad(options) {
    this._options = options || {};
    this._loadTicket = 0;
    this._slotTicket = 0;
    this._patientId = 0;
    this._alive = true;
    this._submitInFlight = false;
  },
  onShow() {
    this._alive = true;
    if ((this.data.success || this.data.pendingRetry) && this._patientId === api.patientId()) return;
    this.load();
  },
  onUnload() {
    this._alive = false;
    this._loadTicket++;
    this._slotTicket++;
  },
  onPullDownRefresh() {
    if (this._submitInFlight || this.data.success || this.data.pendingRetry) { wx.stopPullDownRefresh(); return; }
    this.load().finally(() => wx.stopPullDownRefresh());
  },

  async load() {
    if (this._submitInFlight || this.data.pendingRetry && this._patientId === api.patientId()) return;
    const ticket = ++this._loadTicket;
    this._slotTicket++;
    this.setData({loading: true, loadError: '', error: '', selectedStarts: '', selectedTime: '', canSubmit: false, slotsLoaded: false, slotGroups: [], slotCount: 0, slotError: '', existingAppointmentId: 0});
    try {
      const bootstrap = await api.ensure();
      const home = await api.home();
      if (!this._alive || ticket !== this._loadTicket) return;
      const patientId = Number(home.selected_patient_id);
      if (!patientId || patientId !== api.patientId() || !home.patient || Number(home.patient.id) !== patientId) throw new Error('就诊人信息已变化，请返回首页重新选择。');
      const changed = this._patientId && this._patientId !== patientId;
      this._patientId = patientId;
      if (changed) { this._retryData = null; this._retrySummary = null; this.setData({pendingRetry: false}); }
      this._receivedAt = Date.now();
      this._serverNow = chinaTimestamp(home.now || bootstrap.now);
      const today = String(home.now || bootstrap.now || '').slice(0, 10);
      if (!validDay(today) || !Number.isFinite(this._serverNow)) throw new Error('未能核实门诊服务时间，请稍后重新读取。');
      const clinics = (bootstrap.clinics || []).filter(x => x.active !== 0);
      const doctors = (bootstrap.doctors || []).filter(x => x.active !== 0).map(x => Object.assign({}, x, {pickerLabel: x.name + (x.title ? ' · ' + x.title : '')}));
      const services = (bootstrap.services || []).filter(x => x.active !== 0).map(x => Object.assign({}, x, {pickerLabel: x.name + ' · 约' + x.minutes + '分钟'}));
      if (!clinics.length || !doctors.length || !services.length) throw new Error('当前尚无可预约的门诊、医生或项目，请联系门诊。');
      let clinicIndex = changed ? 0 : Math.min(this.data.clinicIndex, clinics.length - 1);
      let doctorIndex = changed ? 0 : Math.min(this.data.doctorIndex, doctors.length - 1);
      let serviceIndex = changed ? 0 : Math.min(this.data.serviceIndex, services.length - 1);
      let day = !changed && validDay(this.data.day) && this.data.day >= today ? this.data.day : today;
      let reason = changed ? '' : this.data.reason;
      let stageTitle = '', planTitle = '', stageId = 0;
      const planId = positiveId(this._options.plan_id);
      const requestedStageId = positiveId(this._options.stage_id);
      const stageRequested = this._options.plan_id !== undefined || this._options.stage_id !== undefined;
      if (stageRequested) {
        if (!planId || !requestedStageId) throw new Error('请选择治疗方案中的具体阶段，再发起复诊申请。');
        const plan = await api.get('/api/mini/detail/plan/' + planId, {patient_id: patientId});
        if (!this._alive || ticket !== this._loadTicket || api.patientId() !== patientId) return;
        if (Number(plan.patient_id) !== patientId) throw new Error('该方案不属于当前就诊人，请返回治疗方案重新选择。');
        const stage = (plan.stages || []).find(x => Number(x.id) === requestedStageId);
        if (!stage || plan.status !== 'active' || !plan.current || plan.current.status !== 'accepted' || stage.status !== 'planned') throw new Error('该阶段当前不能申请预约，请先查看最新治疗方案。');
        if (stage.appointment && ['requested', 'confirmed', 'arrived'].includes(stage.appointment.status)) {
          this.setData({existingAppointmentId: Number(stage.appointment.id)});
          throw new Error('该阶段已有就诊安排，请查看原预约，避免重复申请。');
        }
        const firstItem = (stage.items || [])[0];
        clinicIndex = clinics.findIndex(x => Number(x.id) === Number(stage.clinic_id));
        doctorIndex = doctors.findIndex(x => Number(x.id) === Number(stage.doctor_id));
        serviceIndex = firstItem ? services.findIndex(x => Number(x.id) === Number(firstItem.service_id)) : -1;
        if (clinicIndex < 0 || doctorIndex < 0 || serviceIndex < 0) throw new Error('阶段对应的门诊、医生或项目已调整，请联系门诊核实。');
        stageId = requestedStageId;
        stageTitle = stage.title || '疗程复诊';
        planTitle = plan.title || '治疗方案';
        if (!this.data.day && validDay(stage.due_date) && stage.due_date >= today) day = stage.due_date;
        if (!reason) reason = stageTitle + '，申请安排复诊。';
      }
      if (!this._alive || ticket !== this._loadTicket || patientId !== api.patientId()) return;
      const service = services[serviceIndex];
      if (!Number.isInteger(Number(service.minutes)) || Number(service.minutes) < 5 || Number(service.minutes) > 240) throw new Error('项目预约时长尚未正确设置，请联系门诊。');
      this.setData({
        loading: false, patient: home.patient, clinics, doctors, services,
        clinicIndex, doctorIndex, serviceIndex, clinic: clinics[clinicIndex], doctor: doctors[doctorIndex], service,
        today, day, dayText: fmt.dayLabel(day), days: dayChoices(today), reason,
        stageLocked: stageRequested, stageId, stageTitle, planTitle,
        success: false, resultId: 0, submittedSummary: null
      });
      await this.loadSlots();
    } catch (error) {
      if (!this._alive || ticket !== this._loadTicket) return;
      this.setData({loading: false, canSubmit: false, slotsLoading: false, loadError: error.auth || error.stale ? '' : message(error)});
      ui.error(this, error);
    }
  },

  canEditSelection() { return !this._submitInFlight && !this.data.pendingRetry && !this.data.loading && !this.data.success && !this.data.stageLocked; },
  changeClinic(event) {
    if (!this.canEditSelection()) return;
    const index = Number(event.detail.value), clinic = this.data.clinics[index];
    if (!clinic) return;
    this.setData({clinicIndex: index, clinic, error: ''});
    this.loadSlots();
  },
  changeDoctor(event) {
    if (!this.canEditSelection()) return;
    const index = Number(event.detail.value), doctor = this.data.doctors[index];
    if (!doctor) return;
    this.setData({doctorIndex: index, doctor, error: ''});
    this.loadSlots();
  },
  changeService(event) {
    if (!this.canEditSelection()) return;
    const index = Number(event.detail.value), service = this.data.services[index];
    if (!service) return;
    this.setData({serviceIndex: index, service, error: ''});
    this.loadSlots();
  },
  changeDate(event) { this.selectDay(event.detail.value); },
  chooseDay(event) { this.selectDay(event.currentTarget.dataset.day); },
  selectDay(day) {
    if (this._submitInFlight || this.data.pendingRetry || this.data.loading || this.data.success) return;
    if (!validDay(day) || day < this.data.today) { ui.error(this, new Error('请选择今天或之后的有效日期。')); return; }
    this.setData({day, dayText: fmt.dayLabel(day), error: ''});
    this.loadSlots();
  },
  changeReason(event) {
    if (this._submitInFlight || this.data.pendingRetry) return;
    this.setData({reason: String(event.detail.value || '').slice(0, 500)});
    this.updateReady();
  },

  async loadSlots() {
    if (this._submitInFlight || this.data.pendingRetry || this.data.loading || this.data.loadError || this.data.success) return;
    const ticket = ++this._slotTicket;
    const patientId = this._patientId;
    const {clinic, doctor, service, day} = this.data;
    this.setData({slotsLoading: true, slotsLoaded: false, slotError: '', slotGroups: [], slotCount: 0, selectedStarts: '', selectedTime: '', canSubmit: false});
    try {
      if (!patientId || patientId !== api.patientId()) throw new Error('就诊人已切换，请返回首页重新选择。');
      if (!clinic || !doctor || !service || !validDay(day) || day < this.data.today) throw new Error('请先完整选择门诊、医生、项目和有效日期。');
      const rows = await api.get('/api/slots', {patient_id: patientId, doctor_id: doctor.id, clinic_id: clinic.id, service_id: service.id, day});
      if (!this._alive || ticket !== this._slotTicket || patientId !== api.patientId()) return;
      if (!Array.isArray(rows)) throw new Error('可预约时段读取异常，请重新查询。');
      const groups = [{key:'morning', title:'上午', items:[]}, {key:'afternoon', title:'下午', items:[]}, {key:'evening', title:'晚间', items:[]}];
      const seen = new Set();
      rows.forEach(slot => {
        if (!slot.starts || !slot.ends || slot.starts.slice(0, 10) !== day || seen.has(slot.starts)) return;
        if (!Number.isFinite(chinaTimestamp(slot.starts)) || chinaTimestamp(slot.starts) <= this.currentTime()) return;
        seen.add(slot.starts);
        const hour = Number(slot.starts.slice(11, 13));
        const group = groups[hour < 12 ? 0 : hour < 18 ? 1 : 2];
        group.items.push({starts: slot.starts, ends: slot.ends, time: slot.starts.slice(11, 16), endTime: slot.ends.slice(11, 16)});
      });
      groups.forEach(group => group.items.sort((a, b) => a.starts.localeCompare(b.starts)));
      this.setData({slotsLoading: false, slotsLoaded: true, slotGroups: groups.filter(group => group.items.length), slotCount: seen.size});
      this.updateReady();
    } catch (error) {
      if (!this._alive || ticket !== this._slotTicket) return;
      this.setData({slotsLoading: false, slotsLoaded: false, slotError: error.auth || error.stale ? '' : message(error), canSubmit: false});
      ui.error(this, error);
    }
  },
  currentTime() { return this._serverNow + (Date.now() - this._receivedAt); },
  chooseSlot(event) {
    if (this._submitInFlight || this.data.pendingRetry || this.data.slotsLoading || this.data.success) return;
    const starts = event.currentTarget.dataset.starts;
    const slot = this.data.slotGroups.reduce((all, group) => all.concat(group.items), []).find(item => item.starts === starts);
    if (!slot) return;
    if (chinaTimestamp(starts) <= this.currentTime()) { ui.error(this, new Error('该时段已经开始，请重新选择。')); this.loadSlots(); return; }
    this.setData({selectedStarts: starts, selectedTime: slot.time + '—' + slot.endTime, selectedDayText: fmt.dayLabel(this.data.day), error: ''});
    this.updateReady();
  },
  updateReady() {
    const ordinaryReady = !!this.data.selectedStarts && !!this.data.reason.trim() && !this.data.loading && !this.data.slotsLoading && !this.data.slotError && !this.data.loadError;
    this.setData({canSubmit: (this.data.pendingRetry || ordinaryReady) && !this.data.success && !this._submitInFlight && this._patientId === api.patientId()});
  },

  async submit() {
    if (this._submitInFlight || this.data.success) return;
    let data = null, summary = null;
    try {
      if (!this._patientId || this._patientId !== api.patientId()) throw new Error('当前就诊人已变化，请重新读取后提交。');
      if (this.data.pendingRetry && this._retryData) {
        data = this._retryData;
        summary = this._retrySummary;
      } else {
        if (!this.data.canSubmit || !this.data.selectedStarts) throw new Error('请选择可预约时段，并填写就诊意向。');
        if (!validDay(this.data.day) || this.data.day < this.data.today || chinaTimestamp(this.data.selectedStarts) <= this.currentTime()) throw new Error('所选时段已经失效，请重新查询可预约时段。');
        const slot = this.data.slotGroups.reduce((all, group) => all.concat(group.items), []).find(item => item.starts === this.data.selectedStarts);
        if (!slot) throw new Error('所选时段已变化，请重新选择。');
        const {clinic, doctor, service} = this.data;
        data = {patient_id: this._patientId, clinic_id: clinic.id, doctor_id: doctor.id, service_id: service.id, starts: slot.starts, minutes: Number(service.minutes), reason: this.data.reason.trim(), channel: '微信'};
        if (this.data.stageLocked) data.stage_id = this.data.stageId;
        summary = {patientName: this.data.patient.name, clinicName: clinic.name, doctorName: doctor.name, serviceName: service.name, date: fmt.dateTime(slot.starts), time: this.data.selectedTime};
      }
      this._submitInFlight = true;
      this.setData({submitting: true, canSubmit: false, error: ''});
      const result = await api.mutate(this, 'appointment.request', data);
      if (!this._alive) return;
      this._retryData = null;
      this._retrySummary = null;
      this.setData({success: true, pendingRetry: false, resultId: Number(result.id), submittedSummary: summary});
      wx.pageScrollTo({scrollTop: 0, duration: 200});
    } catch (error) {
      if (!this._alive) return;
      if (error.network && data) {
        this._retryData = data;
        this._retrySummary = summary;
        this.setData({pendingRetry: true, error: '网络中断，暂时未能确认提交结果。请重试本次申请，系统会核对原提交，避免重复办理。'});
      } else {
        this._retryData = null;
        this._retrySummary = null;
        this.setData({pendingRetry: false});
        ui.error(this, error);
      }
    } finally {
      this._submitInFlight = false;
      if (this._alive) { this.setData({submitting: false}); this.updateReady(); }
    }
  },
  openResult() { if (this.data.resultId) ui.detail('appointment', this.data.resultId); },
  openExisting() { if (this.data.existingAppointmentId) ui.detail('appointment', this.data.existingAppointmentId); },
  openAppointments() { wx.redirectTo({url: '/pages/appointments/appointments'}); }
});
