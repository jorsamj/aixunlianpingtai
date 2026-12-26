<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,ref,watch} from 'vue';
import {useRoute,useRouter} from 'vue-router';
import {trainingReaderApi,type ReportSelection,type TrainingReport} from '../api/training-reader';
import {browseError} from '../api/model-browse';
import {fetchTrainingRecovery,type TrainingRecoveryTruth} from '../api/training-actions';
import type {VersionDetail} from '../types/model-browse';
import {modelBrowseApi} from '../api/model-browse';
import {useReadScope} from '../composables/useReadScope';
import ReadOnlyFacts from '../components/ReadOnlyFacts.vue';
import {trainingMetricCredibility} from '../../../static/modules/training-report-credibility.js';
import NativeReportCharts from './NativeReportCharts.vue';
import NativeEvaluation from './NativeEvaluation.vue';
import {request} from './http';

const props=defineProps<{embedded?:boolean;jobId?:string;algorithmId?:string;versionId?:string;dialogHost?:boolean}>();
const emit=defineEmits<{changeJob:[id:string];close:[];viewTask:[id:string];openVersion:[versionId:string,algorithmId?:string];openConversions:[versionId:string,algorithmId?:string];openDelivery:[versionId:string,algorithmId?:string]}>();
const route=useRoute(),router=useRouter(),controller=new AbortController();
onBeforeUnmount(()=>controller.abort());
const projectId=String(route.params.projectId);
const context={projectId,get:request,memory:{}};
const reads=useReadScope(controller),api=trainingReaderApi(context),versions=modelBrowseApi(context);
const report=ref<TrainingReport|null>(null),selection=ref<ReportSelection|null>(null),root=ref<HTMLElement|null>(null),reportScroll=ref<HTMLElement|null>(null);
// A near-perfect Val mAP is a warning, not a success claim; the helper only uses
// facts the report already carries.
const credibility=computed(()=>trainingMetricCredibility(report.value));
const offset=ref(0),job=ref('');
const query=(key:string)=>{
  const value=route.query[props.embedded&&key==='tab'?'report_tab':key];
  return typeof value==='string'?value:'';
};
function contextQuery(){
  const values:Record<string,string>={};
  for(const key of ['back','returnTo']){
    const value=route.query[key];
    if(typeof value==='string'&&value)values[key]=value;
  }
  return values;
}
const receiptTarget=computed(()=>({name:'training-tasks',params:{projectId},query:{task:selection.value?.jobId,detail:'data'}}));
function visitReceipt(event:MouseEvent){
  if(event.metaKey||event.ctrlKey||event.shiftKey||event.altKey||event.button!==0)return;
  const id=selection.value?.jobId;
  if(!id)return;
  event.preventDefault();
  if(props.embedded)emit('viewTask',id);
  else void router.push({...receiptTarget.value,query:{task:id,detail:'data'}});
}
const sourceHref=computed(()=>router.resolve({name:'training-tasks',params:{projectId},query:Object.fromEntries(
  Object.entries(route.query).filter(([key])=>!['report','report_tab','view','issue'].includes(key))
)}).href);
const selectedJobId=computed(()=>props.jobId||String(route.params.jobId||''));
const PANES=['overview','history','evaluation','samples','trace'] as const;
function durationText(value:unknown){
 const seconds=Number(value);
 if(value==null||!Number.isFinite(seconds)||seconds<0)return '未记录';
 const total=Math.round(seconds),hours=Math.floor(total/3600),minutes=Math.floor((total%3600)/60),rest=total%60;
 return hours?`${hours} 小时 ${minutes} 分`:(minutes?`${minutes} 分 ${rest} 秒`:`${rest} 秒`);
}
function dateText(value:unknown){
 const raw=String(value??'').trim();
 if(!raw)return '未记录';
 const date=new Date(raw);
 return Number.isNaN(date.getTime())?raw:date.toLocaleString('zh-CN',{hour12:false,timeZone:'Asia/Shanghai'});
}
const outcomeLabels:Record<string,string>={completed:'已完成训练',target_reached:'达到质量目标',
 needs_optimization:'需要优化',failed:'失败',cancelled:'已取消',early_stopping:'早停'};
const outcomeText=(value?:string)=>value?outcomeLabels[value.toLowerCase()]||value:'未记录';
const completionLabels:Record<string,string>={requested_epochs_completed:'已完成请求轮次',
 early_stopping:'触发早停',quality_target_reached:'达到质量目标',
 quality_gate_below_continue_threshold:'质量门禁低于继续阈值',completed:'正常完成',recorded_failure:'记录为失败'};
const completionText=(value?:string)=>value?completionLabels[value]||value:'未记录';
const qualityLabels:Record<string,string>={passed:'通过',failed:'未通过',unknown:'未知',warning:'警告',blocked:'已阻断',not_evaluated:'未评估'};
const qualityText=(value?:string)=>value?qualityLabels[String(value).toLowerCase()]||value:'未记录';
const fixedSplitText=(value?:string)=>{const raw=String(value||'');return raw?({VERIFIED:'已验证',PENDING:'待验证',MISSING:'缺失',UNAVAILABLE:'不可用'}[raw.toUpperCase()]||raw):'未记录'};
const timingFacts=computed<[string,unknown][]>(()=>{
 const timing=report.value?.timing;
 if(!timing)return[['训练计时','未记录']];
 return [
  ['自然经过时间',durationText(timing.wall_elapsed_seconds)],
  ['有效训练时间',timing.active_training_seconds==null?'未记录':durationText(timing.active_training_seconds)+(timing.active_training_seconds_complete===true?'':'（记录不完整）')],
  ['最近一次执行耗时',durationText(timing.attempt_elapsed_seconds)],
  ['首次开始时间',dateText(timing.first_started_at)],
  ['计时状态',timing.timing_status==='verified'?'已核验':'未核验（缺少可靠起止时间）'],
 ];
});
const pane=computed(()=>PANES.includes(query('tab') as typeof PANES[number])?query('tab'):'overview');
const evaluationVisited=ref(false);
let paneScrolls:Record<string,number>={};
// Saved metrics and lineage share one bounded version-detail read per report;
// it never scans the version history or infers relationships from names. Every
// value and error is stored with the algorithm/version scope it was read for, so a
// late response or a route change can never show another version's lineage.
type TraceVersion={base_version_id?:string;parent_version_id?:string;training_lineage?:Record<string,unknown>;training_parameters?:Record<string,unknown>;snapshot_id?:string;dataset_revision_id?:string;metrics?:Record<string,unknown>};
type TraceDetail={scope:string;version:TraceVersion;artifacts:VersionDetail['artifacts']};
const checkpoint=ref<TrainingRecoveryTruth|null>(null);
function readCheckpoint(){
  const id=selection.value?.jobId;
  if(!id||reads.busy.checkpoint)return;
  void reads.run('checkpoint',signal=>fetchTrainingRecovery(projectId,id,signal),value=>{
    if(selection.value?.jobId===id)checkpoint.value=value;
  });
}
const checkpointText=computed(()=>{
  if(!checkpoint.value)return '尚未核验';
  if(checkpoint.value.checkpoint_available===true)return '服务端已记录可用 Checkpoint';
  return checkpoint.value.available===true?'服务端未提供可用 Checkpoint':'未提供 Checkpoint 可用性证据';
});
const traceDetail=ref<TraceDetail|null>(null),traceFailure=ref<{scope:string;message:string}|null>(null),traceBusy=ref(false);
let traceToken=0;
const traceScope=computed(()=>canonical.value?canonical.value.algorithmId+'/'+canonical.value.versionId:'');
const routeKey=computed(()=>[String(route.name),projectId,String(route.params.algorithmId??''),String(route.params.versionId??''),selectedJobId.value].join('|'));
const traceError=computed(()=>traceFailure.value&&traceFailure.value.scope===traceScope.value?traceFailure.value.message:'');
const trace=computed(()=>traceDetail.value&&traceDetail.value.scope===traceScope.value?traceDetail.value:null);
// Schema v1 lineage is nested, so a generic Object.entries projection would render
// [object Object]. Read the real owner fields and keep unknown values honest.
const lineageFacts=computed<[string,unknown][]>(()=>{
 const lineage=(trace.value?.version.training_lineage||{}) as Record<string,unknown>;
 if(!Object.keys(lineage).length)return [];
 const base=(lineage.base||{}) as Record<string,unknown>;
 const execution=(lineage.execution||{}) as Record<string,unknown>;
 const parameters=(lineage.parameters||{}) as Record<string,unknown>;
 const requested=(parameters.requested||{}) as Record<string,unknown>;
 const actual=(parameters.actual||{}) as Record<string,unknown>;
 const artifacts=Array.isArray(lineage.artifacts)?lineage.artifacts as Record<string,unknown>[]:[];
 const primary=artifacts[0]||{};
  const ancestry=Array.isArray(lineage.model_ancestry)?lineage.model_ancestry:[];
  return ([
   ['框架',lineage.framework],['训练基座版本 ID',base.version_id],['训练基座版本名称',base.version_name],
  ['训练基座模型',base.model],['训练基座选择原因',base.selection_reason],
  ['执行模式',execution.mode],['执行设备',execution.requested_device||execution.actual_device],
  ['请求 Epoch',requested.epochs],['实际 Epoch',actual.epochs],['实际图像尺寸',actual.imgsz],
  ['实际精度',actual.precision],['模型血缘父版本数',ancestry.length||undefined],
  ['主产物',primary.file_name],['主产物 SHA256',primary.sha256],['主产物大小（字节）',primary.size_bytes],
 ] as [string,unknown][]).filter(([,value])=>value!==undefined&&value!==null&&value!=='');
});
const topLevelVersionRelations=computed<[string,unknown][]>(()=>{
 const version=trace.value?.version;
 if(!version)return[];
 return ([
  ['记录父版本 ID',version.parent_version_id],['记录基础版本 ID',version.base_version_id],
 ] as [string,unknown][]).filter(([,value])=>value!==undefined&&value!==null&&value!=='');
});
const hasTopLevelVersionRelation=computed(()=>topLevelVersionRelations.value.length>0);
const lineageMissingNote=computed(()=>hasTopLevelVersionRelation.value
 ?'未记录详细训练溯源'
  :'未记录版本关系或详细血缘');
