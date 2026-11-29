<script setup lang="ts">
import {ref,computed,watch} from 'vue';
import {api,columns,label,dateText} from './api';import Icon from './Icon.vue';import DataTable from './DataTable.vue';
const props=defineProps<{patient:any,role:string,initialSection?:string,initialPage?:number,actions:(kind:string,row:any)=>any[]}>();
const emit=defineEmits(['open','action','sectionChange']);
const state=ref<any>(null),section=ref(props.initialSection||'overview'),page=ref(props.initialPage||1),busy=ref(false),error=ref('');let generation=0;
const available=computed(()=>state.value?.sections||[]);
const current=computed(()=>available.value.find((x:any)=>x.key===section.value));
const totalPages=computed(()=>Math.max(1,Math.ceil((state.value?.data?.total||0)/10)));
async function load(){const ticket=++generation;busy.value=true;error.value='';try{const result=await api(`/patients/${props.patient.id}/workspace?section=${section.value}&page=${page.value}`);if(ticket!==generation)return;state.value=result;page.value=result.data?.page||1}catch(e:any){if(ticket===generation)error.value=e.message}finally{if(ticket===generation)busy.value=false}}
async function select(key:string){section.value=key;page.value=1;emit('sectionChange',{section:key,page:1});await load()}
async function turn(n:number){page.value=n;emit('sectionChange',{section:section.value,page:n});await load()}
watch(()=>props.patient,(value,previous)=>{if(previous&&value.id!==previous.id){section.value=props.initialSection||'overview';page.value=props.initialPage||1}load()},{immediate:true});
function open(row:any,kind=section.value){emit('open',{row,kind:kind==='charges'?'visits':kind})}
function act(name:string,row:any={}){emit('action',{name,row:{patient_id:props.patient.id,...row}})}
const icons:any={appointments:'appointments',visits:'visits',plans:'plans',invoices:'invoices',charges:'invoices',payments:'payments',refunds:'refunds',tasks:'tasks',labs:'labs',complaints:'complaints'};
</script>

<template><div class="patient-workspace">
 <div class="patient-context-strip"><div><span class="patient-initial">{{patient.name?.slice(-1)}}</span><div><strong>{{patient.name}} <small>{{patient.number}}</small></strong><p>{{patient.birth_date||'出生日期待补齐'}} <span>·</span> {{patient.phone||'电话待补齐'}}</p></div></div><div class="patient-safety"><small>诊疗安全信息</small><span class="badge" :class="patient.allergy_status">{{label(patient.allergy_status)}}</span></div><div class="button-row"><button v-if="['front','patient'].includes(role)" class="btn primary" @click="act('booking')">预约就诊</button><button v-if="['front','doctor','care'].includes(role)" class="btn" @click="act('taskCreate')">安排随访</button><button v-if="role==='front'" class="btn" @click="act('deposit')">登记预收</button></div></div>
 <nav class="patient-record-tabs" aria-label="患者业务栏目"><button :class="{selected:section==='overview'}" @click="select('overview')">档案概览</button><button v-for="s in available" :key="s.key" :class="{selected:section===s.key}" @click="select(s.key)">{{s.label}} <span>{{s.count}}</span></button></nav>
 <div v-if="error" class="form-error" role="alert">{{error}}<button class="text-btn" @click="load">重新读取</button></div>
 <template v-if="section==='overview'">
  <div class="patient-overview-grid"><section class="panel"><h2>身份与联系</h2><dl class="facts"><dt>患者号</dt><dd>{{patient.number}}</dd><dt>姓名</dt><dd>{{patient.name}}</dd><dt>出生日期</dt><dd>{{patient.birth_date||'待补齐'}}</dd><dt>联系电话</dt><dd>{{patient.phone}}</dd><dt>账单地址</dt><dd>{{patient.address||'待补齐'}}</dd><dt>紧急联系人</dt><dd>{{patient.emergency_name||'待补齐'}} {{patient.emergency_phone}}</dd><dt>过敏核实</dt><dd><span class="badge" :class="patient.allergy_status">{{label(patient.allergy_status)}}</span><p v-for="a in patient.allergies">{{a.name}}</p></dd></dl></section>
  <section class="panel patient-path-panel"><div class="section-heading"><h2>这位患者的业务记录</h2><small>在当前患者内连续办理</small></div><div class="patient-record-shortcuts"><button v-for="s in available" :key="s.key" @click="select(s.key)"><span><Icon :name="icons[s.key]"/>{{s.label}}</span><strong>{{s.count}}<small> 条</small></strong><Icon name="arrow"/></button></div><p class="caption">栏目按当前岗位和门诊范围显示。打开记录后可返回此患者继续办理。</p></section></div>
  <section class="panel"><div class="section-heading"><h2>关联记录</h2><small>预约、诊疗、方案与后续安排</small></div><div v-for="r in state?.recent||[]" :key="r.kind+'-'+r.id" class="patient-recent-row"><span class="patient-recent-icon"><Icon :name="icons[r.kind]"/></span><div><small>{{r.label}} · {{dateText(r.at)}}</small><strong>{{r.title}}</strong><p>{{r.caption}}</p></div><span v-if="r.status" class="badge" :class="r.status">{{label(r.status)}}</span><button class="text-btn" @click="open(r,r.kind)">查看</button></div><p v-if="!state?.recent?.length" class="empty">{{busy?'正在读取患者记录…':'当前权限范围内暂无关联记录。'}}</p></section>
 </template>
 <section v-else class="panel patient-record-panel"><div class="section-heading"><div><h2>{{current?.label||'患者记录'}}</h2><p>仅显示 {{patient.name}} 的相关记录</p></div><button class="btn" :disabled="busy" @click="load">刷新</button></div><DataTable :items="state?.section===section?state.data?.items||[]:[]" :columns="columns[section]||[]" :busy="busy" @open="open($event)"><template #actions="{row}"><button class="text-btn" @click="open(row)">查看</button><button v-for="a in actions(section,row)" class="text-btn" @click="act(a.name,row)">{{a.label}}</button></template></DataTable><footer class="pagination"><span>共 {{state?.data?.total||0}} 条 · 第 {{page}} / {{totalPages}} 页</span><div><button class="btn" :disabled="busy||page<=1" @click="turn(page-1)">上一页</button><button class="btn" :disabled="busy||page>=totalPages" @click="turn(page+1)">下一页</button></div></footer></section>
</div></template>
