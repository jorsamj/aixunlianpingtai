<script setup lang="ts">
import {computed,defineAsyncComponent,nextTick,ref,watch,onBeforeUnmount} from 'vue';
import {Refresh} from '@element-plus/icons-vue';
import {useRoute,useRouter} from 'vue-router';
import {request,requestText} from './http';
import {legacyUrl} from './navigation';
import {trainingReaderApi,type ModelInitializationEvidence,type TrainingJobTelemetry,type TrainingTask,type TaskPage} from '../api/training-reader';
import {deleteTrainingTaskRecord,deleteTrainingTaskRecords,fetchTrainingRecovery,readTrainingDeletionStatus,requestTrainingRecovery,runTrainingLifecycleAction,stopTrainingTask,type TrainingRecoveryTruth} from '../api/training-actions';
import {useReadScope} from '../composables/useReadScope';
import {useVisibleRefresh} from '../composables/useVisibleRefresh';
import {batchActions,eligibleTrainingLifecycle,useTrainingLifecycleBatch,type BatchLifecycleAction} from '../composables/useTrainingLifecycleBatch';
import ReadOnlyFacts from '../components/ReadOnlyFacts.vue';
import TaskStatusTag from '../components/TaskStatusTag.vue';
import OverflowActionMenu from '../components/OverflowActionMenu.vue';
import TrainingInitializationReceipt from '../components/TrainingInitializationReceipt.vue';
import {trainingBatchActionEligible} from '../../../static/modules/training-task-runtime.js';
import {useWorkspace} from './main';
import {trainingDisplayStatus} from '../../../static/modules/task-runtime-truth.js';
const route=useRoute(),router=useRouter(),projectId=String(route.params.projectId),controller=new AbortController();
const reads=useReadScope(controller),api=trainingReaderApi({projectId,get:request,memory:{}});
const TrainingCreateDialog=defineAsyncComponent(()=>import('./TrainingCreateDialog.vue'));
const NativeTrainingReport=defineAsyncComponent(()=>import('./NativeTrainingReport.vue'));
const NativeReportCharts=defineAsyncComponent(()=>import('./NativeReportCharts.vue'));
const creating=ref(false);
const createAlgorithm=ref('');
const reportJobId=computed({get:()=>param('report'),set:id=>{
  const {report,report_tab,view,issue,report_legacy_back,...query}=route.query;
  const back=report_legacy_back==='1'&&typeof query.back==='string'?query.back:'';
  if(!id&&back.startsWith('/projects/')){
    try{const target=router.resolve(back);if(target.params.projectId===projectId){void router.replace(target);return}}catch{/* Fall back to the normal report close. */}
  }
  void router.replace({query:{...query,report:id||undefined}});
}});
const detailTab=ref('curves'),detailInstance=ref(0);
const detailActionTrigger=ref<{ $el: HTMLButtonElement }|null>(null);
let pendingMenuDelete: { taskId: string; instance: number }|null=null;
const detailHistory=ref<Record<string,unknown>[]>([]);
const detailBest=ref<Record<string,string|number|boolean|null|undefined>>({});
// A queued/running/failed task must not all look like the same empty chart.
const curvesEmptyText=computed(()=>{
  const status=String(task.value?.status||'');
  const stage=String((task.value as any)?.phase||'');
  if(status==='QUEUED'||stage==='training_input_pending'||stage==='preparation_pending')
    return '任务尚未开始训练，暂无已记录的 Epoch 指标；开始后会按 Epoch 追加。';
  if(status==='WAITING_RESOURCE')return '任务正在等待资源，尚未开始训练，暂无 Epoch 指标。';
  if(status==='RUNNING')return '训练已开始，但还没有记录到第一个 Epoch 指标；稍后刷新即可看到曲线。';
  if(status==='FAILED')return '任务在记录任何 Epoch 指标前失败；失败原因见「日志与诊断」。';
  if(status==='CANCELLED'||status==='CANCEL_REQUESTED')return '任务已取消，没有已记录的 Epoch 指标。';
  return '当前任务没有已记录的 Epoch 指标（未提供）。';
});
const clipboardNotice=ref('');
const observedBest=computed(()=>{
  let best:{epoch:number;map50:number}|undefined;
  for(const row of detailHistory.value){
    const metrics=row.metrics as Record<string,unknown>|undefined;
    const map50=row.map50??metrics?.['metrics/mAP50(B)'];
    if(typeof row.epoch==='number'&&typeof map50==='number'&&Number.isFinite(map50)&&
      (!best||map50>best.map50))best={epoch:row.epoch,map50};
  }
  return best;
});
const telemetry=ref<TrainingJobTelemetry|null>(null);
let detailTimer:number|undefined;
const hasLiveDetail=(row:TrainingTask)=>row.kind==='TRAINING'&&!TERMINAL_STATUSES.includes(row.status);
const page = ref<TaskPage | null>(null);
const task = ref<TrainingTask | null>(null);
const log = ref('');
const taskLog=ref<HTMLElement>();
const initialization=ref<ModelInitializationEvidence|null>(null);
const initializationSection=ref<HTMLElement>();
const recovery = ref<TrainingRecoveryTruth | null>(null);
const stopBusy = ref(false);
const recoveryBusy = ref(false);
const actionNotice = ref('');
const stopPendingTaskId = ref('');
const recoveryPendingTaskId = ref('');
const lifecycleBusy = ref('');
const lifecycleNotice = ref('');
const lifecycleError = ref('');
const lifecycleTaskId = ref('');
let mutationController: AbortController | null = null;
const TERMINAL_STATUSES = ['CANCELLED','FAILED','SUCCEEDED','PARTIAL_SUCCESS','BLOCKED_BY_ENVIRONMENT','BLOCKED_BY_HARDWARE'];
let stopTimer: number | undefined;
let pollController: AbortController | null = null;
let detailEpoch = 0;
let lifecycleRequest = 0;
let alive = true;
const query = ref('');
const status = ref('');
const kind = ref('');
const algorithmFilter=ref('');
const priorityFilter=ref('');
let filterTimer:number|undefined;
onBeforeUnmount(()=>window.clearTimeout(filterTimer));
const narrowTable=ref(false);
const compactTable=ref(false);
const tightTable=ref(false);
const tableViewport=window.matchMedia('(max-width: 1100px)');
const compactTableViewport=window.matchMedia('(max-width: 1500px)');
const tightTableViewport=window.matchMedia('(max-width: 900px)');
function syncTableViewport(){narrowTable.value=tableViewport.matches;compactTable.value=compactTableViewport.matches;tightTable.value=tightTableViewport.matches;}
syncTableViewport();
tableViewport.addEventListener('change',syncTableViewport);
compactTableViewport.addEventListener('change',syncTableViewport);
tightTableViewport.addEventListener('change',syncTableViewport);
onBeforeUnmount(()=>{tableViewport.removeEventListener('change',syncTableViewport);compactTableViewport.removeEventListener('change',syncTableViewport);tightTableViewport.removeEventListener('change',syncTableViewport)});
const groups=[['all','全部'],['running','进行中'],['queued','排队中'],['completed','已完成'],['failed','失败'],['stopped','已停止']] as const;
const groupCounts=computed(()=>!reads.errors.tasks?page.value?.counts:null);
const algorithmOptions=computed(()=>Object.entries(page.value?.algorithms||{}).sort((a,b)=>a[1].localeCompare(b[1],'zh-CN')));
const priorityOptions=computed(()=>page.value?.priorities||[]);
const previousCursors = new Map<string, string>();
const param = (name: string) => typeof route.query[name] === 'string' ? String(route.query[name]) : '';
const listParams = () => ({query:param('query'),status:param('status'),kind:param('kind'),cursor:param('cursor'),
  group:param('group'),algorithm:param('algorithm'),priority:param('priority')});
onBeforeUnmount(()=>{alive=false;controller.abort();mutationController?.abort();mutationController=null;stopPolling();stopDetailRefresh()});

