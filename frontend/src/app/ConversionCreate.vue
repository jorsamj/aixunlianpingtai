<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref,watch} from 'vue';
import {ElDialog} from 'element-plus';
import {Connection, Document, Setting, CircleCheck} from '@element-plus/icons-vue';
import {useRoute,useRouter} from 'vue-router';
import {readWorkspaceSession,useWorkspace,workspaceActorKey} from './main';
import {useReadScope} from '../composables/useReadScope';
import ReadOnlyFacts from '../components/ReadOnlyFacts.vue';
import {browseError} from '../api/model-browse';
import {closeConversionRequest,createConversionJob,findConversionByRequest,loadConversionCatalog,loadConversionResources,loadConversionSources,newConversionRequestId,registerConversionRequest,resolveConversion} from '../api/conversion-jobs';
import type {ConversionCatalog,ConversionContractResult,ConversionJobRequest,ConversionSource,DeployResource} from '../types/conversion-job';
const props=defineProps<{projectId:string;embedded?:boolean;visible?:boolean;sourceAlgorithm?:string;sourceVersion?:string}>();
const emit=defineEmits<{close:[]}>();
const projectId=props.projectId,route=useRoute(),router=useRouter(),controller=new AbortController();
const reads=useReadScope(controller);
const catalog=ref<ConversionCatalog|null>(null),sources=ref<ConversionSource[]>([]),blockedSources=ref<ConversionSource[]>([]),resources=ref<DeployResource[]>([]);
const chosenSource=ref<ConversionSource>(),browseSources=ref(false),sourceSearch=ref(''),nextSourceOffset=ref<number|null>(null);
const sourceId=ref(''),targetId=ref('onnx'),vendorId=ref(''),chipId=ref(''),resourceId=ref(''),precision=ref(''),inputSize=ref('');
const precisionEdited=ref(false),inputSizeEdited=ref(false),advanced=ref<Record<string,string|number|boolean>>({}),confirmed=ref(false);
const contract=ref<ConversionContractResult|null>(null),contractError=ref(''),contractSignature=ref(''),resolving=ref(false);
const submitting=ref(false),error=ref(''),notice=ref('');
let contractController:AbortController|null=null,contractTimer:number|undefined,contractTicket=0;
let mutationController:AbortController|null=null;
let resourceTimer:number|undefined;
const actorKey=useWorkspace().actorKey;
const legacyPendingKey=`native-conversion-pending:${projectId}`;
const pendingKey='native-conversion-pending:'+JSON.stringify([actorKey,projectId]);
const journalError=ref('');
const legacyPending=ref<{raw:string;requestId:string;payload:ConversionJobRequest}|null>(null);
const legacyCheck=ref<'idle'|'checking'|'found'|'unresolved'|'invalid'>('idle');
const legacyJob=ref<any>(null),legacyMessage=ref('');
interface PendingConversion {requestId:string;payload:ConversionJobRequest;createdAt:number;phase?:'registering'|'registered'|'creating'|'legacy'}
const pending=ref<PendingConversion|null>(readPending()),verifying=ref(false),retrying=ref(false),closing=ref(false);
const pendingCreatedJob=ref<any>(null);
const pendingCreatedJobVisible=computed(()=>!!pendingCreatedJob.value?.id&&!!pending.value&&
  pendingCreatedJob.value.request_id===pending.value.requestId);
function viewPendingCreatedJob(){
  const job=pendingCreatedJob.value;
  if(!pendingCreatedJobVisible.value||!job?.id)return;
  void router.push(detailLocation(job));
}
const query=(name:string)=>typeof route.query[name]==='string'?String(route.query[name]):'';
const algorithmId=props.sourceAlgorithm||query('algorithm'),versionId=props.sourceVersion||query('version');
onBeforeUnmount(()=>{
  contractController?.abort();
  mutationController?.abort();
  window.clearTimeout(contractTimer);
  window.clearTimeout(resourceTimer);
  document.removeEventListener('visibilitychange', onResourceVisibility);
  controller.abort();
});
function readLegacyPending(){
  legacyPending.value=null;legacyCheck.value='idle';legacyJob.value=null;legacyMessage.value='';
  let raw:string|null=null;
  try{raw=sessionStorage.getItem(legacyPendingKey)}catch{
    journalError.value='无法读取历史转换回执记录，请先核对原操作。';return;
  }
  if(raw===null)return;
  try{
    const value=JSON.parse(raw) as Partial<PendingConversion>|null;
    if(!value?.requestId||value.payload?.request_id!==value.requestId||!value.payload.source_id)throw new Error();
    legacyPending.value={raw,requestId:String(value.requestId),payload:value.payload};
    journalError.value='检测到无法确认账号的旧转换回执，请先核对原操作。';
  }catch{
    legacyCheck.value='invalid';
    journalError.value='检测到损坏的历史转换回执，已保留原记录；请先到转换记录核对原操作。';
  }
}
type StoredPendingState={state:'absent'}|{state:'unreadable'}|{state:'corrupt'}|{state:'valid';value:PendingConversion};
function parsePendingRecord(raw:string):PendingConversion{
  const value=JSON.parse(raw) as PendingConversion|null;
  if(!value||typeof value!=='object'||!value.requestId||value.payload?.request_id!==value.requestId||
    !value.payload.source_id)throw new Error('pending identity invalid');
  const phase=value.phase===undefined?'legacy':value.phase;
  if(!['registering','registered','creating','legacy'].includes(String(phase)))throw new Error('pending phase invalid');
  return {...value,phase};
}
function readPersistedPendingState():StoredPendingState{
  let raw:string|null;
  try{raw=sessionStorage.getItem(pendingKey)}catch{return {state:'unreadable'}}
  if(raw===null)return {state:'absent'};
  try{return {state:'valid',value:parsePendingRecord(raw)}}
  catch{return {state:'corrupt'}}
}
function readPending():PendingConversion|null{
  try{
    if(!actorKey)throw new Error();
    readLegacyPending();
    const stored=readPersistedPendingState();
    if(stored.state==='absent')return null;
    if(stored.state==='unreadable')throw new Error();
    if(stored.state==='corrupt'){journalError.value='转换回执内容损坏，已保留原记录；请核对原操作。';return null}
    return stored.value;
  }catch{journalError.value='无法读取转换回执记录，请先核对原操作。';return null}
}
function samePending(left:PendingConversion|null,right:PendingConversion|null){
  return !!left&&!!right&&left.requestId===right.requestId&&
    JSON.stringify(left.payload)===JSON.stringify(right.payload);
}
function pendingCurrent(value:PendingConversion){
  const stored=readPersistedPendingState();
  return samePending(pending.value,value)&&stored.state==='valid'&&samePending(stored.value,value);
}
function receiptReplaced(value:PendingConversion){
  if(!samePending(pending.value,value))return true;
  const stored=readPersistedPendingState();
  return stored.state==='valid'&&!samePending(stored.value,value);
}
function savePending(body:ConversionJobRequest,phase:PendingConversion['phase']='registering'){
  const existing=readPersistedPendingState();
  if(existing.state!=='absent')
    throw new Error(existing.state==='valid'?'已存在待处理转换回执，不能覆盖':'现有转换回执无法读取或已损坏，禁止覆盖');
  const value:PendingConversion={requestId:String(body.request_id),payload:body,createdAt:Date.now(),phase};
  try{
    sessionStorage.setItem(pendingKey,JSON.stringify(value));
    const stored=readPersistedPendingState();
    if(stored.state!=='valid'||!samePending(stored.value,value))throw new Error('readback mismatch');
  }catch{throw new Error('无法保存原请求编号，本次未提交。')}
  pending.value=value;
}
function updatePendingPhase(value:PendingConversion,phase:PendingConversion['phase']){
  if(!pendingCurrent(value))return false;
  const next={...value,phase};
  try{
    sessionStorage.setItem(pendingKey,JSON.stringify(next));
    const stored=readPersistedPendingState();
    if(stored.state!=='valid'||!samePending(stored.value,next)||stored.value.phase!==phase)return false;
  }catch{return false}
  pending.value=next;return true;
}
function clearPending(expected?:PendingConversion|null){
  const target=expected??pending.value;
  if(!target)return false;
  if(!samePending(pending.value,target))return false;
  const stored=readPersistedPendingState();
  if(stored.state!=='valid'||!samePending(stored.value,target))return false;
  try{
    sessionStorage.removeItem(pendingKey);
    if(sessionStorage.getItem(pendingKey)!==null)return false;
  }catch{return false}
  const after=readPersistedPendingState();
  if(after.state!=='absent')return false;
  if(samePending(pending.value,target))pending.value=null;
  return true;
}
function responseStatus(cause:unknown){return Number((cause as {httpStatus?:number})?.httpStatus||0)}
function responseCode(cause:unknown){return String((cause as {code?:unknown})?.code||'')}
function isRejectedResponse(status:number){return [400,403,404,409,422].includes(status)}
function stableJson(value:unknown):string{
  if(Array.isArray(value))return `[${value.map(stableJson).join(',')}]`;
  if(value&&typeof value==='object'){
    const record=value as Record<string,unknown>;
    return `{${Object.keys(record).sort().map(key=>`${JSON.stringify(key)}:${stableJson(record[key])}`).join(',')}}`;
  }
  return JSON.stringify(value);
}
function legacyDigestFields(payload:ConversionJobRequest){
  const fields:Record<string,unknown>={source_id:payload.source_id,target:payload.target,
    resource_id:payload.resource_id,params:payload.params||{},dataset_id:payload.dataset_id||'default',
    calibration_split:payload.calibration_split||'train',
    calibration_count:payload.calibration_count??100};
  if(payload.sophon_quality_confirmation!==undefined&&payload.sophon_quality_confirmation!==null)
    fields.sophon_quality_confirmation=payload.sophon_quality_confirmation;
  return fields;
}
async function requestedIdentity(payload:ConversionJobRequest){
  const subtle=globalThis.crypto?.subtle;
  if(!subtle)return '';
  try{
    const digest=await subtle.digest('SHA-256',new TextEncoder().encode(stableJson(legacyDigestFields(payload))));
    return Array.from(new Uint8Array(digest),byte=>byte.toString(16).padStart(2,'0')).join('');
  }catch{return ''}
}
async function checkLegacyPending(){
  const legacy=legacyPending.value;
  if(!legacy||legacyCheck.value==='checking')return;
  legacyCheck.value='checking';legacyMessage.value='';legacyJob.value=null;
  try{
    const result=await findConversionByRequest(projectId,legacy.requestId,controller.signal);
    if(legacyPending.value?.raw!==legacy.raw)return;
    if(result.found&&result.job?.id){
      const job=result.job;
      if(job.project_id&&job.project_id!==projectId)throw new Error('历史转换任务项目身份不一致');
      if(job.request_id&&job.request_id!==legacy.requestId)throw new Error('历史转换任务请求身份不一致');
      if(job.source_id!==legacy.payload.source_id)throw new Error('历史转换任务来源与原回执不一致');
      if(job.target&&job.target!==legacy.payload.target)throw new Error('历史转换任务来源与原回执不一致');
      if(job.resource_id&&job.resource_id!==legacy.payload.resource_id)throw new Error('历史转换任务资源与原回执不一致');
      if(job.request_identity){
        const digest=await requestedIdentity(legacy.payload);
        if(!digest)throw new Error('当前环境无法核验原请求摘要，仅保留只读核对');
        if(job.request_identity!==digest)throw new Error('历史转换任务请求摘要与原回执不一致');
      }
      if(legacyPending.value?.raw!==legacy.raw)return;
      legacyJob.value=job;legacyCheck.value='found';
      if(journalError.value.includes('旧转换回执'))journalError.value='';
      legacyMessage.value='已核对到原转换任务，可查看原任务或清除已确认原任务的本地旧回执。';
    }else{
      legacyCheck.value='unresolved';
      legacyMessage.value='未确认原转换任务已创建；历史回执缺少正式申请人身份，不能自动清除、迁移或关闭，请继续保留并核对。';
    }
  }catch(cause){
    if(controller.signal.aborted)return;
    legacyCheck.value='unresolved';
    legacyMessage.value=`核对失败：${browseError(cause)}。原历史回执已保留。`;
  }
}
function clearLegacyAfterCreated(){
  const legacy=legacyPending.value;
  if(!legacy||legacyCheck.value!=='found'||!legacyJob.value?.id)return;
  try{
    if(sessionStorage.getItem(legacyPendingKey)!==legacy.raw)throw new Error();
    sessionStorage.removeItem(legacyPendingKey);
    if(sessionStorage.getItem(legacyPendingKey)!==null)throw new Error();
    legacyPending.value=null;legacyCheck.value='idle';legacyJob.value=null;
    if(journalError.value.includes('旧转换回执'))journalError.value='';
    legacyMessage.value='已清除已确认原任务的本地旧回执。';
  }catch{legacyMessage.value='旧回执未清除成功，请刷新后重新核对。'}
}
function viewLegacyJob(){
  const legacy=legacyPending.value,job=legacyJob.value;
  if(!legacy||!job?.id)return;
  void router.push(detailLocation(job));
}
async function verifySession(signal:AbortSignal){
  if(workspaceActorKey(await readWorkspaceSession(signal))!==actorKey||!actorKey)
    throw new Error('登录账号已变化，请刷新后重新进入转换工作台。');
}
const vendor=computed(()=>catalog.value?.vendors.find(row=>row.id===vendorId.value));
const template=computed(()=>catalog.value?.templates.find(row=>row.id===vendor.value?.template_id));
const target=computed(()=>targetId.value);
// The target format is chosen first; vendor/chip only apply to silicon formats.
// ONNX and Paddle Inference come from the built-in export environments.
const targetOptions=computed(()=>{
  const rows=[
    {value:'onnx',label:'ONNX（通用中间格式）'},
    {value:'paddle_inference',label:'Paddle Inference'},
    {value:'tensorrt',label:'TensorRT Engine'},
  ];
  for(const item of catalog.value?.templates||[]){
    if(!item.implemented||!item.adapter)continue;
    if(rows.some(row=>row.value===item.adapter))continue;
    rows.push({value:item.adapter,label:item.name});
  }
  return rows;
});
const source=computed(()=>sources.value.find(row=>row.id===sourceId.value)||
  (chosenSource.value?.id===sourceId.value?chosenSource.value:undefined));
