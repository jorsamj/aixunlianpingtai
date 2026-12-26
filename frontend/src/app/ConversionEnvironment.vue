<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,reactive,ref,shallowRef,watch} from 'vue';
import {useRouter} from 'vue-router';
import {loadConversionResources,newConversionRequestId} from '../api/conversion-jobs';
import {detectLocalResources,readResourceCheck,saveResourceConfiguration,startResourceCheck} from '../api/conversion-environment';
import type {ResourceSavePayload} from '../api/conversion-environment';
import {discoverConversionEnvironments} from '../api/conversion-environment-discovery';
import type {ConversionDiscoveryQuery,ConversionDiscoveryResult} from '../api/conversion-environment-discovery';
import {useReadScope} from '../composables/useReadScope';
import type {CatalogOperation,PendingSlot,PreviewContext} from '../types/catalog';
import type {DeployResource} from '../types/conversion-job';
import ConversionResourceEditor from '../components/ConversionResourceEditor.vue';
import CatalogPreview from '../views/CatalogPreview.vue';
import {request} from './http';
import {ElMessageBox} from 'element-plus';
import '../styles/theme.css';

const props=defineProps<{projectId:string}>();
const router=useRouter();
const controller=new AbortController();
const reads=useReadScope(controller);
onBeforeUnmount(()=>controller.abort());
const tab=ref('resources');
const catalogOpened=ref(false);
const resources=shallowRef<DeployResource[]>([]);
const resourcesUpdated=ref('');
const editing=ref(false);
const selected=shallowRef<DeployResource|null>(null);
const selectedCandidateId=ref('');
const saving=ref(false);
const startingId=ref(''),readingId=ref(''),localChecking=ref(false);
const checkErrors=reactive<Record<string,string>>({});
const discovery=shallowRef<ConversionDiscoveryResult|null>(null);
const discoveryRecovered=ref<ConversionDiscoveryResult['items']>([]);
const discoveryMode=ref(''),discoveryChip=ref(''),discoveryPrecision=ref('');
const discoveryKind=ref('');
const discoverySdkVersion=ref('');
const discoveryVersionOptions=ref<string[]>([]);
const discoveryOffset=ref(0);
const discoveryLiveRemote=ref(false);
const discoverySignature=ref('');
const discoveryFresh=computed(()=>Boolean(discovery.value)&&!reads.busy.discovery&&!reads.errors.discovery&&
 discoverySignature.value===discoveryQuerySignature({mode:(discoveryMode.value||undefined) as ConversionDiscoveryQuery['mode'],
  ...(discoveryKind.value?{kind:discoveryKind.value}:{}),
  ...(discoverySdkVersion.value.trim()?{sdk_version:discoverySdkVersion.value.trim()}:{}),
  ...(discoveryChip.value.trim()?{chip:discoveryChip.value.trim()}:{}),
  ...(discoveryPrecision.value?{precision:discoveryPrecision.value}:{}),
 ...(discoveryLiveRemote.value?{live_remote:true}:{}),...(discoveryOffset.value?{offset:discoveryOffset.value}:{})}));
const discoveryHasFilters=computed(()=>Boolean(discoveryMode.value||discoveryKind.value||discoverySdkVersion.value.trim()||
 discoveryChip.value.trim()||discoveryPrecision.value||discoveryLiveRemote.value));
const discoveryEmptyText=computed(()=>{
 const result=discovery.value;if(!result||result.items.length)return '';
 if(result.matched>0)return '当前页没有候选；请返回上一页或重新读取环境信息。';
 if(result.failures.length&&result.total===0)return '本次读取未能取得环境候选，请查看失败来源原因后重试；不会自动检测或登记资源。';
 if(discoveryHasFilters.value&&result.total>0)return '当前筛选下没有匹配环境；可清除筛选或调整条件后重新读取。';
 if(result.total===0)return '当前读取范围未发现已读取的环境候选。未配置的来源不等同于未安装，也不会自动执行检测。';
 return '当前没有可展示的环境候选，请重新读取环境信息。';
});
function resetDiscoveryFilters(){
 discoveryMode.value='';discoveryKind.value='';discoverySdkVersion.value='';discoveryChip.value='';discoveryPrecision.value='';
 discoveryLiveRemote.value=false;discoveryOffset.value=0;
}
const discoveryStateLabels:Record<string,string>={available:'有可用证据',checking:'检测中',not_checked:'待检测/未上报',expired:'证据已过期',unavailable:'不可用'};
const discoveryStateLabel=(state:string)=>discoveryStateLabels[state]||'待核验';
const discoveryToolLabels:Record<string,string>={rockchip:'瑞芯微 RKNN',sophon:'算能 Sophon',ascend:'Ascend CANN',cambricon:'寒武纪 MagicMind',onnx:'ONNX',tensorrt:'TensorRT',ultralytics:'Ultralytics',paddle:'PaddleDetection',paddle_inference:'Paddle Inference',python:'Python 环境',container:'容器环境'};
const discoveryEvidenceLabels:Record<string,string>={local_cached_observation:'本机已登记检测',registered_remote_response:'远程已登记响应',host_runtime_metadata:'当前宿主运行元数据',configured_python_metadata:'运维授权解释器清单',configured_container_manifest:'运维容器轻量清单',remote_runtime_metadata:'远端只读元数据',agent_report:'Agent 节点上报',sdk_probe:'SDK 检测',remote_health:'远程健康响应',detected_soc_or_remote_health:'SoC/远程健康'};
const discoveryToolLabel=(kind:string)=>discoveryToolLabels[kind.toLowerCase()]||'其它工具链';
const discoveryEvidenceLabel=(source:string)=>discoveryEvidenceLabels[source]||'其它证据来源';
function discoveryLocalTime(value:string){if(!value)return '未记录';const date=new Date(value);return Number.isFinite(date.getTime())?date.toLocaleString('zh-CN',{hour12:false}):'时间无法解析';}
const discoveryScopeLabel=(state:string)=>(({read:'已读取',not_requested:'本次未请求',unavailable:'读取失败',not_configured:'未配置授权清单',no_target:'已请求但无可读对象'}[state]||'待核验'));
const notice=ref('');
const actionError=ref('');
const kinds:Record<string,string>={sophon:'算能 TPU-MLIR',ascend:'华为 CANN / ATC',rockchip:'瑞芯微 RKNN-Toolkit2',cambricon:'寒武纪 MagicMind',
  tensorrt:'NVIDIA TensorRT',ultralytics:'Ultralytics 导出',paddle:'PaddleDetection 导出'};
const modes:Record<string,string>={local:'本机',remote:'远程转换服务器',agent:'服务节点 Agent'};
type AgentNodeEvidence={supported_precisions?:string[];chip_capabilities?:Record<string,{precisions?:string[]}|string[]>};
function agentNodePrecisionText(node:AgentNodeEvidence){
 if(node.chip_capabilities&&Object.keys(node.chip_capabilities).length){
  return Object.entries(node.chip_capabilities).map(([chip,entry])=>{
   const values=Array.isArray(entry)?entry:entry?.precisions||[];
   return `${chip}(${values.join('/')||'未上报'})`;
  }).join('；');
 }
 return (node.supported_precisions||[]).join(' / ');
}
const detectionLabels:Record<string,string>={not_checked:'待检测',checking:'检测中',available:'工具检测通过',
  unavailable:'工具不可用',expired:'检测已过期',failed:'检测请求失败',unknown:'待核验'};
