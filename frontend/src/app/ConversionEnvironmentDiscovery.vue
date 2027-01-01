<script setup lang="ts">
import {computed, onBeforeUnmount, ref, shallowRef, watch} from 'vue';
import {discoverConversionEnvironments} from '../api/conversion-environment-discovery';
import type {ConversionDiscoveryCandidate, ConversionDiscoveryQuery, ConversionDiscoveryResult} from '../api/conversion-environment-discovery';
import type {DeployResource} from '../types/conversion-job';
import {useReadScope} from '../composables/useReadScope';

const props = defineProps<{
 projectId: string;
 modes: Record<string, string>;
 resources: DeployResource[];
 locked: boolean;
 resourceListFailed: boolean;
}>();
const emit = defineEmits<{
 'edit-candidate': [item: ConversionDiscoveryCandidate];
 'new-candidate': [item: ConversionDiscoveryCandidate];
 notice: [message: string];
 rejected: [message: string];
}>();
const controller = new AbortController();
const reads = useReadScope(controller);
onBeforeUnmount(() => controller.abort());

function stableResourceValue(value: unknown): string {
 if (value === null || value === undefined) return 'null';
 if (typeof value !== 'object') return JSON.stringify(value);
 if (Array.isArray(value)) return '[' + value.map(stableResourceValue).join(',') + ']';
 const record = value as Record<string, unknown>;
 return '{' + Object.keys(record).sort().map(key => JSON.stringify(key) + ':' + stableResourceValue(record[key])).join(',') + '}';
}
function resourceSnapshotFingerprints(list: DeployResource[] | undefined) {
 const result = new Map<string, string>();
 for (const row of list || []) {
  if (row && typeof row.id === 'string' && row.id) result.set(row.id, stableResourceValue(row));
 }
 return result;
}
const currentResourceFingerprints = computed(() => resourceSnapshotFingerprints(props.resources));
const resourceBindings = new Map<string, { resourceId: string; fingerprint: string }>();

const discovery=shallowRef<ConversionDiscoveryResult|null>(null);
const discoveryRecovered=ref<ConversionDiscoveryResult['items']>([]);
const discoveryMode=ref(''),discoveryChip=ref(''),discoveryPrecision=ref('');
const discoveryKind=ref('');
const discoverySdkVersion=ref('');
const discoveryVersionOptions=ref<string[]>([]);
const discoveryOffset=ref(0);
const discoveryLiveRemote=ref(false);
const discoverySignature=ref('');
const filters = computed<ConversionDiscoveryQuery>(() => {
 const mode = discoveryMode.value as ConversionDiscoveryQuery['mode'];
 const sdkVersion = discoverySdkVersion.value.trim();
 const chip = discoveryChip.value.trim();
 return {
  ...(mode ? {mode} : {}),
  ...(discoveryKind.value ? {kind: discoveryKind.value} : {}),
  ...(sdkVersion ? {sdk_version: sdkVersion} : {}),
  ...(chip ? {chip} : {}),
  ...(discoveryPrecision.value ? {precision: discoveryPrecision.value} : {}),
  ...(discoveryLiveRemote.value ? {live_remote: true} : {}),
 };
});
const discoveryQuery = computed<ConversionDiscoveryQuery>(() => ({
 ...filters.value,
 ...(discoveryOffset.value ? {offset: discoveryOffset.value} : {}),
}));
const discoveryFresh = computed(() => Boolean(discovery.value) && !reads.busy.discovery && !reads.errors.discovery &&
 discoverySignature.value === JSON.stringify(discoveryQuery.value));
const discoveryHasFilters = computed(() => Object.keys(filters.value).length > 0);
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

