<script setup lang="ts">
import NegativeCategorySelect from '../components/NegativeCategorySelect.vue';
import {computed,onMounted,onUnmounted,reactive,ref} from 'vue';
import type {PoolContext,PoolFilters,PoolMemory,PoolPage,PoolPacket,PoolReceipt} from '../types/negative-pool';
import type {AlgorithmSummary,Paged} from '../types/model-browse';
import {negativePoolApi,frozenPoolPacket,checkPoolReceipt} from '../api/negative-pool';
import {modelBrowseApi} from '../api/model-browse';
import {useReadScope} from '../composables/useReadScope';
import PageHeader from '../components/PageHeader.vue';
import MaterialPreview from '../components/MaterialPreview.vue';
const props=defineProps<{context:PoolContext;poolCategories?:PoolCategory[];standalone?:boolean}>(),reads=useReadScope(props.context),api=negativePoolApi(props.context),catalog=modelBrowseApi(props.context),saved=props.context.memory.negativePool;
const pending=ref<PoolPacket|null>(null),invalidPending=ref('');try{pending.value=frozenPoolPacket(props.context.poolPending.value)}catch(error){invalidPending.value=error instanceof Error?error.message:'待确认操作无法读取'}
type PoolCategory={id:string;name:string;enabled?:boolean|number;material_count?:number};
// The workbench parent owns the shared category source so management and the
// member filter cannot drift; a standalone legacy mount keeps a bounded fallback.
const localCategories=ref<PoolCategory[]>([]),categoryError=ref('');
const categories=computed<PoolCategory[]>(()=>props.poolCategories??localCategories.value);
async function loadCategories(){
  if(props.poolCategories!==undefined)return;
  try{
    const result=await props.context.get<{items:PoolCategory[]}>(`/api/v61/projects/${encodeURIComponent(props.context.projectId)}/negative-pool/categories`,{signal:props.context.signal});
    if(!Array.isArray(result.items))throw new Error('分类响应格式无效');
    localCategories.value=result.items;categoryError.value='';
  }catch(error){categoryError.value=error instanceof Error?error.message:'分类读取失败'}
}
const defaultFilters:PoolFilters={query:'',category_id:'',label:'',joined_days:'',review_status:'',target_label:''};
const algorithm=ref(pending.value?.project_id===props.context.projectId?pending.value.algorithm_id:saved?.algorithmId||props.context.memory.selection?.algorithmId||''),filters=reactive<PoolFilters>({...defaultFilters,...saved?.filters}),number=ref(saved?.algorithmId===algorithm.value?saved.page:1),selected=ref<string[]>(saved?.algorithmId===algorithm.value?saved.selected:[]),page=ref<PoolPage|null>(null),algorithms=ref<Paged<AlgorithmSummary>|null>(null),algorithmPage=ref(1),algorithmQuery=ref(''),confirm=ref<PoolPacket|null>(null),receipt=ref<PoolReceipt|null>(null),note=ref(''),knownRejected=ref(false);
let appliedFilters={...filters};
let searchTimer:number|undefined;
const algorithmPopover=ref(false);
const algorithmName=computed(()=>algorithms.value?.items.find(row=>row.id===algorithm.value)?.name||algorithm.value);
const qualificationLabels:Record<string,string>={
 pending_confirmation:'待确认资格',unconfirmed:'待确认资格',confirmed_for_requested_scope:'已确认本范围',
 target_present:'存在目标',needs_review:'待复核',not_evaluated:'尚未评估',
};
const inheritedIds=[...new Set(props.context.memory.materials?.selectedItems||[])];
const blocked=computed(()=>!!pending.value||!!invalidPending.value||!!reads.busy.write),candidateIds=ref(props.context.verifyMaterialSelection?[]:inheritedIds),sameScope=computed(()=>pending.value?.project_id===props.context.projectId&&pending.value?.algorithm_id===algorithm.value);
const reviewLabels:Record<string,string>={unannotated:'未标注',annotated:'已标注',confirmed_empty:'已确认无目标',stale:'需重新审核'};
function remember(){props.context.memory.negativePool={algorithmId:algorithm.value,filters:{...appliedFilters},page:number.value,selected:[...selected.value]} as PoolMemory}
function load(target=number.value){
 if(!algorithm.value)return;
 const requestFilters={...appliedFilters};
 return reads.run('pool',signal=>api.list(algorithm.value,requestFilters,target,signal),value=>{page.value=value;const serverPage=Number(value.page);number.value=Number.isFinite(serverPage)&&serverPage>0?serverPage:target;remember()});
}
function applyFilters(includeAdvanced=false){
 window.clearTimeout(searchTimer);
 if(reads.busy.write||confirm.value)return;
 const next={...(includeAdvanced?filters:appliedFilters),query:filters.query.trim(),category_id:filters.category_id,review_status:filters.review_status};
 if(number.value===1&&(page.value||reads.busy.pool)&&!reads.errors.pool&&Object.keys(next).every(key=>next[key as keyof PoolFilters]===appliedFilters[key as keyof PoolFilters]))return;
 appliedFilters=next;
 number.value=1;
 remember();
 void load(1);
}
function scheduleSearch(){window.clearTimeout(searchTimer);searchTimer=window.setTimeout(applyFilters,300)}
function resetFilters(){Object.assign(filters,defaultFilters);applyFilters(true)}
function chooseAlgorithm(id:string){
 algorithmPopover.value=false;
 if(id===algorithm.value)return;
 window.clearTimeout(searchTimer);
 Object.assign(filters,appliedFilters);
 algorithm.value=id;
 reads.cancel('pool');reads.cancel('write');page.value=null;selected.value=[];number.value=1;confirm.value=null;receipt.value=null;void load();
}
function loadAlgorithms(){void reads.run('algorithms',signal=>catalog.algorithms({page:algorithmPage.value,query:algorithmQuery.value},signal),value=>{algorithms.value=value})}
function choose(id:string,value:boolean){if(value&&!selected.value.includes(id)){if(selected.value.length===200){note.value='最多选择 200 张';return}selected.value.push(id)}if(!value)selected.value=selected.value.filter(x=>x!==id);remember()}
function prepare(action:'add'|'remove'){if(blocked.value||!algorithm.value||!page.value||reads.busy.pool||reads.errors.pool)return;const ids=action==='add'?candidateIds.value:selected.value;if(!ids.length)return;if(ids.length>200){note.value='一次成员操作最多 200 张，请返回素材库缩小明确选择。';return}confirm.value={project_id:props.context.projectId,algorithm_id:algorithm.value,image_ids:[...ids],action,expected_revision:page.value.negative_pool_revision,operation_id:props.context.createOperationId(),report_counts:true};note.value=''}
function finish(packet:PoolPacket,result:PoolReceipt,newPage:PoolPage){page.value=newPage;receipt.value=result;selected.value=[];if(packet.action==='add'&&props.context.memory.materials){props.context.memory.materials.selectedItems=props.context.memory.materials.selectedItems.filter(id=>!packet.image_ids.includes(id));candidateIds.value=[...props.context.memory.materials.selectedItems]}props.context.poolPending.save(null);pending.value=null;confirm.value=null;remember();note.value=''}
async function execute(mode:'submit'|'receipt'|'replay'){
 const packet=mode==='submit'?confirm.value:pending.value;if(!packet||packet.project_id!==props.context.projectId||packet.algorithm_id!==algorithm.value)return;
 const frozen=frozenPoolPacket(packet)!;const currentFilters={...appliedFilters},currentPage=number.value;
 if(reads.busy.write)return;
 void reads.run('write',async signal=>{
  if(mode==='submit'){
   if(frozen.action==='add')await props.context.verifyMaterialSelection?.(frozen.image_ids,signal);
   if(signal.aborted||confirm.value!==packet)return;
   props.context.poolPending.save(frozen);
   pending.value=frozen;confirm.value=null;
  }
  let result:PoolReceipt;
  try{result=mode==='receipt'?await api.receipt(frozen,signal):checkPoolReceipt(await props.context.poolWrite(frozen),frozen)}
  catch(error){if(mode!=='receipt'&&((error as {httpStatus?:number;status?:number}).httpStatus??(error as {status?:number}).status)===409)knownRejected.value=true;throw error}
  const refreshed=await api.list(frozen.algorithm_id,currentFilters,currentPage,signal);
  if(BigInt(refreshed.negative_pool_revision)<BigInt(result.negative_pool_revision))throw new Error('刷新修订早于操作回执，请重新核验');
  return {result,refreshed};
 },value=>{if(value)finish(frozen,value.result,value.refreshed)});
}
function discardRejected(){const packet=pending.value;if(!packet||!knownRejected.value||!sameScope.value)return;void reads.run('write',signal=>api.list(packet.algorithm_id,{...appliedFilters},number.value,signal),value=>{page.value=value;props.context.poolPending.save(null);pending.value=null;knownRejected.value=false;selected.value=[];remember();note.value='原意图已被拒绝，已刷新。请重新选择并确认新操作。'})}
function trainingUsage(value:unknown){if(typeof value==='string')return value;if(value&&typeof value==='object'){const v=value as {state?:string;current_algorithm_trained?:boolean;other_algorithm_trained?:boolean};return `${v.state||'未知'} · 当前算法已训练：${v.current_algorithm_trained===undefined?'未知':v.current_algorithm_trained?'是':'否'} · 其他算法已训练：${v.other_algorithm_trained===undefined?'未知':v.other_algorithm_trained?'是':'否'}`}return '未知'}
function filename(value:string){return value.split(/[\\/]/).pop()||'图片'}
function back(){remember();props.context.openMaterials?.()}
onMounted(()=>{
 loadAlgorithms();void loadCategories();void load();
 if(inheritedIds.length&&props.context.verifyMaterialSelection){
  void reads.run('materialSelection',async signal=>{
   try{await props.context.verifyMaterialSelection!(inheritedIds,signal);return inheritedIds}
   catch(error){if(!signal.aborted)note.value=(error as Error).message;return []}
  },ids=>{candidateIds.value=ids});
 }
});
onUnmounted(()=>window.clearTimeout(searchTimer));
</script>
<template><section class="catalog-preview negative-pool" aria-label="算法负样本池"><PageHeader v-if="!standalone" title="负样本池" eyebrow="数据管理 / 算法级负样本池" description="池成员是管理关系。标注状态、审核范围和训练资格由原服务判断。" badge="算法级" @back="context.legacyPool"/>
<div v-if="!standalone&&context.openMaterials" class="preview-actions"><el-button @click="back">返回素材库</el-button></div>
<el-alert v-if="invalidPending" :title="invalidPending" type="error" :closable="false"/><section v-if="pending" class="pending-panel"><h3>有一笔操作结果待确认</h3><p>项目 {{ pending.project_id }} · 算法 {{ pending.algorithm_id }} · {{ pending.action==='add'?'加入':'移出' }} {{ pending.image_ids.length }} 张</p><p>操作 {{ pending.operation_id }}。确认回执并刷新成功前保留原请求，禁止新操作。</p><p v-if="!sameScope">请回到该项目及算法恢复操作。</p><div v-else class="preview-actions"><el-button :loading="reads.busy.write" @click="execute('receipt')">查询原回执</el-button><el-button :disabled="reads.busy.write" @click="execute('replay')">使用原请求恢复</el-button></div><div v-if="knownRejected&&sameScope"><p>原意图已被服务端明确拒绝，未创建新操作。</p><el-button :disabled="reads.busy.write" @click="discardRejected">刷新并放弃已拒绝意图</el-button></div></section>
<el-alert v-if="reads.errors.write" :title="reads.errors.write+'；原请求已保留，请查询回执。冲突不能自动建立新请求。'" type="error" :closable="false"/><el-alert v-if="note" :title="note" type="info" :closable="false"/>
<form class="pool-filters material-pool-controls" :inert="reads.busy.write" @submit.prevent="applyFilters()">
 <el-popover v-model:visible="algorithmPopover" trigger="click" placement="bottom-start" :width="356">
  <template #reference><el-button class="algorithm-trigger" :disabled="blocked||!!confirm" :title="algorithmName" aria-label="选择算法"><span class="workspace-ellipsis">{{algorithmName||'选择算法'}}</span></el-button></template>
  <div class="algorithm-picker" role="group" aria-label="查找算法">
   <el-input v-model="algorithmQuery" aria-label="搜索算法" placeholder="算法名称" @keydown.enter.stop.prevent="algorithmPage=1;loadAlgorithms()"/>
   <el-button :loading="reads.busy.algorithms" @click="algorithmPage=1;loadAlgorithms()">搜索</el-button>
   <el-alert v-if="reads.errors.algorithms" :title="reads.errors.algorithms" type="error" :closable="false"/>
   <div class="algorithm-options">
    <el-button v-for="item in algorithms?.items||[]" :key="item.id" text :title="item.name" :aria-pressed="item.id===algorithm" @click="chooseAlgorithm(item.id)"><span class="workspace-ellipsis">{{item.name}}</span></el-button>
    <p v-if="algorithms&&!algorithms.items.length">没有匹配算法</p>
   </div>
   <div v-if="algorithms&&algorithms.total>algorithms.page_size" class="preview-actions">
    <el-button :disabled="algorithmPage<=1||reads.busy.algorithms" @click="algorithmPage--;loadAlgorithms()">上页算法</el-button>
    <el-button :disabled="algorithmPage*algorithms.page_size>=algorithms.total||reads.busy.algorithms" @click="algorithmPage++;loadAlgorithms()">下页算法</el-button>
   </div>
  </div>
 </el-popover>
 <template v-if="algorithm">
  <el-input v-model="filters.query" aria-label="池素材名称" placeholder="搜索名称或素材 ID" @input="scheduleSearch"/>
  <NegativeCategorySelect :model-value="filters.category_id" :categories="categories" :read-error="categoryError" label="负样本分类" @update:model-value="value=>{filters.category_id=value;applyFilters()}"/>
  <el-select v-model="filters.review_status" aria-label="审核状态" placeholder="全部审核状态" @change="applyFilters()"><el-option label="全部审核状态" value=""/><el-option v-for="(label,value) in reviewLabels" :key="value" :label="label" :value="value"/></el-select>
  <el-button native-type="submit">查询</el-button>
  <el-button @click="resetFilters">重置</el-button>
  <el-popover trigger="click" placement="bottom-end" :width="380">
   <template #reference><el-button>更多筛选</el-button></template>
   <div class="pool-extra"><label>标注标签编码<el-input v-model="filters.label"/></label><label>加入时间<el-select v-model="filters.joined_days"><el-option label="全部" value=""/><el-option label="最近 7 天" value="7"/><el-option label="最近 30 天" value="30"/></el-select></label><label>目标标签编码<el-input v-model="filters.target_label" placeholder="多个编码用逗号分隔，需完整继承范围"/></label>
    <div class="preview-actions"><el-button :disabled="reads.busy.write" @click="applyFilters(true)">应用筛选</el-button><el-button :disabled="reads.busy.pool||reads.busy.write" @click="load()">刷新</el-button></div>
   </div>
  </el-popover>
 </template>