const reasons:Record<string,string>={resource_configuration_changed:'资源配置已变更',local_environment_changed:'本机环境已变更',
  interrupted_detection:'上次检测已中断',review_due:'检测证据已过期'};
function detectionCategory(row:DeployResource){
  const state=row.detection?.state;
  if(state==='available')return row.status==='ready'?'available':'unknown';
  if(state==='unavailable'||state==='failed'||state==='checking'||state==='expired'||state==='not_checked')return state;
  return 'unknown';
}
const detectionLabel=(row:DeployResource)=>detectionLabels[detectionCategory(row)]||'待核验';
type CapabilityCombo={chip:string;precisions:string[]};
type CapabilityAssessment={qualified:boolean;headline:string;combos:CapabilityCombo[];gap:string;next:string};
function lowerPrecisions(value:unknown){
  return (Array.isArray(value)?value:[]).map(item=>String(item||'').toLowerCase()).filter(Boolean);
}
function chipMatrix(row:DeployResource){
  const raw=row.chip_capabilities??row.precision_capabilities;
  return raw&&typeof raw==='object'&&!Array.isArray(raw)?raw:null;
}
function matrixPrecisions(matrix:Record<string,unknown>,chip:string,allowed:string[]){
  const key=Object.keys(matrix).find(name=>name.toLowerCase()===chip.toLowerCase());
  if(!key)return [];
  const entry=matrix[key] as {precisions?:unknown}|unknown[];
  const raw=Array.isArray(entry)?entry:(entry&&typeof entry==='object'?entry.precisions:[]);
  return [...new Set(lowerPrecisions(raw).filter(value=>allowed.includes(value)))].sort();
}
function observedVersion(value:unknown){
  return typeof value==='string'&&!!value.trim();
}

function capabilityAssessment(row:DeployResource):CapabilityAssessment{
  const category=detectionCategory(row);
  if(category!=='available'){
    const label=detectionLabel(row);
    if(category==='checking')return {qualified:false,headline:'尚未形成转换组合',combos:[],gap:'',next:'完成后读取检测结果。'};
    if(category==='not_checked')return {qualified:false,headline:'尚未形成转换组合',combos:[],gap:'尚未完成当前工具环境检测。',next:'点击“检测”获取当前工具证据。'};
    if(category==='expired')return {qualified:false,headline:label+'，尚未形成转换组合',combos:[],gap:row.detection?.reason?reasons[row.detection.reason]||row.detection.reason:'检测证据已过期，需重新验证。',next:'重新检测当前环境。'};
    if(category==='unavailable'||category==='failed'){
      return {qualified:false,headline:'当前未证实可转换组合',combos:[],gap:row.detection?.error||row.message||'检测请求未通过。',next:'修复原始错误后重新检测。'};
    }
    return {qualified:false,headline:'当前未证实可转换组合（待核验）',combos:[],gap:row.detection?.reason?reasons[row.detection.reason]||row.detection.reason:'资源状态与检测证据冲突，待核验。',next:'核对资源配置状态后重新检测。'};
  }
  const kind=String(row.kind||'').toLowerCase();
  if(!['rockchip','ascend','sophon','cambricon'].includes(kind)){
    return {qualified:true,headline:'工具检测通过；转换资格以服务端合同为准',combos:[],gap:'',next:''};
  }
  if(kind==='rockchip'&&row.mode==='agent'){
    const nodes=(row.agent_nodes||[]).filter(node=>observedVersion(node.sdk_version));
    const confirmed=nodes.some(node=>{
      const chips=node.supported_chips||[];
      const policy=['fp16','int8'];
      const matrix=node.chip_capabilities;
      return matrix
        ? chips.some(chip=>matrixPrecisions(matrix,chip,policy).length>0)
        : chips.length===1&&lowerPrecisions(node.supported_precisions).some(precision=>policy.includes(precision));
    });
    if(confirmed)return {qualified:true,headline:'工具检测通过，已确认节点转换能力',combos:[],gap:'',next:'具体芯片、精度与 SDK 版本见各节点证据。'};
    const gap=nodes.length?'未确认节点芯片与精度组合':'缺少节点 SDK 版本';
    return {qualified:false,headline:'工具检测通过，芯片精度待核验',combos:[],gap,next:'核对节点 SDK 与精度上报后重新检测。'};
  }
  const remote=row.remote_health||{},remoteTools=remote.tools||{};
  const rawChips=kind==='ascend'?[...(row.detected_soc_versions||[]),...(remoteTools.soc_versions||[]),...(remote.soc_versions||[])]:(row.supported_chips||[]);
  const chips=[...new Set(rawChips.map(value=>String(value||'')).filter(Boolean))];
  const declared=lowerPrecisions(row.supported_precisions);
  const policy=kind==='rockchip'?['fp16','int8']:kind==='ascend'?['fp16','fp32']:declared;
  const thresholds=declared.filter(value=>policy.includes(value));
  const matrix=chipMatrix(row);
  const rawCombos:CapabilityCombo[]=[];
  if(kind==='ascend'){
    const values=thresholds.length?thresholds:['fp16','fp32'];
    for(const chip of chips)rawCombos.push({chip,precisions:values});
  }else if(matrix){
    for(const chip of chips)rawCombos.push({chip,precisions:matrixPrecisions(matrix as Record<string,unknown>,chip,thresholds)});
  }else if(kind==='rockchip'&&chips.length===1&&thresholds.length){
    rawCombos.push({chip:chips[0],precisions:thresholds});
  }
  const hasVersion=kind==='ascend'||observedVersion(row.version);
  const combinations=rawCombos.filter(item=>item.precisions.length);
  const combos=hasVersion?combinations:[];
  const gapParts:string[]=[];
  if(!chips.length)gapParts.push('未上报支持芯片');
  if(!hasVersion)gapParts.push('缺少 SDK 版本');
  if(kind==='rockchip'&&!matrix&&chips.length>1)gapParts.push('多个芯片仅上报工具级精度，缺少逐芯片精度证据');
  if(matrix&&chips.length&&!combinations.length)gapParts.push('逐芯片精度证据为空');
  const emptyChips=rawCombos.filter(item=>!item.precisions.length).map(item=>item.chip);
  if(combos.length&&emptyChips.length)gapParts.push(`${emptyChips.join('、')} 未确认精度`);
  if(!combos.length&&!gapParts.length)gapParts.push('尚未形成可确认的芯片与精度组合');
  if(combos.length){
    return {qualified:true,headline:'工具检测通过，可确认以下转换组合',combos,gap:gapParts.join('；'),next:gapParts.length?'其余芯片请补齐逐芯片精度证据后重新检测。':''};
  }
  return {qualified:false,headline:'工具检测通过，芯片精度待核验',combos:[],gap:gapParts.join('；'),next:'核对 SDK 与逐芯片精度上报后重新检测。'};
}
const checkBusy=computed(()=>!!startingId.value||!!readingId.value||localChecking.value);
const locked=computed(()=>reads.busy.resources||saving.value||checkBusy.value);
const failureText=(error:unknown)=>error instanceof Error?error.message:'请求失败';
const filterKind=ref(''),filterState=ref('');
const kindsPresent=computed(()=>[...new Set(resources.value.map(row=>row.kind||'').filter(Boolean))]);
const visibleResources=computed(()=>resources.value.filter(row=>
  (!filterKind.value||row.kind===filterKind.value)&&
  (!filterState.value||(filterState.value==='not_passed'
    ?['unavailable','failed'].includes(detectionCategory(row)):detectionCategory(row)===filterState.value))));
