<script setup lang="ts">
import {computed,onBeforeUnmount,ref,watch} from 'vue';
import {request} from '../app/http';
import type {VersionDetail} from '../types/model-browse';
import {clearVersionWorkspaceCleanupIntent,isVersionWorkspaceCleanupTerminal,readVersionWorkspaceCleanupIntent,sameVersionWorkspacePreviewIdentity,saveVersionWorkspaceCleanupIntent,type VersionWorkspaceCleanupIntent} from '../api/version-workspace-cleanup-journal';
import ReadOnlyFacts from './ReadOnlyFacts.vue';
import TaskStatusTag from './TaskStatusTag.vue';
import {browseError,shownValue} from '../api/model-browse';
import {localizedReason} from '../app/verification-reasons';
const props=defineProps<{detail:VersionDetail;versionNames?:Record<string,string>;projectId?:string;back?:string;dialogHost?:boolean;actorKey?:string}>();
const emit=defineEmits<{openTrainingReport:[];openEvaluation:[];openConversionCreate:[];openConversions:[];openDelivery:[];workspaceGuard:[busy:boolean]}>();
// Lineage identity is never guessed from version names: a parent/base version is
// resolved only when the server returned its id and the caller already loaded that
// page; otherwise the raw id is shown as unresolved.
const resolve=(id?:string)=>id?(props.versionNames?.[id]||''):'';
// Schema v1 lineage is nested; a generic Object.entries would render objects as
// [object Object]. Surface the real owner fields and keep unknown values absent.
const lineageFacts=computed<[string,unknown][]>(()=>{
 const lineage=(props.detail.version.training_lineage||{}) as Record<string,unknown>;
 const base=(lineage.base||{}) as Record<string,unknown>;
 const execution=(lineage.execution||{}) as Record<string,unknown>;
 const artifacts=Array.isArray(lineage.artifacts)?lineage.artifacts as Record<string,unknown>[]:[];
 return ([
  ['任务 ID',lineage.task_id??lineage.training_job_id],['快照 ID',lineage.snapshot_id],['数据集修订',lineage.dataset_revision_id],
  ['基础版本 ID',base.version_id??lineage.base_version_id],['基础版本名称',base.version_name??lineage.base_version_name],
  ['基础模型',base.model??lineage.base_model],
  ['执行模式',execution.mode??lineage.execution_mode],
  ['执行设备',execution.requested_device||execution.actual_device||lineage.requested_device||lineage.actual_device],
  ['主产物 SHA256',artifacts[0]?.sha256??lineage.artifact_sha256],
 ] as [string,unknown][]).filter(([,value])=>value!==undefined&&value!==null&&value!=='');
});
const trainingStatus=computed(()=>{
 const reported=props.detail.version.training_status?.toUpperCase();
 if(reported&&['SUCCESS','COMPLETED','TRAINED','FINISHED'].includes(reported))return 'SUCCEEDED';
 if(reported==='CANCELED')return 'CANCELLED';
 return reported&&['ACCEPTED','QUEUED','WAITING_RESOURCE','PREPARING','RUNNING','PAUSED','FAILED','SUCCEEDED','PARTIAL_SUCCESS','CANCELLED'].includes(reported)?reported:'';
});
const displaySource=computed(()=>{
 const source=props.detail.version.source_type?.toUpperCase();
 return ({EXTERNAL_IMPORT:'外部导入',EXTERNAL:'外部来源',LOCAL:'本平台',TRAINING:'训练生成'} as Record<string,string>)[source||'']||(source?'来源待核验':'未提供');
});
const displayTime=(value?:string)=>value?.replace('T',' ');
function presentFields(fields:[string,unknown][]){
 return fields.filter(([,value])=>value!==undefined&&value!==null&&value!=='');
}
const versionBasics=computed(()=>presentFields([
 ['来源',displaySource.value],['框架',props.detail.version.framework],
 ['创建时间',displayTime(props.detail.version.created_at)],['完成时间',displayTime(props.detail.version.finished_at)],
 ['模型文件',props.detail.version.model_file?.file_name],['大小（MB）',props.detail.version.model_file?.size_mb],
]));
const modelFacts=computed(()=>presentFields([
 ['输入宽度',props.detail.version.model_metadata?.image_width],['输入高度',props.detail.version.model_metadata?.image_height],
 ['框架版本',props.detail.version.model_metadata?.framework_version],
 ['类别数',props.detail.version.class_count??props.detail.version.model_metadata?.class_count],
 ['类别证据',props.detail.version.model_metadata?.label_validation_status],['类别',props.detail.version.classes?.join(' / ')],
]));
const relatedVersions=computed(()=>presentFields([
 ['父版本',resolve(props.detail.version.parent_version_id)||props.detail.version.parent_version_id],
 ['基础版本',resolve(props.detail.version.base_version_id)||props.detail.version.base_version_id],
]));
const metricGroups=[['metrics','版本保存指标'],['val_metrics','Val 指标'],['test_metrics','Test / 独立评测指标']] as const;
const metricAliases=[
 ['mAP@0.50',['map50','mAP50','metrics/mAP50(B)']],
 ['mAP@0.50:0.95',['map50_95','mAP50_95','metrics/mAP50-95(B)']],
 ['精确率',['precision','metrics/precision(B)']],
 ['召回率',['recall','metrics/recall(B)']],
] as const;
const displayedMetrics=computed(()=>metricGroups.map(([key,label])=>{
 const metrics=props.detail.version[key];
 const fields=Object.entries(metrics||{});
 const primary:[string,unknown][]=[];
 const hasValue=(value:unknown)=>value!=null&&!(typeof value==='string'&&!value.trim());
 for(const [name,aliases] of metricAliases){
  const values=aliases.map(alias=>metrics?.[alias]).filter(hasValue);
  const value=values[0];
  if(typeof value==='number'&&Number.isFinite(value)&&values.every(entry=>entry===value)){
   primary.push([name,value]);
  }
 }
 return {key,label,primary,fields,hasValues:fields.some(([,value])=>hasValue(value))};
}));
const artifactTypes:Record<string,string>={original:'原始模型',conversion:'转换产物',converted:'转换产物'};
const storageStatuses:Record<string,string>={PENDING:'待上传',UPLOADING:'上传中',UPLOADED:'已上传',FAILED:'上传失败'};
interface ExternalWeight {weight_id:string;file_name?:string;file_path?:string;chip_code?:string;compute_platform_code?:string;file_size?:number;file_sha256?:string;local_sha256?:string;download_status?:string;download_error?:string;processing_label?:string;processing_reason?:string;artifact_id?:string;storage_status?:string;remote_sha256_verified?:boolean;remote_sha256_missing?:boolean;}
type VersionBrief={version_id:string;version_name?:string;version_no?:string;training_status?:string;source_type?:string;pretrained_eligible?:boolean};
const versionStates=ref<{current?:VersionBrief|null;latest?:VersionBrief|null;latest_trainable?:VersionBrief|null;latest_pretrained?:VersionBrief|null}|null>(null);
const externalWeights=ref<ExternalWeight[]>([]),weightsBusy=ref(false),weightsError=ref(''),downloading=ref(''),batchBusy=ref(false),batchMessage=ref('');
let weightRead=0;
interface WorkspaceResult {status?:string;deleted_logical_bytes?:number;candidate_logical_bytes?:number;physical_space_released?:number|null;blockers?:string[];updated_at?:string}
interface WorkspacePreview {
 ok:boolean;project_id:string;algorithm_id:string;version_id:string;task_id?:string|null;attempt?:number|null;snapshot_id?:string|null;
 eligible:boolean;blockers:string[];reason?:string|null;reason_details?:Record<string,string>;temporary_logical_bytes?:number|null;
 physical_space_released?:number|null;scope?:string|null;known_result?:WorkspaceResult|null;workspace?:Record<string,unknown>;
}
const workspaceOpen=ref(false),workspacePreview=ref<WorkspacePreview|null>(null),workspaceLoading=ref(false),workspaceBusy=ref(false),workspaceError=ref('');
const workspaceUncertain=ref(false);
const workspacePendingIntent=ref<VersionWorkspaceCleanupIntent|null>(null),workspaceJournalProblem=ref(''),workspacePreviewMismatch=ref(false);
let workspaceEpoch=0,workspaceAbort:AbortController|undefined;
const workspaceUrl=computed(()=>{
 if(!props.projectId)return '';
 return `/api/v62/projects/${encodeURIComponent(props.projectId)}/training-tasks/algorithms/${encodeURIComponent(props.detail.algorithm_id)}/versions/${encodeURIComponent(props.detail.version.id)}/workspace`;
});
const workspaceBlockLabels:Record<string,string>={
 TASK_ACTIVE:'训练任务尚未结束',EXECUTION_LEASE_PRESENT:'任务仍有执行租约',PROCESS_PRESENT:'任务仍有活动进程',
 PROCESS_IDENTITY_UNVERIFIED:'进程身份无法核验',ACTIVE_CONSUMER:'仍被活动任务引用',OWNERSHIP_UNVERIFIED:'工作区所有权证据未确认',
 UNSAFE_PATH:'工作区路径不安全',MODEL_EVIDENCE_UNVERIFIED:'训练产物模型证据未确认',RECOVERY_DEPENDENCY:'仍存在恢复依赖',
 MODEL_VERSION_CHANGED:'版本归属已变化',MODEL_VERSION_UNVERIFIED:'版本与原训练任务、快照或模型清单不能证明一致',
 MODEL_VERSION_SHARED:'该训练产物关联多个已验证版本，无法确定唯一可清理副本',
 TRAINING_TASK_BINDING_MISSING:'版本没有可证明的正式训练任务归属',
 TRAINING_TASK_BINDING_AMBIGUOUS:'版本的训练任务归属不唯一',
 TRAINING_TASK_NOT_FOUND:'未找到原项目下的正式训练任务',
 WORKSPACE_PROTECTED:'训练临时空间仍受工作区所有者保护',WORKSPACE_PREVIEW_STALE:'版本、任务或预检范围已变化',
};
const workspaceBlockers=computed(()=>{
 if(workspacePreviewMismatch.value)return ['原预检身份已变化：返回的任务、attempt 或 snapshot 与原清理请求不一致，原待核记录未核销且不可提交。'];
 const preview=workspacePreview.value;
 if(!preview)return [] as string[];
 return [...new Set(preview.blockers.map(code=>`${workspaceBlockLabels[code]||preview.reason_details?.[code]||code}（${code}）`))];
});
const workspaceEligibleDisplay=computed(()=>!!workspacePreview.value&&!workspacePreviewMismatch.value&&workspacePreview.value.eligible===true);
const workspaceKnownStatus=computed(()=>workspacePreviewMismatch.value?'':workspacePreview.value?.known_result?.status||'');
const workspaceTerminal=computed(()=>['deleted','already_clean'].includes(workspaceKnownStatus.value));
const workspaceKnownLabel=computed(()=>{
 if(workspacePreviewMismatch.value)return '';
 const preview=workspacePreview.value,receipt=preview?.known_result||{},status=workspaceKnownStatus.value;
 if(status==='deleted')return `已回收训练临时副本：逻辑 ${formatWorkspaceBytes(receipt.deleted_logical_bytes??receipt.candidate_logical_bytes)}；物理释放量未提供，不以逻辑大小冒充物理释放量。`;
 if(status==='already_clean')return '没有待回收的训练临时副本（原权威状态：已清理）。';
 if(status==='pending')return '原回收记录仍为待确认状态，请只核对原范围结果。';
 if(status==='retryable')return `上次回收结果未确认成功，请核对原范围结果（${formatWorkspaceBytes(receipt.candidate_logical_bytes)}）。`;
 if(status==='blocked')return '原回收记录被工作区保护条件阻止，未执行清理。';
 return status?`原回收记录状态：${status}`:'';
});
const workspaceCanConfirm=computed(()=>workspaceEligibleDisplay.value&&!workspaceLoading.value
 &&!workspaceUncertain.value&&!workspaceJournalProblem.value&&!workspacePreviewMismatch.value&&!workspaceTerminal.value
 &&!!props.actorKey&&workspaceKnownStatus.value!=='pending'&&typeof workspacePreview.value?.attempt==='number'
 &&typeof workspacePreview.value?.snapshot_id==='string'&&!!workspacePreview.value.snapshot_id);