function contextQuery() {
  const result: Record<string, string> = {};
  for (const key of ['returnTo', 'back']) {
    const value = route.query[key];
    if (typeof value === 'string' && value) result[key] = value;
  }
  return result;
}
function navigate(values: Record<string, string>) {
  void router.push({
    name:'training-tasks', params:{projectId},
    query:Object.fromEntries(Object.entries({...contextQuery(), ...values}).filter(([, value]) => value)),
  });
}
function search() {
  window.clearTimeout(filterTimer);
  previousCursors.clear();
  navigate({query:query.value,status:status.value,kind:kind.value,group:param('group')||'all',
    algorithm:algorithmFilter.value,priority:priorityFilter.value});
}
function scheduleTaskSearch(){
  window.clearTimeout(filterTimer);
  filterTimer=window.setTimeout(search,300);
}
function pickGroup(group:string){
  previousCursors.clear();
  navigate({...listParams(),group,status:'',kind:'',cursor:''});
}
function resetFilters(){
  window.clearTimeout(filterTimer);
  previousCursors.clear();
  navigate({});
}
function open(id:string,detail='') {
  navigate({...listParams(), previous:param('previous'), task:id, detail});
}
function close() {
  if (param('task')) open('');
}
function openReport(row:TrainingTask) {
  reportJobId.value=row.report_job_id||row.task_id;
}
function viewReportReceipt(id:string){
  if(!id)return;
  showDetailTab('data',initializationSection.value);
  navigate({...listParams(),previous:param('previous'),task:id,detail:'data'});
}
function openReportVersion(versionId:string,algorithmId?:string){
  if(!versionId||!algorithmId)return;
  void router.push({name:'algorithms',params:{projectId},query:{algorithm:algorithmId,version:versionId}});
}
function openReportConversions(versionId:string,algorithmId?:string){
  if(!versionId||!algorithmId)return;
  void router.push({name:'algorithms',params:{projectId},query:{algorithm:algorithmId,version:versionId,conversions:versionId}});
}
function openReportDelivery(versionId:string,algorithmId?:string){
  if(!versionId||!algorithmId)return;
  void router.push({name:'algorithms',params:{projectId},query:{algorithm:algorithmId,version:versionId,delivery_version:versionId}});
}
function viewCreatedTask(id:string){
  creating.value=false;
  open(id);
}
function showDetailTab(name:string,section?:HTMLElement){
  detailTab.value=name;
  if(section)requestAnimationFrame(()=>section.scrollIntoView({block:'nearest'}));
}
function loadCurves(row:TrainingTask){
  const id=row.task_id,epoch=detailEpoch;
  void reads.run('curves',async signal=>{
    const live=await api.telemetry(id,signal).catch(error=>{
      if(signal.aborted)throw error;
      return null;
    });
    if(live?.runtime_metrics?.epochs?.length||hasLiveDetail(row)&&live){
      return {live,history:live.runtime_metrics?.epochs||[],best:{}};
    }
    if(live&&!signal.aborted&&epoch===detailEpoch&&param('task')===id)telemetry.value=live;
    const report=await api.report({jobId:row.report_job_id||id,returnPage:'tasks'},signal);
    return {live,history:report.history||[],best:report.best_metrics||{}};
  },result=>{
    if(epoch!==detailEpoch||param('task')!==id)return;
    telemetry.value=result.live;
    detailHistory.value=result.history;
    detailBest.value=result.best;
  });
}
function stopDetailRefresh(){
  window.clearTimeout(detailTimer);
  detailTimer=undefined;
  reads.cancel('detail-status');
}
function scheduleDetailRefresh(id:string,epoch=detailEpoch){
  detailTimer=window.setTimeout(async()=>{
    if(!alive||epoch!==detailEpoch||param('task')!==id||task.value?.task_id!==id)return;
    if(!document.hidden&&!stopPending.value&&!lifecycleBusy.value&&!stopBusy.value){
      await reads.run('detail-status',signal=>api.task(id,signal),value=>{
        if(param('task')!==id)return;
        task.value=value;
        observeSingle(value);
        if(!reads.busy.curves&&(detailTab.value==='curves'||detailTab.value==='resources'))loadCurves(value);
      }).catch(()=>{});
    }
    if(alive&&epoch===detailEpoch&&task.value?.task_id===id&&param('task')===id&&hasLiveDetail(task.value))scheduleDetailRefresh(id,epoch);
  },5000);
}
async function copyTaskId(id:string){
  try { await navigator.clipboard.writeText(id); }
  catch { if(param('task')===id)clipboardNotice.value='复制失败，可手动选中任务 ID。';return; }
  if(param('task')===id)clipboardNotice.value='已复制任务 ID';
}
function bridge(action = '', id = '') {
  const base = legacyUrl(projectId,'训练任务','','',action);
  if (!id) return base;
  return base + '&' + new URLSearchParams({...listParams(),previous:param('previous'),task_id:id});
}
function loadList(showCached=false) {
  const filters=listParams();
  return reads.run('tasks',signal=>api.tasks({...filters,wall_view:'true'},signal),value=>{page.value=value},{
    projectId,group:'training-tasks',identity:JSON.stringify(filters),ttlMs:5000,showCached,
  });
}
function loadInitialization(id:string) {
  if (param('task')!==id||task.value?.task_id!==id||task.value.kind!=='TRAINING') return;
  initialization.value=null;
  return reads.run('initialization',signal=>api.modelInitialization(id,signal),value=>{
    if(param('task')===id&&task.value?.task_id===id)initialization.value=value;
  });
}
async function loadDetail() {
  const id = param('task');
  stopDetailRefresh();
  reads.cancel('detail');
  telemetry.value=null;
  reads.cancel('curves');
  detailHistory.value=[];
  detailBest.value={};
  clipboardNotice.value='';
  reads.cancel('log');
  reads.cancel('recovery');
  reads.cancel('initialization');
  stopPolling();
  recovery.value = null;
  task.value = null;
  initialization.value = null;
  log.value = '';
  actionNotice.value = '';
  if(stopPendingTaskId.value&&stopPendingTaskId.value!==id)stopPendingTaskId.value='';
  if(recoveryPendingTaskId.value&&recoveryPendingTaskId.value!==id)recoveryPendingTaskId.value='';
  const epoch = ++detailEpoch;
  if (!id) return;
  const listed=page.value?.items.find(row=>row.task_id===id);
  await reads.run('detail',async signal=>{
    if(!listed?.legacy_only)return api.task(id,signal);
    try{
      const live=await api.telemetry(id,signal);
      if((live.id||live.task_id)!==id)throw new Error('历史任务身份不一致');
      return {...listed,legacy_only:true,report_job_id:listed.report_job_id||id,
        execution:{...(listed.execution||{}),...(live.runtime_resources||live.resolved_resources||{})}} as TrainingTask;
    }catch(cause){
      if(signal.aborted)throw cause;
      return {...listed,legacy_only:true,report_job_id:listed.report_job_id||id} as TrainingTask;
    }
  },value=>{
    if(!alive||epoch!==detailEpoch||param('task')!==id)return;
    task.value = value;
    observeSingle(value);
    if(stopPendingTaskId.value===id){
      if(TERMINAL_STATUSES.includes(value.status))stopPendingTaskId.value='';
      else startStatusPolling(id);
    }
    if (value.kind === 'TRAINING') {
      if(detailTab.value==='curves'||detailTab.value==='resources')loadCurves(value);
      if(hasLiveDetail(value))scheduleDetailRefresh(id);
      loadLog(value.task_id);
      void loadRecovery(value.task_id,epoch);
      void loadInitialization(value.task_id);
    }
  });
}
function mutationSignal(){
  reads.cancel('detail-status');
  mutationController?.abort();
  mutationController=new AbortController();
  return mutationController.signal;
}
// Batch record deletion reuses the existing v48 endpoint. The server deletes the
// task record, keeps algorithm versions, and retains protected evidence only when
// its own evidence rules require it, so the receipt is reported per category
// instead of promising that every artifact survives.
const tableRef=ref<{clearSelection:()=>void}>(),batchSelected=ref<string[]>([]);
const batchBusy=ref(false),batchNotice=ref(''),batchError=ref('');
const pendingBatch=ref<{ids:string[];requestedAt:string;actor:string;project:string}|null>(null);
const batchVerifyBusy=ref(false),batchVerifyResult=ref<Record<string,number>|null>(null);
const workspace=useWorkspace();
const lifecycleBatch=useTrainingLifecycleBatch({actor:()=>workspace.actorKey,project:projectId,signal:controller.signal,
  read:api.task,refresh:loadList});
