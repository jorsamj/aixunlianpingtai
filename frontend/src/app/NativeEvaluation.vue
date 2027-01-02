<script setup lang="ts">
import {computed,nextTick,onMounted,onBeforeUnmount,ref} from 'vue';
import {useRoute} from 'vue-router';
import {trainingReaderApi,type EvaluationPage} from '../api/training-reader';
import {useReadScope} from '../composables/useReadScope';
import ReadOnlyFacts from '../components/ReadOnlyFacts.vue';
import NativeReportCharts from './NativeReportCharts.vue';
import EvaluationSamplePreview from './EvaluationSamplePreview.vue';
import EvaluationSampleReview from './EvaluationSampleReview.vue';
import TrainingIteration from './TrainingIteration.vue';
import ModelEvaluationWorkspace from '../components/ModelEvaluationWorkspace.vue';
import {request} from './http';
import {browseError} from '../api/model-browse';
const props=defineProps<{projectId:string;algorithmId:string;versionId:string;jobId:string}>();
const route=useRoute(),controller=new AbortController();onBeforeUnmount(()=>controller.abort());
const reads=useReadScope(controller),api=trainingReaderApi({projectId:props.projectId,get:request,memory:{}}),selection={jobId:props.jobId,algorithmId:props.algorithmId,versionId:props.versionId,returnPage:'assets' as const};
const tab=ref('classes'),summary=ref<EvaluationPage|null>(null),detail=ref<EvaluationPage|null>(null),offset=ref(0),classId=ref(''),issue=ref('fp'),sort=ref('severity'),versions=ref<{id:string;version_name?:string}[]>([]),versionPage=ref(1),versionTotal=ref(0),other=ref(''),comparison=ref<Record<string,unknown>|null>(null),comparisonOffset=ref(0),expanded=ref('');
// Independent evaluation is a separate surface: it never replaces the training
// Test report above, and it starts from the version this report belongs to.
const evaluationWorkspace=ref(false),iterationOpen=ref(false);
const records=(v:unknown):Record<string,unknown>[]=>Array.isArray(v)?v.filter(x=>x&&typeof x==='object'):[];
const facts=(v:unknown):[string,unknown][]=>v&&typeof v==='object'?Object.entries(v).filter(([,x])=>x===null||['string','number','boolean'].includes(typeof x)):[];
const tableRows=(v:unknown)=>v&&typeof v==='object'?Object.entries(v).map(([metric,data])=>({metric,...(data as Record<string,unknown>)})):[];
const names:Record<string,string>={precision:'Precision',recall:'Recall',f1:'F1',map50:'mAP50',map50_95:'mAP50-95',true_positive:'TP',false_positive:'FP',false_negative:'FN',class_id:'类别 ID',label:'类别',ground_truth_count:'GT 数',prediction_count:'预测数'};
const classMetrics=['class_id','label','precision','recall','f1','map50','map50_95','ground_truth_count','prediction_count','true_positive'];
const metricWidths:Record<string,number>={class_id:74,precision:90,map50_95:90,ground_truth_count:80,prediction_count:80};
const evaluationStates:Record<string,string>={SUCCEEDED:'评测完成',COMPLETED:'评测完成',READY:'已生成',NOT_GENERATED:'尚未生成',DEFERRED:'暂缓生成',QUEUED:'排队中',RUNNING:'评测中',FAILED:'评测失败',CANCELLED:'已取消'};
const evaluationState=(value:unknown)=>typeof value==='string'?evaluationStates[value.toUpperCase()]||'状态待核验':'未提供';
type ReviewTarget={evaluationId:string;imageId:string;imageSha:string;filename:string;previewUrl:string;sample:Record<string,unknown>};
const reviewTarget=ref<ReviewTarget>();
const reviewNavError=ref(''),reviewNavBusy=ref(false);
let reviewNavToken=0,closingReview:ReviewTarget|undefined;
function reviewTargetFor(row:Record<string,unknown>,evaluationId=detail.value?.evaluation_id){
  const previewUrl=frozenUrl(row);
  if(!evaluationId||!/^[a-f0-9]{64}$/.test(evaluationId)||!previewUrl||typeof row.image_id!=='string'||typeof row.image_content_sha256!=='string')return undefined;
  return {evaluationId,imageId:row.image_id,imageSha:row.image_content_sha256,filename:String(row.filename||row.image_id),previewUrl,sample:row};
}
function openReview(row:Record<string,unknown>){
  const target=reviewTargetFor(row);
  if(!target)return;
  reviewNavToken++;reviewNavBusy.value=false;reviewNavError.value='';closingReview=undefined;
  reviewTarget.value=target;
}
function beginReviewClose(){
  const current=reviewTarget.value;if(!current)return;
  closingReview=current;reviewNavToken++;reviewNavBusy.value=false;
}
function finishReviewClose(){
  const closing=closingReview;
  if(!closing||reviewTarget.value!==closing)return;
  closingReview=undefined;reviewNavToken++;reviewNavBusy.value=false;reviewNavError.value='';reviewTarget.value=undefined;
  void nextTick(()=>{
    const list=document.querySelector<HTMLElement>('[data-review-list]');
    const button=Array.from(document.querySelectorAll<HTMLElement>('[data-review-sample]')).find(node=>node.dataset.reviewSample===closing.imageId);
    const active=document.activeElement;
    if(active instanceof HTMLElement&&active!==document.body&&active.isConnected&&active!==button&&!list?.contains(active))return;
    if(button?.isConnected)button.focus({preventScroll:true});
    else list?.focus({preventScroll:true});
  });
}
const reviewPageHasNext=computed(()=>{
  const page=detail.value;
  return Boolean(page&&(page.has_next===true||(page.has_next==null&&(page.total??0)>offset.value+20)));
});
const reviewNeighbors=computed(()=>{
  const rows=records(detail.value?.items),current=reviewTarget.value;
  const position=current?rows.findIndex(row=>row.image_id===current.imageId):-1;
  return {
    position,
    previous:position>0&&rows.slice(0,position).some(row=>!!reviewTargetFor(row))
      || position>=0&&offset.value>0,
    next:position>=0&&rows.slice(position+1).some(row=>!!reviewTargetFor(row))||reviewPageHasNext.value,
  };
});
function nextReviewableRow(rows:Record<string,unknown>[],position:number,direction:-1|1,evaluationId:string){
  if(direction>0){for(let index=position+1;index<rows.length;index++){const target=reviewTargetFor(rows[index],evaluationId);if(target)return target}}
  else{for(let index=position-1;index>=0;index--){const target=reviewTargetFor(rows[index],evaluationId);if(target)return target}}
  return undefined;
}
async function navigateReview(direction:-1|1){
  const current=reviewTarget.value;if(!current||reviewNavBusy.value)return;
  if(direction<0?!reviewNeighbors.value.previous:!reviewNeighbors.value.next)return;
  reviewNavError.value='';
  const rows=records(detail.value?.items),position=rows.findIndex(row=>row.image_id===current.imageId);
  if(direction>0&&position<rows.length-1||direction<0&&position>0){
    const target=nextReviewableRow(rows,position,direction,current.evaluationId);
    if(target){reviewNavToken++;reviewNavBusy.value=false;expanded.value='';reviewTarget.value=target;return}
  }
  let nextOffset=offset.value+direction*20;
  if(nextOffset<0)return;
  const token=++reviewNavToken;reviewNavBusy.value=true;
  const expected=summary.value?.evaluation_id||current.evaluationId;
  try{
    for(let guard=0;guard<100;guard++){
      const page=await api.evaluation(selection,'samples',nextOffset,controller.signal,{issue:issue.value,sort:sort.value,...(classId.value?{class_id:classId.value}:{})});
      if(token!==reviewNavToken||reviewTarget.value?.imageId!==current.imageId)return;
      if(!page||page.evaluation_id!==expected)throw new Error('冻结评测身份已变化，请重新读取报告。');
      const pageRows=records(page.items);
      const target=nextReviewableRow(pageRows,direction>0?-1:pageRows.length,direction,expected);
      if(target){detail.value=page;offset.value=nextOffset;expanded.value='';reviewTarget.value=target;return}
      if(direction>0){
        const more=page.has_next===true||(page.has_next==null&&(page.total??0)>nextOffset+20);
        if(!more)break;nextOffset+=20;
      }else{nextOffset-=20;if(nextOffset<0)break}
    }
    reviewNavError.value=direction>0?'后续样本没有可核验的复核身份，已保留当前样本。':'之前的样本没有可核验的复核身份，已保留当前样本。';
  }catch(error){
    if(token===reviewNavToken&&reviewTarget.value?.imageId===current.imageId)
      reviewNavError.value=`${browseError(error)||'相邻样本读取失败'}；已保留当前样本，请核对原评测或重试。`;
  }finally{if(token===reviewNavToken)reviewNavBusy.value=false}
}
function load(){
  detail.value=null;
  expanded.value='';
  return reads.run('detail',async signal=>{
    const head=summary.value||await api.evaluation(selection,'summary',0,signal);
    if(signal.aborted)return null;
    summary.value=head;
    if(tab.value==='iteration'||head.state==='NOT_GENERATED'||head.state==='DEFERRED')return head;
    const value=await api.evaluation(selection,tab.value,offset.value,signal,{...(tab.value==='samples'?{issue:issue.value,sort:sort.value}:{}),...(classId.value?{class_id:classId.value}:{})});
    if(head.evaluation_id!==value.evaluation_id)throw new Error('冻结评测已变化，请重新读取报告。');
    return value;
  },value=>{detail.value=value});
}
function select(key:string){reads.cancel('detail');reads.cancel('versions');reads.cancel('comparison');tab.value=key;offset.value=0;detail.value=null;comparison.value=null;if(key==='compare')void loadVersions();else void load()}
function openIteration(){
 if(!summary.value)void load();
 tab.value='iteration';detail.value=null;iterationOpen.value=true;
}
function closeIteration(){
 iterationOpen.value=false;
 if(tab.value==='iteration'){
  tab.value='classes';offset.value=0;detail.value=null;
  if(summary.value)void load();
 }
}
function loadVersions(){return reads.run('versions',s=>api.versions(selection,versionPage.value,s),v=>{versions.value=v.items.filter(x=>x.id!==props.versionId);versionTotal.value=v.total})}
function compare(n=0){if(!other.value)return;comparisonOffset.value=n;comparison.value=null;return reads.run('comparison',s=>api.compare(selection,other.value,s,n),v=>comparison.value=v)}
function changeComparison(){reads.cancel('comparison');comparison.value=null;comparisonOffset.value=0}
function frozenUrl(row:Record<string,unknown>){
  const raw=row.preview_url, id=detail.value?.evaluation_id,digest=row.image_content_sha256;
  if(typeof raw!=='string'||!raw.startsWith('/api/')||!id||!row.image_id||typeof digest!=='string'||!/^[a-f0-9]{64}$/i.test(digest))return '';
  try{
    const url=new URL(raw,location.origin);
    const path=url.pathname.split('/').slice(1).map(decodeURIComponent);
    const expected=['api','v12','projects',props.projectId,'algorithms',props.algorithmId,'versions',props.versionId,'evaluation','images',row.filename];
    return url.origin===location.origin&&path.length===expected.length&&path.every((part,index)=>part===expected[index])
      && url.searchParams.get('expected_evaluation_id')===id&&url.searchParams.get('expected_image_id')===row.image_id&&url.searchParams.get('expected_sha256')===digest ? raw : '';
  }catch{return ''}
}
function retry(){if(tab.value==='compare'){if(other.value)void compare(comparisonOffset.value);else void loadVersions();return}summary.value=null;void load()}
function samples(id:unknown,kind:string){classId.value=String(id??'');issue.value=kind;select('samples')}
// Only the initial tab/issue come from the route (?tab=evaluation&view=samples&issue=fp);
// switching tabs stays local and never rewrites the query.
const sampleKinds=['tp','fp','fn','wrong_class','localization','low_confidence','duplicate'];
onMounted(()=>{
  const view=typeof route.query.view==='string'?route.query.view:'',requested=typeof route.query.issue==='string'?route.query.issue:'';
  if(view==='samples'){tab.value='samples';if(sampleKinds.includes(requested))issue.value=requested}
  else if(view==='iteration'){tab.value='iteration';iterationOpen.value=true}
  void load();
});
</script>
<template><ModelEvaluationWorkspace v-if="evaluationWorkspace" :project-id="projectId" :algorithm-id="algorithmId" :version-id="versionId" @close="evaluationWorkspace=false"/><EvaluationSampleReview v-if="reviewTarget" :key="reviewTarget.evaluationId+reviewTarget.imageId+reviewTarget.imageSha" v-bind="reviewTarget" :project-id="projectId" :algorithm-id="algorithmId" :version-id="versionId" :can-previous="reviewNeighbors.previous" :can-next="reviewNeighbors.next" :nav-busy="reviewNavBusy" :nav-error="reviewNavError" @navigate="navigateReview" @close="beginReviewClose" @closed="finishReviewClose"/><section aria-label="独立评测">
<div class="evaluation-actions actions">
 <el-button type="primary" @click="evaluationWorkspace=true">新建独立评测</el-button>
 <el-button link @click="evaluationWorkspace=true">评测历史</el-button>
  <el-button link :aria-pressed="tab==='iteration'" @click="openIteration">困难样本与继续训练</el-button>
