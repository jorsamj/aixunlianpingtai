<script setup lang="ts">
import {computed,onBeforeUnmount,ref,watch} from 'vue';
import {Refresh} from '@element-plus/icons-vue';
import {useRoute,useRouter} from 'vue-router';
import {modelBrowseApi} from '../api/model-browse';
import type {AlgorithmSummary,Paged,VersionPage} from '../types/model-browse';
import {useReadScope} from '../composables/useReadScope';
import ReadOnlyFacts from '../components/ReadOnlyFacts.vue';
import {request} from './http';
import {readWorkspaceSession,useWorkspace,workspaceActorKey} from './main';
interface PublishQuality {
  schema?:string;target?:string;numeric_required?:boolean;numeric_status?:string;
  numeric_status_alone_is_sufficient?:boolean;
  numeric_evidence?:{eligible?:boolean;code?:string;reasons?:string[];verdict?:string;detection_status?:string;
    sample_count?:number|null;binding_status?:string;identity_status?:string;verification_id?:string;evidence_ref?:string}|null;
  runtime_verified?:boolean;hardware_verified?:boolean;hardware_acceptance?:string;
  formal_activation_eligible?:boolean;delivery_presentation?:string;attachment_delivery_allowed?:boolean;
  present_as_formal_activation?:boolean;present_as_hardware_accepted?:boolean;code?:string;reasons?:string[];
}
interface PublishArtifact {
  artifact_id?:string;file_name?:string;target?:string;chip_code?:string;mapped_chip_code?:string;remote_chip_code?:string;
  compute_platform_id?:string;publish_mapping_status?:string;publish_mapping_detail?:string;
  sync_status?:string;storage_status?:string;upload_status?:string;external_weight_id?:string;
  delivery_role?:string;included_in_delivery?:boolean;remote_registered?:boolean;
  metadata_sync_status?:string;metadata_note?:string;last_error?:string;review_required?:boolean;
  recovery_plan?:{code?:string;reason?:string;suggested_operation?:string;automatic_write_allowed?:boolean}|null;
  remote_identity_status?:string;sha256?:string;size_bytes?:number|null;quality_preflight?:PublishQuality;
  formal_activation_eligible?:boolean;delivery_presentation?:string;hardware_acceptance?:string;
}
interface Publication {
  publication_key?:string;project_id?:string;algorithm_id?:string;version_id?:string;status?:string;last_error?:string;attempts?:number;
  created_at?:string|null;updated_at?:string|null;published_at?:string|null;
  remote_checked_at?:string|null;remote_check_error?:string;external_algo_version_id?:string;
  external_product_id?:string;external_analysis_id?:string;version_name?:string;version_no?:string;
}
interface IdentityIssue {code?:string;message?:string;detail?:string;solution?:string}
interface TransportIssue {code?:string;message?:string;detail?:string;solution?:string}
interface PublishStatus {
  ok:boolean;project_id:string;
  algorithm:{id:string;name?:string;external_product_id?:string};
  version:{id:string;version_name?:string;version_no?:string;external_algo_version_id?:string;
    external_publish_status?:string;model_metadata?:Record<string,unknown>;label_codes?:string[]};
  publication:Publication|null;artifacts:PublishArtifact[];discovered?:PublishArtifact[];
  weight_delivery_status?:string;requires_sync?:boolean;
  mapped_artifact_count?:number;blocked_artifact_count?:number;ignored_artifact_count?:number;deferred_conversion_count?:number;
  transport_ready?:boolean;transport_issues?:TransportIssue[];public_base_url_configured?:boolean;
  identity_ready?:boolean;identity_issues?:IdentityIssue[];
  publish_ready?:boolean;conversion_active?:boolean;
}
const props=defineProps<{projectId:string;fixedVersionId?:string;embedded?:boolean}>();
const route=useRoute(),router=useRouter(),controller=new AbortController();
onBeforeUnmount(()=>controller.abort());
const reads=useReadScope(controller),actor=useWorkspace().actorKey;
const publishing=ref(false),pending=ref<{attempts:number;key:string}>(),publishError=ref(''),publishNotice=ref('');
const remoteBusy=ref(false),remoteNotice=ref(''),remoteError=ref('');
const remoteResult=ref<{ok?:boolean;checked?:boolean;drifted?:number;blocked?:boolean;reason?:string;error?:string;message?:string}|null>(null);
const terminalStates=new Set(['PUBLISHED','PARTIAL','FAILED','BLOCKED_CONFIG']);
const activeStates=new Set(['PREPARING','UPLOADING','PUBLISHING','SYNCING','RUNNING','QUEUED']);

