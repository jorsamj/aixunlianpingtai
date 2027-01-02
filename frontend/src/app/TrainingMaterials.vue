<script setup lang="ts">
import NegativeCategorySelect from '../components/NegativeCategorySelect.vue';
import MaterialPreview from '../components/MaterialPreview.vue';
import {computed,reactive,ref,watch,onBeforeUnmount} from 'vue';
import {request} from './http';
import {findSelectionMembers,trainingMaterialRevision,verifyTrainingSelection,selectionMembership,listTrainingMaterials,trainingSelectionRequestId} from './training-api';
import {changeFrozenExclusions,confirmFrozenEdit,confirmedFrozenExclusions,frozenEdit,frozenEditError,frozenEditKey,frozenRevisionKeys,readFrozenEdit,settledFrozenEdit} from '../../../static/modules/training-draft.js';
const props=defineProps<{projectId:string;draftScope:string;identity:Record<string,any>;role:'train'|'test';allowedReference?:string;allowedIds?:string[];explicitOnly?:boolean;hideFullWorkbench?:boolean;poolOnly?:boolean;positiveOnly?:boolean;trainScope?:{reference?:string;ids?:string[];count?:number};initial?:{ids:string[];reference?:string;count:number};selectionPurpose?:'model_evaluation';evaluationModelVersionIds?:string[];applying?:boolean;applyError?:string}>();
const emit=defineEmits<{confirm:[value:any];cancel:[]}>();
type SourceKind='ordinary'|'project'|'algorithm';
type FrozenSourceInfo={reference:string;count:number;excluded:number;parentCount:number;confirmedCount:number|null;scopeKey?:string};
const SOURCE_KINDS:SourceKind[]=['ordinary','project','algorithm'];
function keyValue(value:any):any{
  if(Array.isArray(value))return value.map(keyValue);
  if(value&&typeof value==='object')return Object.fromEntries(Object.keys(value).sort().map(key=>[key,keyValue(value[key])]));
  return value;
}
function stableKey(value:any){return JSON.stringify(keyValue(value));}
function cloneFilters(value:any){return {...value,categories:[...(value?.categories||[])]};}
const selected=ref(new Set(props.initial?.ids||[])),reference=ref(props.initial?.reference||''),count=ref(props.initial?.count||0),rows=ref<any[]>([]),page=ref(1),loadedPage=ref(1),hasNext=ref(false),total=ref<number|null>(null),localBusy=ref(false),error=ref(''),summary=ref<any>(null),revision=ref<any>({}),members=ref<string[]>([]);
const busy=computed(()=>localBusy.value||!!props.applying);
const source=ref<SourceKind>(props.poolOnly?'project':'ordinary');
const listReady=ref(false);
const listState=ref<'idle'|'loading'|'ready'|'failed'>('idle');
const rowsLoadedSource=ref<SourceKind|null>(null);
const staleSelectionAcknowledged=ref(false);
// Explicit-selection review: names are only known for the current page, so an
// off-page member is shown by id and counted honestly instead of being invented.
const selectedPanel=ref(false);
const selectedRows=computed(()=>{
  const byId=new Map(rows.value.map((row:any)=>[String(row.id),row]));
  return [...selected.value].map(id=>{
    const known=byId.get(String(id));
    return known
      ?{...known,id:String(id),source:provenance.value.get(id)||source.value}
      :{id:String(id),filename:'',source:provenance.value.get(id)||source.value};
  });
});
const unknownSelectedCount=computed(()=>selectedRows.value.filter(row=>!row.filename).length);
// Pool negatives are Train-only: a Test / independent-evaluation picker must not
// offer the pool entrance at all (the server refuses it anyway).
const poolAllowed=computed(()=>props.role==='train'&&props.selectionPurpose!=='model_evaluation');
const poolScope=computed(()=>{
  if(!poolAllowed.value)return '';
  return source.value==='ordinary'?'':source.value;
});
const sourceLabel=(value:string)=>value==='project'?'项目公共负样本池':value==='algorithm'?'历史算法负样本池':'普通素材';
// The training-history policy is one draft-level contract; the picker only makes
// it visible (including for pool negatives) instead of introducing a second one.
const historyPolicyLabel=computed(()=>String(props.identity.history_policy||'new_for_algorithm')==='include_history'
  ?'包含历史训练素材':'仅本算法未训练素材');
const journalKeyFor=(kind:string)=>frozenEditKey(props.draftScope,props.projectId,props.identity,props.role,props.poolOnly?`pool:${kind}`:kind);
if(props.poolOnly&&!props.explicitOnly){
  const previousKey=frozenEditKey(props.draftScope,props.projectId,props.identity,props.role,'pool');
  const previous=readFrozenEdit(sessionStorage,previousKey);
  if(previous&&(previous.source==='project'||previous.source==='algorithm')){
    const nextKey=journalKeyFor(previous.source);
    if(!readFrozenEdit(sessionStorage,nextKey))sessionStorage.setItem(nextKey,JSON.stringify(previous));
    sessionStorage.removeItem(previousKey);
  }
  const initialReference=props.initial?.reference;
  if(initialReference){
    for(const kind of ['project','algorithm'] as const){
      const journal=readFrozenEdit(sessionStorage,journalKeyFor(kind));
      if(initialReference===journal?.parent.selection_ref||initialReference===journal?.confirmed?.receipt.selection_ref){
        source.value=kind;
        break;
      }
    }
  }
}
const journalKey=()=>journalKeyFor(source.value);
const edit=ref<any>(props.explicitOnly?null:readFrozenEdit(sessionStorage,journalKey()));
const parentExpired=ref(false),membershipReady=ref(false);
let ownerKey=journalKey();
const frozenSources=ref<Record<string,FrozenSourceInfo>>({});
const frozenEntries=computed(()=>Object.entries(frozenSources.value) as [SourceKind,FrozenSourceInfo][]);
const frozenSum=computed(()=>frozenEntries.value.reduce((total,[,info])=>total+info.count,0));
const frozenParentTotal=computed(()=>frozenEntries.value.reduce((total,[,info])=>total+info.parentCount,0));
const frozenExcludedTotal=computed(()=>frozenEntries.value.reduce((total,[,info])=>total+info.excluded,0));
function refreshFrozenSources(){
  if(props.explicitOnly){frozenSources.value={};return;}
  const next:Record<string,FrozenSourceInfo>={};
  for(const kind of SOURCE_KINDS){
    if(props.poolOnly&&kind!=='algorithm'&&kind!=='project')continue;
    const journal=readFrozenEdit(sessionStorage,journalKeyFor(kind));
    if(journal){
      const parentCount=Number(journal.parent.count)||0;
      const excludedCount=Array.isArray(journal.excluded)?journal.excluded.length:0;
      const confirmed=journal.confirmed?.receipt?.count;
      next[kind]={reference:journal.confirmed?.receipt.selection_ref||journal.parent.selection_ref,
        count:parentCount-excludedCount,excluded:excludedCount,parentCount,
        confirmedCount:Number.isFinite(Number(confirmed))?Number(confirmed):null,
        scopeKey:journal.scopeKey};
    }
  }
  frozenSources.value=next;
}
refreshFrozenSources();
if(edit.value&&reference.value&&![edit.value.parent.selection_ref,edit.value.confirmed?.receipt.selection_ref].includes(reference.value))edit.value=null;
if(edit.value){
  reference.value=edit.value.confirmed?.receipt.selection_ref||edit.value.parent.selection_ref;
  count.value=edit.value.parent.count-edit.value.excluded.length;
}
function restoreSourceState(value:SourceKind=source.value){
  const journal=props.explicitOnly?null:readFrozenEdit(sessionStorage,journalKeyFor(value));
  edit.value=journal;
  parentExpired.value=false;membershipReady.value=false;members.value=[];summary.value=null;
  reference.value=journal?(journal.confirmed?.receipt.selection_ref||journal.parent.selection_ref):'';
  count.value=journal?journal.parent.count-journal.excluded.length:0;
  if(!journal&&value==='ordinary'&&props.initial?.reference){reference.value=props.initial.reference;count.value=props.initial.count;}
  if(!journal&&selected.value.size)count.value=selected.value.size;
}
function saveEdit(value:any){
  if(controller.signal.aborted||ownerKey!==journalKey())throw new Error('选材窗口已变化。重新打开后可核验原确认。');
  sessionStorage.setItem(ownerKey,JSON.stringify(value));
  edit.value=value;
  count.value=value.parent.count-value.excluded.length;
  summary.value=null;
  refreshFrozenSources();
}
function defaultFilters(annotationState=''){
  return {query:'',annotationState,labels:'',sort:'newest',categories:[] as string[]};
}
const draftFilters=reactive({ordinary:defaultFilters(props.positiveOnly?'annotated':''),project:defaultFilters(),algorithm:defaultFilters()});
const appliedFilters=reactive({ordinary:cloneFilters(draftFilters.ordinary),project:cloneFilters(draftFilters.project),algorithm:cloneFilters(draftFilters.algorithm)});
const loadedFilters=reactive({ordinary:cloneFilters(draftFilters.ordinary),project:cloneFilters(draftFilters.project),algorithm:cloneFilters(draftFilters.algorithm)});
const loadedReady=ref<Record<SourceKind,boolean>>({ordinary:false,project:false,algorithm:false});
const filters=computed(()=>draftFilters[source.value]);
function filterScope(value:ReturnType<typeof defaultFilters>){
  return {
    query:value.query.trim(), annotation_state:value.annotationState, sort_order:value.sort,
    labels:value.labels.split(',').map(label=>label.trim()).filter(Boolean),
    ...(poolScope.value?{negative_category_ids:[...new Set(value.categories.filter(Boolean))].sort()}:{}),
  };
}
const filtersPending=computed(()=>stableKey(filterScope(filters.value))!==stableKey(filterScope(loadedFilters[source.value])));
const rowsCurrent=computed(()=>listReady.value&&listState.value==='ready'&&loadedReady.value[source.value]&&!filtersPending.value);
const displayPage=computed(()=>listState.value==='ready'?page.value:loadedPage.value);
const canPageLoadedScope=computed(()=>loadedReady.value[source.value]&&
  stableKey(filterScope(appliedFilters[source.value]))===stableKey(filterScope(loadedFilters[source.value])));
