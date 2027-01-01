<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,reactive,ref,shallowRef,watch} from 'vue';
import {useRouter} from 'vue-router';
import {loadConversionResources,newConversionRequestId} from '../api/conversion-jobs';
import {detectLocalResources,readResourceCheck,saveResourceConfiguration,startResourceCheck} from '../api/conversion-environment';
import type {ResourceSavePayload} from '../api/conversion-environment';
import type {ConversionDiscoveryCandidate} from '../api/conversion-environment-discovery';
import {useReadScope} from '../composables/useReadScope';
import {useVisibleRefresh} from '../composables/useVisibleRefresh';
import type {CatalogOperation,PendingSlot,PreviewContext} from '../types/catalog';
import type {DeployResource} from '../types/conversion-job';
import ConversionResourceEditor from '../components/ConversionResourceEditor.vue';
import ConversionEnvironmentResourceCard from './ConversionEnvironmentResourceCard.vue';
import ConversionEnvironmentDiscovery from './ConversionEnvironmentDiscovery.vue';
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
const selectedCandidate=shallowRef<ConversionDiscoveryCandidate|null>(null);
const saving=ref(false);
const startingId=ref(''),readingId=ref(''),localChecking=ref(false);
const checkErrors=reactive<Record<string,string>>({});
const discoveryPanel = ref<InstanceType<typeof ConversionEnvironmentDiscovery> | null>(null);
const notice=ref('');
const actionError=ref('');
const kinds:Record<string,string>={sophon:'算能 TPU-MLIR',ascend:'华为 CANN / ATC',rockchip:'瑞芯微 RKNN-Toolkit2',cambricon:'寒武纪 MagicMind',
  tensorrt:'NVIDIA TensorRT',ultralytics:'Ultralytics 导出',paddle:'PaddleDetection 导出'};
const modes:Record<string,string>={local:'本机',remote:'远程转换服务器',agent:'服务节点 Agent'};
const detectionLabels:Record<string,string>={not_checked:'待检测',checking:'检测中',available:'工具检测通过',
  unavailable:'工具不可用',expired:'检测已过期',failed:'检测请求失败',unknown:'待核验'};
