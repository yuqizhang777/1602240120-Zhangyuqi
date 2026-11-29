const api=require('../../utils/api');const fmt=require('../../utils/format');const ui=require('../../utils/ui');
const NAMES={appointment:'就诊安排',plan:'治疗计划',visit:'诊后指导',invoice:'结算账单',task:'随访与反馈',complaint:'服务事项'};
Page({
 data:{kind:'',record:null,loading:true,error:'',busy:false,canCancel:false,canDecide:false,canFeedback:false,note:'',decision:'accepted',ack:false,versions:[],stages:[],lines:[],contacts:[],events:[],consents:[],installments:[],allocations:[],showVersions:false,successMessage:'',rescheduleLinks:[],noticeReadError:''},
 onLoad(q){this.kind=q.kind;this.id=Number(q.id);this.setData({kind:q.kind});wx.setNavigationBarTitle({title:NAMES[q.kind]||'诊疗详情'});},onShow(){this.load();},
 async load(){ui.scope(this);this.setData({loading:true,error:''});try{await api.ensure();const b=getApp().globalData.bootstrap;this.contextId=api.patientId();const raw=await api.get('/mini/detail/'+this.kind+'/'+this.id,{patient_id:this.contextId});if(this.contextId!==api.patientId())return;const d=fmt.decorate(raw),now=raw.now||b.now;d.createdText=fmt.dateTime(raw.at||raw.created_at||raw.first_issued_at);d.guidance=raw.guidance||'医生暂未填写公开诊后指导，如有疑问请联系门诊。';d.overpaidText=fmt.money(raw.overpaid_cents);this.raw=raw;
 this.setData({record:d,canCancel:this.kind==='appointment'&&['requested','confirmed'].includes(raw.status)&&raw.starts>now,canDecide:this.kind==='plan'&&raw.current.status==='published'&&raw.current.expires_on>=now.slice(0,10),canFeedback:this.kind==='task'&&!['closed','terminated'].includes(raw.status),versions:(raw.versions||[]).map(v=>Object.assign(fmt.decorate(v),{dateText:fmt.dateTime(v.at||v.created_at),lines:(v.lines||[]).map(fmt.decorate)})),stages:(raw.stages||[]).map(s=>Object.assign(fmt.decorate(s),{labText:s.lab?fmt.status(s.lab.status):'',canBook:raw.status==='active'&&s.status==='planned'&&!s.appointment,items:(s.items||[]).map(x=>Object.assign(fmt.decorate(x),{performedText:String((x.performed_milli||0)/1000)}))})),lines:(raw.items||(raw.current||{}).lines||[]).map(fmt.decorate),contacts:(raw.contacts||[]).map(c=>Object.assign(c,{dateText:fmt.dateTime(c.at)})),events:(raw.events||[]).map(e=>Object.assign(e,{actionText:fmt.status(e.action),dateText:fmt.dateTime(e.at)})),consents:(raw.consents||[]).map(c=>Object.assign(c,{decisionText:fmt.status(c.decision),dateText:fmt.dateTime(c.at)})),installments:(raw.installments||[]).map(x=>Object.assign(fmt.decorate(x),{progressText:({paid:'本期已收齐',partial:'已收部分',overdue:'已到期，待结算',scheduled:'尚未到期'})[x.progress_status]})),allocations:(raw.allocations||[]).map(fmt.decorate),rescheduleLinks:(raw.reschedule_links||[]).map(x=>Object.assign(fmt.decorate(x),{relationText:x.relation==='previous'?'查看改约前的预约':'查看改约后的预约'}))});
 if(this.kind==='complaint'&&raw.reply_unread)await this.markRead();
 }catch(e){ui.error(this,e);}finally{this.setData({loading:false});}},
 async markRead(){
  const record=this.raw,ticket=api.contextTicket();
  this.setData({noticeReadError:''});
  if(!record||!record.reply_unread||api.patientId()!==this.contextId)return;
  const receiptKey=JSON.stringify({ticket,id:this.id,version:record.version});
  if(this._receiptKey!==receiptKey){this._receiptKey=receiptKey;this._receipt={};}
  try{
   await api.mutate(this._receipt,'patient.notice_read',{patient_id:this.contextId,id:this.id,version:record.version});
   if(this.raw===record&&api.isContextCurrent(ticket))record.reply_unread=false;
  }catch(e){
   if(e.status===401)ui.error(this,e);
   else if(!e.stale&&this.raw===record&&api.isContextCurrent(ticket))this.setData({noticeReadError:'答复已展示，阅读状态未同步，可点击重试。'});
  }
 },
 relatedAppointment(e){ui.detail('appointment',Number(e.currentTarget.dataset.id));},
 input(e){this.setData({note:e.detail.value,successMessage:''});},selectDecision(e){this.setData({decision:e.detail.value});},ack(e){this.setData({ack:e.detail.value.includes('read')});},
 toggleVersions(){this.setData({showVersions:!this.data.showVersions});},
 async cancel(){if(this.data.busy)return;if(!this.data.note.trim()){this.setData({error:'请先填写取消原因。'});return;}if(!await ui.confirm('取消这次预约','取消后需重新申请时段。若只是更换时间，可提交改约诉求并保留原安排。'))return;await this.perform('appointment.result',{id:this.id,version:this.raw.version,result:'cancelled_patient',reason:this.data.note.trim(),notice:'患者通过小程序提交取消'},'预约已取消');},
 async decide(){if(this.data.busy)return;if(!this.data.ack){this.setData({error:'请先阅读方案、阶段安排及报价说明，并勾选确认。'});return;}if(this.data.note.trim().length<5){this.setData({error:'请填写您的理解、决定或需要进一步沟通的内容（至少5字）。'});return;}const text={accepted:'接受本版本方案',deferred:'暂缓决定',rejected:'不接受本版本方案'}[this.data.decision];if(!await ui.confirm(text,'本次决定仅对应当前展示的方案版本，不代表已付款或已完成治疗。'))return;await this.perform('plan.decide',{id:this.id,version:this.raw.version,plan_version_id:this.raw.current.id,decision:this.data.decision,method:'微信小程序确认',reference:this.data.note.trim()},'您的方案决定已记录');},
 async feedback(){if(this.data.busy)return;if(this.data.note.trim().length<5){this.setData({error:'请详细填写本次情况（至少5字）。'});return;}await this.perform('task.feedback',{id:this.id,note:this.data.note.trim()},'反馈已提交，等待负责医生跟进');},
 async perform(op,data,message){this.setData({busy:true,error:''});try{if(api.patientId()!==this.contextId)throw new Error('就诊人已切换，请返回后重新打开记录。');await api.mutate(this,op,data);this.setData({note:'',ack:false,successMessage:message});await this.load();}catch(e){ui.error(this,e);}finally{this.setData({busy:false});}},
 reschedule(){ui.navigate('/pages/service/service?type=reschedule&appointment='+this.id);},
 service(e){ui.navigate('/pages/service/service?type='+(e.currentTarget.dataset.type||'general')+(this.kind==='invoice'?'&invoice='+this.id:this.kind==='visit'?'&visit='+this.id:''));},
 stageBook(e){ui.navigate('/pages/booking/booking?plan_id='+this.id+'&stage_id='+e.currentTarget.dataset.id);},
 invoice(){if(this.raw.invoice)ui.detail('invoice',this.raw.invoice.id);},
 call(){if(this.raw.clinic_phone)wx.makePhoneCall({phoneNumber:this.raw.clinic_phone});},
 copyAddress(){if(this.raw.clinic_address)wx.setClipboardData({data:this.raw.clinic_address});}
});