<script setup lang="ts">
import {computed,nextTick,onMounted,reactive,ref} from 'vue';
import {Close, Filter, Grid, List, Search} from '@element-plus/icons-vue';
import type {MaterialContext,MaterialRow,MaterialFilters,MaterialDetail,MaterialPage,MaterialHistory} from '../types/materials';
import {type AnnotationCounts,materialsApi} from '../api/materials';
import {getReviewLabels,type ReviewLabel} from '../api/ai-review';
import {useReadScope} from '../composables/useReadScope';
import {useMaterialDelete} from '../composables/useMaterialDelete';
import {confirmMaterialSelection,validMaterialRevision} from '../app/material-selection';
import PageHeader from '../components/PageHeader.vue';
import ReadOnlyFacts from '../components/ReadOnlyFacts.vue';
import MaterialPreview from '../components/MaterialPreview.vue';
import MaterialRename from '../components/MaterialRename.vue';
import OverflowActionMenu from '../components/OverflowActionMenu.vue';
import WorkspaceStatus, {type StatusTone} from '../components/WorkspaceStatus.vue';
const props=defineProps<{context:MaterialContext;standalone?:boolean;deleteEnabled?:boolean;compact?:boolean;restoreScroll?:number}>(),api=materialsApi(props.context),reads=useReadScope(props.context),saved=props.context.memory.materials;
let scrollToRestore=props.restoreScroll||0;
const labelChoices=ref<ReviewLabel[]>([]);
const deletion=useMaterialDelete({
 enabled:()=>!!props.standalone&&!!props.deleteEnabled,
 projectId:()=>props.context.projectId,
 actorKey:()=>props.context.actorKey||'',
 async onSettled(result){
   if(result.deletedIds.length){
    const deleted=new Set(result.deletedIds);
    if(page.value){
     const items=page.value.items.filter(row=>!deleted.has(row.id));
     page.value={...page.value,items};
     statsStale.value=true;loadCounts();
    }
    selected.value=selected.value.filter(id=>!deleted.has(id));
    if(restoredExplicit)restoredExplicit=restoredExplicit.filter(id=>!deleted.has(id));
    selectionPage.value=Math.min(selectionPage.value,Math.max(1,Math.ceil(selected.value.length/50)));
    if(detailId.value&&deleted.has(detailId.value))resetDetail();
   }
   if(result.unknown){remember();return}
   if(result.terminal){filteredAll.value=false;excluded.value=[];remember()}
   await load(true,true,true);
  },
});
const deletePending=computed(()=>deletion.pending.value);
const deleteTerminal=computed(()=>deletion.terminal.value);
const filters=reactive<MaterialFilters>({query:'',label:'',annotation_state:'',quality_status:'',storage_source_id:'',source_batch_id:'',created_from:'',created_to:'',...saved?.filters});
const number=ref(saved?.page||1),layout=ref<'grid'|'list'>(saved?.layout||'grid'),selected=ref<string[]>(saved?.selectedItems||[]),page=ref<MaterialPage|null>(null),loadedContext=ref(''),statsStale=ref(false),counts=ref<{total:number;annotated:number;boxes:number;unprocessed:number;processed:number}|null>(null),detail=ref<MaterialDetail|null>(null),drawer=ref(false),showBoxes=ref(true),history=ref<MaterialHistory|null>(null),selectionNote=ref(''),filteredAll=ref(saved?.filteredAll===true),excluded=ref<string[]>(Array.isArray(saved?.excludedItems)?saved.excludedItems.filter((id:unknown)=>typeof id==='string'):[]);
const annotationCounts=ref<AnnotationCounts|null>(null);
const selectionRevision=ref(saved?.selectionRevision);
const explicitRevision=ref(saved?.explicitRevision);
let restoredExplicit=saved?.restoredExplicit;
let countsKey='';
const historyAlgorithm=ref('');
const historyAlgorithms=ref<{id:string;name:string}[]>([]);
const historyState:Record<string,string>={used:'已有实际训练证据',possible:'可能参与训练',selected:'有选材记录',unused:'索引内未发现匹配',unknown:'历史未知',test_reserved:'有 Test 保护记录',eval_only:'有评测使用证据'};
const historyRole:Record<string,string>={train:'Train',validation:'Val',test:'Test'};
const quality:Record<string,string>={pending_decision:'未检查',processed:'已处理',issue:'有问题'};
const filterNames:Record<keyof MaterialFilters,string>={query:'名称',label:'标签',annotation_state:'标注',quality_status:'质量',storage_source_id:'来源',source_batch_id:'批次',created_from:'起始日期',created_to:'截止日期',dataset_id:'数据集'};
const filterKeys=Object.keys(filterNames) as (keyof MaterialFilters)[];
const appliedBadges=ref<{key:keyof MaterialFilters;name:string;label:string}[]>([]);
const filterSearch=ref<{focus:()=>void}|null>(null);
const activeAnnotation=ref('');
function evidenceLabel(value?:number){
 return value===undefined?'证据未提供':value>=2?'已发生':value===1?'可能发生':'仅入选';
}
const applied={...filters},detailId=ref(saved?.detailId||''),selectionPage=ref(1);
const detailPosition=computed(()=>(page.value?.items||[]).findIndex(row=>row.id===detailId.value));
const renameTarget=ref<MaterialRow|null>(null);
function renamed(id:string,filename:string){
 if(page.value)page.value={...page.value,items:page.value.items.map(row=>row.id===id?{...row,filename}:row)};
 if(detail.value?.image.id===id)detail.value={...detail.value,image:{...detail.value.image,filename}};
 renameTarget.value=null;
 // Name changes can change membership of an active name filter.
 if(applied.query.trim())void load();
}
const selectedSet=computed(()=>filteredAll.value?new Set((page.value?.items||[]).filter(row=>!excluded.value.includes(row.id)).map(row=>row.id)):new Set(selected.value));
const selectedOnPage=computed(()=>(page.value?.items||[]).filter(row=>selectedSet.value.has(row.id)).length);
const visibleSelection=computed(()=>selected.value.slice((selectionPage.value-1)*50,selectionPage.value*50));
const status:Record<string,string>={unannotated:'未标注',annotated:'已标注',confirmed_empty:'已确认无目标',partial:'标注范围不完整',needs_review:'待审核'};
const annotationTones:Partial<Record<string,StatusTone>>={
 unannotated:'pending',annotated:'success',confirmed_empty:'success',partial:'warning',needs_review:'warning',
};
function remember(){props.context.memory.materials={filters:{...applied},page:number.value,layout:layout.value,selectedItems:selected.value,detailId:props.standalone?detailId.value:undefined,filteredAll:filteredAll.value,excludedItems:[...excluded.value],resultTotal:contextKey()===loadedContext.value?page.value?.total:undefined,selectionRevision:filteredAll.value?selectionRevision.value:undefined,explicitRevision:explicitRevision.value,restoredExplicit}}
function resetDetail(){detailId.value='';reads.cancel('detail');reads.cancel('history');drawer.value=false;detail.value=null;history.value=null;historyAlgorithm.value='';historyAlgorithms.value=[]}
function close(){resetDetail();remember()}
function contextKey(){return JSON.stringify([applied,number.value])}
function load(clamp=false,refreshCounts=false,verifyDeleteSurvivors=false){
 remember();
 const countsFilter={...applied};
 activeAnnotation.value=countsFilter.annotation_state;
 appliedBadges.value=filterKeys.flatMap(key=>{
  const value=countsFilter[key]??'';
  if(!value.trim())return [];
  const label=key==='annotation_state'?(status[value]||value):key==='quality_status'?(quality[value]||value):value;
  return [{key,name:filterNames[key],label}];
 });
 const newCountsKey=JSON.stringify(countsFilter);
 if(refreshCounts||countsKey!==newCountsKey){
  countsKey=newCountsKey;
  annotationCounts.value=null;
  void reads.run('annotationCounts',signal=>api.annotationCounts(countsFilter,signal),value=>{annotationCounts.value=value});
 }
 const key=contextKey();
 if(loadedContext.value!==key)page.value=null;
 const read=clamp?api.listAtOrBefore:api.list;
 const previousSelection=restoredExplicit??selected.value;
 return reads.run('materials',async signal=>{
  const value=await read(applied,number.value,signal);
  let verified=false;
  const revision=value.repository_revision;
  if(props.standalone&&previousSelection.length&&validMaterialRevision(revision)&&
     (verifyDeleteSurvivors||(restoredExplicit&&revision===explicitRevision.value))){
   try{verified=await confirmMaterialSelection(props.context.projectId,previousSelection,signal)===revision}
   catch{/* A failed membership read cannot authorize restoration. */}
  }
  return {value,verified};
 },({value,verified})=>{
  if(contextKey()!==key)return;
  if(props.standalone){
   const revision=value.repository_revision;
   if(filteredAll.value&&(!validMaterialRevision(revision)||selectionRevision.value!==revision)){
    clearSelectionScope();selectionNote.value='素材库修订已变化，请重新选择筛选范围。';
   }
   const awaitingDelete=!!restoredExplicit&&deletePending.value&&!verifyDeleteSurvivors&&!verified;
   if(verified&&previousSelection===(restoredExplicit??selected.value)&&!filteredAll.value)selected.value=previousSelection;
   else if(!awaitingDelete&&(restoredExplicit||(selected.value.length&&explicitRevision.value!==revision))){
    selected.value=[];selectionNote.value='素材库修订已变化，请重新选择素材。';
   }
   if(!awaitingDelete){
    restoredExplicit=undefined;
    explicitRevision.value=revision;
   }
  }
  page.value=value;loadedContext.value=key;statsStale.value=false;
  if(number.value!==value.page){number.value=value.page;loadedContext.value=contextKey()}
  remember()
  if(scrollToRestore){
   const top=scrollToRestore;
   scrollToRestore=0;
   void nextTick(()=>window.requestAnimationFrame(()=>window.scrollTo({top,behavior:'instant'})));
  }
 });
}
function resetFilters(){Object.assign(filters,{query:'',label:'',annotation_state:'',quality_status:'',storage_source_id:'',source_batch_id:'',created_from:'',created_to:'',dataset_id:''});search();}
function loadCounts(){void reads.run('counts',signal=>api.statusCounts(signal),value=>{counts.value=value;statsStale.value=false})}
function search(){Object.assign(applied,filters);number.value=1;resetDetail();clearSelectionScope();void load()}
async function removeFilter(key:keyof MaterialFilters){
 Object.assign(filters,applied,{[key]:''});
 search();
 await nextTick();
 filterSearch.value?.focus();
}
function quickState(state:string){Object.assign(filters,applied,{annotation_state:state});search()}
function turn(delta:number){number.value+=delta;resetDetail();void load(true)}
function batchFilters(){const {label,storage_source_id,...values}=applied;return {...Object.fromEntries(Object.entries(values).filter(([,value])=>!!value.trim())),...(label.trim()?{labels:[label.trim()]}:{}),...(storage_source_id.trim()?{storage_source_ids:[storage_source_id.trim()]}:{})}}
function clearSelectionScope(){reads.cancel('selection');filteredAll.value=false;excluded.value=[];selectionRevision.value=undefined}
function clearSelection(){clearSelectionScope();selected.value=[];selectionPage.value=1;remember()}
function selectFiltered(){
 const original=page.value,key=contextKey(),explicit=selected.value,exceptions=excluded.value;
 if(!original)return;
 void reads.run('selection',signal=>api.filteredRevision({...applied},signal),value=>{
  if(key!==contextKey()||original!==page.value||explicit!==selected.value||exceptions!==excluded.value||value.total!==original.total)
   throw new Error('素材范围已变化，请刷新后重新全选');
  selectionRevision.value=value.repository_revision;filteredAll.value=true;selected.value=[];excluded.value=[];
  selectionNote.value='已选择全部筛选结果；可取消单张排除';remember();
 });
}
function invertPage(){
 if(!page.value)return;
 if(filteredAll.value){const set=new Set(excluded.value);for(const row of page.value.items){if(set.has(row.id))set.delete(row.id);else set.add(row.id)}excluded.value=[...set];selectionNote.value='已反选当前页筛选结果';remember();}
 else{const set=new Set(selected.value);for(const row of page.value.items){if(set.has(row.id))set.delete(row.id);else set.add(row.id)}const next=[...set];if(!props.standalone&&next.length>200){selectionNote.value='反选后超过 200 张选择上限，请缩小范围';return}selected.value=next;selectionNote.value='已反选当前页素材';remember();}
}
function excludePageSelected(){
 if(!page.value)return;
 if(filteredAll.value){const set=new Set(excluded.value);for(const row of page.value.items)set.add(row.id);excluded.value=[...set];}
 else{const ids=new Set(page.value.items.map(row=>row.id));selected.value=selected.value.filter(id=>!ids.has(id));}
 selectionNote.value='已排除当前页已选素材';remember();
}
function choose(id:string,value:boolean){selectionNote.value='';if(filteredAll.value){excluded.value=value?excluded.value.filter(x=>x!==id):[...new Set([...excluded.value,id])];remember();return}if(value&&!selected.value.includes(id)){if(!props.standalone&&selected.value.length>=200){selectionNote.value='最多保留 200 张选择，请先清除部分选择';return}selected.value=[...selected.value,id]}if(!value)selected.value=selected.value.filter(x=>x!==id);selectionPage.value=Math.min(selectionPage.value,Math.max(1,Math.ceil(selected.value.length/50)));remember()}
function choosePage(){
 if(filteredAll.value){
  const ids=new Set(page.value?.items.map(row=>row.id)||[]);
  excluded.value=excluded.value.filter(id=>!ids.has(id));remember();return;
 }
 if(!props.standalone){for(const row of page.value?.items||[])choose(row.id,true);return}
 selected.value=[...new Set([...selected.value,...(page.value?.items||[]).map(row=>row.id)])];remember()
}
function startDelete(){if(filteredAll.value){void deletion.prepareFiltered({scope:'FILTERED',filters:batchFilters(),excluded_image_ids:[...excluded.value]})}else void deletion.prepareMany(selected.value)}
function open(id:string){resetDetail();detailId.value=id;drawer.value=true;remember();void reads.run('detail',signal=>api.detail(id,signal),value=>{detail.value=value})}
function browseDetail(offset:-1|1){
 if(detailPosition.value<0)return;
 const item=page.value?.items[detailPosition.value+offset];
 if(item)open(item.id);
}
function readHistory(targetPage=1){
 if(!detail.value||!props.context.history)return;
 const id=detail.value.image.id,algorithm=historyAlgorithm.value;
 void reads.run('history',signal=>props.context.history!(id,targetPage,signal,algorithm),value=>{
  history.value=value;
  const indexed=new Map(historyAlgorithms.value.map(row=>[row.id,row.name]));
  for(const algorithmId of value.summary?.algorithm_ids||[])if(!indexed.has(algorithmId))indexed.set(algorithmId,algorithmId);
  for(const row of value.items)if(row.algorithm_id&&row.algorithm_name)indexed.set(row.algorithm_id,row.algorithm_name);
  historyAlgorithms.value=Array.from(indexed,([id,name])=>({id,name}));
 });
}
function chooseHistoryAlgorithm(){history.value=null;readHistory()}
function legacy(action:'manage'|'upload'|'annotate',id?:string){remember();if(!props.standalone)close();props.context.legacyMaterials?.(action,id)}
onMounted(()=>{void load(true);loadCounts();if(props.standalone&&!props.compact)void reads.run('labels',signal=>getReviewLabels(props.context.projectId,signal),result=>{labelChoices.value=result});if(detailId.value)open(detailId.value);if(props.standalone&&props.deleteEnabled)void deletion.recover()});
defineExpose({async refresh(){await load(true,true);if(detailId.value)open(detailId.value)}});
</script>
<template><section class="catalog-preview material-library" :class="{'material-library-standalone':standalone}" :aria-label="standalone?'素材库':'素材库只读浏览'"><PageHeader v-if="!standalone" title="素材库" eyebrow="数据管理 / 素材" description="浏览原素材库与正式标注；上传、标注和管理沿用原工作台。" badge="只读" @back="legacy('manage')"/>
<slot name="actions" :refresh="() => load(false,true)" :loading="reads.busy.materials"/><el-alert v-if="deletePending" type="warning" :closable="false" title="存在未完成的素材删除任务；请先核验原任务，不能新建删除计划。"><el-button size="small" @click="deletion.openTask()">查看删除任务</el-button></el-alert><div v-if="!$slots.actions" class="preview-actions library-actions"><el-button v-if="context.openNativeUpload" type="primary" @click="context.openNativeUpload()">上传图片</el-button><el-button v-if="context.openNativeZip" @click="context.openNativeZip()">ZIP 数据集导入</el-button><el-button v-if="context.openUploadTasks" @click="context.openUploadTasks()">上传任务</el-button><el-button v-if="context.openImports" @click="remember();context.openImports()">上传与治理</el-button><el-button v-if="context.legacyMaterials" @click="legacy('upload')">上传素材</el-button><el-button v-if="context.openNegativePool" @click="remember();context.openNegativePool()">负样本池</el-button><el-button :disabled="reads.busy.materials" @click="load(false,true)">刷新素材</el-button></div>
<form class="filters" @submit.prevent="search"><el-input ref="filterSearch" v-model="filters.query" aria-label="素材名称" placeholder="搜索图片名称" :prefix-icon="Search" clearable/><el-select v-model="filters.annotation_state" aria-label="标注状态" placeholder="全部标注状态"><el-option label="全部标注状态" value=""/><el-option v-for="(label,value) in status" :key="value" :label="label" :value="value"/></el-select><el-select v-if="standalone&&!compact" class="primary-label-filter" v-model="filters.label" aria-label="标签" placeholder="全部标签" filterable clearable :value-on-clear="''"><el-option v-for="label in labelChoices" :key="label.code" :label="label.display_name||label.code" :value="label.code"/><el-option v-if="filters.label&&!labelChoices.some(label=>label.code===filters.label)" :label="filters.label" :value="filters.label"/><template #empty>{{reads.errors.labels?'标签暂不可读取，可刷新后重试':'没有匹配的标签'}}</template></el-select><el-button class="workspace-action-secondary" native-type="submit">查询素材</el-button><el-button class="workspace-action-ghost" native-type="button" @click="resetFilters">重置筛选</el-button><details><summary><Filter class="material-filter-icon" aria-hidden="true"/>更多筛选条件</summary><div class="extra-filters"><label v-if="!standalone||compact">标签编码<el-input v-model="filters.label" placeholder="任一标签编码"/></label><label>来源 ID<el-input v-model="filters.storage_source_id"/></label><label>导入批次<el-input v-model="filters.source_batch_id"/></label><label>质量状态<el-select v-model="filters.quality_status"><el-option label="全部" value=""/><el-option label="未检查" value="pending_decision"/><el-option label="已处理" value="processed"/><el-option label="有问题" value="issue"/></el-select></label><label>起始日期<el-date-picker v-model="filters.created_from" type="date" value-format="YYYY-MM-DD" value-on-clear="" placeholder="选择起始日期" aria-label="起始日期"/></label><label>截止日期<el-date-picker v-model="filters.created_to" type="date" value-format="YYYY-MM-DD" value-on-clear="" placeholder="选择截止日期" aria-label="截止日期"/></label></div></details></form>
<div v-if="appliedBadges.length" class="applied-filters" role="group" aria-label="已应用筛选">
 <span>已应用筛选</span>
 <el-button v-for="{key,name,label} in appliedBadges" :key="key" class="workspace-action-ghost filter-chip" size="small"
  :aria-label="'移除筛选 '+name+'：'+label" :title="name+'：'+label" @click="removeFilter(key)">
  <span class="filter-chip-label">{{name}}：{{label}}</span><el-icon aria-hidden="true"><Close/></el-icon>
 </el-button>