const {journal:actionJournal,busy:actionBatchBusy,error:actionBatchError,pending:actionBatchPending}=lifecycleBatch;
const managingLifecycle=ref(false),selectedLifecycle=ref(new Map<string,TrainingTask>());
const selectedActions=computed(()=>batchActions.map(([action,label])=>({
  action,label,ids:[...selectedLifecycle.value.values()].filter(row=>eligibleTrainingLifecycle(row,action)).map(row=>row.task_id),
})));
const hasLifecycleAction=(row:TrainingTask)=>!row.legacy_only&&batchActions.some(([action])=>eligibleTrainingLifecycle(row,action));
const lifecycleRows=computed(()=>(page.value?.items||[]).filter(hasLifecycleAction));
const verifiedCount=computed(()=>actionJournal.value?.items.filter(item=>item.state==='verified').length??0);
const rejectedCount=computed(()=>actionJournal.value?.items.filter(item=>item.state==='rejected').length??0);
const pendingCount=computed(()=>actionJournal.value?.items.filter(item=>item.state==='pending').length??0);
const actionBlocked=computed(()=>actionBatchBusy.value||actionBatchPending.value||batchBusy.value||!!pendingBatch.value||!!lifecycleBusy.value||stopBusy.value);
useVisibleRefresh(
  ()=>!reads.busy.tasks&&!creating.value&&!param('task')&&!param('report')&&!actionBlocked.value&&
    !managingLifecycle.value&&!batchSelected.value.length&&
    !!page.value?.items.some(row=>!row.legacy_only&&!TERMINAL_STATUSES.includes(row.status)),
  ()=>loadList(),8000,
);
function toggleLifecycleMode(){
  managingLifecycle.value=!managingLifecycle.value;
  selectedLifecycle.value.clear();
  clearBatchSelection();
}
function selectLifecycle(row:TrainingTask,selected:boolean){
  if(selected&&selectedLifecycle.value.size<200&&hasLifecycleAction(row))selectedLifecycle.value.set(row.task_id,row);
  if(!selected)selectedLifecycle.value.delete(row.task_id);
}
async function runLifecycleBatch(action:BatchLifecycleAction){
  const group=selectedActions.value.find(item=>item.action===action);
  if(!group?.ids.length||actionBlocked.value||group.ids.some(taskWriteBlocked))return;
  const {ids,label}=group;
  if(!window.confirm(`确认${label} ${ids.length} 个训练任务？
${ids.join('、')}
提交前逐项核对状态，状态已变化的任务会跳过。`))return;
  await lifecycleBatch.start(action,ids);
  for(const item of actionJournal.value?.items||[]){
    if(item.state==='verified')selectedLifecycle.value.delete(item.id);
  }
}
watch(()=>workspace.actorKey,()=>{selectedLifecycle.value.clear();managingLifecycle.value=false;});
const actorKey=computed(()=>workspace.actorKey||'');
type SingleAction='pause'|'resume'|'stop'|'promote'|'recover'|'delete';
const singleKey=computed(()=>JSON.stringify(['training-single-v1',projectId,actorKey.value]));
type SingleJournalState=SingleAction|'recover-accepted';
const allowedSingleStates=new Set(['pause','resume','stop','promote','recover','delete','recover-accepted']);
const singlePending=ref<Record<string,SingleJournalState>>({});
const singleJournalInvalid=ref(false);
const singleCheckBusy=ref(false);
const singleCheckMessage=ref('');
const singleActive=new Set<string>();
watch(singleKey,key=>{
  singleCheckMessage.value='';
  try{
    const stored=JSON.parse(sessionStorage.getItem(key)||'{}');
    if(!stored||Array.isArray(stored)||typeof stored!=='object'||
      Object.values(stored).some(state=>typeof state!=='string'||!allowedSingleStates.has(state)))
      throw new Error('invalid journal');
    singlePending.value=Object.assign(Object.create(null),stored);
    singleJournalInvalid.value=false;
  }catch{singlePending.value={};singleJournalInvalid.value=true;}
},{immediate:true});
function taskWriteBlocked(id:string){
  return singleJournalInvalid.value||Object.hasOwn(singlePending.value,id)||singleActive.has(id)||pendingIds.value.has(id)||
    !!actionJournal.value?.items.some(item=>item.id===id&&
      (item.state==='pending'||(actionBatchBusy.value&&item.state==='planned')));
}
function knownWriteRejection(error:unknown){
  const receipt=error as {httpStatus?:number;outcome?:string}|null;
  return receipt?.outcome!=='UNKNOWN'&&receipt?.httpStatus!==undefined&&[400,403,404,409,422].includes(receipt.httpStatus);
}
function saveSingle(key:string,entries:Record<string,SingleJournalState>){
  sessionStorage.setItem(key,JSON.stringify(entries));
  if(singleKey.value===key)singlePending.value=entries;
}
async function guardedWrite<T>(id:string,action:SingleAction,write:()=>Promise<T>,keep?:(result:T)=>boolean){
  if(!actorKey.value||taskWriteBlocked(id))throw new Error('该任务有操作正在执行或待核验');
  const key=singleKey.value;
  saveSingle(key,{...singlePending.value,[id]:action});
  singleActive.add(id);
  function clear(){
    if(singleKey.value!==key)return;
    const entries={...singlePending.value};
    delete entries[id];
    saveSingle(key,entries);
  }
  try{
    const result=await write();
    if(!keep?.(result))clear();
    else if(action==='recover'&&singleKey.value===key)
      saveSingle(key,{...singlePending.value,[id]:'recover-accepted'});
    return result;
  }catch(error){
    if(knownWriteRejection(error))clear();
    throw error;
  }finally{singleActive.delete(id)}
}
function observeSingle(row:TrainingTask){
  const action=singlePending.value[row.task_id];
  if(!action||singleActive.has(row.task_id))return;
  const observed=action==='stop'&&row.status==='CANCELLED';
  if(!observed)return;
  const entries={...singlePending.value};
  delete entries[row.task_id];
  try{saveSingle(singleKey.value,entries);actionNotice.value='已观察到目标状态，无法确认是否由本次请求触发。';}
  catch{actionNotice.value='已观察到目标状态，但无法保存核验记录。';}
}
const pendingBatchKey=computed(()=>`training-batch-delete:${projectId}:${actorKey.value||'anonymous'}`);
const deletableRow=(row:TrainingTask)=>!row.legacy_only&&row.kind==='TRAINING'&&trainingBatchActionEligible(row as unknown as Record<string,unknown>,'delete');
// A batch request in flight blocks every training write; an unverified result
// only blocks the operations that would touch the same records.
const batchInFlight=computed(()=>batchBusy.value);
const otherMutationBusy=computed(()=>!!lifecycleBusy.value||stopBusy.value||recoveryBusy.value);
const pendingIds=computed(()=>new Set(pendingBatch.value?.ids||[]));
function onBatchSelection(rows:TrainingTask[]){batchSelected.value=rows.map(row=>row.task_id)}
function clearBatchSelection(){batchSelected.value=[];tableRef.value?.clearSelection()}
function readPendingBatch(){
  try{
    const raw=JSON.parse(sessionStorage.getItem(pendingBatchKey.value)||'null');
    if(!raw||!Array.isArray(raw.ids)||!raw.ids.length){pendingBatch.value=null;return}
    // Only a record that this actor and project wrote may be restored; an
    // anonymous or foreign record is ignored instead of adopted.
    if(String(raw.actor||'')!==actorKey.value||String(raw.project||'')!==projectId||!actorKey.value){
      pendingBatch.value=null;return;
    }
    pendingBatch.value={ids:raw.ids.filter((id:unknown)=>typeof id==='string'),
      requestedAt:String(raw.requestedAt||''),actor:actorKey.value,project:projectId};
  }catch{pendingBatch.value=null}
}
function writePendingBatch(value:{ids:string[];requestedAt:string;actor:string;project:string}|null){
  try{
    if(value)sessionStorage.setItem(pendingBatchKey.value,JSON.stringify(value));
    else sessionStorage.removeItem(pendingBatchKey.value);
  }catch{return false}
  pendingBatch.value=value;
  return true;
}
// Switching the confirmed actor invalidates any previous verification result so a
// stale count can never be reused in another scope.
watch(()=>workspace.actorKey,()=>{
  batchVerifyResult.value=null;batchNotice.value='';batchError.value='';
  readPendingBatch();
},{immediate:true});
function batchMessage(result:Awaited<ReturnType<typeof deleteTrainingTaskRecords>>){
  const parts=[`记录已删除 ${result.deleted} 条`];
  if(result.audit_retained_ids.length)parts.push(`其中 ${result.audit_retained_ids.length} 条按原证据规则保留受保护训练证据/产物，其余按原清理规则处理`);
  else parts.push('按原证据规则本次没有需要保留的受保护证据');
  parts.push(`跳过执行中 ${result.skipped_active} 条`,`未找到 ${result.missing} 条`);
  if(result.failures.length)parts.push(`失败 ${result.failures.length} 条`);
  parts.push('算法版本不受影响');
  return parts.join('；')+'。';
}
async function batchDelete(){
  // Batch deletion is mutually exclusive with every single-task write, in both
  // directions, so one action can never overwrite another's receipt.
  if(!batchSelected.value.length||batchBusy.value||pendingBatch.value||otherMutationBusy.value||batchSelected.value.some(taskWriteBlocked))return;
  if(!actorKey.value){batchError.value='当前会话身份未确认，不能提交批量删除。';return}
  const ids=[...batchSelected.value];
  if(!window.confirm(`确认删除 ${ids.length} 条已结束训练任务记录？记录删除后不可恢复，算法版本与按原规则保留的证据不受影响。`))return;
  batchBusy.value=true;batchError.value='';batchNotice.value='';batchVerifyResult.value=null;
  const scopeKey=pendingBatchKey.value,actor=actorKey.value;
  // The pending record must exist before the request; if it cannot be persisted
  // the submission is refused so a lost response can never be unverifiable.
  if(!writePendingBatch({ids,requestedAt:new Date().toISOString(),actor,project:projectId})){
    batchBusy.value=false;
    batchError.value='浏览器无法保存待核验记录，已取消提交；请允许会话存储后重试。';
    return;
  }
  const controller=new AbortController();
  try{
    const result=await deleteTrainingTaskRecords(projectId,ids,controller.signal);
    if(scopeKey!==pendingBatchKey.value)return;
    if(!writePendingBatch(null)){
      batchNotice.value=batchMessage(result);
      batchError.value='删除已执行，但浏览器无法清除本地待核验记录；请核对后使用“结束本次核验”。';
      return;
    }
    batchNotice.value=batchMessage(result);
    clearBatchSelection();
    await loadList();
  }catch(error){
    if(scopeKey!==pendingBatchKey.value)return;
    const status=(error as {httpStatus?:number}).httpStatus;
    // v48 rejects invalid/oversized payloads and unknown projects before any
    // deletion, so those responses are a definite "not executed".
    if(status===400||status===404||status===422){
      writePendingBatch(null);
      batchError.value=(error as Error).message;
    }else{
      batchError.value=`删除结果未知：${(error as Error).message}。已保留原提交记录，请先核对再决定后续操作。`;
    }
  }finally{batchBusy.value=false}
}
async function verifyBatchDeletion(){
  const pending=pendingBatch.value;
  if(!pending||batchVerifyBusy.value||batchBusy.value)return;
  const scopeKey=pendingBatchKey.value,actor=actorKey.value,expected=[...pending.ids];
  batchVerifyBusy.value=true;batchError.value='';
  const controller=new AbortController();
  try{
    const result=await readTrainingDeletionStatus(projectId,expected,controller.signal);
    // A response that arrives after the actor/project or pending identity changed
    // must not write into the new scope.
    const current=pendingBatch.value;
    if(scopeKey!==pendingBatchKey.value||actor!==actorKey.value||!current
      ||current.ids.length!==expected.length||current.ids.some(id=>!expected.includes(id)))return;
    batchVerifyResult.value=result.counts;
    const deleted=result.counts.deleted||0;
    if(deleted===expected.length){
      if(!writePendingBatch(null)){
        batchNotice.value=`已核对：${deleted} 条记录均已删除；但浏览器无法清除本地待核验记录，请稍后重试结束核验。`;
        return;
      }
      batchNotice.value=`已核对：${deleted} 条记录均已删除；受保护证据与产物是否保留以原任务证据为准，算法版本不受影响。`;
      clearBatchSelection();
      await loadList();
    }else{
      const remaining=result.items.filter(row=>row.state!=='deleted')
        .map(row=>`${row.job_id}（${({terminal:'记录仍在',active:'执行中',missing:'未找到',invalid:'ID 无效'} as Record<string,string>)[row.state]||row.state}）`);
      batchNotice.value=`核对结果：已删除 ${deleted} 条；未确认 ${remaining.length} 条：${remaining.slice(0,10).join('、')}${remaining.length>10?' 等':''}。本次核对不会自动重试；确认无误后可“结束本次核验”。`;
    }
  }catch(error){batchError.value=`核对失败：${(error as Error).message}`}
  finally{batchVerifyBusy.value=false}
}
// Ending the verification is not a success claim: it needs a trusted per-item
// result, an explicit confirmation and a persisted clear, and it never retries.
function endBatchVerification(){
  if(!pendingBatch.value||batchBusy.value||batchVerifyBusy.value)return;
  const pending=pendingBatch.value,counts=batchVerifyResult.value;
  if(!counts){
    batchError.value='尚未取得可信的逐项核对结果，不能结束本次核验。请先“核对删除状态”。';
    return;
  }
  const deleted=counts.deleted||0,remaining=pending.ids.length-deleted;
  const message=remaining
    ?`已核对：已删除 ${deleted} 条，未确认 ${remaining} 条。结束核验只解除本次保护，不代表这些记录已删除。确认结束？`
    :`已核对 ${deleted} 条记录均已删除，确认结束本次核验？`;
  if(!window.confirm(message))return;
  if(!writePendingBatch(null)){
    batchError.value='浏览器无法清除本地待核验记录，未解除保护；请稍后重试。';
    return;
  }
  batchNotice.value=remaining
    ?`已结束本次核验：已删除 ${deleted} 条，未确认 ${remaining} 条（未做任何自动重试）。如需清理，请重新核对资格后发起新操作。`
    :`已结束本次核验：${deleted} 条记录均已删除。`;
  batchVerifyResult.value=null;
}// Bounded text log read through the shared http owner (401/deadline/cancel are
// the same as every other native request; the caller's signal is abortable).
function loadLog(id:string) {
  void reads.run('log', signal => requestText(
    `/api/projects/${encodeURIComponent(projectId)}/jobs/${encodeURIComponent(id)}/log`,{signal},
  ).then(value=>value.slice(-120000)),value=>{
    if(param('task')===id&&task.value?.task_id===id)log.value=value;
  });
}
function stopPolling(){if(stopTimer!==undefined){window.clearInterval(stopTimer);stopTimer=undefined}pollController?.abort();pollController=null}
function startStatusPolling(id:string){
  stopPolling();
  stopTimer=window.setInterval(async()=>{
    if(!alive||param('task')!==id||task.value?.task_id!==id){stopPolling();return}
    try{
      pollController?.abort();
      pollController=new AbortController();
      const latest=await api.task(id,pollController.signal);
      if(!alive||param('task')!==id||task.value?.task_id!==id)return;
      task.value=latest;
      observeSingle(latest);
      if(TERMINAL_STATUSES.includes(latest.status)){
        stopPolling();
        if(stopPendingTaskId.value===id)stopPendingTaskId.value='';
        await loadList();
        if(param('task')===id&&latest.kind==='TRAINING'){
          void loadInitialization(id);
          await loadRecovery(id);
        }
      }
    }catch{/* keep the last proven state; next tick retries */}
  },2000);
}
async function loadRecovery(id:string,epoch=detailEpoch){
  recovery.value=null;
  await reads.run('recovery',signal=>fetchTrainingRecovery(projectId,id,signal),value=>{
    if(!alive||epoch!==detailEpoch||param('task')!==id||task.value?.task_id!==id)return;
    if(value.task_id!==id||value.project_id!==projectId)return;
    recovery.value=value;
  });
}
async function stopTask(){
  const current=task.value;
  if(batchInFlight.value){batchError.value='批量删除正在执行，请稍后再操作。';return}
  if(!current||taskWriteBlocked(current.task_id)||!canStop(current)||stopBusy.value||stopPendingTaskId.value===current.task_id)return;
  if(!window.confirm('确认停止该训练任务？停止请求会记录到原任务，进程安全终止后才进入取消终态。'))return;
  const id=current.task_id;
  stopBusy.value=true;actionNotice.value='';
  try{
    const updated=await guardedWrite(id,'stop',()=>stopTrainingTask(projectId,id,mutationSignal()),row=>row.status!=='CANCELLED');
    if(!alive||param('task')!==id||task.value?.task_id!==id)return;
    task.value=updated;
    if(TERMINAL_STATUSES.includes(updated.status)){
      actionNotice.value=`任务已停止：服务端返回${labels[updated.status]||updated.status}。`;
      stopPendingTaskId.value='';
      await loadList();
      if(updated.kind==='TRAINING'&&updated.status==='FAILED')await loadRecovery(id);
      return;
    }
    actionNotice.value='停止请求已记录，正在等待任务进入终态。';
    stopPendingTaskId.value=id;
    startStatusPolling(id);
    await loadList();
  }catch(cause){
    if(!alive||param('task')!==id||task.value?.task_id!==id)return;
    if(knownWriteRejection(cause)){
      actionNotice.value=`停止请求未受理：${cause instanceof Error?cause.message:'请求失败'}`;
      return;
    }
    actionNotice.value='停止状态待核验：未收到服务端回执，不会重复提交；正在按原任务身份核验。';
    stopPendingTaskId.value=id;
    startStatusPolling(id);
  }finally{stopBusy.value=false}
}
const stopPending=computed(()=>!!task.value&&stopPendingTaskId.value===task.value.task_id);
const recoverable=computed(()=>{
  const current=task.value,truth=recovery.value;
  return !!current&&!!truth&&current.project_id===projectId&&truth.project_id===projectId
    &&current.task_id===truth.task_id&&current.status==='FAILED'&&truth.task_status==='FAILED'
    &&truth.available===true&&truth.recoverable===true
    &&truth.recovery_action==='revalidate_checkpoint'
    &&recoveryPendingTaskId.value!==current.task_id;
});
const failureDiagnosis=computed(()=>{
  if(task.value?.status!=='FAILED'||recovery.value?.task_status!=='FAILED')return undefined;
  const diagnosis=recovery.value.diagnosis;
  return diagnosis&&typeof diagnosis==='object'?diagnosis:undefined;
});
const failureSummary=computed(()=>{
  if(failureDiagnosis.value?.summary)return failureDiagnosis.value.summary;
  const copy=task.value?taskFailureCopy(task.value):null;
  if(copy)return copy.label;
  return task.value?.error?'训练执行异常':'服务端未提供具体原因。可查看日志及诊断。';
});
const failureSuggestion=computed(()=>{
  if(failureDiagnosis.value?.suggestions?.length)return failureDiagnosis.value.suggestions[0];
  const copy=task.value?taskFailureCopy(task.value):null;
  if(copy)return copy.suggestion;
  return task.value?.error?'查看日志与诊断，核对原始错误后再决定是否重试。':'';
});
const recoveryProgress=computed(()=>{
  const current=task.value,truth=recovery.value;
  if(!current||singlePending.value[current.task_id]!=='recover-accepted')return '';
  if(!truth||truth.task_id!==current.task_id||truth.task_status!==current.status)
    return '恢复已受理，等待正式证据。';
  const execution=truth.checkpoint_execution;
  if(execution&&execution.status===current.status){
    if(execution.status==='SUCCEEDED'||execution.status==='PARTIAL_SUCCESS')
      return `检查点执行第 ${execution.attempt} 次已有终态证据，仍需核对原恢复请求。`;
    if(execution.status==='FAILED'||execution.status==='CANCELLED')
      return `检查点执行第 ${execution.attempt} 次未成功，仍需核对原恢复请求。`;
  }
  if(['QUEUED','WAITING_RESOURCE'].includes(truth.task_status))return '恢复已受理，原任务正在排队。';
  if(truth.task_status==='RUNNING')return '原任务正在执行，等待恢复结论。';
  return '原任务已进入终态，恢复结果仍待核验。';
});
const recoveryEligibility=computed(()=>{
  if(task.value?.kind!=='TRAINING'||task.value.status!=='FAILED')return '';
  if(recoveryPendingTaskId.value===task.value.task_id)return '恢复请求结果待核验';
  if(reads.busy.recovery)return '正在读取恢复资格';
  if(reads.errors.recovery)return '恢复资格读取失败，请刷新详情后重新核验';
  if(recoverable.value)return '服务端允许恢复结果校验';
  const truth=recovery.value;
  if(truth?.task_status!=='FAILED')return '恢复资格待核验';
  if(truth.available===true&&truth.recoverable===false)return '恢复证据可用，服务端未授权恢复';
  if(truth.available===false)return '恢复证据不可用，当前无法恢复';
  return '恢复资格待核验';
});
async function recoverResult(){
  const current=task.value;
  if(batchInFlight.value||(current&&pendingIds.value.has(current.task_id))){
    batchError.value='该任务存在未核验的批量删除或批量删除正在执行，请先核对后再做恢复校验。';return;
  }
  if(!current||taskWriteBlocked(current.task_id)||!recoverable.value||recoveryBusy.value)return;
  const id=current.task_id;
  if(!window.confirm('对该任务执行“恢复结果校验”？这会核验既有检查点，不会继续训练，也不会新建训练任务。'))return;
  recoveryBusy.value=true;actionNotice.value='';
  try{
    const result=await guardedWrite(id,'recover',()=>requestTrainingRecovery(projectId,id,'revalidate_checkpoint',mutationSignal()),()=>true);
    if(!alive||param('task')!==id||task.value?.task_id!==id)return;
    if(result.task_id!==id){actionNotice.value='恢复受理回执与当前任务不一致，已停止采信。';return}
    await loadDetail();
    if(!alive||param('task')!==id||task.value?.task_id!==id)return;
    actionNotice.value=`恢复请求已受理（状态 ${result.status}），等待原任务更新。`;
    recoveryPendingTaskId.value=id;
    startStatusPolling(id);
  }catch(cause){
    if(!alive||param('task')!==id||task.value?.task_id!==id)return;
    if(knownWriteRejection(cause)){
      actionNotice.value=`恢复请求未受理：${cause instanceof Error?cause.message:'请求失败'}`;
    }else{
      actionNotice.value='恢复请求结果待核验：未收到服务端回执，不会重复提交；请核验原任务与恢复证据。';
      recoveryPendingTaskId.value=id;
      startStatusPolling(id);
    }
    await loadRecovery(id);
  }finally{recoveryBusy.value=false}
}
async function verifySingleOperation(id:string){
  const action=singlePending.value[id],key=singleKey.value;
  if(!id||singleCheckBusy.value||singleActive.has(id)||singleJournalInvalid.value)return;
  if(action!=='delete'&&action!=='promote'&&action!=='recover'&&action!=='recover-accepted'){
    await loadDetail();
    if(key===singleKey.value&&singlePending.value[id]===action&&param('task')===id
       &&(action==='pause'||action==='resume')&&!reads.errors.detail)
      singleCheckMessage.value='原任务已刷新。当前状态无法关联本次写入，已保留待核记录。';
    return;
  }
  singleCheckBusy.value=true;singleCheckMessage.value='';
  try{
    if(action==='delete'){
      const result=await readTrainingDeletionStatus(projectId,[id],controller.signal);
      if(key!==singleKey.value||singlePending.value[id]!==action)return;
      if(result.items.some(item=>item.job_id===id&&item.state==='deleted')){
        const entries={...singlePending.value};delete entries[id];saveSingle(key,entries);
        if(param('task')===id)close();
        lifecycleNotice.value='删除登记已确认。';await loadList();return;
      }
      singleCheckMessage.value='未取得删除登记，继续保留待核记录。';
    }else{
      if(action==='promote')await api.task(id,controller.signal);
      else await loadRecovery(id);
      if(key!==singleKey.value||param('task')!==id)return;
 singleCheckMessage.value=action==='promote'?'当前队列状态不能证明原插队操作已执行，请核对原任务状态。':
        reads.errors.recovery?'恢复证据读取失败，已保留待核记录。':
 '当前恢复证据不能确认原请求已结束，请核对原任务中的尝试记录。';
    }
  }catch(cause){
    if(key===singleKey.value)singleCheckMessage.value=cause instanceof Error?cause.message:'原任务证据读取失败';
  }finally{singleCheckBusy.value=false;}
}
async function verifyRecovery(){
  const id=task.value?.task_id;
  if(!id||param('task')!==id)return;
  if(batchInFlight.value||pendingIds.value.has(id)){
    batchError.value='该任务存在未核验的批量删除或批量删除正在执行，请先核对后再核验恢复状态。';return;
  }
  await loadDetail();
}
function refresh() {
  void loadList();
  loadDetail();
}
watch(()=>Object.values(listParams()).join('\0'),()=>{
  window.clearTimeout(filterTimer);
  const filters=listParams();
  query.value=filters.query;
  status.value=filters.status;
  kind.value=filters.kind;
  algorithmFilter.value=filters.algorithm;
  priorityFilter.value=filters.priority;
  void loadList(true);
},{immediate:true});
watch(()=>param('task'),(task,previous)=>{if(task&&!previous)detailInstance.value++;detailTab.value=param('detail')==='data'?'data':'curves';void loadDetail()},{immediate:true});
watch(detailTab,tab=>{if((tab==='curves'||tab==='resources')&&task.value?.kind==='TRAINING'&&!reads.busy.curves&&!telemetry.value&&!detailHistory.value.length)loadCurves(task.value)});
function prev() {
  const cursor = page.value?.offset!=null?page.value.previous_cursor||'':previousCursors.get(param('cursor'))||param('previous');
  navigate({...listParams(),cursor,previous:previousCursors.get(cursor)||''});
}
function next() {
  const nextCursor = page.value?.next_cursor;
  if (!nextCursor) return;
  const previous = param('cursor');
  previousCursors.set(nextCursor,previous);
  navigate({...listParams(),cursor:nextCursor,previous});
}
const labels:Record<string,string> = {
  QUEUED:'排队中', WAITING_RESOURCE:'等待资源', RUNNING:'运行中', PAUSED:'已暂停',
  AWAITING_CONFIRMATION:'等待确认', CANCEL_REQUESTED:'已请求取消', CANCELLED:'已取消',
  FAILED:'失败', SUCCEEDED:'已完成', PARTIAL_SUCCESS:'部分成功',
  BLOCKED_BY_ENVIRONMENT:'环境阻断', BLOCKED_BY_HARDWARE:'硬件阻断',
};
const kinds:Record<string,string> = {TRAINING:'训练',TRAINING_PREPARE:'训练准备'};
function duration(milliseconds:number){
  const totalSeconds=Math.max(0,Math.floor(milliseconds/1000));
  if(totalSeconds<60)return `${totalSeconds} 秒`;
  const minutes=Math.floor(totalSeconds/60),seconds=totalSeconds%60;
  const hours=Math.floor(minutes/60),days=Math.floor(hours/24);
  if(days>0)return `${days} 天${hours%24?` ${hours%24} 小时`:''}${minutes%60?` ${minutes%60} 分`:''}`;
  if(hours>0)return `${hours} 小时${minutes%60?` ${minutes%60} 分`:''}${seconds?` ${seconds} 秒`:''}`;
  return `${minutes} 分钟${seconds?` ${seconds} 秒`:''}`;
}
// Only the server timeline is evidence: started_at/finished_at plus the status.
// A running task has no confirmed training duration, so it is labelled as the
// natural elapsed time since start; a terminal task without finished_at must not
// keep growing through Date.now().
function elapsed(row:TrainingTask){
  if(!row.started_at)return ['QUEUED','WAITING_RESOURCE'].includes(row.status)?'尚未开始':'缺少开始时间';
  const start=Date.parse(row.started_at);
  if(!Number.isFinite(start))return '缺少开始时间';
  if(row.finished_at){
    const end=Date.parse(row.finished_at);
    if(!Number.isFinite(end)||end<start)return '结束时间无效';
    return '终态 '+duration(end-start);
  }
  if(TERMINAL_STATUSES.includes(row.status))return '缺少结束时间';
  const elapsedMs=Date.now()-start;
  if(elapsedMs<0)return '开始时间异常';
  return '自然 '+duration(elapsedMs);
}
function elapsedHint(row:TrainingTask){
  if(!row.started_at)return '服务端尚未记录开始时间';
  if(row.finished_at)return '开始至结束的终态耗时';
  if(TERMINAL_STATUSES.includes(row.status))return '终态缺少结束时间，不做推算';
  if(Date.now()-Date.parse(row.started_at)<0)return '服务端开始时间晚于当前时间，暂不推算';
  return '开始至本次读取的自然经过时间，含排队后等待与暂停，非已确认有效训练时长';
}
function progressText(row:TrainingTask){
  const progress=Number(row.progress_percent);
  return Number.isFinite(progress)?`${Math.round(progress)}%`:'未提供';
}
function taskTableIssue(row:TrainingTask){
  const raw=String(row.error||'').replace(/\s+/g,' ').trim();
  if(!raw)return '';
  return taskFailureCopy(row)?.label||'执行异常，查看详情核对原文';
}
function taskFailureCopy(row:TrainingTask){
  const raw=String(row.error||'').replace(/\s+/g,' ').trim();
  if(!raw)return null;
  const known:[RegExp,string,string][]=[
    [/final validation failed|final[_ ]validation.*fail|最终模型验证失败/i,'最终模型验证失败','查看最终验证日志与诊断，确认失败原因后决定是否恢复或重试。'],
    [/no space left on device|\bENOSPC\b|disk(?: is)? full|磁盘空间不足/i,'磁盘空间不足','释放训练磁盘空间后重试，或核对任务恢复资格。'],
    [/cuda out of memory|\bOOM\b|out of memory|显存.*不足|内存不足/i,'显存或内存不足','降低输入尺寸或批量规模，或改用资源足够的训练设备后重试。'],
    [/permission denied|\bEACCES\b|\bEPERM\b|not permitted|权限不足|无权限/i,'权限不足','核对运行账号与资源目录权限后重试。'],
    [/connection refused|connection reset|network is unreachable|fetch failed|连接失败|网络不可达/i,'训练服务连接失败','检查训练服务进程与网络后重试。'],
    [/timed out|\btimeout\b|超时/i,'训练请求超时','检查训练服务负载后重试，并保留原任务回执。'],
    [/training process exited|returncode=|process terminated|exit code|进程退出/i,'训练进程异常退出','查看训练日志与诊断，确认异常退出原因后决定是否恢复或重试。'],
  ];
  for(const [pattern,label,suggestion] of known)if(pattern.test(raw))return {label,suggestion};
  return null;
}
function detailProgress(row:TrainingTask){
  const progress=row.progress_percent;
  return typeof progress==='number'&&Number.isFinite(progress)&&progress>=0&&progress<=100?progress:null;
}
function epochText(row:TrainingTask){
  const current=row.training_display_progress?.current_epoch??row.current_epoch;
  const total=row.training_display_progress?.total_epochs??row.total_epochs;
  if(typeof current!=='number'||!Number.isFinite(current)||current<0)return '';
  return typeof total==='number'&&Number.isFinite(total)&&total>0?`${current} / ${total}`:String(current);
}
const phaseLabels:Record<string,string>={
  training:'模型训练',final_validation:'最终验证',validation:'验证',
  finished:'已完成',completed:'已完成',preparing:'准备训练',waiting_resource:'等待资源',cancelling:'正在停止',stopping:'正在停止',
};
function knownPhase(row:TrainingTask){
  const phase=(row.status==='FAILED'?recovery.value?.failure_stage:undefined)||row.training_display_progress?.phase||row.phase;
  return phase?phaseLabels[phase]||phase:'';
}
function rowPhase(row:TrainingTask){
  const phase=row.training_display_progress?.phase||row.phase||'';
  return phase?phaseLabels[phase]||phase:'';
}
const detailState=computed(()=>{
  switch(task.value?.status){
    case 'QUEUED': case 'WAITING_RESOURCE':return 'waiting';
    case 'RUNNING':return 'active';
    case 'SUCCEEDED':case 'PARTIAL_SUCCESS':return 'result';
    case 'FAILED':case 'BLOCKED_BY_ENVIRONMENT':case 'BLOCKED_BY_HARDWARE':return 'problem';
    default:return 'other';
  }
});
function durationText(seconds:number){
  const total=Math.max(0,Math.round(seconds));
  if(total<60)return `${total} 秒`;
  const hours=Math.floor(total/3600),minutes=Math.floor((total%3600)/60),remainder=total%60;
  if(hours)return `${hours} 小时${minutes?` ${minutes} 分`:''}${remainder?` ${remainder} 秒`:''}`;
  return remainder?`${minutes} 分 ${remainder} 秒`:`${minutes} 分`;
}
function eta(row:TrainingTask){
  if(TERMINAL_STATUSES.includes(row.status))return '不适用（已结束）';
  if(['QUEUED','WAITING_RESOURCE'].includes(row.status))return '不适用（尚未开始训练）';
  if(row.status==='PAUSED')return '暂停中';
  const display=row.training_display_progress;
  const phase=String(display?.phase||row.phase||'').toLowerCase();
  if(!phase.includes('train')||phase.includes('prepare'))return '待估算（非训练阶段不估算）';
  const serverEta=Number(display?.eta_seconds);
  if(display?.eta_stale!==true&&Number.isFinite(serverEta)&&serverEta>0)
    return `约 ${durationText(serverEta)}（服务端训练 ETA）`;
  return '待估算（服务端未提供有效训练 ETA）';
}
function etaCell(row:TrainingTask){
  const value=eta(row);
  if(value.startsWith('待估算'))return '待估算';
  if(value.startsWith('不适用'))return '不适用';
  return value.replace(/^约 (.+)（服务端训练 ETA）$/,'约 $1');
}
function canStop(row:TrainingTask) {
  return !row.legacy_only && row.kind==='TRAINING' && ['QUEUED','WAITING_RESOURCE','RUNNING','PAUSED'].includes(row.status) &&
    !['cancelling','stopping','starting','pausing','resuming','cleaning_training_process','process_cleanup_blocked'].includes(row.phase||'');
}
const transitionalPhase=(row:TrainingTask|null)=>!!row&&['cancelling','stopping','starting','pausing','resuming','cleaning_training_process','process_cleanup_blocked'].includes(row.phase||'');
// Reuse the original task-wall eligibility projection for real v48 lifecycle
// actions, and render delete only for terminal tasks (v12 endpoint contract).
const canPause=computed(()=>!!task.value&&!task.value.legacy_only&&task.value.kind==='TRAINING'&&trainingBatchActionEligible(task.value,'pause')&&!transitionalPhase(task.value));
const canResume=computed(()=>!!task.value&&!task.value.legacy_only&&task.value.kind==='TRAINING'&&trainingBatchActionEligible(task.value,'resume')&&!transitionalPhase(task.value));
const canPromote=computed(()=>!!task.value&&!task.value.legacy_only&&task.value.kind==='TRAINING'&&['queued','waiting','pending'].includes(trainingDisplayStatus(task.value))&&!transitionalPhase(task.value));
const canDeleteRecord=computed(()=>!!task.value&&!task.value.legacy_only&&trainingBatchActionEligible(task.value,'delete'));
function lifecycleFailure(kind:string,error:unknown){
  if(knownWriteRejection(error)){lifecycleError.value=`${kind}请求未受理：${error instanceof Error?error.message:'请求失败'}`;return}
  lifecycleError.value='';
  lifecycleNotice.value=`${kind}结果待核验：未收到服务端确认回执；不会重复提交，已按原任务身份核验状态。`;
}
async function lifecycleAction(action:'pause'|'resume'|'promote'){
  const current=task.value;
  if(batchInFlight.value){batchError.value='批量删除正在执行，请稍后再操作。';return}
  if(!current||current.legacy_only||taskWriteBlocked(current.task_id)||lifecycleBusy.value)return;
  if((action==='pause'&&!canPause.value)||(action==='resume'&&!canResume.value)||(action==='promote'&&!canPromote.value))return;
  const id=current.task_id;
  const request=++lifecycleRequest;
  lifecycleTaskId.value=id;
  lifecycleBusy.value=action;lifecycleNotice.value='';lifecycleError.value='';actionNotice.value='';
  const signal=mutationSignal();
  try{
    await guardedWrite(id,action,()=>runTrainingLifecycleAction(projectId,id,action,signal));
    if(!alive||param('task')!==id)return;
    await loadDetail();
    if(!alive||param('task')!==id||task.value?.task_id!==id)return;
    lifecycleNotice.value=action==='pause'?'暂停请求已受理，任务状态与进程以服务端为准。'
      :action==='resume'?'继续训练请求已受理，任务状态与进程以服务端为准。'
      :'已请求将任务排到当前训练资源队列最前。';
    await loadList();
  }catch(error){
    if(signal.aborted||!alive)return;
    lifecycleFailure(action==='pause'?'暂停':action==='resume'?'继续训练':'插队',error);
    await loadDetail().catch(()=>{});
    if(lifecycleNotice.value)startStatusPolling(id);
  }finally{if(request===lifecycleRequest)lifecycleBusy.value=''}
}
function selectDetailAction(command: string){
  if(command==='delete'&&task.value){
    pendingMenuDelete={taskId:task.value.task_id,instance:detailInstance.value};
  }
}
async function onDetailMenuVisibility(visible: boolean){
  if(visible||!pendingMenuDelete)return;
  const origin=pendingMenuDelete;
  pendingMenuDelete=null;
  // Let the teleported menu release its focus trap before opening the
  // browser confirmation. Escape then belongs to the task detail again.
  await nextTick();
  if(!alive||origin.instance!==detailInstance.value||origin.taskId!==param('task')||origin.taskId!==task.value?.task_id)return;
  detailActionTrigger.value?.$el.focus({preventScroll:true});
  await deleteTask();
}
async function deleteTask(){
  const current=task.value;
  // Only a pending record that covers this task conflicts with deleting it; an
  // unrelated pending batch must not block other records.
  if(current&&pendingIds.value.has(current.task_id)){batchError.value='该任务存在未核验的批量删除，请先核对后再删除记录。';return}
  if(batchInFlight.value){batchError.value='批量删除正在执行，请稍后再操作。';return}
  if(!current||current.legacy_only||taskWriteBlocked(current.task_id)||!canDeleteRecord.value||lifecycleBusy.value)return;
  if(!window.confirm('确认删除这条已结束训练任务记录？已经生成的算法版本不会删除。'))return;
  const id=current.task_id;
  const requestProject=projectId;
  const requestEpoch=detailEpoch;
  const requestInstance=detailInstance.value;
  const request=++lifecycleRequest;
  const sameOpenDetail=()=>alive&&projectId===requestProject&&detailEpoch===requestEpoch&&
    detailInstance.value===requestInstance&&param('task')===id&&task.value?.task_id===id;
  lifecycleTaskId.value=id;
  lifecycleBusy.value='delete';lifecycleNotice.value='';lifecycleError.value='';actionNotice.value='';
  const signal=mutationSignal();
  try{
    await guardedWrite(id,'delete',()=>deleteTrainingTaskRecord(projectId,id,signal));
    if(!alive||projectId!==requestProject)return;
    // A late result belongs to the original project/task/open generation.
    // It can refresh the authoritative list, but must neither close another
    // detail (including a later reopen of the same task id) nor overwrite
    // another task's lifecycle notice/error.
    if(lifecycleTaskId.value===id)
      lifecycleNotice.value='已结束的训练任务记录已删除；已生成的算法版本不受影响。';
    if(sameOpenDetail())close();
    await loadList();
  }catch(error){
    if(signal.aborted||!alive||projectId!==requestProject)return;
    if(lifecycleTaskId.value===id)lifecycleFailure('删除任务记录',error);
    await loadList().catch(()=>{});
  }finally{if(request===lifecycleRequest)lifecycleBusy.value=''}
}
</script>
<template><section class="training-tasks">
  <header class="training-tasks-heading">
   <div>
    <h1>训练任务</h1>
   </div>
   <div class="task-page-actions">
    <el-button type="primary" @click="createAlgorithm='';creating=true">新建训练</el-button>
    <el-button class="workspace-action-secondary" :aria-pressed="managingLifecycle" :disabled="actionBatchBusy||batchBusy" @click="toggleLifecycleMode">
      {{managingLifecycle?'退出批量':'批量操作'}}
    </el-button>
   </div>
  </header>
