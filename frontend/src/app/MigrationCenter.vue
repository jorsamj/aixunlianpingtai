<script setup lang="ts">
import {computed,onMounted,ref} from 'vue';
import {request} from './http';
const props=defineProps<{projectId:string}>();
interface ScanProject {project_id:string;status:string;owner_revision?:number|null;counts:Record<string,number>;has_data?:boolean;error?:string}
interface ScanResult {project_count:number;totals:Record<string,number>;projects:ScanProject[];truncated:boolean}
const scan=ref<ScanResult|null>(null),busy=ref(false),error=ref(''),taskId=ref(''),taskStatus=ref(''),taskStage=ref(''),taskProgress=ref(0),report=ref<Record<string,unknown>|null>(null);
const cards=computed(()=>{const totals=scan.value?.totals||{};return [
  ['项目',scan.value?.project_count||0],
  ['算法',totals['algorithms.algorithms']||0],
  ['存储源',totals['storage.sources']||0],
  ['素材',totals['materials.materials']||0],
  ['正式标注',totals['annotations.annotations']||0],
  ['负样本成员',totals['materials.negative_pool_members']||0],
];});
async function cancelTask(){if(!taskId.value||busy.value)return;try{await request(`/api/v63/migration-center/tasks/${encodeURIComponent(taskId.value)}/cancel`,{method:'POST',body:JSON.stringify({})});taskStatus.value='CANCEL_REQUESTED';}catch(cause){error.value=cause instanceof Error?cause.message:'取消失败';}}
async function loadScan(){busy.value=true;error.value='';try{scan.value=await request<ScanResult>('/api/v63/migration-center/scan');}catch(cause){error.value=cause instanceof Error?cause.message:'扫描失败';}finally{busy.value=false;}}
const acceptance=computed(()=>report.value?.acceptance as Record<string,unknown>|undefined);
const failedProjects=computed(()=>Object.keys((report.value?.failed as Record<string,string>)||{}));
const taskStorageKey=computed(()=>`migration-center-task:${props.projectId}`);
async function pollTask(id:string){for(let attempt=0;attempt<300;attempt++){await new Promise(resolve=>setTimeout(resolve,2000));const state=await request<any>(`/api/v63/migration-center/tasks/${encodeURIComponent(id)}`);taskStatus.value=state.task.status;taskStage.value=state.task.stage||'';taskProgress.value=Number(state.task.progress||0);report.value=state.report||null;if(['SUCCEEDED','FAILED','CANCELLED'].includes(taskStatus.value)){if(state.task.error)error.value=state.task.error;if(taskStatus.value==='SUCCEEDED')localStorage.removeItem(taskStorageKey.value);break;}}}
async function start(projectIds:string[]=[]){if(busy.value)return;if(!window.confirm('确认创建历史数据迁移任务？原始 SQLite 与文件不会被删除。'))return;busy.value=true;error.value='';report.value=null;try{const created=await request<{task:{task_id:string}}>('/api/v63/migration-center/tasks',{method:'POST',body:JSON.stringify({project_ids:projectIds})});taskId.value=created.task.task_id;localStorage.setItem(taskStorageKey.value,taskId.value);await pollTask(taskId.value);}catch(cause){error.value=cause instanceof Error?cause.message:'迁移任务创建或查询失败';}finally{busy.value=false;}}
onMounted(()=>{void loadScan();const saved=localStorage.getItem(taskStorageKey.value);if(saved){taskId.value=saved;busy.value=true;void pollTask(saved).catch(cause=>{error.value=cause instanceof Error?cause.message:'恢复迁移任务失败';}).finally(()=>{busy.value=false;});}});
</script>
<template><main class="migration-center"><header><div><h1>历史数据迁移中心</h1><p>项目 {{ projectId }} · SQLite 源数据 → PostgreSQL 投影；原文件与原始数据库保留。</p></div><div class="actions"><el-button :loading="busy" @click="loadScan">扫描历史数据</el-button><el-button type="primary" :loading="busy" @click="start()">开始迁移</el-button></div></header>
 <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon/>
 <section class="cards"><article v-for="[label,value] in cards" :key="label"><span>{{ label }}</span><strong>{{ value }}</strong></article></section>
 <el-alert v-if="scan?.truncated" title="项目数量超过单次扫描上限，本次结果不完整。" type="warning" :closable="false"/>
 <el-button v-if="taskId&&['QUEUED','RUNNING'].includes(taskStatus)&&!busy" @click="cancelTask">停止迁移</el-button><el-button v-if="failedProjects.length&&!busy" @click="start(failedProjects)">重试失败项（{{ failedProjects.length }}）</el-button><section class="task" v-if="taskId"><h2>迁移任务</h2><p>任务 {{ taskId }} · 状态 {{ taskStatus||'创建中' }} · 阶段 {{ taskStage||'等待 Worker' }} · {{ taskProgress.toFixed(0) }}%</p><el-progress :percentage="Math.min(100,taskProgress)" :status="taskStatus==='FAILED'?'exception':taskStatus==='SUCCEEDED'?'success':'active'"/><div v-if="acceptance" class="acceptance"><p>验收：完成项目 {{ acceptance.projects_completed }} · 失败 {{ acceptance.projects_failed }} · U1 {{ acceptance.u1_verified }} · U3 {{ acceptance.u3_verified }} · 存储 {{ acceptance.storage_verified?'已核验':'未核验' }}</p></div><pre v-if="report">{{ JSON.stringify(report,null,2) }}</pre></section>
 <section class="domains"><h2>数据域</h2><el-table :data="scan?.projects||[]" empty-text="没有可扫描项目"><el-table-column prop="project_id" label="项目" min-width="180"/><el-table-column prop="status" label="状态" width="100"/><el-table-column label="素材" width="100"><template #default="{row}">{{ row.counts['materials.materials']||0 }}</template></el-table-column><el-table-column label="正式标注" width="110"><template #default="{row}">{{ row.counts['annotations.annotations']||0 }}</template></el-table-column><el-table-column label="负样本" width="100"><template #default="{row}">{{ row.counts['materials.negative_pool_members']||0 }}</template></el-table-column><el-table-column prop="error" label="异常" min-width="220"/></el-table></section>
</main></template>
<style scoped>.migration-center{display:grid;gap:18px;padding:24px;color:#1f2329}.migration-center header{display:flex;justify-content:space-between;gap:20px;align-items:end;border-bottom:1px solid #e5e6eb;padding-bottom:14px}.migration-center h1{font-size:24px;margin:0 0 6px}.migration-center p{margin:0;color:#646a73}.actions{display:flex;gap:8px}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px}.cards article{border:1px solid #e5e6eb;border-radius:10px;padding:14px;background:#fff;display:grid;gap:6px}.cards span{color:#646a73;font-size:13px}.cards strong{font-size:26px;font-weight:650}.task,.domains{border:1px solid #e5e6eb;border-radius:10px;padding:16px;background:#fff}.task pre{max-height:260px;overflow:auto;background:#f7f8fa;padding:12px;border-radius:8px}.task h2,.domains h2{font-size:16px;margin:0 0 10px}</style>