</div>
<el-alert v-if="reads.errors.materials" :title="reads.errors.materials" type="error" :closable="false"/><p v-if="reads.errors.materials&&page">当前显示上次读取结果，请重试刷新。</p><el-alert v-if="reads.errors.selection" :title="reads.errors.selection" type="error" :closable="false"/><p v-if="selectionNote" class="selection-feedback" role="status">{{selectionNote}}</p>
<div class="material-status-strip"><p class="range-counts" role="status"><template v-if="reads.busy.annotationCounts">正在读取标注状态统计</template><template v-else-if="reads.errors.annotationCounts">标注状态统计读取失败 · {{reads.errors.annotationCounts}}</template><template v-else-if="annotationCounts">当前范围已标注 {{annotationCounts.annotated}} · 未标注 {{annotationCounts.unannotated}} · 已确认无目标 {{annotationCounts.confirmed_empty}} · 未知 {{annotationCounts.unknown}}</template></p>
<nav v-if="standalone&&compact" class="material-quick-states" aria-label="标注状态快捷筛选">
 <el-button v-for="[value,label,total] in [['','全部标注状态',annotationCounts?.total],['unannotated','未标注',annotationCounts?.unannotated],['annotated','已标注',annotationCounts?.annotated],['confirmed_empty','已确认无目标',annotationCounts?.confirmed_empty]] as const" :key="value" size="small" :aria-pressed="activeAnnotation===value" @click="quickState(value)">{{label}}<template v-if="!activeAnnotation&&total!=null"> {{total}}</template></el-button>
