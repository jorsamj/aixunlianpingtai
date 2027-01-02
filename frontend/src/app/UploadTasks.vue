<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref} from 'vue';
import {useRoute,useRouter} from 'vue-router';
import {request} from './http';
import {completeReadSnapshotRevalidation} from './workspace-read-cache';
import {useWorkspace} from './main';
import {confirmMaterialSelection,saveMaterialSelection} from './material-selection';
import {getUploadBatchReceipt,type UploadBatchReceipt} from '../api/upload-batches';
import {
  isUploadSessionUnresolved,listUploadSessions,readOwnedUploadSession,updateUploadIndex,
  withUploadIdentityLock,writeUploadSession,
} from '../../../static/modules/material-upload-session.js';
import type {UploadSessionRecord} from '../../../static/modules/material-upload-session.js';

interface ImageSessionRow {key:string;session:UploadSessionRecord;status:string;statusLabel:string;
  uploaded:number;failed:number;pending:number;error:string;recoverable:boolean;pendingConfirm:boolean;
  partial:boolean}
interface ZipJob {id:string;file_name?:string;status?:string;stage?:string;message?:string;
  progress?:number|null;zip_display_progress?:number;queue_position?:number|null;
  report?:{imported_images?:number;annotated_images?:number};error?:string;upload_id?:string}
interface UnifiedRow {key:string;type:'image'|'zip';title:string;status:string;statusLabel:string;
  transfer:string;stage:string;success:number|null;failed:number|null;detail:string;error?:string;
  recoverable:boolean;pendingConfirm:boolean;partial?:boolean;session?:UploadSessionRecord;job?:ZipJob;requestId?:string}
const route=useRoute(),router=useRouter(),projectId=String(route.params.projectId),workspace=useWorkspace();
const zipJobs=ref<ZipJob[]>([]),imageSessions=ref<ImageSessionRow[]>([]);
const busy=ref(false),error=ref(''),loadedAt=ref('');
const controller=new AbortController();
let timer:number|undefined;
const alive=()=>!controller.signal.aborted;
const actorKey=computed(()=>String(workspace.actorKey||workspace.username||''));
const materialKeys=['query','label','annotation_state','processing_status','quality_status','storage_source_id','source_batch_id','created_from','created_to','dataset_id','page','layout','detail'];
function contextQuery(){
  const query:Record<string,string>={};
  for(const key of materialKeys){
    const value=route.query[key];
    if(typeof value==='string'&&value)query[key]=value;
  }
  if(typeof route.query.returnTo==='string'&&route.query.returnTo)query.returnTo=route.query.returnTo;
  return query;
}
function childQuery(){return {...contextQuery(),back:route.fullPath}}
const ZIP_STATUS:Record<string,string>={uploading:'传输中',paused:'已暂停',merging:'服务端合并',validating:'校验与扫描',selecting:'等待标签确认',queued:'后台排队',waiting:'等待处理',running:'正在解压与入库',done:'导入完成',failed:'失败',cancelled:'已取消',unknown:'状态待核验'};
const rows=computed<UnifiedRow[]>(()=>{
  const result:UnifiedRow[]=[];
  for(const batch of imageSessions.value){
    result.push({key:'image:'+batch.key,type:'image',title:`图片上传批次 · ${batch.session.totalFiles} 张`,
      status:batch.status,statusLabel:batch.statusLabel,transfer:'本机 request_id 索引',
      stage:`成功 ${batch.uploaded} · 失败 ${batch.failed} · 待确认 ${batch.pending}`,
      success:batch.uploaded,failed:batch.failed,
      detail:`request_id ${batch.session.requestIds[0]||'未提供'}`,error:batch.error,partial:batch.partial,
      recoverable:batch.recoverable,pendingConfirm:batch.pendingConfirm,session:batch.session,
      requestId:batch.session.requestIds[0]});
  }
  for(const job of zipJobs.value){
    const status=String(job.status||'').toLowerCase();
    result.push({key:'zip:'+job.id,type:'zip',title:job.file_name||'ZIP 数据集导入',status,
      statusLabel:ZIP_STATUS[status]||status||'未提供',
      transfer:['uploading','paused'].includes(status)?'浏览器分片传输中':status==='merging'?'分片已交付，服务端合并':'传输已结束',
      stage:job.stage||job.message||'阶段未提供',
      success:status==='done'?(job.report?.imported_images??0):null,
      failed:status==='failed'?1:null,
      detail:job.error||`import_job_id ${job.id}${job.queue_position?` · 队列第 ${job.queue_position} 位`:''}`,
      recoverable:['unknown','failed'].includes(status),
      pendingConfirm:status==='selecting',job});
  }
  return result;
});
const active=computed(()=>rows.value.some(row=>['uploading','paused','merging','validating','selecting','queued','waiting','running','unknown',
  'UPLOADING','INTERRUPTED','UNKNOWN'].includes(row.status)));
