<script setup lang="ts">
import { ArrowDown, ArrowLeft, ArrowRight, Grid } from '@element-plus/icons-vue';
import type { RouteLocationRaw } from 'vue-router';
import { legacyUrl, menuIcons, menus } from './navigation';

defineProps<{
  projectId: string;
  version: string;
  target: (page: string) => RouteLocationRaw;
  activePage: (page: string) => boolean;
}>();
const advanced = defineModel<boolean>('advanced', {required:true});
const collapsed = defineModel<boolean>('collapsed', {required:true});
</script>

<template>
 <aside class="shell-navigation" :class="{'rail-collapsed':collapsed}" aria-label="应用侧栏">
  <a class="shell-brand" href="/app/" aria-label="畅联云算法训练平台">
   <span class="shell-brand-mark" aria-hidden="true">AI</span>
   <strong>算法训练</strong>
  </a>
  <nav v-if="projectId" class="shell-nav" aria-label="主导航">
   <template v-for="(group,index) in menus" :key="group.name">
    <button v-if="index===3" class="shell-advanced" type="button" :aria-expanded="advanced"
      aria-controls="workspace-advanced-3 workspace-advanced-4" :aria-label="advanced?'收起高级功能':'展开高级功能'"
      :title="collapsed?(advanced?'收起高级功能':'展开高级功能'):undefined" @click="advanced=!advanced">
     <span class="shell-nav-label">{{advanced?'收起高级功能':'展开高级功能'}}</span><ArrowDown aria-hidden="true"/>
    </button>
    <div v-show="index<3||advanced" :id="index>=3?'workspace-advanced-'+index:undefined"
      class="shell-nav-group" :aria-label="group.name" role="group">
    <div class="shell-nav-heading" aria-hidden="true">{{group.name}}</div>
    <router-link v-for="[label,page] in group.pages" :key="page" :to="target(page)" custom v-slot="{href,navigate}">
     <a class="shell-nav-link" :href="href" :aria-label="label" :aria-current="activePage(page)?'page':undefined"
        :title="collapsed?label:undefined" @click="navigate">
      <span class="shell-nav-icon" aria-hidden="true"><component :is="menuIcons[page as keyof typeof menuIcons]"/></span>
      <span class="shell-nav-label">{{label}}</span>
      <ArrowRight class="shell-nav-chevron" aria-hidden="true"/>
     </a>
    </router-link>
    </div>
   </template>
  </nav>
  <div class="shell-nav-footer">
   <div v-if="projectId" class="shell-demo-group">
    <a class="shell-demo" :href="legacyUrl(projectId,'AI算法底座')" aria-label="AI算法底座 · 独立业务演示系统"
       :title="collapsed?'AI算法底座 · 独立业务演示系统':undefined">
     <span class="shell-demo-icon" aria-hidden="true"><Grid/></span>
     <span class="shell-demo-copy"><strong>AI算法底座</strong><small>独立业务演示系统</small></span>
     <ArrowRight class="shell-nav-chevron" aria-hidden="true"/>
    </a>
   </div>
   <div v-if="version" class="shell-nav-version"><span>Version</span><strong>v{{version}}</strong></div>
   <button class="shell-collapse" type="button" :aria-expanded="!collapsed" :aria-label="collapsed?'展开菜单':'收起菜单'"
     :title="collapsed?'展开菜单':'收起菜单'" @click="collapsed=!collapsed">
    <component :is="collapsed?ArrowRight:ArrowLeft" aria-hidden="true"/>
    <span class="shell-nav-label">收起菜单</span>
   </button>
  </div>
 </aside>
</template>

