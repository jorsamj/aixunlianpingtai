<script setup lang="ts">
import {computed,onBeforeUnmount,reactive,ref} from 'vue';
import {useRoute,useRouter} from 'vue-router';
import {browseError} from '../api/model-browse';
import {useReadScope} from '../composables/useReadScope';
import ReadOnlyFacts from '../components/ReadOnlyFacts.vue';
import {request} from './http';
import {storageHealthLabel} from './storage-management';
import {readWorkspaceSession,useWorkspace,workspaceActorKey} from './main';
import {syncStatusLabel as syncLabel,syncStatusTone as syncTone,useChanglianSync} from './changlian-sync';
interface CredentialState {configured?:boolean;masked?:string;available?:boolean;error?:string;backend?:string;writable?:boolean;environment_name?:string}
interface PlatformConfig {
  schema_version?:string|null;mode?:string;provider?:string;provider_name?:string;base_url?:string;
  auto_sync_enabled?:boolean;auto_sync_interval_seconds?:number;auto_sync_schedule_local_times?:string[];
  auto_sync_timezone?:string;auto_publish_enabled?:boolean;auth_mode?:string;business_auth_mode?:string;
  credentials?:CredentialState;endpoints?:Record<string,string>;updated_at?:string|null;
  last_sync?:{status?:string;sync_type?:string;started_at?:string|null;finished_at?:string|null;error?:string;detail?:string}|null;
  cache?:{synced_at?:string|null;master_data_digest?:string;category_count?:number;product_count?:number;analysis_count?:number;compute_platform_count?:number};
  api_document_summary?:{total?:number;wired?:number;documented?:number;reference?:number};
}
interface TargetMapping {compute_platform_id?:string;chip_code?:string;chip_mappings?:Record<string,string>;enabled?:boolean;local_vendor_id?:string}
interface LocalVendor {id:string;name?:string;enabled?:boolean;template_id?:string}
interface LocalChip {id:string;name?:string;sdk_code?:string;vendor_id?:string;enabled?:boolean}
interface StorageSource {id:string;name?:string;type?:string;enabled?:boolean;is_default?:boolean;health_status?:string;health_message?:string;secret_configured?:boolean;secret_masked?:string}
interface ComputePlatformRow {computePlatformId?:string|number;computePlatformName?:string;computePlatformCode?:string;parentId?:string|number|null;delFlag?:string|number|null;id?:string;name?:string;code?:string}
interface PublishConfigBody {
  ok:boolean;
  config?:{publish_original_model?:boolean;mapping_revision?:number;mapping_history?:unknown[];target_mappings?:Record<string,TargetMapping>;version_list_by_product?:string;weight_list_by_version?:string;updated_at?:string|null};
  storage_sources?:StorageSource[];compute_platforms?:ComputePlatformRow[];
  chip_dictionary?:Record<string,string[]>;
  local_catalog?:{revision?:number;vendors?:LocalVendor[];chips?:LocalChip[]};
  mapping_diagnostics?:{vendors?:Record<string,{status?:string;reason?:string}>;legacy_proposals?:{legacy_target?:string;local_vendor_id?:string;status?:string;reason?:string}[]};
}
const props=defineProps<{projectId:string}>();
const route=useRoute(),router=useRouter();
const sections={connection:'连接配置',sync:'同步与日志',publish:'发布与对账',migration:'迁移'};
const currentSection=computed(()=>Object.hasOwn(sections,String(route.query.section))?String(route.query.section):'connection');
function setSection(section:string){
 void router.replace({query:{...route.query,section:section==='connection'?undefined:section}});
}
const controller=new AbortController();
onBeforeUnmount(()=>{controller.abort();sync.stop()});
const reads=useReadScope(controller);
const config=ref<PlatformConfig|null>(null),publish=ref<PublishConfigBody|null>(null),platformUpdated=ref('');
const publishUpdated=ref('');
const editing=ref(false),saving=ref(false),writeError=ref(''),notice=ref('');
const form=reactive({base_url:'',access_key:'',access_secret:''});
interface ConnectionStep {key:string;name:string;status:string;count?:number;detail?:string}
const workspace=useWorkspace(),actor=workspace.actorKey,platformRoot='/api/v63/external-algorithm-platform';
const projectQuery='?project_id='+encodeURIComponent(props.projectId);
const sync=useChanglianSync(props.projectId,actor);
const {operation,history:syncHistory,pending:syncPending,reading:syncReading,submitting:syncSubmitting,
 historyReading:syncHistoryReading,readError:syncReadError,actionError:syncActionError,
  historyError:syncHistoryError,historyUpdated:syncHistoryUpdated,syncActive}=sync;
const syncError=computed(()=>syncActionError.value||syncReadError.value);
function readSync(){return sync.requestStatus()}
function readSyncHistory(){return sync.loadHistory()}
const steps=ref<ConnectionStep[]>([]),operationError=ref('');
const runningAction=ref('');
// Sync history is a bounded, read-only server view; it never triggers a sync.
// PT download truth is a read-only classification from the existing owner; this
// panel never starts a download or an upload.
const weightStatus=ref<{storageConfigured:boolean;counts:Record<string,number>;items:Record<string,unknown>[]}|null>(null);
const logSummaryUpdated=ref(''),logsUpdated=ref('');
const weightUpdated=ref('');
const weightStateLabels:Record<string,string>={DONE:'已完成',NEEDS_DOWNLOAD:'待下载',NEEDS_UPLOAD:'待上传',STORAGE_UNCONFIGURED:'存储未配置',LOCAL_MISSING:'本地缺失',UNCLASSIFIED:'未分类'};
function readWeightStatus(){
 void reads.run('weightStatus',signal=>request<{ok:boolean;storage_configured?:boolean;counts?:Record<string,number>;items?:Record<string,unknown>[]}>(
  `${platformRoot}/projects/${encodeURIComponent(props.projectId)}/external-weights/status`,{signal}).then(value=>{
   if(value?.ok!==true)throw new Error('PT 下载状态不可用');
   if(!Array.isArray(value.items)||!value.counts||typeof value.counts!=='object')throw new Error('PT 下载状态响应格式无效');
   return {storageConfigured:value.storage_configured===true,counts:value.counts,
    items:value.items.filter(row=>row&&typeof row==='object')};
  }),value=>{weightStatus.value=value;weightUpdated.value=new Date().toLocaleTimeString('zh-CN',{hour12:false})});
}
// Interaction logs are metadata only: request/response bodies are never rendered
// here, so a credential that leaked into an audit body cannot be echoed by the UI.
const interactionLogs=ref<Record<string, unknown>[]>([]),interactionSummary=ref<{hours:number;total:number;success:number;failed:number;unknown:number;avg_duration_ms:number}|null>(null);
const interactionStatus=ref('');
function readInteractionLogs(){
  void reads.run('logSummary',signal=>request<{ok:boolean;summary?:typeof interactionSummary.value}>(
  platformRoot+'/interaction-logs/summary?hours=24',{signal}).then(value=>{
   if(value.ok!==true||!value.summary)throw new Error('交互日志汇总不可用');
   return value.summary;
  }),value=>{interactionSummary.value=value;logSummaryUpdated.value=new Date().toLocaleTimeString('zh-CN',{hour12:false})});
 const query=new URLSearchParams({limit:'30'});
 if(interactionStatus.value)query.set('status',interactionStatus.value);
 void reads.run('logs',signal=>request<{ok:boolean;items?:Record<string, unknown>[]}>(
  platformRoot+'/interaction-logs?'+query,{signal}).then(value=>{
   if(value.ok!==true||!Array.isArray(value.items))throw new Error('交互日志响应格式无效');
   return value.items.filter(row=>row&&typeof row==='object');
  }),value=>{interactionLogs.value=value;logsUpdated.value=new Date().toLocaleTimeString('zh-CN',{hour12:false})});
}
async function runPlatformAction(action:'test'|'diagnostics'|'sync'){
 if(!savedConnectionReady.value||editing.value||saving.value||runningAction.value||!actor)return;
 if(action==='sync'&&(syncActive.value||syncPending.value!==null||!window.confirm('从新畅联同步当前项目主数据？')))return;
 runningAction.value=action;operationError.value='';
 try{
  if(workspaceActorKey(await readWorkspaceSession(controller.signal))!==actor)throw new Error('会话已变化，请重新打开平台对接');
  if(action==='sync')await sync.start();
  else{
   steps.value=[];
   const result=await request<{steps?:ConnectionStep[]}>(platformRoot+'/'+action,{method:'POST',signal:controller.signal},120000);
   if(!Array.isArray(result.steps))throw new Error('测试没有返回可核验步骤');
   steps.value=result.steps;
  }
 }catch(cause){if(!controller.signal.aborted)operationError.value=safe((cause as Error).message)}
 finally{runningAction.value=''}
}

