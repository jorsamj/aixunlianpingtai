<script setup lang="ts">
import {computed,onMounted,ref} from 'vue';
import {useRoute} from 'vue-router';
import {aiTaskReaderApi} from '../api/ai-task-reader';
import {trainingReaderApi,type TaskPage} from '../api/training-reader';
import {useReadScope} from '../composables/useReadScope';
import TaskStatusTag from '../components/TaskStatusTag.vue';
import type {AiTaskPage} from '../types/ai-tasks';
import {request} from './http';

interface CoreSnapshot {
  ok:boolean;
  project:{id:string};
  algorithms_total:number;
  datasets:unknown[];
  material_summary:{total:number;annotated:number;boxes:number};
  generated_at:string;
}

const route=useRoute(),projectId=String(route.params.projectId);
const params={projectId};
const reads=useReadScope(new AbortController());
const trainingApi=trainingReaderApi({projectId,get:request,memory:{}});
const aiApi=aiTaskReaderApi({projectId,get:request});
const core=ref<CoreSnapshot|null>(null);
const training=ref<TaskPage|null>(null);
const ai=ref<AiTaskPage|null>(null);
const failed=ref<TaskPage|null>(null);
const metrics=computed(()=>{
  const snapshot=core.value;
  if(!snapshot)return [];
  const {total,annotated,boxes}=snapshot.material_summary;
  return [
    {label:'标注率',value:total?`${(annotated/total*100).toFixed(1)}%`:'0.0%',level:'primary'},
    {label:'已标注',value:annotated,level:'primary'},
    {label:'素材',value:total,level:'primary'},
    {label:'标注框',value:boxes,level:'secondary'},
    {label:'算法总数',value:snapshot.algorithms_total,level:'secondary'},
    {label:'数据集',value:snapshot.datasets.length,level:'secondary'},
  ];
});
const progress=(value:number|null|undefined)=>value==null?'未提供':`${value}%`;
const time=(value:string|null|undefined)=>value?.replace('T',' ').slice(0,19)||'未提供';
const trainingLink=(task:string)=>({name:'training-tasks',params,query:{task}});
const failedLink=computed(()=>({name:'training-tasks',params,query:{status:'FAILED'}}));

function loadCore(){
  if(reads.busy.core)return;
  const url='/api/v53/bootstrap/snapshot?'+new URLSearchParams({preferred_project_id:projectId,core:'true'});
  return reads.run('core',async signal=>{
    for(let retry=0;;retry++){
      try{return await request<CoreSnapshot>(url,{signal});}
      catch(cause){
        // The bootstrap GET starts preparation and asks the caller to read again.
        if((cause as {code?:string})?.code!=='BOOTSTRAP_PENDING'||retry===3)throw cause;
        await new Promise(resolve=>setTimeout(resolve,1000));
        signal.throwIfAborted();
      }
    }
  },snapshot=>{
    if(snapshot.ok!==true||snapshot.project?.id!==projectId)
      throw new Error('项目概况响应身份不一致。');
    core.value=snapshot;
  });
}

function loadTraining(){
  if(reads.busy.training)return;
  return reads.run('training',signal=>trainingApi.tasks({},signal,5),page=>{training.value=page;});
}

function loadAi(){
  if(reads.busy.ai)return;
  return reads.run('ai',signal=>aiApi.tasks('','',signal,5),page=>{ai.value=page;});
}

function loadFailed(){
  if(reads.busy.failed)return;
  return reads.run('failed',signal=>trainingApi.tasks({status:'FAILED'},signal,5),page=>{failed.value=page;});
}

interface TrainingTrend {ok:boolean;project_id:string;window_days:number;since:string;counts:Record<string,number>;total:number;prepare_total?:number}
const trend=ref<TrainingTrend|null>(null);
const trendLabels:Record<string,string>={QUEUED:'排队',WAITING_RESOURCE:'等待资源',PREPARING:'准备',RUNNING:'运行中',
  PAUSED:'已暂停',AWAITING_CONFIRMATION:'等待确认',CANCEL_REQUESTED:'正在取消',CANCELLED:'已取消',
  FAILED:'失败',SUCCEEDED:'已完成',PARTIAL_SUCCESS:'部分成功',BLOCKED_BY_ENVIRONMENT:'环境阻断',BLOCKED_BY_HARDWARE:'硬件阻断'};
const trendParts=computed(()=>{
  const row=trend.value;
  if(!row)return [];
  return Object.entries(row.counts).filter(([,count])=>count>0)
    .sort((left,right)=>right[1]-left[1])
    .map(([status,count])=>({status,label:trendLabels[status]||status,count}));
});
// Bounded aggregation over the existing task repository; no full-history scan.
function loadTrend(){
  if(reads.busy.trend)return;
  return reads.run('trend',signal=>request<TrainingTrend>(`/api/v62/projects/${encodeURIComponent(projectId)}/tasks/summary?days=7`,{signal}),value=>{
    if(value.ok!==true||value.project_id!==projectId||!value.counts)throw new Error('训练趋势响应身份不一致');
    trend.value=value;
  });
}
onMounted(()=>{void loadCore();void loadTraining();void loadAi();void loadFailed();void loadTrend();});
</script>

