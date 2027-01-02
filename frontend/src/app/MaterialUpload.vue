<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,onMounted,reactive,ref} from 'vue';
import {onBeforeRouteLeave,useRoute,useRouter} from 'vue-router';
import {request} from './http';
import {invalidateReadSnapshots} from './workspace-read-cache';
import {useWorkspace} from './main';
import {confirmMaterialSelection,saveMaterialSelection} from './material-selection';
import {storageSourcesUrl,type StorageSource} from './storage-management';
import {getUploadBatchReceipt,projectLabels} from '../api/upload-batches';
import {materialMediaUrl} from '../api/materials';
import {mountImageUppyView} from '../../../static/modules/uppy-image-view.js';
import {uploadMaterialFilesSequentially,requestMaterialChunkRecoverable,partitionMaterialFiles} from '../../../static/modules/material-upload-runtime.js';
import {installUploadConfirmationRuntime,uploadSessionKey,confirmationSessionKey} from '../../../static/modules/upload-confirmation.js';
import {
  clearUploadSession,isUploadSessionUnresolved,readOwnedUploadSession,uploadRequestIds,
  withUploadIdentityLock,writeUploadSession,} from '../../../static/modules/material-upload-session.js';
import type {ImageUppyEvent,ImageUppyUploadOptions,ImageUploadRuntime} from '../../../static/modules/uppy-image-view.js';
import type {UploadConfirmationRuntime} from '../../../static/modules/upload-confirmation.js';
import type {UploadSessionRecord} from '../../../static/modules/material-upload-session.js';

const props=defineProps<{embedded?:boolean;targetSource?:string}>();
const emit=defineEmits<{close:[];selected:[ids:string[],revision:number]}>();
interface FailedFile {name: string; reason: string}
interface PreviewImage {url: string; name: string}

const route=useRoute(),router=useRouter(),projectId=String(route.params.projectId),workspace=useWorkspace();
const host=ref<HTMLElement|null>(null),confirmationHost=ref<HTMLElement|null>(null);
const busy=ref(false),fallback=ref(false),uppyReady=ref(false),error=ref(''),notice=ref('');
const labels=ref<{code:string;display_name?:string;name?:string}[]>([]);
const failedFiles=ref<FailedFile[]>([]),batchIds=ref<string[]>([]),uploadedIds=ref<string[]>([]);
const session=ref<UploadSessionRecord|null>(null),unowned=ref<UploadSessionRecord|null>(null);
const retryNames=ref<string[]|null>(null),preview=ref<PreviewImage|null>(null);
const ambiguousNames=ref(new Set<string>());
const stage=ref('选择图片后开始上传；网络传输完成不等于服务器入库。');
const summary=reactive({total:0,confirmed:0,uploaded:0,failed:0,chunks:0,chunk:0,ratio:0,loaded:0,totalBytes:0});
let handle:{uppy:unknown;destroy:()=>void}|null=null;
let confirmation:UploadConfirmationRuntime|null=null;
const uploading=ref(false);
let uploadPromise:Promise<unknown>|null=null,generation=0,transferConfirming=false;
const controller=new AbortController();
const alive=()=>!controller.signal.aborted;
const actorKey=computed(()=>String(workspace.actorKey||workspace.username||''));
const unresolved=computed(()=>isUploadSessionUnresolved(session.value));
// The active transfer owns its UPLOADING identity; only an interrupted or
// unknown session blocks and replaces the upload host.
const storageSourceId=ref('default_local'),storageSourceName=ref('平台本地存储');
const sourceBlocked=ref(false),sourceError=ref('');
const uploadBlocked=computed(()=>sourceBlocked.value||(unresolved.value&&!uploading.value));
const recoverable=computed(()=>!!session.value?.requestIds.length&&unresolved.value);
const requestedSource=props.targetSource||(typeof route.query.target_storage_source_id==='string'?route.query.target_storage_source_id:'');
async function loadUploadSource(){
  try{
    const result=await request<{items:StorageSource[]}>(storageSourcesUrl,{signal:controller.signal});
    if(!alive())return;
    if(!Array.isArray(result.items))throw new Error('存储来源响应无效');
    const options=result.items.filter(row=>row.enabled!==false);
    if(requestedSource){
      const requested=options.find(row=>row.id===requestedSource);
      if(!requested){
        storageSourceId.value='';storageSourceName.value='';
        sourceBlocked.value=true;
        sourceError.value='所选保存位置不可用或未启用，请重新选择保存位置后再上传。';
        return;
      }
      storageSourceId.value=requested.id;
      storageSourceName.value=requested.name||requested.id;
      sourceBlocked.value=false;sourceError.value='';
      return;
    }
    const selected=options.find(row=>row.id==='default_local')||options.find(row=>row.is_default)||options[0];
    if(!selected){
      storageSourceId.value='';storageSourceName.value='';
      sourceBlocked.value=true;
      sourceError.value='当前没有可用的保存位置，请重新选择保存位置后再上传。';
      return;
    }
    storageSourceId.value=selected.id;
    storageSourceName.value=selected.name||'平台本地存储';
    sourceBlocked.value=false;sourceError.value='';
  }catch(cause){
    storageSourceId.value='';storageSourceName.value='';
    if(!controller.signal.aborted){
      sourceBlocked.value=true;
      sourceError.value='保存位置读取失败，请重新选择保存位置后再上传。';
    }
  }
}
const materialQueryKeys=['query','label','annotation_state','sample_kind','processing_status','quality_status','storage_source_id','source_batch_id','created_from','created_to','dataset_id','page','layout','density','detail'];
function materialsTarget(extra:Record<string,string|undefined>={}){
  const back=typeof route.query.back==='string'?route.query.back:'';
  if(back.startsWith('/projects/')){
    const target=router.resolve(back);
    if(target.name==='materials'&&target.params.projectId===projectId)
      return {name:'materials',params:{projectId},query:{...target.query,page:undefined,detail:undefined,...extra}};
  }
  const query:Record<string,string|undefined>={};
  for(const key of materialQueryKeys){const value=route.query[key];if(typeof value==='string'&&value)query[key]=value}
  if(typeof route.query.returnTo==='string'&&route.query.returnTo)query.returnTo=route.query.returnTo;
  return {name:'materials',params:{projectId},query:{...query,...extra}};
}
function aiBatchTarget(){
  const batch=batchIds.value[batchIds.value.length-1];
  return {name:'ai-tasks',params:{projectId},query:{source_batch_id:batch,back:route.fullPath,create:'1',
    ...(typeof route.query.returnTo==='string'?{returnTo:route.query.returnTo}:{})}};
}
const aiBatchHref=computed(()=>router.resolve(aiBatchTarget()).href);
const pct=computed(()=>summary.total?Math.round(summary.confirmed/summary.total*100):0);
const hasCompleteReceipt=computed(()=>summary.total>0&&summary.confirmed===summary.total&&!unresolved.value);
const hasUploadResult=computed(()=>hasCompleteReceipt.value&&!uploading.value);
const retryableFailureNames=computed(()=>[...new Set(failedFiles.value.map(row=>row.name)
  .filter(name=>name&&!ambiguousNames.value.has(name)))]);