const imageRows=computed(()=>rows.value.filter(row=>row.type==='image'));

interface ReceiptAccumulator {uploadedIds:Set<string>;failed:number;pending:number;checked:number;
  succeededReceipts:number;failedReceipts:number;unknownReceipts:number;missing:number;errorText:string;batches:Set<string>}
interface ReceiptCacheEntry {row:ImageSessionRow;fetchedAt:number;idsKey:string;complete:boolean;nextOffset:number;acc:ReceiptAccumulator}
const receiptCache=new Map<string,ReceiptCacheEntry>();
const MAX_RECEIPT_REQUESTS=120;
const ACTIVE_TTL=2500,PARTIAL_TTL=15000,PENDING_TTL=15000,HISTORY_TTL=60000;
let loading=false,receiptBudget=0;
function emptyReceiptAccumulator():ReceiptAccumulator{
  return {uploadedIds:new Set(),failed:0,pending:0,checked:0,succeededReceipts:0,failedReceipts:0,
    unknownReceipts:0,missing:0,errorText:'',batches:new Set()};
}

async function fetchReceipts(ids:string[]){
  const receipts:UploadBatchReceipt[]=[];let missing=0,errorText='';
  for(let offset=0;offset<ids.length;offset+=4){
    const chunk=ids.slice(offset,offset+4);
    const results=await Promise.all(chunk.map(async requestId=>{
      try{return {receipt:await getUploadBatchReceipt(projectId,requestId,controller.signal)}}
      catch(cause){
        const status=(cause as {httpStatus?:number}).httpStatus;
        return {status,cause};
      }
    }));
    for(const result of results){
      if(result.receipt)receipts.push(result.receipt);
      else if(result.status===404)missing+=1;
      else errorText=result.cause instanceof Error?result.cause.message:'回执读取失败';
    }
  }
  return {receipts,missing,errorText};
}

function accumulateReceipts(acc:ReceiptAccumulator,receipts:UploadBatchReceipt[]){
  for(const receipt of receipts){
    const status=String(receipt.upload_request_status||'SUCCEEDED').toUpperCase();
    if(status==='SUCCEEDED'){
      acc.succeededReceipts+=1;
      if(receipt.id)acc.batches.add(String(receipt.id));
      for(const item of receipt.items||[]){
        const id=String((item as {image?:{id?:string}}).image?.id||item.image_id||'');
        if(id)acc.uploadedIds.add(id);
        if(String((item as {decision?:string}).decision||'pending')==='pending')acc.pending+=1;
      }
      acc.failed+=(receipt.upload_failed||[]).length;
    }else if(status==='FAILED'){
      acc.failedReceipts+=1;
    }else{
      acc.unknownReceipts+=1;
    }
  }
}

async function loadImageSession(session:UploadSessionRecord,force=false,limit=MAX_RECEIPT_REQUESTS):Promise<{row:ImageSessionRow;used:number}>{
  const cacheKey=session.requestIds[0]||session.createdAt;
  const idsKey=session.requestIds.join('|');
  const cached=receiptCache.get(cacheKey);
  const age=Date.now()-(cached?.fetchedAt||0);
  const ttl=!cached?.complete?PARTIAL_TTL
    :session.pendingDecision>0?PENDING_TTL
      :isUploadSessionUnresolved(session)?ACTIVE_TTL:HISTORY_TTL;
  if(!force&&cached?.idsKey===idsKey&&age<ttl)return {row:cached.row,used:0};
  const totalIds=session.requestIds.length;
  const continuing=Boolean(cached&&cached.idsKey===idsKey&&!cached.complete&&cached.nextOffset>0);
  const acc=continuing?cached!.acc:emptyReceiptAccumulator();
  const start=continuing?cached!.nextOffset:0;
  const take=Math.max(0,Math.min(limit,receiptBudget,Math.max(0,totalIds-start)));
  if(!take){
    if(cached?.idsKey===idsKey)return {row:cached.row,used:0};
    return {row:imageRowFromAccumulator(session,cacheKey,acc,totalIds,false,'本轮回执读取预算已用完，尚未核验'),used:0};
  }
  const windowIds=session.requestIds.slice(start,start+take);
  const fetched=await fetchReceipts(windowIds);
  accumulateReceipts(acc,fetched.receipts);
  acc.checked+=windowIds.length;
  acc.missing+=fetched.missing;
  if(fetched.errorText)acc.errorText=fetched.errorText;
  const next=start+take;
  const complete=next>=totalIds&&acc.missing===0&&!acc.errorText
    &&acc.checked===totalIds&&acc.succeededReceipts+acc.failedReceipts+acc.unknownReceipts===totalIds;
  const nextOffset=complete?0:next>=totalIds?0:next;
  const partialMessage=!complete
    ?(acc.errorText?acc.errorText
      :`${totalIds>100?'该会话超过 100 个分片，不会一次读完；':''}已核验 ${acc.checked}/${totalIds} 个回执；未核验部分保持待确认，刷新继续后续批次。`)
    :'';
  const row=imageRowFromAccumulator(session,cacheKey,acc,totalIds,complete,partialMessage);
  receiptCache.set(cacheKey,{row,fetchedAt:Date.now(),idsKey,complete,nextOffset,acc});
  if(complete&&session.requestIds[0]&&(session.pendingDecision!==acc.pending
      ||session.confirmationState!==(acc.pending?'PENDING':'DONE'))){
    await updateUploadIndex({actorKey:actorKey.value,projectId,id:session.requestIds[0],
      patch:{pendingDecision:acc.pending,confirmationState:acc.pending?'PENDING':'DONE'}});
  }
  return {row,used:take};
}