</nav></div><div class="result-tools" :class="{'has-selection':filteredAll||selected.length>0}">
 <div class="result-summary"><span v-if="counts" class="result-statistics">已标注 {{counts.annotated}} · 待处理 {{counts.unprocessed}} · 检测框 {{counts.boxes}}<template v-if="statsStale">（刷新中）</template></span><span>{{ page?`共 ${page.total} 张素材${statsStale?'（删除后统计待刷新）':''}`:reads.busy.materials?'正在读取素材':'素材列表未加载' }}</span><strong v-if="filteredAll||selected.length||compact||!standalone" class="selection-count" :class="{active:filteredAll||selected.length>0}"><template v-if="filteredAll&&excluded.length">预计</template>已选 {{ filteredAll ? Math.max(0,(page?.total||0)-excluded.length) : selected.length }} 张<template v-if="filteredAll">（筛选范围 · 已排除 {{ excluded.length }} 张）</template></strong><small v-if="!filteredAll&&selected.length">当前页 {{selectedOnPage}} 张<template v-if="selected.length>selectedOnPage"> · 不在当前页 {{selected.length-selectedOnPage}} 张（包含其他筛选下保留的显式选择）</template></small></div><div class="result-view-options" role="group" aria-label="素材展示">
       <div class="layout-controls" role="group" aria-label="素材展示方式"><el-button :icon="Grid" :aria-pressed="layout==='grid'" @click="layout='grid';remember()">网格</el-button><el-button :icon="List" :aria-pressed="layout==='list'" @click="layout='list';remember()">列表</el-button></div><el-checkbox v-model="showBoxes">标注框</el-checkbox>
     </div>
     <slot v-if="filteredAll||selected.length" name="selection-actions" :explicit="!filteredAll&&selected.length>0"/>
     <el-button v-if="standalone&&!compact&&page?.items.length" class="workspace-action-secondary" @click="choosePage" :disabled="reads.busy.materials">选择本页</el-button>
     <el-button v-if="standalone&&!compact&&deleteEnabled&&(filteredAll?(page&&page.total>excluded.length):selected.length)" type="danger" plain :disabled="deletion.state.busy" @click="startDelete">删除所选 {{ filteredAll ? Math.max(0,(page?.total||0)-excluded.length) : selected.length }} 张</el-button>
     <details v-if="page?.items.length||filteredAll||selected.length" class="material-batch-actions" :class="{compact:compact||standalone}" :open="standalone?undefined:!compact">
      <summary>批量选择与操作</summary>
      <div class="batch-strip">
       <div class="preview-actions" role="group" aria-label="批量选择">
        <el-button v-if="!standalone||compact" class="workspace-action-secondary" @click="choosePage" :disabled="!page?.items.length||reads.busy.materials">选择本页</el-button>
        <el-button class="workspace-action-tertiary" @click="invertPage" :disabled="!page?.items.length||reads.busy.materials">反选本页</el-button>
        <el-button v-if="filteredAll||selected.length" class="workspace-action-tertiary" @click="excludePageSelected" :disabled="!page?.items.length||reads.busy.materials">排除本页已选</el-button>
        <el-button v-if="standalone" class="workspace-action-tertiary" @click="selectFiltered" :loading="reads.busy.selection" :disabled="!page?.total||reads.busy.materials">全选筛选结果</el-button>
        <el-button v-if="filteredAll||selected.length" class="workspace-action-ghost" @click="clearSelection">清除选择</el-button>
       </div>
       <div v-if="standalone&&compact&&deleteEnabled&&(filteredAll?(page&&page.total>excluded.length):selected.length)" class="batch-danger" role="group" aria-label="危险操作"><el-button type="danger" plain :disabled="deletion.state.busy" @click="startDelete">删除所选 {{ filteredAll ? Math.max(0,(page?.total||0)-excluded.length) : selected.length }} 张</el-button></div>
      </div>
     </details>
   </div>