function loadSession(){
  const value=readOwnedUploadSession({actorKey:actorKey.value,projectId});
  session.value=value.session;unowned.value=value.unowned||null;
  failedFiles.value=[];batchIds.value=[...value.session?.batchIds||[]];uploadedIds.value=[];
  summary.total=value.session?.totalFiles||0;summary.confirmed=0;
  summary.uploaded=0;summary.failed=value.session?.failed||0;
  return value.session;
}
function saveSession(patch:Partial<UploadSessionRecord>,{silent=false,protectCurrent=false}={}):boolean{
  const result=writeUploadSession({actorKey:actorKey.value,projectId,patch,protectCurrent});
  if(!result.ok){
    if(!silent)error.value='浏览器无法保存上传请求身份，已停止；请允许站点存储后再试。';
    return false;
  }
  session.value=result.session;
  return true;
}
function seed(){
  const value=globalThis.crypto?.randomUUID?.().replace(/-/g,'')||Math.random().toString(16).slice(2).padEnd(24,'0');
  return ('up'+value).slice(0,32);
}
function observe(event:ImageUppyEvent){
  if(!alive())return;
  if(typeof event.totalFiles==='number')summary.total=event.totalFiles;
  if(typeof event.confirmedFiles==='number')summary.confirmed=event.confirmedFiles;
  if(typeof event.uploadedCount==='number')summary.uploaded=event.uploadedCount;
  if(typeof event.failedCount==='number')summary.failed=event.failedCount;
  if(typeof event.chunkCount==='number')summary.chunks=event.chunkCount;
  if(typeof event.chunkNumber==='number')summary.chunk=event.chunkNumber;
  if(typeof event.loadedBytes==='number')summary.loaded=event.loadedBytes;
  if(typeof event.totalBytes==='number')summary.totalBytes=event.totalBytes;
  if(typeof event.ratio==='number')summary.ratio=event.ratio;
  if(event.type==='chunk-start'){transferConfirming=false;stage.value='正在上传图片';}
  else if(event.type==='transfer'){
    if((event.ratio||0)>=1)transferConfirming=true;
    stage.value=transferConfirming?'正在确认上传结果':'正在上传图片';
  } else if(event.type==='chunk-committed'||event.type==='complete'){transferConfirming=true;stage.value='正在确认上传结果';}
}

async function withUploadLock<T>(work:()=>Promise<T>):Promise<T>{
  try{
    return await withUploadIdentityLock({actorKey:actorKey.value,projectId},work);
  }catch(cause){
    notice.value=cause instanceof Error?cause.message:'另一个标签页正在修改上传身份，已停止本次操作。';
    throw cause;
  }
}

async function uploadFiles(files:File[],options:ImageUppyUploadOptions={}){
  const rows=Array.from(files||[]);
  if(!rows.length)return null;
  if(sourceBlocked.value||!storageSourceId.value){
    error.value=sourceError.value||'保存位置不可用，请重新选择保存位置后再上传。';
    throw new Error(error.value);
  }
  const allowedNames=retryNames.value;
  if(allowedNames?.length){
    const invalid=rows.find(file=>!allowedNames.includes(file.name)||ambiguousNames.value.has(file.name));
    if(invalid){
      error.value=`本次仅允许重试服务器已确认失败且可区分的文件；${invalid.name} 不在允许范围。`;
      throw new Error(error.value);
    }
  }
  if(uploading.value||uploadPromise){notice.value='已有图片上传正在进行，请等待当前批次结束。';return null}
  return withUploadLock(()=>runUpload(rows,options));
}

