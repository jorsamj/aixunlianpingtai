<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,onMounted,ref} from 'vue';
import {Document, UploadFilled} from '@element-plus/icons-vue';
import {useRoute,useRouter} from 'vue-router';
import '../../../static/zip-review-presentation.css';
import {legacyUrl} from './navigation';
import {projectLabels} from '../api/upload-batches';
import {mountUppyZipAdapter,type ZipUploadControls,type ZipUploadFile} from '../../../static/modules/uppy-zip-adapter.js';
import {installZipImportRuntime,zipDisplayProgress} from '../../../static/modules/zip-import-runtime.js';
import type {ZipImportRuntime,ZipImportSnapshotJob as ZipJob} from '../../../static/modules/zip-import-runtime.js';
const route=useRoute(),router=useRouter(),projectId=String(route.params.projectId);
const target=ref<HTMLElement|null>(null),modalRoot=ref<HTMLElement|null>(null);
const picker=ref<HTMLInputElement|null>(null);
const files=ref<ZipUploadFile[]>([]), uploadReady=ref(false);
const readyToUpload=computed(()=>files.value.some(file=>file.phase==='ready'));
const bySession=computed(()=>new Map(files.value.filter(file=>file.uploadId).map(file=>[file.uploadId,file])));
const FILE_PHASE:Record<ZipUploadFile['phase'],string>={ready:'待上传',waiting:'准备上传',uploading:'传输中',pausing:'正在核验暂停',paused:'已暂停',processing:'已传输 · 服务端校验', 'handed-off':'转入导入任务',failed:'上传失败'};
const sizeFormat=new Intl.NumberFormat('zh-CN',{style:'unit',unit:'megabyte',maximumFractionDigits:2});
const fileSize=(bytes:number)=>bytes>=1024*1024?sizeFormat.format(bytes/(1024*1024)):`${Math.ceil(bytes/1024)} KB`;
function addFiles(selection:FileList|null){
  if(!selection?.length)return;
  error.value='';
  try{handle?.controls?.add(selection)}catch(cause){error.value=(cause as Error).message}
}
function pickFiles(event:Event){
  const input=event.target as HTMLInputElement;
  addFiles(input.files);
  input.value='';
}
async function startUpload(){
  try{await handle?.controls?.upload()}catch(cause){error.value=(cause as Error).message}
}
function toggleUpload(id:string){handle?.controls?.togglePause(id)}
function removeUpload(id:string){handle?.controls?.remove(id)}
async function retryUpload(id:string){
  try{await handle?.controls?.retry(id)}catch(cause){error.value=(cause as Error).message}
}
const jobs=ref<ZipJob[]>([]),error=ref(''),notice=ref(''),busy=ref(false);
const detailJob=ref<ZipJob|null>(null),detailVisible=ref(false);
const cancelTarget=ref<ZipJob|null>(null),cancelVisible=ref(false);
const jobsReadError=ref(''),jobsRefreshing=ref(false),jobsPage=ref(1);
const JOBS_PER_PAGE=10;
const jobsPageCount=computed(()=>Math.max(1,Math.ceil(jobs.value.length/JOBS_PER_PAGE)));
const visibleJobs=computed(()=>jobs.value.slice((jobsPage.value-1)*JOBS_PER_PAGE,jobsPage.value*JOBS_PER_PAGE));
const labels=ref<{code:string;display_name?:string;name?:string}[]>([]);
const returnKeys=['query','label','annotation_state','quality_status','storage_source_id','source_batch_id','created_from','created_to','page','layout','detail'] as const;
const materialQuery=Object.fromEntries(returnKeys.flatMap(key=>typeof route.query[key]==='string'?[[key,route.query[key]]]:[]));
const materialTarget={name:'materials',params:{projectId},query:materialQuery};
const compat:Record<string,unknown>={project:{id:projectId,labels:[]},page:'数据集',labels:[],import411:null,materialBatchFilter61:''};
// One status Owner: the durable ZipImportRuntime keeps polling the existing
// v19 list/detail endpoints. This page only mirrors its in-memory snapshot, so
// the same upload task is never reconciled by two parallel list pollers.
const MIRROR_INTERVAL_MS=1000, MAX_JOBS=50;
let runtime:ZipImportRuntime|null=null,handle:{uppy:unknown;controls?:ZipUploadControls;destroy:()=>void}|null=null,mirrorTimer:number|undefined;
const controller=new AbortController();
const alive=()=>!controller.signal.aborted;
const savedGlobals:{[key:string]:unknown}={};
const GLOBAL_KEYS=['modal','closeModal','setPage','refreshLabels414','reloadMaterialPage61',
  'ZipImportRuntime','doUploadZip426','doImportData'];
