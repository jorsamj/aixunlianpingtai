<script setup lang="ts">
import {computed,onBeforeUnmount,ref} from 'vue';
import {useRoute,useRouter} from 'vue-router';
import {Collection, Files, MagicStick, Refresh, Upload} from '@element-plus/icons-vue';
import MaterialLibrary from '../views/MaterialLibrary.vue';
import MaterialBatchGovernance from '../components/MaterialBatchGovernance.vue';
import MaterialDatasets from '../components/MaterialDatasets.vue';
import OverflowActionMenu from '../components/OverflowActionMenu.vue';
import type {MaterialContext,MaterialFilters,MaterialHistory,MaterialMemory} from '../types/materials';
import {request} from './http';
import {useWorkspace} from './main';
import {legacyUrl} from './navigation';
import {safeReturnHref} from '../views/native-workspace';
import {freezeAiMaterials,summarizeAiMaterials} from '../api/ai-annotation-create';
import {browseError} from '../api/model-browse';
import {materialSelectionKey,readMaterialSelection,saveMaterialSelection,startAnnotationQueue,validMaterialRevision} from './material-selection';

const route=useRoute(),router=useRouter(),controller=new AbortController();
const returnToHref=computed(()=>safeReturnHref(route.query.returnTo));
onBeforeUnmount(()=>controller.abort());
const projectId=String(route.params.projectId);
const workspace=useWorkspace(),actorKey=workspace.actorKey;
const compactMedia=window.matchMedia('(max-width: 600px)');
const compact=ref(compactMedia.matches);
function updateCompact(event:MediaQueryListEvent){compact.value=event.matches}
compactMedia.addEventListener('change',updateCompact);
onBeforeUnmount(()=>compactMedia.removeEventListener('change',updateCompact));
const selectionKey=materialSelectionKey(actorKey,projectId);
const storageFailed=ref(false);
const aiHandoffError=ref('');
const aiHandoffBusy=ref(false);
const filterKeys=['query','label','annotation_state','quality_status','storage_source_id','source_batch_id','created_from','created_to','dataset_id'] as const;
const queryValue=(key:string)=>typeof route.query[key]==='string'?route.query[key] as string:'';
const filters=Object.fromEntries(filterKeys.map(key=>[key,queryValue(key)])) as unknown as MaterialFilters;
const page=Number(queryValue('page'));
const returnScroll=Math.max(0,Math.min(Number(queryValue('return_scroll'))||0,1000000));
let restoredExplicit:string[]|undefined;
let explicitRevision:number|undefined;
const scopeKey=selectionKey+':filtered';
let filteredScope:{filters?:MaterialFilters;excludedItems?:string[];selectionRevision?:number}|undefined;
try {
  const stored=readMaterialSelection(actorKey,projectId);
  if(stored){
    explicitRevision=stored.revision;
    restoredExplicit=stored.ids;
  }
  filteredScope=JSON.parse(sessionStorage.getItem(scopeKey)||'null')||undefined;
}catch{storageFailed.value=true}
const restoredScope=!!actorKey&&!restoredExplicit&&validMaterialRevision(filteredScope?.selectionRevision)&&
  filteredScope?.filters&&filterKeys.every(key=>(filteredScope?.filters?.[key]??'')===filters[key]);
let current:MaterialMemory={
  filters,page:Number.isSafeInteger(page)&&page>=1?page:1,
  layout:queryValue('layout')==='list'?'list':'grid',detailId:queryValue('detail'),selectedItems:[],restoredExplicit,explicitRevision,
  filteredAll:!!restoredScope,
  excludedItems:restoredScope&&Array.isArray(filteredScope?.excludedItems)?filteredScope.excludedItems:[],
  selectionRevision:restoredScope?filteredScope?.selectionRevision:undefined,
};
const library=ref<InstanceType<typeof MaterialLibrary>>();
const governance=ref(false),governanceScope=ref<{ids:string[];filters:MaterialFilters;excluded?:string[];revision?:number}>();
const datasets=ref(false),datasetSelection=ref<string[]>([]);
const datasetFilters=ref<MaterialFilters>(filters);
const datasetExclusions=ref<string[]>();
function openDatasets(){
  datasetSelection.value=[...current.selectedItems];datasetFilters.value={...current.filters};
  datasetExclusions.value=current.filteredAll?[...(current.excludedItems||[])]:undefined;datasets.value=true;
}