async function runUpload(rows:File[],options:ImageUppyUploadOptions){
  const current=loadSession();
  if(isUploadSessionUnresolved(current)){
    notice.value='存在未核验的原上传请求，已禁止新上传覆盖；请先核验原 request_id。';
    throw new Error('原上传请求尚未核验，已停止新上传');
  }
  const requestSeed=seed();
  const chunks=partitionMaterialFiles(rows);
  const requestIds=uploadRequestIds(requestSeed,chunks.length);
  summary.total=rows.length;summary.confirmed=0;summary.uploaded=0;summary.failed=0;
  summary.chunk=0;summary.ratio=0;summary.loaded=0;summary.totalBytes=0;
  failedFiles.value=[];uploadedIds.value=[];batchIds.value=[];error.value='';notice.value='';
  const seenNames=new Set<string>(),duplicateNames=new Set<string>();
  for(const file of rows){
    if(seenNames.has(file.name))duplicateNames.add(file.name);
    seenNames.add(file.name);
  }
  ambiguousNames.value=duplicateNames;
  // The identity is durable before the first POST.  If the browser cannot
  // persist it, no upload request may be sent.
  if(!saveSession({totalFiles:rows.length,requestIds,batchIds:[],status:'UPLOADING',failed:0,
    requestSeed,createdAt:new Date().toISOString(),deferred:false,pendingDecision:0,confirmationState:''})){
    throw new Error('浏览器无法保存上传身份，未发送任何上传请求');
  }
  const ticket=++generation;
  let persistenceLost=false;
  uploading.value=true;
  uploadPromise=(async()=>{
    try{
      const aggregate=await uploadMaterialFilesSequentially(rows,{
        requestChunk:(chunk,context)=>{
          if(ticket!==generation||!alive())throw new Error('上传身份已被新的页面操作取代');
          if(persistenceLost)throw new Error('浏览器已丢失上传身份，已停止后续批次');
          return requestMaterialChunkRecoverable(chunk,{
            projectId,storageSourceId:options.storageSourceId||'default_local',
            requestId:requestIds[context.chunkIndex],onTransfer:context.onTransfer,
            xhrFactory:()=>{
              const xhr=new XMLHttpRequest();
              const confirming=()=>{
                if(ticket===generation&&alive()){
                  transferConfirming=true;
                  stage.value='正在确认上传结果';
                }
              };
              xhr.upload.addEventListener('load',confirming);
              xhr.upload.addEventListener('loadend',confirming);
              return xhr;
            },
          });
        },
        onEvent:event=>{
          if(ticket!==generation||!alive())return;
          observe(event);
          if(event.type==='chunk-committed'){
            invalidateReadSnapshots(['materials','negative-pool'],projectId);
            const response=event.response||{};
            if(response.batch_id)batchIds.value=[...new Set([...batchIds.value,String(response.batch_id)])];
            for(const row of response.failed||[]){
              const name=String((row as {name?:string;filename?:string}).name||(row as {filename?:string}).filename||'文件');
              const reason=String((row as {reason?:string}).reason||'服务器未确认');
              if(failedFiles.value.length<50)failedFiles.value.push({name,reason});
            }
            for(const row of response.uploaded||[]){
              const image=(row as {image?:{id?:string}}).image||row as {id?:string};
              if(image?.id)uploadedIds.value=[...new Set([...uploadedIds.value,String(image.id)])];
            }
            if(!saveSession({status:'UPLOADING',batchIds:batchIds.value,failed:event.failedCount,
              totalFiles:event.totalFiles},{silent:true,protectCurrent:true})){
              persistenceLost=true;
              error.value='浏览器上传身份存储失败：当前批已由服务器处理，但不会继续发送后续批次；请保持页面并核验。';
            }
          }
          options.onEvent?.(event);
          if(event.type==='chunk-committed')options.onCommitted?.({...event,files:chunks[event.chunkIndex]||[]});
        },
      });
      summary.confirmed=aggregate.confirmedFiles;summary.uploaded=aggregate.uploaded.length;
      summary.failed=aggregate.failed.length;summary.chunks=aggregate.chunks;
      batchIds.value=aggregate.batchIds;
      retryNames.value=null;
      const proven=saveSession({status:'SUCCEEDED',batchIds:aggregate.batchIds,
        totalFiles:aggregate.totalFiles,failed:aggregate.failed.length,deferred:false,
        pendingDecision:aggregate.uploaded.length,
        confirmationState:aggregate.uploaded.length?'PENDING':''},{protectCurrent:true});
      stage.value=`上传交付完成 · 服务器已确认 ${aggregate.uploaded.length} 张成功、${aggregate.failed.length} 张失败`;
      if(!proven)error.value='上传已完成，但浏览器未能保存回执身份；刷新后可能无法恢复待确认素材。';
      if(confirmation&&(aggregate.batchIds.length||aggregate.failed.length)){
        await confirmation.open({projectId,batchIds:aggregate.batchIds,totalFiles:aggregate.totalFiles,
          failed:aggregate.failed,requestIds});
      }
      return aggregate;
    }catch(cause){
      const failure=cause as Error&{status?:number;details?:{confirmedFiles?:number;cause?:{status?:number;httpStatus?:number}}};
      const details=failure.details;
      const status=Number(details?.cause?.status??details?.cause?.httpStatus??failure.status??0);
      const confirmed=details?.confirmedFiles??summary.confirmed;
      const reason=failure instanceof Error?failure.message:'网络或服务器响应丢失';
      saveSession({status:'INTERRUPTED',batchIds:batchIds.value,failed:summary.failed},
        {silent:true,protectCurrent:true});
      if(status>=400&&status<500&&![408,409].includes(status)){
        error.value=`上传失败：${reason}。服务器已明确拒绝当前批次（HTTP ${status}）；此前已确认处理 ${confirmed}/${rows.length}。`
          +'为避免重复入库，系统不会自动重传未确认批次；请核验原 request_id。';
        stage.value='上传失败，等待按原请求核验';
      }else if(confirmed>0&&confirmed<rows.length){
        error.value=`上传部分完成：${reason}。服务器已确认处理 ${confirmed}/${rows.length}，后续文件结果尚未确认。`
          +'为避免重复入库，系统不会自动重传未确认批次；请核验原 request_id。';
        stage.value='上传部分完成，等待按原请求核验';
      }else{
        error.value=`上传中断：${reason}。`
          +`服务器已确认处理 ${confirmed}/${rows.length}。`
          +'为避免重复入库，系统不会自动重传未确认批次；请核验原 request_id。';
        stage.value='上传中断，等待按原请求核验';
      }
      throw cause;
    }finally{
      if(ticket===generation)uploading.value=false;
    }
  })();
  try{return await uploadPromise}
  finally{uploadPromise=null}
}

