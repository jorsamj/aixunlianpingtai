<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,onMounted,reactive,ref,watch} from 'vue';
import {ElDatePicker} from 'element-plus';
import 'element-plus/es/components/date-picker/style/css';
import {ArrowDown,Close,Edit,Filter,Grid,List,Search} from '@element-plus/icons-vue';
import type {MaterialContext,MaterialRow,MaterialFilters,MaterialDetail,MaterialPage,MaterialHistory,MaterialTab} from '../types/materials';
import {materialsApi,type AnnotationCounts} from '../api/materials';
import {getReviewLabels,type ReviewLabel} from '../api/ai-review';
import {useReadScope} from '../composables/useReadScope';
import {hasPendingReadSnapshotTasks,readCachedSnapshot,readSnapshot,refreshReadSnapshot,type ReadSnapshot} from '../app/workspace-read-cache';
import {useMaterialDelete} from '../composables/useMaterialDelete';
import {confirmMaterialSelection,validMaterialRevision} from '../app/material-selection';
import {storageSourcesUrl,type StorageSource} from '../app/storage-management';
import {nativeWorkspaceHref} from './native-workspace';
import ReadOnlyFacts from '../components/ReadOnlyFacts.vue';
import MaterialPreview from '../components/MaterialPreview.vue';
import MaterialDeleteDialog from '../components/MaterialDeleteDialog.vue';
import MaterialRename from '../components/MaterialRename.vue';
import OverflowActionMenu from '../components/OverflowActionMenu.vue';
import WorkspaceStatus,{type StatusTone} from '../components/WorkspaceStatus.vue';

