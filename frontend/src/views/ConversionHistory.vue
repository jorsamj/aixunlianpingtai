<script setup lang="ts">
import {onMounted,reactive,ref} from 'vue';
import {Refresh} from '@element-plus/icons-vue';
import type {BrowseContext,ConversionPage,ConversionRecord,AlgorithmTrainingTotals} from '../types/model-browse';
import {modelBrowseApi,shownValue} from '../api/model-browse';
import {useReadScope} from '../composables/useReadScope';
import type {ReadSnapshot} from '../app/workspace-read-cache';
import {request} from '../app/http';
import {localizedReason} from '../app/verification-reasons';
import PageHeader from '../components/PageHeader.vue';
import ReadOnlyFacts from '../components/ReadOnlyFacts.vue';
import OverflowActionMenu from '../components/OverflowActionMenu.vue';
import {nativeWorkspaceHref} from './native-workspace';
const props=defineProps<{context:BrowseContext;shellHeading?:boolean}>(),api=modelBrowseApi(props.context),reads=useReadScope(props.context);
const selection=props.context.memory.selection;
const filters=reactive<Record<string,string|number>>({page:1,status:'',target:'',chip:'',precision:'',csc:'',created_from:'',created_to:'',...props.context.memory.history});
const history=ref<ConversionPage|null>(null),record=ref<ConversionRecord|null>(null);
const trainingTotals=ref<AlgorithmTrainingTotals|null>(null);
const trainingFields=[
 ['successful_training_count','成功训练次数','次'],
 ['total_epochs','完成轮次','轮'],
 ['training_material_count','累计训练素材','张'],
 ['unique_training_material_count','去重训练素材','张'],
 ['training_time_seconds','有效训练时长','秒'],
] as const;
function loadTrainingTotals(){
 if(!selection?.algorithmId||!selection.versionId)return;
 const algorithmId=selection.algorithmId;
 const snapshot:ReadSnapshot={projectId:props.context.projectId,group:'conversion-history',
  identity:JSON.stringify(['training-totals',algorithmId]),ttlMs:30_000,showCached:true};
 void reads.run('trainingTotals',signal=>api.trainingTotals(algorithmId,signal),value=>{trainingTotals.value=value},snapshot);
}
function showTrainingTotal(key:typeof trainingFields[number][0],unit:string){
 const value=trainingTotals.value?.[key];
 if(typeof value!=='number'||!Number.isFinite(value)||value<0)return '未记录';
 return `${value.toLocaleString('zh-CN',{maximumFractionDigits:1})} ${unit}`;
}
const filterFields=[['status','状态'],['target','目标'],['chip','芯片'],['precision','精度'],['csc','颜色配置']];
// Imported external artifacts are their own source; the status filter must offer
// them without pretending they are local conversion jobs.
function filterValues(key:string){const options:any=(history.value as any)?.filter_options||{};const values:string[]=[...(options[key]||[])];if(key==='status'&&!values.includes('imported'))values.push('imported');return values;}
const importPage=ref(1);
function importPageTo(page:number){if(page<1)return;importPage.value=page;load(true);}
function log(){const id=record.value?.id;if(!id)return;close();props.context.openConversionLog?.(id)}
function openNativeDetail(){const id=record.value?.id;if(!id)return;close();props.context.openConversionDetail?.(id)}
function openDetail(row:ConversionRecord){if(props.context.openConversionDetail){props.context.openConversionDetail(row.id);return}record.value=row}
function openLog(row:ConversionRecord){const id=row.id;if(!id||!props.context.openConversionLog)return;props.context.openConversionLog(id)}
function manage(){close();if(selection)props.context.openLegacy(selection)}
function close(){record.value=null}
function nativeDetailHref(id:string){
 return nativeWorkspaceHref(props.context.projectId,`conversions/${encodeURIComponent(id)}`,'算法列表',{
  returnQuery:{algorithm_id:selection?.algorithmId,version_id:selection?.versionId},
 });
}
type WeightStatus={weight_id:string;file_name?:string;processing_status?:string;processing_label?:string;processing_reason?:string};
const weightIssues=ref<WeightStatus[]>([]);
function weightIssuesUrl(page:ConversionPage){
 if(!['EXTERNAL','EXTERNAL_IMPORT'].includes(String(page.version.source_type||'')))return '';
 const [project,algorithm,version]=[props.context.projectId,page.algorithm_id,page.version_id].map(encodeURIComponent);
 return `/api/v63/external-algorithm-platform/projects/${project}/algorithms/${algorithm}/versions/${version}/external-weights`;
}
function readWeightIssues(url:string){
 if(!url){
  reads.cancel('externalWeights');
  weightIssues.value=[];
  return;
 }
 void reads.run('externalWeights',
  signal=>request<{items:WeightStatus[]}>(url,{signal}),
  data=>{weightIssues.value=data.items.filter(row=>!['ARCHIVED','TRAINABLE'].includes(row.processing_status||''));});
}
function historySnapshot(showCached=true):ReadSnapshot{return {projectId:props.context.projectId,group:'conversion-history',
 identity:JSON.stringify([selection?.algorithmId||'',selection?.versionId||'',{...filters},importPage.value]),ttlMs:30_000,showCached};}
