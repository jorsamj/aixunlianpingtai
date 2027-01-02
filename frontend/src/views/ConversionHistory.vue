<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,onMounted,reactive,ref,watch} from 'vue';
import {Refresh} from '@element-plus/icons-vue';
import type {BrowseContext,ConversionPage,ConversionRecord,AlgorithmTrainingTotals} from '../types/model-browse';
import type {SophonNumericDifference} from '../types/conversion-job';
import {browseError,modelBrowseApi,shownValue} from '../api/model-browse';
import {useReadScope} from '../composables/useReadScope';
import {useVisibleRefresh} from '../composables/useVisibleRefresh';
import {refreshReadSnapshot,type ReadSnapshot} from '../app/workspace-read-cache';
import {request} from '../app/http';
import {confirmSophonRiskContinuation,previewSophonRiskContinuation} from '../api/sophon-risk-continuation';
import {localizedReason} from '../app/verification-reasons';
import {createAsyncView} from '../app/async-view';
import PageHeader from '../components/PageHeader.vue';
import ReadOnlyFacts from '../components/ReadOnlyFacts.vue';
import OverflowActionMenu from '../components/OverflowActionMenu.vue';
import {nativeWorkspaceHref} from './native-workspace';
const ConversionDetailPanel=createAsyncView(()=>import('../app/ConversionDetailPanel.vue'),'转换任务详情');
const props=defineProps<{context:BrowseContext;shellHeading?:boolean;inlineDetail?:boolean;selectedJobId?:string;selectedDetailTab?:string}>();
const api=modelBrowseApi(props.context),reads=useReadScope(props.context);
const selection=props.context.memory.selection;
const inline=computed(()=>props.inlineDetail===true);
const activeJobId=computed(()=>inline.value?(props.selectedJobId||''):'');
const detailTab=computed(()=>props.selectedDetailTab||'');
const filters=reactive<Record<string,string|number>>({page:1,status:'',target:'',chip:'',precision:'',csc:'',created_from:'',created_to:'',...props.context.memory.history});
const history=ref<ConversionPage|null>(null),record=ref<ConversionRecord|null>(null);
const trainingTotals=ref<AlgorithmTrainingTotals|null>(null);
const pollError=ref('');
const root=ref<HTMLElement|null>(null);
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
function importPageTo(page:number){if(page<1)return;importPage.value=page;void load(true);}
function log(){const id=record.value?.id;if(!id)return;close();props.context.openConversionLog?.(id)}
function openNativeDetail(){const id=record.value?.id;if(!id)return;close();props.context.openConversionDetail?.(id)}
function openDetail(row:ConversionRecord,options?:{qualityOpen?:boolean}){
 if(inline.value){props.context.openConversionDetail?.(row.id,options);return}
 if(props.context.openConversionDetail){props.context.openConversionDetail(row.id,options);return}
 record.value=row;
}
const qualityOpen=reactive({jobId:'',token:0});
function qualityRequestFor(jobId:string){return qualityOpen.jobId===jobId?qualityOpen.token:0}
function openQualityFromRow(row:ConversionRecord){
 const quality=row.sophon_quality_continuation;
 if(!quality?.available||quality.existing_job_id)return;
 if(!inline.value){
  openDetail(row,{qualityOpen:true});
  return;
 }
 if(!isExpanded(row.id))openDetail(row);
 qualityOpen.jobId=row.id;
 qualityOpen.token++;
}
const riskRow=ref<ConversionRecord|null>(null);
const riskAcknowledged=ref(false),riskBusy=ref(false),riskError=ref('');
const riskPreviewLoading=ref(false),riskPreviewToken=ref(0);
const riskReconcileBusy=ref(''),riskActionMessage=ref('');
const riskIdentity=reactive({projectId:'',jobId:'',attempt:0,artifactSha256:''});
const riskStatusLabels:Record<string,string>={eligible:'可确认风险并继续',confirmed:'风险已确认',
 archive_failed:'归档失败',registration_failed:'登记失败',send_sent:'已发送新畅联',
 send_blocked:'发送受阻（已保留登记与下载）',send_failed:'发送失败（已保留登记与下载）',
 send_unknown:'发送结果未知（未重复发送，已保留登记与下载）',send_sending:'发送中',
 send_not_started:'待发送'};