const effectiveAnnotationLabel=computed(()=>loadedReady.value[source.value]
  ?(annotationLabels[loadedFilters[source.value].annotationState]||'全部标注状态')
  :'尚未成功加载');
const effectiveFilterSummary=computed(()=>`当前已生效筛选：关键词 ${loadedReady.value[source.value]?(loadedFilters[source.value].query||'全部'):'尚未成功加载'} · 标注状态 ${effectiveAnnotationLabel.value} · 训练历史策略 ${historyPolicyLabel.value}`);
const loadedRowsNotice=computed(()=>rowsLoadedSource.value?`上次成功加载：${sourceLabel(rowsLoadedSource.value)}`:'尚无成功加载结果');
const annotationLabels:Record<string,string>={annotated:'已标注',unannotated:'未标注',confirmed_empty:'正式确认零框',partial:'范围不完整',needs_review:'待审核'};
const roleLabels:Record<string,string>={positive:'正样本',confirmed_negative:'已确认负样本',pending_negative:'待确认负样本',pending_review:'待审核',ineligible:'资格不足'};
const categories=ref<{id:string;name:string;enabled:boolean}[]>([]);
const projectLabelOptions=ref<{code:string;name:string}[]>([]);
const labelSearch=ref(''),labelsExpanded=ref(false);
const previewRow=ref<any>(null);
const selectedLabelCodes=computed(()=>filters.value.labels.split(',').map(value=>value.trim()).filter(Boolean));
const filteredLabelOptions=computed(()=>{
 const query=labelSearch.value.trim().toLowerCase();
 return projectLabelOptions.value.filter(row=>!query||`${row.code} ${row.name}`.toLowerCase().includes(query));
});
const visibleLabelOptions=computed(()=>{
 const matches=filteredLabelOptions.value;
 if(labelsExpanded.value||labelSearch.value.trim()||matches.length<=16)return matches;
 const selectedSet=new Set(selectedLabelCodes.value);
 return [...matches.filter(row=>selectedSet.has(row.code)),...matches.filter(row=>!selectedSet.has(row.code))].slice(0,16);
});
async function loadProjectLabelOptions(){
 try{
  const response=await request<{items?:any[]}>(`/api/v12/projects/${encodeURIComponent(props.projectId)}/labels`,{signal:controller.signal});
  projectLabelOptions.value=(response.items||[]).map((item:any)=>{
   if(typeof item==='string')return {code:item,name:item};
   const code=String(item?.code??item?.name??item??'');
   return {code,name:String(item?.display_name||item?.name||code)};
  }).filter(row=>row.code);
 }catch{/* Advanced label-code filtering remains available when label display metadata cannot be read. */}
}
function applyLabelFiltersNow(){
 appliedFilters[source.value]=cloneFilters(filters.value);
 page.value=1;
 if(busy.value){pendingLoad.value=true;return;}
 pendingLoad.value=false;
 void load();
}
function toggleLabelCode(code:string){
 if(busy.value&&!!props.applying)return;
 const current=selectedLabelCodes.value;
 const next=current.includes(code)?current.filter(item=>item!==code):[...current,code];
 filters.value.labels=next.join(',');
 applyLabelFiltersNow();
}
function clearLabelFilter(){
 filters.value.labels='';
 applyLabelFiltersNow();
}
function labelDisplay(code:unknown){
 const value=String(code||'');
 return projectLabelOptions.value.find(row=>row.code===value)?.name||value;
}
const useMaterialCards=computed(()=>!poolScope.value&&source.value==='ordinary'&&props.role==='train'&&!props.explicitOnly);
const freezeAttempts=new Map<string,string>();
function freezeStorageKey(key:string){
  return 'training-freeze-request:'+stableKey([props.draftScope,props.projectId,props.role,journalKey(),key]);
}
function freezeRequestId(scope: Record<string, unknown>, knownKey?: string) {
  const key=knownKey||stableKey(scope);
  const storageKey=freezeStorageKey(key);
  try{
    const saved=JSON.parse(sessionStorage.getItem(storageKey)||'null');
    if(typeof saved?.id==='string'&&saved.id){freezeAttempts.set(storageKey,saved.id);return saved.id;}
  }catch{}
  if(freezeAttempts.has(storageKey))return freezeAttempts.get(storageKey)!;
  const id=trainingSelectionRequestId();
  freezeAttempts.set(storageKey,id);
  try{sessionStorage.setItem(storageKey,JSON.stringify({key,id}));}catch{}
  return id;
}
function clearFreezeRequestIds(ownerKeys:string[]=[ownerKey]){
  const matches=(storageKey:string)=>{
    if(!storageKey.startsWith('training-freeze-request:'))return false;
    try{
      const parts=JSON.parse(storageKey.slice('training-freeze-request:'.length));
      return Array.isArray(parts)&&parts[0]===props.draftScope&&parts[1]===props.projectId&&parts[2]===props.role&&ownerKeys.includes(String(parts[3]));
    }catch{return false;}
  };
  for(const key of [...freezeAttempts.keys()])if(matches(key))freezeAttempts.delete(key);
  try{
    for(const key of Object.keys(sessionStorage)){
      if(matches(key))sessionStorage.removeItem(key);
    }
  }catch{}
}
function clearSelection() {
  sessionStorage.removeItem(ownerKey);
  sessionStorage.removeItem(explicitStorageKey());
  ownerKey=journalKey();
  edit.value=null;
  parentExpired.value=false;
  membershipReady.value=false;
  selected.value = new Set();
  provenance.value = new Map();
  reference.value = '';
  count.value = 0;
  summary.value = null;
  clearFreezeRequestIds();
  if(props.poolOnly)persistExplicit();
  refreshFrozenSources();
}
function clearAllSources(){
  const owners=SOURCE_KINDS.map(kind=>journalKeyFor(kind));
  for(const kind of SOURCE_KINDS)sessionStorage.removeItem(journalKeyFor(kind));
  clearUnionJournal();
  clearSelection();
  clearFreezeRequestIds(owners);
}
const allowedMembers=ref(new Set<string>());
const controller=new AbortController();
onBeforeUnmount(()=>controller.abort());
async function allowed(ids:string[]){
  if(props.allowedReference){
    return findSelectionMembers(props.projectId,{...identity(),selection_ref:props.allowedReference},ids,controller.signal);
  }
  return new Set(props.allowedIds||ids);
}
const base=`/api/v62/projects/${encodeURIComponent(props.projectId)}/training-materials`;
// A source freeze is not the purpose-bound cohort itself: it declares the target
// model set (so the server resolves the real class scope) but never borrows the
// model_evaluation purpose, which belongs to the combined cohort only.
const identity=()=>({...props.identity,role:props.role,...(poolScope.value?{negative_pool_only:true,negative_pool_scope:poolScope.value}:{}),...(props.selectionPurpose==='model_evaluation'?{evaluation_model_version_ids:[...(props.evaluationModelVersionIds||[])]}:{})});
const independentTest=computed(()=>props.role==='test'&&!props.selectionPurpose);
async function trainMembers(ids:string[]){
  const reference=props.trainScope?.reference;
  if(reference){
    return findSelectionMembers(props.projectId,{...props.identity,role:'train',selection_ref:reference},ids,controller.signal);
  }
  const included=new Set(props.trainScope?.ids||[]);
  return new Set(ids.filter(id=>included.has(id)));
}
function testBlocker(row:any, currentTrain:Set<string>){
  if(!independentTest.value)return '';
  if(currentTrain.has(row.id))return '已在本次 Train 范围';
  if(row.training_usage?.excluded)return '当前范围受训练历史限制';
  if(row.training_usage?.state==='unknown')return '独立 Test 需要可核验的训练历史';
  if(row.annotation_state==='unannotated')return '独立 Test 需要正式标注';
  return '';
}
// An independent evaluation chooses models, not labels: with several targets there is
// neither a base version nor a client label list. The server resolves the real class
// scope from the model owner, so the negative-pool views stay usable rather than
// silently disappearing when more than one version is selected.
const hasTargetLabels=computed(()=>Boolean(props.identity.base_version_id||props.identity.train_labels?.length||(props.selectionPurpose==='model_evaluation'&&props.evaluationModelVersionIds?.length)));
// The primary action says what it will actually do: an evaluation confirmation is a
// freeze of the ticked members, not a training label read.
const confirmLabel=computed(()=>props.selectionPurpose==='model_evaluation'
  ?`确认评测素材（冻结 ${count.value} 张）`
  :props.poolOnly?'应用负样本选择':'确认选择');