function historyFilters(force=false){return {...filters,import_page:importPage.value,import_page_size:20,...(force?{force:'true'}:{})};}
function load(force=false){
 if(!selection?.algorithmId||!selection.versionId)return;
 close();props.context.memory.history={...filters};
 let requestedWeights:string|undefined;
 return reads.run('history',signal=>api.history(selection.algorithmId!,selection.versionId!,historyFilters(force),signal),
  value=>{
   history.value=value;
   const url=weightIssuesUrl(value);
   if(url!==requestedWeights){
    requestedWeights=url;
    readWeightIssues(url);
   }
  },historySnapshot(!force));
}
function search(){filters.page=1;importPage.value=1;void load()}
function resetFilters(){
 for(const [key] of filterFields)filters[key]='';
 filters.created_from='';filters.created_to='';filters.page=1;
 importPage.value=1;
 void load();
}
function changePage(value:number){filters.page=value;void load()}
const evidence=(value:boolean|undefined)=>value===true?'已有通过字段':value===false?'未记录通过':'未提供证据';
const stateLabels:Record<string,string>={queued:'排队中',running:'执行中',done:'已结束',completed:'已完成',
  succeeded:'已完成',failed:'失败',cancelled:'已取消',passed:'通过',matched:'一致',mismatched:'不一致',
  waiting_resource:'等待资源',cancel_requested:'正在取消',stopping:'正在停止',stopped:'已停止',
  blocked_by_hardware:'硬件待验证',hardware_pending:'硬件待验证',blocked_by_environment:'环境不可用',imported:'外部导入'};
const stateLabel=(value?:string)=>value?stateLabels[value.toLowerCase()]||'状态待核验':'未提供';
const stageLabels:Record<string,string>={converting:'转换中',completed:'已完成',finished:'已完成',queued:'排队中',
  resource_waiting:'等待资源',waiting_resource:'等待资源',blocked_by_hardware:'等待目标硬件验证',blocked_by_environment:'环境不可用'};