function riskStatusSummary(row:ConversionRecord){
 const risk=row.sophon_risk_continuation;
 if(!risk)return '';
 if(risk.confirmation){
  const label=riskStatusLabels[String(risk.status||'')]||riskStatusLabels[String(risk.send?.status||'')]||'风险已确认';
  return risk.download?.status==='available'?`${label} · 产物可下载`:label;
 }
 if(risk.available)return '存在未确认的算能输出归属风险';
 return '';
}
async function openRiskFromRow(row:ConversionRecord){
 const risk=row.sophon_risk_continuation;
 if(!risk?.available)return;
 const projectId=props.context.projectId,jobId=row.id,token=++riskPreviewToken.value;
 riskIdentity.projectId=projectId;riskIdentity.jobId=jobId;
 riskIdentity.attempt=Number(risk.attempt||0);
 riskIdentity.artifactSha256=String(risk.artifact?.sha256||'');
 riskAcknowledged.value=false;riskError.value='';riskPreviewLoading.value=true;riskRow.value=row;
 try{
  const preview=await previewSophonRiskContinuation(projectId,jobId,props.context.signal);
  if(token!==riskPreviewToken.value||props.context.projectId!==projectId||riskIdentity.jobId!==jobId)return;
  riskRow.value={...row,sophon_risk_continuation:preview};
  riskIdentity.attempt=Number(preview.attempt||riskIdentity.attempt||0);
  riskIdentity.artifactSha256=String(preview.artifact?.sha256||riskIdentity.artifactSha256||'');
 }catch(error){
  if(token===riskPreviewToken.value&&props.context.projectId===projectId)riskError.value=browseError(error);
 }finally{if(token===riskPreviewToken.value)riskPreviewLoading.value=false}
}
function closeRisk(){
 if(riskBusy.value)return;
 riskPreviewToken.value++;
 riskRow.value=null;riskAcknowledged.value=false;riskError.value='';riskPreviewLoading.value=false;
}
async function reconcileRiskFromRow(row:ConversionRecord){
 const risk=row.sophon_risk_continuation;
 if(!risk||!['sending','unknown'].includes(String(risk.send?.status||'')))return;
 if(riskReconcileBusy.value)return;
 const projectId=props.context.projectId;
 riskReconcileBusy.value=row.id;riskActionMessage.value='';
 try{
  const result=await confirmSophonRiskContinuation(projectId,row.id,{
   acknowledged:true,expected_attempt:Number(risk.attempt||0)||undefined,
   artifact_sha256:String(risk.artifact?.sha256||'')||undefined,
  },props.context.signal);
  if(props.context.projectId!==projectId)return;
  await load(true);
  riskActionMessage.value=result?.send?.status==='sent'?'原权重已只读核对并更新为已发送。':'原权重仍在核对中，保持待核验，未重复发送。';
 }catch(error){
  if(props.context.projectId===projectId)riskActionMessage.value=browseError(error);
 }finally{if(riskReconcileBusy.value===row.id)riskReconcileBusy.value=''}
}
async function submitRiskContinuation(){
 const row=riskRow.value;if(!row||!row.sophon_risk_continuation?.available||riskPreviewLoading.value||!riskAcknowledged.value||riskBusy.value)return;
 const projectId=riskIdentity.projectId,jobId=riskIdentity.jobId;
 if(projectId!==props.context.projectId){riskError.value='项目已切换，请重新打开当前项目的转换记录。';return;}
 riskBusy.value=true;riskError.value='';
 try{
  const result=await confirmSophonRiskContinuation(projectId,jobId,{
   acknowledged:true,expected_attempt:riskIdentity.attempt||undefined,
   artifact_sha256:riskIdentity.artifactSha256||undefined,
  },props.context.signal);
  if(riskIdentity.projectId!==props.context.projectId||riskIdentity.jobId!==jobId)return;
  if(result?.confirmation?.confirmation_id){
   riskRow.value=null;riskAcknowledged.value=false;
   await load(true);
  }else if(result?.confirmation===null&&result?.status==='archive_failed'){
   const current=history.value?.items.find(item=>item.id===jobId);
   if(current)current.sophon_risk_continuation=result;
   else await load(true);
  }
 }catch(error){
  if(riskIdentity.projectId===props.context.projectId)riskError.value=browseError(error);
 }finally{riskBusy.value=false}
}
function openLog(row:ConversionRecord){const id=row.id;if(!id||!props.context.openConversionLog)return;props.context.openConversionLog(id)}
function closeInline(){if(!inline.value)return;props.context.closeConversionDetail?.()}
function onDetailTabChange(tab:string){if(inline.value)props.context.setConversionDetailTab?.(tab)}
function isExpanded(id:string){return inline.value&&activeJobId.value===id}
function onRowAction(row:ConversionRecord){
 if(!inline.value){openDetail(row);return}
 if(isExpanded(row.id)){closeInline();return}
 openDetail(row);
}
function rowClassName({row}:{row:ConversionRecord}){return activeJobId.value===row.id?'is-conversion-selected':''}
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
let requestedWeights='';
function syncWeightIssues(url:string,force=false){
 if(url===requestedWeights&&!force)return;
 requestedWeights=url;
 readWeightIssues(url);
}
function historySnapshot(showCached=true):ReadSnapshot{return {projectId:props.context.projectId,group:'conversion-history',
 identity:JSON.stringify([selection?.algorithmId||'',selection?.versionId||'',{...filters},importPage.value]),ttlMs:30_000,showCached};}
function historyFilters(force=false){return {...filters,import_page:importPage.value,import_page_size:20,...(force?{force:'true'}:{})};}
let historySeq=0,pollController:AbortController|null=null;
function abortPoll(){pollController?.abort();pollController=null}
function applyHistory(value:ConversionPage,force=false){
 history.value=value;
 pollError.value='';
 syncWeightIssues(weightIssuesUrl(value),force);
}
function load(force=false){
 if(!selection?.algorithmId||!selection.versionId)return;
 if(record.value)close();
 props.context.memory.history={...filters};
 abortPoll();
 const seq=++historySeq;
 pollError.value='';
 return reads.run('history',signal=>api.history(selection.algorithmId!,selection.versionId!,historyFilters(force),signal),
  value=>{if(seq===historySeq)applyHistory(value,force)},historySnapshot(!force));
}
async function silentPoll(){
 if(!selection?.algorithmId||!selection.versionId||reads.busy.history||pollController)return;
 const algorithmId=selection.algorithmId,versionId=selection.versionId;
 const seq=historySeq,snapshot=historySnapshot(false);
 const controller=new AbortController();
 pollController=controller;
 const abort=()=>controller.abort();
 props.context.signal.addEventListener('abort',abort,{once:true});
 try{
  const value=await refreshReadSnapshot(snapshot,
   signal=>api.history(algorithmId,versionId,historyFilters(true),signal),controller.signal);
  if(controller.signal.aborted||props.context.signal.aborted||seq!==historySeq||historySnapshot(false).identity!==snapshot.identity)return;
  applyHistory(value);
 }catch(error){
  if(controller.signal.aborted||props.context.signal.aborted||seq!==historySeq)return;
  if(error instanceof DOMException&&error.name==='AbortError')return;
  pollError.value='转换记录自动刷新失败，当前显示上次可信结果。';
 }finally{
  if(pollController===controller)pollController=null;
  props.context.signal.removeEventListener('abort',abort);
 }
}
const ACTIVE_STATES=new Set(['queued','pending','waiting_resource','running','preparing','converting','recovering','submitted','waiting','starting','uploading','downloading','validating','stopping','cancel_requested']);
function activeRow(row:ConversionRecord){
 return [row.status,row.task_status].some(value=>ACTIVE_STATES.has(String(value||'').toLowerCase()));
}
const shouldPoll=computed(()=>!!selection?.versionId&&!!history.value?.items.some(activeRow));
useVisibleRefresh(()=>shouldPoll.value,()=>silentPoll(),3000);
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
  blocked_by_hardware:'硬件待验证',hardware_pending:'硬件待验证',blocked_by_environment:'环境不可用',
  candidate_ready:'候选已生成',candidate_unverified:'候选未完成验证',imported:'外部导入'};