</div>
<nav aria-label="独立评测视图" class="evaluation-tabs actions">
 <el-button v-for="[key,label] in [['classes','类别指标'],['curves','PR 阈值曲线'],['confusion','混淆矩阵'],['samples','TP / FP / FN 样本'],['compare','版本对比']]" :key="key" text :aria-current="tab===key?'page':undefined" @click="select(key)">{{label}}</el-button>
</nav>
<p v-if="reads.errors.detail||reads.errors.versions||reads.errors.comparison" role="alert">{{reads.errors.detail||reads.errors.versions||reads.errors.comparison}} <el-button @click="retry">重试</el-button></p><el-skeleton v-if="reads.busy.detail||reads.busy.versions||reads.busy.comparison" :rows="4" animated/>
<section v-if="summary" class="evaluation-overview">
 <h3>独立 Test 记录</h3>
 <ReadOnlyFacts :fields="[['评测状态',evaluationState(summary.evaluation?.status??summary.state)],['样本数',summary.evaluation?.image_count],['历史独立性',summary.evaluation?.historical_independence],...facts(summary.evaluation?.metrics).map(([key,value]):[string,unknown]=>[names[key]||key,value])]"/>
 <p v-if="!summary.evaluation_id">此记录没有可核验的冻结评测身份。</p>
 <details class="evaluation-evidence"><summary>冻结范围与评测协议</summary><ReadOnlyFacts :fields="[['冻结评测 ID',summary.evaluation_id],['快照',summary.evaluation?.snapshot_id],['数据集修订',summary.evaluation?.dataset_revision_id],['评测协议',summary.evaluation?.evaluation_protocol_id],['原始状态',summary.evaluation?.status??summary.state],...facts(summary.evaluation?.benchmark_scope)]"/></details>
