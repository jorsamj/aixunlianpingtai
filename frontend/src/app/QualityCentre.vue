<script setup lang="ts">
import {computed,defineAsyncComponent,onMounted,ref} from 'vue';
import {useRoute,useRouter} from 'vue-router';
import {Edit} from '@element-plus/icons-vue';
import QualityCheckChart from './QualityCheckChart.vue';
import SmartAudit from './SmartAudit.vue';
import TaskStatusTag from '../components/TaskStatusTag.vue';
import {trainingReaderApi,type TaskPage} from '../api/training-reader';
import {useReadScope} from '../composables/useReadScope';
import {request} from './http';
import {legacyUrl} from './navigation';
const NativeTrainingReport=defineAsyncComponent(()=>import('./NativeTrainingReport.vue'));

const {projectId}=defineProps<{projectId:string}>();
const route=useRoute(),router=useRouter();
const params={projectId};
const root=encodeURIComponent(projectId);
const legacyAdvancedHref=computed(()=>`${legacyUrl(projectId,'质量中心')}&quality_tab=advanced`);
const reads=useReadScope(new AbortController());
const training=trainingReaderApi({projectId,get:request,memory:{}});
const reportTarget=computed<{jobId?:string;algorithmId?:string;versionId?:string}|null>(()=>{
  const jobId=typeof route.query.report==='string'&&route.query.report?route.query.report:undefined;
  const versionId=typeof route.query.report_version==='string'&&route.query.report_version?route.query.report_version:undefined;
  const algorithmId=typeof route.query.report_algorithm==='string'&&route.query.report_algorithm?route.query.report_algorithm:undefined;
  return jobId||versionId?{jobId,algorithmId,versionId}:null;
});
const reportKey=computed(()=>reportTarget.value?[reportTarget.value.jobId||'',reportTarget.value.algorithmId||'',reportTarget.value.versionId||'',String(route.query.report_tab||''),String(route.query.view||''),String(route.query.issue||'')].join('|'):'');
let reportReturnFocus:HTMLElement|null=null;
function reportBaseQuery(){
  const query={...route.query};
  for(const key of ['report','report_algorithm','report_version','report_tab','view','issue'])delete query[key];
  return query;
}
function openTaskReport(row:Record<string,unknown>,event?:MouseEvent){
  if(typeof row.report_job_id!=='string'||!row.report_job_id)return;
  reportReturnFocus=event?.currentTarget instanceof HTMLElement?event.currentTarget:null;
  void router.push({name:'quality-centre',params,query:{...reportBaseQuery(),tab:'training',report:row.report_job_id,
    ...(typeof row.algorithm_id==='string'?{report_algorithm:row.algorithm_id}:{})}});
}
function openVersionReport(row:Record<string,unknown>,view:string,issue?:string,event?:MouseEvent){
  if(typeof row.algorithm_id!=='string'||typeof row.version_id!=='string')return;
  reportReturnFocus=event?.currentTarget instanceof HTMLElement?event.currentTarget:null;
  void router.push({name:'quality-centre',params,query:{...reportBaseQuery(),tab:'training',
    report_algorithm:row.algorithm_id,report_version:row.version_id,report_tab:'evaluation',view,
    ...(issue?{issue}:{})}});
}
function closeReport(){void router.replace({name:'quality-centre',params,query:reportBaseQuery()})}
function changeReportJob(jobId:string){
  if(!jobId)return;
  void router.replace({name:'quality-centre',params,query:{...reportBaseQuery(),tab:'training',report:jobId,
    ...(reportTarget.value?.algorithmId?{report_algorithm:reportTarget.value.algorithmId}:{})}});
}
function viewReportTask(id:string){
  if(id)void router.push({name:'training-tasks',params,query:{task:id,detail:'data',kind:'TRAINING'}});
}
function openReportVersion(versionId:string,emittedAlgorithmId?:string){
  const algorithmId=emittedAlgorithmId||reportTarget.value?.algorithmId;if(!algorithmId)return;
  void router.push({name:'algorithms',params,query:{algorithm:algorithmId,version:versionId}});
}
function openReportConversions(versionId:string,emittedAlgorithmId?:string){
  const algorithmId=emittedAlgorithmId||reportTarget.value?.algorithmId;if(!algorithmId)return;
  void router.push({name:'algorithms',params,query:{algorithm:algorithmId,version:versionId,conversions:versionId}});
}
function openReportDelivery(versionId:string,emittedAlgorithmId?:string){
  const algorithmId=emittedAlgorithmId||reportTarget.value?.algorithmId;if(!algorithmId)return;
  void router.push({name:'algorithms',params,query:{algorithm:algorithmId,version:versionId,delivery_version:versionId}});
}
function reportClosed(){
  const target=reportReturnFocus;reportReturnFocus=null;
  if(target?.isConnected)target.focus();
}
interface Material {id:string;filename?:string;name?:string;split?:string;quality_status?:string;annotation_state?:string}
interface MaterialPage {items:Material[];next_cursor?:string}
interface Snapshot {ok:boolean;project:{id:string};material_summary:{total:number;annotated:number;boxes:number};generated_at:string}
interface Quality {count:number;score:number;warnings?:string[];scores:Record<string,number>;split_counts:Record<string,number>;label_images:Record<string,number>}
const filters=[{id:'issue',label:'质量问题'},{id:'pending_decision',label:'待处理'},{id:'processed',label:'已处理'},{id:'',label:'全部'}];
const annotationLabels:Record<string,string>={annotated:'已标注',unannotated:'未标注',confirmed_empty:'已确认无目标',partial:'范围不完整',needs_review:'待审核'};
const purposeLabels:Record<string,string>={train:'训练',val:'验证',test:'独立测试',unassigned:'未分配'};
function annotationStateText(value?:string){return value?annotationLabels[value]||'状态待核验':'未提供'}
function purposeText(value?:string){return value?purposeLabels[value]||'待核验':'未提供'}
const filter=ref('issue'),page=ref<MaterialPage>(),summary=ref<Snapshot>(),tasks=ref<TaskPage>(),quality=ref<Quality>();
const tab=ref(route.query.tab==='issues'||route.query.tab==='training'||route.query.tab==='audit'?route.query.tab:'overview');
const cursor=ref('');
// Explicit return path for every drill-down. Links only: no sample is moved
// between splits and no training candidate is created from a Test sample here.
const backPath=(name:'quality-centre',tabName:string)=>router.resolve({name,params,query:{tab:tabName}}).fullPath;
const issuesBack=backPath('quality-centre','issues');
const trainingBack=backPath('quality-centre','training');
function loadOverview(){
  return reads.run('summary',signal=>request<Snapshot>('/api/v53/bootstrap/snapshot?'+new URLSearchParams({preferred_project_id:projectId,core:'true'}),{signal}),value=>{
    if(value.ok!==true||value.project.id!==projectId)throw new Error('质量摘要项目不一致');
    summary.value=value;
  });
}
function reviewQuality(value:'issue'|'pending_decision'){
  filter.value=value;
  tab.value='issues';
  void router.replace({query:{...route.query,tab:'issues'}});
  void loadIssues();
}
function loadIssues(next=''){
  quality.value=undefined;
  reads.cancel('check');
  const query=new URLSearchParams({limit:'30',reader_view:'true'});
  if(filter.value)query.set('quality_status',filter.value);
  if(next)query.set('cursor',next);
  return reads.run('issues',signal=>request<MaterialPage>('/api/v61/projects/'+root+'/materials?'+query,{signal}),value=>{
    if(!Array.isArray(value.items)||value.items.length>30||value.items.some(row=>!row.id))throw new Error('素材质量分页无效');
    page.value=value;cursor.value=next;
  });
}
function checkVisible(){
  const ids=page.value?.items.map(row=>row.id)||[];
  if(!ids.length||ids.length>30||reads.busy.issues)return;
  return reads.run('check',signal=>request<{ok:boolean;quality:Quality}>('/api/v44/projects/'+root+'/data-quality',{
    method:'POST',signal,body:JSON.stringify({image_ids:ids,max_samples:ids.length}),
  }),value=>{if(value.ok!==true||!value.quality)throw new Error('质量检查证据缺失');quality.value=value.quality});
}
interface TrainingTrend {ok:boolean;project_id:string;window_days:number;counts:Record<string,number>;total:number;prepare_total?:number}
const trend=ref<TrainingTrend|null>(null);
const trendLabels:Record<string,string>={QUEUED:'排队',WAITING_RESOURCE:'等待资源',PREPARING:'准备',RUNNING:'运行中',
  PAUSED:'已暂停',AWAITING_CONFIRMATION:'等待确认',CANCEL_REQUESTED:'正在取消',CANCELLED:'已取消',
  FAILED:'失败',SUCCEEDED:'已完成',PARTIAL_SUCCESS:'部分成功',BLOCKED_BY_ENVIRONMENT:'环境阻断',BLOCKED_BY_HARDWARE:'硬件阻断'};