function imageRowFromAccumulator(session:UploadSessionRecord,key:string,acc:ReceiptAccumulator,totalIds:number,complete:boolean,error:string):ImageSessionRow{
  const total=Math.max(totalIds,session.requestIds.length);
  const allSucceeded=complete&&acc.succeededReceipts===total&&acc.failedReceipts===0;
  const status=allSucceeded?'SUCCEEDED':complete&&acc.failedReceipts>0?'FAILED':'UNKNOWN';
  return {key,session,status,
    statusLabel:status==='SUCCEEDED'?'服务器已入库':status==='FAILED'?'失败':'待核验',
    uploaded:acc.uploadedIds.size,failed:acc.failed,pending:acc.pending,partial:!complete,error,
    recoverable:status!=='SUCCEEDED'||!complete,pendingConfirm:acc.pending>0};
}

async function load(force=false){
  if(!alive()||loading)return;
  loading=true;busy.value=true;error.value='';receiptBudget=MAX_RECEIPT_REQUESTS;
  try{
    const sessions=listUploadSessions({actorKey:actorKey.value,projectId})
      .sort((left,right)=>Number(isUploadSessionUnresolved(right))
        -Number(isUploadSessionUnresolved(left))
        ||Number(right.pendingDecision>0)-Number(left.pendingDecision>0));
    const loaded:ImageSessionRow[]=[];
    for(let index=0;index<sessions.length;index++){
      const remainingAfter=sessions.length-index-1;
      const share=Math.max(1,receiptBudget-remainingAfter);
      const result=await loadImageSession(sessions[index],force,share);
      receiptBudget=Math.max(0,receiptBudget-result.used);
      loaded.push(result.row);
    }
    // Pending/recovery rows stay visible before historical successes when the
    // bounded local index reaches its limit.
    loaded.sort((left,right)=>{
      const weight=(row:ImageSessionRow)=>row.recoverable||row.pendingConfirm?0:1;
      return weight(left)-weight(right)||String(right.session.updatedAt).localeCompare(String(left.session.updatedAt));
    });
    imageSessions.value=loaded;
    const zip=await request<{ok:boolean;items:ZipJob[]}>(`/api/v19/projects/${encodeURIComponent(projectId)}/import/jobs`,{signal:controller.signal});
    zipJobs.value=(zip.items||[]).slice(0,50);
    loadedAt.value=new Date().toLocaleTimeString();
    if(!active.value)completeReadSnapshotRevalidation(['materials','negative-pool'],projectId);
  }catch(cause){if(alive())error.value=cause instanceof Error?cause.message:'上传任务读取失败'}
  finally{loading=false;busy.value=false}
}
function refresh(){void load(true)}
function openNativeUpload(){void router.push({name:'material-upload',params:{projectId},query:childQuery()})}
async function continueSession(row:ImageSessionRow){
  let switched=false;
  try{
    await withUploadIdentityLock({actorKey:actorKey.value,projectId},async()=>{
      const current=readOwnedUploadSession({actorKey:actorKey.value,projectId}).session;
      if(current&&isUploadSessionUnresolved(current)
          &&current.requestIds[0]!==row.session.requestIds[0]){
        error.value='当前存在另一笔未核验的上传请求；请先核验它，不能覆盖其身份。';
        return;
      }
      const result=writeUploadSession({actorKey:actorKey.value,projectId,patch:{
        totalFiles:row.session.totalFiles,requestIds:row.session.requestIds,batchIds:row.session.batchIds,
        status:row.session.status,failed:row.session.failed,requestSeed:row.session.requestSeed,
        deferred:row.session.deferred,pendingDecision:row.pending,
        confirmationState:row.pending?'PENDING':'DONE',
      }});
      if(!result.ok){error.value='浏览器无法保存该上传会话身份；未切换。';return}
      switched=true;
    });
  }catch(cause){error.value=cause instanceof Error?cause.message:'另一个标签页正在修改上传身份，未切换。'}
  if(switched)void router.push({name:'material-upload',params:{projectId},query:childQuery()});
}
async function viewImages(row:ImageSessionRow){
  const actor=workspace.actorKey;
  const ids:string[]=[];
  const unreadable:string[]=[];
  for(const requestId of row.session.requestIds){
    if(!alive())return;
    try{
      const receipt=await getUploadBatchReceipt(projectId,requestId,controller.signal);
      for(const item of receipt.items||[]){
        const id=String(item.image?.id||item.image_id||'');
        if(id)ids.push(id);
      }
    }catch{unreadable.push(requestId);}
  }
  if(!ids.length){error.value='服务器回执没有可定位的已入库素材。';return}
  if(unreadable.length){
    error.value=`仍有 ${unreadable.length} 个上传请求回执未读取，未切换素材库；请刷新后重试。`;
    return;
  }
  try{
    const selected=[...new Set(ids)];
    const revision=await confirmMaterialSelection(projectId,selected,controller.signal);
    if(!alive()||workspace.actorKey!==actor)return;
    saveMaterialSelection(actor,projectId,selected,revision);
    await router.push({name:'materials',params:{projectId},query:{...childQuery(),detail:undefined}});
  }catch(cause){if(alive())error.value='无法核对上传回执中的素材：'+(cause as Error).message}
}
function zipProgress(job:ZipJob){const value=job.zip_display_progress??job.progress;
  return typeof value==='number'&&Number.isFinite(value)?Math.max(0,Math.min(100,Math.round(value))):0}
