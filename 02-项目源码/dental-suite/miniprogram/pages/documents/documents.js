const api = require('../../utils/api');
const fmt = require('../../utils/format');
const ui = require('../../utils/ui');

Page({
  data: {loading: true, error: '', items: [], busy: false},
  onShow() {
    this._alive = true;
    this._visible = true;
    this._previewing = false;
    this.cleanTemporaryFiles();
    this.setData({busy: false});
    return this.load();
  },
  onHide() {
    this._visible = false;
    // Native preview hides this page; retain its file until the user returns.
    if (!this._previewing) this.cancelDownload();
  },
  onUnload() {
    this._alive = false;
    this._visible = false;
    this.cancelDownload();
  },
  onPullDownRefresh() { this.load().finally(() => wx.stopPullDownRefresh()); },
  removeTemporaryFile(filePath) {
    if (!filePath) return;
    try {
      if (typeof wx.getFileSystemManager !== 'function') return;
      wx.getFileSystemManager().unlink({filePath, success() {}, fail() {}});
    } catch (_) { /* Unsupported devices may only provide OS-managed temp cleanup. */ }
  },
  cleanTemporaryFiles() {
    (this._temporaryFiles || []).forEach(filePath => this.removeTemporaryFile(filePath));
    this._temporaryFiles = [];
  },
  cancelDownload() {
    this._downloadSerial = (this._downloadSerial || 0) + 1;
    const task = this._downloadTask;
    this._downloadTask = null;
    if (task && typeof task.abort === 'function') {
      try { task.abort(); } catch (_) {}
    }
    this.cleanTemporaryFiles();
  },
  async load() {
    ui.scope(this);
    this.setData({loading: true, error: ''});
    try {
      await api.ensure();
      const items = await api.get('/attachments', {patient_id: api.patientId()});
      if (this._alive === false) return;
      this.setData({items: items.map(x => Object.assign(x, {sizeText: Math.ceil(x.bytes / 1024) + ' KB', dateText: fmt.dateTime(x.at)}))});
    } catch (e) { if (this._alive !== false) ui.error(this, e); }
    finally { if (this._alive !== false) this.setData({loading: false}); }
  },
  async open(e) {
    if (this.data.busy) return;
    this.setData({busy: true, error: ''});
    const serial = this._downloadSerial = (this._downloadSerial || 0) + 1;
    let filePath = '';
    let opened = false;
    try {
      await api.ensure();
      const ticket = api.contextTicket();
      const id = Number(e.currentTarget.dataset.id);
      const item = this.data.items.find(x => Number(x.id) === id);
      const current = () => this._alive !== false && this._visible !== false && serial === this._downloadSerial && api.isContextCurrent(ticket);
      if (!current() || !item || Number(item.patient_id) !== ticket.patientId) {
        throw Object.assign(new Error('就诊人已变化，请刷新资料列表。'), {stale: true});
      }
      const response = await new Promise((resolve, reject) => {
        let cancelled=false;
        this._downloadTask={abort(){cancelled=true;reject(Object.assign(new Error('下载已取消。'),{stale:true}));}};
        const fail=()=>reject(new Error('资料下载失败，请稍后重试。'));
        wx.cloud.callContainer({config:{env:api.config.env},path:'/api/attachments/'+id,method:'GET',
          header:{...api.authHeaders(),'X-WX-SERVICE':api.config.service},responseType:'arraybuffer',
          success:r=>{
            if(cancelled||!current()) return reject(Object.assign(new Error('会话已变化。'),{stale:true}));
            if(r.statusCode!==200) return resolve(r);
            const file=wx.env.USER_DATA_PATH+'/yunqi-'+Date.now()+'-'+id+(item.mime==='image/png'?'.png':item.mime==='image/jpeg'?'.jpg':'.pdf');
            wx.getFileSystemManager().writeFile({filePath:file,data:r.data,success:()=>{
              if(cancelled||!current()){this.removeTemporaryFile(file);return reject(Object.assign(new Error('已取消。'),{stale:true}));}
              resolve({statusCode:200,tempFilePath:file});
            },fail});
          },fail});
      });
      filePath = response.tempFilePath || '';
      if (!current()) throw Object.assign(new Error('就诊人或会话已变化，已取消打开资料。'), {stale: true});
      if (response.statusCode !== 200) {
        if (response.statusCode === 401) await api.logout();
        throw Object.assign(new Error('当前无法下载此资料，请刷新后重试。'), {status: response.statusCode});
      }
      if (!filePath) throw new Error('未取得可预览文件，请重新下载。');
      this._temporaryFiles = (this._temporaryFiles || []).concat(filePath);
      this._previewing = true;
      await new Promise((resolve, reject) => {
        const callbacks = {success: resolve, fail: () => reject(new Error('无法预览此文件，请联系门诊确认格式。'))};
        if (item.mime && item.mime.indexOf('image/') === 0) wx.previewImage(Object.assign({urls: [filePath]}, callbacks));
        else wx.openDocument(Object.assign({filePath, fileType: 'pdf', showMenu: false}, callbacks));
      });
      opened = true;
    } catch (e) {
      if (this._alive !== false && serial === this._downloadSerial) {
        if (e.stale) ui.clearSensitive(this);
        else ui.error(this, e);
      }
    } finally {
      if (!opened && filePath) {
        this.removeTemporaryFile(filePath);
        this._temporaryFiles = (this._temporaryFiles || []).filter(path => path !== filePath);
      }
      if (serial === this._downloadSerial) {
        this._downloadTask = null;
        if (!opened) this._previewing = false;
        if (this._alive !== false) this.setData({busy: false});
      }
    }
  }
});