function formatWorkspaceBytes(value:unknown){
 if(typeof value!=='number'||!Number.isFinite(value)||value<0)return '未测得';
 if(value<1024)return `${value} B`;
 if(value<1024*1024)return `${(value/1024).toFixed(1)} KB`;
 return `${(value/(1024*1024)).toFixed(1)} MB`;
}
function invalidateWorkspaceRequests(){
 workspaceEpoch++;workspaceAbort?.abort();workspaceAbort=undefined;
 workspaceOpen.value=false;workspacePreview.value=null;workspaceLoading.value=false;workspaceBusy.value=false;
 workspaceError.value='';workspaceUncertain.value=false;workspacePendingIntent.value=null;
 workspaceJournalProblem.value='';workspacePreviewMismatch.value=false;emit('workspaceGuard',false);
}
function workspaceController(){
 workspaceAbort?.abort();const controller=new AbortController();workspaceAbort=controller;
 return {controller,epoch:workspaceEpoch};
}
function workspaceUnknown(cause:unknown){
 const error=cause as {httpStatus?:number;outcome?:string};
 return error?.outcome==='UNKNOWN'||typeof error?.httpStatus!=='number'||error.httpStatus===408||error.httpStatus===425||error.httpStatus===429;
}
async function loadWorkspacePreview(options:{keepMessage?:boolean;uncertainReadback?:boolean}={}){
 if(!workspaceUrl.value)return undefined;
 const {controller,epoch}=workspaceController();
 workspaceLoading.value=true;if(!options.keepMessage)workspaceError.value='';
 try{
  const result=await request<WorkspacePreview>(workspaceUrl.value,{signal:controller.signal});
  if(epoch!==workspaceEpoch||controller.signal.aborted)return undefined;
  const scopeMatches=result.project_id===props.projectId&&result.algorithm_id===props.detail.algorithm_id&&result.version_id===props.detail.version.id;
  if(!scopeMatches){
   workspacePreview.value=result;workspacePreviewMismatch.value=true;workspaceUncertain.value=true;
   workspaceError.value='预检返回的项目、算法或版本与当前范围不一致，不能核销原待核清理请求。';
   return undefined;
  }
  const intent=workspacePendingIntent.value;
  if(intent){
   if(!sameVersionWorkspacePreviewIdentity(intent,result)){
    workspacePreview.value=result;workspacePreviewMismatch.value=true;workspaceUncertain.value=true;
    workspaceError.value='原预检身份已变化：返回的任务、attempt 或 snapshot 与原清理请求不一致，原待核记录未核销且不可提交。';
    return undefined;
   }
   workspacePreviewMismatch.value=false;workspacePreview.value=result;
   if(isVersionWorkspaceCleanupTerminal(result)){
    const cleared=clearVersionWorkspaceCleanupIntent(intent);
    if(cleared){workspacePendingIntent.value=null;workspaceUncertain.value=false;workspaceError.value='';}
    else{workspaceUncertain.value=true;workspaceError.value='原范围已显示终态，但待核清理记录未能清除，请刷新后重新核对。';}
   }else{
    workspaceUncertain.value=true;
    workspaceError.value='清理结果待核对：仅读取了原版本范围结果，未自动重新发送清理请求。';
   }
   return result;
  }
  workspacePreviewMismatch.value=false;workspacePreview.value=result;
  if(isVersionWorkspaceCleanupTerminal(result)){
   workspaceUncertain.value=false;if(!options.keepMessage)workspaceError.value='';
  }else if(result.known_result?.status==='pending'||options.uncertainReadback){
   workspaceUncertain.value=true;
   workspaceError.value='待核对：原范围尚无权威终态，仅可继续读取，不能重新提交。';
  }else{
   workspaceUncertain.value=false;
  }
  return result;
 }catch(cause){
  if(epoch!==workspaceEpoch||controller.signal.aborted)return undefined;
  if(workspacePendingIntent.value||options.uncertainReadback){
   workspaceUncertain.value=true;
   workspaceError.value='待核对：暂未读取到原版本范围的权威结果，请稍后重试读取。';
  }else if(!options.keepMessage)workspaceError.value=browseError(cause);
  return undefined;
 }finally{if(epoch===workspaceEpoch)workspaceLoading.value=false}
}
function openWorkspaceCleanup(){
 if(!props.projectId||workspaceBusy.value||!props.detail)return;
 invalidateWorkspaceRequests();
 let keepMessage=false,readbackUncertain=false;
 const lookup=readVersionWorkspaceCleanupIntent(props.actorKey||'',props.projectId,props.detail.algorithm_id,props.detail.version.id);
 if(lookup.state==='pending'){
  workspacePendingIntent.value=lookup.intent;workspaceUncertain.value=true;
  workspaceError.value='待核对：原清理请求结果尚未确认，只读取同范围权威结果。';
  keepMessage=true;readbackUncertain=true;
 }else if(lookup.state==='invalid'){
  workspaceJournalProblem.value=lookup.message;workspaceError.value=lookup.message;keepMessage=true;
 }
 workspaceOpen.value=true;emit('workspaceGuard',true);
 void loadWorkspacePreview({keepMessage,uncertainReadback:readbackUncertain});
}
function closeWorkspaceCleanup(){
 if(workspaceBusy.value||workspaceLoading.value)return;
 invalidateWorkspaceRequests();
}
function finishWorkspaceClose(done:()=>void){
 if(workspaceBusy.value||workspaceLoading.value)return;
 invalidateWorkspaceRequests();done();
}
function retryWorkspaceReadback(){
 if(workspaceBusy.value||workspaceLoading.value)return;
 void loadWorkspacePreview({keepMessage:true,uncertainReadback:true});
}
async function verifyWorkspaceActor(signal:AbortSignal){
 const current=props.actorKey||'';
 const session=await request<{authenticated?:boolean;provider?:string;user?:{username?:string}}>('/api/auth/session',{signal,cache:'no-store'});
 const live=session.authenticated&&session.user?.username?JSON.stringify([session.provider||'',session.user.username]):'';
 if(!current||live!==current||props.actorKey!==current)
  throw new Error('登录账号已变化，未发送清理请求。');
 return current;
}
async function confirmWorkspaceCleanup(){
 const preview=workspacePreview.value,epoch=workspaceEpoch,actor=props.actorKey||'';
 if(workspaceBusy.value||!workspaceCanConfirm.value||!preview||!props.projectId||!actor||
   typeof preview.task_id!=='string'||!preview.task_id.trim()||
   typeof preview.attempt!=='number'||!Number.isSafeInteger(preview.attempt)||preview.attempt<0||
   typeof preview.snapshot_id!=='string'||!preview.snapshot_id)return;
 const intent:VersionWorkspaceCleanupIntent={version:1,actor_key:actor,project_id:props.projectId,
  algorithm_id:props.detail.algorithm_id,version_id:props.detail.version.id,task_id:preview.task_id,
  attempt:preview.attempt,snapshot_id:preview.snapshot_id,created_at:Date.now()};
 const {controller}=workspaceController();
 workspaceBusy.value=true;workspaceError.value='';
 try{
  let verifiedActor:string;
  try{verifiedActor=await verifyWorkspaceActor(controller.signal);}
  catch(cause){if(epoch===workspaceEpoch&&!controller.signal.aborted)workspaceError.value=(cause as Error).message;return;}
  if(epoch!==workspaceEpoch||controller.signal.aborted)return;
  if(verifiedActor!==actor||!workspaceCanConfirm.value){
   if(epoch===workspaceEpoch)workspaceError.value='登录账号或预检范围已变化，未发送清理请求。';return;
  }
  try{saveVersionWorkspaceCleanupIntent(intent);}
  catch(cause){if(epoch===workspaceEpoch)workspaceError.value=(cause as Error).message;return;}
  workspacePendingIntent.value=intent;workspaceJournalProblem.value='';workspacePreviewMismatch.value=false;workspaceUncertain.value=true;
  let rejected=false;
  try{
   await request<WorkspacePreview>(workspaceUrl.value+'/cleanup',{method:'POST',signal:controller.signal,
    body:JSON.stringify({confirm:'release_training_workspace',attempt:intent.attempt,snapshot_id:intent.snapshot_id})});
  }catch(cause){
   if(epoch!==workspaceEpoch||controller.signal.aborted)return;
   if(workspaceUnknown(cause)){workspaceUncertain.value=true;}
   else{rejected=true;workspaceError.value=browseError(cause);}
  }
  if(epoch!==workspaceEpoch||controller.signal.aborted)return;
  if(rejected){
   const cleared=clearVersionWorkspaceCleanupIntent(intent);
   if(cleared){workspacePendingIntent.value=null;workspaceUncertain.value=false;}
   else{workspaceUncertain.value=true;workspaceJournalProblem.value='原清理请求已被明确拒绝，但待核清理记录未能清除，请刷新后核对。';}
   await loadWorkspacePreview({keepMessage:true});
   return;
  }
  // A POST status or its nested workspace.status is not terminal evidence.
  // Keep the intent until the identity-matched original GET returns a
  // reviewed known_result from the Owner.
  await loadWorkspacePreview({keepMessage:true,uncertainReadback:true});
 }finally{
  if(epoch===workspaceEpoch)workspaceBusy.value=false;
 }
}
async function loadVersionStates(epoch:number){if(!props.projectId){versionStates.value=null;return;}try{const result=await request<NonNullable<typeof versionStates.value>>(`/api/v63/external-algorithm-platform/projects/${encodeURIComponent(props.projectId)}/algorithms/${encodeURIComponent(props.detail.algorithm_id)}/version-states`);if(epoch===weightRead)versionStates.value=result;}catch{if(epoch===weightRead)versionStates.value=null;}}
async function loadExternalWeights(){const epoch=++weightRead;void loadVersionStates(epoch);if(!props.projectId){externalWeights.value=[];return;}weightsBusy.value=true;weightsError.value='';try{const result=await request<{ok:boolean;items:ExternalWeight[]}>(`/api/v63/external-algorithm-platform/projects/${encodeURIComponent(props.projectId)}/algorithms/${encodeURIComponent(props.detail.algorithm_id)}/versions/${encodeURIComponent(props.detail.version.id)}/external-weights`);if(epoch===weightRead)externalWeights.value=result.items||[];}catch(cause){if(epoch!==weightRead)return;externalWeights.value=[];weightsError.value=cause instanceof Error?cause.message:'读取外部权重失败';}finally{if(epoch===weightRead)weightsBusy.value=false;}}
async function downloadWeight(weight:ExternalWeight){if(!props.projectId||downloading.value)return;if(!window.confirm(`确认下载外部权重 ${weight.file_name||weight.weight_id}？`))return;downloading.value=weight.weight_id;weightsError.value='';try{await request(`/api/v63/external-algorithm-platform/projects/${encodeURIComponent(props.projectId)}/algorithms/${encodeURIComponent(props.detail.algorithm_id)}/versions/${encodeURIComponent(props.detail.version.id)}/weights/${encodeURIComponent(weight.weight_id)}/download`,{method:'POST',body:JSON.stringify({})});await loadExternalWeights();}catch(cause){weightsError.value=cause instanceof Error?cause.message:'下载失败';}finally{downloading.value='';}}
async function downloadPending(){if(!props.projectId||batchBusy.value)return;if(!window.confirm('确认创建后台任务，下载本项目全部待处理外部权重？'))return;batchBusy.value=true;batchMessage.value='正在读取待处理权重';weightsError.value='';try{const created=await request<{ok:boolean;reason?:string;task:{task_id:string}|null}>(`/api/v63/external-algorithm-platform/projects/${encodeURIComponent(props.projectId)}/external-weights/download-task?limit=20`,{method:'POST',body:JSON.stringify({})});const taskId=created.task?.task_id;if(!taskId){batchMessage.value=created.reason==='NOTHING_PENDING'?'没有待处理权重':created.reason==='DISPATCH_BUSY'?'下载任务正在调度，请刷新后再试':'后台任务尚未受理';return;}batchMessage.value='后台下载任务已受理';for(let attempt=0;attempt<150;attempt++){await new Promise(resolve=>setTimeout(resolve,2000));const state=await request<{task:{status:string;stage?:string;progress?:number;error?:string}}>(`/api/v62/projects/${encodeURIComponent(props.projectId)}/tasks/${encodeURIComponent(taskId)}`);const status=state.task.status;batchMessage.value=`后台任务 ${status} · ${state.task.stage||'运行中'}`;if(['SUCCEEDED','PARTIAL_SUCCESS','FAILED','CANCELLED'].includes(status)){if(status==='FAILED')weightsError.value=state.task.error||'后台下载任务失败';break;}}await loadExternalWeights();}catch(cause){weightsError.value=cause instanceof Error?cause.message:'后台下载任务创建失败';}finally{batchBusy.value=false;}}
watch(()=>[props.projectId,props.detail.algorithm_id,props.detail.version.id,props.actorKey],()=>{invalidateWorkspaceRequests();externalWeights.value=[];void loadExternalWeights();},{immediate:true});
onBeforeUnmount(()=>{workspaceEpoch++;workspaceAbort?.abort();emit('workspaceGuard',false)});
</script>
<template><div class="evidence-details">
 <header class="version-summary">
  <div><p>模型版本</p><strong>{{detail.version.version_name||detail.version.version_no||'版本名称未提供'}}</strong></div>
  <TaskStatusTag v-if="trainingStatus" :status="trainingStatus"/>
  <el-tag v-else type="info" effect="plain">训练状态未确认</el-tag>
 </header>
 <section class="version-section metrics-section" aria-label="质量指标">
  <h3>质量指标</h3>
  <div class="version-metrics">
   <section v-for="group in displayedMetrics" :key="group.key" class="metric-group" :aria-label="group.label">
    <h4>{{group.label}}</h4>
    <ReadOnlyFacts v-if="group.primary.length" :fields="group.primary"/>
    <p v-else-if="!group.hasValues" class="evidence-note">未提供</p>
    <details v-if="group.fields.length">
     <summary>查看原始指标</summary>
     <ReadOnlyFacts :fields="group.fields"/>
    </details>
   </section>
  </div>
 </section>
 <section v-if="versionBasics.length" class="version-section">
  <h3>常用信息</h3>
  <ReadOnlyFacts :fields="versionBasics"/>
 </section>
 <section v-if="modelFacts.length||detail.version.classes_truncated||Object.keys(detail.version.training_parameters||{}).length" class="version-section">
  <h3>模型参数</h3>
  <ReadOnlyFacts v-if="modelFacts.length" :fields="modelFacts"/>
  <p v-if="detail.version.classes_truncated" class="evidence-note">类别仅展示前256项，数量来自正式记录。</p>
  <details v-if="Object.keys(detail.version.training_parameters||{}).length"><summary>训练配置摘要</summary><ReadOnlyFacts :fields="Object.entries(detail.version.training_parameters||{})"/></details>
 </section>
  <section v-if="projectId||relatedVersions.length" class="version-section">
  <h3>关联业务</h3>
  <ReadOnlyFacts v-if="relatedVersions.length" :fields="relatedVersions"/>
  <div class="evidence-links">
   <template v-if="dialogHost">
    <el-button v-if="projectId&&detail.version.training_job_id" class="workspace-action-soft" @click="emit('openTrainingReport')">训练报告</el-button>
    <el-button v-if="projectId&&detail.version.has_evaluation" class="workspace-action-soft" @click="emit('openEvaluation')">独立评测</el-button>
    <el-button v-if="projectId&&(detail.version.has_model||externalWeights.length)" class="workspace-action-soft" @click="emit('openConversionCreate')">创建转换</el-button>
    <el-button v-if="projectId" class="workspace-action-soft" @click="emit('openConversions')">转换记录</el-button>
    <el-button v-if="projectId&&detail.version.has_model" class="workspace-action-soft" @click="emit('openDelivery')">模型交付</el-button>
    <el-button v-if="projectId" class="workspace-action-soft" @click="openWorkspaceCleanup">清理训练副本</el-button>
   </template>
   <template v-else>
    <el-button v-if="projectId&&detail.version.training_job_id" class="workspace-action-soft" tag="router-link" :to="{name:'training-report',params:{projectId,jobId:detail.version.training_job_id},query:back?{back}:{}}">训练报告</el-button>
    <el-button v-if="projectId&&detail.version.has_evaluation" class="workspace-action-soft" tag="router-link" :to="{name:'version-report',params:{projectId,algorithmId:detail.algorithm_id,versionId:detail.version.id},query:{tab:'evaluation'}}">独立评测</el-button>
    <el-button v-if="projectId&&(detail.version.has_model||externalWeights.length)" class="workspace-action-soft" tag="router-link" :to="{name:'conversion-create-native',params:{projectId},query:{algorithm:detail.algorithm_id,version:detail.version.id}}">创建转换</el-button>
    <el-button v-if="projectId" class="workspace-action-soft" tag="router-link" :to="{name:'version-conversions',params:{projectId,algorithmId:detail.algorithm_id,versionId:detail.version.id}}">转换记录</el-button>
    <el-button v-if="projectId&&detail.version.has_model" class="workspace-action-soft" tag="router-link" :to="{name:'version-delivery-native',params:{projectId,algorithmId:detail.algorithm_id,versionId:detail.version.id}}">模型交付</el-button>
   </template>
   <el-button v-if="projectId&&detail.version.has_model" class="workspace-action-soft" tag="a" :href="`/api/v12/projects/${encodeURIComponent(projectId)}/algorithms/${encodeURIComponent(detail.algorithm_id)}/versions/${encodeURIComponent(detail.version.id)}/download`" target="_blank" rel="noopener">下载模型</el-button>
  </div>
 </section>
 <section v-if="detail.version.source_type==='EXTERNAL_IMPORT'||externalWeights.length||weightsError" class="version-section" aria-label="新畅联权重">
  <h3>新畅联权重</h3>
  <el-button size="small" :loading="weightsBusy" @click="loadExternalWeights">刷新状态</el-button>
  <el-button size="small" :loading="batchBusy" @click="downloadPending">重试待处理权重</el-button>
  <p v-if="batchMessage" role="status">{{batchMessage}}</p>
  <p v-if="weightsError" role="alert">{{weightsError}}</p>
  <p v-else-if="!weightsBusy&&!externalWeights.length">该版本尚无权重记录</p>
  <ul v-if="externalWeights.length">
   <li v-for="weight in externalWeights" :key="weight.weight_id">
    <strong>{{weight.file_name||weight.weight_id}}</strong> · {{weight.processing_label||'状态未知'}}
    <span v-if="weight.processing_reason"> · {{localizedReason(weight.processing_reason)}}</span>
    <el-button v-if="weight.file_path&&(weight.download_status==='FAILED'||weight.download_status==='REMOTE_CHANGED')" size="small" :loading="downloading===weight.weight_id" @click="downloadWeight(weight)">重试下载</el-button>
   </li>
  </ul>
 </section>
 <section class="version-section" aria-label="模型资产">
  <h3>已登记模型资产 · {{detail.artifacts.total}}</h3>
  <p v-if="!detail.artifacts.total" class="evidence-note">没有匹配的登记记录；未执行存储扫描。</p>
  <article v-for="artifact in detail.artifacts.items" :key="artifact.artifact_id" class="artifact-evidence" :aria-label="artifact.file_name||'未命名资产'">
   <strong>{{artifact.file_name||'未命名资产'}}</strong>
   <ReadOnlyFacts :fields="presentFields([['资产类型',artifactTypes[artifact.artifact_kind]],['目标',artifact.target],['芯片',artifact.chip_code],['存储状态（非发布状态）',storageStatuses[artifact.storage_status||'']],['上传时间',displayTime(artifact.uploaded_at)]])"/>
   <details>
    <summary>资产技术详情</summary>
    <ReadOnlyFacts :fields="[['资产 ID',artifact.artifact_id],['原资产类型',artifact.artifact_kind],['转换记录 ID',artifact.conversion_job_id],['SHA256',artifact.sha256],['大小（字节）',artifact.size_bytes],['存储来源 ID',artifact.storage_source_id],['原存储状态',artifact.storage_status]]"/>
   </details>
  </article>
  <p v-if="detail.artifacts.truncated">共{{detail.artifacts.total}}项，本次详情展示前20项。</p>
 </section>
 <details class="version-section version-technical"><summary>技术详情与诊断</summary>
  <ReadOnlyFacts :fields="[['稳定版本 ID',detail.version.id],['归属算法 ID',detail.algorithm_id],['原来源字段',detail.version.source_type],['原训练状态',detail.version.training_status],['原版本状态',detail.version.status],['记录格式',detail.version.model_file?.format],['文件后缀（不代表兼容）',detail.version.model_file?.extension],['大小（字节）',detail.version.model_file?.size_bytes],['SHA256',detail.version.model_file?.sha256||detail.version.model_file?.model_sha256],['文件可下载性','未核验，请使用原授权入口'],['原版本产物校验字段',detail.version.artifact_verified===true?'已记录校验':detail.version.artifact_verified===false?'未记录通过':'未提供'],['训练任务 ID',detail.version.training_job_id],['父版本 ID',detail.version.parent_version_id],['基础版本 ID',detail.version.base_version_id],['ModelArtifact ID',detail.version.artifact_id]]"/>
  <ReadOnlyFacts v-if="lineageFacts.length" :truncate="['任务 ID','快照 ID','数据集修订','基础版本 ID','主产物 SHA256']" :fields="lineageFacts"/>
  <p v-else class="evidence-note">服务端未记录该版本的血缘字段。</p>
 <p class="evidence-note">登记记录、文件校验、OSS 上传和发布是独立证据。版本发布字段：{{ shownValue(detail.version.external_publish_status) }}。</p>
 </details>