const provenance=ref(new Map<string,string>());
const explicitStorageKey=()=>'training-explicit:'+JSON.stringify([props.draftScope,props.projectId,props.role,props.identity.algorithm_asset_id||'',props.poolOnly?'negative':'selection']);
const poolDraftBase=()=>JSON.stringify([
  props.initial?.reference||'',props.initial?.count||0,[...(props.initial?.ids||[])].sort(),
]);
function persistExplicit(){
  if(props.explicitOnly)return;
  const sources:Record<string,string>={};
  for(const id of selected.value){
    const recorded=provenance.value.get(id);
    if(!recorded&&props.selectionPurpose)continue;
    sources[id]=String(recorded||source.value);
  }
  try{
    sessionStorage.setItem(explicitStorageKey(),JSON.stringify({
      ids:[...selected.value],sources,...(props.poolOnly?{poolBase:poolDraftBase()}:{}),
    }));
  }catch{}
}
function restoreExplicit(){
  if(props.explicitOnly)return;
  try{
    const raw=JSON.parse(sessionStorage.getItem(explicitStorageKey())||'null');
    if(!raw)return;
    const storedIds=(Array.isArray(raw.ids)?raw.ids:[]).filter((id:unknown)=>typeof id==='string');
    const sources=new Map(Object.entries(raw.sources||{}) as [string,string][]);
    const hasPoolBase=props.poolOnly&&typeof raw.poolBase==='string';
    const matchesPoolBase=hasPoolBase&&raw.poolBase===poolDraftBase();
    if(!matchesPoolBase&&(hasPoolBase||props.initial?.ids?.length)){
      // Re-opening seeds the ticked members; each one's real pool source must come
      // from the recorded provenance. A member without evidence is never guessed -
      // the confirm path refuses it instead of silently losing the source.
      for(const id of props.initial?.ids||[]){const recorded=sources.get(id);if(recorded)provenance.value.set(id,recorded);}
      return;
    }
    if(matchesPoolBase&&!edit.value)reference.value='';
    selected.value=new Set(storedIds);
    provenance.value=sources;
    if(!reference.value)count.value=selected.value.size;
  }catch{}
}
restoreExplicit();
const sourceCounts=computed(()=>{const counts={ordinary:0,project:0,algorithm:0};for(const id of selected.value){const value=provenance.value.get(id);counts[value==='project'?'project':value==='algorithm'?'algorithm':'ordinary']++;}return counts;});
const dedupCount=computed(()=>selected.value.size);
const editSource=computed(()=>String(edit.value?.source||''));
const scopeSummary=computed(()=>reference.value
  ?`已选 ${count.value} 张 · 已排除 ${edit.value?.excluded.length||0} 张${editSource.value?' · 来源 '+sourceLabel(editSource.value):''}${selected.value.size?` · 另选 ${selected.value.size} 张待合并`:''}`
  :frozenEntries.value.length
    ?`已冻结来源合计 ${frozenSum.value} 张 · ${frozenEntries.value.map(([kind,info])=>`${sourceLabel(kind)} ${info.count} 张`).join(' · ')}${selected.value.size?` · 另选 ${selected.value.size} 张待合并`:''}`
    :`已选 ${dedupCount.value} 张 · 普通素材 ${sourceCounts.value.ordinary} 张 · 项目公共负样本池 ${sourceCounts.value.project} 张${sourceCounts.value.algorithm?` · 历史算法负样本池 ${sourceCounts.value.algorithm} 张`:''} · 去重后 ${dedupCount.value} 张`);