<details v-if="selected.length" class="selected-materials"><summary>已选素材摘要 · {{ selected.length }} 张</summary><ul><li v-for="id in visibleSelection" :key="id">{{ page?.items.find(row=>row.id===id)?.filename||id }} <el-button v-if="standalone" link @click="open(id)">查看素材</el-button><el-button link @click="choose(id,false)">移除</el-button></li></ul><div v-if="selected.length>50" class="preview-actions"><el-button :disabled="selectionPage===1" @click="selectionPage--">上一页已选</el-button><el-button :disabled="selectionPage*50>=selected.length" @click="selectionPage++">下一页已选</el-button></div></details><el-skeleton v-if="!page&&reads.busy.materials" :rows="8" animated/><el-empty v-else-if="page&&!page.items.length" description="当前条件下没有素材"/><div v-if="page" class="material-results" :class="layout" :aria-busy="reads.busy.materials"><article v-for="row in page.items" :key="row.id" class="material-card workspace-elevated-card" :class="{'is-selected':selectedSet.has(row.id)}"><div class="image-button"><MaterialPreview framed :openable="standalone" :image="row" :project-id="context.projectId" :boxes="row.annotation_preview" :show-boxes="showBoxes" @open="open(row.id)"/></div><div class="card-copy"><el-checkbox :model-value="selectedSet.has(row.id)" :aria-label="`选择 ${row.filename}`" :title="row.filename" @change="(value:unknown)=>choose(row.id,!!value)">{{ row.filename }}</el-checkbox><p class="card-status"><WorkspaceStatus :tone="annotationTones[row.annotation_state||'']||'unknown'" :label="status[row.annotation_state||'']||row.annotation_state||'状态未提供'"/><span>{{ row.box_count??'—' }} 框</span></p><p v-if="!standalone">{{ row.width||'—' }} × {{ row.height||'—' }}<template v-if="row.created_at"> · {{ row.created_at.slice(0,10) }}</template></p><details v-if="standalone" class="card-provenance"><summary>素材信息</summary>
 <p>{{ row.width||'—' }} × {{ row.height||'—' }}<template v-if="row.created_at"> · {{ row.created_at.slice(0,10) }}</template></p>
 <p>质量 {{quality[row.quality_status||'']||row.quality_status||'未提供'}} · 来源 {{row.storage_source_id||'未提供'}}</p>
 <p v-if="row.dataset_id">数据集 {{row.dataset_id}}<template v-if="row.source_batch_id"> · 批次 {{row.source_batch_id}}</template></p>