function resetTrace(){traceToken++;traceDetail.value=null;traceFailure.value=null;traceBusy.value=false}
async function loadTrace(){
  const current=canonical.value,scope=traceScope.value;
  if(!current||!scope||traceBusy.value||traceDetail.value?.scope===scope)return;
  const token=++traceToken,key=routeKey.value;
  const live=()=>token===traceToken&&!controller.signal.aborted&&scope===traceScope.value&&key===routeKey.value;
  traceBusy.value=true;traceFailure.value=null;
  try{
    const value=await versions.detail(current.algorithmId,current.versionId,controller.signal);
    if(!live())return;
    traceDetail.value={scope,version:value.version,artifacts:value.artifacts};
  }catch(cause){if(live())traceFailure.value={scope,message:browseError(cause)}}
  finally{if(token===traceToken)traceBusy.value=false}
}
function selectPane(name:string){
  tab(name);
  if((name==='trace'||name==='overview')&&!traceError.value)void loadTrace();
}
const canonical=computed(()=>{
  const current=selection.value;
  const algorithmId=report.value?.algorithm_id||current?.algorithmId;
  const versionId=report.value?.version_id||current?.versionId;
  return algorithmId&&versionId?{algorithmId,versionId,jobId:current?.jobId||''}:null;
});
const archivedBasis=computed(()=>report.value?.model_binding?.basis==='archived_checkpoint');
const bestMetricTitle=computed(()=>archivedBasis.value?'归档 best.pt 指标'
 :report.value?.metric_source==='history'?'历史最佳指标':'已记录最佳结果');
const bestMetricEpoch=computed(()=>{
  const value=report.value;
  if(!value)return null;
  if(archivedBasis.value)return value.best_checkpoint_epoch??null;
  return value.best_checkpoint_epoch??value.result?.best_epoch??null;
});
const bestEpochText=computed(()=>{
  if(archivedBasis.value)return `归档 Epoch ${bestMetricEpoch.value??'未提供'}`;
  if(report.value?.metric_source==='history')return `历史最佳 Epoch ${bestMetricEpoch.value??'未提供'}`;
  return `Epoch ${bestMetricEpoch.value??'未提供'}`;
});
const bestEpochSuffix=computed(()=>bestMetricEpoch.value==null?'':(archivedBasis.value?`（归档 Epoch ${bestMetricEpoch.value}）`:`（Epoch ${bestMetricEpoch.value}）`));
const finalEpoch=computed(()=>report.value?.result?.final_epoch??null);
// A changed canonical identity drops lineage read for a previous version/algorithm.
watch(traceScope,()=>{
  if(traceDetail.value&&traceDetail.value.scope!==traceScope.value)traceDetail.value=null;
  if(traceFailure.value&&traceFailure.value.scope!==traceScope.value)traceFailure.value=null;
  if(pane.value==='trace')void loadTrace();
});
const states:Record<string,string>={AVAILABLE:'报告已记录',PARTIAL:'仅有部分训练结果',NOT_GENERATED:'报告尚未生成',NOT_FOUND:'报告或任务记录不存在',ERROR:'报告读取异常',DEFERRED:'报告超出读取边界'};
const reportSources:Record<string,string>={DURABLE_FINALIZED:'正式训练产物',LEGACY_RECORDED:'历史训练记录'};
const resultLabels:Record<string,string>={SUCCEEDED:'已完成',FAILED:'失败',CANCELLED:'已取消',PARTIAL_SUCCESS:'部分成功',
  RUNNING:'运行中',QUEUED:'排队中',NOT_GENERATED:'未生成',UNAVAILABLE:'不可用',COMPLETED:'已完成',FINISHED:'已完成',DONE:'已完成'};