const settledCount=computed(()=>settledFrozenEdit(edit.value)?.count||0);
const confirmedCount=computed(()=>edit.value?.confirmed?.receipt.count||0);
const unconfirmedEdit=computed(()=>Boolean(confirmedCount.value)&&!settledCount.value);
const frozenTotalDisplay=computed(()=>{
  if(frozenEntries.value.length)return frozenParentTotal.value;
  if(reference.value)return edit.value?.parent.count??count.value;
  return 0;
});
const excludedDisplay=computed(()=>frozenEntries.value.length?frozenExcludedTotal.value:(edit.value?.excluded.length||0));
const finalSelectionDisplay=computed(()=>{
  if(summary.value&&Number.isFinite(Number(summary.value.matched_count)))return `${Number(summary.value.matched_count)} 张`;
  if(edit.value&&frozenEntries.value.length<=1&&!selected.value.size)return `${edit.value.parent.count-edit.value.excluded.length} 张`;
  if(!frozenEntries.value.length)return `${selected.value.size||count.value} 张`;
  if(frozenEntries.value.length===1&&!selected.value.size)return `${frozenEntries.value[0][1].count} 张`;
  return '待合并核验';
});
const deduplicatedCount=computed<number|null>(()=>{
  if(summary.value&&summary.value.selection_reference===true&&summary.value.deduplicated_count!=null&&Number.isFinite(Number(summary.value.deduplicated_count))){
    return Number(summary.value.deduplicated_count);
  }
  if(!frozenEntries.value.length)return selected.value.size||count.value;
  if(frozenEntries.value.length===1&&!selected.value.size)return frozenEntries.value[0][1].count;
  return null;
});
const deduplicatedDisplay=computed(()=>deduplicatedCount.value===null?'合并核验后确定':`${deduplicatedCount.value} 张`);
const staleSelectionNeedsConfirm=computed(()=>!rowsCurrent.value&&Boolean(selected.value.size||reference.value||frozenEntries.value.length));
const staleSelectionSignature=computed(()=>stableKey({
  reference:reference.value,count:count.value,selected:[...selected.value].sort(),
  excluded:edit.value?.excluded||[],confirmed:edit.value?.confirmed?.receipt?.count||0,
  state:listState.value,pending:filtersPending.value,
}));
const staleSelectionDescription=computed(()=>{
  const parts:string[]=[];
  if(reference.value){
    const parentCount=edit.value?.parent.count??count.value;
    const excluded=edit.value?.excluded.length||0;
    const confirmed=edit.value?.confirmed?.receipt?.count;
    const sourceName=sourceLabel(editSource.value||'ordinary');
    parts.push(`${sourceName} 冻结范围（引用 ${reference.value}，冻结总数 ${parentCount} 张，排除 ${excluded} 张，已确认 ${confirmed??'未确认'} 张，当前最终确认 ${count.value} 张）`);
  }else if(frozenEntries.value.length){
    parts.push(`冻结来源合计 ${frozenSum.value} 张（冻结总数 ${frozenParentTotal.value} 张，排除 ${frozenExcludedTotal.value} 张）`);
  }
  if(selected.value.size)parts.push(`此前跨页逐张已选 ${selected.value.size} 张`);
  return parts.join('；');
});
const staleSelectionReady=computed(()=>!staleSelectionNeedsConfirm.value||staleSelectionAcknowledged.value);
watch(staleSelectionSignature,()=>{staleSelectionAcknowledged.value=false;});
watch(()=>rowsCurrent.value,value=>{if(value)staleSelectionAcknowledged.value=false;});
function useConfirmedRange(){
  const excluded=confirmedFrozenExclusions(edit.value);
  if(!excluded||ownerKey!==journalKey())return;
  try{saveEdit({...edit.value,excluded});error.value='';}catch(cause){error.value=(cause as Error).message;}
}
async function run(action:()=>Promise<void>){
  if(busy.value)return;
  localBusy.value=true;
  error.value='';
  try{await action()}
  catch(e){if(!controller.signal.aborted)error.value=frozenEditError(e,edit.value)}
  finally{localBusy.value=false}
}
async function loadCategories(){
 if(categories.value.length)return;
 try{const value=await request<{items:typeof categories.value}>(`/api/v61/projects/${encodeURIComponent(props.projectId)}/negative-pool/categories`,{signal:controller.signal});categories.value=value.items;}
 catch(cause){if(!controller.signal.aborted)error.value=(cause as Error).message;}
}
const pendingLoad=ref(false);
function applyFilters(){
 appliedFilters[source.value]=cloneFilters(filters.value);
 page.value=1;
 if(busy.value){pendingLoad.value=true;return;}
 pendingLoad.value=false;
 void load();
}
async function loadMembership(ids:string[]){
  membershipReady.value=false;
  parentExpired.value=false;
  const original=edit.value?.parent.selection_ref||reference.value;
  if(!original){members.value=[];return;}
  try{
    members.value=(await selectionMembership(props.projectId,{...identity(),selection_ref:original,image_ids:ids},controller.signal)).items;
    membershipReady.value=true;
  }catch(cause){
    const message=(cause as Error).message;
    if(!edit.value||!/(过期|失效|no longer exists)/.test(message))throw cause;
    parentExpired.value=true;
    members.value=[];
    const confirmed=edit.value.confirmed?.receipt;
    if(confirmed){
      members.value=(await selectionMembership(props.projectId,{...identity(),selection_ref:confirmed.selection_ref,image_ids:ids},controller.signal)).items;
    }
  }
}
let listEpoch=0;
async function load(){
  if(busy.value)return;
  const targetSource=source.value;
  const targetOwner=ownerKey;
  const targetFilters=cloneFilters(appliedFilters[targetSource]);
  const targetPage=page.value;
  const epoch=++listEpoch;
  listReady.value=false;
  listState.value='loading';
  await run(async()=>{
    const trainSelection=props.role==='train'&&!props.explicitOnly&&!props.selectionPurpose;
    const result=await listTrainingMaterials(props.projectId,{...identity(),...filterScope(targetFilters),...(trainSelection?{browse_only:false}:{}),role_view:!!poolScope.value&&hasTargetLabels.value,defer_role_counts:true,page:targetPage,page_size:40,count_mode:'deferred'},controller.signal);
    if(controller.signal.aborted||epoch!==listEpoch||targetSource!==source.value||targetOwner!==ownerKey)return;
    const pageRevision=await trainingMaterialRevision(props.projectId,props.identity.algorithm_asset_id,controller.signal);
    if(controller.signal.aborted||epoch!==listEpoch||targetSource!==source.value||targetOwner!==ownerKey)return;
    if(frozenRevisionKeys.some(key=>(result as any)[key]!=null&&String((result as any)[key])!==String(pageRevision[key as keyof typeof pageRevision])))throw new Error('素材列表证据已变化，请刷新列表后重新选择');
    const incoming=result.items||[];
    const ids=incoming.map(row=>row.id);
    const [allowedIds,currentTrain]=await Promise.all([allowed(ids),independentTest.value?trainMembers(ids):new Set<string>()]);
    if(controller.signal.aborted||epoch!==listEpoch||targetSource!==source.value||targetOwner!==ownerKey)return;
    allowedMembers.value=allowedIds;
    rows.value=incoming.map((row:any)=>{
      const testReason=testBlocker(row,currentTrain);
      return {...row,testReason,selectable:row.selectable!==false&&!testReason&&
        (!trainSelection||!row.training_usage?.excluded)&&allowedIds.has(row.id)&&
        (!poolScope.value||!row.sample_role||row.sample_role==='confirmed_negative')};
    });
    if(poolScope.value&&props.selectionPurpose!=='model_evaluation'){for(const row of rows.value){if(row.selectable===false)continue;const current=provenance.value.get(row.id);const rank=(value?:string)=>value==='algorithm'?2:value==='project'?1:0;if(!current||rank(poolScope.value)>rank(current))provenance.value.set(row.id,poolScope.value);}}
    revision.value=pageRevision;
    hasNext.value=Boolean(result.has_next);
    // The server total is shown only when the owner returned one; the page never
    // invents a count from the current page length.
    const serverTotal=(result as any).total;
    total.value=serverTotal===null||serverTotal===undefined||!Number.isFinite(Number(serverTotal))
      ?null:Number(serverTotal);
    await loadMembership(rows.value.map(row=>row.id));
    if(controller.signal.aborted||epoch!==listEpoch||targetSource!==source.value||targetOwner!==ownerKey)return;
    loadedFilters[targetSource]=cloneFilters(targetFilters);
    loadedReady.value={...loadedReady.value,[targetSource]:true};
    rowsLoadedSource.value=targetSource;
    const resultPage=Number((result as any).page);
    loadedPage.value=Number.isSafeInteger(resultPage)&&resultPage>0?resultPage:targetPage;
    listReady.value=true;
    listState.value='ready';
  });
  if(epoch===listEpoch&&!controller.signal.aborted&&targetSource===source.value&&targetOwner===ownerKey&&!listReady.value){
    listState.value='failed';
    if(targetPage!==loadedPage.value&&stableKey(filterScope(targetFilters))===stableKey(filterScope(loadedFilters[targetSource]))){
      page.value=loadedPage.value;
    }
  }
  if(pendingLoad.value&&epoch===listEpoch&&!controller.signal.aborted&&!busy.value){
    pendingLoad.value=false;
    void load();
  }
}
function changeExclusions(ids:string[]){
  if(busy.value||!rowsCurrent.value||!listReady.value||filtersPending.value||!edit.value||!membershipReady.value||ownerKey!==journalKey())return;
  try{
    saveEdit(changeFrozenExclusions(edit.value,ids));
    error.value='';
  }catch(cause){error.value=(cause as Error).message;}
}
function isSelected(id:string){
  return reference.value?members.value.includes(id)&&(parentExpired.value||!edit.value?.excluded.includes(id)):selected.value.has(id);
}
function toggle(id:string){
  if(busy.value||!rowsCurrent.value||!listReady.value||filtersPending.value)return;
  if(reference.value){
    if(!edit.value||!membershipReady.value||!members.value.includes(id))return;
    const exclusions=new Set<string>(edit.value.excluded);
    if(exclusions.has(id))exclusions.delete(id);else exclusions.add(id);
    changeExclusions([...exclusions]);
    return;
  }
  const next=new Set(selected.value);
  if(next.has(id)){next.delete(id);provenance.value.delete(id);}
  else if(!allowedMembers.value.has(id))return;
  else if(next.size<2000){next.add(id);provenance.value.set(id,poolScope.value||'ordinary');}
  else{error.value='逐张选择最多 2,000 张，请缩小范围或使用服务器冻结。';return;}
  selected.value=next;
  count.value=next.size;
  summary.value=null;
  persistExplicit();
}
function selectPage(){
  if(busy.value||!rowsCurrent.value||!listReady.value||filtersPending.value||reference.value)return;
  for(const row of rows.value){
    if(row.selectable!==false&&!selected.value.has(row.id))toggle(row.id);
  }
}
function changeSource(value:SourceKind){
  // Switching the source keeps every other source's frozen journal and the
  // verified explicit selection; only the visible page scope changes.
  if(busy.value||value===source.value)return;
  refreshFrozenSources();
  source.value=value;
  ownerKey=journalKey();
  restoreSourceState(value);
  page.value=1;
  error.value='';
  if(poolScope.value)void loadCategories();
  void load();
}
const replacementPrompt=ref<{scope:Record<string,unknown>;scopeKey:string;existing:any}|null>(null);
const replacementPromptDetails=computed(()=>{
  const prompt=replacementPrompt.value;
  if(!prompt)return '';
  const old=prompt.existing||{};
  const oldParent=Number(old.parent?.count||0);
  const oldExcluded=Array.isArray(old.excluded)?old.excluded.length:0;
  const oldConfirmed=old.confirmed?.receipt?.count;
  const oldSource=sourceLabel(String(old.source||'ordinary'));
  return `当前已生效筛选（${sourceLabel(source.value)}）将重新冻结并替换原冻结范围 ${old.parent?.selection_ref||'未知'}（来源 ${oldSource}，冻结总数 ${oldParent} 张，排除 ${oldExcluded} 张，已确认 ${oldConfirmed??'未确认'} 张）。原排除、确认记录和原引用将失效；仅在新冻结回执核验成功后才替换，失败或结果未知时保留原范围。`;
});
function currentFreezeScope(){
  return {...identity(),...filterScope(loadedFilters[source.value]),sample_role:poolScope.value?'confirmed_negative':''};
}
async function performFreeze(scope:Record<string,unknown>,scopeKey:string,{existing=null}:{existing?:any}={}){
  const before=await trainingMaterialRevision(props.projectId,props.identity.algorithm_asset_id,controller.signal);
  const requestId=existing?.requestId||freezeRequestId(scope,scopeKey);
  const result=await request<{selection_ref:string;count:number}>(base+'/selection-reference',{method:'POST',signal:controller.signal,body:JSON.stringify({...scope,request_id:requestId})});
  if(controller.signal.aborted)return;
  if(!result||typeof result.selection_ref!=='string'||!result.selection_ref.trim()
      ||!Number.isSafeInteger(result.count)||result.count<0){
    throw new Error('冻结回执身份或数量无效，原选择范围已保留');
  }
  if(existing){
    if(result.selection_ref!==existing.parent.selection_ref||result.count!==existing.parent.count){
      throw new Error('重复冻结回执与原冻结引用不一致，已保留原排除和确认记录');
    }
    ownerKey=journalKey();
    edit.value=existing;
    reference.value=existing.confirmed?.receipt.selection_ref||existing.parent.selection_ref;
    count.value=existing.parent.count-existing.excluded.length;
    refreshFrozenSources();
    await loadMembership(rows.value.map(row=>row.id));
    return;
  }
  ownerKey=journalKey();
  saveEdit({...frozenEdit(result,before),source:poolScope.value,scopeKey,requestId});
  reference.value=result.selection_ref;
  await loadMembership(rows.value.map(row=>row.id));
}
async function freeze(){
  if(props.explicitOnly||!rowsCurrent.value||!listReady.value||filtersPending.value||busy.value)return;
  if(selected.value.size){error.value='请先清除逐张选择，再冻结筛选范围';return;}
  const scope=currentFreezeScope();
  const scopeKey=stableKey(scope);
  const existing=edit.value;
  if(existing&&existing.scopeKey!==scopeKey){
    replacementPrompt.value={scope,scopeKey,existing};
    return;
  }
  replacementPrompt.value=null;
  await run(async()=>{
    await performFreeze(scope,scopeKey,{existing:existing&&existing.scopeKey===scopeKey?existing:null});
  });
}
async function confirmReplacement(){
  const prompt=replacementPrompt.value;
  if(!prompt||busy.value)return;
  replacementPrompt.value=null;
  await run(async()=>{
    await performFreeze(prompt.scope,prompt.scopeKey,{existing:null});
  });
}
function cancelReplacement(){replacementPrompt.value=null;}
const unionStorageKey=()=>'training-union:'+JSON.stringify([props.draftScope,props.projectId,props.role,props.identity.algorithm_asset_id||'']);
function readUnionJournal(){try{return JSON.parse(sessionStorage.getItem(unionStorageKey())||'null')}catch{return null}}
function writeUnionJournal(value:any){try{sessionStorage.setItem(unionStorageKey(),JSON.stringify(value))}catch{}}
function clearUnionJournal(){sessionStorage.removeItem(unionStorageKey())}
function explicitByKind(){
  const grouped:Record<string,string[]>={};
  for(const id of selected.value){
    const recorded=provenance.value.get(id);
    if(!recorded&&props.selectionPurpose)throw new Error('素材来源证据缺失，请重新选择这些素材');
    const kind=String(recorded||source.value);
    (grouped[kind]||=[]).push(id);
  }
  for(const kind of Object.keys(grouped))grouped[kind]=[...new Set(grouped[kind])].sort();
  return grouped;
}
async function confirm(){
  if(staleSelectionNeedsConfirm.value&&!staleSelectionReady.value){
    error.value='当前筛选尚未成功加载；请先确认沿用此前已有选择，或搜索成功后再确认。';
    return;
  }
  await run(async()=>{
    if(props.explicitOnly){
      const ids=[...selected.value];
      const expected=revision.value;
      if(!ids.length){
        summary.value=null;
        emit('confirm',{ids:[],reference:'',count:0,summary:null,revision:expected});
        return;
      }
      const membership=await allowed(ids);
      if(ids.some(id=>!membership.has(id)))throw new Error('增强原图已不在训练选择范围，请重新选择');
      const result=await verifyTrainingSelection(props.projectId,{
        ...identity(),algorithm_asset_id:props.identity.algorithm_asset_id,image_ids:ids,
      },expected,ids.length,controller.signal);
      if(controller.signal.aborted)return;
      summary.value=result;
      emit('confirm',{ids,reference:'',count:ids.length,summary:result,revision:expected});
      return;
    }
    refreshFrozenSources();
    if(props.allowedReference||props.allowedIds){
      const membership=await allowed([...selected.value]);
      if([...selected.value].some(id=>!membership.has(id)))throw new Error('增强原图已不在训练选择范围，请重新选择');
    }
    const baseIdentity={...props.identity,role:props.role};
    const grouped=explicitByKind();
    const explicitKinds=Object.keys(grouped).filter(kind=>grouped[kind].length);
    const singleCurrent=frozenEntries.value.length===1
      &&frozenEntries.value[0][0]===source.value
      &&explicitKinds.length===0
      &&frozenEntries.value[0][1].reference===reference.value;
    const bothFrozen=independentTest.value&&!!props.trainScope?.reference&&!!reference.value;
    const multiSource=bothFrozen||(props.selectionPurpose==='model_evaluation'
      ? (frozenEntries.value.length>0||explicitKinds.length>0)
      : (!singleCurrent&&(frozenEntries.value.length>0||explicitKinds.length>1
        ||(explicitKinds.length===1&&explicitKinds[0]!==source.value))));
    if(multiSource){
      const sourceStates=frozenEntries.value.map(([kind])=>({kind,journal:readFrozenEdit(sessionStorage,journalKeyFor(kind))}));
      const testReference=bothFrozen&&!sourceStates.some(row=>row.journal)?reference.value:'';
      const stableScope:any={...baseIdentity,
        sources:sourceStates.filter(row=>row.journal).map(({kind,journal})=>({kind,parent_ref:journal!.parent.selection_ref,excluded:[...journal!.excluded].sort()})),
        ...(testReference?{testReference}:{}),
        explicit:Object.fromEntries(explicitKinds.map(kind=>[kind,grouped[kind]])),
        revisions:revision.value,
        ...(props.selectionPurpose==='model_evaluation'?{
          selection_purpose:'model_evaluation',
          evaluation_model_version_ids:[...(props.evaluationModelVersionIds||[])],
        }:{}),
      };
      if(props.role==='test'&&props.selectionPurpose!=='model_evaluation')stableScope.train=props.trainScope?.reference?{reference:props.trainScope.reference}:{ids:[...(props.trainScope?.ids||[])].sort()};
      const stableKey=JSON.stringify(stableScope);
      const journal=readUnionJournal();
      let combined=journal?.receipt&&(journal.stableKey===stableKey||journal.acceptedKey===stableKey)?journal.receipt:null;
      if(!combined){
        const sourceRefs:{kind:string;selection_ref?:string;image_ids?:string[]}[]=[];
        for(const {kind,journal:sourceJournal} of sourceStates){
          if(!sourceJournal)continue;
          const sourceIdentity={...props.identity,role:props.role,...(kind!=='ordinary'?{negative_pool_only:true,negative_pool_scope:kind}:{})};
          const receipt=await confirmFrozenEdit(sourceJournal,sourceIdentity,{
            requestId:trainingSelectionRequestId,
            write:value=>{sessionStorage.setItem(journalKeyFor(kind),JSON.stringify(value));if(kind===source.value){edit.value=value;count.value=value.parent.count-value.excluded.length;}},
            parentExpired:kind===source.value?parentExpired.value:false,
            derive:body=>request(base+'/selection-derive',{method:'POST',signal:controller.signal,body:JSON.stringify(body)}),
          });
          if(controller.signal.aborted)return;
          const excluded=new Set(sourceJournal.excluded);
          const supplements=(grouped[kind]||[]).filter(id=>!excluded.has(id));
          sourceRefs.push({kind,selection_ref:receipt.selection_ref,...(supplements.length?{image_ids:supplements}:{})});
        }
        for(const kind of explicitKinds){
          if((testReference&&kind==='ordinary')||sourceStates.some(row=>row.kind===kind&&row.journal))continue;
          sourceRefs.push({kind,image_ids:grouped[kind]});
        }
        if(testReference)sourceRefs.push({kind:'ordinary',selection_ref:testReference});
        const scope:any={...baseIdentity,role:props.role,source_refs:sourceRefs,expected_revisions:revision.value};
        if(props.selectionPurpose==='model_evaluation'){
          scope.selection_purpose='model_evaluation';
          scope.evaluation_model_version_ids=[...(props.evaluationModelVersionIds||[])];
        }
        if(props.role==='test'&&props.selectionPurpose!=='model_evaluation'){
          if(props.trainScope?.reference)scope.train_selection_ref=props.trainScope.reference;
          else scope.train_image_ids=[...(props.trainScope?.ids||[])];
        }
        const key=JSON.stringify(scope);
        const id=journal?.stableKey===stableKey&&journal.id?journal.id:trainingSelectionRequestId();
        writeUnionJournal({stableKey,key,id,receipt:null});
        combined=await request<any>(base+'/selection-union',{method:'POST',signal:controller.signal,body:JSON.stringify({...scope,request_id:id})});
        if(controller.signal.aborted)return;
        const acceptedKey=testReference?JSON.stringify({...stableScope,testReference:combined.selection_ref}):undefined;
        writeUnionJournal({stableKey,acceptedKey,key,id,receipt:combined});
      }
      const expected=revision.value;
      if(props.selectionPurpose==='model_evaluation'){
        const receiptSummary={evaluation_ready:true,count:combined.count,sources:combined.sources,
          requested_count:combined.requested_count,deduplicated_count:combined.deduplicated_count};
        summary.value=receiptSummary;
        emit('confirm',{ids:[],reference:combined.selection_ref,count:combined.count,
          summary:receiptSummary,revision:expected});
        return;
      }
      const result=await verifyTrainingSelection(props.projectId,{
        ...identity(),algorithm_asset_id:props.identity.algorithm_asset_id,
        ...(props.role==='test'?{test_selection_ref:combined.selection_ref}:{train_selection_ref:combined.selection_ref}),
      },expected,combined.count,controller.signal);
      if(controller.signal.aborted)return;
      summary.value={...result,sources:combined.sources,requested_count:combined.requested_count,deduplicated_count:combined.deduplicated_count};
      emit('confirm',{ids:[],reference:combined.selection_ref,count:combined.count,summary:summary.value,revision:expected});
      return;
    }
    if(!count.value&&!props.poolOnly&&!props.positiveOnly)throw new Error('请选择素材');
    let finalRef=reference.value;
    let finalCount=count.value;
    if(edit.value){
      const receipt=await confirmFrozenEdit(edit.value,identity(),{
        requestId:trainingSelectionRequestId,write:saveEdit,parentExpired:parentExpired.value,
        derive:body=>request(base+'/selection-derive',{method:'POST',signal:controller.signal,body:JSON.stringify(body)}),
      });
      if(controller.signal.aborted)return;
      finalRef=receipt.selection_ref;
      finalCount=receipt.count;
    }
    const expected=edit.value?.revision||revision.value;
    if(props.poolOnly||!finalCount){
      // Applying the pool selection also requires the creation page to merge it.
      // Keep the staged members until the accepted draft changes its baseline.
      if(props.poolOnly&&!finalRef)persistExplicit();
      else if(!props.poolOnly&&!props.explicitOnly)sessionStorage.removeItem(explicitStorageKey());
      emit('confirm',{ids:[...selected.value],reference:finalRef,count:finalCount,revision:expected});
      return;
    }
    if(independentTest.value){
      const conflicts=finalRef
        ? await findSelectionMembers(props.projectId,{...props.identity,role:'test',selection_ref:finalRef},
            props.trainScope?.reference?[]:props.trainScope?.ids||[],controller.signal)
        : await trainMembers([...selected.value]);
      if(conflicts.size)throw new Error('独立 Test 与训练素材不能重叠');
    }
    const result=await verifyTrainingSelection(props.projectId,{
      ...identity(),algorithm_asset_id:props.identity.algorithm_asset_id,
      ...(finalRef?(props.role==='test'?{test_selection_ref:finalRef}:{train_selection_ref:finalRef}):{image_ids:[...selected.value]}),
    },expected,finalCount,controller.signal);
    if(controller.signal.aborted)return;
    summary.value=result;
    emit('confirm',{ids:[...selected.value],reference:finalRef,count:finalCount,summary:result,revision:expected});
  });
}
if(poolScope.value)void loadCategories();
void loadProjectLabelOptions();
void load();
function onCardClick(event:MouseEvent,row:any){
 const target=event.target as Element|null;
 if(target?.closest('button,a,input,label,.el-checkbox,.media-open-button'))return;
 if(busy.value||!rowsCurrent.value||!listReady.value||filtersPending.value)return;
 toggle(row.id);
}
</script>
<template><section class="training-materials">
<el-alert v-if="error||applyError" :title="error||applyError" type="error" :closable="false"/>
<div v-if="poolScope" class="pool-context">
 <div><strong>{{sourceLabel(source)}}</strong><span>仅供 Train</span><span>训练历史筛选：{{historyPolicyLabel}}</span></div>
 <p v-if="!hasTargetLabels">选择训练标签后，可按当前目标类别核验并冻结正式负样本。</p>
