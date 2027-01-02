<script setup lang="ts">
import {computed,defineAsyncComponent,onBeforeUnmount,onMounted,reactive,ref,watch} from 'vue';
import {useRoute,useRouter} from 'vue-router';
import {ArrowDown,Files,Upload} from '@element-plus/icons-vue';
import MaterialLibrary from '../views/MaterialLibrary.vue';
import MaterialBatchGovernance from '../components/MaterialBatchGovernance.vue';
import MaterialDatasets from '../components/MaterialDatasets.vue';
import AiCreateDialog from './AiCreateDialog.vue';
import type {MaterialContext,MaterialFilters,MaterialHistory,MaterialMemory} from '../types/materials';
import {request} from './http';
import {readWorkspaceSession,useWorkspace,workspaceActorKey} from './main';
import {safeReturnHref} from '../views/native-workspace';
import {legacyUrl} from './navigation';
import {aiSelectionFilters,freezeAiMaterialsFiltered,newAiSelectionRequestId,readAiSelectionReceipt,type AiSelectionReceipt} from '../api/ai-annotation-create';
import {clearAiSelectionJournal,filteredJournalMatchesReceipt,isDefiniteAiSelectionRejection,readAiSelectionJournal,rememberVerifiedSelectionReceipt,sameAiSelectionFilters,saveAiSelectionJournal,type AiFilteredSelectionJournal} from '../api/ai-selection-journal';
import {browseError} from '../api/model-browse';
import {confirmMaterialSelection,materialSelectionKey,readAnnotationQueue,readMaterialSelection,saveMaterialSelection,startAnnotationQueue,startPoolTransfer,validMaterialRevision} from './material-selection';
import {storageSourcesUrl,type StorageSource} from './storage-management';
const MaterialUploadView=defineAsyncComponent(()=>import('./MaterialUpload.vue'));
const ZipImportView=defineAsyncComponent(()=>import('./ZipImport.vue'));

type UploadSource={id:string;name:string;enabled:boolean;is_default:boolean};
type BulkAction='annotate'|'review'|'ai'|'quality'|'negative'|'governance'|'classify'|'ready'|'export';

const route=useRoute(),router=useRouter(),controller=new AbortController();
const returnToHref=computed(()=>safeReturnHref(route.query.returnTo));
const materialBack=computed(()=>route.fullPath);
onBeforeUnmount(()=>controller.abort());
const projectId=String(route.params.projectId);
const workspace=useWorkspace(),actorKey=workspace.actorKey;
const aiCreateOpen=computed({get:()=>route.query.create==='1',set:open=>{if(!open)closeAiCreate()}});
const auditChoiceOpen=ref(false), auditNavigating=ref(false);
const moreActionsButton=ref<{$el?:HTMLElement}|null>(null);
const integrityHref=computed(()=>legacyUrl(projectId,'数据集','','','material-integrity'));
const compactMedia=window.matchMedia('(max-width: 600px)');
const compact=ref(compactMedia.matches);
function updateCompact(event:MediaQueryListEvent){compact.value=event.matches}
compactMedia.addEventListener('change',updateCompact);
onBeforeUnmount(()=>compactMedia.removeEventListener('change',updateCompact));
const selectionKey=materialSelectionKey(actorKey,projectId);
const storageFailed=ref(false);
const aiHandoffError=ref('');
const aiHandoffBusy=ref(false);
const freezePending=ref<AiFilteredSelectionJournal|null>(null),freezeJournalProblem=ref('');
const filterKeys=['query','annotation_state','sample_kind','processing_status','quality_status','storage_source_id','source_batch_id','created_from','created_to','dataset_id'] as const;
const queryValue=(key:string)=>typeof route.query[key]==='string'?route.query[key] as string:'';
function routeLabelsNow(){const raw=route.query.label;const rows=Array.isArray(raw)?raw:typeof raw==='string'?[raw]:[];return [...new Set(rows.filter((value):value is string=>typeof value==='string'&&!!value.trim()))]}
const routeLabels=routeLabelsNow();
const filters=Object.fromEntries(filterKeys.map(key=>[key,queryValue(key)])) as unknown as MaterialFilters;
filters.labels=routeLabels;
const page=Number(queryValue('page'));
const returnScroll=Math.max(0,Math.min(Number(queryValue('return_scroll'))||0,1000000));
let restoredExplicit:string[]|undefined;
let explicitRevision:number|undefined;
let recheckAnnotationReturn=false;
const scopeKey=selectionKey+':filtered';
let filteredScope:{filters?:MaterialFilters;excludedItems?:string[];selectionRevision?:number}|undefined;
try{
  const stored=readMaterialSelection(actorKey,projectId);
  if(stored){
    explicitRevision=stored.revision;
    restoredExplicit=stored.ids;
    const previousQueue=readAnnotationQueue(actorKey,projectId,route.query.annotation_return);
    recheckAnnotationReturn=previousQueue.length===stored.ids.length&&previousQueue.every((id,index)=>id===stored.ids[index]);
  }
  filteredScope=JSON.parse(sessionStorage.getItem(scopeKey)||'null')||undefined;
}catch{storageFailed.value=true}
const normalizedFilter=(value:MaterialFilters)=>JSON.stringify({...Object.fromEntries(filterKeys.map(key=>[key,value[key]??''])),
  labels:[...new Set([...(value.labels||[]),...(value.label?.trim()?[value.label.trim()]:[])])].sort()});