const summary=computed(()=>{
  const list=resources.value;
  const count=(categories:string[])=>list.filter(row=>categories.includes(detectionCategory(row))).length;
  return {
    total:list.length,
    available:count(['available']),failed:count(['unavailable','failed']),unavailable:count(['unavailable']),
    failedRequests:count(['failed']),checking:count(['checking']),notChecked:count(['not_checked']),
    expired:count(['expired']),unknown:count(['unknown']),
  };
});

// Share the existing catalog handoff record because catalog revisions are global.
const pendingKey='cl_vue_catalog_pending_v1';
function readCatalogPending():CatalogOperation|null{
  try{
    const value=JSON.parse(sessionStorage.getItem(pendingKey)||'null');
    return value&&typeof value.operation_id==='string'&&['vendors','chips'].includes(value.entity)?value:null;
  }catch{return null}
}
const pending:PendingSlot={value:readCatalogPending(),save(value){
  this.value=value;
  try{if(value)sessionStorage.setItem(pendingKey,JSON.stringify(value));else sessionStorage.removeItem(pendingKey)}catch{/* The existing catalog session store is optional. */}
}};
const catalogContext:PreviewContext={
  signal:controller.signal,management:true,pending,createOperationId:newConversionRequestId,
  get:<T,>(url:string,options?:{signal?:AbortSignal})=>request<T>(url,options),
  post:<T,>(url:string,body:unknown)=>request<T>(url,{method:'POST',body:JSON.stringify(body),signal:controller.signal}),
  returnToManagement:()=>void router.push({name:'conversion-environment',params:{projectId:props.projectId}}),
};