const sourceOptions=computed(()=>chosenSource.value&&!sources.value.some(row=>row.id===chosenSource.value?.id)
  ?[chosenSource.value,...sources.value]:sources.value);
const blockedExpanded=ref(false);
const blockedLoaded=computed(()=>{
  const seen=new Set<string>();
  const rows:ConversionSource[]=[];
  for(const row of blockedSources.value){
    const key=String(row.id||'');
    if(!key||seen.has(key))continue;
    if(algorithmId&&row.algorithm_id!==algorithmId&&row.id!==requestedSource.value)continue;
    seen.add(key);rows.push(row);
  }
  const wanted=rows.find(row=>row.id===requestedSource.value);
  return wanted?[wanted,...rows.filter(row=>row!==wanted)]:rows;
});
const blockedForAlgorithm=computed(()=>blockedExpanded.value?blockedLoaded.value:blockedLoaded.value.slice(0,5));
const blockedRemaining=computed(()=>Math.max(0,blockedLoaded.value.length-5));
const sourceLoaded=ref(false),sourceLookupError=ref('');
const sourceError=computed(()=>reads.errors.sources||'');
const sourceErrorTitle=computed(()=>/超时/.test(sourceError.value)?'源模型读取超时':'源模型读取失败');
const sourceLoading=computed(()=>reads.busy.sources===true||(!sourceLoaded.value&&!sourceError.value));
const requestedSource=computed(()=>algorithmId&&versionId?`version::${algorithmId}::${versionId}`:query('source'));
const dialogProps=computed(()=>props.embedded?{
  modelValue:props.visible,title:'创建模型转换',class:'conversion-dialog',
  width:'min(960px, calc(100vw - 48px))',alignCenter:true,appendToBody:true,closeOnClickModal:false,
  closeOnPressEscape:!submitting.value,showClose:!submitting.value,
}:{class:'conversion-workspace'});
const catalogIncomplete=computed(()=>!!target.value&&requiresSilicon.value&&(!catalog.value?.vendors?.length||!catalog.value?.chips?.length));
const historicalSource=computed(()=>source.value?.source_origin==='changlian_pretrained');
const resource=computed(()=>resources.value.find(row=>row.id===resourceId.value));
const chip=computed(()=>catalog.value?.chips.find(row=>row.id===chipId.value));
// Only catalog-templated silicon formats need a vendor + chip + SDK resource.
const VENDOR_TARGETS=new Set(['rockchip','sophon','ascend','cambricon']);
const requiresSilicon=computed(()=>VENDOR_TARGETS.has(String(target.value||'')));
const chipCapability=computed(()=>chipId.value?catalog.value?.chip_capabilities?.[chipId.value]:undefined);
const advancedFields=computed(()=>template.value?.advanced_fields||[]);
const vendorOptions=computed(()=>{
  const adapter=String(target.value||'');
  return (catalog.value?.vendors||[]).filter(row=>{
    if(row.enabled===false)return false;
    const item=catalog.value?.templates.find(template=>template.id===row.template_id);
    return !adapter||item?.adapter===adapter;
  });
});
const chipOptions=computed(()=>{
  const rows=(catalog.value?.chips||[]).filter(row=>row.vendor_id===vendorId.value);
  if(target.value!=='cambricon')return rows;
  return rows.filter(row=>isMlu370ChipRow(row));
});
const resourceOptions=computed(()=>resources.value.filter(row=>target.value&&((row.targets||[]).includes(target.value)||String(row.kind||'')===target.value)));
const precisionOptions=computed(()=>{
  if(target.value==='sophon'&&resource.value){
    const allowed=contract.value?.allowed_precisions??chipCapability.value?.allowed_precisions??[];
    const proven=resourceChipPrecisions(resource.value)||[];
    return allowed.filter(value=>proven.includes(value));
  }
  return contract.value?.allowed_precisions?.length?contract.value.allowed_precisions:(chipCapability.value?.allowed_precisions||[]);
});
const cambriconChoices=computed(()=>{
  if(target.value!=='cambricon'||!catalog.value)return [];
  return catalog.value.chips.filter(candidate=>
    candidate.enabled!==false&&isMlu370ChipRow(candidate)&&
    vendorOptions.value.some(vendor=>vendor.id===candidate.vendor_id)).map(candidate=>{
    const available=catalog.value?.chip_capabilities?.[candidate.id]?.resources||[];
    const matches=resourceOptions.value.filter(row=>row.detection?.state==='available'&&row.status==='ready'&&
      available.some(evidence=>evidence.resource_id===row.id&&evidence.ready===true&&evidence.allowed_precisions?.includes('fp16')));
    return {chip:candidate,resources:matches};
  }).filter(item=>item.resources.length);
});
const cscCapability=computed(()=>contract.value?.csc_capabilities||(target.value?catalog.value?.csc_capabilities_by_target?.[target.value]:undefined));
function cambriconEffectiveSize(values:Record<string,unknown>|undefined){
  const params=values||{};
  const supported=new Set([640,800]);
  const found:number[]=[];
  const invalid=()=>({valid:false as const,extent:'',reason:'服务端返回的输入尺寸组合不一致或不受支持'});
  const parse=(value:unknown)=>typeInt(value);
  const hasSize=Object.prototype.hasOwnProperty.call(params,'input_size');
  const hasHeight=Object.prototype.hasOwnProperty.call(params,'input_height');
  const hasWidth=Object.prototype.hasOwnProperty.call(params,'input_width');
  if(hasSize){
    const raw=params.input_size;
    if(Array.isArray(raw)){
      if(raw.length!==2)return invalid();
      const [h,w]=raw.map(parse);
      if(h===null||w===null||h!==w||!supported.has(h))return invalid();
      found.push(h);
    }else{
      const size=parse(raw);
      if(size===null||!supported.has(size))return invalid();
      found.push(size);
    }
  }
  if(hasHeight||hasWidth){
    if(!hasHeight||!hasWidth)return invalid();
    const h=parse(params.input_height),w=parse(params.input_width);
    if(h===null||w===null||h!==w||!supported.has(h))return invalid();
    found.push(h);
  }
  const unique=[...new Set(found)];
  if(!unique.length)return {valid:false as const,extent:'',reason:'服务端未返回可核验的静态输入尺寸'};
  if(unique.length>1)return invalid();
  return {valid:true as const,extent:String(unique[0]),reason:''};
}
function typeInt(value:unknown){
  if(typeof value==='number'&&Number.isInteger(value))return value;
  if(typeof value==='string'&&/^\d+$/.test(value.trim()))return Number(value.trim());
  return null;
}
const cambriconResolved=computed(()=>cambriconEffectiveSize(contract.value?.params));
const cambriconResolvedInput=computed(()=>cambriconResolved.value.valid?cambriconResolved.value.extent:'');
const cambriconSizeConflict=computed(()=>{
  if(target.value!=='cambricon'||!contract.value?.ready)return '';
  const resolved=cambriconResolved.value;
  if(!resolved.valid)return resolved.reason;
  const selected=inputSizeEdited.value?inputSize.value.trim():'';
  if(selected&&resolved.extent!==selected)
    return `服务端实际生效尺寸为 ${resolved.extent} × ${resolved.extent}，与所选 ${selected} × ${selected} 不一致；请重新解析或重新选择。`;
  return '';
});
const contractPassed=computed(()=>!!contract.value?.ready&&!cambriconSizeConflict.value&&
  contractSignature.value===formSignature());