const stateLabel=(value?:string)=>value?stateLabels[value.toLowerCase()]||'状态待核验':'未提供';
const warningCheckLabels:Record<string,string>={coordinates:'坐标误差',scores:'类别概率',thresholds:'检测阈值',nms:'NMS 比较',official_comparison:'官方输出对照'};
const warningCheckStatuses:Record<string,string>={passed:'已通过',failed:'未通过',not_run:'未执行'};
const warningSummary=(row:ConversionRecord)=>String(row.status||'').toLowerCase()==='candidate_ready'?'候选已生成 · 数值对照有差异':((row.sophon_quality_warning||row.numeric_quality_warning)?.summary||'数值对照有差异，转换继续');
function warningDiffFacts(diff:SophonNumericDifference):[string,unknown][]{
 const details=diff.details||{};
 const checks=Object.entries(diff.checks||{}).map(([key,value])=>`${warningCheckLabels[key]||key}：${warningCheckStatuses[value]||value}`).join('；')||'未提供';
 const thresholdState=(value:unknown)=>value===true?'已执行':value===false?'未执行（不能据此认定检测结果未变化）':'未提供';
 const compared=details.comparisons_executed;
 const comparisonState=details.comparison_status==='not_executed'||compared===0?'未执行（优化件结构/合同核验失败）':typeof compared==='number'?`已执行 ${compared} / ${typeof details.planned_sample_count==='number'?details.planned_sample_count:compared} 个样本`:'未提供';
 return [
  ['阶段',diff.stage||'未提供'],['样本',diff.sample_id||'未提供'],['输出张量',diff.output_name||'未提供'],
  ['差异指标',diff.metric||'未提供'],['实际误差',diff.actual??'未提供'],['对照参考阈值',diff.reference_threshold??'未提供'],
  ['对照样本',comparisonState],
  ['阈值比较',thresholdState(details.thresholds_checked)],['NMS 比较',thresholdState(details.nms_checked)],
  ['检查状态',checks],['差异结果','未通过（有差异）'],
 ];
}
const warningUnexecuted=(row:ConversionRecord)=>{const names=(row.sophon_quality_warning||row.numeric_quality_warning)?.unexecuted_checks||[];return names.length?names.map(name=>warningCheckLabels[name]||name).join('、'):'无（其余可执行检查已执行）'};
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
 if(['blocked_by_hardware','hardware_pending','waiting_resource','candidate_ready'].includes(code))return 'warning';
 if(['failed','blocked_by_environment'].includes(code))return 'danger';
 return 'info';
}
function rowProgress(row:ConversionRecord){
 return typeof row.progress==='number'&&Number.isFinite(row.progress)?Math.max(0,Math.min(100,row.progress)):null;
}
function progressText(row:ConversionRecord){const value=rowProgress(row);return value===null?'未提供':`${value}%`}
function shownRowProgress(row:ConversionRecord){return rowProgress(row)??0}
const linkedOutside=computed(()=>inline.value&&!!activeJobId.value&&
 (history.value?!history.value.items.some(row=>row.id===activeJobId.value):!!reads.errors.history));