</div>
<div v-if="projectLabelOptions.length||selectedLabelCodes.length" class="training-label-filter" role="group" aria-label="标签筛选">
 <div class="label-filter-head"><strong>标签筛选</strong><el-input v-model="labelSearch" size="small" clearable placeholder="搜索标签" aria-label="搜索标签"/><el-button v-if="selectedLabelCodes.length" link type="primary" size="small" :disabled="busy" @click="clearLabelFilter">清空标签</el-button><el-button v-if="filteredLabelOptions.length>16&&!labelSearch.trim()" link size="small" @click="labelsExpanded=!labelsExpanded">{{labelsExpanded?'收起':'展开全部'}}</el-button></div>
 <div class="label-chip-list" aria-label="可选标签">
  <button v-for="row in visibleLabelOptions" :key="row.code" type="button" class="label-filter-chip" :class="{selected:selectedLabelCodes.includes(row.code)}" :aria-pressed="selectedLabelCodes.includes(row.code)" :data-label="row.code" :disabled="busy&&!!applying" @click="toggleLabelCode(row.code)">{{row.name}}<small v-if="row.name!==row.code">{{row.code}}</small></button>
 </div>
 <p v-if="!projectLabelOptions.length&&selectedLabelCodes.length" class="label-filter-fallback">已选标签：{{selectedLabelCodes.join('、')}}</p>
