import {messageFromApiError,withRequestDeadline} from '../../../static/modules/api.js';
import {activateReadSnapshotScope,invalidateReadSnapshots,requireReadSnapshotRevalidation} from './workspace-read-cache.ts';
export function login(){
  activateReadSnapshotScope('','');
  location.replace('/login?next='+encodeURIComponent(location.pathname+location.search+location.hash));
}
function invalidateMutationSnapshots(url:string){
  const path=url.split('?')[0];
  if(/^\/api\/v39\/deploy\/resources(?:\/|$)/.test(path)){
    invalidateReadSnapshots(['conversion-resources','conversion-catalog']);
    return;
  }
  const match=/^\/api\/(?:v\d+\/)?projects\/([A-Za-z0-9_-]+)\/(.+)$/.exec(path);
  if(!match)return;
  const [,projectId,operation]=match;
  if(/^algorithms(?:\/|$)/.test(operation)){
    invalidateReadSnapshots(['algorithms','versions'],projectId);
    if(/^algorithms\/[^/]+\/versions\/[^/]+\/(?:deployments|conversions)(?:\/|$)/.test(operation))
      invalidateReadSnapshots(['conversion-history'],projectId);
  }
  if(/^deploy\/jobs(?:\/|$)/.test(operation))invalidateReadSnapshots(['conversion-history'],projectId);
  if(/^deploy\/conversions(?:\/|$)/.test(operation))invalidateReadSnapshots(['conversion-history'],projectId);
  if(/^(?:tasks|train|training\/jobs)(?:\/|$)/.test(operation))invalidateReadSnapshots(['training-tasks'],projectId);
  if(/^(?:images|annotations|materials|material-batches|negative-pool|uploads)(?:\/|$)/.test(operation)&&
    !/(?:\/preflight|\/resolve|\/preview|\/operations\/[^/]+\/status)$/.test(operation))
    invalidateReadSnapshots(['materials','negative-pool'],projectId);
}
function objectRecord(value:unknown):Record<string,unknown>{
  return value&&typeof value==='object'?value as Record<string,unknown>:{};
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
  return withRequestDeadline(async signal=>{
    const headers=new Headers(options.headers);
    if(!(options.body instanceof FormData)&&!headers.has('Content-Type'))headers.set('Content-Type','application/json');
    const response=await fetch(url,{...options,credentials:'same-origin',signal,headers});
    if(mutation&&response.ok)invalidateMutationSnapshots(url);
    return readApiJson<T>(response,mutation);
  },{signal:options.signal||undefined,mutation,timeoutMs});
}
// Text responses (logs/reports) keep the same 401/deadline/cancel contract as JSON reads.
export function requestText(url:string,options:RequestInit={}):Promise<string>{
  const mutation=!!options.method&&!['GET','HEAD'].includes(options.method.toUpperCase());
  return withRequestDeadline(async signal=>{
    const headers=new Headers(options.headers);
    if(!headers.has('Accept'))headers.set('Accept','text/plain');
    const response=await fetch(url,{...options,credentials:'same-origin',signal,headers});
    if(!response.ok)throw await apiError(response,mutation,true);
    return await response.text();
  },{signal:options.signal||undefined,mutation});
}