</details><p v-else-if="row.dataset_id">数据集 {{row.dataset_id}}<template v-if="row.source_batch_id"> · 批次 {{row.source_batch_id}}</template></p><p>{{ row.labels?.join('、')||'未提供标签' }}</p><small v-if="(row.box_count||0)>(row.annotation_preview?.length||0)">缩略图显示部分框，详情读取完整标注</small><div class="card-actions"><el-button link type="primary" @click="open(row.id)">详情</el-button><el-button v-if="standalone&&context.legacyMaterials" class="annotation-action" size="small" plain @click="legacy('annotate',row.id)">标注</el-button><OverflowActionMenu v-if="standalone&&layout==='grid'&&(context.renameMaterial||deleteEnabled)" :label="`更多操作 ${row.filename}`">
 <el-dropdown-item v-if="context.renameMaterial" @click="renameTarget=row">改名</el-dropdown-item>
 <el-dropdown-item v-if="deleteEnabled" :disabled="deletion.state.busy" @click="deletion.prepare(row.id)">删除</el-dropdown-item>
</OverflowActionMenu><template v-else>
 <el-button v-if="context.renameMaterial" link @click="renameTarget=row">改名</el-button>
 <el-button v-if="standalone&&deleteEnabled" link type="danger" :disabled="deletion.state.busy" @click="deletion.prepare(row.id)">删除</el-button>
