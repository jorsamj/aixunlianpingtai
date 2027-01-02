<script setup lang="ts">
import WorkspaceStatus, {type StatusTone} from '../components/WorkspaceStatus.vue';
import {computed,h,onBeforeUnmount,ref,shallowRef,useTemplateRef} from 'vue';
import {ElMessageBox} from 'element-plus';
import {useRoute} from 'vue-router';
import {browseError} from '../api/model-browse';
import {useReadScope} from '../composables/useReadScope';
import {request} from './http';
import {verificationReasonText} from './verification-reasons';
import MotherModelScan from './MotherModelScan.vue';
import {readWorkspaceSession,useWorkspace,workspaceActorKey} from './main';

const {projectId}=defineProps<{projectId:string}>();
const installWorkspace=useWorkspace(),installActor=installWorkspace.actorKey;
const controller=new AbortController(),reads=useReadScope(controller);
onBeforeUnmount(()=>controller.abort());
const section=shallowRef(useRoute().query.section==='assets'?'assets':'environment');
const uploadInput=useTemplateRef<HTMLInputElement>('uploadInput');
const uploadDialog=ref(false),selectedUpload=shallowRef<File>(),uploadError=ref(''),uploadReceipt=ref('');
const detailTab=ref('overview');
const mobileQuery=window.matchMedia('(max-width: 700px)');
const compactAssets=ref(mobileQuery.matches);
function onViewport(event:MediaQueryListEvent){compactAssets.value=event.matches}
mobileQuery.addEventListener('change',onViewport);
onBeforeUnmount(()=>mobileQuery.removeEventListener('change',onViewport));

interface GpuRow {id?:string;name?:string;available?:boolean;memory_total_mb?:number;error?:string}
interface DeviceReport {
  ok?:boolean;error?:string;python_executable?:string;torch_version?:string;ultralytics_version?:string;
  cuda_version?:string;cuda_available?:boolean;cpu_name?:string;gpus?:GpuRow[];recommended?:string;
  work_dir?:string;conda_env?:string|null;weights_dir?:string;datasets_dir?:string;runs_dir?:string;probed_at?:string;
}
interface MotherAsset {
  asset_id?:string;file_name?:string;name?:string;sha256?:string;size_bytes?:number;source?:string;
  format?:string;validation_status?:string;validation_error?:string;trainable?:boolean;
  framework?:string;task?:string;architecture?:string;scale?:string;verification_method?:string;
  nc?:number;names?:string[];
  public_mother_eligible?:boolean;public_mother_code?:string;public_mother_detail?:string;
  public_unproven_versions?:HistoryVersion[];
  algorithm_scope?:{project_id?:string;algorithm_id?:string}|null;
  local_usage?:{status:string;message:string};
}
interface HistoryVersion {
  project_id?:string;algorithm_id?:string;algorithm_name?:string;version_id?:string;version_name?:string;
  model_name?:string;reason?:string;error?:string;
}
interface PublicReceipt {
  ok?:boolean;asset_id?:string;public_mother_eligible?:boolean;code?:string;detail?:string;
  unproven_versions?:HistoryVersion[];backfilled?:HistoryVersion[];backfill_failures?:HistoryVersion[];
}
interface AssetPage {items?:MotherAsset[];verification_environment?:{status?:string;code?:string}}
interface NodeWeight {name?:string;path?:string;size_bytes?:number;status?:string;trainable?:boolean}
interface NodeInventoryRow {
  node_id?:string;display_name?:string;online?:boolean;install_available?:boolean;status?:string;
  status_message?:string;scanned_at?:string;truncated?:boolean;items?:NodeWeight[];
  diagnostics?:{code:string;message:string}[];skipped_entries?:number|null;
}
interface InstallRow {
  task_id?:string;asset_id?:string;node_id?:string;status?:string;progress?:number;stage?:string;
  error?:string;created_at?:string;finished_at?:string;installed?:boolean;verified_sha256?:string|null;
}

const devices=ref<DeviceReport|null>(null),assets=ref<AssetPage|null>(null);
const inventory=ref<NodeInventoryRow[]>([]),installations=ref<InstallRow[]>([]);
const devicesUpdated=ref('');
const assetsUpdated=ref(''),inventoryUpdated=ref(''),installationsUpdated=ref('');
const actionError=ref(''),notice=ref(''),verifying=ref(''),uploading=ref(false);
const assetsLoaded=ref(false),installationsLoaded=ref(false),inventoryLoaded=ref(false);
const assetQuery=shallowRef(''),classQuery=shallowRef(''),selectedAssetId=shallowRef('');
const qualifying=shallowRef(false),qualificationReceipt=shallowRef<PublicReceipt>();
const detailMessage=shallowRef(''),detailError=shallowRef('');
const assetRows=computed(()=>assets.value?.items||[]);
const assetFacets=[
  {key:'source',label:'来源',value:assetSource},
  {key:'architecture',label:'架构',value:(asset:MotherAsset)=>asset.architecture||asset.framework||'未核验'},
  {key:'scope',label:'作用域',value:(asset:MotherAsset)=>asset.algorithm_scope?'算法专属':'无专属限制'},
  {key:'validation',label:'安全校验',value:(asset:MotherAsset)=>validationState(asset.validation_status).label},
  {key:'qualification',label:'公共资格',value:(asset:MotherAsset)=>publicState(asset).label},
] as const;
const assetFilters=ref<Record<(typeof assetFacets)[number]['key'],string>>({
  source:'',architecture:'',scope:'',validation:'',qualification:'',
});
const facetOptions=computed(()=>assetFacets.map(facet=>({
  ...facet,options:[...new Set(assetRows.value.map(facet.value))].sort((a,b)=>a.localeCompare(b,'zh-CN')),
})));
const inventorySummary=computed(()=>[
  {label:'已读取资产',count:assetRows.value.length},
  {label:'安全校验通过',count:assetRows.value.filter(row=>row.validation_status==='VERIFIED').length},
  {label:'公共资格待核验',count:assetRows.value.filter(row=>!row.algorithm_scope&&row.public_mother_code==='PUBLIC_ELIGIBILITY_UNPROVEN').length},
  {label:'待安全校验',count:assetRows.value.filter(row=>row.validation_status==='UNVERIFIED').length},
]);
const hasAssetFilters=computed(()=>!!assetQuery.value.trim()||Object.values(assetFilters.value).some(Boolean));
function resetAssetFilters(){
  assetQuery.value='';
  for(const {key} of assetFacets)assetFilters.value[key]='';
}
const selectedAsset=computed(()=>assets.value?.items?.find(row=>row.asset_id===selectedAssetId.value));
const assetDialog=computed({get:()=>!!selectedAssetId.value,set:open=>{if(!open)selectedAssetId.value=''}});
const filteredAssets=computed(()=>{
  const query=assetQuery.value.trim().toLowerCase();
  return assetRows.value.filter(row=>
    (!query||[row.file_name,row.name,row.asset_id,row.sha256].some(value=>value?.toLowerCase().includes(query)))&&
    assetFacets.every(facet=>!assetFilters.value[facet.key]||facet.value(row)===assetFilters.value[facet.key]));
});
const originalClasses=computed(()=>Array.isArray(selectedAsset.value?.names)
  ?selectedAsset.value.names.map((name,classId)=>({classId,name})) : []);
const filteredClasses=computed(()=>{
  const query=classQuery.value.trim().toLowerCase();
  return originalClasses.value.filter(row=>!query||String(row.classId)===query||row.name.toLowerCase().includes(query));
});
const visibleInstallations=computed(()=>installations.value.filter(row=>row.asset_id===selectedAssetId.value));
const verifiedInstalls=computed(()=>selectedAsset.value?.sha256
  ?visibleInstallations.value.filter(row=>row.installed===true&&row.verified_sha256===selectedAsset.value?.sha256).length:0);
