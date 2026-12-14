import {request} from '../app/http';
import type {AiEditorBox} from '../types/ai-editor';
import type {MaterialBox} from '../types/materials';
import type {MaterialBatchTask} from './material-batches';

export const reviewFilters = [
  ['all', '全部'], ['clean_boxes', '有框 · 无歧义'], ['ambiguous', '有歧义'], ['zero', '零框'],
  ['failed', '失败'], ['committed', '已入库'], ['edited', '已修改'], ['rejected', '已拒绝'],
  ['transferred', '已转池'], ['blocked', '已阻断'], ['with_boxes', '全部有框'],
  ['low', '低置信度'], ['hard', '困难样本'], ['unreviewed', '未审核'], ['remaining', '待处理'],
] as const;
export type ReviewFilter = typeof reviewFilters[number][0];
export interface ReviewAddress {projectId:string;taskId:string}
export interface ReviewTask {
  id:string;project_id:string;review_scope_policy?:"task_uniform_legacy"|"per_image_required";name?:string;status:string;persisted_status?:string;
  error?:string;phase?:string;total_count?:number|null;generation_interruption_code?:string;
  statistics_known?:boolean;counts?:Partial<Record<'total'|'success'|'empty'|'failed'|'accepted'|'rejected'|'unreviewed'|'boxes'|'gt_committed',number|null>>;
}
export interface ReviewCandidate {
  image_id:string;filename?:string;width?:number;height?:number;status:string;boxes?:MaterialBox[];
  source_content_sha256?:string;content_sha256?:string;original_boxes?:MaterialBox[];review_state?:string;gt_committed?:boolean;manual_review_required?:boolean;
  draft_revision?:number;accepted?:boolean|null;error?:string;error_code?:string;error_stage?:string;
  http_status?:number;attempt_count?:number;retry_suggestion?:string;review_scope?:string[];
  selection_member?:boolean;review_scope_policy?:string;missing_review_scope?:string[];draft?:{auto_resolution?:boolean;actor?:string};
  review_conflicts?:{labels?:string[];iou?:number}[];
}
export interface ReviewPage {
  items:ReviewCandidate[];total:number;next_cursor:string|null;review_revision:number;
  selection_stale?:boolean;summary:Partial<Record<string,number>>;task_error?:{message:string;code?:string;stage?:string};
}
export interface ReviewDiagnostics {
  image_id:string;status:string;diagnostics?:null|{model_name?:string;model?:string;provider?:string;adapter?:string;
    latency_ms?:number;status?:string;contract?:{coordinate_space?:string;coordinate_order?:string;output_protocol?:string};
    counts?:Partial<Record<'raw'|'invalid'|'threshold_filtered'|'nms_filtered'|'final',number>>};
}
const enc=encodeURIComponent;
const root=({projectId,taskId}:ReviewAddress)=>`/api/v60/projects/${enc(projectId)}/annotation-tasks/${enc(taskId)}`;
export const reviewPageSize=24;