function visibleElement(el:Element){
 const element=el as HTMLElement,style=getComputedStyle(element);
 return element.getClientRects().length>0&&style.display!=='none'&&style.visibility!=='hidden';
}
function focusRowTrigger(id:string){
 if(!id)return;
 nextTick(()=>{
  if([...document.querySelectorAll('.el-overlay')].filter(visibleElement).length>1)return;
  const target=[...(root.value?.querySelectorAll<HTMLElement>('[data-conversion-trigger]')||[])]
   .find(element=>element.dataset.conversionTrigger===id);
  if(target?.isConnected)target.focus({preventScroll:true});
 });
}
function onDocumentKeydown(event:KeyboardEvent){
 if(event.key!=='Escape'||!inline.value||!activeJobId.value||event.defaultPrevented)return;
 if([...document.querySelectorAll('.el-popper')].some(visibleElement))return;
 if([...document.querySelectorAll('.el-overlay')].filter(visibleElement).length>1)return;
 event.preventDefault();
 event.stopPropagation();
 closeInline();
}
watch(()=>props.selectedJobId,(next,previous)=>{
 if(inline.value&&previous&&!next)focusRowTrigger(previous);
});
const copied=ref('');
async function copySourceDigest(){
 const digest=record.value?.source_identity?.sha256;
 if(typeof digest!=='string'||!digest)return;
 try{await navigator.clipboard.writeText(digest);copied.value='已复制 SHA256'}
 catch{copied.value='复制失败，可从完整摘要中选取'}
}
onMounted(()=>{document.addEventListener('keydown',onDocumentKeydown);void load();loadTrainingTotals()});
onBeforeUnmount(()=>{document.removeEventListener('keydown',onDocumentKeydown);abortPoll()});
</script>
<template><section ref="root" class="catalog-preview conversion-history" aria-label="版本转换历史与诊断只读中心">
 <PageHeader v-if="!shellHeading" title="转换记录与诊断" eyebrow="模型管理 / 版本转换历史" description="只读取选中版本的转换记录与已有证据。" badge="只读历史" @back="context.returnToManagement"/>
 <div class="browse-context conversion-record-head">
  <div class="conversion-record-identity"><strong>{{ selection?.algorithmName||selection?.algorithmId||'尚未选择算法' }}</strong><span>{{ selection?.versionName||selection?.versionId||'尚未选择版本' }}</span></div>
  <div class="preview-actions"><el-button v-if="!shellHeading" @click="context.returnToAssets">返回版本浏览</el-button><el-button v-if="selection?.versionId&&context.openConversionCreate" type="primary" @click="context.openConversionCreate(selection)">新建转换</el-button><el-button v-if="!shellHeading&&selection?.versionId" @click="context.openLegacy(selection)">完整版本转换与验证</el-button></div>
 </div>
 <el-empty v-if="!selection?.versionId" description="尚未选择版本，请从模型资产页进入"/>
 <template v-else>
  <details v-if="history" class="conversion-training-overview">
   <summary><span>训练概况</span><small>当前版本继承链与整个算法累计训练</small></summary>
   <div class="conversion-overview-body">
    <section class="conversion-version-overview" aria-label="版本训练概况"><header><div><span>算法</span><strong>{{ selection?.algorithmName||selection?.algorithmId||'未记录' }}</strong></div><div><span>当前版本</span><strong>{{ history.version.version_name||selection?.versionName||history.version.version_no||history.version.id||'未记录' }}</strong></div><div><span>累计训练次数</span><strong>{{ shownLineageFact('successful_training_count') }}</strong></div><div><span>累计训练轮次</span><strong>{{ shownLineageFact('total_epochs') }}</strong></div><div><span>训练素材</span><strong>{{ shownLineageFact('training_material_count') }}</strong></div><div><span>去重素材</span><strong>{{ shownLineageFact('unique_training_material_count') }}</strong></div><div><span>训练时长</span><strong>{{ shownLineageFact('training_time_seconds') }}</strong></div><div><span>输入尺寸</span><strong>{{ shownFact('imgsz','image_size','input_size') }}</strong></div></header><p>统计范围 · 当前版本继承链；未记录证据显示为「未记录」。</p><p>当前版本训练参数：{{ Object.entries(history.version.training_parameters||{}).map(([key,value])=>`${key}=${Array.isArray(value)?value.join(', '):String(value)}`).join(' · ')||'未记录' }}</p><p class="evidence-note">项目 {{ context.projectId }} · 算法 ID {{ selection?.algorithmId||'未记录' }} · 版本 ID {{ selection?.versionId||'未记录' }}</p></section>
    <section class="conversion-version-overview" aria-label="整个算法累计训练" :aria-busy="!!reads.busy.trainingTotals">
     <h3>整个算法累计训练</h3>
     <p class="training-totals-scope">成功训练任务按任务 ID 统计，失败任务不计入；素材仅计 Train，去重按素材 ID；证据不完整时对应累计显示「未记录」。</p>
     <el-skeleton v-if="reads.busy.trainingTotals&&!trainingTotals" :rows="1" animated/>
     <header v-else>
      <div v-for="[key,label,unit] in trainingFields" :key="key">
       <span>{{label}}</span><strong>{{showTrainingTotal(key,unit)}}</strong>
      </div>
     </header>
     <p v-if="reads.errors.trainingTotals" role="alert">{{trainingTotals?'累计统计刷新失败，当前显示上次结果。':'累计统计读取失败。'}} <el-button size="small" @click="loadTrainingTotals">重试</el-button></p>
    </section>
   </div>
  </details>
  <details v-if="history?.external_imports&&(history.external_imports.items.length||history.external_imports.error||history.external_imports.filtered_out_by_status)" class="conversion-imports">
   <summary><span>新畅联导入产物</span><small>共 {{ history.external_imports.total??0 }} 条</small></summary>
   <p v-if="history.external_imports.error" class="evidence-note">导入记录查询失败：{{ history.external_imports.error }} <el-button size="small" @click="load(true)">重试</el-button></p><p v-else-if="history.external_imports.filtered_out_by_status" class="evidence-note">按本地转换状态「{{ history.external_imports.filtered_out_by_status }}」筛选时不显示导入产物；导入记录不是本地转换任务。</p><p v-else class="evidence-note">共 {{ history.external_imports.total }} 条，本页 {{ history.external_imports.items.length }} 条。</p><p class="evidence-note">来源为新畅联历史版本，仅表示文件已导入与归档状态，不代表本平台转换成功或硬件验证。</p><div class="table-wrap"><table class="table"><thead><tr><th>来源</th><th>目标</th><th>芯片</th><th>文件</th><th>SHA256</th><th>可用</th><th>外部版本 / Weight</th><th>外部时间</th></tr></thead><tbody><tr v-for="item in history.external_imports.items" :key="item.id+':'+(item.weight_binding_id||'')"><td><el-tag effect="plain">{{ item.source==='changlian_import'?'新畅联导入':item.source }}</el-tag></td><td>{{ item.format||'—' }} / {{ item.target||'—' }}</td><td>{{ item.chip_code||'—' }}</td><td>{{ item.file_name||item.id }} · {{item.size_bytes ?? '未知'}} 字节</td><td>{{ (item.sha256||'').slice(0,12)||'—' }}</td><td><el-tag :type="item.available?'success':'info'" effect="plain">{{ item.available?'当前可用':item.current_status==='HISTORICAL'?'历史归档':item.current_status==='CONTENT_UNVERIFIED'?'当前摘要未验证':(item.storage_status||'不可用') }}</el-tag><small v-if="item.storage_error"> · {{item.storage_error}}</small></td><td>{{ item.external_version_id||'—' }} / {{item.external_weight_id||'—' }}</td><td>{{ item.external_updated_at||item.external_created_at||'—' }}</td></tr></tbody></table></div><div v-if="(history.external_imports.total||0)>(history.external_imports.page_size||20)" class="preview-actions"><el-button size="small" :disabled="(history.external_imports.page||1)<=1" @click="importPageTo((history.external_imports.page||1)-1)">上一页</el-button><span>第 {{ history.external_imports.page||1 }} / {{ Math.max(1, Math.ceil((history.external_imports.total||0)/(history.external_imports.page_size||20))) }} 页</span><el-button size="small" :disabled="!history.external_imports.has_more" @click="importPageTo((history.external_imports.page||1)+1)">下一页</el-button></div>
  </details>
  <section v-if="weightIssues.length||reads.errors.externalWeights" class="evidence-note conversion-weights">
   <h3>外部权重处理状态</h3>
   <p v-if="reads.errors.externalWeights" role="alert">{{ reads.errors.externalWeights }}</p>
   <ul v-else><li v-for="weight in weightIssues" :key="weight.weight_id">{{ weight.file_name||weight.weight_id }} · {{ weight.processing_label||'状态未知' }} <span v-if="weight.processing_reason"> · {{ localizedReason(weight.processing_reason) }}</span></li></ul>
  </section>
  <form class="browse-filters history-filters" @submit.prevent="search">
   <div class="history-filter-fields"><el-select v-for="[key,label] in filterFields" :key="key" v-model="filters[key]" @change="search" :aria-label="'转换'+label" :placeholder="'全部'+label"><el-option :label="'全部'+label" value=""/><el-option v-for="value in filterValues(key)" :key="value" :label="filterLabel(key,value)" :value="value"/></el-select><div class="history-filter-dates" role="group" aria-label="转换日期范围"><el-input v-model="filters.created_from" type="date" aria-label="转换开始日期" @change="search"/><el-input v-model="filters.created_to" type="date" aria-label="转换结束日期" @change="search"/></div></div>
   <div class="history-filter-actions"><el-button native-type="submit" class="workspace-action-secondary" :loading="reads.busy.history">查询记录</el-button><el-button class="workspace-action-ghost" :icon="Refresh" :loading="reads.busy.history" @click="load(true);loadTrainingTotals()">刷新</el-button><el-button class="workspace-action-ghost" :disabled="reads.busy.history" @click="resetFilters">清空筛选</el-button></div>
  </form>
  <el-alert v-if="riskActionMessage" :title="riskActionMessage" type="info" :closable="false" data-risk-reconcile-message/>
  <el-alert v-if="reads.errors.history" :title="reads.errors.history" type="error" :closable="false"/><p v-if="reads.errors.history&&history" class="evidence-note">以下为上次成功读取的快照，不能作为最新状态，请重试刷新。</p><p v-else-if="pollError" class="evidence-note" role="status">{{pollError}} <el-button size="small" @click="load(true)">重试刷新</el-button></p><p v-else-if="reads.cached.history&&history" class="evidence-note" role="status">正在更新转换记录 · 显示上次读取结果</p><el-alert v-if="history?.complete===false" title="历史投影不完整，部分任务状态或记录未能核验。" type="warning" :closable="false"/>
  <section class="browse-panel" aria-label="版本转换记录列表" :aria-busy="reads.busy.history"><el-skeleton v-if="reads.busy.history&&!history" :rows="8" animated/>
   <template v-else-if="history">
    <section v-if="linkedOutside" class="conversion-linked-task" aria-label="链接转换任务">
     <div class="conversion-linked-head"><span>链接任务 {{activeJobId}} 不在当前页，正在按当前项目和版本核对身份。</span><el-button size="small" @click="closeInline()">收起</el-button></div>
     <ConversionDetailPanel :key="'linked:'+activeJobId" :project-id="context.projectId" :job-id="activeJobId" embedded :initial-tab="detailTab" :quality-request="qualityRequestFor(activeJobId)" :expected-algorithm-id="selection?.algorithmId" :expected-version-id="selection?.versionId" @changed="load(true)" @tab-change="onDetailTabChange"/>
    </section>
    <el-table class="conversion-records-table" :data="history.items" row-key="id" :row-class-name="rowClassName" empty-text="当前条件下没有转换记录">
     <el-table-column label="目标 / 精度" min-width="155"><template #default="{row}">{{ row.target_name||row.target||'未记录' }}<small class="browse-secondary">{{ shownValue(row.params?.chip||row.params?.soc_version) }} · {{ shownValue(row.params?.precision) }}</small></template></el-table-column>
     <el-table-column label="执行状态" min-width="140"><template #default="{row}"><el-tag :type="statusTone(row.status)" effect="plain" :title="row.status||'状态未提供'">{{ stateLabel(row.status) }}</el-tag><small class="browse-secondary"><span :title="row.stage||'阶段未提供'">{{ stageLabel(row.stage) }}</span></small><button v-if="row.sophon_quality_warning||row.numeric_quality_warning||row.status==='candidate_ready'" type="button" class="conversion-row-issue conversion-row-warning" @click="openDetail(row)"><span>{{ warningSummary(row) }}</span><span class="conversion-issue-more">查看</span></button><button v-if="row.sophon_risk_continuation?.confirmation" type="button" class="conversion-row-issue conversion-row-risk" @click="openDetail(row)"><span>{{ riskStatusSummary(row) }}</span><span class="conversion-issue-more">查看</span></button><button v-if="row.error" type="button" class="conversion-row-issue conversion-row-error" :aria-label="`查看错误详情：${row.error}`" @click="openDetail(row)"><span>{{ row.error }}</span><span class="conversion-issue-more">查看</span></button></template></el-table-column>
     <el-table-column label="进度" min-width="150"><template #default="{row}"><div v-if="rowProgress(row)!==null" class="conversion-progress-cell"><el-progress :percentage="shownRowProgress(row)" :stroke-width="6" :show-text="false" aria-label="转换进度"/><span>{{ progressText(row) }}</span></div><span v-else class="evidence-note conversion-progress-missing" title="服务端未提供进度">未提供</span></template></el-table-column>
     <el-table-column label="执行耗时 / 资源" min-width="140"><template #default="{row}">{{ elapsedLabel(row) }}<small class="browse-secondary history-ellipsis" :title="row.resource_name||row.worker_id||''">{{ row.resource_name||row.worker_id||'未记录' }}</small></template></el-table-column>
     <el-table-column label="操作" width="300" align="right" header-align="right"><template #default="{row}"><div class="conversion-row-actions"><el-button v-if="row.sophon_risk_continuation?.available" type="warning" plain :data-risk-trigger="row.id" @click="openRiskFromRow(row)">确认风险并继续</el-button><el-button v-if="['sending','unknown'].includes(String(row.sophon_risk_continuation?.send?.status||''))" class="workspace-action-soft" :loading="riskReconcileBusy===row.id" :data-risk-reconcile="row.id" @click="reconcileRiskFromRow(row)">核对发送结果</el-button><el-button v-if="row.sophon_risk_continuation?.download?.status==='available'&&row.sophon_risk_continuation?.download?.url" tag="a" class="workspace-action-soft" :href="row.sophon_risk_continuation.download.url" :data-risk-download="row.id">下载 BModel</el-button><el-button v-if="row.sophon_quality_continuation?.available&&!row.sophon_quality_continuation.existing_job_id" type="warning" plain :data-quality-trigger="row.id" @click="openQualityFromRow(row)">确认风险并继续</el-button><el-button class="workspace-action-soft" :data-conversion-trigger="row.id" :aria-label="`查看转换${row.id}详情`" :aria-expanded="inline?isExpanded(row.id):undefined" @click="onRowAction(row)">{{ inline&&isExpanded(row.id)?'收起':'详情' }}</el-button><OverflowActionMenu :label="`更多操作：${row.id}`"><el-dropdown-item v-if="props.context.openConversionLog" @click="openLog(row)">任务日志</el-dropdown-item></OverflowActionMenu></div></template></el-table-column>
    </el-table>
    <div v-if="inline&&activeJobId&&!linkedOutside" class="conversion-inline-wrap"><ConversionDetailPanel :key="'inline:'+activeJobId" :project-id="context.projectId" :job-id="activeJobId" embedded :initial-tab="detailTab" :quality-request="qualityRequestFor(activeJobId)" @changed="load(true)" @tab-change="onDetailTabChange"/></div>
    <footer class="preview-pagination"><span>共 {{ history.total }} 条 · 当前版本范围</span><el-pagination layout="prev, pager, next" :pager-count="5" :page-size="20" :total="history.total" :current-page="history.page" @current-change="changePage"/></footer>
   </template>
  </section>
 </template>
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
  <section v-if="record.sophon_quality_warning||record.numeric_quality_warning||record.sophon_candidate" class="conversion-warning-details" aria-label="数值对照质量告警">
   <h3>{{ warningSummary(record) }}</h3>
   <p v-if="String(record.status||'').toLowerCase()==='candidate_ready'" class="evidence-note">100% 仅表示本次转换执行结束；数值对照、真实图片诊断及目标板端验证仍未完成。</p>
   <p class="evidence-note">数值验证保持未通过（有差异）；编译、产物完整性、数值验证与硬件验证状态独立展示。</p>
   <ReadOnlyFacts :fields="[['候选终态',record.sophon_candidate?.terminal_status],['编译/转换',record.sophon_candidate?.compiler_status==='passed'?'已完成':'未提供'],['产物完整性',record.sophon_candidate?.artifact_integrity==='verified'?'已校验':'未验证'],['结构与芯片',record.sophon_candidate?.structure_status==='passed'?'已核验':'未核验'],['官方对照状态',(record.sophon_quality_warning||record.numeric_quality_warning)?.official?.transform_status],['官方容差',(record.sophon_quality_warning||record.numeric_quality_warning)?.official?.tolerance],['未执行验证',warningUnexecuted(record)],['未完成验证',(record.sophon_candidate?.unfinished_verifications||record.sophon_quality_warning?.unfinished_verifications||[]).join('；')||'真实图片诊断与目标板端推理未验证']]"/>
   <article v-for="(item,index) in record.sophon_quality_warning?.differences||record.sophon_candidate?.quality_warning?.differences||[]" :key="index" class="conversion-warning-row">
    <ReadOnlyFacts :fields="warningDiffFacts(item)" compact/>
    <p v-if="item.message" class="evidence-note">{{ item.message }}</p>
   </article>
  </section>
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
 <el-dialog :model-value="!!riskRow" title="确认算能输出归属风险并继续" width="min(760px,calc(100vw - 48px))" align-center append-to-body :close-on-click-modal="false" class="conversion-record-dialog" data-sophon-risk-dialog @close="closeRisk">
  <div v-if="riskRow&&riskRow.sophon_risk_continuation" class="evidence-details">
   <el-alert v-if="riskPreviewLoading" type="info" :closable="false" title="正在对当前记录执行完整证据核验（仅此定向请求会读取文件摘要）"/>
   <el-alert v-if="!riskPreviewLoading&&!riskRow.sophon_risk_continuation.available&&(riskRow.sophon_risk_continuation.reasons||[]).length" type="error" :closable="false" title="当前记录不满足确认资格" data-risk-reasons>
    <ul><li v-for="(reason,index) in riskRow.sophon_risk_continuation.reasons||[]" :key="index">{{ reason }}</li></ul>
   </el-alert>
   <el-alert type="warning" :closable="false" show-icon title="确认风险并继续不会重跑转换，也不代表验证通过">
    <p>本次确认仅授权复用原任务同一 attempt 的 BMODEL 与已留存证据，继续同 attempt 归档、正式登记、下载，并自动发送本次登记的单个 BModel 权重到新畅联。</p>
    <p>原任务失败终态、错误码、真实误差、参考阈值与未执行项保持原样；TPU IR 输出归属仍未确认，不启用权重、不发布整版本、不发送 ONNX 或其他精度/芯片/版本产物。</p>
   </el-alert>
   <dl class="workspace-inline-facts conversion-evidence-facts">
    <div><dt>原转换任务</dt><dd>{{riskIdentity.jobId}}</dd></div>
    <div><dt>同一 attempt</dt><dd>{{riskIdentity.attempt||riskRow.sophon_risk_continuation.attempt||'未提供'}}</dd></div>
    <div><dt>芯片 / 精度</dt><dd>{{riskRow.sophon_risk_continuation.chip||'未提供'}} / {{riskRow.sophon_risk_continuation.precision||'未提供'}}</dd></div>
    <div><dt>风险状态</dt><dd>TPU IR 输出归属未确认（{{riskRow.sophon_risk_continuation.risk?.tpu_ir_mapping||'UNCONFIRMED'}}）</dd></div>
    <div><dt>候选张量</dt><dd>{{(riskRow.sophon_risk_continuation.risk?.candidate_names||[]).join('、')||'未提供'}}</dd></div>
    <div><dt>BMODEL 产物</dt><dd>{{riskRow.sophon_risk_continuation.artifact?.name||'未提供'}} · {{String(riskRow.sophon_risk_continuation.artifact?.sha256||'').slice(0,16)||'未提供'}}</dd></div>
    <div><dt>标签顺序</dt><dd>{{(riskRow.sophon_risk_continuation.labels||[]).join('、')||'未提供'}}</dd></div>
   </dl>
   <h4>已记录的真实数值差异（未通过，不代表验证通过）</h4>
   <article v-for="(item,index) in riskRow.sophon_risk_continuation.risk?.differences||[]" :key="index" class="conversion-warning-row">
    <ReadOnlyFacts :fields="[['阶段',item.stage],['样本',item.sample_id],['输出张量',item.output_name],['差异指标',item.metric],['实际误差',item.actual],['对照参考阈值',item.reference_threshold],['结论','未通过（有差异）']]" compact/>
    <p v-if="item.message" class="evidence-note">{{ item.message }}</p>
   </article>
   <p v-if="!(riskRow.sophon_risk_continuation.risk?.differences||[]).length" class="evidence-note">未提供结构化差异记录；不会据此放行。</p>
   <h4>未执行检查与未完成验证</h4>
   <ul>
    <li v-for="(item,index) in riskRow.sophon_risk_continuation.risk?.not_executed||[]" :key="index">{{ item.stage||'阶段' }} · {{ item.check||'检查' }}：未执行（{{ item.reason||'未提供原因' }}）</li>
    <li v-for="(item,index) in riskRow.sophon_risk_continuation.risk?.unfinished_verifications||[]" :key="'u'+index">{{ item }}</li>
   </ul>
   <p class="evidence-note">最终 BModel 输出绑定、部署合同、芯片、精度、标签顺序、产物身份、同一 attempt 证据、项目权限与版本状态已由服务端独立核验；缺失或不符将被拒绝。</p>
   <el-checkbox v-model="riskAcknowledged" :disabled="riskPreviewLoading||!riskRow.sophon_risk_continuation.available" data-risk-ack>我已核对上述风险、真实数值差异与未执行检查，确认继续；不把本次确认视为验证通过或硬件验收。</el-checkbox>
   <el-alert v-if="riskError" type="error" :closable="false" :title="riskError" data-risk-error/>
  </div>
  <template #footer><el-button :disabled="riskBusy" @click="closeRisk">取消</el-button><el-button type="warning" :loading="riskBusy||riskPreviewLoading" :disabled="riskPreviewLoading||!riskRow?.sophon_risk_continuation?.available||!riskAcknowledged||riskBusy" data-risk-submit @click="submitRiskContinuation">确认风险并继续</el-button></template>
 </el-dialog>