<style scoped>
.shell-navigation {
  position:sticky;inset-block-start:0;z-index:var(--ui-shell-z);display:flex;flex:0 0 var(--ui-shell-rail);
  flex-direction:column;block-size:100dvh;min-inline-size:0;
  background:var(--ui-surface);border-inline-end:1px solid var(--ui-border);
}
.shell-brand {
  display:flex;align-items:center;flex:none;gap:11px;block-size:var(--ui-shell-header);
  padding-inline:24px 14px;border-block-end:1px solid var(--ui-border);text-decoration:none;
}
.shell-brand-mark {
  display:grid;place-items:center;inline-size:39px;block-size:39px;flex:none;border-radius:12px;
  background:var(--ui-shell-brand-gradient);color:white;
  font-size:13px;font-weight:900;letter-spacing:.3px;box-shadow:var(--ui-shell-brand-shadow);
}
.shell-brand strong{color:var(--ui-text);font-size:19px;font-weight:850;letter-spacing:.5px;white-space:nowrap}
.shell-nav {
  display:flex;flex:1 1 auto;flex-direction:column;gap:var(--ui-space-3);min-block-size:0;
  padding:15px 11px;overflow-y:auto;overscroll-behavior:contain;scrollbar-gutter:stable;scrollbar-width:thin;
  scrollbar-color:var(--ui-shell-scrollbar) transparent;
}
.shell-nav-group{display:grid;gap:3px}
.shell-nav-heading{margin:0;padding:0 11px 3px;color:var(--ui-shell-muted);font-size:11px;font-weight:700;letter-spacing:.06em;line-height:1.35}
.shell-nav-link,.shell-advanced,.shell-collapse{
  display:flex;align-items:center;gap:9px;min-block-size:40px;min-inline-size:0;
  padding:0 10px;border:1px solid transparent;border-radius:10px;background:transparent;
  color:var(--ui-shell-menu);font:inherit;font-size:13px;font-weight:620;text-align:start;text-decoration:none;
}
.shell-nav-link,.shell-advanced,.shell-demo,.shell-collapse{
  transition:background-color var(--ui-motion-fast) var(--ui-ease),
    border-color var(--ui-motion-fast) var(--ui-ease),color var(--ui-motion-fast) var(--ui-ease);
}
.shell-nav-link:hover,.shell-advanced:hover,.shell-collapse:hover {
  border-color:var(--ui-shell-hover-border);background:var(--ui-shell-hover);color:var(--ui-primary-strong);text-decoration:none;
}
.shell-nav-link:focus-visible,.shell-advanced:focus-visible,.shell-demo:focus-visible,.shell-collapse:focus-visible{outline-offset:-2px}
.shell-nav-icon {
  display:grid;flex:none;place-items:center;inline-size:27px;block-size:27px;border-radius:8px;color:var(--ui-shell-icon);
}
.shell-nav-icon svg{inline-size:17px;block-size:17px}
.shell-nav-chevron{flex:none;inline-size:12px;block-size:12px;margin-inline-start:auto;color:var(--ui-shell-icon)}
.shell-nav-link[aria-current=page] {
  position:relative;
  color:var(--ui-primary-strong);border-color:var(--ui-shell-hover-border);
  background:linear-gradient(105deg,var(--ui-shell-active),var(--ui-primary-soft));font-weight:720;
}
.shell-nav-link[aria-current=page]::before{
  position:absolute;content:"";inset-block:8px;inset-inline-start:0;inline-size:3px;border-radius:3px;
  background:var(--ui-primary);
}
.shell-nav-link[aria-current=page] .shell-nav-icon{
  background:var(--ui-surface);color:var(--ui-primary-strong);box-shadow:0 2px 8px rgb(46 87 161 / 13%);
}
.shell-nav-link[aria-current=page] .shell-nav-chevron,.shell-nav-link:hover .shell-nav-icon{color:var(--ui-primary-strong)}
.shell-nav-label{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.shell-advanced,.shell-collapse{justify-content:center;cursor:pointer}
.shell-advanced {
  flex:none;min-block-size:35px;border-color:var(--ui-border);border-style:dashed;
  color:var(--ui-shell-menu);font-size:12px;font-weight:620;
}
.shell-advanced svg,.shell-collapse svg{flex:none;inline-size:15px;block-size:15px}
.shell-advanced[aria-expanded=true] svg{transform:rotate(180deg)}
.shell-demo-group {margin-bottom:2px}
.shell-demo{
  display:flex;align-items:center;gap:9px;min-block-size:62px;padding:8px 10px;
  border:1px solid var(--ui-shell-demo-border);border-radius:13px;background:var(--ui-shell-demo);
  color:var(--ui-primary-strong);box-shadow:0 5px 16px rgb(37 99 235 / 6%);
}
.shell-demo:hover{border-color:var(--ui-primary);background:var(--ui-shell-demo-hover);text-decoration:none}
.shell-demo-icon{
  display:grid;place-items:center;flex:none;inline-size:32px;block-size:32px;
  border-radius:9px;background:var(--ui-shell-active);
}
.shell-demo-icon svg{inline-size:17px;block-size:17px}
.shell-demo-copy{display:grid;min-width:0;gap:2px}
.shell-demo-copy strong,.shell-demo-copy small{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.shell-demo-copy strong{font-size:13px;font-weight:750}
.shell-demo-copy small{color:var(--ui-shell-menu);font-size:11px}
.shell-nav-footer{display:grid;flex:none;gap:8px;padding:10px 12px 12px;border-block-start:1px solid var(--ui-border);background:var(--ui-surface)}
.shell-nav-version{display:flex;justify-content:space-between;gap:6px;padding-inline:4px;color:var(--ui-shell-muted);font-size:11px;font-variant-numeric:tabular-nums}
.shell-nav-version strong{color:var(--ui-shell-menu);font-weight:650}
.shell-collapse{min-block-size:36px;border-color:var(--ui-border);background:var(--ui-bg);font-size:12px}
.rail-collapsed{flex-basis:var(--ui-shell-rail-compact)}
.rail-collapsed .shell-brand,.rail-collapsed .shell-nav-link,.rail-collapsed .shell-demo{justify-content:center;padding-inline:0}
.rail-collapsed .shell-nav{padding-inline:8px}
.rail-collapsed :is(.shell-brand strong,.shell-nav-heading,.shell-nav-label,.shell-nav-chevron,.shell-demo-copy,.shell-nav-version){display:none}
.rail-collapsed .shell-nav-group+.shell-nav-group{padding-block-start:7px;border-block-start:1px solid var(--ui-border)}
@media(max-width:760px){
 .shell-navigation{position:static;inline-size:100%;block-size:auto;border-inline-end:0;border-block-end:1px solid var(--ui-border)}
 .shell-brand{block-size:56px;padding-inline:16px}
 .shell-nav{flex-direction:row;overflow:auto;padding:8px 12px;gap:8px;scrollbar-gutter:auto}
 .shell-nav-group{display:flex;align-items:center;gap:4px;flex:none}
 .shell-nav-heading,.shell-nav-chevron,.shell-nav-version,.shell-collapse{display:none}
 .shell-nav-link,.shell-advanced{min-block-size:44px}
 .shell-nav-footer{padding:6px 12px 9px}
 .shell-demo-group{max-width:240px}
 .shell-demo{min-block-size:44px}
 .rail-collapsed :is(.shell-brand strong,.shell-nav-label){display:inline}
 .rail-collapsed .shell-demo-copy{display:grid}
 .rail-collapsed .shell-brand,.rail-collapsed .shell-nav-link,.rail-collapsed .shell-demo{justify-content:flex-start;padding-inline:10px}
}
</style>