const restoredScope=!!actorKey&&!restoredExplicit&&validMaterialRevision(filteredScope?.selectionRevision)&&
  filteredScope?.filters&&normalizedFilter(filteredScope.filters)===normalizedFilter(filters);
let current:MaterialMemory={
  filters,page:Number.isSafeInteger(page)&&page>=1?page:1,
  layout:queryValue('layout')==='list'?'list':'grid',
  density:['large','standard','compact'].includes(queryValue('density'))?queryValue('density') as MaterialMemory['density']:'standard',
  detailId:queryValue('detail'),selectedItems:[],restoredExplicit,explicitRevision,recheckAnnotationReturn,
  filteredAll:!!restoredScope,
  excludedItems:restoredScope&&Array.isArray(filteredScope?.excludedItems)?filteredScope.excludedItems:[],
  selectionRevision:restoredScope?filteredScope?.selectionRevision:undefined,
};
const library=ref<InstanceType<typeof MaterialLibrary>>();
function routeMaterialState(){
  const read=(key:string)=>typeof route.query[key]==='string'?route.query[key] as string:'';
  const nextFilters=Object.fromEntries(filterKeys.map(key=>[key,read(key)])) as unknown as MaterialFilters;
  nextFilters.labels=routeLabelsNow();
  return {filters:nextFilters,page:Number(read('page')),layout:read('layout')==='list'?'list' as const:'grid' as const,
    density:['large','standard','compact'].includes(read('density'))?read('density') as MaterialMemory['density']:'standard',detailId:read('detail')};
}
watch(()=>route.fullPath,()=>{
  if(route.name!=='materials'||controller.signal.aborted)return;
  const next=routeMaterialState();
  const sameFilters=normalizedFilter(next.filters)===normalizedFilter(current.filters);
  if(sameFilters&&(Number.isSafeInteger(next.page)&&next.page>=1?next.page:1)===current.page&&next.layout===current.layout&&next.density===current.density&&next.detailId===(current.detailId||''))return;
  current={...current,filters:next.filters,page:Number.isSafeInteger(next.page)&&next.page>=1?next.page:1,layout:next.layout,density:next.density,detailId:next.detailId};
  library.value?.applyRouteState(next.filters,current.page);
});
const governance=ref(false),governanceOperation=ref<'usage'|'ready'>('usage');
const governanceScope=ref<{ids:string[];filters:MaterialFilters;excluded?:string[];revision?:number}>();
const datasets=ref(false),datasetSelection=ref<string[]>([]);
const datasetFilters=ref<MaterialFilters>(filters);
const datasetExclusions=ref<string[]>();
const uploadDialog=ref(false),uploadSource=ref('default_local'),uploadSourcesLoaded=ref(false),uploadSourcesError=ref('');
const uploadKind=ref<'images'|'zip'>('images');
const uploadMounted=reactive({images:false,zip:false});
const uploadMountKey=ref(0);
const uploadView=ref<{hasActiveWork?:()=>boolean}|null>(null);
const uploadSources=ref<UploadSource[]>([]);
let preserveUploadRuntime=false;