export interface TransferRange {
  image_ids:string[];selection_id?:string;excluded_image_ids:string[];review_revision:number;
}
export interface TransferPacket extends TransferRange {
  request_id:string;category_ids:string[];algorithm_id:string;confirm_absent:boolean;
}
export interface TransferPreview {
  total:number;eligible:number;with_boxes:number;zero:number;discarded_boxes:number;conflicts:number;
  review_revision:number;ineligible_reasons?:Record<string,number>;
}
export interface TransferReceipt {
  request_id:string;status:string;total:number;processed:number;next_cursor:string|null;
  target:{algorithm_id:string;category_ids:string[];confirm_absent:boolean};
  pending?:number;failed?:number;transferred?:number;permanent_conflicts?:number;
  items:{image_id:string;status:string;error?:string;filename?:string;permanent_conflict?:boolean}[];
}
export interface TransferHistory {items:{request_id:string;status:string;created_at?:string}[];next_cursor:string|null}
export const transferReviewApi={
  preview:(scope:ReviewAddress,packet:TransferPacket,signal:AbortSignal)=>
    request<TransferPreview>(root(scope)+'/negative-transfer-preview',{method:'POST',body:JSON.stringify(packet),signal}),
  submit:(scope:ReviewAddress,packet:TransferPacket,signal:AbortSignal)=>
    request<{request_id:string;status:string;succeeded:number;failed:number;total:number}>(
      root(scope)+'/negative-transfer',{method:'POST',body:JSON.stringify(packet),signal}),
  receipt:(scope:ReviewAddress,id:string,offset:string,signal:AbortSignal)=>
    request<TransferReceipt>(root(scope)+'/negative-transfer/'+enc(id)+'?'+new URLSearchParams({offset,limit:'100',own:'true'}),{signal}),
  history:(scope:ReviewAddress,cursor:string,signal:AbortSignal)=>
    request<TransferHistory>(root(scope)+'/negative-transfers?'+new URLSearchParams({cursor,limit:'25'}),{signal}),
  undo:(scope:ReviewAddress,id:string,signal:AbortSignal)=>
    request<{status:string}>(root(scope)+'/negative-transfer/'+enc(id)+'/undo?own=true',{method:'POST',signal}),
};

export async function getReviewTask(scope:ReviewAddress, signal:AbortSignal) {
  const result=await request<{project_id:string;task:ReviewTask}>(root(scope)+'?reader_view=true',{signal});
  if(result.project_id!==scope.projectId||result.task?.project_id!==scope.projectId||result.task.id!==scope.taskId)
    throw new Error('审核任务与当前项目或任务编号不一致');
  return result.task;
}
export function getReviewPage(scope:ReviewAddress, filter:ReviewFilter, cursor:string|null, signal:AbortSignal, selectionId?:string,limit=reviewPageSize) {
  const query=new URLSearchParams({filter,limit:String(limit)});
  if(cursor!==null)query.set('cursor',cursor);
  if(selectionId)query.set('selection_id',selectionId);
  return request<ReviewPage>(root(scope)+'/candidates?'+query,{signal});
}
export interface ReviewSelection {
  selection_id:string;filter:ReviewFilter;purpose:'gt'|'transfer'|'ambiguity';review_revision:number;
  filtered_total:number;count:number;excluded?:number;reasons:Record<string,number>;
}
export function freezeReviewSelection(scope:ReviewAddress, filter:ReviewFilter, revision:number, signal:AbortSignal, purpose:ReviewSelection['purpose']='gt') {
  return request<ReviewSelection>(root(scope)+'/review-selection',{
    method:'POST',body:JSON.stringify({filter,purpose,review_revision:revision}),signal,
  });
}
export type AmbiguityPhase='plan'|'save';
export interface AmbiguityPlanRequest {
  selection_id:string;review_revision:number;excluded_image_ids:string[];
  mode:'manual'|'auto';label:string;threshold:number;
}
export interface AmbiguityTask extends MaterialBatchTask {
  result?: {examples?:{id:string;before:number;after:number;labels:string[]}[];
    removed?:number;fallback_groups?:number;skipped_reasons?:Record<string,number>}|null;
}
export function ambiguityKey(scope:ReviewAddress, actor:string){
  return 'ai-ambiguity:'+JSON.stringify([actor,scope.projectId,scope.taskId]);
}
function ambiguityRoot(scope:ReviewAddress,id:string){return root(scope)+'/ambiguity/'+enc(id)}
export function readAmbiguityTask(scope:ReviewAddress,id:string,phase:AmbiguityPhase,signal:AbortSignal){
  return request<AmbiguityTask>(ambiguityRoot(scope,id)+'/'+phase,{signal});
}
export function createAmbiguityTask(scope:ReviewAddress,id:string,phase:AmbiguityPhase,
  body:AmbiguityPlanRequest|{plan_task_id:string},signal:AbortSignal){
  return request<AmbiguityTask>(ambiguityRoot(scope,id)+'/'+phase,{method:'POST',body:JSON.stringify(body),signal});
}
export function freezeAmbiguityDrafts(scope:ReviewAddress,id:string,signal:AbortSignal){
  return request<ReviewSelection>(ambiguityRoot(scope,id)+'/freeze-drafts',{method:'POST',signal});
}
export async function getReviewCandidateDetail(scope:ReviewAddress, id:string, signal:AbortSignal) {
  const result=await request<{item:ReviewCandidate;review_revision:number}>(root(scope)+'/candidates/'+enc(id),{signal});
  if(result.item?.image_id!==id)throw new Error('候选图片身份不一致');
  return result;
}
export async function getReviewCandidate(scope:ReviewAddress, id:string, signal:AbortSignal) {
  return (await getReviewCandidateDetail(scope,id,signal)).item;
}
export async function getReviewDiagnostics(scope:ReviewAddress, id:string, signal:AbortSignal) {
  const result=await request<ReviewDiagnostics>(root(scope)+'/candidates/'+enc(id)+'/diagnostics',{signal});
  if(result.image_id!==id)throw new Error('诊断图片身份不一致');
  return result;
}