function load(){return reads.run('resources',loadConversionResources,value=>{resources.value=value;resourcesUpdated.value=new Date().toLocaleTimeString('zh-CN',{hour12:false})})}
onMounted(load);
function switchTab(value:string|number){
  if(value==='catalog')catalogOpened.value=true;
  if(value==='resources')void load();
}
function startEditing(row:DeployResource|null,candidateId=''){
  if(locked.value||reads.errors.resources||row?.builtin)return;
  actionError.value='';notice.value='';selected.value=row;selectedCandidateId.value=candidateId;editing.value=true;
}
function closeEditor(){
  if(saving.value)return;
  editing.value=false;selected.value=null;selectedCandidateId.value='';actionError.value='';
}
async function save(configuration:ResourceSavePayload){
  if(saving.value||!editing.value)return;
  const id=selected.value?.id||'';
  saving.value=true;actionError.value='';notice.value='';
  try{
    await saveResourceConfiguration(id,configuration,controller.signal,selected.value?.config_revision,selectedCandidateId.value||undefined);
    if(controller.signal.aborted)return;
    invalidateDiscovery();
    editing.value=false;selected.value=null;selectedCandidateId.value='';notice.value='资源已保存，可以读取状态或执行检测。';
    await load();
  }catch(error){
    if(controller.signal.aborted)return;
    const status=(error as {httpStatus?:number})?.httpStatus;
    if(status&&status>=400&&status<500){actionError.value=failureText(error);return}
    editing.value=false;selected.value=null;
    actionError.value=`未收到有效保存回执，请先核对已重新读取的资源列表再修改。${failureText(error)}`;
    await load();
  }finally{saving.value=false}
}
async function removeResource(row:DeployResource){
  if(row.builtin||locked.value||editing.value)return;
  try{await ElMessageBox.confirm(`删除转换资源“${row.name||row.id}”？删除后相关转换任务仍按原历史保护处理。`,'删除转换资源',{type:'warning',confirmButtonText:'删除',cancelButtonText:'取消'});}catch{return}
  if(controller.signal.aborted)return;
  saving.value=true;actionError.value='';notice.value='';
  invalidateDiscovery();
  try{
    await request(`/api/v39/deploy/resources/${encodeURIComponent(row.id)}`,{method:'DELETE',signal:controller.signal});
    notice.value='转换资源已删除。';
    await load();
  }catch(error){
    if(!controller.signal.aborted)actionError.value=`${failureText(error)}。请刷新资源列表核对删除结果。`;
  }finally{saving.value=false}
}
async function check(row:DeployResource,observeOnly:boolean){
  if(locked.value||editing.value)return;
  const key=`${observeOnly?'read':'start'}:${row.id}`;
  if(observeOnly)readingId.value=row.id;else startingId.value=row.id;
  delete checkErrors[key];actionError.value='';notice.value='';
  invalidateDiscovery();
  try{
    const result=await (observeOnly?readResourceCheck(row.id,controller.signal):startResourceCheck(row,controller.signal));
    if(controller.signal.aborted)return;
    if(result.id!==row.id)throw new Error('检测回执资源身份不一致');
    resources.value=resources.value.map(item=>item.id===result.id?result:item);
    notice.value=`${row.name||row.id}：${detectionLabel(result)}${result.detection?.state==='checking'?'，稍后可读取检测结果。':'。'}`;
  }catch(error){
    if(!controller.signal.aborted)checkErrors[key]=`${failureText(error)}${observeOnly?'':'。启动结果未确认，可先读取检测结果。'}`;
  }finally{
    if(observeOnly&&readingId.value===row.id)readingId.value='';
    if(!observeOnly&&startingId.value===row.id)startingId.value='';
  }
}
async function detectLocal(){
  if(locked.value||editing.value)return;
  localChecking.value=true;delete checkErrors['local-batch'];actionError.value='';notice.value='';
  invalidateDiscovery();
  try{
    const found=await detectLocalResources(controller.signal);
    notice.value=found.length?`本机检测通过 ${found.length} 项。`:'本次未核验到可用的本机工具。';
    localChecking.value=false;
    await load();
  }catch(error){
    if(!controller.signal.aborted)checkErrors['local-batch']=`本机检测结果待核对。 ${failureText(error)}`;
  }finally{localChecking.value=false}
}
const checkErrorFor=(row:DeployResource)=>checkErrors[`start:${row.id}`]||checkErrors[`read:${row.id}`]||'';
function invalidateDiscovery(){
 reads.cancel('discovery');discovery.value=null;discoverySignature.value='';discoveryRecovered.value=[];
}
function discoveryFailureKey(failure:ConversionDiscoveryResult['failures'][number],index:number){
 return `${failure.source||''}|${failure.resource_id||''}|${failure.node_id||''}|${failure.code||''}|${index}`;
}
function discoverySourceGroup(source?:string){const value=source||'resources';return value==='resource_file'?'resources':value}
function discoveryFailureSemanticKey(failure:ConversionDiscoveryResult['failures'][number]){
 return JSON.stringify([discoverySourceGroup(failure.source),failure.resource_id||'',failure.node_id||'',failure.code||'',failure.message||'']);
}
function discoveryFailureMatchesScope(original:ConversionDiscoveryResult['failures'][number],candidate:ConversionDiscoveryResult['failures'][number]){
 const source=(failure:ConversionDiscoveryResult['failures'][number])=>discoverySourceGroup(failure.source);
 const resourceId=(failure:ConversionDiscoveryResult['failures'][number])=>String(failure.resource_id||'');
 const nodeId=(failure:ConversionDiscoveryResult['failures'][number])=>String(failure.node_id||'');
 if(!resourceId(original)&&!nodeId(original))return source(original)===source(candidate);
 return source(original)===source(candidate)&&
  (resourceId(original)?resourceId(candidate)===resourceId(original):!resourceId(candidate))&&
  (nodeId(original)?nodeId(candidate)===nodeId(original):!nodeId(candidate));
}
function discoveryFailureSourceLabel(source?:string){
 const labels:Record<string,string>={resources:'资源快照',resource_file:'资源文件',remote_runtime:'远程运行元数据',agent:'Agent节点',agent_registry:'Agent节点注册表',local_runtime:'当前宿主环境'};
 return labels[source||'']||source||'未知来源';
}
const discoveryFailureLabels:Record<string,string>={resource_snapshot_unreadable:'资源快照不可读',invalid_snapshot:'资源快照格式无效',resource_candidate_invalid:'单条资源配置无效',remote_runtime_unreachable:'远端只读元数据读取失败',remote_runtime_unreadable:'远端只读元数据读取失败',agent_registry_unreadable:'Agent 节点注册表不可读',node_report_invalid:'Agent 节点上报无效',invalid_node_report:'Agent 节点上报无效',host_runtime_unreadable:'当前宿主元数据读取失败',configured_python_metadata_unreadable:'授权解释器清单读取失败',configured_container_manifest_unreadable:'容器轻量清单读取失败'};
const discoveryFailureNextActions:Record<string,string>={resource_snapshot_unreadable:'检查快照文件权限与 JSON 格式后再试该来源。',invalid_snapshot:'检查快照是否为资源数组后再试该来源。',resource_candidate_invalid:'检查该资源的类型、模式、身份字段或隔离损坏记录后再试。',remote_runtime_unreachable:'检查远程服务、密钥授权和只读发现接口后再试。',remote_runtime_unreadable:'检查远程服务、密钥授权和只读发现接口后再试。',agent_registry_unreadable:'检查节点注册表访问状态后再试。',node_report_invalid:'检查该节点心跳上报格式后再试。',invalid_node_report:'检查该节点心跳上报格式后再试。',host_runtime_unreadable:'检查当前宿主运行环境后再试。',configured_python_metadata_unreadable:'检查授权解释器清单文件与权限后再试。',configured_container_manifest_unreadable:'检查容器轻量清单路径、JSON 和字段后再试。'};
const discoverySourceWideCodes=new Set(['resource_snapshot_unreadable','invalid_snapshot','agent_registry_unreadable','host_runtime_unreadable','configured_python_metadata_unreadable','configured_container_manifest_unreadable']);
const discoveryFailureImpact=(failure:ConversionDiscoveryResult['failures'][number])=>{
 if(discoverySourceWideCodes.has(failure.code||''))return '整个来源（本来源全部对象）';
 if(failure.node_id)return `仅节点 ${failure.node_id}`;
 if(failure.resource_id)return `仅资源 ${failure.resource_id}`;
 return '整个来源（未限定单个资源或节点）';
};
function discoveryScopeKeysForSource(source?:string){
 if(source==='resources'||source==='resource_file')return ['resources_snapshot'];
 if(source==='remote_runtime')return ['live_remote'];
 if(source==='agent'||source==='agent_registry')return ['agent_registry'];
 if(source==='local_runtime')return ['local_runtime','configured_python','configured_containers'];
 return [];
}
const discoveryFailureLabel=(code?:string)=>discoveryFailureLabels[code||'']||'读取来源未完成';
const discoveryFailureNext=(code?:string)=>discoveryFailureNextActions[code||'']||'查看原始原因后修复该来源，再只重试此来源。';
async function retryDiscoveryFailure(failure:ConversionDiscoveryResult['failures'][number],index:number){
 if(!discovery.value||!discoveryFresh.value||reads.busy.discovery)return;
 const before=discovery.value,signature=discoverySignature.value,key='retry:'+discoveryFailureKey(failure,index);
 const query:ConversionDiscoveryQuery={
  ...(discoveryMode.value?{mode:discoveryMode.value as ConversionDiscoveryQuery['mode']}:{}),
  ...(discoveryKind.value?{kind:discoveryKind.value}:{}),
  ...(discoverySdkVersion.value.trim()?{sdk_version:discoverySdkVersion.value.trim()}:{}),
  ...(discoveryChip.value.trim()?{chip:discoveryChip.value.trim()}:{}),
  ...(discoveryPrecision.value?{precision:discoveryPrecision.value}:{}),
  ...(discoveryLiveRemote.value?{live_remote:true}:{}),
  source:failure.source||'resources',
  ...(failure.resource_id?{resource_id:failure.resource_id}:{}),
  ...(failure.node_id?{node_id:failure.node_id}:{}),
 };
 await reads.run(key, signal=>discoverConversionEnvironments(props.projectId,query,signal),result=>{
  if(discovery.value!==before||discoverySignature.value!==signature)return;
  const scoped=result.failures.filter(item=>discoveryFailureMatchesScope(failure,item));
  const sourceWide=result.failures.filter(item=>discoverySourceGroup(item.source)===discoverySourceGroup(failure.source)&&!item.resource_id&&!item.node_id&&discoverySourceWideCodes.has(item.code||''))
   .map(item=>({...item,...(failure.resource_id?{resource_id:failure.resource_id}:{}),...(failure.node_id?{node_id:failure.node_id}:{})}));
  const replacement=[...sourceWide,...scoped].filter((item,i,all)=>all.findIndex(other=>discoveryFailureSemanticKey(other)===discoveryFailureSemanticKey(item))===i);
  const affected=before.failures.flatMap((item,i)=>discoveryFailureMatchesScope(failure,item)?[i]:[]);
  const anchor=affected.length?affected[0]:index;
  const emptyOutcome=result.failures.length===0&&result.items.length===0;
  const settled=replacement.length>0||result.items.length>0||emptyOutcome;
  const scopeKeys=discoveryScopeKeysForSource(failure.source);
  const scope=settled&&before.scope&&scopeKeys.length&&result.scope?{...before.scope}:before.scope;
  if(settled&&scope&&result.scope)for(const key of scopeKeys){const next=result.scope[key as keyof typeof result.scope];if(typeof next==='string')scope[key as keyof typeof scope]=next;}
  discovery.value={...before,failures:settled?before.failures.flatMap((item,i)=>affected.includes(i)?(i===anchor?replacement:[]):[item]):before.failures,...(scope?{scope}:{})};
  const mainIds=new Set(before.items.map(item=>item.candidate_id));
  const known=new Set([...mainIds,...discoveryRecovered.value.map(item=>item.candidate_id)]);
  const newItems=result.items.filter(item=>!known.has(item.candidate_id));
  if(result.items.length){
   discoveryVersionOptions.value=[...new Set([...discoveryVersionOptions.value,...result.items.map(item=>item.sdk_version).filter(Boolean)])];
   discoveryRecovered.value=[...discoveryRecovered.value,...newItems];
  }
  notice.value=newItems.length?'来源重试成功，已展示恢复候选；主列表计数保持不变。':(replacement.length?'来源重试仍失败，已更新失败原因。':(result.items.length?'来源重试成功，已清除来源失败；主列表保持不变。':(settled?'来源重试成功，此来源没有可展示候选。':'来源重试未返回当前对象结果；原失败保留，请重新读取并核验。')));
 });
}
function loadDiscovery(){
 discoveryRecovered.value=[];
 const mode=discoveryMode.value as ConversionDiscoveryQuery['mode'];
 const query:ConversionDiscoveryQuery={
 ...(mode?{mode}:{}),...(discoveryKind.value?{kind:discoveryKind.value}:{}),...(discoverySdkVersion.value.trim()?{sdk_version:discoverySdkVersion.value.trim()}:{}),...(discoveryChip.value.trim()?{chip:discoveryChip.value.trim()}:{}),
  ...(discoveryPrecision.value?{precision:discoveryPrecision.value}:{}),
  ...(discoveryLiveRemote.value?{live_remote:true}:{}),
  ...(discoveryOffset.value?{offset:discoveryOffset.value}:{}),
 };
 const signature=discoveryQuerySignature(query);
 void reads.run('discovery',signal=>discoverConversionEnvironments(props.projectId,query,signal),value=>{
  discovery.value=value;discoverySignature.value=signature;
  discoveryVersionOptions.value=[...new Set([...discoveryVersionOptions.value,...value.items.map(item=>item.sdk_version).filter(Boolean)])];
 });
}
function discoveryQuerySignature(query:ConversionDiscoveryQuery){return JSON.stringify(query);}
function discoveryCandidateActive(item:ConversionDiscoveryResult['items'][number]){
 if(reads.busy.discovery||reads.errors.discovery||!discovery.value||
    discoverySignature.value!==discoveryQuerySignature({mode:(discoveryMode.value||undefined) as ConversionDiscoveryQuery['mode'],
      ...(discoveryKind.value?{kind:discoveryKind.value}:{}),
      ...(discoverySdkVersion.value.trim()?{sdk_version:discoverySdkVersion.value.trim()}:{}),
      ...(discoveryChip.value.trim()?{chip:discoveryChip.value.trim()}:{}),
      ...(discoveryPrecision.value?{precision:discoveryPrecision.value}:{}),
      ...(discoveryLiveRemote.value?{live_remote:true}:{}),...(discoveryOffset.value?{offset:discoveryOffset.value}:{})})||item.state!=='available'||!item.selectable)return false;
 return !item.expires_at||Date.parse(item.expires_at)>Date.now();
}
function chooseDiscoveredResource(item:ConversionDiscoveryResult['items'][number]){
 if(!discoveryCandidateActive(item)||!item.resource_id){actionError.value='该候选读取已失效或不在当前查询范围内，请重新读取环境信息后再选择。';return;}
 const row=resources.value.find(candidate=>candidate.id===item.resource_id);
 if(!row){actionError.value='该候选不在当前已登记的资源配置快照中，请先刷新资源列表，再重新读取环境信息。未发起保存。';return}
 startEditing(row,item.candidate_id);
}
function startNewFromDiscoveryCandidate(item:ConversionDiscoveryResult['items'][number]){
 if(!discoveryCandidateActive(item)||item.mode!=='agent'||!item.selectable){actionError.value='该候选当前不可用于新建资源，请重新读取环境信息。';return;}
 actionError.value='';notice.value='';selectedCandidateId.value=item.candidate_id;
 selected.value={id:'',name:`${item.display_name} 的转换资源`,kind:item.kind,mode:'agent',remark:''};
 editing.value=true;
}
function changeDiscoveryPage(next:number){
 discoveryOffset.value=Math.max(0,next);
 invalidateDiscovery();
 loadDiscovery();
}
watch([discoveryMode,discoveryKind,discoverySdkVersion,discoveryChip,discoveryPrecision,discoveryLiveRemote],()=>{
 discoveryOffset.value=0;
 invalidateDiscovery();
});
watch(discoveryMode,mode=>{
if((mode==='local'||mode==='agent')&&discoveryLiveRemote.value)discoveryLiveRemote.value=false;
});
watch(resources,()=>{invalidateDiscovery()});
watch(()=>props.projectId,()=>{
 invalidateDiscovery();
 discoveryOffset.value=0;
 discoveryVersionOptions.value=[];
 actionError.value='';
 if(!saving.value){editing.value=false;selected.value=null}
});
</script>