<nav class="training-status-groups" aria-label="训练任务状态分组">
  <button v-for="[key,label] in groups" :key="key" type="button" :aria-pressed="(param('group')||'all')===key" @click="pickGroup(key)">
    {{label}} <span>{{groupCounts?.[key]??'—'}}</span>
  </button>
</nav>
<form @submit.prevent="search"><el-input v-model="query" @input="scheduleTaskSearch" aria-label="搜索任务 ID 或阶段" placeholder="搜索任务 ID 或阶段"/><div class="task-filters" role="group" aria-label="任务筛选"><el-select v-model="status" @change="search" aria-label="状态" placeholder="状态"><el-option label="全部状态" value=""/><el-option v-for="v in page?.filter_options.status||[]" :key="v" :label="labels[v]||v" :value="v"/></el-select><el-select v-model="algorithmFilter" @change="search" aria-label="所属算法" placeholder="所属算法" filterable>
  <el-option value="" label="全部算法"/><el-option v-for="[id,name] in algorithmOptions" :key="id" :value="id" :label="name"/>
</el-select><el-select v-model="priorityFilter" @change="search" aria-label="优先级" placeholder="优先级">
  <el-option value="" label="全部优先级"/><el-option v-for="value in priorityOptions" :key="value" :value="String(value)" :label="String(value)"/>