const installCursors=ref<string[]>(['']),installNext=ref('');
// The probe timestamp is rendered as local time; an unparseable value is shown
// verbatim instead of being replaced by "now".
function probedAtText(value?:string){
  if(!value)return '未提供';
  const date=new Date(value);
  return Number.isNaN(date.getTime())?value:date.toLocaleString('zh-CN',{hour12:false});
}
const distributionStatus=computed(()=>{  if(!inventoryLoaded.value)return '远程分发目标尚未读取';
  if(!inventory.value.length)return '没有配置远程分发节点';
  if(!inventory.value.some(node=>node.online===true))return '远程 Agent 均不在线';
  if(!inventory.value.some(node=>node.install_available===true))return '在线 Agent 未启用模型安装能力';
  return '有可用远程分发目标';
});
// Installation is an explicit user action against the existing resource-task owner.
// Disabled reasons come from the same evidence the backend checks, never guessed.
const installAssetId=ref(''),installNodeId=ref(''),installing=ref(false),cancellingTask=ref('');
const installDialog=ref(false),boundInstall=shallowRef<{id:string;sha:string;name:string}>();
const installShaCopied=ref(false);
const installDialogNode=ref(''),installDialogError=ref(''),installDialogReceipt=ref(''),installUncertain=ref(false);
const installJournalKey=installActor?'mother-model-install:v1:'+installActor:'';
interface InstallIntent {assetId:string;nodeId:string;sha256:string;startedAt:string;operationId?:string}
interface InstallReceipt {ok:boolean;task_id:string;status:string;deduplicated?:boolean;
 operation_id:string;asset_id:string;node_id:string;sha256:string}
const originalInstall=shallowRef<InstallIntent>();
try{
  const stored=installJournalKey?localStorage.getItem(installJournalKey):null;
  if(stored!==null){
    originalInstall.value=JSON.parse(stored);
    installUncertain.value=true;
    installDialogError.value='原安装请求结果待核验，请查阅安装任务记录。';
  }
}catch{installUncertain.value=true;installDialogError.value='无法读取安装请求记录。'}
function acceptInstall(receipt:InstallReceipt,intent:InstallIntent){
  if(controller.signal.aborted||installWorkspace.actorKey!==installActor)
    throw new Error('登录账号已变化，原安装回执仍待当前操作者核验。');
  if(!receipt?.ok||!receipt.task_id||!receipt.status||receipt.operation_id!==intent.operationId
      ||receipt.asset_id!==intent.assetId||receipt.node_id!==intent.nodeId||receipt.sha256!==intent.sha256)
    throw new Error('安装受理回执未匹配原操作、资产、节点与摘要');
  if(localStorage.getItem(installJournalKey)===JSON.stringify(intent))localStorage.removeItem(installJournalKey);
  originalInstall.value=undefined;
  installUncertain.value=false;
  installDialogError.value='';
  return receipt.deduplicated
    ?`已存在同一资产与节点的安装任务 ${receipt.task_id}（${receipt.status}）`
    :`安装任务已提交：${receipt.task_id}（${receipt.status}）`;
}
async function verifyInstall(){
  const intent=originalInstall.value;
  if(!intent?.operationId||installing.value)return;
  installing.value=true;
  try{
    if(workspaceActorKey(await readWorkspaceSession(controller.signal))!==installActor)
      throw new Error('登录账号已变化，请重新打开安装记录。');
    const receipt=await request<InstallReceipt>(`/api/v63/base-models/install-operations/${encodeURIComponent(intent.operationId)}`,
      {signal:controller.signal,cache:'no-store'});
    const message=acceptInstall(receipt,intent);
    if(installDialog.value)installDialogReceipt.value=message;
    else notice.value=message;
    await loadInstallations('');
  }catch(e){
    const failure=e as Error&{httpStatus?:number};
    installDialogError.value=failure.httpStatus===404?'尚未查到原安装回执，写入仍待核验。':failure.message;
  }finally{installing.value=false}
}
const installableAssets=computed(()=>(assets.value?.items||[]).filter(row=>row.validation_status==='VERIFIED'&&row.trainable===true));
const installTargets=computed(()=>inventory.value.filter(row=>row.online===true&&row.install_available===true));
const installBlockedReason=computed(()=>{
  if(!assetsLoaded.value)return '尚未读取母模型资产';
  if(!installableAssets.value.length)return '没有已通过安全校验且可训练的母模型资产';
  if(!inventoryLoaded.value)return '尚未读取节点分发目标';
  if(!installTargets.value.length)return distributionStatus.value;
  return '';
});
function openAssetInstall(asset:MotherAsset){
  if(!asset.asset_id||!asset.sha256||!installableAssets.value.includes(asset))return;
  boundInstall.value={id:asset.asset_id,sha:asset.sha256,name:assetName(asset)};
  installDialogNode.value='';installDialogReceipt.value='';
  installShaCopied.value=false;
  if(!installUncertain.value)installDialogError.value='';
  installDialog.value=true;
}
async function installModel(bound=false){
  if(installing.value||installUncertain.value)return;
  const input=bound?boundInstall.value:undefined;
  const assetId=input?.id||installAssetId.value,nodeId=bound?installDialogNode.value:installNodeId.value;
  const asset=installableAssets.value.find(row=>row.asset_id===assetId);
  if(!assetId||!nodeId||!installTargets.value.some(node=>node.node_id===nodeId))return;
  if(!asset?.sha256||!/^[a-f0-9]{64}$/.test(asset.sha256)||(bound&&input?.sha!==asset.sha256)){
    installDialogError.value='资产或摘要已变化，请重新读取资产。';return;
  }
  installing.value=true;actionError.value='';notice.value='';
  let sent=false;
  let intent:InstallIntent|undefined;
  try{
    if(workspaceActorKey(await readWorkspaceSession(controller.signal))!==installActor)
      throw new Error('登录账号已变化，请重新打开安装记录。');
    if(!installJournalKey||localStorage.getItem(installJournalKey)!==null)throw new Error('无法确认当前账号，或原安装请求仍待核验');
    const operationId=Array.from(crypto.getRandomValues(new Uint8Array(16)),byte=>byte.toString(16).padStart(2,'0')).join('');
    const record={assetId,nodeId,sha256:asset.sha256,startedAt:new Date().toISOString(),operationId};
    intent=record;
    async function submit(){
      if(localStorage.getItem(installJournalKey)!==null)throw new Error('原安装请求仍待核验');
      localStorage.setItem(installJournalKey,JSON.stringify(record));
      originalInstall.value=record;sent=true;
      const result=await request<InstallReceipt>(`/api/v63/base-models/assets/${encodeURIComponent(assetId)}/install`,
        {method:'POST',signal:controller.signal,body:JSON.stringify({node_id:nodeId,expected_sha256:record.sha256,operation_id:operationId})});
      const message=acceptInstall(result,record);
      sent=false;
      return message;
    }
    const message=navigator.locks?await navigator.locks.request(installJournalKey,{signal:controller.signal},submit):await submit();
    if(bound)installDialogReceipt.value=message;
    else notice.value=message;
    await loadInstallations(installCursors.value.at(-1)||'');
  }catch(e){
    const cause=e as Error&{httpStatus?:number;outcome?:string};
    if(sent&&cause.outcome!=='UNKNOWN'&&[400,401,403,404,422].includes(cause.httpStatus??0)){
      try{
        if(localStorage.getItem(installJournalKey)===JSON.stringify(intent))localStorage.removeItem(installJournalKey);
        originalInstall.value=undefined;sent=false;
      }catch{/* retain the original request */}
    }
    if(sent){
      installUncertain.value=true;
      installDialogError.value=`安装结果待核验：${cause.message}`;
      await loadInstallations('');
    }else installDialogError.value=cause.message;
    if(!bound)actionError.value=installDialogError.value;
  }
  finally{installing.value=false}
}
async function cancelInstallation(taskId?:string){
  if(!taskId||cancellingTask.value)return;
  try{await ElMessageBox.confirm(
    `取消安装任务 ${taskId}？已经开始的远端安装可能无法完全撤回，最终回执以 Agent 上报为准。`,
    '取消安装任务',{type:'warning',confirmButtonText:'取消任务',cancelButtonText:'返回'});}catch{return}
  cancellingTask.value=taskId;actionError.value='';notice.value='';
  try{
    await request(`/api/v63/base-models/installations/${encodeURIComponent(taskId)}/cancel`,{method:'POST'});
    notice.value=`已请求取消安装任务 ${taskId}；最终状态以服务端权威状态为准。`;
    await loadInstallations(installCursors.value.at(-1)||'');
  }catch(e){actionError.value=`取消安装任务失败：${(e as Error).message}`}
  finally{cancellingTask.value=''}
}

