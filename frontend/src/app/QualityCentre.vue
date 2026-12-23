<script setup lang="ts">
import {computed,defineAsyncComponent,nextTick,onMounted,ref,watch} from 'vue';
import {useRoute,useRouter,type LocationQueryRaw} from 'vue-router';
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
type QualityFilter='issue'|'pending_decision'|'processed'|'all';
type QualityTab='overview'|'issues'|'training'|'audit';
const filters=[{id:'issue',label:'质量问题'},{id:'pending_decision',label:'待处理'},{id:'processed',label:'已处理'},{id:'all',label:'全部'}];
const filterValues=new Set(filters.map(item=>item.id));
const annotationLabels:Record<string,string>={annotated:'已标注',unannotated:'未标注',confirmed_empty:'已确认无目标',partial:'范围不完整',needs_review:'待审核'};
const purposeLabels:Record<string,string>={train:'训练',val:'验证',test:'独立测试',unassigned:'未分配'};
function annotationStateText(value?:string){return value?annotationLabels[value]||'状态待核验':'未提供'}
function purposeText(value?:string){return value?purposeLabels[value]||'待核验':'未提供'}
const tab=computed<QualityTab>(()=>route.query.tab==='issues'||route.query.tab==='training'||route.query.tab==='audit'?route.query.tab:'overview');
const filter=computed<QualityFilter>(()=>{
  const value=route.query.quality_status;
  return typeof value==='string'&&filterValues.has(value)?value as QualityFilter:'issue';
});
const cursor=computed(()=>typeof route.query.cursor==='string'?route.query.cursor:'');
const returnScrollKey=computed(()=>JSON.stringify([projectId,tab.value,filter.value,cursor.value]));
const summary=ref<Snapshot>(),tasks=ref<TaskPage>();
const issuesData=ref<{key:string;value:MaterialPage}|null>(null);
const quality=ref<{key:string;value:Quality}|null>(null);
const issuesKey=computed(()=>`${projectId}|${filter.value}|${cursor.value}`);
const issuesPage=computed(()=>issuesData.value?.key===issuesKey.value?issuesData.value.value:undefined);
const issuesQuality=computed(()=>quality.value?.key===issuesKey.value?quality.value.value:undefined);
// Explicit return path for every drill-down. Links only: no sample is moved
// between splits and no training candidate is created from a Test sample here.
function qualityQuery(overrides:{tab?:QualityTab;filter?:QualityFilter;cursor?:string}={},keepReturnScroll=false){
  const nextTab=overrides.tab??tab.value,nextFilter=overrides.filter??filter.value;
  const nextCursor=overrides.cursor===undefined?cursor.value:overrides.cursor;
  const query:LocationQueryRaw={...route.query};
  if(nextTab==='overview')delete query.tab;else query.tab=nextTab;
  if(nextTab==='issues'||nextFilter!=='issue'||route.query.quality_status!==undefined)query.quality_status=nextFilter;
  else delete query.quality_status;
  if(nextCursor)query.cursor=nextCursor;else delete query.cursor;
  if(!keepReturnScroll)delete query.return_scroll;
  return query;
}
function qualityStatePath({tab:pathTab=tab.value,filter:pathFilter=filter.value,cursor:pathCursor=cursor.value,scroll}:{
  tab?:QualityTab;filter?:QualityFilter;cursor?:string;scroll?:number;
}={}){
  const query:Record<string,string>={quality_status:pathFilter};
  if(pathTab!=='overview')query.tab=pathTab;
  if(pathCursor)query.cursor=pathCursor;
  if(typeof scroll==='number'&&Number.isFinite(scroll)&&scroll>0)query.return_scroll=String(Math.round(scroll));
  return router.resolve({name:'quality-centre',params,query}).fullPath;
}
const trainingBack=computed(()=>qualityStatePath({tab:'training'}));
const currentBack=computed(()=>qualityStatePath());
type PendingScroll={key:string;top:number};
let pendingScroll:PendingScroll|null=(()=>{
  const raw=Number(route.query.return_scroll);
  return Number.isFinite(raw)&&raw>0?{key:returnScrollKey.value,top:Math.min(Math.round(raw),1_000_000)}:null;
})();
watch(returnScrollKey,()=>{if(pendingScroll&&pendingScroll.key!==returnScrollKey.value)pendingScroll=null;});
function loadOverview(){
  return reads.run('summary',signal=>request<Snapshot>('/api/v53/bootstrap/snapshot?'+new URLSearchParams({preferred_project_id:projectId,core:'true'}),{signal}),value=>{
    if(value.ok!==true||value.project.id!==projectId)throw new Error('质量摘要项目不一致');
    summary.value=value;
  });
}
const reviewPending=ref<QualityFilter|null>(null);
async function reviewQuality(value:'issue'|'pending_decision'){
  if(reviewPending.value)return;
  reviewPending.value=value;
  try{
    await router.replace({name:'quality-centre',params,query:qualityQuery({tab:'issues',filter:value,cursor:''})});
  }finally{
    if(reviewPending.value===value)reviewPending.value=null;
  }
}
function loadIssues(){
  const key=issuesKey.value,requestedFilter=filter.value,requestedCursor=cursor.value;
  const scrollKey=returnScrollKey.value;
  quality.value=null;
  reads.cancel('check');
  const query=new URLSearchParams({limit:'30',reader_view:'true'});
  if(requestedFilter!=='all')query.set('quality_status',requestedFilter);
  if(requestedCursor)query.set('cursor',requestedCursor);
  return reads.run('issues',signal=>request<MaterialPage>('/api/v61/projects/'+root+'/materials?'+query,{signal}),value=>{
    if(issuesKey.value!==key)return;
    if(!Array.isArray(value.items)||value.items.length>30||value.items.some(row=>!row.id))throw new Error('素材质量分页无效');
    issuesData.value={key,value};
    if(pendingScroll?.key===scrollKey){
      const {top}=pendingScroll;pendingScroll=null;
      const stillCurrent=()=>returnScrollKey.value===scrollKey&&issuesKey.value===key&&issuesData.value?.key===key;
      void nextTick(()=>{
        if(!stillCurrent())return;
        window.requestAnimationFrame(()=>{
          if(!stillCurrent())return;
          window.scrollTo({top,behavior:'instant'});
        });
      });
    }
  });
}
function refreshIssues(){
  if(reads.busy.issues)return;
  return loadIssues();
}
function setFilter(value:unknown){
  if(typeof value!=='string'||!filterValues.has(value))return;
  if(value===filter.value&&!cursor.value)return;
  void router.replace({name:'quality-centre',params,query:qualityQuery({tab:'issues',filter:value as QualityFilter,cursor:''})});
}
function changeBatch(next:string){
  if(next===cursor.value)return;
  void router.replace({name:'quality-centre',params,query:qualityQuery({tab:'issues',cursor:next})});
}
function checkVisible(){
  const ids=issuesPage.value?.items.map(row=>row.id)||[];
  if(!ids.length||ids.length>30||reads.busy.issues)return;
  const key=issuesKey.value;
  return reads.run('check',signal=>request<{ok:boolean;quality:Quality}>('/api/v44/projects/'+root+'/data-quality',{
    method:'POST',signal,body:JSON.stringify({image_ids:ids,max_samples:ids.length}),
  }),value=>{if(issuesKey.value!==key)return;if(value.ok!==true||!value.quality)throw new Error('质量检查证据缺失');quality.value={key,value:value.quality}});
}
function issueTarget(row:Material,action:'annotate'|'detail',scroll=0){
  const back=qualityStatePath({tab:'issues',filter:filter.value,cursor:cursor.value,scroll});
  const quality=filter.value==='all'?{}:{quality_status:filter.value};
  return action==='annotate'
    ?{name:'formal-annotation',params,query:{image:row.id,...quality,back}}
    :{name:'materials',params,query:{detail:row.id,...quality,back}};
}
function openIssueTarget(event:MouseEvent,row:Material,action:'annotate'|'detail'){
  if(event.defaultPrevented||event.button!==0||event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return;
  event.preventDefault();
  void router.push(issueTarget(row,action,window.scrollY));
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
  const next=String(value);
  if(next!=='overview'&&next!=='issues'&&next!=='training'&&next!=='audit')return;
  if(next===tab.value)return;
  void router.replace({name:'quality-centre',params,query:qualityQuery({tab:next})});
}
function canonicalLocationNeeded(){
  const rawTab=route.query.tab;
  if(rawTab==='overview'||(rawTab!==undefined&&rawTab!==tab.value))return true;
  const rawFilter=route.query.quality_status;
  if(rawFilter===undefined)return tab.value==='issues';
  return typeof rawFilter!=='string'||rawFilter!==filter.value;
}
watch(()=>[route.query.tab,route.query.quality_status],()=>{
  if(canonicalLocationNeeded())void router.replace({name:'quality-centre',params,query:qualityQuery({},true)});
},{immediate:true});
watch([tab,issuesKey],([currentTab,key])=>{
  if(currentTab==='issues'&&issuesData.value?.key!==key)void loadIssues();
  if(currentTab==='training'&&!tasks.value)void loadTraining();
}, {immediate:true});
onMounted(()=>{
  void loadOverview();
});
</script>

<template>
  <section class="quality-centre">
    <header>
      <h2>标注与训练质量</h2>
      <div class="actions">
        <router-link :to="{name:'labels',params,query:{back:currentBack}}">标签审计</router-link>
        <router-link :to="{name:'native-cleaning',params,query:{back:currentBack}}">清洗与治理</router-link>
        <a :href="legacyAdvancedHref">高级评测</a>
        <router-link :to="{name:'mother-model-evaluation',params,query:{back:currentBack}}">母模型评测</router-link>
        <router-link :to="{name:'scenario-validation',params,query:{back:currentBack}}">场景实测任务</router-link>
      </div>
    </header>
    <el-tabs :model-value="tab" @tab-change="switchTab">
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
          <el-button class="workspace-action-soft" :loading="reviewPending==='issue'" @click="reviewQuality('issue')">查看质量问题</el-button>
          <el-button class="workspace-action-secondary" :loading="reviewPending==='pending_decision'" @click="reviewQuality('pending_decision')">查看待处理</el-button>
        </div>
      </el-tab-pane>
      <el-tab-pane name="issues" label="素材与标注">
        <div class="tools">
          <el-select :model-value="filter" aria-label="质量筛选" @change="setFilter">
            <el-option v-for="item in filters" :key="item.id" :label="item.label" :value="item.id"/>
          </el-select>
          <el-button :loading="reads.busy.issues" @click="refreshIssues">刷新</el-button>
          <el-button :loading="reads.busy.check" :disabled="!issuesPage?.items.length||reads.busy.issues" @click="checkVisible">检查本页素材</el-button>
          <span class="scope-note">仅检查当前页最多 30 张，不是全库审计</span>
        </div>
        <el-alert v-if="reads.errors.issues||reads.errors.check" :title="reads.errors.issues||reads.errors.check" type="error" :closable="false">
          <p v-if="issuesPage&&reads.errors.issues" role="status">当前仍显示上次成功读取的此范围结果，重试后会更新。</p>
          <el-button size="small" :loading="reads.busy.issues" @click="refreshIssues">重试素材读取</el-button>
          <el-button v-if="issuesPage?.items.length" size="small" :loading="reads.busy.check" :disabled="reads.busy.issues" @click="checkVisible">重试本页检查</el-button>
        </el-alert>
        <el-table v-if="issuesPage" :data="issuesPage.items||[]" v-loading="reads.busy.issues" row-key="id" empty-text="此范围暂无素材">
          <el-table-column label="素材" min-width="230"><template #default="{row}">{{row.filename||row.name||row.id}}</template></el-table-column>
          <el-table-column label="用途" min-width="100"><template #default="{row}"><span :title="row.split||'服务端未提供用途'">{{purposeText(row.split)}}</span></template></el-table-column>
          <el-table-column label="标注状态" min-width="120"><template #default="{row}"><span :title="row.annotation_state||'服务端未提供标注状态'">{{annotationStateText(row.annotation_state)}}</span></template></el-table-column>
          <el-table-column label="操作" min-width="180"><template #default="{row}">
            <router-link custom :to="issueTarget(row,'annotate')" v-slot="{href}">
              <el-button tag="a" class="workspace-action-soft" :icon="Edit" :href="href" @click="openIssueTarget($event,row,'annotate')">标注</el-button>
            </router-link>
            <router-link custom :to="issueTarget(row,'detail')" v-slot="{href}">
              <el-button tag="a" class="workspace-action-secondary" :href="href" @click="openIssueTarget($event,row,'detail')">素材详情</el-button>
            </router-link>
          </template></el-table-column>
        </el-table>
        <el-skeleton v-else-if="reads.busy.issues" :rows="4" animated/>
        <p v-else-if="!reads.errors.issues" class="scope-note">此范围暂无素材</p>
        <div class="tools">
          <el-button :disabled="!cursor||reads.busy.issues" @click="changeBatch('')">回到首批</el-button>
          <el-button :disabled="!issuesPage?.next_cursor||reads.busy.issues" @click="changeBatch(issuesPage?.next_cursor||'')">下一批</el-button>
        </div>
        <section v-if="issuesQuality">
          <h3>本页检查结果 · {{issuesQuality.count}} 张</h3>
          <p class="scope-note">本次只检查当前页素材，结论不适用于全库。</p>
          <QualityCheckChart :scores="issuesQuality.scores"/>
          <ul v-if="issuesQuality.warnings?.length"><li v-for="warning in issuesQuality.warnings" :key="warning">{{warning}}</li></ul>
          <el-table :data="Object.entries(issuesQuality.label_images).map(([label,count])=>({label,count}))" max-height="280" empty-text="本次没有标签记录">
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