function openNativeZip(){void router.push({name:'material-zip-import',params:{projectId},query:childQuery()})}
function openJob(job?:ZipJob){void router.push({name:'material-zip-import',params:{projectId},query:{...childQuery(),...(job?{job:job.id}:{})}})}
function viewMaterials(job?:ZipJob){void router.push({name:'materials',params:{projectId},query:{...childQuery(),...(job?{source_batch_id:job.id}:{})}})}
onMounted(()=>{void load();timer=window.setInterval(()=>{if(active.value)void load()},3000)});
onBeforeUnmount(()=>{controller.abort();if(timer!==undefined)window.clearInterval(timer)});
</script>
<template><section class="upload-tasks"><header class="tasks-head"><div><p>查看图片上传回执、待确认素材和 ZIP 导入任务。</p></div><div class="head-actions"><el-button type="primary" @click="openNativeUpload">上传图片</el-button><el-button @click="openNativeZip">ZIP 数据集导入</el-button><el-button :loading="busy" @click="refresh">刷新</el-button></div></header>
 <el-alert v-if="error" :title="error" type="error" :closable="false"/>
 <el-alert v-if="!rows.length&&!busy" title="当前账号与项目没有可核验的上传批次；不会扫描其他账号或其他浏览器的本地记录。" type="info" :closable="false"/>
 <section class="task-section"><header><div><h3>图片上传回执</h3><p>显示当前账号在本机发起的批次，以服务器回执确认入库。</p></div><small v-if="loadedAt">更新于 {{ loadedAt }}</small></header><el-table :data="imageRows" row-key="key" empty-text="本机没有可核验的图片上传批次"><el-table-column label="批次" min-width="220"><template #default="{row}"><b>{{ row.title }}</b><small>{{ row.requestId }}</small><small v-if="row.partial">{{ row.error || '回执尚未全部核验，未核验部分保持待确认。' }}</small></template></el-table-column><el-table-column label="状态" min-width="150"><template #default="{row}"><el-tag type="info">{{ row.statusLabel }}</el-tag><small v-if="row.pendingConfirm">待人工确认</small><small v-if="row.recoverable">待核验</small><small>{{ row.transfer }}</small></template></el-table-column><el-table-column label="服务端回执" min-width="220"><template #default="{row}">{{ row.stage }}<small>{{ row.detail }}</small></template></el-table-column><el-table-column label="操作" min-width="210"><template #default="{row}"><div class="row-actions"><el-button v-if="row.recoverable" link type="primary" @click="continueSession(row)">核验 / 继续处理</el-button><el-button v-if="row.pendingConfirm" link type="primary" @click="continueSession(row)">继续上传确认</el-button><el-button v-if="row.uploaded" link @click="viewImages(row)">查看已入库素材</el-button></div></template></el-table-column></el-table></section>
 <section class="task-section"><header><div><h3>ZIP 导入任务</h3><p>后台处理中可以离开页面；入库结果以任务状态为准。</p></div><small>最多展示最近 50 条</small></header><el-table :data="zipJobs" row-key="id" empty-text="当前项目没有 ZIP 导入任务"><el-table-column label="文件 / 任务" min-width="220"><template #default="{row}"><b>{{ row.file_name||'ZIP 数据集导入' }}</b><small>import_job_id {{ row.id }}</small><small v-if="row.upload_id&&row.upload_id!==row.id">upload_id {{ row.upload_id }}</small></template></el-table-column><el-table-column label="传输 / 阶段" min-width="220"><template #default="{row}"><el-tag type="info">{{ ZIP_STATUS[String(row.status||'').toLowerCase()]||row.status||'未提供' }}</el-tag><small v-if="row.pendingConfirm">待人工确认</small><small v-if="row.recoverable">可重新核验</small><el-progress :percentage="zipProgress(row)" :stroke-width="8"/><small>{{ row.stage||row.message||'阶段未提供' }}</small><small v-if="row.queue_position">队列第 {{ row.queue_position }} 位</small></template></el-table-column><el-table-column label="入库结果" min-width="150"><template #default="{row}"><span v-if="row.status==='done'">已入库 {{ row.report?.imported_images??0 }} 张</span><span v-else-if="row.status==='failed'">{{ row.error||'失败' }}</span><span v-else>未到正式终态</span></template></el-table-column><el-table-column label="操作" min-width="230"><template #default="{row}"><el-button link type="primary" @click="openJob(row)">查看 / 标签确认</el-button><el-button v-if="row.status==='done'" link @click="viewMaterials(row)">查看入库素材</el-button></template></el-table-column></el-table></section>
 <p class="footnote">图片上传：按原 request_id 查询，不自动重复提交。ZIP：关闭视图不会取消后台任务，取消必须从任务操作明确发起。</p>