</div>
 <el-dialog v-model="workspaceOpen" title="清理训练副本" width="min(620px,calc(100vw - 24px))" align-center append-to-body
  :show-close="!workspaceBusy&&!workspaceLoading" :close-on-click-modal="!workspaceBusy&&!workspaceLoading"
  :close-on-press-escape="!workspaceBusy&&!workspaceLoading" :before-close="finishWorkspaceClose">
  <div class="workspace-cleanup-dialog">
   <p>版本 {{detail.version.version_name||detail.version.id}}（{{detail.version.id}}） · 算法 {{detail.algorithm_id}}</p>
   <el-alert v-if="workspaceError" :title="workspaceError" :type="workspaceUncertain?'warning':'error'" :closable="false"/>
   <p v-if="workspaceLoading&&!workspacePreview" role="status">正在读取原训练任务的临时副本预检…</p>
   <template v-if="workspacePreview">
    <p>原训练任务：{{workspacePreview.task_id||'未能证明'}} · attempt {{workspacePreview.attempt??'未提供'}} · snapshot_id {{workspacePreview.snapshot_id||'未提供'}}</p>
    <p>可回收范围：仅训练临时副本 work/bundle。不改原始素材、正式 GT、报告、困难样本、训练历史、Checkpoint、模型权重及其他版本。</p>
    <p>临时副本逻辑大小：{{formatWorkspaceBytes(workspacePreview.temporary_logical_bytes)}}</p>
    <p>物理释放量：{{workspacePreview.physical_space_released==null?'未提供（不以逻辑大小代替）':formatWorkspaceBytes(workspacePreview.physical_space_released)}}</p>
    <p role="status">预检结果：{{workspaceEligibleDisplay?'可清理':'不可清理'}}</p>
    <ul v-if="workspaceBlockers.length" class="workspace-cleanup-blockers">
     <li v-for="item in workspaceBlockers" :key="item">{{item}}</li>
    </ul>
    <p v-if="workspaceKnownLabel" role="status">原回收结果：{{workspaceKnownLabel}}</p>
   </template>
  </div>
  <template #footer>
   <el-button :disabled="workspaceBusy||workspaceLoading" @click="closeWorkspaceCleanup">关闭</el-button>
   <el-button v-if="workspaceUncertain" :loading="workspaceLoading" :disabled="workspaceBusy" @click="retryWorkspaceReadback">核对原范围结果</el-button>
   <el-button type="danger" :loading="workspaceBusy" :disabled="workspaceBusy||!workspaceCanConfirm" @click="confirmWorkspaceCleanup">确认清理训练副本</el-button>
  </template>
 </el-dialog>