<template>
 <section aria-label="模型转换环境">
  <el-tabs v-model="tab" @tab-change="switchTab">
   <el-tab-pane name="resources" label="转换资源">
    <div class="page-toolbar" aria-label="转换资源操作"><div class="environment-actions">
     <el-button :loading="reads.busy.resources" :aria-busy="reads.busy.resources" :disabled="saving||checkBusy" title="重读已登记资源及其上次检测状态" @click="load">刷新资源列表</el-button>
     <el-button :loading="localChecking" :aria-busy="localChecking" :disabled="locked||editing" title="针对本机触发工具检测" @click="detectLocal">检测本机工具</el-button>
     <el-button type="primary" :disabled="locked||!!reads.errors.resources" @click="startEditing(null)">新增部署资源</el-button>
    </div></div>
    <el-alert v-if="reads.errors.resources" :title="reads.errors.resources" type="error" :closable="false"/>
    <p v-if="reads.errors.resources&&resources.length" class="environment-stale" role="status">当前显示上次成功读取的转换资源快照（{{resourcesUpdated||'读取时间未提供'}}）；本次刷新失败，资源状态可能不是最新。</p>
    <el-alert v-if="actionError&&!editing" :title="actionError" type="error" :closable="false"/>
    <el-alert v-if="checkErrors['local-batch']" :title="checkErrors['local-batch']" type="error" :closable="false"/>
    <el-alert v-if="notice" :title="notice" type="info" :closable="false"/>
    <div class="environment-discovery" aria-label="转换环境只读发现">
     <p class="environment-note"><strong>环境发现</strong><span>按条件查看候选及已有证据，不登记资源、不触发 SDK 检测、不保存密钥。</span></p>
     <div class="environment-discovery-query">
      <el-select v-model="discoveryMode" aria-label="按运行位置发现" placeholder="全部运行位置" clearable>
       <el-option label="全部运行位置" value=""/><el-option label="本机" value="local"/><el-option label="远程转换服务器" value="remote"/><el-option label="服务节点 Agent" value="agent"/>
      </el-select>
      <el-select v-model="discoveryKind" aria-label="按工具链发现" placeholder="全部工具链" clearable>
       <el-option label="全部工具链" value=""/><el-option label="瑞芯微 RKNN" value="rockchip"/><el-option label="算能 Sophon" value="sophon"/><el-option label="Ascend CANN" value="ascend"/><el-option label="寒武纪 MagicMind" value="cambricon"/><el-option label="ONNX" value="onnx"/><el-option label="NVIDIA TensorRT" value="tensorrt"/><el-option label="Ultralytics 导出" value="ultralytics"/><el-option label="PaddleDetection 导出" value="paddle"/><el-option label="Python 环境" value="python"/><el-option label="容器环境" value="container"/>
      </el-select>
      <el-input v-model="discoverySdkVersion" aria-label="按SDK版本筛选" placeholder="SDK 版本，如 2.3.2" list="discoveryVersionOptions" clearable/>
      <datalist id="discoveryVersionOptions"><option v-for="version in discoveryVersionOptions" :key="version" :value="version"/></datalist>
      <el-input v-model="discoveryChip" aria-label="按目标芯片反查" placeholder="按目标芯片反查，如 rk3588" clearable/>
      <el-select v-model="discoveryPrecision" aria-label="按目标精度反查" placeholder="全部精度" clearable>
       <el-option label="全部精度" value=""/><el-option label="FP16" value="fp16"/><el-option label="INT8" value="int8"/><el-option label="FP32" value="fp32"/>
      </el-select>
      <el-checkbox v-model="discoveryLiveRemote" :disabled="discoveryMode==='local'||discoveryMode==='agent'">同时读取远程服务元数据（显式只读）</el-checkbox>
      <el-button :loading="reads.busy.discovery" :aria-busy="reads.busy.discovery" @click="loadDiscovery">读取环境信息</el-button>
     </div>
     <el-alert v-if="reads.errors.discovery" :title="reads.errors.discovery" type="error" :closable="false"/>
     <template v-if="discovery">
      <p role="status">只读发现匹配 {{ discovery.matched }} / 共 {{ discovery.total }} 个环境候选，读取时间 <span :title="discovery.observed_at">{{ discoveryLocalTime(discovery.observed_at) }}</span></p>
      <div v-if="discovery.target_notices.length" class="environment-note" role="note">
       <p v-for="notice in discovery.target_notices" :key="notice.template_id">{{ notice.name }} · 尚未适配转换执行；未进行真实探测或转换。</p>
      </div>
      <p v-if="discovery.scope" class="environment-note" role="status">读取范围：资源快照{{ discoveryScopeLabel(discovery.scope.resources_snapshot) }} · Agent注册表{{ discoveryScopeLabel(discovery.scope.agent_registry) }} · 当前宿主{{ discoveryScopeLabel(discovery.scope.local_runtime) }} · 授权解释器清单{{ discoveryScopeLabel(discovery.scope.configured_python) }} · 容器清单{{ discoveryScopeLabel(discovery.scope.configured_containers) }} · 远程元数据{{ discoveryScopeLabel(discovery.scope.live_remote) }}</p>
      <p v-if="discovery.page" role="status">当前页显示 {{ discovery.page.returned }} 条（偏移 {{ discovery.page.offset }}，每页 {{ discovery.page.limit }}）</p>
      <div class="environment-discovery-query">
       <el-button :disabled="!discoveryFresh||discovery.page.offset===0" @click="changeDiscoveryPage(discovery.page.offset-discovery.page.limit)">上一页</el-button>
       <el-button :disabled="!discoveryFresh||!discovery.page.has_more" @click="changeDiscoveryPage(discovery.page.offset+discovery.page.returned)">下一页</el-button>
      </div>
      <p v-if="!discoveryFresh" class="environment-stale" role="status">上次成功读取（<span :title="discovery.observed_at">{{ discoveryLocalTime(discovery.observed_at) }}</span>）已失效：当前条件或读取结果不可用于编辑或保存；请重新读取。</p>
      <el-alert v-if="discoveryFresh&&discovery.failures.length" :title="`有 ${discovery.failures.length} 项读取不完整；其余候选仍可使用，未自动重试。`" type="warning" :closable="false"/>
      <ul v-if="discoveryFresh&&discovery.failures.length" class="environment-discovery-failures">
       <li v-for="(failure,index) in discovery.failures" :key="discoveryFailureKey(failure,index)" :data-failure-resource-id="failure.resource_id||''">
        <span>{{ discoveryFailureSourceLabel(failure.source) }} · <span :title="failure.code||''">{{ discoveryFailureLabel(failure.code) }}</span> · {{ failure.message||'未提供详情' }}</span>
        <small>影响范围：{{ discoveryFailureImpact(failure) }}</small>
        <small>下一步：{{ discoveryFailureNext(failure.code) }}（原始代码 <code>{{ failure.code||'未提供' }}</code>）</small>
        <el-button size="small" :title="`重试${discoveryFailureSourceLabel(failure.source)}`" :loading="reads.busy['retry:'+discoveryFailureKey(failure,index)]" :disabled="reads.busy.discovery" @click="retryDiscoveryFailure(failure,index)">重试此来源</el-button>
        <el-alert v-if="reads.errors['retry:'+discoveryFailureKey(failure,index)]" :title="reads.errors['retry:'+discoveryFailureKey(failure,index)]" type="error" :closable="false"/>
       </li>
      </ul>
      <section v-if="discoveryRecovered.length" aria-label="来源重试恢复的候选">
       <p role="status">来源重试恢复 {{ discoveryRecovered.length }} 个候选（仅重试来源，不改变当前页计数）</p>
       <ul>
        <li v-for="item in discoveryRecovered" :key="item.candidate_id" :data-recovered-id="item.candidate_id">
         <strong>{{ item.display_name }}</strong> · {{ modes[item.mode]||item.mode }} · <span :title="item.kind">{{ discoveryToolLabel(item.kind) }}</span> · {{ discoveryStateLabel(item.state) }} · SDK {{ item.sdk_version||'未上报' }}
         <small>目标 {{ item.targets.join(' / ')||'未上报' }} · 芯片/精度 {{ item.chip_capabilities.map(cap=>cap.chip+'('+cap.precisions.join('/')+')').join('；')||'未上报' }} · 来源 <span :title="item.evidence_source">{{ discoveryEvidenceLabel(item.evidence_source) }}</span> · 时间 <span :title="item.observed_at||''">{{ discoveryLocalTime(item.observed_at) }}</span></small>
         <div v-if="item.selectable&&item.resource_id"><el-button size="small" :title="`编辑已登记资源：${item.display_name}`" :disabled="locked||!!reads.errors.resources||!discoveryCandidateActive(item)" @click="chooseDiscoveredResource(item)">编辑已登记资源</el-button></div>
        </li>
       </ul>
      </section>
      <el-empty v-if="!discovery.items.length" :description="discoveryEmptyText"/>
      <el-button v-if="discoveryFresh&&!discovery.items.length&&discoveryHasFilters&&discovery.total>0&&discovery.matched===0" @click="resetDiscoveryFilters">清除筛选</el-button>
      <ul v-else class="environment-discovery-list">
       <li v-for="item in discovery.items" :key="item.candidate_id" :data-candidate-id="item.candidate_id">
        <strong>{{ item.display_name }}</strong> · {{ modes[item.mode]||item.mode }} · <span :title="item.kind">{{ discoveryToolLabel(item.kind) }}</span>
        <span>｜{{ discoveryStateLabel(item.state) }}｜SDK {{ item.sdk_version||'未上报' }}</span>
        <small>目标 {{ item.targets.join(' / ')||'未上报' }} · 芯片/精度 {{ item.chip_capabilities.map(cap=>cap.chip+'('+cap.precisions.join('/')+')').join('；')||'未上报' }} · 来源 <span :title="item.evidence_source">{{ discoveryEvidenceLabel(item.evidence_source) }}</span> · 时间 <span :title="item.observed_at||''">{{ discoveryLocalTime(item.observed_at) }}</span></small>
        <small v-if="item.reason">原因：{{ item.reason }}</small>
        <div v-if="item.selectable&&item.resource_id"><el-button size="small" :title="`编辑已登记资源：${item.display_name}`" :disabled="locked||!!reads.errors.resources||!discoveryCandidateActive(item)" @click="chooseDiscoveredResource(item)">编辑已登记资源</el-button></div>
        <div v-else-if="item.selectable&&item.mode==='agent'"><el-button size="small" :title="`基于 ${item.display_name} 新增资源（不锁定节点）`" :disabled="locked||!discoveryCandidateActive(item)" @click="startNewFromDiscoveryCandidate(item)">基于此候选新增资源</el-button><small>仅预填 Agent 运行位置与工具链；不锁定节点，保存后仍需显式检测。</small></div>
        <small v-else-if="item.mode==='agent'">节点候选由既有平台调度使用，本页不自动登记或锁定单机。</small>
       </li>
      </ul>
     </template>
    </div>
    <dl v-if="resources.length" class="environment-summary" aria-label="转换资源概览">
     <div><dt>资源</dt><dd>{{ summary.total }}</dd></div>
     <div><dt>检测通过</dt><dd>{{ summary.available }}</dd></div>
     <div><dt>检测未通过</dt><dd :class="{warn:summary.failed>0}">{{ summary.failed }}</dd></div>
     <div><dt>工具不可用</dt><dd>{{ summary.unavailable }}</dd></div>
     <div><dt>检测请求失败</dt><dd>{{ summary.failedRequests }}</dd></div>
     <div><dt>检测中</dt><dd>{{ summary.checking }}</dd></div>
     <div><dt>待检测</dt><dd>{{ summary.notChecked }}</dd></div>
     <div><dt>已过期</dt><dd>{{ summary.expired }}</dd></div>
     <div><dt>待核验</dt><dd :class="{warn:summary.unknown>0}">{{ summary.unknown }}</dd></div>
    </dl>
    <div v-if="resources.length" class="environment-filters">
     <el-select v-model="filterKind" aria-label="按厂商工具链筛选" placeholder="全部厂商工具链" clearable>
      <el-option label="全部厂商工具链" value=""/><el-option v-for="kind in kindsPresent" :key="kind" :label="kinds[kind]||kind" :value="kind"/>
     </el-select>
     <el-select v-model="filterState" aria-label="按检测状态筛选" placeholder="全部检测状态" clearable>
      <el-option label="全部检测状态" value=""/><el-option label="检测通过" value="available"/><el-option label="检测未通过（全部）" value="not_passed"/><el-option label="工具不可用（检测未通过）" value="unavailable"/><el-option label="检测请求失败（检测未通过）" value="failed"/><el-option label="检测中" value="checking"/><el-option label="待检测" value="not_checked"/><el-option label="检测已过期" value="expired"/><el-option label="待核验" value="unknown"/>
     </el-select>
     <span>{{ visibleResources.length }} / {{ resources.length }} 项</span>
    </div>
    <el-skeleton v-if="reads.busy.resources&&!resources.length" :rows="6" animated/>
    <el-empty v-else-if="!resources.length&&!reads.errors.resources" description="暂无转换资源"/>
    <el-empty v-else-if="!visibleResources.length" description="当前筛选没有匹配的转换资源"/>
    <div v-else class="environment-grid">
     <article v-for="row in visibleResources" :key="row.id" class="environment-resource">
      <header><div><h2>{{ row.name||row.id }}</h2><p>{{ kinds[row.kind||'']||row.kind||'未知资源类型' }} · {{ modes[row.mode||'']||row.mode||'运行位置未记录' }}</p></div>
       <el-tag :type="capabilityAssessment(row).qualified?'success':row.detection?.state==='failed'?'danger':'info'" effect="plain">{{ detectionLabel(row) }}</el-tag></header>
      <section class="environment-capability" :data-capability="capabilityAssessment(row).qualified?'confirmed':detectionCategory(row)==='available'?'evidence_incomplete':'unconfirmed'" aria-label="转换组合证据">
       <p class="environment-capability-headline">{{ capabilityAssessment(row).headline }}</p>
       <ul v-if="capabilityAssessment(row).combos.length" class="environment-combos" aria-label="服务端确认的转换组合">
        <li v-for="combo in capabilityAssessment(row).combos" :key="combo.chip"><code>{{ combo.chip }}</code><span>{{ combo.precisions.map(p=>p.toUpperCase()).join(' / ') }}</span></li>
       </ul>
       <p v-if="row.kind==='cambricon'&&capabilityAssessment(row).qualified" class="environment-capability-next">离线编译环境已核验，MLU370-S4 实机待验证。</p>
       <p v-if="capabilityAssessment(row).gap" class="environment-capability-gap">缺证据原因：{{ capabilityAssessment(row).gap }}</p>
       <p v-if="capabilityAssessment(row).next" class="environment-capability-next">下一步：{{ capabilityAssessment(row).next }}</p>
      </section>
      <footer class="environment-actions">
       <el-button :loading="startingId===row.id" :aria-busy="startingId===row.id" :disabled="locked||!!reads.errors.resources||row.detection?.state==='checking'" :title="'触发 '+(row.name||row.id)+' 的工具检测'" @click="check(row,false)">检测</el-button>
       <el-button :loading="readingId===row.id" :aria-busy="readingId===row.id" :disabled="locked" :title="'只读 '+(row.name||row.id)+' 的检测回执'" @click="check(row,true)">读取检测结果</el-button>
       <el-button v-if="!row.builtin" :disabled="locked||!!reads.errors.resources" @click="startEditing(row)">编辑</el-button>
       <el-button v-if="!row.builtin" type="danger" plain :disabled="locked||!!reads.errors.resources" @click="removeResource(row)">删除</el-button>
      </footer>
      <p v-if="checkErrorFor(row)" class="environment-check-error" role="status">{{ checkErrorFor(row) }}</p>
      <details class="environment-resource-details">
       <summary>环境与工具链 · 检测证据</summary>
       <h3>环境与工具链</h3>
       <dl>
        <dt>资源配置</dt><dd>{{ row.builtin?'内置':'已登记' }}</dd>
        <dt>SDK 安装证据</dt><dd>{{ row.version?`已上报版本 ${row.version}`:'未上报版本' }}</dd>
        <dt>工具上报目标</dt><dd>{{ row.targets?.join(' / ')||'未上报' }}</dd>
        <dt>工具上报芯片</dt><dd>{{ row.supported_chips?.join(' / ')||'未上报' }}</dd>
        <dt>{{ row.mode==='agent'?'节点汇总精度（不代表逐节点组合）':'工具上报精度' }}</dt><dd>{{ row.supported_precisions?.join(' / ')||'未上报' }}</dd>
        <template v-if="row.agent_nodes?.length"><dt>服务节点 Agent</dt><dd class="agent-node-evidence">
         <span v-for="node in row.agent_nodes" :key="node.node_id||node.display_name" class="agent-node-row">
          <strong>{{ node.display_name||node.node_id||'未命名节点' }}</strong>
          <small>SDK 版本：{{ node.sdk_version||'未上报' }} · 支持芯片：{{ (node.supported_chips||[]).join(' / ')||'未上报' }}<template v-if="agentNodePrecisionText(node)"> · 支持精度：{{ agentNodePrecisionText(node) }}</template></small>
         </span>
         <small>以上按节点展示各自上报能力；由平台调度候选节点，不锁定单机。</small>
        </dd></template>
       </dl>
       <h3>检测证据</h3>
       <dl>
        <dt>工具检测</dt><dd>{{ detectionLabel(row) }}</dd>
        <dt>最近检测</dt><dd>{{ row.detection?.checked_at||row.last_checked_at||'未记录' }}</dd>
       </dl>
       <p v-if="row.detection?.reason">{{ reasons[row.detection.reason]||row.detection.reason }}</p>
       <p v-if="row.message">{{ row.message }}</p>
       <p v-if="row.detection?.error" role="status">{{ row.detection.error }}</p>
       <p v-if="row.solution">{{ row.solution }}</p>
      </details>
     </article>
    </div>
    <details class="environment-help"><summary>远程工具链接入说明</summary>
     <p>瑞芯微 RKNN-Toolkit2、算能 TPU-MLIR、华为 CANN / ATC 按厂商工具链执行。Windows 主机可执行 ONNX 导出。RKNN 可使用 Linux/WSL2、远程转换服务器或已安装相应工具的服务节点 Agent。</p>
     <p>各验证阶段与交付资格独立，具体结果以转换记录为准。</p>
     <p>删除使用原转换资源删除合同；历史转换任务和产物保护由服务端执行。</p>
    </details>
   </el-tab-pane>
   <el-tab-pane name="catalog" label="厂商与芯片字典">
 <CatalogPreview v-if="catalogOpened" :context="catalogContext" shell-heading/>
   </el-tab-pane>
  </el-tabs>
  <ConversionResourceEditor v-if="editing" :resource="selected" :kinds="kinds" :busy="saving" :error="actionError" @close="closeEditor" @save="save"/>
 </section>
