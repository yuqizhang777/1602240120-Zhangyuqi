const api=require('../../utils/api');const fmt=require('../../utils/format');const ui=require('../../utils/ui');
Page({
 data:{loading:true,error:'',home:null,patient:null,next:null,plans:[],due:'¥0.00',wallet:'¥0.00',hero:'/assets/clinic.jpg',allergy:'',reminderCount:0},
 onShow(){this.load();},onPullDownRefresh(){this.load().finally(()=>wx.stopPullDownRefresh());},
 async load(){ui.scope(this);this.setData({loading:true,error:''});try{const h=await api.home();this.setData({home:h,patient:h.patient,next:h.next_appointment?fmt.decorate(h.next_appointment):null,plans:h.plans.slice(0,2).map(fmt.decorate),due:fmt.money(h.due_cents),wallet:fmt.money(h.wallet_cents),allergy:fmt.allergyStatus(h.patient.allergy_status),reminderCount:h.reminders.length});}catch(e){ui.error(this,e);}finally{this.setData({loading:false});}},
 async switchPatient(){if(await ui.choosePatient(this.data.home))this.load();},
 go(e){ui.navigate(e.currentTarget.dataset.url);},open(e){ui.detail(e.currentTarget.dataset.kind,e.currentTarget.dataset.id);},
 care(){wx.switchTab({url:'/pages/care/care'});},inbox(){wx.switchTab({url:'/pages/inbox/inbox'});}
});