</el-select><el-select v-model="kind" @change="search" aria-label="类型"  placeholder="类型"><el-option label="全部类型" value=""/><el-option v-for="v in page?.filter_options.kind||[]" :key="v" :label="kinds[v]||v" :value="v"/></el-select></div><div class="task-filter-actions" role="group" aria-label="查询操作"><el-button native-type="submit" class="workspace-action-secondary">查询</el-button><el-button class="workspace-action-ghost" @click="resetFilters">重置</el-button><el-button class="workspace-action-icon" :icon="Refresh" :loading="reads.busy.tasks" aria-label="刷新任务" title="刷新任务" @click="refresh"/></div></form>
<div v-if="managingLifecycle&&selectedLifecycle.size" class="training-batch-bar" role="group" aria-label="训练任务批量操作">
  <span>已选 {{selectedLifecycle.size}} 项，选择跨页保留</span>
  <el-button v-for="item in selectedActions" :key="item.action" size="small"
    :type="item.action==='stop'?'danger':undefined" plain
    :disabled="!item.ids.length||item.ids.some(taskWriteBlocked)||actionBlocked||reads.busy.tasks||!!reads.errors.tasks" @click="runLifecycleBatch(item.action)">
    批量{{item.label}}（{{item.ids.length}}）
  </el-button>
  <el-button size="small" :disabled="actionBatchBusy" @click="selectedLifecycle.clear()">清空选择</el-button>