const STATUS:Record<string,string>={uploading:'正在上传',paused:'已暂停',merging:'服务端合并',validating:'校验与扫描',selecting:'等待标签确认',queued:'后台排队',waiting:'等待处理',running:'正在解压与入库',done:'导入完成',failed:'失败',cancelled:'已取消',unknown:'状态待核验'};
const legacy=legacyUrl(projectId,'数据集','','','material-zip')+'&'+new URLSearchParams({return_query:new URLSearchParams(materialQuery).toString()});

let restoreFocus:HTMLElement|null=null;
function closeModal(){
  const root=modalRoot.value;
  const layer=root?.querySelector<HTMLElement>('.modal:last-child');
  if(!layer)return;
  try{runtime?.beforeModalClose(layer)}catch{/* owner already closed */}
  layer.remove();
  if(restoreFocus?.isConnected)restoreFocus.focus({preventScroll:true});
  else target.value?.focus({preventScroll:true});
  restoreFocus=null;
}
function openModal(title:string,html:string){
  const root=modalRoot.value;
  if(!root)return;
  if(!root.firstChild)restoreFocus=document.activeElement as HTMLElement|null;
  root.replaceChildren();
  const layer=document.createElement('div');
  layer.className='modal native-zip-modal';
  layer.setAttribute('role','dialog');
  layer.setAttribute('aria-modal','true');
  layer.setAttribute('aria-labelledby','zip-modal-heading');
  layer.innerHTML='<div class="modal-title"><b id="zip-modal-heading"></b><button type="button" data-native-zip-close aria-label="关闭">×</button></div><div class="modal-body"></div>';
  const heading=layer.querySelector<HTMLElement>('#zip-modal-heading')!;
  const body=layer.querySelector<HTMLElement>('.modal-body')!;
  const close=layer.querySelector<HTMLButtonElement>('[data-native-zip-close]')!;
  body.innerHTML=html;
  heading.textContent=body.querySelector('.zip-label-heading h2')?.textContent||title||'ZIP 数据导入';
  root.appendChild(layer);
  close.addEventListener('click',closeModal);
  layer.addEventListener('keydown',event=>{
    if(event.key==='Escape'){
      event.preventDefault();
      closeModal();
    }else if(event.key==='Tab'){
      const nodes=Array.from(layer.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), select:not(:disabled), a[href], summary, [tabindex="0"]')).filter(node=>node.getClientRects().length);
      const first=nodes[0],last=nodes.at(-1);
      if(event.shiftKey&&document.activeElement===first){event.preventDefault();last?.focus()}
      if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first?.focus()}
    }
  });
  close.focus({preventScroll:true});
  return layer;
}
async function loadLabels(){
  try{
    const detail=await projectLabels(projectId,controller.signal);
    const rows=detail.project?.labels??detail.labels;
    labels.value=Array.isArray(rows)?rows:[];
    compat.labels=labels.value;
    (compat.project as {labels?:unknown}).labels=labels.value;
  }catch{/* the original label UI tells the user when nothing matches */}
}
async function loadJobs(reason='native-page-refresh'){
  if(!alive()||!runtime||jobsRefreshing.value)return;
  if(runtime.snapshot()?.busy)return;
  jobsRefreshing.value=true;
  try{await runtime.reconcile?.(reason);if(alive())jobsReadError.value='';}
  catch(cause){if(alive())jobsReadError.value=cause instanceof Error?cause.message:'导入任务读取失败'}
  finally{jobsRefreshing.value=false;syncJobs()}

}
function syncJobs(){
  if(!alive())return;
  const snapshot=runtime?.snapshot?.();
  jobs.value=Array.isArray(snapshot?.jobs)?snapshot.jobs.slice(0,MAX_JOBS):[];
  jobsPage.value=Math.min(jobsPage.value,jobsPageCount.value);
  if(detailJob.value){
    const current=snapshot?.jobs.find(job=>job.id===detailJob.value?.id);
    if(current)detailJob.value={...detailJob.value,...current};
  }
}
function uploadSync(job:ZipJob){
  const local=bySession.value.get(job.upload_id||job.id)?.phase;
  if(job.status==='uploading'&&local==='pausing')return '暂停待确认';
  if((job.status==='uploading'&&local==='paused')||(job.status==='paused'&&local==='uploading'))return '等待任务同步';
  return '';
}
function jobStatus(job:ZipJob){return uploadSync(job)||STATUS[String(job.status||'').toLowerCase()]||String(job.status||'未提供')}
function jobProgress(job:ZipJob){
  const value=zipDisplayProgress(job)?.overall_progress??job.progress;
  return typeof value==='number'&&Number.isFinite(value)?Math.max(0,Math.min(100,Math.round(value))):null;
}
async function openJob(job:Pick<ZipJob,'id'|'status'>, review=job.status==='selecting'){
  if(busy.value)return;
  busy.value=true;
  try{
    const detail=await runtime?.openTask(job.id,{present:false});
    if(!alive())return;
    if(!detail||detail.id!==job.id)throw new Error('当前任务详情不可用，请刷新后重试');
    if(review&&detail.status==='selecting'){
      detailVisible.value=false;
      await runtime?.openTask(job.id);
      return;
    }
    detailJob.value=detail;
    detailVisible.value=true;
  }
  catch(cause){error.value=cause instanceof Error?cause.message:'打开 ZIP 任务失败'}
  finally{busy.value=false;syncJobs()}
}
function confirmCancellation(job:ZipJob){
  cancelTarget.value=job;
  cancelVisible.value=true;
}
async function cancelJob(){
  const job=cancelTarget.value;
  if(!runtime||!job||busy.value)return;
  busy.value=true;
  try{await runtime.cancelJob?.(job.id,true);syncJobs()}
  catch(cause){error.value=cause instanceof Error?cause.message:'取消 ZIP 任务失败'}
  finally{busy.value=false;cancelVisible.value=false}
}
function viewImported(job:ZipJob){
  void router.push({name:'materials',params:{projectId},query:{...materialQuery,page:undefined,detail:undefined,source_batch_id:job.batch_id||job.id}});
}
function installShims(){
  const globalWindow=globalThis as unknown as Record<string,unknown>;
  for(const key of GLOBAL_KEYS)savedGlobals[key]=globalWindow[key];
  globalWindow.modal=openModal;
  globalWindow.closeModal=closeModal;
  globalWindow.setPage=(page:string)=>{compat.page=String(page||'数据集')};
  globalWindow.refreshLabels414=async()=>{await loadLabels();return true};
  globalWindow.reloadMaterialPage61=async()=>{await loadJobs();return true};
}
function restoreShims(){
  const globalWindow=globalThis as unknown as Record<string,unknown>;
  for(const [key,value] of Object.entries(savedGlobals)){
    if(value===undefined)delete globalWindow[key];else globalWindow[key]=value;
  }
  const saved=savedGlobals.ZipImportRuntime as {__nativeVueZipRuntime?:boolean}|undefined;
  if(saved?.__nativeVueZipRuntime){
    // Never reattach a destroyed runtime from the previous visit.
    delete globalWindow.ZipImportRuntime;
    delete globalWindow.doUploadZip426;
    delete globalWindow.doImportData;
  }
}
async function resumeJob(job:ZipJob,event:Event){  const input=event.target as HTMLInputElement;
  if(!input.files?.length)return;
  const owner=runtime as unknown as {resumeFromFile?:(input:HTMLInputElement,id:string)=>Promise<unknown>};
  busy.value=true;
  try{await owner.resumeFromFile?.(input,String(job.upload_id||job.id));syncJobs()}
  catch(cause){error.value=cause instanceof Error?cause.message:'ZIP 续传失败'}
  finally{busy.value=false;input.value=''}
}
onMounted(async()=>{
  await loadLabels();
  if(!alive())return;
  const existing=(globalThis as unknown as {ZipImportRuntime?:ZipImportRuntime&{__nativeVueZipRuntime?:boolean}}).ZipImportRuntime;
  if(existing?.__nativeVueZipRuntime)try{existing.destroy?.()}catch{/* previous page owner is replaced below */}
  installShims();
  runtime=installZipImportRuntime({getState:()=>compat,projectId:()=>projectId,
    notify:message=>{notice.value=String(message||'')}});
  if(runtime)(runtime as unknown as {__nativeVueZipRuntime?:boolean}).__nativeVueZipRuntime=true;
  await nextTick();
  if(target.value){
    try{
      handle=await mountUppyZipAdapter({target:target.value,runtime:runtime!,
        projectId,onViewChange:rows=>{if(alive())files.value=rows},onFallback:()=>{error.value='ZIP 上传界面加载失败，请使用完整 ZIP 工作台。'},notify:message=>{notice.value=String(message||'')}});
      if(alive())uploadReady.value=!!handle.controls;
    }catch(cause){error.value=cause instanceof Error?cause.message:'ZIP 上传界面加载失败'}
  }
  if(!alive()){handle?.destroy();handle=null;return}
  runtime?.subscribeTransfers?.((event:Record<string,unknown>)=>{
    if(String(event.projectId||'')!==projectId)return;
    if(event.type==='success')syncJobs();
    if(event.type==='error')error.value=String((event.error as Error)?.message||event.message||'ZIP 上传失败');
  });
  await loadJobs('native-page-bootstrap');
  if(!alive())return;
  const requested=String(route.query.job||'').trim();
  if(requested)await openJob({id:requested},false);
  if(!alive())return;
  mirrorTimer=window.setInterval(syncJobs,MIRROR_INTERVAL_MS);
});
onBeforeUnmount(()=>{
  controller.abort();if(mirrorTimer!==undefined){window.clearInterval(mirrorTimer);mirrorTimer=undefined}
  handle?.destroy();handle=null;
  runtime?.destroy?.();runtime=null;
  restoreShims();
});
</script>
<template>
 <section class="zip-native">
  <div class="zip-head">
   <router-link class="back" :to="materialTarget">‹ 返回素材库</router-link>
   <el-button tag="a" :href="legacy">完整 ZIP 工作台</el-button>
  </div>
  <el-alert v-if="error" :title="error" type="error" :closable="false"/>
  <el-alert v-if="notice" :title="notice" type="info" :closable="false"/>
  <el-dialog v-model="detailVisible" append-to-body title="ZIP 导入详情"
    width="min(520px, calc(100vw - 24px))" align-center @closed="detailJob=null">
    <template v-if="detailJob">
      <h3 class="zip-detail-filename">{{detailJob.file_name||'ZIP 数据导入'}}</h3>
      <p><el-tag :type="detailJob.status==='done'?'success':detailJob.status==='failed'?'danger':'info'">{{jobStatus(detailJob)}}</el-tag></p>
      <el-progress v-if="['uploading','merging','validating','running'].includes(detailJob.status||'')&&jobProgress(detailJob)!==null" :percentage="jobProgress(detailJob) ?? 0"/>
      <el-alert v-if="detailJob.error" type="warning" :title="detailJob.error" :closable="false"/>
      <p v-else-if="detailJob.message">{{detailJob.message}}</p>
      <p v-if="detailJob.report?.imported_images!=null">已入库 {{detailJob.report.imported_images}} 张</p>
      <p v-if="detailJob.report?.failed">导入失败 {{detailJob.report.failed}} 张</p>
      <p>任务编号 <code>{{detailJob.id}}</code></p>
    </template>
    <template #footer>
      <el-button v-if="detailJob" :loading="busy" @click="openJob(detailJob,false)">刷新任务详情</el-button>
      <el-button v-if="detailJob?.status==='done'" type="primary" @click="viewImported(detailJob)">查看入库素材</el-button>
      <el-button v-if="detailJob?.status==='selecting'" type="primary" @click="openJob(detailJob)">确认标签与用途</el-button>
    </template>
  </el-dialog>
  <el-dialog v-model="cancelVisible" append-to-body align-center title="取消 ZIP 导入"
    width="min(480px, calc(100vw - 24px))" :close-on-click-modal="false"
    :close-on-press-escape="!busy" :show-close="!busy" @closed="cancelTarget=null">
    <p v-if="cancelTarget"><strong>{{cancelTarget.file_name||cancelTarget.id}}</strong></p>
    <p>服务器将清理此任务尚未提交的 ZIP、分片和临时解析缓存。已入库的素材与标签会保留。</p>
    <template #footer>
      <el-button :disabled="busy" @click="cancelVisible=false">返回</el-button>
      <el-button type="danger" :loading="busy" @click="cancelJob">确认取消任务</el-button>
    </template>
  </el-dialog>
  <section class="zip-upload-shell" aria-label="添加 ZIP 文件">
   <div ref="target" class="zip-uppy" aria-label="ZIP 上传" tabindex="-1">
    <div class="zip-drop" :class="{'has-files':files.length}" @dragover.prevent @drop.prevent="addFiles($event.dataTransfer?.files??null)">
     <el-icon class="zip-drop-icon" aria-hidden="true"><UploadFilled/></el-icon>
     <div class="zip-drop-copy"><h2>添加 ZIP 文件</h2><p>拖入或选择 .zip 文件。支持多文件上传。</p></div>
     <input ref="picker" type="file" accept=".zip" multiple aria-label="选择 ZIP 文件" hidden @change="pickFiles">
     <el-button :disabled="!uploadReady" @click="picker?.click()">选择文件</el-button>
     <el-button v-if="files.length" type="primary" :disabled="!readyToUpload" @click="startUpload">上传待传文件</el-button>
    </div>
    <ul v-if="files.length" class="zip-file-list" aria-label="本地文件传输">
     <li v-for="file in files" :key="file.id" class="zip-file" :data-phase="file.phase">
      <el-icon class="zip-file-icon" aria-hidden="true"><Document/></el-icon>
      <div class="zip-file-name"><strong>{{file.name}}</strong><small>{{fileSize(file.size)}}</small></div>
      <div class="zip-file-stage"><span>{{FILE_PHASE[file.phase]}}</span>
       <el-progress v-if="file.progress!==null&&['uploading','pausing','paused'].includes(file.phase)" :percentage="file.progress" :stroke-width="5" />
       <small v-if="file.error" class="zip-error">{{file.error}}</small>
      </div>
      <div class="zip-file-actions">
       <el-button v-if="file.phase==='uploading'||file.phase==='paused'" link type="primary" @click="toggleUpload(file.id)">{{file.phase==='paused'?'恢复上传':'暂停上传'}}</el-button>
       <el-button v-if="file.phase==='failed'" link type="primary" @click="retryUpload(file.id)">重试上传</el-button>
       <el-button v-if="file.phase==='ready'||file.phase==='handed-off'" link @click="removeUpload(file.id)">移除</el-button>
      </div>
     </li>
    </ul>
   </div>
  </section>
  <section class="zip-jobs">
   <header><h2>导入任务</h2><el-button size="small" :loading="jobsRefreshing" @click="loadJobs('native-page-manual')">刷新任务</el-button></header>
   <el-alert v-if="jobsReadError" type="warning" :closable="false" :title="jobsReadError">
     {{jobs.length?'下方为上次可用记录，请刷新核对。':'当前历史读取失败，请重试。'}}
   </el-alert>
   <el-table :data="visibleJobs" row-key="id" :empty-text="jobsReadError?'历史暂不可用':jobsRefreshing?'正在读取导入任务':'当前项目没有 ZIP 导入任务'">
    <el-table-column label="文件" min-width="205">
     <template #default="{row}">
      <strong>{{ row.file_name||'ZIP 数据导入' }}</strong>
      <details class="zip-diagnostics"><summary>任务详情</summary>
       <small>任务编号 {{ row.id }}</small>
       <small v-if="row.upload_id">上传会话 {{ row.upload_id }}</small>
       <small v-if="row.stage">处理阶段 {{ row.stage }}</small>
      </details>
     </template>
    </el-table-column>
    <el-table-column label="处理阶段" min-width="180">
     <template #default="{row}">
      <el-tag :type="row.status==='done'?'success':row.status==='failed'?'danger':uploadSync(row)||['paused','unknown','selecting'].includes(row.status)?'warning':'info'">{{ jobStatus(row) }}</el-tag>
      <el-progress v-if="['merging','validating','running'].includes(row.status)&&jobProgress(row)!==null" :percentage="jobProgress(row) ?? 0" :stroke-width="6"/>
      <small v-if="uploadSync(row)">服务端最近记录 · {{ STATUS[row.status] }}</small>
      <small v-if="row.queue_position">队列第 {{ row.queue_position }} 位</small>
     </template>
    </el-table-column>
    <el-table-column label="入库结果" min-width="150">
     <template #default="{row}">
      <span v-if="row.status==='done'&&row.report?.imported_images!=null">已入库 {{ row.report.imported_images }} 张<small v-if="row.report.failed">失败 {{ row.report.failed }} 张</small></span>
      <span v-else-if="row.status==='done'">入库数量未提供</span>
      <span v-else-if="row.status==='failed'" class="zip-error">{{ row.error||'导入失败' }}</span>
      <span v-else>—</span>
     </template>
    </el-table-column>
    <el-table-column label="操作" min-width="205">
     <template #default="{row}">
      <div class="zip-actions">
       <el-button link type="primary" :disabled="busy" @click="openJob(row)">{{ row.status==='selecting'?'确认标签与用途':row.status==='unknown'?'核验任务':'查看任务' }}</el-button>
       <el-button v-if="['selecting','queued','waiting','running','uploading','paused','validating','merging'].includes(String(row.status))" link type="danger" :disabled="busy" @click="confirmCancellation(row)">取消任务</el-button>
       <el-button v-if="row.status==='done'" link @click="viewImported(row)">查看入库素材</el-button>
       <el-button v-if="row.status==='done'&&/^[0-9a-f]{10}$/.test(String(row.batch_id||row.id))" link tag="router-link" :to="{name:'ai-create',params:{projectId},query:{zip_batch:String(row.batch_id||row.id)}}">生成 AI 候选</el-button>
       <label v-if="row.status==='paused'&&!uploadSync(row)&&bySession.get(row.upload_id||row.id)?.phase!=='paused'" class="zip-resume">重新选择原文件继续<input type="file" accept=".zip,application/zip" @change="resumeJob(row,$event)"></label>
      </div>
     </template>
    </el-table-column>
   </el-table>
   <div v-if="jobs.length>JOBS_PER_PAGE" class="zip-actions" aria-label="已加载导入任务分页">
     <el-button size="small" :disabled="jobsPage<=1" @click="jobsPage--">上一页</el-button>
     <span>第 {{jobsPage}} / {{jobsPageCount}} 页 · 已加载 {{jobs.length}} 条</span>
     <el-button size="small" :disabled="jobsPage>=jobsPageCount" @click="jobsPage++">下一页</el-button>
   </div>
   <p class="zip-note">此处显示当前已读取的最近记录，最多 {{MAX_JOBS}} 条。<a :href="legacy">在完整 ZIP 工作台核查历史</a></p>
  </section>
  <div ref="modalRoot" id="native-zip-modal-root"></div>
 </section>