const api=modelBrowseApi({projectId:props.projectId,algorithmPageSize:20,get:request});
const queryText=(key:string)=>typeof route.query[key]==='string'?String(route.query[key]):'';
const pageNumber=(key:string)=>{const value=Number(queryText(key));return Number.isSafeInteger(value)&&value>0?value:1};
const algorithmPage=computed(()=>pageNumber('page')),versionPage=computed(()=>pageNumber('version_page'));
const selected=computed(()=>queryText('algorithm')),versionId=computed(()=>props.fixedVersionId||queryText('version')),isEmbedded=computed(()=>props.embedded===true);
const algorithms=ref<Paged<AlgorithmSummary>|null>(null),versions=ref<VersionPage|null>(null),status=ref<PublishStatus|null>(null);
const selectedAlgorithm=computed(()=>algorithms.value?.items.find(row=>row.id===selected.value)||null);
const selectedVersion=computed(()=>versions.value?.items.find(row=>row.id===versionId.value)||null);
function loadAlgorithms(){void reads.run('algorithms',signal=>api.algorithms({source_type:'external',page:algorithmPage.value},signal),value=>{algorithms.value=value})}
function loadVersions(){if(!selected.value)return;void reads.run('versions',signal=>api.versions(selected.value,versionPage.value,signal),value=>{versions.value=value})}
function publicationUrl(algorithmId:string,version:string){
 return `/api/v64/external-publish/projects/${encodeURIComponent(props.projectId)}/algorithms/${encodeURIComponent(algorithmId)}/versions/${encodeURIComponent(version)}`;
}
function pendingKey(algorithmId:string,version:string){return 'external-publish:'+JSON.stringify([actor,props.projectId,algorithmId,version])}
function loadStatus(){
 const aid=selected.value,vid=versionId.value;
 if(!aid||!vid)return;
 const key=pendingKey(aid,vid);
 return reads.run('publication',signal=>request<PublishStatus>(publicationUrl(aid,vid),{signal}).then(value=>{
  if(value?.ok!==true||value.project_id!==props.projectId||value.algorithm?.id!==aid||value.version?.id!==vid)
   throw new Error('交付状态响应身份不一致');
  return value;
 }),value=>{
  status.value=value;
  const attempt=pending.value,receipt=value.publication;
  if(attempt&&receipt&&Number(receipt.attempts)>attempt.attempts&&(!attempt.key||receipt.publication_key===attempt.key)
    &&terminalStates.has(String(receipt.status||'').toUpperCase())){
   sessionStorage.removeItem(key);pending.value=undefined;
   publishNotice.value='已读到该版本更新后的发布记录 · '+receipt.status;
  }
 });
}
const canPublish=computed(()=>actor&&!publishing.value&&!pending.value&&!reads.busy.publication&&!reads.errors.publication
 &&status.value?.publish_ready===true&&status.value.transport_ready===true&&status.value.identity_ready===true
 &&status.value.requires_sync!==true&&status.value.conversion_active!==true
 &&!activeStates.has(String(status.value.publication?.status||'').toUpperCase())
 &&String(status.value.publication?.status||'').toUpperCase()!=='PUBLISHED');