// Real mother-model validation states from the asset owner; nothing is guessed.
const validationStates:Partial<Record<string,{label:string;tone:StatusTone}>> = {
  UNVERIFIED:{label:'待校验',tone:'pending'},
  CHECKING:{label:'校验中',tone:'running'},
  VERIFIED:{label:'校验通过',tone:'success'},
  INVALID:{label:'不兼容权重',tone:'failed'},
  INCOMPATIBLE:{label:'任务类型不兼容',tone:'failed'},
  SANDBOX_UNAVAILABLE:{label:'校验环境不可用',tone:'warning'},
  FAILED:{label:'校验失败',tone:'failed'},
  INTERRUPTED:{label:'校验中断',tone:'warning'},
};
const validationState=(status?:string)=>validationStates[String(status||'')]??{label:status||'未提供',tone:'unknown' as const};
function sizeText(value?:number){
  if(typeof value!=='number'||!Number.isFinite(value)||value<0)return '未提供';
  if(value<1024)return `${value} B`;
  if(value<1048576)return `${(value/1024).toFixed(1)} KiB`;
  return `${(value/1048576).toFixed(1)} MiB`;
}
const assetName=(asset:MotherAsset)=>asset.name||asset.file_name||asset.asset_id||'未命名资产';
function publicState(asset:MotherAsset){
  if(asset.algorithm_scope||asset.public_mother_code==='PUBLIC_ELIGIBILITY_SCOPED')return {label:'算法专属',tone:'disabled' as const};
  if(asset.public_mother_eligible===true)return {label:'公共资格已确认',tone:'ready' as const};
  if(asset.public_mother_code==='PUBLIC_ELIGIBILITY_UNPROVEN')return {label:'公共资格待核验',tone:'warning' as const};
  return asset.public_mother_eligible===false
    ? {label:'未获公共资格',tone:'disabled' as const}
    : {label:'公共资格未上报',tone:'unknown' as const};
}
function assetSource(asset:MotherAsset){
  if(asset.algorithm_scope)return '算法专属上传';
  if(asset.source==='upload')return '用户上传';
  if(asset.source==='controller_discovery')return '本机登记';
  return asset.source||'未提供';
}
function verificationMethod(asset:MotherAsset){
  if(asset.verification_method==='official_release_sha256')return '官方发布 SHA256';
  if(asset.verification_method==='sandbox_probe')return '隔离探测';
  return asset.verification_method||'未提供';
}
function localState(asset:MotherAsset){
  if(asset.local_usage?.status==='AVAILABLE'&&!asset.algorithm_scope&&asset.public_mother_eligible!==true)
    return '本机文件与环境可用，公共资格尚未确认';
  return asset.local_usage?.message||'本机使用状态未核验';
}
function openAsset(asset:MotherAsset){
  if(!asset.asset_id)return;
  classQuery.value='';detailMessage.value='';detailError.value='';qualificationReceipt.value=undefined;
  detailTab.value='overview';
  selectedAssetId.value=asset.asset_id;
}
function validInstallSha(value?:string){return /^[a-f0-9]{64}$/i.test(value||'')}
async function copyInstallSha(){
  const sha=boundInstall.value?.sha;
  if(!validInstallSha(sha))return;
  try{await navigator.clipboard.writeText(sha!);installShaCopied.value=true;installDialogError.value=''}
  catch{installDialogError.value='当前环境无法访问剪贴板，请选中 SHA256 手动复制。'}
}
async function copyAssetSha(){
  const sha=selectedAsset.value?.sha256;
  if(!sha)return;
  try{await navigator.clipboard.writeText(sha);detailMessage.value='已复制 SHA256';detailError.value=''}
  catch{detailError.value='当前环境无法访问剪贴板，请选中摘要手动复制。'}
}
async function recheckPublic(asset:MotherAsset,backfill=false){
  const id=asset.asset_id;
  if(!id||asset.algorithm_scope||qualifying.value)return;
  qualifying.value=true;
  detailError.value='';detailMessage.value='';qualificationReceipt.value=undefined;
  try{
    if(backfill){
      try{await ElMessageBox.confirm('仅从已登记的原始产物或真实文件补齐本次待核验版本的摘要，然后重新核对公共资格。','补齐历史摘要',{
        type:'warning',confirmButtonText:'补齐并核对',cancelButtonText:'返回',
      });}catch{return}
    }
    const result=await request<PublicReceipt>(
      `/api/v63/base-models/assets/${encodeURIComponent(id)}/public-eligibility${backfill?'?backfill=true':''}`,
      {method:'POST',signal:controller.signal});
    if(result?.ok!==true||result.asset_id!==id||typeof result.public_mother_eligible!=='boolean')
      throw new Error('资格核对回执身份不完整');
    qualificationReceipt.value=result;
    detailMessage.value=result.public_mother_eligible?'公共资格已核对并确认。':'已完成资格核对，公共资格尚未确认。';
    await loadAssets();
  }catch(error){
    if(!controller.signal.aborted){
      detailError.value=`${browseError(error)}。请刷新资产核对当前资格。`;
      await loadAssets();
    }
  }finally{qualifying.value=false}
}
const cudaLabel=computed(()=>{
  const row=devices.value;
  if(!row)return '未读取';
  if(row.cuda_available===true)return `CUDA 可用${row.cuda_version?` · ${row.cuda_version}`:''}`;
  if(row.cuda_available===false)return `CUDA 不可用${row.cuda_version?` · ${row.cuda_version}`:''}`;
  return 'CUDA 状态未提供';
});

