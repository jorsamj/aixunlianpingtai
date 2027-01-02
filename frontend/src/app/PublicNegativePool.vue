<script setup lang="ts">
import {readSnapshot,refreshReadSnapshot,type ReadSnapshot} from './workspace-read-cache';
import NegativeCategorySelect from '../components/NegativeCategorySelect.vue';
import {ElMessageBox} from 'element-plus';
import {computed,onBeforeUnmount,ref,watch} from 'vue';
import {useRoute,useRouter} from 'vue-router';
import {materialsApi} from '../api/materials';
import {readWorkspaceSession,useWorkspace,workspaceActorKey} from './main';
import MaterialPreview from '../components/MaterialPreview.vue';
import MaterialDeleteDialog from '../components/MaterialDeleteDialog.vue';
import {useMaterialDelete} from '../composables/useMaterialDelete';
import NegativePoolCategories from './NegativePoolCategories.vue';
import type {MaterialRow} from '../types/materials';
import {request} from './http';
import {clearPoolTransfer,confirmMaterialSelection,readMaterialSelection,readPoolTransfer,saveMaterialSelection} from './material-selection';

type Category={id:string;name:string;enabled:boolean;material_count?:number};
type PoolRow=MaterialRow&{negative_pool?:{categories?:Category[];review_status?:string;joined_at?:string;qualification?:string}};
type Packet={operation_kind:'negative_pool.members.v2';operation_id:string;expected_revision:string;action:'add'|'remove'|'set';image_ids:string[];category_ids:string[];categories_only:boolean;clear_annotations?:boolean;annotation_versions?:Record<string,number>};
type Receipt={project_id:string;operation_id:string;operation_kind:string;action:string;affected:number;negative_pool_revision:string;gt_conversion_status?:'pending'|'completed';cleared_annotations?:number};
type AnnotationConflict={image_id:string;version:number;box_count:number};
type RestoreItem=AnnotationConflict&{content_digest:string;source_content_sha256:string;annotation_state:string};
type RestorePacket={image_ids:string[];expected_revision:string;items:RestoreItem[];operation_id:string;confirmed:true};
type RestoreReadback={image_id:string;version:number;source_content_sha256:string;pending:boolean};
type FilteredRemovalPlan={project_id:string;plan_id:string;confirmation_credential:string;selection_digest:string;
 selected_count:number;negative_pool_revision:string;expires_at:string;restoreItems?:RestoreItem[]};
type FilteredRemovalResult={project_id:string;plan_id:string;selection_digest:string;state:'COMPLETED'|'UNCONFIRMED';removed:number|null};
type FilteredRestoreResult=Pick<FilteredRemovalResult,'project_id'|'plan_id'|'selection_digest'>&
 ({state:'COMPLETED';restored:{image_id:string;version:number}[]}|{state:'READBACK';items:RestoreReadback[]});
const {projectId}=defineProps<{projectId:string}>();
const project=encodeURIComponent(projectId),workspace=useWorkspace(),actorKey=workspace.actorKey;
const route=useRoute(),router=useRouter();
let searchTimer:number|undefined;
function schedulePoolSearch(){
 window.clearTimeout(searchTimer);
 searchTimer=window.setTimeout(()=>void browse(),300);
}
onBeforeUnmount(()=>window.clearTimeout(searchTimer));
const hasMaterialParam=route.query.material_id!==undefined;
const requestedSingle=typeof route.query.material_id==='string'&&route.query.material_id.trim()?route.query.material_id.trim():'';
const hasTransferParam=route.query.pool_transfer!==undefined;
const requestedTransfer=typeof route.query.pool_transfer==='string'?route.query.pool_transfer.trim():'';
const conflictingMaterialParams=hasMaterialParam&&hasTransferParam;
const singleMaterial=conflictingMaterialParams?'':requestedSingle;
const activeTransferId=!conflictingMaterialParams&&hasTransferParam?requestedTransfer:'';
let presetMaterialSelection:{ids:string[];revision:number}|undefined;
let presetSelectionProblem='';
if(conflictingMaterialParams){
 presetSelectionProblem='单张素材与批量转入参数不能同时使用，请返回素材库重新选择。';
}else if(hasTransferParam){
 try{
  if(!activeTransferId||!actorKey)presetSelectionProblem='原批量转入快照无法确认当前账号和范围，请返回素材库重新选择。';
  else{
   const snapshot=readPoolTransfer(actorKey,projectId,activeTransferId);
   if(snapshot)presetMaterialSelection={ids:[...snapshot.ids],revision:snapshot.revision};
   else presetSelectionProblem='原批量转入快照不存在、无效或已被另一次选择取代，请返回素材库重新选择。';
  }
 }catch{presetSelectionProblem='原批量转入快照无法读取，请返回素材库重新选择。'}
}
let bulkSelectionOrigin=presetMaterialSelection?{ids:[...presetMaterialSelection.ids],revision:presetMaterialSelection.revision}:undefined;
let initialSelectionPending=Boolean(singleMaterial||presetMaterialSelection);
const initialSelected=[...new Set(singleMaterial?[singleMaterial]:presetMaterialSelection?.ids||[])];
const base=`/api/v61/projects/${project}/negative-pool`;
const key=actorKey?'public-negative-pool:v2:'+JSON.stringify([actorKey,projectId]):'';
const selectionKey=key?key+':member-selection':'';
const restoreKey=key?key+':restore-pending':'';
const restoreBase=base+'/annotations/restore-pending';
const filteredRemovalKey=key?key+':filtered-removal':'';
const filteredRemovalBase=base+'/members/filtered-removal';
const filteredRestoreBase=base+'/annotations/filtered-restore';
const controller=new AbortController();
onBeforeUnmount(()=>controller.abort());
const materialReader=materialsApi({projectId,get:request,signal:controller.signal,memory:{}});
const previewRow=ref<PoolRow|null>(null),detail=ref<Awaited<ReturnType<typeof materialReader.detail>>|null>(null);
const previewError=ref('');
let previewEpoch=0;
function closePreview(){previewEpoch++;previewRow.value=null;detail.value=null;previewError.value=''}
async function openPreview(row:PoolRow){
 const epoch=++previewEpoch;
 previewRow.value=row;detail.value=null;previewError.value='';
 try{
  const value=await materialReader.detail(row.id,controller.signal);
  if(epoch===previewEpoch&&!controller.signal.aborted)detail.value=value;
 }catch(cause){if(epoch===previewEpoch&&!controller.signal.aborted)previewError.value=(cause as Error).message}
}
const categories=ref<Category[]>([]),rows=ref<PoolRow[]>([]),selected=ref<string[]>(initialSelected),assigned=ref<string[]>([]);
const selectedPanel=ref(false),selectedRows=ref(new Map<string,PoolRow>());
const transferBlocked=ref(false);
const page=ref(1),pageSize=ref(48),total=ref(0),hasNext=ref(false),loaded=ref(false),revision=ref('0'),query=ref(''),categoryIds=ref<string[]>([]),uncategorized=ref(false),review=ref(''),catalog=ref(Boolean(initialSelected.length));
const categoryBusy=ref(false),categoryManaging=ref(false),categoryError=ref(''),busy=ref(false),error=ref(''),message=ref(''),pending=ref<Packet|null>(null);
const categoryRevision=ref('');
const confirmation=ref<Packet['action']|null>(null);
const restoreOpen=ref(false),restoreChecked=ref(false),restoreCheckedCurrent=ref(false);
const restorePlan=ref<{signature:string;ids:string[];items:RestoreItem[];alreadyPending:number}|null>(null);
const restorePending=ref<RestorePacket|null>(null);
const filteredRemovalOpen=ref(false),excludeSelected=ref(false),filteredChecked=ref(false);
const filteredPlan=ref<FilteredRemovalPlan|null>(null),filteredPending=ref<FilteredRemovalPlan|null>(null);
const filteredScopeSignature=ref('');
const filteredAction=ref<'remove'|'delete'|'restore'>('remove');
const filteredTitle=computed(()=>({remove:'按筛选移出公共池',delete:'按筛选删除素材',restore:'按筛选恢复待标注'})[filteredAction.value]);
const restoreIdentity=()=>JSON.stringify([catalog.value,revision.value,selected.value,currentFilter()]);
const preflight=ref<{signature:string;items:AnnotationConflict[]}|null>(null);
const preflighting=ref(false),preflightError=ref(''),clearConfirmed=ref(false);
let preflightEpoch=0;
const gtPending=ref(false),journalIssue=ref('');
const visibleNames=computed(()=>rows.value.filter(row=>selected.value.includes(row.id)).map(row=>row.filename));
const reviewRows=computed(()=>selected.value.map(id=>selectedRows.value.get(id)||{id,filename:id}));
watch([rows,selected],([pageRows,ids])=>{
 const known=new Map(pageRows.map(row=>[row.id,row]));
 selectedRows.value=new Map(ids.flatMap(id=>{
  const row=known.get(id)||selectedRows.value.get(id);
  return row?[[id,row]]:[];
 }));
});
const totalPages=ref(1);
const pageCurrent=ref(false);
const loadedFromCache=ref(false);
const selectionNote=ref(presetSelectionProblem);
const applied=ref<{query:string;categoryIds:string[];uncategorized:boolean;review:string}>({query:'',categoryIds:[],uncategorized:false,review:''});
function filterIdentity(filter:{query:string;categoryIds:string[];uncategorized:boolean;review:string}){
 return JSON.stringify([filter.query,[...filter.categoryIds].sort(),filter.uncategorized,filter.review]);
}
const currentFilter=()=>filterIdentity(applied.value);
const categoryName=(id:string)=>categories.value.find(row=>row.id===id)?.name||id;
let selectionScope:{filter:string;revision:string}|undefined;
watch(selected,ids=>{
 if(!selectionKey||catalog.value||!pageCurrent.value||!selectionScope?.revision)return;
 try{
  const storageKey=selectionKey+':'+selectionScope.filter;
  if(ids.length)sessionStorage.setItem(storageKey,JSON.stringify({revision:selectionScope.revision,ids}));
  else sessionStorage.removeItem(storageKey);
 }catch{selectionNote.value='此浏览器无法保留刷新前的选择。'}
});
const poolDeletion=useMaterialDelete({enabled:()=>!!actorKey&&workspace.actorKey===actorKey,projectId:()=>projectId,actorKey:()=>actorKey,
 onSettled:async result=>{
  if(controller.signal.aborted||workspace.actorKey!==actorKey)return;
  const deleted=new Set(result.deletedIds);
  selected.value=selected.value.filter(id=>!deleted.has(id));
  await browse(1);
 }});
