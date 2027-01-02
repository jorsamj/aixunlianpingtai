<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,reactive,ref,watch} from 'vue';
import {useRoute,useRouter} from 'vue-router';
import {cleaningApi,type CleaningAudit,type CleaningConfirmation,type CleaningItem,type CleaningResult,type CleaningRuntime,type CleaningTask} from '../api/cleaning';
import {materialsApi,materialMediaUrl} from '../api/materials';
import MaterialPreview from '../components/MaterialPreview.vue';
import {browseError} from '../api/model-browse';
import {request} from './http';
import {readWorkspaceSession,useWorkspace,workspaceActorKey} from './main';
import {useMaterialDelete} from '../composables/useMaterialDelete';
import {getMaterialBatch,type MaterialBatchTask} from '../api/material-batches';
import type {MaterialBatchSelection} from '../api/material-batches';
import {cleanScopeRequest,cleanTaskView} from '../../../static/modules/cleaning.js';

const route=useRoute(),router=useRouter(), projectId=String(route.params.projectId);
function resultImage(row:CleaningItem){
  return {id:row.image_id,filename:row.name||row.filename||row.image_id,thumbnail_url:row.thumbnail_url,
    content_url:row.preview_stale?'':materialMediaUrl(row.url,projectId,row.image_id,'content'),content_sha256:row.content_sha256};
}
function resultOriginal(row:CleaningItem){
  const url=materialMediaUrl(row.url,projectId,row.image_id,'content');
  if(row.preview_stale||!url)return '';
  if(!row.content_sha256||!(/^[a-f0-9]{64}$/).test(row.content_sha256))return url;
  const parsed=new URL(url,location.origin);
  parsed.searchParams.set('expected_sha256',row.content_sha256);
  return parsed.pathname+parsed.search;
}
const actor=useWorkspace().actorKey;
const inheritedRequested=route.query.material_scope==='inherited';
const incoming=history.state?.cleanMaterialScope;
const inherited: {selection:MaterialBatchSelection;count:number}|undefined=
  inheritedRequested&&actor&&incoming?.actorKey===actor&&incoming?.projectId===projectId
  &&Number.isSafeInteger(incoming.count)&&incoming.count>0
  &&(incoming.selection?.scope==='SELECTED'||(incoming.selection?.scope==='FILTERED'
    &&Number.isSafeInteger(incoming.selection.repository_revision)))?incoming:undefined;