</div>
<p v-if="actionBatchError" role="alert">{{actionBatchError}}</p>
<section v-if="actionJournal" class="training-batch-bar" aria-label="批量任务回执">
  <span role="status">已核验 {{verifiedCount}} · 未执行或拒绝 {{rejectedCount}} · 待核验 {{pendingCount}}</span>
  <el-button v-if="actionBatchPending" :loading="actionBatchBusy" size="small" @click="lifecycleBatch.verify()">核验原任务状态</el-button>
  <details>
    <summary>逐项结果</summary>
    <ul><li v-for="item in actionJournal.items" :key="item.id"><code>{{item.id}}</code> · {{item.message}}</li></ul>
  </details>
</section>
<el-alert v-if="reads.errors.tasks" :title="reads.errors.tasks" type="error" :closable="false"/><el-alert v-if="!param('task')&&lifecycleError" :title="lifecycleError" type="error" :closable="false"/><el-alert v-if="!param('task')&&lifecycleNotice" :title="lifecycleNotice" type="info" :closable="false"/><div v-if="pendingBatch" class="training-batch-bar training-batch-pending" role="alert"><span>批量删除结果待核验：{{pendingBatch.ids.length}} 条记录（提交于 {{pendingBatch.requestedAt}}）</span><el-button size="small" type="primary" :loading="batchVerifyBusy" :disabled="batchBusy" @click="verifyBatchDeletion">核对删除状态</el-button><span v-if="batchVerifyResult">已删除 {{batchVerifyResult.deleted||0}} · 仍存在 {{batchVerifyResult.terminal||0}} · 执行中 {{batchVerifyResult.active||0}} · 未找到 {{batchVerifyResult.missing||0}}</span><el-button size="small" :disabled="batchBusy||batchVerifyBusy" @click="endBatchVerification">结束本次核验</el-button></div><div v-if="batchSelected.length" class="training-batch-bar" role="group" aria-label="已选任务操作">
  <span role="status">已选 {{batchSelected.length}} 条已结束记录</span>
  <el-button size="small" class="workspace-action-ghost" :disabled="batchBusy" @click="clearBatchSelection">清空选择</el-button>
  <el-button class="training-batch-danger" size="small" type="danger" plain :loading="batchBusy" :disabled="!!pendingBatch||batchInFlight||actionBatchBusy||actionBatchPending" @click="batchDelete">删除所选训练记录</el-button>
</div><p v-if="batchNotice" role="status">{{batchNotice}}</p><p v-if="batchError" role="alert">{{batchError}}</p><p v-if="reads.busy.tasks" role="status">{{page?'正在更新任务，暂时保留上次结果':'正在读取训练任务'}}</p><p v-else-if="reads.errors.tasks&&page" role="status">更新失败，以下为上次成功读取的结果。</p><p v-if="narrowTable&&page?.items.length" class="training-scroll-hint">左右滑动表格查看全部列</p><el-table v-if="page" ref="tableRef" :aria-busy="!!reads.busy.tasks" :data="page?.items||[]" row-key="task_id" empty-text="暂无任务" @selection-change="onBatchSelection"><el-table-column v-if="managingLifecycle" width="54">
  <template #header><el-checkbox aria-label="选择当前页可操作任务"
    :model-value="!!lifecycleRows.length&&lifecycleRows.every(row=>selectedLifecycle.has(row.task_id))"
    :disabled="!lifecycleRows.length||actionBlocked||reads.busy.tasks||!!reads.errors.tasks"
    @change="(value:unknown)=>lifecycleRows.forEach(row=>selectLifecycle(row,!!value))"/></template>
  <template #default="{row}"><el-checkbox :aria-label="'选择训练任务 '+row.task_id"
    :model-value="selectedLifecycle.has(row.task_id)"
    :disabled="row.legacy_only||!hasLifecycleAction(row)||actionBlocked||reads.busy.tasks||!!reads.errors.tasks"
    @change="(value:unknown)=>selectLifecycle(row,!!value)"/></template>
</el-table-column>
<el-table-column v-else type="selection" width="44" :selectable="(row:TrainingTask)=>!reads.busy.tasks&&!reads.errors.tasks&&!actionBlocked&&deletableRow(row)"/><el-table-column label="算法 / 任务" :min-width="narrowTable?(tightTable?108:118):196">
  <template #default="{row}">
    <strong class="task-list-name" :title="row.algorithm_name||row.algorithm_id">{{row.algorithm_name||row.algorithm_id||'—'}}</strong>
    <small v-if="row.task_name||row.version_id" class="task-version" :title="row.task_name||row.version_id">{{row.task_name||row.version_id}}</small>
  </template>
</el-table-column><el-table-column label="状态" :min-width="narrowTable?90:100"><template #default="{row}"><TaskStatusTag :status="row.status"/></template></el-table-column><el-table-column v-if="!narrowTable" prop="task_id" label="任务 ID" min-width="146" show-overflow-tooltip/><el-table-column v-if="!compactTable" label="类型" min-width="88"><template #default="{row}">{{ kinds[row.kind]||row.kind }}</template></el-table-column><el-table-column v-if="!compactTable" label="优先级" width="80"><template #default="{row}">{{row.queue_priority??'—'}}</template></el-table-column><el-table-column label="进度 / 阶段" :min-width="narrowTable?(tightTable?126:140):160"><template #default="{row}">
  <div class="task-progress-cell" :class="{'is-complete':row.status==='SUCCEEDED'}">
   <div class="task-progress-line"><span class="task-progress-phase">{{rowPhase(row)||'—'}}</span><strong class="task-progress-pct">{{detailProgress(row)===null?'未提供':progressText(row)}}</strong></div>
   <el-progress v-if="detailProgress(row)!==null" :percentage="detailProgress(row)!" :stroke-width="4" :show-text="false" aria-label="任务进度"/>
   <small v-if="row.error" class="task-error" :title="row.error">{{taskTableIssue(row)}}</small>
  </div>
 </template></el-table-column><el-table-column v-if="!compactTable" label="运行设备" min-width="105" show-overflow-tooltip><template #default="{row}">{{row.worker_id||row.resource_key||'未提供'}}</template></el-table-column><el-table-column label="耗时" min-width="118" show-overflow-tooltip><template #default="{row}"><span class="task-time" :title="`${elapsed(row)} · ${elapsedHint(row)}`">{{elapsed(row)}}</span></template></el-table-column><el-table-column label="预计剩余" min-width="150" show-overflow-tooltip><template #default="{row}"><span class="task-time" :title="eta(row)">{{etaCell(row)}}</span></template></el-table-column><el-table-column v-if="!compactTable" prop="created_at" label="创建时间" min-width="170" show-overflow-tooltip/><el-table-column label="操作" :width="narrowTable?104:112" fixed="right">
  <template #default="{row}">
    <div class="task-row-actions">
      <el-button link type="primary" @click="open(row.task_id)">详情</el-button>
      <OverflowActionMenu v-if="row.kind==='TRAINING'" :label="`更多任务操作：${row.task_id}`">
        <el-dropdown-item @click="openReport(row)">训练报告</el-dropdown-item>
        <el-dropdown-item @click="copyTaskId(row.task_id)">复制任务 ID</el-dropdown-item>
      </OverflowActionMenu>
    </div>
  </template>
</el-table-column></el-table><footer v-if="page"><span>本页 {{page.items.length}} 条<template v-if="page.total!=null"> · 共 {{page.total}} 条</template></span><el-button :disabled="reads.busy.tasks||!(page.previous_cursor??param('cursor'))" @click="prev">上一页</el-button><el-button :disabled="reads.busy.tasks||!page?.next_cursor" @click="next">下一页</el-button></footer>
<TrainingCreateDialog v-if="creating" :visible="creating" :algorithm="createAlgorithm"
  @close="creating=false" @algorithm="createAlgorithm=$event" @created="()=>loadList()" @view-task="viewCreatedTask"/>