</template>

<style scoped>
.environment-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr));gap:16px;margin:8px 0}
.environment-resource{min-width:0;padding:14px 16px;border:1px solid var(--el-border-color);border-radius:8px;overflow-wrap:anywhere}
.environment-resource header{display:flex;align-items:flex-start;justify-content:space-between;gap:12px}
.environment-resource h2{font-size:1rem;margin:0}.environment-resource p{margin:8px 0}
.environment-resource dl{display:grid;grid-template-columns:auto minmax(0,1fr);gap:6px 12px;margin:12px 0}
.environment-resource dd{margin:0}.environment-resource dt,.environment-note{color:var(--el-text-color-secondary)}
.environment-actions{display:flex;align-items:center;flex-wrap:wrap;gap:8px}.environment-actions :deep(.el-button + .el-button){margin-left:0}
.environment-help{margin:16px 0}.environment-help summary{cursor:pointer}
.environment-summary{display:grid;grid-template-columns:repeat(9,minmax(0,1fr));gap:6px;margin:6px 0}
.environment-summary>div{min-width:0;padding:6px 8px}
.environment-stale{margin:0 0 10px;color:var(--ui-danger);font-size:12px;line-height:1.6}
.environment-check-error{margin:8px 0 0;color:var(--el-color-danger);font-size:12px;line-height:1.6;overflow-wrap:anywhere}
.environment-discovery{display:grid;gap:4px;padding:6px;border:1px solid var(--el-border-color-lighter);border-radius:8px;background:var(--el-fill-color-lighter)}
.environment-discovery > .environment-note{display:flex;flex-wrap:wrap;column-gap:8px;margin:0}
.environment-discovery > .environment-note strong{color:var(--el-text-color-primary)}
.environment-discovery-query{display:flex;flex-wrap:wrap;gap:6px;align-items:center}.environment-discovery-query .el-select{width:170px}.environment-discovery-query .el-input{width:200px}
.environment-discovery-list{list-style:none;margin:0;padding:0;display:grid;gap:8px}.environment-discovery-list li{display:grid;gap:3px;padding:10px;background:var(--el-bg-color);border:1px solid var(--el-border-color-lighter);border-radius:6px;overflow-wrap:anywhere}.environment-discovery-list small{color:var(--el-text-color-secondary);line-height:1.5}
.environment-summary>div{background:var(--el-bg-color);border:1px solid var(--el-border-color);border-radius:8px}
.environment-summary dt{font-size:12px;color:var(--el-text-color-secondary)}
.environment-summary dd{margin:2px 0 0;font-size:20px;font-weight:650;line-height:1.2;font-variant-numeric:tabular-nums}
.environment-summary dd.warn{color:var(--el-color-warning)}
.environment-capability{margin:8px 0;padding:8px 10px;border:1px solid var(--el-border-color-lighter);border-radius:6px;background:var(--el-fill-color-light)}
.environment-capability p{margin:0 0 4px;line-height:1.5;overflow-wrap:anywhere}
.environment-capability p:last-child{margin-bottom:0}
.environment-capability-headline{font-weight:600}
.environment-capability-gap,.environment-capability-next{font-size:12px;color:var(--el-text-color-secondary)}
.environment-capability-next{color:var(--el-text-color-regular)}
.environment-combos{display:flex;flex-wrap:wrap;gap:6px;list-style:none;margin:4px 0 6px;padding:0}
.environment-combos li{display:flex;align-items:center;gap:6px;padding:1px 7px;border:1px solid var(--el-border-color);border-radius:4px;background:var(--el-bg-color);line-height:1.6}
.environment-combos code{font-weight:600}
.environment-resource-details{margin:10px 0 0;padding-top:8px;border-top:1px solid var(--el-border-color-lighter)}
.environment-resource-details>summary{cursor:pointer;color:var(--el-text-color-secondary);font-size:12px;line-height:1.6}
.environment-resource-details>summary:focus-visible{outline:2px solid var(--el-color-primary);outline-offset:2px}
.environment-filters{display:flex;align-items:center;flex-wrap:wrap;gap:8px;margin:0 0 4px;font-size:12px;color:var(--el-text-color-secondary)}
.environment-filters .el-select{width:180px}
.environment-resource h3{margin:12px 0 4px;font-size:13px;color:var(--el-text-color-secondary);font-weight:600}
.agent-node-evidence{display:grid;gap:4px}.agent-node-row{display:grid;gap:2px}.agent-node-row small{color:var(--el-text-color-secondary);font-weight:400}
</style>

<style scoped>
.environment-note{font-size:13px;line-height:1.6;overflow-wrap:anywhere}.environment-resource{background:var(--workspace-surface,var(--el-bg-color))}.environment-resource dl{line-height:1.5}.environment-resource dd{overflow-wrap:anywhere}.environment-help{padding:12px;border:1px solid var(--el-border-color-light);border-radius:8px;background:var(--el-fill-color-light)}.environment-help summary:focus-visible{outline:2px solid var(--el-color-primary);outline-offset:3px}.environment-filters{padding:6px 8px;border:1px solid var(--el-border-color-light);border-radius:8px;background:var(--el-fill-color-light)}
@media(max-width:600px){.environment-grid{gap:10px}.environment-resource{padding:12px}.environment-filters .el-select{width:100%}}
</style>