function detectionCategory(row:DeployResource){
  const state=row.detection?.state;
  if(state==='available')return row.status==='ready'?'available':'unknown';
  if(state==='unavailable'||state==='failed'||state==='checking'||state==='expired'||state==='not_checked')return state;
  return 'unknown';
}
const detectionLabel=(row:DeployResource)=>detectionLabels[detectionCategory(row)]||'待核验';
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
useVisibleRefresh(
 ()=>tab.value==='resources'&&!locked.value&&!editing.value&&resources.value.some(row=>detectionCategory(row)==='checking'),
 load,3000,
);
function switchTab(value:string|number){
  if(value==='catalog')catalogOpened.value=true;
  if(value==='resources')void load();
}
function startEditing(row:DeployResource|null,candidate:ConversionDiscoveryCandidate|null=null){
  if(locked.value||reads.errors.resources||row?.builtin)return;
  actionError.value='';notice.value='';selected.value=row;selectedCandidate.value=candidate;editing.value=true;
}
function closeEditor(){
  if(saving.value)return;
  editing.value=false;selected.value=null;selectedCandidate.value=null;actionError.value='';
}
async function save(configuration:ResourceSavePayload){
  if(saving.value||!editing.value)return;
  const candidate=selectedCandidate.value;
  if(candidate&&!discoveryPanel.value?.isCandidateActive(candidate)){
    actionError.value='候选证据已过期或失效，请关闭配置窗口并重新读取环境信息。';
    return;
  }
  const id=selected.value?.id||'';
  saving.value=true;actionError.value='';notice.value='';
  try{
    await saveResourceConfiguration(id,configuration,controller.signal,selected.value?.config_revision,candidate?.candidate_id);
    if(controller.signal.aborted)return;
    invalidateDiscovery();
    editing.value=false;selected.value=null;selectedCandidate.value=null;notice.value='资源已保存，可以读取状态或执行检测。';
    await load();
  }catch(error){
    if(controller.signal.aborted)return;
    const status=(error as {httpStatus?:number})?.httpStatus;
    if(status&&status>=400&&status<500){actionError.value=failureText(error);return}
    editing.value=false;selected.value=null;selectedCandidate.value=null;
    invalidateDiscovery();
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
function invalidateDiscovery() {
 discoveryPanel.value?.invalidate();
}
function chooseDiscoveredResource(item:ConversionDiscoveryCandidate){
 const row=resources.value.find(candidate=>candidate.id===item.resource_id);
 if(!row){actionError.value='该候选不在当前已登记的资源配置快照中，请先刷新资源列表，再重新读取环境信息。未发起保存。';return}
 startEditing(row,item);
}
function startNewFromDiscoveryCandidate(item:ConversionDiscoveryCandidate){
 actionError.value='';notice.value='';selectedCandidate.value=item;
 selected.value={id:'',name:`${item.display_name} 的转换资源`,kind:item.kind,mode:'agent',remark:''};
 editing.value=true;
}
watch(()=>props.projectId,()=>{
 actionError.value='';
 if(!saving.value){editing.value=false;selected.value=null;selectedCandidate.value=null}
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
    <ConversionEnvironmentDiscovery ref="discoveryPanel" :project-id="projectId" :modes="modes"
     :resources="resources" :locked="locked" :resource-list-failed="!!reads.errors.resources"
     @edit-candidate="chooseDiscoveredResource" @new-candidate="startNewFromDiscoveryCandidate"
     @notice="notice=$event" @rejected="actionError=$event"/>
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
     <ConversionEnvironmentResourceCard
      v-for="row in visibleResources" :key="row.id" :row="row"
      :kind-label="kinds[row.kind||'']||row.kind||'未知资源类型'"
      :mode-label="modes[row.mode||'']||row.mode||'运行位置未记录'"
      :category="detectionCategory(row)" :detection-label="detectionLabel(row)"
      :locked="locked" :resource-list-failed="!!reads.errors.resources"
      :starting="startingId===row.id" :reading="readingId===row.id" :check-error="checkErrorFor(row)"
      @detect="check(row,false)" @read="check(row,true)" @edit="startEditing(row)" @remove="removeResource(row)"/>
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
.environment-help{margin:16px 0}.environment-help summary{cursor:pointer}
.environment-summary{display:grid;grid-template-columns:repeat(auto-fit,minmax(104px,1fr));gap:0;margin:6px 0;padding:10px 4px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-panel);background:var(--ui-surface);font-variant-numeric:tabular-nums}
.environment-summary>div{min-width:0;padding:4px 12px;border-inline-start:1px solid var(--ui-border-soft)}
.environment-summary>div:first-child{border-inline-start:0}
.environment-stale{margin:0 0 10px;color:var(--ui-danger);font-size:12px;line-height:1.6}
.environment-summary dt{font-size:12px;color:var(--ui-text-secondary);overflow-wrap:anywhere}
.environment-summary dd{margin:2px 0 0;font-size:20px;font-weight:650;line-height:1.2;font-variant-numeric:tabular-nums}
.environment-summary dd.warn{color:var(--el-color-warning)}
.environment-filters{display:flex;align-items:center;flex-wrap:wrap;gap:8px;margin:0 0 4px;font-size:12px;color:var(--el-text-color-secondary)}
.environment-filters .el-select{width:180px}
</style>

<style scoped>
.environment-help{padding:12px;border:1px solid var(--el-border-color-light);border-radius:8px;background:var(--el-fill-color-light)}.environment-help summary:focus-visible{outline:2px solid var(--el-color-primary);outline-offset:3px}.environment-filters{padding:6px 8px;border:1px solid var(--el-border-color-light);border-radius:8px;background:var(--el-fill-color-light)}
@media(max-width:600px){.environment-grid{gap:10px}.environment-filters .el-select{width:100%}}
</style>