</div>
<form @submit.prevent="applyFilters">
 <el-select v-if="poolAllowed&&!explicitOnly" :model-value="source" aria-label="素材来源" :title="sourceLabel(source)" :disabled="busy" @change="changeSource">
  <el-option v-if="!poolOnly" value="ordinary" label="普通素材"/><el-option value="project" label="公共池"/>
  <el-option v-if="source==='algorithm'" value="algorithm" label="历史算法负样本池" disabled/>
 </el-select>
 <el-input class="picker-search" v-model="filters.query" aria-label="图片名称" placeholder="搜索图片名称" :disabled="busy"/>
 <NegativeCategorySelect v-if="poolScope" v-model="filters.categories" :categories="categories" label="负样本分类" multiple placeholder="全部分类（可多选）"/>
 <el-select v-model="filters.annotationState" aria-label="标注状态" placeholder="全部标注状态"><el-option value="" label="全部标注状态"/><el-option value="annotated" label="已标注"/><el-option value="confirmed_empty" label="正式确认零框"/><el-option value="unannotated" label="未标注"/></el-select>
 <el-select v-model="filters.sort" aria-label="素材排序"><el-option value="newest" label="最近加入"/><el-option value="oldest" label="最早加入"/></el-select>
 <el-button class="workspace-action-secondary" native-type="submit" :disabled="busy">搜索</el-button>
 <el-popover trigger="click" :width="280" placement="bottom-end">
  <template #reference><el-button>更多筛选</el-button></template>
  <el-input v-model="filters.labels" aria-label="标签编码" placeholder="标签编码，逗号分隔"/>
  <el-button link :disabled="busy" @click="applyFilters">应用标签筛选</el-button>
 </el-popover>
</form>
<p class="effective-filter-line" role="status" data-testid="effective-filter-line">{{effectiveFilterSummary}}<template v-if="filtersPending"> · 编辑中的筛选待应用</template><template v-else-if="listState==='loading'"> · 正在加载</template><template v-else-if="listState==='failed'"> · 最近查询失败，旧行仅供只读参考</template><template v-else-if="!loadedReady[source]"> · 尚未成功加载</template></p>
<div class="picker-summary">
 <strong v-if="reference&&!parentExpired">已冻结 {{edit?.parent.count??count}} 张</strong>
 <strong v-else-if="frozenEntries.length&&!parentExpired">冻结合计 {{frozenSum}} 张</strong>
 <strong v-else>已选 {{selected.size}} 张</strong>
 <span v-if="reference&&edit&&!parentExpired">排除 {{edit.excluded.length}} 张</span>
 <span v-if="selected.size&&(reference||frozenEntries.length)">另选 {{selected.size}} 张</span>
 <span v-if="total!==null">匹配 {{total}} 张</span>
 <details class="picker-more" :open="parentExpired||undefined">
  <summary>{{parentExpired?'原冻结范围已过期':'范围详情'}}</summary>
  <div class="picker-details">
   <p class="scope-summary">{{scopeSummary}}</p>
   <p v-if="!poolScope">训练历史筛选：{{historyPolicyLabel}}</p>
   <p v-if="poolScope" class="train-only-note">负样本池素材仅用于 Train，不进入 Val/Test 或独立评测。负样本与普通素材使用同一策略。</p>
<div v-if="reference" class="frozen-range" aria-live="polite">
  <strong>{{parentExpired?'原冻结范围已过期':`已冻结 ${edit?.parent.count ?? count} 张`}}{{editSource&&!parentExpired?' · '+sourceLabel(editSource):''}}</strong>
  <span v-if="parentExpired&&unconfirmedEdit">已确认 {{confirmedCount}} 张；当前 {{count}} 张的排除修改尚未确认，原范围过期后无法提交。</span>
  <span v-else-if="parentExpired&&confirmedCount">已确认 {{confirmedCount}} 张，可继续使用。重新编辑请先重新冻结。</span>
  <span v-else-if="parentExpired">原范围尚未确认，过期后无法继续确认，请重新冻结。</span>
  <span v-else-if="edit">已选 {{count}} 张 · 已排除 {{edit.excluded.length}} 张</span>
  <span v-else>已确认 {{count}} 张。重新编辑请先重新冻结。</span>
  <el-button v-if="parentExpired&&unconfirmedEdit" link type="primary" :disabled="busy" @click="useConfirmedRange">改用已确认的 {{confirmedCount}} 张</el-button>
  <el-button v-if="edit?.excluded.length&&!parentExpired" link type="primary" :disabled="busy||!rowsCurrent||!membershipReady" @click="changeExclusions([])">清空排除</el-button>
</div><div v-if="frozenEntries.length>1||(frozenEntries.length===1&&frozenEntries[0][0]!==source)" class="frozen-sources" aria-live="polite">
  <strong>已冻结来源</strong>
  <span v-for="[kind,info] in frozenEntries" :key="kind">{{sourceLabel(kind)}} {{info.count}} 张<template v-if="info.excluded"> · 排除 {{info.excluded}}</template></span>
  <span>合计 {{frozenSum}} 张 · 去重以合并核验为准</span>
  <el-button link type="primary" :disabled="busy" @click="clearAllSources">清除全部来源</el-button>
</div>
 </div>
 <div class="picker-count-facts" aria-label="选材数量汇总">
  <span>匹配总数 {{ total===null?'未提供':`${total} 张` }}</span>
  <span>冻结总数 {{ frozenTotalDisplay }} 张</span>
  <span>排除数 {{ excludedDisplay }} 张</span>
  <span>最终确认数 {{ finalSelectionDisplay }}</span>
  <span>多来源去重后 {{ deduplicatedDisplay }}</span>
 </div>
</details>
</div>
<p v-if="!rowsCurrent&&rows.length" class="read-only-rows" role="status">{{loadedRowsNotice}}；当前旧行仅供只读参考，筛选待应用、加载中或加载失败时不可逐张勾选、批量选中或冻结为新范围。</p>
<div v-if="staleSelectionNeedsConfirm" class="stale-selection-confirm" role="alert">
 <p>当前筛选尚未成功加载，旧行仅供只读参考；将继续沿用此前已有选择：{{staleSelectionDescription}}。该沿用不会把旧行新勾选为当前筛选。</p>
 <el-checkbox v-model="staleSelectionAcknowledged" :disabled="busy">我确认沿用此前已有选择，不依赖当前筛选结果</el-checkbox>
