<script setup lang="ts">
import {computed} from 'vue';
import type {DeployResource} from '../types/conversion-job';

const props = defineProps<{
  row: DeployResource;
  kindLabel: string;
  modeLabel: string;
  category: string;
  detectionLabel: string;
  locked: boolean;
  resourceListFailed: boolean;
  starting: boolean;
  reading: boolean;
  checkError: string;
}>();
const emit = defineEmits<{detect: []; read: []; edit: []; remove: []}>();
const nodeNames=computed(()=>(props.row.agent_nodes||[]).map(node=>node.display_name||node.node_id).filter(Boolean));
const sdkVersions=computed(()=>[...new Set([
 props.row.version,...(props.row.agent_nodes||[]).map(node=>node.sdk_version),
].filter(Boolean))]);
const checkedAt=computed(()=>props.row.detection?.checked_at||props.row.last_checked_at||'');
const checkedText=computed(()=>{
 if(!checkedAt.value)return '未记录';
 const date=new Date(checkedAt.value);
 return Number.isFinite(date.getTime())?date.toLocaleString('zh-CN',{hour12:false}):checkedAt.value;
});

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
const reasons:Record<string,string>={resource_configuration_changed:'资源配置已变更',local_environment_changed:'本机环境已变更',
  interrupted_detection:'上次检测已中断',review_due:'检测证据已过期'};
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