const statusText=(value?:string)=>value?resultLabels[value.toUpperCase()]||value:undefined;
function reportResultText(result:Record<string,unknown>){
  return statusText(typeof result.status==='string'?result.status:undefined)||'未提供';
}
function reportCompletionDetail(result:Record<string,unknown>){
  const completion=completionText(typeof result.completion_reason==='string'?result.completion_reason:undefined);
  if(!completion||completion==='未记录')return '';
  const status=reportResultText(result);
  if(completion===status||(status==='失败'&&completion==='记录为失败')||(status==='已完成'&&completion==='正常完成'))return '';
  return completion;
}
function reportSafeSummary(value:unknown){
  if(typeof value!=='string'||!value.trim())return '';
  return browseError(new Error(value)).replace(/\s+/g,' ').trim();
}
const failureSummary=computed(()=>{
  const result=report.value?.result as Record<string,unknown>|undefined;
  if(!result||String(result.status||'').toUpperCase()!=='FAILED')return '';
  const parts=[reportSafeSummary(result.error),reportSafeSummary(result.completion_message)].filter(Boolean);
  const distinct=[...new Set(parts)];
  return distinct.length?distinct.join(' · '):'未记录失败原因';
});
const failureNextStep=computed(()=>{
  if(!failureSummary.value)return '';
  return canonical.value
    ? '查看训练过程，核对失败阶段与已记录执行证据；完整技术字段保留在下方“训练状态、计时与执行记录”。'
    : '报告未关联算法版本；请重新读取报告并核对执行记录。';
});
const metricFields=[['Precision','precision'],['Recall','recall'],['mAP50','map50'],['mAP50-95','map50_95']] as const;
type MetricSourceKey='best'|'val'|'test'|'final';
const metricSource=ref<MetricSourceKey>('best');
const metricSources=computed(()=>{
  const current=report.value;
  if(!current)return [] as {key:MetricSourceKey;label:string;note:string;values:Record<string,unknown>}[];
  const rows:{key:MetricSourceKey;label:string;note:string;values:Record<string,unknown>}[]=[];
  if(Object.keys(current.best_metrics||{}).length)rows.push({
    key:'best',label:bestMetricTitle.value,note:bestEpochText.value,values:current.best_metrics||{},
  });
  if(Object.keys(current.val_metrics||{}).length)rows.push({
    key:'val',label:'训练 Val',note:'训练记录中的 Val 指标',values:current.val_metrics||{},
  });
  if(Object.keys(current.test_metrics||{}).length)rows.push({
    key:'test',label:'独立 Test',note:statusText(current.test_status)||'状态未提供',values:current.test_metrics||{},
  });
  if(Object.keys(current.final_metrics||{}).length)rows.push({
    key:'final',label:'最终 Epoch',note:current.result?.final_epoch==null?'Epoch 未提供':`Epoch ${current.result.final_epoch}`,values:current.final_metrics||{},
  });
  return rows;
});
const activeMetricSource=computed(()=>metricSources.value.find(row=>row.key===metricSource.value)||metricSources.value[0]||null);
function chooseMetricSource(value:string){metricSource.value=value as MetricSourceKey}
// Checkpoint provenance wording: the archived weight identity is a separate fact
// from the stopping epoch and from the run's historical highest metric.
const bindingTexts:Record<string,string>={archived_checkpoint:'归档 checkpoint 真实验证',recorded_history:'已记录 Epoch 行',none:'未绑定',
  recorded_save:'已记录的真实保存',legacy_summary:'历史摘要（兼容语义）',final_validation_model:'final_eval 验证模型',
  post_save_rewrite:'保存后最终校验副本（权重未变）',stamp_mismatch:'文件在记录后已变化',unrecorded:'无保存证据',missing:'归档文件缺失'};
const phaseTexts:Record<string,string>={training:'基础训练',ai_continuation:'AI 追加训练'};
const bindingText=(value:unknown)=>value?bindingTexts[String(value)]||String(value):'未提供';
const phaseText=(value:unknown)=>value?phaseTexts[String(value)]||String(value):'未提供';

function tab(name:string){
   if(props.embedded){void router.replace({query:{...route.query,report_tab:name==='overview'?undefined:name}});return;}
  void router.replace({query:{...route.query,tab:name==='overview'?undefined:name}});
}
function openReportVersion(versionId:string){
 if(!versionId)return;
 if(props.dialogHost){emit('openVersion',versionId,canonical.value?.algorithmId);return}
 void router.push({name:'version-report',params:{projectId,algorithmId:canonical.value?.algorithmId||String(route.query.algorithm||''),versionId},query:contextQuery()});
}
function openReportConversions(versionId:string){
 if(!versionId)return;
 if(props.dialogHost){emit('openConversions',versionId,canonical.value?.algorithmId);return}
 void router.push({name:'version-conversions',params:{projectId,algorithmId:canonical.value?.algorithmId||String(route.query.algorithm||''),versionId}});
}
function openReportDelivery(versionId:string){
 if(!versionId)return;
 if(props.dialogHost){emit('openDelivery',versionId,canonical.value?.algorithmId);return}
 void router.push({name:'version-delivery-native',params:{projectId,algorithmId:canonical.value?.algorithmId||String(route.query.algorithm||''),versionId}});
}
function openVersionAndProducts(){
 const current=canonical.value;
 if(!current)return;
 if(props.dialogHost){emit('openVersion',current.versionId,current.algorithmId);return}
 void router.push({name:'algorithms',params:{projectId},query:{algorithm:current.algorithmId,version:current.versionId}});
}
function page(start:number){
  const current=selection.value;
  if(!current?.jobId)return;
  void reads.run('report',signal=>api.report(current,signal,start),value=>{
    if(value.algorithm_id&&value.version_id){
      selection.value={...current,algorithmId:value.algorithm_id,versionId:value.version_id};
    }
    report.value=value;
    offset.value=value.history_offset??start;
    if((pane.value==='trace'||pane.value==='overview')&&!traceError.value)void loadTrace();
  });
}
function load(){
  reads.cancel('report');
  reads.cancel('checkpoint');
  checkpoint.value=null;
  report.value=null;
  selection.value=null;
  offset.value=0;
  resetTrace();
  const explicitAlgorithm=props.algorithmId||'';
  const explicitVersion=props.versionId||'';
  if((explicitAlgorithm&&explicitVersion)||route.name==='version-report'){
    const algorithmId=explicitAlgorithm||String(route.params.algorithmId);
    const versionId=explicitVersion||String(route.params.versionId);
    void reads.run('version',signal=>versions.detail(algorithmId,versionId,signal),value=>{
      selection.value={algorithmId,versionId,jobId:value.version.training_job_id||'',returnPage:'assets'};
      job.value=selection.value.jobId;
      // The version route already returned this exact version detail; reuse it for
      // the trace pane under the same scope key instead of a second identical read.
      traceDetail.value={scope:algorithmId+'/'+versionId,version:value.version,artifacts:value.artifacts};
      if(pane.value==='trace')void loadTrace();
      if(job.value)page(0);
      else {
        const version=value.version;
        report.value={
          ok:true,project_id:projectId,job_id:'',algorithm_id:algorithmId,version_id:versionId,
          state:'PARTIAL',source:'已保存算法版本',message:'此版本没有已绑定的训练任务。执行终态、停止条件及历史曲线未提供。',
          val_metrics:version.val_metrics,test_metrics:version.test_metrics,
          result:{snapshot_id:version.training_lineage?.snapshot_id,dataset_revision_id:version.training_lineage?.dataset_revision_id},
        };
      }
    });
  }else{
    selection.value={jobId:selectedJobId.value,returnPage:'tasks'};
    job.value=selection.value.jobId;
    page(0);
  }
}
function openTask(){
   if(props.embedded){if(job.value.trim())emit('changeJob',job.value.trim());return;}
  if(job.value.trim())void router.push({name:'training-report',params:{projectId,jobId:job.value.trim()},query:contextQuery()});
}
// Deep link into the evaluation samples of this same report, keeping the back target.
function openSamples(kind:'tp'|'fp'|'fn'){
  const current=canonical.value;
  if(!current)return;
  const search={...contextQuery(),tab:'evaluation',view:'samples',issue:kind};
   if(props.embedded){void router.replace({query:{...route.query,report_tab:'evaluation',view:'samples',issue:kind}});return;}
  void router.push(route.name==='version-report'
    ?{name:'version-report',params:{projectId,algorithmId:current.algorithmId,versionId:current.versionId},query:search}
    :{name:'training-report',params:{projectId,jobId:selection.value?.jobId||String(route.params.jobId||'')},query:search});
}
function openIteration(){
 const current=canonical.value;
 if(!current)return;
 if(props.embedded){void router.replace({query:{...route.query,report_tab:'evaluation',view:'iteration'}});return}
 const search={...contextQuery(),tab:'evaluation',view:'iteration'};
 void router.push(route.name==='version-report'
   ?{name:'version-report',params:{projectId,algorithmId:current.algorithmId,versionId:current.versionId},query:search}
   :{name:'training-report',params:{projectId,jobId:selection.value?.jobId||String(route.params.jobId||'')},query:search});
}
watch(()=>props.embedded?selectedJobId.value:route.path,load,{immediate:true});
watch(routeKey,()=>{void nextTick(()=>{
  paneScrolls={};evaluationVisited.value=pane.value==='evaluation';
  if(props.embedded){if(reportScroll.value)reportScroll.value.scrollTop=0}
  else root.value?.scrollIntoView({block:'start'});
})},{flush:'post'});
watch(pane,(next,previous)=>{
  if(reportScroll.value&&previous)paneScrolls[previous]=reportScroll.value.scrollTop;
  if(next==='evaluation')evaluationVisited.value=true;
  void nextTick(()=>{if(reportScroll.value)reportScroll.value.scrollTop=paneScrolls[next]||0});
},{immediate:true});
</script>

