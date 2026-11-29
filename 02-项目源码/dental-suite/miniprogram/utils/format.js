const labels = {reply_unread:'新答复未读',created:'申请已建立',patient_feedback:'患者反馈',expired:'已过期',unpaid:'待结算',cancelled:'已取消',requested:'待门诊确认',confirmed:'已确认',arrived:'已到诊',completed:'已完成',cancelled_patient:'已取消',cancelled_clinic:'门诊取消',rescheduled:'已改约',missed:'未到诊',declined:'已退回',waiting:'候诊中',active:'进行中',stopped:'已中止',awaiting:'待您确认',paused:'已暂停',accepted:'已接受',rejected:'未通过',published:'待您确认',superseded:'历史版本',planned:'待执行',done:'已完成',submitted:'待接单',making:'制作中',shipped:'已寄出',received:'待验收',ready:'已就绪',rework:'返工中',used:'已使用',pending:'待核验',verified:'已核验',approved:'已批准',failed:'待重试',open:'待受理',scheduled:'已安排',needs_doctor:'待医生回复',closed:'已办结',terminated:'已结束',review:'处理中',unknown:'尚未核实过敏',reported_none:'自述无过敏，待核实',reported:'有过敏信息待核实',verified_none:'已核实无已知过敏',deposit:'预收款',receipt:'就诊收款',deferred:'暂缓决定'};
function money(cents) { return '¥' + (Number(cents || 0) / 100).toFixed(2); }
function dateTime(v) { return v ? String(v).replace('T',' ').slice(0,16) : '待安排'; }
function dayLabel(v) { if (!v) return '待安排'; return String(v).slice(5,10).replace('-','月') + '日'; }
function status(v) { return labels[v] || v || '—'; }
function decorate(item) {
  const x = Object.assign({}, item);
  x.statusText = status(x.status);
  x.statusTone = ['pending','requested','published','awaiting','needs_doctor','failed','reported','unknown'].includes(x.status) ? 'badge-warn' : ['confirmed','verified','done','accepted','completed','closed','ready'].includes(x.status) ? 'badge-ok' : '';
  ['total_cents','due_cents','amount_cents','available_cents','quote_cents','unit_cents','net_cents','discount_cents','covered_cents','remaining_cents'].forEach(k=>{if(x[k]!==undefined)x[k.replace('_cents','Text')]=money(x[k]);});
  x.dateText=dateTime(x.starts||x.arrived_at||x.happened_at||x.first_issued_at||x.at||x.due_date);x.dayText=dayLabel(x.starts||x.due_date);x.timeText=x.starts?x.starts.slice(11,16):'';
  if(x.quantity_milli!==undefined)x.quantityText=String(x.quantity_milli/1000);
  return x;
}
function refundStatus(s){return ({pending:'待审核',approved:'已批准，待执行',failed:'执行失败，待重试',verified:'退款已核验',rejected:'已驳回'})[s]||status(s);}
function allergyStatus(s){return ({verified:'有已核实的过敏信息',verified_none:'已核实无已知过敏',reported:'有过敏信息待核实',reported_none:'自述无过敏，待核实',unknown:'尚未核实过敏'})[s]||status(s);}
module.exports={money,dateTime,dayLabel,status,decorate,refundStatus,allergyStatus};