export interface ReviewLabel {code:string;class_id:number;display_name?:string;color?:string;hotkey?:string}
export interface CandidateDraft {
  boxes:AiEditorBox[];revision:number;request_id:string;source_content_sha256?:string;
}
export async function getReviewLabels(projectId:string,signal:AbortSignal){
  const result=await request<{items:ReviewLabel[]}>(`/api/v12/projects/${enc(projectId)}/labels`,{signal});
  return result.items;
}
export async function saveReviewDraft(scope:ReviewAddress,imageId:string,draft:CandidateDraft,signal:AbortSignal){
  const result=await request<{image_id:string;revision:number}>(root(scope)+'/candidates/'+enc(imageId)+'/draft',{
    method:'PUT',body:JSON.stringify(draft),signal,
  });
  if(result.image_id!==imageId||result.revision!==draft.revision+1)
    throw new Error('草稿回执身份或版本不一致');
  return result;
}

export interface SingleDecision {
  single_candidate:true; decisions:[{image_id:string;accepted:boolean;review_scope?:string[]}];
  commit:false;commit_selected:false;accept_unmentioned:false;reject_unmentioned:false;
  label_mapping:Record<string,never>;request_id:string;review_revision:number;
}
export interface CompletedDecision {
  status:'completed';request_id:string;image_id:string;accepted:boolean;review_revision:number;
}
type PendingDecision={status:'pending';request_id:string};
type RejectedDecision={status:'rejected';request_id:string;detail?:string|{message?:string}};
export type DecisionReceipt=PendingDecision|RejectedDecision|{status:'completed';request_id:string;result:CompletedDecision};
export function sendSingleDecision(scope:ReviewAddress, body:SingleDecision, signal:AbortSignal) {
  return request<CompletedDecision|PendingDecision>(root(scope)+'/decisions',{
    method:'POST',body:JSON.stringify(body),signal,
  });
}
export function getDecisionReceipt(scope:ReviewAddress, requestId:string, signal:AbortSignal) {
  return request<DecisionReceipt>(root(scope)+'/decisions/by-request/'+enc(requestId),{signal});
}

// ---- Task-level batch finish (G12.2) ----
// The existing /decisions contract: explicitly accepted candidates stay
// accepted, unmentioned undecided candidates are rejected, and the durable
// review commit resumes. Per-image decisions are already persisted, so no
// expanded candidate list is sent.
export interface BatchFinishResult {
  ok?:true; queued_for_commit?:boolean; committed_selected?:boolean;
  applied_images?:number; boxes_added?:number;
  task?:{id:string;project_id:string;status:string;counts?:Partial<Record<string,number>>};
  review?:Record<string,number>;
}
export type FinishReceipt = PendingDecision|RejectedDecision|{status:'completed';request_id:string;result:BatchFinishResult};
export function submitBatchFinish(scope:ReviewAddress,body:unknown,signal:AbortSignal){
  return request<BatchFinishResult|PendingDecision>(root(scope)+'/decisions',{
    method:'POST',body:JSON.stringify(body),signal,
  });
}
export function getFinishReceipt(scope:ReviewAddress,requestId:string,signal:AbortSignal){
  return request<FinishReceipt>(root(scope)+'/decisions/by-request/'+enc(requestId),{signal});
}