const cambriconReasons:Record<string,{label:string;next:string}> = {
  MAGICMIND_NOT_REGISTERED:{label:'MagicMind 未登记',next:'请管理员登记宿主 Python 或固定镜像受控容器 profile 后重新检测。'},
  MAGICMIND_CONFIG_CONFLICT:{label:'执行入口配置冲突',next:'管理员只能保留原生 Python 或受控容器其中一种入口后重新检测。'},
  MAGICMIND_PROFILE_INVALID:{label:'受控容器配置无效',next:'请管理员核对固定镜像摘要、容器解释器、SDK 和资源限制。'},
  MAGICMIND_RUNNER_UNAVAILABLE:{label:'受控执行入口不可用',next:'请管理员核对受控 runner 服务、Unix Socket 权限与网络隔离。'},
  MAGICMIND_ENTRY_UNAVAILABLE:{label:'MagicMind 执行入口不可用',next:'请管理员核对 MagicMind 1.14.2 Python 环境及依赖后重新检测。'},
  MAGICMIND_CONTAINER_UNAVAILABLE:{label:'受控执行入口不可用',next:'请管理员核对受控容器、镜像摘要和 runner 状态后重新检测。'},
  MAGICMIND_VERSION_MISMATCH:{label:'MagicMind 版本不匹配',next:'请管理员核对固定镜像内 MagicMind 1.14.2、Python 与 MLU370-S4 FP16 合同。'},
  MAGICMIND_IMAGE_IDENTITY_MISMATCH:{label:'镜像身份变化',next:'请管理员核对管理员登记的固定镜像摘要，不得只依赖可变标签。'},
  MAGICMIND_IDENTITY_CHANGED:{label:'运行身份已变化',next:'原检测证据已失效，请管理员核对镜像/SDK 后重新检测。'},
};
const cambriconProbe=computed<Record<string,unknown>>(()=>{
  const value=props.row.cambricon_probe;
  return value&&typeof value==='object'&&!Array.isArray(value)?value:{};
});
const cambriconReasonCode=computed(()=>String(cambriconProbe.value.reason_code||props.row.error_code||''));
const cambriconStatusLabel=computed(()=>{
  if(props.row.kind!=='cambricon')return '';
  if(props.category==='available')return capability.value.qualified?'离线编译可用':'离线编译证据待核验';
  const reason=cambriconReasons[cambriconReasonCode.value];
  return reason?.label|| (props.category==='checking'?'检测中':props.category==='not_checked'?'未登记/待检测':'受控执行入口不可用');
});
const capability = computed<CapabilityAssessment>(() => {
  const { row, category, detectionLabel } = props;
  if(category!=='available'){
    if(row.kind==='cambricon'&&!['checking','not_checked','expired'].includes(category)){
      const reason=cambriconReasons[cambriconReasonCode.value];
      const rawReason=String(row.detection?.error||row.message||cambriconProbe.value.error||'检测请求未通过。');
      return {
        qualified:false,combos:[],
        headline:reason?.label||'受控执行入口不可用',
        gap:rawReason,
        next:String(row.solution||cambriconProbe.value.solution||reason?.next||'请管理员核对受控执行入口与 MagicMind 1.14.2 登记后重新检测。'),
      };
    }
    if(category==='checking')return {qualified:false,headline:'尚未形成转换组合',combos:[],gap:'',next:'完成后读取检测结果。'};
    if(category==='not_checked')return {qualified:false,headline:'尚未形成转换组合',combos:[],gap:'尚未完成当前工具环境检测。',next:'点击“检测”获取当前工具证据。'};
    if(category==='expired')return {qualified:false,headline:detectionLabel+'，尚未形成转换组合',combos:[],gap:row.detection?.reason?reasons[row.detection.reason]||row.detection.reason:'检测证据已过期，需重新验证。',next:'重新检测当前环境。'};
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
});
</script>

<template>
 <article class="environment-resource">
  <header><div><h2>{{ row.name||row.id }}</h2><p>{{ kindLabel }} · {{ modeLabel }}</p></div>
   <el-tag :type="capability.qualified?'success':row.detection?.state==='failed'?'danger':'info'" effect="plain">{{ row.kind==='cambricon'?cambriconStatusLabel:detectionLabel }}</el-tag></header>
  <dl class="environment-overview" aria-label="资源摘要">
   <div v-if="row.mode==='agent'"><dt>所属节点</dt><dd>{{ nodeNames.slice(0,3).join('、')||'未上报' }}<template v-if="nodeNames.length>3"> 等 {{nodeNames.length}} 个</template></dd></div>
   <div><dt>SDK 版本</dt><dd>{{ sdkVersions.join(' / ')||'未上报' }}</dd></div>
   <div><dt>最近检测</dt><dd><time v-if="checkedAt" :datetime="checkedAt" :title="checkedAt">{{checkedText}}</time><template v-else>未记录</template></dd></div>
  </dl>
  <section class="environment-capability" :data-capability="capability.qualified?'confirmed':category==='available'?'evidence_incomplete':'unconfirmed'" aria-label="转换组合证据">
   <p class="environment-capability-headline">{{ capability.headline }}</p>
   <ul v-if="capability.combos.length" class="environment-combos" aria-label="服务端确认的转换组合">
    <li v-for="combo in capability.combos" :key="combo.chip"><code>{{ combo.chip }}</code><span>{{ combo.precisions.map(p=>p.toUpperCase()).join(' / ') }}</span></li>
   </ul>
   <p v-if="row.kind==='cambricon'&&capability.qualified" class="environment-capability-next">离线编译环境已核验，MLU370 系列离线可用；具体型号板端待验证。</p>
   <p v-if="capability.gap" class="environment-capability-gap">缺证据原因：{{ capability.gap }}</p>
   <p v-if="capability.next" class="environment-capability-next">下一步：{{ capability.next }}</p>
  </section>
  <footer class="environment-actions">
   <el-button :loading="starting" :aria-busy="starting" :disabled="locked||resourceListFailed||row.detection?.state==='checking'" :title="'触发 '+(row.name||row.id)+' 的工具检测'" @click="emit('detect')">检测</el-button>
   <el-button :loading="reading" :aria-busy="reading" :disabled="locked" :title="'只读 '+(row.name||row.id)+' 的检测回执'" @click="emit('read')">读取检测结果</el-button>
   <el-button v-if="!row.builtin" :disabled="locked||resourceListFailed" @click="emit('edit')">编辑</el-button>
   <el-button v-if="!row.builtin" type="danger" plain :disabled="locked||resourceListFailed" @click="emit('remove')">删除</el-button>
  </footer>
  <p v-if="checkError" class="environment-check-error" role="status">{{ checkError }}</p>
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
    <dt>工具检测</dt><dd>{{ detectionLabel }}</dd>
    <dt>最近检测</dt><dd>{{ row.detection?.checked_at||row.last_checked_at||'未记录' }}</dd>
   </dl>
   <p v-if="row.detection?.reason">{{ reasons[row.detection.reason]||row.detection.reason }}</p>
   <p v-if="row.kind==='cambricon'&&cambriconReasonCode">状态分类：{{ cambriconStatusLabel }} · {{ cambriconReasonCode }}</p>
   <p v-if="row.kind==='cambricon'&&row.execution_identity">受控运行身份：{{ row.execution_identity.mode }} · {{ String(row.execution_identity.execution_identity_digest||'').slice(0,12) }}… · 板端 {{ row.execution_identity.hardware_verification||'HARDWARE_PENDING' }}</p>
   <div v-if="row.kind==='cambricon'&&row.compatibility_matrix?.items?.length" class="environment-matrix" aria-label="寒武纪 Detect 兼容矩阵">
    <h3>Detect 兼容矩阵</h3>
    <p class="environment-matrix-note">平台合同与真实 SDK 编译、独立反序列化、板端推理分开显示；缺少真实验证证据时保持 SDK_REAL_NOT_VERIFIED / HARDWARE_PENDING。</p>
    <table>
     <thead><tr><th>家族</th><th>任务</th><th>输入</th><th>精度</th><th>平台合同</th><th>SDK 编译</th><th>反序列化</th><th>板端</th></tr></thead>
     <tbody>
      <tr v-for="(item,index) in row.compatibility_matrix.items" :key="index" :class="{rejected:item.supported===false}">
       <td>{{ item.family }}{{ item.family==='yolo11'?'-'+item.scale:'' }}</td>
       <td>{{ item.task }}</td>
       <td>{{ Array.isArray(item.input_shape)?item.input_shape.join('×'):'n/a' }}</td>
       <td>{{ item.precision }}</td>
       <td>{{ item.platform_contract }}</td>
       <td>{{ item.real_sdk_compile }}</td>
       <td>{{ item.independent_deserialization }}</td>
       <td>{{ item.board_inference }}</td>
      </tr>
     </tbody>
    </table>
   </div>
   <p v-if="row.message">{{ row.message }}</p>
   <p v-if="row.detection?.error" role="status">{{ row.detection.error }}</p>
   <p v-if="row.solution">解决动作：{{ row.solution }}</p>
  </details>
 </article>
</template>

<style scoped>
.environment-resource{min-width:0;padding:12px 14px;border:1px solid var(--el-border-color);border-radius:8px;overflow-wrap:anywhere}
.environment-resource header{display:flex;align-items:flex-start;justify-content:space-between;gap:12px}
.environment-resource h2{font-size:1rem;margin:0}.environment-resource p{margin:5px 0}
.environment-resource dl{display:grid;grid-template-columns:auto minmax(0,1fr);gap:5px 12px;margin:8px 0}
.environment-resource dd{margin:0}.environment-resource dt{color:var(--el-text-color-secondary)}
.environment-resource .environment-overview{grid-template-columns:repeat(auto-fit,minmax(min(100%,130px),1fr));gap:6px 14px;font-size:13px}
.environment-overview>div{min-width:0}
.environment-overview dd{margin-top:2px}
.environment-actions{display:flex;align-items:center;flex-wrap:wrap;gap:8px}.environment-actions :deep(.el-button + .el-button){margin-left:0}
.environment-check-error{margin:8px 0 0;color:var(--el-color-danger);font-size:12px;line-height:1.6;overflow-wrap:anywhere}
.environment-capability{margin:6px 0;padding:7px 10px;border:1px solid var(--el-border-color-lighter);border-radius:6px;background:var(--el-fill-color-light)}
.environment-capability p{margin:0 0 4px;line-height:1.5;overflow-wrap:anywhere}
.environment-capability p:last-child{margin-bottom:0}
.environment-matrix{margin:8px 0;overflow-x:auto}
.environment-matrix h3{font-size:13px;margin:0 0 4px}
.environment-matrix-note{font-size:12px;color:var(--el-text-color-secondary);margin:0 0 6px!important}
.environment-matrix table{width:100%;border-collapse:collapse;font-size:12px}
.environment-matrix th,.environment-matrix td{padding:4px 6px;border:1px solid var(--el-border-color-lighter);text-align:left;white-space:nowrap}
.environment-matrix tr.rejected td{color:var(--el-text-color-secondary)}
.environment-capability-headline{font-weight:600}
.environment-capability-gap,.environment-capability-next{font-size:12px;color:var(--el-text-color-secondary)}
.environment-capability-next{color:var(--el-text-color-regular)}
.environment-combos{display:flex;flex-wrap:wrap;gap:6px;list-style:none;margin:4px 0 6px;padding:0}
.environment-combos li{display:flex;align-items:center;gap:6px;padding:1px 7px;border:1px solid var(--el-border-color);border-radius:4px;background:var(--el-bg-color);line-height:1.6}
.environment-combos code{font-weight:600}
.environment-resource-details{margin:10px 0 0;padding-top:8px;border-top:1px solid var(--el-border-color-lighter)}
.environment-resource-details>summary{cursor:pointer;color:var(--el-text-color-secondary);font-size:12px;line-height:1.6}
.environment-resource-details>summary:focus-visible{outline:2px solid var(--el-color-primary);outline-offset:2px}
.environment-resource h3{margin:12px 0 4px;font-size:13px;color:var(--el-text-color-secondary);font-weight:600}
.agent-node-evidence{display:grid;gap:4px}.agent-node-row{display:grid;gap:2px}.agent-node-row small{color:var(--el-text-color-secondary);font-weight:400}
.environment-resource{background:var(--workspace-surface,var(--el-bg-color))}
.environment-resource dl{line-height:1.5}
.environment-resource dd{overflow-wrap:anywhere}
@media(max-width:600px){.environment-resource{padding:12px}}
</style>