function safeBackPath(value:unknown){
  if(typeof value!=='string'||!value.startsWith('/projects/'))return undefined;
  const target=router.resolve(value);
  return target.matched.length&&target.params.projectId===projectId?value:undefined;
}
function filterRouteQuery(filters:MaterialFilters):Record<string,string|string[]>{
  const query:Record<string,string|string[]>={};
  for(const key of filterKeys){const item=filters[key];if(typeof item==='string'&&item.trim())query[key]=item}
  const labels=[...new Set([...(filters.labels||[]),...(filters.label?.trim()?[filters.label.trim()]:[])])].filter(Boolean);
  if(labels.length)query.label=labels;
  return query;
}
function routeQuery(value:MaterialMemory):Record<string,string|string[]>{
  const query=filterRouteQuery(value.filters);
  if(value.page>1)query.page=String(value.page);
  if(value.layout==='list')query.layout='list';
  if(value.density&&value.density!=='standard')query.density=value.density;
  if(value.detailId)query.detail=value.detailId;
  if(returnToHref.value)query.returnTo=returnToHref.value;
  const back=safeBackPath(route.query.back);
  if(back)query.back=back;
  return query;
}
function childQuery():Record<string,string|string[]>{
  const query={...routeQuery(current)};
  if(returnToHref.value)query.returnTo=returnToHref.value;
  query.back=materialBack.value;
  return query;
}
function openDatasets(){
  datasetSelection.value=[...current.selectedItems];
  datasetFilters.value={...current.filters};
  datasetExclusions.value=current.filteredAll?[...(current.excludedItems||[])]:undefined;
  datasets.value=true;
}
const uploadSourcesFailed=ref(false);
function uploadSourceOptions(){
  const rows=uploadSources.value;
  const options=rows.filter(row=>row.enabled).map(row=>({id:row.id,name:row.name||row.id}));
  if(options.length)return options;
  if(uploadSourcesFailed.value||uploadSourcesError.value)return [];
  return [{id:'default_local',name:'平台本地存储'}];
}
function retryUploadSources(){uploadSourcesLoaded.value=false;uploadSourcesFailed.value=false;uploadSourcesError.value='';void loadUploadSources()}
async function loadUploadSources(){
  if(uploadSourcesLoaded.value)return;
  uploadSourcesLoaded.value=true;uploadSourcesError.value='';uploadSourcesFailed.value=false;
  const requested=typeof route.query.target_storage_source_id==='string'?route.query.target_storage_source_id:'';
  const explicitRequest=requested||(uploadSource.value!=='default_local'?uploadSource.value:'');
  try{
    const result=await request<{items:StorageSource[]}>(storageSourcesUrl,{signal:controller.signal});
    if(controller.signal.aborted)return;
    if(!Array.isArray(result.items))throw new Error('存储来源响应无效');
    uploadSources.value=result.items.map(row=>({id:row.id,name:row.name||row.id,enabled:row.enabled!==false,is_default:row.is_default===true}));
    const options=uploadSourceOptions();
    if(explicitRequest&&!options.some(row=>row.id===explicitRequest)){
      uploadSource.value=explicitRequest;
      uploadSourcesError.value='所选保存位置不可用或未启用，请重新选择保存位置。';
      return;
    }
    if(!options.some(row=>row.id===uploadSource.value))uploadSource.value=(options.find(row=>row.id==='default_local')||options[0]||{id:'default_local'}).id;
  }catch(cause){
    if(controller.signal.aborted)return;
    uploadSourcesError.value='保存位置读取失败，请重新选择保存位置后再上传。';
    uploadSources.value=[];uploadSourcesFailed.value=true;uploadSourcesLoaded.value=false;
  }
}
function openUploadDialog(){
  uploadKind.value='images';
  void loadUploadSources();
  uploadMounted.images=true;
  uploadDialog.value=true;
}
function onUploadedSelection(ids:string[],revision:number){
  closeUploadDialog();
  library.value?.restoreUploadedSelection(ids,revision);
}
function goUpload(kind:'images'|'zip',source?:string){
  uploadKind.value=kind;
  uploadMounted[kind]=true;
  if(kind==='images'&&source)uploadSource.value=source;
  void loadUploadSources();
  uploadDialog.value=true;
}
function clearUploadRoute(){
  if(route.query.upload===undefined&&route.query.target_storage_source_id===undefined)return;
  const query={...route.query};delete query.upload;delete query.target_storage_source_id;
  preserveUploadRuntime=true;
  void router.replace({name:'materials',params:{projectId},query});
}
function releaseUploadRuntimeAfterClose(){
  if(uploadView.value?.hasActiveWork?.())return;
  // Only release the image upload initialization host here. ZIP keeps its
  // original host lifetime so local pending files and task mirror survive
  // closing and reopening the upload dialog.
  uploadMounted.images=false;
}
function onUploadDialogClose(){
  uploadDialog.value=false;
  releaseUploadRuntimeAfterClose();
  clearUploadRoute();
}
function closeUploadDialog(){onUploadDialogClose()}
function closeAiCreate(){
  const query={...route.query};delete query.create;delete query.material_scope;delete query.zip_batch;
  void router.replace({name:'materials',params:{projectId},query});
}
function applyUploadIntent(){
  const intent=route.query.upload;
  if(intent!=='1'&&intent!=='zip')return;
  const requestedSource=typeof route.query.target_storage_source_id==='string'?route.query.target_storage_source_id:'';
  if(intent==='zip')goUpload('zip');
  else {if(requestedSource)uploadSource.value=requestedSource;openUploadDialog()}
}
watch(()=>route.query.upload,intent=>{
  if(intent==='1'||intent==='zip')applyUploadIntent();
  else{
    if(uploadDialog.value)uploadDialog.value=false;
    if(preserveUploadRuntime){preserveUploadRuntime=false;return}
    uploadMounted.images=false;uploadMounted.zip=false;
  }
});
watch(uploadKind,kind=>{uploadMounted[kind]=true});
watch(uploadSource,(value,previous)=>{
  if(!uploadMounted.images||value===previous)return;
  if(uploadView.value?.hasActiveWork?.()){
    uploadSource.value=previous;
    uploadSourcesError.value='当前上传仍有未完成或待核验请求，保存位置保持不变。';
    return;
  }
  uploadSourcesError.value='';
  uploadMountKey.value+=1;
});
const context:MaterialContext={
  projectId,projectName:workspace.projects.find(project=>project.id===projectId)?.name||'',actorKey,signal:controller.signal,get:request,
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
      if(route.query.upload==='1'||route.query.upload==='zip')query.upload=String(route.query.upload);
      if(typeof route.query.target_storage_source_id==='string')query.target_storage_source_id=route.query.target_storage_source_id;
      if(typeof route.query.job==='string')query.job=route.query.job;
      if(route.query.create==='1')query.create='1';
      if(typeof route.query.material_scope==='string')query.material_scope=route.query.material_scope;
      if(typeof route.query.zip_batch==='string')query.zip_batch=route.query.zip_batch;
      if(router.resolve({name:'materials',params:{projectId},query}).fullPath!==route.fullPath)
        void router.replace({name:'materials',params:{projectId},query});
    },
  },
  renameMaterial,
  openNativeUpload(source){goUpload('images',source)},
  openNativeZip(){goUpload('zip')},
  openUploadTasks(){void router.push({name:'upload-tasks',params:{projectId},query:{...routeQuery(current),back:materialBack.value}})},
  history,
  legacyMaterials(action,id){
    if(action==='annotate'&&id){openAnnotation(id);return}
    if(action==='upload'){goUpload('images');return}
  },
};
async function renameMaterial(id:string,name:string){
  const result=await request<{ok:boolean;image:{id:string;filename:string}}>(
    `/api/v47/projects/${encodeURIComponent(projectId)}/images/${encodeURIComponent(id)}`,
    {method:'PUT',body:JSON.stringify({name})},
  );
  if(result.ok!==true||result.image?.id!==id||!result.image.filename)throw new Error('改名结果待核对');
  return result.image.filename;
}
function history(id:string,page:number,signal:AbortSignal,algorithmId=''){
  return request<MaterialHistory>(`/api/v62/projects/${encodeURIComponent(projectId)}/training-materials/history`,{
    method:'POST',signal,body:JSON.stringify({image_id:id,algorithm_asset_id:algorithmId,page,page_size:20}),
  });
}
function openAnnotation(image?:string,review=false){
  const query:Record<string,string|string[]>={...routeQuery(current),back:materialBack.value,return_scroll:String(window.scrollY)};
  if(image)query.image=image;
  if(review)query.review='1';
  void router.push({name:'formal-annotation',params:{projectId},query});
}
function annotateSelection(){
  if(storageFailed.value||current.filteredAll||!current.selectedItems.length)return;
  let queue;
  try{queue=startAnnotationQueue(actorKey,projectId)}catch{storageFailed.value=true;return}
  if(!queue||queue.ids.length!==current.selectedItems.length||queue.ids.some((id,index)=>id!==current.selectedItems[index])){
    aiHandoffError.value='当前选择无法恢复。请重新选择要标注的图片。';return;
  }
  void router.push({name:'formal-annotation',params:{projectId},query:{
    ...routeQuery(current),back:materialBack.value,image:queue.ids[0],selected:queue.id,return_scroll:String(window.scrollY),
  }});
}
function pushAiForImage(id:string){
  if(!actorKey||workspace.actorKey!==actorKey)return;
  aiHandoffError.value='';
  void router.push({name:'materials',params:{projectId},
    query:{...routeQuery(current),material_scope:'selected',create:'1'},
    state:{aiCreateSelection:{projectId,actorKey,imageIds:[id],exclusions:[]}}});
}
function pushCleaning(selection:{scope:'SELECTED'|'FILTERED';image_ids?:string[];filters?:Record<string,unknown>;excluded_image_ids?:string[];repository_revision?:number},count:number){
  return router.push({name:'native-cleaning',params:{projectId},
    query:{material_scope:'inherited',back:materialBack.value,...(returnToHref.value?{returnTo:returnToHref.value}:{})},
    state:{cleanMaterialScope:{projectId,actorKey,selection,count}} as unknown as Record<string, never>});
}
function openGovernance(operation:'usage'|'ready'){
  governanceOperation.value=operation;
  governanceScope.value={ids:[...current.selectedItems],filters:{...current.filters},
    excluded:current.filteredAll?[...(current.excludedItems||[])]:undefined,revision:current.selectionRevision};
  governance.value=true;
}
function refreshAiFreezeJournal(){
  const found=readAiSelectionJournal('materials-filtered',projectId,actorKey);
  if(found.state==='pending'){freezePending.value=found.journal;freezeJournalProblem.value='';}
  else if(found.state==='none'){freezePending.value=null;freezeJournalProblem.value='';}
  else {freezePending.value=null;freezeJournalProblem.value=found.message;}
  return found;
}
function currentMaterialsScopeMatches(journal:AiFilteredSelectionJournal){
  if(!current.filteredAll)return false;
  const excluded=[...new Set(current.excludedItems||[])].sort();
  return sameAiSelectionFilters(aiSelectionFilters(current.filters),journal.filters)
    &&JSON.stringify(excluded)===JSON.stringify([...new Set(journal.excluded_image_ids)].sort())
    &&current.selectionRevision===journal.expected_repository_revision
    &&current.resultTotal===journal.expected_count;
}
async function verifyMaterialsActor(){
  if(!actorKey||workspace.actorKey!==actorKey)throw new Error('登录账号已变化，请刷新页面后重新核对。');
  if(workspaceActorKey(await readWorkspaceSession(controller.signal))!==actorKey)
    throw new Error('登录账号已变化，请刷新页面后重新核对。');
}
function materialsFreezeRouteState(journal:AiFilteredSelectionJournal,receipt:AiSelectionReceipt){
  return {aiCreateSelection:{projectId,actorKey,imageIds:[] as string[],frozen:receipt,
    exclusions:[...journal.excluded_image_ids]}} as unknown as Record<string, never>;
}
async function finishMaterialsFreeze(journal:AiFilteredSelectionJournal,receipt:AiSelectionReceipt){
  if(!filteredJournalMatchesReceipt(journal,receipt)){
    freezePending.value=journal;
    aiHandoffError.value='原冻结回执与保存的请求身份、范围或版本不一致，未应用。';
    return false;
  }
  if(!currentMaterialsScopeMatches(journal)){
    freezePending.value=journal;
    aiHandoffError.value='原冻结回执属于先前的筛选和排除范围，当前选择已变化，未覆盖。可保留当前选择或放弃原冻结。';
    return false;
  }
  if(controller.signal.aborted||workspace.actorKey!==actorKey)return false;
  rememberVerifiedSelectionReceipt(projectId,receipt.selection_ref);
  clearAiSelectionJournal('materials-filtered',projectId,journal.request_id);
  freezePending.value=null;freezeJournalProblem.value='';
  await router.push({name:'materials',params:{projectId},
    query:{...routeQuery(current),material_scope:'frozen',create:'1'},
    state:materialsFreezeRouteState(journal,receipt)});
  return true;
}
async function verifyMaterialsFreeze(){
  if(aiHandoffBusy.value)return;
  const found=refreshAiFreezeJournal();
  if(found.state!=='pending'){
    if(found.state!=='none')aiHandoffError.value=found.message;
    return;
  }
  const journal=found.journal;
  aiHandoffBusy.value=true;aiHandoffError.value='';
  try{
    await verifyMaterialsActor();
    const receipt=await readAiSelectionReceipt(projectId,journal.request_id,controller.signal);
    await finishMaterialsFreeze(journal,receipt);
  }catch(cause){
    if(controller.signal.aborted)return;
    aiHandoffError.value=(cause as {httpStatus?:number}).httpStatus===404
      ?'冻结结果待核对：暂未找到原冻结回执，原请求仍保留；请稍后再次“核对原冻结”。'
      :browseError(cause);
  }finally{aiHandoffBusy.value=false}
}
function discardMaterialsFreeze(){
  if(aiHandoffBusy.value)return;
  const found=refreshAiFreezeJournal();
  if(found.state!=='pending')return;
  try{
    clearAiSelectionJournal('materials-filtered',projectId,found.journal.request_id);
    freezePending.value=null;aiHandoffError.value='已明确放弃原冻结待核对；当前选择仍保留，可重新发起冻结。';
  }catch(cause){aiHandoffError.value=browseError(cause)}
}
async function locationFor(action:string){
  if(action==='material-upload'){goUpload('images');return}
  if(action==='material-zip'){goUpload('zip');return}
  if(action==='material-clean'){
    aiHandoffError.value='';
    if(!current.filteredAll&&!current.selectedItems.length){
      await router.push({name:'native-cleaning',params:{projectId},
        query:{back:materialBack.value,...(returnToHref.value?{returnTo:returnToHref.value}:{})}});
      return;
    }
    const {filters:scope,resultTotal}=current;
    const excluded=[...new Set(current.excludedItems||[])];
    if(current.filteredAll&&(!Number.isSafeInteger(resultTotal)||!Number.isSafeInteger(current.selectionRevision)||excluded.length>500||['needs_review','partial'].includes(scope.annotation_state))){
      aiHandoffError.value='当前范围无法安全交给清洗。请刷新并重新全选筛选结果。';return;
    }
    const {label,labels,storage_source_id,...other}=scope;
    const labelList=[...new Set([...(labels||[]),...(label?.trim()?[label.trim()]:[])])].filter(Boolean);
    const serverFilters=Object.fromEntries(Object.entries(other).filter(([,value])=>typeof value==='string'&&value.trim())) as Record<string,unknown>;
    const selection=current.filteredAll?{scope:'FILTERED' as const,filters:{...serverFilters,
      ...(labelList.length?{labels:labelList}:{}),...(storage_source_id.trim()?{storage_source_ids:[storage_source_id.trim()]}:{})},
      excluded_image_ids:excluded,repository_revision:current.selectionRevision}
      :{scope:'SELECTED' as const,image_ids:[...current.selectedItems]};
    const count=current.filteredAll?resultTotal!-excluded.length:current.selectedItems.length;
    if(count<1){aiHandoffError.value='当前选择没有可交给清洗的素材。';return}
    await pushCleaning(selection,count);
    return;
  }
  if(action==='material-negative'){
    aiHandoffError.value='';
    if(current.filteredAll||!current.selectedItems.length){aiHandoffError.value='请先明确勾选要加入负样本池的素材。';return}
    const ids=[...current.selectedItems],revision=current.explicitRevision;
    if(ids.length>200){aiHandoffError.value='一次负样本池成员操作最多 200 张，请缩小明确选择。';return}
    if(storageFailed.value){aiHandoffError.value='浏览器无法保留当前选择，请刷新后重试。';return}
    if(!validMaterialRevision(revision)){aiHandoffError.value='素材库目录修订尚未确认，请刷新后重试。';return}
    let transferId:string;
    try{
      await verifyMaterialsActor();
      const verifiedRevision=await confirmMaterialSelection(projectId,ids,controller.signal);
      if(controller.signal.aborted)return;
      if(verifiedRevision!==revision||current.filteredAll||current.explicitRevision!==revision||
         JSON.stringify([...current.selectedItems].sort())!==JSON.stringify([...ids].sort())){
        aiHandoffError.value='素材库目录或当前选择已变化，请刷新并重新核对后重试。';return;
      }
      transferId=startPoolTransfer(actorKey,projectId,ids,revision).id;
    }catch(cause){
      if(controller.signal.aborted)return;
      aiHandoffError.value=(cause as {name?:string}).name==='QuotaExceededError'
        ?'浏览器无法保存本次转入范围，当前选择已保留，请重试。'
        :'无法核对或保存本次转入范围：'+browseError(cause)+'；当前选择已保留。';
      return;
    }
    await router.push({name:'public-negative-pool',params:{projectId},query:{pool_transfer:transferId,back:materialBack.value,return_scroll:String(window.scrollY),...(returnToHref.value?{returnTo:returnToHref.value}:{})}});
    return;
  }
  if(action==='material-manage'){openGovernance('usage');return}
  if(action==='material-labels'){await router.push({name:'labels',params:{projectId},query:{back:materialBack.value}});return}
  if(action==='material-ai'){
    if(!actorKey||workspace.actorKey!==actorKey||aiHandoffBusy.value)return;
    aiHandoffError.value='';
    const journalLookup=refreshAiFreezeJournal();
    if(journalLookup.state==='pending'){await verifyMaterialsFreeze();return;}
    if(journalLookup.state!=='none'){aiHandoffError.value=journalLookup.message;return;}
    const snapshot=current,imageIds=[...snapshot.selectedItems];
    if(imageIds.length>50000){aiHandoffError.value='一次最多继承 50000 张已选素材，请缩小已选范围。';return}
    aiHandoffBusy.value=true;
    try{
      let frozen:AiSelectionReceipt|undefined;
      const exclusions=[...new Set(snapshot.excludedItems||[])];
      if(snapshot.filteredAll){
        const resultTotal=snapshot.resultTotal,selectionRevision=snapshot.selectionRevision;
        if(!Number.isSafeInteger(resultTotal)||resultTotal!<1||!Number.isSafeInteger(selectionRevision)||exclusions.length>10000)
          throw new Error('请刷新并重新全选筛选结果；AI 冻结范围最多支持 10000 张排除项。');
        const requestId=newAiSelectionRequestId();
        const filtered=aiSelectionFilters(snapshot.filters);
        const journal:AiFilteredSelectionJournal={version:1,kind:'materials-filtered',operation:'filtered',
          request_id:requestId,project_id:projectId,actor_key:actorKey,
          expected_repository_revision:selectionRevision!,expected_count:resultTotal!,created_at:Date.now(),
          filters:filtered,excluded_image_ids:exclusions,
          snapshot:{materials:{excluded_items:exclusions,selection_revision:selectionRevision!,result_total:resultTotal!}}};
        saveAiSelectionJournal(journal);
        freezePending.value=journal;
        let prepared:AiSelectionReceipt;
        try{
          prepared=await freezeAiMaterialsFiltered(projectId,{request_id:requestId,
            expected_repository_revision:selectionRevision!,filters:filtered,
            excluded_image_ids:exclusions},controller.signal);
        }catch(cause){
          if(controller.signal.aborted)return;
          if(isDefiniteAiSelectionRejection(cause)){
            try{clearAiSelectionJournal('materials-filtered',projectId,requestId);freezePending.value=null}
            catch(clearCause){aiHandoffError.value=browseError(clearCause);return}
            throw cause;
          }
          try{
            prepared=await readAiSelectionReceipt(projectId,requestId,controller.signal);
          }catch(readCause){
            if(controller.signal.aborted)return;
            if((readCause as {httpStatus?:number}).httpStatus===404)
              aiHandoffError.value='冻结结果待核对：暂未找到原冻结回执，原请求仍保留；请稍后再次“核对原冻结”。';
            else aiHandoffError.value=browseError(readCause);
            return;
          }
        }
        if(!await finishMaterialsFreeze(journal,prepared))return;
        return;
      }
      if(controller.signal.aborted||workspace.actorKey!==actorKey||JSON.stringify(current)!==JSON.stringify(snapshot))
        throw new Error('当前素材范围已变化，请重新进入。');
      await router.push({name:'materials',params:{projectId},
        query:{...routeQuery(current),material_scope:frozen?'frozen':imageIds.length?'selected':'filters',create:'1'},
        state:frozen||imageIds.length?{aiCreateSelection:{projectId,actorKey,imageIds,frozen,exclusions}} as unknown as Record<string, never>:undefined});
    }catch(cause){if(!controller.signal.aborted)aiHandoffError.value=browseError(cause)}
    finally{aiHandoffBusy.value=false}
    return;
  }
}
function onCard(action:'annotate'|'review'|'ai'|'quality'|'negative',id:string){
  if(action==='annotate'||action==='review'){openAnnotation(id,action==='review');return}
  if(action==='ai'){pushAiForImage(id);return}
  if(action==='quality'){void pushCleaning({scope:'SELECTED',image_ids:[id]},1);return}
  if(action==='negative'){void router.push({name:'public-negative-pool',params:{projectId},query:{material_id:id,back:materialBack.value,return_scroll:String(window.scrollY),...(returnToHref.value?{returnTo:returnToHref.value}:{})}})}
}
function onBulk(action:BulkAction){
  if(action==='annotate'){
    if(current.filteredAll||!current.selectedItems.length){aiHandoffError.value='筛选全选不能直接逐张标注，请保留筛选并明确勾选素材。';return}
    annotateSelection();return;
  }
  if(action==='ai'){void locationFor('material-ai');return}
  if(action==='quality'){void locationFor('material-clean');return}
  if(action==='negative'){void locationFor('material-negative');return}
  if(action==='governance'||action==='classify'){openGovernance('usage');return}
  if(action==='ready'){openGovernance('ready');return}
}
function moreAction(command:string){
  if(command==='refresh'){void library.value?.refresh();return}
  if(command==='upload-tasks'){void router.push({name:'upload-tasks',params:{projectId},query:{...routeQuery(current),back:materialBack.value}});return}
  if(command==='datasets'){openDatasets();return}
  if(command==='public-negative'){void router.push({name:'public-negative-pool',params:{projectId},query:{back:materialBack.value,return_scroll:String(window.scrollY),...(returnToHref.value?{returnTo:returnToHref.value}:{})}});return}
  if(command==='labels'){void locationFor('material-labels');return}
  if(command==='governance'){openGovernance('usage');return}
  if(command==='quality'){void locationFor('material-clean');return}
  if(command==='audit'){auditChoiceOpen.value=true;return}
  if(command==='clear-project'){library.value?.openClearProject()}
}
function focusMoreActions(){
  if(auditNavigating.value){auditNavigating.value=false;return}
  const button=moreActionsButton.value?.$el;
  if(button instanceof HTMLElement&&button.isConnected)button.focus();
}
function openIntegrityMaterialAudit(){
  auditNavigating.value=true;auditChoiceOpen.value=false;
  window.location.assign(integrityHref.value);
}
function openSmartAnalysis(){
  auditNavigating.value=true;auditChoiceOpen.value=false;
  void router.push({name:'quality-centre',params:{projectId},query:{tab:'audit',back:materialBack.value,...(returnToHref.value?{returnTo:returnToHref.value}:{})}});
}
onMounted(()=>{
  refreshAiFreezeJournal();
  applyUploadIntent();
});
</script>