export interface FormalDecision {
  single_candidate:false; commit:true; commit_selected:true;
  accept_unmentioned:false; reject_unmentioned:false;
  label_mapping:Record<string,never>; request_id:string; review_revision:number;
  decisions:{image_id:string;accepted:true}[];
}
export type FormalReceipt = PendingDecision | RejectedDecision | {
  status:'completed';request_id:string;result:{
    committed_selected:boolean;queued_for_commit:boolean;completed_image_ids:string[];
    task:{id:string;project_id:string};
  };
};
export function submitFormalDecision(scope:ReviewAddress,body:FormalDecision,signal:AbortSignal){
  return request<unknown>(root(scope)+'/decisions',{method:'POST',body:JSON.stringify(body),signal});
}
export function getFormalReceipt(scope:ReviewAddress,requestId:string,signal:AbortSignal){
  return request<FormalReceipt>(root(scope)+'/decisions/by-request/'+enc(requestId),{signal});
}
export function getFormalAnnotation(scope:ReviewAddress,imageId:string,signal:AbortSignal){
  return request<{version:number}>(`/api/projects/${enc(scope.projectId)}/annotations/${enc(imageId)}`,{signal});
}

// ---- Durable bulk formal GT (C2-B) ----
export interface BulkFormalIntent {
  operation_id:string;request_id:string;project_id:string;task_id:string;
  selection_id:string;review_revision:number;purpose:'gt';
  original_count:number;excluded_count:number;count:number;
  status:'accepted';accepted_at?:string;manifest_ref:string;manifest_digest:string;
}
export interface BulkFormalExecution {
  operation_id:string;execution_task_id:string;status:string;stage?:string;
  total_images:number;committed_images:number|null;committed_images_proven:boolean;
  pending_images:number|null;completed_batches:number;total_batches:number;current_batch:number|null;
  candidate_adopted_images:number;candidate_only_uncommitted_images:number;
  candidate_only_gt_changed_images:number;uncommitted_gt_changed_images?:number|null;
  cancellation_requested:boolean;blocked:boolean;blocked_code:string|null;blocked_reason:string|null;
  manual_review_required:boolean;last_error_code:string|null;last_error_message:string|null;finished_at:string|null;
}
export interface BulkFormalSeal {
  request_id:string;selection_id:string;review_revision:number;excluded_image_ids:string[];
}
const bulkRoot=({projectId,taskId}:ReviewAddress)=>root({projectId,taskId})+'/bulk-formal/intents';
export function sealBulkFormalIntent(scope:ReviewAddress, body:BulkFormalSeal, signal:AbortSignal){
  return request<BulkFormalIntent>(bulkRoot(scope),{method:'POST',body:JSON.stringify(body),signal});
}
export function getBulkFormalIntent(scope:ReviewAddress, requestId:string, signal:AbortSignal){
  return request<BulkFormalIntent>(bulkRoot(scope)+'/'+enc(requestId),{signal});
}
export function startBulkFormalExecution(scope:ReviewAddress, requestId:string, signal:AbortSignal){
  return request<BulkFormalExecution>(bulkRoot(scope)+'/'+enc(requestId)+'/execute',{method:'POST',signal});
}
export function getBulkFormalExecution(scope:ReviewAddress, requestId:string, signal:AbortSignal){
  return request<BulkFormalExecution>(bulkRoot(scope)+'/'+enc(requestId)+'/execution',{signal});
}
export function cancelBulkFormalExecution(scope:ReviewAddress, requestId:string, signal:AbortSignal){
  return request<BulkFormalExecution>(bulkRoot(scope)+'/'+enc(requestId)+'/execution/cancel',{method:'POST',signal});
}
export function recoverBulkFormalExecution(scope:ReviewAddress, requestId:string, signal:AbortSignal){
  return request<BulkFormalExecution>(bulkRoot(scope)+'/'+enc(requestId)+'/execution/recover',{method:'POST',signal});
}
