<script setup lang="ts">
import { ArrowDown, ArrowLeft, ArrowRight, Close, Grid, Menu } from '@element-plus/icons-vue';
import { nextTick, ref } from 'vue';
import type { RouteLocationRaw } from 'vue-router';
import { legacyUrl, menuIcons, menus } from './navigation';

defineProps<{
  projectId: string;
  version: string;
  target: (page: string) => RouteLocationRaw;
  activePage: (page: string) => boolean;
  legacyHref?: string;
}>();
const advanced = defineModel<boolean>('advanced', {required:true});
const collapsed = defineModel<boolean>('collapsed', {required:true});
const mobileOpen=ref(false);
const mobileToggle=ref<HTMLButtonElement>();
async function closeMobileMenu(){
  if(!mobileOpen.value)return;
  mobileOpen.value=false;
  await nextTick();
  mobileToggle.value?.focus();
}
</script>

<template>
 <aside class="shell-navigation" :class="{'rail-collapsed':collapsed,'mobile-open':mobileOpen}"
  aria-label="应用侧栏" @keydown.esc="closeMobileMenu">
  <div class="shell-brand-bar">
   <a class="shell-brand" href="/app/" aria-label="畅联云算法训练平台">
    <span class="shell-brand-mark" aria-hidden="true">AI</span>
    <strong>算法训练</strong>
   </a>
   <button v-if="projectId" ref="mobileToggle" class="shell-mobile-toggle" type="button"
    :aria-expanded="mobileOpen" aria-controls="workspace-main-navigation workspace-navigation-footer"
    @click="mobileOpen=!mobileOpen">
    <component :is="mobileOpen?Close:Menu" aria-hidden="true"/>
    <span>菜单</span>
   </button>
  </div>
  <nav v-if="projectId" id="workspace-main-navigation" class="shell-nav" aria-label="主导航">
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
        :title="label" @click="navigate($event); mobileOpen=false">
      <span class="shell-nav-icon" aria-hidden="true"><component :is="menuIcons[page as keyof typeof menuIcons]"/></span>
      <span class="shell-nav-label">{{label}}</span>
      <ArrowRight class="shell-nav-chevron" aria-hidden="true"/>
     </a>
    </router-link>
    </div>
   </template>
  </nav>
  <div id="workspace-navigation-footer" class="shell-nav-footer">
   <div v-if="projectId" class="shell-demo-group">
   <a class="shell-demo" :href="legacyUrl(projectId,'AI算法底座')" aria-label="AI算法底座 · 独立业务演示系统"
       :title="collapsed?'AI算法底座 · 独立业务演示系统':undefined">
     <span class="shell-demo-icon" aria-hidden="true"><Grid/></span>
     <span class="shell-demo-copy"><strong>AI算法底座</strong><small>独立业务演示系统</small></span>
    <ArrowRight class="shell-nav-chevron" aria-hidden="true"/>
   </a>
   <a v-if="legacyHref" class="shell-compat-link" :href="legacyHref" aria-label="旧版兼容入口" title="旧版兼容入口">
    <span class="shell-nav-label">旧版兼容入口</span>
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
  background:var(--ui-shell-surface);border-inline-end:1px solid var(--ui-border);
  transition:flex-basis var(--ui-motion-fast) var(--ui-ease);
}
.shell-brand-bar {flex:none;border-block-end:1px solid var(--ui-border-soft);}
.shell-mobile-toggle {display:none;}
.shell-brand {
  display:flex;align-items:center;flex:none;gap:11px;block-size:var(--ui-shell-header);
  padding-inline:22px 14px;text-decoration:none;
}
.shell-brand-mark {
  display:grid;place-items:center;inline-size:39px;block-size:39px;flex:none;border-radius:12px;
  background:var(--ui-shell-brand-gradient);color:white;
  font-size:13px;font-weight:900;letter-spacing:.3px;box-shadow:var(--ui-shell-brand-shadow);
}
.shell-brand strong{color:var(--ui-text);font-size:18px;font-weight:var(--ui-weight-heading);letter-spacing:.2px;white-space:nowrap}
.shell-nav {
  display:flex;flex:1 1 auto;flex-direction:column;gap:var(--ui-space-4);min-block-size:0;
  padding:var(--ui-space-4) 10px;overflow-y:auto;overscroll-behavior:contain;scrollbar-gutter:stable;scrollbar-width:thin;
  scrollbar-color:var(--ui-shell-scrollbar) transparent;
}
.shell-nav-group{display:grid;gap:2px}
.shell-nav-heading{margin:0;padding:0 12px 4px;color:var(--ui-shell-muted);font-size:12px;font-weight:600;line-height:1.35}
.shell-nav-link,.shell-advanced,.shell-collapse{
  display:flex;align-items:center;gap:10px;min-block-size:40px;min-inline-size:0;
  padding:0 10px;border:1px solid transparent;border-radius:var(--ui-radius-control);background:transparent;
  color:var(--ui-shell-menu);font:inherit;font-size:13px;font-weight:var(--ui-weight-label);text-align:start;text-decoration:none;
}
.shell-nav-link,.shell-advanced,.shell-demo,.shell-collapse{
  transition:background-color var(--ui-motion-fast) var(--ui-ease),
    border-color var(--ui-motion-fast) var(--ui-ease),color var(--ui-motion-fast) var(--ui-ease);
}
.shell-nav-link:hover,.shell-advanced:hover,.shell-collapse:hover {
  background:var(--ui-shell-hover);color:var(--ui-primary-strong);text-decoration:none;
}
.shell-nav-link:focus-visible,.shell-advanced:focus-visible,.shell-demo:focus-visible,.shell-collapse:focus-visible{outline-offset:-2px}
.shell-nav-icon {
  display:grid;flex:none;place-items:center;inline-size:28px;block-size:28px;border-radius:8px;
  border:1px solid transparent;color:var(--ui-shell-icon);
  transition:background-color var(--ui-motion-fast) var(--ui-ease),color var(--ui-motion-fast) var(--ui-ease),border-color var(--ui-motion-fast) var(--ui-ease);
}
.shell-nav-icon svg{inline-size:16px;block-size:16px}
.shell-nav-chevron{flex:none;inline-size:12px;block-size:12px;margin-inline-start:auto;color:var(--ui-shell-icon)}
.shell-nav-link .shell-nav-chevron{opacity:0;transition:opacity var(--ui-motion-fast) var(--ui-ease);}
.shell-nav-link:is(:hover,:focus-visible,[aria-current=page]) .shell-nav-chevron{opacity:1;}
.shell-nav-link[aria-current=page] {
  position:relative;
  color:var(--ui-primary-strong);border-color:var(--ui-shell-selected-border);
  background:var(--ui-shell-selected);font-weight:700;
}
.shell-nav-link[aria-current=page]::before{
  position:absolute;content:"";inset-block:9px;inset-inline-start:0;inline-size:2px;border-radius:3px;
  background:var(--ui-primary);
}
.shell-nav-link[aria-current=page] .shell-nav-icon{
  border-color:var(--ui-shell-selected-border);background:var(--ui-surface);color:var(--ui-primary-strong);
}
.shell-nav-link[aria-current=page] .shell-nav-chevron,.shell-nav-link:hover .shell-nav-icon{color:var(--ui-primary-strong)}
.shell-nav-link:hover .shell-nav-icon{background:var(--ui-surface);border-color:var(--ui-shell-hover-border)}
.shell-nav-label{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.shell-advanced,.shell-collapse{justify-content:space-between;cursor:pointer}
.shell-advanced {
  flex:none;min-block-size:35px;border-color:var(--ui-border-soft);
  color:var(--ui-shell-menu);font-size:12px;font-weight:620;
}
.shell-advanced svg,.shell-collapse svg{flex:none;inline-size:15px;block-size:15px;transition:transform var(--ui-motion-fast) var(--ui-ease)}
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
.shell-compat-link{display:flex;align-items:center;min-block-size:28px;margin-top:5px;padding-inline:10px;border-radius:8px;color:var(--ui-shell-menu);font-size:11.5px;font-weight:600}
.shell-compat-link:hover{background:var(--ui-shell-hover);color:var(--ui-primary-strong);text-decoration:none}
.shell-compat-link:focus-visible{outline-offset:-2px}
.shell-nav-footer{display:grid;flex:none;gap:8px;padding:var(--ui-space-3);border-block-start:1px solid var(--ui-border-soft);background:var(--ui-shell-surface)}
.shell-nav-version{display:flex;justify-content:space-between;gap:6px;padding-inline:4px;color:var(--ui-shell-muted);font-size:11px;font-variant-numeric:tabular-nums}
.shell-nav-version strong{color:var(--ui-shell-menu);font-weight:650}
.shell-collapse{justify-content:center;min-block-size:36px;border-color:var(--ui-border-soft);font-size:12px}
.rail-collapsed{flex-basis:var(--ui-shell-rail-compact)}
.rail-collapsed .shell-brand,.rail-collapsed .shell-nav-link,.rail-collapsed .shell-demo,.rail-collapsed .shell-compat-link{justify-content:center;padding-inline:0}
.rail-collapsed .shell-nav{padding-inline:8px}
.rail-collapsed .shell-advanced{justify-content:center;}
.rail-collapsed :is(.shell-brand strong,.shell-nav-heading,.shell-nav-label,.shell-nav-chevron,.shell-demo-copy,.shell-nav-version){display:none}
.rail-collapsed .shell-nav-group+.shell-nav-group{padding-block-start:7px;border-block-start:1px solid var(--ui-border)}
@media(max-width:760px){
 .shell-navigation{position:static;inline-size:100%;block-size:auto;border-inline-end:0;border-block-end:1px solid var(--ui-border)}
 .shell-brand-bar{display:flex;align-items:center;justify-content:space-between;padding-inline:16px;border-block-end:0;}
 .shell-brand{block-size:56px;padding-inline:0}
 .shell-brand-mark{inline-size:34px;block-size:34px;}
 .shell-mobile-toggle{
   display:flex;align-items:center;gap:var(--ui-space-2);min-block-size:40px;padding-inline:var(--ui-space-3);
   border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-control);background:var(--ui-surface);
   color:var(--ui-text);font:inherit;font-size:var(--ui-font-secondary);cursor:pointer;
 }
 .shell-mobile-toggle[aria-expanded=true]{background:var(--ui-primary-soft);color:var(--ui-primary-strong);}
 .shell-mobile-toggle svg{inline-size:16px;block-size:16px;}
 .shell-navigation:not(.mobile-open) :is(.shell-nav,.shell-nav-footer){display:none}
 .shell-nav{max-block-size:min(50dvh,360px);padding:8px 12px;gap:10px;scrollbar-gutter:auto}
 .shell-nav-group{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px;flex:none}
 .shell-nav-heading{display:block;grid-column:1/-1;}
 .shell-nav-chevron,.shell-collapse{display:none}
 .shell-nav-link,.shell-advanced{min-block-size:44px}
 .shell-nav-footer{padding:6px 12px 9px}
 .shell-demo-group{max-width:240px}
 .shell-demo{min-block-size:44px}
 .rail-collapsed :is(.shell-brand strong,.shell-nav-label,.shell-nav-heading){display:inline}
 .rail-collapsed .shell-nav-version{display:flex;}
 .rail-collapsed .shell-demo-copy{display:grid}
 .rail-collapsed .shell-brand,.rail-collapsed .shell-nav-link,.rail-collapsed .shell-demo{justify-content:flex-start;padding-inline:10px}
}
</style>