<template>
  <section ref="root" class="native-report" :class="{embedded}" aria-label="训练报告">
    <header class="report-heading">
      <div>
        <el-button v-if="embedded&&!dialogHost" class="workspace-action-tertiary" @click="emit('close')">关闭报告</el-button>
        <h2 v-if="!embedded">{{pane==='evaluation'?'独立评测':'训练报告'}}</h2>
        <p v-else class="report-context">训练报告<template v-if="selection?.jobId"> · {{selection.jobId}}</template></p>
      </div>
      <div class="report-actions">
        <el-button @click="load">重新读取</el-button>
        <el-popover trigger="click" placement="bottom-end" :width="360">
          <template #reference><el-button>更多报告操作</el-button></template>
          <div class="report-menu">
            <form class="report-actions" @submit.prevent="openTask">
              <el-input v-model="job" aria-label="切换训练任务 ID" placeholder="训练任务 ID"/>
              <el-button native-type="submit" :disabled="!job.trim()">打开报告</el-button>
            </form>
            <ReadOnlyFacts :fields="[['项目',projectId],['任务',selection?.jobId],['算法',canonical?.algorithmId],['版本',canonical?.versionId]]"/>
          </div>
        </el-popover>
      </div>
    </header>
    <nav class="report-actions report-tabs" aria-label="报告内容">
      <el-button v-for="[key,label] in [['overview','训练概况'],['history','训练过程'],['evaluation','独立评测'],['samples','样本诊断'],['trace','训练溯源']]" :key="key" text :aria-current="pane===key?'page':undefined" :aria-pressed="pane===key" :disabled="key!=='overview'&&!canonical" @click="selectPane(key)">{{label}}</el-button>
    </nav>
   <div ref="reportScroll" class="report-scroll">
    <el-alert v-if="reads.errors.version||reads.errors.report" :title="reads.errors.version||reads.errors.report" type="error" :closable="false"/>
    <el-skeleton v-if="reads.busy.version||(reads.busy.report&&!report&&pane!=='evaluation')" :rows="6" animated/>
    <div v-if="canonical&&evaluationVisited" v-show="pane==='evaluation'" class="report-evaluation-cache">
      <NativeEvaluation :key="canonical.algorithmId+'/'+canonical.versionId" :project-id="projectId" v-bind="canonical"/>
    </div>
    <el-alert v-if="pane!=='evaluation'&&report?.state==='NOT_FOUND'&&!canonical"
      :title="states.NOT_FOUND" :description="report.message" type="info" :closable="false"/>
    <template v-if="pane!=='evaluation'&&report">
      <section v-if="pane==='overview'" class="report-panel report-metric-panel" aria-label="核心训练指标">
        <header class="report-metric-head">
          <div><h3>{{ states[report.state]||report.state }}</h3><p v-if="report.result" class="report-result-line"><span>训练结果：</span><strong class="report-result-state">{{ reportResultText(report.result) }}</strong><span v-if="reportCompletionDetail(report.result)"> · 完成原因：{{ reportCompletionDetail(report.result) }}</span></p><p v-else>{{ report.message }}</p><p class="report-source">报告来源：{{ reportSources[report.source||'']||report.source||'未提供' }}</p></div>
          <el-radio-group v-if="metricSources.length" :model-value="activeMetricSource?.key||''" aria-label="指标来源" size="small" @change="chooseMetricSource">
            <el-radio-button v-for="source in metricSources" :key="source.key" :value="source.key">{{source.label}}</el-radio-button>
          </el-radio-group>
        </header>
        <section v-if="failureSummary" class="report-failure-summary" aria-label="失败摘要与下一步">
          <div class="report-failure-main">
            <h4>失败摘要</h4>
            <p class="report-failure-text">{{ failureSummary }}</p>
          </div>
          <div class="report-failure-next">
            <h4>下一步</h4>
            <p>{{ failureNextStep }}</p>
            <div class="report-actions">
              <el-button class="workspace-action-soft" size="small" :disabled="!canonical" @click="selectPane('history')">查看训练过程</el-button>
              <el-button class="workspace-action-soft" size="small" :disabled="!canonical" @click="selectPane('trace')">查看训练溯源</el-button>
            </div>
          </div>
        </section>
        <template v-if="activeMetricSource">
          <p class="report-badge">{{activeMetricSource.label}} · {{activeMetricSource.note}}</p>
          <div class="report-core-metrics">
            <div v-for="[label,key] in metricFields" :key="key" :class="{ 'is-missing': activeMetricSource.values[key]==null }">
              <span>{{label}}</span><strong>{{activeMetricSource.values[key]??'未提供'}}</strong>
            </div>
          </div>
          <p class="report-note">当前四项指标来自“{{activeMetricSource.label}}”。不同来源（归档模型、历史最佳、最终 Epoch、独立 Test）不可混合或直接替代。</p>
        </template>
        <p v-else class="report-note">本次记录未提供可用的核心指标；不会以 0 或推算值填充。</p>
      </section>
      <details v-if="pane==='overview'" class="report-panel report-deep-evidence">
        <summary>训练状态、计时与执行记录</summary>
        <section class="report-record">
        <h3>{{states[report.state]||report.state}}</h3>
        <p v-if="report.message">{{report.message}}</p>
        <ReadOnlyFacts compact two-column :truncate="['训练快照','数据集修订']" :fields="[
          ['记录来源',reportSources[report.source||'']||report.source],
          ['任务状态',typeof report.result?.status==='string'?statusText(report.result.status):undefined],
          ['当前执行尝试',report.result?.attempt],
          ['最终 Epoch',report.result?.final_epoch],
          ['请求 Epoch',report.result?.requested_epochs],
          ['最佳 Epoch',report.result?.best_epoch],
          ['训练结果',outcomeText(typeof report.result?.training_outcome==='string'?report.result.training_outcome:undefined)],
          ['开始时间',report.result?.started_at?dateText(report.result.started_at):undefined],
          ['完成时间',report.result?.finished_at?dateText(report.result.finished_at):undefined],
          ['训练耗时',report.result?.elapsed_seconds!=null?durationText(report.result.elapsed_seconds):undefined],
          ['失败记录',report.result?.error],
          ['早停原因',report.result?.early_stopping_reason],
          ['质量门禁',report.result?.quality_gate_reason],
          ['训练快照',report.result?.snapshot_id],
          ['数据集修订',report.result?.dataset_revision_id],
        ]"/>
        <h4>训练计时</h4>
        <ReadOnlyFacts compact two-column :fields="timingFacts"/>
        <p class="report-note">自然经过时间包含排队与等待；有效训练时间只统计 Trainer 记录的实际训练秒数，记录不完整时不做补齐。</p>
        </section>
      </details>
      <details v-if="pane==='overview'&&credibility" class="report-panel credibility-panel" aria-label="指标可信度提示">
        <summary><strong>指标可信度提示</strong></summary>
        <p>Val mAP50 记录为 {{credibility.display}}，接近满分。高 mAP 不等于现场可用：</p>
        <ul><li v-for="note in credibility.notes" :key="note">{{note}}</li></ul>
        <p class="report-note">当前 Val、已记录最佳结果与独立 Test 是不同基准，不能互相替代或直接比较。</p>
      </details>
      <section v-if="pane==='overview'&&report.history?.length" class="report-panel report-trend-panel" aria-label="主要训练趋势">
        <h3>训练趋势</h3>
        <NativeReportCharts :history="report.history"/>
        <p v-if="report.history_has_next" class="report-note">当前趋势仅覆盖已读取的 Epoch 页；更多记录在“训练过程”按页读取。</p>
      </section>
      <section v-if="pane==='overview'" class="report-panel" aria-label="模型产物和 Checkpoint">
        <h3>模型产物与 Checkpoint</h3>
        <p v-if="!canonical">报告未关联正式算法版本，暂无可读取的版本产物。</p>
        <p v-else-if="traceBusy" role="status">正在读取版本产物。</p>
        <p v-else-if="traceError" role="alert">版本产物读取失败。<el-button link @click="loadTrace">重试</el-button></p>
        <template v-else-if="trace">
          <ul v-if="trace.artifacts.items.length" class="report-artifacts">
            <li v-for="artifact in trace.artifacts.items" :key="artifact.artifact_id">
              <strong>{{artifact.file_name||artifact.artifact_id}}</strong>
              <span>{{artifact.artifact_kind}}<template v-if="artifact.storage_status"> · {{artifact.storage_status}}</template></span>
            </li>
          </ul>
          <p v-else>正式版本未登记产物。</p>
          <p v-if="trace.artifacts.truncated">当前仅展示已读取的产物摘要。</p>
          <el-button class="workspace-action-soft" @click="openVersionAndProducts">查看正式版本与产物</el-button>
        </template>
        <div class="report-actions" v-if="selection?.jobId">
          <span role="status">{{checkpointText}}</span>
          <el-button :loading="reads.busy.checkpoint" @click="readCheckpoint">核验 Checkpoint</el-button>
        </div>
        <p v-if="reads.errors.checkpoint" role="alert">Checkpoint 读取失败：{{reads.errors.checkpoint}}</p>
      </section>
      <details v-if="pane==='overview'" class="report-panel report-deep-evidence">
        <summary>冻结样本分布与完整技术证据</summary>
        <section class="report-panel" aria-label="全部指标来源">
          <h3>全部指标来源</h3>
          <div class="report-grid report-metric-grid">
            <section><h3>Val 指标</h3><ReadOnlyFacts compact :fields="metricFields.map(([label,key])=>[label,report?.val_metrics?.[key]])"/></section>
            <section><h3>独立 Test 指标</h3><ReadOnlyFacts compact :fields="[['正式评测状态',statusText(report.test_status)],...metricFields.map(([label,key]):[string,unknown]=>[label,report?.test_metrics?.[key]])]"/></section>
          </div>
        </section>
        <section class="report-panel result-summary" aria-label="训练结果摘要">
          <header class="summary-heading"><h3>训练结果摘要</h3><span class="report-badge">最佳 Epoch、最终 Epoch 与独立 Test 分开记录</span></header>
          <div class="summary-metrics">
            <section class="summary-metric" data-metric="test"><span class="summary-metric-title">独立 Test</span><p class="summary-status">{{ statusText(report.test_status)||'未提供' }}</p><ReadOnlyFacts compact :fields="metricFields.map(([label,key])=>[label,report?.test_metrics?.[key]])"/></section>
            <section class="summary-metric" data-metric="best"><span class="summary-metric-title">{{ bestMetricTitle }}</span><p class="summary-status">{{ bestEpochText }}</p><ReadOnlyFacts compact :fields="metricFields.map(([label,key])=>[label,report?.best_metrics?.[key]])"/></section>
            <section class="summary-metric" data-metric="final"><span class="summary-metric-title">最终 Epoch</span><p class="summary-status">{{ finalEpoch==null?'未提供':'Epoch '+finalEpoch }}</p><ReadOnlyFacts compact :fields="metricFields.map(([label,key])=>[label,report?.final_metrics?.[key]])"/></section>
          </div>
          <div v-if="report.model_binding" class="weight-summary" aria-label="best.pt 与 last.pt 保存摘要">
            <div class="weight-summary-card"><span>归档 best.pt</span><strong>{{ report.model_binding.best?.file_name||'未提供' }}</strong><small>Epoch {{ report.model_binding.best?.checkpoint_epoch??'未提供' }} · {{ phaseText(report.model_binding.best?.phase) }} · {{ bindingText(report.model_binding.best?.identity||report.model_binding.identity) }}</small></div>
            <div class="weight-summary-card"><span>最近 last.pt</span><strong>{{ report.model_binding.last?.file_name||'未提供' }}</strong><small>Epoch {{ report.model_binding.last?.checkpoint_epoch??'未提供' }} · {{ phaseText(report.model_binding.last?.phase) }} · {{ bindingText(report.model_binding.last?.identity||report.model_binding.identity) }}</small></div>
          </div>
        </section>
        <section>
        <h3>冻结快照的样本分布</h3>
        <template v-if="report.fixed_zip_split">
          <h4>按 ZIP 来源固定划分</h4>
          <template v-if="report.fixed_zip_split.state==='VERIFIED'">
            <ReadOnlyFacts compact :truncate="['输入冻结摘要']" :fields="[['Train',report.fixed_zip_split.counts?.train],['Val',report.fixed_zip_split.counts?.validation],['Test',report.fixed_zip_split.counts?.test],['输入冻结摘要',report.fixed_zip_split.input_freeze_id]]"/>
            <details><summary>ZIP 来源规则</summary><ReadOnlyFacts compact :fields="Object.entries(report.fixed_zip_split.sources||{}).map(([job,source])=>[job,source.rule_digest])"/></details>
          </template>
          <p v-else>固定划分冻结证据不可用</p>
        </template>
        <ReadOnlyFacts v-if="Object.keys(report.sample_distribution||{}).length" compact
          :fields="Object.entries(report.sample_distribution||{}).map(([role,counts])=>[role,`正样本 ${counts.positive} · 已确认负样本 ${counts.confirmed_negative}`])"/>
        <p v-else>暂无可核验的分角色统计。</p>
      </section>
      <div v-if="pane==='overview'" class="report-grid">
        <section class="report-panel"><h3>训练参数</h3><h4>请求配置</h4><ReadOnlyFacts compact :fields="Object.keys(report.configuration||{}).length?Object.entries(report.configuration||{}):[['参数记录',null]]"/><h4>实际执行参数</h4><ReadOnlyFacts compact :fields="Object.keys(report.actual_parameters||{}).length?Object.entries(report.actual_parameters||{}):[['参数记录',null]]"/><template v-if="Object.keys(report.historical_parameters||{}).length"><h4>历史参数（来源未标注）</h4><ReadOnlyFacts compact :fields="Object.entries(report.historical_parameters||{})"/></template></section>
        <section class="report-panel"><h3>可信度与质量诊断</h3><ReadOnlyFacts compact :fields="[['质量状态',qualityText(report.quality_status)],...Object.entries(report.credibility||{})]"/><ul v-if="report.warnings?.length"><li v-for="(warning,index) in report.warnings" :key="index">{{warning}}</li></ul></section>
        <section v-if="Object.keys(report.best_metrics||{}).length" class="report-panel report-best-metric"><h3>{{ bestMetricTitle }}{{ bestEpochSuffix }}</h3><ReadOnlyFacts compact :fields="metricFields.map(([label,key])=>[label,report?.best_metrics?.[key]])"/><p class="report-note">这是记录中的最佳 Epoch 结果，不是最终 Epoch 指标，也不是独立 Test 结果。</p><p v-if="archivedBasis" class="report-note">指标来自对最终归档权重的真实验证；归档 Epoch 取自实际写入 best.pt 的 checkpoint，不是 EarlyStopping 的停止轮次。</p><p v-if="archivedBasis&&bestMetricEpoch==null" class="report-note">归档 best.pt 的保存轮次未绑定，保持未知；未使用历史最佳或 EarlyStopping 轮次填充。</p><p v-else-if="report.model_binding?.identity&&report.model_binding.identity!=='recorded_save'" class="report-note">归档权重未绑定到已记录的保存轮次：最佳归档轮次保持未知，未回退使用 EarlyStopping 轮次。</p></section>
        <section v-if="pane==='overview'&&report.model_binding" class="report-panel" aria-label="归档模型绑定证据"><h3>归档模型绑定证据</h3><ReadOnlyFacts compact two-column :fields="[['指标来源',bindingText(report.model_binding.basis)],['当前执行尝试',report.model_binding.current_attempt],['归档身份',bindingText(report.model_binding.identity)],['归档阶段',phaseText(report.model_binding.archived_phase)],['归档文件',report.model_binding.best?.file_name],['归档大小（字节）',report.model_binding.best?.size_bytes],['保存轮次',report.model_binding.best?.checkpoint_epoch],['保存阶段',phaseText(report.model_binding.best?.phase)],['保存 Fitness',report.model_binding.best?.checkpoint_fitness],['最近权重',report.model_binding.last?.file_name],['最近权重身份',bindingText(report.model_binding.last?.identity)],['最近权重保存轮次',report.model_binding.last?.checkpoint_epoch],['最近权重保存阶段',phaseText(report.model_binding.last?.phase)],['最近权重保存 Fitness',report.model_binding.last?.checkpoint_fitness]]"/><p v-if="report.model_binding.best?.rewritten_by_final_eval" class="report-note">归档权重是 final_eval 对 best.pt 做优化器剥离后的副本；保存轮次来自其原始记录保存，不是从文件元数据推断。</p><p v-else-if="report.model_binding.best?.rewritten_after_save" class="report-note">归档权重是硬化最终校验流程对 best.pt 做优化器剥离后的副本（权重未变）；保存轮次来自同路径最后一次记录的保存。</p><p v-if="report.model_binding.last?.rewritten_by_final_eval" class="report-note">最近权重是 final_eval 对 last.pt 做优化器剥离后的副本；保存轮次来自其原始记录保存。</p><p v-else-if="report.model_binding.last?.rewritten_after_save" class="report-note">最近权重是硬化最终校验流程对 last.pt 做优化器剥离后的副本（权重未变）；保存轮次来自同路径最后一次记录的保存。</p><details v-if="report.model_binding.history_best"><summary>训练过程历史最高指标（不等同于归档模型指标）</summary><ReadOnlyFacts :fields="[['历史最高 Epoch',report.model_binding.history_best?.epoch],['历史最高阶段',phaseText(report.model_binding.history_best?.phase)],['历史最高 Fitness',report.model_binding.history_best?.fitness]]"/></details><details v-if="report.model_binding.attempt_history?.length"><summary>历史执行尝试（不并入当前 attempt 指标）</summary><ul class="report-checkpoints"><li v-for="(row,index) in report.model_binding.attempt_history" :key="index">第 {{row.attempt}} 次 · 最佳 Epoch {{row.best_epoch??'未提供'}} · 归档 Epoch {{row.best_checkpoint_epoch??'未提供'}} · Fitness {{row.best_epoch_fitness??'未提供'}}</li></ul></details><details v-if="report.model_binding.phase_checkpoints?.length"><summary>各阶段真实保存记录</summary><ul class="report-checkpoints"><li v-for="(row,index) in report.model_binding.phase_checkpoints" :key="index">Epoch {{row.epoch}} · {{phaseText(row.phase)}} · Fitness {{row.fitness??'未提供'}} · {{row.accepted_as_best?'已作为最佳':'较弱阶段未覆盖最佳'}}</li></ul></details></section>
        <section v-if="Object.keys(report.final_metrics||{}).length" class="report-panel report-final-metric"><h3>最终 Epoch 记录<template v-if="report.result?.final_epoch!=null">（Epoch {{report.result.final_epoch}}）</template></h3><ReadOnlyFacts compact :fields="metricFields.map(([label,key])=>[label,report?.final_metrics?.[key]])"/><p v-if="report.result?.best_epoch!=null&&report.result?.final_epoch!=null&&report.result.best_epoch!==report.result.final_epoch">最佳 Epoch 与最终 Epoch 不同；两者指标分别取自各自已记录的 Epoch 行。</p></section>
        <section v-if="report.metric_source==='missing'" class="report-panel report-missing-metric"><h3>指标记录</h3><p>该任务没有记录可用的最佳或最终指标（未提供）。缺失不等于指标为 0。</p></section>
        <section v-if="report.result" class="report-panel"><h3>最终训练结果</h3><ReadOnlyFacts compact two-column :fields="[['状态',statusText(typeof report.result.status==='string'?report.result.status:undefined)],['完成原因',completionText(typeof report.result.completion_reason==='string'?report.result.completion_reason:undefined)],['完成 Epoch',report.result.completed_epochs],['请求 Epoch',report.result.requested_epochs],['最佳 Epoch',report.result.best_epoch],['错误',report.result.error]]"/><p>这里是最终训练结果，不是最终 epoch 的指标快照；最终 epoch 指标以上方最终 Epoch 记录为准。</p></section>
      </div>
        <section class="report-panel" aria-label="版本保存指标">
          <h3>版本保存指标</h3>
          <p v-if="!canonical">此报告未绑定算法版本。</p>
          <p v-else-if="traceError" role="alert">版本保存指标读取失败：{{traceError}} <el-button link type="primary" @click="loadTrace">重试</el-button></p>
          <p v-else-if="traceBusy" role="status">正在读取已绑定版本。</p>
          <ReadOnlyFacts v-else-if="trace?.version.metrics&&Object.keys(trace.version.metrics).length" compact :fields="metricFields.map(([label,key])=>[label,trace?.version.metrics?.[key]])"/>
          <p v-else>已绑定版本未提供保存指标。</p>
        </section>
      </details>
      <section v-else-if="pane==='history'" class="report-panel">
        <h3>已记录训练过程</h3>
        <el-empty v-if="!report.history?.length" description="当前页没有已记录的 Epoch"/>
        <NativeReportCharts v-else :history="report.history"/>
        <el-table v-if="report.history?.length" :data="report.history" max-height="360" empty-text="当前页没有已记录的 Epoch">
          <el-table-column v-for="[key,label] in [['epoch','Epoch'],['precision','Precision'],['recall','Recall'],['map50','mAP50'],['map50_95','mAP50-95'],['box_loss','Train box loss'],['val_box_loss','Val box loss'],['duration_seconds','耗时（秒）']]" :key="key" :label="label" min-width="105"><template #default="{row}">{{row[key]??'未提供'}}</template></el-table-column>
        </el-table>
        <div class="report-actions"><el-button :disabled="offset===0||reads.busy.report" @click="page(Math.max(0,offset-100))">上一页 Epoch</el-button><span>偏移 {{offset}} / {{report.history_total??'未提供'}}</span><el-button :disabled="!report.history_has_next||reads.busy.report" @click="page(offset+100)">下一页 Epoch</el-button></div>
      </section>
      <section v-else-if="pane==='samples'" class="report-panel" aria-label="样本诊断">
        <h3>已记录的问题与异常</h3>
        <ReadOnlyFacts compact two-column :fields="[['任务状态',statusText(typeof report.result?.status==='string'?report.result.status:undefined)],['失败记录',report.result?.error],['早停原因',report.result?.early_stopping_reason],['质量门禁',report.result?.quality_gate_reason],['训练结果',outcomeText(typeof report.result?.training_outcome==='string'?report.result.training_outcome:undefined)],['质量状态',qualityText(report.quality_status)]]"/>
        <ul v-if="report.warnings?.length" class="report-warnings"><li v-for="(warning,index) in report.warnings" :key="index">{{warning}}</li></ul>
        <p v-if="Object.keys(report.credibility||{}).length" class="report-note">可信度诊断字段见“训练概况”中的可信度与质量诊断分区；本页只汇总可执行的问题线索。</p>
        <h3>进入样本与后续处理</h3>
        <ReadOnlyFacts v-if="Object.keys(report.evaluation_summary||{}).length" compact :fields="[['评测状态',statusText(typeof report.evaluation_summary?.status==='string'?report.evaluation_summary.status:undefined)],['评测图片数',report.evaluation_summary?.image_count],['GT 框数',report.evaluation_summary?.ground_truth_box_count],['预测框数',report.evaluation_summary?.prediction_box_count],['已记录误差样本',report.evaluation_summary?.error_sample_count],['历史独立性',report.evaluation_summary?.historical_independence]]"/>
        <p v-else class="report-note">该任务没有已记录的独立评测计数（未提供）；缺失不代表误差样本为 0。</p>
        <p class="report-note">FP/FN、低置信度、类别退化与冻结图片证据在“独立评测”中按真实评测结果展示；困难样本、采纳与补数在“困难样本与继续训练”中处理。</p>
        <div class="report-actions">
          <el-button class="workspace-action-soft" :disabled="!canonical" @click="openIteration">进入困难样本与继续训练</el-button>
          <el-button :disabled="!canonical" @click="openSamples('tp')">查看 TP 正确识别样本</el-button>
          <el-button :disabled="!canonical" @click="openSamples('fp')">查看 FP 误检样本</el-button>
          <el-button :disabled="!canonical" @click="openSamples('fn')">查看 FN 漏检样本</el-button>
        </div>
        <p v-if="report.test_status==='not_generated'" class="report-note">该任务没有独立 Test 评测记录，因此没有 Test 侧的 FP/FN 证据；正式 Test 不会因困难样本被重新用于训练。</p>
      </section>
      <section v-else-if="pane==='trace'" class="report-panel" aria-label="训练溯源">
        <div class="trace-grid">
          <section class="trace-card" aria-label="身份与来源"><div class="trace-card-heading"><h3>身份与来源</h3><el-button v-if="report&&selection?.jobId" class="workspace-action-soft" tag="a" :href="router.resolve(receiptTarget).href" @click="visitReceipt">查看模型初始化回执</el-button></div><ReadOnlyFacts compact two-column :truncate="['任务','训练快照','数据集修订']" :fields="[['记录来源',reportSources[report.source||'']||report.source],['任务',selection?.jobId],['算法',canonical?.algorithmId],['版本',canonical?.versionId],['训练快照',report.result?.snapshot_id],['数据集修订',report.result?.dataset_revision_id],['固定 ZIP 划分',fixedSplitText(report.fixed_zip_split?.state)]]"/></section>
          <section class="trace-card" aria-label="冻结数据与评测基准"><h3>冻结数据与评测基准</h3><ReadOnlyFacts compact two-column :truncate="['输入冻结摘要']" :fields="[['Train/Val/Test 来源',report.fixed_zip_split?'按 ZIP 来源固定划分':(Object.keys(report.sample_distribution||{}).length?'按冻结快照样本角色':'未记录')],['输入冻结摘要',report.fixed_zip_split?.input_freeze_id],['独立 Test 评测状态',statusText(report.test_status)||'未提供']]"/></section>
        </div>
        <el-alert v-if="traceError" :title="traceError" type="error" :closable="false"/>
        <el-skeleton v-if="traceBusy&&!trace" :rows="3" animated/>
        <template v-else-if="trace">
          <p v-if="topLevelVersionRelations.length&&lineageFacts.length" class="report-note trace-provenance-note">版本关系来自版本记录，训练基座来自训练溯源。</p>
          <div v-if="topLevelVersionRelations.length||lineageFacts.length" class="trace-grid" :class="{'trace-grid-single':!(topLevelVersionRelations.length&&lineageFacts.length)}">
            <section v-if="topLevelVersionRelations.length" class="trace-card" aria-label="版本关系"><h3>版本关系</h3>
              <ReadOnlyFacts compact two-column :truncate="['记录父版本 ID','记录基础版本 ID']" :fields="topLevelVersionRelations"/>
              <div v-if="trace.version.parent_version_id||trace.version.base_version_id" class="report-actions">
 <el-button v-if="trace.version.parent_version_id&&canonical" class="workspace-action-soft" @click="openReportVersion(String(trace.version.parent_version_id))">查看记录父版本报告</el-button>
 <el-button v-if="trace.version.base_version_id&&canonical" class="workspace-action-soft" @click="openReportVersion(String(trace.version.base_version_id))">查看记录基础版本报告</el-button>
              </div>
            </section>
            <section v-if="lineageFacts.length" class="trace-card" aria-label="版本血缘"><h3>版本血缘</h3>
              <ReadOnlyFacts compact two-column :truncate="['训练基座版本 ID','主产物 SHA256']" :fields="lineageFacts"/>
            </section>
          </div>
          <p v-if="!lineageFacts.length" class="report-note trace-lineage-missing">{{lineageMissingNote}}</p>
        </template>
        <p v-else-if="!traceError" class="report-note">尚未读取版本血缘；打开本页按需读取一次，不扫描历史版本。</p>
        <section class="trace-card"><h3>后续证据链</h3>
          <div class="report-actions">
 <el-button v-if="canonical" class="workspace-action-soft" @click="tab('evaluation')">独立评测</el-button>
            <el-button v-if="canonical" class="workspace-action-soft" @click="openReportConversions(canonical.versionId)">转换记录</el-button>
            <el-button v-if="canonical" class="workspace-action-soft" @click="openReportDelivery(canonical.versionId)">交付记录</el-button>
          </div>
        </section>
      </section>
    </template>
    <el-empty v-else-if="selection&&!selection.jobId" description="此版本没有已绑定的训练任务报告"/>
   </div>
  </section>