<template>
  <MaterialLibrary ref="library" :context="context" :compact="compact" :restore-scroll="returnScroll" standalone delete-enabled @card="onCard" @bulk="onBulk">
    <template #actions>
      <div class="material-action-group" role="group" aria-label="素材操作">
        <el-button type="primary" :icon="Upload" @click="openUploadDialog">上传素材</el-button>
        <el-dropdown trigger="click" placement="bottom-end" popper-class="material-more-menu" @command="moreAction">
          <el-button ref="moreActionsButton">更多操作<el-icon class="el-icon--right"><ArrowDown/></el-icon></el-button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="upload-tasks">上传任务</el-dropdown-item>
              <el-dropdown-item command="refresh">刷新素材</el-dropdown-item>
              <el-dropdown-item command="datasets" divided>数据集目录</el-dropdown-item>
              <el-dropdown-item command="public-negative">项目公共负样本池</el-dropdown-item>
              <el-dropdown-item command="labels">标签管理</el-dropdown-item>
              <el-dropdown-item command="governance" divided>素材治理</el-dropdown-item>
              <el-dropdown-item command="quality">素材清洗</el-dropdown-item>
              <el-dropdown-item command="audit">质量与完整性审计</el-dropdown-item>
              <el-dropdown-item command="clear-project" divided class="danger-item">清空项目素材库</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>
    </template>
    <template #notices>
      <el-alert v-if="storageFailed" title="浏览器无法保留选择，刷新或离开页面后需重新核对。" type="warning" :closable="false"/>
      <div v-if="freezePending" class="ai-freeze-pending" role="status">
        <el-alert title="冻结结果待核对" type="warning" :closable="false"/>
        <p>原冻结请求 {{ freezePending.request_id }}；只按原请求核对，未重新发送。</p>
        <el-button :loading="aiHandoffBusy" @click="verifyMaterialsFreeze">核对原冻结</el-button>
        <el-button :disabled="aiHandoffBusy" @click="discardMaterialsFreeze">放弃原冻结</el-button>
      </div>
      <el-alert v-else-if="freezeJournalProblem" :title="freezeJournalProblem" type="warning" :closable="false"/>
      <el-alert v-if="aiHandoffError" :title="aiHandoffError" type="error" :closable="false"/>
    </template>
  </MaterialLibrary>
  <MaterialBatchGovernance v-if="governanceScope" v-model:open="governance" :project-id="projectId" :actor-key="actorKey"
    :initial-operation="governanceOperation"
    :ids="governanceScope.ids" :filters="governanceScope.filters" :filter-exclusions="governanceScope.excluded" :filter-revision="governanceScope.revision" @changed="library?.refresh()" />
  <MaterialDatasets v-model:open="datasets" :project-id="projectId" :actor-key="actorKey"
    :selected="datasetSelection" :filters="datasetFilters" :filter-exclusions="datasetExclusions" @changed="library?.refresh()" />
  <el-dialog v-model="uploadDialog" title="上传素材" width="min(780px,calc(100vw - 32px))" align-center append-to-body class="material-upload-dialog" :destroy-on-close="false" @close="onUploadDialogClose">
    <div class="upload-kind-tabs" role="tablist" aria-label="上传方式">
      <button type="button" role="tab" :aria-selected="uploadKind==='images'" :class="{active:uploadKind==='images'}" @click="uploadKind='images'"><el-icon><Upload/></el-icon><span>图片上传</span></button>
      <button type="button" role="tab" :aria-selected="uploadKind==='zip'" :class="{active:uploadKind==='zip'}" @click="uploadKind='zip'"><el-icon><Files/></el-icon><span>ZIP 导入</span></button>
    </div>
    <div v-if="uploadMounted.images" v-show="uploadKind==='images'" role="tabpanel" aria-label="图片上传" class="upload-panel">
      <div class="upload-location">
        <label for="material-upload-source">保存位置</label>
        <el-select id="material-upload-source" v-model="uploadSource" aria-label="保存位置" :disabled="!uploadSourceOptions().length">
          <el-option v-for="row in uploadSourceOptions()" :key="row.id" :label="row.name" :value="row.id"/>
          <el-option v-if="uploadSourcesError&&uploadSource&&!uploadSourceOptions().some(row=>row.id===uploadSource)" :label="`原保存位置（不可用：${uploadSource}）`" :value="uploadSource" disabled/>
        </el-select>
        <el-button v-if="uploadSourcesFailed" size="small" @click="retryUploadSources">重新读取保存位置</el-button>
        <el-alert v-if="uploadSourcesError" :title="uploadSourcesError" type="warning" :closable="false"/>
      </div>
      <MaterialUploadView ref="uploadView" :key="'images-'+uploadMountKey" embedded :target-source="uploadSource" @close="closeUploadDialog" @selected="onUploadedSelection"/>
    </div>
    <div v-if="uploadMounted.zip" v-show="uploadKind==='zip'" role="tabpanel" aria-label="ZIP 导入" class="upload-panel upload-panel-zip">
      <p class="upload-fixed-location">保存位置：<strong>平台本地存储</strong></p>
      <ZipImportView/>
    </div>
    <template #footer><el-button @click="closeUploadDialog">关闭</el-button></template>
  </el-dialog>
  <AiCreateDialog v-model="aiCreateOpen"/>
  <el-dialog v-model="auditChoiceOpen" title="质量与完整性审计" width="min(560px,calc(100vw - 32px))" align-center append-to-body
    class="material-audit-choice-dialog" :close-on-click-modal="false" @closed="focusMoreActions">
    <div class="audit-entry-options" role="group" aria-label="质量与完整性审计入口">
      <button type="button" class="audit-entry-option" aria-label="重复与异常素材" @click="openIntegrityMaterialAudit">
        <strong>重复与异常素材</strong>
        <span>查看重复、缺失和异常素材及处理范围。</span>
      </button>
      <button type="button" class="audit-entry-option" aria-label="智能分析" @click="openSmartAnalysis">
        <strong>智能分析</strong>
        <span>查看只读分析候选并人工复核。</span>
      </button>
    </div>
    <template #footer><el-button @click="auditChoiceOpen=false">取消</el-button></template>
  </el-dialog>
