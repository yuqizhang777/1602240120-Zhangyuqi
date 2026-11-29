<script setup lang="ts">
import {ref,computed,onMounted,onUnmounted,nextTick} from 'vue';
import {api,toast} from './api';import Icon from './Icon.vue';
const emit=defineEmits(['ready','choose']);const props=defineProps<{loggedIn?:boolean}>();
const data=ref<any>({enabled:false,accounts:[],groups:[]}),visible=ref(false),filter=ref('primary'),search=ref(''),loading=ref(false),error=ref(''),manualCopy=ref(''),dialog=ref<HTMLElement|null>(null);
let previousFocus:HTMLElement|null=null;let oldOverflow='';
const primaryCount=computed(()=>data.value.accounts.filter((a:any)=>a.primary).length);
const extraCount=computed(()=>data.value.accounts.length-primaryCount.value);
const matched=computed(()=>data.value.accounts.filter((a:any)=>(search.value.trim()||(filter.value==='primary'?a.primary:!a.primary))&&(!search.value.trim()||[a.title,a.username,a.description].join(' ').toLowerCase().includes(search.value.trim().toLowerCase()))));
const groups=computed(()=>data.value.groups.map((g:any)=>({...g,accounts:matched.value.filter((a:any)=>a.group===g.id)})).filter((g:any)=>g.accounts.length));
const commonPassword=computed(()=>data.value.accounts.find((a:any)=>a.password)?.password||'');
async function fetchCatalog(){try{const next=await api('/demo-accounts?web=true');data.value=next;emit('ready',{enabled:next.enabled,publicRoles:next.publicRoles,publicPatient:next.publicPatient,count:next.accounts.length,primaryCount:next.accounts.filter((a:any)=>a.primary).length});return true}catch(e:any){error.value=e.message;return false}}
async function open(){if(!data.value.enabled||visible.value)return;previousFocus=document.activeElement as HTMLElement;oldOverflow=document.body.style.overflow;document.body.style.overflow='hidden';visible.value=true;filter.value='primary';search.value='';manualCopy.value='';error.value='';loading.value=true;await nextTick();dialog.value?.querySelector<HTMLElement>('.demo-close')?.focus();await fetchCatalog();loading.value=false}
function selectGroup(value:string){filter.value=value;search.value=''}
function close(){visible.value=false;document.body.style.overflow=oldOverflow;previousFocus?.focus()}
function keys(e:KeyboardEvent){if(!visible.value)return;if(e.key==='Escape'){e.preventDefault();close()}if(e.key==='Tab'){const elements=Array.from(dialog.value?.querySelectorAll<HTMLElement>('button:not([disabled]),input,textarea,[href],[tabindex="0"]')||[]);const first=elements[0],last=elements.at(-1);if(e.shiftKey&&document.activeElement===first){e.preventDefault();last?.focus()}else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first?.focus()}}}
async function copy(text:string,message:string){manualCopy.value='';try{if(!navigator.clipboard?.writeText)throw Error('no clipboard');await navigator.clipboard.writeText(text);toast(message);return}catch{}const area=document.createElement('textarea');area.value=text;area.setAttribute('readonly','');area.style.position='fixed';area.style.opacity='0';document.body.appendChild(area);area.select();let copied=false;try{copied=document.execCommand('copy')}catch{}area.remove();if(copied)toast(message);else{manualCopy.value=text;await nextTick();dialog.value?.querySelector<HTMLTextAreaElement>('.demo-manual-copy textarea')?.select()}}
const credentialText=(a:any)=>`${a.title}\n账号：${a.username}\n${a.password?'密码：'+a.password:a.state==='disabled'?'账号已停用':'密码已修改，不公开展示'}`;
function copyAll(){const text=['云栖口腔 · 演示账号',`访问地址：${location.origin}/`,'',...data.value.groups.flatMap((g:any)=>['【'+g.label+'】',...data.value.accounts.filter((a:any)=>a.group===g.id).map(credentialText),''])].join('\n');copy(text,'已复制全部演示账号与密码。')}
function choose(a:any){if(!a.password)return;close();emit('choose',{username:a.username,password:a.password})}
onMounted(()=>{fetchCatalog();document.addEventListener('keydown',keys)});onUnmounted(()=>{document.removeEventListener('keydown',keys);if(visible.value)document.body.style.overflow=oldOverflow});
defineExpose({open});
</script>