function routeQuery(value:MaterialMemory):Record<string,string> {
  const query:Record<string,string>={};
  for(const key of filterKeys)if(value.filters[key])query[key]=value.filters[key];
  if(value.page>1)query.page=String(value.page);
  if(value.layout==='list')query.layout='list';
  if(value.detailId)query.detail=value.detailId;
  return query;
}

function original(action:string,page='数据集',id=''){
  const extra=new URLSearchParams({return_query:new URLSearchParams(routeQuery(current)).toString()});
  if(id)extra.set('material_id',id);
  return legacyUrl(projectId,page,'','',action)+'&'+extra;
}

const context:MaterialContext={
  projectId,actorKey:workspace.actorKey,signal:controller.signal,get:request,
  memory:{
    get materials(){return current},
    set materials(value:MaterialMemory|undefined){
      if(!value||controller.signal.aborted||workspace.actorKey!==actorKey)return;
      if(actorKey&&!value.restoredExplicit&&(value.selectedItems!==current.selectedItems||value.explicitRevision!==current.explicitRevision||current.restoredExplicit)){
        try{
          saveMaterialSelection(actorKey,projectId,value.selectedItems,value.explicitRevision);
          storageFailed.value=false;
        }
        catch{storageFailed.value=true}
      }
      if(value.filteredAll||current.filteredAll){
        try{
          if(value.filteredAll)sessionStorage.setItem(scopeKey,JSON.stringify({filters:value.filters,excludedItems:value.excludedItems,selectionRevision:value.selectionRevision}));
          else sessionStorage.removeItem(scopeKey);
        }catch{storageFailed.value=true}
      }
      current=value;
      const query=routeQuery(value);
      if(router.resolve({name:'materials',params:{projectId},query}).fullPath!==route.fullPath)
        void router.replace({name:'materials',params:{projectId},query});
    },
  },
  legacyMaterials(action,id){
    if(action==='annotate'){openAnnotation(id);return}
    location.assign(original(action==='upload'?'material-upload':'material-manage','数据集',id));
  },
  async renameMaterial(id,name){
    const result=await request<{ok:boolean;image:{id:string;filename:string}}>(
      `/api/v47/projects/${encodeURIComponent(projectId)}/images/${encodeURIComponent(id)}`,
      {method:'PUT',body:JSON.stringify({name})},
    );
    if(result.ok!==true||result.image?.id!==id||!result.image.filename)throw new Error('改名结果待核对');
    return result.image.filename;
  },
  openNativeUpload(){void router.push({name:'material-upload',params:{projectId}})},
  openNativeZip(){void router.push({name:'material-zip-import',params:{projectId},query:routeQuery(current)})},
  openUploadTasks(){void router.push({name:'upload-tasks',params:{projectId}})},
  history(id,page,signal,algorithmId=''){
    // Existing read-only history contract uses POST to carry the material scope.
    return request<MaterialHistory>(`/api/v62/projects/${encodeURIComponent(projectId)}/training-materials/history`,{
      method:'POST',signal,body:JSON.stringify({image_id:id,algorithm_asset_id:algorithmId,page,page_size:20}),
    });
  },
};