type CardAction='annotate'|'review'|'ai'|'quality'|'negative';
type BulkAction=CardAction|'governance'|'classify'|'ready'|'negative'|'export';
const props=defineProps<{context:MaterialContext;standalone?:boolean;deleteEnabled?:boolean;compact?:boolean;restoreScroll?:number}>();
const emit=defineEmits<{
  card:[action:CardAction,id:string];
  bulk:[action:BulkAction];
}>();
const api=materialsApi(props.context),reads=useReadScope(props.context);
const saved=props.context.memory.materials;
let scrollToRestore=props.restoreScroll||0;
const tabs=[['all','全部素材'],['positive','正样本'],['negative','负样本'],['unannotated','待标注'],['needs_review','待审核'],['annotated','已标注'],['unprocessed','未检查'],['processed','已处理']] as const;
const statusTabs=[['all','全部'],['unannotated','待标注'],['needs_review','待审核'],['annotated','已标注'],['unprocessed','未检查'],['processed','已处理']] as const;
const scopeStatusTabs:Record<'all'|'positive'|'negative',readonly string[]>={
 all:['all','unannotated','needs_review','annotated','unprocessed','processed'],
 positive:['all','unprocessed','processed'],
 negative:['all','unprocessed','processed'],
};
function statusFromFilters(value:Partial<MaterialFilters>|undefined):MaterialTab{
 if(value?.processing_status==='processed')return 'processed';
 if(value?.processing_status==='unprocessed')return 'unprocessed';
 if(value?.annotation_state==='unannotated'||value?.annotation_state==='needs_review'||value?.annotation_state==='annotated')return value.annotation_state;
 return 'all';
}
const status:Record<string,string>={unannotated:'待标注',annotated:'已标注',confirmed_empty:'已确认无目标',partial:'标注范围不完整',needs_review:'待审核'};
const quality:Record<string,string>={pending_decision:'未检查',processed:'已处理',issue:'有问题'};
const annotationTones:Partial<Record<string,StatusTone>>={unannotated:'pending',annotated:'success',confirmed_empty:'success',partial:'warning',needs_review:'warning'};
const defaults:MaterialFilters={query:'',labels:[],annotation_state:'',sample_kind:'',processing_status:'',quality_status:'',storage_source_id:'',source_batch_id:'',created_from:'',created_to:'',dataset_id:''};
function tabFrom(value:Partial<MaterialFilters>|undefined):MaterialTab{
  if(value?.sample_kind==='positive'||value?.sample_kind==='negative')return value.sample_kind;
  if(value?.processing_status==='processed')return 'processed';
  if(value?.processing_status==='unprocessed')return 'unprocessed';
  if(value?.annotation_state==='unannotated'||value?.annotation_state==='needs_review'||value?.annotation_state==='annotated')return value.annotation_state;
  return 'all';
}
function tabFilters(key:MaterialTab,base:MaterialFilters,preserveSampleKind=false):MaterialFilters{
  const result={...base,annotation_state:'',sample_kind:preserveSampleKind?base.sample_kind||'':'',processing_status:''};
  if(key==='positive'||key==='negative')result.sample_kind=key;
  if(key==='unannotated'||key==='needs_review'||key==='annotated')result.annotation_state=key;
  if(key==='unprocessed'||key==='processed')result.processing_status=key;
  return result;
}
const savedFilters:Partial<MaterialFilters>=saved?.filters||{};
const initial={...defaults,...savedFilters,labels:[...new Set([...(savedFilters.labels||[]),...(savedFilters.label?.trim()?[savedFilters.label.trim()]:[])])]};
delete initial.label;
const initialTab=props.standalone?statusFromFilters(saved?.filters??initial):(saved?.tab&&tabs.some(([key])=>key===saved.tab)?saved.tab:tabFrom(saved?.filters??initial));
const tab=ref<MaterialTab>(initialTab);
const filters=reactive<MaterialFilters>(initial);
const applied=reactive<MaterialFilters>({...filters,labels:[...(filters.labels||[])]});
const sampleScope=computed<'all'|'positive'|'negative'>(()=>applied.sample_kind==='positive'?'positive':applied.sample_kind==='negative'?'negative':'all');
const visibleTabs=computed<readonly (readonly [string,string])[]>(()=>{
 if(!props.standalone)return tabs;
 return statusTabs.filter(([key])=>scopeStatusTabs[sampleScope.value].includes(key));
});
const scopeLabel=computed(()=>sampleScope.value==='positive'?'正样本':sampleScope.value==='negative'?'已确认负样本':'全部素材');
const scopeConflict=computed(()=>{
 if(!props.standalone)return '';
 const state=applied.annotation_state;
 if(sampleScope.value==='positive'&&state&&state!=='all'&&state!=='annotated')
  return `当前链接组合了不兼容的范围：正样本仅包含正式已标注且有目标框的素材，不能同时筛选“${status[state]||state}”。`;
 if(sampleScope.value==='negative'&&state&&state!=='all'&&state!=='confirmed_empty')
  return `当前链接组合了不兼容的范围：已确认负样本仅包含正式确认无目标的素材，不能同时筛选“${status[state]||state}”。`;
 return '';
});
const filterNames:Record<keyof MaterialFilters,string>={query:'名称',label:'标签',labels:'标签',annotation_state:'标注',sample_kind:'样本类型',processing_status:'质量处理',quality_status:'质量',storage_source_id:'来源',source_batch_id:'批次',created_from:'起始日期',created_to:'截止日期',dataset_id:'数据集'};
const filterLabels:Partial<Record<keyof MaterialFilters,Record<string,string>>>={
  annotation_state:status,sample_kind:{positive:'正样本',negative:'负样本'},
  processing_status:{unprocessed:'未检查',processed:'已处理'},quality_status:quality,
};
const filterSearch=ref<{focus:()=>void}|null>(null);
const filterOpen=ref(false),selectionOpen=ref(false);
const labelChoices=ref<ReviewLabel[]>([]),sources=ref<StorageSource[]>([]),datasets=ref<{id:string;name:string}[]>([]);
const number=ref(saved?.page||1),layout=ref<'grid'|'list'>(saved?.layout||'grid'),selected=ref<string[]>(saved?.selectedItems||[]);
const density=ref<'large'|'standard'|'compact'>(saved?.density||'standard');
const selectMode=ref(false);
const jumpPage=ref(''),jumpError=ref('');
const bulkReserve=ref(0);
let bulkObserver:ResizeObserver|undefined;
const bottomDock=ref<HTMLElement|null>(null);
const showBoxesKey=props.context.actorKey?`material-show-boxes:${JSON.stringify([props.context.actorKey,props.context.projectId])}`:'';
function initialShowBoxes(){
  if(typeof saved?.showBoxes==='boolean')return saved.showBoxes;
  if(props.standalone&&showBoxesKey)try{const value=sessionStorage.getItem(showBoxesKey);if(value==='0')return false;if(value==='1')return true}catch{/* display-only preference */}
  return true;
}
const page=ref<MaterialPage|null>(null),loadedContext=ref(''),loadedScope=ref(''),detail=ref<MaterialDetail|null>(null),drawer=ref(false),showBoxes=ref(initialShowBoxes()),history=ref<MaterialHistory|null>(null),selectionNote=ref('');
// Display-only cache echo shown while an authority read resolves. It never
// counts as loadedContext/loadedScope or as a verified selection.
const provisionalEcho=ref(false);
let provisionalEchoKey='';
let scrollRestoreFrame=0,scrollRestoreToken=0,scrollRestoreCancel:undefined|(()=>void),scrollRestoreStopped=false;
const annotationCounts=ref<AnnotationCounts|null>(null);
let countsKey='';
const filteredAll=ref(saved?.filteredAll===true),excluded=ref<string[]>(Array.isArray(saved?.excludedItems)?saved.excludedItems.filter((id:unknown)=>typeof id==='string'):[]);
const selectionRevision=ref(saved?.selectionRevision),explicitRevision=ref(saved?.explicitRevision);
let restoredExplicit=saved?.restoredExplicit;
const historyAlgorithm=ref(''),historyAlgorithms=ref<{id:string;name:string}[]>([]);
const historyState:Record<string,string>={used:'已有实际训练证据',possible:'可能参与训练',selected:'有选材记录',unused:'索引内未发现匹配',unknown:'历史未知',test_reserved:'有 Test 保护记录',eval_only:'有评测使用证据'};
const historyRole:Record<string,string>={train:'Train',validation:'Val',test:'Test'};
const detailId=ref(saved?.detailId||''),selectionPage=ref(1),renameTarget=ref<MaterialRow|null>(null);
const clearProjectOpen=ref(false),clearProjectInput=ref(''),clearProjectError=ref('');
const deletion=useMaterialDelete({
  enabled:()=>!!props.standalone&&!!props.deleteEnabled,
  projectId:()=>props.context.projectId,
  actorKey:()=>props.context.actorKey||'',
  projectName:()=>props.context.projectName||'',
  async onSettled(result){
    if(result.deletedIds.length){
      const deleted=new Set(result.deletedIds);
      if(page.value){
        const items=page.value.items.filter(row=>!deleted.has(row.id));
        page.value={...page.value,items};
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
const detailPosition=computed(()=>(page.value?.items||[]).findIndex(row=>row.id===detailId.value));
const selectedSet=computed(()=>filteredAll.value?new Set((page.value?.items||[]).filter(row=>!excluded.value.includes(row.id)).map(row=>row.id)):new Set(selected.value));
const selectedCount=computed(()=>filteredAll.value?Math.max(0,(page.value?.total||0)-excluded.value.length):selected.value.length);
const hasSelection=computed(()=>filteredAll.value||selected.value.length>0);
const visibleSelection=computed(()=>selected.value.slice((selectionPage.value-1)*50,selectionPage.value*50));
const pageButtons=computed<(number|null)[]>(()=>{
  const total=page.value?.total_pages||0,current=page.value?.page||1;
  if(total<=0)return [];
  if(total<=7)return Array.from({length:total},(_,index)=>index+1);
  const wanted=[1,current-1,current,current+1,total].filter(value=>value>=1&&value<=total);
  const unique=[...new Set(wanted)].sort((a,b)=>a-b);
  const result:(number|null)[]=[];
  for(const value of unique){
    if(result.length&&typeof result[result.length-1]==='number'&&value-(result[result.length-1] as number)>1)result.push(null);
    result.push(value);
  }
  return result;
});
const appliedBadges=computed(()=>{
  const result:{key:keyof MaterialFilters;name:string;label:string;value?:string}[]=[];
  const tabScope=tabFilters(tab.value,defaults,props.standalone);
  for(const [key,name] of Object.entries(filterNames) as [keyof MaterialFilters,string][]){
    if(key==='label')continue;
    if(key==='sample_kind'&&props.standalone)continue;
    if(key==='labels'){
      for(const value of applied.labels||[])if(value.trim())result.push({key,name,label:labelName(value),value});
      continue;
    }
    const value=String(applied[key]??'');
    if(!value.trim())continue;
    if(value===tabScope[key]||(key==='annotation_state'&&value==='all'))continue;
    result.push({key,name,label:filterLabels[key]?.[value]||value});
  }
  return result;
});
const filterCount=computed(()=>appliedBadges.value.length);
const sourceOptions=computed(()=>{
  const rows=sources.value.filter(row=>row.enabled!==false).map(row=>({id:row.id,name:row.name||row.id}));
  if(filters.storage_source_id&&!rows.some(row=>row.id===filters.storage_source_id))
    rows.push({id:filters.storage_source_id,name:'来源待核对'});
  return rows;
});
const labelOptions=computed(()=>{
  const rows=labelChoices.value.map(row=>({code:row.code,label:row.display_name||row.code}));
  for(const code of filters.labels||[])if(!rows.some(row=>row.code===code))rows.push({code,label:code});
  return rows;
});
const labelSearch=ref('');
const filteredLabelOptions=computed(()=>{
  const term=labelSearch.value.trim().toLocaleLowerCase();
  return term?labelOptions.value.filter(row=>row.label.toLocaleLowerCase().includes(term)||row.code.toLocaleLowerCase().includes(term)):labelOptions.value;
});
function labelName(code:string){return labelOptions.value.find(row=>row.code===code)?.label||code}
function removeDraftLabel(code:string){filters.labels=(filters.labels||[]).filter(value=>value!==code)}
function reloadLabels(){
  const snapshot:ReadSnapshot={projectId:props.context.projectId,group:'materials',identity:'labels-catalog',ttlMs:30_000};
  void reads.run('labels',signal=>refreshReadSnapshot(snapshot,requestSignal=>getReviewLabels(props.context.projectId,requestSignal),signal).then(value=>({value})),result=>{labelChoices.value=result.value});
}
function toggleDraftLabel(code:string){
  const current=filters.labels||[];
  filters.labels=current.includes(code)?current.filter(value=>value!==code):[...current,code];
}
const filterTrigger=ref<{focus:()=>void}|null>(null);
function closeFilters(){filterOpen.value=false;void nextTick(()=>filterTrigger.value?.focus())}
const negativeAvailable=computed(()=>!filteredAll.value&&selected.value.length>0&&selected.value.length<=200);

function readerQuery(){
  const query:Record<string,string|string[]>={};
  for(const [key,value] of Object.entries(applied)){
    if(key==='labels'){
      const labels=[...new Set([...(applied.labels||[]),...(applied.label?.trim()?[applied.label.trim()]:[])])].filter(Boolean);
      if(labels.length)query.label=labels;
    }else if(key!=='label'&&typeof value==='string'&&value.trim())query[key]=value;
  }
  return query;
}
const nativeUploadHref=computed(()=>nativeWorkspaceHref(props.context.projectId,'materials','数据集',{
  query:{...readerQuery(),upload:'1'},returnQuery:{vue_material_library:'1'},
}));
const nativeMaterialsHref=computed(()=>nativeWorkspaceHref(props.context.projectId,'materials','数据集',{
  query:readerQuery(),returnQuery:{vue_material_library:'1'},
}));
const nativeLabelsHref=computed(()=>nativeWorkspaceHref(props.context.projectId,'labels','标签管理',{returnQuery:{vue_material_library:'1'}}));
const nativePublicNegativeHref=computed(()=>nativeWorkspaceHref(props.context.projectId,'materials/negative-pool','数据集',{returnQuery:{vue_material_library:'1'}}));

function sourceName(id?:string){
  if(!id)return '未提供';
  const row=sources.value.find(item=>item.id===id);
  if(row?.name)return row.name;
  return id==='default_local'?'平台本地存储':'来源待核对';
}
const sourceTypeNames:Record<string,string>={raw:'原始素材',upload:'本地上传',local_path:'本地路径导入',url:'网络地址导入',storage_import:'存储源导入',video_frame:'视频抽帧'};
function sourceTypeName(value?:string){
  if(!value)return '未提供';
  return sourceTypeNames[value]||`未识别的来源类型（${value}）`;
}
function datasetName(id?:string){
  if(!id)return '未提供';
  const row=datasets.value.find(item=>item.id===id);
  // Directory names are authoritative for real datasets (including names
  // equal to their id). Only the synthetic "default" placeholder must never
  // be presented as a business dataset name.
  if(row?.name&&(id!=='default'||row.name!=='default'))return row.name;
  return `数据集${id}（识别信息，未找到可信业务名称）`;
}
function dateText(value?:string){
  if(!value)return '未提供';
  const date=new Date(value);
  return Number.isNaN(date.getTime())?value:date.toLocaleString('zh-CN',{hour12:false,timeZone:'Asia/Shanghai'});
}
function byteText(value?:number){
  if(typeof value!=='number'||!Number.isFinite(value)||value<0)return '未提供';
  if(value<1024)return `${value} B`;
  if(value<1024*1024)return `${(value/1024).toFixed(value<10*1024?1:0)} KB`;
  return `${(value/(1024*1024)).toFixed(1)} MB`;
}
function stateLabel(row:MaterialRow){return status[row.annotation_state||'']||'状态待核对';}
function boxText(row:MaterialRow){return typeof row.box_count==='number'?`${row.box_count} 框`:'框数未提供';}
function primaryAction(row:MaterialRow){return row.annotation_state==='needs_review'
  ?{label:'审核',action:'review' as const}:{label:'标注',action:'annotate' as const};}
function remember(){
  if(!props.context.memory)return;
  props.context.memory.materials={
    filters:{...applied},page:number.value,layout:layout.value,density:density.value,selectedItems:selected.value,detailId:props.standalone?detailId.value:undefined,
    tab:tab.value,filteredAll:filteredAll.value,excludedItems:[...excluded.value],resultTotal:contextKey()===loadedContext.value?page.value?.total:undefined,
    selectionRevision:filteredAll.value?selectionRevision.value:undefined,explicitRevision:explicitRevision.value,restoredExplicit,
    showBoxes:showBoxes.value,
  };
}
function cancelScrollRestore(){
  scrollRestoreToken++;
  if(scrollRestoreFrame){window.cancelAnimationFrame(scrollRestoreFrame);scrollRestoreFrame=0;}
  scrollRestoreCancel?.();scrollRestoreCancel=undefined;
}
function restoreSavedScrollOnce(){
  const top=scrollToRestore;
  if(!(top>0))return;
  const identity=contextKey();
  scrollToRestore=0;
  cancelScrollRestore();
  const token=scrollRestoreToken;
  let cancelled=false;
  const cancelForUser=()=>{if(cancelled)return;cancelled=true;cancelScrollRestore();};
  const events:Array<keyof WindowEventMap>=['wheel','touchmove','keydown'];
  for(const event of events)window.addEventListener(event,cancelForUser,{passive:true});
  scrollRestoreCancel=()=>{for(const event of events)window.removeEventListener(event,cancelForUser);};
  void nextTick(()=>{
    if(cancelled||token!==scrollRestoreToken||scrollRestoreStopped)return;
    scrollRestoreFrame=window.requestAnimationFrame(()=>{
      scrollRestoreFrame=0;
      scrollRestoreCancel?.();scrollRestoreCancel=undefined;
      if(cancelled||token!==scrollRestoreToken||scrollRestoreStopped||contextKey()!==identity)return;
      window.scrollTo({top,behavior:'instant'});
    });
  });
}
watch(showBoxes,value=>{
  if(!props.standalone||!showBoxesKey)return;
  try{sessionStorage.setItem(showBoxesKey,value?'1':'0')}catch{/* display-only preference */}
  remember();
});
function resetDetail(){detailId.value='';pendingDetail.value=null;detailTab.value='annotation';reads.cancel('detail');reads.cancel('history');drawer.value=false;detail.value=null;history.value=null;historyAlgorithm.value='';historyAlgorithms.value=[];}
function close(){resetDetail();remember();}
function contextKey(){return JSON.stringify([{...applied,labels:[...(applied.labels||[])].sort()},number.value]);}
function load(clamp=false,refreshCounts=false,verifyDeleteSurvivors=false,force=false){
  const countsFilter={...applied,labels:[...(applied.labels||[])]};
  const newCountsKey=JSON.stringify(countsFilter);
  if(refreshCounts||countsKey!==newCountsKey){
    countsKey=newCountsKey;
    if(refreshCounts)annotationCounts.value=null;
    const countsSnapshot:ReadSnapshot={projectId:props.context.projectId,group:'materials',identity:'annotation-counts:'+newCountsKey,ttlMs:30_000};
    const countsRead=refreshCounts
      ?(signal:AbortSignal)=>refreshReadSnapshot(countsSnapshot,requestSignal=>api.annotationCounts(countsFilter,requestSignal),signal).then(value=>({value,source:'network' as const}))
      :(signal:AbortSignal)=>readSnapshot(countsSnapshot,requestSignal=>api.annotationCounts(countsFilter,requestSignal),signal);
    void reads.run('annotationCounts',countsRead,result=>{annotationCounts.value=result.value});
  }
  remember();
  const key=contextKey();
  const scope=JSON.stringify(applied);
  if(loadedScope.value!==scope&&(!provisionalEcho.value||provisionalEchoKey!==key)){
    page.value=null;
    provisionalEcho.value=false;
    provisionalEchoKey='';
    cancelScrollRestore();
  }
  const read=clamp?api.listAtOrBefore:api.list;
  const previousSelection=restoredExplicit??selected.value;
  const filter={...applied,labels:[...(applied.labels||[])]},requestedPage=number.value;
  const snapshot:ReadSnapshot={projectId:props.context.projectId,group:'materials',
    identity:key,ttlMs:30_000};
  const requiresAuthority=force||refreshCounts||verifyDeleteSurvivors||
    (props.standalone&&(previousSelection.length>0||filteredAll.value||!!deletePending.value));
  const canEchoCachedPage=props.standalone&&clamp&&requiresAuthority&&!page.value&&
    !filteredAll.value&&!deletePending.value&&!force&&!verifyDeleteSurvivors&&!refreshCounts&&
    !hasPendingReadSnapshotTasks(['materials'],props.context.projectId);
  if(canEchoCachedPage){
    const cached=readCachedSnapshot<MaterialPage>(snapshot);
    if(cached?.page===requestedPage&&Array.isArray(cached.items)){
      page.value=cached;
      provisionalEcho.value=true;
      provisionalEchoKey=key;
      restoreSavedScrollOnce();
    }
  }
  return reads.run('materials',async signal=>{
    const loaded=requiresAuthority
      ?await refreshReadSnapshot(snapshot,requestSignal=>read(filter,requestedPage,requestSignal),signal).then(value=>({value,source:'network' as const}))
      :await readSnapshot(snapshot,requestSignal=>read(filter,requestedPage,requestSignal),signal);
    const value=loaded.value;
    let verified=false;
    const revision=value.repository_revision;
    if(props.standalone&&previousSelection.length&&validMaterialRevision(revision)&&
      (verifyDeleteSurvivors||(restoredExplicit&&(revision===explicitRevision.value||saved?.recheckAnnotationReturn)))){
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
    provisionalEcho.value=false;
    provisionalEchoKey='';
    page.value=value;loadedContext.value=key;loadedScope.value=scope;
    if(number.value!==value.page){number.value=value.page;loadedContext.value=contextKey()}
    if(pendingDetail.value){
      const wanted=pendingDetail.value==='first'?value.items[0]:value.items[value.items.length-1];
      pendingDetail.value=null;
      if(wanted)open(wanted.id);
    }
    remember();
    restoreSavedScrollOnce();
  });
}
function refresh(){return load(false,true,false,true);}
function syncTab(){
  const next=tabFilters(tab.value,filters,props.standalone);
  filters.annotation_state=next.annotation_state;filters.sample_kind=next.sample_kind;filters.processing_status=next.processing_status;
}
function syncAppliedTab(){
  const next=tabFilters(tab.value,applied,props.standalone);
  applied.annotation_state=next.annotation_state;applied.sample_kind=next.sample_kind;applied.processing_status=next.processing_status;
}
function setTab(next:MaterialTab){
  if(!props.standalone&&(next==='positive'||next==='negative')){
    setSampleScope(next);
    return;
  }
  if(tab.value===next)return;
  tab.value=next;
  syncTab();
  syncAppliedTab();
  number.value=1;
  resetDetail();
  clearSelectionScope();
  remember();
  void load();
}
function setSampleScope(next:'all'|'positive'|'negative'){
  const kind=next==='all'?'':next;
  const nextStatus=statusFromFilters(applied);
  const allowed=scopeStatusTabs[next].includes(nextStatus)?nextStatus:'all';
  filters.sample_kind=kind;
  applied.sample_kind=kind;
  if(props.standalone){
    tab.value=allowed;
    const next2=tabFilters(allowed,filters,true), nextApplied=tabFilters(allowed,applied,true);
    filters.annotation_state=next2.annotation_state;
    applied.annotation_state=nextApplied.annotation_state;
  }else{
    tab.value=next;
    syncTab();syncAppliedTab();
  }
  number.value=1;
  resetDetail();
  clearSelectionScope();
  remember();
  void load();
}
function resetScopeStatus(){
  if(!props.standalone)return;
  tab.value='all';
  filters.annotation_state='';
  applied.annotation_state='';
  number.value=1;
  resetDetail();
  clearSelectionScope();
  remember();
  void load();
}
async function search(){
  Object.assign(applied,filters);
  applied.labels=[...(filters.labels||[])];
  number.value=1;
  resetDetail();
  clearSelectionScope();
  filterOpen.value=false;
  await load();
}
/** Immediate server filters never apply the filter-popover draft. Only the
 *  named field changes; labels, batch, quality and date stay draft until the
 *  popover's explicit Apply action. */
async function applyImmediate(key:'query'|'storage_source_id'){
  const value=(filters as unknown as Record<string,string>)[key]||'';
  if((applied as unknown as Record<string,string>)[key]===value)return;
  (applied as unknown as Record<string,string>)[key]=value;
  number.value=1;
  resetDetail();
  clearSelectionScope();
  remember();
  await load();
}
async function resetFilters(){
  Object.assign(filters,defaults);
  syncTab();
  filterOpen.value=false;
  await search();
}
function cancelFilters(){
  Object.assign(filters,applied);
  filters.labels=[...(applied.labels||[])];
  closeFilters();
}
async function removeFilter(key:keyof MaterialFilters,value?:string){
  const next:MaterialFilters={...applied};
  if(key==='labels')next.labels=(applied.labels||[]).filter(item=>item!==value);
  else if(key==='label')next.label='';
  else (next as unknown as Record<string,unknown>)[key]='';
  Object.assign(filters,next,{labels:[...(next.labels||[])]});
  Object.assign(applied,next);
  applied.labels=[...(next.labels||[])];
  number.value=1;
  resetDetail();
  clearSelectionScope();
  filterOpen.value=false;
  remember();
  await load();
  await nextTick();
  filterSearch.value?.focus();
}
async function turn(delta:number){
  if(provisionalEcho.value)return;
  number.value+=delta;resetDetail();
  await load(true);
  if(reads.errors.materials&&page.value){number.value=page.value.page;remember();}
}
async function goToPage(target:number){
  if(provisionalEcho.value)return;
  const total=page.value?.total_pages||0;
  if(!Number.isSafeInteger(target)||target<1||target>total){jumpError.value=`请输入 1 至 ${total} 之间的页码`;return}
  jumpError.value='';jumpPage.value='';
  if(target===number.value)return;
  number.value=target;resetDetail();
  await load();
  if(reads.errors.materials&&page.value){number.value=page.value.page;remember();}
}
function skipJump(){const target=Number(jumpPage.value);goToPage(target)}
function clearSelectionScope(){reads.cancel('selection');filteredAll.value=false;excluded.value=[];selectionRevision.value=undefined;}
function clearSelection(){clearSelectionScope();selected.value=[];selectionPage.value=1;selectionNote.value='';selectionOpen.value=false;remember();}
function dropForbiddenMaterialState(){
 reads.cancel('annotationCounts');annotationCounts.value=null;countsKey='';
 clearSelectionScope();selected.value=[];restoredExplicit=undefined;explicitRevision.value=undefined;
 page.value=null;loadedContext.value='';loadedScope.value='';
 provisionalEcho.value=false;provisionalEchoKey='';
 scrollToRestore=0;cancelScrollRestore();
 resetDetail();
 selectionNote.value='当前素材读取权限已失效，原列表、详情和选择已清除；请重新授权后刷新。';
 remember();
}
watch(()=>reads.errorStatus.materials,status=>{if(status===403)dropForbiddenMaterialState()});
watch(()=>reads.errorStatus.detail,status=>{if(status===403)resetDetail()});
watch(()=>reads.errorStatus.labels,status=>{if(status===403)labelChoices.value=[]});
watch(()=>reads.errorStatus.sources,status=>{if(status===403)sources.value=[]});
watch(()=>reads.errorStatus.datasets,status=>{if(status===403)datasets.value=[]});
function restoreUploadedSelection(ids:string[],revision:number){
  if(provisionalEcho.value)return;
  clearSelectionScope();
  selected.value=[...new Set(ids)];
  selectionPage.value=1;
  number.value=1;
  restoredExplicit=selected.value;
  explicitRevision.value=revision;
  selectionNote.value='已选中本次上传的素材';
  void load();
}
function viewSelected(id:string){selectionOpen.value=false;open(id)}
function batchFilters(){
  const {label,labels,storage_source_id,...values}=applied;
  const labelList=[...new Set([...(labels||[]),...(label?.trim()?[label.trim()]:[])])].filter(Boolean);
  return {...Object.fromEntries(Object.entries(values).filter(([,value])=>typeof value==='string'&&value.trim())),
    ...(labelList.length?{labels:labelList}:{}),...(storage_source_id.trim()?{storage_source_ids:[storage_source_id.trim()]}:{})};
}
function selectFiltered(){
  if(provisionalEcho.value)return;
  const original=page.value,key=contextKey(),explicit=selected.value,exceptions=excluded.value;
  if(!original)return;
  const expectedRevision=original.repository_revision;
  if(!validMaterialRevision(expectedRevision)){
    void reads.run('selection',async()=>{throw new Error('素材列表修订未确认，请刷新后重新全选')},()=>{});
    return;
  }
  void reads.run('selection',signal=>api.filteredRevision({...applied},signal,expectedRevision),value=>{
    if(key!==contextKey()||original!==page.value||explicit!==selected.value||exceptions!==excluded.value||
      value.total!==original.total||value.repository_revision!==expectedRevision)
      throw new Error('素材范围已变化，请刷新后重新全选');
    selectionRevision.value=expectedRevision;filteredAll.value=true;selected.value=[];excluded.value=[];
    selectionNote.value='已选择全部筛选结果；可取消单张排除';remember();
  });
}
function invertPage(){
  if(provisionalEcho.value||!page.value)return;
  if(filteredAll.value){
    const set=new Set(excluded.value);
    for(const row of page.value.items){if(set.has(row.id))set.delete(row.id);else set.add(row.id)}
    excluded.value=[...set];selectionNote.value='已反选当前页筛选结果';remember();
  }else{
    const set=new Set(selected.value);
    for(const row of page.value.items){if(set.has(row.id))set.delete(row.id);else set.add(row.id)}
    const next=[...set];
    if(!props.standalone&&next.length>200){selectionNote.value='反选后超过 200 张选择上限，请缩小范围';return}
    selected.value=next;selectionNote.value='已反选当前页素材';remember();
  }
}
function excludePageSelected(){
  if(provisionalEcho.value||!page.value)return;
  if(filteredAll.value){
    const set=new Set(excluded.value);
    for(const row of page.value.items)set.add(row.id);
    excluded.value=[...set];
  }else{
    const ids=new Set(page.value.items.map(row=>row.id));
    selected.value=selected.value.filter(id=>!ids.has(id));
  }
  selectionNote.value='已排除当前页已选素材';remember();
}
function choosePage(){
  if(provisionalEcho.value||!page.value)return;
  if(filteredAll.value){
    const ids=new Set(page.value.items.map(row=>row.id));
    excluded.value=excluded.value.filter(id=>!ids.has(id));remember();return;
  }
  selected.value=[...new Set([...selected.value,...page.value.items.map(row=>row.id)])];remember();
}
function choose(id:string,value:boolean){
  if(provisionalEcho.value)return;
  selectionNote.value='';
  if(filteredAll.value){
    excluded.value=value?excluded.value.filter(x=>x!==id):[...new Set([...excluded.value,id])];
    remember();return;
  }
  if(value&&!selected.value.includes(id))selected.value=[...selected.value,id];
  if(!value)selected.value=selected.value.filter(x=>x!==id);
  selectionPage.value=Math.min(selectionPage.value,Math.max(1,Math.ceil(selected.value.length/50)));
  remember();
}
function startDelete(){
  if(provisionalEcho.value||!props.deleteEnabled)return;
  if(filteredAll.value){
    void deletion.prepareFiltered({
      scope:'FILTERED',filters:batchFilters(),excluded_image_ids:[...excluded.value],
      ...(Number.isSafeInteger(selectionRevision.value)?{repository_revision:selectionRevision.value}:{}),
    });
  }else void deletion.prepareMany(selected.value);
}
function open(id:string){
  resetDetail();detailId.value=id;drawer.value=true;remember();
  void reads.run('detail',signal=>api.detail(id,signal),value=>{detail.value=value});
}
async function browseDetail(offset:-1|1){
  const items=page.value?.items||[],position=detailPosition.value;
  if(position<0)return;
  const within=position+offset;
  if(within>=0&&within<items.length){open(items[within].id);return}
  const target=number.value+offset;
  if(target<1||target>(page.value?.total_pages||1))return;
  pendingDetail.value=offset>0?'first':'last';number.value=target;
  await load();
  if(reads.errors.materials&&page.value){
    pendingDetail.value=null;number.value=page.value.page;remember();
  }
}
function detailOwnsTopLayer(){
  const ownLayer=document.querySelector<HTMLElement>('.detail-overview')?.closest<HTMLElement>('.el-overlay');
  if(!ownLayer)return false;
  const layers=Array.from(document.querySelectorAll<HTMLElement>('.el-overlay')).filter(layer=>{
    const style=getComputedStyle(layer);
    return style.display!=='none'&&style.visibility!=='hidden'&&layer.getClientRects().length>0;
  });
  if(!layers.length)return false;
  let top=layers[0],topZ=Number(getComputedStyle(top).zIndex)||0;
  for(const layer of layers.slice(1)){
    const z=Number(getComputedStyle(layer).zIndex)||0;
    if(z>=topZ){top=layer;topZ=z}
  }
  return top===ownLayer;
}
function detailShortcut(event:KeyboardEvent){
  if(!drawer.value||!detail.value||event.defaultPrevented||event.isComposing||event.ctrlKey||event.metaKey||event.altKey)return;
  if(!detailOwnsTopLayer())return;
  const target=event.target instanceof HTMLElement?event.target:null;
  if(target?.closest('input,textarea,select,[contenteditable="true"],[role="textbox"],[role="combobox"],[role="spinbutton"]'))return;
  if(event.key==='ArrowLeft'||event.key==='ArrowRight'){
    event.preventDefault();event.stopPropagation();browseDetail(event.key==='ArrowLeft'?-1:1);
  }
}
function renamed(id:string,filename:string){
  if(page.value)page.value={...page.value,items:page.value.items.map(row=>row.id===id?{...row,filename}:row)};
  if(detail.value?.image.id===id)detail.value={...detail.value,image:{...detail.value.image,filename}};
  renameTarget.value=null;
  if(applied.query.trim())void load();
}
function cardAction(action:CardAction|'view'|'rename'|'delete',row:MaterialRow){
  if(provisionalEcho.value&&action!=='view')return;
  if(action==='view'){open(row.id);return}
  if(action==='rename'){renameTarget.value=row;return}
  if(action==='delete'){void deletion.prepare(row.id);return}
  emit('card',action,row.id);
}
function deleteDetailMaterial(){
  if(provisionalEcho.value||!detail.value)return;
  void deletion.prepare(detail.value.image.id);
}
function emitBulkAction(action:BulkAction){
  if(provisionalEcho.value)return;
  emit('bulk',action);
}
function bulkMore(action:'negative'|'export'|'governance'|'classify'|'ready'){
  if(provisionalEcho.value)return;
  if(action==='export'){exportSelection();return}
  emitBulkAction(action);
}
function exportSelection(){
  if(provisionalEcho.value)return;
  const payload=filteredAll.value?{
    project_id:props.context.projectId,kind:'material_selection_manifest',scope:'filtered_scope',
    filters:batchFilters(),excluded_image_ids:[...excluded.value],estimated_count:selectedCount.value,
    repository_revision:selectionRevision.value,
  }:{
    project_id:props.context.projectId,kind:'material_selection_manifest',scope:'explicit_selected_ids',
    image_ids:[...selected.value],filters:batchFilters(),
  };
  const blob=new Blob([JSON.stringify(payload,null,2)],{type:'application/json'});
  const url=URL.createObjectURL(blob),link=document.createElement('a');
  link.href=url;link.download='素材选择清单.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),0);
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
function chooseHistoryAlgorithm(){history.value=null;readHistory();}
const detailLabels=computed(()=>{
  const current=detail.value;
  if(!current)return undefined;
  const values=[...(current.image.labels||[]),...(current.annotation.reviewed_label_codes||[])]
    .map(value=>String(value||'').trim()).filter(Boolean);
  return values.length?[...new Set(values)].join('、'):undefined;
});
const detailTab=ref<'annotation'|'material'|'history'>('annotation');
const pendingDetail=ref<'first'|'last'|null>(null);
const detailAnnotationFacts=computed<[string,unknown][]>(()=>{
  const current=detail.value;
  if(!current)return [];
  return [
    ['标注状态',status[current.annotation.annotation_state]||current.annotation.annotation_state||'未提供'],
    ['标签',detailLabels.value],
    ['真实框数',current.boxes_total],
    ['最近标注',dateText(current.annotation.updated_at)],
  ];
});
const detailMaterialFacts=computed<[string,unknown][]>(()=>{
  const current=detail.value;
  if(!current)return [];
  const width=Number(current.image.width),height=Number(current.image.height);
  return [
    ['图片尺寸',width>0&&height>0?`${width} × ${height}`:undefined],
    ['素材来源',sourceTypeName(current.image.source_type)],
    ['存储来源',sourceName(current.image.storage_source_id)],
    ['质量状态',quality[current.image.quality_status||'']||current.image.quality_status||'未提供'],
    ['数据集',datasetName(current.image.dataset_id)],
    ['文件大小',byteText(current.image.size_bytes)],
    ['创建时间',dateText(current.image.created_at)],
    ['更新时间',current.image.updated_at?dateText(current.image.updated_at):'未提供'],
  ];
});
const detailBoxes=computed(()=>(detail.value?.annotation.boxes||[]).slice(0,12).map((box,index)=>({index:index+1,...box})));
const detailGlobalPosition=computed(()=>detailPosition.value<0||!page.value?null:(page.value.page-1)*page.value.page_size+detailPosition.value+1);
const detailTechnicalFacts=computed<[string,unknown][]>(()=>{
  const current=detail.value;
  if(!current)return [];
  return [
    ['标注版本',current.annotation.annotation_version],
    ['存储类型',current.image.storage_type],
    ['素材来源类型',current.image.source_type],
    ['技术ID',current.image.id],
    ['文件大小（字节）',current.image.size_bytes],
    ['SHA256',current.image.content_sha256],
    ['标注源内容 SHA256',current.annotation.source_content_sha256],
    ['数据集 ID',current.image.dataset_id],
    ['导入批次',current.image.source_batch_id||current.image.import_batch_id],
    ['源文件可用性',current.image.source_available===true?'后端确认可用':current.image.source_available===false?'后端确认不可用':'未提供'],
    ['标注异常',current.image.annotation_issue_type],
    ['质量状态',quality[current.image.quality_status||'']||current.image.quality_status],
  ];
});
const detailRaw=computed(()=>detail.value?JSON.stringify(detail.value,null,2):'');
function openClearProject(){
  if(provisionalEcho.value||!props.standalone||!props.deleteEnabled||!props.context.projectName)return;
  clearProjectInput.value='';clearProjectError.value='';clearProjectOpen.value=true;
}
async function confirmClearProject(){
  if(provisionalEcho.value)return;
  const expected=props.context.projectName||'';
  if(!expected||clearProjectInput.value!==expected){clearProjectError.value='请输入完整项目名称进行确认';return}
  clearProjectError.value='';
  clearProjectOpen.value=false;
  await deletion.prepareProject(clearProjectInput.value);
  if(!deletion.state.dialog&&deletion.state.error){
    clearProjectError.value=deletion.state.error;
    clearProjectOpen.value=true;
  }
}
function legacyUpload(){remember();props.context.legacyMaterials?.('upload');}
function openNegativePool(){remember();props.context.openNegativePool?.();}
let queryTimer:number|undefined;
watch(()=>filters.query,value=>{
  if(value===applied.query)return;
  window.clearTimeout(queryTimer);
  queryTimer=window.setTimeout(()=>{if(filters.query===value)void applyImmediate('query')},250);
});
watch(()=>filters.storage_source_id,value=>{
  if(value===applied.storage_source_id)return;
  void applyImmediate('storage_source_id');
});
function observeBulkBar(){
  bulkObserver?.disconnect();bulkObserver=undefined;
  if(!bottomDock.value){bulkReserve.value=0;return}
  bulkReserve.value=bottomDock.value.getBoundingClientRect().height;
  if(typeof ResizeObserver==='undefined')return;
  const target=bottomDock.value;
  bulkObserver=new ResizeObserver(entries=>{const height=entries[0]?.contentRect.height;if(typeof height==='number')bulkReserve.value=Math.ceil(height)});
  bulkObserver.observe(target);
}
watch([hasSelection,()=>page.value?.items.length,layout,density],async()=>{await nextTick();observeBulkBar()},{flush:'post'});
onMounted(()=>{
  window.addEventListener('keydown',detailShortcut,true);
  void load(true);
  const labelsSnapshot:ReadSnapshot={projectId:props.context.projectId,group:'materials',identity:'labels-catalog',ttlMs:30_000};
  const sourcesSnapshot:ReadSnapshot={projectId:props.context.projectId,group:'materials',identity:'storage-sources-catalog',ttlMs:30_000};
  const datasetsSnapshot:ReadSnapshot={projectId:props.context.projectId,group:'materials',identity:'datasets-catalog',ttlMs:30_000};
  void reads.run('labels',signal=>readSnapshot(labelsSnapshot,requestSignal=>getReviewLabels(props.context.projectId,requestSignal),signal),result=>{labelChoices.value=result.value});
  void reads.run('sources',signal=>readSnapshot(sourcesSnapshot,requestSignal=>props.context.get<{items:StorageSource[]}>(storageSourcesUrl,{signal:requestSignal}).then(value=>{
    if(!Array.isArray(value.items))throw new Error('存储来源响应无效');
    return value.items;
  }),signal),result=>{sources.value=result.value});
  void reads.run('datasets',signal=>readSnapshot(datasetsSnapshot,requestSignal=>props.context.get<{ok:boolean;project_id:string;items:{id:string;name:string}[]}>(
    `/api/projects/${encodeURIComponent(props.context.projectId)}/datasets?directory_only=true`,{signal:requestSignal}).then(value=>{
    if(value.ok!==true||value.project_id!==props.context.projectId||!Array.isArray(value.items))throw new Error('数据集目录响应无效');
    return value.items;
  }),signal),result=>{datasets.value=result.value});
  if(props.standalone&&props.deleteEnabled)void deletion.recover();
  if(detailId.value)open(detailId.value);
  void nextTick(observeBulkBar);
});
onBeforeUnmount(()=>{scrollRestoreStopped=true;cancelScrollRestore();window.removeEventListener('keydown',detailShortcut,true);window.clearTimeout(queryTimer);bulkObserver?.disconnect()});
function applyRouteState(next:Partial<MaterialFilters>,pageNumber:number){
  const normalized={...defaults,...next,labels:[...new Set([...(next.labels||[]),...(next.label?.trim()?[next.label.trim()]:[])])]};
  delete (normalized as {label?:string}).label;
  Object.assign(filters,normalized,{labels:[...(normalized.labels||[])]});
  Object.assign(applied,normalized,{labels:[...(normalized.labels||[])]});
  number.value=Math.max(1,Number.isSafeInteger(pageNumber)&&pageNumber>0?pageNumber:1);
  tab.value=props.standalone?statusFromFilters(applied):tabFrom(applied);
  if(!props.standalone)syncAppliedTab();
  resetDetail();
  clearSelectionScope();
  remember();
  void load();
}
defineExpose({refresh,openClearProject,selectFiltered,clearSelection,restoreUploadedSelection,setTab,setSampleScope,applyRouteState});
</script>
<template>
<section class="catalog-preview material-library" :class="{'material-library-standalone':standalone,'has-bulk':standalone&&hasSelection}" :style="standalone&&hasSelection?{'--material-bulk-reserve':bulkReserve+'px'}:undefined" :aria-label="standalone?'素材库':'素材库浏览'">
 <slot name="notices"/>
 <header v-if="standalone" class="material-library-heading">
  <div class="material-library-title">
   <h1>素材库</h1>
  </div>
  <div class="material-top-actions"><slot name="actions" :refresh="refresh" :loading="reads.busy.materials"/></div>
 </header>
 <div class="material-tab-row">
  <div class="material-tabs" role="tablist" aria-label="素材状态">
   <button v-for="[key,label] in visibleTabs" :key="key" type="button" role="tab" :aria-selected="standalone&&scopeConflict?false:tab===key" :class="{active:!scopeConflict&&tab===key}" @click="setTab(key as MaterialTab)">{{ label }}</button>
  </div>
  <div v-if="!standalone" class="material-top-actions">
   <slot name="actions" :refresh="refresh" :loading="reads.busy.materials">
    <template v-if="!standalone">
     <el-button type="primary" tag="a" :href="nativeUploadHref">上传素材</el-button>
     <el-dropdown trigger="click" placement="bottom-end">
      <el-button>更多操作<el-icon class="el-icon--right"><ArrowDown/></el-icon></el-button>
      <template #dropdown><el-dropdown-menu>
       <el-dropdown-item><a tabindex="-1" :href="nativeMaterialsHref">打开素材库</a></el-dropdown-item>
       <el-dropdown-item :disabled="reads.busy.materials" @click="refresh">刷新素材</el-dropdown-item>
       <el-dropdown-item v-if="context.openNegativePool" @click="openNegativePool">负样本池</el-dropdown-item>
       <el-dropdown-item><a tabindex="-1" :href="nativePublicNegativeHref">项目公共负样本池</a></el-dropdown-item>
       <el-dropdown-item><a tabindex="-1" :href="nativeLabelsHref">标签管理</a></el-dropdown-item>
       <el-dropdown-item v-if="context.legacyMaterials" divided @click="legacyUpload">兼容旧版上传与治理</el-dropdown-item>
      </el-dropdown-menu></template>
     </el-dropdown>
    </template>
   </slot>
  </div>
 </div>
 <div v-if="standalone" class="material-scope-bar" role="status" aria-live="polite">
  <span>当前范围：<strong>{{scopeLabel}}</strong></span>
  <small v-if="sampleScope==='positive'">仅正式已标注且有目标框的素材</small>
  <small v-else-if="sampleScope==='negative'">仅正式已确认无目标的素材，不等同于项目公共负样本池成员</small>
  <small v-else>未限制样本类型，包含待标注、待审核和未分类素材</small>
  <el-button v-if="sampleScope!=='all'" class="workspace-action-ghost material-scope-all" @click="setSampleScope('all')">查看全部素材</el-button>
 </div>
 <el-alert v-if="scopeConflict" class="material-scope-conflict" type="warning" :closable="false" :title="scopeConflict">
  <div class="material-scope-conflict-actions">
   <el-button size="small" @click="resetScopeStatus">恢复为当前范围全部</el-button>
   <el-button size="small" class="workspace-action-ghost" @click="setSampleScope('all')">查看全部素材</el-button>
  </div>
 </el-alert>
 <div class="material-toolbar">
  <el-input ref="filterSearch" v-model="filters.query" class="material-search" aria-label="素材名称" placeholder="搜索素材名称" :prefix-icon="Search" clearable @keydown.enter.prevent="applyImmediate('query')"/>
  <el-select v-model="filters.storage_source_id" class="material-source" aria-label="全部来源" placeholder="全部来源" clearable :value-on-clear="''">
   <el-option label="全部来源" value=""/><el-option v-for="row in sourceOptions" :key="row.id" :label="row.name" :value="row.id"/>
  </el-select>
  <div class="layout-controls" role="group" aria-label="素材展示方式">
   <el-button :icon="Grid" :aria-pressed="layout==='grid'" @click="layout='grid';remember()">网格</el-button>
   <el-button :icon="List" :aria-pressed="layout==='list'" @click="layout='list';remember()">列表</el-button>
  </div>
  <div v-if="layout==='grid'" class="density-controls" role="group" aria-label="图库显示密度">
   <el-button :aria-pressed="density==='large'" title="大图，每张素材优先看清目标" @click="density='large';remember()">大图</el-button>
   <el-button :aria-pressed="density==='standard'" title="标准图库密度" @click="density='standard';remember()">标准</el-button>
   <el-button :aria-pressed="density==='compact'" title="紧凑浏览更多素材" @click="density='compact';remember()">紧凑</el-button>
  </div>
  <el-checkbox v-model="showBoxes">显示标注框</el-checkbox>
  <el-popover v-model:visible="filterOpen" trigger="click" placement="bottom-end" :width="380">
   <template #reference><el-button ref="filterTrigger" class="filter-trigger" aria-label="筛选" :aria-describedby="filterCount?'material-filter-count':undefined"><el-icon aria-hidden="true"><Filter/></el-icon><span aria-hidden="true">筛选</span><span v-if="filterCount" class="filter-count" aria-hidden="true">{{ filterCount }}</span><span v-if="filterCount" id="material-filter-count" class="workspace-sr-only">已应用 {{ filterCount }} 项筛选条件</span></el-button></template>
   <form class="filter-popover" aria-label="筛选条件" @submit.prevent="search" @keydown.escape.stop.prevent="closeFilters">
    <h3>筛选条件</h3>
    <div class="label-filter-field">
     <span class="filter-field-label">标签</span>
     <el-input v-model="labelSearch" class="label-search-input" size="small" clearable placeholder="搜索标签名称或编码" aria-label="搜索标签"/>
     <p v-if="reads.errors.labels" class="label-load-error" role="alert">标签目录读取失败：{{reads.errors.labels}}。其他筛选仍可使用。<el-button link size="small" @click="reloadLabels">重试读取标签</el-button></p>
     <p v-else-if="!labelOptions.length" class="label-empty-note">暂无标签目录；已选标签仍会保留。</p>
     <p v-else-if="!filteredLabelOptions.length" class="label-empty-note">没有匹配的标签；已选标签仍会保留。</p>
     <div v-if="filteredLabelOptions.length" class="label-chip-list" role="group" aria-label="可选标签">
      <button v-for="row in filteredLabelOptions" :key="row.code" type="button" class="label-filter-chip" :class="{selected:(filters.labels||[]).includes(row.code)}" :aria-pressed="(filters.labels||[]).includes(row.code)" :title="row.label" @click="toggleDraftLabel(row.code)">
       <span>{{ row.label }}</span><small v-if="row.label!==row.code">{{ row.code }}</small>
      </button>
     </div>
     <div v-if="filters.labels?.length" class="selected-labels" role="group" aria-label="已选标签">
      <span v-for="code in filters.labels" :key="code" class="selected-label">
       <span class="selected-label-text" :title="labelName(code)">{{ labelName(code) }}</span>
       <button type="button" class="selected-label-remove" :aria-label="`取消标签 ${labelName(code)}`" @click="removeDraftLabel(code)"><Close aria-hidden="true"/></button>
      </span>
      <el-button type="button" class="workspace-action-ghost label-clear" @click="filters.labels=[]">清空</el-button>
     </div>
    </div>
    <label>导入批次<input v-model="filters.source_batch_id" class="native-input" placeholder="输入 ZIP 或导入批次编号" aria-label="导入批次"/></label>
    <label>质量状态<el-select v-model="filters.quality_status" aria-label="质量状态" placeholder="全部"><el-option label="全部" value=""/><el-option label="未检查" value="pending_decision"/><el-option label="已处理" value="processed"/><el-option label="有问题" value="issue"/></el-select></label>
    <label>数据集<el-select v-model="filters.dataset_id" aria-label="数据集" placeholder="全部数据集" filterable clearable :value-on-clear="''"><el-option label="全部数据集" value=""/><el-option v-for="row in datasets" :key="row.id" :label="row.name||row.id" :value="row.id"/></el-select></label>
    <div class="date-row"><label>起始日期<ElDatePicker v-model="filters.created_from" type="date" value-format="YYYY-MM-DD" placeholder="起始日期" aria-label="起始日期"/></label><label>截止日期<ElDatePicker v-model="filters.created_to" type="date" value-format="YYYY-MM-DD" placeholder="截止日期" aria-label="截止日期"/></label></div>
    <div class="filter-actions"><el-button native-type="button" @click="resetFilters">重置</el-button><el-button native-type="button" @click="cancelFilters">取消</el-button><el-button type="primary" native-type="submit">应用筛选</el-button></div>
   </form>
  </el-popover>
 </div>
 <div v-if="appliedBadges.length" class="applied-filters" role="group" aria-label="已应用筛选">
  <span>已应用筛选</span>
  <el-button v-for="{key,name,label,value} in appliedBadges" :key="key+':'+(value||label)" class="workspace-action-ghost filter-chip" size="small"
   :aria-label="'移除筛选 '+name+'：'+label" :title="name+'：'+label" @click="removeFilter(key,value)">
   <span class="filter-chip-label">{{name}}：{{label}}</span><el-icon aria-hidden="true"><Close/></el-icon>
  </el-button>
 </div>
 <el-alert v-if="deletePending" type="warning" :closable="false" title="存在未完成的素材删除任务；请先核验原任务，不能新建删除计划。"><el-button size="small" @click="deletion.openTask()">查看删除任务</el-button></el-alert>
 <el-alert v-if="reads.errors.materials" :title="reads.errors.materials" type="error" :closable="false"/>
 <p v-if="reads.errors.materials&&page" role="status">当前显示上次读取结果，请重试刷新。</p>
 <p v-else-if="reads.busy.materials&&page" role="status">正在更新素材 · 显示上次读取结果</p>
 <el-alert v-if="reads.errors.selection" :title="reads.errors.selection" type="error" :closable="false"/>
 <el-alert v-if="!deletion.state.dialog&&deletion.state.error" :title="deletion.state.error" type="error" :closable="false" class="material-delete-error"/>
 <p v-if="selectionNote" class="selection-feedback" role="status">{{selectionNote}}</p>
 <div class="result-tools">
  <div class="result-summary"><strong>素材浏览</strong><span v-if="page">共 {{ page.total }} 张素材</span><span v-else-if="reads.busy.materials">正在读取素材</span><span v-else>素材列表未加载</span>
   <el-popover trigger="click" placement="bottom-start" :width="340">
    <template #reference><el-button class="workspace-action-ghost range-counts-trigger" :loading="reads.busy.annotationCounts">标注统计</el-button></template>
    <div v-if="reads.busy.annotationCounts" class="range-counts" role="status">正在读取标注状态统计</div>
    <div v-else-if="reads.errors.annotationCounts" class="range-counts error" role="alert">标注状态统计读取失败 · {{reads.errors.annotationCounts}}；当前不显示为 0。</div>
    <div v-else-if="annotationCounts" class="range-counts" role="status">当前范围 共 {{annotationCounts.total}} 张 · 已标注 {{annotationCounts.annotated}} · 未标注 {{annotationCounts.unannotated}} · 已确认无目标 {{annotationCounts.confirmed_empty}} · 未知 {{annotationCounts.unknown}}</div>
    <div v-else class="range-counts">尚未读取当前范围的标注统计。</div>
   </el-popover>
  </div>
  <div v-if="standalone" class="selection-tools" role="group" aria-label="选择工具">
   <el-button class="workspace-action-secondary" :disabled="provisionalEcho" :aria-pressed="selectMode" @click="selectMode=!selectMode">{{selectMode?'退出多选':'多选'}}</el-button>
   <el-button class="workspace-action-soft" :disabled="provisionalEcho||!page?.items.length||reads.busy.materials" @click="choosePage">选择本页</el-button>
   <el-button class="workspace-action-tertiary" :disabled="provisionalEcho||!page?.items.length||reads.busy.materials" @click="invertPage">反选本页</el-button>
   <el-dropdown trigger="click" placement="bottom-end">
    <el-button class="workspace-action-ghost" :disabled="provisionalEcho">更多选择<el-icon class="el-icon--right"><ArrowDown/></el-icon></el-button>
    <template #dropdown><el-dropdown-menu>
     <el-dropdown-item :disabled="provisionalEcho||reads.busy.materials||!page?.total" @click="selectFiltered">全选筛选结果</el-dropdown-item>
     <el-dropdown-item :disabled="provisionalEcho||!hasSelection" @click="excludePageSelected">排除当前页已选</el-dropdown-item>
     <el-dropdown-item :disabled="!hasSelection" @click="selectionOpen=true">查看已选摘要</el-dropdown-item>
    </el-dropdown-menu></template>
   </el-dropdown>
  </div>
 </div>
 <el-skeleton v-if="!page&&reads.busy.materials" :rows="8" animated/>
 <el-empty v-else-if="page&&!page.items.length" description="当前条件下没有素材"/>
 <div v-if="page" class="material-results" :class="[layout,'density-'+density,{'selection-mode':selectMode}]" :aria-busy="reads.busy.materials">
  <template v-if="layout==='grid'">
   <article v-for="row in page.items" :key="row.id" class="material-card" :class="{'is-selected':selectedSet.has(row.id)}">
    <div class="material-image-wrap">
     <MaterialPreview framed :openable="true" :image="row" :project-id="context.projectId" :boxes="row.annotation_preview" :show-boxes="showBoxes" @open="open(row.id)"/>
     <el-checkbox class="material-card-check" :model-value="selectedSet.has(row.id)" :disabled="provisionalEcho" :aria-label="`选择 ${row.filename}`" :title="row.filename" @click.stop @change="(value:unknown)=>choose(row.id,!!value)"/>
    </div>
    <div class="material-card-copy">
     <div class="material-card-head">
      <div class="material-card-name" :title="row.filename">{{ row.filename }}</div>
      <div v-if="standalone" class="material-card-actions">
       <el-button class="workspace-action-soft" :disabled="provisionalEcho" :icon="row.annotation_state==='needs_review'?undefined:Edit" @click="cardAction(primaryAction(row).action,row)">{{ primaryAction(row).label }}</el-button>
       <OverflowActionMenu :label="`更多操作 ${row.filename}`">
        <el-dropdown-item @click="cardAction('view',row)">查看图片</el-dropdown-item>
        <el-dropdown-item :disabled="provisionalEcho" @click="cardAction('ai',row)">AI 预标注</el-dropdown-item>
        <el-dropdown-item :disabled="provisionalEcho" @click="cardAction('quality',row)">质量检查</el-dropdown-item>
        <el-dropdown-item :disabled="provisionalEcho" @click="cardAction('negative',row)">加入负样本池</el-dropdown-item>
        <el-dropdown-item v-if="context.renameMaterial" :disabled="provisionalEcho" divided @click="cardAction('rename',row)">改名</el-dropdown-item>
        <el-dropdown-item v-if="deleteEnabled" :disabled="provisionalEcho||deletion.state.busy" divided @click="cardAction('delete',row)">删除</el-dropdown-item>
       </OverflowActionMenu>
      </div>
     </div>
     <div class="material-card-meta">
      <div class="material-card-status"><WorkspaceStatus :tone="annotationTones[row.annotation_state||'']||'unknown'" :label="stateLabel(row)" :title="stateLabel(row)"/><span :title="boxText(row)">{{ boxText(row) }}</span></div>
     </div>
    </div>
   </article>
  </template>
  <template v-else>
   <div class="material-list-head" aria-hidden="true"><span></span><span>素材</span><span>标注状态</span><span>标签 / 框数</span><span>来源</span><span>创建时间</span><span>操作</span></div>
   <article v-for="row in page.items" :key="row.id" class="material-list-row" :class="{'is-selected':selectedSet.has(row.id)}">
    <el-checkbox class="material-list-check" :model-value="selectedSet.has(row.id)" :disabled="provisionalEcho" :aria-label="`选择 ${row.filename}`" :title="row.filename" @change="(value:unknown)=>choose(row.id,!!value)"/>
    <div class="list-file"><div class="list-thumb"><MaterialPreview framed :openable="true" :image="row" :project-id="context.projectId" :boxes="row.annotation_preview" :show-boxes="showBoxes" @open="open(row.id)"/></div><span class="material-list-name" :title="row.filename">{{ row.filename }}</span></div>
    <WorkspaceStatus :tone="annotationTones[row.annotation_state||'']||'unknown'" :label="stateLabel(row)"/>
    <span class="material-list-meta" :title="[row.labels?.length?row.labels.join('、'):'无标签',boxText(row)].join(' · ')">{{ row.labels?.length?row.labels.join('、'):'无标签' }} · {{ boxText(row) }}</span>
    <span class="material-list-meta" :title="row.storage_source_id">{{ sourceName(row.storage_source_id) }}</span>
    <span class="material-list-meta" :title="row.created_at">{{ dateText(row.created_at) }}</span>
    <div v-if="standalone" class="list-actions"><el-button class="workspace-action-soft" :disabled="provisionalEcho" :icon="row.annotation_state==='needs_review'?undefined:Edit" @click="cardAction(primaryAction(row).action,row)">{{ primaryAction(row).label }}</el-button><OverflowActionMenu :label="`更多操作 ${row.filename}`"><el-dropdown-item @click="cardAction('view',row)">查看图片</el-dropdown-item><el-dropdown-item :disabled="provisionalEcho" @click="cardAction('ai',row)">AI 预标注</el-dropdown-item><el-dropdown-item :disabled="provisionalEcho" @click="cardAction('quality',row)">质量检查</el-dropdown-item><el-dropdown-item :disabled="provisionalEcho" @click="cardAction('negative',row)">加入负样本池</el-dropdown-item><el-dropdown-item v-if="context.renameMaterial" :disabled="provisionalEcho" divided @click="cardAction('rename',row)">改名</el-dropdown-item><el-dropdown-item v-if="deleteEnabled" :disabled="provisionalEcho||deletion.state.busy" divided @click="cardAction('delete',row)">删除</el-dropdown-item></OverflowActionMenu></div>
    <span v-else class="list-actions"><el-button link type="primary" @click="open(row.id)">查看图片</el-button></span>
   </article>
  </template>
 </div>
 <div ref="bottomDock" class="material-bottom-dock" :class="{docked:standalone&&hasSelection}">
  <footer v-if="page" class="preview-pagination">
  <span>第 {{ page.page }} / {{ page.total_pages }} 页 · 每页 {{ page.page_size }} 张</span>
  <nav class="page-navigation" aria-label="素材分页">
   <el-button :disabled="provisionalEcho||number<=1||reads.busy.materials" @click="turn(-1)">上一页</el-button>
   <template v-for="(item,index) in pageButtons" :key="index">
    <span v-if="item===null" class="page-gap" aria-hidden="true">…</span>
    <el-button v-else class="page-number" :class="{current:item===page.page}" :aria-current="item===page.page?'page':undefined" :aria-label="`第 ${item} 页`" :disabled="provisionalEcho||reads.busy.materials" @click="goToPage(item)">{{ item }}</el-button>
   </template>
   <el-button :disabled="provisionalEcho||!page.has_next||reads.busy.materials" @click="turn(1)">下一页</el-button>
   <el-button :disabled="provisionalEcho||number>=page.total_pages||reads.busy.materials" @click="goToPage(page.total_pages)">末页</el-button>
  </nav>
  <form class="page-jump" @submit.prevent="skipJump">
   <label for="material-jump-1">跳至</label>
   <input id="material-jump-1" v-model="jumpPage" class="native-input" type="number" min="1" :max="page.total_pages" inputmode="numeric" aria-label="跳转页码" :aria-invalid="!!jumpError" :title="jumpError||'输入页码后按 Enter'" :disabled="provisionalEcho"/>
   <span>页</span>
   <el-button native-type="submit" :disabled="provisionalEcho||reads.busy.materials">跳页</el-button>
  </form>
  </footer>
 <div v-if="standalone&&hasSelection" ref="bulkBar" class="material-bulk-bar" role="region" aria-label="已选素材操作">
  <div class="bulk-summary"><button type="button" class="bulk-count selection-count" @click="selectionOpen=true">已选 {{ selectedCount }} 张<template v-if="filteredAll&&excluded.length"> · 已排除 {{ excluded.length }} 张</template></button><span>{{ filteredAll?'筛选全选':'跨页选择' }}</span><el-button link @click="clearSelection">清除选择</el-button></div>
  <div class="bulk-actions" role="group" aria-label="批量操作">
   <el-button type="primary" :icon="Edit" :disabled="provisionalEcho||filteredAll||!selected.length" :title="filteredAll?'筛选全选不能直接逐张标注，请保留筛选并明确勾选素材':''" @click="emitBulkAction('annotate')">批量标注</el-button>
   <el-button class="workspace-action-secondary" :disabled="provisionalEcho||selectedCount<=0" :title="selectedCount<=0?'当前已选 0 张，请取消排除或重新选择素材':''" @click="emitBulkAction('ai')">AI 预标注</el-button>
   <el-button class="workspace-action-secondary" :disabled="provisionalEcho||selectedCount<=0" :title="selectedCount<=0?'当前已选 0 张，请取消排除或重新选择素材':''" @click="emitBulkAction('quality')">质量检查</el-button>
   <el-dropdown trigger="click" placement="top-end" :disabled="provisionalEcho||selectedCount<=0">
    <el-button class="workspace-action-tertiary" :disabled="provisionalEcho||selectedCount<=0" :title="selectedCount<=0?'当前已选 0 张，请取消排除或重新选择素材':''">更多操作<el-icon class="el-icon--right"><ArrowDown/></el-icon></el-button>
    <template #dropdown><el-dropdown-menu>
     <el-dropdown-item :disabled="provisionalEcho||!negativeAvailable" @click="bulkMore('negative')">加入负样本池</el-dropdown-item>
     <el-dropdown-item :disabled="provisionalEcho" @click="bulkMore('export')">导出选择清单</el-dropdown-item>
     <el-dropdown-item :disabled="provisionalEcho" divided @click="bulkMore('governance')">批量治理</el-dropdown-item>
     <el-dropdown-item :disabled="provisionalEcho" @click="bulkMore('classify')">用途分类</el-dropdown-item>
     <el-dropdown-item :disabled="provisionalEcho" @click="bulkMore('ready')">确认无需清洗</el-dropdown-item>
    </el-dropdown-menu></template>
   </el-dropdown>
   <el-button type="danger" plain :disabled="provisionalEcho||deletion.state.busy||selectedCount<=0" :title="selectedCount<=0?'当前已选 0 张，请取消排除或重新选择素材':''" :aria-label="`删除所选 ${selectedCount} 张`" @click="startDelete">删除</el-button>
  </div>
  <p v-if="selectedCount<=0" class="bulk-hint" role="status">当前已选 0 张，请取消排除或重新选择素材后再执行批量操作。</p>
  <p v-else-if="filteredAll" class="bulk-hint">筛选全选可执行批量任务；逐张人工标注请在保留筛选的情况下明确勾选素材。</p>
  </div>
 </div>
 <MaterialRename v-if="renameTarget&&context.renameMaterial" :image="renameTarget" :context="context" @saved="renamed" @close="renameTarget=null"/>
 <el-dialog :model-value="drawer" :title="detail?.image.filename||'素材详情'" width="min(1240px,calc(100vw - 48px))" align-center append-to-body
  class="material-detail-dialog" :close-on-click-modal="false" @close="close">
  <template #header="{titleId,titleClass}">
   <div class="detail-dialog-title">
    <h2 :id="titleId" :class="titleClass" :title="detail?.image.filename||'素材详情'">{{ detail?.image.filename||'素材详情' }}</h2>
    <p v-if="detail">{{detail.image.width||'未知'}} × {{detail.image.height||'未知'}} · {{status[detail.annotation.annotation_state]||detail.annotation.annotation_state||'状态待核对'}} · {{typeof detail.boxes_total==='number'?`${detail.boxes_total} 框`:'框数未知'}}</p>
   </div>
  </template>
  <el-skeleton v-if="reads.busy.detail" :rows="8" animated/><el-alert v-else-if="reads.errors.detail" :title="reads.errors.detail" type="error" :closable="false"/>
  <div v-else-if="detail" class="detail-overview">
   <div class="detail-canvas">
    <MaterialPreview class="detail-media" :image="detail.image" :project-id="context.projectId" :boxes="detail.annotation.boxes" full workbench :native-size="standalone"/>
    <el-alert v-if="detail.boxes_truncated" :title="`共 ${detail.boxes_total} 框，当前仅展示 ${detail.annotation.boxes.length} 框`" type="warning" :closable="false"/>
   </div>
   <aside class="detail-sidebar">
    <nav class="detail-info-tabs" role="tablist" aria-label="素材详情信息">
     <button type="button" role="tab" :aria-selected="detailTab==='annotation'" :class="{active:detailTab==='annotation'}" @click="detailTab='annotation'">标注信息</button>
     <button type="button" role="tab" :aria-selected="detailTab==='material'" :class="{active:detailTab==='material'}" @click="detailTab='material'">素材信息</button>
     <button type="button" role="tab" :aria-selected="detailTab==='history'" :class="{active:detailTab==='history'}" @click="detailTab='history'">使用记录</button>
    </nav>
    <section v-if="detailTab==='annotation'" class="detail-tab-panel" role="tabpanel" aria-label="标注信息">
     <ReadOnlyFacts :fields="detailAnnotationFacts"/>
     <div class="detail-objects-head"><h4>标注对象</h4><small>{{ detail.annotation.boxes.length?`已加载 ${detail.annotation.boxes.length} 个`:'未提供' }}</small></div>
     <ul v-if="detailBoxes.length" class="detail-objects">
      <li v-for="box in detailBoxes" :key="box.index">
       <span class="object-index">{{ box.index }}</span><strong>{{ box.label||'未提供标签' }}</strong>
       <small v-if="typeof box.confidence==='number'">置信度 {{ box.confidence.toFixed(2) }}</small>
      </li>
     </ul>
     <p v-else class="detail-empty-note">{{ detail.boxes_total>0?'当前详情未携带可展示的对象框。':'未记录标注对象。' }}</p>
    </section>
    <section v-else-if="detailTab==='material'" class="detail-tab-panel" role="tabpanel" aria-label="素材信息">
     <ReadOnlyFacts :truncate="['存储来源','数据集']" :fields="detailMaterialFacts"/>
     <details class="detail-technical"><summary>技术详情</summary>
      <ReadOnlyFacts :truncate="['技术ID','SHA256','标注源内容 SHA256','数据集 ID','素材来源类型','导入批次']" :fields="detailTechnicalFacts"/>
      <details class="detail-technical detail-raw-wrap"><summary>原始技术数据（含未知字段）</summary><pre class="detail-raw">{{detailRaw}}</pre></details>
     </details>
    </section>
    <section v-else class="detail-tab-panel detail-history" role="tabpanel" aria-label="使用记录">
     <template v-if="context.history">
      <div class="detail-history-actions"><el-button :loading="reads.busy.history" @click="readHistory()">读取历史使用记录</el-button></div>
      <el-alert v-if="reads.errors.history" :title="reads.errors.history" type="error" :closable="false"/>
      <div v-if="history||historyAlgorithms.length" class="history-filter"><label>算法范围<el-select v-model="historyAlgorithm" aria-label="历史算法范围" @change="chooseHistoryAlgorithm"><el-option label="项目内全部算法" value=""/><el-option v-for="row in historyAlgorithms" :key="row.id" :value="row.id" :label="row.name"/></el-select></label></div>
      <div v-if="history"><p v-if="historyAlgorithm">当前算法：{{historyState[history.state||'']||'历史待核验'}} · 其他算法：{{history.other_algorithm_trained===true?'有训练暴露证据':history.coverage==='complete'&&history.other_algorithm_trained===false?'索引内未检出':'待核验'}}</p><p>已有训练证据 {{history.summary?.training_task_count??'未提供'}} 项 · 可能参与训练 {{history.summary?.possible_training_task_count??'未提供'}} 项 · 共 {{history.total}} 条</p><p>历史覆盖{{history.coverage==='complete'?'完整':'待核验'}}。训练和评测资格以服务端准入为准。</p><el-table :data="history.items" empty-text="未查询到使用记录；历史覆盖范围需以原记录为准"><el-table-column prop="task_id" label="训练任务" min-width="140"/><el-table-column prop="algorithm_name" label="算法" min-width="100"/><el-table-column label="样本角色" width="84"><template #default="{row}">{{historyRole[row.role]||row.role||'未提供'}}</template></el-table-column><el-table-column label="使用证据" min-width="90"><template #default="{row}">{{['证据未提供','仅入选','可能发生','已发生'][Math.min(3,Math.max(0,row.evidence??0))]}}</template></el-table-column></el-table><div class="preview-actions"><el-button :disabled="history.page<=1||reads.busy.history" @click="readHistory(history.page-1)">上一页历史</el-button><span>第 {{ history.page }} 页</span><el-button :disabled="history.page*history.page_size>=history.total||reads.busy.history" @click="readHistory(history.page+1)">下一页历史</el-button></div></div>
      <p v-else>点击后读取原历史记录。</p>
     </template>
     <p v-else class="detail-empty-note">当前入口未提供使用记录读取。</p>
    </section>
   </aside>
  </div>
  <template #footer>
   <div class="detail-dialog-footer">
    <nav v-if="detailPosition>=0&&page" class="detail-navigation" aria-label="浏览素材">
     <el-button :disabled="detailPosition===0&&page.page<=1" @click="browseDetail(-1)">上一张</el-button>
     <span aria-live="polite" :title="`本页 ${detailPosition+1} / ${page.items.length} 张`">第 {{ detailGlobalPosition }} / {{ page.total }} 张</span>
     <el-button :disabled="detailPosition>=page.items.length-1&&!page.has_next" @click="browseDetail(1)">下一张</el-button>
    </nav>
    <div class="detail-footer-actions">
     <el-button v-if="detail&&standalone&&deleteEnabled" type="danger" plain :disabled="provisionalEcho||deletion.state.busy" @click="deleteDetailMaterial">删除该素材</el-button>
     <el-button v-if="detail&&!standalone" tag="a" :href="nativeMaterialsHref">在素材库打开</el-button>
     <el-button @click="close">关闭</el-button>
     <el-button v-if="detail&&standalone" class="workspace-action-soft" :disabled="provisionalEcho" :icon="detail.annotation.annotation_state==='needs_review'?undefined:Edit" @click="cardAction(detail.annotation.annotation_state==='needs_review'?'review':'annotate',detail.image)">{{ detail.annotation.annotation_state==='needs_review'?'审核':'标注' }}</el-button>
    </div>
   </div>
  </template>
 </el-dialog>
 <el-dialog align-center v-if="standalone" :model-value="selectionOpen" title="已选素材摘要" width="min(720px,94vw)" :close-on-click-modal="true" @close="selectionOpen=false">
  <p v-if="filteredAll">已选择全部筛选结果，跨页保留；当前已排除 {{ excluded.length }} 张，预计选择 {{ selectedCount }} 张。选择以服务端筛选范围为准。</p>
    <template v-else><p>已选 {{ selected.length }} 张，跨页保留。</p><ul class="selection-list"><li v-for="id in visibleSelection" :key="id"><span>{{ page?.items.find(row=>row.id===id)?.filename||id }}</span><span class="selection-row-actions"><el-button link @click="viewSelected(id)">查看素材</el-button><el-button link @click="choose(id,false)">移除</el-button></span></li></ul><el-empty v-if="!selected.length" description="当前没有明确选择的素材"/><div v-if="selected.length>50" class="preview-actions"><el-button :disabled="selectionPage===1" @click="selectionPage--">上一页已选</el-button><el-button :disabled="selectionPage*50>=selected.length" @click="selectionPage++">下一页已选</el-button></div></template>
  <template #footer><el-button @click="selectionOpen=false">关闭</el-button><el-button :disabled="!hasSelection" @click="clearSelection">清除选择</el-button></template>
 </el-dialog>
 <MaterialDeleteDialog :deletion="deletion"/>
 <el-dialog align-center v-if="standalone" v-model="clearProjectOpen" title="清空项目素材库" width="min(520px,94vw)" :close-on-click-modal="false">
  <p>此操作会删除当前项目全部素材索引及对应正式 GT，并保留原图字节。将按原服务端授权生成冻结删除计划，提交后以真实任务回执为准。</p>
  <p>请输入当前项目名称 <strong>{{ context.projectName }}</strong> 以确认：</p>
  <input v-model="clearProjectInput" class="native-input" aria-label="项目名称确认" :placeholder="context.projectName"/>
  <p v-if="clearProjectError" role="alert">{{clearProjectError}}</p>
  <template #footer><el-button @click="clearProjectOpen=false">取消</el-button><el-button type="danger" :disabled="clearProjectInput!==context.projectName" @click="confirmClearProject">生成清空预检</el-button></template>
 </el-dialog>
</section>
</template>
<style scoped>
.material-library{padding-bottom:24px;min-width:0}
.material-tab-row{display:flex;align-items:flex-end;justify-content:space-between;gap:10px;flex-wrap:wrap;margin:14px 0 10px;padding-bottom:6px;border-bottom:1px solid var(--ui-border-soft)}
.material-library-heading + .material-tab-row{margin-block-start:0}
.material-library-heading{display:flex;align-items:center;justify-content:space-between;gap:var(--ui-space-4);margin-block-end:var(--ui-space-2);flex-wrap:wrap}
.material-library-title{min-width:0}
.material-library-title h1{margin:0;font-size:var(--ui-font-heading);line-height:1.3;font-weight:var(--ui-weight-heading)}
.material-top-actions{display:flex;align-items:center;gap:8px;margin-inline-start:auto;flex-wrap:wrap;flex:0 0 auto}
.material-top-actions :deep(.el-button){margin:0}
.material-tabs{display:flex;gap:6px;flex-wrap:wrap;flex:1 1 auto;min-width:0}
.material-tabs button{min-height:34px;padding:0 13px;border:1px solid transparent;border-radius:var(--ui-radius-control);background:transparent;color:var(--workspace-muted);font:inherit;font-size:13px;cursor:pointer}
.material-tabs button:hover{background:var(--ui-surface-muted);color:var(--ui-text)}
.material-tabs button.active{border-color:var(--ui-shell-selected-border);background:var(--ui-shell-selected);color:var(--ui-primary-strong);font-weight:650}
.material-tabs button:focus-visible{outline:2px solid var(--ui-focus);outline-offset:2px}
.material-toolbar{display:flex;flex-wrap:wrap;align-items:center;gap:8px 10px;margin:10px 0;padding:10px 12px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-panel);background:var(--workspace-surface)}
.material-search{flex:1 1 210px;min-width:180px;max-width:360px}
.material-source{width:min(210px,24%);min-width:140px}
.layout-controls,.density-controls{display:inline-flex;align-items:center;gap:2px;padding:2px;border:1px solid var(--ui-field-border);border-radius:var(--ui-radius-control);background:var(--ui-action-secondary)}
.layout-controls :deep(.el-button),.density-controls :deep(.el-button){margin:0;border-color:transparent;background:transparent;color:var(--ui-text-secondary);min-block-size:30px;padding-inline:10px}
.layout-controls :deep(.el-button:not(.is-disabled):hover),.density-controls :deep(.el-button:not(.is-disabled):hover){background:var(--ui-shell-hover);color:var(--ui-text)}
.layout-controls :deep(.el-button[aria-pressed="true"]),.density-controls :deep(.el-button[aria-pressed="true"]){background:var(--ui-surface);color:var(--ui-primary-strong);border-color:var(--ui-shell-selected-border);box-shadow:0 1px 2px rgb(24 34 48 / 10%);font-weight:600}
.density-controls{margin-inline-start:0}
.filter-trigger{display:inline-flex;align-items:center;gap:5px}
.filter-count{display:inline-grid;place-items:center;min-width:18px;height:18px;padding:0 5px;border-radius:999px;background:var(--ui-primary-soft);color:var(--ui-primary-strong);font-size:11px;font-weight:700}
.applied-filters{display:flex;align-items:center;flex-wrap:wrap;gap:var(--ui-space-2);margin-block:6px 10px;color:var(--ui-text-secondary);font-size:var(--ui-font-small)}
.applied-filters .filter-chip{margin:0;max-inline-size:100%}
.filter-chip-label{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.filter-chip :deep(> span){display:flex;align-items:center;gap:var(--ui-space-1);min-inline-size:0}
.filter-chip :deep(.el-icon){flex:none}
.selection-feedback{margin:8px 0;color:var(--ui-primary-strong);font-size:13px}
.result-tools{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px;margin:12px 0;padding:10px 12px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-panel);background:var(--workspace-surface)}
.result-summary{display:flex;align-items:baseline;flex-wrap:wrap;gap:8px;color:var(--workspace-muted);font-size:13px;font-variant-numeric:tabular-nums}
.result-summary strong{color:var(--ui-text);font-size:14px}
.range-counts-trigger{--workspace-action-height:28px;margin:0;font-size:12px;}
.range-counts{color:var(--ui-text-secondary);font-size:13px;line-height:1.6;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
.range-counts.error{color:var(--ui-danger)}
.selection-tools{display:flex;align-items:center;flex-wrap:wrap;gap:6px}
.selection-tools :deep(.el-button){margin:0}
.selection-tools [aria-pressed="true"]{--action-bg:var(--ui-primary-soft);--action-ink:var(--ui-primary-strong);--action-border:var(--ui-shell-selected-border)}
.material-results.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,var(--material-card-min,200px)),1fr));gap:var(--material-grid-gap,12px);align-items:stretch}
.material-results.grid.density-large{--material-card-min:260px;--material-grid-gap:16px}
.material-results.grid.density-standard{--material-card-min:200px;--material-grid-gap:12px}
.material-results.grid.density-compact{--material-card-min:150px;--material-grid-gap:8px}
.material-card{display:flex;flex-direction:column;min-width:0;height:100%;container:material-card / inline-size;overflow:hidden;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-panel);background:var(--workspace-surface);box-shadow:var(--ui-shadow-panel);transition:border-color var(--ui-motion-fast) var(--ui-ease),box-shadow var(--ui-motion-fast) var(--ui-ease)}
.material-card.is-selected,.material-list-row.is-selected{border-color:var(--ui-primary);box-shadow:0 0 0 1px var(--ui-primary)}
.material-image-wrap{position:relative;min-width:0;background:var(--ui-field-bg)}
.material-image-wrap :deep(.material-media){--media-frame:4 / 3;border-radius:0}
.material-card-check{position:absolute;inset-block-start:7px;inset-inline-start:7px;z-index:2;display:inline-flex;align-items:center;justify-content:center;min-width:26px;min-height:26px;padding:0;border:1px solid rgb(255 255 255 / 80%);border-radius:7px;background:rgb(255 255 255 / 92%);box-shadow:var(--ui-shadow-panel);opacity:0;pointer-events:none;transition:opacity var(--ui-motion-fast) var(--ui-ease)}
.material-card:hover .material-card-check,.material-card:focus-within .material-card-check,.material-card.is-selected .material-card-check,.material-results.selection-mode .material-card-check{opacity:1;pointer-events:auto}
.material-list-check{opacity:0;pointer-events:none;transition:opacity var(--ui-motion-fast) var(--ui-ease)}
.material-list-row:hover .material-list-check,.material-list-row:focus-within .material-list-check,.material-list-row.is-selected .material-list-check,.material-results.selection-mode .material-list-check{opacity:1;pointer-events:auto}
.material-card-check:focus-within,.material-list-check:focus-within{opacity:1;pointer-events:auto}
.material-card-check :deep(.el-checkbox__label){display:none}
.material-card-check :deep(.el-checkbox__inner){background:transparent}
.material-card-check:has(.is-checked) :deep(.el-checkbox__inner){background:var(--ui-primary);border-color:var(--ui-primary)}
.material-card-copy{display:flex;flex:1;flex-direction:column;gap:2px;min-width:0;padding:6px 8px 7px}
.material-card-head{position:relative;display:flex;align-items:center;gap:6px;min-width:0;min-height:32px}
.material-card-name{flex:1 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--ui-text);font-size:12.5px;font-weight:650;line-height:1.4}
.material-card-meta{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:start;gap:4px 6px;min-width:0}
.material-card-status{display:flex;align-items:center;flex-wrap:wrap;gap:3px 5px;min-height:20px;min-width:0;max-inline-size:100%;white-space:normal;overflow-wrap:anywhere;color:var(--workspace-muted);font-size:11.5px;line-height:1.45}
.material-card-status :deep(.workspace-status){flex:0 0 auto;max-inline-size:100%;white-space:nowrap}
.material-card-status :deep(.workspace-status>span:last-child){min-inline-size:auto;overflow:visible;text-overflow:clip;white-space:nowrap}
.material-card-status>span:not(.workspace-status){flex:0 0 auto;min-inline-size:auto;overflow:visible;text-overflow:clip;white-space:nowrap}
.material-card-actions{--workspace-action-height:32px;display:flex;align-items:center;justify-content:flex-end;flex-wrap:nowrap;gap:4px;margin:0 0 0 auto;padding:0;flex:0 0 auto;max-inline-size:100%;transition:opacity var(--ui-motion-fast) var(--ui-ease)}
.material-card:hover .material-card-actions,.material-card:focus-within .material-card-actions,.material-card.is-selected .material-card-actions{opacity:1;pointer-events:auto}
@media (hover:hover){
 .material-card-actions{position:absolute;inset-block-start:50%;inset-inline-end:0;z-index:2;margin:0;padding:0 0 0 6px;transform:translateY(-50%);border-radius:var(--ui-radius-control);background:var(--workspace-surface);opacity:0;pointer-events:none}
  .material-card:hover .material-card-actions,.material-card:focus-within .material-card-actions,.material-card.is-selected .material-card-actions{opacity:1;pointer-events:auto}
  .material-card:hover .material-card-name,.material-card:focus-within .material-card-name,.material-card.is-selected .material-card-name{padding-inline-end:104px}
}
.material-card-actions :deep(.el-button){margin:0;min-height:24px;height:24px;padding:0 7px;font-size:11.5px}
.material-card-actions :deep(.workspace-action-icon){min-width:24px;min-height:24px;padding:0}
@media (prefers-reduced-motion: reduce){.material-card-actions,.material-card-check,.material-list-check{transition:none}}
/* Same-width cards share one arrangement chosen from card width, never status length. */
@container material-card (max-width:220px){.material-card-status{align-items:flex-start;flex-direction:column}}
.material-list-head,.material-list-row{display:grid;grid-template-columns:28px minmax(190px,1.5fr) 112px minmax(90px,1fr) minmax(90px,.8fr) 116px 142px;align-items:center;gap:10px;padding:6px 10px}
.material-list-head{color:var(--workspace-muted);font-size:11.5px;border-bottom:1px solid var(--ui-border-soft)}
.material-list-row{min-height:58px;border-bottom:1px solid var(--ui-border-soft);background:var(--workspace-surface);font-size:12.5px}
.material-list-row.is-selected{border-color:var(--ui-primary)}
.has-bulk .material-list-row:last-child{margin-bottom:0}
.list-file{display:flex;align-items:center;gap:9px;min-width:0}
.list-thumb{flex:0 0 64px;width:64px;height:48px;min-width:0}
.list-thumb :deep(.material-media){--media-frame:4 / 3;height:48px}
.material-list-name{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0;color:var(--ui-text);font-weight:600}
.material-list-meta{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0;color:var(--workspace-muted)}
.list-actions{display:flex;align-items:center;justify-content:flex-end;gap:6px}
.list-actions :deep(.el-button){margin:0}
.preview-pagination,.preview-actions{display:flex;align-items:center;flex-wrap:wrap;gap:8px}
.preview-pagination{justify-content:space-between;margin-top:14px;color:var(--workspace-muted);font-size:12px}
.preview-pagination :deep(.el-button){margin:0}
.page-navigation,.page-jump{display:flex;align-items:center;flex-wrap:wrap;gap:6px}
.page-number{min-inline-size:34px;padding-inline:6px!important;font-variant-numeric:tabular-nums}
.page-number.current{--el-button-bg-color:var(--ui-primary-soft);--el-button-border-color:var(--ui-shell-selected-border);--el-button-text-color:var(--ui-primary-strong);font-weight:650}
.page-gap{display:inline-grid;place-items:center;min-inline-size:20px;color:var(--ui-text-secondary)}
.page-jump{padding-inline-start:8px;border-inline-start:1px solid var(--ui-border-soft);color:var(--ui-text-secondary)}
.page-jump .native-input{width:62px;min-height:30px;padding:3px 6px;text-align:center;font-variant-numeric:tabular-nums}
.material-bottom-dock{display:grid;gap:8px;min-width:0}
.material-bottom-dock.docked{position:sticky;bottom:12px;z-index:11;padding:10px 12px;border:1px solid var(--ui-shell-selected-border);border-radius:var(--ui-radius-panel);background:var(--ui-frost);box-shadow:var(--ui-shadow-float);backdrop-filter:blur(var(--ui-blur))}
.material-bottom-dock.docked .preview-pagination{margin-top:0;padding-bottom:7px;border-bottom:1px solid var(--ui-border-soft)}
.material-bulk-bar{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px 14px;padding:10px 14px;border:1px solid var(--ui-shell-selected-border);border-radius:var(--ui-radius-panel);background:var(--ui-frost)}
.material-bottom-dock.docked .material-bulk-bar{position:static;padding:0;border:0;background:transparent;box-shadow:none;backdrop-filter:none}
.material-library-standalone.has-bulk{padding-bottom:calc(var(--material-bulk-reserve,0px) + 28px)}
.bulk-summary{display:flex;align-items:center;flex-wrap:wrap;gap:8px;color:var(--workspace-muted);font-size:12.5px}
.bulk-count{border:0;background:transparent;padding:0;color:var(--ui-primary-strong);font:inherit;font-weight:700;cursor:pointer}
.bulk-count:focus-visible{outline:2px solid var(--ui-focus);outline-offset:2px;border-radius:3px}
.bulk-actions{display:flex;align-items:center;flex-wrap:wrap;gap:6px}
.bulk-actions :deep(.el-button){margin:0}
.bulk-hint{flex-basis:100%;margin:0;color:var(--workspace-muted);font-size:11.5px}
.filter-popover{display:grid;gap:10px;min-width:0}
.filter-popover h3{margin:0;font-size:14px}
.filter-popover label{display:grid;gap:5px;color:var(--workspace-muted);font-size:12px}
.filter-popover :deep(.el-select){width:100%}
.native-input{width:100%;min-height:32px;padding:5px 9px;border:1px solid var(--ui-border);border-radius:var(--ui-radius-control);background:var(--workspace-surface);color:var(--ui-text);font:inherit;font-size:13px}
.date-row{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.date-row :deep(.el-date-editor){inline-size:100%;min-inline-size:0}
.selection-row-actions{display:inline-flex;align-items:center;gap:4px}
.selection-row-actions :deep(.el-button){margin:0}
.filter-actions{display:flex;justify-content:flex-end;gap:8px;padding-top:4px}
.filter-actions :deep(.el-button){margin:0}
.detail-navigation{display:flex;align-items:center;justify-content:flex-start;gap:var(--ui-space-2);flex-wrap:wrap}
.detail-navigation>span{color:var(--ui-text-secondary);font-size:var(--ui-font-secondary);font-variant-numeric:tabular-nums}
.detail-overview{display:grid;grid-template-columns:minmax(0,2.25fr) minmax(270px,1fr);gap:var(--ui-space-4);align-items:start;min-height:0}
.detail-overview>div{min-inline-size:0}
.detail-canvas{display:grid;gap:8px;min-inline-size:0}
.detail-media{--material-canvas-height:clamp(260px,58dvh,680px)}
.detail-sidebar{display:grid;gap:12px;min-inline-size:0;min-block-size:0;padding-inline-end:2px}
.detail-dialog-title h2{margin:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.detail-dialog-title p{margin:4px 0 0;color:var(--ui-text-secondary);font-size:13px;font-variant-numeric:tabular-nums}
.detail-dialog-footer{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px 12px;inline-size:100%}
.detail-footer-actions{display:flex;align-items:center;justify-content:flex-end;flex-wrap:wrap;gap:8px}
.detail-footer-actions :deep(.el-button),.detail-dialog-footer :deep(.el-button){margin:0}
.detail-facts,.detail-history{padding:var(--ui-space-3);min-width:0}
.detail-facts{background:var(--ui-field-bg);border-radius:var(--ui-radius-panel)}
.detail-facts h3,.detail-history h3{margin:0 0 var(--ui-space-3);font-size:var(--ui-font-card)}
.detail-facts :deep(.readonly-facts){grid-template-columns:minmax(76px,.75fr) minmax(0,1.25fr);gap:5px 10px;margin:0 0 10px}
.detail-facts summary{cursor:pointer;color:var(--ui-text-secondary);font-size:13px}
.detail-technical{margin-top:8px}
.detail-technical>summary{cursor:pointer;color:var(--ui-text-secondary);font-size:13px}
.detail-raw-wrap{margin-top:10px}
.detail-raw{max-height:300px;overflow:auto;margin:8px 0 0;padding:8px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-control);background:var(--ui-surface);font-size:11px;line-height:1.5;white-space:pre-wrap;word-break:break-word}
.detail-history{border-block-start:1px solid var(--ui-border-soft);padding-block-start:var(--ui-space-3)}
.history-filter{margin-top:10px}
.history-filter label{display:flex;align-items:center;gap:10px}
.history-filter :deep(.el-select){width:min(260px,70%)}
.selection-list{max-height:320px;overflow:auto;margin:10px 0;padding-left:20px;overflow-wrap:anywhere}
.selection-list li{display:flex;align-items:center;justify-content:space-between;gap:10px;margin:4px 0}
.label-filter-field{display:grid;gap:7px;min-width:0}
.filter-field-label{color:var(--workspace-muted);font-size:12px}
.label-filter-field :deep(.el-select){width:100%}
.selected-labels{display:flex;align-items:center;flex-wrap:wrap;gap:6px;min-width:0}
.selected-label{display:inline-flex;align-items:center;gap:2px;min-width:0;max-width:100%;min-height:26px;padding:0 4px 0 8px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-control);background:var(--ui-surface);color:var(--ui-text);font-size:12px}
.selected-label-text{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.selected-label-remove{display:inline-grid;place-items:center;flex:none;inline-size:20px;block-size:20px;padding:0;border:0;border-radius:5px;background:transparent;color:var(--ui-text-secondary);cursor:pointer}
.selected-label-remove:hover{background:var(--ui-action-neutral-hover);color:var(--ui-text)}
.selected-label-remove:focus-visible{outline:2px solid var(--ui-focus);outline-offset:1px}
.selected-label-remove svg{width:11px;height:11px}
.label-clear{--workspace-action-height:26px;min-height:26px;padding-inline:6px;font-size:12px}
.detail-info-tabs{display:flex;align-items:center;gap:4px;min-width:0;overflow-x:auto;border-bottom:1px solid var(--ui-border-soft);padding-bottom:2px}
.detail-info-tabs button{flex:none;min-height:36px;padding:0 10px;border:0;border-bottom:2px solid transparent;border-radius:0;background:transparent;color:var(--ui-text-secondary);font:inherit;font-size:13px;cursor:pointer}
.detail-info-tabs button:hover{color:var(--ui-text);background:var(--ui-action-neutral-hover)}
.detail-info-tabs button.active{color:var(--ui-primary-strong);border-bottom-color:var(--ui-primary);font-weight:650}
.detail-info-tabs button:focus-visible{outline:2px solid var(--ui-focus);outline-offset:-2px}
.detail-tab-panel{min-width:0;padding:var(--ui-space-3);border-radius:var(--ui-radius-panel);background:var(--ui-field-bg)}
.detail-tab-panel :deep(.readonly-facts){grid-template-columns:minmax(76px,.75fr) minmax(0,1.25fr);gap:5px 10px;margin:0}
.detail-tab-panel :deep(dt){color:var(--ui-text-secondary);font-size:12px}
.detail-tab-panel :deep(dd){font-size:13px}
.detail-objects-head{display:flex;align-items:baseline;justify-content:space-between;gap:8px;margin-top:14px;padding-top:12px;border-top:1px solid var(--ui-border-soft)}
.detail-objects-head h4{margin:0;font-size:13px}
.detail-objects-head small{color:var(--ui-text-secondary);font-size:12px}
.detail-objects{display:grid;gap:5px;max-height:210px;overflow:auto;margin:8px 0 0;padding:0;list-style:none}
.detail-objects li{display:flex;align-items:center;gap:7px;min-width:0;padding:6px 8px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-control);background:var(--ui-surface);font-size:12px}
.object-index{display:inline-grid;place-items:center;flex:none;min-inline-size:20px;min-block-size:20px;border-radius:5px;background:var(--ui-surface-muted);color:var(--ui-text-secondary);font-size:11px;font-variant-numeric:tabular-nums}
.detail-objects strong{min-width:0;overflow-wrap:anywhere;font-weight:600}
.detail-objects small{margin-inline-start:auto;flex:none;color:var(--ui-text-secondary);font-size:11px}
.detail-empty-note{margin:8px 0 0;color:var(--ui-text-secondary);font-size:12.5px;line-height:1.55}
.detail-history-actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.detail-history-actions :deep(.el-button){margin:0}
.detail-history .history-filter{margin-top:10px}
.detail-history .detail-empty-note{margin-top:0}
@media(max-width:1180px){.material-list-head{display:none}.material-list-row{grid-template-columns:28px minmax(150px,1.4fr) 104px minmax(84px,.9fr) 140px}.material-list-row>:nth-child(4),.material-list-row>:nth-child(6){display:none}.material-list-row>:last-child{grid-column:5}}
@media(max-width:980px){.detail-overview{grid-template-columns:minmax(0,1fr)}}
@media(max-width:760px){.detail-media{--material-canvas-height:clamp(180px,38dvh,340px)}.material-search{max-width:none;flex-basis:100%}.material-source{width:auto;flex:1 1 140px}.material-bottom-dock.docked{bottom:8px;padding:8px}.page-jump{padding-inline-start:0;border-inline-start:0}.material-results.grid.density-large,.material-results.grid.density-standard,.material-results.grid.density-compact{--material-card-min:142px}}

.material-scope-bar{display:flex;align-items:center;flex-wrap:wrap;gap:6px 10px;margin:0 0 10px;padding:8px 12px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-control);background:var(--ui-field-bg);font-size:13px;color:var(--ui-text-secondary)}
.material-scope-bar strong{color:var(--ui-text)}
.material-scope-bar small{font-size:12px;color:var(--workspace-muted)}
.material-scope-all{--workspace-action-height:28px;margin-inline-start:auto;font-size:12px}
.material-scope-conflict{margin:0 0 10px}
.material-scope-conflict-actions{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px}
.label-search-input{width:100%}
.label-chip-list{display:flex;flex-wrap:wrap;gap:6px;max-height:190px;overflow:auto;padding:2px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-control);background:var(--ui-field-bg)}
.label-filter-chip{display:inline-flex;align-items:center;gap:4px;max-width:100%;min-height:28px;padding:3px 10px;border:1px solid var(--ui-border);border-radius:14px;background:var(--ui-surface);color:var(--ui-text-secondary);font:inherit;font-size:12px;cursor:pointer;overflow-wrap:anywhere}
.label-filter-chip small{font-size:10px;color:var(--workspace-muted)}
.label-filter-chip:hover{border-color:var(--ui-control-hover-border);background:var(--ui-action-neutral-hover)}
.label-filter-chip.selected{border-color:var(--ui-primary);background:var(--ui-primary-soft);color:var(--ui-primary-strong);font-weight:600}
.label-filter-chip:focus-visible{outline:2px solid var(--ui-focus);outline-offset:2px}
.label-empty-note,.label-load-error{margin:0;font-size:12px;line-height:1.55;color:var(--workspace-muted)}
.label-load-error{color:var(--ui-danger)}
</style>