<template>
<Teleport to="body"><div v-if="visible" class="overlay demo-overlay" @click.self="close"><section ref="dialog" class="demo-dialog" :class="{'compact-roles':data.publicRoles}" role="dialog" aria-modal="true" aria-labelledby="demo-title" aria-describedby="demo-description">
 <template v-if="data.publicRoles"><header class="role-head"><h2 id="demo-title">选择演示身份</h2><button type="button" class="icon-button" aria-label="关闭" @click="close">×</button></header><p id="demo-description" class="role-hint">选择岗位，填入课程演示账号。</p><div class="role-list"><div v-for="a in data.accounts" :key="a.username" class="role-line"><button class="role-option" @click="choose(a)"><strong>{{a.title}}</strong><small>{{a.description}}</small><span aria-hidden="true">↗</span></button><button class="text-btn" @click="copy(credentialText(a),'已复制演示凭据。')">复制</button></div></div><textarea v-if="manualCopy" readonly :value="manualCopy"></textarea></template>
 <template v-else> <header class="demo-header"><div><p class="eyebrow">YUNQI / DEMO ACCESS</p><h2 id="demo-title">五类工作台，串起一次就诊<span>本地演示</span></h2><p id="demo-description">先用 {{primaryCount}} 个常用账号体验日常业务；独立复核与协作账号在“更多演示账号”中。</p></div><button class="icon-button demo-close" aria-label="关闭演示账号" @click="close">×</button></header>
 <div class="demo-password-bar" v-if="commonPassword"><div><span class="demo-password-label">统一初始密码</span><code>{{commonPassword}}</code><button class="demo-copy-icon" aria-label="复制统一密码" title="复制密码" @click="copy(commonPassword,'已复制演示密码。')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><rect x="8" y="8" width="12" height="13" rx="2"/><path d="M15 8V4a1 1 0 0 0-1-1H4a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h4"/></svg></button></div><button class="text-btn" @click="copyAll">复制全部账号与密码 <span aria-hidden="true">↗</span></button></div>
 <div class="demo-filter-row"><div class="demo-filters" aria-label="演示账号层级"><button :class="{selected:filter==='primary'&&!search.trim()}" @click="selectGroup('primary')">常用账号 <span>{{primaryCount}}</span></button><button :class="{selected:filter==='extra'&&!search.trim()}" @click="selectGroup('extra')">更多演示账号 <span>{{extraCount}}</span></button><small v-if="search.trim()">全量搜索 {{matched.length}} 项</small></div><label class="demo-search"><Icon name="search"/><input v-model="search" placeholder="搜索全部账号或岗位" aria-label="搜索演示账号"></label></div>
 <div v-if="error" class="form-error" role="alert">{{error}}</div>
 <div class="demo-account-list" :aria-busy="loading">
  <section v-for="g in groups" :key="g.id" class="demo-account-group"><h3>{{g.label}}<span>{{String(g.accounts.length).padStart(2,'0')}}</span></h3><div class="demo-account-row" v-for="a in g.accounts" :key="a.username">
   <div class="demo-account-purpose"><strong>{{a.title}}</strong><p>{{a.description}}</p></div>
   <div class="demo-account-name"><button :aria-label="'复制账号 '+a.username" title="点击复制账号" @click="copy(a.username,'已复制账号 '+a.username+'。')"><code>{{a.username}}</code><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><rect x="8" y="8" width="12" height="13" rx="2"/><path d="M15 8V4H3v11h5"/></svg></button><small>{{a.state==='default'?'使用统一初始密码':a.state==='disabled'?'账号已停用':'密码已修改'}}</small></div>
   <div class="demo-account-actions"><button class="text-btn" :disabled="!a.password" :aria-label="'复制账号密码 '+a.username" @click="copy(credentialText(a),'已复制该账号及密码。')">复制整组</button><button class="btn" :disabled="!a.password" :aria-label="'填入登录 '+a.username" @click="choose(a)">{{props.loggedIn?'切换登录':'填入登录'}} <span aria-hidden="true">→</span></button></div>
  </div></section>
  <p v-if="!groups.length" class="empty">没有找到匹配的账号。</p>
 </div>
 <div v-if="manualCopy" class="demo-manual-copy"><label>浏览器未允许自动复制，可以选中下方内容手动复制。<textarea :value="manualCopy" readonly rows="4"></textarea></label></div>
 <footer class="demo-footer"><span>仅展示预置演示账号；修改后的密码不会公开。</span><button class="text-btn" @click="close">返回{{props.loggedIn?'工作区':'登录'}}</button></footer></template>
</section></div></Teleport>
</template>

<style scoped>
.compact-roles{width:min(420px,94vw);padding:20px 24px;background:white}
.role-head,.role-line{display:flex;align-items:center;justify-content:space-between}
.role-head h2{font-size:20px;margin:0}.role-hint,.role-option small{color:#5e737a;font-size:12px}
.role-line{border-top:1px solid #e1e8e6}.role-option{display:grid;grid-template-columns:1fr auto;text-align:left;gap:4px;flex:1;padding:10px 8px;border:0;background:transparent;color:#214b59;cursor:pointer}.role-option:hover,.role-option:focus-visible{background:#f0f6f5}.role-option small{grid-row:2}.role-option span{grid-column:2;grid-row:1/3;align-self:center}
</style>