const runtime={uploadFiles} as unknown as ImageUploadRuntime;

async function mountUppy(){
  if(!host.value||!alive())return;
  uppyReady.value=false;
  handle?.destroy();handle=null;host.value.replaceChildren();
  fallback.value=false;
  if(sourceBlocked.value){
    stage.value=sourceError.value;
    return;
  }
  if(unresolved.value){
    stage.value='原上传请求尚未核验，已暂停新上传';
    return;
  }
  try{
    const mounted=await mountImageUppyView({
      target:host.value,runtime,projectId,getProjectId:()=>projectId,
      storageSourceId:storageSourceId.value,retryNames:retryNames.value,beforeConfirmation:()=>true,height:props.embedded?196:390,
      onEvent:event=>observe(event as ImageUppyEvent),
      onFallback:()=>{if(alive()){fallback.value=true;uppyReady.value=false;error.value='Uppy 图片上传界面加载失败；可使用本机文件选择，仍走原 request_id 上传合同。'}},
    });
    if(!alive()){mounted?.destroy();return}
    handle=mounted;
    if(!fallback.value)uppyReady.value=!!handle?.uppy;
  }catch(cause){
    if(!alive())return;
    fallback.value=true;uppyReady.value=false;error.value=cause instanceof Error?cause.message:'图片上传界面加载失败';
  }
}
async function fallbackUpload(event:Event){
  const input=event.target as HTMLInputElement;
  const files=Array.from(input.files||[]);
  if(!files.length)return;
  busy.value=true;
  try{await uploadFiles(files,{storageSourceId:storageSourceId.value})}
  catch{/* error already shown */}
  finally{busy.value=false;input.value=''}
}
function retryFailed(){
  const names=retryableFailureNames.value;
  if(!names.length)return;
  retryNames.value=names;
  notice.value='仅允许重试服务器已确认失败的文件名；无法区分的同名文件不会被猜测。';
  void mountUppy();
}
function retry(){void mountUppy()}
function openBatchFilter(){
 const batch=batchIds.value[batchIds.value.length-1];
 if(!batch)return;
 if(props.embedded)emit('close');
 void router.push(materialsTarget({source_batch_id:batch}));
}
async function recoverSession(){
  try{await withUploadLock(()=>recoverSessionLocked())}
  catch{/* the lock helper already surfaced the reason */ }
}
async function recoverSessionLocked(){
  const value=loadSession();
  if(!value?.requestIds.length)return;
  const owner=actorKey.value;
  const current=()=>alive()&&actorKey.value===owner;
  busy.value=true;error.value='';notice.value='';
  const batches:string[]=[],failed:FailedFile[]=[];const recoverUploaded:string[]=[];
  const successfulNames=new Set<string>();
  let confirmedFiles=0,failedCount=0;
  let unknown=0,missing=0,pending=0;
  try{
    for(const requestId of value.requestIds){
      if(!current())return;
      try{
        const receipt=await getUploadBatchReceipt(projectId,requestId,controller.signal);
        if(!current())return;
        const status=String(receipt.upload_request_status||'SUCCEEDED').toUpperCase();
        if(status==='SUCCEEDED'){
          batches.push(String(receipt.id||requestId));
          const accounted=(receipt.items?.length||0)+(receipt.upload_failed?.length||0);
          confirmedFiles+=Math.max(accounted,receipt.upload_request_manifest?.length||0);
          failedCount+=receipt.upload_failed?.length||0;
          for(const row of receipt.items||[]){
            const id=String(row.image?.id||row.image_id||'');
            if(id&&!recoverUploaded.includes(id))recoverUploaded.push(id);
            if(row.image?.filename)successfulNames.add(row.image.filename);
            if(String((row as {decision?:string}).decision||'pending')==='pending')pending+=1;
          }
          for(const row of receipt.upload_failed||[]){
            if(failed.length<50)failed.push({name:String(row.name||'文件'),reason:String(row.reason||'服务器未确认')});
          }
        }else if(status==='FAILED'){
          error.value=`原上传请求失败：${receipt.upload_request_error||'服务器已确认失败'}`;
        }
      }catch(cause){
        const status=(cause as {httpStatus?:number}).httpStatus;
        if(status===404)missing+=1;else unknown+=1;
      }
    }
    if(!current())return;
    uploadedIds.value=recoverUploaded;
    batchIds.value=[...new Set(batches)];
    failedFiles.value=failed;
    ambiguousNames.value=new Set([...ambiguousNames.value,...successfulNames]);
    const allConfirmed=batchIds.value.length===value.requestIds.length;
    saveSession({status:allConfirmed?'SUCCEEDED':'INTERRUPTED',batchIds:batchIds.value,
      totalFiles:value.totalFiles,failed:failedCount,pendingDecision:pending,
      confirmationState:pending?'PENDING':'DONE'},{protectCurrent:true});
    if(batchIds.value.length){
      summary.total=value.totalFiles||confirmedFiles;
      summary.confirmed=confirmedFiles;
      summary.uploaded=recoverUploaded.length;summary.failed=failedCount;
      stage.value=`已核验 ${batchIds.value.length}/${value.requestIds.length} 个上传请求`;
      notice.value=allConfirmed
        ?'已按原 request_id 核验；不会重新上传已确认批次。'
        :`仍有 ${value.requestIds.length-batchIds.value.length} 个请求未确认（404 ${missing}），不会自动重传。`;
      if(confirmation)await confirmation.open({projectId,batchIds:batchIds.value,totalFiles:summary.total,
        failed,requestIds:value.requestIds});
    }else if(unknown||missing){
      notice.value='原上传请求暂时不可读或服务器没有回执；保持待核验，不会自动重传。';
    }else{
      notice.value='未找到服务器已确认的上传批次；未自动重传。';
    }
    if(!unresolved.value)await mountUppy();
  }finally{busy.value=false}
}
async function viewUploaded(){
  if(!uploadedIds.value.length||busy.value)return;
  const actor=workspace.actorKey,ids=[...uploadedIds.value];
  busy.value=true;error.value='';
  try{
    const revision=await confirmMaterialSelection(projectId,ids,controller.signal);
    if(!alive()||workspace.actorKey!==actor)return;
    saveMaterialSelection(actor,projectId,ids,revision);
    if(props.embedded){emit('close');emit('selected',ids,revision);return}
    await router.push(materialsTarget());
  }catch(cause){if(alive())error.value='无法核对已上传素材：'+(cause as Error).message}
  finally{busy.value=false}
}
async function fresh(){
  if(uploading.value){
    notice.value='当前页面仍有上传进行中，不能清除身份。';
    return;
  }
  let cleared=false;
  try{
    await withUploadLock(async()=>{
      // Re-read under the exclusive owner; never trust stale Vue memory.
      const current=readOwnedUploadSession({actorKey:actorKey.value,projectId}).session;
      if(isUploadSessionUnresolved(current)){
        notice.value='另一个标签页存在未核验的上传请求，不能清除；“再选一批”不会覆盖原身份。';
        return;
      }
      clearUploadSession({actorKey:actorKey.value,projectId});
      session.value=null;failedFiles.value=[];batchIds.value=[];uploadedIds.value=[];
      summary.total=0;summary.confirmed=0;summary.uploaded=0;summary.failed=0;summary.chunks=0;
      retryNames.value=null;
      cleared=true;
    });
  }catch{return}
  if(!cleared)return;
  confirmation?.destroy();confirmation=installConfirmation();
  void mountUppy();
}
function previewImage(image:unknown){
  const row=image as {id?:string;filename?:string;content_url?:string;thumbnail_url?:string};
  const id=String(row?.id||'');
  const url=materialMediaUrl(row?.content_url,projectId,id,'content')
    ||materialMediaUrl(row?.thumbnail_url,projectId,id,'thumbnail')
    ||(id?`/api/v61/projects/${encodeURIComponent(projectId)}/materials/${encodeURIComponent(id)}/content`:'');
  if(!url){notice.value='图片地址不可用，无法打开预览。';return}
  preview.value={url,name:String(row?.filename||id||'素材预览')};
}