</section></template>
<style scoped>
.upload-tasks{padding:24px;min-width:0}.tasks-head{display:flex;justify-content:space-between;gap:16px;align-items:flex-start;margin-bottom:16px}.tasks-head h2{margin:8px 0 6px;font-size:22px}.tasks-head p{margin:0;color:var(--workspace-muted);line-height:1.7;max-width:760px}.back{border:0;background:transparent;color:var(--el-color-primary);cursor:pointer;padding:0}.head-actions{display:flex;gap:8px;flex-wrap:wrap}.task-section{background:var(--ui-surface);border:1px solid var(--ui-border);border-radius:12px;padding:16px;margin:16px 0}.task-section header{display:flex;justify-content:space-between;gap:12px;align-items:flex-start}.task-section h3{margin:0 0 4px;font-size:17px}.task-section p{margin:0 0 12px;color:var(--workspace-muted);font-size:13px}.task-section small{display:block;color:var(--workspace-muted);line-height:1.6;overflow-wrap:anywhere}.row-actions{display:flex;flex-direction:column;align-items:flex-start;gap:4px}.row-actions :deep(.el-button){margin:0}.footnote{font-size:12px;color:var(--workspace-muted);line-height:1.8;margin:14px 0 0}@media(max-width:720px){.upload-tasks{padding:14px}.tasks-head{flex-direction:column}}
</style>

<style scoped>
.tasks-head h2{font-size:20px;line-height:1.3}.tasks-head p{font-size:13px;line-height:1.6}.back:focus-visible{outline:2px solid var(--el-color-primary,var(--ui-primary));outline-offset:3px;border-radius:2px}.head-actions :deep(.el-button + .el-button){margin-left:0}.task-section{border-color:var(--el-border-color-light,var(--ui-border));border-radius:8px;background:var(--el-bg-color,var(--ui-surface))}.task-section h3{font-size:16px}.task-section :deep(.el-table .cell){line-height:1.6;overflow-wrap:anywhere}.task-section :deep(.el-table th.el-table__cell){background:var(--el-fill-color-light,var(--ui-surface-muted))}.task-section :deep(.el-tag){margin-bottom:4px}.row-actions{gap:2px}.footnote{line-height:1.6}
@media(max-width:720px){.task-section{padding:12px}.task-section header{flex-wrap:wrap}}
</style>