async function publishVersion(){
 const snapshot=status.value,aid=selected.value,vid=versionId.value,key=pendingKey(aid,vid);
 if(!canPublish.value||!snapshot||!window.confirm(`向新畅联发布版本 ${vid}？本次范围由当前版本的原发布规则核验，未验证产物仅按原准入呈现。`))return;
 publishing.value=true;publishError.value='';publishNotice.value='';
 let sent=false;
 try{
  if(workspaceActorKey(await readWorkspaceSession(controller.signal))!==actor||aid!==selected.value||vid!==versionId.value)
   throw new Error('会话或版本已变化，请重新核验');
  if(sessionStorage.getItem(key))throw new Error('浏览器仍有原发布结果待核验');
  const receipt={attempts:Number(snapshot.publication?.attempts||0),key:snapshot.publication?.publication_key||''};
  sessionStorage.setItem(key,JSON.stringify(receipt));pending.value=receipt;sent=true;
  const result=await request<{ok:boolean;publication?:Publication}>(publicationUrl(aid,vid)+'/publish',
   {method:'POST',signal:controller.signal},120000);
  if(result.ok!==true||result.publication?.project_id!==props.projectId||result.publication.algorithm_id!==aid
    ||result.publication.version_id!==vid)throw new Error('发布回执待核验');
  if(aid===selected.value&&vid===versionId.value)publishNotice.value='发布接口已返回，请查看持久发布状态。';
 }catch(cause){
  if(!controller.signal.aborted&&aid===selected.value&&vid===versionId.value)
   publishError.value=sent?'提交结果待核验。'+safe((cause as Error).message):safe((cause as Error).message);
 }finally{
  publishing.value=false;
  if(!controller.signal.aborted&&aid===selected.value&&vid===versionId.value)await loadStatus();
 }
}
async function remoteCheck(){
 const aid=selected.value,vid=versionId.value;
 if(!aid||!vid||remoteBusy.value||reads.busy.publication)return;
 remoteBusy.value=true;remoteError.value='';remoteNotice.value='';
 try{
  const result=await request<{ok:boolean;checked?:boolean;drifted?:number;blocked?:boolean;reason?:string;error?:string;message?:string}>(
   publicationUrl(aid,vid)+'/remote-check',{method:'POST',signal:controller.signal});
  if(controller.signal.aborted)return;
  if(result.ok!==true||(result.checked===false&&result.reason!=='not_published')){
   throw new Error(result.error||result.message||'新畅联远端状态未核实；当前不视为通过。');
  }
  remoteResult.value=result;
  remoteNotice.value=result.reason==='not_published'
   ?(result.message||'该版本尚未发布到新畅联，没有可核对的远端对象。')
   :'远端对账完成；当前仍以发布记录与权重交付状态为准。';
  await loadStatus();
 }catch(cause){
  if(!controller.signal.aborted)remoteError.value=cause instanceof Error?cause.message:'核对远端状态失败；当前状态保持未核实。';
 }finally{remoteBusy.value=false}
}
watch(algorithmPage,()=>{reads.cancel('algorithms');algorithms.value=null;if(!isEmbedded.value)loadAlgorithms()},{immediate:true});
watch([selected,versionPage],()=>{reads.cancel('versions');versions.value=null;if(!isEmbedded.value)loadVersions()},{immediate:true});
watch([selected,versionId],()=>{
  reads.cancel('publication');status.value=null;pending.value=undefined;publishError.value='';publishNotice.value='';remoteError.value='';remoteNotice.value='';remoteResult.value=null;
 if(!selected.value||!versionId.value)return;
 try{const record=sessionStorage.getItem(pendingKey(selected.value,versionId.value));if(record)pending.value=JSON.parse(record)}
 catch{publishError.value='无法读取原发布操作，请使用原入口核验。';pending.value={attempts:Number.MAX_SAFE_INTEGER,key:''}}
 void loadStatus();
},{immediate:true});
function choose(id:string){void router.push({query:{...route.query,algorithm:id||undefined,version:undefined,version_page:undefined}})}
function openStatus(id:string){void router.push({query:{...route.query,version:id||undefined}})}
function changeVersionPage(value:number){void router.push({query:{...route.query,version_page:value===1?undefined:String(value)}})}
function paginate(value:number){void router.push({query:{...route.query,page:value===1?undefined:String(value)}})}
const text=(value:unknown)=>value===null||value===undefined||value===''?'未提供':String(value);
// Same sanitisation the legacy delivery snapshot applies before rendering
// provider/OSS errors: hide addresses, tokens and local paths, never echo a
// credential-shaped value back into the page.
function safe(value:unknown){
 return String(value??'').replace(/https?:\/\/\S+/g,'[地址已隐藏]')
  .replace(/(?:Bearer\s+)[^\s,;]+/gi,'Bearer [已隐藏]')
  .replace(/(token|password|secret|api[_-]?key|authorization)["']?\s*[:=]\s*[^\s,;}]+/gi,'$1=[已隐藏]')
  .replace(/[A-Za-z]:[\\/][^\s,;]+|(?:\/[\w.\-]+){2,}/g,'[路径已隐藏]').slice(0,800);
}
const date=(value?:string|null)=>value?String(value).replace('T',' ').slice(0,19):'未提供';
type TagType='success'|'danger'|'warning'|'info';
function tagType(value?:string|null):TagType{
 const state=String(value||'').toUpperCase();
 if(['SYNCED','PUBLISHED','SUCCESS','SUCCEEDED','VERIFIED','READ_BACK'].includes(state))return 'success';
 if(['FAILED','CONFLICT','ERROR'].includes(state))return 'danger';
 if(['UNKNOWN','PARTIAL','PENDING','PENDING_READBACK','NOT_VERIFIED','REVIEW'].includes(state))return 'warning';
 return 'info';
}
function presentation(row:PublishArtifact){
 const raw=String(row.delivery_presentation||row.quality_preflight?.delivery_presentation||'').trim();
 if(raw==='FORMAL_ACTIVATION')return {raw,label:'正式启用',type:'success' as TagType,note:''};
 if(raw==='UNVERIFIED_ATTACHMENT')return {raw,label:'未验证附件 · 不可视为正式启用',type:'warning' as TagType,note:'仅可作为未验证附件交付'};
 return {raw:raw||'未提供',label:'交付呈现未提供 · 不视为正式启用',type:'info' as TagType,note:''};
}
function quality(row:PublishArtifact):PublishQuality{return row.quality_preflight||{}}
function reasonsText(value?:string[]){return Array.isArray(value)&&value.length?value.slice(0,4).join('；'):''}
function mappingLabel(row:PublishArtifact){
 const state=String(row.publish_mapping_status||'');
 return ({mapped:'已映射',blocked:'映射阻塞',ignored:'已关闭发布'} as Record<string,string>)[state]||state||'未提供';
}
function roleLabel(row:PublishArtifact){
 const state=String(row.delivery_role||'');
 const labels:Record<string,string>={HISTORICAL:'历史成果',CONFIRMED_OWNER:'当前交付',AUTOMATIC_CURRENT:'自动当前交付',SINGLE_CANDIDATE:'自动交付候选',UNVERIFIED:'未验证登记',UNSELECTED:'未选中'};
 return labels[state]||state||'未提供';
}
const statusFacts=computed<[string,unknown][]>(()=>{
 const value=status.value;
 if(!value)return[];
 const publication=value.publication||{};
 return [
  ['算法',`${text(value.algorithm.name)}（${value.algorithm.id}）`],
  ['外部产品 ID',value.algorithm.external_product_id],
  ['版本',`${text(value.version.version_name)}（${value.version.id}）`],
  ['版本号',value.version.version_no],
  ['外部算法版本 ID',value.version.external_algo_version_id],
  ['版本交付状态（后端投影）',value.version.external_publish_status],
  ['发布记录状态',publication.status],
  ['权重交付状态',value.weight_delivery_status],
  ['需要同步',value.requires_sync],
  ['版本发布准入',value.publish_ready],
  ['外部身份校验',value.identity_ready],
  ['交付传输就绪',value.transport_ready],
  ['公开访问地址已配置',value.public_base_url_configured],
  ['转换进行中',value.conversion_active],
 ];
});
const publicationFacts=computed<[string,unknown][]>(()=>{
 const value=status.value?.publication;
 if(!value)return[];
 return [
  ['发布记录标识',value.publication_key],
  ['发布记录状态',value.status],
  ['失败原因',value.last_error?safe(value.last_error):value.last_error],
  ['尝试次数',value.attempts],
  ['外部算法版本 ID',value.external_algo_version_id],
  ['外部产品 ID',value.external_product_id],
  ['外部分析方式 ID',value.external_analysis_id],
  ['创建时间',date(value.created_at)],
  ['更新时间',date(value.updated_at)],
  ['发布时间',date(value.published_at)],
  ['远端核对时间',date(value.remote_checked_at)],
  ['远端核对错误',value.remote_check_error?safe(value.remote_check_error):value.remote_check_error],
 ];
});
function stateText(value?:string|null){
 const raw=String(value||'').trim();
 if(!raw)return '未提供';
 const labels:Record<string,string>={DRAFT:'草稿',PENDING:'待处理',PREPARING:'准备中',UPLOADING:'上传中',PUBLISHING:'发布中',SYNCING:'同步中',QUEUED:'排队中',RUNNING:'进行中',PUBLISHED:'已发布',PARTIAL:'部分交付',FAILED:'发布失败',BLOCKED_CONFIG:'配置未通过',SYNCED:'已同步',NOT_SYNCED:'未同步',NOT_PUBLISHED:'未发布',COMPLETED:'已完成',SUCCEEDED:'已完成',UNKNOWN:'待核验',VERIFIED:'已验证',NOT_VERIFIED:'未验证',READ_BACK:'已读回',IDENTITY_VERIFIED:'身份已验证',PENDING_READBACK:'发布结果待核验'};
 return labels[raw.toUpperCase()]||raw;
}
const boolText=(value:unknown,whenTrue:string,whenFalse:string)=>value===true?whenTrue:value===false?whenFalse:'未提供';
const refreshingAll=ref(false);
watch(()=>reads.busy.algorithms||reads.busy.versions||reads.busy.publication,active=>{if(!active)refreshingAll.value=false});
const refreshAll=()=>{
 if(refreshingAll.value)return;
 refreshingAll.value=true;
 remoteResult.value=null;
 if(!isEmbedded.value)loadAlgorithms();
 if(!isEmbedded.value)loadVersions();
 loadStatus();
};
const overallStatus=computed(()=>{
 if(!status.value)return '正在读取';
 if(pending.value)return '发布结果待核验';
 const publication=status.value.publication?.status;
 if(publication)return stateText(publication);
 if(status.value.publish_ready===true)return '可发布，尚未发布';
 if(status.value.publish_ready===false)return '发布预检未通过';
 return '发布状态未提供';
});
const overallTagType=computed(()=>tagType(pending.value?'PENDING_READBACK':status.value?.publication?.status||(status.value?.publish_ready===true?'DRAFT':status.value?.publish_ready===false?'BLOCKED_CONFIG':'UNKNOWN')));
const readyText=computed(()=>boolText(status.value?.publish_ready,'满足发布准入','未满足发布准入'));
const remoteRecordText=computed(()=>{const publication=status.value?.publication;return publication?stateText(publication.status):'尚未创建'});
const remoteCheckedText=computed(()=>{
 const publication=status.value?.publication;
 if(!publication)return '无发布记录';
 if(publication.remote_check_error)return '核对失败，请查看技术详情';
 if(publication.remote_checked_at)return '已核对 · '+date(publication.remote_checked_at);
 return '尚未核对';
});
const differenceText=computed(()=>{
 const current=status.value;
 if(!current)return '未读取';
 if(!current.publication)return '尚无远端版本可比对';
 const result=remoteResult.value;
 if(result?.checked===false)return result.reason==='not_published'?'远端尚无该版本':'核对未完成，不能判定差异';
 if(result?.checked===true){
  if(result.blocked===true)return '存在阻断项';
  const drifted=Number(result.drifted||0);
  if(drifted>0)return `发现 ${drifted} 项差异`;
  if(result.reason==='version_missing')return '远端版本缺失';
  if(result.reason==='version_rebound')return '远端版本身份已变化';
  if(result.reason==='drift')return '发现远端差异';
  if(['matched','in_sync','ok'].includes(String(result.reason||'')))return '未发现差异';
  return '已核对，未提供差异数量';
 }
 if(current.publication.remote_check_error)return '最近一次核对失败，原因见技术详情';
 return '本次尚未执行远端核对，不推断差异';
});
const nextAction=computed(()=>{
 const current=status.value;
 if(!current)return '读取交付状态';
 if(pending.value)return '核对原发布记录';
 if(activeStates.has(String(current.publication?.status||'').toUpperCase()))return '等待当前发布记录更新，不要重复提交';
 if(remoteError.value)return '先处理远端核对错误，当前状态不视为通过';
 if(current.identity_ready===false)return '完成新畅联外部身份校验';
 if(current.transport_ready===false)return '完成交付传输配置';
 if(current.conversion_active===true)return '等待转换完成后再次核对';
 if(current.publish_ready===false)return '按阻断原因完成发布预检';
 if(current.publication?.status==='PUBLISHED'&&current.requires_sync===false)return '查看发布记录并核对远端状态';
 if(current.publication?.status==='PUBLISHED'&&current.requires_sync===true)return '核对需要同步的权重并按原范围交付';
 if(current.publication?.status==='PARTIAL'||current.publication?.status==='FAILED')return '核对原版本发布记录后再决定是否重试';
 if(current.publish_ready===true)return '核对交付范围后确认发布当前版本';
 return '刷新交付状态';
});
</script>
<template>
 <section class="external-publish" :class="{embedded:isEmbedded}" aria-label="外部发布列表与只读详情">
  <div v-if="!isEmbedded" class="page-toolbar">
   <p>外部发布 / 新畅联交付</p>
    <div><el-button :icon="Refresh" :loading="refreshingAll" @click="refreshAll">刷新</el-button></div>
  </div>
  <el-alert v-if="reads.errors.algorithms" :title="reads.errors.algorithms" type="error" :closable="false"/>
  <section v-if="!isEmbedded" class="version-panel" aria-label="外部平台算法列表">
   <header><div><h2>外部平台算法</h2><h3>来源为外部平台；新畅联交付投影仅适用于 CHANG_LIAN 提供方</h3></div><span v-if="algorithms">共 {{ algorithms.total }} 个算法</span></header>
   <el-table :data="algorithms?.items||[]" row-key="id" v-loading="reads.busy.algorithms" empty-text="当前项目没有外部平台算法">
    <el-table-column label="算法" min-width="220"><template #default="{row}"><strong>{{ row.name }}</strong><small>{{ row.id }}</small></template></el-table-column>
    <el-table-column label="提供方" width="130"><template #default="{row}"><el-tag :type="String(row.provider_type||'').toUpperCase()==='CHANG_LIAN'?'success':'info'">{{ row.provider_type||'未提供' }}</el-tag></template></el-table-column>
    <el-table-column label="外部产品 / 当前版本" min-width="200"><template #default="{row}"><span>{{ row.external_product_id||'未提供' }}</span><small>{{ row.current_version?.version_name||row.current_version_id||'未设置' }}</small></template></el-table-column>
    <el-table-column label="版本数" width="90"><template #default="{row}">{{ row.version_count??'未提供' }}</template></el-table-column>
    <el-table-column label="操作" min-width="140"><template #default="{row}"><el-button link :type="selected===row.id?'primary':'default'" @click="choose(selected===row.id?'':row.id)">{{ selected===row.id?'收起版本':'查看版本' }}</el-button></template></el-table-column>
   </el-table>
   <div v-if="algorithms" class="pagination"><span>第 {{ algorithms.page }} / {{ Math.max(1,Math.ceil(algorithms.total/algorithms.page_size)) }} 页</span><el-pagination :current-page="algorithms.page" :page-size="algorithms.page_size" :total="algorithms.total" layout="prev, pager, next" @current-change="paginate"/></div>
  </section>
  <section v-if="!isEmbedded&&selected" class="version-panel" aria-label="算法版本与交付状态入口">
   <header><div><h2>{{ versions?.algorithm.name||selectedAlgorithm?.name||selected }}</h2><h3>选择版本后读取只读交付状态（列表状态取自版本记录字段，详情以发布记录投影为准）</h3></div><span v-if="versions">共 {{ versions.total }} 个版本</span></header>
   <el-alert v-if="reads.errors.versions" :title="reads.errors.versions" type="error" :closable="false"/>
   <el-alert v-if="selectedAlgorithm&&String(selectedAlgorithm.provider_type||'').toUpperCase()!=='CHANG_LIAN'" title="当前算法提供方不是 CHANG_LIAN；新畅联交付投影可能只返回身份未就绪等事实，不作为可交付依据。" type="warning" :closable="false"/>
   <el-table :data="versions?.items||[]" row-key="id" v-loading="reads.busy.versions" empty-text="暂无版本">
    <el-table-column label="模型版本" min-width="200"><template #default="{row}"><strong>{{ row.version_name||row.id }}</strong><small>{{ row.id }}</small></template></el-table-column>
    <el-table-column prop="version_no" label="版本号" width="120"/>
    <el-table-column label="训练状态" min-width="110"><template #default="{row}">{{ row.training_status||'未提供' }}</template></el-table-column>
    <el-table-column label="版本记录字段 · 发布状态" min-width="150"><template #default="{row}"><el-tag :type="tagType(row.external_publish_status)">{{ stateText(row.external_publish_status) }}</el-tag></template></el-table-column>
    <el-table-column label="完成时间" min-width="150"><template #default="{row}">{{ date(row.finished_at||row.created_at) }}</template></el-table-column>
    <el-table-column label="操作" min-width="190"><template #default="{row}"><el-button link :disabled="versionId===row.id" @click="openStatus(row.id)">{{ versionId===row.id?'当前只读详情':'查看交付状态（只读）' }}</el-button></template></el-table-column>
   </el-table>
   <el-pagination v-if="versions" :current-page="versions.page" :page-size="versions.page_size" :total="versions.total" layout="prev, pager, next" @current-change="changeVersionPage"/>
  </section>
  <section v-if="versionId" class="version-panel publish-detail" aria-label="外部发布只读详情" v-loading="reads.busy.publication">
   <header class="publish-detail-head">
    <div><h2>交付状态</h2><p>{{ status?.algorithm.name||selectedAlgorithm?.name||selected||'版本交付' }} · {{ status?.version.version_name||versionId }}</p></div>
    <div class="header-actions"><el-tag v-if="status" :type="overallTagType" effect="plain">{{ overallStatus }}</el-tag><el-button @click="loadStatus">重新读取</el-button></div>
   </header>
   <el-alert v-if="reads.errors.publication" :title="reads.errors.publication" type="error" :closable="false"/>
   <template v-if="status">
    <section class="publish-summary" aria-label="交付状态摘要">
     <div class="publish-state-grid">
      <div><span>本地版本记录</span><strong>{{ stateText(status.version.external_publish_status) }}</strong></div>
      <div><span>本地发布准入</span><strong>{{ readyText }}</strong></div>
      <div><span>远端发布记录</span><strong>{{ remoteRecordText }}</strong></div>
      <div><span>最近远端核对</span><strong>{{ remoteCheckedText }}</strong></div>
     </div>
     <div class="publish-guidance">
      <div><span>实际差异</span><strong>{{ differenceText }}</strong></div>
      <div><span>下一步</span><strong>{{ nextAction }}</strong></div>
     </div>
    </section>
    <el-alert v-if="status.identity_ready===false" type="warning" :closable="false" title="外部身份未就绪，版本不能进入正式交付">
     <p v-for="issue in status.identity_issues||[]" :key="issue.code||issue.message||issue.detail">{{ safe(issue.message||issue.detail)||'外部身份校验未就绪' }}</p>
    </el-alert>
    <el-alert v-if="status.transport_ready===false" type="warning" :closable="false" title="交付传输未就绪">
     <p v-for="issue in status.transport_issues||[]" :key="issue.code||issue.message||issue.detail">{{ safe(issue.message||issue.detail)||'交付传输未就绪' }}</p>
    </el-alert>
    <el-alert v-if="pending" title="交付提交结果待核验" type="warning" :closable="false" />
    <div class="publish-actions">
     <el-button v-if="canPublish" type="primary" :loading="publishing" @click="publishVersion">{{status.publication?.status==='FAILED'||status.publication?.status==='PARTIAL'?'确认按原发布记录重试':'确认发布当前版本'}}</el-button>
     <el-button v-if="pending" :loading="reads.busy.publication" @click="loadStatus">核对原发布记录</el-button>
     <el-button :loading="remoteBusy" :disabled="!!remoteBusy||reads.busy.publication" @click="remoteCheck">核对远端状态</el-button>
     <p v-if="publishNotice" role="status">{{publishNotice}}</p>
     <p v-if="remoteNotice" role="status">{{remoteNotice}}</p>
     <el-alert v-if="publishError" :title="publishError" type="warning" :closable="false"/>
     <el-alert v-if="remoteError" :title="remoteError" type="warning" :closable="false"/>
    </div>
    <p class="publish-scope">已发现可交付产物 {{ (status.discovered||[]).length }} 份 · 已映射 {{ status.mapped_artifact_count??'未提供' }} · 阻塞 {{ status.blocked_artifact_count??'未提供' }} · 关闭发布 {{ status.ignored_artifact_count??'未提供' }} · 延后转换 {{ status.deferred_conversion_count??'未提供' }}</p>
    <section v-if="status.artifacts?.length" class="publish-artifacts-summary" aria-label="交付产物摘要">
     <h3>交付产物</h3>
     <el-table :data="status.artifacts" row-key="artifact_id" size="small" max-height="320">
      <el-table-column label="产物" min-width="200"><template #default="{row}"><strong>{{ row.file_name||row.artifact_id||'未登记' }}</strong><small>目标 {{ row.target||'未提供' }} · 芯片 {{ row.remote_chip_code||row.mapped_chip_code||row.chip_code||'通用' }}</small></template></el-table-column>
      <el-table-column label="交付角色" min-width="140"><template #default="{row}">{{ roleLabel(row) }}</template></el-table-column>
      <el-table-column label="同步状态" min-width="150"><template #default="{row}"><span>{{ stateText(row.sync_status) }}</span><small v-if="row.review_required" class="publish-warning">需人工核对身份或映射</small><small v-if="row.last_error" class="publish-error">{{ safe(row.last_error) }}</small></template></el-table-column>
      <el-table-column label="映射" width="130"><template #default="{row}">{{ mappingLabel(row) }}</template></el-table-column>
     </el-table>
    </section>
    <p v-else class="evidence-note">该版本尚未发现可交付产物；不能视为已发布。</p>
    <details class="publish-technical">
     <summary><strong>完整交付证据与技术详情</strong><span>技术信息</span></summary>
     <el-alert title="数值质量状态、硬件验证状态、发布准入状态是三项独立事实；只有后端判定可正式启用时才呈现 FORMAL_ACTIVATION，UNVERIFIED_ATTACHMENT 仅为未验证附件。" type="warning" :closable="false"/>
     <ReadOnlyFacts :fields="statusFacts"/>
     <pre v-if="status.identity_issues?.length" class="publish-json">{{ JSON.stringify(status.identity_issues,null,2) }}</pre>
     <pre v-if="status.transport_issues?.length" class="publish-json">{{ JSON.stringify(status.transport_issues,null,2) }}</pre>
     <h3>发布记录</h3>
     <el-alert v-if="!status.publication" title="尚未创建发布记录：该版本还没有进入外部交付流程。" type="info" :closable="false"/>
     <template v-else>
      <ReadOnlyFacts :fields="publicationFacts"/>
      <el-alert v-if="status.publication.last_error" :title="'发布失败原因：'+safe(status.publication.last_error)" type="error" :closable="false"/>
     </template>
     <h3>交付产物与独立事实</h3>
     <el-table :data="status.artifacts||[]" empty-text="该版本尚未发现可交付产物">
      <el-table-column label="产物 / 目标芯片" min-width="210"><template #default="{row}"><strong>{{ row.file_name||row.artifact_id||'未登记' }}</strong><small>目标 {{ row.target||'未提供' }} · 芯片 {{ row.remote_chip_code||row.mapped_chip_code||row.chip_code||'通用' }}</small><small>产物 {{ row.artifact_id||'未登记' }} · {{ row.size_bytes??'大小未提供' }} bytes</small></template></el-table-column>
      <el-table-column label="外部平台关联（映射）" min-width="220"><template #default="{row}"><el-tag :type="row.publish_mapping_status==='mapped'?'success':row.publish_mapping_status==='blocked'?'warning':'info'">{{ mappingLabel(row) }} {{ row.publish_mapping_status||'' }}</el-tag><small>算力环境 {{ row.compute_platform_id||'未绑定' }}</small><small v-if="row.publish_mapping_detail">{{ safe(row.publish_mapping_detail) }}</small><small>交付角色 {{ roleLabel(row) }} · {{ row.delivery_role||'' }}</small><small>包含在本次交付：{{ row.included_in_delivery===false?'否':'是' }} · 远端已登记：{{ row.remote_registered?'是':'否' }}</small></template></el-table-column>
      <el-table-column label="发布记录与同步状态" min-width="240"><template #default="{row}"><el-tag :type="tagType(row.sync_status)">{{ row.sync_status||'未提供' }}</el-tag><small>Weight {{ row.external_weight_id||'未确认' }}</small><small>上传 {{ row.upload_status||'未提供' }} · 存储 {{ row.storage_status||'未提供' }}</small><small>元数据同步 {{ row.metadata_sync_status||'未提供' }} · 远端身份 {{ row.remote_identity_status||'未提供' }}</small><small v-if="row.last_error" class="algorithm-blocked">失败原因：{{ safe(row.last_error) }}</small><small v-if="row.metadata_note">{{ safe(row.metadata_note) }}</small><small v-if="row.review_required" class="algorithm-blocked">需人工核对：{{ safe(row.recovery_plan?.reason)||row.recovery_plan?.code||'未提供原因' }}（建议 {{ row.recovery_plan?.suggested_operation||'READ_ONLY_RECOVERY' }}）</small></template></el-table-column>
      <el-table-column label="数值质量状态（独立事实）" min-width="210"><template #default="{row}"><el-tag :type="tagType(quality(row).numeric_status)">{{ quality(row).numeric_status||'未提供' }}</el-tag><small>{{ quality(row).numeric_required===true?'转换产物需数值证据':quality(row).numeric_required===false?'原始模型不要求数值证据':'数值证据要求未提供' }}</small><small>证据 {{ quality(row).numeric_evidence?.eligible===true?'合格':quality(row).numeric_evidence?.eligible===false?'不合格':'未提供' }} · 结论 {{ quality(row).numeric_evidence?.verdict||'未提供' }} · 样本 {{ quality(row).numeric_evidence?.sample_count??'未提供' }}</small><small>{{ quality(row).numeric_status_alone_is_sufficient===false?'数值状态本身不构成准入依据':'未提供充分性说明' }}</small></template></el-table-column>
      <el-table-column label="硬件验证状态（独立事实）" min-width="170"><template #default="{row}"><el-tag :type="quality(row).hardware_acceptance==='VERIFIED'?'success':'warning'">{{ quality(row).hardware_acceptance||'未提供' }}</el-tag><small>{{ quality(row).hardware_verified===true?'已记录实机验证':'未记录实机验证，不得视为通过' }}</small></template></el-table-column>
      <el-table-column label="发布准入状态（独立事实）" min-width="210"><template #default="{row}"><el-tag :type="quality(row).formal_activation_eligible===true?'success':'warning'">{{ quality(row).formal_activation_eligible===true?'可正式启用':quality(row).formal_activation_eligible===false?'不可正式启用':'未提供 · 不视为可正式启用' }}</el-tag><small>后端 formal_activation_eligible={{ quality(row).formal_activation_eligible===true?'true':quality(row).formal_activation_eligible===false?'false':'未提供' }}</small><small v-if="quality(row).code">准入码 {{ quality(row).code }}</small><small v-if="reasonsText(quality(row).reasons)">原因：{{ reasonsText(quality(row).reasons) }}</small></template></el-table-column>
      <el-table-column label="交付呈现（后端原值）" min-width="200"><template #default="{row}"><el-tag :type="presentation(row).type">{{ presentation(row).raw }}</el-tag><small>{{ presentation(row).label }}</small><small v-if="presentation(row).note">{{ presentation(row).note }}</small><small>仅附件可交付：{{ quality(row).attachment_delivery_allowed===true?'是':quality(row).attachment_delivery_allowed===false?'否':'未提供' }}</small></template></el-table-column>
     </el-table>
     <p><small>数值质量、硬件验证、发布准入分别由后端投影原样展示，互不替代。远端对账由原发布 Owner 只读核对；版本回退在算法库的合法相邻版本入口执行，不提供无确认的远端回退。</small></p>
    </details>
   </template>
  </section>
 <el-empty v-if="!algorithms&&!reads.busy.algorithms&&!versionId" description="暂无外部平台算法"/>
 </section>
</template>
<style scoped>
.external-publish{min-width:0}
.external-publish.embedded .publish-detail{margin:0;padding:0;border:0;background:transparent}
.publish-detail-head,.header-actions{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.publish-detail-head h2{margin:0;font-size:20px}
.publish-detail-head p{margin:4px 0 0;color:var(--workspace-muted);font-size:12px;line-height:1.6;overflow-wrap:anywhere}
.publish-detail-head .header-actions{margin-inline-start:auto;justify-content:flex-end}
.publish-summary{display:grid;gap:10px;margin:12px 0;padding:12px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-panel);background:var(--ui-field-bg)}
.publish-state-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}
.publish-state-grid>div,.publish-guidance>div{min-width:0;padding:8px 10px;border:1px solid var(--ui-border);border-radius:10px;background:var(--ui-surface)}
.publish-state-grid span,.publish-guidance span{display:block;color:var(--ui-text-secondary);font-size:12px}
.publish-state-grid strong,.publish-guidance strong{display:block;margin-top:4px;font-size:14px;overflow-wrap:anywhere}
.publish-guidance{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;padding-top:10px;border-top:1px solid var(--ui-border-soft)}
.publish-actions{display:flex;align-items:center;flex-wrap:wrap;gap:8px;margin:12px 0}
.publish-actions :deep(.el-button){margin:0}
.publish-actions p{margin:0;color:var(--ui-text-secondary);font-size:13px}
.publish-scope{margin:10px 0;color:var(--workspace-muted);font-size:12px;line-height:1.6;overflow-wrap:anywhere}
.publish-artifacts-summary h3{margin:10px 0 8px;font-size:15px}
.publish-artifacts-summary small{display:block;margin-top:2px;color:var(--ui-text-secondary);font-size:12px;overflow-wrap:anywhere}
.publish-warning{color:var(--ui-warning)!important}
.publish-error{color:var(--ui-danger)!important}
.publish-technical{margin-top:14px;padding-top:10px;border-top:1px solid var(--ui-border-soft)}
.publish-technical>summary{display:flex;align-items:center;justify-content:space-between;gap:10px;cursor:pointer;list-style:none}
.publish-technical>summary::-webkit-details-marker{display:none}
.publish-technical>summary strong{font-size:14px}
.publish-technical>summary span{color:var(--ui-text-secondary);font-size:12px}
.publish-technical[open]>summary{margin-bottom:10px}
.publish-technical h3{margin:16px 0 8px;font-size:15px}
.publish-json{max-height:180px;overflow:auto;margin:8px 0;padding:8px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-control);background:var(--ui-surface);font-size:11px;line-height:1.5;white-space:pre-wrap;word-break:break-word}
.evidence-note{margin:9px 0;color:var(--workspace-muted);font-size:12px;line-height:1.6}
@media(max-width:900px){.publish-state-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:600px){.publish-state-grid,.publish-guidance{grid-template-columns:minmax(0,1fr)}}
</style>