const date=(value?:string|null)=>value?String(value).replace('T',' ').slice(0,19):'未提供';
// Provider/OSS/storage errors can embed addresses, tokens or local paths; hide
// them before rendering, exactly as the legacy delivery/config projections do.
function safe(value:unknown){
 return String(value??'').replace(/https?:\/\/\S+/g,'[地址已隐藏]')
  .replace(/(?:Bearer\s+)[^\s,;]+/gi,'Bearer [已隐藏]')
  .replace(/(token|password|secret|api[_-]?key|authorization)["']?\s*[:=]\s*[^\s,;}]+/gi,'$1=[已隐藏]')
  .replace(/[A-Za-z]:[\\/][^\s,;]+|(?:\/[\w.\-]+){2,}/g,'[路径已隐藏]').slice(0,800);
}
const external=computed(()=>config.value?.mode==='external');
const credential=computed<CredentialState>(()=>config.value?.credentials||{});
const credentialManaged=computed(()=>credential.value.backend==='environment');
const credentialUnavailable=computed(()=>credential.value.available===false);
const credentialText=computed(()=>{
 const value=credential.value;
 if(value.available===false)return '安全存储不可用';
 if(value.configured)return `已配置（${value.masked||'已保存'}）`;
 return '未配置';
});
// Same save -> locked -> edit -> save product contract as the original page.
const savedConnectionReady=computed(()=>external.value&&!!String(config.value?.base_url||'').trim()&&credential.value.configured===true);
const locked=computed(()=>savedConnectionReady.value&&!editing.value);
const modeLabel=computed(()=>external.value?'外部平台对接模式':'独立部署模式');
// Outcome tone keeps the four business results apart; an unknown result stays
// neutral because the original request identity must be queried first.
const syncToneLabel=(value?:string|null)=>['partial','partial_success'].includes(String(value||''))?'部分成功':syncLabel(value);
const statusFacts=computed(()=>[
 ['对接模式',modeLabel.value],
 ['凭据状态',credentialText.value],
 ['最近同步',config.value?.last_sync?`${syncToneLabel(config.value.last_sync.status)} · ${config.value.last_sync.finished_at||config.value.last_sync.started_at||'时间未提供'}`:'尚无同步记录'],
 ['待核验同步',syncPending.value!==null?'存在未确认的同步提交，请先核对原任务':'无'],
]);
const autoSync=ref(false),autoPublish=ref(false);
const autoSnapshot=ref({sync:false,publish:false});
function applyAutoState(value:PlatformConfig|null){
 const sync=value?.auto_sync_enabled===true,publish=value?.auto_publish_enabled===true;
 autoSync.value=sync;autoPublish.value=publish;autoSnapshot.value={sync,publish};
}
function resetForm(){
 form.base_url=String(config.value?.base_url||'');
 form.access_key='';
 form.access_secret='';
 applyAutoState(config.value);
}
function loadPlatform(){
 void reads.run('platform',signal=>request<{ok:boolean;config:PlatformConfig}>('/api/v63/external-algorithm-platform/config',{signal}).then(body=>{
  if(body?.ok!==true||!body.config)throw new Error('平台配置响应格式无效');
  return body.config;
 }),value=>{config.value=value;platformUpdated.value=new Date().toLocaleTimeString('zh-CN',{hour12:false});if(!editing.value)resetForm()});
}
function loadPublish(){ void reads.run('publish',signal=>request<PublishConfigBody>('/api/v64/external-publish/config',{signal}).then(body=>{
  if(body?.ok!==true||!body.config)throw new Error('交付映射配置响应格式无效');
  return body;
 }),value=>{publish.value=value;publishUpdated.value=new Date().toLocaleTimeString('zh-CN',{hour12:false})});
}
async function toggleMapping(row:{key:string;label:string;enabled:boolean}){
 if(saving.value||!publish.value?.config)return;
 saving.value=true;writeError.value='';notice.value='';
 const mapping=publish.value.config.target_mappings?.[row.key]||{};
 try{
  const body={expected_revision:publish.value.config.mapping_revision,target_mappings:{[row.key]:{...mapping,enabled:!row.enabled}}};
  const saved=await request<{ok:boolean;config:Record<string,unknown>}>(`/api/v64/external-publish/config`,{method:'PUT',body:JSON.stringify(body)});
  if(saved?.ok!==true||!saved.config)throw new Error('映射保存结果未返回权威配置，请刷新核对');
  notice.value=`${row.label}映射已${row.enabled?'停用':'启用'}。`;
  loadPublish();
 }catch(e){writeError.value=`映射保存失败：${e instanceof Error?e.message:'未知错误'}`}
 finally{saving.value=false}
}
const mappingEdit=ref<{key:string;platform:string;chip:string;chips:Record<string,string>;advanced:boolean;advancedJson:string;revision:number;catalogRevision?:number}|null>(null),mappingSaving=ref(false),mappingDraftNotice=ref('');
function parseChipMappings(text:string):Record<string,string>{
 const parsed=JSON.parse(text||'{}');
 if(!parsed||typeof parsed!=='object'||Array.isArray(parsed)||Object.values(parsed).some(value=>typeof value!=='string'))throw new Error('芯片绑定必须是本地ID到远端ID的字符串对象');
 return Object.fromEntries(Object.entries(parsed as Record<string,string>).sort(([left],[right])=>left.localeCompare(right)));
}
function editMapping(row:{key:string},prefill?:TargetMapping){
 const current=prefill||publish.value?.config?.target_mappings?.[row.key]||{};
 const config=publish.value?.config||{};
 const chips={...current.chip_mappings||{}};
 mappingDraftNotice.value='';
 mappingEdit.value={key:row.key,platform:String(current.compute_platform_id||''),chip:String(current.chip_code||''),chips,advanced:false,advancedJson:JSON.stringify(chips,null,2),revision:Number(config.mapping_revision||0),catalogRevision:publish.value?.local_catalog?.revision};
}
function adoptLegacyProposal(row:{key:string},proposal:{local_vendor_id?:string;status?:string;mapping?:TargetMapping}){
 if(proposal.status!=='READY'||!proposal.mapping)return;
 editMapping(row,{...proposal.mapping,local_vendor_id:proposal.local_vendor_id||row.key.slice(7)});
 mappingDraftNotice.value='已放入旧绑定草稿，尚未保存；请核对本地目录与外部平台后明确保存。';
}
async function restoreMappingDraft(){
 const edit=mappingEdit.value;
 if(!edit)return;
 let latest:PublishConfigBody;
 try{
  latest=await request<PublishConfigBody>('/api/v64/external-publish/config',{signal:controller.signal});
  if(latest?.ok!==true||!latest.config)throw new Error('交付映射配置响应格式无效');
 }catch(cause){writeError.value=`重新核验最新配置失败：${browseError(cause)}`;return}
 const config=latest.config;
 if(Number(config.mapping_revision||0)!==edit.revision){
  writeError.value='交付映射已被其他操作更新；请先重新加载最新配置并核对差异，不能静默覆盖。';
  return;
 }
 if(edit.catalogRevision!==undefined&&latest.local_catalog?.revision!==edit.catalogRevision){
  writeError.value='本地厂商芯片字典已变化；请先重新加载最新配置并核对差异，不能静默覆盖。';
  return;
 }
 publish.value=latest;
 const history=Array.isArray(config.mapping_history)?config.mapping_history:[];
 const previous=history.length?history[history.length-1] as {revision?:number;target_mappings?:Record<string,TargetMapping>}:null;
 const restored=previous?.target_mappings?.[edit.key];
 if(!previous||!restored){writeError.value='上一版交付映射不包含当前映射，无法安全恢复草稿。';return}
 edit.platform=String(restored.compute_platform_id||'');
 edit.chip=String(restored.chip_code||'');
 edit.chips={...restored.chip_mappings||{}};
 edit.advancedJson=JSON.stringify(edit.chips,null,2);
 edit.advanced=false;
 mappingDraftNotice.value=`已恢复上一版（revision ${previous.revision??'未提供'}）当前映射为草稿，尚未保存；其他厂商映射未改动。`;
 writeError.value='';
}
async function reloadMappingConfig(){
 const edit=mappingEdit.value;
 if(!edit)return;
 try{
  const body=await request<PublishConfigBody>('/api/v64/external-publish/config',{signal:controller.signal});
  if(body?.ok!==true||!body.config)throw new Error('交付映射配置响应格式无效');
  publish.value=body;
  edit.revision=Number(body.config.mapping_revision||0);
  edit.catalogRevision=body.local_catalog?.revision;
  const current=body.config.target_mappings?.[edit.key]||{};
  if(edit.key.startsWith('vendor:')&&String(current.compute_platform_id||'')&&
    (String(current.compute_platform_id||'')!==edit.platform||
     JSON.stringify(current.chip_mappings||{})!==JSON.stringify(edit.chips))){
    mappingDraftNotice.value='已重新加载当前字典与配置；服务端映射与当前草稿存在差异，请核对后决定是否保存。';
  }else mappingDraftNotice.value='已重新加载最新配置版本；请核对草稿后明确保存。';
  writeError.value='';
 }catch(cause){writeError.value=`重新加载配置失败：${browseError(cause)}`}
}
function setChipBinding(localId:string,value:string){
 const edit=mappingEdit.value;if(!edit)return;
 const next={...edit.chips},remote=String(value||'').trim();
 if(remote)next[localId]=remote;else delete next[localId];
 edit.chips=next;
}
function onChipBindingChange(localId:string,value:unknown){
 setChipBinding(localId,typeof value==='string'?value:'');
}
function toggleAdvanced(){
 const edit=mappingEdit.value;if(!edit)return;
 if(edit.advanced){
  try{edit.chips=parseChipMappings(edit.advancedJson)}
  catch(e){writeError.value=`芯片绑定 JSON 无效：${e instanceof Error?e.message:'格式错误'}`;return}
 }else{
  edit.advancedJson=JSON.stringify(edit.chips,null,2);
 }
 edit.advanced=!edit.advanced;
}
async function saveMappingEdit(){
 if(!mappingEdit.value||mappingSaving.value||!publish.value?.config)return;
 mappingSaving.value=true;writeError.value='';notice.value='';
 const edit=mappingEdit.value,current=publish.value.config.target_mappings?.[edit.key]||{};
 try{
  let chipMappings:Record<string,string>;
  try{chipMappings=edit.advanced?parseChipMappings(edit.advancedJson):Object.fromEntries(Object.entries(edit.chips).map(([localId,remoteId])=>[localId,String(remoteId||'').trim()]).filter(([,remoteId])=>remoteId).sort(([left],[right])=>left.localeCompare(right)));}catch(e){throw new Error(`芯片绑定 JSON 无效：${e instanceof Error?e.message:'格式错误'}`)}
  const body:Record<string,unknown>={expected_revision:edit.revision,target_mappings:{[edit.key]:{...current,compute_platform_id:edit.platform.trim(),chip_code:edit.chip.trim(),chip_mappings:chipMappings,...(edit.key.startsWith('vendor:')?{local_vendor_id:edit.key.slice(7)}:{})}}};
  if(edit.catalogRevision!==undefined)body.expected_catalog_revision=edit.catalogRevision;
  const saved=await request<{ok:boolean;config:Record<string,unknown>}>(`/api/v64/external-publish/config`,{method:'PUT',body:JSON.stringify(body)});
  if(saved?.ok!==true||!saved.config)throw new Error('映射保存结果未返回权威配置，请刷新核对');
  const savedMapping=(saved.config.target_mappings as Record<string,{compute_platform_id?:string;chip_code?:string;chip_mappings?:Record<string,string>}>|undefined)?.[edit.key];
  if(!savedMapping||String(savedMapping.compute_platform_id||'')!==edit.platform.trim()||String(savedMapping.chip_code||'')!==edit.chip.trim()||JSON.stringify(Object.fromEntries(Object.entries(savedMapping.chip_mappings||{}).sort(([left],[right])=>left.localeCompare(right))))!==JSON.stringify(chipMappings))throw new Error('映射保存响应与提交目标/芯片绑定不一致，请刷新核对');
  notice.value=`映射 ${edit.key} 的目标与芯片编码已保存。`;mappingEdit.value=null;loadPublish();
 }catch(e){writeError.value=`映射保存失败：${e instanceof Error?e.message:'未知错误'}`}
 finally{mappingSaving.value=false}
}
function load(){loadPlatform();loadPublish()}
load();
sync.resume();
void readSync();
void readSyncHistory();
void readInteractionLogs();
void readPublishReconciliation();
void readWeightStatus();
// Publish reconciliation: local model artifacts that are not bound to any
// algorithm version yet. This is a server-owned read; it never publishes.
const publishPending=ref<{total:number;items:Record<string, unknown>[];hasNext:boolean}|null>(null),publishPendingUpdated=ref('');
function readPublishReconciliation(){
 void reads.run('publishPending',signal=>request<{ok:boolean;items?:Record<string, unknown>[];total?:number;has_next?:boolean}>(
  `/api/v12/projects/${encodeURIComponent(props.projectId)}/publish/pending?page=1&page_size=20`,{signal}).then(value=>{
   if(value.ok!==true||!Array.isArray(value.items))throw new Error('发布对账响应格式无效');
   const total=Number(value.total);
   if(!Number.isFinite(total)||total<0)throw new Error('发布对账总数无效');
   return {total,items:value.items.filter(row=>row&&typeof row==='object'),hasNext:value.has_next===true};
 }),value=>{publishPending.value=value;publishPendingUpdated.value=new Date().toLocaleTimeString('zh-CN',{hour12:false})});
}
function startEdit(){editing.value=true;writeError.value='';notice.value='';resetForm()}
function cancelEdit(){editing.value=false;writeError.value='';notice.value='';resetForm()}
async function save(){
 if(saving.value||locked.value)return;
 const mode=external.value?'external':'local';
 // Contract-compatible with the original save payload: same field names, same
 // blank-secret semantics and the server-provided endpoint map unchanged.
 const body={mode,provider:'changlian',base_url:form.base_url.trim(),
  auto_sync_enabled:autoSync.value,auto_publish_enabled:autoPublish.value,
  access_key:form.access_key.trim()||null,access_secret:form.access_secret||null,
  endpoints:config.value?.endpoints||{}};
 saving.value=true;writeError.value='';notice.value='';
 try{
  const saved=await request<{ok:boolean;config:PlatformConfig}>('/api/v63/external-algorithm-platform/config',{method:'PUT',body:JSON.stringify(body)});
  if(saved?.ok!==true||!saved.config)throw new Error('保存结果未返回权威配置，请刷新核对');
  config.value=saved.config;
  applyAutoState(saved.config);
  editing.value=false;resetForm();
  notice.value='平台对接配置已保存并锁定，后续将持续使用此配置';
 }catch(cause){if(!controller.signal.aborted){writeError.value=browseError(cause);
  // A failed save must not leave the switches claiming a state the server
  // never accepted.
  autoSync.value=autoSnapshot.value.sync;autoPublish.value=autoSnapshot.value.publish;}}
 finally{saving.value=false}
}
const configurationFacts=computed<[string,unknown][]>(()=>{
 const value=config.value;
 if(!value)return[];
 return [
  ['运行模式',`${modeLabel.value}（${value.mode||'未提供'}）`],
  ['提供方',value.provider_name||value.provider],
  ['API 服务地址',value.base_url],
  ['配置更新时间',date(value.updated_at)],
  ['自动同步',value.auto_sync_enabled],
  ['同步计划',(value.auto_sync_schedule_local_times||[]).join(' / ')||'未提供'],
  ['同步时区',value.auto_sync_timezone],
  ['自动发布',value.auto_publish_enabled],
  ['应用鉴权模式',value.auth_mode],
  ['业务鉴权模式',value.business_auth_mode],
  ['凭据状态',credentialText.value],
  ['凭据存储后端',credential.value.backend],
  ['字段级配置版本',value.schema_version],
 ];
});
const syncFacts=computed<[string,unknown][]>(()=>{
 const value=config.value?.last_sync;
 if(!value)return[];
 return [['最近同步结果',syncLabel(value.status)],['同步方式',value.sync_type==='manual'?'手动':'自动'],['开始时间',date(value.started_at)],['完成时间',date(value.finished_at)],['同步错误',value.error?safe(value.error):value.error],['同步详情',value.detail?safe(value.detail):value.detail]];
});
const cacheFacts=computed<[string,unknown][]>(()=>{
 const value=config.value?.cache||{};
 return [['主数据同步时间',date(value.synced_at)],['主数据摘要',value.master_data_digest],['算法品目',value.category_count],['算法产品',value.product_count],['分析方式',value.analysis_count],['算力环境',value.compute_platform_count]];
});
const endpointRows=computed(()=>Object.entries(config.value?.endpoints||{}).map(([key,path])=>({key,path})));
const mappingLabels:Record<string,string>={original:'通用原始模型',onnx:'通用 ONNX',paddle_inference:'Paddle Inference',tensorrt:'NVIDIA TensorRT',ascend:'华为昇腾',rockchip:'瑞芯微',sophon:'算能',cambricon:'寒武纪 MagicMind'};
const mappingStatus:Record<string,string>={BOUND:'已绑定',DISABLED:'已停用',INVALID:'映射无效',UNBOUND:'未绑定',REVIEW:'待核对',READY:'可采用'};
function platformIndex(rows:ComputePlatformRow[]){
 const index=new Map<string,ComputePlatformRow>();
 for(const row of rows){const id=String(row.computePlatformId??row.id??'').trim();if(id&&!index.has(id))index.set(id,row)}
 return index;
}
function platformPath(id?:string|null){
 const value=String(id||'').trim();
 if(!value)return '未绑定';
 const index=platformIndex(publish.value?.compute_platforms||[]),row=index.get(value);
 if(!row)return `ID ${value}（当前主数据未同步或已失效）`;
 const names=[String(row.computePlatformName||row.name||value)],seen=new Set([value]);
 let parent=String(row.parentId??'').trim().replace(/^(0|-1)$/,'');
 for(let depth=0;parent&&index.has(parent)&&!seen.has(parent)&&depth<8;depth+=1){
  const item=index.get(parent) as ComputePlatformRow;
  seen.add(parent);names.unshift(String(item.computePlatformName||item.name||parent));
  parent=String(item.parentId??'').trim().replace(/^(0|-1)$/,'');
 }
 const deleted=row.delFlag!=null&&String(row.delFlag)!=='0';
 return `${names.join(' / ')}${deleted?'（已删除/停用）':''} · ID ${value}`;
}
function chipLabel(localId:string){
 const chip=(publish.value?.local_catalog?.chips||[]).find(row=>row.id===localId);
 if(!chip)return `本地芯片 ${localId}（本地字典缺失）`;
 const vendor=(publish.value?.local_catalog?.vendors||[]).find(row=>row.id===chip.vendor_id);
 return `${vendor?.name||chip.vendor_id||'厂商未提供'} / ${chip.name||chip.id}${chip.sdk_code?`（${chip.sdk_code}）`:''}`;
}
const mappingRows=computed(()=>{
 const mappings=publish.value?.config?.target_mappings||{};
 const vendors=publish.value?.local_catalog?.vendors||[];
 const keys:string[]=[...Object.keys(mappingLabels)];
 for(const vendor of vendors)if(!keys.includes('vendor:'+vendor.id))keys.push('vendor:'+vendor.id);
 for(const key of Object.keys(mappings))if(!keys.includes(key))keys.push(key);
 return keys.map(key=>{
  const mapping=mappings[key]||{};
  const vendor=key.startsWith('vendor:')?vendors.find(row=>row.id===key.slice(7)):undefined;
  const chips=Object.entries(mapping.chip_mappings||{}).map(([localId,remoteId])=>({localId,local:chipLabel(localId),remote:platformPath(remoteId)}));
  const diagnostic=vendor?((publish.value?.mapping_diagnostics?.vendors||{})[vendor.id]||{status:'UNBOUND',reason:'待配置'}):undefined;
  const proposal=key.startsWith('vendor:')?(publish.value?.mapping_diagnostics?.legacy_proposals||[]).find(item=>item.local_vendor_id===key.slice(7)):undefined;
  const configured=!!mapping.compute_platform_id||Object.keys(mapping.chip_mappings||{}).length>0;
  return {key,label:mappingLabels[key]||vendor?.name||key,enabled:mapping.enabled!==false,
   configured,isVendor:!!key.startsWith('vendor:'),vendorDisabled:vendor?.enabled===false,
   platform:configured?platformPath(mapping.compute_platform_id):'待配置',chip:mapping.chip_code||'',chips,diagnostic,proposal};
 });
});
const mappingEditLabel=computed(()=>mappingRows.value.find(row=>row.key===mappingEdit.value?.key)?.label||mappingEdit.value?.key||'');
const platformOptions=computed(()=>(publish.value?.compute_platforms||[]).map(row=>({value:String(row.computePlatformId??row.id??''),label:String(row.computePlatformName??row.name??row.code??row.id??'')})).filter(row=>row.value));
const platformChoiceOptions=computed(()=>[...platformIndex(publish.value?.compute_platforms||[]).keys()].map(id=>({value:id,label:platformPath(id)})));
const platformRows=computed(()=>publish.value?.compute_platforms||[]);
function platformParentId(row:ComputePlatformRow){return String(row.parentId??'').trim().replace(/^(0|-1)$/,'')}
function platformNodeActive(row:ComputePlatformRow){return String(row.delFlag??'0')!=='1'}
function platformNodeId(row:ComputePlatformRow){return String(row.computePlatformId??row.id??'').trim()}
function platformHasChildren(id:string){return platformRows.value.some(row=>platformParentId(row)===id)}
const editPlatformOptions=computed(()=>{
 const edit=mappingEdit.value;if(!edit)return[];
 const vendorRow=edit.key.startsWith('vendor:');
 const rows=platformRows.value.filter(row=>platformNodeActive(row)&&
   (!vendorRow||!platformParentId(row)||platformNodeId(row)===edit.platform)&&platformNodeId(row));
 const options=rows.map(row=>({value:platformNodeId(row),label:platformPath(platformNodeId(row))}));
 if(edit.platform&&!options.some(option=>option.value===edit.platform))
  options.unshift({value:edit.platform,label:`原配置 ID ${edit.platform}（当前字典缺失或失效，需重新确认）`});
 return options;
});
function platformChildChoices(parent:string){
 if(!parent)return[] as {value:string;label:string}[];
 const rows=platformRows.value.filter(row=>{
  if(!platformNodeActive(row)||platformNodeId(row)===parent||platformHasChildren(platformNodeId(row)))return false;
  let current=row;const seen=new Set<string>();
  for(let depth=0;depth<8;depth+=1){
   const up=platformParentId(current);
   if(!up||seen.has(up))return false;
   if(up===parent)return true;
   seen.add(up);
   const next=platformIndex(platformRows.value).get(up);
   if(!next)return false;
   current=next;
  }
  return false;
 });
 return rows.map(row=>({value:platformNodeId(row),label:platformPath(platformNodeId(row))}));
}
const editChildChoices=computed(()=>platformChildChoices(mappingEdit.value?.platform||''));
const editChipSelections=computed(()=>mappingEdit.value?.chips||{});
const editableChips=computed(()=>{
 const edit=mappingEdit.value;if(!edit)return[];
 const vendorId=edit.key.startsWith('vendor:')?edit.key.slice(7):'';
 const catalog=publish.value?.local_catalog?.chips||[];
 const list=vendorId?catalog.filter(chip=>chip.vendor_id===vendorId):
   catalog.filter(chip=>Object.prototype.hasOwnProperty.call(edit.chips,chip.id));
 return list.map(chip=>({id:chip.id,label:chipLabel(chip.id)+(chip.enabled===false?' · 已停用（历史绑定只读）':''),disabled:chip.enabled===false}));
});
const editableHistoricalChips=computed(()=>{
 const edit=mappingEdit.value;if(!edit)return[];
 const known=new Set((publish.value?.local_catalog?.chips||[]).map(chip=>chip.id));
 return Object.entries(edit.chips).filter(([id])=>!known.has(id)).map(([id,remote])=>({id,remote:platformPath(remote)}));
});
const chipOptions=computed(()=>[...new Set(Object.values(publish.value?.chip_dictionary||{}).flat().filter(value=>typeof value==='string'))].sort());
const mappingFacts=computed<[string,unknown][]>(()=>{
 const value=publish.value?.config;
 if(!value)return[];
 return [
  ['映射版本',value.mapping_revision],
  ['本地字典版本',publish.value?.local_catalog?.revision],
  ['发布原始模型',value.publish_original_model],
  ['版本列表接口',value.version_list_by_product],
  ['权重列表接口',value.weight_list_by_version],
  ['映射历史条数',Array.isArray(value.mapping_history)?value.mapping_history.length:undefined],
  ['配置更新时间',date(value.updated_at)],
 ];
});
</script>
<template>
 <section aria-label="外部平台配置（原生只读与既有保存契约）">
  <div class="page-toolbar">
   <div>
    <el-button class="workspace-action-ghost" :loading="reads.busy.platform||reads.busy.publish" @click="load">刷新对接配置</el-button>
    <router-link :to="{name:'external-migration',params:{projectId}}">新畅联迁移</router-link>
   </div>
  </div>

  <nav class="workspace-section-nav" aria-label="平台对接分区">
   <el-button v-for="(title,key) in sections" :key="key" text :aria-current="currentSection===key?'page':undefined" @click="setSection(key)">{{title}}</el-button>
  </nav>
  <el-alert v-if="writeError" :title="writeError" type="error" :closable="false"/>
  <el-alert v-if="notice" :title="notice" type="success" :closable="false"/>
  <p v-if="reads.errors.platform&&config" class="platform-load-stale" role="status">当前显示上次成功读取的平台对接配置（{{platformUpdated||'读取时间未提供'}}）；本次刷新失败，配置可能不是最新。</p>
  <dl v-if="config" class="platform-status" aria-label="平台对接状态">
   <div v-for="[label,value] in statusFacts" :key="label"><dt>{{ label }}</dt><dd>{{ value }}</dd></div>
  </dl>

  <section class="version-panel" v-loading="reads.busy.platform" :data-section-active="currentSection==='connection'" aria-label="连接配置">
   <header><h2>连接配置</h2>
    <div><el-button v-if="locked" type="primary" @click="startEdit">编辑配置</el-button><template v-else><el-button type="primary" :loading="saving" :disabled="!config" @click="save">保存配置</el-button><el-button v-if="savedConnectionReady" :disabled="saving" @click="cancelEdit">取消编辑</el-button></template></div>
   </header>
   <form v-if="config" class="algorithm-form connection-form" @submit.prevent="save">
    <label>外部平台<el-input :model-value="config.provider_name||config.provider||'未提供'" aria-label="外部平台" disabled/></label>
    <label>API 服务地址<el-input v-model="form.base_url" aria-label="API 服务地址" placeholder="https://api.example.com" maxlength="500" :disabled="locked||saving"/></label>
    <label>AccessKey<el-input v-model="form.access_key" aria-label="AccessKey" autocomplete="off" spellcheck="false" :disabled="locked||saving||credentialManaged||credentialUnavailable" :placeholder="credentialManaged?'由环境变量管理':credential.configured?'已配置，留空表示继续使用原 AccessKey':'请输入 AccessKey'"/></label>
    <label>AccessSecret<el-input v-model="form.access_secret" aria-label="AccessSecret" type="password" autocomplete="new-password" spellcheck="false" :disabled="locked||saving||credentialManaged||credentialUnavailable" :placeholder="credentialManaged?'由环境变量管理':credential.configured?'已配置，编辑时留空表示继续使用原 Secret':'请输入 AccessSecret'"/></label>
    <p>凭据状态：{{ credentialText }} · 存储后端：{{ credential.backend||'未提供' }}。{{ credentialUnavailable?'安全存储不可用，保存凭据会失败关闭，不会降级为明文。':credentialManaged?'凭据由环境变量管理，本页不覆盖。':'AccessSecret 仅提交给后端安全存储，保存后立即清空输入。' }}</p>
    <el-alert v-if="credentialUnavailable" title="安全存储不可用：只能查看公开配置，不能保存新的 AccessKey / AccessSecret。" type="warning" :closable="false"/>
    <details><summary>凭据与存储说明</summary>
     <p>凭据仅保存在后端安全存储，界面只读取脱敏状态。</p>
     <router-link :to="{name:'storage-management',params:{projectId}}">管理存储源和密钥</router-link>
    </details>
   </form>
   <el-alert v-else-if="!reads.busy.platform" title="平台配置尚未读取成功，暂不提供编辑。" type="info" :closable="false"/>
  </section>

  <section class="version-panel" :data-section-active="currentSection==='connection'" aria-label="平台自动化开关">
   <header><div><h2>自动化</h2><h3>开关随「保存配置」生效；失败时开关回滚到已保存状态</h3></div></header>
   <div class="auto-switches">
    <label class="auto-switch"><span>自动同步</span>
     <el-switch v-model="autoSync" :disabled="locked||saving" aria-label="自动同步"/>
     <small>按计划同步算法及版本。当前生效：{{autoSnapshot.sync?'已开启':'已关闭'}}。</small>
    </label>
    <label class="auto-switch"><span>自动发布</span>
     <el-switch v-model="autoPublish" :disabled="locked||saving" aria-label="自动发布"/>
     <small>符合发布规则的版本自动交付。当前生效：{{autoSnapshot.publish?'已开启':'已关闭'}}。</small>
    </label>
   </div>
  </section>
  <section class="version-panel" :data-section-active="currentSection==='sync'" aria-label="平台测试与同步">
   <header><h2>平台测试与同步</h2><div>
    <el-button :disabled="!locked||!!runningAction||syncPending!==null||syncActive" :loading="runningAction==='sync'||syncSubmitting" @click="runPlatformAction('sync')">同步当前项目</el-button>
    <el-button :loading="syncReading" @click="readSync">核对同步状态</el-button>
   </div></header>
   <p class="platform-note">同步结果分成功、失败、部分成功和未知。未知结果保留原任务身份，先“核对同步状态”再决定是否重试；部分成功按原回执分项处理。</p>
   <el-alert v-if="operationError||syncError" :title="operationError||syncError" type="warning" :closable="false"/>
   <p v-if="syncPending!==null" role="status">原同步提交结果待核验。</p>
   <p v-if="operation"><el-tag :type="syncTone(operation.status)" effect="plain">{{syncToneLabel(operation.status)}}</el-tag> {{operation.operation_id}} · {{operation.current_phase}} · {{operation.processed_products}} / {{operation.total_products??'待统计'}}</p>
   <p v-if="operation?.error" role="alert">{{safe(operation.error)}}</p>
   <el-table v-if="steps.length" :data="steps" row-key="key" size="small" max-height="334">
    <el-table-column prop="name" label="步骤"/><el-table-column prop="status" label="结果"/>
    <el-table-column prop="count" label="数量"/><el-table-column label="明细"><template #default="{row}">{{safe(row.detail)}}</template></el-table-column>
   </el-table>
    <h3>最近同步历史</h3>
    <p class="platform-note">最近 20 条服务端同步记录；只读，不触发远端操作。</p>
    <el-button class="workspace-action-ghost" size="small" :loading="syncHistoryReading" @click="readSyncHistory">刷新同步历史</el-button>
    <el-alert v-if="syncHistoryError" :title="syncHistoryError" type="warning" :closable="false"/>
    <p v-if="syncHistoryError&&syncHistory.length" class="platform-load-stale" role="status">当前显示上次成功读取的同步历史快照（{{syncHistoryUpdated||'读取时间未提供'}}）；本次刷新失败，同步历史可能不是最新。</p>
   <el-table v-if="syncHistory.length" :data="syncHistory" row-key="operation_id" size="small" max-height="260">
    <el-table-column label="操作" min-width="210"><template #default="{row}">{{row.operation_id||'未提供'}}<small v-if="row.sync_type">{{row.sync_type==='manual'?'手动同步':'自动同步'}}</small></template></el-table-column>
    <el-table-column label="状态" width="110"><template #default="{row}"><el-tag :type="syncTone(row.status)" effect="plain" size="small">{{syncToneLabel(row.status)}}</el-tag></template></el-table-column>
    <el-table-column label="阶段" width="150"><template #default="{row}">{{row.current_phase||'未提供'}}</template></el-table-column>
    <el-table-column label="进度" width="120"><template #default="{row}">{{row.processed_products??'—'}} / {{row.total_products??'—'}}</template></el-table-column>
    <el-table-column label="完成时间" min-width="170"><template #default="{row}">{{row.finished_at||row.updated_at||row.started_at||'未提供'}}</template></el-table-column>
    <el-table-column label="错误" min-width="200"><template #default="{row}">{{safe(row.error)||'—'}}</template></el-table-column>
   </el-table>
   <p v-else-if="!syncHistoryReading&&!syncHistoryError" class="platform-note">尚未读取到同步历史。</p>
    <h3>PT 下载状态</h3>
    <el-button class="workspace-action-ghost" size="small" :loading="reads.busy.weightStatus" @click="readWeightStatus">刷新权重状态</el-button>
    <p class="platform-note">只读分类：远程、本地文件、制品与存储事实；本页不会自动下载或上传。</p>
    <el-alert v-if="reads.errors.weightStatus" :title="reads.errors.weightStatus" type="warning" :closable="false"/>
    <p v-if="reads.errors.weightStatus&&weightStatus" class="platform-load-stale" role="status">当前显示上次成功读取的 PT 下载状态（{{weightUpdated||'读取时间未提供'}}）；本次刷新失败，权重状态可能不是最新。</p>
   <template v-if="weightStatus">
    <p class="platform-note">存储源{{weightStatus.storageConfigured?'已配置':'未配置（需先在发布配置中设置存储源）'}} · 已完成 {{weightStatus.counts.DONE||0}} · 待下载 {{weightStatus.counts.NEEDS_DOWNLOAD||0}} · 待上传 {{weightStatus.counts.NEEDS_UPLOAD||0}} · 存储未配置 {{weightStatus.counts.STORAGE_UNCONFIGURED||0}} · 本地缺失 {{weightStatus.counts.LOCAL_MISSING||0}} · 未分类 {{weightStatus.counts.UNCLASSIFIED||0}}</p>
    <el-table v-if="weightStatus.items.length" :data="weightStatus.items" row-key="weight_id" size="small" max-height="240">
     <el-table-column label="权重" min-width="200"><template #default="{row}">{{row.file_name||row.weight_id||'未提供'}}<small v-if="row.algorithm_id"> · 算法 {{row.algorithm_id}}</small></template></el-table-column>
     <el-table-column label="版本" min-width="120"><template #default="{row}">{{row.version_id||'未提供'}}</template></el-table-column>
     <el-table-column label="状态" width="120"><template #default="{row}"><el-tag :type="row.state==='DONE'?'success':row.state==='LOCAL_MISSING'?'danger':row.state==='UNCLASSIFIED'?'info':'warning'" effect="plain" size="small">{{weightStateLabels[row.state]||row.state||'未提供'}}</el-tag></template></el-table-column>
     <el-table-column label="本地" min-width="200"><template #default="{row}">{{row.local_path||'未下载'}}</template></el-table-column>
    </el-table>
    <p v-else class="platform-note">当前项目没有远程权重记录。</p>
   </template>
  </section>

  <section class="version-panel" v-loading="reads.busy.publish" :data-section-active="currentSection==='publish'" aria-label="交付映射配置（只读）">
    <header><h2>交付映射配置</h2></header>
    <el-alert v-if="reads.errors.publish" :title="reads.errors.publish" type="error" :closable="false"/>
    <p v-if="reads.errors.publish&&publish?.config" class="platform-load-stale" role="status">当前显示上次成功读取的交付映射配置（{{publishUpdated||'读取时间未提供'}}）；本次刷新失败，映射可能不是最新。</p>
   <template v-if="publish?.config">
    <details><summary>查看映射版本和接口</summary><ReadOnlyFacts :fields="mappingFacts"/></details>
    <el-table :data="mappingRows" row-key="key" size="small" empty-text="尚无映射配置">
     <el-table-column label="交付目标" min-width="160"><template #default="{row}"><strong class="mapping-target" :title="row.label===row.key?row.label:`${row.label} (${row.key})`">{{ row.label }}</strong><small class="mapping-availability">{{ row.vendorDisabled?'本地厂商已停用（历史保留）':!row.configured?'待配置':row.enabled?'已启用':'已停用' }}</small></template></el-table-column>
     <el-table-column label="畅联云算力环境" min-width="170"><template #default="{row}">{{ row.platform }}<small v-if="row.chip">固定芯片编码 {{ row.chip }}</small></template></el-table-column>
     <el-table-column label="芯片绑定（本地 → 远端）" min-width="185"><template #default="{row}"><template v-if="row.chips.length"><p v-for="chip in row.chips" :key="chip.localId">{{ chip.local }} → {{ chip.remote }}</p></template><span v-else>未绑定芯片</span></template></el-table-column>
     <el-table-column label="映射诊断" min-width="150"><template #default="{row}"><el-tag v-if="row.diagnostic" :title="row.diagnostic.status" :type="row.diagnostic.status==='BOUND'?'success':row.diagnostic.status==='DISABLED'?'info':'warning'">{{ mappingStatus[row.diagnostic.status]||'状态待核对' }}</el-tag><small>{{ row.diagnostic?.reason||'未提供诊断' }}</small></template></el-table-column>
     <el-table-column label="操作" width="230" fixed="right"><template #default="{row}"><el-button link :disabled="saving||row.vendorDisabled||(row.isVendor&&!row.configured)" @click="toggleMapping(row)">{{ row.enabled?'停用映射':'启用映射' }}</el-button><el-button link :disabled="saving||row.vendorDisabled" @click="editMapping(row)">编辑目标</el-button><el-button v-if="row.proposal?.status==='READY'" link :disabled="saving||row.vendorDisabled" @click="adoptLegacyProposal(row,row.proposal)">采用旧绑定</el-button></template></el-table-column>
    </el-table>
    <template v-if="(publish.mapping_diagnostics?.legacy_proposals||[]).length">
     <h3>历史映射迁移建议（仅提示，不自动采用）</h3>
     <p v-for="(proposal,index) in publish.mapping_diagnostics?.legacy_proposals||[]" :key="index">{{ proposal.legacy_target||'未提供目标' }} → {{ proposal.local_vendor_id||'未提供厂商' }} · {{ proposal.status||'未提供状态' }} · {{ proposal.reason||'' }}</p>
    </template>
    <h3>发布存储源</h3>
    <el-table :data="publish.storage_sources||[]" row-key="id" size="small" empty-text="尚无发布存储源">
     <el-table-column label="存储源" min-width="200"><template #default="{row}"><strong>{{ row.name||row.id }}</strong><small>{{ row.id }} · {{ row.type||'类型未提供' }}</small></template></el-table-column>
     <el-table-column label="状态" min-width="180"><template #default="{row}"><el-tag :title="row.health_status" :type="row.health_status==='HEALTHY'?'success':'info'">{{ storageHealthLabel(row.health_status) }}</el-tag><small>{{ row.is_default?'默认存储源':'非默认' }} · {{ row.enabled===false?'已停用':'已启用' }}</small></template></el-table-column>
     <el-table-column label="密钥状态" min-width="200"><template #default="{row}"><el-tag :type="row.secret_configured?'success':'warning'">{{ row.secret_configured?'已配置':'未配置' }}</el-tag><small>{{ row.secret_masked||'无脱敏标识' }}</small></template></el-table-column>
    </el-table>
    <p><router-link :to="{name:'storage-management',params:{projectId}}">维护发布存储源和密钥</router-link></p>
   </template>
  </section>

  <section class="version-panel" :data-section-active="currentSection==='sync'" aria-label="平台交互日志">
   <header><div><h2>交互日志</h2><h3>最近 24 小时外部调用；仅展示元数据，不展示请求/响应体</h3></div><div>
    <el-select v-model="interactionStatus" class="log-status" size="small" aria-label="日志状态" @change="readInteractionLogs">
     <el-option value="" label="全部状态"/><el-option value="SUCCESS" label="成功"/><el-option value="FAILED" label="失败"/><el-option value="UNKNOWN" label="未知"/>
    </el-select>
    <el-button class="workspace-action-ghost" size="small" :loading="reads.busy.logs" @click="readInteractionLogs">刷新日志</el-button>
   </div></header>
   <p v-if="interactionSummary" class="platform-note">最近 24 小时：共 {{interactionSummary.total}} 次 · 成功 {{interactionSummary.success}} · 失败 {{interactionSummary.failed}} · 未知 {{interactionSummary.unknown}} · 平均 {{interactionSummary.avg_duration_ms}} ms</p>
   <el-alert v-if="reads.errors.logs||reads.errors.logSummary" :title="reads.errors.logs||reads.errors.logSummary" type="warning" :closable="false"/>
    <p v-if="reads.errors.logSummary&&interactionSummary" class="platform-load-stale" role="status">当前显示上次成功读取的日志汇总（{{logSummaryUpdated||'读取时间未提供'}}）；本次刷新失败，汇总可能不是最新。</p>
    <p v-if="reads.errors.logs&&interactionLogs.length" class="platform-load-stale" role="status">当前显示上次成功读取的交互日志快照（{{logsUpdated||'读取时间未提供'}}）；本次刷新失败，日志可能不是最新。</p>
   <el-table v-if="interactionLogs.length" :data="interactionLogs" row-key="log_id" size="small" max-height="300">
    <el-table-column label="时间" min-width="170"><template #default="{row}">{{row.created_at||'未提供'}}</template></el-table-column>
    <el-table-column label="操作" min-width="150"><template #default="{row}">{{row.operation||'未提供'}}<small v-if="row.stage"> · {{row.stage}}</small></template></el-table-column>
    <el-table-column label="请求" min-width="220"><template #default="{row}">{{row.method||''}} {{row.endpoint||'未提供'}}</template></el-table-column>
    <el-table-column label="HTTP" width="80"><template #default="{row}">{{row.http_status??'—'}}</template></el-table-column>
    <el-table-column label="状态" width="90"><template #default="{row}"><el-tag :type="row.status==='SUCCESS'?'success':row.status==='FAILED'?'danger':'warning'" effect="plain" size="small">{{row.status||'未知'}}</el-tag></template></el-table-column>
    <el-table-column label="耗时" width="90"><template #default="{row}">{{row.duration_ms??'—'}} ms</template></el-table-column>
    <el-table-column label="错误" min-width="220"><template #default="{row}">{{safe(row.error_code)||safe(row.error_message)||'—'}}</template></el-table-column>
   </el-table>
   <p v-else-if="!reads.busy.logs&&!reads.errors.logs" class="platform-note">当前筛选下没有交互日志。</p>
  </section>
  <section class="version-panel" :data-section-active="currentSection==='publish'" aria-label="平台发布对账">
   <header><div><h2>发布对账</h2><h3>本地模型产物与算法版本的归属核对；只读，不触发发布</h3></div>
    <el-button class="workspace-action-ghost" size="small" :loading="reads.busy.publishPending" @click="readPublishReconciliation">刷新对账</el-button></header>
   <el-alert v-if="reads.errors.publishPending" :title="reads.errors.publishPending" type="warning" :closable="false"/>
    <p v-if="reads.errors.publishPending&&publishPending" class="platform-load-stale" role="status">当前显示上次成功读取的发布对账快照（{{publishPendingUpdated||'读取时间未提供'}}）；本次刷新失败，对账可能不是最新。</p>
   <template v-if="publishPending">
<p class="platform-note">未归属算法版本的本地模型：<strong>{{publishPending.total}}</strong> 个<template v-if="publishPending.hasNext">（仅显示前 20 个，更多记录未在本页展开）</template>。</p>
    <el-table v-if="publishPending.items.length" :data="publishPending.items" row-key="model_key" size="small" max-height="240">
     <el-table-column label="模型" min-width="220"><template #default="{row}">{{row.name||row.file_name||row.path||'未提供'}}</template></el-table-column>
     <el-table-column label="类型" width="110"><template #default="{row}">{{row.type||row.format||'未提供'}}</template></el-table-column>
     <el-table-column label="大小" width="110"><template #default="{row}">{{row.size_mb>0?row.size_mb+' MB':row.size_bytes!=null?row.size_bytes+' B':row.size_mb===0?'不足 0.01 MB':'未提供'}}</template></el-table-column>
     <el-table-column label="生成时间" min-width="170"><template #default="{row}">{{row.created_at||row.updated_at||'未提供'}}</template></el-table-column>
    </el-table>
    <p v-else class="platform-note">本项目的模型产物均已归属算法版本，没有待归属模型。</p>
   </template>
  </section>
  <section class="version-panel" v-loading="reads.busy.platform" :data-section-active="currentSection==='connection'" aria-label="平台配置概览">
   <header><div><h2>平台配置</h2><h3>平台身份、对接模式与最近同步</h3></div><el-tag :type="external?'success':'info'">{{ modeLabel }}</el-tag></header>
   <el-alert v-if="reads.errors.platform" :title="reads.errors.platform" type="error" :closable="false"/>
   <template v-if="config">
    <details>
     <summary>查看平台身份及缓存明细</summary>
     <ReadOnlyFacts :fields="configurationFacts"/>
    <h3>最近同步</h3>
    <el-alert v-if="!config.last_sync" title="尚无同步记录。" type="info" :closable="false"/>
    <template v-else>
     <ReadOnlyFacts :fields="syncFacts"/>
     <el-alert v-if="config.last_sync.error" :title="safe(config.last_sync.error)" type="error" :closable="false"/>
    </template>
    <h3>已同步主数据缓存</h3>
    <ReadOnlyFacts :fields="cacheFacts"/>
    </details>
   </template>
  </section>
  <section class="version-panel" :data-section-active="currentSection==='connection'" aria-label="平台联调诊断">
   <header><div><h2>联调诊断</h2><h3>连接测试与联调诊断只读取已保存配置，不会隐式触发同步或发布</h3></div><div>
    <el-button :disabled="!locked||!!runningAction" :loading="runningAction==='test'" @click="runPlatformAction('test')">测试已保存连接</el-button>
    <el-button :disabled="!locked||!!runningAction" :loading="runningAction==='diagnostics'" @click="runPlatformAction('diagnostics')">读取联调诊断</el-button>
   </div></header>
   <p class="platform-note">诊断结果按真实返回展示；未知或失败不会被写成成功。接口路径为后端权威只读快照。</p>
  </section>
  <section class="version-panel" v-loading="reads.busy.platform" :data-section-active="currentSection==='connection'" aria-label="平台接口路径配置">
   <header><div><h2>平台接口路径</h2><h3>高级：后端权威路径只读展示，保存时原样回传</h3></div></header>
   <details>
    <summary>展开 {{ endpointRows.length }} 项固定路径</summary>
    <el-table :data="endpointRows" row-key="key" size="small" empty-text="尚未读取到接口路径">
     <el-table-column prop="key" label="配置键" min-width="180"/>
     <el-table-column prop="path" label="路径" min-width="320"/>
    </el-table>
   </details>
  </section>
  <section class="version-panel workspace-desktop-zone" :data-section-active="currentSection==='migration'" aria-label="迁移">
   <header><h2>新畅联迁移</h2><router-link :to="{name:'external-migration',params:{projectId}}">打开迁移工作台</router-link></header>
  </section>
 </section>
 <el-dialog align-center :model-value="!!mappingEdit" title="编辑交付映射" width="min(560px,95vw)" :close-on-click-modal="!mappingSaving" @close="mappingEdit=null"><template v-if="mappingEdit"><p>正在编辑交付目标 <strong>{{mappingEditLabel}}</strong></p><label>畅联云算力环境<el-select v-model="mappingEdit.platform" filterable allow-create default-first-option aria-label="算力环境" placeholder="选择或输入算力环境 ID"><el-option v-for="row in editPlatformOptions" :key="row.value" :label="row.label" :value="row.value"/></el-select></label><label>固定芯片编码<el-select v-model="mappingEdit.chip" filterable allow-create default-first-option aria-label="固定芯片编码" placeholder="选择或输入芯片编码"><el-option v-for="code in chipOptions" :key="code" :label="code" :value="code"/></el-select></label><div class="chip-binding"><div class="chip-binding-head"><strong>芯片绑定</strong><small>本地芯片 → 畅联云算力环境</small><el-button link @click="toggleAdvanced">{{mappingEdit.advanced?'返回选择器':'高级 JSON'}}</el-button></div><el-input v-if="mappingEdit.advanced" v-model="mappingEdit.advancedJson" type="textarea" :rows="5" aria-label="芯片绑定 JSON" placeholder='{"local-chip":"remote-id"}'/><template v-else><p v-if="!editableChips.length" class="platform-note">本地字典没有可绑定的芯片，请先在“算力环境”维护厂商与芯片。</p><div v-for="chip in editableChips" :key="chip.id" class="chip-binding-row"><span>{{chip.label}}</span><el-select :model-value="editChipSelections[chip.id]||''" filterable clearable :disabled="chip.disabled" aria-label="远端算力环境" placeholder="未绑定" @update:model-value="onChipBindingChange(chip.id,$event)"><el-option v-if="editChipSelections[chip.id]&&!editChildChoices.some(option=>option.value===editChipSelections[chip.id])" :label="platformPath(editChipSelections[chip.id])" :value="editChipSelections[chip.id]"/><el-option v-for="option in editChildChoices" :key="option.value" :label="option.label" :value="option.value"/></el-select></div><div v-for="chip in editableHistoricalChips" :key="'history:'+chip.id" class="chip-binding-row"><span>历史芯片 ID {{chip.id}}（本地记录缺失）</span><code>{{chip.remote}}</code></div></template></div><details class="mapping-edit-technical"><summary>技术标识</summary><p>映射键 <code>{{mappingEdit.key}}</code> · 映射 revision {{mappingEdit.revision}}</p></details><p v-if="mappingDraftNotice" role="status">{{mappingDraftNotice}}</p><div v-if="(publish?.config?.mapping_history||[]).length" class="preview-actions"><el-button size="small" :disabled="mappingSaving" @click="restoreMappingDraft">恢复上一版当前映射为草稿</el-button><el-button size="small" :disabled="mappingSaving" @click="reloadMappingConfig">重新加载最新配置</el-button></div><p v-if="writeError" role="alert">{{writeError}}</p><div class="preview-actions"><el-button :disabled="mappingSaving" @click="mappingEdit=null">取消</el-button><el-button type="primary" :loading="mappingSaving" @click="saveMappingEdit">保存映射</el-button></div></template></el-dialog>
</template>

<style scoped>
@media(min-width:1000px){
 .connection-form{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px 20px}
 .connection-form>:is(p,details,.el-alert){grid-column:1/-1;margin:0}
 .platform-status{margin-block:8px 16px}
}
@media(min-width:740px){.page-toolbar{justify-content:flex-end}}
.mapping-target,.mapping-availability{display:block}
.mapping-target{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.mapping-availability{color:var(--workspace-muted)}

.platform-status {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 0;
  margin: 12px 0;
  padding: 10px 4px;
  border: 1px solid var(--ui-border-soft);
  border-radius: var(--ui-radius-panel);
  background: var(--ui-surface);
  font-variant-numeric: tabular-nums;
}
.platform-status > div {
  padding: 4px 12px;
  border-inline-start: 1px solid var(--ui-border-soft);
  min-width: 0;
}
.platform-status > div:first-child { border-inline-start: 0; }
.log-status { width: 140px; }
.auto-switches { display: grid; gap: 12px; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); }
.auto-switch { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: 6px 12px; padding: 10px 12px; border: 1px solid var(--ui-border-soft); border-radius: var(--ui-radius-control); background: var(--ui-surface); transition: border-color var(--ui-motion-fast) var(--ui-ease), background-color var(--ui-motion-fast) var(--ui-ease); }
.auto-switch > span { font-weight: 600; }
.auto-switch > small { grid-column: 1 / -1; color: var(--workspace-muted, #52525b); line-height: 1.6; overflow-wrap: anywhere; }
@media (hover: hover) { .auto-switch:hover { border-color: var(--ui-control-hover-border); } }
.auto-switch:focus-within { border-color: var(--ui-control-hover-border); }
.platform-status dt {
  font-size: 12px;
  color: var(--workspace-subtle, #686872);
}
.platform-status dd {
  margin: 4px 0 0;
  font-size: 13px;
  font-weight: 600;
  overflow-wrap: anywhere;
}
.platform-note {
  margin: 0 0 10px;
  font-size: 12px;
  color: var(--workspace-muted, #52525b);
}
.platform-load-stale {
  margin: 0 0 10px;
  color: var(--ui-danger);
  font-size: 12px;
  line-height: 1.6;
}
.chip-binding {
  display: grid;
  gap: 8px;
  margin: 8px 0;
}
.chip-binding-head {
  display: flex;
  align-items: center;
  gap: 8px;
}
.chip-binding-head small {
  font-size: 12px;
  color: var(--workspace-muted, #52525b);
}
.chip-binding-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.2fr);
  gap: 8px;
  align-items: center;
}
.chip-binding-row > span {
  font-size: 13px;
  overflow-wrap: anywhere;
}
.version-panel :deep(.el-alert) { margin-block: 12px; }
.page-toolbar { gap: 12px; flex-wrap: wrap; }
</style>