</section>
<el-dialog v-model="iterationOpen" title="困难样本与继续训练" width="min(1240px,calc(100vw - 48px))" align-center append-to-body
 class="training-iteration-dialog" :close-on-click-modal="false" @closed="closeIteration">
 <TrainingIteration v-if="iterationOpen&&summary?.evaluation_id" :key="summary.evaluation_id" :evaluation-id="summary.evaluation_id"
  :project-id="projectId" :algorithm-id="algorithmId" :version-id="versionId" dialog-mode/>
 <el-alert v-else-if="!summary" title="正在读取当前版本的冻结评测。" type="info" :closable="false"/>
 <el-alert v-else title="当前版本没有可核验的冻结评测，无法进入困难样本工作区。" type="warning" :closable="false"/>
 <template #footer><el-button @click="iterationOpen=false">关闭</el-button></template>
</el-dialog>
<section v-if="tab!=='iteration'&&detail&&!reads.busy.detail"><p v-if="detail.message">{{detail.message}}</p><details v-if="detail.evaluation" class="evaluation-evidence"><summary>当前视图诊断</summary><ReadOnlyFacts :fields="[['读取状态',detail.state],['冻结评测 ID',detail.evaluation_id],...facts(detail.evaluation)]"/></details><div v-if="classId">类别筛选 {{classId}} <el-button @click="classId='';offset=0;load()">清除</el-button></div>
<el-table v-if="tab==='classes'" max-height="min(48vh, 510px)" :data="records(detail.evaluation?.per_class)" empty-text="没有已记录类别指标"><el-table-column v-for="key in classMetrics" :key="key" :prop="key" :label="names[key]||key" :width="key==='label'?undefined:metricWidths[key]||72" :min-width="key==='label'?130:undefined" :show-overflow-tooltip="key==='label'"><template #default="{row}">{{row[key]??'未提供'}}</template></el-table-column><el-table-column label="诊断" width="216" fixed="right"><template #default="{row}"><div class="evaluation-diagnostic-actions"><el-button link @click="samples(row.class_id,'fp')">FP {{row.false_positive??'未提供'}}</el-button><el-button link @click="samples(row.class_id,'fn')">FN {{row.false_negative??'未提供'}}</el-button><el-button link @click="classId=String(row.class_id??'');select('curves')">曲线</el-button></div></template></el-table-column></el-table>
<template v-if="tab==='curves'||tab==='confusion'"><NativeReportCharts :evaluation="detail.evaluation||{}"/><p>PR 为已记录置信度阈值采样，不等同 AP 积分曲线。</p><details><summary>原协议字段</summary><pre>{{detail.evaluation?.confidence_curve_protocol||detail.evaluation?.confusion_matrix}}</pre></details></template>
<template v-if="tab==='samples'"><div class="actions evaluation-filters"><label>样本类型 <el-select aria-label="样本类型" v-model="issue" @change="offset=0;load()"><el-option value="tp" label="TP 正确识别"/><el-option value="fp" label="FP 误检"/><el-option value="fn" label="FN 漏检"/><el-option value="wrong_class" label="类别错误"/><el-option value="localization" label="定位偏差"/><el-option value="low_confidence" label="低置信度"/><el-option value="duplicate" label="重复检测"/></el-select></label><label>排序 <el-select aria-label="样本排序" v-model="sort" @change="offset=0;load()"><el-option value="severity" label="漏检、误检数量优先"/><el-option value="high_confidence_fp" label="误检置信度优先"/></el-select></label></div><p v-if="detail.filter_evidence_complete===false">当前筛选使用已保留的框级证据，历史样本证据可能不完整。</p><p v-if="issue==='low_confidence'&&detail.diagnostic_low_confidence_threshold!=null">置信度阈值 {{detail.diagnostic_low_confidence_threshold}}</p><div class="samples" data-review-list tabindex="-1" aria-label="当前冻结评测样本列表"><article v-for="(row,index) in records(detail.items)" :key="String(row.image_id||index)"><h3>{{row.filename||row.image_id||'冻结样本'}}</h3><EvaluationSamplePreview :key="frozenUrl(row)" :src="frozenUrl(row)" :sample="row" :expanded="expanded===row.image_id"/><el-button v-if="frozenUrl(row)" @click="expanded=expanded===row.image_id?'':String(row.image_id)">{{expanded===row.image_id?'收起框级诊断':'查看框级诊断'}}</el-button><ReadOnlyFacts :fields="facts(row)"/><p v-if="row.boxes_truncated||row.gt_boxes_truncated||row.pred_boxes_truncated">框证据已截断。</p><details v-if="detail.evaluation_id"><summary>冻结 GT / 预测框</summary><pre>{{ {gt:row.gt_boxes,predictions:row.pred_boxes} }}</pre></details><el-button v-if="frozenUrl(row)" link :data-review-sample="row.image_id" @click="openReview(row)">复核样本</el-button></article></div><p v-if="!records(detail.items).length">当前条件下没有已记录样本；不推断整体错误为零。</p></template>
<div class="actions"><el-button :disabled="offset===0" @click="offset=Math.max(0,offset-20);load()">上一页</el-button><span>偏移 {{detail.offset??offset}} · 总数 {{detail.total??'未提供'}}</span><el-button :disabled="!(detail.has_next??((detail.total??0)>offset+20))" @click="offset+=20;load()">下一页</el-button></div></section>
<section v-if="tab==='compare'"><h3>版本对比</h3><div class="actions"><el-select v-model="other" aria-label="对照版本" placeholder="请选择已保存版本" filterable @change="changeComparison"><el-option v-for="v in versions" :key="v.id" :value="v.id" :label="v.version_name||v.id"><span :title="v.version_name||v.id">{{v.version_name||v.id}}</span> <small v-if="v.version_name&&v.version_name!==v.id">{{v.id}}</small></el-option></el-select><el-button :disabled="!other" @click="compare(0)">读取对比</el-button><el-button :disabled="versionPage===1" @click="versionPage--;loadVersions()">上一页版本</el-button><span>第 {{versionPage}} 页</span><el-button :disabled="versionPage*20>=versionTotal" @click="versionPage++;loadVersions()">下一页版本</el-button></div><template v-if="comparison"><p>{{comparison.comparable===true?'原评测合同确认可比':comparison.comparable===false?'原评测合同判定不可比':'可比性尚未确认'}}</p><ReadOnlyFacts :fields="facts(comparison)"/><p>原因：{{comparison.reason_codes||'未提供'}}</p><template v-if="comparison.comparable===true"><h4>指标变化（原记录数值）</h4>
<el-table :data="tableRows(comparison.metrics)" empty-text="没有共同记录的指标">
  <el-table-column label="指标"><template #default="{row}">{{names[row.metric]||row.metric}}</template></el-table-column>
  <el-table-column v-for="[key,label] in [['before','来源版本'],['after','当前版本'],['delta','差值']]" :key="key" :label="label"><template #default="{row}">{{row[key]??'未提供'}}</template></el-table-column>