// Environment probing spawns the training interpreter, so it only runs on an
// explicit user action; the page never auto-detects on open.
function loadDevices(){
  return reads.run('devices',signal=>request<DeviceReport>('/api/v62/training-devices',{signal}),value=>{
   devicesUpdated.value=new Date().toLocaleTimeString('zh-CN',{hour12:false});
    if(!Array.isArray(value.gpus)&&value.ok!==false)throw new Error('训练环境响应缺少设备证据');
    devices.value=value;
  });
}
function loadAssets(){
  return reads.run('assets',signal=>request<AssetPage>('/api/v63/base-models/assets',{signal}),value=>{
    if(!Array.isArray(value.items))throw new Error('母模型资产响应格式无效');
    assets.value=value;assetsLoaded.value=true;
    assetsUpdated.value=new Date().toLocaleTimeString('zh-CN',{hour12:false});
  });
}
function loadInventory(){
  return reads.run('inventory',signal=>request<{items:NodeInventoryRow[]}>('/api/v63/base-models/node-inventory',{signal}),value=>{
    if(!Array.isArray(value.items))throw new Error('节点母模型清单格式无效');
    inventory.value=value.items;inventoryLoaded.value=true;
    inventoryUpdated.value=new Date().toLocaleTimeString('zh-CN',{hour12:false});
  });
}
function loadInstallations(cursor=''){
  return reads.run('installations',signal=>request<{items:InstallRow[];next_cursor?:string|null}>(
    `/api/v63/base-models/installations${cursor?`?cursor=${encodeURIComponent(cursor)}`:''}`,{signal}),value=>{
    if(!Array.isArray(value.items))throw new Error('安装任务响应格式无效');
    installations.value=value.items;
    installCursors.value=[...installCursors.value.slice(0,installCursors.value.indexOf(cursor)+1)];
    installNext.value=value.next_cursor||'';
    installationsLoaded.value=true;
    installationsUpdated.value=new Date().toLocaleTimeString('zh-CN',{hour12:false});
  });
}
function nextInstallations(){
  if(!installNext.value)return;
  installCursors.value=[...installCursors.value,installNext.value];
  void loadInstallations(installNext.value);
}
function previousInstallations(){
  if(installCursors.value.length<2)return;
  const cursors=[...installCursors.value];
  cursors.pop();
  void loadInstallations(cursors.at(-1)||'');
}
async function verifyAsset(row:MotherAsset){
  const id=row.asset_id;
  if(!id||verifying.value||row.validation_status==='CHECKING')return;
  verifying.value=id;
  try{
    const verifyMessage=h('div',{class:'mother-verify-confirm'},[
      h('p',[h('strong','模型：'),h('span',assetName(row))]),
      h('p',[h('strong','来源：'),h('span',assetSource(row))]),
      h('p',[h('strong','动作：'),h('span','执行隔离环境内的模型安全校验')]),
      h('p',[h('strong','风险：'),h('span','校验可能占用资源；受理不等于通过，也不自动取得训练资格。')]),
    ]);
    try{await ElMessageBox.confirm(verifyMessage,'确认母模型安全校验',{
      type:'warning',confirmButtonText:'开始安全校验',cancelButtonText:'取消',
    });}catch{return}
    actionError.value='';notice.value='';
    const result=await request<{accepted?:boolean;asset_id?:string;validation_status?:string;deduplicated?:boolean}>(
      `/api/v63/base-models/assets/${encodeURIComponent(id)}/verify`,{method:'POST',body:JSON.stringify({}),signal:controller.signal});
    // The real contract answers accepted/asset_id/validation_status; anything else
    // is treated as unknown and resolved by re-reading the asset state instead of
    // submitting a second verification.
    if(result?.accepted!==true||result.asset_id!==id||!validationStates[String(result.validation_status||'')]){
      await loadAssets();
      actionError.value='校验受理回执不完整，已改为读取原资产状态；未重复提交。';
      return;
    }
    notice.value=`已受理母模型安全校验（${validationState(result.validation_status).label}）${result.deduplicated?'，同资产校验正在进行':''}；完成后刷新资产列表查看结论。`;
    await loadAssets();
  }catch(error){
    if(!controller.signal.aborted){
      actionError.value=`校验请求结果未知：${(error as Error).message}。已改为读取原资产状态，未重复提交。`;
      await loadAssets().catch(()=>{});
    }
  }finally{verifying.value=''}
}
function chooseUpload(event:Event){
  const input=event.target as HTMLInputElement;
  const file=input.files?.[0];
  input.value='';
  if(!file||uploading.value)return;
  uploadError.value='';uploadReceipt.value='';selectedUpload.value=undefined;
  if(!/^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}\.pt$/i.test(file.name.trim())){
    uploadError.value='母模型文件名仅支持字母、数字、点、横线和下划线，必须为 .pt。';return;
  }
  if(file.size<1024||file.size>1024**3){
    uploadError.value='请选择大小在 1 KiB 至 1 GiB 的母模型文件。';return;
  }
  selectedUpload.value=file;
}
async function uploadAsset(){
  const file=selectedUpload.value;
  if(!file||uploading.value)return;
  uploading.value=true;uploadError.value='';uploadReceipt.value='';
  selectedUpload.value=undefined;
  try{
    const body=new FormData();
    body.append('file',file);
    const result=await request<{ok?:boolean;asset_id?:string;sha256?:string;reused?:boolean;validation_status?:string;public_mother_eligible?:boolean;pending_public?:boolean;public_mother_detail?:string}>(
      `/api/v63/base-models/upload`,{method:'POST',body,signal:controller.signal});
    const valid=result?.ok===true&&/^pt_[0-9a-f]{24}$/.test(String(result.asset_id||''))
      &&/^[a-f0-9]{64}$/.test(String(result.sha256||''))&&typeof result.reused==='boolean'
      &&!!validationStates[String(result.validation_status||'')];
    if(!valid){uploadError.value='上传回执不完整，请刷新资产列表核对。';await loadAssets().catch(()=>{});return}
    const state=validationState(result.validation_status);
    const qualification=result.pending_public
      ?`公共资格待核验${result.public_mother_detail?`：${result.public_mother_detail}`:'。'}`
      :result.public_mother_eligible===true?'公共资格已确认。':'请在资产详情核对公共资格。';
    uploadReceipt.value=`${result.reused?'同内容已复用原资产':'已登记母模型'} ${result.asset_id} · ${state.label}。 ${qualification}`;
    await loadAssets();
  }catch(error){
    if(!controller.signal.aborted){uploadError.value=`${(error as Error).message}。请先核对资产列表。`;await loadAssets()}
  }finally{uploading.value=false}
}
function loadAll(){
  void loadAssets();void loadInventory();void loadInstallations();
}
loadAll();
</script>