</template>

<style scoped>
.report-artifacts{list-style:none;padding:0;margin:0 0 8px}
.report-artifacts li{display:flex;justify-content:space-between;flex-wrap:wrap;gap:4px 12px;padding:7px 0;overflow-wrap:anywhere}
.report-artifacts span{color:var(--workspace-muted)}

.native-report{min-width:0}.report-scroll{min-width:0}.native-report.embedded{display:flex;flex-direction:column;flex:1 1 auto;min-height:0;max-height:100%;overflow:hidden}.native-report.embedded>.report-heading,.native-report.embedded>.report-tabs{flex:0 0 auto}.native-report.embedded>.report-scroll{flex:1 1 auto;min-height:0;overflow:auto;overscroll-behavior:contain;padding-right:2px}
:global(.el-dialog.training-report-dialog){max-height:calc(100dvh - 32px);display:flex;flex-direction:column;overflow:hidden}
:global(.el-dialog.training-report-dialog > .el-dialog__header),:global(.el-dialog.training-report-dialog > .el-dialog__footer){flex:0 0 auto}
:global(.el-dialog.training-report-dialog > .el-dialog__body){display:flex;flex-direction:column;flex:1 1 auto;min-height:0;overflow:hidden}
.report-heading{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}.report-heading h2{margin:0;font-size:20px;line-height:1.25}.report-context{margin:0;color:var(--workspace-muted);font-size:12px}.report-context strong{font-weight:600;color:var(--workspace-ink)}
.report-actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.report-actions :deep(.el-input){max-width:190px}.report-actions :deep(.el-button){margin-left:0}.report-tabs{margin:12px 0}
.report-evaluation-cache{min-width:0}
.report-metric-panel{background:var(--ui-surface);border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-panel);padding:16px}
.report-metric-head{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;flex-wrap:wrap}
.report-metric-head h3{margin:0;font-size:16px}
.report-metric-head p{margin:3px 0 0;color:var(--ui-text-secondary);font-size:12px}
.report-core-metrics{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin:8px 0}
.report-core-metrics>div{min-width:0;padding:8px 10px;border:1px solid var(--ui-border-soft);border-radius:10px;background:var(--ui-field-bg)}
.report-core-metrics span{display:block;color:var(--ui-text-secondary);font-size:12px}
.report-core-metrics strong{display:block;margin-top:4px;font-size:22px;font-weight:600;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
.report-core-metrics>div.is-missing{padding:8px 10px;background:transparent;border-style:dashed}
.report-core-metrics>div.is-missing strong{font-size:13px;font-weight:500;margin-top:2px;color:var(--ui-text-secondary)}
.report-metric-panel .report-failure-summary{display:grid;grid-template-columns:minmax(0,1.25fr) minmax(0,1fr);gap:12px;margin:8px 0 10px;padding:8px 10px;border:1px solid var(--el-color-warning-light-5);border-left:3px solid var(--el-color-danger);border-radius:8px;background:var(--el-fill-color-lighter)}
.report-metric-panel .report-failure-summary h4{margin:0 0 2px;font-size:12px;color:var(--ui-text-secondary);font-weight:600}
.report-failure-summary p{margin:0;font-size:13px;line-height:1.55;overflow-wrap:anywhere}
.report-failure-text{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.report-failure-next .report-actions{margin-top:5px}
.report-failure-next :deep(.el-button){margin-left:0}
@media(max-width:900px){.report-metric-panel .report-failure-summary{grid-template-columns:minmax(0,1fr)}}
.report-deep-evidence>summary{cursor:pointer;list-style:none;display:flex;align-items:center;justify-content:space-between;gap:12px;color:var(--ui-text-secondary);font-size:13px;font-weight:600}
.report-deep-evidence>summary::after{content:"展开";color:var(--ui-primary-strong);font-size:12px}
.report-deep-evidence[open]>summary{margin-bottom:12px}
.report-deep-evidence[open]>summary::after{content:"收起"}
.report-deep-evidence>summary::-webkit-details-marker{display:none}
.report-trend-panel :deep(.report-charts){min-height:320px}
@media(max-width:700px){.report-core-metrics{grid-template-columns:repeat(2,minmax(0,1fr))}}
.report-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr));gap:12px}.report-panel{min-width:0;background:var(--workspace-surface);border-radius:var(--workspace-radius);padding:14px 16px;margin-bottom:12px}.report-grid .report-panel{margin:0}.report-panel h3{margin:0 0 8px;font-size:15px;line-height:1.35}.report-panel h4{margin:12px 0 4px;font-size:13px;color:var(--workspace-muted);font-weight:600}.report-panel .report-actions{margin-top:10px}
.report-note{margin:8px 0;font-size:12px;color:var(--workspace-muted,#52525b)}
.credibility-panel{border-color:var(--el-color-warning-light-5);background:var(--el-color-warning-light-9)}
.credibility-panel ul{margin:6px 0;padding-left:20px;font-size:13px;line-height:1.7}
.report-warnings{margin:8px 0;padding-left:20px;font-size:13px;color:var(--el-color-warning);line-height:1.7}
.report-checkpoints{margin:8px 0;padding-left:20px;font-size:13px;line-height:1.8;color:var(--workspace-muted)}
.report-metric-grid{grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin-block:var(--ui-space-2)}
.report-metric-grid .report-panel{border:1px solid var(--workspace-line);padding:9px 10px}
@media(max-width:900px){.report-metric-grid{grid-template-columns:minmax(0,1fr)}}
.report-metric-grid h3{margin:0 0 var(--ui-space-2)}
.report-metric-grid :deep(dd){font-variant-numeric:tabular-nums}
.report-best-metric{border-left:3px solid var(--ui-primary);}
.report-final-metric{border-left:3px solid var(--ui-border);}
.report-missing-metric{border-style:dashed;background:var(--el-fill-color-lighter);}
.report-record .report-fact-group{display:grid;gap:2px}
.report-tabs{border-bottom:1px solid var(--workspace-line);gap:6px 14px}
.report-tabs :deep(.el-button){border-radius:0;border-bottom:2px solid transparent;white-space:nowrap}
.report-tabs :deep(.el-button[aria-current=page]){color:var(--ui-primary-strong);border-bottom-color:var(--ui-primary);font-weight:650}
.report-tabs>a{margin-inline-start:auto;white-space:nowrap}
.credibility-panel>summary{cursor:pointer;color:var(--workspace-ink);font-weight:600}
.report-menu{display:grid;gap:10px;min-width:0}
.result-summary{padding:12px 14px}
.summary-heading{display:flex;justify-content:space-between;align-items:baseline;gap:10px;flex-wrap:wrap;margin-bottom:8px}
.summary-heading h3{margin:0}
.report-badge{font-size:11.5px;color:var(--workspace-muted);line-height:1.4}
.summary-metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:8px}
.summary-metric{min-width:0;border:1px solid var(--workspace-line);border-radius:7px;padding:8px 10px;background:var(--workspace-page,#f7f8fa)}
.summary-metric-title{display:block;margin:0;font-size:12px;color:var(--workspace-muted)}
.summary-status{margin:2px 0 4px;font-size:12.5px;font-weight:600;color:var(--workspace-ink)}
.weight-summary{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-top:8px}
.weight-summary-card{display:grid;gap:2px;min-width:0;padding:7px 10px;border-left:3px solid var(--ui-primary);background:var(--workspace-page,#f7f8fa);border-radius:0 6px 6px 0;font-size:12px}
.weight-summary-card>span{font-size:11.5px;color:var(--workspace-muted)}
.weight-summary-card strong{font-size:12.5px;overflow-wrap:anywhere}
.weight-summary-card small{color:var(--workspace-muted);line-height:1.45;overflow-wrap:anywhere}
.trace-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-bottom:10px}
.trace-grid.trace-grid-single{grid-template-columns:minmax(0,1fr)}
.trace-provenance-note{margin-top:0}
.trace-card{min-width:0;border:1px solid var(--workspace-line);border-radius:7px;padding:10px 12px;background:var(--workspace-page,#f7f8fa)}
.trace-card h3{margin:0 0 6px;font-size:14px}
.trace-card-heading{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:6px}
.trace-card-heading h3{margin:0}
.trace-card-heading .el-button{margin:0}
.trace-card .report-actions{margin-top:6px}
@media(max-width:900px){.trace-grid,.weight-summary{grid-template-columns:minmax(0,1fr)}}
</style>