</form>
<el-alert v-if="categoryError" :title="categoryError" type="warning" :closable="false"/>
<div v-if="algorithm||reads.busy.materialSelection||candidateIds.length" class="pool-summary">
 <span v-if="reads.busy.materialSelection" role="status">正在核对素材库选择</span>
 <span v-else-if="candidateIds.length" role="status" data-testid="pool-inherited-selection">素材库已选 {{candidateIds.length}} 张</span>
 <template v-if="algorithm">
 <span v-if="selected.length">池内已选 {{selected.length}} 张</span>
 <template v-if="selected.length">
  <el-button type="danger" plain :disabled="blocked||!page||reads.busy.pool||!!confirm" @click="prepare('remove')">移出池内选择</el-button>
  <el-button text @click="selected=[];remember()">清除池内选择</el-button>
 </template>
 <el-button v-if="candidateIds.length" type="primary" :disabled="blocked||!page||reads.busy.pool||!!confirm" @click="prepare('add')">加入已选素材</el-button>
 <el-button v-else-if="context.openMaterials" class="pool-add" type="primary" @click="back">从素材库添加</el-button>
 <details v-if="receipt" class="receipt">
  <summary>操作回执</summary>
  <p>{{ receipt.action==='add'?('新增 '+receipt.added+' 张，已在池中 '+receipt.already_present+' 张'):('移出 '+receipt.removed+' 张，原已不在池中 '+receipt.already_absent+' 张') }}</p>
  <p>操作 {{receipt.operation_id}} · 修订 {{receipt.negative_pool_revision}}</p>
 </details>
 </template>