<template>
 <section class="training-environments" aria-label="训练环境与母模型">
  <header class="env-head">
   <div class="env-actions">
   </div>
  </header>
  <el-alert v-if="actionError" :title="actionError" type="error" :closable="false"/>
  <el-alert v-if="notice" :title="notice" type="info" :closable="false"/>

  <el-tabs v-model="section" class="env-tabs">
  <el-tab-pane label="训练环境" name="environment">
  <section class="env-card workspace-panel" aria-label="训练运行环境">
   <header class="env-card-head">
    <h3>训练运行环境</h3>
    <el-button :loading="reads.busy.devices" @click="loadDevices">读取训练环境</el-button>
   </header>
   <el-alert v-if="reads.errors.devices" :title="reads.errors.devices" type="error" :closable="false"/>
   <p v-if="reads.errors.devices&&devices" class="env-stale" role="status">当前显示上次成功读取的训练环境探测结果（{{devicesUpdated||'读取时间未提供'}}）；本次刷新失败，环境结果可能不是最新。</p>
   <el-skeleton v-if="reads.busy.devices&&!devices" :rows="4" animated/>
   <p v-else-if="!devices" class="env-note">尚未探测。点击“读取训练环境”查看当前训练解释器、目录和设备。</p>
   <template v-else>
    <dl class="env-facts">
     <div><dt>解释器</dt><dd>{{devices.python_executable||'未提供'}}</dd></div>
     <div><dt>PyTorch</dt><dd>{{devices.torch_version||'未提供'}}</dd></div>
     <div><dt>Ultralytics</dt><dd>{{devices.ultralytics_version||'未提供'}}</dd></div>
     <div><dt>训练环境</dt><dd>{{devices.conda_env||'未检测到 Conda/venv 环境变量'}}</dd></div>
     <div><dt>模型目录</dt><dd>{{devices.weights_dir||'未提供'}}</dd></div>
     <div><dt>数据/缓存目录</dt><dd>{{devices.datasets_dir||'未提供'}}</dd></div>
     <div><dt>工作目录</dt><dd>{{devices.work_dir||'未提供'}}</dd></div>
     <div><dt>最近探测</dt><dd>{{probedAtText(devices.probed_at)}}</dd></div>
     <div><dt>CUDA</dt><dd>{{cudaLabel}}</dd></div>
     <div><dt>CPU</dt><dd>{{devices.cpu_name||'未提供'}}</dd></div>
     <div><dt>调度建议</dt><dd>{{devices.recommended||'未提供'}}</dd></div>
    </dl>
    <el-alert v-if="devices.error" :title="devices.error" type="warning" :closable="false"/>
    <el-table v-if="devices.gpus?.length" :data="devices.gpus" row-key="id" size="small" max-height="260">
     <el-table-column label="GPU" min-width="200" show-overflow-tooltip><template #default="{row}">{{row.id||'未提供'}} · {{row.name||'名称未提供'}}</template></el-table-column>
     <el-table-column label="可用" width="90"><template #default="{row}"><el-tag :type="row.available?'success':'info'" effect="plain" size="small">{{row.available?'可用':'不可用'}}</el-tag></template></el-table-column>
     <el-table-column label="显存" width="110"><template #default="{row}">{{row.memory_total_mb?row.memory_total_mb+' MB':'未提供'}}</template></el-table-column>
     <el-table-column label="错误" min-width="160" show-overflow-tooltip><template #default="{row}">{{row.error||'—'}}</template></el-table-column>
    </el-table>
    <p v-else class="env-note">本次探测没有上报 GPU；CPU 训练资格与可调度性仍由调度与资源证据决定。</p>
   </template>
  </section>
  </el-tab-pane>

  <el-tab-pane label="母模型资产" name="assets" lazy>
  <section class="env-card workspace-panel asset-catalog" aria-label="母模型资产">
   <header class="env-card-head">
    <h3>母模型资产</h3>
    <div class="env-actions">
     <el-button type="primary" :loading="uploading" @click="uploadDialog=true">上传 .pt 母模型</el-button>
     <el-button class="workspace-action-ghost" :loading="reads.busy.assets" @click="loadAssets">刷新母模型资产</el-button>
    </div>
   </header>
   <dl v-if="assetsLoaded" class="asset-summary workspace-inline-facts" aria-label="已读取资产概况">
    <div v-for="{label,count} in inventorySummary" :key="label"><dt>{{label}}</dt><dd>{{count}}</dd></div>
   </dl>
   <div class="asset-toolbar">
   <div class="asset-catalog-controls">
    <el-input v-model="assetQuery" class="env-search" clearable aria-label="搜索母模型" placeholder="搜索名称、资产 ID 或 SHA256"/>
    <span v-if="assetsLoaded&&hasAssetFilters" class="asset-match-count" role="status">匹配 {{filteredAssets.length}} / {{assetRows.length}} 项</span>
    <span v-if="assets?.verification_environment?.status" class="asset-environment asset-environment-detail" :class="{'asset-environment-ready':assets.verification_environment.status==='CONFIGURED'}">
     {{assets.verification_environment.status==='CONFIGURED'?'隔离校验环境已配置':verificationReasonText(assets.verification_environment.code||assets.verification_environment.status)}}
    </span>
   </div>
   <details v-if="assetsLoaded" class="asset-filters" :open="!compactAssets">
    <summary>筛选条件</summary>
    <div class="asset-filter-fields">
     <label v-for="facet in facetOptions" :key="facet.key">{{facet.label}}
      <el-select v-model="assetFilters[facet.key]" :aria-label="facet.label" placeholder="全部" clearable value-on-clear="">
       <el-option v-for="option in facet.options" :key="option" :label="option" :value="option"/>
      </el-select>
     </label>
     <el-button v-if="hasAssetFilters" @click="resetAssetFilters">重置筛选</el-button>
    </div>
   </details>
   </div>
     <el-alert v-if="reads.errors.assets" :title="reads.errors.assets" type="error" :closable="false"/>
     <p v-if="reads.errors.assets&&assets?.items?.length" class="env-stale" role="status">当前显示上次成功读取的母模型资产快照（{{assetsUpdated||'读取时间未提供'}}）；本次刷新失败，资产列表可能不是最新。</p>
   <el-table class="asset-table" v-loading="reads.busy.assets&&!assetsLoaded" :data="filteredAssets" row-key="asset_id" size="small" :empty-text="assetsLoaded?(hasAssetFilters?'没有匹配的母模型':'暂无已登记母模型'):'尚未读取母模型资产'">
    <el-table-column label="母模型" min-width="220">
     <template #default="{row}">
      <el-button link type="primary" class="asset-link" :title="assetName(row)" :disabled="!row.asset_id" @click="openAsset(row)"><span class="workspace-ellipsis">{{assetName(row)}}</span></el-button>
      <small>{{assetSource(row)}} · {{sizeText(row.size_bytes)}}</small>
     </template>
    </el-table-column>
    <el-table-column label="模型结构" min-width="155" show-overflow-tooltip>
     <template #default="{row}">{{row.architecture||row.framework||'未验证'}}
      <small>{{row.task||'任务未验证'}} · {{typeof row.nc==='number'?`${row.nc} 类`:'类别数未验证'}}</small>
     </template>
    </el-table-column>
    <el-table-column label="安全校验" min-width="105">
     <template #default="{row}"><WorkspaceStatus v-bind="validationState(row.validation_status)"/></template>
    </el-table-column>
    <el-table-column label="公共资格" min-width="135">
     <template #default="{row}"><WorkspaceStatus v-bind="publicState(row)"/></template>
    </el-table-column>
    <el-table-column label="本机文件与环境" min-width="185" show-overflow-tooltip>
     <template #default="{row}">{{localState(row)}}</template>
    </el-table-column>
    <el-table-column label="操作" width="110">
     <template #default="{row}"><el-button link :loading="verifying===row.asset_id" :disabled="!row.asset_id||!!verifying||row.validation_status==='CHECKING'" @click="verifyAsset(row)">安全校验</el-button></template>
    </el-table-column>
   </el-table>
   <div class="asset-mobile">
    <el-skeleton v-if="reads.busy.assets&&!assetsLoaded" :rows="4" animated/>
    <el-empty v-else-if="!filteredAssets.length" :description="hasAssetFilters?'没有匹配的母模型':'暂无已登记母模型'"/>
    <ul v-else aria-label="母模型清单">
     <li v-for="row in filteredAssets" :key="row.asset_id||row.file_name">
      <el-button link type="primary" class="asset-link" :disabled="!row.asset_id" @click="openAsset(row)">{{assetName(row)}}</el-button>
      <small>{{row.architecture||row.framework||'架构未核验'}} · {{typeof row.nc==='number'?`${row.nc} 类`:'类别数未核验'}} · {{assetSource(row)}} · {{sizeText(row.size_bytes)}}</small>
      <div class="asset-mobile-status"><WorkspaceStatus v-bind="validationState(row.validation_status)"/><WorkspaceStatus v-bind="publicState(row)"/></div>
      <small>{{localState(row)}}</small>
      <el-button link :loading="verifying===row.asset_id" :disabled="!row.asset_id||!!verifying||row.validation_status==='CHECKING'" @click="verifyAsset(row)">安全校验</el-button>
     </li>
    </ul>
   </div>
   <p class="env-note asset-catalog-note">资产分为公共与算法专属。支持上传 1 KiB 至 1 GiB 的 .pt 文件。</p>
  </section>
  </el-tab-pane>

  <el-tab-pane label="本机扫描" name="scan" lazy>
  <MotherModelScan />
  </el-tab-pane>

  <el-tab-pane label="节点与安装" name="nodes" lazy>
  <div class="env-node-panels">
  <section class="env-card workspace-panel" aria-label="节点母模型清单">
   <header class="env-card-head"><h3>节点已发现母模型</h3><el-button size="small" class="workspace-action-ghost" :loading="reads.busy.inventory" @click="loadInventory">刷新节点清单</el-button></header>
   <p class="env-note">{{ distributionStatus }}。本机可用的母模型可直接用于本机训练。</p>
    <el-alert v-if="reads.errors.inventory" :title="reads.errors.inventory" type="error" :closable="false"/>
    <p v-if="reads.errors.inventory&&inventory.length" class="env-stale" role="status">当前显示上次成功读取的节点母模型清单（{{inventoryUpdated||'读取时间未提供'}}）；本次刷新失败，清单可能不是最新。</p>
   <el-table :data="inventory" row-key="node_id" size="small" :empty-text="inventoryLoaded?'没有 Agent 上报母模型路径':'尚未读取节点清单'">
    <el-table-column label="节点" min-width="170"><template #default="{row}">{{row.display_name||row.node_id}}<small>Agent · {{row.node_id}}</small></template></el-table-column>
    <el-table-column label="在线" width="90"><template #default="{row}">{{row.online===true?'在线':row.online===false?'离线':'未核验'}}</template></el-table-column>
    <el-table-column label="清单状态" min-width="180"><template #default="{row}">{{row.status_message||'扫描状态未知'}}<small v-if="row.scanned_at">扫描 {{row.scanned_at}}</small><small v-if="row.truncated">清单已截断</small><small v-if="row.skipped_entries>0">跳过 {{row.skipped_entries}} 项</small><small v-for="(entry,index) in row.diagnostics" :key="`${entry.code}-${index}`">{{entry.message}}</small></template></el-table-column>
    <el-table-column label="已发现权重" min-width="240"><template #default="{row}"><template v-if="row.items?.length"><p v-for="weight in row.items" :key="weight.path">{{weight.name}} · {{sizeText(weight.size_bytes)}} · 未校验</p></template><span v-else>未发现</span></template></el-table-column>
   </el-table>
  </section>

  <section class="env-card workspace-panel" aria-label="母模型安装任务">
   <header class="env-card-head"><h3>母模型安装任务</h3><el-button size="small" class="workspace-action-ghost" :loading="reads.busy.installations" @click="loadInstallations(installCursors.at(-1)||'')">刷新安装任务</el-button></header>
   <p class="env-note">安装任务属于全局资源任务，不随项目切换；安装与取消都是显式人工动作，本页不会自动重试。</p>
   <div class="env-actions install-controls">
    <el-select v-model="installAssetId" filterable size="small" aria-label="选择母模型资产" placeholder="选择已校验母模型" :disabled="installing||!installableAssets.length"><el-option v-for="row in installableAssets" :key="row.asset_id" :value="String(row.asset_id)" :label="`${assetName(row)} · ${String(row.sha256||'').slice(0,10)}`"/></el-select>
    <el-select v-model="installNodeId" filterable size="small" aria-label="选择安装节点" placeholder="选择在线安装节点" :disabled="installing||!installTargets.length"><el-option v-for="row in installTargets" :key="row.node_id" :value="String(row.node_id)" :label="row.display_name||row.node_id"/></el-select>
    <el-button size="small" type="primary" :loading="installing" :disabled="!!installBlockedReason||!installAssetId||!installNodeId||installUncertain" @click="installModel()">安装到节点</el-button>
   </div>
   <el-alert v-if="installUncertain" type="warning" :title="installDialogError" :closable="false"/>
   <el-button v-if="installUncertain&&originalInstall?.operationId" :loading="installing" @click="verifyInstall">查原安装回执</el-button>
   <p v-if="installBlockedReason" class="env-note">安装不可用：{{installBlockedReason}}</p>
    <el-alert v-if="reads.errors.installations" :title="reads.errors.installations" type="error" :closable="false"/>
    <p v-if="reads.errors.installations&&installations.length" class="env-stale" role="status">当前显示上次成功读取的安装任务快照（{{installationsUpdated||'读取时间未提供'}}）；本次刷新失败，任务列表可能不是最新。</p>
   <el-table :data="installations" row-key="task_id" size="small" :empty-text="installationsLoaded?'暂无母模型安装任务':'尚未读取安装任务'">
    <el-table-column prop="task_id" label="任务" min-width="180"/>
    <el-table-column label="资产 / 节点" min-width="200"><template #default="{row}">{{row.asset_id||'未提供'}} · {{row.node_id||'未提供'}}</template></el-table-column>
    <el-table-column label="状态" min-width="130"><template #default="{row}">{{row.status||'未提供'}}<small v-if="row.stage">{{row.stage}}</small><small v-if="typeof row.progress==='number'">进度 {{Math.round(row.progress)}}%</small><small v-if="row.error">{{row.error}}</small></template></el-table-column>
    <el-table-column label="回执" min-width="150"><template #default="{row}">{{row.installed?'Agent 安装回执已核验':'未核验'}}<small v-if="row.verified_sha256">SHA {{String(row.verified_sha256).slice(0,12)}}…</small></template></el-table-column>
    <el-table-column prop="created_at" label="创建时间" min-width="160"/>
    <el-table-column label="操作" width="110"><template #default="{row}"><el-button size="small" :loading="cancellingTask===row.task_id" :disabled="!!cancellingTask||!['QUEUED','RUNNING','CANCEL_REQUESTED'].includes(String(row.status||''))" @click="cancelInstallation(row.task_id)">取消</el-button></template></el-table-column>
   </el-table>
   <div class="env-actions env-pager">
    <el-button size="small" :disabled="installCursors.length<2||reads.busy.installations" @click="previousInstallations">上一页</el-button>
    <el-button size="small" :disabled="!installNext||reads.busy.installations" @click="nextInstallations">下一页</el-button>
   </div>
   <p class="env-note">安装到节点需要已校验资产与具备安装能力（model-upload）的在线 Agent；安装与取消都由用户在服务端权威状态下发起，本页不自动重试，也不在 Web 进程直接写远端路径。</p>
  </section>
  </div>
  </el-tab-pane>
  </el-tabs>

  <el-dialog v-model="uploadDialog" title="上传母模型" width="min(520px, calc(100vw - 24px))" align-center append-to-body
   :close-on-click-modal="false" :close-on-press-escape="!uploading" :show-close="!uploading"
   @closed="selectedUpload=undefined;uploadError='';uploadReceipt=''">
   <div class="asset-upload">
    <p>选择 1 KiB 至 1 GiB 的 .pt 权重文件。登记后可在资产详情核对安全校验和公共资格。</p>
    <input ref="uploadInput" hidden type="file" accept=".pt" :disabled="uploading" @change="chooseUpload">
    <el-button v-if="!uploadReceipt" :disabled="uploading" @click="uploadInput?.click()">选择文件</el-button>
    <p v-if="selectedUpload" class="asset-upload-file"><strong>{{selectedUpload.name}}</strong> · {{sizeText(selectedUpload.size)}}</p>
    <p v-if="uploading" role="status">正在上传并等待登记回执…</p>
    <el-alert v-if="uploadError" :title="uploadError" type="error" :closable="false"/>
    <el-alert v-if="uploadReceipt" :title="uploadReceipt" type="success" :closable="false"/>
   </div>
   <template #footer>
    <el-button :disabled="uploading" @click="uploadDialog=false">返回资产目录</el-button>
    <el-button v-if="!uploadReceipt" type="primary" :disabled="!selectedUpload" :loading="uploading" @click="uploadAsset">确认上传</el-button>
   </template>
  </el-dialog>

  <el-dialog v-model="assetDialog" title="母模型详情" width="min(920px, calc(100vw - 24px))" append-to-body align-center
             :show-close="!qualifying" :close-on-click-modal="!qualifying" :close-on-press-escape="!qualifying" destroy-on-close>
   <div v-if="selectedAsset" class="asset-detail">
    <header class="asset-detail-head">
     <div class="asset-detail-identity"><h3>{{assetName(selectedAsset)}}</h3>
      <small>{{selectedAsset.architecture||selectedAsset.framework||'架构未核验'}} · {{typeof selectedAsset.nc==='number'?selectedAsset.nc+' 类':'类别未核验'}} · {{assetSource(selectedAsset)}}</small>
     </div>
    </header>
    <dl class="asset-eligibility" aria-label="母模型状态">
     <div><dt>安全校验</dt><dd><WorkspaceStatus v-bind="validationState(selectedAsset.validation_status)"/></dd></div>
     <div><dt>公共资格</dt><dd><WorkspaceStatus v-bind="publicState(selectedAsset)"/></dd></div>
     <div><dt>本机可用性</dt><dd><strong>{{selectedAsset.local_usage?.status==='AVAILABLE'?'可用':selectedAsset.local_usage?.status?'受限':'未核验'}}</strong></dd><small>{{localState(selectedAsset)}}</small></div>
     <div><dt>节点安装</dt><dd><strong>{{verifiedInstalls?'已核验 '+verifiedInstalls+' 个回执':'未核验'}}</strong></dd><small>当前安装任务页</small></div>
    </dl>
    <el-alert v-if="selectedAsset.public_mother_detail&&!selectedAsset.public_mother_eligible" :title="selectedAsset.public_mother_detail" type="warning" :closable="false"/>
    <el-tabs v-model="detailTab" aria-label="母模型详情页签">
     <el-tab-pane label="概览" name="overview">
    <dl class="env-facts asset-attributes">
     <div><dt>文件名</dt><dd>{{selectedAsset.file_name||'未提供'}}</dd></div>
     <div><dt>来源</dt><dd>{{assetSource(selectedAsset)}}</dd></div>
     <div><dt>文件大小</dt><dd>{{sizeText(selectedAsset.size_bytes)}}</dd></div>
     <div><dt>框架 / 任务</dt><dd>{{selectedAsset.framework||'未验证'}} / {{selectedAsset.task||'未验证'}}</dd></div>
     <div><dt>架构 / 规模</dt><dd>{{selectedAsset.architecture||'未验证'}} / {{selectedAsset.scale||'未上报'}}</dd></div>
     <div><dt>验证方式</dt><dd>{{verificationMethod(selectedAsset)}}</dd></div>
     <div><dt>本机文件与环境</dt><dd>{{localState(selectedAsset)}}</dd></div>
     <div v-if="selectedAsset.algorithm_scope"><dt>专属作用域</dt>
      <dd>项目 {{selectedAsset.algorithm_scope.project_id||'未提供'}} / 算法 {{selectedAsset.algorithm_scope.algorithm_id||'未提供'}}</dd>
     </div>
    </dl>
     </el-tab-pane>
     <el-tab-pane :label="'原始类别 ('+originalClasses.length+')'" name="classes" lazy>
    <section class="asset-subsection" aria-label="原始类别">
     <header class="env-card-head">
      <h4>原始类别{{typeof selectedAsset.nc==='number'?` · ${selectedAsset.nc} 类`:''}}</h4>
      <el-input v-if="originalClasses.length" v-model="classQuery" class="env-search" clearable
                aria-label="搜索原始类别" placeholder="搜索名称或原始 ID"/>
     </header>
     <p v-if="classQuery.trim()" class="env-note" role="status">匹配 {{ filteredClasses.length }} / {{ originalClasses.length }} 个已读取类别</p>
     <el-table v-if="originalClasses.length" :data="filteredClasses" row-key="classId" size="small" max-height="260" empty-text="没有匹配的类别">
      <el-table-column label="原始 ID" prop="classId" width="100"/>
      <el-table-column label="原始类别名称" prop="name"/>
     </el-table>
     <p v-else class="env-note">尚未取得原始类别证据。</p>
    </section>
     </el-tab-pane>
     <el-tab-pane label="资格证据" name="evidence" lazy>
      <dl class="env-facts asset-attributes">
     <div class="asset-sha"><dt>SHA256</dt><dd><code>{{selectedAsset.sha256||'未提供'}}</code>
      <el-button v-if="selectedAsset.sha256" link @click="copyAssetSha">复制 SHA256</el-button>
     </dd></div>
       <div><dt>资产 ID</dt><dd><code>{{selectedAsset.asset_id}}</code></dd></div>
      </dl>
    <el-alert v-if="selectedAsset.validation_error" :title="verificationReasonText(selectedAsset.validation_error)" type="warning" :closable="false"/>
    <el-alert v-if="detailError" :title="detailError" type="error" :closable="false"/>
    <el-alert v-if="reads.errors.assets&&qualificationReceipt" :title="`资产刷新失败：${reads.errors.assets}`" type="warning" :closable="false"/>
    <p v-if="detailMessage" role="status" class="env-note">{{detailMessage}}</p>
    <section class="asset-subsection" aria-label="公共资格证据">
     <header class="env-card-head">
      <h4>公共资格证据</h4>
      <div v-if="!selectedAsset.algorithm_scope" class="env-actions">
       <el-button v-if="selectedAsset.public_unproven_versions?.length" size="small" class="workspace-action-ghost" :disabled="qualifying" @click="recheckPublic(selectedAsset,true)">补齐历史摘要</el-button>
      </div>
     </header>
     <p v-if="qualifying" role="status" class="env-note">{{qualificationReceipt?'正在刷新资产…':'正在核对公共资格…'}}</p>
     <p class="env-note">{{qualificationReceipt?.detail||selectedAsset.public_mother_detail||'暂无公开资格说明'}}
      <code v-if="qualificationReceipt?.code||selectedAsset.public_mother_code">{{qualificationReceipt?.code||selectedAsset.public_mother_code}}</code>
     </p>
     <el-table v-if="(qualificationReceipt?.unproven_versions||selectedAsset.public_unproven_versions)?.length"
               :data="qualificationReceipt?.unproven_versions||selectedAsset.public_unproven_versions" size="small" max-height="260">
      <el-table-column label="项目 / 算法" min-width="155">
       <template #default="{row}">{{row.project_id||'未提供'}} / {{row.algorithm_name||row.algorithm_id||'未提供'}}</template>
      </el-table-column>
      <el-table-column label="版本" min-width="135"><template #default="{row}">{{row.version_name||row.version_id||'未提供'}}</template></el-table-column>
      <el-table-column label="权重" prop="model_name" min-width="145"/>
      <el-table-column label="原因" prop="reason" min-width="125"/>
     </el-table>
     <template v-if="qualificationReceipt?.backfilled?.length||qualificationReceipt?.backfill_failures?.length">
      <p class="env-note">本次历史摘要补齐 {{qualificationReceipt.backfilled?.length||0}} 项，失败 {{qualificationReceipt.backfill_failures?.length||0}} 项。</p>
      <ul v-if="qualificationReceipt.backfill_failures?.length" class="asset-failures">
       <li v-for="row in qualificationReceipt.backfill_failures" :key="`${row.project_id}/${row.algorithm_id}/${row.version_id}`">
        {{row.project_id}} / {{row.algorithm_id}} / {{row.version_id}} · {{browseError(new Error(row.error||'无法从已登记产物补齐'))}}
       </li>
      </ul>
     </template>
    </section>
     </el-tab-pane>
     <el-tab-pane label="安装记录" name="installations" lazy>
    <section class="asset-subsection" aria-label="安装证据">
     <header class="env-card-head"><h4>当前任务页的安装证据</h4>
      <el-button link type="primary" :disabled="qualifying" @click="assetDialog=false;section='nodes'">查看节点与安装</el-button>
     </header>
     <ul v-if="visibleInstallations.length" class="asset-failures">
      <li v-for="row in visibleInstallations" :key="row.task_id">
       {{row.node_id||'未提供节点'}} · {{row.task_id||'未提供任务'}} · {{row.installed===true&&row.verified_sha256===selectedAsset.sha256?'Agent 安装回执已核验':row.status||'未取得回执'}}
      </li>
     </ul>
     <p v-else class="env-note">{{installationsLoaded?'当前任务页没有此资产的安装记录。':'尚未取得安装任务清单。'}}</p>
    </section>
     </el-tab-pane>
    </el-tabs>
   </div>
   <el-empty v-else description="资产已不在当前清单"/>
   <template #footer>
    <el-button :disabled="qualifying" @click="assetDialog=false">关闭详情</el-button>
    <el-button v-if="selectedAsset&&installableAssets.includes(selectedAsset)&&selectedAsset.sha256" :disabled="qualifying" @click="openAssetInstall(selectedAsset)">安装到节点</el-button>
    <el-button v-if="selectedAsset&&!selectedAsset.algorithm_scope" type="primary" :loading="qualifying"
     @click="detailTab='evidence';recheckPublic(selectedAsset)">重新核对资格</el-button>
   </template>
  </el-dialog>
  <el-dialog v-model="installDialog" title="安装母模型到节点" width="min(520px, calc(100vw - 24px))" append-to-body align-center
   :close-on-click-modal="false" :close-on-press-escape="!installing" :show-close="!installing">
   <div v-if="boundInstall" class="asset-upload">
    <strong>{{boundInstall.name}}</strong>
    <div class="install-sha">
     <span class="install-sha-label">SHA256</span>
     <code class="install-sha-value" tabindex="0" :title="boundInstall.sha||'未提供'">{{boundInstall.sha||'未提供'}}</code>
     <el-button v-if="validInstallSha(boundInstall.sha)" link @click="copyInstallSha">复制 SHA256</el-button>
     <span v-if="installShaCopied" class="install-sha-copied" role="status">已复制 SHA256</span>
    </div>
    <el-select v-model="installDialogNode" aria-label="当前资产的安装节点" placeholder="选择在线安装节点"
     :disabled="installing||installUncertain||!!installDialogReceipt||!installTargets.length">
     <el-option v-for="node in installTargets" :key="node.node_id" :label="node.display_name||node.node_id||''" :value="node.node_id||''"/>
    </el-select>
    <p v-if="!installTargets.length">{{distributionStatus}}</p>
    <el-alert v-if="installDialogError" type="error" :title="installDialogError" :closable="false"/>
    <el-button v-if="installUncertain&&originalInstall?.operationId" :loading="installing" @click="verifyInstall">查原安装回执</el-button>
    <el-alert v-if="installDialogReceipt" type="success" :title="installDialogReceipt" :closable="false"/>
   </div>
   <template #footer>
    <el-button :disabled="installing" @click="installDialog=false">返回资产详情</el-button>
    <el-button v-if="!installDialogReceipt" type="primary" :loading="installing" :disabled="!installDialogNode||installUncertain" @click="installModel(true)">确认安装</el-button>
   </template>
  </el-dialog>
 </section>
