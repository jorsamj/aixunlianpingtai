import type {ReviewAddress} from '../api/ai-review';
import {validRevision} from './ai-review-decision';

// "结束整批" (G12.2) is the existing task-level decision: keep the candidates a
// human already accepted, reject the ones still undecided, and resume the durable
// review commit. The per-image decisions were already persisted one at a time,
// so the batch body carries no expanded ID list - only the task identity, the
// review revision and the exact remaining count the server validates.
export type FinishScope = ReviewAddress & {actorKey:string};

export interface BatchFinishBody {
  single_candidate:false; commit:true; commit_selected:false;
  accept_unmentioned:false; reject_unmentioned:true;
  label_mapping:Record<string,never>; request_id:string;
  review_revision:number; expected_remaining:number; decisions:[];
}

export interface FinishOperation {
  scope:FinishScope; body:BatchFinishBody; digest:string; status:'pending';
}

export function finishKey({actorKey,projectId,taskId}:FinishScope){
  return 'ai-review-finish:v1:'+JSON.stringify([actorKey,projectId,taskId]);
}

export function finishBody(reviewRevision:number,expectedRemaining:number,requestId:string):BatchFinishBody{
  return {single_candidate:false,commit:true,commit_selected:false,
    accept_unmentioned:false,reject_unmentioned:true,label_mapping:{},
    request_id:requestId,review_revision:reviewRevision,expected_remaining:expectedRemaining,decisions:[]};
}

// Claim and update the task's single batch-finish recovery record across tabs.
export function withFinishStorage<T>(scope:FinishScope,signal:AbortSignal,action:()=>T){
  if(!navigator.locks)throw new Error('当前浏览器无法锁定整批结束恢复记录。');
  return navigator.locks.request(finishKey(scope),{signal},action);
}

export async function finishDigest(scope:FinishScope,body:BatchFinishBody){
  if(!crypto.subtle)throw new Error('整批结束需要 HTTPS 或 localhost，以核验请求摘要。');
  const digest=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(JSON.stringify([finishKey(scope),body])));
  return Array.from(new Uint8Array(digest),byte=>byte.toString(16).padStart(2,'0')).join('');
}

function isBatchFinishBody(body:unknown):body is BatchFinishBody{
  if(!body||typeof body!=='object')return false;
  const row=body as Partial<BatchFinishBody>;
  return row.single_candidate===false&&row.commit===true&&row.commit_selected===false
    &&row.accept_unmentioned===false&&row.reject_unmentioned===true
    &&!!row.label_mapping&&typeof row.label_mapping==='object'&&Object.keys(row.label_mapping).length===0
    &&typeof row.request_id==='string'&&/^[A-Za-z0-9_-]{12,80}$/.test(row.request_id)
    &&validRevision(row.review_revision)&&Number.isSafeInteger(row.expected_remaining)
    &&Number(row.expected_remaining)>=0&&Array.isArray(row.decisions)&&row.decisions.length===0;
}

export async function loadFinishOperation(scope:FinishScope):Promise<FinishOperation|undefined>{
  const raw=localStorage.getItem(finishKey(scope));
  if(raw===null)return;
  const record=JSON.parse(raw) as FinishOperation;
  const body=record?.body;
  if(!isBatchFinishBody(body)||finishKey(record.scope)!==finishKey(scope)
    ||JSON.stringify(body)!==JSON.stringify(finishBody(body.review_revision,body.expected_remaining,body.request_id))
    ||await finishDigest(scope,body)!==record.digest||record.status!=='pending'){
    throw new Error('整批结束恢复记录无效，请核对候选状态后再操作。');
  }
  return record;
}

// A tab may only remove the exact operation it read. A different digest/request
// means another tab has already advanced the record and must not be overwritten.
export function isSameFinishOperation(value:unknown,operation:FinishOperation){
  const record=value as Partial<FinishOperation>|null;
  return !!record&&record.digest===operation.digest
    &&record.body?.request_id===operation.body.request_id
    &&!!record.scope&&finishKey(record.scope as FinishScope)===finishKey(operation.scope);
}

export function matchesFinishResult(scope:FinishScope,result:unknown){
  if(!result||typeof result!=='object')return false;
  const row=result as {ok?:boolean;queued_for_commit?:boolean;applied_images?:number;
    task?:{id?:string;project_id?:string;status?:string}};
  const task=row.task;
  if(!task||task.id!==scope.taskId||task.project_id!==scope.projectId||!task.status)return false;
  if(row.ok===false)return false;
  return row.queued_for_commit===true||typeof row.applied_images==='number';
}
