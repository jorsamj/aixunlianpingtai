<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,onMounted,ref} from 'vue';
import {useRoute,useRouter} from 'vue-router';
import '../../../static/zip-review-presentation.css';
import {legacyUrl} from './navigation';
import {projectLabels} from '../api/upload-batches';
import {mountUppyZipAdapter} from '../../../static/modules/uppy-zip-adapter.js';
import {installZipImportRuntime} from '../../../static/modules/zip-import-runtime.js';
import type {ZipImportRuntime} from '../../../static/modules/zip-import-runtime.js';

interface ZipJob {id:string;batch_id?:string;file_name?:string;status?:string;stage?:string;message?:string;
  progress?:number|null;zip_display_progress?:number;queue_position?:number|null;
  report?:{imported_images?:number;annotated_images?:number;failed?:number};
  error?:string;created_at?:string;upload_id?:string}
const route=useRoute(),router=useRouter(),projectId=String(route.params.projectId);
const target=ref<HTMLElement|null>(null),modalRoot=ref<HTMLElement|null>(null);
const jobs=ref<ZipJob[]>([]),error=ref(''),notice=ref(''),busy=ref(false);
const labels=ref<{code:string;display_name?:string;name?:string}[]>([]);
const transfer=ref<{uploadId:string;file:File|null;paused:boolean;active:boolean}>({uploadId:'',file:null,paused:false,active:false});
const returnKeys=['query','label','annotation_state','quality_status','storage_source_id','source_batch_id','created_from','created_to','page','layout','detail'] as const;
const materialQuery=Object.fromEntries(returnKeys.flatMap(key=>typeof route.query[key]==='string'?[[key,route.query[key]]]:[]));
const materialTarget={name:'materials',params:{projectId},query:materialQuery};
const compat:Record<string,unknown>={project:{id:projectId,labels:[]},page:'数据集',labels:[],import411:null,materialBatchFilter61:''};
// One status Owner: the durable ZipImportRuntime keeps polling the existing
// v19 list/detail endpoints. This page only mirrors its in-memory snapshot, so
// the same upload task is never reconciled by two parallel list pollers.
const MIRROR_INTERVAL_MS=1000, MAX_JOBS=50;
let runtime:ZipImportRuntime|null=null,handle:{uppy:unknown;destroy:()=>void}|null=null,mirrorTimer:number|undefined;
const controller=new AbortController();
const alive=()=>!controller.signal.aborted;
const savedGlobals:{[key:string]:unknown}={};
const GLOBAL_KEYS=['modal','closeModal','setPage','refreshLabels414','reloadMaterialPage61',
  'ZipImportRuntime','doUploadZip426','doImportData'];