</section></template>

<style scoped>
.conversion-history{min-width:0;overflow-wrap:anywhere}
.conversion-row-risk{color:var(--ui-text-secondary)}
[data-sophon-risk-dialog] h4{margin:12px 0 6px;font-size:13px}
[data-sophon-risk-dialog] ul{margin:0 0 10px;padding-left:18px;line-height:1.7}
[data-sophon-risk-dialog] .el-checkbox{margin-top:10px;height:auto;align-items:flex-start;white-space:normal;line-height:1.6}
.conversion-record-head{margin-bottom:10px;padding:10px 14px;gap:12px;align-items:center}
.conversion-record-identity{display:flex!important;flex-wrap:wrap;align-items:baseline;gap:4px 10px;min-width:0}
.conversion-record-identity strong{font-size:14px;overflow-wrap:anywhere}
.conversion-record-identity span{color:var(--ui-text-secondary);font-size:12px;overflow-wrap:anywhere}
.conversion-record-head .preview-actions{gap:8px;flex-wrap:wrap}
.conversion-training-overview{margin:0 0 10px;border:1px solid var(--ui-border);border-radius:var(--ui-radius-panel);background:var(--ui-surface)}
.conversion-training-overview>summary,.conversion-imports>summary{display:flex;align-items:center;gap:8px;padding:9px 12px;cursor:pointer;font-size:13px;font-weight:600;color:var(--ui-text);list-style:none}
.conversion-training-overview>summary::-webkit-details-marker,.conversion-imports>summary::-webkit-details-marker{display:none}
.conversion-training-overview>summary small,.conversion-imports>summary small{font-weight:400;color:var(--ui-text-secondary);font-size:12px}
.conversion-training-overview>summary::before,.conversion-imports>summary::before{content:'▸';color:var(--ui-text-secondary);font-size:11px}
.conversion-training-overview[open]>summary::before,.conversion-imports[open]>summary::before{content:'▾'}
.conversion-overview-body{padding:0 12px 10px}
.conversion-version-overview{margin:8px 0 0;padding:12px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-panel);background:var(--ui-field-bg)}
.conversion-version-overview header{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:10px 14px}
.conversion-version-overview header div{display:grid;gap:3px;min-width:0}
.conversion-version-overview header span,.conversion-version-overview p{color:var(--ui-text-secondary);font-size:12px}
.conversion-version-overview strong{overflow-wrap:anywhere;font-size:13px}
.conversion-version-overview p{margin:8px 0 0;overflow-wrap:anywhere;line-height:1.6}
.conversion-version-overview h3{margin:0;font-size:14px}
.conversion-version-overview .training-totals-scope{margin:4px 0 10px}
.conversion-imports{margin:0 0 10px;border:1px solid var(--ui-border);border-radius:var(--ui-radius-panel);background:var(--ui-surface)}
.conversion-imports>*:not(summary){margin-inline:12px}
.conversion-imports .table-wrap{overflow-x:auto;margin-bottom:10px}
.conversion-weights{margin:0 0 10px}
.history-filters{display:flex;flex-wrap:wrap;align-items:flex-end;gap:8px;padding:10px 12px;margin-bottom:10px;border-radius:var(--ui-radius-panel)}
.history-filter-fields{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:8px;flex:1 1 520px;min-width:0}
.history-filter-fields .el-input,.history-filter-fields .el-select{min-width:0;width:100%}
.history-filter-dates{display:flex;align-items:center;gap:8px;grid-column:1/-1;width:100%;max-width:420px;min-width:0}
.history-filter-dates .el-input{flex:1 1 0;min-width:0}
.history-filter-dates :deep(.el-input__wrapper){min-width:0;max-width:100%}
.history-filter-dates :deep(.el-input__inner){width:100%;min-width:0;box-sizing:border-box}
.history-filter-actions{display:flex;align-items:center;gap:6px;flex:0 0 auto;flex-wrap:nowrap}
.history-filter-actions .el-button{margin:0}
@media(max-width:760px){.history-filter-actions{flex-wrap:wrap}}
@media(max-width:700px){.history-filter-fields{grid-template-columns:repeat(auto-fit,minmax(108px,1fr))}}
.conversion-progress-cell{display:flex;align-items:center;gap:8px;min-width:0}
.conversion-progress-cell :deep(.el-progress){flex:1;min-width:40px}
.conversion-progress-cell span{flex:none;min-width:34px;text-align:right;font-size:12px;font-variant-numeric:tabular-nums;color:var(--ui-text)}
.conversion-progress-missing{margin:0}
.conversion-row-error{max-width:100%;color:var(--ui-danger,var(--el-color-danger))}
.conversion-row-warning{max-width:100%;color:var(--ui-warning-text,var(--ui-text-secondary))}
.conversion-records-table :deep(th.el-table__cell){padding:6px 0;background:var(--ui-field-bg);font-size:12px;color:var(--ui-text-secondary)}
.conversion-records-table :deep(td.el-table__cell){padding:8px 0;vertical-align:top}
.conversion-records-table :deep(.cell){line-height:1.45;padding:0 8px}
.conversion-row-issue{display:flex;align-items:center;gap:6px;width:100%;max-width:100%;margin:2px 0 0;padding:0;border:0;background:transparent;color:inherit;font:inherit;font-size:11.5px;text-align:left;cursor:pointer}
.conversion-row-issue>span:first-child{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.conversion-row-issue:hover>span:first-child{text-decoration:underline}
.conversion-row-issue:focus-visible{outline:2px solid var(--ui-focus);outline-offset:2px;border-radius:3px}
.conversion-issue-more{flex:none;color:var(--ui-text-secondary);text-decoration:underline}
.conversion-row-warning{color:var(--ui-warning-text,var(--ui-text-secondary))}
.conversion-row-error{color:var(--ui-danger,var(--el-color-danger))}
.conversion-history .browse-panel{padding:10px 12px}
.conversion-history .preview-pagination{margin-top:10px}
.conversion-history:has(.conversion-inline-wrap) .conversion-record-head{margin-bottom:8px}
.conversion-warning-details{margin:10px 0;padding:10px 12px;border:1px solid var(--ui-border);border-radius:var(--ui-radius-panel);background:var(--ui-surface);min-width:0;overflow-wrap:anywhere}
.conversion-warning-details h3{margin:0 0 6px}
.conversion-warning-row{margin-top:8px;padding:8px 10px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-panel);background:var(--ui-field-bg)}
.conversion-row-actions{display:flex;align-items:center;justify-content:flex-end;gap:4px;min-width:0}
.conversion-row-actions :deep(.el-button){margin:0;padding-inline:8px}
.conversion-row-actions :deep(.el-dropdown){flex:none}
:deep(.el-table__row.is-conversion-selected>td.el-table__cell){background:var(--ui-action-neutral-hover)}
.conversion-inline-wrap{min-width:0;width:100%;max-width:100%;margin-top:8px;overflow:hidden}
.conversion-linked-task{margin:0 0 10px;border:1px solid var(--ui-border);border-radius:var(--ui-radius-panel);background:var(--ui-field-bg);overflow:hidden}
.conversion-linked-head{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 12px;border-bottom:1px solid var(--ui-border-soft);font-size:12px;color:var(--ui-text-secondary)}
.conversion-evidence-overview{border:1px solid var(--ui-border);border-radius:var(--ui-radius-panel);padding:14px}
.conversion-evidence-overview h3{margin:0 0 8px}
.conversion-evidence-facts{display:flex;flex-wrap:wrap;gap:8px 16px;margin:0}
.conversion-evidence-facts>div{display:flex;gap:6px}
.conversion-evidence-facts dd{margin:0}
.evidence-details summary{cursor:pointer;color:var(--ui-text-secondary)}
.history-ellipsis{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:100%}
@media(max-width:760px){
 .conversion-record-head{align-items:flex-start;flex-direction:column}
 .conversion-row-actions{flex-wrap:wrap}
}
</style>