</template>

<style scoped>
.training-environments{display:grid;gap:16px;min-width:0}
.env-head{display:flex;justify-content:flex-end;gap:16px;align-items:flex-start;flex-wrap:wrap}
.env-tabs{min-width:0}
.env-node-panels{display:grid;gap:var(--ui-space-3)}
.env-actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.env-actions :deep(.el-button+.el-button){margin-left:0}
.env-pager{margin-top:8px}
.env-card{padding:var(--ui-space-4);min-width:0}
.env-card-head{display:flex;justify-content:space-between;gap:12px;align-items:center;flex-wrap:wrap;margin-bottom:8px}
.env-card-head h3{margin:0;font-size:16px}
.env-note{margin:0 0 10px;font-size:12px;color:var(--workspace-muted,#52525b);overflow-wrap:anywhere}
.env-stale{margin:0 0 10px;color:var(--ui-danger);font-size:12px;line-height:1.6}
.env-facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:8px;margin:0 0 12px}
.env-facts>div{padding:8px 10px;background:var(--workspace-page,#f7f8fa);border-radius:6px;min-width:0}
.env-facts dt{font-size:12px;color:var(--workspace-subtle,#686872)}
.env-facts dd{margin:4px 0 0;font-size:13px;overflow-wrap:anywhere}
.env-card small{display:block;color:var(--workspace-subtle,#686872);font-size:11px;overflow-wrap:anywhere}
.env-card code{font-size:11px;overflow-wrap:anywhere}
.env-card p{margin:0 0 4px;overflow-wrap:anywhere}
.env-note{line-height:var(--ui-leading)}
.env-facts>div{border:1px solid var(--ui-border)}
.env-search{width:min(230px,100%)}
.install-controls .el-select{width:min(260px,100%)}
.env-card :deep(.el-table th.el-table__cell),.asset-detail :deep(.el-table th.el-table__cell){background:var(--el-fill-color-light)}
.env-card :deep(.el-table .cell),.asset-detail :deep(.el-table .cell){line-height:1.55;overflow-wrap:anywhere}
.env-card small{font-size:var(--ui-font-small);line-height:var(--ui-leading)}
.asset-link{max-width:100%;height:auto;min-height:24px;white-space:normal;text-align:left;font-weight:var(--ui-weight-heading)}
.asset-link :deep(span){overflow-wrap:anywhere}
.asset-catalog-controls {
  display:flex;align-items:center;flex-wrap:wrap;gap:var(--ui-space-2) var(--ui-space-3);
  margin:var(--ui-space-3) 0;padding:var(--ui-space-2);
  border:1px solid var(--ui-border);border-radius:var(--ui-radius-control);background:var(--ui-bg);
}
.asset-catalog-controls .env-search{width:min(100%,360px);}
.asset-match-count,.asset-environment{color:var(--ui-text-secondary);font-size:var(--ui-font-small);}
.asset-match-count{font-variant-numeric:tabular-nums;}
.asset-environment{margin-inline-start:auto;overflow-wrap:anywhere;}
.asset-catalog .asset-catalog-note{margin:var(--ui-space-2) 0 0;}
.asset-summary{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:0;margin:var(--ui-space-3) 0;padding:10px 4px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-panel);background:var(--ui-surface);}
.asset-summary>div{min-width:0;padding:6px 12px;border-inline-start:1px solid var(--ui-border-soft);}
.asset-summary>div:first-child{border-inline-start:0;}
.asset-summary dt{color:var(--ui-text-secondary);font-size:var(--ui-font-small);white-space:nowrap;}
.asset-summary dd{margin:4px 0 0;color:var(--ui-text);font-size:22px;font-weight:var(--ui-weight-heading);font-variant-numeric:tabular-nums;}
.asset-filters{margin:0 0 var(--ui-space-3);}
.asset-filters summary{cursor:pointer;color:var(--ui-text-secondary);}
.asset-filter-fields{display:flex;flex-wrap:wrap;align-items:end;gap:var(--ui-space-2);margin-top:var(--ui-space-2);}
.asset-filter-fields label{display:grid;gap:4px;width:min(100%,162px);font-size:var(--ui-font-small);}
.asset-mobile{display:none;}
.asset-mobile ul{list-style:none;margin:0;padding:0;}
.asset-mobile li{display:grid;justify-items:start;gap:6px;padding:12px 0;border-top:1px solid var(--ui-border);}
.asset-mobile .asset-link,.asset-mobile li>.el-button{min-height:34px;}
.asset-mobile-status{display:flex;flex-wrap:wrap;gap:6px;}
.asset-detail{display:grid;grid-template-columns:minmax(0,1fr);gap:var(--ui-space-3);min-width:0}
.asset-detail>*{min-width:0}
.asset-detail-head{padding:0 0 var(--ui-space-3);border-bottom:1px solid var(--ui-border)}
.asset-detail-identity{flex:1 1 16rem;min-width:0;overflow-wrap:anywhere;}
.asset-detail{max-height:70dvh;overflow:auto;padding:2px}
.asset-detail-identity small,.asset-eligibility dt{font-size:var(--ui-font-small);color:var(--ui-text-secondary)}
.asset-eligibility{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:var(--ui-space-2);margin:0;}
.asset-eligibility dd{margin:0;color:var(--ui-text)}
.asset-eligibility strong{font-size:17px}
.asset-eligibility>div{border:1px solid var(--ui-border)}
@media(max-width:700px){.asset-eligibility{grid-template-columns:repeat(2,minmax(0,1fr))}.asset-detail{max-height:66dvh}}
@media(min-width:701px){.asset-filters>summary{display:none}.asset-filter-fields{margin-top:0}}
.asset-eligibility>div{display:grid;justify-items:start;gap:4px;padding:6px 8px;border-radius:var(--ui-radius-control);background:var(--ui-bg);}
.asset-eligibility small{color:var(--ui-text-secondary);font-size:var(--ui-font-small);}
.asset-detail-head h3,.asset-subsection h4{margin:0;color:var(--ui-text)}
.asset-detail-head h3{font-size:var(--ui-font-card);font-weight:var(--ui-weight-heading);}
.asset-attributes{
  grid-template-columns:repeat(auto-fit,minmax(min(100%,156px),1fr));
  gap:var(--ui-space-1) var(--ui-space-4);margin:0;
}
.asset-attributes>div{min-inline-size:0;padding:var(--ui-space-2) 0;border:0;border-radius:0;background:transparent;}
.asset-detail code{overflow-wrap:anywhere}
.asset-upload{display:grid;justify-items:start;gap:12px}
.asset-upload p{margin:0;overflow-wrap:anywhere}
.asset-upload-file{padding:8px 12px;background:var(--ui-bg);border:1px solid var(--ui-border);border-radius:var(--ui-radius-control)}
.install-sha{display:grid;grid-template-columns:auto minmax(0,1fr) auto;align-items:center;gap:8px;width:100%;min-width:0;padding:8px 12px;border:1px solid var(--ui-border);border-radius:var(--ui-radius-control);background:var(--ui-field-bg)}
.install-sha-label{font-size:12px;color:var(--ui-text-secondary);white-space:nowrap}
.install-sha-value{display:block;min-width:0;max-width:100%;overflow-x:auto;white-space:nowrap;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12px;line-height:1.5}
.install-sha-copied{font-size:12px;color:var(--ui-text-secondary);white-space:nowrap}
.install-sha :deep(.el-button){margin:0;white-space:nowrap}
@media(max-width:520px){.install-sha{grid-template-columns:auto minmax(0,1fr)}.install-sha :deep(.el-button),.install-sha-copied{grid-column:2;justify-self:start}}
.asset-attributes .asset-sha{
  grid-column:1/-1;padding:var(--ui-space-2) var(--ui-space-3);
  border-radius:var(--ui-radius-control);background:var(--ui-field-bg);
}
.asset-sha dd{display:flex;align-items:center;flex-wrap:wrap;gap:var(--ui-space-2)}
.asset-subsection{padding-block-start:var(--ui-space-3);border-top:1px solid var(--ui-border-soft)}
.asset-failures{padding-inline-start:var(--ui-space-4);margin-block:var(--ui-space-2);overflow-wrap:anywhere}
@media(max-width:600px){.env-card{padding:12px}.env-facts{grid-template-columns:repeat(auto-fit,minmax(min(100%,150px),1fr))}}
@media(max-width:700px){
 .asset-summary{grid-template-columns:repeat(2,minmax(0,1fr));}
 .asset-table{display:none;}
 .asset-mobile{display:block;}
 .asset-environment{margin-inline-start:0;}
}
@media(min-width:1000px){
 .asset-summary.workspace-inline-facts{display:flex;flex-wrap:wrap;align-items:baseline;gap:8px 20px;margin-block:6px 12px}
 .asset-summary.workspace-inline-facts{padding:0;border:0;background:transparent}
 .asset-summary.workspace-inline-facts>div{display:flex;align-items:baseline;gap:6px;padding:0;background:none;border:0}
 .asset-summary.workspace-inline-facts dd{margin:0;font-size:14px}
}
@media(min-width:1100px){
 .training-environments{position:relative}
 .env-head{position:absolute;z-index:1;inset-block-start:0;inset-inline-end:0;min-height:40px;align-items:center}
 .training-environments:has(>.el-alert) .env-head{position:static}
 .asset-toolbar{display:flex;align-items:end;flex-wrap:wrap;gap:8px 12px;margin:0 0 12px}
 .asset-catalog-controls{flex:1 1 190px;min-width:0;margin:0;padding:0;border:0;background:none;gap:4px}
 .asset-catalog-controls .env-search{width:100%}
 .asset-environment-ready{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
 .asset-filters{flex:1 1 600px;min-width:0;margin:0}
 .asset-filter-fields label{flex:1 1 104px;width:auto;min-width:0}
 .asset-table .asset-link{white-space:nowrap}
 .asset-table .asset-link :deep(>span){min-width:0}
}
</style>