</template></div></div></article></div>
<footer v-if="page" class="preview-pagination"><span>第 {{ page.page }} / {{ page.total_pages }} 页 · 每页 {{ page.page_size }} 张</span><div class="preview-actions"><el-button :disabled="number<=1||reads.busy.materials" @click="turn(-1)">上一页</el-button><el-button :disabled="!page.has_next||reads.busy.materials" @click="turn(1)">下一页</el-button></div></footer>
<MaterialRename v-if="renameTarget&&context.renameMaterial" :image="renameTarget" :context="context" @saved="renamed" @close="renameTarget=null"/>
<el-drawer :model-value="drawer" title="素材详情" size="min(1080px,100vw)" :append-to-body="false" :lock-scroll="false" :before-close="close">
 <nav v-if="standalone&&detailPosition>=0&&page" class="detail-navigation" aria-label="浏览当前页素材">
  <span aria-live="polite">本页 {{ detailPosition+1 }} / {{ page.items.length }} 张</span>
  <div class="preview-actions">
   <el-button class="workspace-action-tertiary" :disabled="detailPosition===0" @click="browseDetail(-1)">上一张</el-button>
   <el-button class="workspace-action-tertiary" :disabled="detailPosition>=page.items.length-1" @click="browseDetail(1)">下一张</el-button>
  </div>
 </nav>
 <el-skeleton v-if="reads.busy.detail" :rows="8" animated/><el-alert v-else-if="reads.errors.detail" :title="reads.errors.detail" type="error" :closable="false"/><template v-else-if="detail"><h2 class="detail-filename">{{ detail.image.filename }}</h2><div class="detail-overview"><div><MaterialPreview class="detail-media" :image="detail.image" :project-id="context.projectId" :boxes="detail.annotation.boxes" full :workbench="standalone" :native-size="standalone"/><el-alert v-if="detail.boxes_truncated" :title="`共 ${detail.boxes_total} 框，当前仅展示 ${detail.annotation.boxes.length} 框`" type="warning" :closable="false"/></div><section class="detail-facts" aria-label="标注与素材来源"><h3>标注与素材来源</h3><ReadOnlyFacts :fields="[['标注状态',status[detail.annotation.annotation_state]||detail.annotation.annotation_state],['正式标注框数',detail.boxes_total],['标注版本',detail.annotation.annotation_version],['最近标注时间',detail.annotation.updated_at],['已审核标签',detail.annotation.reviewed_label_codes],['图片宽度',detail.image.width],['图片高度',detail.image.height],['数据集',detail.image.dataset_id],['来源',detail.image.storage_source_id],['导入批次',detail.image.source_batch_id||detail.image.import_batch_id],['存储类型',detail.image.storage_type],['源文件可用性',detail.image.source_available===true?'后端确认可用':detail.image.source_available===false?'后端确认不可用':'未提供'],['标注异常',detail.image.annotation_issue_type],['创建时间',detail.image.created_at],['质量状态',quality[detail.image.quality_status||'']||detail.image.quality_status]]"/><details><summary>技术详情</summary><ReadOnlyFacts :fields="[['素材 ID',detail.image.id],['大小（字节）',detail.image.size_bytes],['SHA256',detail.image.content_sha256]]"/></details></section></div><section v-if="context.history" class="detail-history"><h3>历史使用</h3><el-button :loading="reads.busy.history" @click="readHistory()">读取历史使用记录</el-button><el-alert v-if="reads.errors.history" :title="reads.errors.history" type="error" :closable="false"/><div v-if="history||historyAlgorithms.length" class="history-filter"><label>算法范围<el-select v-model="historyAlgorithm" aria-label="历史算法范围" @change="chooseHistoryAlgorithm"><el-option label="项目内全部算法" value=""/><el-option v-for="row in historyAlgorithms" :key="row.id" :value="row.id" :label="row.name"/></el-select></label></div><div v-if="history"><p v-if="historyAlgorithm">当前算法：{{historyState[history.state||'']||'历史待核验'}} · 其他算法：{{history.other_algorithm_trained===true?'有训练暴露证据':history.coverage==='complete'&&history.other_algorithm_trained===false?'索引内未检出':'待核验'}}</p><p>已有训练证据 {{history.summary?.training_task_count??'未提供'}} 项 · 可能参与训练 {{history.summary?.possible_training_task_count??'未提供'}} 项 · 共 {{history.total}} 条</p><p>历史覆盖{{history.coverage==='complete'?'完整':'待核验'}}。训练和评测资格以服务端准入为准。</p><el-table :data="history.items" empty-text="未查询到使用记录；历史覆盖范围需以原记录为准"><el-table-column prop="task_id" label="训练任务" min-width="160"/><el-table-column prop="algorithm_name" label="算法" min-width="120"/><el-table-column label="样本角色" width="100"><template #default="{row}">{{historyRole[row.role]||row.role||'未提供'}}</template></el-table-column><el-table-column label="使用证据" min-width="105"><template #default="{row}">{{evidenceLabel(row.evidence)}}</template></el-table-column><el-table-column prop="status" label="任务状态"/></el-table><div class="preview-actions"><el-button :disabled="history.page<=1||reads.busy.history" @click="readHistory(history.page-1)">上一页历史</el-button><span>第 {{ history.page }} 页</span><el-button :disabled="history.page*history.page_size>=history.total||reads.busy.history" @click="readHistory(history.page+1)">下一页历史</el-button></div></div><p v-else>点击后读取原历史记录。</p></section></template><template #footer><el-button @click="close">返回素材库</el-button><el-button v-if="detail&&context.legacyMaterials" type="primary" @click="legacy('annotate',detail.image.id)">{{ standalone?'标注':'在原工作台标注' }}</el-button><el-button v-if="detail&&standalone&&deleteEnabled" type="danger" plain :disabled="deletion.state.busy" @click="deletion.prepare(detail.image.id)">删除该素材</el-button></template></el-drawer><el-dialog :model-value="deletion.state.dialog" title="删除素材" width="min(540px,92vw)" :close-on-click-modal="!deletion.state.busy" :show-close="!deletion.state.busy" @close="deletion.close()"><template v-if="deletion.state.estimate?.deletion_preview"><p>本次删除 {{ deletion.state.estimate?.count ?? 0 }} 张素材，将退休素材索引及正式 GT；原图字节保留，本次释放空间 0。</p><p>正式 GT：{{ deletion.state.estimate.deletion_preview.gt_count ?? '未核验' }} 张 · 当前 Test：{{ deletion.state.estimate.deletion_preview.current_test_count ?? '未核验' }} 张</p><p>历史引用：{{ deletion.state.estimate.deletion_preview.historical_reference_count ?? '未核验' }} 张 · 活动引用：{{ deletion.state.estimate.deletion_preview.active_reference_count ?? '未核验' }} 张</p><p v-if="deletion.state.estimate.deletion_preview.reference_diagnostics_state==='UNAVAILABLE'">引用诊断暂不可用，数量保持未核验，不代表没有引用。</p></template><p v-if="deletion.state.task">任务状态：{{ deletion.statusLabel }} · 成功 {{ deletion.state.task.succeeded ?? 0 }} / {{ deletion.state.task.total ?? 1 }} 张</p><p v-if="deletion.state.summary.seen">逐项结果：成功 {{ deletion.state.summary.succeeded }} · 失败 {{ deletion.state.summary.failed }} · 未处理 {{ deletion.state.summary.pending }} · 处理中 {{ deletion.state.summary.running }}<template v-if="deletion.state.summary.conflict"> · 证据冲突 {{ deletion.state.summary.conflict }}</template>（已读 {{ deletion.state.summary.seen }} / 应有 {{ deletion.state.summary.required }}）</p><p v-if="deletion.state.notice" role="status">{{ deletion.state.notice }}</p><p v-if="deletion.state.error" role="alert">{{ deletion.state.error }}</p><template #footer><el-button :disabled="deletion.state.busy" @click="deletion.close()">取消</el-button><el-button v-if="deleteTerminal && deletion.state.unknown" :loading="deletion.state.busy" @click="deletion.verifyResults()">核验删除结果</el-button><el-button type="danger" :disabled="!deletion.state.estimate||deletion.state.busy||!!deletion.state.task||deletion.state.unknown||!!deletion.state.pendingPlanId" :loading="deletion.state.busy" @click="deletion.confirm()">确认删除</el-button></template></el-dialog></section></template>