const lifetime=new AbortController(), api=cleaningApi(projectId,lifetime.signal);
const materials=materialsApi({projectId,get:request,signal:lifetime.signal,memory:{}});
const rows=ref<CleaningTask[]>([]), selected=ref(String(route.query.task_id||'')), detail=ref<CleaningResult|null>(null);
const createdAtFormat=new Intl.DateTimeFormat('zh-CN',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
function createdAt(value?:string){
  const timestamp=Date.parse(value||'');
  return Number.isFinite(timestamp)?createdAtFormat.format(timestamp):'未提供';
}
const failure=ref<MaterialBatchTask>();
const removalReceipt=ref<MaterialBatchTask>();
const task=computed(()=>rows.value.find(row=>row.id===selected.value));
const form=ref(!!inherited), error=ref(''), notice=ref(''), noticeTone=ref<'success'|'warning'|'error'|'info'>('success'), busy=ref(false), refreshing=ref(false), checking=ref(false);
const preflightError=ref('');
const uncertain=ref(false), confirmationUnknown=ref('');
const createKey='clean-create:'+JSON.stringify([actor,projectId]);
const keepKey=(id:string)=>'clean-confirm:'+JSON.stringify([actor,projectId,id]);
try{uncertain.value=sessionStorage.getItem(createKey)==='pending'}catch{uncertain.value=true}
const deleteSelection=ref<string[]>([]);
const linkedDelete=ref<{planId:string;ids:string[];confirmationPending?:boolean}>();
const linkInvalid=ref(false);
const deletion=useMaterialDelete({enabled:()=>!!actor,projectId:()=>projectId,actorKey:()=>actor,onSettled:()=>{}});
const linkKey=(id:string)=>'clean-delete:'+JSON.stringify([actor,projectId,id]);
function loadLink(){
  linkedDelete.value=undefined;
  linkInvalid.value=false;
  if(!task.value)return;
  try{
    if(task.value.status==='done')sessionStorage.removeItem(keepKey(task.value.id));
    confirmationUnknown.value=sessionStorage.getItem(keepKey(task.value.id))==='pending'?task.value.id:'';
    const raw=localStorage.getItem(linkKey(task.value.id));
    if(!raw)return;
    const value=JSON.parse(raw);
    if(typeof value.planId!=='string'||!value.planId||!Array.isArray(value.ids)||!value.ids.length
      ||value.ids.some((id:unknown)=>typeof id!=='string'||!id)||new Set(value.ids).size!==value.ids.length)
      throw new Error('删除任务恢复记录不完整，请核对删除任务记录');
    linkedDelete.value=value;
  }catch(cause){linkInvalid.value=true;reportError(cause)}
}
async function verifyActor(){
  if(!actor||workspaceActorKey(await readWorkspaceSession(lifetime.signal))!==actor)
    throw new Error('清洗会话已切换，请重新打开任务');
}
const runtime=ref<CleaningRuntime|null>(null);
let timer:ReturnType<typeof setTimeout>|undefined, checkGeneration=0, resultGeneration=0, auditGeneration=0, pickerGeneration=0;
let pickerTimer:ReturnType<typeof setTimeout>|undefined,pickerController:AbortController|undefined;
const scope=ref<'all'|'selected'|'labels'>('all'), annotation=ref('all'), labelCodes=ref<string[]>([]);
const imageIds=ref<string[]>([]), pickerQuery=ref(''), appliedQuery=ref(''), pickerPage=ref(1), pickerTotal=ref(1);
const datasetId=ref(''),datasets=ref<{id:string;name:string}[]>([]);
const pickerRows=ref<{id:string;filename:string}[]>([]);
const labelChoices=ref<NonNullable<CleaningRuntime['label_counts']>>({});
const filtered=ref(false);
const excludedIds=ref<string[]>([]);
const maximumExclusions=500;
const execution=ref<'local'|'agent'>('local'), scheduling=ref<'auto'|'node'>('auto'), node=ref(''), queue=ref<'normal'|'front'|'preempt'>('normal');
const rules=reactive({exact_duplicate:true,near_duplicate:true,low:true,high:false,blur_check:true,brightness_check:false,corrupt_check:true});
const thresholds=reactive({min_width:320,min_height:240,max_width:10000,max_height:10000,near_duplicate_hamming:5,blur_min_laplacian:45,brightness_min:15,brightness_max:245});
const ruleLabels={exact_duplicate:'重复图',near_duplicate:'近似重复',low:'分辨率过低',high:'分辨率过高',blur_check:'疑似模糊',brightness_check:'过暗 / 过亮',corrupt_check:'图片损坏'};
const thresholdLabels={min_width:'最小宽度',min_height:'最小高度',max_width:'最大宽度',max_height:'最大高度',near_duplicate_hamming:'近似重复距离',blur_min_laplacian:'模糊阈值',brightness_min:'最低亮度',brightness_max:'最高亮度'};
const resultTab=ref('image'), resultFilter=ref('all'), issueFilter=ref(''), resultPage=ref(1);
type ResultIdentity={taskId:string;page:number;review:string;issue:string};
const resultLoading=ref(false), resultError=ref('');
const resultData=ref<ResultIdentity|null>(null), resultRequest=ref<ResultIdentity|null>(null);
const resultPreviewId=ref('');
const resultPreviewIndex=computed(()=>detail.value?.result.items.findIndex(row=>row.image_id===resultPreviewId.value)??-1);
const resultPreview=computed(()=>resultPreviewIndex.value>=0?detail.value?.result.items[resultPreviewIndex.value]:undefined);
const resultIdentityKey=(value:ResultIdentity|null)=>value?JSON.stringify([value.taskId,value.page,value.review,value.issue]):'';
const resultDataMatches=computed(()=>!!task.value&&!!detail.value&&detail.value.task.id===task.value.id&&!!resultData.value
  &&resultData.value.taskId===task.value.id&&resultData.value.page===resultPage.value
  &&resultData.value.review===resultFilter.value&&resultData.value.issue===issueFilter.value);
const resultCurrent=computed(()=>resultDataMatches.value&&resultIdentityKey(resultData.value)===resultIdentityKey(resultRequest.value)
  &&!resultLoading.value&&!resultError.value);
const resultHasDataForTask=computed(()=>!!task.value&&!!detail.value&&detail.value.task.id===task.value.id
  &&resultData.value?.taskId===task.value.id);
const audit=ref<CleaningAudit|null>(null), auditPage=ref(1),auditLoading=ref(false);
const auditError=ref(''),auditRequestedPage=ref(1);
const auditCells=computed(()=>audit.value?.heatmap?.cells||[]);
const auditMaximum=computed(()=>Math.max(1,...auditCells.value));
const active=(row:CleaningTask)=>cleanTaskView(row).active;
const reviewable=(row:CleaningTask)=>['awaiting_confirmation','done'].includes(row.status);
const retriable=(row:CleaningTask)=>cleanTaskView(row).canRetry;
// Mutually exclusive task states for the list summary; an active task that is
// stopping is not reported as done and a cancellation is not a failure.
const statusTone=(status?:string)=>status==='done'?'success':status==='failed'?'danger'
  :status==='awaiting_confirmation'?'warning':status==='running'?'info':'info';
const taskBreakdown=computed(()=>{
  const list=rows.value;
  const bucket=(statuses:string[])=>list.filter(row=>statuses.includes(String(row.status||''))).length;
  return [
    {label:'排队',count:bucket(['queued','waiting_resource'])},
    {label:'运行中',count:bucket(['running','preparing'])},
    {label:'待确认',count:bucket(['awaiting_confirmation'])},
    {label:'已完成',count:bucket(['done'])},
    {label:'失败',count:bucket(['failed'])},
    {label:'已停止',count:bucket(['cancelled'])},
  ];
});
const reportError=(cause:unknown)=>{if(!lifetime.signal.aborted)error.value=browseError(cause)};
type ConfirmationOutcome={state:'success'|'partial'|'failed';processed:string[];failed:{id:string;errors:string[]}[];deleted:number};
function readConfirmation(result:CleaningConfirmation|undefined,expectedPlanId?:string):ConfirmationOutcome|null{
  if(!result||typeof result.ok!=='boolean'||!Array.isArray(result.processed_ids)
    ||result.processed_ids.some(id=>typeof id!=='string'||!id)||new Set(result.processed_ids).size!==result.processed_ids.length)return null;
  if(expectedPlanId&&result.deletion_plan_id!==expectedPlanId)return null;
  const failedRaw=result.failed_items??[];
  if(!Array.isArray(failedRaw)||failedRaw.some(item=>!item||typeof item!=='object'))return null;
  const failed=failedRaw.map(item=>{
    const errors=Array.isArray(item.errors)?item.errors.filter(value=>typeof value==='string'):[];
    return {id:String(item.id||'未提供 ID'),errors};
  });
  if(result.ok&&failed.length)return null;
  if(!result.ok&&!failed.length)return null;
  const deleted=typeof result.deleted==='number'&&Number.isSafeInteger(result.deleted)&&result.deleted>=0?result.deleted:0;
  return {state:result.ok?'success':result.processed_ids.length?'partial':'failed',
    processed:[...result.processed_ids],failed,deleted};
}
function confirmationNotice(outcome:ConfirmationOutcome){
  noticeTone.value=outcome.state==='success'?'success':outcome.state==='partial'?'warning':'error';
  if(outcome.state==='success')return `已确认清洗，${outcome.processed.length} 张素材进入已处理。`;
  if(outcome.state==='partial')return `部分成功：${outcome.processed.length} 张素材进入已处理，${outcome.failed.length} 项失败未标为已处理；请核对失败项后重试。`;
  return `清洗确认失败：${outcome.failed.length} 项失败，未把失败素材标为已处理；请核对后重试。`;
}

function selection(repositoryRevision?:number){
  if(inherited)return {selection_mode:'selected',clean_scope:'all',image_ids:[],
    selection_spec:{...inherited.selection,...(repositoryRevision!==undefined?{repository_revision:repositoryRevision}:{})}};
  const result=cleanScopeRequest(scope.value,imageIds.value,{labels:labelCodes.value,annotationState:annotation.value,
    filters:{...(scope.value==='selected'&&filtered.value?{query:appliedQuery.value}:{}),...(scope.value==='selected'&&datasetId.value?{dataset_id:datasetId.value}:{})},
    selectionMode:filtered.value?'filtered':'explicit',excludedIds:excludedIds.value});
  return {...result, selection_spec:{...result.selection_spec,
    ...(repositoryRevision!==undefined?{repository_revision:repositoryRevision}:{})}};
}
async function preflight(){
  const generation=++checkGeneration;
  runtime.value=null;
  preflightError.value='';
  checking.value=false;
  if(!form.value)return;
  if((inheritedRequested&&!inherited)||(!inherited&&scope.value==='selected'&&!filtered.value&&!imageIds.value.length))return;
  checking.value=true;
  try{
    const hasLabels=scope.value!=='labels'||labelCodes.value.length>0;
    const result=await api.preflight(hasLabels?selection():{selection_mode:'all',clean_scope:'all'});
    if(generation===checkGeneration){
      if(result.label_counts)labelChoices.value=result.label_counts;
      if(!hasLabels)return;
      if(inherited&&(result.selected_count!==inherited.count||!Number.isSafeInteger(result.repository_revision)
        ||(inherited.selection.scope==='FILTERED'&&result.repository_revision!==inherited.selection.repository_revision))){
        preflightError.value='继承范围或版本已变化，请返回素材库刷新并重新全选。';
        return;
      }
      runtime.value=result;
      if(!result.agent_available)execution.value='local';
      if(!result.eligible_nodes?.some(row=>row.node_id===node.value))node.value=result.eligible_nodes?.[0]?.node_id||'';
    }
  }catch(cause){if(generation===checkGeneration&&!lifetime.signal.aborted)preflightError.value=browseError(cause)}
  finally{if(generation===checkGeneration)checking.value=false}
}
async function loadPicker(page=1){
  const generation=++pickerGeneration;
  pickerController?.abort();
  const controller=new AbortController();
  pickerController=controller;
  const abort=()=>controller.abort();
  lifetime.signal.addEventListener('abort',abort,{once:true});
  try{
    const result=await materials.list({query:appliedQuery.value,label:'',annotation_state:annotation.value==='all'?'':annotation.value,processing_status:'',
      dataset_id:datasetId.value,quality_status:'',storage_source_id:'',source_batch_id:'',created_from:'',created_to:''},page,controller.signal);
    if(generation===pickerGeneration&&!controller.signal.aborted){
      pickerRows.value=result.items;
      pickerPage.value=result.page;
      pickerTotal.value=result.total_pages;
    }
  }catch(cause){if(generation===pickerGeneration&&!controller.signal.aborted)reportError(cause)}
  finally{
    lifetime.signal.removeEventListener('abort',abort);
    if(pickerController===controller)pickerController=undefined;
  }
}
async function loadDatasets(){
  if(datasets.value.length)return;
  try{
    const directory=await request<{project_id:string;items:{id:string;name:string}[]}>(
      `/api/projects/${encodeURIComponent(projectId)}/datasets?directory_only=true`,{signal:lifetime.signal});
    if(directory.project_id===projectId)datasets.value=directory.items;
  }catch(cause){reportError(cause)}
}
function changeDataset(){
  clearTimeout(pickerTimer);
  imageIds.value=[];
  clearFilteredSelection();
  void loadPicker();
}
function searchPicker(){
  clearTimeout(pickerTimer);
  if(!form.value||scope.value!=='selected')return;
  clearFilteredSelection();
  appliedQuery.value=pickerQuery.value.trim();
  void loadPicker();
}
function schedulePickerSearch(){
  clearTimeout(pickerTimer);
  pickerTimer=setTimeout(searchPicker,300);
}
function toggleImage(id:string){
  if(filtered.value){
    if(excludedIds.value.includes(id))excludedIds.value=excludedIds.value.filter(value=>value!==id);
    else if(excludedIds.value.length<maximumExclusions)excludedIds.value=[...excludedIds.value,id];
    return;
  }
  imageIds.value=imageIds.value.includes(id)?imageIds.value.filter(value=>value!==id):[...imageIds.value,id];
}
function selectPage(){
  if(filtered.value){
    const visibleIds=new Set(pickerRows.value.map(row=>row.id));
    excludedIds.value=excludedIds.value.filter(id=>!visibleIds.has(id));
    return;
  }
  imageIds.value=[...new Set([...imageIds.value,...pickerRows.value.map(row=>row.id)])];
}
function invertPage(){
  const ids=new Set(filtered.value?excludedIds.value:imageIds.value);
  for(const {id} of pickerRows.value)if(ids.has(id))ids.delete(id);else ids.add(id);
  if(filtered.value){
    if(ids.size>maximumExclusions){error.value='最多排除 500 张素材';return;}
    excludedIds.value=[...ids];
  }else imageIds.value=[...ids];
}
function clearFilteredSelection(){
  filtered.value=false;
  excludedIds.value=[];
  pickerRows.value=[];
}
async function loadResult(row:CleaningTask,page=resultPage.value,range?:{review?:string;issue?:string}){
  const generation=++resultGeneration;
  const request:ResultIdentity={taskId:row.id,page,review:range?.review??resultFilter.value,issue:range?.issue??issueFilter.value};
  resultRequest.value=request;
  resultLoading.value=true;resultError.value='';
  try{
    const value=await api.result(row.id,request.page,request.review,request.issue,false);
    if(generation!==resultGeneration||selected.value!==row.id)return;
    if(value.task.id!==row.id)throw new Error('清洗结果身份不一致');
    resultPage.value=value.result.page;
    detail.value=value;
    const data:ResultIdentity={taskId:row.id,page:value.result.page,review:request.review,issue:request.issue};
    resultData.value=data;resultRequest.value=data;
  }catch(cause){if(generation===resultGeneration){resultError.value=browseError(cause);resultRequest.value=request}}
  finally{if(generation===resultGeneration)resultLoading.value=false}
}
function openResultPreview(row:CleaningItem){if(resultOriginal(row))resultPreviewId.value=row.image_id}
function closeResultPreview(){resultPreviewId.value=''}
function shiftResultPreview(delta:-1|1){
  const next=resultPreviewIndex.value+delta;
  if(next>=0&&next<(detail.value?.result.items.length||0))resultPreviewId.value=detail.value!.result.items[next].image_id;
}
function retryResult(){
  const row=task.value, request=resultRequest.value;
  if(!row||!request||request.taskId!==row.id||resultLoading.value||busy.value)return;
  void loadResult(row,request.page,{review:request.review,issue:request.issue});
}
async function loadAudit(page:number){
  if(!task.value)return;
  const id=task.value.id, generation=++auditGeneration;
  auditRequestedPage.value=page;
  auditLoading.value=true;
  auditError.value='';
  try{
    const value=await api.audit(id,page);
    if(generation===auditGeneration&&selected.value===id){audit.value=value;auditPage.value=page}
  }catch(cause){if(generation===auditGeneration)auditError.value=browseError(cause)}
  finally{if(generation===auditGeneration)auditLoading.value=false}
}
function selectTask(row:CleaningTask){
  ++resultGeneration;
  ++auditGeneration;
  selected.value=row.id;
  detail.value=null;
  failure.value=undefined;
  removalReceipt.value=undefined;
  deleteSelection.value=[];
  audit.value=null;
  auditLoading.value=false;
  auditError.value='';
  auditRequestedPage.value=1;
  resultLoading.value=false;
  resultError.value='';
  resultData.value=null;
  resultRequest.value=null;
  resultTab.value='image';
  resultFilter.value='all';
  issueFilter.value='';
  resultPage.value=1;
  loadLink();
  if(reviewable(row))void loadResult(row);
}
async function readFailure(){
  const id=task.value?.id;
  if(!id)return;
  try{
    const value=await getMaterialBatch(projectId,id,lifetime.signal);
    if(value.project_id!==projectId||value.task_id!==id||value.operation!=='CLEAN')throw new Error('清洗诊断任务身份不一致');
    if(selected.value===id)failure.value=value;
  }catch(cause){reportError(cause)}
}
async function refresh(){
  if(refreshing.value)return;
  refreshing.value=true;
  clearTimeout(timer);
  try{
    rows.value=(await api.list()).items;
    const refreshKnown=task.value?.id;
    if(refreshKnown&&linkedDelete.value===undefined)loadLink();
    if(task.value&&reviewable(task.value)&&(detail.value?.task.status!==task.value.status||detail.value?.task.id!==task.value.id))await loadResult(task.value);
    if(task.value?.status==='done'&&confirmationUnknown.value===task.value.id){
      sessionStorage.removeItem(keepKey(task.value.id));confirmationUnknown.value='';
    }
  }catch(cause){reportError(cause)}
  finally{
    refreshing.value=false;
    if(!lifetime.signal.aborted&&rows.value.some(active))timer=setTimeout(()=>void refresh(),2500);
  }
}
async function submit(){
  const checkedScope=runtime.value;
  if(busy.value||uncertain.value||!checkedScope?.selected_count)return;
  const checkedSelection=selection(checkedScope.repository_revision);
  busy.value=true;
  error.value='';
  notice.value='';
  noticeTone.value='success';
  try{
    await verifyActor();
    const isAgent=execution.value==='agent';
    const assigned=isAgent&&scheduling.value==='node';
    const target=checkedScope.eligible_nodes?.find(row=>row.node_id===node.value);
    if(isAgent&&(!checkedScope.agent_available||(assigned&&!target)))
      throw Object.assign(new Error('当前无可用清洗节点，请重新核对范围'),{httpStatus:409});
    if(assigned&&queue.value==='preempt'&&target?.idle===false&&!target.preemptible)
      throw Object.assign(new Error('该节点当前任务不支持安全抢占'),{httpStatus:409});
    const {low,high,...checks}=rules;
    const scopeLabel={all:'全部图片',selected:'选定图片',labels:'选定标签'};
    sessionStorage.setItem(createKey,'pending');
    const row=await api.create({
      ...checkedSelection,...checks,...thresholds,
      min_width:low?thresholds.min_width:0,min_height:low?thresholds.min_height:0,
      max_width:high?thresholds.max_width:999999,max_height:high?thresholds.max_height:999999,
      execution_mode:execution.value,scheduling_mode:isAgent?scheduling.value:'auto',
      target_node_id:assigned?node.value:'',queue_policy:assigned&&!(queue.value==='preempt'&&target?.idle)?queue.value:'normal',
      task_name:'自动清洗-'+scopeLabel[scope.value]+'-'+new Date().toLocaleDateString(),
    });
    if(!row.id)throw new Error('创建回执缺少任务身份');
    sessionStorage.removeItem(createKey);
    form.value=false;
    if(!rows.value.some(item=>item.id===row.id))rows.value=[row,...rows.value];
    selectTask(row);
    await refresh();
  }catch(cause){
    const status=(cause as {httpStatus?:number})?.httpStatus;
    uncertain.value=!(status&&status>=400&&status<500);
    if(!uncertain.value)sessionStorage.removeItem(createKey);
    reportError(cause);
    if(uncertain.value)await refresh();
    else if(status===409)await preflight();
  }finally{busy.value=false}
}
async function action(kind:'stop'|'retry'|'keep'){
  const row=task.value;
  if(busy.value||!row)return;
  if(kind==='keep'&&(row.status!=='awaiting_confirmation'||detail.value?.task.id!==row.id||confirmationUnknown.value===row.id
    ||linkedDelete.value||deletion.state.dialog||!resultCurrent.value))return;
  if(kind==='keep'&&!window.confirm('确认保留本次全部素材，并将有效清洗范围标记为已处理？'))return;
  if(kind==='stop'&&!window.confirm('确认停止当前清洗任务？'))return;
  busy.value=true;
  error.value='';
  notice.value='';
  noticeTone.value='success';
  try{
    await verifyActor();
    if(kind==='stop')await api.stop(row.id);
    if(kind==='retry'){
      const result=await api.retry(row.id);
      selected.value=result.task_id||row.id;
    }
    if(kind==='keep'){
      sessionStorage.setItem(keepKey(row.id),'pending');
      const result=await api.confirm(row.id,[]);
      const outcome=readConfirmation(result);
      if(!outcome)throw new Error('清洗确认回执无效');
      notice.value=confirmationNotice(outcome);
      if(outcome.state==='success')confirmationUnknown.value=row.id;
      else{
        confirmationUnknown.value='';
        sessionStorage.removeItem(keepKey(row.id));
      }
    }
  }catch(cause){
    const status=(cause as {httpStatus?:number})?.httpStatus;
    if(kind==='keep'){
      if(status&&status>=400&&status<500)sessionStorage.removeItem(keepKey(row.id));
      else confirmationUnknown.value=row.id;
    }
    reportError(cause);
  }finally{await refresh();busy.value=false}
}
function toggleDeletion(row:CleaningItem,value:unknown){
  if(!resultCurrent.value)return;
  deleteSelection.value=value===true?[...new Set([...deleteSelection.value,row.image_id])]:deleteSelection.value.filter(id=>id!==row.image_id);
}
async function prepareDeletion(){
  if(busy.value||linkInvalid.value||!deleteSelection.value.length||linkedDelete.value||task.value?.status!=='awaiting_confirmation'||!resultCurrent.value)return;
  await deletion.prepareMany(deleteSelection.value);
}
async function submitDeletion(){
  const row=task.value,preview=deletion.state.estimate?.deletion_preview;
  if(!row||row.status!=='awaiting_confirmation'||!preview||busy.value||linkedDelete.value||!resultCurrent.value)return;
  busy.value=true;error.value='';
  try{
    await verifyActor();
    const link={planId:preview.plan_id,ids:[...deletion.state.targetIds]};
    const validation=await api.confirm(row.id,link.ids,link.planId,true);
    if(!validation.ok||validation.deletion_plan_id!==link.planId)throw new Error('清洗与删除预检身份不一致');
    localStorage.setItem(linkKey(row.id),JSON.stringify(link));
    linkedDelete.value=link;
    await deletion.confirm();
    if(!deletion.state.task&&!deletion.state.pendingPlanId&&!deletion.state.unknown){
      localStorage.removeItem(linkKey(row.id));linkedDelete.value=undefined;
    }
  }catch(cause){reportError(cause)}
  finally{busy.value=false}
}
async function refreshAfterUnknown(){
  await refresh();
  const link=linkedDelete.value, current=task.value;
  // An explicit refresh is the user's verification step: only then may a lost-ACK
  // marker be cleared, and only when the authoritative task is terminal.
  if(link?.confirmationPending&&current?.status==='done'){
    const cleared={...link};delete cleared.confirmationPending;
    localStorage.setItem(linkKey(current.id),JSON.stringify(cleared));linkedDelete.value=cleared;
    noticeTone.value='success';
    notice.value='确认已由服务端完成，已按任务终态核验。';
  }
}
async function acknowledgeRemaining(){
  const row=task.value,link=linkedDelete.value;
  if(busy.value||!row||!link||link.confirmationPending||row.status!=='awaiting_confirmation')return;
  busy.value=true;error.value='';
  try{
    await verifyActor();
    await readRemovalReceipt(link);
    const pending={...link,confirmationPending:true};
    localStorage.setItem(linkKey(row.id),JSON.stringify(pending));linkedDelete.value=pending;
    const result=await api.confirm(row.id,link.ids,link.planId);
    const outcome=readConfirmation(result,link.planId);
    if(!outcome)throw new Error('清洗确认回执无效');
    const settled={...link};delete settled.confirmationPending;
    localStorage.setItem(linkKey(row.id),JSON.stringify(settled));linkedDelete.value=settled;
    if(outcome.state==='success'){
      noticeTone.value='success';
      notice.value='已确认其余 '+outcome.processed.length+' 张。已排除 '+link.ids.length+' 张，按原删除任务回执核算。';
    }else notice.value=confirmationNotice(outcome);
  }catch(cause){
    const status=(cause as {httpStatus?:number})?.httpStatus;
    if(status&&status>=400&&status<500&&linkedDelete.value?.confirmationPending){
      localStorage.setItem(linkKey(row.id),JSON.stringify(link));linkedDelete.value=link;
    }
    reportError(cause);
  }finally{await refresh();busy.value=false}
}
async function readRemovalReceipt(link=linkedDelete.value){
  if(!link)return;
  const receipt=await getMaterialBatch(projectId,link.planId,lifetime.signal);
  if(receipt.task_id!==link.planId||receipt.project_id!==projectId||receipt.operation!=='DELETE_INDEX'||receipt.total!==link.ids.length)
    throw Object.assign(new Error('删除任务身份或冻结数量不一致，请核验原计划'),{httpStatus:409});
  if(linkedDelete.value?.planId===link.planId)removalReceipt.value=receipt;
}
const removalLabels:Record<string,string>={QUEUED:'排队中',RUNNING:'执行中',SUCCEEDED:'已完成',COMPLETED:'已完成',PARTIAL_SUCCESS:'部分成功',FAILED:'失败',CANCELLED:'已取消'};
function removalStatusLabel(value?:string){
  const status=String(value||'').trim().toUpperCase();
  return status?removalLabels[status]||'状态待核对':'待核对';
}
function resolveCreate(){
  if(!window.confirm('请先核对清洗任务列表。确认后才能开始创建另一项任务。'))return;
  try{sessionStorage.removeItem(createKey);uncertain.value=false}
  catch(cause){reportError(cause)}
}
watch([scope,annotation],()=>{
  clearTimeout(pickerTimer);
  clearFilteredSelection();
  if(scope.value==='selected'){void loadDatasets();void loadPicker()}
  else pickerController?.abort();
});
watch([form,scope,annotation,labelCodes,imageIds,filtered,excludedIds,datasetId],()=>void preflight());
watch([resultFilter,issueFilter],()=>{if(task.value&&detail.value?.task.id===task.value.id)void loadResult(task.value,1)});
watch(()=>resultIdentityKey(resultRequest.value),()=>{resultPreviewId.value=''});
watch(resultTab,value=>{if(value==='annotation'&&!audit.value)void loadAudit(1)});
onMounted(()=>{void refresh();void deletion.recover();if(inherited){form.value=true;void preflight()}});
onBeforeUnmount(()=>{lifetime.abort();clearTimeout(timer);clearTimeout(pickerTimer)});
</script>

<template>
  <section class="cleaning" aria-label="素材清洗任务">
    <nav class="ai-task-tabs" role="tablist" aria-label="自动标注及清洗业务">
      <button type="button" role="tab" aria-selected="false" @click="router.push({name:'ai-tasks',params:{projectId}})">AI 标注任务</button>
      <button type="button" role="tab" aria-selected="true">自动清洗任务</button>
    </nav>
    <header class="cleaning-head">
      <div class="cleaning-head-actions">
        <el-button class="workspace-action-ghost" @click="refreshAfterUnknown" :loading="refreshing">刷新任务</el-button>
        <el-button type="primary" :disabled="inheritedRequested&&!inherited" @click="form=true">创建自动清洗任务</el-button>
      </div>
    </header>
    <el-alert v-if="inheritedRequested&&!inherited" title="无法核对素材库交接范围，请返回素材库重新进入。" type="warning" :closable="false"/>
    <el-alert v-if="error" :title="error" type="error" @close="error=''" />
    <el-alert v-if="notice" :title="notice" :type="noticeTone" @close="notice=''" />
    <el-alert v-if="uncertain" title="上次创建结果待确认。请刷新并核对已有任务。" type="warning" :closable="false">
      <el-button :disabled="refreshing" @click="resolveCreate">已核对任务列表</el-button>
    </el-alert>
    <p v-if="rows.length" class="cleaning-summary" aria-label="清洗任务概览">
      <span>本页 {{rows.length}} 项</span>
      <span v-for="item in taskBreakdown" :key="item.label">{{item.label}} {{item.count}}</span>
    </p>
    <el-table :data="rows" empty-text="暂无清洗任务">
      <el-table-column prop="name" label="任务" min-width="220" show-overflow-tooltip />
      <el-table-column label="状态"><template #default="{row}"><el-tag :type="statusTone(row.status)" effect="plain" size="small">{{row.status_text||row.status}}</el-tag></template></el-table-column>
      <el-table-column label="进度"><template #default="{row}">{{row.processed_images}} / {{row.total_images}}</template></el-table-column>
      <el-table-column prop="flagged_images" label="需复核" />
      <el-table-column label="创建时间" width="160"><template #default="{row}">
        <time :datetime="row.created_at" :title="row.created_at">{{createdAt(row.created_at)}}</time>
      </template></el-table-column>
      <el-table-column label="操作"><template #default="{row}"><el-button text :disabled="busy || deletion.state.dialog" @click="selectTask(row)">详情</el-button></template></el-table-column>
    </el-table>
    <section v-if="task" class="cleaning-section">
      <div class="cleaning-detail-heading"><h3>{{task.name}}</h3><el-tag effect="plain" :type="statusTone(task.status)">{{task.status_text||task.status}}</el-tag></div>
      <div v-if="active(task) || detail?.task.id!==task.id" class="cleaning-runtime">
        <p :title="task.stage">{{task.processed_images}} / {{task.total_images}} · 待处理 {{Math.max(0,(task.total_images||0)-(task.processed_images||0))}} 张</p>
        <p v-if="task.resource_wait_reason||task.current_item||task.worker_id">{{task.resource_wait_reason}} {{task.current_item}} {{task.worker_id}}</p>
        <p v-if="cleanTaskView(task).runtimeText">{{cleanTaskView(task).runtimeText}}</p>
        <el-progress :percentage="Math.min(100,Math.max(0,task.progress||0))" />
      </div>
      <div v-else-if="cleanTaskView(task).runtimeText" class="cleaning-runtime-details" :title="task.stage">{{cleanTaskView(task).runtimeText}}</div>
      <div v-if="active(task)||retriable(task)" class="cleaning-controls cleaning-detail-actions">
      <el-button v-if="active(task)&&task.status_text!=='正在停止'" type="danger" plain :disabled="busy" @click="action('stop')">停止</el-button>
      <el-button v-if="retriable(task)" :disabled="busy" @click="action('retry')">重试失败项</el-button>
      <el-button v-if="retriable(task)" :disabled="busy" @click="readFailure">查看失败详情</el-button>
      </div>
      <section v-if="failure?.task_id===task.id">
        <ul v-if="failure.error_examples?.length"><li v-for="(item,index) in failure.error_examples" :key="index">{{item.error}}</li></ul>
        <el-button v-if="failure.log_available" tag="a" :href="'/api/v62/projects/'+encodeURIComponent(projectId)+'/material-batches/'+encodeURIComponent(task.id)+'/log'" target="_blank" rel="noopener">任务日志</el-button>
      </section>
      <p v-if="resultLoading&&!detail" class="cleaning-result-note" role="status">正在读取清洗复核结果…</p>
      <div v-if="resultError" class="cleaning-result-error">
        <el-alert :title="resultError" type="error" :closable="false"/>
        <p v-if="resultHasDataForTask" class="cleaning-result-note error" role="status">当前显示上次成功读取的清洗复核结果（上次成功第 {{resultData?.page}} 页）；本次读取第 {{resultRequest?.page??'—'}} 页失败，结果可能不是最新。依赖该结果的勾选、保留确认和删除预检已暂停。</p>
        <el-button v-if="!resultLoading" size="small" :disabled="busy" @click="retryResult">重试读取第 {{resultRequest?.page??'—'}} 页</el-button>
      </div>
      <template v-if="detail?.task.id===task.id">
        <p v-if="resultLoading&&!resultCurrent" class="cleaning-result-note" role="status">正在读取当前复核范围，以下暂为上次结果。</p>
        <div v-if="task.status==='awaiting_confirmation' && !linkedDelete" class="cleaning-controls cleaning-review-actions">
          <el-button :disabled="busy || linkInvalid || confirmationUnknown===task.id || !resultCurrent || resultLoading" @click="action('keep')">保留全部并确认</el-button>
          <el-button type="danger" plain :disabled="busy || linkInvalid || !deleteSelection.length || confirmationUnknown===task.id || !resultCurrent || resultLoading"
            @click="prepareDeletion">预检删除已选 {{deleteSelection.length}} 张</el-button>
          <span v-if="deletion.state.error" role="alert">{{deletion.state.error}}</span>
        </div>
        <el-tabs v-model="resultTab">
          <el-tab-pane label="图片质量" name="image">
            <dl class="cleaning-result-summary"><div><dt>已扫描</dt><dd>{{detail.result.scanned}} 张</dd></div><div><dt>建议剔除</dt><dd>{{detail.result.suggested}} 张</dd></div><div><dt>扫描失败</dt><dd>{{detail.result.failed}} 张</dd></div></dl>
            <div class="cleaning-controls">
              <el-select v-model="resultFilter" aria-label="复核范围"><el-option label="全部复核项" value="all"/><el-option label="建议剔除" value="suggested"/><el-option label="扫描失败" value="failed"/></el-select>
              <el-select v-model="issueFilter" aria-label="问题类型"><el-option label="全部问题" value=""/><el-option v-for="[key,label] in detail.result.issue_options" :key="key" :label="label" :value="key"/></el-select>
            </div>
            <el-table :data="detail.result.items" empty-text="暂无需复核图片">
              <el-table-column v-if="task.status==='awaiting_confirmation'" label="选为剔除" width="95">
                <template #default="{row}"><el-checkbox
                  :model-value="deleteSelection.includes(row.image_id)" :disabled="busy || !!linkedDelete || linkInvalid || !resultCurrent || resultLoading"
                  :aria-label="'选择 '+(row.name||row.filename||row.image_id)"
                  @change="(value:unknown)=>toggleDeletion(row,value)" /></template>
              </el-table-column>
              <el-table-column label="图片" min-width="200"><template #default="{row}">
                <div class="cleaning-result-image">
                  <MaterialPreview v-if="row.thumbnail_url && !row.preview_stale" class="cleaning-thumbnail" :project-id="projectId" :image="resultImage(row)" :show-boxes="false" framed passive />
                  <div class="cleaning-result-filename">
                    <a v-if="resultOriginal(row)" :href="resultOriginal(row)" target="_blank" rel="noopener" :title="resultImage(row).filename">{{resultImage(row).filename}}</a>
                    <span v-else :title="resultImage(row).filename">{{resultImage(row).filename}}</span>
                    <el-button v-if="resultOriginal(row)" link type="primary" @click.stop="openResultPreview(row)" :aria-label="`预览 ${resultImage(row).filename}`">预览</el-button>
                    <small v-if="row.preview_stale">原图已变化</small>
                  </div>
                </div>
              </template></el-table-column>
              <el-table-column label="问题"><template #default="{row}">{{row.issues?.map((issue: {name?:string;code?:string})=>issue.name||issue.code).join('、')||row.item_error}}</template></el-table-column>
              <el-table-column label="建议剔除"><template #default="{row}">{{row.suggest_delete?'是':'否'}}</template></el-table-column>
            </el-table>
            <el-pagination v-if="detail.result.total>detail.result.page_size" :current-page="resultPage" :page-size="detail.result.page_size" :total="detail.result.total" layout="prev, pager, next"
              @current-change="(page:number)=>task&&loadResult(task,page)" />
          </el-tab-pane>
          <el-tab-pane label="标注质量" name="annotation">
            <template v-if="auditError">
              <el-alert :title="`标注质量审计读取失败：${auditError}`" type="error" :closable="false"/>
              <p v-if="audit" class="cleaning-result-note error" role="status">当前显示上次成功读取的标注质量审计（第 {{auditPage}} 页）；本次读取失败，审计结果可能不是最新。</p>
              <el-button v-if="audit" size="small" @click="loadAudit(auditRequestedPage)">重试读取标注审计</el-button>
            </template>
            <template v-if="audit?.enabled">
              <p v-if="auditLoading" class="cleaning-result-note" role="status">正在读取标注质量审计…</p>
              <p>正式已标注 {{audit.audited_images||0}} 张 · 需复核 {{audit.review_images||0}} 张 · 警告 {{audit.warning_count||0}} 条</p>
              <div class="cleaning-options">
                <div v-if="Object.keys(audit.issue_counts||{}).length"><h4>问题分布</h4><p v-for="(count,key) in audit.issue_counts" :key="key">{{key}} · {{count}}</p></div>
                <div v-if="Object.keys(audit.provenance_counts||{}).length"><h4>标注来源</h4><p v-for="(count,key) in audit.provenance_counts" :key="key">{{key}} · {{count}}</p></div>
                <div v-if="audit.class_balance?.length"><h4>类别分布</h4><p v-for="entry in audit.class_balance" :key="entry.label">{{entry.label}} · {{entry.count||0}}</p></div>
                <div v-if="auditCells.length"><h4>框中心分布</h4><div class="cleaning-heatmap"><span v-for="(count,index) in auditCells" :key="index" :title="'格 '+(index+1)+' · '+count+' 个框'" :style="{background:'rgba(0,0,0,'+(count/auditMaximum/3)+')'}">{{count}}</span></div></div>
              </div>
              <el-table :data="auditPage===1?(audit.items||[]).slice(0,20):audit.items||[]" empty-text="暂无标注质量警告">
                <el-table-column prop="image_id" label="图片" />
                <el-table-column label="问题"><template #default="{row}">{{row.issues?.map((issue: {name?:string;code?:string})=>issue.name||issue.code).join('、')}}</template></el-table-column>
              </el-table>
              <el-pagination v-if="(audit.review_images||0)>20" :current-page="auditPage" :page-size="20" :total="audit.review_images||0" layout="prev, pager, next" @current-change="loadAudit" />
            </template>
            <p v-else-if="auditLoading" role="status">正在读取标注审计。</p>
            <p v-else-if="audit">本次结果没有标注质量审计。</p>
            <el-button v-else @click="loadAudit(1)">读取标注审计</el-button>
          </el-tab-pane>
        </el-tabs>
        <template v-if="linkedDelete">
          <p>删除任务 {{linkedDelete.planId}} · {{deletion.state.task?.task_id===linkedDelete.planId ? deletion.statusLabel.value : '待核对'}}</p>
          <p v-if="deletion.state.task?.task_id===linkedDelete.planId">{{deletion.state.notice}}</p>
          <p v-if="removalReceipt?.task_id===linkedDelete.planId" role="status">
            删除状态 <span :title="removalReceipt.status">{{removalStatusLabel(removalReceipt.status)}}</span> · 已删除 {{removalReceipt.logical_removed ?? '待核对'}} · 失败 {{removalReceipt.failed ?? '待核对'}}
          </p>
          <el-button :disabled="busy" @click="readRemovalReceipt().catch(reportError)">核验删除回执</el-button>
          <el-button v-if="deletion.state.pendingPlanId===linkedDelete.planId" :disabled="busy" @click="deletion.openTask()">查看删除任务</el-button>
          <el-button v-if="task.status==='awaiting_confirmation'" :disabled="busy || linkedDelete.confirmationPending"
            @click="acknowledgeRemaining">核对删除任务并确认其余素材</el-button>
          <p v-if="linkedDelete.confirmationPending">确认结果待核对，请刷新任务。</p>
        </template>
        <p v-if="confirmationUnknown===task.id">确认结果待核对，请刷新任务。</p>
      </template>
    </section>

    <el-dialog align-center :model-value="!!resultPreview" :title="resultPreview?.name||resultPreview?.filename||resultPreview?.image_id||'清洗素材详情'"
      width="min(1000px,96vw)" append-to-body @close="closeResultPreview">
      <template v-if="resultPreview">
        <div class="cleaning-preview-nav"><el-button :disabled="resultPreviewIndex<=0" @click="shiftResultPreview(-1)">上一张</el-button><span>当前结果页 {{resultPreviewIndex+1}} / {{detail?.result.items.length||0}} · 第 {{resultPage}} 页</span><el-button :disabled="resultPreviewIndex>=((detail?.result.items.length||1)-1)" @click="shiftResultPreview(1)">下一张</el-button></div>
        <div class="cleaning-preview-pan">
          <MaterialPreview :key="resultPreview.image_id" :project-id="projectId" :image="resultImage(resultPreview)" :show-boxes="false" full pannable/>
        </div>
        <dl class="cleaning-preview-facts"><div><dt>服务端条目状态</dt><dd>{{resultPreview.status||resultPreview.item_state||'未提供'}}</dd></div><div><dt>清洗建议</dt><dd>{{resultPreview.suggest_delete?'建议剔除':'未建议剔除'}}</dd></div><div><dt>当前任务</dt><dd>{{task?.status_text||task?.status||'未提供'}}</dd></div><div><dt>问题</dt><dd>{{resultPreview.issues?.map(issue=>issue.name||issue.code||issue.message).filter(Boolean).join('、')||resultPreview.item_error||'未提供'}}</dd></div><div v-if="task?.status==='awaiting_confirmation'"><dt>当前复核选择</dt><dd>{{deleteSelection.includes(resultPreview.image_id)?'已选为剔除':'未选为剔除'}}</dd></div></dl>
      </template>
      <template #footer><el-button @click="closeResultPreview">关闭图片</el-button></template>
    </el-dialog>

    <el-dialog align-center :model-value="deletion.state.dialog" title="清洗素材删除" width="min(560px, 94vw)"
      :close-on-click-modal="false" :show-close="!busy && !deletion.state.busy" @close="deletion.close()">
      <template v-if="deletion.state.estimate?.deletion_preview">
        <p>本次拟删除 {{deletion.state.estimate.count}} 张素材的索引，保留原图字节。</p>
        <p>正式 GT {{deletion.state.estimate.deletion_preview.gt_count ?? '未核验'}} 张 ·
          历史引用 {{deletion.state.estimate.deletion_preview.historical_reference_count ?? '未核验'}} 张 ·
          活动引用 {{deletion.state.estimate.deletion_preview.active_reference_count ?? '未核验'}} 张 ·
          当前 Test {{deletion.state.estimate.deletion_preview.current_test_count ?? '未核验'}} 张</p>
      </template>
      <p v-if="deletion.state.task">删除任务 {{deletion.state.task.task_id}} · {{deletion.statusLabel.value}}</p>
      <p v-if="deletion.state.notice" role="status">{{deletion.state.notice}}</p>
      <p v-if="deletion.state.error" role="alert">{{deletion.state.error}}</p>
      <template #footer>
        <el-button :disabled="busy || deletion.state.busy" @click="deletion.close()">关闭</el-button>
        <el-button v-if="deletion.terminal.value && deletion.state.unknown" :loading="deletion.state.busy" @click="deletion.verifyResults()">核对逐图结果</el-button>
        <el-button v-if="deletion.state.estimate && !deletion.state.pendingPlanId && !deletion.state.task && !linkedDelete"
          type="danger" :loading="busy || deletion.state.busy" @click="submitDeletion">确认删除</el-button>
      </template>
    </el-dialog>

    <el-dialog align-center v-model="form" title="创建自动清洗任务" width="min(850px, 95vw)" :close-on-click-modal="!busy" :close-on-press-escape="!busy" :show-close="!busy">
      <p class="cleaning-safety-intro">先确认扫描范围。图片删除需要单独确认。</p>
      <el-alert v-if="preflightError||error" :title="preflightError||error" type="error" :closable="false" />
      <fieldset v-if="inherited" class="cleaning-inherited">
        <legend>从素材库继承的范围</legend>
        <p>{{inherited.selection.scope==='FILTERED'?'当前筛选范围':'逐项选择'}} · 预计 {{inherited.count}} 张<template v-if="inherited.selection.excluded_image_ids?.length"> · 排除 {{inherited.selection.excluded_image_ids.length}} 张</template></p>
        <p role="status">{{checking?'正在核对范围':runtime?`服务端预检 ${runtime.selected_count} 张`:'范围待核对'}}</p>
      </fieldset>
      <fieldset v-else :disabled="busy">
        <legend>主要范围</legend>
        <el-radio-group v-model="scope"><el-radio value="all">全部图片</el-radio><el-radio value="selected">选定图片</el-radio><el-radio value="labels">选定标签</el-radio></el-radio-group>
        <div v-if="scope==='selected'">
          <div class="cleaning-controls"><el-select v-model="datasetId" aria-label="清洗数据集" @change="changeDataset"><el-option value="" label="全部数据集"/><el-option v-for="row in datasets" :key="row.id" :value="row.id" :label="row.name||row.id"/></el-select><el-input v-model="pickerQuery" aria-label="图片名称" placeholder="搜索图片名称" @input="schedulePickerSearch" @keyup.enter="searchPicker" /><el-button @click="searchPicker">查询</el-button></div>
          <div class="cleaning-scope-actions">
           <el-button @click="selectPage">全选当前页</el-button>
           <el-button text @click="invertPage">反选当前页</el-button>
           <el-button @click="filtered=true;excludedIds=[]">全选当前筛选结果</el-button>
           <el-button text :disabled="!filtered&&!imageIds.length" @click="imageIds=[];filtered=false;excludedIds=[]">取消选择</el-button>
          </div>
          <p>{{filtered?`按当前筛选结果冻结范围，已排除 ${excludedIds.length} 张`:'跨页已选 '+imageIds.length+' 张'}}</p>
          <p v-if="filtered&&excludedIds.length===maximumExclusions">已达到 500 张排除上限，可勾回已排除的图片。</p>
          <div class="cleaning-options"><el-checkbox v-for="row in pickerRows" :key="row.id"
            :model-value="filtered?!excludedIds.includes(row.id):imageIds.includes(row.id)"
            :disabled="filtered&&excludedIds.length===maximumExclusions&&!excludedIds.includes(row.id)"
            :title="row.filename||row.id" @change="toggleImage(row.id)">{{row.filename||row.id}}</el-checkbox></div>
          <el-pagination :current-page="pickerPage" :page-count="pickerTotal" layout="prev, pager, next" @current-change="loadPicker" />
        </div>
        <el-select v-if="scope==='labels'" v-model="labelCodes" multiple aria-label="标签" placeholder="选择标签，任一命中">
          <el-option v-for="(count,code) in runtime?.label_counts||labelChoices" :key="code" :label="code+' · '+count.images+' 张'" :value="code"/>
        </el-select>
        <div class="cleaning-controls"><label for="clean-annotation-state">标注状态</label><el-select id="clean-annotation-state" v-model="annotation">
          <el-option label="全部状态" value="all"/><el-option label="已标注" value="annotated"/><el-option label="未标注" value="unannotated"/><el-option label="已确认无目标" value="confirmed_empty"/>
        </el-select><strong v-if="runtime">最终匹配 {{runtime.selected_count}} 张</strong><span v-else-if="checking">正在核对范围</span></div>
      </fieldset>
      <fieldset :disabled="busy">
        <legend>执行位置</legend>
        <el-radio-group v-model="execution"><el-radio value="local">中央 Worker</el-radio><el-radio value="agent" :disabled="!runtime?.agent_available">远程清洗节点</el-radio></el-radio-group>
        <details v-if="runtime&&!runtime.agent_available&&runtime.reason"><summary>查看远程节点不可用原因</summary><p>{{runtime.reason}}</p></details>
        <div v-if="execution==='agent'" class="cleaning-controls">
          <el-select v-model="scheduling" aria-label="调度方式"><el-option label="自动调度" value="auto"/><el-option label="指定节点" value="node"/></el-select>
          <el-select v-if="scheduling==='node'" v-model="node" aria-label="指定节点"><el-option v-for="entry in runtime?.eligible_nodes||[]" :key="entry.node_id" :value="entry.node_id" :label="entry.display_name||entry.name||entry.node_id"/></el-select>
          <el-select v-if="scheduling==='node'" v-model="queue" aria-label="队列策略"><el-option label="正常排队" value="normal"/><el-option label="队首" value="front"/><el-option label="抢占" value="preempt"/></el-select>
        </div>
      </fieldset>
      <fieldset :disabled="busy">
        <legend>清洗规则</legend>
        <div class="cleaning-rule-grid"><el-checkbox v-for="(label,key) in ruleLabels" :key="key" v-model="rules[key]">{{label}}</el-checkbox></div>
        <details><summary>高级阈值</summary><div class="cleaning-options"><label v-for="(label,key) in thresholdLabels" :key="key">{{label}} <el-input-number v-model="thresholds[key]" /></label></div></details>
      </fieldset>
      <template #footer>
       <div class="cleaning-create-footer">
        <span class="cleaning-safety-footer">图片删除需要单独确认。</span>
        <el-button :disabled="busy" @click="form=false">取消</el-button>
        <el-button type="primary" :disabled="checking||!runtime?.selected_count||uncertain" :loading="busy" @click="submit">开始清洗</el-button>
       </div>
      </template>
    </el-dialog>
  </section>
</template>

<style scoped>
.cleaning-head-links,.cleaning-head-actions{display:flex;flex-wrap:wrap;align-items:center;gap:var(--ui-space-2)}
.cleaning-head-links a{padding-block:var(--ui-space-1)}
.cleaning-head-actions :deep(.el-button){margin:0}
.cleaning{display:grid;gap:16px}.cleaning-head,.cleaning-controls{display:flex;align-items:center;flex-wrap:wrap;gap:12px}.cleaning-head{justify-content:space-between}.cleaning-head a{font-size:13px}.cleaning-controls>*{max-width:260px}.cleaning-summary{display:flex;flex-wrap:wrap;gap:6px 14px;margin:0;font-size:12px;color:var(--workspace-muted,#52525b)}.cleaning-summary span{white-space:nowrap}.cleaning-section{border:1px solid var(--workspace-line,#e4e4e7);border-radius:8px;padding:16px}.cleaning-section .el-progress{margin:12px 0}.cleaning-options{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:4px 14px}.cleaning fieldset{border:1px solid var(--workspace-line,#e4e4e7);border-radius:6px;padding:10px 14px;margin:10px 0;min-width:0}.cleaning-heatmap{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:3px;max-width:250px;text-align:center}.cleaning-heatmap span{padding:4px}
.cleaning-result-summary{display:flex;flex-wrap:wrap;gap:10px}.cleaning-result-summary>div{min-width:105px;padding:8px 12px;border:1px solid var(--ui-border,#e2e8f0);border-radius:6px;background:var(--workspace-surface)}.cleaning-result-summary dd{margin:3px 0 0;font-weight:650}.cleaning-result-summary dt{font-size:12px;color:var(--workspace-muted)}.cleaning fieldset.cleaning-inherited{background:var(--ui-primary-soft,#eef3ff);border-color:var(--ui-primary,#315be8)}
.cleaning-result-note{margin:0 0 10px;color:var(--workspace-muted);font-size:12px;line-height:1.6}.cleaning-result-note.error{color:var(--ui-danger)}
.cleaning-result-error{display:grid;gap:8px;align-items:start;position:sticky;top:calc(var(--ui-shell-header,52px) + var(--ui-space-2,8px));z-index:3;margin:8px 0;padding:8px 10px;border:1px solid var(--ui-danger,#dc2626);border-radius:var(--ui-radius-control,8px);background:var(--workspace-surface,#fff);box-shadow:0 10px 24px -16px rgba(15,23,42,.35)}
.cleaning-detail-heading{display:flex;align-items:center;justify-content:space-between;gap:var(--ui-space-2)}
.cleaning-detail-heading h3{margin:0;overflow-wrap:anywhere}
.cleaning-result-image{display:flex;align-items:center;gap:var(--ui-space-2);min-width:0}
.cleaning-thumbnail{width:56px;flex:none}
.cleaning-result-filename{min-width:0}
.cleaning-result-filename :is(a,span){display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cleaning-result-filename small{display:block;color:var(--workspace-muted)}
.cleaning-preview-nav{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:10px}.cleaning-preview-nav span{font-size:12px;color:var(--workspace-muted);text-align:center}.cleaning-preview-facts{display:flex;flex-wrap:wrap;gap:8px 18px;margin:12px 0 0}.cleaning-preview-facts>div{min-width:140px}.cleaning-preview-facts dt{font-size:12px;color:var(--workspace-muted)}.cleaning-preview-facts dd{margin:2px 0 0;overflow-wrap:anywhere}
.cleaning-detail-actions{margin-block:var(--ui-space-3)}
.cleaning-detail-actions :deep(.el-button){margin:0}
.cleaning-result-summary>div{background:var(--workspace-page)}
.cleaning-safety-footer{display:none}
@media(min-width:740px){
 .cleaning-review-actions{margin-top:var(--ui-space-2)}
 .cleaning-review-actions :deep(.el-button){margin:0}
 .cleaning-runtime-details{color:var(--workspace-muted);font-size:13px;margin-top:var(--ui-space-1)}
 .cleaning-result-summary{gap:8px 18px;margin:0 0 var(--ui-space-2)}
 .cleaning-result-summary>div{display:flex;gap:6px;align-items:baseline;min-width:0;padding:0;border:0;background:none}
 .cleaning-result-summary dd{margin:0}
 .cleaning-safety-intro{display:none}
 .cleaning-create-footer{display:flex;align-items:center;justify-content:flex-end;gap:8px}
 .cleaning-safety-footer{display:block;margin-inline-end:auto;color:var(--ui-text-secondary)}
 .cleaning-create-footer :deep(.el-button){margin:0}
 .cleaning-scope-actions{display:flex;flex-wrap:wrap;gap:8px;margin-block:8px}
 .cleaning-scope-actions :deep(.el-button){margin:0}
 .cleaning-rule-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:4px 12px;margin-bottom:8px}
 .cleaning-options :deep(.el-checkbox){min-width:0;margin:0}
 .cleaning-options :deep(.el-checkbox__label){min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
 .cleaning fieldset summary{cursor:pointer;color:var(--ui-text-secondary)}
}
.cleaning fieldset{background:var(--ui-surface);border-color:var(--ui-border);color:var(--ui-text)}
.cleaning fieldset:disabled{opacity:.74}
.cleaning fieldset>legend{padding:0 6px;color:var(--ui-text);font-size:13px;font-weight:600;line-height:1.5;letter-spacing:0}
.cleaning fieldset input[type="checkbox"],.cleaning fieldset input[type="radio"]{accent-color:var(--ui-primary)}
.cleaning fieldset :deep(.el-checkbox),.cleaning fieldset :deep(.el-radio){min-width:0;color:var(--ui-text);font-weight:400}
.cleaning fieldset :deep(.el-checkbox__label),.cleaning fieldset :deep(.el-radio__label){color:inherit;font-weight:400;line-height:1.5}
.cleaning fieldset :deep(.el-radio-group){display:flex;flex-wrap:wrap;align-items:center;gap:8px 16px;margin-block:4px 8px}
.cleaning fieldset .el-alert{margin-block:8px}
</style>