function openAnnotation(image?:string){
  void router.push({name:'formal-annotation',params:{projectId},query:{...routeQuery(current),image,return_scroll:String(window.scrollY)}});
}
function annotateSelection(){
  if(storageFailed.value||current.filteredAll||!current.selectedItems.length)return;
  let queue;
  try{queue=startAnnotationQueue(actorKey,projectId)}catch{storageFailed.value=true;return}
  if(!queue||queue.ids.length!==current.selectedItems.length||queue.ids.some((id,index)=>id!==current.selectedItems[index])){
    aiHandoffError.value='当前选择无法恢复。请重新选择要标注的图片。';return;
  }
  void router.push({name:'formal-annotation',params:{projectId},query:{
    ...routeQuery(current),image:queue.ids[0],selected:queue.id,return_scroll:String(window.scrollY),
  }});
}
async function locationFor(action:string,page:string){
  if(action==='material-upload'){context.openNativeUpload?.();return}
  if(action==='material-zip'){context.openNativeZip?.();return}
  if(action==='material-clean'){
    aiHandoffError.value='';
    if(!current.filteredAll&&!current.selectedItems.length){await router.push({name:'native-cleaning',params:{projectId}});return}
    const {filters:scope,resultTotal}=current;
    const excluded=[...new Set(current.excludedItems||[])];
    if(current.filteredAll&&(!Number.isSafeInteger(resultTotal)||!Number.isSafeInteger(current.selectionRevision)||excluded.length>500||['needs_review','partial'].includes(scope.annotation_state))){
      aiHandoffError.value='当前范围无法安全交给清洗。请刷新并重新全选筛选结果。';return;
    }
    const {label,storage_source_id,...other}=scope;
    const filters=Object.fromEntries(Object.entries(other).filter(([,value])=>!!value.trim()));
    const selection=current.filteredAll?{scope:'FILTERED',filters:{...filters,
      ...(label.trim()?{labels:[label.trim()]}:{}),...(storage_source_id.trim()?{storage_source_ids:[storage_source_id.trim()]}:{})},
      excluded_image_ids:excluded,repository_revision:current.selectionRevision}
      :{scope:'SELECTED',image_ids:[...current.selectedItems]};
    const count=current.filteredAll?resultTotal!-excluded.length:current.selectedItems.length;
    if(count<1){aiHandoffError.value='当前选择没有可交给清洗的素材。';return}
    await router.push({name:'native-cleaning',params:{projectId},query:{material_scope:'inherited'},
      state:{cleanMaterialScope:{projectId,actorKey,selection,count}}});
    return;
  }
  if(action==='material-negative'){await router.push({name:'algorithm-negative-pool',params:{projectId}});return}
  if(action==='material-manage'){
    governanceScope.value={ids:[...current.selectedItems],filters:{...current.filters},
      excluded:current.filteredAll?[...(current.excludedItems||[])]:undefined,revision:current.selectionRevision};
    governance.value=true;return;
  }
  if(action==='material-ai'){
    if(!actorKey||workspace.actorKey!==actorKey||aiHandoffBusy.value)return;
    aiHandoffError.value='';
    const snapshot=current,imageIds=[...snapshot.selectedItems];
    if(imageIds.length>50000){aiHandoffError.value='一次最多继承 50000 张已选素材，请缩小已选范围。';return}
    aiHandoffBusy.value=true;
    try{
      const scope=snapshot.filters;
      let frozen:{selection_ref:string;count:number;repository_revision:number}|undefined;
      const exclusions=[...new Set(snapshot.excludedItems||[])];
      if(snapshot.filteredAll){
        if(scope.storage_source_id||scope.source_batch_id||scope.quality_status||scope.created_from||scope.created_to||scope.dataset_id
          ||scope.annotation_state==='needs_review')
          throw new Error('当前筛选包含 AI 冻结接口未支持的条件，已保留当前选择。');
        if(!Number.isSafeInteger(snapshot.resultTotal)||!Number.isSafeInteger(snapshot.selectionRevision)||exclusions.length>10000)
          throw new Error('请刷新并重新全选筛选结果；AI 冻结范围最多支持 10000 张排除项。');
        const prepared=await freezeAiMaterials(projectId,{query:scope.query.trim(),labels:scope.label.trim()?[scope.label.trim()]:[],
          annotation_state:scope.annotation_state||null},{image_ids:[],excluded_image_ids:[]},controller.signal);
        if(prepared.count!==snapshot.resultTotal||prepared.repository_revision!==snapshot.selectionRevision)
          throw new Error('筛选范围版本已变化，请刷新并重新全选筛选结果。');
        // The existing freezer unions the current filter after reading prior exclusions.
        // Bind exclusions in the summary and task input, after freezing the base set.
        const summary=await summarizeAiMaterials(projectId,{image_ids:[],previous_ref:prepared.selection_ref,excluded_image_ids:exclusions},controller.signal);
        if(summary.count!==prepared.count-exclusions.length||summary.repository_revision!==prepared.repository_revision)
          throw new Error('筛选范围或排除项已变化，请刷新并重新核对。');
        frozen={selection_ref:prepared.selection_ref,count:prepared.count,repository_revision:prepared.repository_revision};
      }
      if(controller.signal.aborted||workspace.actorKey!==actorKey||JSON.stringify(current)!==JSON.stringify(snapshot))
        throw new Error('当前素材范围已变化，请重新进入。');
      await router.push({name:'ai-create',params:{projectId},
        query:{...scope,material_scope:frozen?'frozen':imageIds.length?'selected':'filters'},
        state:frozen||imageIds.length?{aiCreateSelection:{projectId,actorKey,imageIds,frozen,exclusions}}:undefined});
    }catch(cause){if(!controller.signal.aborted)aiHandoffError.value=browseError(cause)}
    finally{aiHandoffBusy.value=false}
    return;
  }
  if(page==='标签管理'){void router.push({name:'labels',params:{projectId}});return}
  location.assign(original(action,page))
}