<style scoped>
.material-library { padding-bottom: 24px; }
.material-status-strip{display:flex;flex-wrap:wrap;align-items:center;gap:6px 14px;margin-block:8px;}
.material-quick-states { display:flex; flex-wrap:wrap; gap:6px; margin:0; }
.material-quick-states :deep(.el-button) { margin:0; }
.material-quick-states :deep([aria-pressed="true"]) { color:var(--ui-primary-strong,#1d4ed8); border-color:var(--ui-primary,#2563eb); background:var(--ui-primary-soft,#eff6ff); }
.range-counts { margin:0; color:var(--ui-text-secondary,#475569); font-size:var(--ui-font-small); }
.applied-filters { display:flex;align-items:center;flex-wrap:wrap;gap:var(--ui-space-2);margin-block:8px 12px;color:var(--ui-text-secondary);font-size:var(--ui-font-small); }
.applied-filters .filter-chip { --action-bg:var(--ui-action-secondary);--action-ink:var(--ui-text);margin:0;max-inline-size:100%; }
.filter-chip-label { overflow:hidden;text-overflow:ellipsis;white-space:nowrap; }
.filter-chip :deep(> span) { display:flex;align-items:center;gap:var(--ui-space-1);min-inline-size:0; }
.filter-chip :deep(.el-icon) { flex:none; }
.selection-feedback { margin:8px 0; color:var(--ui-primary-strong,#1d4ed8); font-size:13px; }
.detail-navigation { display:flex;align-items:center;justify-content:space-between;gap:var(--ui-space-2);flex-wrap:wrap;margin-block-end:var(--ui-space-3); }
.detail-navigation > span { color:var(--ui-text-secondary);font-size:var(--ui-font-secondary);font-variant-numeric:tabular-nums; }
.detail-filename { margin:0 0 var(--ui-space-3);font-size:var(--ui-font-heading);font-weight:var(--ui-weight-heading);overflow-wrap:anywhere; }
.detail-overview { display:grid;grid-template-columns:minmax(0,1.8fr) minmax(240px,1fr);gap:var(--ui-space-4);align-items:start; }
.detail-overview > div { min-inline-size:0; }
.detail-media { --material-canvas-height:clamp(220px,50dvh,540px); }
.detail-facts,.detail-history { padding:var(--ui-space-3);min-width:0; }
.detail-facts { background:var(--ui-field-bg);border-radius:var(--ui-radius-panel); }
.detail-facts h3,.detail-history h3 { margin:0 0 var(--ui-space-3);font-size:var(--ui-font-card); }
.detail-facts :deep(.readonly-facts) { grid-template-columns:minmax(76px,.75fr) minmax(0,1.25fr); gap:5px 10px; margin:0 0 10px; }
.detail-facts summary { cursor:pointer; color:var(--ui-text-secondary,#475569); font-size:13px; }
.detail-history { margin-top:var(--ui-space-4);border-block-start:1px solid var(--ui-border-soft); }
.history-filter { margin-top:10px; }
.history-filter label { display:flex; align-items:center; gap:10px; }
.history-filter :deep(.el-select) { width:min(260px,70%); }
@media (max-width:760px){
 .detail-overview {grid-template-columns:minmax(0,1fr);}
 .detail-media {--material-canvas-height:clamp(180px,38dvh,340px);}
}
.preview-actions, .layout-controls, .card-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.preview-actions :deep(.el-button), .card-actions :deep(.el-button) { margin: 0; }
.library-actions { margin-block: 12px; }
.preview-pagination, .result-tools { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; }
.preview-pagination { justify-content: space-between; margin-top: 14px; }
.result-tools {
  margin: 16px 0;
  padding:var(--ui-space-3);
  border:1px solid var(--workspace-line,#e2e8f0);
  border-radius:12px;
  background:var(--workspace-surface,#fff);
  color: var(--workspace-muted, #666);
  font-size: 13px;
}
 .result-summary {
  display:flex;
  flex-wrap:wrap;
  align-items:center;
  gap:var(--ui-space-2);
  font-variant-numeric:tabular-nums;
}
.result-statistics { margin-inline-end:var(--ui-space-1); }
.result-view-options,.batch-strip {display:flex;align-items:center;flex-wrap:wrap;gap:8px 12px;}
.result-view-options {margin-inline-start:auto;}
.batch-strip {flex:1 0 100%;justify-content:space-between;padding-top:8px;border-top:1px solid var(--workspace-line);}
.material-batch-actions{flex:1 0 100%;}
.material-batch-actions>summary{display:none;}
.material-batch-actions.compact>summary{display:list-item;cursor:pointer;color:var(--ui-text-secondary);font-size:var(--ui-font-small);}
.material-batch-actions.compact[open]>summary{margin-bottom:6px;}
.batch-strip .el-button {margin:0;}
.batch-danger {margin-inline-start:auto;padding-inline-start:12px;border-inline-start:1px solid var(--workspace-line);}
@media(max-width:1100px){.batch-danger {margin-inline-start:0;}}

.result-tools.has-selection {
  position:sticky;
  inset-block-start:var(--ui-space-2);
  z-index:5;
  border-color:var(--el-color-primary-light-7);
  box-shadow:var(--ui-shadow-float);
}
@media (min-width:761px){
 .material-library-standalone .result-tools.has-selection{inset-block-start:calc(var(--ui-shell-header) + var(--ui-space-2));}
}
@supports (backdrop-filter: blur(4px)) {
  .result-tools.has-selection {
    background:var(--ui-frost);
    backdrop-filter:blur(var(--ui-blur));
  }
}
.result-tools.has-selection .selection-count {
  background:var(--ui-primary-soft);
  color:var(--ui-primary-strong);
  border-radius:var(--ui-radius-control);
  padding:var(--ui-space-1) var(--ui-space-2);
}
.filters summary .material-filter-icon {
  display:inline-flex;
  width:1em;
  height:1em;
  vertical-align:-.16em;
  margin-inline-end:var(--ui-space-1);
}

.selection-count { color: inherit; font-weight: 500; font-variant-numeric: tabular-nums; }
.selection-count.active { color: var(--workspace-ink, #242424); font-weight: 650; }
.layout-controls { gap: 2px; }
.layout-controls :deep([aria-pressed="true"]) {
  background: var(--workspace-hover, #f3f3f3);
  color: var(--workspace-ink, #242424);
  border-color: currentColor;
}
.selected-materials { margin: 12px 0; font-size: 13px; }
.selected-materials summary, .filters summary { cursor: pointer; }
.selected-materials ul { max-height: 180px; overflow: auto; overflow-wrap: anywhere; }
.filters { display:flex; flex-wrap:wrap; gap:var(--ui-space-2); margin:var(--ui-space-4) 0; align-items:center; }
.filters :deep(.el-button + .el-button) { margin:0; }
.filters > .el-input { flex: 1; min-width: min(180px, 100%); }
.filters > .el-select { width: min(190px, 24%); min-width: 108px; }
.filters > .primary-label-filter { flex: 0 1 120px; min-width: 105px; }
.filters details { border:1px solid var(--ui-border,#e2e8f0); border-radius:6px; padding:7px 10px; background:var(--workspace-surface,#fff); font-size:13px; }
.filters details[open] { flex-basis:100%; }
.extra-filters { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; padding-top: 16px; }
.extra-filters label { display: grid; gap: 6px; color: var(--workspace-muted, #666); }
.extra-filters :deep(.el-date-editor) { width:100%; max-width:100%; }
.material-results.grid { display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:var(--ui-space-3); }
.material-library-standalone .material-results.grid{align-items:start;grid-template-columns:repeat(3,minmax(0,1fr));}
@media(min-width:1320px){.material-library-standalone .material-results.grid{grid-template-columns:repeat(4,minmax(0,1fr));}}
@media(max-width:940px){.material-library-standalone .material-results.grid{grid-template-columns:repeat(2,minmax(0,1fr));}}
.material-card { display:flex;flex-direction:column;min-width:0;overflow:hidden; }
.material-card.is-selected { border-color:var(--el-color-primary-light-7);background:var(--ui-primary-soft); }
.image-button { min-width:0;background:var(--ui-field-bg); }
.card-copy { display: flex; flex: 1; flex-direction: column; gap: 5px; min-width: 0; padding: 10px; overflow-wrap: anywhere; }
.card-copy p, .card-copy small { margin: 0; color: var(--workspace-muted, #666); font-size: 12px; }
.card-status { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.card-copy .el-checkbox { max-width:100%;height:auto;min-width:0; }
.card-copy :deep(.el-checkbox__label) { min-width:0;color:var(--workspace-ink, #242424);font-weight:650;white-space:normal;overflow-wrap:anywhere; }
.material-library-standalone .grid .card-copy .el-checkbox { align-items:flex-start; }
.material-library-standalone .grid .card-copy :deep(.el-checkbox__input) { flex:none;margin-block-start:.25em; }
.material-library-standalone .grid .card-copy :deep(.el-checkbox__label) {
 display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden;line-height:1.4;
}
.card-provenance { min-width:0;color:var(--ui-text-secondary);font-size:var(--ui-font-small); }
.card-provenance summary { cursor:pointer; }
.card-provenance[open] p { margin-block-start:4px; }
.card-actions { margin-top: auto; padding-top: 4px; }
.card-actions .annotation-action { color: var(--workspace-ink, #242424); }
.list { display: grid; gap: 10px; }
.list .material-card { display:grid;grid-template-columns:112px minmax(0,1fr);align-items:center; }
.list .card-copy { display:grid;grid-template-columns:minmax(145px,1.4fr) repeat(auto-fit,minmax(120px,1fr));align-items:center;gap:6px 12px;padding:8px 12px; }
.list .card-actions { grid-column:1/-1;margin:0; }
.list .image-button { --media-frame:1.4; }
.list .image-button { align-self: start; }
.history-result { max-height: 260px; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; background: var(--workspace-hover, #f3f3f3); padding: 12px; border-radius: 8px; }
@media (max-width: 760px) {
  .extra-filters, .material-results.grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .list .material-card { grid-template-columns: 100px minmax(0, 1fr); }
  .result-tools .preview-actions { margin-inline-start: 0; }
}
@media (max-width: 420px) {
  .extra-filters, .material-results.grid { grid-template-columns: 1fr; }
  .material-library-standalone .material-results.grid {grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;}
  .material-library-standalone .result-tools{padding:8px;gap:6px;}
  .material-library-standalone .result-view-options .el-button{padding-inline:8px;}
  .material-library-standalone .filters{gap:6px;}
  .material-library-standalone .filters>.el-input{flex-basis:100%;}
  .material-library-standalone .filters>.el-select{flex:1;min-width:105px;width:auto;}
}
</style>
