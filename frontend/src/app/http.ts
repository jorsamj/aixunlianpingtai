import {messageFromApiError,withRequestDeadline} from '../../../static/modules/api.js';
import {
  activateReadSnapshotScope,beginReadSnapshotTask,completeReadSnapshotTask,completeReadSnapshotTasks,invalidateReadSnapshots,
  isReadSnapshotScopeCurrent,readSnapshotScopeVersion,
} from './workspace-read-cache.ts';
import {isMaterialImportTask} from './task-identity.ts';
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
const TASK_ORDER_LIMIT=512;
type TaskOrderState={lastReadSeq:number;mutationBoundarySeq:number;lastMutationRequestSeq:number};
let observationSequence=0;
let taskOrderScopeVersion=-1;
// Request-start sequence and mutation boundaries are shared by every status
// endpoint for a project+task, cleared on scope-generation changes and bounded
// by LRU eviction so late observations cannot grow without limit.
const taskOrder=new Map<string,TaskOrderState>();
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
function isAbortError(error:unknown){
  return !!error&&typeof error==='object'&&(error as {name?:string}).name==='AbortError';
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
function taskOrderState(projectId:string,taskId:string,scopeVersion:number){
  if(taskOrderScopeVersion!==scopeVersion){
    taskOrderScopeVersion=scopeVersion;
    taskOrder.clear();
  }
  const key=`${projectId}:${taskId}`;
  const existing=taskOrder.get(key);
  if(existing){
    taskOrder.delete(key);
    taskOrder.set(key,existing);
    return existing;
  }
  const state:TaskOrderState={lastReadSeq:0,mutationBoundarySeq:0,lastMutationRequestSeq:0};
  taskOrder.set(key,state);
  while(taskOrder.size>TASK_ORDER_LIMIT){
    const oldest=taskOrder.keys().next().value;
    if(oldest===undefined)break;
    taskOrder.delete(oldest);
  }
  return state;
}
function applyTaskObservation(projectId:string,taskId:string,status:string,idleStatuses?:Set<string>){
  if(!taskId||!status)return;
  if(isCacheSettledStatus(status)||idleStatuses?.has(status))
    completeReadSnapshotTask([...MATERIAL_GROUPS],projectId,taskId);
  else
    beginReadSnapshotTask([...MATERIAL_GROUPS],projectId,taskId);
}
function applyOrderedTaskRead(projectId:string,taskId:string,status:string,requestSeq:number,scopeVersion:number,idleStatuses?:Set<string>){
  if(!isReadSnapshotScopeCurrent(scopeVersion))return false;
  const state=taskOrderState(projectId,taskId,scopeVersion);
  if(requestSeq<state.mutationBoundarySeq||requestSeq<state.lastReadSeq)return false;
  state.lastReadSeq=requestSeq;
  applyTaskObservation(projectId,taskId,status,idleStatuses);
  return true;
}
function noteTaskReadFailure(projectId:string,taskId:string,requestSeq:number,scopeVersion:number){
  if(!isReadSnapshotScopeCurrent(scopeVersion))return false;
  const state=taskOrderState(projectId,taskId,scopeVersion);
  if(requestSeq<state.mutationBoundarySeq||requestSeq<state.lastReadSeq)return false;
  // A failed newer read never claims a confirmed status, but it prevents an
  // older in-flight response from being treated as the current truth.
  state.lastReadSeq=requestSeq;
  return true;
}
function applyOrderedTaskMutation(projectId:string,taskId:string,status:string,requestSeq:number,scopeVersion:number){
  if(!isReadSnapshotScopeCurrent(scopeVersion))return false;
  const state=taskOrderState(projectId,taskId,scopeVersion);
  if(requestSeq<state.lastMutationRequestSeq)return false;
  state.lastMutationRequestSeq=requestSeq;
  // A successful confirmation/retry/create starts a new authoritative cycle:
  // reads started before this response cannot overwrite or release it.
  state.mutationBoundarySeq=++observationSequence;
  state.lastReadSeq=0;
  if(status)applyTaskObservation(projectId,taskId,status);
  else beginReadSnapshotTask([...MATERIAL_GROUPS],projectId,taskId);
  return true;
}
function knownReadTaskTarget(url:string){
  const parsed=parseProjectPath(url.split('?')[0]);
  if(!parsed)return null;
  const {projectId,operation}=parsed;
  let match=/^material-batches\/([^/]+)$/.exec(operation);
  if(match)return {projectId,taskId:decodeURIComponent(match[1])};
  match=/^import\/jobs\/([^/]+)$/.exec(operation);
  if(match)return {projectId,taskId:decodeURIComponent(match[1])};
  match=/^storage-imports\/([^/]+)$/.exec(operation);
  if(match&&match[1]!=='scan')return {projectId,taskId:decodeURIComponent(match[1])};
  match=/^tasks\/([^/]+)$/.exec(operation);
  if(match)return {projectId,taskId:decodeURIComponent(match[1])};
  return null;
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
function observeMutationSuccess(url:string,data:unknown,requestSeq:number,scopeVersion:number){
  const parsed=parseProjectPath(url.split('?')[0]);
  if(!parsed)return;
  const {projectId,operation}=parsed;
  if(!isAsyncMaterialAcceptance(operation))return;
  const requestedId=mutationTaskIdOf(operation);
  const storageOperation=/^storage-imports\/(?:scan|[^/]+\/confirm)$/.test(operation);
  if(storageOperation){
    if(!isMaterialImportTask(data,projectId,requestedId||undefined))return;
  }else if(!responseMatchesProject(projectId,data))return;
  const taskId=taskIdOf(data),status=taskStatusOf(data);
  if(!taskId){
    // Only reached by a malformed/unexpected accepted response. Keep the
    // conservative auto token rather than caching potential mid-task data.
    beginReadSnapshotTask([...MATERIAL_GROUPS],projectId);
    return;
  }
  if(requestedId&&requestedId!==taskId)return;
  applyOrderedTaskMutation(projectId,taskId,status,requestSeq,scopeVersion);
}
function observeBatchRecord(projectId:string,value:unknown,expectedId:string|undefined,requestSeq:number,scopeVersion:number){
  const record=objectRecord(value);
  if(String(record.project_id??'').trim()!==projectId)return;
  const taskId=String(record.task_id??record.id??'').trim();
  if(!taskId)return;
  if(record.task_id&&record.id&&String(record.task_id)!==String(record.id))return;
  if(expectedId&&taskId!==expectedId)return;
  const status=taskStatusOf(record);
  if(status)applyOrderedTaskRead(projectId,taskId,status,requestSeq,scopeVersion);
}
function observeReadSuccess(url:string,data:unknown,requestSeq:number,scopeVersion:number){
  const parsed=parseProjectPath(url.split('?')[0]);
  if(!parsed)return;
  const {projectId,operation}=parsed;
  if(operation==='material-batches'){
    const record=objectRecord(data);
    const items=Array.isArray(record.items)?record.items as unknown[]:[];
    for(const item of items)observeBatchRecord(projectId,item,undefined,requestSeq,scopeVersion);
    return;
  }
  const batch=/^material-batches\/([^/]+)$/.exec(operation);
  if(batch){
    observeBatchRecord(projectId,data,decodeURIComponent(batch[1]),requestSeq,scopeVersion);
    return;
  }
  const byRequest=/^material-batches\/by-request\/([^/]+)$/.exec(operation);
  if(byRequest){
    observeBatchRecord(projectId,data,undefined,requestSeq,scopeVersion);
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
      applyOrderedTaskRead(projectId,id,status,requestSeq,scopeVersion,IDLE_IMPORT_JOB_STATUSES);
    }
    return;
  }
  const storageImport=/^storage-imports\/([^/]+)$/.exec(operation);
  if(storageImport){
    const routeId=decodeURIComponent(storageImport[1]);
    if(!isMaterialImportTask(data,projectId,routeId))return;
    const status=taskStatusOf(data);
    if(!status)return;
    applyOrderedTaskRead(projectId,routeId,status,requestSeq,scopeVersion);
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
      if(taskId&&status)applyOrderedTaskRead(projectId,taskId,status,requestSeq,scopeVersion);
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
    applyOrderedTaskRead(projectId,taskId,status,requestSeq,scopeVersion);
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
  const requestSeq=++observationSequence;
  const readTarget=!mutation?knownReadTaskTarget(url):null;
  return withRequestDeadline(async signal=>{
    try{
      const headers=new Headers(options.headers);
      if(!(options.body instanceof FormData)&&!headers.has('Content-Type'))headers.set('Content-Type','application/json');
      const response=await fetch(url,{...options,credentials:'same-origin',signal,headers});
      if(mutation&&response.ok&&!signal.aborted&&isReadSnapshotScopeCurrent(scopeVersion))invalidateMutationSnapshots(url);
      let data:T;
      try{data=await readApiJson<T>(response,mutation)}
      catch(error){
        // Parse the real 403 error first; invalidating the shared flight before
        // response.json()/withRequestDeadline settles would replace the
        // authoritative error with AbortError, so retire the scope next task.
        if(!mutation&&response.status===403&&!signal.aborted)setTimeout(()=>{
          if(!signal.aborted&&isReadSnapshotScopeCurrent(scopeVersion))invalidateForbiddenRead(url);
        },0);
        throw error;
      }
      if(!signal.aborted&&isReadSnapshotScopeCurrent(scopeVersion)){
        if(mutation&&response.ok)observeMutationSuccess(url,data,requestSeq,scopeVersion);
        else if(!mutation&&response.ok)observeReadSuccess(url,data,requestSeq,scopeVersion);
      }
      return data;
    }catch(error){
      if(!mutation&&readTarget&&!signal.aborted&&!isAbortError(error)&&isReadSnapshotScopeCurrent(scopeVersion))
        noteTaskReadFailure(readTarget.projectId,readTarget.taskId,requestSeq,scopeVersion);
      throw error;
    }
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
      if(!mutation&&response.status===403&&!signal.aborted)setTimeout(()=>{
        if(!signal.aborted&&isReadSnapshotScopeCurrent(scopeVersion))invalidateForbiddenRead(url);
      },0);
      throw error;
    }
    return await response.text();
  },{signal:options.signal||undefined,mutation});
}