</template>
<style scoped>
.version-summary { display:flex; align-items:center; justify-content:space-between; gap:12px; padding:14px 16px; border:1px solid var(--ui-border,#e2e8f0); border-radius:var(--ui-radius-panel); background:var(--workspace-page); overflow-wrap:anywhere; }
.version-summary p { margin:0 0 2px; color:var(--ui-text-secondary,#687386); font-size:12px; }
.version-summary strong { font-size:19px; }
.version-section { margin-block:var(--ui-space-3); padding:var(--ui-space-3) var(--ui-space-2); border-bottom:1px solid var(--workspace-line); }
.metrics-section,.version-technical { padding:var(--ui-space-3); border:1px solid var(--workspace-line); border-radius:var(--ui-radius-panel); }
.version-section h3 { margin:0 0 10px; font-size:14px; }
.version-metrics { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,164px),1fr)); gap:8px; }
.version-metrics .metric-group { min-width:0; padding:var(--ui-space-3); background:var(--workspace-page); border-radius:var(--ui-radius-control); }
.version-metrics h4 { margin:0 0 6px; font-size:13px; }
.version-metrics .evidence-note { margin:0; }
.version-metrics :deep(.readonly-facts) { grid-template-columns:minmax(0,1fr) minmax(3.5em,auto); gap:4px 8px; margin:0; }
.version-metrics :deep(dt) { overflow-wrap:anywhere; }
.version-metrics :deep(dd) { margin:0; text-align:right; font-variant-numeric:tabular-nums; }
.artifact-evidence + .artifact-evidence { margin-top:12px; }
.version-section details { margin-top:8px; }
.version-section summary { cursor:pointer; font-size:13px; font-weight:600; }
.version-technical[open] > summary { margin-bottom:10px; }
.evidence-links { display:flex; flex-wrap:wrap; gap:8px 14px; color:var(--ui-primary-strong,#254fd2); }
.workspace-cleanup-dialog p { margin:0 0 10px; line-height:1.55; overflow-wrap:anywhere; }
.workspace-cleanup-blockers { margin:8px 0 10px; padding-left:20px; color:var(--ui-text-secondary,#687386); }
</style>
