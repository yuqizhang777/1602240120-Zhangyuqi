const api=require('../../utils/api');const fmt=require('../../utils/format');const ui=require('../../utils/ui');
Page({
 data:{username:'',password:'',newPassword:'',error:'',busy:false,mustChange:false,demoOpen:false,demoAccounts:[],demoLoading:true,demoEnabled:false,demoError:'',demoPassword:'',passwordVisible:false},
 onLoad(){return this.loadDemo();},
 async loadDemo(){
   this.setData({demoLoading:true,demoError:''});
   let timer;
   try {
     const deadline=new Promise((_,reject)=>{timer=setTimeout(()=>reject(new Error('timeout')),40000)});
     const d=await Promise.race([api.get('/demo-accounts'),deadline]);
     const patient=d.publicPatient;
     const accounts=patient && patient.username==='patient_lin' && patient.password
       ? [{title:'患者 · 林晓',username:patient.username,password:patient.password}]
       : d.enabled?(d.accounts||[]).filter(a=>['patient_lin','patient_chen'].includes(a.username)):[];
     const available=accounts.filter(a=>a.password);
     this.setData({demoEnabled:accounts.length>0,demoAccounts:accounts,demoPassword:available.length&&available.every(a=>a.password===available[0].password)?available[0].password:''});
   }catch(e){if(!e.stale)this.setData({demoAccounts:[],demoPassword:'',demoError:'暂时连不上门诊服务，请点重新加载。'});}
   finally{clearTimeout(timer);this.setData({demoLoading:false});}
 },
 copyDemo(e){const a=this.data.demoAccounts[Number(e.currentTarget.dataset.index)];if(a&&a.password)wx.setClipboardData({data:'账号：'+a.username+'\n密码：'+a.password});},
 copyPassword(){if(this.data.demoPassword)wx.setClipboardData({data:this.data.demoPassword});},
 openDemo(){this.setData({demoOpen:true});},
 closeDemo(){this.setData({demoOpen:false});},
 keepDemo(){},
 input(e){this.setData({[e.currentTarget.dataset.field]:e.detail.value,error:''});},
 toggle(){this.setData({passwordVisible:!this.data.passwordVisible});},
 fill(e){const a=this.data.demoAccounts[e.currentTarget.dataset.index];if(a&&a.password)this.setData({username:a.username,password:a.password,error:'',demoOpen:false});},
 async submit(){if(this.data.busy)return;this.setData({busy:true,error:''});try{if(!this.data.username.trim()||!this.data.password)throw new Error('请填写账号和密码。');const r=await api.login(this.data.username,this.data.password);if(r.must_change){this.setData({mustChange:true});return;}this.setData({password:''});wx.switchTab({url:'/pages/home/home'});}catch(e){ui.error(this,e);}finally{this.setData({busy:false});}},
 async change(){if(this.data.busy)return;this.setData({busy:true,error:''});try{await api.request('/password','POST',{old_password:this.data.password,new_password:this.data.newPassword});await api.logout();this.setData({mustChange:false,password:'',newPassword:''});wx.showToast({title:'密码已修改，请重新登录',icon:'none'});}catch(e){ui.error(this,e);}finally{this.setData({busy:false});}}
});