<script setup lang="ts">
import {computed,ref,onMounted} from 'vue';
import {useRoute,useRouter} from 'vue-router';
import {useWorkspace} from './main';
import {request,login} from './http';
import {menus,legacyUrl} from './navigation';
const store=useWorkspace(),route=useRoute(),router=useRouter(),error=ref(''),advanced=ref(false);
const projectId=computed(()=>String(route.params.projectId||store.projects[0]?.id||''));
const immersive=computed(()=>route.meta.immersive===true);
const nativePreviews:Record<string,string>={
  '质量中心':'quality-centre','部署资源':'conversion-environment','模型配置':'ai-configuration',
  '存储配置':'storage-management','畅联云数据':'changlian-data','服务节点':'service-nodes-native',
};
const previewTitle=computed(()=>menus.flatMap(group=>group.pages).find(([,page])=>nativePreviews[page]===route.name)?.[0]);
const title=computed(()=>previewTitle.value||(route.name==='overview'?'总览':route.name==='video-tasks'?'视频切帧':route.name==='formal-annotation'?'人工标注':route.name==='labels'?'标签管理':route.name==='ai-create'?'创建 AI 标注任务':route.name==='ai-tasks'?'AI 标注任务':route.name==='external-publish-native'?'外部发布（新畅联交付）':route.name==='platform-integration'?'平台对接':route.name==='migration-center'?'历史数据迁移中心':route.name==='ai-review-native'?'AI 候选审核':route.name==='public-negative-pool'?'项目公共负样本池':route.name==='materials'?'素材库':route.name==='material-upload'?'上传图片':route.name==='material-zip-import'?'ZIP 数据集导入':route.name==='upload-tasks'?'上传任务':route.name==='training-tasks'?'训练任务':route.name==='training-create'?'创建训练任务':route.name==='training-report'||route.name==='version-report'?'训练报告与评测':route.name==='version-conversions'?'转换记录与诊断':route.name==='conversion-create-native'?'创建模型转换':route.name==='conversion-detail-native'?'转换任务详情':route.name==='service-nodes-native'?'服务节点与算力':route.name==='training-environments-native'?'训练环境与母模型':route.name==='algorithms'?'算法库':menus.flatMap(group=>group.pages).find(([,page])=>page===route.params.page)?.[0]||'畅联云算法训练平台'));
function projectChange(id:string){void router.push({name:previewTitle.value?route.name as string:route.name==='migration-center'?'migration-center':route.name==='public-negative-pool'?'public-negative-pool':route.name==='materials'?'materials':route.name==='video-tasks'?'video-tasks':route.name==='overview'?'overview':'algorithms',params:{projectId:id}})}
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
 if(page==='历史数据迁移中心')return {name:'migration-center',params:project};
 const native=nativePreviews[page];
 if(native)return {name:native,params:project};
 return {name:'legacy',params:{...project,page}};
}
async function logout(){if(immersive.value&&!window.dispatchEvent(new Event('workspace-before-logout',{cancelable:true})))return;try{await request('/api/auth/logout',{method:'POST'});store.actorKey='';login()}catch(cause){error.value=(cause as Error).message}}
onMounted(()=>{void store.load().catch(cause=>{error.value=cause.message})});
</script>
<template><div class="application-shell">
 <aside v-if="!immersive" class="sidebar"><a class="brand" href="/app/"><span class="brand-name">畅联云</span><span class="brand-caption">算法训练平台</span></a>
  <nav v-if="projectId" aria-label="主导航"><template v-for="(group,index) in menus" :key="group.name"><section v-if="index<3||advanced"><h2>{{ group.name }}</h2><router-link v-for="[label,page] in group.pages" :key="page" :to="target(page)" :aria-current="title===label||(page==='自动标注及清洗'&&['ai-tasks','ai-create'].includes(String(route.name)))?'page':undefined">{{ label }}<small v-if="target(page).name==='legacy'">原系统</small></router-link></section><el-button v-if="index===2" text @click="advanced=!advanced">{{ advanced?'收起高级功能':'展开高级功能' }}</el-button></template></nav>
  <a class="demo-link" :href="legacyUrl(projectId,'AI算法底座')">AI算法底座 · 独立业务演示系统</a>
 </aside>
 <div class="application-main">
  <header class="app-header">
   <div class="app-page-heading">
    <p>{{ store.projects.find(p=>p.id===projectId)?.name||'项目' }}</p>
    <h1>{{ title }}</h1>
   </div>
   <div class="session-tools">
    <el-select :model-value="projectId" aria-label="当前项目" @change="projectChange">
     <el-option v-for="project in store.projects" :key="project.id" :label="project.name" :value="project.id"/>
    </el-select>
    <span class="session-user">{{ store.username }}</span>
    <el-button text @click="logout">退出</el-button>
   </div>
  </header>
  <main class="app-content" :class="{immersive}"><el-alert v-if="error" :title="error" type="error" :closable="false"/>
   <section v-if="route.name==='legacy'" class="legacy-page"><h2>{{ title }}</h2><router-link v-if="nativePreviews[String(route.params.page)]" :to="{name:nativePreviews[String(route.params.page)],params:{projectId}}">试用 {{ title }} 原生页面</router-link><router-link v-if="route.params.page==='训练任务'" :to="{name:'training-create',params:{projectId}}">原生创建训练任务</router-link><router-link v-if="route.params.page==='自动标注及清洗'" :to="{name:'ai-tasks',params:{projectId}}">AI 标注任务</router-link><router-link v-if="route.params.page==='服务节点'" :to="{name:'service-nodes-native',params:{projectId}}">原生服务节点只读总览</router-link><router-link v-if="route.params.page==='平台对接'" :to="{name:'platform-integration',params:{projectId}}">原生平台对接（配置读取与既有保存契约）</router-link><p v-if="route.params.page==='平台对接'">平台对接已提供原生配置入口；原页面仍提供总开关、立即同步、连接测试与联调诊断。</p><p v-else-if="!nativePreviews[String(route.params.page)]">此入口仍使用原系统。</p><el-button tag="a" :href="legacyUrl(projectId,String(route.params.page))" type="primary">进入原{{ title }}</el-button><router-link :to="target('算法列表')">返回算法库</router-link></section>
   <router-view v-else :key="route.name==='training-create'?route.fullPath:route.path"/>
  </main>
 </div>
</div></template>