<el-dialog :key="detailInstance" :model-value="!!param('task')" append-to-body destroy-on-close class="training-workflow-dialog"
  title="任务详情" width="min(1000px, calc(100vw - 24px))" align-center :close-on-click-modal="false" @close="close">
  <template v-if="param('task')===lifecycleTaskId">
    <el-alert v-if="lifecycleError" :title="lifecycleError" type="error" :closable="false"/>
    <el-alert v-else-if="lifecycleNotice" :title="lifecycleNotice" type="info" :closable="false"/>
  </template>
  <el-skeleton v-if="reads.busy.detail" :rows="8" animated/>
  <template v-else-if="reads.errors.detail"><el-alert :title="reads.errors.detail" type="error" :closable="false"/><el-button v-if="singlePending[param('task')]==='delete'" :loading="singleCheckBusy" @click="verifySingleOperation(param('task'))">核对删除登记</el-button><p v-if="singleCheckMessage" role="status">{{singleCheckMessage}}</p></template>
  <div v-else-if="task" class="task-detail">
    <section class="task-brief" :data-state="detailState" aria-label="当前任务状态">
      <div class="task-brief-header">
        <div>
          <span class="task-brief-kind">{{ kinds[task.kind]||task.kind }}</span>
          <h2>{{ task.algorithm_name||task.algorithm_id||task.task_id }}</h2>
          <p class="task-identity">任务 ID <code>{{task.task_id}}</code><span v-if="task.version_id"> · 版本 {{task.version_id}}</span><span v-if="task.queue_priority!=null"> · 队列优先级 {{task.queue_priority}}</span></p>
        </div>
        <TaskStatusTag :status="task.status"/>
      </div>
      <p v-if="actionNotice||stopPending" class="task-notice" role="status">{{ actionNotice||'停止状态待核验。只查询原任务，继续锁定重复提交。' }}</p>
      <p v-if="task.legacy_only" class="task-notice" role="status">历史任务来自旧版任务摘要，可查看任务状态与训练报告；停止、恢复和删除等旧版操作仍在兼容入口。</p>
      <div v-if="detailState==='problem'" class="task-problem" role="alert">
        <h3>{{ task.status==='FAILED'?'失败原因':'阻断原因' }}</h3>
        <strong v-if="failureDiagnosis?.title">{{failureDiagnosis.title}}</strong>
        <p>{{ failureSummary }}</p>
        <p v-if="failureSuggestion">{{failureSuggestion}}</p>
        <small v-if="knownPhase(task)">阶段 · {{ knownPhase(task) }}</small>
      </div>
      <div v-else-if="detailState==='waiting'" class="task-state-context">
        <h3>等待执行</h3>
        <p>{{ task.resource_wait_reason||'服务端未提供等待原因。' }}</p>
        <small v-if="task.resource_key">资源 · {{ task.resource_key }}</small>
      </div>
      <div v-else-if="detailState==='active'" class="task-state-context">
        <div class="task-progress-heading"><strong>{{ knownPhase(task)||'正在执行' }}</strong><strong v-if="detailProgress(task)!==null">{{ detailProgress(task) }}%</strong></div>
        <el-progress v-if="detailProgress(task)!==null" :percentage="detailProgress(task)!" :show-text="false"/>
        <dl class="task-key-facts">
          <div v-if="epochText(task)"><dt>Epoch</dt><dd>{{ epochText(task) }}</dd></div>
          <div v-if="task.started_at"><dt>自然耗时</dt><dd :title="elapsedHint(task)">{{ elapsed(task).replace(/^自然 /,'') }}</dd></div>
          <div><dt>预计剩余</dt><dd>{{ eta(task) }}</dd></div>
          <div v-if="task.worker_id||task.resource_key"><dt>运行资源</dt><dd>{{ [task.worker_id,task.resource_key].filter(Boolean).join(' · ') }}</dd></div>
        </dl>
      </div>
      <div v-else-if="detailState==='result'" class="task-state-context">
        <h3>{{ task.status==='SUCCEEDED'?'执行结果':'部分结果' }}</h3>
        <dl class="task-key-facts">
          <div v-if="detailProgress(task)!==null"><dt>整体进度</dt><dd>{{detailProgress(task)}}%</dd></div>
          <div v-if="task.version_id"><dt>模型版本</dt><dd>{{task.version_id}}</dd></div>
          <div v-if="task.finished_at"><dt>耗时</dt><dd :title="elapsedHint(task)">{{elapsed(task)}}</dd></div>
          <div v-if="task.worker_id||task.resource_key"><dt>运行资源</dt><dd>{{[task.worker_id,task.resource_key].filter(Boolean).join(' · ')}}</dd></div>
        </dl>
        <router-link v-if="task.algorithm_id&&task.version_id" :to="{name:'algorithms',params:{projectId},query:{algorithm:task.algorithm_id,version:task.version_id}}">查看版本</router-link>
      </div>
      <p v-else-if="task.resource_wait_reason||task.error" class="task-state-context">{{ task.resource_wait_reason||task.error }}</p>
      <p v-if="observedBest" class="task-observed-metric">已读取曲线最高 Val mAP50 <strong>{{(observedBest.map50*100).toFixed(1)}}%</strong> · Epoch {{observedBest.epoch}}</p>
      <p v-if="recoveryEligibility" class="recovery-eligibility" role="status"><strong>恢复资格</strong><span>{{recoveryEligibility}}</span></p>
      <p v-if="taskWriteBlocked(task.task_id)" role="status">{{recoveryProgress||'该任务有操作正在执行或待核验。'}}<el-button link :loading="singleCheckBusy" @click="verifySingleOperation(task.task_id)">查询原任务状态</el-button></p><p v-if="singleCheckMessage" role="status">{{singleCheckMessage}}</p><div class="detail-toolbar"><div class="detail-actions"><el-button v-if="canPause" size="small" :loading="lifecycleBusy==='pause'" :disabled="!!lifecycleBusy||taskWriteBlocked(task.task_id)" @click="lifecycleAction('pause')">暂停训练</el-button> <el-button v-if="canResume" size="small" :loading="lifecycleBusy==='resume'" :disabled="!!lifecycleBusy||taskWriteBlocked(task.task_id)" @click="lifecycleAction('resume')">继续训练</el-button> <el-button v-if="canPromote" size="small" :loading="lifecycleBusy==='promote'" :disabled="!!lifecycleBusy||taskWriteBlocked(task.task_id)" @click="lifecycleAction('promote')">插队（排到最前）</el-button> <el-button v-if="canStop(task)" type="danger" plain size="small" :loading="stopBusy" :disabled="stopPending||taskWriteBlocked(task.task_id)" @click="stopTask()">{{ stopPending ? '停止待核验' : '停止任务' }}</el-button> <el-button v-if="recoverable" type="primary" plain size="small" :loading="recoveryBusy" :disabled="taskWriteBlocked(task.task_id)" @click="recoverResult()">恢复结果校验</el-button> <el-button v-if="task.kind==='TRAINING'&&(recoveryPendingTaskId===task.task_id||(recovery&&!recoverable))" size="small" @click="verifyRecovery()">核验恢复状态</el-button><el-button v-if="stopPending" size="small" @click="loadDetail">核验停止状态</el-button></div><div class="detail-secondary">
        <el-button v-if="task.kind==='TRAINING'" link @click="openReport(task)">训练报告</el-button>
        <el-button link @click="loadDetail">刷新详情</el-button>
        <el-dropdown trigger="click" @command="selectDetailAction" @visible-change="onDetailMenuVisibility">
          <el-button ref="detailActionTrigger" link>更多任务操作</el-button>
          <template #dropdown><el-dropdown-menu>
            <el-dropdown-item @click="copyTaskId(task.task_id)">复制任务 ID</el-dropdown-item>
            <el-dropdown-item v-if="task.kind==='TRAINING'" @click="showDetailTab('diagnostics',taskLog)">训练日志</el-dropdown-item>
            <el-dropdown-item v-if="task.kind==='TRAINING'" @click="showDetailTab('data',initializationSection)">模型初始化回执</el-dropdown-item>
            <el-dropdown-item v-if="task.related_task_id" @click="open(task.related_task_id!)">打开准备子任务</el-dropdown-item>
            <el-dropdown-item v-if="canDeleteRecord" divided command="delete">删除任务记录</el-dropdown-item>
            <el-dropdown-item v-if="task.legacy_only" :divided="!canDeleteRecord">
              <a :href="bridge('task-detail',task.task_id)">旧版历史任务操作（兼容）</a>
            </el-dropdown-item>
          </el-dropdown-menu></template>
        </el-dropdown>
        <span v-if="clipboardNotice" role="status">{{clipboardNotice}}</span>
      </div>
      </div>
    </section>
    <el-tabs v-if="task.kind==='TRAINING'" v-model="detailTab" aria-label="训练详情视图">
      <el-tab-pane label="训练曲线" name="curves" lazy>
        <el-skeleton v-if="reads.busy.curves" :rows="4" animated/>
        <el-alert v-else-if="reads.errors.curves" :title="reads.errors.curves" type="error" :closable="false"/>
        <template v-else>
          <ReadOnlyFacts v-if="Object.keys(detailBest).length" :fields="Object.entries(detailBest)"/>
          <NativeReportCharts v-if="detailHistory.length" :history="detailHistory"/>
          <p v-else role="status" class="detail-empty">{{curvesEmptyText}}</p>
        </template>
      </el-tab-pane>
      <el-tab-pane label="训练资源" name="resources" lazy>
        <ReadOnlyFacts :truncate="['Worker','资源']" :fields="[['Worker',task.worker_id],['资源',task.resource_key],['等待原因',task.resource_wait_reason],...Object.entries(task.execution||{}),...Object.entries(telemetry?.runtime_resources||telemetry?.resolved_resources||{})]"/>
        <template v-if="telemetry?.runtime_metrics?.latest">
          <h3>最近采样</h3>
          <ReadOnlyFacts :fields="Object.entries(telemetry.runtime_metrics.latest)"/>
        </template>
        <p v-else-if="!reads.busy.curves">暂无可读取的运行采样。</p>
      </el-tab-pane>
      <el-tab-pane label="数据与配置" name="data">
        <section ref="initializationSection" class="diagnostic-section" aria-label="模型初始化回执">
          <TrainingInitializationReceipt :key="task.task_id" :evidence="initialization"
            :loading="!!reads.busy.initialization" :error="reads.errors.initialization||''"
            @refresh="loadInitialization(task.task_id)"/>
        </section>
        <h3>任务提交配置</h3><ReadOnlyFacts :fields="Object.keys(task.configuration||{}).length?Object.entries(task.configuration||{}):[['配置记录',null]]"/>
        <h3>已记录执行信息</h3><ReadOnlyFacts :fields="Object.keys(task.execution||{}).length?Object.entries(task.execution||{}):[['执行记录',null]]"/>
        <h3>请求的执行配置</h3><ReadOnlyFacts :fields="Object.entries(task.requested_execution||{})"/>
      </el-tab-pane>
      <el-tab-pane label="日志与诊断" name="diagnostics">
    <section ref="taskLog" class="diagnostic-section" aria-label="训练日志" :aria-busy="reads.busy.log"><div class="detail-section-heading"><h3>训练日志</h3><el-button :icon="Refresh" :loading="reads.busy.log" @click="loadLog(task.task_id)">刷新日志</el-button></div><p v-if="reads.busy.log" role="status">正在加载日志<span v-if="log">，以下为上次读取内容</span></p><p v-else-if="reads.errors.log" role="alert">{{reads.errors.log}}<span v-if="log">；以下为上次读取内容</span></p><pre v-if="log" tabindex="0" aria-label="训练日志">{{log}}</pre><p v-else-if="!reads.busy.log&&!reads.errors.log">暂无日志</p></section>

    <details class="detail-config">
      <summary>技术诊断</summary>
      <ReadOnlyFacts v-if="task.error||recovery?.primary_error_code||recovery?.failure_reason" :fields="[
        ['错误码',recovery?.primary_error_code||failureDiagnosis?.code],['任务原始错误',task.error],['恢复服务诊断',recovery?.failure_reason]
      ]"/>
      <ReadOnlyFacts :truncate="['任务 ID','准备子任务 ID','版本','Worker','资源']" :fields="[['任务 ID',task.task_id],...(task.related_task_id?[['准备子任务 ID',task.related_task_id] as [string,string]]:([] as [string,string][])),['执行尝试',task.attempt??null],['重试自',task.retry_of||null],['类型',task.kind],['状态',`${labels[task.status]||task.status} (${task.status})`],['持久状态',task.persisted_status],['进度（%）',task.progress_percent],['阶段',task.phase],['算法',task.algorithm_name||task.algorithm_id],['版本',task.version_id],['创建',task.created_at],['开始',task.started_at],['结束',task.finished_at],['耗时',elapsed(task)+'（'+elapsedHint(task)+'）'],['预计剩余',eta(task)],['Worker',task.worker_id],['资源',task.resource_key],['等待原因',task.resource_wait_reason],...Object.entries(task.execution||{})]"/>
      <p v-if="recovery">恢复证据：{{ recovery.available ? (recovery.recoverable ? '证据可用，服务端标记可恢复' : '证据可用，服务端未标记可恢复') : '证据不可用' }}{{ recovery.task_status ? ' · 任务状态 ' + recovery.task_status : '' }}{{ recovery.failure_stage ? ' · 阶段 ' + recovery.failure_stage : '' }}</p>
    </details>
      </el-tab-pane>
    </el-tabs>
  </div>