const trendParts=computed(()=>trend.value?Object.entries(trend.value.counts).filter(([,count])=>count>0)
  .sort((left,right)=>right[1]-left[1]).map(([status,count])=>({status,label:trendLabels[status]||status,count})):[]);
// Same bounded aggregation as the overview; never scans history or report files.
function loadTrend(){
  return reads.run('trend',signal=>request<TrainingTrend>(`/api/v62/projects/${encodeURIComponent(projectId)}/tasks/summary?days=7`,{signal}),value=>{
    if(value.ok!==true||value.project_id!==projectId)throw new Error('训练趋势响应身份不一致');
    trend.value=value;
  });
}
function loadTraining(){
  return reads.run('training',signal=>training.tasks({},signal),value=>{tasks.value=value});
}
function switchTab(value:string|number){
  void router.replace({query:{...route.query,tab:value==='overview'?undefined:String(value)}});
  if(value==='issues'&&!page.value)void loadIssues();
  if(value==='training'&&!tasks.value)void loadTraining();
}
onMounted(()=>{void loadOverview();switchTab(tab.value)});
</script>

<template>
  <section class="quality-centre">
    <header>
      <h2>标注与训练质量</h2>
      <div class="actions">
        <router-link :to="{name:'labels',params,query:{back:issuesBack}}">标签审计</router-link>
        <router-link :to="{name:'native-cleaning',params,query:{back:issuesBack}}">清洗与治理</router-link>
        <a :href="legacyAdvancedHref">高级评测</a>
        <router-link :to="{name:'mother-model-evaluation',params,query:{back:issuesBack}}">母模型评测</router-link>
        <router-link :to="{name:'scenario-validation',params,query:{back:issuesBack}}">场景实测任务</router-link>
      </div>
    </header>
    <el-tabs v-model="tab" @tab-change="switchTab">
      <el-tab-pane name="overview" label="质量概览">
        <div class="quality-summary-head"><h3>标注覆盖</h3><el-button :loading="reads.busy.summary" @click="loadOverview">刷新概况</el-button></div>
        <el-skeleton v-if="reads.busy.summary&&!summary" :rows="2" animated/>
        <el-alert v-if="reads.errors.summary" :title="reads.errors.summary" type="error" :closable="false">
          <el-button size="small" :loading="reads.busy.summary" @click="loadOverview">重试概况</el-button>
        </el-alert>
        <dl v-if="summary" class="measures">
          <div><dt>素材</dt><dd>{{summary.material_summary.total.toLocaleString()}}</dd></div>
          <div><dt>已标注</dt><dd>{{summary.material_summary.annotated.toLocaleString()}}</dd></div>
          <div><dt>标注框</dt><dd>{{summary.material_summary.boxes.toLocaleString()}}</dd></div>
        </dl>
        <div v-if="summary&&summary.material_summary.total>0" class="quality-coverage">
          <el-progress :percentage="Math.min(100,Math.round(summary.material_summary.annotated/summary.material_summary.total*100))" :stroke-width="6" aria-label="素材标注覆盖率"/>
          <small>已标注素材占当前项目素材的比例</small>
        </div>
        <div v-if="summary" class="quality-overview-links" aria-label="从质量问题进入素材列表">
          <span>进入当前项目素材列表：</span>
          <el-button class="workspace-action-soft" @click="reviewQuality('issue')">查看质量问题</el-button>
          <el-button class="workspace-action-secondary" @click="reviewQuality('pending_decision')">查看待处理</el-button>
        </div>
      </el-tab-pane>
      <el-tab-pane name="issues" label="素材与标注">
        <div class="tools">
          <el-select v-model="filter" aria-label="质量筛选" @change="loadIssues()">
            <el-option v-for="item in filters" :key="item.id" :label="item.label" :value="item.id"/>
          </el-select>
          <el-button :loading="reads.busy.issues" @click="loadIssues(cursor)">刷新</el-button>
          <el-button :loading="reads.busy.check" :disabled="!page?.items.length||reads.busy.issues" @click="checkVisible">检查本页素材</el-button>
          <span class="scope-note">仅检查当前页最多 30 张，不是全库审计</span>
        </div>
        <el-alert v-if="reads.errors.issues||reads.errors.check" :title="reads.errors.issues||reads.errors.check" type="error" :closable="false">
          <el-button size="small" :loading="reads.busy.issues" @click="loadIssues(cursor)">重试素材读取</el-button>
          <el-button v-if="page?.items.length" size="small" :loading="reads.busy.check" :disabled="reads.busy.issues" @click="checkVisible">重试本页检查</el-button>
        </el-alert>
        <el-table :data="page?.items||[]" v-loading="reads.busy.issues" row-key="id" empty-text="此范围暂无素材">
          <el-table-column label="素材" min-width="230"><template #default="{row}">{{row.filename||row.name||row.id}}</template></el-table-column>
          <el-table-column label="用途" min-width="100"><template #default="{row}"><span :title="row.split||'服务端未提供用途'">{{purposeText(row.split)}}</span></template></el-table-column>
          <el-table-column label="标注状态" min-width="120"><template #default="{row}"><span :title="row.annotation_state||'服务端未提供标注状态'">{{annotationStateText(row.annotation_state)}}</span></template></el-table-column>
          <el-table-column label="操作" min-width="180"><template #default="{row}">
            <el-button tag="router-link" class="workspace-action-soft" :icon="Edit" :to="{name:'formal-annotation',params,query:{image:row.id,quality_status:filter||undefined,back:issuesBack}}">标注</el-button>
            <el-button tag="router-link" class="workspace-action-secondary" :to="{name:'materials',params,query:{detail:row.id,back:issuesBack,...(filter?{quality_status:filter}:{})}}">素材详情</el-button>
          </template></el-table-column>
        </el-table>
        <div class="tools">
          <el-button :disabled="!cursor||reads.busy.issues" @click="loadIssues()">回到首批</el-button>
          <el-button :disabled="!page?.next_cursor||reads.busy.issues" @click="loadIssues(page?.next_cursor)">下一批</el-button>
        </div>
        <section v-if="quality">
          <h3>本页检查结果 · {{quality.count}} 张</h3>
          <p class="scope-note">本次只检查当前页素材，结论不适用于全库。</p>
          <QualityCheckChart :scores="quality.scores"/>
          <ul v-if="quality.warnings?.length"><li v-for="warning in quality.warnings" :key="warning">{{warning}}</li></ul>
          <el-table :data="Object.entries(quality.label_images).map(([label,count])=>({label,count}))" max-height="280" empty-text="本次没有标签记录">
            <el-table-column prop="label" label="标签"/><el-table-column prop="count" label="覆盖素材"/>
          </el-table>
        </section>
      </el-tab-pane>
      <el-tab-pane name="training" label="训练与评测">
        <div class="tools"><el-button :loading="reads.busy.training" @click="loadTraining">刷新近期训练</el-button><el-button :loading="reads.busy.trend" @click="loadTrend">读取近 7 天状态</el-button>
          <router-link :to="{name:'training-tasks',params,query:{kind:'TRAINING'}}">全部训练任务</router-link></div>
        <el-alert v-if="reads.errors.training" :title="reads.errors.training" type="error" :closable="false">
          <el-button size="small" :loading="reads.busy.training" @click="loadTraining">重试训练列表</el-button>
        </el-alert><p v-if="trend" class="scope-note">近 7 天训练任务 {{ trend.total }} 条（另有准备任务 {{ trend.prepare_total??0 }} 条）<template v-if="trendParts.length">：<template v-for="part in trendParts" :key="part.status">{{ part.label }} {{ part.count }} · </template></template><template v-else>：窗口内没有任务</template></p><p v-if="reads.errors.trend" class="scope-note">近 7 天状态未读取：{{ reads.errors.trend }} <el-button link size="small" :loading="reads.busy.trend" @click="loadTrend">重试状态</el-button></p>
        <el-table :data="tasks?.items||[]" v-loading="reads.busy.training" row-key="task_id" empty-text="暂无训练任务">
          <el-table-column label="算法" min-width="190"><template #default="{row}">{{row.algorithm_name||row.algorithm_id||row.task_id}}</template></el-table-column>
          <el-table-column label="状态" min-width="110"><template #default="{row}"><TaskStatusTag :status="row.status"/></template></el-table-column>
          <el-table-column label="任务与恢复" min-width="130"><template #default="{row}"><router-link :to="{name:'training-tasks',params,query:{task:row.task_id,kind:'TRAINING',back:trainingBack}}">{{ row.status==='FAILED' ? '查看恢复资格' : '查看任务' }}</router-link></template></el-table-column>
          <el-table-column label="质量证据" min-width="150"><template #default="{row}">
            <el-button v-if="row.report_job_id" class="workspace-action-soft" size="small" @click="openTaskReport(row,$event)">训练报告与评测</el-button>
            <span v-else>暂无报告</span>
          </template></el-table-column>
          <el-table-column label="样本诊断" min-width="200"><template #default="{row}">
            <template v-if="row.algorithm_id&&row.version_id">
              <el-button class="workspace-action-soft" size="small" @click="openVersionReport(row,'samples','fp',$event)">FP 误检</el-button>
              <el-button class="workspace-action-soft" size="small" @click="openVersionReport(row,'samples','fn',$event)">FN 漏检</el-button>
              <el-button class="workspace-action-soft" size="small" @click="openVersionReport(row,'iteration',undefined,$event)">困难样本与继续训练</el-button>
            </template>
            <span v-else>未关联算法版本</span>
          </template></el-table-column>
        </el-table>
      </el-tab-pane>
      <el-tab-pane name="audit" label="智能审计">
        <SmartAudit :project-id="projectId"/>
      </el-tab-pane>
    </el-tabs>
    <el-dialog :model-value="!!reportTarget" title="训练报告与评测" width="min(1240px,calc(100vw - 48px))" align-center append-to-body
      class="training-workflow-dialog training-report-dialog quality-report-dialog" :close-on-click-modal="false"
      @close="closeReport" @closed="reportClosed">
      <NativeTrainingReport v-if="reportTarget" :key="reportKey" embedded dialog-host :job-id="reportTarget.jobId"
        :algorithm-id="reportTarget.algorithmId" :version-id="reportTarget.versionId"
        @change-job="changeReportJob" @view-task="viewReportTask" @open-version="openReportVersion"
        @open-conversions="openReportConversions" @open-delivery="openReportDelivery" @close="closeReport"/>
      <template #footer><el-button @click="closeReport">关闭</el-button></template>
    </el-dialog>
  </section>