const savedGlobals:{[key:string]:unknown}={};
let previousConfirmation:unknown=undefined;
function installBridges(){
  const target=globalThis as unknown as Record<string,unknown>;
  for(const key of ['setPage','openAnnotation','ImageUppyView','showTaskProgress427',
    'openSmartMaterialAudit','renderDatasets424','refreshLabels414','reloadMaterialPage61'])
    savedGlobals[key]=target[key];
  target.setPage=(page:string)=>{void page;/* confirmation must stay on this page */};
  target.openAnnotation=(id:string)=>{
    if(!id)return;
    void router.push({name:'formal-annotation',params:{projectId},query:{image:id}});
  };
  target.ImageUppyView={open:(options:{retryNames?:string[]}={})=>{
    const names=Array.isArray(options?.retryNames)?[...new Set(options.retryNames.map(String))]:null;
    if(names?.length){retryNames.value=names;notice.value='仅允许重试服务器已确认失败的文件名。'}
    void mountUppy();
  }};
  target.showTaskProgress427=(kind:string,id:string)=>{
    if(kind!=='clean'||!id){notice.value='该后台任务详情请在清洗任务页查看。';return}
    void router.push({name:'native-cleaning',params:{projectId},query:{task_id:String(id),back:route.fullPath}});
  };
  target.openSmartMaterialAudit=(options?:{imageIds?:string[];source?:string})=>{
    const ids=(options?.imageIds||[]).map(value=>String(value||'')).filter(Boolean);
    if(!ids.length){notice.value='没有可提交智能质检的素材范围，请重新选择。';return}
    if(ids.length>500){
      notice.value=`原智能质检单次最多 500 张，本次选择 ${ids.length} 张；请缩小选择或分批处理，未提交任何范围。`;
      return;
    }
    notice.value='已打开质量中心智能审计，并带入本次素材范围。';
    void router.push({name:'quality-centre',params:{projectId},query:{tab:'audit',back:route.fullPath},
      state:{smartAuditSelection:{projectId,imageIds:ids,source:String(options?.source||'upload')}}});
  };
  target.renderDatasets424=()=>{};
  target.refreshLabels414=async()=>{await loadLabels();return true};
  target.reloadMaterialPage61=async()=>{};
}
function restoreBridges(){
  const target=globalThis as unknown as Record<string,unknown>;
  for(const [key,value] of Object.entries(savedGlobals)){
    if(value===undefined)delete target[key];else target[key]=value;
  }
}
async function loadLabels(){
  try{
    const detail=await projectLabels(projectId,controller.signal);
    const rows=detail.project?.labels??detail.labels;
    labels.value=Array.isArray(rows)?rows:[];
  }catch{/* original confirmation explains missing labels */}
}
function scopedStorage():Storage{
  const legacyKey=uploadSessionKey(projectId);
  const confirmationBase=confirmationSessionKey(projectId);
  const confirmationKey=`material-upload-confirmation:v1:${encodeURIComponent(actorKey.value)}:${encodeURIComponent(projectId)}`;
  const mapConfirmation=(key:string)=>{
    if(key===confirmationBase)return confirmationKey;
    if(key.startsWith(confirmationBase+':'))
      return confirmationKey+key.slice(confirmationBase.length);
    return '';
  };
  const mapGet=(key:string)=>{
    const mapped=mapConfirmation(key);
    if(mapped)return localStorage.getItem(mapped);
    // Never expose the upload identity as a confirmation session: another tab
    // may own it.  The upload page seeds confirmation state explicitly.
    if(key===legacyKey)return null;
    return localStorage.getItem(key);
  };
  const mapSet=(key:string,value:string)=>{
    const mapped=mapConfirmation(key);
    if(mapped)return localStorage.setItem(mapped,value);
    if(key===legacyKey)return localStorage.setItem(confirmationKey,value);
    return localStorage.setItem(key,value);
  };
  return {
    get length(){return localStorage.length},
    clear(){/* never clear unrelated browser storage */},
    key:(index:number)=>localStorage.key(index),
    getItem:mapGet,
    setItem:mapSet,
    removeItem:(key:string)=>{
      const mapped=mapConfirmation(key);
      localStorage.removeItem(mapped||(key===legacyKey?confirmationKey:key));
    },
  } as Storage;
}
function installConfirmation(){
  if(!confirmationHost.value)return null;
  return installUploadConfirmationRuntime({
    title:'确认素材用途',
    showReceiptTotals:()=>!hasCompleteReceipt.value,
    getState:()=>({project:{id:projectId,labels:labels.value},labels:labels.value,
      page:'数据集',actorKey:actorKey.value}),
    api:(url,options)=>request(url,options),
    getContainer:()=>confirmationHost.value,
    previewImage,
    notify:message=>{notice.value=String(message||'')},
    storage:scopedStorage(),
  });
}