</el-dialog>
<el-dialog :model-value="!!reportJobId" append-to-body destroy-on-close class="training-workflow-dialog training-report-dialog"
  title="训练报告与评测" width="min(1160px, calc(100vw - 24px))" align-center :close-on-click-modal="false" @close="reportJobId=''">
  <NativeTrainingReport v-if="reportJobId" :key="reportJobId" embedded dialog-host :job-id="reportJobId"
    @change-job="reportJobId=$event" @view-task="viewReportReceipt"
    @open-version="openReportVersion" @open-conversions="openReportConversions" @open-delivery="openReportDelivery" @close="reportJobId=''"/>
</el-dialog>
</section>
</template>
<style scoped>
.task-list-name,.task-version{display:block;overflow:hidden;text-overflow:ellipsis}
.task-list-name{color:var(--ui-text);font-size:var(--ui-font-body);font-weight:var(--ui-weight-card);line-height:1.4;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;white-space:normal;overflow-wrap:anywhere}
.task-progress-cell{display:grid;gap:4px;min-width:0}
.task-progress-line{display:flex;align-items:baseline;justify-content:space-between;gap:8px;min-width:0;white-space:nowrap;font-variant-numeric:tabular-nums}
.task-progress-pct{flex:none;font-weight:600;color:var(--ui-text)}
.task-progress-cell.is-complete{--el-color-primary:var(--ui-text-secondary)}
.task-progress-cell.is-complete .task-progress-pct{font-weight:400;color:var(--ui-text-secondary)}
.task-progress-phase{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--ui-text-secondary)}
.task-progress-cell :deep(.el-progress){min-width:64px}
.task-time{font-variant-numeric:tabular-nums;white-space:nowrap}

.training-status-groups{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:8px;margin:10px 0}
.training-status-groups button{display:flex;align-items:center;justify-content:space-between;gap:6px;min-width:0;min-height:36px;cursor:pointer;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-control);padding:0 12px;background:var(--ui-surface);color:var(--ui-text);font:inherit;font-size:var(--ui-font-secondary);text-align:start}
.training-status-groups button:hover{background:var(--ui-action-neutral-hover)}
.training-status-groups button[aria-pressed="true"]{border-color:var(--ui-primary);background:var(--ui-primary-soft);color:var(--ui-primary-strong);font-weight:600}
.training-status-groups button:focus-visible{outline:2px solid var(--ui-focus);outline-offset:2px}
.training-status-groups span{margin-inline-start:auto;color:var(--ui-text-secondary);font-variant-numeric:tabular-nums}
.training-status-groups button[aria-pressed="true"] span{color:var(--ui-primary-strong)}
@media(max-width:700px){.training-status-groups{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media(max-width:420px){.training-status-groups{grid-template-columns:repeat(2,minmax(0,1fr))}}
.task-filters{flex-wrap:wrap}
.training-scroll-hint{margin:4px 0;color:var(--workspace-muted);font-size:12px}

.task-identity{overflow-wrap:anywhere}
.task-identity code{overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
.task-observed-metric{margin:0;padding:0 16px 12px;color:var(--workspace-muted)}
.task-observed-metric strong{color:var(--workspace-text)}

:global(.training-workflow-dialog.el-dialog){max-height:calc(100dvh - 32px);display:flex;flex-direction:column;margin:auto;padding:0;overflow:hidden}
:global(.training-workflow-dialog > .el-dialog__header){padding:16px 48px 14px 20px;margin:0;border-bottom:1px solid var(--el-border-color-lighter)}
:global(.training-workflow-dialog > .el-dialog__body){padding:16px 20px;min-height:0;overflow:auto;overscroll-behavior:contain}
@media(max-width:600px){:global(.training-workflow-dialog > .el-dialog__body){padding:12px}}

.training-tasks{padding:0}
.training-tasks-heading{display:flex;align-items:center;justify-content:space-between;gap:var(--ui-space-4);margin-block-end:var(--ui-space-4);flex-wrap:wrap}
.training-tasks-heading h1{margin:0;font-size:var(--ui-font-heading);line-height:1.3;font-weight:var(--ui-weight-heading)}
.detail-toolbar,.detail-section-heading,.detail-actions{display:flex;align-items:center;flex-wrap:wrap;gap:var(--ui-space-2)}
.detail-toolbar{justify-content:space-between;gap:var(--ui-space-3)}
.detail-secondary{display:flex;align-items:center;flex-wrap:wrap;gap:var(--ui-space-2)}
.detail-toolbar .detail-actions{padding:0;border-top:0}
.detail-section-heading{justify-content:space-between}
.task-brief{border:1px solid var(--workspace-line);border-radius:12px;background:var(--workspace-surface);box-shadow:var(--ui-shadow-panel);overflow:hidden}
.task-brief-header{display:flex;align-items:flex-start;justify-content:space-between;gap:var(--ui-space-3);padding:var(--ui-space-4);background:var(--ui-field-bg)}
.task-brief-header h2{margin:2px 0 0;font-size:19px;letter-spacing:-.02em;overflow-wrap:anywhere}
.task-brief-header p,.task-brief-kind{margin:4px 0 0;color:var(--workspace-muted);font-size:12px}
.task-state-context,.task-problem,.task-notice{margin:var(--ui-space-3) var(--ui-space-4);overflow-wrap:anywhere}
.task-problem,.task-notice{padding:var(--ui-space-3);border-radius:var(--ui-radius-control)}
.task-problem{background:var(--el-color-danger-light-9);border:1px solid var(--el-color-danger-light-7);color:var(--el-color-danger-dark-2)}
.task-notice{background:var(--el-color-warning-light-9);border:1px solid var(--el-color-warning-light-7);color:var(--el-color-warning-dark-2)}
.recovery-eligibility{display:flex;flex-wrap:wrap;gap:var(--ui-space-1) var(--ui-space-2);margin:var(--ui-space-3) var(--ui-space-4);color:var(--workspace-muted);font-size:13px}
.recovery-eligibility strong{color:var(--workspace-ink)}
.task-state-context h3,.task-problem h3{margin:0 0 var(--ui-space-1);font-size:14px}
.task-state-context p,.task-problem p{margin:0 0 var(--ui-space-1)}
.task-progress-heading{display:flex;justify-content:space-between;margin-bottom:var(--ui-space-2)}
.task-key-facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:var(--ui-space-2);margin:var(--ui-space-3) 0}
.task-key-facts>div{min-width:0}
.task-key-facts dt{font-size:12px;color:var(--workspace-muted)}
.task-key-facts dd{margin:2px 0 0;font-variant-numeric:tabular-nums;font-weight:600;overflow-wrap:anywhere}
.detail-config{margin:var(--ui-space-4) 0;padding:var(--ui-space-3);border:1px solid var(--workspace-line);border-radius:var(--workspace-radius)}
.detail-config summary{cursor:pointer;font-weight:650}
.task-brief .detail-toolbar{padding:var(--ui-space-2) var(--ui-space-4)}
.task-brief .detail-toolbar{border-top:1px solid var(--workspace-line)}
.detail-toolbar a,.task-state-context a{color:var(--ui-primary-strong);font-weight:550}
.detail-actions :deep(.el-button + .el-button){margin-left:0}
.detail-section-heading h3{margin:0}
.diagnostic-section{overflow-wrap:anywhere}
header,form,footer{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
header{justify-content:space-between}
.task-page-actions{display:flex;align-items:center;flex-wrap:wrap;gap:var(--ui-space-2)}
.task-page-actions .el-button{margin:0}
.task-row-actions{display:flex;align-items:center;gap:var(--ui-space-2)}
.task-row-actions .el-button{margin:0}
form{margin:12px 0;padding:12px;background:var(--workspace-surface);border:1px solid var(--workspace-line);border-radius:var(--workspace-radius)}
form > .el-input{flex:1 1 160px;max-width:280px}
.task-filters{display:grid;flex:1 1 440px;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}
.task-filters :deep(.el-select){width:100%;min-width:0}
.task-filter-actions{margin-inline-start:auto;display:flex;flex:none;align-items:center;gap:8px}
.task-filter-actions .el-button{margin:0}
@media(max-width:620px){.task-filters{flex-basis:100%;grid-template-columns:repeat(2,minmax(0,1fr))}}
.diagnostic-section{margin:16px 0;padding:12px;border:1px solid var(--workspace-line);border-radius:var(--workspace-radius);background:var(--workspace-surface)}
.diagnostic-section h3{margin-top:0}
footer{justify-content:flex-end;margin-top:12px;color:var(--workspace-muted);font-size:12px}
@media(min-width:800px) and (min-height:621px){
  .training-tasks > footer{
    position:sticky;bottom:0;z-index:3;margin-top:0;padding:8px 0;
    background:var(--workspace-surface);border-top:1px solid var(--workspace-line);
  }
}
@media(min-width:800px) and (max-width:1050px){
  .task-filters{display:grid;flex:1 1 100%;grid-template-columns:repeat(4,minmax(0,1fr))}
  .task-filters :deep(.el-select){width:100%;min-width:0}
}
@media(min-width:800px) and (max-height:620px){
  .training-tasks-heading{margin-block-end:8px}
  .training-tasks > form{
    display:grid;grid-template-columns:minmax(0,1fr) auto;
    gap:6px;margin:6px 0;padding:6px
  }
  .training-tasks > form > .task-filters{
    grid-column:1/-1;grid-row:2;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:6px
  }
  .task-filters :deep(.el-select){width:100%;min-width:0}
  .training-tasks > footer{margin-top:4px}
  .training-tasks > .el-table :deep(.el-table__body-wrapper .el-scrollbar__wrap){
    max-height:max(96px,calc(100dvh - 380px));
  }
}
.training-batch-bar{display:flex;align-items:center;flex-wrap:wrap;gap:8px;margin:0 0 8px;padding:8px 12px;background:var(--workspace-hover);border-radius:6px;font-size:12px;color:var(--workspace-ink)}
.training-batch-bar .training-batch-danger{margin-inline-start:auto}
.training-batch-pending{background:var(--el-color-warning-light-9);border:1px solid var(--el-color-warning-light-7)}
.task-error{display:block;margin-top:2px;max-inline-size:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--el-color-danger);font-size:12px}
.task-version{display:block;color:var(--ui-text-secondary);font-size:var(--ui-font-small);overflow-wrap:anywhere;margin-top:1px}
pre:focus-visible{outline:2px solid var(--el-color-primary);outline-offset:2px}
pre{white-space:pre-wrap;overflow:auto;max-height:300px;background:var(--workspace-page);padding:12px;border:1px solid var(--workspace-line);border-radius:6px}
</style>