</template>

<style scoped>
.material-action-group{display:flex;align-items:center;flex-wrap:wrap;gap:8px}
.material-action-group :deep(.el-button){margin:0}
.upload-location{display:grid;gap:8px;margin-bottom:14px}
.upload-location label{font-size:13px;font-weight:600;color:var(--ui-text)}
.upload-location p{margin:0;color:var(--workspace-muted);font-size:12px;line-height:1.5}
.upload-kind-tabs{display:flex;gap:4px;margin-bottom:12px;border-bottom:1px solid var(--ui-border-soft)}
.upload-kind-tabs button{display:inline-flex;align-items:center;gap:6px;min-height:36px;padding:0 12px;border:0;border-bottom:2px solid transparent;background:transparent;color:var(--ui-text-secondary);font:inherit;font-size:13px;cursor:pointer}
.upload-kind-tabs button:hover{color:var(--ui-text);background:var(--ui-action-neutral-hover)}
.upload-kind-tabs button.active{color:var(--ui-primary-strong);border-bottom-color:var(--ui-primary);font-weight:650}
.upload-kind-tabs button:focus-visible{outline:2px solid var(--ui-focus);outline-offset:-2px}
.upload-panel{min-inline-size:0;padding-top:2px}
.upload-panel-zip{border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-panel);padding:12px}
.upload-fixed-location{margin:0 0 10px;font-size:12px;color:var(--workspace-muted)}
.audit-entry-options{display:grid;gap:10px}
.audit-entry-option{display:grid;gap:4px;width:100%;padding:13px 15px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-control);background:var(--workspace-surface,#fff);color:var(--ui-text);font:inherit;text-align:left;cursor:pointer}
.audit-entry-option:hover{border-color:var(--ui-primary);background:var(--ui-action-neutral-hover)}
.audit-entry-option:focus-visible{outline:2px solid var(--ui-focus);outline-offset:2px}
.audit-entry-option strong{font-size:14px;font-weight:650}
.audit-entry-option span{font-size:12.5px;line-height:1.55;color:var(--ui-text-secondary)}
</style>
<style>
.material-more-menu .danger-item{color:var(--el-color-danger)}
</style>
