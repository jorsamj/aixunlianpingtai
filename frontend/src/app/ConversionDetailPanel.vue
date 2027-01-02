<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref,useId,watch} from 'vue';
import {readWorkspaceSession,useWorkspace,workspaceActorKey} from './workspace-store';
import {useReadScope} from '../composables/useReadScope';
import ReadOnlyFacts from '../components/ReadOnlyFacts.vue';
import ConversionHardwareValidation from '../components/ConversionHardwareValidation.vue';
import {browseError} from '../api/model-browse';
import {digestHex,sha256Bytes} from '../api/file-digest';
import {canRecoverSophon,classifySophonRefusal,createNumericValidation,findNumericValidation,findSophonQualityContinuation,findSophonRecovery,loadConversionJob,loadConversionLog,loadConversionNumericHistory,loadNumericValidation,newConversionRequestId,resolveNumericVerificationId,stopConversionJob,submitSophonQualityContinuation,submitSophonRecovery,verifySophonQualityContinuationReceipt} from '../api/conversion-jobs';
import type {ConversionJobDetail,ConversionJobOutput,ConversionNumericHistoryEntry,SophonNumericDifference,SophonRecoveryIntent,SophonRecoveryMode,SophonQualityContinuationIntent} from '../types/conversion-job';
const props=defineProps<{projectId:string;jobId:string;embedded?:boolean;initialTab?:string;expectedAlgorithmId?:string;expectedVersionId?:string;qualityRequest?:number}>();
const emit=defineEmits<{changed:[];tabChange:[tab:string]}>();
const projectId=props.projectId,jobId=props.jobId;
const conversionStatusLabels:Record<string,string>={QUEUED:'排队中',PENDING:'等待中',WAITING:'等待中',WAITING_RESOURCE:'等待资源',RUNNING:'转换中',SUCCEEDED:'已完成',DONE:'已完成',FINISHED:'已完成',FAILED:'失败',STOPPED:'已停止',CANCELLED:'已取消',CANCEL_REQUESTED:'正在停止',STOPPING:'正在停止',BLOCKED:'已阻断',BLOCKED_BY_HARDWARE:'硬件待验证',BLOCKED_BY_ENVIRONMENT:'环境不可用',CANDIDATE_READY:'候选已生成',PARTIAL_SUCCESS:'部分完成',REVIEW_QUEUED:'等待标注入库',APPLYING_REVIEW:'统一标签并入库'};
const conversionStatusLabel=(value?:string)=>{const raw=String(value||'');return conversionStatusLabels[raw.toUpperCase()]||raw||'未提供'};
const conversionStageLabels:Record<string,string>={finished:'已完成',done:'已完成',completed:'已完成',converting:'转换中',convert:'转换中',queued:'排队中',pending:'等待中',waiting:'等待中',preparing:'准备中',validating:'验证中',uploading:'上传中',downloading:'下载中',failed:'失败',stopped:'已停止',cancelled:'已取消',cancel_requested:'正在停止',waiting_resource:'等待资源',resource_waiting:'等待资源',blocked_by_hardware:'硬件待验证',blocked_by_environment:'环境不可用',starting:'启动中',recovering:'恢复中',running:'转换中',succeeded:'已完成'};
const conversionStageLabel=(value?:string)=>{const raw=String(value||'');return conversionStageLabels[raw.toLowerCase()]||raw||'未提供'};
const validationStatusLabels:Record<string,string>={passed:'通过',completed:'已完成',verified:'已验证',runtime_verified:'Runtime 已验证',hardware_verified:'硬件已验证',digest_verified:'摘要已验证',digest_recorded:'已记录摘要',digest_mismatch:'摘要不一致',failed:'未通过',blocked:'已阻断',pending:'待验证',not_verified:'未验证',missing:'缺失',candidate_ready:'候选已生成',candidate_unverified:'候选未完成验证'};
const validationStatusLabel=(value?:string)=>{const raw=String(value||'');return validationStatusLabels[raw.toLowerCase()]||raw||'未提供'};
const verdictLabels:Record<string,string>={consistent:'一致',matched:'一致',difference_detected:'检测到差异',not_comparable:'不可比较',unavailable:'不可用或未完成',not_verified:'未验证'};
const verdictLabel=(value?:string)=>{const raw=String(value||'');return verdictLabels[raw.toLowerCase()]||raw||'未提供'};
const displayTime=(value?:string)=>{if(!value)return '未提供';const date=new Date(value);return Number.isNaN(date.getTime())?value:date.toLocaleString('zh-CN',{hour12:false,year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'})};
const controller=new AbortController(),reads=useReadScope(controller);
const nowMs=ref(Date.now());
let clockTimer:number|undefined;
const ACTIVE_JOB_STATES=new Set(['queued','pending','waiting','waiting_resource','running','preparing','converting','recovering','starting','uploading','downloading','validating','stopping','cancel_requested']);
const detailTabs=[
 {id:'result',label:'转换结果'}, {id:'quality',label:'质量验证'}, {id:'logs',label:'执行日志'},
] as const;
type DetailTab = typeof detailTabs[number]['id'];
const initialDetailTab=(value?:string):DetailTab=>value==='logs'?'logs':value==='quality'?'quality':'result';
const job=ref<ConversionJobDetail|null>(null),log=ref(''),activeTab=ref<DetailTab>(initialDetailTab(props.initialTab));
const logRequested=ref(false),identityError=ref('');
function ensureLog(){if(logRequested.value||reads.busy.log)return;void loadLog()}
function activateTab(tab:DetailTab,notify=true){activeTab.value=tab;if(notify)emit('tabChange',tab);if(tab==='logs')ensureLog()}
watch(()=>props.initialTab,tab=>{const next=initialDetailTab(tab);if(next!==activeTab.value)activateTab(next,false)});
const detailId=useId();
const tabId=(tab:DetailTab)=>`${detailId}-tab-${tab}`;
const panelId=(tab:DetailTab)=>`${detailId}-panel-${tab}`;
function navigateDetailTab(event:KeyboardEvent,index:number){
  if(event.altKey||event.ctrlKey||event.metaKey||event.shiftKey)return;
  const last=detailTabs.length-1;
  let next:number;
  switch(event.key){
    case 'ArrowLeft':next=index===0?last:index-1;break;
    case 'ArrowRight':next=index===last?0:index+1;break;
    case 'Home':next=0;break;
    case 'End':next=last;break;
    default:return;
  }
  event.preventDefault();
  activateTab(detailTabs[next].id);
  document.getElementById(tabId(activeTab.value))?.focus();
}
const numericHistory=ref<ConversionNumericHistoryEntry[]|null>(null);
const numericFiles=ref<File[]>([]),confidence=ref(0.25),nmsIou=ref(0.7);
const numericDialog=ref(false),numericBusy=ref(false),numericError=ref('');
const numericResult=ref<ConversionNumericHistoryEntry|null>(null);
let pendingNumeric:{body:FormData;id:string}|null=null;
const actor=useWorkspace().actorKey;
const numericStorageKey='numeric-validation:'+JSON.stringify([actor,projectId,jobId]);
const numericUnknown=ref(false),pendingNumericId=ref(''),pendingRequestId=ref('');
interface NumericSamples {digests:string[];confidence:number;nmsIou:number}
const originalSamples=ref<NumericSamples>(),numericMissing=ref(false);
const validSampleIntent=(data:NumericSamples|undefined)=>!!data&&Array.isArray(data.digests)
  &&data.digests.length>0&&data.digests.length<=12&&data.digests.every(value=>/^[a-f0-9]{64}$/.test(value))
  &&data.confidence>0&&data.confidence<1&&data.nmsIou>0&&data.nmsIou<1;
function clearNumericIntent(){
  sessionStorage.removeItem(numericStorageKey);
  pendingNumeric=null;
  originalSamples.value=undefined;numericMissing.value=false;
  pendingNumericId.value='';
  pendingRequestId.value='';
  numericUnknown.value=false;
}
function restoreNumericIntent(){
  try{
    const raw=sessionStorage.getItem(numericStorageKey);
    if(!raw)return;
    const intent=JSON.parse(raw);
    if(!/^[A-Za-z0-9_-]{12,80}$/.test(intent.requestId)||!(intent.id===''||/^nv_[a-f0-9]{24}$/.test(intent.id)))throw new Error('待核验记录无效');
    if(validSampleIntent(intent.samples))originalSamples.value=intent.samples;
    pendingNumericId.value=intent.id;
    pendingRequestId.value=intent.requestId;
    numericUnknown.value=true;
    void checkPendingNumeric();
  }catch(error){numericUnknown.value=true;numericError.value=browseError(error)}
}
const ACTIVE=new Set(['queued','pending','waiting_resource','running','preparing','converting','recovering','submitted','waiting','starting','uploading','downloading','validating','stopping','cancel_requested']);
const STOPPABLE=new Set(['queued','waiting_resource','running']);
const stopDialog=ref(false),stopBusy=ref(false),stopReceipt=ref<'accepted'|'unknown'|null>(null),stopError=ref('');
const stopTarget=ref<ConversionJobDetail|null>(null);
const NUMERIC_HINTS:Record<string,string>={'consistent':'数值一致，但仍不等于正式交付准入','difference_detected':'检测到差异','not_comparable':'不可比较','unavailable':'不可用或未完成'};
let alive=true,timer:number|undefined,pollController:AbortController|null=null;
const traceText=(value:unknown)=>typeof value==='string'&&value?value:'';
function jobIdentityMatches(value:ConversionJobDetail){
  const trace=value.source_trace||{};
  if(props.expectedAlgorithmId&&traceText(trace.algorithm_id)!==props.expectedAlgorithmId)return false;
  if(props.expectedVersionId&&traceText(trace.version_id)!==props.expectedVersionId)return false;
  return true;
}
const qualityTokenPending=ref(false);
let handledQualityRequest=0;
function noteQualityRequest(){
  const token=Number(props.qualityRequest||0);
  if(token>handledQualityRequest){handledQualityRequest=token;qualityTokenPending.value=true;}
}
watch(()=>props.qualityRequest,noteQualityRequest,{immediate:true});
watch([qualityTokenPending,()=>job.value,()=>reads.busy.job,()=>reads.errors.job],()=>{
  if(!qualityTokenPending.value||reads.busy.job||!job.value)return;
  qualityTokenPending.value=false;
  if(reads.errors.job||!job.value.sophon_quality_continuation?.available||job.value.sophon_quality_continuation.existing_job_id)return;
  openQualityContinuation();
});
function applyLoadedJob(value:ConversionJobDetail){
  if(!alive||value.id!==jobId)return false;
  if(!jobIdentityMatches(value)){
    identityError.value=`任务 ${jobId} 不属于当前项目下的算法版本，未在当前记录页展开。`;
    job.value=null;
    stopPolling();
    return false;
  }
  identityError.value='';
  job.value=value;
  return true;
}
onBeforeUnmount(()=>{alive=false;stopPolling();controller.abort();if(clockTimer!==undefined){window.clearInterval(clockTimer);clockTimer=undefined}});
function fact(value:unknown):string{
  if(value===null||value===undefined||value==='')return '未提供';
  if(Array.isArray(value)||typeof value==='object'){
    try{const text=JSON.stringify(value);return text.length>400?`${text.slice(0,400)}…`:text}catch{return String(value)}
  }
  return String(value);
}
function facts(value:unknown,max=60):[string,unknown][]{
  const source=value&&typeof value==='object'?Object.entries(value as Record<string,unknown>):[];
  return source.slice(0,max).map(([key,item])=>[key,fact(item)] as [string,unknown]);
}
function stopPolling(){if(timer!==undefined){window.clearInterval(timer);timer=undefined}pollController?.abort();pollController=null}
function startPolling(){
  stopPolling();
  timer=window.setInterval(()=>{void refreshSilently()},3000);
}
async function refreshSilently(){
  if(!alive||reads.busy.job||document.visibilityState==='hidden')return;
  pollController?.abort();
  const current=new AbortController();
  pollController=current;
  try{
    const latest=await loadConversionJob(projectId,jobId,current.signal);
    if(!alive||current.signal.aborted||latest.id!==jobId)return;
    const wasActive=ACTIVE.has(String(job.value?.status||'').toLowerCase());
    if(!applyLoadedJob(latest))return;
    if(!ACTIVE.has(String(latest.status||'').toLowerCase())){
      stopPolling();
      if(wasActive){
        if(logRequested.value&&activeTab.value==='logs')void loadLog();
        emit('changed');
      }
    }
  }catch{/* keep the last proven state; the next tick retries */}
}
function loadJob(){
  return reads.run('job',signal=>loadConversionJob(projectId,jobId,signal),value=>{
    if(!applyLoadedJob(value))return;
    if(ACTIVE.has(String(value.status||'').toLowerCase()))startPolling();
    else stopPolling();
  });
}
function loadLog(){
  logRequested.value=true;
  return reads.run('log',signal=>loadConversionLog(projectId,jobId,signal),value=>{if(alive)log.value=value});
}
function loadNumericHistory(){
  numericHistory.value=null;
  return reads.run('numericHistory',signal=>loadConversionNumericHistory(projectId,jobId,signal),value=>{numericHistory.value=value});
}
const canStartNumeric=computed(()=>['done','blocked_by_hardware'].includes(String(job.value?.status||'').toLowerCase())&&
  /\.pt(?:h)?$/i.test(job.value?.source_name||'')&&
  job.value?.outputs?.some(output=>/\.onnx$/i.test(output.rel||output.name||''))&&!reads.errors.job);
const magicmindCompiled=computed(()=>job.value?.target==='cambricon'&&
  (job.value.execution_evidence?.magicmind as {deserialized?:boolean}|undefined)?.deserialized===true);
const targetLabel=computed(()=>{
  if(job.value?.target!=='cambricon')return job.value?.target_name||job.value?.target||'未提供';
  const chip=String(job.value?.params?.chip||'').trim().toLowerCase().replace(/[\s_]+/g,'-');
  return ['mlu370-s4','mlu370-s8','mlu370-x4','mlu370-x8'].includes(chip)
    ?`寒武纪 MagicMind · ${chip.toUpperCase()}`:'寒武纪 MagicMind · MLU370';
});
const validNumericInput=computed(()=>numericFiles.value.length>=1&&numericFiles.value.length<=12&&
  numericFiles.value.every(file=>file.size>0&&file.size<=10*1024*1024&&/\.(jpe?g|png|webp|bmp)$/i.test(file.name))&&
  numericFiles.value.reduce((size,file)=>size+file.size,0)<=60*1024*1024&&
  confidence.value>0&&confidence.value<1&&nmsIou.value>0&&nmsIou.value<1);
function selectNumericFiles(event:Event){
  numericFiles.value=Array.from((event.target as HTMLInputElement).files||[]);
  numericError.value='';
}
async function sampleDigests(files:File[]){
  const digests:string[]=[];
  for(const file of files){
    controller.signal.throwIfAborted();
    digests.push(digestHex(await sha256Bytes(await file.arrayBuffer())));
  }
  return digests;
}

const sophonLabels:Record<SophonRecoveryMode,string>={onnx:'从 ONNX 续跑',bmodel:'从 BModel 续跑',diagnostic:'发起诊断样本验证'};
const sophonModes:SophonRecoveryMode[]=['onnx','bmodel','diagnostic'];
const sophonActions=computed(()=>actor&&!reads.errors.job?sophonModes.filter(mode=>canRecoverSophon(job.value,projectId,mode)):[]);
const sophonKey='sophon-recovery:'+JSON.stringify([actor,projectId,jobId]);
const sophonIntent=ref<SophonRecoveryIntent|null>(null),sophonReceipt=ref<ConversionJobDetail|null>(null);
const sophonMode=ref<SophonRecoveryMode|null>(null),sophonFiles=ref<File[]>([]);
const sophonBusy=ref(false),sophonMissing=ref(false),sophonJournalError=ref(false);
const sophonError=ref(''),sophonDialogError=ref(''),sophonStatus=ref('');
const sophonOriginal=ref<ConversionJobDetail|null>(null);
const validSophonInput=computed(()=>sophonFiles.value.length>=3&&sophonFiles.value.length<=6&&sophonFiles.value.every(
  file=>file.size>0&&file.size<=10*1024*1024&&/\.(jpe?g|png|webp|bmp)$/i.test(file.name),
));
const sophonPreviews=ref<{name:string;url:string}[]>([]);
watch(sophonFiles,(files,_previous,onCleanup)=>{
  const previews=files.slice(0,6).map(file=>({name:file.name,url:URL.createObjectURL(file)}));
  sophonPreviews.value=previews;
  onCleanup(()=>{for(const item of previews)URL.revokeObjectURL(item.url)});
});
const sophonSourceJob=computed(()=>traceText(job.value?.requested_params?.sophon_resume_bmodel_from)||traceText(job.value?.requested_params?.sophon_resume_onnx_from));
const sophonSourceKind=computed(()=>job.value?.requested_params?.sophon_resume_bmodel_from?'BModel':'ONNX');
const sophonStageFacts=computed<[string,string][]>(()=>{
  const mode=sophonMode.value,original=sophonOriginal.value;
  if(!mode||!original)return [];
  const chip=String(original.params?.chip??original.requested_params?.chip??'')||'未记录';
  const precision=String(original.params?.precision??original.requested_params?.precision??'')||'未记录';
  const current=mode==='onnx'?'从已核验的 ONNX 检查点恢复后续编译与验证':mode==='bmodel'?'从已有 BMODEL 检查点继续独立验证':'对已有 BMODEL 候选进行独立诊断图片验证';
  const next=mode==='onnx'?'创建新的转换任务，并重新通过正式编译及数值验证':mode==='bmodel'?'创建新任务仅续验合法 BMODEL；服务端拒绝时返回检查点改选 ONNX':'提交独立诊断样本；不等同正式晋升、Test 评测或硬件通过';
  return [['来源任务',`${original.id}（保留原失败任务）`],['目标芯片',chip],['精度',precision],['当前阶段',current],['下一阶段',next]];
});
const conversionRoute=(id:string)=>({name:'conversion-detail-native',params:{projectId,jobId:id}});

const qualityContinuation=computed(()=>job.value?.sophon_quality_continuation);
const qualityKey='sophon-quality:'+JSON.stringify([actor,projectId,jobId]);
const qualityIntent=ref<SophonQualityContinuationIntent|null>(null),qualityReceipt=ref<ConversionJobDetail|null>(null);
const qualityBusy=ref(false),qualityMissing=ref(false),qualityError=ref(''),qualityStatus=ref('');
const qualityConfirmOpen=ref(false),qualityAcknowledged=ref(false);
const qualityExistingJobId=computed(()=>qualityContinuation.value?.existing_job_id||'');
const qualityDetails=computed<[string,unknown][]>(()=>{
  const value=qualityContinuation.value,exception=value?.exception||{},details=exception.details||{},checkpoint=value?.checkpoint||{};
  const number=(key:string)=>details[key]===undefined||details[key]===null?'未提供':String(details[key]);
  const thresholds=details.thresholds_checked;
  const nms=details.nms_checked;
  return [
    ['原失败任务',`${job.value?.id||jobId}（保留失败终态与原证据）`],
    ['原尝试',checkpoint.attempt??'未提供'],
    ['失败阶段',exception.stage||'未提供'],
    ['失败样本',exception.sample_id||'未提供'],
    ['输出张量',exception.output_name||exception.failed_tensor||'未提供'],
    ['异常指标',exception.metric||'未提供'],
    ['最大绝对误差',number('max_abs_error')],
    ['预算',number('budget')],
    ['输入尺度',number('input_extent')],
    ['P99 绝对误差',number('p99_abs_error')],
    ['阈值比较',thresholds===false?'未执行（坐标检查先退出）':thresholds===true?'已执行':'未提供'],
    ['NMS 比较',nms===false?'未执行（不能据此认定检测结果未变化）':nms===true?'已执行':'未提供'],
    ['原错误代码',exception.original_error_code||'未提供'],
    ['原错误消息',exception.original_message||'未提供'],
    ['ONNX 检查点',checkpoint.kind==='onnx'&&checkpoint.sha256?`官方回执绑定 · ${checkpoint.sha256.slice(0,12)}…`:'未提供'],
    ['检查点运行身份',checkpoint.identity_sha256?`${checkpoint.identity_sha256.slice(0,12)}…`:'未提供'],
    ['失败证据摘要',exception.failure_digest?`${exception.failure_digest.slice(0,12)}…`:'未提供'],
  ];
});
function restoreQualityIntent(){
  if(!actor)return;
  try{
    const raw=sessionStorage.getItem(qualityKey);
    if(!raw)return;
    const value=JSON.parse(raw) as SophonQualityContinuationIntent|null;
    const isDigest=(item:unknown)=>typeof item==='string'&&/^[a-f0-9]{64}$/.test(item);
    if(!value||typeof value.requestId!=='string'||!/^[A-Za-z0-9_-]{12,80}$/.test(value.requestId)||
        value.originalJobId!==jobId||!Number.isInteger(value.attempt)||value.attempt<1||
        !isDigest(value.failureDigest)||!isDigest(value.checkpointSha256)||!isDigest(value.decisionId)||
        typeof value.sourceId!=='string'||typeof value.resourceId!=='string')
      throw new Error('invalid quality intent');
    qualityIntent.value=value;
  }catch{
    qualityError.value='无法读取原人工确认请求记录，请刷新后重新确认。';
  }
}
function openQualityContinuation(){
  if(!qualityContinuation.value?.available||qualityExistingJobId.value||qualityBusy.value||reads.busy.job)return;
  qualityAcknowledged.value=false;
  qualityError.value='';
  qualityConfirmOpen.value=true;
}
function qualityIntentValue(source:ConversionJobDetail,current:NonNullable<ConversionJobDetail['sophon_quality_continuation']>):SophonQualityContinuationIntent{
  return {
    requestId:newConversionRequestId(), originalJobId:source.id,
    attempt:Number(current.checkpoint?.attempt||0),
    failureDigest:String(current.exception?.failure_digest||''),
    checkpointSha256:String(current.checkpoint?.sha256||''),
    decisionId:String(current.decision_id||''),
    sourceId:String(source.source_id||''), resourceId:String(source.resource_id||''),
  };
}
async function confirmQualityContinuation(){
  const source=job.value,current=qualityContinuation.value;
  if(!source||!current?.available||!qualityAcknowledged.value||qualityBusy.value)return;
  qualityBusy.value=true; qualityError.value='';
  let sent=false,submitted:SophonQualityContinuationIntent|null=null;
  try{
    await verifySophonActor();
    const latest=await loadConversionJob(projectId,jobId,controller.signal);
    const fresh=latest.sophon_quality_continuation;
    if(!fresh?.available||fresh.decision_id!==current.decision_id||
        fresh.exception?.failure_digest!==current.exception?.failure_digest||
        fresh.checkpoint?.sha256!==current.checkpoint?.sha256)
      throw new Error('原任务质量异常证据已发生变化，请刷新后重新确认。');
    await verifySophonActor();
    if(!alive)return;
    const intent=qualityIntent.value??qualityIntentValue(latest,fresh);
    if(!intent.attempt||!intent.failureDigest||!intent.checkpointSha256||!intent.decisionId)
      throw new Error('缺少可核验的质量异常或检查点身份，不能提交人工确认。');
    try{sessionStorage.setItem(qualityKey,JSON.stringify(intent))}
    catch{throw new Error('无法保存原请求编号，本次未提交。')}
    qualityIntent.value=intent; qualityMissing.value=false; qualityStatus.value=''; qualityReceipt.value=null;
    qualityConfirmOpen.value=false;
    submitted=intent; sent=true;
    const value=await submitSophonQualityContinuation(projectId,latest,intent,controller.signal);
    await verifySophonActor();
    if(!alive||qualityIntent.value?.requestId!==intent.requestId)return;
    qualityReceipt.value=verifySophonQualityContinuationReceipt(value,projectId,latest,intent);
    qualityStatus.value='已受理继续编译任务；原失败证据与资格保持不变。';
    emit('changed');
  }catch(error){
    if(!alive)return;
    if(!sent){qualityError.value=browseError(error);qualityConfirmOpen.value=true;return;}
    if(!submitted||qualityIntent.value?.requestId!==submitted.requestId)return;
    const refusal=classifySophonRefusal(error);
    if(refusal==='not_accepted'){
      try{sessionStorage.removeItem(qualityKey)}catch{/* keep explicit error below */}
      qualityIntent.value=null;qualityReceipt.value=null;qualityMissing.value=false;qualityStatus.value='';
      qualityError.value=`${browseError(error)}。服务端未受理本次人工确认。`;
      return;
    }
    qualityReceipt.value=null;qualityMissing.value=false;
    qualityStatus.value=refusal==='in_progress'
      ?'服务端正在创建相同的人工确认续转请求；请核对原请求回执。'
      :'人工确认续转回执未知；已保留原请求编号，请只核对原请求，不自动重试。';
    qualityError.value=browseError(error);
  }finally{if(alive)qualityBusy.value=false}
}
async function checkQualityContinuation(){
  const intent=qualityIntent.value,source=job.value;
  if(!intent||!source||qualityBusy.value)return;
  qualityBusy.value=true;qualityMissing.value=false;qualityError.value='';
  try{
    await verifySophonActor();
    const outcome=await findSophonQualityContinuation(projectId,intent,source,controller.signal);
    await verifySophonActor();
    if(!alive||qualityIntent.value?.requestId!==intent.requestId)return;
    if(outcome.job){qualityReceipt.value=outcome.job;qualityStatus.value='已核对原请求受理回执；原失败证据与资格保持不变。';emit('changed');}
    else{qualityMissing.value=!outcome.pending;qualityStatus.value=outcome.pending?'服务端正在处理原人工确认请求，保留原请求编号待后续核验。':'核验未发现回执，原请求仍可能待处理；请保留原请求编号继续核对。';}
  }catch(error){if(alive)qualityError.value=browseError(error)}
  finally{if(alive)qualityBusy.value=false}
}
function clearQualityIntent(){
  if(qualityBusy.value)return;
  try{sessionStorage.removeItem(qualityKey)}catch{/* non-blocking local cleanup */}
  qualityIntent.value=null;qualityReceipt.value=null;qualityMissing.value=false;qualityStatus.value='';qualityError.value='';
}

function restoreSophonIntent(){
  if(!actor)return;
  try{
    const raw=sessionStorage.getItem(sophonKey);
    if(!raw)return;
    const value=JSON.parse(raw) as SophonRecoveryIntent|null;
    const isDigest=(item:unknown)=>typeof item==='string'&&/^[a-f0-9]{64}$/.test(item);
    if(!value||typeof value.requestId!=='string'||!/^[A-Za-z0-9_-]{12,80}$/.test(value.requestId)||
        value.jobId!==jobId||!sophonModes.includes(value.mode)||!isDigest(value.binding)||!isDigest(value.sourceSha256)||
        typeof value.sourceId!=='string'||!value.sourceId||typeof value.resourceId!=='string'||!value.resourceId||
        !Array.isArray(value.sampleDigests)||!value.sampleDigests.every(isDigest)||
        (value.mode==='diagnostic'?(value.sampleDigests.length<3||value.sampleDigests.length>6||new Set(value.sampleDigests).size!==value.sampleDigests.length):value.sampleDigests.length!==0))
      throw new Error('invalid intent');
    sophonIntent.value=value;
  }catch{
    sophonJournalError.value=true;
    sophonError.value='无法读取此账号的原请求记录，请先核对转换记录。';
  }
}
async function verifySophonActor(){
  if(!actor||workspaceActorKey(await readWorkspaceSession(controller.signal))!==actor)
    throw new Error('登录账号已变化，请刷新后重新进入转换工作台。');
}
function openSophon(mode:SophonRecoveryMode){
  if(!sophonActions.value.includes(mode)||sophonBusy.value||sophonJournalError.value||
      (sophonIntent.value&&(sophonIntent.value.mode!==mode||!sophonMissing.value)))return;
  sophonOriginal.value=job.value;
  sophonFiles.value=[];
  sophonDialogError.value='';
  sophonMode.value=mode;
}
function selectSophonFiles(event:Event){
  sophonFiles.value=Array.from((event.target as HTMLInputElement).files||[]);
  sophonDialogError.value='';
}
function closeSophon(){
  sophonMode.value=null;
  sophonFiles.value=[];
}
async function sophonBinding(source:ConversionJobDetail){
  const fields=[source.id,source.task_id,source.source_id,source.source_trace?.version_id,source.source_trace?.sha256,
    source.resource_id,source.requested_params];
  return digestHex(await sha256Bytes(new TextEncoder().encode(JSON.stringify(fields)).buffer));
}
function acceptSophonReceipt(value:ConversionJobDetail,intent:SophonRecoveryIntent){
  if(sophonIntent.value?.requestId!==intent.requestId||value.request_id!==intent.requestId)
    throw new Error('Sophon 回执与当前原请求不一致');
  sophonReceipt.value=value;
  sophonMissing.value=false;
  sophonStatus.value='已受理新转换任务';
  sophonError.value='';
  emit('changed');
}
async function checkSophonIntent(){
  const intent=sophonIntent.value;
  if(!intent||sophonBusy.value)return;
  sophonBusy.value=true;
  sophonMissing.value=false;
  sophonError.value='';
  if(!sophonReceipt.value)sophonStatus.value='';
  try{
    await verifySophonActor();
    const outcome=await findSophonRecovery(projectId,intent,controller.signal,job.value);
    await verifySophonActor();
    if(!alive||sophonIntent.value?.requestId!==intent.requestId)return;
    if(outcome.job)acceptSophonReceipt(outcome.job,intent);
    else if(sophonReceipt.value)throw new Error('此次核对未返回已保存的回执，请从新任务详情复核。');
    else{
      sophonMissing.value=!outcome.pending;
      sophonStatus.value=outcome.pending?'服务端正在处理原请求，保留原请求编号待后续核验。':'核验未发现回执，原请求仍可能待处理或未落库；请保留原请求编号，可继续核对或重试同一请求。';
    }
  }catch(error){if(alive)sophonError.value=browseError(error)}
  finally{if(alive)sophonBusy.value=false}
}
async function confirmSophon(){
  const mode=sophonMode.value,original=sophonOriginal.value,previous=sophonIntent.value,files=[...sophonFiles.value];
  if(!mode||!original||sophonBusy.value||!sophonActions.value.includes(mode)||
      (previous&&(!sophonMissing.value||previous.mode!==mode))||(mode==='diagnostic'&&!validSophonInput.value))return;
  sophonBusy.value=true;
  sophonDialogError.value='';
  sophonError.value='';
  let sent=false;
  let submitted:SophonRecoveryIntent|null=null;
  let sourceAtSubmit:ConversionJobDetail|null=null;
  try{
    await verifySophonActor();
    const digests=await sampleDigests(files);
    if(new Set(digests).size!==digests.length)throw new Error('诊断图片内容必须互不相同');
    if(previous&&JSON.stringify(digests)!==JSON.stringify(previous.sampleDigests))throw new Error('诊断图片内容或顺序与原请求不同');
    const latest=await loadConversionJob(projectId,jobId,controller.signal);
    const binding=await sophonBinding(latest);
    if(!canRecoverSophon(latest,projectId,mode)||binding!==(previous?.binding??await sophonBinding(original)))
      throw new Error('原任务、源模型或转换参数已变化，请刷新后核对正式检查点。');
    await verifySophonActor();
    if(!alive)return;
    const intent=previous??{
      requestId:newConversionRequestId(),mode,jobId,sourceId:latest.source_id!,sourceSha256:String(latest.source_trace?.sha256),
      resourceId:latest.resource_id!,binding,sampleDigests:digests,
    };
    try{sessionStorage.setItem(sophonKey,JSON.stringify(intent))}
    catch{throw new Error('无法保存原请求编号，本次未提交。')}
    sophonIntent.value=intent;
    sophonMissing.value=false;
    sophonStatus.value='';
    sophonReceipt.value=null;
    closeSophon();
    submitted=intent;
    sourceAtSubmit=latest;
    sent=true;
    const value=await submitSophonRecovery(projectId,latest,intent,files,controller.signal);
    await verifySophonActor();
    if(!alive||sophonIntent.value?.requestId!==intent.requestId)return;
    acceptSophonReceipt(value,intent);
  }catch(error){
    if(!alive)return;
    if(!sent){sophonDialogError.value=browseError(error);return;}
    if(!submitted||sophonIntent.value?.requestId!==submitted.requestId)return;
    const refusal=classifySophonRefusal(error);
    if(refusal==='not_accepted'){releaseRefusedSophon(error);return;}
    if(refusal==='in_progress'){
      sophonReceipt.value=null;
      sophonMissing.value=false;
      sophonStatus.value='服务端正在创建相同的原请求；保留原请求编号，请核对原请求回执。';
      sophonError.value=browseError(error);
      return;
    }
    if(refusal==='conflict'&&sourceAtSubmit){
      sophonReceipt.value=null;
      sophonMissing.value=false;
      sophonError.value='';
      sophonStatus.value='服务端返回请求冲突；正在仅按原请求编号核验受理状态。';
      try{
        await verifySophonActor();
        const outcome=await findSophonRecovery(projectId,submitted,controller.signal,sourceAtSubmit);
        await verifySophonActor();
        if(!alive||sophonIntent.value?.requestId!==submitted.requestId)return;
        if(outcome.job){acceptSophonReceipt(outcome.job,submitted);return;}
        if(outcome.pending){
          sophonStatus.value='服务端正在处理原请求，保留原请求编号待后续核验。';
          return;
        }
        releaseRefusedSophon(error);
        return;
      }catch(authorityError){
        if(!alive||sophonIntent.value?.requestId!==submitted.requestId)return;
        sophonStatus.value='请求冲突后无法确认原请求状态，保留原请求编号，请继续核对原请求。';
        sophonError.value=browseError(authorityError);
        return;
      }
    }
    sophonReceipt.value=null;
    sophonMissing.value=false;
    sophonError.value=browseError(error);
  }finally{if(alive)sophonBusy.value=false}
}
function clearAcceptedSophon(){
  if(!sophonReceipt.value||sophonBusy.value)return;
  try{sessionStorage.removeItem(sophonKey)}catch{
    sophonError.value='无法更新原请求记录，请保留该请求编号。';
    return;
  }
  sophonIntent.value=null;
  sophonReceipt.value=null;
  sophonStatus.value='';
}
function releaseRefusedSophon(error:unknown){
  const message=browseError(error);
  try{sessionStorage.removeItem(sophonKey)}catch{
    sophonError.value=`${message}。本次请求未被受理，但无法更新本地请求记录，请保留请求编号并刷新后核对。`;
    return false;
  }
  sophonIntent.value=null;
  sophonReceipt.value=null;
  sophonMissing.value=false;
  sophonStatus.value='';
  sophonError.value=`${message}。服务端明确未受理本次请求，已返回检查点操作，可重新选择恢复阶段。`;
  return true;
}
function verificationBody(files:File[],requestId:string,params:NumericSamples){
  const body=new FormData();
  for(const file of files)body.append('files',file,file.name);
  body.set('request_id',requestId);
  body.set('confidence',String(params.confidence));
  body.set('nms_iou',String(params.nmsIou));
  if(params.digests.length)body.set('sample_sha256',params.digests.join(','));
  return body;
}
async function recoverNumericFiles(){
  const samples=originalSamples.value,files=[...numericFiles.value],requestId=pendingRequestId.value,id=pendingNumericId.value;
  if(!samples||!numericMissing.value||!requestId||!validNumericInput.value||numericBusy.value||reads.busy.numericResult)return;
  if(!window.confirm('确认按原图片和原阈值重试同一验证请求？'))return;
  numericBusy.value=true;numericError.value='';
  try{
    const digests=await sampleDigests(files);
    if(digests.join(',')!==samples.digests.join(','))throw new Error('图片内容或顺序与原请求不同');
    if(!alive||pendingRequestId.value!==requestId)return;
    pendingNumeric={id,body:verificationBody(files,requestId,samples)};
  }catch(error){if(alive)numericError.value=browseError(error)}
  finally{if(alive)numericBusy.value=false}
  if(alive&&pendingNumeric)await sendNumericValidation(true);
}
async function sendNumericValidation(retrying=false){
  if(!alive||numericBusy.value||!pendingNumeric)return;
  numericBusy.value=true;
  numericError.value='';
  reads.cancel('numericResult');
  const {body,id}=pendingNumeric;
  try{
    if(!actor||workspaceActorKey(await readWorkspaceSession(controller.signal))!==actor)throw new Error('会话已变化，请重新打开转换任务');
    const value=await createNumericValidation(projectId,jobId,id,body,controller.signal);
    if(!alive)return;
    numericResult.value=value;
    clearNumericIntent();
    void loadNumericHistory();
    emit('changed');
  }catch(error){
    if(!alive)return;
    numericError.value=browseError(error);
    const httpStatus=(error as {httpStatus?:number}).httpStatus;
    if(!retrying&&httpStatus&&[400,401,403,413,422].includes(httpStatus)){
      try{clearNumericIntent()}catch{numericUnknown.value=true}
    }else numericUnknown.value=true;
  }finally{if(alive)numericBusy.value=false}
}
async function confirmNumeric(){
  if(!numericDialog.value||!canStartNumeric.value||!validNumericInput.value||pendingNumeric||numericUnknown.value||numericBusy.value)return;
  numericDialog.value=false;
  numericBusy.value=true;
  numericError.value='';
  const files=[...numericFiles.value],requestId=newConversionRequestId();
  const samples:NumericSamples={digests:[],confidence:confidence.value,nmsIou:nmsIou.value};
  try{
    samples.digests=await sampleDigests(files);
    const id=await resolveNumericVerificationId(projectId,jobId,requestId);
    if(!actor||workspaceActorKey(await readWorkspaceSession(controller.signal))!==actor)throw new Error('会话已变化，请重新打开转换任务');
    if(!alive)return;
    originalSamples.value=validSampleIntent(samples)?samples:undefined;
    sessionStorage.setItem(numericStorageKey,JSON.stringify({requestId,id,samples:originalSamples.value}));
    pendingNumeric={body:verificationBody(files,requestId,samples),id};
    pendingNumericId.value=id;
    pendingRequestId.value=requestId;
  }catch(error){if(alive)numericError.value=browseError(error)}
  finally{if(alive)numericBusy.value=false}
  if(alive&&pendingNumeric){numericResult.value=null;await sendNumericValidation()}
}
function applyNumericResult(value:ConversionNumericHistoryEntry){
  numericResult.value=value;
  if(value.id===pendingNumericId.value){
    clearNumericIntent();
    numericError.value='';
  }
}
function checkPendingNumeric(){
  const requestId=pendingRequestId.value,id=pendingNumericId.value;
  if(!requestId)return;
  return reads.run('numericResult',async signal=>{
    if(!actor||workspaceActorKey(await readWorkspaceSession(signal))!==actor)throw new Error('会话已变化，请重新打开转换任务');
    numericMissing.value=false;
    try{return await (id?loadNumericValidation(projectId,jobId,id,signal):findNumericValidation(projectId,jobId,requestId,signal))}
    catch(error){
      if(!signal.aborted&&(error as {httpStatus?:number}).httpStatus===404&&pendingRequestId.value===requestId)numericMissing.value=true;
      throw error;
    }
  },value=>{
    if(pendingRequestId.value!==requestId)return;
    numericResult.value=value;
    clearNumericIntent();
    numericError.value='';
    void loadNumericHistory();
  });
}
function readNumericResult(id:string){
  return reads.run('numericResult',signal=>loadNumericValidation(projectId,jobId,id,signal),applyNumericResult);
}
function refresh(){stopPolling();void loadJob();if(!props.embedded||logRequested.value||activeTab.value==='logs')void loadLog()}
function cancellationRequested(value:ConversionJobDetail|null){
  return value?.cancel_requested===true ||
    [value?.status,value?.task_status,value?.durable_status].some(state=>String(state||'').toLowerCase()==='cancel_requested') ||
    String(value?.status||'').toLowerCase()==='stopping';
}
function canStopJob(value:ConversionJobDetail|null){
  return STOPPABLE.has(String(value?.status||'').toLowerCase())&&!cancellationRequested(value);
}
const canStop=computed(()=>canStopJob(job.value)&&!reads.errors.job&&!stopReceipt.value);
function openStopDialog(){
  stopTarget.value=job.value;
  stopDialog.value=true;
}
const stopNotice=computed(()=>{
  const state=String(job.value?.status||'').toLowerCase();
  if(['stopped','cancelled','canceled'].includes(state))return '转换任务已停止';
  if(stopReceipt.value&&state&&!ACTIVE.has(state))return '任务已结束，最终结果见当前任务状态。';
  if(cancellationRequested(job.value)||stopReceipt.value==='accepted')return '停止请求已登记，等待任务状态更新。';
  if(stopReceipt.value==='unknown')return '停止回执未知。请刷新并核对当前任务状态。';
  return '';
});
async function confirmStop(){
  if(!stopDialog.value||stopBusy.value||!canStop.value)return;
  stopBusy.value=true;
  stopDialog.value=false;
  stopError.value='';
  stopPolling();
  const confirmed=stopTarget.value;
  let sent=false;
  try{
    const latest=await loadConversionJob(projectId,jobId,controller.signal);
    if(!alive)return;
    job.value=latest;
    if(latest.source_id!==confirmed?.source_id||latest.target!==confirmed?.target)
      throw new Error('源模型或目标格式已变化，请核对后重新确认。');
    if(!canStopJob(latest))return;
    sent=true;
    await stopConversionJob(projectId,jobId,controller.signal);
    if(alive)stopReceipt.value='accepted';
  }catch(error){
    if(alive){
      if(sent)stopReceipt.value='unknown';
      stopError.value=browseError(error);
    }
  }finally{
    if(alive){stopBusy.value=false;refresh();emit('changed')}
  }
}
onMounted(()=>{
  clockTimer=window.setInterval(()=>{if(ACTIVE_JOB_STATES.has(status.value.toLowerCase()))nowMs.value=Date.now()},1000);
  void loadJob();
  if(!props.embedded||activeTab.value==='logs')void loadLog();
  restoreNumericIntent();restoreSophonIntent();restoreQualityIntent();
});
const hasProgress=computed(()=>typeof job.value?.progress==='number'&&Number.isFinite(job.value.progress));
const progress=computed(()=>{const value=hasProgress.value?Number(job.value?.progress):NaN;return Number.isFinite(value)?Math.max(0,Math.min(100,value)):0});
const progressLabel=computed(()=>hasProgress.value?`${job.value?.progress}%`:'未提供');
const status=computed(()=>String(job.value?.status||''));
const quality=computed(()=>job.value?.delivery_quality);
const numeric=computed(()=>job.value?.numeric_validation);
const numericWarning=computed(()=>job.value?.sophon_quality_warning||job.value?.numeric_quality_warning);
const candidateRecord=computed(()=>job.value?.sophon_candidate);
const candidateReady=computed(()=>String(job.value?.status||'').toLowerCase()==='candidate_ready'||candidateRecord.value?.terminal_status==='candidate_ready');
const candidateSummary=computed(()=>candidateReady.value?'候选已生成 · 数值对照有差异':(numericWarning.value?.summary||'数值对照有差异，转换继续'));
const numericWarningFailed=computed(()=>numericWarning.value?.status==='failed'||candidateRecord.value?.numeric_status==='failed'||numericWarning.value?.numeric_verification==='failed');
const numericWarningSummary=computed(()=>candidateSummary.value);
const numericWarningDifferences=computed(()=>numericWarning.value?.differences||[]);
const warningCheckLabels:Record<string,string>={coordinates:'坐标误差',scores:'类别概率',thresholds:'检测阈值',nms:'NMS 比较',official_comparison:'官方输出对照'};
const warningCheckStatuses:Record<string,string>={passed:'已通过',failed:'未通过',not_run:'未执行'};
const numericWarningUnexecuted=computed(()=>{const names=numericWarning.value?.unexecuted_checks||[];return names.length?names.map(name=>warningCheckLabels[name]||name).join('、'):'无（其余可执行检查已执行）'});
const candidateUnfinished=computed(()=>{const names=candidateRecord.value?.unfinished_verifications||numericWarning.value?.unfinished_verifications||[];return names.length?names.join('；'):'真实图片诊断与目标板端推理未验证'});
const candidateFacts=computed<[string,unknown][]>(()=>[['编译/转换',candidateRecord.value?.compiler_status==='passed'?'已完成':'未提供'],['产物完整性',candidateRecord.value?.artifact_integrity==='verified'?'已校验':'未验证'],['结构与芯片',candidateRecord.value?.structure_status==='passed'?'已核验':'未核验'],['数值对照',candidateRecord.value?.numeric_status==='failed'||numericWarningFailed.value?'未通过（有差异）':'未提供'],['目标硬件验证',candidateRecord.value?.hardware_verified===true?'已通过':'未验证'],['正式启用/外发',candidateRecord.value?.formal_activation_eligible===true?'允许':'不允许'],['未完成验证',candidateUnfinished.value]]);
function warningDifferenceFacts(diff:SophonNumericDifference):[string,unknown][]{
 const details=diff.details||{};
 const checks=Object.entries(diff.checks||{}).map(([key,value])=>`${warningCheckLabels[key]||key}：${warningCheckStatuses[value]||value}`).join('；')||'未提供';
 const thresholdState=(value:unknown)=>value===true?'已执行':value===false?'未执行（不能据此认定检测结果未变化）':'未提供';
 const compared=details.comparisons_executed;
 const comparisonState=details.comparison_status==='not_executed'||compared===0?'未执行（优化件结构/合同核验失败）':typeof compared==='number'?`已执行 ${compared} / ${typeof details.planned_sample_count==='number'?details.planned_sample_count:compared} 个样本`:'未提供';
 return [
  ['阶段',diff.stage||'未提供'],['样本',diff.sample_id||'未提供'],['输出张量',diff.output_name||'未提供'],
  ['差异指标',diff.metric||'未提供'],['实际误差',diff.actual??'未提供'],['对照参考阈值',diff.reference_threshold??'未提供'],
  ['对照样本',comparisonState],
  ['阈值比较',thresholdState(details.thresholds_checked)],['NMS 比较',thresholdState(details.nms_checked)],
  ['检查状态',checks],['差异结果','未通过（有差异）'],
 ];
}
const numericWarningFacts=computed<[string,unknown][]>(()=>{
 const w=numericWarning.value;if(!w)return [];
 return [
  ['告警结果',w.status==='failed'?'未通过（有差异）':w.status||'未提供'],
  ['转换继续',w.conversion_continues===true?'是':'未提供'],
  ['数值验证',w.numeric_verification==='failed'?'未通过（有差异）':w.numeric_verification||'未提供'],
  ['官方对照状态',w.official?.transform_status||'未提供'],
  ['官方容差',w.official?.tolerance||'未提供'],
  ['失败张量',(w.official?.failed_tensors||[]).join('、')||'未提供'],
  ['官方比较张量数',w.official?.original_compared??'未提供'],
  ['未执行验证',numericWarningUnexecuted.value],
  ['未完成验证',candidateUnfinished.value],
  ['硬件验收',w.hardware_verified===true?'已通过':'未验证'],
  ['正式启用/外发资格',w.formal_activation_eligible===true?'允许':'不允许'],
 ];
});
const numericLabel=computed(()=>{if(numericWarningFailed.value)return '未通过（有差异；转换继续）';const value=String(job.value?.numeric_status||'');if(!value)return '未验证（尚无已发布的数值验证摘要）';const key=value.toLowerCase();return `${verdictLabels[key]||value}${NUMERIC_HINTS[key]?'（'+NUMERIC_HINTS[key]+'）':''}`});
const numericShort=computed(()=>{if(numericWarningFailed.value)return '未通过（有差异）';const value=String(numeric.value?.verdict||job.value?.numeric_status||'').toLowerCase();return value?verdictLabel(value):'未验证'});
const detectionLabel=computed(()=>{const value=String(numeric.value?.detection_status||'').toLowerCase();return value?verdictLabel(value):'未验证'});
const conversionCompleteLabel=computed(()=>job.value?.conversion_status?validationStatusLabel(job.value.conversion_status):'未提供');
const hardwareSummary=computed(()=>{
  const acceptance=String(quality.value?.hardware_acceptance||'').toUpperCase();
  if(acceptance==='VERIFIED')return '已通过';
  if(!acceptance)return job.value?.hardware_verified===true?'已通过':'未验证';
  if(acceptance==='HARDWARE_PENDING'||acceptance==='PENDING')return '硬件待验证';
  if(acceptance==='FAILED')return '未通过';
  return `${validationStatusLabels[acceptance.toLowerCase()]||acceptance}（未完成实机验收）`;
});
const qualitySummary=computed<[string,unknown][]>(()=>[
  ['编译/转换完成',conversionCompleteLabel.value],
  ['数值一致性',numericShort.value],
  ['检测一致性',detectionLabel.value],
  ['硬件验证',hardwareSummary.value],
]);
const runtimeLabel=computed(()=>{
  const validation=String(job.value?.validation_status||'').toLowerCase();
  if(job.value?.runtime_verified===true)return '已验证（已记录目标 Runtime 真实加载验证）';
  if(validation==='runtime_verified')return '已验证（已记录目标 Runtime 真实加载验证）';
  if(validation==='hardware_verified')return '已验证（已记录目标硬件 Runtime 验收）';
  return '未验证（未记录真实 Runtime 验证）';
});
const hardwareLabel=computed(()=>{
  const acceptance=String(quality.value?.hardware_acceptance||'').toUpperCase();
  if(acceptance==='VERIFIED')return '已通过目标硬件实机验收';
  if(acceptance)return `${validationStatusLabels[acceptance.toLowerCase()]||acceptance}（未完成实机验收）`;
  return job.value?.hardware_verified===true?'已通过目标硬件实机验收':'未验证（未完成实机验收）';
});
const supportsBoardVerification=computed(()=>['rockchip','rknn'].includes(String(job.value?.target||'').toLowerCase())&&
  ['done','blocked_by_hardware'].includes(status.value.toLowerCase()));
const eligibilityLabel=computed(()=>quality.value?.formal_activation_eligible===true?'允许正式交付/激活':'不允许（未满足正式交付准入）');
function timestampMs(value?:string){
  if(!value)return null;
  const ms=new Date(value).getTime();
  return Number.isFinite(ms)?ms:null;
}
function elapsedText(ms:number){
  const seconds=Math.max(0,Math.floor(ms/1000)),minutes=Math.floor(seconds/60),hours=Math.floor(minutes/60);
  if(seconds<60)return `${seconds} 秒`;
  if(minutes<60)return `${minutes} 分 ${seconds%60} 秒`;
  return `${hours} 小时 ${minutes%60} 分`;
}
const durationLabel=computed(()=>{
  const created=timestampMs(job.value?.created_at),start=timestampMs(job.value?.started_at),end=timestampMs(job.value?.finished_at);
  const active=ACTIVE_JOB_STATES.has(status.value.toLowerCase());
  if(active){
    if(start!==null&&nowMs.value>=start)return `${elapsedText(nowMs.value-start)}（自开始时间起，含等待/重试，不代表有效执行时间）`;
    if(created!==null&&nowMs.value>=created)return `${elapsedText(nowMs.value-created)}（自然经过时间，尚未开始）`;
    return '未提供';
  }
  if(start!==null&&end!==null&&end>=start)return elapsedText(end-start);
  if(start===null||end===null)return '未提供';
  return '时间戳异常，无法计算';
});
const queueWaitLabel=computed(()=>{
  const created=timestampMs(job.value?.created_at),start=timestampMs(job.value?.started_at);
  if(created===null||start===null)return '未提供';
  if(start<created)return '时间戳异常，无法计算';
  return elapsedText(start-created);
});
const etaLabel=computed(()=>'暂无法估算');
const overviewFacts=computed<[string,unknown][]>(()=>[
  ['转换状态',conversionStatusLabel(job.value?.status)],
  ['阶段',conversionStageLabel(job.value?.stage)],
  ['目标格式',targetLabel.value],
  ['源模型',job.value?.source_name||job.value?.source_id||'未提供'],
  ['进度',progressLabel.value],
  ['耗时',durationLabel.value],
  ['创建后等待（按时间戳）',queueWaitLabel.value],
  ['剩余时间',etaLabel.value],
  ['创建时间',displayTime(job.value?.created_at)],
  ['完成时间',displayTime(job.value?.finished_at)],
  ['质量准入',eligibilityLabel.value],
  ['转换产物',outputs.value.length?`${outputs.value.length} 个`:'未提供产物记录'],
]);
const tagType=computed<'success'|'warning'|'danger'|'info'>(()=>{
  const value=status.value.toLowerCase();
  if(value==='done')return 'success';
  if(value==='blocked_by_hardware'&&magicmindCompiled.value)return 'warning';
  if(value==='candidate_ready')return 'warning';
  if(['failed','stopped','cancelled','blocked_by_hardware','blocked_by_environment'].includes(value))return 'danger';
  if(['queued','waiting_resource','pending','waiting'].includes(value))return 'warning';
  return 'info';
});
const statusFacts=computed<[string,unknown][]>(()=>[
  ['转换任务 ID',job.value?.id],['Durable Task ID',job.value?.task_id],['转换状态',job.value?.status],
  ['任务状态',job.value?.task_status],['持久状态',job.value?.durable_status],['阶段',job.value?.stage],
  ['进度',progressLabel.value],['目标格式',job.value?.target],['源模型',job.value?.source_name],
  ['转换资源',job.value?.resource?.name||job.value?.resource_id],['执行模式',job.value?.resource?.mode],
  ['Worker',job.value?.worker_id],['等待原因',job.value?.resource_wait_reason],
  ['创建时间',displayTime(job.value?.created_at)],['开始时间',displayTime(job.value?.started_at)],['完成时间',displayTime(job.value?.finished_at)],
  ['错误代码',job.value?.error_code],['错误',job.value?.error],['消息',job.value?.message],['建议',job.value?.solution],
]);
const qualityFacts=computed<[string,unknown][]>(()=>[
  ['转换执行状态',conversionStatusLabel(job.value?.status)],['转换完成状态',validationStatusLabel(job.value?.conversion_status)],['产物完整性状态',validationStatusLabel(job.value?.validation_status)],
  ['数值质量状态',numericLabel.value],['数值验证结论',verdictLabel(numeric.value?.verdict)],['数值验证绑定',validationStatusLabel(numeric.value?.binding_status)],
  ['数值验证样本数',numeric.value?.sample_count],['数值验证完成时间',numeric.value?.completed_at?displayTime(numeric.value.completed_at):'未提供'],
  ['Runtime 验证',runtimeLabel.value],['目标硬件验收',hardwareLabel.value],
  ['发布准入',eligibilityLabel.value],['交付呈现',quality.value?.delivery_presentation],
  ['发布状态字段',job.value?.publication_status],['附件交付',quality.value?.attachment_delivery_allowed===true?'允许':'不允许'],
  ['数值状态单独充分',quality.value?.numeric_status_alone_is_sufficient===false?'否（不会单独作为准入依据）':'未提供'],
]);
const manifestName=computed(()=>{const path=String(job.value?.manifest_path||'');return path?path.split(/[\\/]/).pop()||'':''});
const manifestFacts=computed<[string,unknown][]>(()=>[
  ['Manifest 文件',manifestName.value||'未提供'],['Manifest 摘要',job.value?.manifest_digest],
  ['源模型 SHA256 复核',job.value?.source_sha256_recheck],
  ...facts(job.value?.manifest_integrity,20),
]);
const sourceFacts=computed<[string,unknown][]>(()=>[
  ['源模型来源',job.value?.source_meta?.source_origin==='changlian_pretrained'?'新畅联历史PT':'本平台训练成果'],
  ['源模型 ID',job.value?.source_trace?.source_id||job.value?.source_id],
  ['算法 ID',job.value?.source_trace?.algorithm_id],
  ['版本 ID',job.value?.source_trace?.version_id],
  ['源模型 SHA256',job.value?.source_trace?.sha256],
]);
const executionFacts=computed<[string,unknown][]>(()=>facts(job.value?.execution_evidence,40));
const hardwareFacts=computed<[string,unknown][]>(()=>facts(job.value?.hardware_verification,20));
const paramFacts=computed<[string,unknown][]>(()=>facts(job.value?.params,80));
const requestedParamFacts=computed<[string,unknown][]>(()=>facts(job.value?.requested_params,80));
const outputs=computed(()=>job.value?.outputs||[]);
const artifacts=computed(()=>quality.value?.artifacts||[]);
const unregistered=computed(()=>quality.value?.unregistered_outputs||[]);
const progressFacts=computed<[string,unknown][]>(()=>[
  ['目标格式',targetLabel.value],
  ['耗时',durationLabel.value],
  ['创建后等待（按时间戳）',queueWaitLabel.value],
  ['剩余时间',etaLabel.value],
  ['产物数量',outputs.value.length?`${outputs.value.length} 个`:'未提供产物记录'],
]);
const numericResultFacts=computed<[string,unknown][]>(()=>{
 const entry=numericResult.value,result=entry?.result;
 if(!entry||!result)return [];
 const scalar=(value:unknown)=>{
  if(value===undefined)return '未提供';
  if(value===null)return 'null';
  if(Array.isArray(value))return value.length>20?`${value.slice(0,20).map(item=>typeof item==='object'?JSON.stringify(item):String(item)).join('、')}…（共 ${value.length} 项）`
    :value.map(item=>typeof item==='object'?JSON.stringify(item):String(item)).join('、');
  if(typeof value==='object')return Object.entries(value as Record<string,unknown>).slice(0,20).map(([key,item])=>`${key}=${typeof item==='object'?JSON.stringify(item):String(item)}`).join('；');
  return String(value);
 };
 const facts:[string,unknown][]=[
  ['验证任务 ID',entry.id],['验证任务状态',entry.task.status],['阶段',entry.task.phase],
  ['报告结论',result.verdict],['原始张量结论',result.raw_verdict],['检测框比较',result.detection_status],
  ['验证协议',result.protocol],['实际样本数',result.sample_count],
  ['使用真实标注',result.ground_truth_used===undefined?'未提供':result.ground_truth_used?'是':'否'],
  ['硬件验证',result.hardware_verified===undefined?'未提供':result.hardware_verified?'已验证':'未验证'],
  ['绑定状态',result.binding_status],['身份状态',result.identity_status],
  ['过期/失效原因',(result as Record<string,unknown>).stale_reason??(result as Record<string,unknown>).stale_error],
  ['错误',result.error||entry.task.error],
 ];
 for(const [key,value] of Object.entries(result.summary||{}))facts.push([`汇总 · ${key}`,scalar(value)]);
 for(const [key,value] of Object.entries(result.sample_set||{}))facts.push([`样本集 · ${key}`,scalar(value)]);
 return facts.filter(([,value])=>value!==undefined&&value!=='');
});
function downloadUrl(output:ConversionJobOutput){
  const rel=String(output.rel||'');
  if(!rel)return '';
  const extension=(rel.split('.').pop()||'').toLowerCase();
  if(['py','md'].includes(extension))return '';
  return `/api/v39/projects/${encodeURIComponent(projectId)}/deploy/jobs/${encodeURIComponent(jobId)}/artifact?rel=${encodeURIComponent(rel)}`;
}
</script>
<template>
<section class="conversion-detail-panel" :class="{embedded:props.embedded}">
 <header v-if="!props.embedded" class="detail-head">
  <div class="detail-title">
   <div class="title-line"><h2>转换任务 {{job?.id||jobId}}</h2><el-tag v-if="job" :type="tagType" effect="plain">{{ conversionStatusLabel(job.status) }}</el-tag></div>
   <p class="detail-context">源模型：{{job?.source_name||job?.source_id||'未提供'}}<template v-if="job?.source_trace?.algorithm_id"> · 算法 {{job.source_trace.algorithm_id}}</template><template v-if="job?.source_trace?.version_id"> · 版本 {{job.source_trace.version_id}}</template></p>
  </div>
  <div class="head-actions">
   <el-button v-if="magicmindCompiled&&job?.status==='blocked_by_hardware'&&!reads.errors.job" tag="a" type="primary" plain
    :href="`/api/v39/projects/${encodeURIComponent(projectId)}/deploy/jobs/${encodeURIComponent(jobId)}/package`">下载离线产物</el-button>
   <el-button :loading="reads.busy.job" :disabled="stopBusy" @click="refresh">刷新</el-button>
  </div>
 </header>
 <header v-else class="inline-head">
  <div class="inline-title">
   <strong>任务 {{job?.id||jobId}}</strong><el-tag v-if="job" :type="tagType" effect="plain">{{ conversionStatusLabel(job.status) }}</el-tag>
   <span>源模型：{{job?.source_name||job?.source_id||'未提供'}}</span>
  </div>
  <div class="head-actions">
   <el-button v-if="magicmindCompiled&&job?.status==='blocked_by_hardware'&&!reads.errors.job" size="small" tag="a" type="primary" plain
    :href="`/api/v39/projects/${encodeURIComponent(projectId)}/deploy/jobs/${encodeURIComponent(jobId)}/package`">下载离线产物</el-button>
   <el-button size="small" :loading="reads.busy.job" :disabled="stopBusy" @click="refresh">刷新任务</el-button>
  </div>
 </header>
 <el-alert v-if="identityError" :title="identityError" type="warning" :closable="false"/>
 <el-alert v-if="reads.errors.job" :title="reads.errors.job" type="error" :closable="false"/>
 <el-alert v-if="job&&reads.errors.job" title="以下为上次成功读取的快照，不能作为最新状态。" type="warning" :closable="false"/>
 <el-skeleton v-if="reads.busy.job&&!job" :rows="10" animated/>
 <template v-else-if="job">
   <section class="card conversion-progress" aria-label="转换任务进度">
    <header class="card-head"><h3>{{ job.target==='cambricon'?'离线编译进度':'转换进度' }}</h3><strong class="progress-percent">{{progressLabel}}</strong></header>
    <div class="status-line"><strong>{{ conversionStageLabel(job.stage) }}</strong><span v-if="job.task_status&&conversionStatusLabel(job.task_status)!==conversionStatusLabel(job.status)">任务状态 {{ conversionStatusLabel(job.task_status) }}</span></div>
    <el-progress v-if="hasProgress" :percentage="progress" :stroke-width="10" :show-text="false" aria-label="完成百分比"/>
    <el-alert v-if="magicmindCompiled" title="MagicMind 模型已编译并完成独立加载" type="info" :closable="false">
     MLU370 系列具体型号尚待板端推理和精度验证。可下载离线产物供授权测试使用。
    </el-alert>
    <div class="overview-grid" aria-label="转换进度摘要">
     <div v-for="[label,value] in progressFacts" :key="label" class="overview-fact">
      <span>{{ label }}</span><strong :title="String(value)">{{ value||'未提供' }}</strong>
     </div>
    </div>
    <el-button v-if="canStop" type="danger" plain :loading="stopBusy" :disabled="reads.busy.job" @click="openStopDialog">停止转换</el-button>
    <p v-if="stopNotice" role="status">{{ stopNotice }}</p>
    <p v-if="stopError&&(!stopReceipt||(stopReceipt==='unknown'&&ACTIVE.has(status.toLowerCase())&&!cancellationRequested(job)))" role="alert">{{ stopError }}</p>
    <p v-if="candidateReady" class="evidence-note">100% 仅表示本次转换执行结束；数值对照、真实图片诊断及目标板端验证仍未完成，分别显示在下方。</p>
    <el-alert v-if="job.error" :title="`转换错误：${job.error}`" type="error" :closable="false"/>
    <el-alert v-else-if="candidateReady" :title="candidateSummary" type="warning" :closable="false"/>
    <el-alert v-else-if="job.message" :title="job.message" type="info" :closable="false"/>
    <section v-if="numericWarning||candidateReady" class="quality-warning" aria-label="数值对照质量告警" data-sophon-quality-warning>
     <el-alert :title="numericWarningSummary" type="warning" :closable="false"/>
     <p class="evidence-note">数值对照结果保留为未通过（有差异）；编译、产物完整性、数值验证与硬件验证状态独立展示，不代表验证通过或正式准入。</p>
     <ReadOnlyFacts v-if="candidateReady" :fields="candidateFacts" compact/>
     <details class="technical-disclosure" open>
      <summary><strong>数值对照差异详情</strong><span>阶段、实际误差与参考阈值</span></summary>
      <ReadOnlyFacts :fields="numericWarningFacts" compact/>
      <article v-for="(item,index) in numericWarningDifferences" :key="index" class="quality-warning-row">
       <ReadOnlyFacts :fields="warningDifferenceFacts(item)" compact/>
       <p v-if="item.message" class="evidence-note">{{ item.message }}</p>
      </article>
      <p class="evidence-note">未执行验证：{{ numericWarningUnexecuted }}</p>
     </details>
    </section>
   </section>
   <nav class="detail-tabs" role="tablist" aria-label="转换详情内容">
    <button v-for="(tab,index) in detailTabs" :id="tabId(tab.id)" :key="tab.id" type="button" role="tab"
     :aria-controls="panelId(tab.id)" :aria-selected="activeTab===tab.id" :tabindex="activeTab===tab.id?0:-1"
     :class="{active:activeTab===tab.id}" @click="activateTab(tab.id)" @keydown="navigateDetailTab($event,index)">{{ tab.label }}</button>
   </nav>
   <section v-show="activeTab==='result'" :id="panelId('result')" class="detail-pane" role="tabpanel" :aria-labelledby="tabId('result')" tabindex="0">
    <section class="card" aria-label="质量准入摘要">
     <header class="card-head"><h3>质量准入摘要</h3></header>
     <p class="admission-status" :data-eligible="quality?.formal_activation_eligible===true"><span>正式交付准入</span><strong>{{ eligibilityLabel }}</strong></p>
     <div class="quality-summary" aria-label="四项质量状态">
      <span v-for="[label,value] in qualitySummary" :key="label" class="summary-chip"><small>{{ label }}</small><strong>{{ value }}</strong></span>
     </div>
     <div v-if="quality?.reasons?.length" class="quality-blockers">
      <h4>阻断原因</h4>
      <ul class="reasons"><li v-for="(reason,index) in quality.reasons" :key="index">{{ reason }}</li></ul>
     </div>
     <p v-else class="evidence-note">未记录阻断原因；未记录不代表已通过质量准入。</p>
    </section>
  <section class="card" aria-label="转换产物">
   <header class="card-head"><h3>转换产物</h3><span v-if="outputs.length" class="evidence-note">共 {{ outputs.length }} 个</span></header>
   <p v-if="!outputs.length" class="evidence-note">没有提供产物证据，不能据此生成下载链接。</p>
   <el-table v-else :data="outputs.slice(0,20)" empty-text="没有提供产物证据" size="small" max-height="260">
    <el-table-column type="expand" width="40"><template #default="{row}"><div class="output-detail"><ReadOnlyFacts compact :fields="[['相对路径',row.rel],['SHA256',row.sha256],['完整性记录',validationStatusLabel(row.validation_status)]]"/></div></template></el-table-column>
    <el-table-column label="产物" min-width="200"><template #default="{row}"><strong>{{ row.name||'名称未提供' }}</strong><small>{{ row.rel||'相对路径未提供' }}</small></template></el-table-column>
    <el-table-column label="大小" min-width="90"><template #default="{row}">{{ row.size_mb!=null?row.size_mb+' MB':row.size_bytes!=null?row.size_bytes+' B':'未提供' }}</template></el-table-column>
    <el-table-column label="完整性记录" min-width="120"><template #default="{row}">{{ validationStatusLabel(row.validation_status) }}</template></el-table-column>
    <el-table-column label="" width="110"><template #default="{row}"><a v-if="downloadUrl(row)" :href="downloadUrl(row)">归档下载</a></template></el-table-column>
   </el-table>
   <template v-if="artifacts.length"><h4>已登记模型资产（交付质量投影）</h4><el-table :data="artifacts" max-height="260" size="small"><el-table-column prop="artifact_id" label="Artifact ID" min-width="150"/><el-table-column label="文件" min-width="160"><template #default="{row}">{{ row.file_name||'未提供' }}</template></el-table-column><el-table-column label="交付呈现" min-width="150"><template #default="{row}">{{ row.delivery_presentation||'未提供' }}</template></el-table-column><el-table-column label="正式交付准入" min-width="110"><template #default="{row}">{{ row.formal_activation_eligible===true?'允许':'不允许' }}</template></el-table-column><el-table-column label="硬件验收" min-width="110"><template #default="{row}">{{ row.hardware_acceptance==='VERIFIED'?'已通过实机验收':row.hardware_acceptance?'未完成实机验收':'未验证' }}</template></el-table-column><el-table-column label="原因" min-width="200"><template #default="{row}">{{ (row.reasons||[]).join('；')||'未提供' }}</template></el-table-column></el-table></template>
   <template v-if="unregistered.length"><h4>未登记为模型资产的原始输出</h4><ReadOnlyFacts :fields="unregistered.slice(0,20).map(row=>[row.name||row.rel||'输出',`${row.delivery_presentation||'未提供'}${row.archive_download_allowed?' · 允许归档下载':' · 不可下载'}`])"/></template>
  </section>
   </section>
   <section v-show="activeTab==='quality'" :id="panelId('quality')" class="detail-pane" role="tabpanel" :aria-labelledby="tabId('quality')" tabindex="0">
   <section class="card" aria-label="质量与验证投影">
    <h3>质量准入与验证</h3>
    <p class="admission-status" :data-eligible="quality?.formal_activation_eligible===true"><span>正式交付准入</span><strong>{{ eligibilityLabel }}</strong></p>
    <div class="quality-summary" aria-label="质量验证状态">
     <span v-for="[label,value] in qualitySummary" :key="label" class="summary-chip"><small>{{ label }}</small><strong>{{ value }}</strong></span>
    </div>
    <p class="evidence-ladder">转换结果、数值一致性、检测一致性、硬件验证与交付准入分别独立记录；未记录的阶段不会显示为通过。</p>
   <details class="technical-disclosure">
    <summary><strong>质量准入详细证据</strong><span>展开查看</span></summary>
    <ReadOnlyFacts :fields="qualityFacts" compact/>
    <ul v-if="quality?.reasons?.length" class="reasons"><li v-for="(reason,index) in quality.reasons" :key="index">{{ reason }}</li></ul>
    <h4 v-if="hardwareFacts.length">目标硬件验收字段</h4>
    <ReadOnlyFacts v-if="hardwareFacts.length" :fields="hardwareFacts"/>
    <p class="evidence-note">数值一致、Runtime 加载与目标硬件验收分别记录、互不代替；未知或未记录一律显示未验证，数值状态不会单独构成正式交付准入。</p>
   </details>
   <ConversionHardwareValidation v-if="supportsBoardVerification" :project-id="projectId" :job-id="jobId" :verified="job.hardware_verified===true" :stale="!!reads.errors.job" @refresh="refresh"/>
   <section v-if="canStartNumeric" aria-label="发起数值验证">
    <h4>PT／ONNX 数值验证</h4>
    <p class="evidence-note">选择 1～12 张真实图片，单图最多 10 MB，整批最多 60 MB。</p>
    <fieldset :disabled="numericBusy||numericUnknown||numericDialog">
     <label>验证图片 <input type="file" multiple accept=".jpg,.jpeg,.png,.webp,.bmp" @change="selectNumericFiles"></label>
     <label>置信度 <input v-model.number="confidence" type="number" min="0.001" max="0.999" step="0.001"></label>
     <label>NMS IoU <input v-model.number="nmsIou" type="number" min="0.001" max="0.999" step="0.001"></label>
     <el-button :disabled="!validNumericInput" @click="numericDialog=true">开始数值验证</el-button>
    </fieldset>
   </section>
   <p v-if="numericError" role="alert">{{ numericError }}</p>
   <div v-if="numericUnknown" role="status">
    <p>数值验证提交回执未知。</p>
    <el-button v-if="pendingRequestId" :loading="reads.busy.numericResult" @click="checkPendingNumeric">核对原验证请求</el-button>
    <el-button v-if="pendingNumeric && (!pendingNumericId||reads.errors.numericResult)" :loading="numericBusy" :disabled="reads.busy.numericResult" @click="sendNumericValidation(true)">重试同一请求</el-button>
    <template v-else-if="originalSamples&&numericMissing">
     <label>按原顺序重选验证图片 <input type="file" multiple accept=".jpg,.jpeg,.png,.webp,.bmp" :disabled="numericBusy" @change="selectNumericFiles"></label>
     <el-button :disabled="!validNumericInput||reads.busy.numericResult" :loading="numericBusy" @click="recoverNumericFiles">核对图片并重试原请求</el-button>
    </template>
   </div>
   <el-alert v-if="reads.errors.numericResult" :title="reads.errors.numericResult" type="error" :closable="false"/>
   <div v-if="numericResult">
    <ReadOnlyFacts :fields="numericResultFacts"/>
    <p v-if="numericResult.result?.detection_status==='unavailable'" class="evidence-note">检测框比较未执行：当前报告仅提供数值对照，不代表检测一致性通过。</p>
    <p v-if="numericResult.result?.hardware_verified===undefined" class="evidence-note">硬件验证：未提供证据，不能视为已通过。</p>
    <el-button :loading="reads.busy.numericResult" @click="readNumericResult(numericResult.id)">刷新验证报告</el-button>
   </div>
   <header class="card-head numeric-history-head">
    <h4>数值验证历史</h4>
    <el-button size="small" :loading="reads.busy.numericHistory" @click="loadNumericHistory">{{numericHistory?'刷新数值验证历史':'读取数值验证历史'}}</el-button>
   </header>
   <el-alert v-if="reads.errors.numericHistory" :title="reads.errors.numericHistory" type="error" :closable="false"/>
   <p v-if="numericHistory" class="evidence-note">最多显示 20 条近期记录。当前产物的有效绑定与交付准入见本节上方。</p>
   <el-table v-if="numericHistory" :data="numericHistory" row-key="id" max-height="400" empty-text="近期范围内没有数值验证记录">
    <el-table-column prop="id" label="验证任务 ID" min-width="180"/>
    <el-table-column label="创建时间" min-width="160"><template #default="{row}">{{displayTime(row.created_at)}}</template></el-table-column>
    <el-table-column label="任务状态" min-width="130"><template #default="{row}">{{conversionStatusLabel(row.task.status)}}</template></el-table-column>
    <el-table-column label="历史报告结论" min-width="140"><template #default="{row}">{{row.result?.verdict||'未提供'}}</template></el-table-column>
    <el-table-column label="样本数" min-width="90"><template #default="{row}">{{row.result?.sample_count??'未提供'}}</template></el-table-column>
    <el-table-column label="任务错误" min-width="150"><template #default="{row}">{{row.task.error||row.result?.error||'未提供'}}</template></el-table-column>
    <el-table-column label="报告" width="100"><template #default="{row}"><el-button link @click="readNumericResult(row.id)">查看报告</el-button></template></el-table-column>
   </el-table>
   </section>
   </section>
   <section v-show="activeTab==='logs'" :id="panelId('logs')" class="detail-pane" role="tabpanel" :aria-labelledby="tabId('logs')" tabindex="0">
   <section class="card technical-card" aria-label="任务执行与技术信息">
    <header class="card-head"><h3>任务执行与技术信息</h3></header>
    <h4>任务执行</h4>
    <ReadOnlyFacts :fields="statusFacts" compact :truncate="['转换任务 ID','Durable Task ID','Worker']"/>
    <h4>完整概况字段</h4>
    <ReadOnlyFacts :fields="overviewFacts" compact :truncate="['源模型','创建时间','完成时间']"/>
   </section>
  <section v-if="job.target==='sophon'&&(job.status==='failed'||sophonSourceJob||sophonIntent)" class="card" aria-label="Sophon 检查点与诊断">
   <h3>Sophon 检查点与诊断</h3>
   <ReadOnlyFacts :fields="[['转换任务',job.id],['芯片',job.params?.chip||job.requested_params?.chip],['精度',job.params?.precision||job.requested_params?.precision],['源模型',job.source_name||job.source_id],['源模型 SHA256',job.source_trace?.sha256],['转换资源',job.resource?.name||job.resource_id]]"/>
   <p v-if="sophonSourceJob" class="evidence-note sophon-lineage">请求使用 {{ sophonSourceKind }} 检查点，<RouterLink :to="conversionRoute(sophonSourceJob)">查看原任务 {{ sophonSourceJob }}</RouterLink>。执行阶段以正式任务日志与 Manifest 为准。</p>
   <ReadOnlyFacts v-if="job.execution_evidence?.compiler_numeric_status" :fields="[['编译器数值验证',job.execution_evidence.compiler_numeric_status],['数值证据范围',job.execution_evidence.compiler_numeric_scope]]"/>
   <p v-if="sophonActions.length" class="evidence-note">服务端会在受理时复核原尝试、源模型、资源及检查点摘要。续跑或诊断会启动独立转换任务，保留原失败记录。</p>
   <p v-else-if="!sophonIntent&&job.status==='failed'" class="evidence-note">当前未取得可操作的正式检查点。</p>
   <div v-if="!sophonIntent&&!sophonJournalError&&sophonActions.length" class="sophon-actions">
    <el-button v-for="mode in sophonActions" :key="mode" :disabled="sophonBusy||reads.busy.job" @click="openSophon(mode)">{{ sophonLabels[mode] }}</el-button>
   </div>
   <div v-if="sophonIntent" class="sophon-receipt">
    <p v-if="!sophonReceipt" role="status">{{ sophonStatus || '提交回执待核验' }}</p>
    <p>原请求编号 <code>{{ sophonIntent.requestId }}</code></p>
    <p v-if="sophonReceipt" role="status">{{ sophonStatus }} · <RouterLink :to="conversionRoute(sophonReceipt.id)">查看新任务 {{ sophonReceipt.id }}</RouterLink></p>
    <div class="sophon-actions">
     <el-button :loading="sophonBusy" @click="checkSophonIntent">核对原请求</el-button>
     <el-button v-if="sophonMissing&&sophonActions.includes(sophonIntent.mode)" :disabled="sophonBusy||reads.busy.job" @click="openSophon(sophonIntent.mode)">重试同一请求</el-button>
     <el-button v-if="sophonReceipt&&sophonActions.length" :disabled="sophonBusy" @click="clearAcceptedSophon">返回检查点操作</el-button>
    </div>
   </div>
   <el-alert v-if="sophonError" :title="sophonError" type="error" :closable="false"/>
   <section v-if="qualityContinuation" class="sophon-quality" aria-label="算能质量异常人工续转">
    <h4>质量对照异常人工续转</h4>
    <template v-if="qualityContinuation.available">
     <ReadOnlyFacts :fields="qualityDetails" compact/>
     <el-alert :title="qualityContinuation.risk_notice||'人工确认仅授权继续编译候选；不代表验证通过。'" type="warning" :closable="false"/>
     <p v-if="qualityExistingJobId" class="evidence-note">已存在人工确认续转任务：<RouterLink :to="conversionRoute(qualityExistingJobId)">查看新任务 {{ qualityExistingJobId }}</RouterLink>。同一确认不会重复创建编译任务。</p>
     <div v-else class="sophon-actions">
      <el-button type="warning" plain :disabled="qualityBusy||reads.busy.job" @click="openQualityContinuation">确认风险并继续</el-button>
     </div>
    </template>
    <template v-else>
     <p class="evidence-note">{{ qualityContinuation.reason||'当前不可人工确认续转' }}</p>
     <p v-if="qualityContinuation.solution" class="evidence-note">处理建议：{{ qualityContinuation.solution }}</p>
    </template>
    <div v-if="qualityIntent" class="sophon-receipt">
     <p v-if="!qualityReceipt" role="status">{{ qualityStatus||'人工确认回执待核验' }}</p>
     <p>原请求编号 <code>{{ qualityIntent.requestId }}</code></p>
     <p v-if="qualityReceipt" role="status">{{ qualityStatus }} · <RouterLink :to="conversionRoute(qualityReceipt.id)">查看新任务 {{ qualityReceipt.id }}</RouterLink></p>
     <div class="sophon-actions">
      <el-button :loading="qualityBusy" @click="checkQualityContinuation">核对原请求</el-button>
      <el-button v-if="qualityReceipt" :disabled="qualityBusy" @click="clearQualityIntent">返回人工确认说明</el-button>
     </div>
    </div>
    <el-alert v-if="qualityError" :title="qualityError" type="error" :closable="false"/>
   </section>
  </section>
  <section class="card technical-card" aria-label="技术诊断：Manifest 与执行证据">
   <h3>Manifest 摘要</h3>
   <h4>源模型身份</h4>
   <ReadOnlyFacts :fields="sourceFacts"/>
   <details class="technical-disclosure"><summary><strong>Manifest 与执行证据</strong><span>技术诊断</span></summary>
   <ReadOnlyFacts :fields="manifestFacts"/>
 <p class="evidence-note">本页只投影转换任务记录中的 manifest 身份与完整性字段；后端当前没有独立的 manifest 汇总读取接口，完整 manifest 内容仍由转换任务目录持有。</p>
   <template v-if="executionFacts.length"><h4>执行证据</h4><ReadOnlyFacts :fields="executionFacts"/></template>
   </details>
  </section>
  <section class="card technical-card" aria-label="技术诊断：转换日志">
   <header class="card-head"><h3>转换日志（技术诊断）</h3><el-button class="workspace-action-ghost" size="small" :loading="reads.busy.log" @click="loadLog">刷新日志</el-button></header>
   <el-alert v-if="reads.errors.log" :title="reads.errors.log" type="error" :closable="false"/>
   <details class="technical-disclosure"><summary><strong>查看转换日志</strong><span>技术诊断</span></summary><pre class="log">{{ log||'暂无转换日志' }}</pre></details>
  </section>
  <section class="card technical-card" aria-label="技术诊断：转换参数">
   <h3>转换参数（技术诊断）</h3>
   <details :open="paramFacts.length<=12"><summary>实际转换参数</summary><ReadOnlyFacts :fields="paramFacts"/><p v-if="paramFacts.length>=80" class="evidence-note">仅展示前 80 个字段，完整参数以原任务记录为准。</p></details>
   <details><summary>原请求参数</summary><ReadOnlyFacts :fields="requestedParamFacts"/></details>
  </section>
   </section>
 </template>
 <el-empty v-else-if="!reads.busy.job&&!identityError" description="没有读取到转换任务记录"/>
 <el-dialog align-center append-to-body v-model="stopDialog" title="停止转换" width="min(520px, 92vw)">
  <p>停止任务 {{ jobId }}，源模型 {{ stopTarget?.source_name||stopTarget?.source_id||'未提供' }}，目标格式 {{ stopTarget?.target_name||stopTarget?.target||'未提供' }}？</p>
  <template #footer>
   <el-button @click="stopDialog=false">返回</el-button>
   <el-button type="danger" :disabled="!canStop" @click="confirmStop">确认停止转换</el-button>
  </template>
 </el-dialog>
 <el-dialog align-center append-to-body v-model="numericDialog" title="确认数值验证" width="min(520px, 92vw)">
  <p>转换任务 {{ jobId }} · {{ job?.source_name||job?.source_id||'源模型未提供' }} · {{ job?.target_name||job?.target||'目标格式未提供' }}</p>
  <p>使用 {{ numericFiles.length }} 张真实图片对照冻结的 PT 源模型与 ONNX 产物，置信度 {{ confidence }}，NMS IoU {{ nmsIou }}。</p>
  <template #footer>
   <el-button @click="numericDialog=false">返回</el-button>
   <el-button type="primary" :disabled="!canStartNumeric||!validNumericInput" @click="confirmNumeric">确认发起验证</el-button>
  </template>
 </el-dialog>
 <el-dialog align-center append-to-body v-if="sophonMode" :model-value="true" title="确认 Sophon 转换请求" width="min(600px, 92vw)" :show-close="!sophonBusy" :close-on-click-modal="false" :close-on-press-escape="!sophonBusy" @close="closeSophon">
    <ReadOnlyFacts :fields="[['操作',sophonLabels[sophonMode]],['原任务',jobId],['源模型',sophonOriginal?.source_name||sophonOriginal?.source_id],['资源',sophonOriginal?.resource?.name||sophonOriginal?.resource_id],...sophonStageFacts]"/>
  <template v-if="sophonMode==='diagnostic'">
   <p id="sophon-image-rules" class="evidence-note">请选 3～6 张内容不同的 JPG、PNG、WebP 或 BMP，单张最多 10 MB。样本应覆盖正检出、无检出和阈值附近预测。诊断结果仅用于候选验证，正式 Test 精度与板端验收各有独立证据。</p>
   <label class="sophon-files">诊断图片 <input type="file" multiple accept=".jpg,.jpeg,.png,.webp,.bmp" aria-describedby="sophon-image-rules" :disabled="sophonBusy" @change="selectSophonFiles"></label>
   <p role="status">已选 {{ sophonFiles.length }} 张<span v-if="sophonFiles.length&&!validSophonInput">，请按上传要求调整</span></p>
   <ul v-if="sophonPreviews.length" class="sophon-previews">
    <li v-for="(item,index) in sophonPreviews" :key="item.url"><img :src="item.url" alt=""><span>{{ index+1 }}. {{ item.name }}</span></li>
   </ul>
  </template>
  <el-alert v-if="sophonDialogError" :title="sophonDialogError" type="error" :closable="false"/>
  <template #footer>
   <el-button :disabled="sophonBusy" @click="closeSophon">返回</el-button>
   <el-button type="primary" :loading="sophonBusy" :disabled="sophonMode==='diagnostic'&&!validSophonInput" @click="confirmSophon">确认提交</el-button>
  </template>
 </el-dialog>
 <el-dialog align-center append-to-body v-model="qualityConfirmOpen" title="确认质量异常并继续编译" width="min(640px, 92vw)" :show-close="!qualityBusy" :close-on-click-modal="false" :close-on-press-escape="!qualityBusy">
  <ReadOnlyFacts :fields="qualityDetails"/>
  <p class="evidence-note">{{ qualityContinuation?.risk_notice||'人工确认仅授权继续编译候选；原失败证据、阈值、指标和终态保留，不代表验证通过，不改变正式启用、硬件验收或外发资格。' }}</p>
  <el-checkbox v-model="qualityAcknowledged" :disabled="qualityBusy">我已核对上述原始失败证据、失败阶段与检查点身份，确认仅授权继续编译候选，不把本次确认视为验证通过。</el-checkbox>
  <el-alert v-if="qualityError" :title="qualityError" type="error" :closable="false"/>
  <template #footer>
   <el-button :disabled="qualityBusy" @click="qualityConfirmOpen=false">取消</el-button>
   <el-button type="warning" :loading="qualityBusy" :disabled="!qualityAcknowledged" @click="confirmQualityContinuation">确认风险并继续</el-button>
  </template>
 </el-dialog>
</section>
</template>
<style scoped>
.sophon-actions{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0}.sophon-actions :deep(.el-button){margin:0}
.sophon-receipt{margin:12px 0;padding:12px;background:var(--workspace-page,#f7f8fa);border-radius:var(--workspace-radius,8px);overflow-wrap:anywhere}
.sophon-receipt p{margin:0 0 6px}.sophon-receipt .sophon-actions{margin-bottom:0}
.sophon-receipt a,.sophon-lineage a,.sophon-quality a{text-decoration:underline;text-underline-offset:.18em}
.sophon-quality{margin:14px 0 0;padding:12px;border:1px dashed var(--ui-border);border-radius:var(--ui-radius-panel);background:var(--ui-surface);display:grid;gap:8px}
.quality-warning{margin:12px 0 0;padding:12px;border:1px solid var(--ui-border);border-radius:var(--ui-radius-panel);background:var(--ui-surface);display:grid;gap:8px;min-width:0}
.quality-warning-row{margin:8px 0 0;padding:8px 10px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-panel);background:var(--ui-field-bg);min-width:0;overflow-wrap:anywhere}
.sophon-quality h4{margin:0;font-size:13px}
.sophon-files{display:grid;gap:8px;margin-top:12px}.sophon-files input{max-width:100%}
.sophon-previews{display:grid;grid-template-columns:repeat(auto-fit,minmax(100px,1fr));gap:8px;padding:0;list-style:none}
.sophon-previews li{min-width:0;overflow-wrap:anywhere}.sophon-previews img{display:block;width:100%;height:68px;object-fit:contain;background:var(--workspace-page,#f7f8fa)}
.conversion-detail-panel{padding:0;min-width:0;overflow-wrap:anywhere}.conversion-detail-panel.embedded{display:grid;gap:12px;padding:12px 14px 4px;background:var(--ui-field-bg);border-top:1px solid var(--ui-border-soft)}.conversion-detail-panel.embedded .card{margin-bottom:0}.inline-head{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;min-width:0}.inline-title{display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px;min-width:0}.inline-title strong{font-size:13px}.inline-title span{color:var(--ui-text-secondary);font-size:12px;min-width:0;overflow-wrap:anywhere}.detail-head{display:flex;justify-content:space-between;gap:16px;align-items:flex-start;margin-bottom:16px}.detail-head h2{margin:8px 0 6px;font-size:20px}.detail-head p{margin:0;color:var(--workspace-muted,#52525b);line-height:1.7;max-width:860px}.head-actions{display:flex;align-items:center;gap:12px;flex-shrink:0}.back{border:0;background:transparent;color:var(--workspace-accent,#242424);cursor:pointer;padding:0;text-decoration:underline}.card{background:var(--workspace-surface,#fff);border:1px solid var(--workspace-line,#e4e4e7);border-radius:var(--workspace-radius,8px);padding:16px;margin-bottom:16px;min-width:0}.card h3{margin:0 0 14px;font-size:16px}.card h4{margin:16px 0 8px;font-size:14px}.card-head{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:12px}.card-head h3{margin:0}.status-line{display:flex;flex-wrap:wrap;gap:12px;align-items:center;font-size:13px;color:var(--workspace-muted,#52525b);margin-bottom:12px}.status-line strong{color:var(--workspace-ink,#171717)}.evidence-ladder{margin:0 0 12px;font-size:12px;color:var(--workspace-muted,#52525b);line-height:1.7}.card :deep(.readonly-facts){grid-template-columns:minmax(120px,.8fr) minmax(0,1.6fr);font-size:13px;gap:8px}.evidence-note{color:var(--workspace-muted,#52525b);font-size:12px;line-height:1.7;margin:10px 0 0}.reasons{margin:10px 0;padding-left:20px;color:var(--el-color-warning);font-size:13px;line-height:1.7;overflow-wrap:anywhere}.log{white-space:pre-wrap;overflow:auto;max-height:360px;background:var(--workspace-page,#f7f8fa);padding:12px;border-radius:6px;font-size:12px}.card small{display:block;color:var(--workspace-muted,#52525b);font-size:11px;line-height:1.5}details{margin-top:10px}summary{cursor:pointer;font-size:13px;color:var(--workspace-ink,#171717);margin-bottom:8px}code{font-size:11px;overflow-wrap:anywhere}@media(max-width:760px){.detail-head{flex-wrap:wrap}.head-actions{flex-wrap:wrap}}
.technical-card{border-style:dashed;background:var(--ui-field-bg)}
.technical-disclosure>summary{display:flex;align-items:center;justify-content:space-between;gap:10px;cursor:pointer;list-style:none}
.technical-disclosure>summary::-webkit-details-marker{display:none}
.technical-disclosure>summary strong{font-size:15px}
.technical-disclosure>summary span{font-size:12px;color:var(--workspace-muted)}
.technical-disclosure[open]>summary{margin-bottom:8px}
.detail-title{min-width:0}.title-line{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.title-line h2{margin:0;font-size:20px}.detail-context{margin:6px 0 0;color:var(--workspace-muted);font-size:12px;line-height:1.6}.progress-percent{font-size:16px;color:var(--ui-primary-strong);font-variant-numeric:tabular-nums}.detail-tabs{display:flex;gap:4px;flex-wrap:wrap;margin:0 0 12px;border-bottom:1px solid var(--ui-border-soft)}.detail-tabs button{min-height:36px;padding:0 12px;border:0;border-bottom:2px solid transparent;background:transparent;color:var(--ui-text-secondary);font:inherit;font-size:13px;cursor:pointer}.detail-tabs button:hover{color:var(--ui-text);background:var(--ui-action-neutral-hover)}.detail-tabs button.active{color:var(--ui-primary-strong);border-bottom-color:var(--ui-primary);font-weight:650}.detail-tabs button:focus-visible{outline:2px solid var(--ui-focus);outline-offset:-2px}.detail-pane{min-width:0}.quality-blockers{margin:10px 0 0}.quality-blockers h4{margin:0 0 4px}.quality-blockers .reasons{margin:4px 0 0}.output-detail{padding:8px 12px}
.overview-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:8px;margin:10px 0 8px}
.overview-fact{display:grid;gap:3px;min-width:0;padding:8px 10px;border:1px solid var(--workspace-line,#e4e4e7);border-radius:7px;background:var(--workspace-page,#f7f8fa)}
.overview-fact span{font-size:11.5px;color:var(--workspace-muted)}
.overview-fact strong{font-size:13px;font-weight:600;overflow-wrap:anywhere}
.overview-fact.admission{border-color:var(--el-color-primary-light-7);background:var(--el-color-primary-light-9)}
.admission-status{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin:8px 0 10px;padding:10px 12px;border:1px solid var(--ui-field-border);border-radius:var(--ui-radius-control);background:var(--ui-field-bg);color:var(--ui-text);font-size:13px}
.admission-status span{color:var(--ui-text-secondary);font-weight:var(--ui-weight-label)}
.admission-status strong{font-weight:650}
.admission-status[data-eligible="true"]{border-color:var(--ui-status-success);background:var(--ui-status-success-bg);color:var(--ui-status-success)}
.admission-status[data-eligible="false"]{border-color:var(--ui-status-warning);background:var(--ui-status-warning-bg);color:var(--ui-status-warning)}
.quality-summary{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:6px;margin:6px 0 10px}
.summary-chip{display:grid;gap:2px;min-width:0;padding:6px 8px;border:1px solid var(--el-border-color-lighter);border-radius:6px}
.summary-chip small{font-size:11px;color:var(--workspace-muted)}
.summary-chip strong{font-size:12px;font-weight:600;overflow-wrap:anywhere}
@media(max-width:760px){.quality-summary{grid-template-columns:repeat(2,minmax(0,1fr))}}
.conversion-detail-panel :deep(.el-table){max-width:100%}
.conversion-detail-panel .log{max-width:100%}
.inline-head .head-actions{flex-wrap:wrap}
@media(max-width:760px){.inline-head{flex-wrap:wrap}}
</style>