</el-table>
<h4>参数差异</h4>
<el-table :data="tableRows(comparison.parameter_differences)" empty-text="没有已记录的参数差异">
  <el-table-column prop="metric" label="参数"/><el-table-column prop="before" label="来源版本"/><el-table-column prop="after" label="当前版本"/>
</el-table>
<h4>逐类对比</h4>
<el-table :data="records(comparison.classes)" max-height="400" empty-text="没有可比类别">
  <el-table-column prop="label" label="类别"/><el-table-column label="可比性"><template #default="{row}">{{row.comparable===true?'可比':row.comparable===false?'不可比':'未确认'}}</template></el-table-column>
  <el-table-column label="已记录差值" min-width="220"><template #default="{row}"><ReadOnlyFacts :fields="tableRows(row.metrics).map((metric):[string,unknown]=>[names[metric.metric]||metric.metric,(metric as Record<string,unknown>).delta])"/></template></el-table-column>
</el-table></template><p v-else>未确认可比时不展示版本优劣结论。</p><div class="actions"><el-button :disabled="comparisonOffset===0" @click="compare(Math.max(0,comparisonOffset-20))">上一页对比</el-button><span>偏移 {{comparison.offset??comparisonOffset}} · 类别总数 {{comparison.total??'未提供'}}</span><el-button :disabled="!comparison.has_next" @click="compare(comparisonOffset+20)">下一页对比</el-button></div></template></section></section></template>
<style scoped>
.evaluation-actions{justify-content:flex-end}
.evaluation-tabs{border-bottom:1px solid var(--ui-border);gap:14px}
.evaluation-tabs :deep(.el-button){border-radius:0;border-bottom:2px solid transparent;white-space:nowrap}
.evaluation-tabs :deep(.el-button[aria-current=page]){color:var(--ui-primary-strong);border-bottom-color:var(--ui-primary);font-weight:650}
.evaluation-diagnostic-actions{display:flex;align-items:center;gap:6px;white-space:nowrap}
.evaluation-diagnostic-actions :deep(.el-button){margin:0}
.actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:12px 0}.actions :deep(.el-button){margin:0}.samples{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:16px}.samples article{border:1px solid var(--workspace-line);padding:12px;min-width:0;border-radius:var(--ui-radius-panel);background:var(--workspace-surface)}pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:300px;overflow:auto}.actions :deep(.el-select){width:min(100%,260px);max-width:100%}.evaluation-overview{padding:var(--ui-space-3) var(--ui-space-4);background:var(--workspace-surface);border:1px solid var(--workspace-line);border-radius:var(--ui-radius-panel);margin-bottom:var(--ui-space-4)}.evaluation-overview h3{margin:0 0 var(--ui-space-2);font-size:16px}.evaluation-overview :deep(.readonly-facts){grid-template-columns:minmax(110px,1fr) minmax(120px,2fr) minmax(110px,1fr) minmax(120px,2fr);gap:6px 12px;margin:0}.evaluation-evidence{border-top:1px solid var(--workspace-line);margin-top:var(--ui-space-3);padding-top:var(--ui-space-2)}.evaluation-evidence summary{cursor:pointer;color:var(--workspace-muted);margin-bottom:var(--ui-space-2)}@media(max-width:850px){.evaluation-overview :deep(.readonly-facts){grid-template-columns:minmax(85px,1fr) minmax(0,2fr)}}.evaluation-filters label{display:grid;gap:4px;color:var(--workspace-muted);font-size:13px}</style>