defineExpose({hasActiveWork:()=>uploading.value||unresolved.value||busy.value});
onMounted(async()=>{
  loadSession();
  await loadLabels();
  if(!alive())return;
  await loadUploadSource();
  if(!alive())return;
  await nextTick();
  if(!alive())return;
  installBridges();
  previousConfirmation=(globalThis as unknown as {UploadConfirmationRuntime?:unknown}).UploadConfirmationRuntime;
  confirmation=installConfirmation();
  if(!unresolved.value&&session.value?.batchIds.length)notice.value='上次上传已由服务器确认；可继续处理待确认素材或开始新批次。';
  else if(unowned.value)notice.value='发现归属无法确认的旧版本上传记录，未自动归属到当前账号；请使用原账号核验。';
  if(session.value?.batchIds.length&&confirmation){
    const id=String(session.value.requestIds[0]||session.value.batchIds[0]||'');
    const restored=await confirmation.restoreForProject(projectId,{autoOpen:false,sessionId:id});
    if(!alive())return;
    if(!restored){
      confirmation.recordSession({...session.value,projectId});
      await confirmation.restoreForProject(projectId,{autoOpen:false,sessionId:id});
      if(!alive())return;
    }
  }
  await mountUppy();
});
onBeforeUnmount(()=>{
 window.removeEventListener('workspace-before-leave',beforeLeave);
 window.removeEventListener('beforeunload',beforeUnload);
 generation+=1;controller.abort();
  handle?.destroy();handle=null;
  const current=(globalThis as unknown as {UploadConfirmationRuntime?:unknown}).UploadConfirmationRuntime;
  if(confirmation&&current===confirmation){
    const target=globalThis as unknown as Record<string,unknown>;
    if(previousConfirmation===undefined)delete target.UploadConfirmationRuntime;
    else target.UploadConfirmationRuntime=previousConfirmation;
  }
  confirmation?.destroy();confirmation=null;
  restoreBridges();
});
function beforeLeave(event:Event){if(uploading.value){event.preventDefault();notice.value='上传正在进行中，请等待当前批次完成或先核验原请求。';}}
function beforeUnload(event:BeforeUnloadEvent){if(uploading.value){event.preventDefault();event.returnValue=''}}
window.addEventListener('workspace-before-leave',beforeLeave);
window.addEventListener('beforeunload',beforeUnload);
onBeforeRouteLeave(()=>!uploading.value||(notice.value='上传正在进行中，请等待当前批次完成或先核验原请求。',false));
</script>
 <template><section class="material-upload-page" :class="{'material-upload-embedded':embedded}">
  <div v-if="!embedded" class="upload-head"><p>保存位置：<strong>{{storageSourceName}}</strong></p></div>
 <el-alert v-if="error" :title="error" type="error" :closable="false"/>
 <el-alert v-if="notice" :title="notice" type="info" :closable="false"/>
 <section class="upload-shell" :class="{'is-uploading':uploading}">
  <p v-if="!hasUploadResult&&!uploadBlocked&&!uppyReady&&!fallback" class="upload-loading" role="status">正在加载图片上传界面…</p>
  <div v-if="sourceBlocked" class="blocked" role="alert"><b>保存位置不可用</b><p>{{ sourceError }}</p><el-button @click="emit('close')">重新选择保存位置</el-button></div>
  <div v-else-if="!uploadBlocked" v-show="!hasUploadResult||retryNames" ref="host" class="uppy-host" :data-uppy-ready="uppyReady?'true':'false'" :aria-busy="!uppyReady" aria-label="Uppy 图片上传"></div>
  <div v-else class="blocked"><b>原上传请求尚未核验</b><p>新上传已暂停。核验原请求后可继续处理已入库素材。</p><el-button v-if="recoverable" :loading="busy" @click="recoverSession">核验原上传请求</el-button></div>
  <div v-if="fallback&&!uploadBlocked&&(!hasUploadResult||retryNames)" class="fallback"><label>选择图片<input type="file" accept="image/*" multiple :disabled="busy" @change="fallbackUpload"></label><small>降级入口仍使用原 request_id 上传合同；仅允许重试已确认失败且可区分的文件名。</small></div>
  <div v-if="uploading" class="upload-progress">
    <div class="progress-line"><span role="status">{{ stage }}</span><span>服务器已确认 {{ summary.confirmed }} / {{ summary.total }} 张</span></div>
    <el-progress :percentage="pct" :stroke-width="8" :show-text="false" aria-label="服务端确认进度"/>
    <details v-if="summary.chunk&&summary.totalBytes"><summary>传输详情</summary><p>第 {{ summary.chunk }} / {{ summary.chunks }} 批 · {{ Math.round(summary.loaded/1024) }} / {{ Math.round(summary.totalBytes/1024) }} KB</p></details>
  </div>
  <p v-if="hasUploadResult" class="upload-result" role="status">服务器已确认 {{ summary.confirmed }} / {{ summary.total }} 张 · 成功 {{ summary.uploaded }} · 失败 {{ summary.failed }}</p>
 </section>
 <section v-if="failedFiles.length" class="failed"><h3>失败文件（{{ summary.failed }}）</h3><ul><li v-for="(row,index) in failedFiles" :key="index"><b>{{ row.name }}</b>：{{ row.reason }}</li></ul><small v-if="summary.failed>failedFiles.length">仅展示前 {{failedFiles.length}} 条。</small><small v-if="!retryableFailureNames.length">同名文件需先核对批次回执。</small><el-button size="small" :disabled="uploading||uploadBlocked||!retryableFailureNames.length" @click="retryFailed">重试失败文件</el-button></section>
  <section v-if="!uploading&&(uploadedIds.length||batchIds.length||hasUploadResult)" class="after-upload"><el-button v-if="uploadedIds.length" :title="`查看当前上传会话已入库的 ${uploadedIds.length} 张素材`" @click="viewUploaded">查看已上传素材（{{ uploadedIds.length }} 张）</el-button><el-button v-if="batchIds.length" :title="`按最近批次（单批 ${batchIds[batchIds.length-1]}）筛选，不是整个会话`" @click="openBatchFilter">按批次筛选</el-button><el-button v-if="batchIds.length" tag="a" :href="aiBatchHref" :title="`仅对本会话最近批次（${batchIds[batchIds.length-1]}）创建 AI 预标注，不是整个会话`">本批次 AI 预标注</el-button><el-button v-if="!uploadBlocked&&(batchIds.length||hasUploadResult)" :disabled="busy" @click="fresh">再选一批</el-button></section>
 <section ref="confirmationHost" class="confirmation-host" aria-label="上传后处理"></section>
 <el-dialog :model-value="!!preview" :title="preview?.name||'素材预览'" width="min(960px,94vw)" align-center append-to-body @close="preview=null"><img v-if="preview" :src="preview.url" :alt="preview.name" class="preview-image"></el-dialog>
