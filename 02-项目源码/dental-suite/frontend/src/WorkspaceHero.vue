<script setup lang="ts">
import Icon from './Icon.vue';
defineProps<{name:string,roleName:string,clinicCount:number,entries:{key:string,title:string,description:string}[]}>();
defineEmits<{navigate:[page:string]}>();
</script>

<template>
  <section class="workspace-welcome" aria-label="门诊工作概览">
    <div class="welcome-copy">
      <p class="welcome-kicker"><span></span> YUNQI DENTAL · {{roleName}}</p>
      <h2>{{name}}，工作顺利。</h2>
      <p class="welcome-message">让每一次诊疗，<br>都有妥当的下一步。</p>
      <div class="welcome-context"><Icon name="resources"/><span>{{clinicCount}} 间授权门诊</span><i></i><span>诊疗 · 协作 · 持续照护</span></div>
    </div>
    <div class="welcome-image">
      <img :src="'/media/clinic.png'" alt="云栖口腔诊疗空间设计示意" fetchpriority="high">
      <span class="welcome-photo-label"><Icon name="tooth"/> CARE WITH CONTINUITY <small>空间设计示意</small></span>
    </div>
  </section>
  <nav v-if="entries.length" class="work-shortcuts" aria-label="常用业务快捷入口">
    <button v-for="entry in entries" :key="entry.key" @click="$emit('navigate',entry.key)">
      <span class="shortcut-symbol"><Icon :name="entry.key"/></span>
      <span class="shortcut-copy"><strong>{{entry.title}}</strong><small>{{entry.description}}</small></span>
      <Icon name="arrow"/>
    </button>
  </nav>
</template>
