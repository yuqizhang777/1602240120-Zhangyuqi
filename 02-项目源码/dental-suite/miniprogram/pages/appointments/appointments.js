const api = require('../../utils/api');
const fmt = require('../../utils/format');
const ui = require('../../utils/ui');

const FILTERS = [
  {key: '', label: '全部'},
  {key: 'requested', label: '待确认'},
  {key: 'confirmed', label: '已确认'},
  {key: 'history', label: '历史'}
];
function message(error) { return error && error.message ? error.message : '预约记录暂时无法读取，请稍后重试。'; }
function prepare(record, now) {
  const item = fmt.decorate(record);
  const start = String(item.starts || '');
  item.monthText = start ? start.slice(0, 4) + '年' + Number(start.slice(5, 7)) + '月' : '待安排';
  item.dayNumber = start ? start.slice(8, 10) : '—';
  item.dateShort = start ? Number(start.slice(5, 7)) + '月' + Number(start.slice(8, 10)) + '日' : '日期待安排';
  item.timeRange = start ? start.slice(11, 16) + (item.ends ? '—' + item.ends.slice(11, 16) : '') : '时段待安排';
  item.yearText = start.slice(0, 4);
  item.past = !!item.ends && item.ends <= now;
  item.pendingNote = item.status === 'requested' && !item.past ? '申请已送达门诊，请留意确认结果。' : '';
  item.outcomeNote = item.past && ['requested', 'confirmed'].includes(item.status) ? '该时段已结束，就诊结果由门诊核实。' : '';
  item.roomText = item.room_name ? item.room_name : item.status === 'requested' ? '诊室待门诊安排' : '';
  return item;
}

Page({
  data: {
    filters: FILTERS, filter: '', filterLabel: '全部', patient: null,
    loading: true, loadingMore: false, error: '', loadError: '', moreError: '',
    items: [], total: 0, pageNumber: 0, pageSize: 20, hasMore: false, loaded: false,
    now: '', today: '', nextAppointment: null
  },
  onLoad() { this._alive = true; this._ticket = 0; this._patientId = 0; this._loadingMore = false; },
  onShow() { this._alive = true; this.refresh(); },
  onUnload() { this._alive = false; this._ticket++; },
  onPullDownRefresh() { this.refresh().finally(() => wx.stopPullDownRefresh()); },
  onReachBottom() { this.loadMore(); },

  async refresh() {
    const ticket = ++this._ticket;
    this._loadingMore = false;
    this.setData({loading: true, loadingMore: false, loaded: false, patient: null, error: '', loadError: '', moreError: '', items: [], total: 0, pageNumber: 0, hasMore: false, nextAppointment: null});
    try {
      await api.ensure();
      const home = await api.home();
      if (!this._alive || ticket !== this._ticket) return;
      const patientId = Number(home.selected_patient_id);
      if (!patientId || patientId !== api.patientId() || !home.patient || Number(home.patient.id) !== patientId) throw new Error('就诊人信息已变化，请重新读取。');
      this._patientId = patientId;
      const now = String(home.now || '');
      const next = home.next_appointment ? prepare(home.next_appointment, now) : null;
      this.setData({patient: home.patient, now, today: now.slice(0, 10), nextAppointment: next});
      await this.fetchPage(1, false, ticket, patientId);
    } catch (error) {
      if (!this._alive || ticket !== this._ticket) return;
      this.setData({loading: false, loadError: error.auth || error.stale ? '' : message(error)});
      ui.error(this, error);
    }
  },

  async changeFilter(event) {
    const key = event.currentTarget.dataset.key;
    const filter = FILTERS.find(item => item.key === key);
    if (!filter || key === this.data.filter) return;
    this.setData({filter: key, filterLabel: filter.label});
    await this.refresh();
  },
  async fetchPage(page, append, ticket, patientId) {
    const status = this.data.filter;
    const response = await api.get('/api/mini/appointments', {patient_id: patientId, page, status});
    if (!this._alive || ticket !== this._ticket || patientId !== api.patientId() || status !== this.data.filter) return;
    if (!response || !Array.isArray(response.items) || !Number.isFinite(Number(response.total))) throw new Error('预约记录读取异常，请重新读取。');
    if (append && Number(response.page) < page) {
      await this.refresh();
      return;
    }
    const rows = response.items.map(record => prepare(record, this.data.now));
    const items = append ? this.data.items.slice() : [];
    const ids = new Set(items.map(item => Number(item.id)));
    rows.forEach(item => { if (!ids.has(Number(item.id))) { items.push(item); ids.add(Number(item.id)); } });
    const total = Number(response.total);
    const currentPage = Number(response.page) || page;
    const size = Number(response.size) || this.data.pageSize;
    this.setData({items, total, pageNumber: currentPage, pageSize: size, hasMore: currentPage * size < total, loading: false, loadingMore: false, loaded: true, loadError: '', moreError: '', error: ''});
  },
  async loadMore() {
    if (this.data.loading || this._loadingMore || !this.data.hasMore || !this._patientId) return;
    if (this._patientId !== api.patientId()) { await this.refresh(); return; }
    this._loadingMore = true;
    this.setData({loadingMore: true, moreError: '', error: ''});
    const ticket = this._ticket;
    try {
      await this.fetchPage(this.data.pageNumber + 1, true, ticket, this._patientId);
    } catch (error) {
      if (!this._alive || ticket !== this._ticket) return;
      this.setData({moreError: error.auth || error.stale ? '' : message(error)});
      ui.error(this, error);
    } finally {
      if (this._alive && ticket === this._ticket) {
        this._loadingMore = false;
        this.setData({loadingMore: false});
      }
    }
  },
  openAppointment(event) {
    if (this._patientId !== api.patientId()) { this.refresh(); return; }
    const id = Number(event.currentTarget.dataset.id);
    const allowed = this.data.items.some(item => Number(item.id) === id) || this.data.nextAppointment && Number(this.data.nextAppointment.id) === id;
    if (allowed) ui.detail('appointment', id);
  },
  book() { ui.navigate('/pages/booking/booking'); }
});
