<script setup lang="ts">
import {computed,onMounted,ref} from 'vue';
import {request} from './http';
const props=defineProps<{projectId:string}>();
interface ScanProject {project_id:string;status:string;owner_revision?:number|null;counts:Record<string,number>;has_data?:boolean;error?:string}
interface ScanResult {project_count:number;totals:Record<string,number>;projects:ScanProject[];truncated:boolean}
const scan=ref<ScanResult|null>(null),config=ref<{configured?:boolean;scheme?:string}|null>(null),preflight=ref<{reachable?:boolean;configured?:boolean;schemas?:Record<string,boolean>;error?:string}|null>(null),busy=ref(false),error=ref(''),configRead=ref(false),configError=ref(''),taskId=ref(''),taskStatus=ref(''),taskStage=ref(''),taskProgress=ref(0),report=ref<Record<string,unknown>|null>(null);
const targetReady=computed(()=>config.value?.configured===true);
const targetState=computed(()=>{
 if(configError.value)return {tone:'danger',title:'迁移目标状态读取失败',reason:'迁移目标状态读取失败，请先检查迁移目标后重试。'};
 if(!configRead.value)return {tone:'info',title:'迁移目标状态未读取',reason:'尚未读取迁移目标状态，可先检查迁移目标或扫描历史数据。'};
 if(targetReady.value)return {tone:'success',title:'迁移目标已配置',reason:'配置已确认，可按原确认方式开始迁移。'};
 return {tone:'warning',title:'迁移目标未配置',reason:'迁移目标未配置，可先扫描历史数据。'};
});
const cards=computed(()=>{const totals=scan.value?.totals||{};return [
  ['项目',scan.value?metricValue(scan.value.project_count):'未读取'],
  ['算法',scan.value?metricValue(totals['algorithms.algorithms']):'未读取'],
  ['存储源',scan.value?metricValue(totals['storage.sources']):'未读取'],
  ['素材',scan.value?metricValue(totals['materials.materials']):'未读取'],
  ['正式标注',scan.value?metricValue(totals['annotations.annotations']):'未读取'],
  ['负样本成员',scan.value?metricValue(totals['materials.negative_pool_members']):'未读取'],
];});
function metricValue(value:unknown){return typeof value==='number'&&Number.isFinite(value)?value:'—'}
const domainStatusLabels:Record<string,string>={READY:'可读取',UNREADABLE:'无法读取',NO_OWNER:'无归属数据'};
function domainStatusLabel(status:string){return domainStatusLabels[status]||status}
function domainCount(row:ScanProject,key:string){return metricValue(row.counts?.[key])}
function domainErrorSummary(error:string|undefined){
 const raw=String(error||'');
 if(/NOT NULL constraint failed/i.test(raw))return '数据缺少必填字段。';
 if(/no such column/i.test(raw))return '数据表缺少必需字段。';
 if(/no such table/i.test(raw))return '数据表不存在。';
 if(/not a database|malformed/i.test(raw))return '数据文件损坏或格式不正确。';
 if(/unable to open database/i.test(raw))return '数据文件无法打开。';
 if(/UNIQUE constraint failed|PRIMARY KEY/i.test(raw))return '数据存在重复主键。';
 if(/FOREIGN KEY constraint failed/i.test(raw))return '数据存在无效关联引用。';
 return '数据域读取失败，请展开行级详情查看原文。';
}
async function checkTarget(){busy.value=true;error.value='';try{preflight.value=await request('/api/v63/migration-center/preflight');}catch(cause){error.value=cause instanceof Error?cause.message:'迁移目标检查失败';}finally{busy.value=false;}}
async function cancelTask(){if(!taskId.value||busy.value)return;try{await request(`/api/v63/migration-center/tasks/${encodeURIComponent(taskId.value)}/cancel`,{method:'POST',body:JSON.stringify({})});taskStatus.value='CANCEL_REQUESTED';}catch(cause){error.value=cause instanceof Error?cause.message:'取消失败';}}
async function loadScan(){busy.value=true;error.value='';configRead.value=false;configError.value='';try{const [scanResult,configResult]=await Promise.allSettled([request<ScanResult>('/api/v63/migration-center/scan'),request<{configured?:boolean;scheme?:string}>('/api/v63/migration-center/config')]);if(scanResult.status==='fulfilled')scan.value=scanResult.value;else error.value=scanResult.reason instanceof Error?scanResult.reason.message:'扫描失败';configRead.value=true;if(configResult.status==='fulfilled'){config.value=configResult.value;configError.value='';}else{config.value=null;configError.value=configResult.reason instanceof Error?configResult.reason.message:'迁移目标状态读取失败';}}finally{busy.value=false;}}
const acceptance=computed(()=>report.value?.acceptance as Record<string,unknown>|undefined);
const failedProjects=computed(()=>Object.keys((report.value?.failed as Record<string,string>)||{}));
const taskStatusLabels:Record<string,string>={QUEUED:'排队中',RUNNING:'迁移中',SUCCEEDED:'已完成',FAILED:'失败',CANCEL_REQUESTED:'正在停止',CANCELLED:'已取消'};
const taskStatusLabel=(value:string)=>taskStatusLabels[value]||value||'创建中';
function downloadReport(){if(!report.value)return;const blob=new Blob([JSON.stringify(report.value,null,2)],{type:'application/json'});const link=document.createElement('a');link.href=URL.createObjectURL(blob);link.download=`migration-report-${taskId.value||'task'}.json`;link.click();URL.revokeObjectURL(link.href);}
const taskStorageKey=computed(()=>`migration-center-task:${props.projectId}`);
async function pollTask(id:string){for(let attempt=0;attempt<300;attempt++){await new Promise(resolve=>setTimeout(resolve,2000));const state=await request<any>(`/api/v63/migration-center/tasks/${encodeURIComponent(id)}`);taskStatus.value=state.task.status;taskStage.value=state.task.stage||'';taskProgress.value=Number(state.task.progress||0);report.value=state.report||null;if(['SUCCEEDED','FAILED','CANCELLED'].includes(taskStatus.value)){if(state.task.error)error.value=state.task.error;if(taskStatus.value==='SUCCEEDED')localStorage.removeItem(taskStorageKey.value);break;}}}
async function start(projectIds:string[]=[],resumeFrom=''){if(busy.value||config.value?.configured!==true)return;if(!window.confirm(resumeFrom?'确认继续上次迁移？已完成的项目会保留，失败项目重新执行。':'确认创建历史数据迁移任务？原始 SQLite 与文件不会被删除。'))return;busy.value=true;error.value='';report.value=null;try{const created=await request<{task:{task_id:string}}>('/api/v63/migration-center/tasks',{method:'POST',body:JSON.stringify({project_ids:projectIds,...(resumeFrom?{resume_from_task_id:resumeFrom}:{})})});taskId.value=created.task.task_id;localStorage.setItem(taskStorageKey.value,taskId.value);await pollTask(taskId.value);}catch(cause){error.value=cause instanceof Error?cause.message:'迁移任务创建或查询失败';}finally{busy.value=false;}}
async function resume(){if(!taskId.value||busy.value||config.value?.configured!==true)return;await start([],taskId.value);}
onMounted(()=>{void loadScan();const saved=localStorage.getItem(taskStorageKey.value);if(saved){taskId.value=saved;busy.value=true;void pollTask(saved).catch(cause=>{error.value=cause instanceof Error?cause.message:'恢复迁移任务失败';}).finally(()=>{busy.value=false;});}});
</script>
<template>
 <main class="migration-center">
  <header>
   <div><p class="migration-context">项目 {{ projectId }} · SQLite 源数据 → PostgreSQL 投影；原文件与原始数据库保留。</p></div>
   <div class="actions">
    <el-button :type="targetReady?'default':'primary'" :loading="busy" @click="checkTarget">检查迁移目标</el-button>
    <el-button :loading="busy" @click="loadScan">扫描历史数据</el-button>
    <el-button :type="targetReady?'primary':'default'" :loading="busy" :disabled="busy||!targetReady" :title="targetReady?'':targetState.reason" @click="start()">开始迁移</el-button>
   </div>
  </header>
  <section class="migration-target" :class="`target-${targetState.tone}`" aria-label="迁移目标状态">
   <div class="target-title"><strong>迁移目标状态</strong><el-tag :type="targetState.tone" size="small" disable-transitions>{{targetState.title}}</el-tag></div>
   <p class="target-reason">{{targetState.reason}}</p>
   <p v-if="configError" class="target-error" :title="configError">原始错误：{{configError}}</p>
  </section>
  <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon/>
  <section class="cards"><article v-for="[label,value] in cards" :key="label"><span>{{ label }}</span><strong>{{ value }}</strong></article></section>
  <el-alert v-if="preflight" :type="preflight.reachable?'success':'warning'" :closable="false" :title="preflight.reachable?'迁移目标可连接':'迁移目标不可用'"><template #default><span v-if="preflight.reachable">Schema：算法 {{ preflight.schemas?.algorithm?'就绪':'缺失' }} · 存储 {{ preflight.schemas?.storage?'就绪':'缺失' }} · U3 {{ preflight.schemas?.u3?'就绪':'缺失' }}</span><span v-else>{{ preflight.error||'未配置合法的 PostgreSQL DSN' }}</span></template></el-alert>
  <el-alert v-if="scan?.truncated" title="项目数量超过单次扫描上限，本次结果不完整。" type="warning" :closable="false"/>
  <div v-if="taskId||report||taskStatus" class="migration-controls">
   <el-button v-if="taskId&&['QUEUED','RUNNING'].includes(taskStatus)&&!busy" @click="cancelTask">停止迁移</el-button>
   <el-button v-if="report" @click="downloadReport">下载验收报告</el-button>
   <el-button v-if="(taskStatus==='CANCELLED'||(report&&report.ok===false))&&!busy" :disabled="busy||!targetReady" :title="targetReady?'':targetState.reason" @click="resume">继续迁移（保留已完成项目）</el-button>
   <el-button v-if="failedProjects.length&&!busy" type="primary" :disabled="busy||!targetReady" :title="targetReady?'':targetState.reason" @click="start(failedProjects)">重试失败项（{{ failedProjects.length }}）</el-button>
  </div>
  <section class="task" v-if="taskId">
   <header class="task-heading"><h2>迁移任务</h2><span class="task-state">{{ taskStatusLabel(taskStatus) }}</span></header>
   <p class="task-meta">任务 <code>{{ taskId }}</code> · 状态 {{ taskStatusLabel(taskStatus) }} · 阶段 {{ taskStage||'等待 Worker' }} · {{ taskProgress.toFixed(0) }}%</p>
   <el-progress :percentage="Math.min(100,taskProgress)" :status="taskStatus==='FAILED'?'exception':taskStatus==='SUCCEEDED'?'success':'active'"/>
   <div v-if="acceptance" class="acceptance"><p>验收：完成项目 {{ acceptance.projects_completed }} · 失败 {{ acceptance.projects_failed }} · U1 {{ acceptance.u1_verified }} · U3 {{ acceptance.u3_verified }} · 存储 {{ acceptance.storage_verified?'已核验':'未核验' }}</p></div>
   <details v-if="report" class="report-details"><summary>完整验收报告（JSON）</summary><pre>{{ JSON.stringify(report,null,2) }}</pre></details>
  </section>
  <section class="domains"><h2>数据域</h2>
   <el-table :data="scan?.projects||[]" empty-text="没有可扫描项目">
    <el-table-column prop="project_id" label="项目" min-width="180" show-overflow-tooltip/>
    <el-table-column label="状态" width="112"><template #default="{row}"><span class="domain-status" :title="String(row.status)">{{ domainStatusLabel(row.status) }}</span></template></el-table-column>
    <el-table-column label="素材" width="100"><template #default="{row}">{{ domainCount(row,'materials.materials') }}</template></el-table-column>
    <el-table-column label="正式标注" width="110"><template #default="{row}">{{ domainCount(row,'annotations.annotations') }}</template></el-table-column>
    <el-table-column label="负样本" width="100"><template #default="{row}">{{ domainCount(row,'materials.negative_pool_members') }}</template></el-table-column>
    <el-table-column label="异常" min-width="260"><template #default="{row}"><details v-if="row.error" class="domain-error-detail"><summary>{{ domainErrorSummary(row.error) }}</summary><pre>{{ row.error }}</pre></details><span v-else>—</span></template></el-table-column>
   </el-table>
  </section>
 </main>
