<script setup lang="ts">
import {onBeforeUnmount,onMounted,ref} from 'vue';
import {useRoute,useRouter} from 'vue-router';
import NegativePool from '../views/NegativePool.vue';
import NegativePoolCategories from './NegativePoolCategories.vue';
import type {PoolCategory,PoolContext} from '../types/negative-pool';
import {frozenPoolPacket} from '../api/negative-pool';
import {request} from './http';
import {readWorkspaceSession,useWorkspace,workspaceActorKey} from './main';
import {confirmMaterialSelection,readMaterialSelection,saveMaterialSelection} from './material-selection';

const {projectId}=defineProps<{projectId:string}>();
const route=useRoute(),router=useRouter(),workspace=useWorkspace(),actor=workspace.actorKey,controller=new AbortController();
const singleMaterial=typeof route.query.material_id==='string'&&route.query.material_id.trim()?route.query.material_id.trim():'';
const pendingKey='algorithm-negative-pool:'+JSON.stringify([actor,projectId]);
const filters={query:'',labels:[],annotation_state:'',processing_status:'',quality_status:'',storage_source_id:'',
  source_batch_id:'',created_from:'',created_to:''};
let stored:ReturnType<typeof readMaterialSelection>;
try{stored=readMaterialSelection(actor,projectId)}catch{}
const memory:PoolContext['memory']={materials:{filters,page:1,layout:'grid',selectedItems:singleMaterial?[singleMaterial]:[...(stored?.ids??[])]}};
// The workbench parent owns the single category source: the management panel and
// the member filter both read it, so a rename or enable toggle is visible at once
// without a second loader or a global store.
const categories=ref<PoolCategory[]>([]),categoryLoading=ref(false),categoryError=ref('');
const categoryRevision=ref('');
const categoryManaging=ref(false);
async function loadCategories(){
  if(categoryLoading.value)return;
  categoryLoading.value=true;
  try{
    const result=await request<{items:PoolCategory[];category_revision?:string;category_operations_supported?:boolean}>(`/api/v61/projects/${encodeURIComponent(projectId)}/negative-pool/categories`,{signal:controller.signal});
    if(!Array.isArray(result.items))throw new Error('分类响应格式无效');
    categories.value=result.items;categoryError.value='';
    categoryRevision.value=result.category_operations_supported ? result.category_revision||'' : '';
  }catch(cause){if(!controller.signal.aborted)categoryError.value=(cause as Error).message}
  finally{categoryLoading.value=false}
}
const context:PoolContext={
  projectId,actorKey:actor,get:request,signal:controller.signal,memory,
  poolPending:{
    get value(){return JSON.parse(sessionStorage.getItem(pendingKey)||'null')},
    save(value){
      if(!actor)throw new Error('无法确认当前登录账号');
      if(value)sessionStorage.setItem(pendingKey,JSON.stringify(value));
      else sessionStorage.removeItem(pendingKey);
    },
  },
  createOperationId(){
    return Array.from(crypto.getRandomValues(new Uint8Array(16)),byte=>byte.toString(16).padStart(2,'0')).join('');
  },
  async poolWrite(value){
    const packet=frozenPoolPacket(value);
    if(!packet||packet.project_id!==projectId||!actor||workspaceActorKey(await readWorkspaceSession(controller.signal))!==actor)
      throw new Error('负样本池项目或登录账号已变化');
    const {project_id,...body}=packet;
    return request(`/api/v61/projects/${encodeURIComponent(project_id)}/negative-pool/members`,
      {method:'POST',signal:controller.signal,body:JSON.stringify(body)});
  },
  verifyMaterialSelection:singleMaterial?undefined:async (ids,signal)=>{
    if(!stored||workspace.actorKey!==actor||
      await confirmMaterialSelection(projectId,ids,signal)!==stored.revision||
      workspace.actorKey!==actor)
      throw new Error('素材库修订已变化，请返回素材库重新选择。');
  },
  legacyPool(){void router.push({name:'materials',params:{projectId}})},
  openMaterials(){
    const remaining=memory.materials?.selectedItems||[];
    if(stored&&remaining.length!==stored.ids.length&&workspace.actorKey===actor){
      try{
        const current=readMaterialSelection(actor,projectId);
        if(JSON.stringify(current)===JSON.stringify(stored))
          saveMaterialSelection(actor,projectId,remaining,stored.revision);
      }catch{}
    }
    void router.push({name:'materials',params:{projectId}});
  },
};
onMounted(()=>void loadCategories());
onBeforeUnmount(()=>controller.abort());
</script>

<template>
 <nav class="material-pool-controls algorithm-pool-nav" aria-label="负样本池导航">
  <router-link :to="{name:'materials',params:{projectId}}">素材库</router-link>
  <router-link :to="{name:'public-negative-pool',params:{projectId}}">项目公共负样本池</router-link>
  <span aria-current="page">算法负样本池</span>
  <el-button @click="categoryManaging=true">管理分类</el-button>
 </nav>
 <el-dialog v-model="categoryManaging" title="负样本分类管理" width="min(960px,95vw)" align-center append-to-body>
  <NegativePoolCategories :project-id="projectId" :categories="categories" :revision="categoryRevision" :loading="categoryLoading" :read-error="categoryError"
   @refresh="loadCategories"/>
 </el-dialog>
 <el-alert v-if="categoryError" :title="`分类读取失败：${categoryError}`" type="warning" :closable="false"/>
 <NegativePool standalone :context="context" :pool-categories="categories"/>
</template>

<style scoped>
@media(min-width:1000px){
 .algorithm-pool-nav{display:flex;align-items:center;gap:16px;margin-bottom:8px}
 .algorithm-pool-nav>:is(a,span){white-space:nowrap}
 .algorithm-pool-nav>[aria-current=page]{color:var(--ui-primary-strong);font-weight:650}
 .algorithm-pool-nav>.el-button{margin-inline-start:auto}
}
</style>