const stageLabel=(value?:string)=>value?stageLabels[value.toLowerCase()]||(/\p{Script=Han}/u.test(value)?value:'阶段待核验'):'未提供';
const filterLabel=(key:string,value:string)=>key==='status'?(stateLabels[value.toLowerCase()]||value):value;
const firstFact=(...values:unknown[])=>values.find(value=>
 (typeof value==='string'&&value.trim()!=='')||(typeof value==='number'&&Number.isFinite(value)),
) as string|number|undefined;
const versionFact=(...keys:string[])=>firstFact(...keys.flatMap(key=>[history.value?.version?.training_lineage?.[key],history.value?.version?.training_parameters?.[key],history.value?.version?.model_metadata?.[key]]));
const shownFact=(...keys:string[])=>{const value=versionFact(...keys);return value===undefined?'未记录':String(value)};
const shownLineageFact=(key:string)=>{
 const value=firstFact(history.value?.version?.training_lineage?.[key]);
 return value===undefined?'未记录':String(value);
};
function elapsedLabel(row:ConversionRecord){if(!row.started_at||!row.finished_at)return '未记录';const start=Date.parse(row.started_at),finish=Date.parse(row.finished_at);if(!Number.isFinite(start)||!Number.isFinite(finish)||finish<start)return '未记录';const seconds=Math.floor((finish-start)/1000);return seconds<60?`${seconds} 秒`:seconds<3600?`${Math.floor(seconds/60)} 分 ${seconds%60} 秒`:`${Math.floor(seconds/3600)} 小时 ${Math.floor(seconds%3600/60)} 分`}
function statusTone(value?:string){
 const code=String(value||'').toLowerCase();
 if(['blocked_by_hardware','hardware_pending','waiting_resource'].includes(code))return 'warning';
 if(['failed','blocked_by_environment'].includes(code))return 'danger';
 return 'info';
}
const copied=ref('');
async function copySourceDigest(){
 const digest=record.value?.source_identity?.sha256;
 if(typeof digest!=='string'||!digest)return;
 try{await navigator.clipboard.writeText(digest);copied.value='已复制 SHA256'}
 catch{copied.value='复制失败，可从完整摘要中选取'}
}
onMounted(()=>{void load();loadTrainingTotals()});
</script>
<template><section class="catalog-preview conversion-history" aria-label="版本转换历史与诊断只读中心">
 <PageHeader v-if="!shellHeading" title="转换记录与诊断" eyebrow="模型管理 / 版本转换历史" description="只读取选中版本的转换记录与已有证据。" badge="只读历史" @back="context.returnToManagement"/>
 <div class="browse-context"><div><strong>{{ selection?.algorithmName||selection?.algorithmId||'尚未选择算法' }}</strong><span>{{ selection?.versionName||selection?.versionId||'尚未选择版本' }}</span><small>项目 {{ context.projectId }}</small></div><div class="preview-actions"><el-button v-if="!shellHeading" @click="context.returnToAssets">返回版本浏览</el-button><el-button v-if="selection?.versionId&&context.openConversionCreate" type="primary" @click="context.openConversionCreate(selection)">新建转换</el-button><el-button v-if="!shellHeading&&selection?.versionId" @click="context.openLegacy(selection)">完整版本转换与验证</el-button></div></div>
 <el-empty v-if="!selection?.versionId" description="尚未选择版本，请从模型资产页进入"/>
 <template v-else><section v-if="history" class="conversion-version-overview" aria-label="版本训练概况"><header><div><span>算法</span><strong>{{ selection?.algorithmName||selection?.algorithmId||'未记录' }}</strong></div><div><span>当前版本</span><strong>{{ history.version.version_name||selection?.versionName||history.version.version_no||history.version.id||'未记录' }}</strong></div><div><span>累计训练次数</span><strong>{{ shownLineageFact('successful_training_count') }}</strong></div><div><span>累计训练轮次</span><strong>{{ shownLineageFact('total_epochs') }}</strong></div><div><span>训练素材</span><strong>{{ shownLineageFact('training_material_count') }}</strong></div><div><span>去重素材</span><strong>{{ shownLineageFact('unique_training_material_count') }}</strong></div><div><span>训练时长</span><strong>{{ shownLineageFact('training_time_seconds') }}</strong></div><div><span>输入尺寸</span><strong>{{ shownFact('imgsz','image_size','input_size') }}</strong></div></header><p>统计范围 · 当前版本继承链</p><p>当前版本训练参数：{{ Object.entries(history.version.training_parameters||{}).map(([key,value])=>`${key}=${Array.isArray(value)?value.join(', '):String(value)}`).join(' · ')||'未记录' }}</p></section>
 <section class="conversion-version-overview" aria-label="整个算法累计训练" :aria-busy="!!reads.busy.trainingTotals">
  <h3>整个算法累计训练</h3>
  <p class="training-totals-scope">成功训练任务按任务 ID 统计。素材仅计 Train，去重按素材 ID。</p>
  <el-skeleton v-if="reads.busy.trainingTotals&&!trainingTotals" :rows="1" animated/>
  <header v-else>
   <div v-for="[key,label,unit] in trainingFields" :key="key">
    <span>{{label}}</span><strong>{{showTrainingTotal(key,unit)}}</strong>
   </div>
  </header>
  <p v-if="reads.errors.trainingTotals" role="alert">{{trainingTotals?'累计统计刷新失败，当前显示上次结果。':'累计统计读取失败。'}} <el-button size="small" @click="loadTrainingTotals">重试</el-button></p>
 </section>
 <section v-if="history?.external_imports&&(history.external_imports.items.length||history.external_imports.error||history.external_imports.filtered_out_by_status)" class="conversion-imports"><h3>新畅联导入产物</h3><p v-if="history.external_imports.error" class="evidence-note">导入记录查询失败：{{ history.external_imports.error }} <el-button size="small" @click="load(true)">重试</el-button></p><p v-else-if="history.external_imports.filtered_out_by_status" class="evidence-note">按本地转换状态「{{ history.external_imports.filtered_out_by_status }}」筛选时不显示导入产物；导入记录不是本地转换任务。</p><p v-else class="evidence-note">共 {{ history.external_imports.total }} 条，本页 {{ history.external_imports.items.length }} 条。</p><p class="evidence-note">来源为新畅联历史版本，仅表示文件已导入与归档状态，不代表本平台转换成功或硬件验证。</p><div class="table-wrap"><table class="table"><thead><tr><th>来源</th><th>目标</th><th>芯片</th><th>文件</th><th>SHA256</th><th>可用</th><th>外部版本 / Weight</th><th>外部时间</th></tr></thead><tbody><tr v-for="item in history.external_imports.items" :key="item.id+':'+(item.weight_binding_id||'')"><td><el-tag effect="plain">{{ item.source==='changlian_import'?'新畅联导入':item.source }}</el-tag></td><td>{{ item.format||'—' }} / {{ item.target||'—' }}</td><td>{{ item.chip_code||'—' }}</td><td>{{ item.file_name||item.id }} · {{item.size_bytes ?? '未知'}} 字节</td><td>{{ (item.sha256||'').slice(0,12)||'—' }}</td><td><el-tag :type="item.available?'success':'info'" effect="plain">{{ item.available?'当前可用':item.current_status==='HISTORICAL'?'历史归档':item.current_status==='CONTENT_UNVERIFIED'?'当前摘要未验证':(item.storage_status||'不可用') }}</el-tag><small v-if="item.storage_error"> · {{item.storage_error}}</small></td><td>{{ item.external_version_id||'—' }} / {{item.external_weight_id||'—' }}</td><td>{{ item.external_updated_at||item.external_created_at||'—' }}</td></tr></tbody></table></div><div v-if="(history.external_imports.total||0)>(history.external_imports.page_size||20)" class="preview-actions"><el-button size="small" :disabled="(history.external_imports.page||1)<=1" @click="importPageTo((history.external_imports.page||1)-1)">上一页</el-button><span>第 {{ history.external_imports.page||1 }} / {{ Math.max(1, Math.ceil((history.external_imports.total||0)/(history.external_imports.page_size||20))) }} 页</span><el-button size="small" :disabled="!history.external_imports.has_more" @click="importPageTo((history.external_imports.page||1)+1)">下一页</el-button></div></section><section v-if="weightIssues.length||reads.errors.externalWeights" class="evidence-note">
  <h3>外部权重处理状态</h3>
  <p v-if="reads.errors.externalWeights" role="alert">{{ reads.errors.externalWeights }}</p>
  <ul v-else><li v-for="weight in weightIssues" :key="weight.weight_id">{{ weight.file_name||weight.weight_id }} · {{ weight.processing_label||'状态未知' }} <span v-if="weight.processing_reason"> · {{ localizedReason(weight.processing_reason) }}</span></li></ul>
 </section>
 <form class="browse-filters history-filters" @submit.prevent="search"><el-select v-for="[key,label] in filterFields" :key="key" v-model="filters[key]" @change="search" :aria-label="'转换'+label" :placeholder="'全部'+label"><el-option :label="'全部'+label" value=""/><el-option v-for="value in filterValues(key)" :key="value" :label="filterLabel(key,value)" :value="value"/></el-select><el-input v-model="filters.created_from" type="date" aria-label="转换开始日期" @change="search"/><el-input v-model="filters.created_to" type="date" aria-label="转换结束日期" @change="search"/><el-button native-type="submit" class="workspace-action-secondary" :loading="reads.busy.history">查询记录</el-button><el-button class="workspace-action-ghost" :icon="Refresh" :loading="reads.busy.history" @click="load(true);loadTrainingTotals()">刷新</el-button><el-button class="workspace-action-ghost" :disabled="reads.busy.history" @click="resetFilters">清空筛选</el-button></form>
 <el-alert v-if="reads.errors.history" :title="reads.errors.history" type="error" :closable="false"/><p v-if="reads.errors.history&&history" class="evidence-note">以下为上次成功读取的快照，不能作为最新状态，请重试刷新。</p><p v-else-if="reads.cached.history&&history" class="evidence-note" role="status">正在更新转换记录 · 显示上次读取结果</p><el-alert v-if="history?.complete===false" title="历史投影不完整，部分任务状态或记录未能核验。" type="warning" :closable="false"/>
 <section class="browse-panel" aria-label="版本转换记录列表" :aria-busy="reads.busy.history"><el-skeleton v-if="reads.busy.history&&!history" :rows="8" animated/><el-table v-else-if="history" :data="history.items" max-height="620" row-key="id" empty-text="当前条件下没有转换记录">
  <el-table-column label="厂商 / 目标芯片" min-width="145"><template #default="{row}">{{ row.target_name||row.target||'未记录' }}<small class="browse-secondary">{{ shownValue(row.params?.chip||row.params?.soc_version) }}</small></template></el-table-column>
  <el-table-column label="执行状态" min-width="128"><template #default="{row}"><el-tag :type="statusTone(row.status)" effect="plain" :title="row.status||'状态未提供'">{{ stateLabel(row.status) }}</el-tag><small class="browse-secondary"><span :title="row.stage||'阶段未提供'">{{ stageLabel(row.stage) }}</span></small></template></el-table-column>
  <el-table-column label="精度 / 输入尺寸" min-width="125"><template #default="{row}">{{ shownValue(row.params?.precision) }}<small class="browse-secondary">{{ shownValue(row.params?.imgsz||row.params?.image_size||row.params?.input_size) }}</small></template></el-table-column>
  <el-table-column label="执行参数" min-width="150"><template #default="{row}">{{ shownValue(row.params?.csc) }}<small class="browse-secondary">SDK {{ shownValue(row.params?.sdk_version) }}</small></template></el-table-column>
  <el-table-column label="资源 / 进度" min-width="145"><template #default="{row}">{{ row.resource_name||row.worker_id||'未记录' }}<small class="browse-secondary">{{ shownValue(row.progress) }}{{ typeof row.progress==='number'?'%':'' }}</small></template></el-table-column>
  <el-table-column label="执行耗时" min-width="105"><template #default="{row}">{{ elapsedLabel(row) }}</template></el-table-column>
  <el-table-column label="创建时间" min-width="155"><template #default="{row}">{{ row.created_at||'未记录' }}<small class="browse-secondary">完成 {{ row.finished_at||'未记录' }}</small></template></el-table-column>
   <el-table-column label="操作" width="132" align="right" header-align="right"><template #default="{row}"><div class="conversion-row-actions"><el-button class="workspace-action-soft" :aria-label="`查看转换${row.id}详情`" @click="openDetail(row)">详情</el-button><OverflowActionMenu :label="`更多操作：${row.id}`"><el-dropdown-item @click="openDetail(row)">查看详情</el-dropdown-item><el-dropdown-item v-if="props.context.openConversionLog" @click="openLog(row)">任务日志</el-dropdown-item></OverflowActionMenu></div></template></el-table-column>
 </el-table><footer v-if="history" class="preview-pagination"><span>共 {{ history.total }} 条 · 当前版本范围</span><el-pagination layout="prev, pager, next" :pager-count="5" :page-size="20" :total="history.total" :current-page="history.page" @current-change="changePage"/></footer></section></template>
 <el-dialog :model-value="!!record" title="转换任务诊断与证据" width="min(760px,calc(100vw - 48px))" align-center append-to-body class="conversion-record-dialog" @close="close"><div v-if="record" class="evidence-details">
  <section class="conversion-evidence-overview">
   <h3>{{record.target_name||record.target||'转换记录'}}</h3>
   <dl class="workspace-inline-facts conversion-evidence-facts">
    <div><dt>来源模型</dt><dd>{{record.source_name||'未提供'}}</dd></div>
    <div><dt>执行状态</dt><dd :title="record.status">{{stateLabel(record.status)}}</dd></div>
    <div><dt>进度</dt><dd>{{record.progress==null?'未提供':record.progress+'%'}}</dd></div>
   </dl>
  </section>
  <h3>验证与交付</h3>
  <ReadOnlyFacts :fields="[['产物完整性状态',stateLabel(record.validation_status)],['数值一致性状态',stateLabel(record.numeric_status)],['目标硬件验证',evidence(record.hardware_verified)],['发布状态',stateLabel(record.publication_status)]]"/>
  <details><summary>原始状态证据</summary><ReadOnlyFacts :fields="[['转换执行状态',record.status],['转换阶段状态',record.conversion_status],['产物完整性状态',record.validation_status],['数值一致性状态',record.numeric_status],['Runtime 验证字段',evidence(record.runtime_verified)],['发布状态',record.publication_status]]"/></details>
  <details><summary>任务身份</summary><ReadOnlyFacts :fields="[['转换记录 ID',record.id],['Durable Task ID',record.task_id],['算法 ID',selection?.algorithmId],['版本 ID',selection?.versionId]]"/></details>
  <details @toggle="copied=''"><summary>源模型身份与摘要</summary><ReadOnlyFacts :fields="[['源模型引用',record.source_identity?.source_id],['源算法 ID',record.source_identity?.algorithm_id],['源版本 ID',record.source_identity?.version_id],['版本产物 ID',record.source_identity?.artifact_id],['SHA256',record.source_identity?.sha256]]"/>
   <el-button v-if="record.source_identity?.sha256" link @click="copySourceDigest">复制 SHA256</el-button><span v-if="copied" role="status">{{copied}}</span>
  </details>
  <h3>实际转换参数</h3><ReadOnlyFacts :fields="Object.entries(record.params||{})"/><details><summary>原请求参数</summary><ReadOnlyFacts :fields="Object.entries(record.requested_params||{})"/></details>
  <h3>执行信息</h3><ReadOnlyFacts :fields="[['任务状态',record.task_status],['Durable 状态',record.durable_status],['当前阶段',record.stage],['进度',record.progress],['执行资源',record.resource_name],['Worker',record.worker_id],['创建',record.created_at],['开始',record.started_at],['完成',record.finished_at]]"/><ReadOnlyFacts :fields="Object.entries(record.execution_evidence||{})"/>
  <h3>输出产物</h3><p v-if="!record.outputs?.length" class="evidence-note">没有提供产物证据，不能据此生成下载链接。</p><article v-for="(output,index) in record.outputs||[]" :key="index" class="artifact-evidence"><strong>{{ output.file_name||'文件名未提供' }}</strong><ReadOnlyFacts :fields="[['文件存在',output.exists===true?'文件存在（不代表完整性通过）':output.exists===false?'文件不存在':'未核验'],['SHA256',output.sha256],['大小（MB）',output.size_mb],['大小（字节）',output.size_bytes],['完整性记录',output.validation_status]]"/></article><p v-if="record.outputs_truncated">仅展示前20个输出，完整记录请使用原管理入口。</p>
  <h3>诊断</h3><ReadOnlyFacts :fields="[['错误代码',record.error_code],['错误',record.error],['消息',record.message],['建议',record.solution],['等待原因',record.resource_wait_reason]]"/><ReadOnlyFacts :fields="Object.entries(record.hardware_verification||{})"/>
 </div><template #footer><el-button @click="close">返回当前记录列表</el-button><el-button v-if="record&&context.openConversionDetail" type="primary" @click="openNativeDetail">转换任务详情</el-button><el-button v-if="record&&!context.openConversionDetail" tag="a" type="primary" :href="nativeDetailHref(record.id)">原生转换任务详情</el-button><el-button v-if="record&&context.openConversionLog" @click="log">任务日志</el-button><el-button v-if="!shellHeading" @click="manage">完整操作与验证</el-button></template></el-dialog>