</section></template>
<style scoped>
.material-upload-page{min-width:0}.upload-head{display:flex;justify-content:space-between;gap:16px;align-items:flex-start;margin-bottom:16px}.upload-head h2{margin:8px 0 6px;font-size:22px}.upload-head p{margin:0;color:var(--workspace-muted);line-height:1.7;max-width:820px}.upload-head code{background:var(--ui-surface-muted);padding:1px 5px;border-radius:4px}.back{border:0;background:transparent;color:var(--el-color-primary);cursor:pointer;padding:0}.upload-shell{background:var(--ui-surface);border:1px solid var(--ui-border);border-radius:12px;padding:16px;margin:16px 0}.upload-loading{margin:0 0 8px;color:var(--ui-text-secondary);font-size:13px}.uppy-host{min-height:390px}.uppy-host :deep(.uppy-Dashboard-inner){border-color:var(--ui-border);border-radius:10px}.blocked{padding:28px;border:1px dashed var(--el-color-danger-light-5);border-radius:10px;background:var(--el-color-danger-light-9);color:var(--el-color-danger)}.blocked p{line-height:1.7}.upload-progress{margin-top:16px}.progress-line{display:flex;justify-content:space-between;gap:12px;margin-bottom:8px;font-size:14px}.upload-progress p{margin:8px 0 0;color:var(--workspace-muted);font-size:13px}.fallback{margin-top:12px;padding:12px;border:1px dashed var(--ui-border);border-radius:8px;display:grid;gap:8px}.failed{margin:16px 0;background:var(--el-color-warning-light-9);border:1px solid var(--el-color-warning-light-5);border-radius:10px;padding:14px}.failed h3{margin:0 0 8px;font-size:15px}.failed ul{margin:0 0 8px;padding-left:20px;max-height:220px;overflow:auto}.failed li{margin:4px 0;overflow-wrap:anywhere}.failed small{display:block;margin-bottom:8px;color:var(--el-color-warning)}.after-upload{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:16px 0}.after-upload a{color:var(--el-color-primary);font-size:13px}.confirmation-host:empty{display:none}.preview-image{display:block;max-width:100%;max-height:75vh;margin:0 auto;object-fit:contain}@media(max-width:720px){.material-upload-page{padding:14px}.upload-head{flex-direction:column}}
</style>
<style>
/* The original confirmation hides a broken thumbnail; keep its preview button
   tappable so the user can still open the real content URL. */
