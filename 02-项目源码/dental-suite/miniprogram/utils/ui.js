const api = require('./api');
function clearSensitive(page) {
  const values={home:null,record:null,patient:null,next:null,nextAppointment:null,items:[],plans:[],visits:[],invoices:[],payments:[],refunds:[],tasks:[],reminders:[],versions:[],stages:[],lines:[],contacts:[],events:[],rescheduleLinks:[],noticeReadError:'',consents:[],installments:[],allocations:[],due:'—',wallet:'—',allergy:'',allergies:'',canCancel:false,canDecide:false,canFeedback:false,canSubmit:false};
  const reset={};Object.keys(values).forEach(k=>{if(k in page.data)reset[k]=values[k];});page.setData(reset);page.raw=null;
}
function scope(page) { if(page._viewPatientId!==undefined&&page._viewPatientId!==api.patientId())clearSensitive(page);page._viewPatientId=api.patientId(); }
function error(page,e) { if(e.stale||e.auth)return;if([401,403,404].includes(e.status))clearSensitive(page);if(e.status===401){api.redirectLogin();return;}page.setData({error:e.message||'读取失败，请稍后重试。'}); }
function navigate(url) { wx.navigateTo({url}); }
function detail(kind,id) { navigate('/pages/detail/detail?kind='+encodeURIComponent(kind)+'&id='+Number(id)); }
function confirm(title,content) { return new Promise(resolve=>wx.showModal({title,content,confirmColor:'#236580',success:r=>resolve(r.confirm),fail:()=>resolve(false)})); }
function choosePatient(home) { return new Promise(resolve=>{wx.showActionSheet({itemList:home.patients.map(p=>p.name+' · '+(p.is_self?'本人':p.relationship||'已授权家属')),success:async r=>{try{await api.setPatient(home.patients[r.tapIndex].id);resolve(true);}catch(e){wx.showToast({title:e.message,icon:'none'});resolve(false);}},fail:()=>resolve(false)});}); }
module.exports={error,navigate,detail,confirm,choosePatient,scope,clearSensitive};