</div>
<div class="actions bulk-actions">
 <el-button size="small" :disabled="busy||!rowsCurrent||!!reference" @click="selectPage">选择本页</el-button>
 <el-button size="small" v-if="!explicitOnly" :disabled="busy||!rowsCurrent||filtersPending||!!selected.size||(!!poolScope&&!hasTargetLabels)" @click="freeze">{{poolScope?'冻结筛选中的正式负样本':'冻结全部筛选结果'}}</el-button>
 <el-button size="small" :disabled="busy" @click="clearSelection">清除选择</el-button>
 <el-button size="small" v-if="selected.size&&!reference" :disabled="busy" @click="selectedPanel=true">查看已选 {{selected.size}}</el-button>
 <el-button size="small" v-if="reference&&membershipReady" :disabled="busy" @click="selectedPanel=true">查看本页冻结成员</el-button>
 <span v-if="filtersPending" role="status">筛选已修改，搜索后生效</span>
 <span v-else-if="!listReady&&!busy&&rows.length" role="status">以下为上次读取结果，搜索成功后可继续选材</span>
</div>
<div v-if="poolScope" v-loading="busy" class="training-pool-gallery material-pool-gallery" aria-label="负样本图库">
 <article v-for="row in rows" :key="row.id" :class="{chosen:isSelected(row.id)}">
  <MaterialPreview :image="row" :project-id="projectId" framed/>
  <el-checkbox :title="row.filename||row.id" :aria-label="`选择 ${row.filename||row.id}`" :model-value="isSelected(row.id)"
    :disabled="busy||!rowsCurrent||(reference?(!edit||!membershipReady||!members.includes(row.id)):row.selectable===false)" @change="toggle(row.id)">{{row.filename||row.id}}</el-checkbox>
  <div class="training-pool-facts">
   <el-tag size="small" type="info" effect="plain">{{roleLabels[row.sample_role]||'资格待核验'}}</el-tag>
   <span>{{annotationLabels[row.annotation_state]||'标注状态待核验'}}<template v-if="row.annotation_state!=='confirmed_empty'||row.box_count!==0"> · {{row.box_count ?? '—'}} 框</template></span>
  </div>
  <small v-if="row.sample_role_issue_type">{{row.sample_role_issue_type}}</small>
  <small v-if="row.training_usage?.excluded" class="history-block">当前范围受训练历史限制</small>
  <small v-else-if="row.training_usage?.state!=='unknown'&&row.training_usage?.training_task_count!=null">本算法已使用 {{row.training_usage.training_task_count}} 次<template v-if="row.training_usage.possible_training_task_count>0"> · 可能使用 {{row.training_usage.possible_training_task_count}} 次</template></small>
  
 </article>
 <el-empty v-if="!rows.length&&!busy" :description="error?'素材加载失败，请重试':'当前筛选条件下没有素材'"/>
</div>
<div v-else-if="useMaterialCards" v-loading="busy" class="training-material-gallery el-table__body-wrapper" aria-label="训练素材卡片">
 <article v-for="row in rows" :key="row.id" class="material-pick-card el-table__row" :class="{chosen:isSelected(row.id),disabled:row.selectable===false}" @click="onCardClick($event,row)">
  <div class="material-card-media"><MaterialPreview :image="row" :project-id="projectId" framed openable :show-boxes="false" @open="previewRow=row"/></div>
  <div class="material-card-title"><el-checkbox :aria-label="`选择 ${row.filename||row.id}`" :model-value="isSelected(row.id)" :disabled="busy||!rowsCurrent||(reference?(!edit||!membershipReady||!members.includes(row.id)):row.selectable===false)" @change="toggle(row.id)"/><strong :title="row.filename||row.id">{{row.filename||row.id}}</strong></div>
  <div class="material-card-tags"><el-tag size="small" type="info" effect="plain">{{annotationLabels[row.annotation_state]||row.annotation_state||'标注待核验'}}</el-tag><span v-if="row.annotation_state!=='confirmed_empty'||row.box_count!==0">{{row.box_count ?? '—' }} 框</span><el-tag v-if="row.sample_role" size="small" effect="plain">{{roleLabels[row.sample_role]||row.sample_role}}</el-tag><el-tag v-if="isSelected(row.id)" size="small" type="success" effect="plain">已选</el-tag><span v-if="(row.labels||[]).length" class="material-card-labels">标签：{{ (row.labels||[]).slice(0,4).map(labelDisplay).join('、') }}{{ (row.labels||[]).length>4?'…':'' }}</span></div>
  <small v-if="row.testReason" class="history-block">{{row.testReason}}</small>
  <small v-else-if="row.selectable===false" class="history-block">{{row.training_usage?.excluded?'当前范围受训练历史限制':'当前素材不符合本次训练资格'}}</small>
  <small v-else-if="row.training_usage?.training_task_count!=null&&row.training_usage?.state!=='unknown'">本算法已使用 {{row.training_usage.training_task_count}} 次<template v-if="row.training_usage.possible_training_task_count>0"> · 可能使用 {{row.training_usage.possible_training_task_count}} 次</template></small>
  <small v-else class="history-block">历史证据待核验</small>
 </article>
 <el-empty v-if="!rows.length&&!busy" :description="error?'素材加载失败，请重试':'当前筛选条件下没有素材'"/>
</div>
<el-table v-else :data="rows" v-loading="busy" size="small" max-height="480" :empty-text="busy ? '正在加载素材' : error ? '素材加载失败，请重试' : '当前筛选条件下没有素材'"><el-table-column label="选择" width="70"><template #default="{row}"><el-checkbox :aria-label="`选择 ${row.filename||row.id}`" :model-value="isSelected(row.id)" :disabled="busy||!rowsCurrent||(reference?(!edit||!membershipReady||!members.includes(row.id)):row.selectable===false)" @change="toggle(row.id)"/></template></el-table-column><el-table-column label="预览" width="110"><template #default="{row}"><img v-if="row.thumbnail_url" :src="row.thumbnail_url" loading="lazy" :alt="row.filename||row.name" style="width:80px;height:60px;object-fit:contain"/></template></el-table-column><el-table-column label="素材" prop="filename" min-width="160" show-overflow-tooltip/><el-table-column label="正式标注"><template #default="{row}">{{annotationLabels[row.annotation_state]||row.annotation_state||'待核验'}}</template></el-table-column><el-table-column label="标注框" prop="box_count"/><el-table-column label="正式角色"><template #default="{row}">{{roleLabels[row.sample_role]||row.sample_role||'待核验'}}</template></el-table-column><el-table-column label="训练历史" min-width="140"><template #default="{row}"><template v-if="row.training_usage && row.training_usage.state!=='unknown' && row.training_usage.training_task_count != null">本算法已使用 {{row.training_usage.training_task_count}} 次<span v-if="row.training_usage.possible_training_task_count != null && row.training_usage.possible_training_task_count > 0"> · 可能使用 {{row.training_usage.possible_training_task_count}} 次</span></template><span v-else>历史证据待核验</span><small v-if="row.testReason||row.training_usage?.excluded" class="history-block">{{row.testReason||'当前范围受训练历史限制'}}</small></template></el-table-column></el-table><footer><nav class="picker-pagination" aria-label="素材分页"><el-button :disabled="busy||!canPageLoadedScope||displayPage<=1" @click="page=displayPage-1;load()">上一页</el-button><span>第 {{displayPage}} 页<template v-if="listState==='failed'">（上次成功页）</template></span><el-button :disabled="busy||!canPageLoadedScope||!hasNext" @click="page=displayPage+1;load()">下一页</el-button></nav><el-button :disabled="localBusy" @click="emit('cancel')">取消</el-button><el-button type="primary" :loading="applying" :disabled="busy||!staleSelectionReady||(!count&&!frozenEntries.length&&!poolOnly&&!positiveOnly&&!explicitOnly)" @click="confirm">{{confirmLabel}}</el-button></footer> <el-dialog v-model="selectedPanel"  :title="reference?'本页冻结成员':'已选素材'" width="min(680px,95vw)" append-to-body>
  <el-table v-if="reference" :data="rows.filter(row=>members.includes(row.id))" row-key="id" size="small" max-height="360" empty-text="当前页没有冻结成员">
   <el-table-column prop="filename" label="素材" min-width="220" show-overflow-tooltip/>
   <el-table-column label="状态" width="120"><template #default="{row}">{{edit?.excluded.includes(row.id)?'已排除':'在冻结范围'}}</template></el-table-column>
  </el-table>
  <p v-else-if="!selected.size" class="selected-empty">尚未选择素材。</p>
  <template v-else>
   <p class="selected-summary">共 {{selected.size}} 张<template v-if="unknownSelectedCount">，其中 {{unknownSelectedCount}} 张不在当前页，按素材 ID 展示并可移除</template>。</p>
   <el-table :data="selectedRows" row-key="id" size="small" max-height="360" empty-text="尚未选择素材">
    <el-table-column label="素材" min-width="220"><template #default="{row}">{{row.filename||row.id}}</template></el-table-column>
    <el-table-column label="来源" width="150"><template #default="{row}">{{sourceLabel(row.source)}}</template></el-table-column>
    <el-table-column label="操作" width="90"><template #default="{row}"><el-button link type="danger" :disabled="busy||!!reference||!rowsCurrent" @click="toggle(row.id)">移除</el-button></template></el-table-column>
   </el-table>
  </template>
  <template #footer><el-button @click="selectedPanel=false">关闭</el-button></template>
 </el-dialog>
 <el-dialog :model-value="!!replacementPrompt" title="替换已冻结的选材范围" width="min(600px,95vw)" append-to-body :close-on-click-modal="false" @close="cancelReplacement">
  <p>{{replacementPromptDetails}}</p>
  <template #footer><el-button :disabled="busy" @click="cancelReplacement">保留原范围</el-button><el-button type="primary" :loading="busy" :disabled="busy" @click="confirmReplacement">确认替换并重新冻结</el-button></template>
 </el-dialog>
 <el-dialog :model-value="!!previewRow" title="查看素材" width="min(960px,94vw)" append-to-body @update:model-value="(value:boolean)=>{if(!value)previewRow=null}">
  <MaterialPreview v-if="previewRow" :image="previewRow" :project-id="projectId" full/>
 </el-dialog>