</div>
<el-empty v-if="!algorithm" description="请先选择算法"/>
<template v-else>
<section v-if="confirm" class="confirm-panel"><h3>确认{{ confirm.action==='add'?'加入':'移出' }}当前算法负样本池</h3><p>算法 {{ confirm.algorithm_id }} · {{ confirm.image_ids.length }} 张明确选择。此操作仅修改池成员关系。</p><el-button type="primary" @click="execute('submit')">确认{{ confirm.action==='add'?'加入':'移出' }}</el-button><el-button @click="confirm=null">取消</el-button></section>
<el-alert v-if="reads.errors.pool" :title="reads.errors.pool" type="error" :closable="false"/><p v-if="reads.errors.pool&&page">下方为上次读取的结果，请刷新后操作。</p><el-skeleton v-if="!page&&reads.busy.pool" :rows="8" animated/><el-empty v-else-if="page&&!page.items.length&&!reads.errors.pool" description="当前算法与条件下没有池成员"/><div v-if="page" class="pool-grid material-pool-gallery" :aria-busy="reads.busy.pool"><article v-for="row in page.items" :key="row.id" :class="{selectedMember:selected.includes(row.id)}"><MaterialPreview framed :image="row" :project-id="context.projectId" :boxes="row.annotation_preview"/><div class="pool-copy"><el-checkbox :disabled="reads.busy.write" :model-value="selected.includes(row.id)" :title="filename(row.filename)" :aria-label="`选择池素材 ${filename(row.filename)}`" @change="(value:unknown)=>choose(row.id,!!value)">{{ filename(row.filename) }}</el-checkbox><div class="pool-card-status"><el-tag effect="plain" size="small">{{ reviewLabels[row.negative_pool.review_status||'']||row.negative_pool.review_status||'未知' }}</el-tag><span>{{ row.negative_pool.categories?.map(c=>c.name).join('、')||'未分类' }}</span></div><p>{{qualificationLabels[row.negative_pool.algorithm_qualification||row.negative_pool.qualification||'']||'资格待核验'}}</p><details class="pool-card-evidence"><summary>成员详情</summary><p>资格原值：{{row.negative_pool.algorithm_qualification||row.negative_pool.qualification||'未提供'}}</p><p>训练使用：{{ trainingUsage(row.negative_pool.training_usage) }}</p><p v-if="row.negative_pool.joined_at">加入：{{ row.negative_pool.joined_at }}</p></details></div></article></div><footer v-if="page" class="preview-pagination"><span>第 {{page.page}} 页 · 共 {{page.total}} 张</span><div class="preview-actions"><el-button :disabled="page.page<=1||reads.busy.pool||reads.busy.write||!!reads.errors.pool" @click="load(page.page-1)">上一页</el-button><el-button :disabled="page.page*page.page_size>=page.total||reads.busy.pool||reads.busy.write||!!reads.errors.pool" @click="load(page.page+1)">下一页</el-button></div></footer></template></section></template>
<style scoped>
.algorithm-picker,.pool-filters{display:flex;flex-wrap:wrap;align-items:center;gap:12px;margin:20px 0}.algorithm-picker>.el-input,.pool-filters>.el-input{flex:1;min-width:180px}.algorithm-picker>.el-select{min-width:210px}.pool-filters>.el-select,.pool-filters>.negative-category-select{width:190px}.pool-filters details{width:100%;padding:12px;border:1px solid var(--workspace-line);border-radius:10px}.pool-filters summary{cursor:pointer}.extra{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;padding-top:14px}.extra label{display:grid;gap:7px;color:var(--workspace-muted)}.pool-summary{display:flex;flex-wrap:wrap;align-items:center;gap:14px;justify-content:space-between;margin:18px 0}.pending-panel,.confirm-panel{border:1px solid var(--el-color-warning-light-7);border-radius:12px;padding:18px;margin:16px 0;background:var(--el-color-warning-light-9);overflow-wrap:anywhere}.receipt{padding:12px;color:var(--el-color-success-dark-2);background:var(--el-color-success-light-9);border-radius:8px}.pool-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(215px,1fr));gap:16px}.pool-grid article{border:1px solid var(--workspace-line);border-radius:12px;overflow:hidden;background:var(--workspace-surface);min-width:0}.pool-copy{padding:12px;overflow-wrap:anywhere}.pool-copy p{font-size:13px;color:var(--workspace-muted)}.pool-copy small{color:var(--workspace-muted)}.pool-copy :deep(.el-checkbox__label){min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.pool-copy .el-checkbox{height:auto;max-width:100%}@media(max-width:760px){.extra{grid-template-columns:repeat(2,minmax(0,1fr))}.pool-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}@media(max-width:420px){.extra,.pool-grid{grid-template-columns:1fr}}
@media(min-width:1200px){.pool-grid.material-pool-gallery{grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}}
.pool-grid .selectedMember{border-color:var(--ui-primary,#315be8);background:var(--workspace-surface);box-shadow:0 0 0 1px var(--ui-primary,#315be8)}
.pool-grid{--media-frame:3 / 2}
.pool-filters details:not([open]){width:auto;padding:6px 10px}
.algorithm-picker{gap:8px;margin-block:12px}
.algorithm-picker>.el-input{flex:1 1 220px;min-width:160px;width:auto}
.algorithm-picker>.el-select{flex:0 1 230px;min-width:170px;width:230px}
.algorithm-picker>.el-button{flex:none;margin:0}
.pool-summary{gap:var(--ui-space-2);padding:var(--ui-space-3)}
.pool-card-status{display:flex;align-items:center;gap:6px;flex-wrap:wrap;color:var(--workspace-muted);font-size:12px}
.pool-card-evidence{font-size:12px;color:var(--workspace-muted)}
.pool-card-evidence summary{cursor:pointer}
.pool-filters{margin-block:8px;gap:8px}
.pool-filters .el-button{margin:0}
.algorithm-trigger{max-width:210px}
.algorithm-trigger :deep(span){min-width:0}
.algorithm-picker{display:grid;grid-template-columns:minmax(0,1fr) auto;margin:0}
.algorithm-options{grid-column:1/-1;display:grid;max-height:240px;overflow:auto}
.algorithm-options .el-button{display:flex;justify-content:flex-start;min-width:0;margin:0}
.algorithm-options .el-button :deep(span){min-width:0}
.pool-extra{display:grid;gap:10px}
.pool-extra label{display:grid;gap:4px}
.pool-summary{justify-content:flex-start;margin-block:8px;padding:0}
.pool-summary .el-button{margin:0}
.receipt{margin-left:auto;padding:4px 8px;background:transparent}
.receipt summary{cursor:pointer}
.pool-card-status span{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
</style>