const inputSizeDisplay=computed(()=>{
  if(target.value!=='cambricon')return inputSize.value;
  if(inputSizeEdited.value)return inputSize.value.trim();
  return cambriconResolvedInput.value;
});
const inputSizeError=computed(()=>{
  const raw=inputSize.value.trim();
  if(!raw)return '';
  if(target.value==='cambricon')
    return ['640','800'].includes(raw)?'':'MLU370 仅支持 640 或 800 静态输入';
  const value=Number(raw);
  return Number.isInteger(value)&&value>=32&&value<=8192&&value%32===0?'':'输入尺寸必须为 32 的倍数，范围 32 到 8192；留空则按版本/ONNX 推断';
});
const formSignature=()=>JSON.stringify([sourceId.value,target.value,vendorId.value,chipId.value,resourceId.value,precisionEdited.value?precision.value:'',target.value==='cambricon'?(inputSizeEdited.value?inputSize.value.trim():''):inputSize.value.trim(),advanced.value]);
const canSubmit=computed(()=>contractPassed.value&&confirmed.value&&!submitting.value&&!resolving.value);
const SENSITIVE_FIELD=/token|secret|password|passwd|authorization|cookie|api[_-]?key|signature|credential|access_key|security-token|ossaccesskeyid/i;
function redactText(value:string){
  const text=value
    .replace(/(bearer\s+)[A-Za-z0-9._~+/=-]+/gi,'$1[已隐藏]')
    .replace(/((?:token|password|secret|api[_-]?key|authorization)\s*[:=]\s*)(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\s,;}]+)/gi,'$1[已隐藏]');
  if(/^https?:\/\//i.test(text)){
    try{
      const url=new URL(text);
      let changed=false;
      for(const key of [...url.searchParams.keys()]){
        if(SENSITIVE_FIELD.test(key)){url.searchParams.set(key,'[已隐藏]');changed=true}
      }
      return changed?url.toString():text;
    }catch{return text}
  }
  return text;
}
function safeParameter(value:unknown,key=''):unknown{
  if(key&&SENSITIVE_FIELD.test(key))return '[已隐藏]';
  if(value===null||value===undefined)return value;
  if(typeof value==='string')return redactText(value);
  if(Array.isArray(value))return value.map(item=>safeParameter(item));
  if(typeof value==='object'){
    const result:Record<string,unknown>={};
    for(const [child,item] of Object.entries(value as Record<string,unknown>))result[child]=safeParameter(item,child);
    return result;
  }
  return value;
}
function parameterText(value:unknown){
  if(value===undefined)return '未提供';
  if(value===null)return 'null';
  if(typeof value==='string')return value===''?'（空字符串）':value;
  if(typeof value==='boolean'||typeof value==='number')return String(value);
  try{return JSON.stringify(value)}catch{return String(value)}
}
function parameterFullText(value:unknown){
  if(value&&typeof value==='object'){try{return JSON.stringify(value,null,2)}catch{return parameterText(value)}}
  return parameterText(value);
}
const parameterEntries=computed(()=>Object.entries(contract.value?.params||{}).map(([key,value])=>{
  const safe=safeParameter(value,key);
  const full=parameterFullText(safe);
  const compact=parameterText(safe);
  const truncated=compact.length>400;
  return {key,full,truncated,summary:truncated?`${compact.slice(0,400)}…（已截断）`:compact,structured:!!safe&&typeof safe==='object'};
}));
const parameterExpanded=ref(false),expandedParameters=ref<Record<string,boolean>>({}),copiedParameter=ref(''),copyFailed=ref('');
const visibleParameters=computed(()=>parameterExpanded.value?parameterEntries.value:parameterEntries.value.slice(0,80));
const remainingParameters=computed(()=>Math.max(0,parameterEntries.value.length-80));
function resetParameterDisplay(){
  parameterExpanded.value=false;expandedParameters.value={};copiedParameter.value='';copyFailed.value='';
}
async function copyParameter(row:{key:string;full:string}){
  copiedParameter.value='';copyFailed.value='';
  try{
    await navigator.clipboard.writeText(row.full);
    copiedParameter.value=row.key;
  }catch{copyFailed.value=row.key}
}
const parameterSourceFacts=computed<[string,unknown][]>(()=>Object.entries(contract.value?.parameter_sources||{}));
const contractErrorFacts=computed(()=>contract.value?.errors||[]);
const resourceFacts=computed<[string,unknown][]>(()=>{
  if(!resource.value)return [];
  const values: [string,unknown][]=[
    ['资源名称',resource.value.name||resource.value.id],['资源类型',resource.value.kind],['执行模式',resource.value.mode],
    ['资源状态',resource.value.status],['SDK 检测状态',resource.value.detection?.state],['检测时间',resource.value.detection?.checked_at],
    ['检测说明',resource.value.detection?.reason||resource.value.detection?.error],['支持芯片',resourceTargetChips(resource.value).join(' / ')],
    ['支持精度',(resource.value.supported_precisions||[]).join(' / ')],
  ];
  if(resource.value.mode==='agent'&&chipId.value){
    values.push(['候选节点（目标芯片）',matchingAgentNodes(resource.value).map(node=>node.display_name||node.node_id).filter(Boolean).join(' / ')||'未提供节点级证据']);
    values.push(['调度方式','由平台调度候选节点，不承诺锁定单机']);
  }
  return values;
});
function sourceOptionLabel(row:ConversionSource){
  return [row.label||row.name||row.id,row.algorithm_name||row.algorithm_id,row.version_name||row.version_id,
    row.model_source_label,row.publication_status,row.artifact_status]
    .filter((value,index,parts)=>value&&parts.indexOf(value)===index).join(' · ');
}
function resourceOptionDetail(row:DeployResource){
  const blocked=resourceBlockReason(row);
  return [row.version,blocked||agentCandidateText(row)].filter(Boolean).join(' · ');
}
function chipIdentityCandidates(){
  return [...new Set([chipId.value,chip.value?.sdk_code,chip.value?.code].filter(Boolean).map(String))];
}
function resourceChipPrecisions(row:DeployResource){
  const matrix=row.chip_capabilities||row.precision_capabilities;
  const candidates=chipIdentityCandidates().map(code=>code.toLowerCase());
  const entry=Object.entries(matrix||{}).find(([code])=>candidates.includes(code.toLowerCase()))?.[1];
  return Array.isArray(entry)?entry:entry?.precisions;
}
function resourceTargetChips(row:DeployResource){
  const direct=(row.supported_chips||[]).map(String).filter(Boolean);
  if(direct.length)return direct;
  const remoteTools=row.remote_health?.tools;
  const detected=[...(row.detected_soc_versions||[]),...(remoteTools?.soc_versions||[]),...(row.remote_health?.soc_versions||[])]
    .map(String).filter(Boolean);
  return [...new Set(detected)];
}
function matchingAgentNodes(row:DeployResource){
  if(row.mode!=='agent'||!chipId.value||!Array.isArray(row.agent_nodes))return [];
  const candidates=chipIdentityCandidates();
  const selectedPrecision=String(precision.value||'').toLowerCase();
  return row.agent_nodes.filter(node=>{
    const chips=(node.supported_chips||[]).map(String);
    if(!chips.some(chip=>candidates.includes(chip)))return false;
    if(!selectedPrecision)return true;
    const matrix=node.chip_capabilities;
    if(matrix){
      const normalized=Object.fromEntries(Object.entries(matrix).map(([key,value])=>[String(key).toLowerCase(),value]));
      return candidates.some(code=>{
        const entry=normalized[String(code).toLowerCase()];
        const precisions=Array.isArray(entry)?entry:entry?.precisions||[];
        return precisions.map(value=>String(value).toLowerCase()).includes(selectedPrecision);
      });
    }
    // Legacy single-chip reports remain readable; a multi-chip summary list
    // is not enough to prove a particular chip/precision pair.
    return chips.length===1&&(node.supported_precisions||[]).map(value=>String(value).toLowerCase()).includes(selectedPrecision);
  });
}
function agentCandidateText(row:DeployResource){
  if(row.mode!=='agent'||!chipId.value||!Array.isArray(row.agent_nodes)||!row.agent_nodes.length)return '';
  const matches=matchingAgentNodes(row).map(node=>node.display_name||node.node_id).filter(Boolean);
  return matches.length?`候选节点：${matches.join('、')}（由平台调度，不锁定单机）`:'';
}
function resourceBlockReason(row:DeployResource){
  const detection=row.detection;
  const reason=detection?.reason||detection?.error||row.message||'';
  if(!detection){
    if(target.value==='sophon')return '尚未完成可核验的 SDK 检测';
    // Older/legacy fixtures omit the observation envelope. Keep their original
    // status gate; authoritative resolve/submit still checks current evidence.
    return row.status==='ready'?'':`当前资源状态：${row.status||'未提供'}${reason?` · ${reason}`:''}`;
  }
  const state=detection.state;
  if(state==='checking')return '正在检测，请稍后读取检测结果';
  if(state==='expired')return '检测证据已过期，请先在转换环境重新检测';
  if(state==='not_checked')return '尚未完成环境检测';
  if(state==='unavailable')return `工具不可用${reason?`：${reason}`:'，尚未确认可运行环境'}`;
  if(state==='failed')return `检测请求失败${reason?`：${reason}`:'，检测证据不完整'}`;
  if(state!=='available')return `检测状态待核验${state?`：${state}`:''}`;
  if(row.status!=='ready')return `状态与检测证据冲突，待核验${reason?`：${reason}`:''}`;
  if(!target.value)return '';
  if(!Array.isArray(row.targets)||!row.targets.includes(target.value))
    return `未声明支持目标格式 ${target.value}`;
  if(target.value==='sophon'&&chipId.value&&!resourceChipPrecisions(row)?.length)
    return '缺少所选芯片的有效 SDK 精度证据，请重新检测';
  if((target.value==='rockchip'||target.value==='cambricon'||target.value==='sophon')&&chipId.value){
    const evidence=chipCapability.value?.resources?.find(item=>item.resource_id===row.id);
    if(typeof evidence?.ready==='boolean'){
      if(!evidence.ready)return evidence.errors?.[0]||'该资源尚未确认所选芯片及精度';
      if(precision.value&&!evidence.allowed_precisions?.includes(precision.value.toLowerCase()))return '工具链未声明支持目标精度';
      return '';
    }
  }
  if(requiresSilicon.value&&chipId.value){
    const chips=resourceTargetChips(row);
    const candidates=chipIdentityCandidates().map(value=>value.toLowerCase());
    if(chips.length&&!chips.some(value=>candidates.includes(value.toLowerCase())))return '工具链未声明支持目标芯片';
    if(!chips.length)return '工具链未声明目标芯片，请核验后再选择';
    if(row.mode==='agent'){
      if(!Array.isArray(row.agent_nodes)||!row.agent_nodes.length)return '未提供节点级芯片候选证据，待核验';
      if(!matchingAgentNodes(row).length)return precision.value?'没有已授权在线节点同时声明支持目标芯片与精度':'没有已授权在线节点声明支持目标芯片';
    }else{
      const matrix=row.chip_capabilities||row.precision_capabilities;
      if(matrix){
        const values=resourceChipPrecisions(row)||[];
        if(!values.length)return '该芯片未上报逐芯片有效精度证据，待核验';
      }else if(chips.length>1)return '多芯片资源仅上报工具级精度，缺少逐芯片证据，待核验';
    }
  }
  if(requiresSilicon.value&&precision.value){
    const entry=chipId.value?resourceChipPrecisions(row):undefined;
    const explicit=row.supported_precisions||[];
    const reported=entry?entry
      :explicit.length?explicit:(row.kind==='ascend'?['fp16','fp32']:[]);
    const precisions=reported.map(value=>String(value).toLowerCase());
    if(!precisions.includes(String(precision.value).toLowerCase()))return '工具链未声明支持目标精度';
  }
  return '';
}
function resourceOptionLabel(row:DeployResource){
  return [row.name||row.id,resourceOptionDetail(row)].filter(Boolean).join(' · ');
}
function mlu370Family(value:unknown){
  const text=String(value||'').trim().toLowerCase().replace(/[\s_]+/g,'-');
  return ['mlu370','mlu370-s4','mlu370-s8','mlu370-x4','mlu370-x8'].includes(text)?'mlu370':'';
}
function isMlu370ChipRow(row:{name?:string;code?:string;sdk_code?:string;id?:string}){
  const code=mlu370Family(row.code)||mlu370Family(row.name);
  const sdk=mlu370Family(row.sdk_code)||(String(row.sdk_code||'').trim().toLowerCase()==='mtp_372'?'mlu370':'');
  return code==='mlu370'&&sdk==='mlu370';
}
function chipDisplayName(row:{id:string;name?:string;code?:string;sdk_code?:string;vendor_id?:string}){
  const name=String(row.name||row.code||row.id||'');
  if(/^[0-9a-f]{8}-[0-9a-f-]{20,}$/i.test(name)||/^[0-9a-f]{16,}$/i.test(name)){
    const code=String(row.code||row.sdk_code||'').trim();
    return code?`${code.toUpperCase()}`:name;
  }
  return name;
}
function chipOptionLabel(row:{id:string;name:string;code?:string;sdk_code?:string;vendor_id?:string;reason?:string}){
  const label=catalog.value?.chip_capabilities?.[row.id]?.status_label;
  const duplicate=(catalog.value?.chips||[]).some(other=>other.id!==row.id&&
    other.vendor_id===row.vendor_id&&String(other.name||'').trim()===String(row.name||'').trim());
  const model=chipDisplayName(row);
  const identity=duplicate?[model,String(row.code||row.sdk_code||row.id)].filter(Boolean).join(' · '):model;
  return [identity,label,row.reason].filter(Boolean).join(' · ');
}
function fact(value:unknown):string{
  if(value===null||value===undefined||value==='')return '未提供';
  if(Array.isArray(value)||typeof value==='object'){
    try{const text=JSON.stringify(value);return text.length>400?`${text.slice(0,400)}…`:text}catch{return String(value)}
  }
  return String(value);
}
function resetAdvanced(){
  const next:Record<string,string|number|boolean>={};
  for(const field of template.value?.advanced_fields||[])if(field.default!==undefined&&field.default!==null)next[field.key]=field.default;
  advanced.value=next;
}
function setAdvanced(key:string,value:string|number|boolean){advanced.value={...advanced.value,[key]:value};confirmed.value=false}
function toggleAdvanced(key:string,event:unknown){setAdvanced(key,event===true)}
function inputAdvanced(key:string,type:string,event:unknown){
  const text=String(event??'');
  setAdvanced(key,type==='number'?(text===''?'':Number(text)):text);
}
function chipPrecisionText(){
  const values=chipCapability.value?.allowed_precisions||[];
  return values.length?`SDK 可用精度：${values.map(value=>value.toUpperCase()).join(' / ')}`:'芯片能力尚未确认';
}
function params(){
  const values:Record<string,unknown>={};
  if(vendorId.value)values.local_vendor_id=vendorId.value;
  if(chipId.value)values.local_chip_id=chipId.value;
  if(precisionEdited.value&&precision.value)values.precision=precision.value;
  const size=inputSize.value.trim();
  if(size&&!inputSizeError.value&&(target.value!=='cambricon'||inputSizeEdited.value))values.input_size=Number(size);
  for(const [key,value] of Object.entries(advanced.value))if(value!==''&&value!==null&&value!==undefined)values[key]=value;
  return values;
}
function requiredReady(){return !!(sourceId.value&&resourceId.value&&target.value&&!inputSizeError.value&&(!requiresSilicon.value||(vendorId.value&&chipId.value)))}
function scheduleResolve(){
  window.clearTimeout(contractTimer);
  contractController?.abort();
  contractTicket++;
  resolving.value=false;
  contract.value=null;contractSignature.value='';contractError.value='';confirmed.value=false;
  if(!requiredReady())return;
  contractTimer=window.setTimeout(()=>void resolveNow(),300);
}
async function resolveNow(){
  if(!requiredReady())return;
  const signature=formSignature();
  contractController?.abort();
  const current=new AbortController();
  contractController=current;
  const ticket=++contractTicket;
  resolving.value=true;contractError.value='';confirmed.value=false;
  try{
    const result=await resolveConversion(projectId,{source_id:sourceId.value,target:target.value,resource_id:resourceId.value,params:params()},current.signal);
    if(current.signal.aborted||ticket!==contractTicket||signature!==formSignature())return;
    const sizeMismatch=target.value==='cambricon'&&result.ready
      ? (()=>{
          const resolvedSize=cambriconEffectiveSize(result.params);
          if(!resolvedSize.valid)return resolvedSize.reason;
          const selected=inputSizeEdited.value?inputSize.value.trim():'';
          return selected&&resolvedSize.extent!==selected?'size-mismatch':'';
        })()
      : '';
    contract.value=result;contractSignature.value=sizeMismatch?'':signature;resetParameterDisplay();
    const resolved=String(result.params?.precision||'');
    if(result.ready&&!precisionEdited.value&&resolved&&precisionOptions.value.includes(resolved))precision.value=resolved;
    if(result.ready&&target.value==='cambricon'&&!inputSizeEdited.value){
      const resolvedSize=Number(result.params?.input_size??result.params?.input_height??0);
      if([640,800].includes(resolvedSize)&&inputSize.value&&inputSize.value!==String(resolvedSize))inputSize.value='';
    }
  }catch(cause){
    if(current.signal.aborted||ticket!==contractTicket)return;
    contractError.value=browseError(cause);
  }finally{if(ticket===contractTicket)resolving.value=false}
}
function mutationSignal(){
  mutationController?.abort();
  mutationController=new AbortController();
  return mutationController.signal;
}
function detailContext(){
  const result:Record<string,string>={};
  const parent=typeof route.query.back==='string'&&route.query.back?route.query.back:'';
  if(parent)result.back=parent;
  else if(props.embedded)result.back=route.fullPath;
  if(typeof route.query.returnTo==='string'&&route.query.returnTo)result.returnTo=route.query.returnTo;
  return result;
}
function detailLocation(job:any){
  const trace=job?.source_trace&&typeof job.source_trace==='object'?job.source_trace:{};
  const algorithm=String(trace.algorithm_id||'').trim();
  const version=String(trace.version_id||'').trim();
  const sourceId=String(job?.source_id||'').trim();
  const catalog=sources.value.find(row=>
    (sourceId&&String(row.id||'')===sourceId)||
    (algorithm&&version&&String(row.algorithm_id||'')===algorithm&&String(row.version_id||'')===version));
  const trusted=catalog&&
    (!sourceId||String(catalog.id||'')===sourceId)&&
    (!algorithm||String(catalog.algorithm_id||'')===algorithm)&&
    (!version||String(catalog.version_id||'')===version);
  const algorithmName=trusted?String(catalog?.algorithm_name||'').trim():'';
  const versionName=trusted?String(catalog?.version_name||'').trim():'';
  return {name:'conversion-detail-native',params:{projectId,jobId:String(job?.id||'')},query:{
    ...detailContext(),
    ...(algorithm?{algorithm}:{}),
    ...(version?{version}:{}),
    ...(algorithmName?{algorithm_name:algorithmName}:{}),
    ...(versionName?{version_name:versionName}:{}),
  }};
}
function back(){if(props.embedded){emit('close');return}void router.push(algorithmId&&versionId?{name:'version-conversions',params:{projectId,algorithmId,versionId}}:{name:'algorithms',params:{projectId}})}
function validRecoveryJob(job:any,requestId:string,payload:ConversionJobRequest){
  if(!job||typeof job.id!=='string'||!job.id.trim())return false;
  if(job.project_id!==projectId)return false;
  if(job.request_id!==requestId)return false;
  if(job.source_id!==payload.source_id)return false;
  if(job.target!==undefined&&job.target!==payload.target)return false;
  if(job.resource_id!==undefined&&job.resource_id!==payload.resource_id)return false;
  if(job.requested_params!==undefined&&JSON.stringify(job.requested_params)!==JSON.stringify(payload.params||{}))return false;
  return true;
}
function validateRecoveryResponse(value:any,requestId:string,payload:ConversionJobRequest){
  if(!value||value.ok!==true||typeof value.found!=='boolean')throw new Error('转换请求核验响应格式无效');
  if(typeof value.pending!=='boolean')throw new Error('转换请求核验响应格式无效');
  if(value.closed!==undefined&&typeof value.closed!=='boolean')throw new Error('转换请求核验响应格式无效');
  if(value.closed===true&&(value.found!==false||value.pending!==false))throw new Error('转换请求关闭状态冲突');
  if(value.found&&value.pending)throw new Error('转换请求核验状态冲突');
  if(value.found&&!validRecoveryJob(value.job,requestId,payload))throw new Error('转换任务回执与原始申请身份不一致');
  if(!value.found&&value.job!==undefined&&value.job!==null)throw new Error('转换请求核验响应身份不一致');
  return value;
}
function anyMutationBusy(){return submitting.value||verifying.value||retrying.value||closing.value}
const EVIDENCE_CONFLICT_CODES=new Set([
  'CONVERSION_REQUEST_REGISTRATION_CORRUPT',
  'CONVERSION_REQUEST_EVIDENCE_CONFLICT',
  'CONVERSION_REQUEST_CLOSURE_CORRUPT',
  'CONVERSION_REQUEST_IDENTITY_CONFLICT',
]);
function handleCreatedOutcome(value:PendingConversion,job:any){
  const memorySame=samePending(pending.value,value);
  const cleared=pendingCurrent(value)?clearPending(value):false;
  if(cleared){pendingCreatedJob.value=null;return true}
  if(memorySame){
    pendingCreatedJob.value=job;
    error.value=`服务器已创建原转换任务 ${job.id}，但本地回执清理失败或本地状态无法确认；已保留原任务身份，不会重复创建，请核对本地回执。`;
    notice.value='';
  }else{
    notice.value='原转换任务已创建，但当前回执已变化；未覆盖或清除当前申请，请重新核对。';
    error.value='';
  }
  return false;
}
function handleClosedOutcome(value:PendingConversion){
  const memorySame=samePending(pending.value,value);
  const cleared=pendingCurrent(value)?clearPending(value):false;
  if(cleared){
    confirmed.value=false;pendingCreatedJob.value=null;
    notice.value='原申请已解除，请重新选择资源并确认参数。';error.value='';
    return true;
  }
  if(memorySame){
    error.value='服务器已解除原申请，但本地回执清理失败或本地状态无法确认；已保留原回执，请重新核对。';
    notice.value='';
  }else{
    notice.value='服务器状态已变化，但当前回执已被替换；未清除或覆盖当前申请。';
    error.value='';
  }
  return false;
}
async function ensureRegistered(value:PendingConversion,signal:AbortSignal){
  if(!value.phase||value.phase==='legacy'){
    notice.value='历史转换回执仅支持只读核对，不能补登记或重试创建。';
    return '';
  }
  if(value.phase==='registered'||value.phase==='creating')return 'already';
  if(value.phase!=='registering')return '';
  const registered=await registerConversionRequest(projectId,value.payload,signal);
  if(controller.signal.aborted)return '';
  await verifySession(signal);
  if(controller.signal.aborted)return '';
  if(!pendingCurrent(value)){notice.value='当前申请已变化，请重新核对待处理任务。';return ''}
  if(!updatePendingPhase(value,'registered'))throw new Error('转换申请登记已完成，但本地回执更新失败，请核对原申请。');
  if(registered.request_identity&&value.payload.request_id!==value.requestId)throw new Error('转换申请登记身份不一致');
  return 'registered';
}
async function closePending(){
  const value=pending.value;
  if(!value||anyMutationBusy())return '';
  if(!value.phase||!['registered','creating'].includes(value.phase)){
    error.value='当前申请尚未完成登记或属于历史回执，只允许只读核验，不能解除。';
    return '';
  }
  closing.value=true;error.value='';notice.value='';
  try{
    const signal=mutationSignal();
    await verifySession(signal);
    if(!pendingCurrent(value)){notice.value='当前申请已变化，请重新核对待处理任务。';return ''}
    const result=await closeConversionRequest(projectId,value.requestId,value.payload,signal);
    if(controller.signal.aborted)return '';
    if(receiptReplaced(value)){notice.value='当前申请已变化，请重新核对待处理任务。';return ''}
    if(result.state==='closed'&&result.closed===true){
      return handleClosedOutcome(value)?'closed':'cleanup_failed';
    }
    if(result.state==='created'&&result.job?.id){
      if(!validRecoveryJob(result.job,value.requestId,value.payload))throw new Error('原转换任务身份与申请不一致');
      await verifySession(signal);
      if(controller.signal.aborted)return '';
      if(receiptReplaced(value)){notice.value='当前申请已变化，请重新核对待处理任务。';return ''}
      if(handleCreatedOutcome(value,result.job)){
        await router.push(detailLocation(result.job));
        return 'created';
      }
      return 'cleanup_failed';
    }
    throw new Error('转换申请关闭响应身份不完整');
  }catch(cause){
    if(!controller.signal.aborted)error.value=`解除原申请未完成：${browseError(cause)}。原申请已保留。`;
    return '';
  }finally{closing.value=false}
}
async function resolveRejectedCreate(value:PendingConversion,cause:unknown){
  const status=responseStatus(cause),code=responseCode(cause);
  if(code==='CONVERSION_CREATE_IN_PROGRESS'){
    notice.value='相同转换请求正在创建：请按原请求 ID 核验结果，不要换用新的请求 ID 重复提交。';
    return;
  }
  if(EVIDENCE_CONFLICT_CODES.has(code)){
    error.value=`转换申请证据待核对：${browseError(cause)}。已保留原申请与证据，不会自动解除或重建。`;
    notice.value='';
    return;
  }
  if(code==='CONVERSION_REQUEST_CLOSED'){
    handleClosedOutcome(value);
    return;
  }
  if(status===401||!isRejectedResponse(status)){
    notice.value='转换创建结果待核验：未收到有效回执，原请求 ID 已保留；请先核验，不要重复创建。';
    return;
  }
  // A definitive first-attempt rejection is resolved through the formal close
  // contract; it never clears the receipt without server-side confirmation.
  error.value=`转换任务未受理：${browseError(cause)}`;
  try{
    const signal=mutationController?.signal||new AbortController().signal;
    if(!pendingCurrent(value))return;
    const result=await closeConversionRequest(projectId,value.requestId,value.payload,signal);
    if(controller.signal.aborted||receiptReplaced(value))return;
    if(result.state==='closed'){
      handleClosedOutcome(value);
    }else if(result.state==='created'&&result.job?.id){
      if(!validRecoveryJob(result.job,value.requestId,value.payload))throw new Error('原转换任务身份与申请不一致');
      if(handleCreatedOutcome(value,result.job))await router.push(detailLocation(result.job));
    }
  }catch(closeCause){
    if(!controller.signal.aborted)notice.value=`原申请尚未解除：${browseError(closeCause)}。请保留原请求并核对或手动解除。`;
  }
}
async function verifyPending(){
  const value=pending.value;
  if(!value||anyMutationBusy())return;
  verifying.value=true;error.value='';notice.value='';
  try{
    const signal=mutationSignal();
    await verifySession(signal);
    if(!pendingCurrent(value)){notice.value='当前申请已变化，请重新核对待处理任务。';return}
    if(value.phase==='registering'){
      const outcome=await ensureRegistered(value,signal);
      if(!controller.signal.aborted&&outcome)notice.value='转换申请身份已登记；请按原请求核验或安全重试。';
      return;
    }
    const result=validateRecoveryResponse(
      await findConversionByRequest(projectId,value.requestId,signal),value.requestId,value.payload);
    if(controller.signal.aborted)return;
    if(receiptReplaced(value)){notice.value='当前申请已变化，请重新核对待处理任务。';return}
    if(result.found){
      await verifySession(signal);
      if(controller.signal.aborted)return;
      if(receiptReplaced(value)){notice.value='当前申请已变化，请重新核对待处理任务。';return}
      if(handleCreatedOutcome(value,result.job))await router.push(detailLocation(result.job));
      return;
    }
    if(result.closed===true){
      handleClosedOutcome(value);
      return;
    }
    notice.value=result.pending?'服务器正在准备该转换请求，请稍后继续核验。':'尚未查到原转换请求；可保留原请求 ID 继续核验，或按原请求安全重试。';
  }catch(cause){
    if(!controller.signal.aborted)notice.value=`核验失败：${browseError(cause)}。原请求可能仍在执行，不要使用新的请求 ID。`;
  }finally{verifying.value=false}
}
async function retryPending(){
  const value=pending.value;
  if(!value||anyMutationBusy())return;
  if(!value.phase||value.phase==='legacy'){
    error.value='历史转换回执缺少正式申请人身份，只允许只读核对，不能重试创建。';
    return;
  }
  retrying.value=true;error.value='';notice.value='';
  try{
    const signal=mutationSignal();
    await verifySession(signal);
    if(controller.signal.aborted)return;
    if(!pendingCurrent(value)){notice.value='当前申请已变化，请重新核对待处理任务。';return}
    const registration=await ensureRegistered(value,signal);
    if(!registration||controller.signal.aborted)return;
    if(!pendingCurrent(value)){notice.value='当前申请已变化，请重新核对待处理任务。';return}
    const job=await createConversionJob(projectId,value.payload,signal);
    if(controller.signal.aborted)return;
    if(receiptReplaced(value)){notice.value='当前申请已变化，请重新核对待处理任务。';return}
    try{await verifySession(signal);}catch(cause){
      if(controller.signal.aborted)return;
      error.value=`${browseError(cause)}。已收到原任务回执，请重新登录后从转换记录核对原任务。`;
      return;
    }
    if(controller.signal.aborted)return;
    if(receiptReplaced(value)){notice.value='当前申请已变化，请重新核对待处理任务。';return}
    if(handleCreatedOutcome(value,job))await router.push(detailLocation(job));
  }catch(cause){
    if(controller.signal.aborted)return;
    const code=responseCode(cause);
    if(EVIDENCE_CONFLICT_CODES.has(code)){
      error.value=`转换申请证据待核对：${browseError(cause)}。已保留原申请与证据，不会自动解除或重建。`;
      notice.value='';
      return;
    }
    if(code==='CONVERSION_REQUEST_CLOSED'){
      handleClosedOutcome(value);
      return;
    }
    notice.value=`原请求仍未确认：${browseError(cause)}。已保留原请求 ID。`;
  }finally{retrying.value=false}
}
async function submit(){
  if(journalError.value||pending.value||!canSubmit.value||anyMutationBusy())return;
  const signature=formSignature();
  const body:ConversionJobRequest={source_id:sourceId.value,target:target.value,resource_id:resourceId.value,
    params:params(),dataset_id:'default',calibration_split:'train',calibration_count:100,request_id:newConversionRequestId()};
  error.value='';notice.value='';
  submitting.value=true;
  let saved:PendingConversion|null=null;
  try{
    const signal=mutationSignal();
    await verifySession(signal);
    if(signature!==formSignature()||!confirmed.value)throw new Error('配置已变化，请重新核对并确认。');
    savePending(body,'registering');
    saved={...pending.value!};
    if(!saved)throw new Error('无法保存原请求编号，本次未提交。');
    await registerConversionRequest(projectId,body,signal);
    if(controller.signal.aborted)return;
    await verifySession(signal);
    if(controller.signal.aborted)return;
    if(!pendingCurrent(saved)){notice.value='当前申请已变化，请重新核对待处理任务。';return}
    if(signature!==formSignature()||!confirmed.value||JSON.stringify(saved.payload)!==JSON.stringify(body))
      throw new Error('配置或确认状态已变化，本次未创建；原申请身份已登记，请核对原申请。');
    if(!updatePendingPhase(saved,'registered'))throw new Error('转换申请登记已完成，但本地回执更新失败，请核对原申请。');
    const creating={...saved,phase:'creating' as const};
    if(!updatePendingPhase(saved,'creating'))throw new Error('转换申请状态更新失败，请核对原申请。');
    const job=await createConversionJob(projectId,body,signal);
    if(controller.signal.aborted)return;
    if(receiptReplaced(creating)){notice.value='当前申请已变化，请重新核对待处理任务。';return}
    try{await verifySession(signal);}catch(cause){
      if(controller.signal.aborted)return;
      error.value=`${browseError(cause)}。已收到原任务回执，请重新登录后从转换记录核对原任务。`;
      return;
    }
    if(controller.signal.aborted)return;
    if(receiptReplaced(creating)){notice.value='当前申请已变化，请重新核对待处理任务。';return}
    if(handleCreatedOutcome(creating,job))await router.push(detailLocation(job));
  }catch(cause){
    if(controller.signal.aborted)return;
    const currentPending=pending.value as PendingConversion|null;
    if(!currentPending||!saved||!pendingCurrent(saved)){
      error.value=browseError(cause);
      return;
    }
    if(saved.phase==='registering'&&currentPending.phase==='registering'){
      error.value=`转换申请登记未确认：${browseError(cause)}。已保留原申请阶段，不会继续创建；请核验申请身份。`;
      return;
    }
    if(currentPending.phase==='registered'&&!isRejectedResponse(responseStatus(cause))){
      error.value=`转换申请已登记但本次未创建：${browseError(cause)}。原申请已保留，可核验后安全重试或解除。`;
      return;
    }
    await resolveRejectedCreate(currentPending,cause);
  }finally{submitting.value=false}
}
function readCatalog(){
  return reads.run('catalog',loadConversionCatalog,value=>{catalog.value=value},
    {projectId,group:'conversion-catalog',identity:'catalog',ttlMs:30_000});
}
async function readResources(){
  window.clearTimeout(resourceTimer);
  if(reads.busy.resources||controller.signal.aborted)return;
  await reads.run('resources',loadConversionResources,value=>{resources.value=value},
    {projectId,group:'conversion-resources',identity:'available',ttlMs:30_000,showCached:resources.value.length===0});
  if(!controller.signal.aborted && !document.hidden)
    resourceTimer=window.setTimeout(readResources,15_000);
}
function onResourceVisibility(){
  if(document.hidden)window.clearTimeout(resourceTimer);
  else void readResources();
}
onMounted(()=>{
  document.addEventListener('visibilitychange',onResourceVisibility);
  browseSources.value=!requestedSource.value;
  void readCatalog();
  void readResources();
  void readSources();
});
let sourceReadTicket=0;
async function readSources(offset=0){
  const ticket=++sourceReadTicket;
  const wanted=browseSources.value?'':requestedSource.value;
  const query=searchQuerySnapshot();
  await reads.run('sources',signal=>loadConversionSources(projectId,signal,wanted
    ?{sourceId:wanted}:{search:searchQuerySnapshot(),offset}),value=>{
    if(ticket!==sourceReadTicket||query!==searchQuerySnapshot()||offset>0&&ticket!==sourceReadTicket)return;
    sources.value=offset?[...sources.value,...value.items]:value.items;
    blockedSources.value=offset?[...blockedSources.value,...value.blocked]:value.blocked;
    nextSourceOffset.value=value.nextOffset;
    sourceLoaded.value=true;
    if(!offset)blockedExpanded.value=false;
    if(wanted)chooseLoadedSource();
    else if(!requestedSource.value&&!sourceId.value&&!sourceSearch.value)selectSource(value.items[0]?.id||'');
  });
}
function searchQuerySnapshot(){return browseSources.value?sourceSearch.value:'';}
function selectSource(id:string){
  const row=sources.value.find(item=>item.id===id);
  if(row)chosenSource.value=row;
  sourceId.value=id;
  if(id)sourceLookupError.value='';
}
function searchSources(query:string){
  sourceSearch.value=query;
  nextSourceOffset.value=null;
  blockedSources.value=[];sources.value=[];blockedExpanded.value=false;sourceReadTicket++;
  void readSources();
}
function openSourceBrowser(){
  if(browseSources.value)return;
  browseSources.value=true;
  nextSourceOffset.value=null;
  blockedSources.value=[];sources.value=[];blockedExpanded.value=false;sourceReadTicket++;
  void readSources();
}
function chooseLoadedSource(){
  sourceLookupError.value='';
  const wanted=requestedSource.value;
  if(wanted&&sources.value.some(row=>row.id===wanted)){selectSource(wanted);return}
  if(wanted){
    sourceId.value='';
    const blocked=blockedSources.value.find(row=>row.id===wanted);
    sourceLookupError.value=blocked
      ? `${blocked.blocked_message||'该源模型当前不可转换'}${blocked.blocked_action?`；${blocked.blocked_action}`:''}`
      : '指定的源模型版本没有可转换的模型文件，请选择其他源模型，或回到算法库检查该版本产物。';
    return;
  }
}
async function retrySources(){
  if(reads.busy.sources)return;
  sourceLookupError.value='';
  await readSources();
}
watch(targetId,()=>{vendorId.value='';chipId.value='';resourceId.value='';precision.value='';precisionEdited.value=false;inputSize.value='';inputSizeEdited.value=false;advanced.value={};confirmed.value=false});
watch(vendorId,()=>{chipId.value='';precision.value='';precisionEdited.value=false;confirmed.value=false;resetAdvanced()});
watch(chipId,()=>{precision.value='';precisionEdited.value=false;confirmed.value=false});
watch(sourceId,()=>{precision.value='';precisionEdited.value=false;inputSize.value='';inputSizeEdited.value=false;confirmed.value=false;contract.value=null;resetParameterDisplay()});
watch(()=>pending.value?.requestId??'',id=>{if(pendingCreatedJob.value&&(!id||pendingCreatedJob.value.request_id!==id))pendingCreatedJob.value=null});
watch([cambriconChoices,vendorId,chipId,resourceId],()=>{
  if(cambriconChoices.value.length!==1)return;
  const [recommendation]=cambriconChoices.value;
  if(!vendorId.value){vendorId.value=recommendation.chip.vendor_id;return}
  if(vendorId.value!==recommendation.chip.vendor_id)return;
  if(!chipId.value){chipId.value=recommendation.chip.id;return}
  if(chipId.value!==recommendation.chip.id)return;
  precision.value='fp16';
  if(!resourceId.value&&recommendation.resources.length===1)resourceId.value=recommendation.resources[0].id;
},{flush:'post'});
watch(resourceId,(next,previous)=>{if(next&&next!==previous){precision.value='';precisionEdited.value=false;confirmed.value=false}});
watch([resourceId,resourceOptions,chipId,precision,targetId],()=>{
  if(!resourceId.value)return;
  const row=resourceOptions.value.find(item=>item.id===resourceId.value);
  if(!row||resourceBlockReason(row))resourceId.value='';
});
watch(()=>[sourceId.value,precision.value,inputSize.value,resourceId.value].join('\0'),()=>{confirmed.value=false});
watch(formSignature,scheduleResolve);
</script>
<template>
 <component :is="embedded?ElDialog:'section'" v-bind="dialogProps" @close="embedded&&visible&&emit('close')">
  <template v-if="embedded" #header="{titleId}">
   <div class="conversion-title">
    <span class="conversion-icon"><el-icon><Connection/></el-icon></span>
    <div><h2 :id="titleId">创建模型转换</h2><p v-if="source?.algorithm_name||source?.version_name">{{ [source.algorithm_name,source.version_name].filter(Boolean).join(' · ') }}</p></div>
   </div>
  </template>
  <div class="conversion-body">
   <section v-if="pending" class="conversion-pending" aria-label="转换提交待核验">
    <h3>转换提交待核验</h3>
    <p role="status">{{ notice || (pending.phase==='registering' ? '转换申请身份尚未完成登记，请核验后继续。' : pending.phase==='registered' ? '转换申请已登记，尚未确认创建结果，请核验或按原请求安全重试。' : '转换请求尚未确认，请核验原请求。') }}</p>
    <details><summary>原请求编号</summary><span>{{ pending.requestId }}</span> · {{ new Date(pending.createdAt).toLocaleString() }} · 阶段：{{ pending.phase==='registering'?'登记待确认':pending.phase==='registered'?'已登记待创建':pending.phase==='creating'?'创建结果未知':'历史回执只读核对' }}</details>
    <div class="pending-actions">
     <el-button size="small" :loading="verifying" :disabled="anyMutationBusy()&&!verifying" @click="verifyPending">{{ pending.phase==='registering'?'核验申请身份':'核验原请求' }}</el-button>
     <el-button v-if="pending.phase!=='legacy'" size="small" :loading="retrying" :disabled="anyMutationBusy()&&!retrying" @click="retryPending">按原请求安全重试</el-button>
     <el-button v-if="pending.phase&&!['legacy','registering'].includes(pending.phase)" size="small" type="warning" plain :loading="closing" :disabled="anyMutationBusy()&&!closing" @click="closePending">解除原申请</el-button>
     <el-button v-if="pendingCreatedJobVisible" size="small" type="primary" plain @click="viewPendingCreatedJob">查看已创建任务</el-button>
    </div>
   </section>
   <el-alert v-if="journalError" :title="journalError" type="warning" :closable="false"/>
   <section v-if="legacyPending&&legacyCheck!=='invalid'" class="conversion-pending" aria-label="历史转换回执核对">
    <h3>历史转换回执核对</h3>
    <p role="status">{{ legacyMessage || '检测到旧版本转换回执；旧回执不含账号身份，只允许以服务端正式记录核对原任务。' }}</p>
    <details><summary>历史原请求编号</summary><span>{{ legacyPending.requestId }}</span></details>
    <div class="pending-actions">
     <el-button size="small" :loading="legacyCheck==='checking'" @click="checkLegacyPending">核对历史回执</el-button>
     <el-button v-if="legacyCheck==='found'&&legacyJob?.id" size="small" type="primary" plain @click="viewLegacyJob">查看原任务</el-button>
     <el-button v-if="legacyCheck==='found'&&legacyJob?.id" size="small" @click="clearLegacyAfterCreated">清除已确认原任务的本地旧回执</el-button>
    </div>
   </section>
    <el-alert v-if="error" :title="error" type="error" :closable="false"/>
    <el-alert v-if="notice&&!pending" :title="notice" type="info" :closable="false"/>
    <el-alert v-for="area in (['catalog','resources'] as const)" v-show="reads.errors[area]" :key="area"
      :title="reads.errors[area]" type="error" :closable="false">
      <el-button size="small" :loading="reads.busy[area]" @click="area==='catalog'?readCatalog():readResources()">重新读取</el-button>
    </el-alert>
   <el-alert v-if="catalogIncomplete" title="当前缺少可用的厂商或芯片配置" type="warning" :closable="false">
    请在模型转换环境中配置厂商、芯片与 SDK。
   </el-alert>
   <div class="conversion-columns">
    <div class="conversion-fields">
     <section aria-label="源模型">
      <h3><el-icon><Document/></el-icon>源模型</h3>
      <el-alert v-if="sourceLookupError" class="conversion-source-lookup-error" :title="sourceLookupError" type="error" :closable="false" show-icon/>
      <div v-if="sourceLoading&&!sourceLoaded" class="conversion-source-loading" role="status">
       <el-skeleton :rows="1" animated/>
       <span>正在读取源模型…</span>
      </div>
      <div v-else-if="sourceError" class="conversion-source-read-error" role="alert">
       <div><strong>{{ sourceErrorTitle }}</strong><p>{{ sourceError }}</p></div>
       <el-button :loading="reads.busy.sources" @click="retrySources">重新读取</el-button>
      </div>
      <p v-else-if="sourceLoaded&&!sourceError&&!requestedSource&&!sourceSearch&&!sourceOptions.length" class="conversion-source-empty" role="status">当前项目没有可转换的源模型。</p>
      <label v-if="sourceLoaded&&(sourceOptions.length||browseSources)" class="source-field">
       <span class="sr-only">源模型</span>
       <el-select :model-value="sourceId" filterable :remote="browseSources" :remote-method="browseSources?searchSources:undefined"
         :loading="reads.busy.sources" :no-data-text="sourceSearch?'没有匹配的源模型':'当前项目没有可转换的源模型'"
         aria-label="源模型" placeholder="搜索模型或版本" fit-input-width popper-class="conversion-options" @change="selectSource">
        <el-option v-for="row in sourceOptions" :key="row.id" :label="sourceOptionLabel(row)" :value="row.id">
         <div class="conversion-option" :title="sourceOptionLabel(row)">
          <strong>{{ row.label||row.name||row.id }}</strong>
          <span>{{ [row.algorithm_name||row.algorithm_id,row.version_name||row.version_id].filter(Boolean).join(' · ') }}</span>
         </div>
        </el-option>
       </el-select>
      </label>
      <el-button v-if="!browseSources&&sourceLoaded" size="small" @click="openSourceBrowser">选择其他源模型</el-button>
      <el-button v-if="nextSourceOffset!==null" size="small" :loading="reads.busy.sources"
        @click="readSources(nextSourceOffset)">加载更多源模型</el-button>
      <div v-if="blockedForAlgorithm.length" class="conversion-blocked" role="status">
       <strong>部分版本暂不可转换</strong>
       <p v-for="row in blockedForAlgorithm" :key="row.id" :data-blocked-source="row.id" :data-requested="row.id===requestedSource?'true':undefined">
        {{ row.algorithm_name||row.algorithm_id }} / {{ row.version_name||row.version_id }}：{{ row.blocked_message }}<template v-if="row.blocked_action">（{{ row.blocked_action }}）</template>
       </p>
       <div v-if="blockedLoaded.length>5" class="pending-actions">
        <span>当前已加载 {{ blockedLoaded.length }} 项<template v-if="nextSourceOffset!==null">，还有更多未加载</template></span>
        <el-button size="small" link type="primary" @click="blockedExpanded=!blockedExpanded">{{ blockedExpanded?'收起':`展开其余 ${blockedRemaining} 项` }}</el-button>
       </div>
      </div>
      <p v-if="source" class="conversion-source-facts">
        <span>模型来源：{{ source.model_source_label || (source.source_origin === 'changlian_pretrained' ? '新畅联导入' : '本平台训练') }}</span>
        <span>外部发布：{{ source.publication_status || '未发布' }}</span>
        <span>完整性：{{ source.artifact_status || '待核验' }}</span>
        <span :class="source.qualification_status === 'ready' ? 'ok' : 'warn'">转换资格：{{ source.qualification_status === 'ready' ? '可转换' : '待核验' }}</span>
      </p>
      <p v-if="historicalSource" class="conversion-muted">使用新畅联历史 PT 权重及其类别与精度记录。</p>
     </section>
     <section aria-label="输出配置">
      <h3><el-icon><Setting/></el-icon>输出配置</h3>
      <div v-if="target==='cambricon'" class="magicmind-profile">
       <strong>MLU370 离线编译</strong>
       <span>MLU370 系列 · mtp_372 · 640 / 800 静态输入 · 批量 1</span>
       <span>FP16 编译 · FP16 输入与输出 · 生成 .magicmind</span>
       <small>产物可归档下载，板端推理与正式交付仍需验证。</small>
       <router-link v-if="!cambriconChoices.length" :to="{name:'conversion-environment',params:{projectId}}">
        查看转换资源与重新检测
       </router-link>
      </div>
      <div class="form-grid" :class="{'magicmind-fields':target==='cambricon'}">
       <label>目标格式
        <el-select v-model="targetId" aria-label="目标格式" popper-class="conversion-options">
         <el-option v-for="row in targetOptions" :key="row.value" :label="row.label" :value="row.value"/>
        </el-select>
       </label>
       <label v-if="requiresSilicon">厂商
        <el-select v-model="vendorId" aria-label="目标厂商" placeholder="选择厂商" popper-class="conversion-options">
         <el-option v-for="row in vendorOptions" :key="row.id" :label="row.name" :value="row.id" :disabled="!catalog?.templates.find(item=>item.id===row.template_id)?.implemented"/>
        </el-select>
        <small v-if="target==='cambricon'&&!vendorOptions.length">请先在「厂商与芯片字典」登记寒武纪及 MLU370。</small>
       </label>
       <label v-if="requiresSilicon">芯片
        <el-select v-model="chipId" filterable :disabled="!vendorId" aria-label="目标芯片" placeholder="搜索芯片" popper-class="conversion-options">
         <el-option v-for="row in chipOptions" :key="row.id" :label="chipOptionLabel(row)" :value="row.id" :disabled="row.enabled===false"/>
        </el-select>
        <small v-if="chipCapability">{{ chipPrecisionText() }}</small>
       </label>
       <label>转换环境
        <el-select v-model="resourceId" filterable :disabled="!target" aria-label="转换资源" placeholder="搜索转换环境" popper-class="conversion-options">
          <el-option v-for="row in resourceOptions" :key="row.id" :label="resourceOptionLabel(row)" :value="row.id" :disabled="!!resourceBlockReason(row)">
          <div class="conversion-option resource-option" :title="resourceOptionLabel(row)">
           <strong>{{row.name||row.id}}</strong>
           <span v-if="resourceOptionDetail(row)">{{resourceOptionDetail(row)}}</span>
          </div>
         </el-option>
        </el-select>
        <small v-if="!resourceOptions.length&&target">暂无匹配环境。<router-link :to="{name:'conversion-environment',params:{projectId}}">管理转换环境</router-link></small>
       </label>
       <label>精度
        <el-select v-model="precision" :disabled="!precisionOptions.length||target==='cambricon'" :placeholder="target==='cambricon'?'FP16（固定）':'自动推荐'" aria-label="转换精度" @change="precisionEdited=true" popper-class="conversion-options">
         <el-option v-for="value in precisionOptions" :key="value" :label="value.toUpperCase()" :value="value"/>
        </el-select>
       </label>
       <label v-if="target==='cambricon'">输入尺寸
        <el-select :model-value="inputSizeDisplay" placeholder="待解析" aria-label="输入尺寸" popper-class="conversion-options"
          @change="(value:unknown)=>{inputSize=String(value);inputSizeEdited=true;confirmed=false}">
         <el-option value="640" label="640 × 640"/>
         <el-option value="800" label="800 × 800"/>
        </el-select>
        <small v-if="inputSizeError" class="conversion-error" role="alert">{{ inputSizeError }}</small>
        <small v-else>FP16 / HALF 固定；输入尺寸随冻结来源继承，可手动改选 640 或 800 后重新检查。</small>
       </label>
      </div>
     </section>
     <details v-if="target!=='cambricon'" class="conversion-disclosure">
      <summary>高级参数</summary>
      <div class="form-grid">
       <label>输入尺寸
        <el-input v-model="inputSize" inputmode="numeric" placeholder="自动推断" aria-label="输入尺寸" :aria-invalid="!!inputSizeError"/>
        <small v-if="inputSizeError" class="conversion-error" role="alert">{{ inputSizeError }}</small>
       </label>
       <label v-for="field in advancedFields" :key="field.key">
        {{ field.label }}
        <el-checkbox v-if="field.type==='checkbox'" :model-value="advanced[field.key]===true" :disabled="field.locked" @change="toggleAdvanced(field.key,$event)">{{ field.locked?'模板锁定':'启用' }}</el-checkbox>
        <el-input v-else :model-value="String(advanced[field.key]??'')" :disabled="field.locked" @update:model-value="inputAdvanced(field.key,field.type,$event)"/>
       </label>
      </div>
     </details>
    </div>
    <aside class="conversion-review" aria-label="配置检查">
     <h3><el-icon><CircleCheck/></el-icon>配置检查</h3>
     <div v-if="source" class="conversion-source">
      <strong>{{ source.label||source.name||source.id }}</strong>
      <span v-if="source.version_name||source.version_id">{{ source.version_name||source.version_id }}</span>
      <small v-if="source.framework||source.size_mb!=null">{{ [source.framework,source.size_mb!=null?source.size_mb+' MB':null].filter(Boolean).join(' · ') }}</small>
     </div>
     <p v-if="resolving" class="check-status" role="status">正在检查配置…</p>
     <p v-else-if="!requiredReady()" class="check-status">完成必填配置后自动检查。</p>
     <p v-else-if="contractPassed" class="check-status success" role="status"><el-icon><CircleCheck/></el-icon>配置通过</p>
     <dl v-if="contractPassed&&(contract?.params?.precision||contract?.params?.input_width)" class="conversion-effective" aria-label="本次生效参数">
      <div v-if="contract?.params?.precision"><dt>生效精度</dt><dd>{{ String(contract.params.precision).toUpperCase() }}</dd></div>
      <div v-if="contract?.params?.input_width"><dt>输入尺寸</dt><dd>{{ contract.params.input_width }}<template v-if="contract?.params?.input_height"> × {{ contract.params.input_height }}</template></dd></div>
     </dl>
     <p v-if="contractError||(contract&&!contract.ready)||cambriconSizeConflict" class="check-status conversion-error" role="alert">{{ contractError||cambriconSizeConflict||'配置未通过' }}</p>
     <div v-if="contract?.precision_adjustment_reason" class="conversion-muted">{{ contract.precision_adjustment_reason }}</div>
     <ul v-if="contractErrorFacts.length" class="contract-errors"><li v-for="(message,index) in contractErrorFacts" :key="index">{{ message }}</li></ul>
     <el-button v-if="contractError||contract&&!contract.ready||cambriconSizeConflict" link type="primary" :disabled="resolving" @click="resolveNow">重新检查</el-button>
     <details v-if="contract||resource||cscCapability" class="conversion-disclosure diagnostics">
      <summary>实际参数与技术详情</summary>
      <template v-if="contract">
       <h4>实际转换参数</h4>
       <p v-if="parameterEntries.length" class="conversion-muted" role="status">
         已显示 {{ visibleParameters.length }} 项，共 {{ parameterEntries.length }} 项
         <template v-if="parameterEntries.length>80">
           <el-button link type="primary" @click="parameterExpanded=!parameterExpanded">{{ parameterExpanded?'收起':`展开其余 ${remainingParameters} 项` }}</el-button>
         </template>
       </p>
       <p v-else class="conversion-muted">未提供实际转换参数。</p>
       <div v-if="parameterEntries.length" class="conversion-parameter-list" aria-label="实际转换参数明细">
        <div v-for="row in visibleParameters" :key="row.key" class="conversion-parameter-row" :data-parameter="row.key">
         <div class="conversion-parameter-head">
          <strong>{{ row.key }}</strong>
          <el-button link type="primary" size="small" @click="copyParameter(row)">复制</el-button>
          <el-button v-if="row.truncated||row.structured" link type="primary" size="small"
            @click="expandedParameters={...expandedParameters,[row.key]:!expandedParameters[row.key]}">{{ expandedParameters[row.key]?'收起':'查看完整值' }}</el-button>
         </div>
         <span v-if="copiedParameter===row.key" role="status" class="conversion-muted">已复制脱敏值</span>
         <span v-if="copyFailed===row.key" role="alert" class="conversion-error">复制失败，请手动选择文本复制。</span>
         <pre v-if="expandedParameters[row.key]" class="conversion-parameter-full">{{ row.full }}</pre>
         <code v-else class="conversion-parameter-summary">{{ row.summary }}</code>
        </div>
       </div>
       <h4 v-if="parameterSourceFacts.length">参数来源</h4>
       <ReadOnlyFacts v-if="parameterSourceFacts.length" :fields="parameterSourceFacts"/>
       <h4 v-if="contract.source_input_shapes?.length">ONNX 输入形状</h4>
       <pre v-if="contract.source_input_shapes?.length">{{ JSON.stringify(contract.source_input_shapes) }}</pre>
      </template>
      <template v-if="resource"><h4>环境与能力</h4><ReadOnlyFacts :fields="resourceFacts"/></template>
      <template v-if="cscCapability"><h4>颜色转换能力</h4>
       <ReadOnlyFacts :fields="[['能力',cscCapability.capability],['执行位置',cscCapability.execution_location],['板端验证',cscCapability.board_verification]]"/>
      </template>
     </details>
    </aside>
   </div>
  </div>
  <footer class="conversion-footer">
   <el-checkbox v-model="confirmed" :disabled="!!pending||!contractPassed">我已核对源模型、转换资源和解析参数。</el-checkbox>
   <div>
    <el-button v-if="embedded" :disabled="submitting" @click="back">关闭</el-button>
    <el-button type="primary" :loading="submitting" :disabled="!!journalError||!!pending||!canSubmit" @click="submit">创建转换任务</el-button>
   </div>
  </footer>
 </component>