</section></template>
<style scoped>
.training-materials { min-width:0; }
.history-block{display:block;color:var(--el-color-warning-dark-2)}
.train-only-note,.selected-summary,.selected-empty{font-size:13px;color:var(--ui-text-secondary)}
.pool-context{display:flex;align-items:center;justify-content:space-between;gap:4px 16px;flex-wrap:wrap;margin-bottom:10px}
.pool-context>div{display:flex;align-items:baseline;gap:4px 12px;flex-wrap:wrap}
.pool-context strong{color:var(--ui-text);font-size:15px}
.pool-context span,.pool-context p{margin:0;color:var(--ui-text-secondary);font-size:13px}
.picker-summary{display:flex;align-items:center;flex-wrap:wrap;gap:8px 12px;font-size:13px}
.picker-summary>span{color:var(--ui-text-secondary)}
.effective-filter-line{margin:0 0 6px;font-size:13px;color:var(--ui-text-secondary);line-height:1.6}
.picker-count-facts{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 16px;margin:6px 0;font-size:12px;color:var(--ui-text-secondary);font-variant-numeric:tabular-nums}
.picker-count-facts span{white-space:nowrap}
.read-only-rows{margin:6px 0;padding:8px 10px;border:1px solid var(--el-color-warning-light-5);border-radius:var(--ui-radius-control);background:var(--el-color-warning-light-9);font-size:13px;line-height:1.55;overflow-wrap:anywhere;color:var(--el-color-warning-dark-2)}
.stale-selection-confirm{margin:8px 0;padding:8px 10px;border:1px solid var(--el-color-warning-light-5);border-radius:var(--ui-radius-control);background:var(--el-color-warning-light-9);color:var(--el-color-warning-dark-2);font-size:13px;line-height:1.55;overflow-wrap:anywhere}
.stale-selection-confirm p{margin:0 0 6px;line-height:1.6;overflow-wrap:anywhere}
.picker-more,.picker-range-details{color:var(--ui-text-secondary);font-size:13px}
.picker-more summary,.picker-range-details summary{cursor:pointer;white-space:nowrap}
.picker-pagination{margin-right:auto;display:flex;gap:8px;align-items:center;font-size:13px;white-space:nowrap}
.picker-details{padding:8px 0}
.picker-details p{margin-block:4px}
.scope-summary{margin:0;font-size:13px;line-height:1.6;color:var(--ui-text-secondary)}
form,.actions,footer{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.training-materials form{padding:10px;margin:0 0 10px;border:1px solid var(--ui-border);border-radius:var(--ui-radius-control);background:var(--workspace-surface)}
form>.picker-search{flex:1 1 150px;min-width:min(140px,100%);width:auto}
form>.el-select,form>.negative-category-select{width:150px;max-width:100%}
.training-materials .actions{margin:8px 0}
.bulk-actions span{color:var(--ui-text-secondary);font-size:13px}
.training-materials :deep(.el-button + .el-button) { margin-left:0; }
.training-materials :deep(.el-table th.el-table__cell) { background:var(--el-fill-color-light); }
.training-materials :deep(.el-table .cell) { line-height:1.5; overflow-wrap:anywhere; }
.frozen-range { display:flex; gap:var(--ui-space-2) var(--ui-space-4); align-items:baseline; flex-wrap:wrap; padding:var(--ui-space-3); border:1px solid var(--ui-border-soft); border-radius:var(--ui-radius-control); background:var(--ui-field-bg); font-variant-numeric:tabular-nums; }
.frozen-sources { display:flex; gap:var(--ui-space-2) var(--ui-space-4); align-items:center; flex-wrap:wrap; margin-top:var(--ui-space-2); padding:var(--ui-space-3); border:1px dashed var(--workspace-line); border-radius:var(--ui-radius-control); background:var(--el-fill-color-lighter); font-size:13px; }
.training-materials footer{position:sticky;bottom:-16px;z-index:2;justify-content:flex-end;padding:10px 0 0;margin-top:10px;border-top:1px solid var(--ui-border);background:var(--ui-surface)}
.training-pool-gallery{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,175px),1fr));gap:10px;max-height:min(52vh,480px);overflow:auto;padding:3px;--media-frame:16 / 9}
.training-pool-gallery article{min-width:0;padding:8px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-control);background:var(--ui-surface);transition:border-color var(--ui-motion-fast) var(--ui-ease),box-shadow var(--ui-motion-fast) var(--ui-ease)}
.training-pool-gallery article:not(.chosen):hover{border-color:var(--ui-control-hover-border)}
.training-pool-gallery article.chosen { border-color:var(--ui-primary); background:var(--workspace-surface); box-shadow:0 0 0 1px var(--ui-primary); }
.training-pool-gallery :deep(.el-checkbox) { max-width:100%; height:auto; min-height:32px; white-space:normal; }
.training-pool-gallery :deep(.el-checkbox__label) { min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap; }
.training-pool-facts { display:flex; flex-wrap:wrap; align-items:center; gap:6px; }
.training-pool-facts span,.training-pool-gallery small { font-size:12px; overflow-wrap:anywhere; }
.training-pool-gallery .el-empty { grid-column:1/-1; }
@media(max-width:600px){
 form>.picker-search{flex-basis:100%}
 form>.el-select,form>.negative-category-select{flex:1 1 min(140px,100%);min-width:0}
 .training-pool-gallery{grid-template-columns:repeat(auto-fill,minmax(min(100%,140px),1fr));max-height:50vh}
 .picker-pagination{flex-basis:100%}
}
.training-label-filter{display:grid;gap:8px;padding:10px;margin:0 0 10px;border:1px solid var(--ui-border);border-radius:var(--ui-radius-control);background:var(--workspace-surface)}
.label-filter-head{display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px}
.label-filter-head strong{font-size:13px}
.label-filter-head :deep(.el-input){width:min(220px,100%)}
.label-chip-list{display:flex;flex-wrap:wrap;gap:6px}
.label-filter-chip{display:inline-flex;align-items:center;gap:4px;min-height:28px;padding:3px 10px;border:1px solid var(--ui-border);border-radius:14px;background:var(--ui-surface);color:var(--ui-text-secondary);font:inherit;font-size:12px;cursor:pointer}
.label-filter-chip small{font-size:10px;color:var(--workspace-muted)}
.label-filter-chip:hover:enabled{border-color:var(--ui-control-hover-border);background:var(--ui-action-neutral-hover)}
.label-filter-chip.selected{border-color:var(--ui-primary);background:var(--ui-primary-soft);color:var(--ui-primary-strong);font-weight:600}
.label-filter-chip:focus-visible{outline:2px solid var(--ui-focus);outline-offset:2px}
.label-filter-chip:disabled{cursor:default;opacity:.65}
.label-filter-fallback{margin:0;font-size:12px;color:var(--workspace-muted)}
.training-material-gallery{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,170px),1fr));gap:10px;max-height:min(52vh,480px);overflow:auto;padding:3px;--media-frame:4 / 3}
.material-pick-card{display:grid;gap:6px;align-content:start;min-width:0;padding:8px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-control);background:var(--ui-surface);cursor:pointer;transition:border-color var(--ui-motion-fast) var(--ui-ease),box-shadow var(--ui-motion-fast) var(--ui-ease)}
.material-pick-card:not(.chosen):hover{border-color:var(--ui-control-hover-border)}
.material-pick-card.chosen{border-color:var(--ui-primary);background:var(--workspace-surface);box-shadow:0 0 0 1px var(--ui-primary)}
.material-pick-card.disabled{cursor:default;opacity:.78}
.material-card-media{min-width:0}
.material-card-title{display:flex;align-items:center;gap:4px;min-width:0}
.material-card-title strong{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13px}
.material-card-tags{display:flex;flex-wrap:wrap;align-items:center;gap:4px;font-size:11px;color:var(--ui-text-secondary)}
.material-pick-card small{font-size:11px;line-height:1.45;overflow-wrap:anywhere}
.material-pick-card .el-empty{grid-column:1/-1}
</style>