</template>

<style scoped>
.quality-centre {display:grid;gap:14px;min-width:0}
.quality-centre header,.actions,.tools {display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.quality-centre header {justify-content:space-between}
.quality-centre h2,.quality-centre h3 {margin:0}
.tools {margin-block:12px}
.tools .el-select {width:170px}
.measures {display:grid;grid-template-columns:repeat(auto-fit,minmax(135px,1fr));gap:14px;padding-block:12px}
.measures>div {padding:12px 14px;border:1px solid var(--el-border-color-light);border-radius:6px}
.measures dd {margin:5px 0 0;font-size:1.45rem;font-weight:650}
.scope-note {font-size:12px;color:var(--el-text-color-secondary);margin:0}
.quality-summary-head{display:flex;justify-content:space-between;align-items:center;gap:var(--ui-space-2)}
.quality-centre :deep(.el-tab-pane){padding:var(--ui-space-3) var(--ui-space-4);background:var(--workspace-surface);border:1px solid var(--workspace-line);border-radius:var(--ui-radius-panel)}
.quality-overview-links{display:flex;align-items:center;flex-wrap:wrap;gap:var(--ui-space-2);margin-top:var(--ui-space-3)}
.quality-overview-links>span{color:var(--ui-text-secondary);font-size:var(--ui-font-secondary)}
.quality-overview-links :deep(.el-button){margin:0}
.measures{margin:0}.measures>div{background:var(--workspace-page);border-radius:var(--ui-radius-control)}
.measures dt,.quality-coverage small{color:var(--workspace-muted)}
.measures dd{font-variant-numeric:tabular-nums}
.quality-coverage{max-width:640px;padding:var(--ui-space-2) 0}
</style>