const primaryActions=[
  ['上传图片','material-upload','数据集',Upload],
  ['ZIP 数据集导入','material-zip','数据集',Files],
  ['AI 预标注','material-ai','自动标注及清洗',MagicStick],
] as const;

const secondaryActions=[
  ['算法负样本池','material-negative','数据集'],
  ['标签管理','material-labels','标签管理'],
  ['删除与安全审核','material-integrity','数据集'],
] as const;
</script>

<template>
  <MaterialLibrary ref="library" :context="context" :compact="compact" :restore-scroll="returnScroll" standalone delete-enabled>
    <template #actions="{refresh,loading}">
       <nav class="material-actions" aria-label="素材操作">
        <a v-if="returnToHref" class="workspace-action-ghost" :href="returnToHref">返回来源</a>
        <div class="material-action-group" role="group" aria-label="导入与标注">
          <el-button v-for="[label,action,page,icon] in compact?primaryActions:primaryActions.slice(0,1)" :icon="icon" :key="label" :type="action==='material-upload'?'primary':'default'" :class="{'workspace-action-tertiary':action!=='material-upload'}" :loading="action==='material-ai'&&aiHandoffBusy" @click="locationFor(action,page)">{{label}}</el-button>
        </div>
        <OverflowActionMenu v-if="!compact" label="更多素材操作">
          <el-dropdown-item @click="locationFor('material-zip','数据集')">ZIP 数据集导入</el-dropdown-item>
          <el-dropdown-item @click="context.openUploadTasks?.()">上传任务</el-dropdown-item>
          <el-dropdown-item :disabled="loading" @click="refresh()">刷新素材</el-dropdown-item>
          <el-dropdown-item @click="openDatasets">数据集目录</el-dropdown-item>
          <el-dropdown-item @click="locationFor('material-manage','数据集')">批量治理</el-dropdown-item>
          <el-dropdown-item @click="router.push({name:'public-negative-pool',params:{projectId}})">项目公共负样本池</el-dropdown-item>
          <el-dropdown-item v-for="[label,action,page] in secondaryActions" :key="label" @click="locationFor(action,page)">{{label}}</el-dropdown-item>
          <el-dropdown-item><a tabindex="-1" :href="original('material-manage')">素材治理工作台</a></el-dropdown-item>
        </OverflowActionMenu>
        <details v-else class="material-auxiliary">
         <summary>目录、任务与治理</summary>
         <div class="material-action-group material-action-utilities">
          <el-button link @click="context.openUploadTasks?.()">上传任务</el-button>
          <el-button link :icon="Refresh" :disabled="loading" @click="refresh()">刷新素材</el-button>
         </div>
        <div class="material-action-group material-action-more" role="group" aria-label="目录与治理">
          <el-button :icon="Collection" link @click="openDatasets">数据集目录</el-button>
          <el-button tag="router-link" link :to="{name:'public-negative-pool',params:{projectId}}">项目公共负样本池</el-button>
          <el-button link @click="locationFor('material-clean','自动标注及清洗')">素材清洗</el-button>
          <el-button link @click="locationFor('material-manage','数据集')">批量治理</el-button>
          <OverflowActionMenu label="更多素材操作">
            <el-dropdown-item v-for="[label,action,page] in secondaryActions" :key="label" @click="locationFor(action,page)">{{label}}</el-dropdown-item>
            <el-dropdown-item><a tabindex="-1" :href="original('material-manage')">素材治理工作台</a></el-dropdown-item>
          </OverflowActionMenu>
         </div>
        </details>
      </nav>
      <el-alert v-if="storageFailed" title="浏览器无法保留选择，刷新或离开页面后需重新核对。" type="warning" :closable="false"/>
      <el-alert v-if="aiHandoffError" :title="aiHandoffError" type="error" :closable="false"/>
    </template>
    <template v-if="!compact" #selection-actions="{explicit}">
      <el-button v-if="explicit" :disabled="storageFailed" type="primary" @click="annotateSelection">标注</el-button>
      <small v-else>筛选全选可用于批量任务。逐张标注请在保留筛选的情况下明确勾选素材。</small>
      <el-button :loading="aiHandoffBusy" @click="locationFor('material-ai','自动标注及清洗')">AI 标注</el-button>
      <el-button @click="locationFor('material-clean','自动标注及清洗')">清洗</el-button>
    </template>
  </MaterialLibrary>
  <MaterialBatchGovernance v-if="governanceScope" v-model:open="governance" :project-id="projectId" :actor-key="actorKey"
    :ids="governanceScope.ids" :filters="governanceScope.filters" :filter-exclusions="governanceScope.excluded" :filter-revision="governanceScope.revision" @changed="library?.refresh()" />
  <MaterialDatasets v-model:open="datasets" :project-id="projectId" :actor-key="actorKey"
    :selected="datasetSelection" :filters="datasetFilters" :filter-exclusions="datasetExclusions" @changed="library?.refresh()" />
</template>

<style scoped>
.material-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 16px;
  padding-block-end: 8px;
  border-bottom: 1px solid var(--ui-border, #e2e8f0);
}
.material-action-group {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}
.material-action-utilities { margin-inline-start:auto; }
.material-auxiliary{display:contents;}
.material-auxiliary>summary{display:none;}
.material-auxiliary::details-content{display:contents;}
.material-action-more {
  flex-basis:100%;
  gap:4px 14px;
  padding-top:6px;
  border-top:1px solid var(--workspace-line);
  font-size: 12px;
  color: var(--workspace-muted, #52525b);
}
.material-actions :deep(.el-button) { margin: 0; }
@media(max-width:600px){
 .material-actions{gap:4px;}
 .material-auxiliary{display:block;flex-basis:100%;}
 .material-auxiliary>summary{display:list-item;padding:6px 0;color:var(--ui-text-secondary);font-size:var(--ui-font-small);cursor:pointer;}
 .material-auxiliary::details-content{display:block;}
 .material-action-utilities{margin-inline-start:0;}
}
</style>