const hasPoolActionPending=computed(()=>!!pending.value||!!restorePending.value||!!filteredPending.value||!!journalIssue.value||
 poolDeletion.pending.value||poolDeletion.state.busy||poolDeletion.state.dialog);
const canChangeMembers=computed(()=>pageCurrent.value&&!busy.value&&!hasPoolActionPending.value&&!transferBlocked.value&&selected.value.length>0);
const canPreviewFilteredRemoval=computed(()=>!catalog.value&&pageCurrent.value&&!busy.value&&!hasPoolActionPending.value&&
 !!(applied.value.query||applied.value.categoryIds.length||applied.value.uncategorized||applied.value.review));
const transferIdentity=()=>JSON.stringify([catalog.value,revision.value,selected.value,assigned.value]);
const canConfirm=computed(()=>canChangeMembers.value&&(confirmation.value!=='add'||(
  preflight.value?.signature===transferIdentity()&&(!preflight.value.items.length||clearConfirmed.value)
)));
try{
 if(key){
  pending.value=JSON.parse(sessionStorage.getItem(key)||'null');
  restorePending.value=JSON.parse(sessionStorage.getItem(restoreKey)||'null');
  if(restorePending.value&&!Array.isArray(restorePending.value.items))throw new Error('invalid correction journal');
  filteredPending.value=JSON.parse(sessionStorage.getItem(filteredRemovalKey)||'null');
  if(filteredPending.value&&!validFilteredPlan(filteredPending.value))throw new Error('invalid filtered removal journal');
  if(sessionStorage.getItem('public-negative-pool:'+JSON.stringify([workspace.username,projectId]))!==null)
   journalIssue.value='检测到无法确认账号的旧公共池回执，请先核对原操作。';
 }
}catch{journalIssue.value='公共池回执记录不可读取，请先核对原操作。'}
watch(categoryIds,ids=>{if(ids.length)uncategorized.value=false;});
let browseController:AbortController|null=null,browseSeq=0;
async function run(action:()=>Promise<void>){
 if(busy.value)return;
 busy.value=true;error.value='';message.value='';
 try{await action()}catch(cause){if(!controller.signal.aborted)error.value=(cause as Error).message}
 finally{busy.value=false}
}
async function fetchCategories(signal:AbortSignal=controller.signal,force=false){
 categoryBusy.value=true;
 try{
  const snapshot:ReadSnapshot={projectId,group:'negative-pool',identity:'categories-catalog',ttlMs:30_000};
  const read=(requestSignal:AbortSignal)=>request<{items?:Category[];category_revision?:string;category_operations_supported?:boolean}>(base+'/categories',{signal:requestSignal}).then(result=>{
   if(!Array.isArray(result.items))throw new Error('负样本分类响应格式无效');
   return result;
  });
  const result=force?await refreshReadSnapshot(snapshot,read,signal,{force:true}):(await readSnapshot(snapshot,read,signal)).value;
  if(signal.aborted)return;
  categories.value=result.items||[];categoryError.value='';
  categoryRevision.value=result.category_operations_supported ? result.category_revision||'' : '';
 }catch(error){
  if(!signal.aborted){
   categoryError.value=error instanceof Error?error.message:'分类读取失败';
   if((error as {httpStatus?:number}).httpStatus===403){categories.value=[];categoryRevision.value=''}
  }
  throw error;
 }finally{if(!signal.aborted)categoryBusy.value=false}
}
function clearFilter(field:'query'|'review'){
 applied.value={...applied.value,[field]:''};
 query.value=applied.value.query;review.value=applied.value.review;
 void browse(1);
}
function clearDraftCategories(){
 categoryIds.value=[];uncategorized.value=false;
}
function removeAppliedCategory(id:string){
 const next=applied.value.categoryIds.filter(value=>value!==id);
 applied.value={...applied.value,categoryIds:next};
 categoryIds.value=[...next];
 void browse(1);
}
function clearUncategorized(){
 applied.value={...applied.value,uncategorized:false};uncategorized.value=false;
 void browse(1);
}
function clearAppliedCategories(){
 applied.value={...applied.value,categoryIds:[],uncategorized:false};
 categoryIds.value=[];uncategorized.value=false;
 void browse(1);
}
type PoolPage={project_id?:string;items?:PoolRow[];total?:number;page?:number;page_size?:number;total_pages?:number;has_next?:boolean;negative_pool_revision?:string;material_revision?:number;annotation_revision?:number};
// A page read is pure: it validates the whole response and returns the truth, so
// a failed or superseded read can never partially overwrite the visible gallery.
async function readRows(signal:AbortSignal,pageNumber:number,requestedSize:number,
 filter:{query:string;categoryIds:string[];uncategorized:boolean;review:string},catalogMode:boolean){
 const q=new URLSearchParams({reader_view:'true',page:String(pageNumber),page_size:String(requestedSize),query:filter.query});
  if(!catalogMode){
   for(const category of filter.categoryIds)q.append('category_id',category);
   if(filter.uncategorized)q.set('uncategorized','true');
   if(filter.review)q.set('review_status',filter.review);
  }
 const result=await request<PoolPage>((catalogMode?`/api/v61/projects/${project}/materials`:base)+'?'+q,{signal});
 if(result.project_id!==projectId)throw new Error('素材项目不一致');
 if(!Array.isArray(result.items))throw new Error('素材列表响应格式无效');
 const serverTotal=Number(result.total);
 if(!Number.isFinite(serverTotal)||serverTotal<0)throw new Error('素材总数响应无效');
 let poolRevision=String(result.negative_pool_revision||'');
 if(!poolRevision){
  const current=await request<{project_id?:string;negative_pool_revision?:string}>(base+'?reader_view=true&page=1&page_size=1',{signal});
  if(current.project_id!==projectId)throw new Error('负样本池项目不一致');
  if(!/^\d+$/.test(String(current.negative_pool_revision||'')))throw new Error('负样本池修订号响应无效');
  poolRevision=String(current.negative_pool_revision);
 }
 if(!/^\d+$/.test(poolRevision))throw new Error('负样本池修订号响应无效');
 const selectionRevision=[result.material_revision,result.annotation_revision,poolRevision];
 const revisionKey=selectionRevision.every(value=>/^\d+$/.test(String(value)))?selectionRevision.join(':'):'';
 const size=Number(result.page_size)>0?Number(result.page_size):requestedSize;
 const serverPage=Number(result.page)>0?Number(result.page):pageNumber;
 const totalPages=Number(result.total_pages)>0?Number(result.total_pages):Math.max(1,Math.ceil(serverTotal/size));
 const next=typeof result.has_next==='boolean'?result.has_next:(Number(result.total_pages)>0?serverPage<totalPages:serverPage*size<serverTotal);
 return {items:result.items,total:serverTotal,page:serverPage,pageSize:size,totalPages,hasNext:next,revision:poolRevision,revisionKey};
}
async function loadRows(signal:AbortSignal,pageNumber=page.value,requestedSize=pageSize.value,force=false){
 const catalogMode=catalog.value;
 const filterState={query:applied.value.query,categoryIds:[...applied.value.categoryIds],uncategorized:applied.value.uncategorized,review:applied.value.review};
 const filter=filterIdentity(filterState);
 const snapshot:ReadSnapshot={projectId,group:'negative-pool',
  identity:JSON.stringify(['public-pool',filter,pageNumber,requestedSize]),ttlMs:30_000};
 const read=(requestSignal:AbortSignal)=>readRows(requestSignal,pageNumber,requestedSize,filterState,catalogMode);
 const cacheOptions={family:'public-pool',revisionOf:(value:Awaited<ReturnType<typeof readRows>>)=>value.revisionKey||value.revision};
 let hasStoredSelection=false;
 if(selectionKey&&!catalogMode)try{hasStoredSelection=sessionStorage.getItem(selectionKey+':'+filter)!==null}catch{hasStoredSelection=true}
 const requiresAuthority=force||catalogMode||initialSelectionPending||!!activeTransferId||selected.value.length>0||hasStoredSelection||!!selectionScope?.revision||confirmation.value!==null||!!pending.value||filteredRemovalOpen.value;
 let loadedResult:{value:Awaited<ReturnType<typeof readRows>>;source:'cache'|'network'};
 if(catalogMode){
  // Item-picker reads are always authoritative and never enter the ordinary pool snapshot family.
  loadedResult={value:await read(signal),source:'network'};
 }else if(requiresAuthority){
  loadedResult={value:await refreshReadSnapshot(snapshot,read,signal,{...cacheOptions,force:true}),source:'network'};
 }else{
  loadedResult=await readSnapshot(snapshot,read,signal,cacheOptions);
 }
 const value=loadedResult.value;const fromCache=loadedResult.source==='cache';
 if(signal.aborted)return;
 if(catalog.value&&initialSelectionPending){
  initialSelectionPending=false;
  if(presetMaterialSelection){
   try{
    const verifiedRevision=await confirmMaterialSelection(projectId,presetMaterialSelection.ids,signal);
    if(signal.aborted)return;
    if(verifiedRevision!==presetMaterialSelection.revision){
     transferBlocked.value=true;
     selectionNote.value='素材库目录修订已变化，原批量转入范围仍保留，但不能提交入池；请返回素材库重新选择。';
    }
   }catch(cause){
    if(signal.aborted)return;
    transferBlocked.value=true;
    selectionNote.value='原批量转入范围无法核对，仍保留但不能提交入池；请返回素材库重新选择。';
   }
  }
 }
 if(!catalog.value&&!fromCache&&(!selectionScope||selectionScope.filter!==filter||selectionScope.revision!==value.revisionKey)){
  let nextSelection:string[]=[];
  if(initialSelectionPending){
   initialSelectionPending=false;
   if(singleMaterial)nextSelection=[singleMaterial];
   else if(presetMaterialSelection){
    try{
     const verifiedRevision=await confirmMaterialSelection(projectId,presetMaterialSelection.ids,signal);
     if(signal.aborted)return;
     if(verifiedRevision===presetMaterialSelection.revision)nextSelection=[...presetMaterialSelection.ids];
     else{selectionNote.value='素材库修订已变化，请返回素材库重新选择。';bulkSelectionOrigin=undefined;}
    }catch(cause){
     if(signal.aborted)return;
     selectionNote.value='原素材选择无法核对，请返回素材库重新选择。';
     bulkSelectionOrigin=undefined;
    }
   }
  }else if(selectionKey&&value.revisionKey)try{
   const storageKey=selectionKey+':'+filter;
   const saved=JSON.parse(sessionStorage.getItem(storageKey)||'null');
   if(saved?.revision===value.revisionKey&&Array.isArray(saved.ids)
      &&saved.ids.length<=200&&saved.ids.every((id:unknown)=>typeof id==='string'&&id.length>0)){
    nextSelection=[...new Set<string>(saved.ids)];
   }else if(saved&&saved.revision!==value.revisionKey){
    sessionStorage.removeItem(storageKey);
    selectionNote.value='负样本池修订已变化，请重新选择素材。';
   }
  }catch{selectionNote.value='刷新前的选择无法读取，请重新选择素材。'}
  selected.value=nextSelection;
  selectionScope={filter,revision:value.revisionKey};
 }else if(!catalog.value&&(!selectionScope||selectionScope.filter!==filter||selectionScope.revision!==value.revisionKey)){
  selectionScope={filter,revision:value.revisionKey};
 }
 loadedFromCache.value=fromCache;
 rows.value=value.items;total.value=value.total;page.value=value.page;pageSize.value=value.pageSize;
 totalPages.value=value.totalPages;hasNext.value=value.hasNext;revision.value=value.revision;loaded.value=true;pageCurrent.value=true;
}
function changeBrowseDomain(value:unknown){
 if(typeof value!=='boolean'||catalog.value===value)return;
 catalog.value=value;
 selectionScope=undefined;
 selected.value=[];
  selectedPanel.value=false;
  transferBlocked.value=false;
 assigned.value=[];
 confirmation.value=null;
 preflight.value=null;
 preflightEpoch++;
 clearConfirmed.value=false;
 rows.value=[];
 total.value=0;
 hasNext.value=false;
 loaded.value=false;
 void browse(1);
}
function dropForbiddenPoolState(){
 const filter=currentFilter();
 selectionScope=undefined;selected.value=[];selectedRows.value=new Map();selectedPanel.value=false;
 assigned.value=[];confirmation.value=null;preflight.value=null;preflightEpoch++;
 rows.value=[];total.value=0;hasNext.value=false;pageCurrent.value=false;loaded.value=false;
 detail.value=null;previewRow.value=null;previewError.value='';previewEpoch++;
 categories.value=[];categoryRevision.value='';categoryError.value='';
 try{
  for(let index=sessionStorage.length-1;index>=0;index--){
   const key=sessionStorage.key(index);
   if(key&&selectionKey&&key.startsWith(selectionKey+':'+filter))sessionStorage.removeItem(key);
  }
 }catch{/* selection storage is cleared on the next successful scope read */}
}
async function browse(pageNumber?:number,requestedSize=pageSize.value,force=false){
 window.clearTimeout(searchTimer);
 if(pageNumber===undefined){
  const ids=uncategorized.value?[]:[...new Set(categoryIds.value.filter(Boolean))].sort();
  if(uncategorized.value)categoryIds.value=[];
  applied.value={query:query.value.trim(),categoryIds:ids,uncategorized:uncategorized.value,review:review.value};
 }
 const seq=++browseSeq;
 browseController?.abort();
 const local=new AbortController();browseController=local;
 const detach=()=>local.abort();controller.signal.addEventListener('abort',detach,{once:true});
 const target=pageNumber??1;
 busy.value=true;error.value='';pageCurrent.value=false;
 try{await loadRows(local.signal,target,requestedSize,force)}
 catch(cause){
  if(local.signal.aborted||seq!==browseSeq)return;
  const failure=cause as Error&{httpStatus?:number};
  if(failure.httpStatus===403)dropForbiddenPoolState();
  // Keep the last successful page visible on temporary failures, but never
  // display protected rows after an explicit authorization failure.
  error.value=failure.message;
 }
 finally{controller.signal.removeEventListener('abort',detach);if(seq===browseSeq)busy.value=false}
}
function operationId(){return Array.from(crypto.getRandomValues(new Uint8Array(16)),byte=>byte.toString(16).padStart(2,'0')).join('')}
async function verifySession(){
 if(!actorKey||workspaceActorKey(await readWorkspaceSession(controller.signal))!==actorKey)
  throw new Error('登录账号已变化，请刷新后重新进入公共负样本池。');
}
function validFilteredPlan(plan:FilteredRemovalPlan){
 return plan?.project_id===projectId&&/^[a-f0-9]{32}$/.test(plan.plan_id)&&/^[\w-]{43}$/.test(plan.confirmation_credential)&&
  /^[a-f0-9]{64}$/.test(plan.selection_digest)&&Number.isInteger(plan.selected_count)&&plan.selected_count>0&&plan.selected_count<=200&&
  /^\d+$/.test(plan.negative_pool_revision)&&Number.isFinite(Date.parse(plan.expires_at))&&
  (plan.restoreItems===undefined||validRestoreItems(plan.restoreItems,plan.selected_count));
}
function validRestoreItems(items:RestoreItem[],limit:number){
 return Array.isArray(items)&&items.length<=limit&&new Set(items.map(item=>item?.image_id)).size===items.length&&
  items.every(item=>item?.image_id&&Number.isSafeInteger(item.version)&&item.version>0&&
   /^[a-f0-9]{64}$/.test(item.source_content_sha256)&&/^[a-f0-9]{64}$/.test(item.content_digest));
}
function journalFilteredRemoval(plan:FilteredRemovalPlan|null){
 if(!filteredRemovalKey)throw new Error('无法确认当前登录账号，未提交筛选范围操作。');
 if(plan)sessionStorage.setItem(filteredRemovalKey,JSON.stringify(plan));
 else sessionStorage.removeItem(filteredRemovalKey);
 filteredPending.value=plan;
 filteredChecked.value=false;
}
async function openFilteredRemoval(action:typeof filteredAction.value='remove'){
 if(!canPreviewFilteredRemoval.value)return;
 if(loadedFromCache.value){
  await browse(page.value,pageSize.value,true);
  if(error.value||!pageCurrent.value||!canPreviewFilteredRemoval.value)return;
 }
 window.clearTimeout(searchTimer);
 error.value='';excludeSelected.value=false;filteredChecked.value=false;filteredPlan.value=null;
 filteredAction.value=action;
 filteredScopeSignature.value=currentFilter();
 filteredRemovalOpen.value=true;
}
function previewFilteredRemoval(){
 if(!canPreviewFilteredRemoval.value||!filteredRemovalOpen.value)return;
 const scope=selectionScope;
 const expected=filteredScopeSignature.value;
 if(!scope?.revision||scope.filter!==expected||expected!==currentFilter()){
  error.value='请先刷新并核对公共池筛选结果。';return;
 }
 const [material,annotation,pool]=scope.revision.split(':');
 const filters={query:applied.value.query,category_ids:[...applied.value.categoryIds],
  uncategorized:applied.value.uncategorized,review_status:applied.value.review};
 const excluded_image_ids=excludeSelected.value?[...selected.value]:[];
 void run(async()=>{
  await verifySession();
  if(!filteredRemovalOpen.value||expected!==currentFilter())throw new Error('筛选范围已变化，请重新查询。');
  const revisions={material_revision:Number(material),annotation_revision:Number(annotation),negative_pool_revision:pool};
  if(filteredAction.value==='delete'){
   await poolDeletion.prepareFiltered({scope:'FILTERED',repository_revision:revisions.material_revision},{filters,excluded_image_ids,revisions});
   if(!controller.signal.aborted&&poolDeletion.state.dialog)filteredRemovalOpen.value=false;
   else if(poolDeletion.state.error)throw new Error(poolDeletion.state.error);
   return;
  }
  pageCurrent.value=false;
  const restore=filteredAction.value==='restore';
  const plan=await request<FilteredRemovalPlan&{items?:RestoreItem[];already_pending?:number}>((restore?filteredRestoreBase:filteredRemovalBase)+'/preview',{
   method:'POST',signal:controller.signal,body:JSON.stringify({filters,excluded_image_ids,revisions}),
  });
  if(!validFilteredPlan(plan)||BigInt(plan.negative_pool_revision)!==BigInt(pool)+1n)
   throw new Error('服务端返回的公共池冻结范围不一致，请刷新。');
  if(restore){
   if(!plan.items||!validRestoreItems(plan.items,plan.selected_count)||plan.already_pending!==plan.selected_count-plan.items.length)
    throw new Error('服务端返回的标注版本与冻结范围不一致，请刷新。');
   plan.restoreItems=plan.items;
  }
  if(filteredRemovalOpen.value&&expected===currentFilter()&&!controller.signal.aborted){
   filteredPlan.value=plan;
   revision.value=plan.negative_pool_revision;
   selectionScope={filter:expected,revision:[material,annotation,plan.negative_pool_revision].join(':')};
   pageCurrent.value=true;
  }
 });
}
function filteredPacket(plan:FilteredRemovalPlan){
 const {plan_id,confirmation_credential,selection_digest}=plan;
 return {plan_id,confirmation_credential,selection_digest};
}
async function acceptFilteredRemoval(result:FilteredRemovalResult,plan:FilteredRemovalPlan){
 if(result?.project_id!==projectId||result.plan_id!==plan.plan_id||result.selection_digest!==plan.selection_digest)
  throw new Error('筛选移出回执与原范围不一致，请核对原请求。');
 if(result.state==='UNCONFIRMED'&&result.removed===null){
  filteredChecked.value=true;
  message.value='尚未收到筛选移出的完成回执。';return;
 }
 if(result.state!=='COMPLETED'||result.removed!==plan.selected_count)
  throw new Error('筛选移出数量与冻结范围不一致，请核对原请求。');
 pageCurrent.value=false;
 journalFilteredRemoval(null);
 if(selectionScope&&selectionKey)try{sessionStorage.removeItem(selectionKey+':'+selectionScope.filter);}
 catch{selectionNote.value='浏览器未能清除上次选择。';}
 selected.value=[];
 message.value=`已将 ${result.removed} 张素材移出公共池。`;
 await loadRows(controller.signal,1);
}
function matchingRestoredVersions(expected:RestoreItem[],items:RestoreReadback[]){
 const byId=new Map(items.map(item=>[item.image_id,item]));
 return expected.filter(item=>{
  const actual=byId.get(item.image_id);
  return actual?.pending===true&&actual.version===item.version+1&&actual.source_content_sha256===item.source_content_sha256;
 }).length;
}
async function acceptFilteredRestore(result:FilteredRestoreResult,plan:FilteredRemovalPlan,readback:boolean){
 const items=plan.restoreItems;
 if(!items?.length||result?.project_id!==projectId||result.plan_id!==plan.plan_id||result.selection_digest!==plan.selection_digest)
  throw new Error('筛选恢复结果与原范围不一致，请核对原操作。');
 const expected=items.length;
 if(readback&&result.state==='READBACK'&&Array.isArray(result.items)){
  const matching=matchingRestoredVersions(items,result.items);
  if(matching!==expected){
   filteredChecked.value=true;
   message.value=`已核对 ${matching} / ${expected} 张符合预期标注版本。原操作结果仍待确认。`;
   return;
  }
  message.value=`已核对 ${expected} 张当前为待标注。`;
 }else if(!readback&&result.state==='COMPLETED'&&Array.isArray(result.restored)){
  const versions=new Map(result.restored.map(item=>[item.image_id,item.version]));
  if(result.restored.length!==expected||items.some(item=>versions.get(item.image_id)!==item.version+1))
   throw new Error('筛选恢复结果与正式标注版本不一致，请核对原操作。');
  message.value=`已恢复 ${expected} 张为待标注。`;
 }else{
  throw new Error('筛选恢复结果暂时无法核对。');
 }
 pageCurrent.value=false;
 journalFilteredRemoval(null);
 await loadRows(controller.signal,1);
}
async function requestFilteredResult(plan:FilteredRemovalPlan,readback:boolean){
 const suffix=readback?'/status':'/confirm';
 const packet=filteredPacket(plan);
 const options={method:'POST',signal:readback?controller.signal:undefined,
  body:JSON.stringify(readback?packet:{...packet,confirmed:true})};
 if(plan.restoreItems){
  const result=await request<FilteredRestoreResult>(filteredRestoreBase+suffix,options);
  if(!controller.signal.aborted)await acceptFilteredRestore(result,plan,readback);
 }else{
  const result=await request<FilteredRemovalResult>(filteredRemovalBase+suffix,options);
  if(!controller.signal.aborted)await acceptFilteredRemoval(result,plan);
 }
}
function confirmFilteredRemoval(){
 const plan=filteredPlan.value;
 if(!plan||busy.value||hasPoolActionPending.value||catalog.value||!filteredRemovalOpen.value||filteredScopeSignature.value!==currentFilter())return;
 if(plan.restoreItems&&(plan.restoreItems.length===0||!filteredChecked.value))return;
 void run(async()=>{
  await verifySession();
  if(!filteredRemovalOpen.value||filteredScopeSignature.value!==currentFilter())throw new Error('筛选范围已变化，请重新预览。');
  journalFilteredRemoval(plan);
  pageCurrent.value=false;
  filteredRemovalOpen.value=false;
  await requestFilteredResult(plan,false);
 });
}
function checkFilteredRemoval(){
 const plan=filteredPending.value;
 if(!plan)return;
 void run(async()=>{
  await verifySession();
  await requestFilteredResult(plan,true);
 });
}
async function closeFilteredReadback(){
 if(!filteredChecked.value||busy.value)return;
 const title=filteredPending.value?.restoreItems?'关闭筛选恢复核对':'关闭筛选移出核对';
 try{await ElMessageBox.confirm('关闭后，需要重新预览当前筛选范围并确认，才能发起新操作。',title);}
 catch{return;}
 if(busy.value||controller.signal.aborted)return;
 void run(async()=>{journalFilteredRemoval(null);await loadRows(controller.signal,1)});
}
function closeFilteredDialog(){
 filteredRemovalOpen.value=false;
 if(!busy.value&&!pageCurrent.value&&!filteredPending.value)void browse(page.value);
}
function journalRestore(packet:RestorePacket|null){
 if(!restoreKey)throw new Error('无法确认登录账号，未提交标注纠错。');
 if(packet)sessionStorage.setItem(restoreKey,JSON.stringify(packet));
 else sessionStorage.removeItem(restoreKey);
 restorePending.value=packet;
 restoreCheckedCurrent.value=false;
}
function openRestore(){
 if(catalog.value||!canChangeMembers.value)return;
 window.clearTimeout(searchTimer);
 const signature=restoreIdentity(),ids=[...selected.value],expectedRevision=revision.value;
 restorePlan.value=null;restoreChecked.value=false;restoreOpen.value=true;
 void run(async()=>{
  await verifySession();
  const result=await request<{items:RestoreItem[];already_pending:number;negative_pool_revision:string}>(restoreBase+'/preflight',{
   method:'POST',signal:controller.signal,body:JSON.stringify({image_ids:ids,expected_revision:expectedRevision}),
  });
  if(!restoreOpen.value||signature!==restoreIdentity()||controller.signal.aborted)return;
  const items=result.items;
  if(!Array.isArray(items)||result.negative_pool_revision!==expectedRevision||!Number.isSafeInteger(result.already_pending)||
   result.already_pending<0||items.length+result.already_pending!==ids.length||new Set(items.map(item=>item.image_id)).size!==items.length||
   items.some(item=>!ids.includes(item.image_id)||!Number.isSafeInteger(item.version)||item.version<1||
    !Number.isSafeInteger(item.box_count)||item.box_count<0||!item.content_digest||!item.source_content_sha256))
   throw new Error('正式标注预检结果与选择范围不一致。');
  restorePlan.value={signature,ids,items,alreadyPending:result.already_pending};
 });
}
async function finishRestore(packet:RestorePacket,notice:string){
 const restored=new Set(packet.items.map(item=>item.image_id));
 journalRestore(null);
 selected.value=selected.value.filter(id=>!restored.has(id));
 message.value=notice;
 pageCurrent.value=false;
 await loadRows(controller.signal);
}
function commitRestore(){
 const plan=restorePlan.value;
 if(!restoreChecked.value||!plan?.items.length||!canChangeMembers.value||restoreIdentity()!==plan.signature)return;
 void run(async()=>{
  await verifySession();
  if(!restoreOpen.value||!restoreChecked.value||restoreIdentity()!==plan.signature)
   throw new Error('选择范围已变化，请重新预检。');
  const packet:RestorePacket={image_ids:plan.ids,expected_revision:revision.value,items:plan.items,operation_id:operationId(),confirmed:true};
  journalRestore(packet);restoreOpen.value=false;
  const receipt=await request<{operation_id:string;restored:{image_id:string;version:number}[]}>(restoreBase,{
   method:'POST',body:JSON.stringify(packet),
  });
  const restored=new Map(receipt.restored?.map(item=>[item.image_id,item.version]));
  if(receipt.operation_id!==packet.operation_id||receipt.restored?.length!==packet.items.length||
   restored.size!==packet.items.length||packet.items.some(item=>restored.get(item.image_id)!==item.version+1))
   throw new Error('恢复回执与本次正式标注版本不一致，请核对当前状态。');
  if(!controller.signal.aborted)await finishRestore(packet,`已恢复 ${packet.items.length} 张为待标注。`);
 });
}
function readRestoreStatus(){
 const packet=restorePending.value;
 if(!packet)return;
 void run(async()=>{
  await verifySession();
  const result=await request<{items:RestoreReadback[]}>(restoreBase+'/status',{
   method:'POST',signal:controller.signal,body:JSON.stringify({image_ids:packet.items.map(item=>item.image_id)}),
  });
  if(controller.signal.aborted)return;
  if(!Array.isArray(result.items)||!packet.items.length)throw new Error('当前标注状态未核对，请稍后再试。');
  const matching=matchingRestoredVersions(packet.items,result.items);
  if(matching===packet.items.length){
   await finishRestore(packet,`已核对 ${matching} 张当前为待标注。`);
  }else{
   restoreCheckedCurrent.value=true;
   message.value=`已核对 ${matching} / ${packet.items.length} 张符合预期标注版本。原操作结果仍待确认。`;
  }
 });
}
async function discardRestore(){
 if(!restoreCheckedCurrent.value||busy.value)return;
 try{await ElMessageBox.confirm('关闭后需要重新读取当前标注版本并确认，才能发起新操作。','关闭原操作核对');}
 catch{return;}
 if(busy.value||controller.signal.aborted)return;
 void run(async()=>{journalRestore(null);await loadRows(controller.signal)});
}
async function openTransfer(){
 if(!canChangeMembers.value)return;
 const epoch=++preflightEpoch;
 const signature=transferIdentity(),ids=[...selected.value];
 confirmation.value='add';preflight.value=null;clearConfirmed.value=false;
 preflightError.value='';preflighting.value=true;
 try{
  const result=await request<{count:number;items:AnnotationConflict[];annotation_versions:Record<string,number>}>(
   base+'/members/preflight',{method:'POST',signal:controller.signal,body:JSON.stringify({image_ids:ids})});
  if(epoch!==preflightEpoch||confirmation.value!=='add'||signature!==transferIdentity())return;
  const items=result?.items;
  if(!Array.isArray(items)||result.count!==items.length||items.some(row=>!ids.includes(row.image_id)||
    !Number.isSafeInteger(row.version)||row.version<1||!Number.isSafeInteger(row.box_count)||row.box_count<0||
    result.annotation_versions?.[row.image_id]!==row.version)||new Set(items.map(row=>row.image_id)).size!==items.length)
   throw new Error('预检返回的标注证据不完整。');
  preflight.value={signature,items};
 }catch(cause){if(epoch===preflightEpoch&&!controller.signal.aborted)preflightError.value=(cause as Error).message}
 finally{if(epoch===preflightEpoch)preflighting.value=false}
}
function journal(packet:Packet|null){
 if(!key)throw new Error('无法确认当前登录账号，不能保存公共池操作回执');
 if(packet)sessionStorage.setItem(key,JSON.stringify(packet));
 else sessionStorage.removeItem(key);
 pending.value=packet;
}
function removeProcessedMaterialSelection(processed:string[]){
 if(!bulkSelectionOrigin||!actorKey)return;
 try{
  const current=readMaterialSelection(actorKey,projectId);
  if(!current||current.revision!==bulkSelectionOrigin.revision
     ||JSON.stringify([...current.ids].sort())!==JSON.stringify([...bulkSelectionOrigin.ids].sort()))return;
  const remaining=current.ids.filter(id=>!processed.includes(id));
  saveMaterialSelection(actorKey,projectId,remaining,current.revision);
  bulkSelectionOrigin=remaining.length?{ids:remaining,revision:current.revision}:undefined;
 }catch{
  selectionNote.value='已处理素材，但未能更新原素材库选择，请返回后重新核对。';
 }
}
async function accept(result:Receipt,packet:Packet){
 if(result.project_id!==projectId||result.operation_id!==packet.operation_id||result.operation_kind!=='negative_pool.members.v2'||result.action!==packet.action||!/^\d+$/.test(result.negative_pool_revision))
  throw new Error('回执身份异常，结果待确认');
 if(result.gt_conversion_status==='pending'){
  gtPending.value=true;
  message.value='已入池，当前正式标注尚待清理。请按原请求继续核验或恢复。';
  return;
 }
 if(packet.clear_annotations&&result.gt_conversion_status!=='completed')throw new Error('回执未确认标注清理结果，请继续核验原请求。');
 gtPending.value=false;
 const readback=await request<{project_id:string;negative_pool_revision:string;
   items:{image_id:string;is_member:boolean;category_ids:string[]}[]}>(base+'/members/readback',{
   method:'POST',signal:controller.signal,
   body:JSON.stringify({image_ids:packet.image_ids,expected_revision:result.negative_pool_revision}),
 });
 if(readback.project_id!==projectId||readback.negative_pool_revision!==result.negative_pool_revision
    ||!Array.isArray(readback.items)||readback.items.length!==packet.image_ids.length)
  throw new Error('成员读回的项目、修订或范围不一致，已保留待核请求。');
 const actual=new Map(readback.items.map(item=>[item.image_id,item]));
 const expectedCategories=new Set(packet.category_ids);
 if(actual.size!==packet.image_ids.length||packet.image_ids.some(id=>{
  const item=actual.get(id);
  if(!item||!Array.isArray(item.category_ids))return true;
  if(packet.action==='remove')return item.is_member!==false;
  const categories=new Set(item.category_ids);
  return item.is_member!==true||[...expectedCategories].some(category=>!categories.has(category))
    ||(packet.action==='set'&&categories.size!==expectedCategories.size);
  }))throw new Error('读回的成员或分类与请求不一致，已保留待核请求。');
 removeProcessedMaterialSelection(packet.image_ids);
 journal(null);
 if(controller.signal.aborted)return;
 if(activeTransferId){
  try{clearPoolTransfer(actorKey,projectId,activeTransferId);}
  catch{selectionNote.value='已处理素材，但浏览器未能清除原批量转入快照，请返回素材库重新核对。';}
  const query={...route.query};delete query.pool_transfer;
  void router.replace({name:'public-negative-pool',params:{projectId},query});
 }
 if(selectionScope&&selectionKey)try{
  sessionStorage.removeItem(selectionKey+':'+selectionScope.filter);
 }catch{selectionNote.value='浏览器未能清除已提交的选择记录。'}
  selected.value=[];
  if(singleMaterial){
   const query={...route.query};delete query.material_id;
   void router.replace({name:'public-negative-pool',params:{projectId},query});
  }
  message.value='操作已核实';
 pageCurrent.value=false;
 await loadRows(controller.signal);
}
function execute(){
 const action=confirmation.value;
 if(!action||!canConfirm.value)return;
 void run(async()=>{
  const signature=transferIdentity();
  const conflicts=action==='add'?preflight.value?.items||[]:[];
  const packet:Packet={operation_kind:'negative_pool.members.v2',action,image_ids:[...selected.value],expected_revision:revision.value,operation_id:operationId(),
    categories_only:action==='set',category_ids:action==='remove'?[]:[...assigned.value],
    ...(conflicts.length?{clear_annotations:true,annotation_versions:Object.fromEntries(conflicts.map(row=>[row.image_id,row.version]))}:{})};
  await verifySession();
  if(confirmation.value!==action||signature!==transferIdentity()||(conflicts.length&&!clearConfirmed.value))
   throw new Error('操作范围已变化，请重新预检并确认。');
  journal(packet);confirmation.value=null;
  let result:Receipt;
  try{result=await request<Receipt>(base+'/members',{method:'POST',body:JSON.stringify(packet)});}
  catch(cause){
   if(!packet.clear_annotations&&[400,401,403,409,422].includes(Number((cause as {httpStatus?:number}).httpStatus)))journal(null);
   throw cause;
  }
  await accept(result,packet);
 });
}
function recover(){
 const packet=pending.value;
 if(packet)void run(async()=>{
  await verifySession();
  await accept(await request<Receipt>(base+'/operations/'+encodeURIComponent(packet.operation_id)+'?operation_kind=negative_pool.members.v2',{signal:controller.signal}),packet);
 });
}
function resumeTransfer(){
 const packet=pending.value;
 if(!packet||!gtPending.value)return;
 void run(async()=>{
  await verifySession();
  await accept(await request<Receipt>(base+'/members',{method:'POST',signal:controller.signal,body:JSON.stringify(packet)}),packet);
 });
}
void fetchCategories(controller.signal).catch(()=>{});
void browse(1);
void poolDeletion.recover();
const reviewName:Record<string,string>={confirmed_empty:'已确认无目标',annotated:'已标注',unannotated:'未标注',partial:'范围不完整',stale:'待复核',needs_review:'待审核'};
</script>