<template>
  <div class="overview">
    <section class="overview-panel overview-health" aria-labelledby="overview-heading">
      <header class="overview-heading">
        <div>
          <h2 id="overview-heading">算法生产总览</h2>
          <small v-if="core">快照时间 {{ time(core.generated_at) }}</small>
        </div>
        <div class="overview-actions">
          <router-link :to="{name:'material-upload',params}">素材接入</router-link>
          <router-link :to="{name:'algorithms',params}">算法库</router-link>
          <el-button :loading="reads.busy.core" @click="loadCore">刷新概况</el-button>
        </div>
      </header>
    <el-alert v-if="reads.errors.core" :title="reads.errors.core" type="error" :closable="false"/>
    <p v-if="core&&reads.errors.core" class="overview-hint" role="status">以下为最近一次成功读取的指标；当前刷新失败，不代表最新值。</p>
      <el-skeleton v-if="!core&&reads.busy.core" :rows="2" animated/>
      <dl v-if="core" class="overview-metrics" aria-label="项目生产指标">
        <div v-for="metric in metrics" :key="metric.label" :class="'is-'+metric.level">
          <dt>{{ metric.label }}</dt>
          <dd>{{ typeof metric.value==='number'?metric.value.toLocaleString():metric.value }}</dd>
        </div>
      </dl>
    </section>

    <div class="overview-recent">
      <section class="overview-panel overview-failed" :class="{'has-failures':!!failed?.items.length}" aria-labelledby="failed-heading">
        <header class="overview-heading">
          <h2 id="failed-heading">待处理失败任务</h2>
          <div class="overview-actions">
            <router-link :to="failedLink">查看全部失败任务</router-link>
            <el-button :loading="reads.busy.failed" @click="loadFailed">刷新</el-button>
          </div>
        </header>
        <details class="overview-hint"><summary>统计口径</summary><p>表格显示最近 5 条失败任务。失败原因与恢复资格以任务详情为准。近 7 天按创建时间统计，准备任务单列，已删除任务不计入。</p></details>
        <p v-if="trend" class="overview-trend" aria-label="近7天训练状态">
          近 7 天训练任务 {{ trend.total }} 条<template v-if="trend.prepare_total"> · 准备 {{ trend.prepare_total }} 条</template><template v-if="trendParts.length"> · <span v-for="part in trendParts" :key="part.status">{{ part.label }} {{ part.count }}</span></template>
        </p>
        <el-skeleton v-if="!trend&&reads.busy.trend" :rows="1" animated/>
        <p v-if="reads.errors.trend" class="overview-hint">近 7 天训练状态未读取：{{ reads.errors.trend }}</p>
        <el-alert v-if="reads.errors.failed" :title="reads.errors.failed" type="error" :closable="false"/>
        <el-skeleton v-if="!failed&&reads.busy.failed" :rows="3" animated/>
        <p v-if="failed&&!failed.items.length" class="overview-hint overview-no-failures">当前读取范围内没有待处理失败任务。</p>
        <el-table v-if="failed&&failed.items.length" :data="failed.items">
          <el-table-column label="任务" min-width="160">
            <template #default="{row}">
              <router-link :to="trainingLink(row.task_id)">{{ row.algorithm_name||row.task_id }}</router-link>
              <small v-if="row.algorithm_name" class="overview-id">{{ row.task_id }}</small>
            </template>
          </el-table-column>
          <el-table-column label="状态" min-width="90">
            <template #default="{row}"><TaskStatusTag :status="row.status"/></template>
          </el-table-column>
          <el-table-column label="原因" min-width="170">
            <template #default="{row}">{{ row.error||'未提供' }}</template>
          </el-table-column>
          <el-table-column label="创建时间" min-width="150">
            <template #default="{row}">{{ time(row.created_at) }}</template>
          </el-table-column>
        </el-table>
      </section>

      <section class="overview-panel" aria-labelledby="training-heading">
        <header class="overview-heading">
          <h2 id="training-heading">最近训练</h2>
          <div class="overview-actions">
            <router-link :to="{name:'training-tasks',params}">全部训练任务</router-link>
            <el-button :loading="reads.busy.training" @click="loadTraining">刷新</el-button>
          </div>
        </header>
        <el-alert v-if="reads.errors.training" :title="reads.errors.training" type="error" :closable="false"/>
        <el-skeleton v-if="!training&&reads.busy.training" :rows="4" animated/>
        <el-table v-if="training" :data="training.items" empty-text="暂无训练任务">
          <el-table-column label="任务" min-width="170">
            <template #default="{row}">
              <router-link :to="trainingLink(row.task_id)">{{ row.algorithm_name||row.task_id }}</router-link>
              <small v-if="row.algorithm_name" class="overview-id">{{ row.task_id }}</small>
            </template>
          </el-table-column>
          <el-table-column label="状态" min-width="95">
            <template #default="{row}"><TaskStatusTag :status="row.status"/></template>
          </el-table-column>
          <el-table-column label="进度" min-width="80">
            <template #default="{row}">{{ progress(row.progress_percent) }}</template>
          </el-table-column>
          <el-table-column label="创建时间" min-width="160">
            <template #default="{row}">{{ time(row.created_at) }}</template>
          </el-table-column>
        </el-table>
      </section>

      <section class="overview-panel" aria-labelledby="ai-heading">
        <header class="overview-heading">
          <h2 id="ai-heading">最近 AI 标注</h2>
          <div class="overview-actions">
            <router-link :to="{name:'ai-tasks',params}">全部 AI 标注任务</router-link>
            <el-button :loading="reads.busy.ai" @click="loadAi">刷新</el-button>
          </div>
        </header>
        <el-alert v-if="reads.errors.ai" :title="reads.errors.ai" type="error" :closable="false"/>
        <el-skeleton v-if="!ai&&reads.busy.ai" :rows="4" animated/>
        <el-table v-if="ai" :data="ai.items" :empty-text="ai.indexing||ai.statistics_indexing?'任务索引正在准备':'暂无 AI 标注任务'">
          <el-table-column label="任务" min-width="170">
            <template #default="{row}">{{ row.name||row.id }}</template>
          </el-table-column>
          <el-table-column label="状态" min-width="95">
            <template #default="{row}"><TaskStatusTag :status="row.status"/></template>
          </el-table-column>
          <el-table-column label="进度" min-width="80">
            <template #default="{row}">{{ progress(row.progress_percent) }}</template>
          </el-table-column>
          <el-table-column label="创建时间" min-width="160">
            <template #default="{row}">{{ time(row.created_at) }}</template>
          </el-table-column>
        </el-table>
      </section>
    </div>
  </div>