</template>
<style scoped>.migration-center{display:grid;gap:var(--ui-space-4);padding:var(--ui-space-4);color:var(--workspace-ink);min-width:0}.migration-center header{display:flex;justify-content:space-between;gap:var(--ui-space-4);align-items:end;border-bottom:1px solid var(--ui-border-soft);padding-bottom:var(--ui-space-3)}.migration-center h1{font-size:24px;margin:0 0 6px}.migration-center p{margin:0;color:var(--workspace-muted)}.actions,.migration-controls{display:flex;gap:var(--ui-space-2);flex-wrap:wrap}.migration-controls{justify-content:flex-end}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:0;padding:10px 4px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-panel);background:var(--ui-surface);font-variant-numeric:tabular-nums}.cards article{border-inline-start:1px solid var(--ui-border-soft);padding:6px 12px;display:grid;gap:6px}.cards article:first-child{border-inline-start:0}.cards span{color:var(--ui-text-secondary);font-size:13px}.cards strong{font-size:24px;font-weight:600;line-height:1.2}.task,.domains{border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-panel);padding:var(--ui-space-4);background:var(--workspace-surface);min-width:0;box-shadow:var(--ui-shadow-panel)}.task-heading{display:flex;align-items:center;justify-content:space-between;gap:var(--ui-space-2);margin-bottom:var(--ui-space-2)}.task-heading h2{margin:0}.task-state{font-size:13px;color:var(--workspace-muted)}.task-meta{margin-block:var(--ui-space-2);overflow-wrap:anywhere}.task-meta code{overflow-wrap:anywhere}.task pre{max-height:260px;overflow:auto;background:var(--workspace-page);padding:var(--ui-space-3);border-radius:var(--ui-radius-control);white-space:pre-wrap;overflow-wrap:anywhere}.task h2,.domains h2{font-size:16px;margin:0 0 10px}.report-details{margin-top:var(--ui-space-2)}.report-details summary{cursor:pointer;color:var(--workspace-muted);font-size:13px}.actions{flex-wrap:wrap}.task p{margin-block:var(--ui-space-2)}@media (max-width:768px){.migration-center header{align-items:flex-start;flex-direction:column}.migration-controls{justify-content:flex-start}}.migration-target{display:grid;gap:8px;min-width:0;padding:10px 12px;border:1px solid var(--workspace-line);border-radius:var(--ui-radius-panel);background:var(--workspace-surface)}.target-title{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.target-title strong{font-size:13px}.target-reason{font-size:13px}.target-error{font-size:12px;overflow-wrap:anywhere}.migration-center header{flex-wrap:wrap}.domain-status{display:inline-block;white-space:nowrap}.domain-error-detail{min-width:0}.domain-error-detail summary{cursor:pointer;color:var(--workspace-ink);font-size:12px}.domain-error-detail pre{margin:6px 0 0;white-space:pre-wrap;overflow-wrap:anywhere;font-size:11px;max-height:160px;overflow:auto}.domains :deep(.el-table__cell .cell){white-space:nowrap}.domains :deep(.domain-error-detail pre){white-space:pre-wrap}@media(max-width:900px){.migration-center header{align-items:flex-start;flex-direction:column}.migration-controls{justify-content:flex-start}}</style>