const STATUS:Record<string,string>={uploading:'正在上传',paused:'已暂停',merging:'服务端合并',validating:'校验与扫描',selecting:'等待标签确认',queued:'后台排队',waiting:'等待处理',running:'正在解压与入库',done:'导入完成',failed:'失败',cancelled:'已取消',unknown:'状态待核验'};
const legacy=legacyUrl(projectId,'数据集','','','material-zip')+'&'+new URLSearchParams({return_query:new URLSearchParams(materialQuery).toString()});
const activeTransfer=computed(()=>transfer.value.active||transfer.value.paused);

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
  if(!alive())return;
  try{await runtime?.reconcile?.(reason)}
  catch(cause){if(alive()&&!jobs.value.length)error.value=cause instanceof Error?cause.message:'导入任务读取失败'}
  finally{syncJobs()}
}
function syncJobs(){
  if(!alive())return;
  const snapshot=runtime?.snapshot?.();
  jobs.value=Array.isArray(snapshot?.jobs)?snapshot.jobs.slice(0,MAX_JOBS):[];
}
function jobStatus(job:ZipJob){return STATUS[String(job.status||'').toLowerCase()]||String(job.status||'未提供')}
function jobProgress(job:ZipJob){
  const value=job.zip_display_progress??job.progress;
  return typeof value==='number'&&Number.isFinite(value)?Math.max(0,Math.min(100,Math.round(value))):null;
}
async function openJob(job:ZipJob){
  busy.value=true;
  try{await runtime?.openTask?.(job.id);syncJobs()}
  catch(cause){error.value=cause instanceof Error?cause.message:'打开 ZIP 任务失败'}
  finally{busy.value=false}
}
async function cancelJob(job:ZipJob){
  if(!runtime)return;
  busy.value=true;
  try{await runtime.cancelJob?.(job.id);syncJobs()}
  catch(cause){error.value=cause instanceof Error?cause.message:'取消 ZIP 任务失败'}
  finally{busy.value=false}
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
async function pauseTransfer(){
  const current=transfer.value;
  if(!runtime||!current.uploadId)return;
  busy.value=true;
  try{
    const confirmed=await runtime.pauseUpload?.(current.uploadId);
    if(confirmed!==false&&transfer.value.uploadId===current.uploadId&&transfer.value.paused)notice.value='已暂停传输。';
  }catch(cause){error.value=cause instanceof Error?cause.message:'暂停 ZIP 传输失败'}
  finally{busy.value=false}
}
async function resumeTransfer(){
  const current=transfer.value;
  if(!runtime||!current.uploadId)return;
  if(!current.file){error.value='请从任务列表重新选择原 ZIP 文件。';return}
  busy.value=true;
  try{
    await runtime.resumeTransfer?.(current.file,current.uploadId);
  }catch(cause){error.value=cause instanceof Error?cause.message:'继续 ZIP 传输失败'}
  finally{busy.value=false}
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
        projectId,onFallback:()=>{error.value='ZIP 上传界面加载失败，请使用完整 ZIP 工作台。'},notify:message=>{notice.value=String(message||'')}});
    }catch(cause){error.value=cause instanceof Error?cause.message:'ZIP 上传界面加载失败'}
  }
  if(!alive()){handle?.destroy();handle=null;return}
  runtime?.subscribeTransfers?.((event:Record<string,unknown>)=>{
    if(String(event.projectId||'')!==projectId)return;
    const uploadId=String(event.uploadId||'');
    if(event.type==='session'&&uploadId)transfer.value={uploadId,file:event.file instanceof File?event.file:null,paused:false,active:true};
    if(uploadId&&transfer.value.uploadId===uploadId){
      if(event.type==='paused')transfer.value={...transfer.value,active:false,paused:true};
      if(['processing','error','success','cancelled'].includes(String(event.type)))
        transfer.value={...transfer.value,active:false,paused:false};
    }
    if(event.type==='success')syncJobs();
    if(event.type==='error')error.value=String((event.error as Error)?.message||event.message||'ZIP 上传失败');
  });
  await loadJobs('native-page-bootstrap');
  if(!alive())return;
  const requested=String(route.query.job||'').trim();
  if(requested){await runtime?.openTask?.(requested);syncJobs()}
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
  <section class="zip-upload-shell" aria-label="添加 ZIP 文件">
   <div ref="target" class="zip-uppy" aria-label="ZIP 上传" tabindex="-1"></div>
   <div v-if="activeTransfer" class="zip-transfer" aria-live="polite">
    <span>{{ transfer.file?.name || '当前文件' }}<template v-if="transfer.paused"> · 已暂停</template></span>
    <el-button v-if="!transfer.paused" data-zip-pause size="small" :loading="busy" @click="pauseTransfer">暂停传输</el-button>
    <el-button v-else data-zip-resume size="small" type="primary" :loading="busy" @click="resumeTransfer">继续传输</el-button>
   </div>
  </section>
  <section class="zip-jobs">
   <header><h2>导入任务</h2><el-button size="small" :loading="busy" @click="loadJobs('native-page-manual')">刷新任务</el-button></header>
   <el-table :data="jobs" row-key="id" empty-text="当前项目没有 ZIP 导入任务">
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
      <el-tag :type="row.status==='done'?'success':row.status==='failed'?'danger':['paused','unknown','selecting'].includes(row.status)?'warning':'info'">{{ jobStatus(row) }}</el-tag>
      <el-progress v-if="['merging','validating','running'].includes(row.status)&&jobProgress(row)!==null" :percentage="jobProgress(row) ?? 0" :stroke-width="6"/>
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
       <el-button v-if="['selecting','queued','waiting','running','uploading','paused','validating','merging'].includes(String(row.status))" link type="danger" :disabled="busy" @click="cancelJob(row)">取消任务</el-button>
       <el-button v-if="row.status==='done'" link @click="viewImported(row)">查看入库素材</el-button>
       <el-button v-if="row.status==='done'&&/^[0-9a-f]{10}$/.test(String(row.batch_id||row.id))" link tag="router-link" :to="{name:'ai-create',params:{projectId},query:{zip_batch:String(row.batch_id||row.id)}}">生成 AI 候选</el-button>
       <label v-if="row.status==='paused'" class="zip-resume">重新选择原文件继续<input type="file" accept=".zip,application/zip" @change="resumeJob(row,$event)"></label>
      </div>
     </template>
    </el-table-column>
   </el-table>
   <p v-if="jobs.length===MAX_JOBS" class="zip-note">显示最近 {{ MAX_JOBS }} 条导入任务</p>
  </section>
  <div ref="modalRoot" id="native-zip-modal-root"></div>
 </section>
</template>
<style scoped>
.zip-native { min-width: 0; }
.zip-head, .zip-jobs header, .zip-transfer { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: var(--ui-space-2); }
.zip-head { margin-bottom: var(--ui-space-3); }
.back { color: var(--ui-primary-strong); }
.zip-upload-shell, .zip-jobs { padding: var(--ui-space-3); background: var(--ui-surface); border: 1px solid var(--ui-border); border-radius: var(--ui-radius-panel); }
.zip-upload-shell { margin-block: 12px; }
.zip-upload-shell :deep(.uppy-Dashboard-inner) { border-radius: var(--ui-radius-control); }
.zip-transfer { margin-top: 8px; padding: 6px 2px 0; font-size: 13px; overflow-wrap: anywhere; }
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
