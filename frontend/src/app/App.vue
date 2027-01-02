<script setup lang="ts">
import {computed,ref,onBeforeUnmount,onMounted,watch} from 'vue';
import {useRoute,useRouter,type LocationQuery} from 'vue-router';
import {ArrowDown, ArrowRight, FolderOpened, Refresh, SwitchButton, User} from '@element-plus/icons-vue';
import {notifyWorkspaceSessionChange,useWorkspace,workspaceSessionNotice} from './main';
import {request,login} from './http';
import {menus,legacyUrl} from './navigation';
import {safeReturnHref} from '../views/native-workspace';
import WorkspaceNavigation from './WorkspaceNavigation.vue';
import WorkspaceBackButton from '../components/WorkspaceBackButton.vue';
import AsyncLoadFeedback from '../components/AsyncLoadFeedback.vue';
import {asyncLoadState,reloadFrontendPage} from './async-load';
import {scheduleModalLockRelease} from './modal-lock';
const store=useWorkspace(),route=useRoute(),router=useRouter(),error=ref(''),accessUnavailable=ref(false);
const globalAsyncFailure=computed(()=>asyncLoadState.globalFailure&&!Object.keys(asyncLoadState.localFailures).length?asyncLoadState.globalFailure:null);
const returnToHref=computed(()=>safeReturnHref(route.query.returnTo));
function preference(key:string){
 try{return localStorage.getItem(key)==='1'}catch{return false}
}
const advanced=ref(preference('workspace-navigation-advanced')),collapsed=ref(preference('workspace-navigation-collapsed'));
const version=ref('');
const projectId=computed(()=>String(route.params.projectId||store.projects[0]?.id||''));
const sampleLibrary=computed(()=>route.name==='materials'||route.name==='public-negative-pool');
const positiveSamples=computed(()=>route.name==='materials'&&route.query.sample_kind==='positive');
const negativeSamples=computed(()=>route.name==='public-negative-pool'||route.query.sample_kind==='negative');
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
 'algorithm-negative-pool':'算法负样本池','scenario-validation':'场景实测',
 'version-delivery-native':'模型交付','external-migration':'新畅联迁移',
 'mother-model-evaluation':'母模型评测',
};
const title=computed(()=>previewTitle.value||subpageTitles[String(route.name)]||(route.name==='overview'?'总览':route.name==='video-tasks'?'视频切帧':route.name==='formal-annotation'?'人工标注':route.name==='labels'?'标签管理':route.name==='ai-create'?'创建 AI 标注任务':route.name==='ai-tasks'||route.name==='native-cleaning'?'自动标注及清洗':route.name==='external-publish-native'?'外部发布（新畅联交付）':route.name==='platform-integration'?'平台对接':route.name==='migration-center'?'历史数据迁移中心':route.name==='ai-review-native'?'AI 候选审核':sampleLibrary.value?'素材库':route.name==='material-upload'?'上传图片':route.name==='material-zip-import'?'ZIP 数据集导入':route.name==='upload-tasks'?'上传任务':route.name==='training-tasks'?'训练任务':route.name==='training-create'?'创建训练任务':route.name==='training-report'||route.name==='version-report'?'训练报告与评测':route.name==='version-conversions'?'转换记录与诊断':route.name==='conversion-create-native'?'创建模型转换':route.name==='conversion-detail-native'?'转换任务详情':route.name==='service-nodes-native'?'服务节点与算力':route.name==='training-environments-native'?'训练环境与母模型':route.name==='algorithms'?'算法库':menus.flatMap(group=>group.pages).find(([,page])=>page===route.params.page)?.[0]||'畅联云算法训练平台'));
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
const backNames:Record<string,string>={
 materials:'素材库','material-upload':'上传图片','material-zip-import':'ZIP 数据集导入','upload-tasks':'上传任务','formal-annotation':'人工标注',
 'public-negative-pool':'项目公共负样本池','algorithm-negative-pool':'算法负样本池','ai-tasks':'AI 标注任务','ai-create':'创建 AI 标注任务',
 'ai-review-native':'AI 候选审核','native-cleaning':'自动清洗','algorithms':'算法库','quality-centre':'质量中心',
 'training-tasks':'训练任务','training-create':'创建训练任务','training-report':'训练报告','version-report':'训练报告',
 'version-conversions':'转换记录与诊断','conversion-create-native':'创建模型转换','conversion-detail-native':'转换任务详情',
 'version-delivery-native':'模型交付','external-publish-native':'外部发布','mother-model-evaluation':'母模型评测',
 'scenario-validation':'场景实测','platform-integration':'平台对接','service-nodes-native':'服务节点与算力',
 'training-environments-native':'训练环境与母模型','labels':'标签管理','migration-center':'历史数据迁移中心',
 'external-migration':'平台对接','video-tasks':'视频切帧','training-presets':'训练策略','storage-management':'存储管理',
};
const legacyPages:Record<string,string>={
 数据集:'素材库',算法列表:'算法库',训练任务:'训练任务',质量中心:'质量中心',自动标注及清洗:'AI 标注与清洗',
 标签管理:'标签管理',视频切帧:'视频切帧',平台对接:'平台对接',历史数据迁移中心:'历史数据迁移中心',
 服务节点:'服务节点',部署资源:'模型转换环境',模型配置:'模型配置',存储配置:'存储管理',畅联云数据:'畅联云数据',训练策略:'训练策略',
};
const materialQueryKeys=['query','label','annotation_state','sample_kind','processing_status','quality_status','storage_source_id','source_batch_id','created_from','created_to','dataset_id','page','layout','density','detail'];
function stringQuery(source:LocationQuery,keys?:string[]){
 const result:Record<string,string|string[]>={};
 for(const [key,value] of Object.entries(source)){
  if(keys&&!keys.includes(key))continue;
  if(typeof value==='string'&&value)result[key]=value;
  // A repeated label is a real business scope. Preserve only whitelisted
  // arrays; never copy arbitrary router state or positional query twice.
  else if(key==='label'&&Array.isArray(value)){
   const values=[...new Set(value.filter((item):item is string=>typeof item==='string'&&!!item))];
   if(values.length)result[key]=values;
  }
 }
 return result;
}
function resolvedPath(name:string,params:Record<string,string>,query?:LocationQuery|Record<string,string>){
 return router.resolve({name:name as never,params:params as never,query:(query||{}) as never}).fullPath;
}
function backPath(value:unknown){
 if(typeof value!=='string'||!value.startsWith('/projects/'))return null;
 const target=router.resolve(value);
 if(!target.matched.length||String(target.params.projectId||'')!==projectId.value)return null;
 return {fullPath:target.fullPath,name:typeof target.name==='string'?target.name:''};
}
function backLabel(name:string){return backNames[name]?`返回${backNames[name]}`:'返回上一级';}
function legacyLabel(href:string){
 try{
  const value=new URL(href,window.location.origin);
  const page=value.searchParams.get('page')||'';
  return page?`返回旧版${legacyPages[page]||page}`:'返回旧版工作区';
 }catch{return '返回旧版工作区';}
}
function materialParent(){
 const query=stringQuery(route.query,materialQueryKeys);
 if(returnToHref.value)query.returnTo=returnToHref.value;
 return resolvedPath('materials',{projectId:projectId.value},query);
}
const positiveSamplesHref=computed(()=>{
 const previous=route.name==='materials'?route:backPath(route.query.back);
 const query=previous?.name==='materials'?{...router.resolve(previous.fullPath).query}:{};
 if(query.sample_kind!=='positive'){
  for(const key of ['annotation_state','processing_status','page','detail','return_scroll'])delete query[key];
 }
 for(const key of ['upload','create','material_scope','annotation_return'])delete query[key];
 return {name:'materials',params:{projectId:projectId.value},query:{...query,sample_kind:'positive'}};
});
const publicSamplesHref=computed(()=>route.name==='public-negative-pool'?route.fullPath:{
 name:'public-negative-pool',params:{projectId:projectId.value},query:{
  back:route.fullPath,...(returnToHref.value?{returnTo:returnToHref.value}:{}),
 },
});
function openPublicSamples(event:MouseEvent, navigate:(event?:MouseEvent)=>void){
 if(route.name==='materials'&&!event.defaultPrevented&&event.button===0&&!event.ctrlKey&&!event.metaKey&&!event.shiftKey&&!event.altKey){
  event.preventDefault();
  const query:Record<string,string>={back:route.fullPath,return_scroll:String(Math.max(0,Math.round(window.scrollY)))};
  if(returnToHref.value)query.returnTo=returnToHref.value;
  void router.push({name:'public-negative-pool',params:{projectId:projectId.value},query});
  return;
 }
 navigate(event);
}
function algorithmsParent(){
 const query=stringQuery(route.query,['algorithm','version','algorithm_name','version_name']);
 const algorithm=query.algorithm||String(route.params.algorithmId||route.query.algorithm||'');
 const version=query.version||String(route.params.versionId||route.query.version||'');
 if(algorithm)query.algorithm=algorithm;
 if(version)query.version=version;
 return {to:resolvedPath('algorithms',{projectId:projectId.value},algorithm?query:{}),label:version?'返回算法版本':'返回算法库'};
}
function defaultParent(){
 const name=String(route.name||''),pid=projectId.value;
 if(['material-upload','material-zip-import','upload-tasks','formal-annotation','public-negative-pool','algorithm-negative-pool'].includes(name))
  return {label:'返回素材库',to:materialParent()};
 if(['ai-create','ai-review-native'].includes(name))
  return {label:'返回AI标注任务',to:resolvedPath('ai-tasks',{projectId:pid})};
 if(name==='training-create'){
  const algorithm=typeof route.query.algorithm==='string'?route.query.algorithm:'';
  const version=typeof route.query.source_version==='string'?route.query.source_version:'';
  if(algorithm&&version)
   return {label:'返回训练报告',to:resolvedPath('version-report',{projectId:pid,algorithmId:algorithm,versionId:version},{tab:'iteration'})};
  if(algorithm)return {label:'返回算法库',to:resolvedPath('algorithms',{projectId:pid},{algorithm})};
  return {label:'返回训练任务',to:resolvedPath('training-tasks',{projectId:pid})};
 }
 if(name==='training-report'||name==='version-report'){
  const algorithm=String(route.params.algorithmId||route.query.algorithm||'');
  const version=String(route.params.versionId||route.query.version||'');
  if(algorithm&&version)return algorithmsParent();
  return {label:'返回训练任务',to:resolvedPath('training-tasks',{projectId:pid})};
 }
 if(['version-conversions','version-delivery-native','external-publish-native'].includes(name)){
  const algorithm=String(route.params.algorithmId||route.query.algorithm||'');
  const version=String(route.params.versionId||route.query.version||'');
  if(algorithm&&version)
   return {label:'返回算法版本',to:resolvedPath('algorithms',{projectId:pid},{algorithm,version})};
  return {label:'返回算法库',to:resolvedPath('algorithms',{projectId:pid})};
 }
 if(['conversion-create-native','conversion-detail-native'].includes(name)){
  const algorithm=String(route.params.algorithmId||route.query.algorithm||'');
  const version=String(route.params.versionId||route.query.version||'');
  if(algorithm&&version)
   return {label:'返回转换记录',to:resolvedPath('version-conversions',{projectId:pid,algorithmId:algorithm,versionId:version})};
  return {label:'返回算法库',to:resolvedPath('algorithms',{projectId:pid})};
 }
  if(['scenario-validation','mother-model-evaluation'].includes(name))
  return {label:'返回质量中心',to:resolvedPath('quality-centre',{projectId:pid})};
 if(name==='training-environments-native')
  return {label:'返回服务节点',to:resolvedPath('service-nodes-native',{projectId:pid})};
 if(name==='external-migration')
  return {label:'返回平台对接',to:resolvedPath('platform-integration',{projectId:pid})};
 return null;
}
const primaryBack=computed<{label:string;to?:string;href?:string}|null>(()=>{
 const internal=backPath(route.query.back);
 if(internal){
  const returnScroll=route.query.return_scroll;
  if(internal.name==='materials'&&typeof returnScroll==='string'&&/^\d+$/.test(returnScroll)){
   const target=router.resolve(internal.fullPath);
   const query:LocationQuery={...target.query,return_scroll:returnScroll};
   if(route.name==='formal-annotation'&&typeof route.query.selected==='string')query.annotation_return=route.query.selected;
   else delete query.annotation_return;
   return {label:backLabel(internal.name),to:resolvedPath(
    internal.name,{projectId:projectId.value},query,
   )};
  }
  return {label:backLabel(internal.name),to:internal.fullPath};
 }
 const parent=defaultParent();
 if(parent)return parent;
 if(returnToHref.value)return {label:legacyLabel(returnToHref.value),href:returnToHref.value};
 return null;
});
const compatBack=computed(()=>{
 if(!returnToHref.value||primaryBack.value?.href===returnToHref.value)return null;
 return {label:legacyLabel(returnToHref.value),href:returnToHref.value};
});
function followBack(target:{label:string;to?:string;href?:string}|null){
 if(!target)return;
 if(target.to){void router.push(target.to);return}
 if(target.href)followExternal(target.href);
}
const legacyEntryUrl=computed(()=>{
 const page=activeMenu.value?.[1] || (route.name==='legacy'?String(route.params.page||''):'总览');
 const algorithm=String(route.params.algorithmId||route.query.algorithm||route.query.algorithm_id||'');
 const version=String(route.params.versionId||route.query.version||route.query.version_id||'');
 return legacyUrl(projectId.value,page,algorithm,version);
});
const accountProvider=computed(()=>{
  const provider=store.actorKey?JSON.parse(store.actorKey)[0]:'';
  return provider==='local'?'本地账号':provider==='changlian'?'畅联云账号':'已登录';
});
const singleProject=computed(()=>!store.checking&&!store.invalidated&&!accessUnavailable.value&&store.projects.length===1&&store.projects[0].id===projectId.value?store.projects[0]:null);
const pageOwnsTitle=computed(()=>['algorithms','training-tasks','materials','video-tasks','labels'].includes(String(route.name)));
watch(()=>route.path,()=>{
 if(menus.slice(3).some(group=>group.pages.some(([,page])=>activePage(page))))advanced.value=true;
},{immediate:true});
watch([advanced,collapsed],([showAdvanced,folded])=>{
 try{
  localStorage.setItem('workspace-navigation-advanced',showAdvanced?'1':'0');
  localStorage.setItem('workspace-navigation-collapsed',folded?'1':'0');
 }catch{/* Navigation remains operable when preferences cannot be stored. */}
});
async function logout(){if(!window.dispatchEvent(new Event('workspace-before-leave',{cancelable:true})))return;try{await request('/api/auth/logout',{method:'POST'});notifyWorkspaceSessionChange();store.actorKey='';login()}catch(cause){error.value=(cause as Error).message}}
function refresh(){window.location.reload()}
function followExternal(href:string){
 if(!href)return;
 // Compatibility-host navigation asks the owning page's unsaved guard once.
 if(!window.dispatchEvent(new Event('workspace-before-leave',{cancelable:true})))return;
 window.location.assign(href);
}
function verifyWorkspace(replacePending=false){
 if(document.visibilityState==='hidden'&&!replacePending)return;
 accessUnavailable.value=false;
 void store.refreshAccess(replacePending).then(()=>{accessUnavailable.value=false;error.value=''}).catch(cause=>{accessUnavailable.value=true;error.value=(cause as Error).message});
}
function windowFocused(){verifyWorkspace()}
let sessionChannel:BroadcastChannel|undefined;
function sessionChanged(){verifyWorkspace(true)}
function pageRestored(event:PageTransitionEvent){if(event.persisted)verifyWorkspace()}
function releaseStaleModalLock(event:Event){
 const target=event.target;
 if(!(target instanceof Element)||!target.closest('.el-overlay,.el-drawer'))return;
 scheduleModalLockRelease();
}
onMounted(async()=>{
 try{await store.load()}
 catch(cause){accessUnavailable.value=true;error.value=(cause as Error).message;return}
 window.addEventListener('focus',windowFocused);
 try{
  sessionChannel=new BroadcastChannel(workspaceSessionNotice);
  sessionChannel.addEventListener('message',sessionChanged);
 }catch{/* Visibility and focus still recheck the session. */}
 window.addEventListener('pageshow',pageRestored);
 document.addEventListener('visibilitychange',windowFocused);
 document.addEventListener('animationend',releaseStaleModalLock,true);
 document.addEventListener('transitionend',releaseStaleModalLock,true);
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
 document.removeEventListener('animationend',releaseStaleModalLock,true);
 document.removeEventListener('transitionend',releaseStaleModalLock,true);
});
</script>
<template><div class="application-shell" :style="{'--app-sidebar-size':collapsed?'var(--ui-shell-rail-compact)':'var(--ui-shell-rail)'}">
 <WorkspaceNavigation v-if="!immersive" v-model:advanced="advanced" v-model:collapsed="collapsed"
   :project-id="projectId" :version="version" :target="target" :active-page="activePage" :legacy-href="legacyEntryUrl"/>
 <div class="application-main">
  <header class="app-header" :class="{'app-header-immersive':immersive,'app-header-page-title':pageOwnsTitle}">
   <div class="app-page-heading">
    <nav v-if="activeGroup" class="app-crumb" aria-label="当前位置">
     <span>{{activeGroup.name}}</span>
     <template v-if="activeMenu&&activeMenu[0]!==title">
      <ArrowRight aria-hidden="true"/>
      <router-link :to="target(activeMenu[1])">{{activeMenu[0]}}</router-link>
     </template>
    </nav>
    <div class="app-title-row">
     <WorkspaceBackButton v-if="primaryBack" :label="primaryBack.label" @click="followBack(primaryBack)"/>
     <h1 v-if="!pageOwnsTitle" :title="title">{{ title }}</h1>
     <div id="workspace-page-actions" class="app-page-actions"></div>
    </div>
   </div>
   <div class="session-tools">
    <span v-if="singleProject" class="project-identity" role="status" aria-label="当前项目" :title="singleProject.name"><FolderOpened aria-hidden="true"/><strong>{{singleProject.name}}</strong></span>
    <el-select v-else :model-value="projectId" aria-label="当前项目" placeholder="选择项目" filterable :fit-input-width="true" popper-class="workspace-project-picker" @change="projectChange">
     <template #prefix><el-icon aria-hidden="true"><FolderOpened/></el-icon></template>
     <el-option v-for="project in store.projects" :key="project.id" :label="project.name" :value="project.id"><span class="project-option-label" :title="project.name">{{project.name}}</span></el-option>
    </el-select>
    <span v-if="version" class="app-version" aria-label="平台版本">v{{version}}</span>
    <el-dropdown v-if="compatBack" trigger="click" placement="bottom-end" @command="followExternal">
     <el-button class="app-header-more workspace-action-ghost" :icon="ArrowDown" aria-label="更多兼容入口" title="更多兼容入口">更多</el-button>
     <template #dropdown><el-dropdown-menu>
      <el-dropdown-item><a :href="compatBack.href" tabindex="-1" @click.prevent="followExternal(compatBack.href)">{{compatBack.label}}</a></el-dropdown-item>
     </el-dropdown-menu></template>
    </el-dropdown>
    <span v-if="store.username" class="session-user" :title="store.username">
     <span class="session-avatar" aria-hidden="true"><User/></span>
     <span class="session-name"><strong>{{store.username}}</strong><small>{{accountProvider}}</small></span>
    </span>
    <button class="app-header-action" type="button" aria-label="刷新页面" title="重新加载当前页面" @click="refresh">
     <Refresh aria-hidden="true"/><span>刷新页面</span>
    </button>
    <button class="app-header-action" type="button" aria-label="退出" title="退出" @click="logout">
     <SwitchButton aria-hidden="true"/><span>退出</span>
    </button>
   </div>
  </header>
  <main class="app-content" :class="{immersive}" :aria-busy="store.checking">
   <AsyncLoadFeedback v-if="globalAsyncFailure" phase="error" :label="globalAsyncFailure.label" :failure="globalAsyncFailure" @refresh="reloadFrontendPage"/>
   <el-alert v-if="error" :title="error" type="error" :closable="false"/>
   <div v-if="projectAllowed&&!store.invalidated" :inert="store.checking">
   <nav v-if="sampleLibrary" class="sample-library-tabs" aria-label="素材库样本分类">
    <router-link :to="positiveSamplesHref" custom v-slot="{href,navigate}">
     <a :href="href" :aria-current="positiveSamples?'page':undefined" @click="navigate">正样本</a>
    </router-link>
    <router-link :to="publicSamplesHref" custom v-slot="{href,navigate}">
     <a :href="href" :aria-current="negativeSamples?'page':undefined" @click="openPublicSamples($event,navigate)">负样本</a>
    </router-link>
   </nav>
   <section v-if="route.name==='legacy'" class="legacy-page"><router-link v-if="nativePreviews[String(route.params.page)]" :to="{name:nativePreviews[String(route.params.page)],params:{projectId}}">{{ route.params.page==='服务节点'?'服务节点总览':title+'概览' }}</router-link><router-link v-if="route.params.page==='训练任务'" :to="{name:'training-create',params:{projectId}}">创建训练任务</router-link><router-link v-if="route.params.page==='自动标注及清洗'" :to="{name:'ai-tasks',params:{projectId}}">AI 标注任务</router-link><router-link v-if="route.params.page==='平台对接'" :to="{name:'platform-integration',params:{projectId}}">平台对接配置</router-link><p v-if="route.params.page==='平台对接'">打开平台对接工作台可管理总开关、立即同步、测试连接和查看联调诊断。</p><el-button tag="a" :href="legacyUrl(projectId,String(route.params.page))" type="primary">打开{{ title }}工作台</el-button><router-link :to="target('算法列表')">返回算法库</router-link></section>
   <router-view v-else :key="route.name==='training-create'?route.fullPath:route.name==='formal-annotation'?JSON.stringify([route.path,route.query.selected]):route.path"/>
   </div>
  </main>
 </div>
</div></template>

<style scoped>
.sample-library-tabs{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px;max-width:460px;margin:0 0 12px;padding:4px;border:1px solid var(--ui-border);border-radius:var(--ui-radius-control);background:var(--workspace-surface)}
.sample-library-tabs a{display:flex;align-items:center;justify-content:center;min-height:38px;border-radius:var(--ui-radius-control);color:var(--ui-text-secondary);font-size:15px;font-weight:650;text-decoration:none}
.sample-library-tabs a[aria-current=page]{background:var(--el-fill-color);color:var(--ui-primary-strong)}
.sample-library-tabs a:hover{color:var(--ui-primary-strong)}
.sample-library-tabs a:focus-visible{outline:2px solid var(--ui-primary);outline-offset:1px}
</style>