</template>

<style scoped>
:global(.el-dialog.conversion-dialog) { --el-dialog-padding-primary:0; border:1px solid var(--workspace-line); border-radius:var(--ui-radius-dialog); overflow:hidden; }
:global(.el-dialog.conversion-dialog > .el-dialog__header) { padding:20px 48px 16px 24px; margin:0; border-bottom:1px solid var(--workspace-line); }
:global(.conversion-dialog .el-dialog__headerbtn) { width:44px; height:48px; }
:global(.el-dialog.conversion-dialog > .el-dialog__body) { display:flex; flex-direction:column; min-height:0; overflow:hidden; padding:0; }
:global(.conversion-options .el-select-dropdown__item) { border-radius:6px; margin:2px 0; height:auto; min-height:34px; line-height:1.45; padding:8px 12px; }
.conversion-title,.conversion-links,.conversion-footer,.conversion-footer>div { display:flex; align-items:center; gap:12px; }
.conversion-title h2 { font-size:20px; margin:0; font-weight:650; color:var(--workspace-ink); letter-spacing:-.015em; }
.conversion-title > div { min-width:0; }
.conversion-title .conversion-workbench-link { display:inline-flex; gap:4px; align-items:center; margin-inline-start:auto; font-size:12px; color:var(--ui-primary-strong); white-space:nowrap; }
.conversion-title p { margin:3px 0 0; font-size:12px; color:var(--workspace-muted); }
.conversion-icon { display:grid; place-items:center; width:38px; height:38px; border-radius:10px; background:var(--el-color-primary-light-9); color:var(--el-color-primary); font-size:19px; }
.conversion-body { display:grid; align-content:start; gap:12px; padding:16px 24px 24px; color:var(--workspace-ink); }
.conversion-dialog .conversion-body { min-height:0; overflow:auto; overscroll-behavior:contain; scroll-padding:16px; }
.conversion-pending { padding:12px 16px; border:1px solid var(--el-color-warning-light-7); border-radius:10px; background:var(--el-color-warning-light-9); }
.conversion-pending h3,.conversion-pending p { margin:0 0 8px; }
.conversion-pending h3 { font-size:14px; }
.conversion-pending details { font-size:12px; margin-bottom:10px; overflow-wrap:anywhere; }
.conversion-pending summary { cursor:pointer; }
.conversion-parameter-list { display:grid; gap:6px; min-width:0; max-height:340px; overflow:auto; }
.conversion-parameter-row { padding:6px 8px; border:1px solid var(--workspace-line); border-radius:6px; min-width:0; }
.conversion-parameter-head { display:flex; align-items:center; gap:8px; flex-wrap:wrap; font-size:12px; }
.conversion-parameter-head strong { min-width:0; overflow-wrap:anywhere; }
.conversion-parameter-summary,.conversion-parameter-full { display:block; margin:4px 0 0; white-space:pre-wrap; overflow-wrap:anywhere; word-break:break-word; font-size:11.5px; max-width:100%; user-select:text; }
.conversion-parameter-full { max-height:220px; overflow:auto; padding:6px; background:var(--workspace-page,#f7f8fa); border-radius:4px; }
.pending-actions { display:flex; flex-wrap:wrap; gap:8px; }
.pending-actions :deep(.el-button+.el-button) { margin:0; }
.conversion-links { justify-content:flex-end; font-size:12px; }
.conversion-links a { color:var(--el-color-primary); text-decoration:none; }
.conversion-links a:hover { text-decoration:underline; }
.conversion-columns { display:grid; grid-template-columns:minmax(0,1fr) minmax(230px,278px); align-items:start; gap:24px; }
.conversion-fields { display:grid; gap:20px; min-width:0; }
.conversion-fields h3,.conversion-review h3 { display:flex; align-items:center; gap:8px; margin:0 0 12px; font-size:14px; font-weight:650; }
.conversion-fields h3 .el-icon,.conversion-review h3 .el-icon { font-size:16px; color:var(--workspace-muted); }
.form-grid { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:12px 16px; }
.form-grid label { display:grid; gap:6px; font-size:13px; min-width:0; }
.conversion-body :deep(.el-select),.conversion-body :deep(.el-input) { width:100%; min-width:0; }
.conversion-body :deep(.el-select__wrapper),.conversion-body :deep(.el-input__wrapper) { min-height:36px; border-radius:8px; }
.conversion-option { display:grid; gap:2px; min-width:0; }
.conversion-option strong,.conversion-option span { display:block; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.conversion-option strong { font-size:13px; font-weight:600; }
.resource-option span { white-space:normal;overflow-wrap:anywhere; }
.conversion-option span,.conversion-muted,.form-grid small { font-size:12px; color:var(--workspace-muted); line-height:1.55; }
.conversion-blocked { margin:8px 0 0; padding:8px 10px; border:1px solid var(--el-color-warning-light-5); border-radius:8px; background:var(--el-color-warning-light-9); font-size:12px; line-height:1.55; overflow-wrap:anywhere; }
.conversion-blocked p { margin:4px 0 0; color:var(--workspace-muted); }
.conversion-source-lookup-error { margin:0 0 10px; }
.conversion-source-read-error { display:flex; align-items:center; justify-content:space-between; gap:12px; padding:10px 12px; border:1px solid var(--el-color-danger-light-5); border-radius:8px; background:var(--el-color-danger-light-9); }
.conversion-source-read-error>div { min-width:0; }
.conversion-source-read-error strong { display:block; font-size:13px; }
.conversion-source-read-error p { margin:3px 0 0; color:var(--workspace-muted); font-size:12px; line-height:1.55; overflow-wrap:anywhere; }
.conversion-source-read-error :deep(.el-button) { flex:none; }
.conversion-source-loading { display:grid; gap:6px; min-width:0; }
.conversion-source-loading>span { color:var(--workspace-muted); font-size:12px; }
.conversion-source-empty { margin:0; color:var(--workspace-muted); font-size:13px; }
.conversion-review { padding:16px; background:var(--workspace-page,#f7f8fa); border:1px solid var(--workspace-line); border-radius:12px; min-width:0; }
.conversion-source { display:grid; gap:4px; padding-bottom:12px; border-bottom:1px solid var(--workspace-line); overflow-wrap:anywhere; }
.conversion-source small,.conversion-source span { color:var(--workspace-muted); font-size:12px; }
.check-status { margin:12px 0 0; font-size:13px; overflow-wrap:anywhere; }
.check-status.success { display:flex; align-items:center; gap:6px; width:fit-content; color:var(--el-color-success-dark-2); background:var(--el-color-success-light-9); border:1px solid var(--el-color-success-light-7); padding:4px 8px; border-radius:6px; font-weight:650; }
.conversion-effective { margin:12px 0 0; display:grid; gap:8px; font-size:12px; }
.conversion-effective > div { display:flex; align-items:center; justify-content:space-between; gap:8px; }
.conversion-effective dt { color:var(--workspace-muted); }
.conversion-effective dd { margin:0; font-weight:650; font-variant-numeric:tabular-nums; overflow-wrap:anywhere; }
.conversion-body .conversion-error,.contract-errors { color:var(--el-color-danger-dark-2); }
.contract-errors { padding-left:18px; font-size:12px; line-height:1.5; overflow-wrap:anywhere; }
.conversion-disclosure { padding:10px 12px; border:1px solid var(--workspace-line); border-radius:8px; min-width:0; font-size:13px; }
.magicmind-profile { display:grid; gap:5px; margin-bottom:12px; padding:12px; border:1px solid var(--workspace-line); border-radius:8px; background:var(--el-fill-color-light); font-size:13px; }
.magicmind-profile small { color:var(--el-text-color-secondary); }
.conversion-disclosure summary { cursor:pointer; font-weight:600; }
.conversion-disclosure[open]>summary { margin-bottom:12px; }
.diagnostics { margin-top:12px; padding:8px 0 0; border-width:1px 0 0; border-radius:0; }
.diagnostics :deep(.readonly-facts) { grid-template-columns:minmax(0,1fr) minmax(0,1fr); gap:6px 8px; font-size:12px; }
.diagnostics :deep(dt),.diagnostics :deep(dd) { overflow-wrap:anywhere; }
.diagnostics h4 { margin:12px 0 8px; }
.diagnostics pre { white-space:pre-wrap; overflow-wrap:anywhere; }
.conversion-footer { flex:none; justify-content:space-between; padding:12px 24px; border-top:1px solid var(--workspace-line); background:var(--workspace-surface,#fff); }
.conversion-footer :deep(.el-checkbox) { white-space:normal; height:auto; }
.conversion-footer :deep(.el-checkbox__label) { white-space:normal; line-height:1.5; }
.conversion-footer :deep(.el-button+.el-button) { margin:0; }
.sr-only { position:absolute; width:1px; height:1px; padding:0; margin:-1px; overflow:hidden; clip-path:inset(50%); white-space:nowrap; }
@media(max-width:700px) {
 .conversion-columns { grid-template-columns:minmax(0,1fr); gap:16px; }
 .conversion-body,.conversion-footer { padding-inline:16px; }
 .conversion-footer { flex-wrap:wrap; }
 .conversion-title { flex-wrap:wrap; }
 .conversion-title .conversion-workbench-link { margin-inline-start:0; }
}
@media(max-width:480px) {
 .magicmind-fields { grid-template-columns:minmax(0,1fr); }
}
</style>