<template>
 <section class="project-pool">
  <header class="pool-heading">
   <div class="pool-title">
    <h2>{{catalog?'选择入池素材':'项目公共负样本池'}}</h2>
    <router-link v-if="!catalog" :to="{name:'materials',params:{projectId},query:{sample_kind:'negative'}}">全部已确认负样本</router-link>
   </div>
   <div class="pool-tools">
    <el-button @click="categoryManaging=true">管理分类</el-button>
    <el-button type="primary" :disabled="!!confirmation" @click="changeBrowseDomain(!catalog)">{{catalog?'返回公共池':'添加素材'}}</el-button>
   </div>
  </header>
  <el-alert v-if="journalIssue" :title="journalIssue" type="warning" :closable="false"/>
  <p v-if="selectionNote" role="status">{{selectionNote}}</p>
  <el-alert v-if="error" :title="error" type="error" :closable="false"/>
  <p v-if="!pageCurrent&&rows.length" class="stale-note" role="status">{{error?'显示上次读取的素材，请重新查询。':'正在核对公共池 · 显示上次读取结果'}}</p>
  <p v-if="message" role="status">{{message}}</p>
  <div v-if="pending" class="pool-tools"><el-button :disabled="busy" @click="recover">查询待确认操作回执</el-button><el-button v-if="gtPending" :disabled="busy" @click="resumeTransfer">按原请求继续处理</el-button></div>
  <div v-if="restorePending" class="pool-tools">
   <el-button :disabled="busy" @click="readRestoreStatus">核对批量恢复结果</el-button>
   <el-button v-if="restoreCheckedCurrent" :disabled="busy" @click="discardRestore">关闭原操作核对</el-button>
  </div>
  <div v-if="filteredPending" class="pool-tools">
   <el-button :disabled="busy" @click="checkFilteredRemoval">{{filteredPending.restoreItems?'核对筛选恢复结果':'核对筛选移出回执'}}</el-button>
   <el-button v-if="filteredChecked" :disabled="busy" @click="closeFilteredReadback">{{filteredPending.restoreItems?'关闭筛选恢复核对':'关闭筛选移出核对'}}</el-button>
  </div>
  <el-button v-if="poolDeletion.pending.value" class="workspace-action-secondary" @click="poolDeletion.openTask()">查看待核对的删除任务</el-button>
  <form class="pool-query material-pool-controls" aria-label="公共池筛选" @submit.prevent="browse(undefined,pageSize,true)">
   <el-input class="pool-search" v-model="query" aria-label="搜索素材" placeholder="搜索素材名称" @input="schedulePoolSearch"/>
   <div v-if="!catalog" class="pool-query-filters">
    <NegativeCategorySelect v-model="categoryIds" :categories="categories" :loading="categoryBusy" :read-error="categoryError" label="分类筛选" multiple placeholder="全部分类（可多选）"/>
    <el-select v-model="review" aria-label="审核状态" placeholder="全部审核状态" @change="()=>browse(undefined,pageSize,true)"><el-option value="" label="全部审核状态"/><el-option value="confirmed_empty" label="已确认无目标"/><el-option value="annotated" label="已标注"/><el-option value="unannotated" label="未标注"/><el-option value="stale" label="待复核"/></el-select>
    <el-checkbox v-model="uncategorized" :disabled="categoryBusy||categoryIds.length>0">未分类</el-checkbox>
    <el-button v-if="categoryIds.length||uncategorized" class="workspace-action-ghost" @click="clearDraftCategories">清空已选分类</el-button>
   </div>
   <el-button class="workspace-action-secondary" native-type="submit" :disabled="busy">查询</el-button>
  </form>
  <el-alert v-if="categoryError" :title="categoryError" type="warning" :closable="false">
   <el-button link :loading="categoryBusy" @click="fetchCategories(undefined,true).catch(()=>{})">重试分类</el-button>
  </el-alert>
   <div v-if="applied.query||(!catalog&&(applied.categoryIds.length||applied.uncategorized||applied.review))" class="pool-tools pool-applied" role="group" aria-label="已应用筛选">
    <el-button v-if="applied.query" class="workspace-action-ghost filter-chip" size="small" :aria-label="`移除筛选 搜索：${applied.query}`" @click="clearFilter('query')">搜索：{{applied.query}} <span aria-hidden="true">×</span></el-button>
    <el-button v-for="id in applied.categoryIds" :key="id" class="workspace-action-ghost filter-chip" size="small" :aria-label="`移除筛选 分类：${categoryName(id)}`" @click="removeAppliedCategory(id)">分类：{{categoryName(id)}} <span aria-hidden="true">×</span></el-button>
    <el-button v-if="!catalog&&applied.uncategorized" class="workspace-action-ghost filter-chip" size="small" aria-label="移除筛选 分类：未分类" @click="clearUncategorized">分类：未分类 <span aria-hidden="true">×</span></el-button>
    <el-button v-if="!catalog&&applied.review" class="workspace-action-ghost filter-chip" size="small" :aria-label="`移除筛选 审核状态：${reviewName[applied.review]||applied.review}`" @click="clearFilter('review')">审核状态：{{reviewName[applied.review]||applied.review}} <span aria-hidden="true">×</span></el-button>
    <el-button v-if="!catalog&&(applied.categoryIds.length||applied.uncategorized)" text size="small" @click="clearAppliedCategories">清空分类</el-button>
    <el-button v-if="!catalog" type="danger" plain size="small" :disabled="!canPreviewFilteredRemoval" @click="openFilteredRemoval()">按筛选移出公共池</el-button>
    <el-button v-if="!catalog" type="warning" plain size="small" :disabled="!canPreviewFilteredRemoval" @click="openFilteredRemoval('restore')">按筛选恢复待标注</el-button>
    <el-button v-if="!catalog" type="danger" plain size="small" :disabled="!canPreviewFilteredRemoval" @click="openFilteredRemoval('delete')">按筛选删除素材</el-button>
   </div>
   <div class="pool-main">
  <div v-if="selected.length" class="pool-tools pool-selection" role="group" aria-label="已选素材操作">
   <div class="pool-selection-summary">
    <strong>{{catalog?'素材库':'公共池'}}已选 {{selected.length}} 张</strong><small v-if="selected.length>visibleNames.length">不在当前页 {{selected.length-visibleNames.length}} 张</small>
    <el-button class="workspace-action-ghost" :disabled="busy" @click="selectedPanel=true">查看已选</el-button>
    <el-button class="workspace-action-ghost" :disabled="busy" @click="selected=[]">清除选择</el-button>
   </div>
   <div class="pool-selection-classification">
    <NegativeCategorySelect v-model="assigned" :categories="categories" :loading="categoryBusy" :read-error="categoryError" label="操作分类" placeholder="选择要设置的分类" multiple assign/>
    <el-button v-if="catalog" type="primary" :disabled="!canChangeMembers" @click="openTransfer">加入公共池</el-button>
    <el-button v-else class="workspace-action-soft" :disabled="!canChangeMembers" @click="confirmation='set'">替换所选素材分类</el-button>
   </div>
   <el-button v-if="!catalog" class="pool-selection-danger" type="danger" plain :disabled="!canChangeMembers"
    @click="confirmation='remove'">移出公共池</el-button>
   <el-button v-if="!catalog" type="warning" plain :disabled="!canChangeMembers" @click="openRestore">批量恢复待标注</el-button>
  </div>
  <el-checkbox-group v-model="selected" :max="200">
   <div v-loading="busy" class="pool-grid material-pool-gallery">
    <article v-for="row in rows" :key="row.id" :class="{selectedMember:selected.includes(row.id)}">
     <MaterialPreview framed openable :image="row" :project-id="projectId" :boxes="row.annotation_preview" @open="openPreview(row)"/>
     <el-checkbox :value="row.id" :title="row.filename">{{row.filename}}</el-checkbox>
     <p class="pool-member-meta">
      <el-tag v-if="catalog&&row.negative_pool" size="small" type="info" effect="plain">已入公共池</el-tag>
      <el-tag size="small" effect="plain">{{reviewName[row.negative_pool?.review_status||row.annotation_state||'']||'状态待核验'}}</el-tag>
      <span v-if="row.negative_pool" class="pool-member-categories workspace-ellipsis" :title="row.negative_pool.categories?.map(c=>c.name).join('、')">{{row.negative_pool.categories?.map(c=>c.name).join('、')||'未分类'}}</span>
     </p>
    </article>
   </div>
  </el-checkbox-group>
  <p v-if="selected.length===200" role="status">已达到单次操作上限 200 张。</p>
  <el-empty v-if="loaded&&!busy&&!rows.length&&!error" description="当前条件下没有素材"/>
  <nav class="pool-tools pool-pagination" aria-label="素材分页">
   <el-button :disabled="busy||page<=1" @click="browse(page-1)">上一页</el-button>
   <el-pagination v-if="loaded&&totalPages>2" :current-page="page" :page-count="totalPages" :disabled="busy"
    :pager-count="5" layout="pager" @current-change="browse"/>
   <el-button :disabled="busy||!hasNext" @click="browse(page+1)">下一页</el-button>
   <span>第 {{page}} 页 · 共 {{loaded?total:'—'}} 张</span>
   <el-select aria-label="每页素材数量" :model-value="pageSize" :disabled="busy" @update:model-value="(size:number)=>browse(1,size)">
    <el-option v-for="size in [...new Set([12,24,48,96,pageSize])].sort((a,b)=>a-b)" :key="size" :value="size" :label="`每页 ${size} 张`"/>
   </el-select>
  </nav>
  </div>
  <el-dialog align-center v-model="selectedPanel" title="已选素材" width="min(760px,95vw)" append-to-body>
   <el-table :data="reviewRows" row-key="id" max-height="min(50vh,420px)" empty-text="尚未选择素材">
    <el-table-column label="素材" prop="filename" min-width="220" show-overflow-tooltip/>
    <el-table-column label="操作" width="170">
     <template #default="{row}">
      <el-button link @click="openPreview(row)">查看详情</el-button>
      <el-button link :disabled="busy" @click="selected=selected.filter(id=>id!==row.id)">取消选择</el-button>
     </template>
    </el-table-column>
   </el-table>
   <template #footer><el-button @click="selectedPanel=false">关闭</el-button></template>
  </el-dialog>
  <el-dialog v-model="categoryManaging" title="负样本分类管理" width="min(960px,95vw)" align-center append-to-body>
   <NegativePoolCategories :project-id="projectId" :categories="categories" :revision="categoryRevision" :loading="categoryBusy" :read-error="categoryError" @refresh="()=>void fetchCategories(undefined,true).catch(()=>{})"/>
  </el-dialog>
  <el-dialog align-center :model-value="!!previewRow" title="素材详情" width="min(920px, calc(100vw - 24px))" append-to-body @close="closePreview">
   <template v-if="previewRow">
    <h2>{{detail?.image.filename||previewRow.filename}}</h2>
    <p v-if="previewRow.negative_pool?.joined_at">入池时间 {{previewRow.negative_pool.joined_at}}</p>
    <p v-if="previewRow.negative_pool">资格 {{previewRow.negative_pool.qualification||'待核验'}}</p>
    <el-alert v-if="previewError" :title="previewError" type="error" :closable="false"><el-button @click="openPreview(previewRow)">重试</el-button></el-alert>
    <MaterialPreview v-else-if="detail" full workbench :image="detail.image" :project-id="projectId" :boxes="detail.annotation.boxes"/>
    <el-skeleton v-else :rows="3" animated/>
    <p v-if="detail?.boxes_truncated">仅展示当前接口返回的标注框。正式框数 {{detail.boxes_total}}。</p>
    <div v-if="detail&&!catalog" class="pool-tools">
     <router-link :to="{name:'formal-annotation',params:{projectId},query:{image:detail.image.id,back:route.fullPath}}">核对标注或恢复待标注</router-link>
     <router-link :to="{name:'materials',params:{projectId},query:{detail:detail.image.id,returnTo:route.fullPath}}">在素材库处理删除</router-link>
    </div>
   </template>
  </el-dialog>
  <el-dialog align-center :model-value="!!confirmation" title="确认公共池操作" width="min(620px, calc(100vw - 24px))" @close="confirmation=null">
   <p>已选 {{selected.length}} 张<span v-if="selected.length>visibleNames.length">，其中 {{selected.length-visibleNames.length}} 张来自其他页</span>。</p>
   <p v-if="visibleNames.length">{{visibleNames.join('、')}}</p>
   <p v-if="confirmation==='set'">当前选择的分类将替换这些素材的原分类。</p>
   <p v-if="confirmation==='remove'">本操作解除公共池及算法池关联。正式标注和素材删除可从素材详情处理。</p>
   <template v-if="confirmation==='add'">
    <p v-if="preflighting" role="status">正在预检当前正式标注…</p>
    <el-alert v-else-if="preflightError" :title="preflightError" type="error" :closable="false"/>
    <template v-else-if="preflight?.items.length">
     <p>{{preflight.items.length}} 张有正式标注，共 {{preflight.items.reduce((sum,row)=>sum+row.box_count,0)}} 个目标框。</p>
     <el-table :data="preflight.items" max-height="240">
      <el-table-column label="素材" min-width="160"><template #default="{row}">{{rows.find(item=>item.id===row.image_id)?.filename||row.image_id}}</template></el-table-column>
      <el-table-column label="标注版本" prop="version" width="96"/>
      <el-table-column label="目标框" prop="box_count" width="88"/>
     </el-table>
     <p>转入会清理所列版本的当前标注。历史标注证据保留，版本变化时服务端拒绝按旧确认清理。</p>
     <el-checkbox v-model="clearConfirmed">确认清理所列版本的当前正式标注</el-checkbox>
    </template>
    <p v-else-if="preflight">未发现当前正式目标标注。</p>
   </template>
   <template #footer>
    <el-button @click="confirmation=null">取消</el-button>
    <el-button :type="confirmation==='remove'||(preflight?.items.length&&confirmation==='add')?'danger':'primary'" :disabled="!canConfirm" @click="execute">确认</el-button>
   </template>
  </el-dialog>
  <el-dialog align-center :model-value="filteredRemovalOpen" :title="filteredTitle" width="min(600px, calc(100vw - 24px))"
   :close-on-click-modal="!busy" :close-on-press-escape="!busy" :show-close="!busy" @close="closeFilteredDialog">
   <p v-if="filteredAction==='delete'">先生成正式删除预检，再核对素材索引、标注和训练引用后确认。</p>
   <p v-else-if="filteredAction==='restore'">恢复会清空当前标注和已确认无目标状态，素材、池成员和历史标注保留。</p>
   <p v-else>移出会解除公共池和算法池关联，素材、正式标注和训练记录会保留。</p>
   <p v-if="busy" role="status">正在核对服务端筛选范围…</p>
   <el-alert v-else-if="error" :title="error" type="error" :closable="false"/>
   <template v-else-if="filteredPlan?.restoreItems">
    <p>{{filteredPlan.restoreItems.length}} 张将恢复为待标注，{{filteredPlan.selected_count-filteredPlan.restoreItems.length}} 张已经是待标注。</p>
    <template v-if="filteredPlan.restoreItems.length">
     <el-table :data="filteredPlan.restoreItems" row-key="image_id" max-height="240">
      <el-table-column label="素材" min-width="160"><template #default="{row}">{{selectedRows.get(row.image_id)?.filename||row.image_id}}</template></el-table-column>
      <el-table-column label="标注版本" prop="version" width="96"/>
      <el-table-column label="目标框" prop="box_count" width="88"/>
     </el-table>
     <el-checkbox v-model="filteredChecked">确认恢复所列正式标注版本</el-checkbox>
    </template>
   </template>
   <p v-else-if="filteredPlan">已冻结 {{filteredPlan.selected_count}} 张素材，本次只移出这批素材。</p>
   <el-checkbox v-else-if="selected.length" v-model="excludeSelected">从筛选范围中排除已勾选的 {{selected.length}} 张</el-checkbox>
   <template #footer>
    <el-button :disabled="busy" @click="closeFilteredDialog">取消</el-button>
    <el-button v-if="filteredPlan?.restoreItems" type="warning" :disabled="busy||hasPoolActionPending||!filteredPlan.restoreItems.length||!filteredChecked" @click="confirmFilteredRemoval">确认恢复</el-button>
    <el-button v-else-if="filteredPlan" type="danger" :disabled="busy||hasPoolActionPending" @click="confirmFilteredRemoval">确认移出</el-button>
    <el-button v-else type="primary" :disabled="!canPreviewFilteredRemoval" @click="previewFilteredRemoval">{{filteredAction==='delete'?'生成删除预检':'预览范围'}}</el-button>
   </template>
  </el-dialog>
  <MaterialDeleteDialog :deletion="poolDeletion"/>
  <el-dialog align-center v-model="restoreOpen" title="批量恢复待标注" width="min(680px, calc(100vw - 24px))">
   <p v-if="busy" role="status">正在核对正式标注版本…</p>
   <el-alert v-else-if="error" :title="error" type="error" :closable="false"/>
   <template v-else-if="restorePlan">
    <p>{{restorePlan.items.length}} 张将恢复为待标注，{{restorePlan.alreadyPending}} 张已经是待标注。</p>
    <template v-if="restorePlan.items.length">
     <p>恢复会清空所列版本的当前标注和已确认无目标状态，素材、池成员和历史标注保留。</p>
     <el-table :data="restorePlan.items" row-key="image_id" max-height="240">
      <el-table-column label="素材" min-width="160"><template #default="{row}">{{selectedRows.get(row.image_id)?.filename||row.image_id}}</template></el-table-column>
      <el-table-column label="标注版本" prop="version" width="96"/>
      <el-table-column label="目标框" prop="box_count" width="88"/>
     </el-table>
     <el-checkbox v-model="restoreChecked">确认恢复所列正式标注版本</el-checkbox>
    </template>
   </template>
   <template #footer>
    <el-button @click="restoreOpen=false">取消</el-button>
    <el-button type="warning" :disabled="!restorePlan?.items.length||!restoreChecked||!canChangeMembers" @click="commitRestore">确认恢复</el-button>
   </template>
  </el-dialog>
 </section>