</template>

<style scoped>
.overview,.overview-recent{display:grid;gap:16px}
.overview-recent{grid-template-columns:minmax(0,1.15fr) minmax(0,1fr);align-items:start}
.overview-failed{grid-column:1/-1}
@media(max-width:1040px){.overview-recent{grid-template-columns:minmax(0,1fr)}}
.overview-health{border-top:3px solid var(--ui-primary)}
.overview-health .overview-heading h2{font-size:var(--ui-font-heading)}
.overview-failed.has-failures h2{color:var(--ui-danger)}
.overview-failed:not(.has-failures){border-color:var(--workspace-line)}
.overview-no-failures{margin:0;color:var(--ui-text-secondary);font-size:var(--ui-font-secondary)}
.overview-panel{min-width:0;padding:16px;background:var(--el-bg-color);border:1px solid var(--el-border-color);border-radius:8px}
.overview-heading,.overview-actions{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.overview-heading{justify-content:space-between;margin-bottom:12px}
.overview-heading h2{margin:0;font-size:16px}
.overview-heading small,.overview-id{color:var(--el-text-color-secondary)}
.overview-id{display:block;overflow-wrap:anywhere}
.overview-metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(112px,1fr));gap:0;margin:0;padding:8px 4px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-panel);background:var(--ui-surface)}
.overview-metrics>div{min-width:0;padding:8px 12px;border-inline-start:1px solid var(--ui-border-soft);background:transparent;border-radius:0}
.overview-metrics>div:first-child{border-inline-start:0}
.overview-metrics>div.is-primary{border-inline-start:0;background:var(--ui-primary-soft);border-radius:var(--ui-radius-control);box-shadow:inset 0 2px 0 var(--ui-primary)}
.overview-metrics>div.is-primary dd{font-size:26px;line-height:1.25;color:var(--ui-primary-strong)}
.overview-metrics>div.is-primary dt{color:var(--ui-primary-strong)}
.overview-metrics>div.is-secondary dd{font-size:20px}
.overview-metrics dt{font-size:13px;color:var(--ui-text-secondary)}
.overview-metrics dd{margin:6px 0 0;font-size:22px;font-weight:600;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
.overview-hint{margin:0 0 10px;font-size:12px;color:var(--el-text-color-secondary)}
.overview-trend{display:flex;flex-wrap:wrap;gap:4px 12px;margin:0 0 10px;font-size:12px;color:var(--workspace-muted,#52525b)}
.overview-trend span{white-space:nowrap}
.overview-trend small{flex-basis:100%;color:var(--workspace-subtle,#686872)}
</style>
