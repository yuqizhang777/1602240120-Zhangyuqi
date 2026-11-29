const config = require('../config');
const SESSION = 'yunqi.patient.session.v1';
let session = null;
let bootstrapPromise = null;
let loginRedirect = false;
let generation = 0;
let patientGeneration = 0;
function state() { return getApp().globalData; }
function clear() { generation++; patientGeneration++; session = null; bootstrapPromise = null; state().bootstrap = null; state().home = null; state().patientId = 0; wx.removeStorageSync(SESSION); }
function restore() { const saved = wx.getStorageSync(SESSION); if (saved && saved.baseUrl === config.baseUrl && saved.expires > Date.now()) session = saved; else wx.removeStorageSync(SESSION); }
function save() { if (session) wx.setStorageSync(SESSION, session); }
function getCookie(response) {
  const headers = response.header || {};
  let raw = response.cookies || [];
  Object.keys(headers).forEach(k => { if (k.toLowerCase() === 'set-cookie') raw = raw.concat(headers[k]); });
  const match = raw.join('; ').match(/(?:^|[;,]\s*)(suite_session=[^;,\s]+)/);
  return match ? match[1] : '';
}
function request(path, method = 'GET', data, unauthenticated = false) {
  if (path.startsWith('/api/')) path = path.slice(4);
  const current = generation;
  const patientTicket = patientGeneration;
  if (!/^\/[-a-zA-Z0-9_/?=&.%]+$/.test(path)) return Promise.reject(new Error('请求路径不正确。'));
  const header = { 'Content-Type': 'application/json' };
  if (!unauthenticated && session) { header.Cookie = session.cookie; header['X-CSRF-Token'] = session.csrf; }
  return new Promise((resolve, reject) => cloudRequest({
    url: config.baseUrl.replace(/\/$/, '') + '/api' + path, method, data, header, timeout: config.timeout,
    success(response) {
      if (current !== generation || patientTicket !== patientGeneration) return reject(Object.assign(new Error('就诊会话已切换，请重新读取。'), { stale: true }));
      const body = response.data;
      if (response.statusCode >= 200 && response.statusCode < 300) {
        if (path === '/login') {
          const cookie = getCookie(response);
          if (!cookie) return reject(new Error('未获得登录凭据，请检查服务地址或开发工具网络配置。'));
          session = { cookie, csrf: body.csrf, expires: Date.now() + 8 * 3600000, baseUrl: config.baseUrl };
          save();
        }
        return resolve(body);
      }
      if (response.statusCode === 401 && !unauthenticated) clear();
      const message = body && typeof body.detail === 'string' ? body.detail : '请求未完成，请核对填写内容。';
      reject(Object.assign(new Error(message), { status: response.statusCode, network: response.statusCode >= 500 }));
    },
    fail() { reject(Object.assign(new Error('暂时无法连接门诊服务，请检查网络后重试。'), { network: true })); }
  }));
}
function get(path, params) {
  const query = Object.keys(params || {}).filter(k => params[k] !== undefined && params[k] !== null && params[k] !== '').map(k => encodeURIComponent(k) + '=' + encodeURIComponent(params[k])).join('&');
  return request(path + (query ? (path.includes('?') ? '&' : '?') + query : ''));
}
function redirectLogin() {
  if (loginRedirect) return;
  loginRedirect = true;
  wx.reLaunch({ url: '/pages/login/login', complete() { loginRedirect = false; } });
}
async function ensure() {
  if (!session) { redirectLogin(); throw Object.assign(new Error('请先登录患者账号。'), { auth: true }); }
  if (state().bootstrap) return state().bootstrap;
  if (!bootstrapPromise) { const pending = get('/bootstrap').then(async b => {
    if (b.user.role !== 'patient') { await logout(); throw new Error('此入口仅供患者使用，请使用患者账号登录。'); }
    state().bootstrap = b;
    if (!state().patientId) state().patientId = b.user.patient_id;
    return b;
  }).catch(e => { if (e.status === 401) redirectLogin(); throw e; }).finally(() => { if (bootstrapPromise === pending) bootstrapPromise = null; }); bootstrapPromise = pending; }
  return bootstrapPromise;
}
async function login(username, password) {
  clear();
  const result = await request('/login', 'POST', { username: username.trim(), password }, true);
  if (result.must_change) return result;
  await ensure();
  return result;
}
async function logout() {
  const header = Object.assign({ 'Content-Type': 'application/json' }, authHeaders());
  const signedIn = !!session;
  // Revoke local display rights immediately. A slow old logout must neither
  // delay local sign-out nor clear a session established by a later login.
  clear();
  if (signedIn) {
    try { cloudRequest({ url: config.baseUrl.replace(/\/$/, '') + '/api/logout', method: 'POST', data: {}, header, timeout: config.timeout, success() {}, fail() {} }); }
    catch (_) { /* Remote revocation is best effort when the device is offline. */ }
  }
}
function patientId() { return Number(state().patientId || 0); }
async function home() {
  await ensure(); const selected = patientId();
  const result = await get('/mini/home', { patient_id: selected });
  if (patientId() !== selected) throw Object.assign(new Error('就诊人已切换。'), { stale: true });
  state().patientId = result.selected_patient_id; state().home = result; return result;
}
async function setPatient(id) {
  await ensure();
  const ticket = ++patientGeneration;
  const result = await get('/mini/home', { patient_id: Number(id) });
  if (ticket !== patientGeneration) throw Object.assign(new Error('已选择其他就诊人。'), { stale: true });
  state().patientId = result.selected_patient_id; state().home = result;
  return result;
}
function uniqueKey() { return 'mp-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2) + '-' + Math.random().toString(36).slice(2); }
async function mutate(page, operation, data) {
  const body = JSON.stringify({ operation, data });
  if (page._pending && page._pending.body !== body) throw new Error('上一笔提交结果尚未确认，请先重试原内容或返回记录核对。');
  if (!page._pending || page._pending.body !== body) page._pending = { body, key: uniqueKey() };
  const pending = page._pending;
  try { const result = await request('/commands/' + operation, 'POST', { key: pending.key, data }); if (page._pending === pending) page._pending = null; return result; }
  catch (e) { if (!e.network && !(e.status >= 500) && !e.stale && page._pending === pending) page._pending = null; throw e; }
}
function authHeaders() { return session ? { Cookie: session.cookie, 'X-CSRF-Token': session.csrf } : {}; }
function contextTicket() { return { session: generation, patient: patientGeneration, patientId: patientId() }; }
function isContextCurrent(ticket) { return !!session && !!ticket && ticket.session === generation && ticket.patient === patientGeneration && ticket.patientId === patientId(); }
module.exports = { get, request, ensure, login, logout, restore, home, patientId, setPatient, mutate, redirectLogin, config, uniqueKey, authHeaders, contextTicket, isContextCurrent };

function cloudRequest(options) {
  const prefix = config.baseUrl + '/';
  if (!options.url.startsWith(prefix)) throw new Error('Invalid service origin');
  const {url, header, ...rest} = options;
  const {success, fail, ...requestOptions}=rest;
  return wx.cloud.callContainer({...requestOptions, path:url.slice(config.baseUrl.length),
    config:{env:config.env}, header:{...header,'X-WX-SERVICE':config.service}}).then(success,fail);
}