</section></template>

<style scoped>
.conversion-evidence-overview{border:1px solid var(--ui-border);border-radius:var(--ui-radius-panel);padding:14px}
.conversion-evidence-overview h3{margin:0 0 8px}
.conversion-evidence-facts{display:flex;flex-wrap:wrap;gap:8px 16px;margin:0}
.conversion-evidence-facts>div{display:flex;gap:6px}
.conversion-evidence-facts dd{margin:0}
.evidence-details summary{cursor:pointer;color:var(--ui-text-secondary)}
.history-ellipsis{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.conversion-row-actions{display:flex;align-items:center;justify-content:flex-end;gap:4px;min-width:0}
.conversion-row-actions :deep(.el-button){margin:0;padding-inline:8px}
.conversion-row-actions :deep(.el-dropdown){flex:none}
.conversion-version-overview{margin:0 0 14px;padding:14px 16px;border:1px solid var(--ui-border);border-radius:var(--ui-radius-panel);background:var(--ui-surface)}
.conversion-version-overview header{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:12px 16px}
.conversion-version-overview header div{display:grid;gap:4px;min-width:0}
.conversion-version-overview header span,.conversion-version-overview p{color:var(--ui-text-secondary);font-size:12px}
.conversion-version-overview strong{overflow-wrap:anywhere;font-size:14px}
.conversion-version-overview p{margin:12px 0 0;overflow-wrap:anywhere}
.conversion-version-overview h3{margin:0;font-size:14px}
.conversion-version-overview .training-totals-scope{margin:4px 0 12px}
</style>