</template>
<style scoped>
.zip-detail-filename{overflow-wrap:anywhere}
.zip-jobs :deep(.el-table__empty-text){width:100%;line-height:1.5;padding:16px;overflow-wrap:anywhere}
.zip-native { min-width: 0; }
.zip-head, .zip-jobs header { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: var(--ui-space-2); }
.zip-head { margin-bottom: var(--ui-space-3); }
.back { color: var(--ui-primary-strong); }
.zip-upload-shell, .zip-jobs { padding: var(--ui-space-3); background: var(--ui-surface); border: 1px solid var(--ui-border); border-radius: var(--ui-radius-panel); }
.zip-upload-shell { margin-block: 12px; }
.zip-drop { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; min-height: 94px; padding: 14px; border: 1px dashed var(--ui-border); border-radius: var(--ui-radius-panel); background: var(--ui-bg); }
.zip-drop:focus-within { border-color: var(--ui-focus); }
.zip-drop.has-files { min-height: 0; }
.zip-drop-icon, .zip-file-icon { font-size: 20px; color: var(--ui-primary); flex: none; }
.zip-drop-copy { flex: 1; min-width: 155px; }
.zip-drop-copy h2 { margin: 0 0 2px; font-size: 15px; }
.zip-drop-copy p { margin: 0; color: var(--ui-text-secondary); font-size: 12px; }
.zip-drop .el-button + .el-button { margin-left: 0; }
.zip-file-list { margin: 10px 0 0; padding: 0; list-style: none; max-height: 280px; overflow: auto; }
.zip-file { display: grid; align-items: center; grid-template-columns: auto minmax(110px,1fr) minmax(140px, 1fr) auto; gap: 12px; padding: 9px 10px; border-bottom: 1px solid var(--ui-border); }
.zip-file-name { min-width: 0; overflow-wrap: anywhere; }
.zip-file:hover { background:var(--ui-surface-muted); }
.zip-file-actions { display:flex; flex-wrap:wrap; align-items:center; gap:4px 8px; }
.zip-file-actions :deep(.el-button) { margin:0; }
.zip-file-name small, .zip-file-stage small { display: block; font-size: 12px; }
.zip-file-name small { color: var(--ui-text-secondary); }
.zip-file-stage { font-size: 12px; }
.zip-file[data-phase="failed"] .zip-file-stage { color: var(--ui-danger); }
.zip-file-stage :deep(.el-progress) { margin-top: 4px; max-width: 220px; }
@media (max-width: 600px) { .zip-file { grid-template-columns: auto 1fr; } .zip-file-stage, .zip-file-actions { grid-column: 2; } }
.zip-jobs header { padding: 0 4px 8px; }
.zip-jobs h2 { margin: 0; font-size: 16px; }
.zip-jobs small, .zip-note { display: block; color: var(--ui-text-secondary); font-size: 12px; overflow-wrap: anywhere; }
.zip-diagnostics { margin-top: 4px; color: var(--ui-text-secondary); font-size: 12px; }
.zip-diagnostics summary { width: fit-content; cursor: pointer; }
.zip-actions { display: flex; flex-wrap: wrap; gap: 4px 10px; align-items: center; }
.zip-actions :deep(.el-button) { margin: 0; }
.zip-resume { display: grid; gap: 4px; font-size: 12px; }
.zip-resume input { max-width: 180px; }
.zip-error { color: var(--ui-danger); overflow-wrap: anywhere; }
</style>
<style>
#native-zip-modal-root { position: fixed; inset: 0; z-index: 3000; background: rgb(23 32 51 / 43%); display: grid; grid-template: minmax(0, 1fr) / minmax(0, 1fr); place-items: center; padding: 14px; }
#native-zip-modal-root:empty { display: none; }
@supports (backdrop-filter:blur(4px)) {
 #native-zip-modal-root { backdrop-filter:blur(4px); }
}
#native-zip-modal-root .modal { width: min(1120px, 100%); max-height: 100%; display: flex; flex-direction: column; background: var(--ui-surface); border: 1px solid var(--ui-border); border-radius: var(--ui-radius-dialog); box-shadow: var(--ui-shadow-dialog); overflow: hidden; }
#native-zip-modal-root .modal-title { display: flex; align-items: center; justify-content: space-between; padding: 10px 16px; border-bottom: 1px solid var(--ui-border); font-size: 17px; }
#native-zip-modal-root .modal-title button { min-width: 32px; min-height: 32px; border: 0; border-radius: var(--ui-radius-control); background: var(--ui-surface-muted); cursor: pointer; font-size: 19px; }
#native-zip-modal-root .modal-body { min-height: 0; padding: 0 16px; overflow: auto; }
#native-zip-modal-root .modal-body > :not(.zip411) { margin-block: 12px; }
#native-zip-modal-root .modal-body .row { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
#native-zip-modal-root .modal-body .alert { padding: 8px 10px; border-radius: var(--ui-radius-control); background: var(--ui-surface-muted); }
#native-zip-modal-root .modal-body .alert.err { color: var(--ui-danger); }
#native-zip-modal-root .modal-body .alert.warn { color: var(--ui-warning); }
#native-zip-modal-root .modal-body .alert.ok { color: var(--ui-success); }
#native-zip-modal-root .modal-body .hidden, #native-zip-modal-root .modal-body [hidden] { display: none; }
</style>