function clearRetries() {
 for (const key of Object.keys(reads.busy)) {
  if (key.startsWith('retry:')) reads.cancel(key);
 }
 discoveryRecovered.value = [];
}
function invalidateDiscovery() {
 reads.cancel('discovery');
 clearRetries();
 discovery.value = null;
 discoverySignature.value = '';
 resourceBindings.clear();
}
function syncResourceBindings(items: ConversionDiscoveryCandidate[], fingerprints: Map<string, string>) {
 for (const item of items) {
  if (!item.resource_id) continue;
  resourceBindings.set(item.candidate_id, {
   resourceId: item.resource_id,
   fingerprint: fingerprints.get(item.resource_id) || '',
  });
 }
}
function resourceStillMatches(item: ConversionDiscoveryCandidate) {
 if (!item.resource_id) return true;
 const bound = resourceBindings.get(item.candidate_id);
 if (!bound || bound.resourceId !== item.resource_id) return false;
 const current = currentResourceFingerprints.value.get(item.resource_id) || '';
 return current === bound.fingerprint;
}
function discoveryFailureKey(failure:ConversionDiscoveryResult['failures'][number],index:number){
 return `${failure.source||''}|${failure.resource_id||''}|${failure.node_id||''}|${failure.code||''}|${index}`;
}
function discoverySourceGroup(source?:string){const value=source||'resources';return value==='resource_file'?'resources':value}
function retryKey(failure: ConversionDiscoveryResult['failures'][number]) {
 return 'retry:' + JSON.stringify([discoverySourceGroup(failure.source), failure.resource_id || '', failure.node_id || '']);
}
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
async function retryDiscoveryFailure(failure: ConversionDiscoveryResult['failures'][number]) {
 const key = retryKey(failure);
 if (!discoveryFresh.value || reads.busy[key]) return;
 const requestProjectId = props.projectId;
 const requestResources = currentResourceFingerprints.value;
 const query:ConversionDiscoveryQuery={
  ...filters.value,
  source:failure.source||'resources',
  ...(failure.resource_id?{resource_id:failure.resource_id}:{}),
  ...(failure.node_id?{node_id:failure.node_id}:{}),
 };
 await reads.run(key, signal=>discoverConversionEnvironments(requestProjectId,query,signal),result=>{
  // Other retries may have settled since this one started. Reconcile against
  // the current result of the same full read, and only if this scope still exists.
  const current = discovery.value;
  if (!current || !discoveryFresh.value || props.projectId !== requestProjectId) return;
  const latestResources = currentResourceFingerprints.value;
  if (result.items.some(item => item.resource_id &&
   (requestResources.get(item.resource_id) || '') !== (latestResources.get(item.resource_id) || ''))) return;
  const affected = current.failures.flatMap((item, index) => discoveryFailureMatchesScope(failure, item) ? [index] : []);
  if (!affected.length) return;
  const scoped=result.failures.filter(item=>discoveryFailureMatchesScope(failure,item));
  const sourceWide=result.failures.filter(item=>discoverySourceGroup(item.source)===discoverySourceGroup(failure.source)&&!item.resource_id&&!item.node_id&&discoverySourceWideCodes.has(item.code||''))
   .map(item=>({...item,...(failure.resource_id?{resource_id:failure.resource_id}:{}),...(failure.node_id?{node_id:failure.node_id}:{})}));
  const replacement=[...sourceWide,...scoped].filter((item,i,all)=>all.findIndex(other=>discoveryFailureSemanticKey(other)===discoveryFailureSemanticKey(item))===i);
  const emptyOutcome=result.failures.length===0&&result.items.length===0;
  const settled=replacement.length>0||result.items.length>0||emptyOutcome;
  const scopeKeys=discoveryScopeKeysForSource(failure.source);
  if (settled) {
   const scope = current.scope && {...current.scope};
   if (scope && result.scope) {
    for (const key of scopeKeys) {
     const next = result.scope[key as keyof typeof result.scope];
     if (typeof next === 'string') scope[key as keyof typeof scope] = next;
    }
   }
   const failures = current.failures.flatMap((item, index) => {
    if (!affected.includes(index)) return [item];
    return index === affected[0] ? replacement : [];
   });
   discovery.value = {...current, failures, ...(scope ? {scope} : {})};
  }
  const mainIds=new Set(current.items.map(item=>item.candidate_id));
  const known=new Set([...mainIds,...discoveryRecovered.value.map(item=>item.candidate_id)]);
  const newItems=result.items.filter(item=>!known.has(item.candidate_id));
  if(result.items.length){
   syncResourceBindings(result.items, latestResources);
   discoveryVersionOptions.value=[...new Set([...discoveryVersionOptions.value,...result.items.map(item=>item.sdk_version).filter(Boolean)])];
   discoveryRecovered.value=[...discoveryRecovered.value,...newItems];
  }
  emit('notice', newItems.length?'来源重试成功，已展示恢复候选；主列表计数保持不变。':(replacement.length?'来源重试仍失败，已更新失败原因。':(result.items.length?'来源重试成功，已清除来源失败；主列表保持不变。':(settled?'来源重试成功，此来源没有可展示候选。':'来源重试未返回当前对象结果；原失败保留，请重新读取并核验。'))));
 });
}
function loadDiscovery(){
 clearRetries();
 const requestProjectId = props.projectId;
 const query = discoveryQuery.value;
 const signature = JSON.stringify(query);
 const requestResources = currentResourceFingerprints.value;
 void reads.run('discovery',signal=>discoverConversionEnvironments(requestProjectId,query,signal),value=>{
  if (props.projectId !== requestProjectId || JSON.stringify(discoveryQuery.value) !== signature) return;
  const latestResources = currentResourceFingerprints.value;
  if (value.items.some(item => item.resource_id &&
   (requestResources.get(item.resource_id) || '') !== (latestResources.get(item.resource_id) || ''))) return;
  syncResourceBindings(value.items, latestResources);
  discovery.value=value;discoverySignature.value=signature;
  discoveryVersionOptions.value=[...new Set([...discoveryVersionOptions.value,...value.items.map(item=>item.sdk_version).filter(Boolean)])];
 });
}
function discoveryCandidateActive(item: ConversionDiscoveryCandidate) {
 if (!discoveryFresh.value || item.state !== 'available' || !item.selectable) return false;
 if (!discovery.value?.items.includes(item) && !discoveryRecovered.value.includes(item)) return false;
 if (!resourceStillMatches(item)) return false;
 return !item.expires_at||Date.parse(item.expires_at)>Date.now();
}
function chooseDiscoveredResource(item: ConversionDiscoveryCandidate) {
 if (!discoveryCandidateActive(item) || !item.resource_id) {
  emit('rejected', '该候选读取已失效或不在当前查询范围内，请重新读取环境信息后再选择。');
  return;
 }
 emit('edit-candidate', item);
}
function startNewFromDiscoveryCandidate(item: ConversionDiscoveryCandidate) {
 if (!discoveryCandidateActive(item) || item.mode !== 'agent') {
  emit('rejected', '该候选当前不可用于新建资源，请重新读取环境信息。');
  return;
 }
 emit('new-candidate', item);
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
watch(() => props.resources, (next, previous) => {
 const tracked = new Set<string>();
 for (const item of [...(discovery.value?.items || []), ...discoveryRecovered.value]) {
  if (item.resource_id) tracked.add(item.resource_id);
 }
 if (!tracked.size) return;
 const before = resourceSnapshotFingerprints(previous as DeployResource[] | undefined);
 const after = resourceSnapshotFingerprints(next as DeployResource[] | undefined);
 for (const resourceId of tracked) {
  if ((before.get(resourceId) || '') !== (after.get(resourceId) || '')) {
   invalidateDiscovery();
   return;
  }
 }
});
watch(discoveryMode,mode=>{
if((mode==='local'||mode==='agent')&&discoveryLiveRemote.value)discoveryLiveRemote.value=false;
});
watch(() => props.projectId, () => {
 invalidateDiscovery();
 discoveryOffset.value = 0;
 discoveryVersionOptions.value = [];
});
defineExpose({invalidate: invalidateDiscovery, isCandidateActive: discoveryCandidateActive});
</script>

<template>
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
     <el-button size="small" :title="`重试${discoveryFailureSourceLabel(failure.source)}`" :loading="reads.busy[retryKey(failure)]" :disabled="reads.busy.discovery" @click="retryDiscoveryFailure(failure)">重试此来源</el-button>
     <el-alert v-if="reads.errors[retryKey(failure)]" :title="reads.errors[retryKey(failure)]" type="error" :closable="false"/>
    </li>
   </ul>
   <section v-if="discoveryRecovered.length" aria-label="来源重试恢复的候选">
    <p role="status">来源重试恢复 {{ discoveryRecovered.length }} 个候选（仅重试来源，不改变当前页计数）</p>
    <ul>
     <li v-for="item in discoveryRecovered" :key="item.candidate_id" :data-recovered-id="item.candidate_id">
      <strong>{{ item.display_name }}</strong> · {{ modes[item.mode]||item.mode }} · <span :title="item.kind">{{ discoveryToolLabel(item.kind) }}</span> · {{ discoveryStateLabel(item.state) }} · SDK {{ item.sdk_version||'未上报' }}
      <small>目标 {{ item.targets.join(' / ')||'未上报' }} · 芯片/精度 {{ item.chip_capabilities.map(cap=>cap.chip+'('+cap.precisions.join('/')+')').join('；')||'未上报' }} · 来源 <span :title="item.evidence_source">{{ discoveryEvidenceLabel(item.evidence_source) }}</span> · 时间 <span :title="item.observed_at||''">{{ discoveryLocalTime(item.observed_at) }}</span></small>
      <div v-if="item.selectable&&item.resource_id"><el-button size="small" :title="`编辑已登记资源：${item.display_name}`" :disabled="locked||resourceListFailed||!discoveryCandidateActive(item)" @click="chooseDiscoveredResource(item)">编辑已登记资源</el-button></div>
     </li>
    </ul>
   </section>
   <el-empty v-if="!discovery.items.length" :description="discoveryEmptyText"/>
   <el-button v-if="discoveryFresh&&!discovery.items.length&&discoveryHasFilters&&discovery.total>0&&discovery.matched===0" @click="resetDiscoveryFilters">清除筛选</el-button>
   <ul v-if="discovery.items.length" class="environment-discovery-list">
    <li v-for="item in discovery.items" :key="item.candidate_id" :data-candidate-id="item.candidate_id">
     <strong>{{ item.display_name }}</strong> · {{ modes[item.mode]||item.mode }} · <span :title="item.kind">{{ discoveryToolLabel(item.kind) }}</span>
     <span>｜{{ discoveryStateLabel(item.state) }}｜SDK {{ item.sdk_version||'未上报' }}</span>
     <small>目标 {{ item.targets.join(' / ')||'未上报' }} · 芯片/精度 {{ item.chip_capabilities.map(cap=>cap.chip+'('+cap.precisions.join('/')+')').join('；')||'未上报' }} · 来源 <span :title="item.evidence_source">{{ discoveryEvidenceLabel(item.evidence_source) }}</span> · 时间 <span :title="item.observed_at||''">{{ discoveryLocalTime(item.observed_at) }}</span></small>
     <small v-if="item.reason">原因：{{ item.reason }}</small>
     <div v-if="item.selectable&&item.resource_id"><el-button size="small" :title="`编辑已登记资源：${item.display_name}`" :disabled="locked||resourceListFailed||!discoveryCandidateActive(item)" @click="chooseDiscoveredResource(item)">编辑已登记资源</el-button></div>
     <div v-else-if="item.selectable&&item.mode==='agent'"><el-button size="small" :title="`基于 ${item.display_name} 新增资源（不锁定节点）`" :disabled="locked||!discoveryCandidateActive(item)" @click="startNewFromDiscoveryCandidate(item)">基于此候选新增资源</el-button><small>仅预填 Agent 运行位置与工具链；不锁定节点，保存后仍需显式检测。</small></div>
     <small v-else-if="item.mode==='agent'">节点候选由既有平台调度使用，本页不自动登记或锁定单机。</small>
    </li>
   </ul>
  </template>
 </div>
</template>

<style scoped>
.environment-note{font-size:13px;line-height:1.6;overflow-wrap:anywhere;color:var(--el-text-color-secondary)}
.environment-stale{margin:0 0 10px;color:var(--ui-danger);font-size:12px;line-height:1.6}
.environment-discovery{display:grid;gap:4px;padding:6px;border:1px solid var(--el-border-color-lighter);border-radius:8px;background:var(--el-fill-color-lighter)}
.environment-discovery > .environment-note{display:flex;flex-wrap:wrap;column-gap:8px;margin:0}
.environment-discovery > .environment-note strong{color:var(--el-text-color-primary)}
.environment-discovery-query{display:flex;flex-wrap:wrap;gap:6px;align-items:center}.environment-discovery-query .el-select{width:170px}.environment-discovery-query .el-input{width:200px}
.environment-discovery-list{list-style:none;margin:0;padding:0;display:grid;gap:8px}.environment-discovery-list li{display:grid;gap:3px;padding:10px;background:var(--el-bg-color);border:1px solid var(--el-border-color-lighter);border-radius:6px;overflow-wrap:anywhere}.environment-discovery-list small{color:var(--el-text-color-secondary);line-height:1.5}
</style>
