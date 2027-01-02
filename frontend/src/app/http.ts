import {messageFromApiError,withRequestDeadline} from '../../../static/modules/api.js';
import {
  activateReadSnapshotScope,beginReadSnapshotTask,completeReadSnapshotTask,completeReadSnapshotTasks,invalidateReadSnapshots,
  isReadSnapshotScopeCurrent,readSnapshotScopeVersion,
} from './workspace-read-cache.ts';
const MATERIAL_GROUPS=['materials','negative-pool'] as const;
const TERMINAL_STATUSES=new Set([
  'done','succeeded','success','completed','complete','failed','failure','cancelled','canceled','stopped','error',
  'partial_success','partial','blocked_by_environment','blocked_by_hardware',
]);
// Waiting stages keep the task row open for a later human confirmation, but no
// background material writer is active; holding cache protection forever here
// would turn every abandoned scan/upload into a project-wide cache block.
const WAITING_STATUSES=new Set(['awaiting_confirmation','selecting']);
const IDLE_IMPORT_JOB_STATUSES=new Set(['uploading','paused']);
export function login(){
  activateReadSnapshotScope('','');
  location.replace('/login?next='+encodeURIComponent(location.pathname+location.search+location.hash));
}
function objectRecord(value:unknown):Record<string,unknown>{
  return value&&typeof value==='object'?value as Record<string,unknown>:{};
}
function parseProjectPath(path:string){
  const match=/^\/api\/(?:v\d+\/)?projects\/([A-Za-z0-9_-]+)\/(.+)$/.exec(path);
  return match?{projectId:match[1],operation:match[2]}:null;
}
function normalizedStatus(value:unknown){
  return String(value??'').trim().toLowerCase().replace(/-/g,'_');
}
function isTerminalStatus(status:string){
  return !!status&&TERMINAL_STATUSES.has(status);
}
function isCacheSettledStatus(status:string){
  return isTerminalStatus(status)||WAITING_STATUSES.has(status);
}
function taskStatusOf(value:unknown){
  const record=objectRecord(value);
  const job=objectRecord(record.job);
  const task=objectRecord(record.task);
  return normalizedStatus(record.status??record.task_status??job.status??task.status);
}
function taskIdOf(value:unknown){
  const record=objectRecord(value);
  const job=objectRecord(record.job);
  const task=objectRecord(record.task);
  return String(record.task_id??record.id??record.job_id??job.id??job.task_id??task.task_id??task.id??'').trim();
}
function responseProjectId(value:unknown){
  const record=objectRecord(value);
  const job=objectRecord(record.job);
  const task=objectRecord(record.task);
  return String(record.project_id??job.project_id??task.project_id??'').trim();
}
function responseMatchesProject(projectId:string,value:unknown){
  // All accepted async responses in the current service contracts expose the
  // owning project. Missing/mismatched identity cannot safely mutate cache state.
  return responseProjectId(value)===projectId;
}
function applyTaskObservation(projectId:string,taskId:string,status:string,idleStatuses?:Set<string>){
  if(!taskId||!status)return;
  if(isCacheSettledStatus(status)||idleStatuses?.has(status))
    completeReadSnapshotTask([...MATERIAL_GROUPS],projectId,taskId);
  else
    beginReadSnapshotTask([...MATERIAL_GROUPS],projectId,taskId);
}
function invalidateMutationSnapshots(url:string){
  const path=url.split('?')[0];
  if(/^\/api\/v39\/deploy\/resources(?:\/|$)/.test(path)){
    invalidateReadSnapshots(['conversion-resources','conversion-catalog']);
    return;
  }
  if(/^\/api\/v\d+\/storage-sources(?:\/|$)/.test(path)){
    invalidateReadSnapshots(['materials','negative-pool']);
    return;
  }
  const parsed=parseProjectPath(path);
  if(!parsed)return;
  const {projectId,operation}=parsed;
  if(/^algorithms(?:\/|$)/.test(operation)){
    invalidateReadSnapshots(['algorithms','versions'],projectId);
    if(/^algorithms\/[^/]+\/versions\/[^/]+\/(?:deployments|conversions)(?:\/|$)/.test(operation))
      invalidateReadSnapshots(['conversion-history'],projectId);
  }
  if(/^deploy\/jobs(?:\/|$)/.test(operation))invalidateReadSnapshots(['conversion-history'],projectId);
  if(/^deploy\/conversions(?:\/|$)/.test(operation))invalidateReadSnapshots(['conversion-history'],projectId);
  if(/^(?:tasks|train|training\/jobs)(?:\/|$)/.test(operation))invalidateReadSnapshots(['training-tasks'],projectId);
  if(/^(?:images|annotations|labels|datasets|materials|material-batches|negative-pool|uploads|upload-batches|import|storage-imports)(?:\/|$)/.test(operation)&&
    !/(?:\/preflight|\/estimate|\/resolve|\/preview|\/impact-preview|\/operations\/[^/]+\/status)$/.test(operation))
    invalidateReadSnapshots(['materials','negative-pool'],projectId);
}
function invalidateForbiddenRead(url:string){
  const path=url.split('?')[0];
  if(/^\/api\/v\d+\/storage-sources(?:\/|$)/.test(path)){
    invalidateReadSnapshots(['materials','negative-pool']);
    return;
  }
  const parsed=parseProjectPath(path);
  if(!parsed)return;
  const {projectId,operation}=parsed;
  if(/^(?:images|annotations|labels|datasets|materials|material-batches|negative-pool|uploads|upload-batches|import|storage-imports)(?:\/|$)/.test(operation))
    invalidateReadSnapshots(['materials','negative-pool'],projectId);
}
function isAsyncMaterialAcceptance(operation:string){
  if(/^material-batches(?:\/|$)/.test(operation)&&!/(?:\/estimate|\/preview|\/preflight|\/resolve)$/.test(operation))return true;
  if(/^import\/uploads\/[^/]+\/complete$/.test(operation))return true;
  if(/^import\/jobs\/[^/]+\/(?:start|retry-folder-classification)$/.test(operation))return true;
  if(/^(?:datasets\/[^/]+\/import\/jobs|import\/jobs)$/.test(operation))return true;
  if(/^labels\/unify$/.test(operation))return true;
  if(/^storage-imports\/(?:scan|[^/]+\/confirm)$/.test(operation))return true;
  return false;
}
function mutationTaskIdOf(operation:string){
  const upload=/^import\/uploads\/([^/]+)\/complete$/.exec(operation);
  if(upload)return decodeURIComponent(upload[1]);
  const job=/^import\/jobs\/([^/]+)\/(?:start|retry-folder-classification)$/.exec(operation);
  if(job)return decodeURIComponent(job[1]);
  const storage=/^storage-imports\/([^/]+)\/confirm$/.exec(operation);
  if(storage)return decodeURIComponent(storage[1]);
  const batch=/^material-batches\/([^/]+)\/(?:cancel|retry)$/.exec(operation);
  if(batch)return decodeURIComponent(batch[1]);
  return '';
}
function observeMutationSuccess(url:string,data:unknown){
  const parsed=parseProjectPath(url.split('?')[0]);
  if(!parsed)return;
  const {projectId,operation}=parsed;
  if(!isAsyncMaterialAcceptance(operation))return;
  if(!responseMatchesProject(projectId,data))return;
  const requestedId=mutationTaskIdOf(operation);
  const taskId=taskIdOf(data),status=taskStatusOf(data);
  if(!taskId){
    // Only reached by a malformed/unexpected accepted response. Keep the
    // conservative auto token rather than caching potential mid-task data.
    beginReadSnapshotTask([...MATERIAL_GROUPS],projectId);
    return;
  }
  if(requestedId&&requestedId!==taskId){
    // Never release/associate the route identity through a mismatched receipt.
    beginReadSnapshotTask([...MATERIAL_GROUPS],projectId,requestedId);
    return;
  }
  if(status){
    applyTaskObservation(projectId,taskId,status);
    return;
  }
  beginReadSnapshotTask([...MATERIAL_GROUPS],projectId,taskId);
}
function observeBatchRecord(projectId:string,value:unknown,expectedId?:string){
  const record=objectRecord(value);
  if(String(record.project_id??'').trim()!==projectId)return;
  const taskId=String(record.task_id??record.id??'').trim();
  if(!taskId)return;
  if(record.task_id&&record.id&&String(record.task_id)!==String(record.id))return;
  if(expectedId&&taskId!==expectedId)return;
  const status=taskStatusOf(record);
  if(status)applyTaskObservation(projectId,taskId,status);
}
function observeReadSuccess(url:string,data:unknown){
  const parsed=parseProjectPath(url.split('?')[0]);
  if(!parsed)return;
  const {projectId,operation}=parsed;
  if(operation==='material-batches'){
    const record=objectRecord(data);
    const items=Array.isArray(record.items)?record.items as unknown[]:[];
    for(const item of items)observeBatchRecord(projectId,item);
    return;
  }
  const batch=/^material-batches\/([^/]+)$/.exec(operation);
  if(batch){
    observeBatchRecord(projectId,data,decodeURIComponent(batch[1]));
    return;
  }
  const byRequest=/^material-batches\/by-request\/([^/]+)$/.exec(operation);
  if(byRequest){
    observeBatchRecord(projectId,data);
    return;
  }
  const importDetail=/^import\/jobs\/([^/]+)$/.exec(operation);
  if(importDetail||operation==='import/jobs'){
    const items=importDetail?[data]:Array.isArray(objectRecord(data).items)?objectRecord(data).items as unknown[]:[];
    for(const item of items){
      const record=objectRecord(item);
      if(String(record.project_id??'').trim()!==projectId)continue;
      const responseId=String(record.id??record.task_id??'').trim();
      const id=importDetail?decodeURIComponent(importDetail[1]):responseId;
      if(!id||(importDetail&&responseId!==id))continue;
      const status=taskStatusOf(record);
      if(!status)continue;
      applyTaskObservation(projectId,id,status,IDLE_IMPORT_JOB_STATUSES);
    }
    return;
  }
  const storageImport=/^storage-imports\/([^/]+)$/.exec(operation);
  if(storageImport){
    const routeId=decodeURIComponent(storageImport[1]);
    const record=objectRecord(data);
    const responseId=String(record.task_id??'').trim();
    const status=taskStatusOf(record);
    if(responseId!==routeId||String(record.project_id??'').trim()!==projectId||!status)return;
    applyTaskObservation(projectId,responseId,status);
    return;
  }
  if(operation==='tasks'){
    const record=objectRecord(data);
    const items=Array.isArray(record.items)?record.items as unknown[]:[];
    for(const item of items){
      const row=objectRecord(item);
      if(String(row.project_id??'').trim()!==projectId)continue;
      const kind=String(row.kind??'').trim().toUpperCase();
      if(kind!=='MATERIAL_BATCH'&&kind!=='MATERIAL_IMPORT')continue;
      const taskId=String(row.task_id??row.id??'').trim();
      const status=taskStatusOf(row);
      if(taskId&&status)applyTaskObservation(projectId,taskId,status);
    }
    return;
  }
  const genericTask=/^tasks\/([^/]+)$/.exec(operation);
  if(genericTask){
    const urlId=decodeURIComponent(genericTask[1]);
    const record=objectRecord(data),nestedTask=objectRecord(record.task);
    const kind=String(record.kind??nestedTask.kind??'').trim().toUpperCase();
    if(kind!=='MATERIAL_BATCH'&&kind!=='MATERIAL_IMPORT')return;
    const taskId=taskIdOf(data),status=taskStatusOf(data);
    if(taskId!==urlId||responseProjectId(data)!==projectId||!status)return;
    applyTaskObservation(projectId,taskId,status);
  }
}
function errorText(value:unknown){
  return typeof value==='string'&&value.trim()?value:undefined;
}
async function apiError(response:Response,mutation:boolean,allowPlainText=false){
  const status=response.status;
  if(status===401)login();
  let plainMessage:string|undefined;
  let body:unknown;
  const mime=response.headers.get('Content-Type')?.split(';',1)[0].trim().toLowerCase();
  if(allowPlainText&&status!==401&&mime==='text/plain'){
    const text=await response.text().catch(()=>'');
    // Display short business messages only. Keep raw diagnostics out of the UI.
    const message=text.trim();
    if(message.length<=240&&!/[<>\x00-\x1f\x7f]/.test(message)&&
        !/(?:https?:\/\/|[A-Z]:[\\/]|\\\\|\/[^\s/]+\/|\b(?:authorization|bearer|cookie|token|password|secret|api[-_ ]?key)\b|\beyJ[\w-]+\.[\w-]+\.[\w-]+)/i.test(message)){
      plainMessage=errorText(message);
    }
  }else{
    body=await response.json().catch(()=>undefined);
  }
  const record=objectRecord(body);
  const error=objectRecord(record.error);
  const detail=objectRecord(record.detail);
  const message=messageFromApiError({
    message:errorText(error.message)??errorText(record.message)??errorText(detail.message)
      ??errorText(record.detail)??plainMessage??`请求失败（HTTP ${status}）`,
    detail:errorText(error.detail)??errorText(detail.detail),
    solution:errorText(error.solution)??errorText(record.solution)??errorText(detail.solution),
  });
  return Object.assign(new Error(message),{
    httpStatus:status,
    code:record.code??error.code??detail.code,
    outcome:mutation&&(status===408||status===429||status>=500)?'UNKNOWN':undefined,
  });
}
export async function readApiJson<T>(response:Response,mutation=false):Promise<T>{
  if(!response.ok)throw await apiError(response,mutation);
  try{return await response.json() as T}
  catch{
    // JSON callers require a valid response, including a receipt for writes.
    throw Object.assign(new Error(`响应缺少有效 JSON（HTTP ${response.status}）`),{
      httpStatus:response.status,code:'INVALID_JSON_RESPONSE',outcome:mutation?'UNKNOWN':undefined,
    });
  }
}
export function request<T>(url:string,options:RequestInit={},timeoutMs?:number):Promise<T>{
  const mutation=!!options.method&&!['GET','HEAD'].includes(options.method.toUpperCase());
  const scopeVersion=readSnapshotScopeVersion();
  return withRequestDeadline(async signal=>{
    const headers=new Headers(options.headers);
    if(!(options.body instanceof FormData)&&!headers.has('Content-Type'))headers.set('Content-Type','application/json');
    const response=await fetch(url,{...options,credentials:'same-origin',signal,headers});
    if(mutation&&response.ok&&isReadSnapshotScopeCurrent(scopeVersion))invalidateMutationSnapshots(url);
    let data:T;
    try{data=await readApiJson<T>(response,mutation)}
    catch(error){
      // Parse the real 403 error first; invalidating the shared flight before
      // response.json()/withRequestDeadline settles would replace the
      // authoritative error with AbortError, so retire the scope next task.
      if(!mutation&&response.status===403)setTimeout(()=>{
        if(isReadSnapshotScopeCurrent(scopeVersion))invalidateForbiddenRead(url);
      },0);
      throw error;
    }
    if(isReadSnapshotScopeCurrent(scopeVersion)){
      if(mutation&&response.ok)observeMutationSuccess(url,data);
      else if(!mutation&&response.ok)observeReadSuccess(url,data);
    }
    return data;
  },{signal:options.signal||undefined,mutation,timeoutMs});
}
// Text responses (logs/reports) keep the same 401/deadline/cancel contract as JSON reads.
export function requestText(url:string,options:RequestInit={}):Promise<string>{
  const mutation=!!options.method&&!['GET','HEAD'].includes(options.method.toUpperCase());
  const scopeVersion=readSnapshotScopeVersion();
  return withRequestDeadline(async signal=>{
    const headers=new Headers(options.headers);
    if(!headers.has('Accept'))headers.set('Accept','text/plain');
    const response=await fetch(url,{...options,credentials:'same-origin',signal,headers});
    if(!response.ok){
      const error=await apiError(response,mutation,true);
      if(!mutation&&response.status===403)setTimeout(()=>{
        if(isReadSnapshotScopeCurrent(scopeVersion))invalidateForbiddenRead(url);
      },0);
      throw error;
    }
    return await response.text();
  },{signal:options.signal||undefined,mutation});
}