</template>
<style scoped>
.project-pool{min-width:0}
.pool-heading,.pool-query,.pool-query-filters,.pool-tools{display:flex;align-items:center;gap:8px 12px;flex-wrap:wrap}
.pool-tools,.pool-query{margin:12px 0}
.pool-query,.pool-selection{padding:10px 12px;background:var(--workspace-surface);border:1px solid var(--ui-border);border-radius:var(--ui-radius-control)}
.pool-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,172px),1fr));gap:12px;--media-frame:3 / 2}
.pool-grid article{border:1px solid var(--ui-border);border-radius:var(--ui-radius-control);padding:8px;min-width:0;background:var(--workspace-surface)}
.pool-grid article.selectedMember{border-color:var(--ui-primary,#315be8);background:var(--workspace-surface);box-shadow:0 0 0 1px var(--ui-primary,#315be8)}
.pool-grid article p{margin:5px 0;font-size:12px}
.pool-grid :deep(.el-checkbox){align-items:flex-start;max-inline-size:100%;height:auto;min-block-size:32px;padding-block-start:5px;white-space:normal}
.pool-grid :deep(.el-checkbox__input){flex:none;margin-block-start:.2em}
.pool-grid :deep(.el-checkbox__label){min-inline-size:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;line-height:1.4}
.pool-member-meta{display:flex;align-items:center;flex-wrap:wrap;gap:4px}
.pool-member-categories{color:var(--ui-text-secondary);overflow-wrap:anywhere;line-height:1.45}
.pool-selection{background:var(--workspace-surface);gap:var(--ui-space-3)}
.pool-selection-summary,.pool-selection-classification{display:flex;align-items:center;flex-wrap:wrap;gap:var(--ui-space-2)}
.pool-selection-danger{margin-inline-start:auto}
.pool-selection-classification :deep(.el-select){max-inline-size:100%}
.pool-selection strong{color:var(--ui-primary-strong)}
.pool-tools :deep(.el-button),.pool-query :deep(.el-button){margin:0}
.pool-query>.pool-search{flex:1 1 180px;min-width:min(180px,100%);width:auto}
.pool-query-filters{min-width:0}
.pool-query-filters>.el-select{width:148px;max-width:100%}
.pool-query-filters>.negative-category-select,.pool-selection :deep(.negative-category-select){width:184px;max-width:100%}
.pool-applied{gap:4px 8px}
.stale-note{margin:6px 0;font-size:12px;color:var(--el-color-warning-dark-2)}
.pool-main{min-width:0}
.pool-heading{justify-content:space-between;padding-bottom:10px;border-bottom:1px solid var(--ui-border)}
.pool-title{display:flex;align-items:baseline;gap:6px 14px;flex-wrap:wrap}
.pool-title h2{margin:0;font-size:16px;font-weight:650}
.pool-title a{font-size:13px}
.pool-heading .pool-tools{margin:0}
.pool-pagination :deep(.el-select){width:125px}
@media(max-width:600px){
 .pool-query>.pool-search,.pool-query-filters{flex-basis:100%}
 .pool-query-filters>.el-select,.pool-query-filters>.negative-category-select{flex:1 1 min(140px,100%);min-width:0}
 .pool-grid{grid-template-columns:repeat(auto-fill,minmax(min(100%,140px),1fr))}
 .pool-selection-danger{margin-inline-start:0}
}
@media(min-width:1200px){.pool-grid.material-pool-gallery{grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}}
@media(min-width:1200px){.pool-grid{max-width:1520px}.project-pool .pool-heading,.project-pool .pool-query{margin-block:8px}.pool-grid .pool-member-meta{display:flex;align-items:center;gap:8px;flex-wrap:nowrap}.pool-member-meta .el-tag{flex:none}}
</style>