.confirmation-host .uc-card button[data-preview]{display:block;min-height:150px;background:var(--ui-surface-muted)}
</style>

<style scoped>
/* Compact surfaces retain the existing upload and recovery hosts. */
.upload-head h2{font-size:20px;line-height:1.3}.upload-head p{font-size:13px;line-height:1.6}.back:focus-visible{outline:2px solid var(--el-color-primary,var(--ui-primary));outline-offset:3px;border-radius:2px}.upload-shell{border-color:var(--el-border-color-light,var(--ui-border));border-radius:8px;padding:16px;background:var(--el-bg-color,var(--ui-surface))}.upload-progress{padding:12px 14px;border:1px solid var(--el-border-color-light,var(--ui-border));border-radius:8px;background:var(--el-fill-color-light,var(--ui-surface-muted))}.progress-line{align-items:baseline;line-height:1.5}.fallback,.failed,.blocked{overflow-wrap:anywhere}.after-upload{gap:8px}.after-upload :deep(.el-button + .el-button){margin-left:0}
.material-upload-embedded .upload-shell{margin:0 0 12px}.material-upload-embedded .uppy-host{min-height:196px}.material-upload-embedded :deep(.uppy-Dashboard-inner){min-height:196px}.material-upload-embedded .after-upload{margin:12px 0 0}
.is-uploading :deep(.uppy-StatusBar){height:auto;min-height:36px;line-height:1.4;background:var(--ui-surface)}
.is-uploading :deep(.uppy-StatusBar::before),
.is-uploading :deep(.uppy-StatusBar-progress),
.is-uploading :deep(.uppy-StatusBar-status){display:none}
.is-uploading :deep(.uppy-StatusBar-content){min-height:36px}
.is-uploading :deep(.uppy-StatusBar-actions){position:static;padding-inline-end:10px}
.upload-progress,.upload-result{font-variant-numeric:tabular-nums}
.upload-progress details{margin-top:8px;color:var(--ui-text-secondary);font-size:13px}
.upload-result{margin:0;color:var(--ui-text);line-height:1.6}
.confirmation-host :deep(.upload-confirmation .btn){
  min-height:var(--ui-control-height);padding:0 12px;border:1px solid var(--ui-field-border);
  border-radius:var(--ui-radius-control);background:var(--ui-surface);color:var(--ui-text);
  font:inherit;font-size:var(--ui-font-secondary);font-weight:500;cursor:pointer;
}
.confirmation-host :deep(.upload-confirmation .btn:not(:disabled):hover){background:var(--ui-action-neutral-hover)}
.confirmation-host :deep(.upload-confirmation .btn.primary:not(:disabled)){border-color:transparent;background:var(--ui-primary);color:var(--ui-surface)}
.confirmation-host :deep(.upload-confirmation .btn.primary:not(:disabled):hover){background:var(--ui-primary-strong)}
.confirmation-host :deep(.upload-confirmation .btn:disabled){background:var(--ui-surface-muted);color:var(--ui-text-secondary);cursor:not-allowed}
.confirmation-host :deep(.upload-confirmation :is(button,input):focus-visible){outline:2px solid var(--ui-focus);outline-offset:2px}
.confirmation-host :deep(.uc-summary){margin-block:12px;font-variant-numeric:tabular-nums}
:deep(.uppy-Dashboard-browse){display:inline-flex;align-items:center;min-block-size:30px;padding-inline:10px;border:1px solid var(--ui-border);border-radius:var(--ui-radius-control);background:var(--ui-surface);color:var(--ui-primary-strong);font:inherit;font-weight:650;text-decoration:none;cursor:pointer}
:deep(.uppy-Dashboard-browse:hover){border-color:var(--ui-primary);background:var(--ui-action-neutral-hover)}
:deep(.uppy-Dashboard-browse:focus-visible){outline:2px solid var(--ui-focus);outline-offset:2px}
@media(max-width:720px){.upload-shell{padding:12px}.progress-line{flex-wrap:wrap}.uppy-host{min-height:320px}}

</style>
