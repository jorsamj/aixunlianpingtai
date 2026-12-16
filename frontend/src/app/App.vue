<script setup lang="ts">
import {computed,ref,onBeforeUnmount,onMounted,watch} from 'vue';
import {useRoute,useRouter} from 'vue-router';
import {ArrowRight, FolderOpened, Refresh, SwitchButton, User} from '@element-plus/icons-vue';
import {notifyWorkspaceSessionChange,useWorkspace,workspaceSessionNotice} from './main';
import {request,login} from './http';
import {menus,legacyUrl} from './navigation';
import {safeReturnHref} from '../views/native-workspace';
import WorkspaceNavigation from './WorkspaceNavigation.vue';
const store=useWorkspace(),route=useRoute(),router=useRouter(),error=ref('');
const returnToHref=computed(()=>safeReturnHref(route.query.returnTo));
function preference(key:string){
 try{return localStorage.getItem(key)==='1'}catch{return false}
}
const advanced=ref(preference('workspace-navigation-advanced')),collapsed=ref(preference('workspace-navigation-collapsed'));
const version=ref('');
const projectId=computed(()=>String(route.params.projectId||store.projects[0]?.id||''));
const immersive=computed(()=>route.meta.immersive===true);
const projectAllowed=computed(()=>!route.params.projectId||store.projects.some(project=>project.id===route.params.projectId));
watch(projectAllowed,allowed=>{
 if(!allowed&&!store.invalidated)void router.replace({name:'not-found',params:{pathMatch:['unknown-project']}});
});
const nativePreviews:Record<string,string>={
  '质量中心':'quality-centre','部署资源':'conversion-environment','模型配置':'ai-configuration',
  '存储配置':'storage-management','畅联云数据':'changlian-data','服务节点':'service-nodes-native',
  '训练策略':'training-presets',
};
const previewTitle=computed(()=>menus.flatMap(group=>group.pages).find(([,page])=>nativePreviews[page]===route.name)?.[0]);
const subpageTitles:Record<string,string>={
 'algorithm-negative-pool':'算法负样本池','native-cleaning':'自动清洗','scenario-validation':'场景实测',
 'version-delivery-native':'模型交付','external-migration':'新畅联迁移',
 'mother-model-evaluation':'母模型评测',
};
const title=computed(()=>previewTitle.value||subpageTitles[String(route.name)]||(route.name==='overview'?'总览':route.name==='video-tasks'?'视频切帧':route.name==='formal-annotation'?'人工标注':route.name==='labels'?'标签管理':route.name==='ai-create'?'创建 AI 标注任务':route.name==='ai-tasks'?'AI 标注任务':route.name==='external-publish-native'?'外部发布（新畅联交付）':route.name==='platform-integration'?'平台对接':route.name==='migration-center'?'历史数据迁移中心':route.name==='ai-review-native'?'AI 候选审核':route.name==='public-negative-pool'?'项目公共负样本池':route.name==='materials'?'素材库':route.name==='material-upload'?'上传图片':route.name==='material-zip-import'?'ZIP 数据集导入':route.name==='upload-tasks'?'上传任务':route.name==='training-tasks'?'训练任务':route.name==='training-create'?'创建训练任务':route.name==='training-report'||route.name==='version-report'?'训练报告与评测':route.name==='version-conversions'?'转换记录与诊断':route.name==='conversion-create-native'?'创建模型转换':route.name==='conversion-detail-native'?'转换任务详情':route.name==='service-nodes-native'?'服务节点与算力':route.name==='training-environments-native'?'训练环境与母模型':route.name==='algorithms'?'算法库':menus.flatMap(group=>group.pages).find(([,page])=>page===route.params.page)?.[0]||'畅联云算法训练平台'));
const projectLanding = new Set([
 'mother-model-evaluation',
 'overview','algorithms','materials','video-tasks','labels','training-tasks','ai-tasks',
 'public-negative-pool','algorithm-negative-pool','native-cleaning','scenario-validation','training-environments-native','external-migration','migration-center','platform-integration','material-upload','material-zip-import','upload-tasks','training-presets',
]);
function projectChange(id:string){
 const name=String(route.name);
 const menu=menus.flatMap(group=>group.pages).find(([,page])=>activePage(page));
 const fallback=menu?target(menu[1]):{name:'algorithms',params:{}};
 const destination=previewTitle.value||projectLanding.has(name)?{name,params:{}}:fallback;
 void router.push({...destination,params:{...destination.params,projectId:id}});

}
function target(page:string){
 const project={projectId:projectId.value};
 if(page==='算法列表')return {name:'algorithms',params:project};
 if(page==='总览')return {name:'overview',params:project};
 if(page==='视频切帧')return {name:'video-tasks',params:project};
 if(page==='数据集')return {name:'materials',params:project};
 if(page==='自动标注及清洗')return {name:'ai-tasks',params:project};
 if(page==='标签管理')return {name:'labels',params:project};
 if(page==='训练任务')return {name:'training-tasks',params:project};
 if(page==='平台对接')return {name:'platform-integration',params:project};
 if(page==='训练策略')return {name:'training-presets',params:project};
 if(page==='历史数据迁移中心')return {name:'migration-center',params:project};
 const native=nativePreviews[page];
 if(native)return {name:native,params:project};
 return {name:'legacy',params:{...project,page}};
}
function activePage(page:string){
 const destination=target(page);
 if(destination.name===route.name)return destination.name!=='legacy'||route.params.page===page;
 const path=route.path.slice(route.path.indexOf('/projects/')+10).replace(/^[^/]+/,'');
 if(page==='算法列表')return /^\/(algorithms|conversions)(\/|$)/.test(path)||route.name==='external-publish-native';
 if(page==='质量中心')return route.name==='scenario-validation'||route.name==='mother-model-evaluation';
 if(page==='数据集')return path.startsWith('/materials/');
 if(page==='自动标注及清洗')return path.startsWith('/ai/');
 if(page==='训练任务')return path.startsWith('/training/');
 if(page==='服务节点')return path.startsWith('/nodes/');
 if(page==='训练策略')return path.startsWith('/training-presets');
 return page==='平台对接'&&path.startsWith('/platform-integration/');
}
const activeGroup=computed(()=>menus.find(group=>group.pages.some(([,page])=>activePage(page))));
const activeMenu=computed(()=>activeGroup.value?.pages.find(([,page])=>activePage(page)));
const accountProvider=computed(()=>{
 const provider=store.actorKey?JSON.parse(store.actorKey)[0]:'';
 return provider==='local'?'本地账号':provider==='changlian'?'畅联云账号':'已登录';
});
watch(()=>route.path,()=>{
 if(menus.slice(3).some(group=>group.pages.some(([,page])=>activePage(page))))advanced.value=true;
},{immediate:true});
watch([advanced,collapsed],([showAdvanced,folded])=>{
 try{
  localStorage.setItem('workspace-navigation-advanced',showAdvanced?'1':'0');
  localStorage.setItem('workspace-navigation-collapsed',folded?'1':'0');
 }catch{/* Navigation remains operable when preferences cannot be stored. */}
});
async function logout(){if(immersive.value&&!window.dispatchEvent(new Event('workspace-before-logout',{cancelable:true})))return;try{await request('/api/auth/logout',{method:'POST'});notifyWorkspaceSessionChange();store.actorKey='';login()}catch(cause){error.value=(cause as Error).message}}
function refresh(){window.location.reload()}
function returnToSource(){if(returnToHref.value)window.location.assign(returnToHref.value)}
function verifyWorkspace(replacePending=false){
 if(document.visibilityState==='hidden'&&!replacePending)return;
 void store.refreshAccess(replacePending).catch(cause=>{error.value=(cause as Error).message});
}
function windowFocused(){verifyWorkspace()}
let sessionChannel:BroadcastChannel|undefined;
function sessionChanged(){verifyWorkspace(true)}
function pageRestored(event:PageTransitionEvent){if(event.persisted)verifyWorkspace()}
onMounted(async()=>{
 try{await store.load()}
 catch(cause){error.value=(cause as Error).message;return}
 window.addEventListener('focus',windowFocused);
 try{
  sessionChannel=new BroadcastChannel(workspaceSessionNotice);
  sessionChannel.addEventListener('message',sessionChanged);
 }catch{/* Visibility and focus still recheck the session. */}
 window.addEventListener('pageshow',pageRestored);
 document.addEventListener('visibilitychange',windowFocused);
 try{
  const metadata=await request<{version:string}>('/api/system/version');
  if(typeof metadata.version==='string'&&/^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$/.test(metadata.version))version.value=metadata.version;
 }catch{/* The session and routed workspaces do not depend on version metadata. */}
});
onBeforeUnmount(()=>{
 window.removeEventListener('focus',windowFocused);
 sessionChannel?.close();
 window.removeEventListener('pageshow',pageRestored);
 document.removeEventListener('visibilitychange',windowFocused);
});
</script>
<template><div class="application-shell">
 <WorkspaceNavigation v-if="!immersive" v-model:advanced="advanced" v-model:collapsed="collapsed"
   :project-id="projectId" :version="version" :target="target" :active-page="activePage"/>
 <div class="application-main">
  <header class="app-header" :class="{'app-header-immersive':immersive}">
   <div class="app-page-heading">
    <nav v-if="activeGroup" class="app-crumb" aria-label="当前位置">
     <span>{{activeGroup.name}}</span>
     <template v-if="activeMenu&&activeMenu[0]!==title">
      <ArrowRight aria-hidden="true"/>
      <router-link :to="target(activeMenu[1])">{{activeMenu[0]}}</router-link>
     </template>
    </nav>
    <h1 :title="title">{{ title }}</h1>
   </div>
   <div class="session-tools">
    <el-select :model-value="projectId" aria-label="当前项目" placeholder="选择项目" filterable :fit-input-width="true" popper-class="workspace-project-picker" @change="projectChange">
     <template #prefix><el-icon aria-hidden="true"><FolderOpened/></el-icon></template>
     <el-option v-for="project in store.projects" :key="project.id" :label="project.name" :value="project.id"><span class="project-option-label" :title="project.name">{{project.name}}</span></el-option>
    </el-select>
    <span v-if="version" class="app-version" aria-label="平台版本">v{{version}}</span>
    <span v-if="store.username" class="session-user" :title="store.username">
     <span class="session-avatar" aria-hidden="true"><User/></span>
     <span class="session-name"><strong>{{store.username}}</strong><small>{{accountProvider}}</small></span>
    </span>
    <button v-if="returnToHref" class="app-header-action" type="button" aria-label="返回原业务入口" title="返回原业务入口" @click="returnToSource">返回原业务入口</button>
    <button class="app-header-action" type="button" aria-label="刷新页面" title="重新加载当前页面" @click="refresh">
     <Refresh aria-hidden="true"/><span>刷新页面</span>
    </button>
    <button class="app-header-action" type="button" aria-label="退出" title="退出" @click="logout">
     <SwitchButton aria-hidden="true"/><span>退出</span>
    </button>
   </div>
  </header>
  <main class="app-content" :class="{immersive}" :aria-busy="store.checking"><el-alert v-if="error" :title="error" type="error" :closable="false"/>
   <div v-if="projectAllowed&&!store.invalidated" :inert="store.checking">
   <section v-if="route.name==='legacy'" class="legacy-page"><router-link v-if="nativePreviews[String(route.params.page)]" :to="{name:nativePreviews[String(route.params.page)],params:{projectId}}">{{ route.params.page==='服务节点'?'服务节点总览':title+'概览' }}</router-link><router-link v-if="route.params.page==='训练任务'" :to="{name:'training-create',params:{projectId}}">创建训练任务</router-link><router-link v-if="route.params.page==='自动标注及清洗'" :to="{name:'ai-tasks',params:{projectId}}">AI 标注任务</router-link><router-link v-if="route.params.page==='平台对接'" :to="{name:'platform-integration',params:{projectId}}">平台对接配置</router-link><p v-if="route.params.page==='平台对接'">打开平台对接工作台可管理总开关、立即同步、测试连接和查看联调诊断。</p><el-button tag="a" :href="legacyUrl(projectId,String(route.params.page))" type="primary">打开{{ title }}工作台</el-button><router-link :to="target('算法列表')">返回算法库</router-link></section>
   <router-view v-else :key="route.name==='training-create'?route.fullPath:route.name==='formal-annotation'?JSON.stringify([route.path,route.query.selected]):route.path"/>
   </div>
  </main>
 </div>
</div></template>
