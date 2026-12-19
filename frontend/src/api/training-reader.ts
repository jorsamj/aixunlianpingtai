import type {BrowseContext,Fact} from '../types/model-browse';
export interface TrainingTask {legacy_only?:boolean;task_name?:string;queue_priority?:number;task_id:string;project_id:string;kind:string;related_task_id?:string;attempt?:number;retry_of?:string|null;status:string;persisted_status?:string;phase?:string;progress_percent?:number;current_epoch?:number;total_epochs?:number;training_display_progress?:{current_epoch?:number;total_epochs?:number;phase_progress?:number;overall_progress?:number;phase?:string;eta_seconds?:number;eta_stale?:boolean;eta_display?:string};algorithm_id?:string;algorithm_name?:string;version_id?:string;created_at?:string;started_at?:string;finished_at?:string;worker_id?:string;resource_key?:string;resource_wait_reason?:string;error?:string;metadata_state?:string;report_job_id?:string;configuration?:Record<string,Fact>;requested_execution?:Record<string,Fact>;execution?:Record<string,Fact>}
export interface TrainingJobSummary extends Partial<TrainingTask> {
 id?:string; task_status?:string; task_name?:string; run_name?:string; asset_algorithm_id?:string;
 asset_algorithm_name?:string; auto_version_id?:string; auto_version_name?:string; queue_priority?:number; priority?:number;canonical_queue_priority?:number;task_stage?:string;
}
export interface TrainingJobTelemetry {
 id?:string; task_id?:string; project_id?:string;
 runtime_metrics?:{epochs?:Record<string,Fact>[];latest?:Record<string,Fact>};
 resolved_resources?:Record<string,Fact>;
 runtime_resources?:Record<string,Fact>;
}
export interface TaskPage {total?:number;offset?:number;previous_cursor?:string|null;counts?:Record<string,number>;algorithms?:Record<string,string>;priorities?:number[];ok:boolean;project_id:string;items:TrainingTask[];next_cursor:string|null;filter_options:Record<string,string[]>}
export interface ReportSelection {jobId:string;algorithmId?:string;versionId?:string;returnPage:'assets'|'tasks'|'workbench'}
export interface ModelInitializationEvidence {
 project_id?:string;
 ok: boolean;
 task_id: string;
 status: string;
 available: boolean;
 source: string;
 attempt: number;
 verification: {valid:boolean;code:string};
 plan: {
  plan_digest:string;requested_strategy:string;resolved_strategy:string;
  source_label:string;source_kind:string;source_nc:number;target_nc:number;
  mapped_class_count:number;new_class_count:number;
 } | null;
 contract: {status:string;source:string};
 receipt: {
  task_id:string;status:string;plan_digest:string;receipt_digest:string;
  actual_strategy?:string;source_sha256:string;source_kind?:string;
  execution_attempt?:number|null;execution_generation?:number|null;
  class_results: {
   target_class_id:number;target_code:string;target_output_name:string;
   source_class_id:number|null;source_name:string|null;result:string;
  }[];
 } | null;
}
export interface TrainingReport {ok:boolean;project_id:string;job_id:string;algorithm_id?:string;version_id?:string;state:string;source?:string;message?:string;timing?:{timing_status?:string|null;first_started_at?:string|null;wall_finished_at?:string|null;wall_elapsed_seconds?:number|null;active_training_seconds?:number|null;active_training_seconds_complete?:boolean|null;attempt_started_at?:string|null;attempt_elapsed_seconds?:number|null;timing_observed_at?:string|null};configuration?:Record<string,Fact>;actual_parameters?:Record<string,Fact>;historical_parameters?:Record<string,Fact>;fixed_zip_split?:{state:string;input_freeze_id?:string;sources?:Record<string,{rule_digest:string;source_zip_sha256:string}>;counts?:Record<string,number>};sample_distribution?:Record<string,{positive:number;confirmed_negative:number}>;best_metrics?:Record<string,Fact>;final_metrics?:Record<string,Fact>;metric_source?:'report'|'history'|'missing';best_checkpoint_epoch?:number|null;model_binding?:{basis?:string;identity?:string|null;best?:Record<string,Fact>;last?:Record<string,Fact>;archived_phase?:string|null;selection_rule?:string|null;history_best?:Record<string,Fact>;phase_checkpoints?:Record<string,Fact>[];final_validations?:Record<string,unknown>[];current_attempt?:number|null;attempt_history?:Record<string,Fact>[]};quality_status?:string;result?:Record<string,Fact>;val_metrics?:Record<string,Fact>;test_metrics?:Record<string,Fact>;test_status?:string;evaluation_summary?:Record<string,Fact>;credibility?:Record<string,Fact>;warnings?:string[];history?:Record<string,Fact>[];history_truncated?:boolean;history_total?:number;history_offset?:number;history_limit?:number;history_has_next?:boolean}
export function trainingReaderApi(context:Pick<BrowseContext,'projectId'|'get'|'memory'>){
 const base=`/api/v62/projects/${encodeURIComponent(context.projectId)}/tasks`;
 function identity(value:{ok:boolean;project_id:string}){if(!value?.ok||value.project_id!==context.projectId)throw new Error('训练响应项目身份不一致')}
 return {async tasks(filters:Record<string,string>,signal:AbortSignal,limit=20){if(!Number.isInteger(limit)||limit<1||limit>20)throw new Error('任务读取数量超出边界');const result=await context.get<TaskPage>(`${base}?${new URLSearchParams({...filters,reader_view:'true',limit:String(limit)})}`,{signal});identity(result);if(!Array.isArray(result.items)||result.items.some(row=>row.project_id!==context.projectId))throw new Error('任务列表身份不一致');return result},
 async listTrainingJobs(signal:AbortSignal){
  const rows=await context.get<TrainingJobSummary[]>(`/api/projects/${encodeURIComponent(context.projectId)}/jobs?summary_only=true`,{signal});
  if(!Array.isArray(rows)||rows.some(row=>!row||typeof (row.task_id||row.id)!=='string'||(row.project_id&&row.project_id!==context.projectId)))
   throw new Error('训练任务摘要身份不一致');
  return rows;
 },
 async telemetry(id:string,signal:AbortSignal){
  const result=await context.get<TrainingJobTelemetry>(`/api/projects/${encodeURIComponent(context.projectId)}/jobs/${encodeURIComponent(id)}?include_history=true`,{signal});
  if((result.id||result.task_id)!==id||(result.project_id&&result.project_id!==context.projectId))throw new Error('训练记录身份不一致');
  return result;
 },
 async task(id:string,signal:AbortSignal){const result=await context.get<{ok:boolean;project_id:string;task:TrainingTask}>(`${base}/${encodeURIComponent(id)}?reader_view=true`,{signal});identity(result);if(result.task?.task_id!==id||result.task.project_id!==context.projectId)throw new Error('任务详情身份不一致');return result.task},
 async modelInitialization(id:string,signal:AbortSignal){
  const result=await context.get<ModelInitializationEvidence>(`${base}/${encodeURIComponent(id)}/model-initialization`,{signal});
  if(result?.ok!==true||result.task_id!==id||(result.project_id!=null&&result.project_id!==context.projectId))throw new Error('初始化回执的任务身份不一致');
  if(result.status==='verified'&&(
   result.available!==true||result.verification?.valid!==true||result.receipt?.status!=='verified'||
   result.receipt.task_id!==id||!Array.isArray(result.receipt.class_results)
  ))throw new Error('初始化回执的核验状态不一致');
  return result;
 },
 async report(selection:ReportSelection,signal:AbortSignal,offset=0){const query=new URLSearchParams({reader_view:'true',history_offset:String(offset),history_limit:'100'});if(selection.algorithmId&&selection.versionId){query.set('algorithm_id',selection.algorithmId);query.set('version_id',selection.versionId)}const result=await context.get<TrainingReport>(`/api/v44/projects/${encodeURIComponent(context.projectId)}/jobs/${encodeURIComponent(selection.jobId)}/report?${query}`,{signal});identity(result);if(result.job_id!==selection.jobId||(selection.versionId&&result.version_id!==selection.versionId)||(selection.algorithmId&&result.algorithm_id!==selection.algorithmId))throw new Error('报告身份不一致');if(signal.aborted)throw new DOMException('读取已取消','AbortError');const remembered=context.memory.report;if(remembered?.jobId===selection.jobId&&result.algorithm_id&&result.version_id){if((remembered.algorithmId&&remembered.algorithmId!==result.algorithm_id)||(remembered.versionId&&remembered.versionId!==result.version_id))throw new Error('报告上下文身份不一致');remembered.algorithmId=result.algorithm_id;remembered.versionId=result.version_id;}return result},
 async evaluation(selection:ReportSelection,section:string,offset:number,signal:AbortSignal,extra:Record<string,string>={}){const root=versionRoot(selection);const result=await context.get<EvaluationPage>(`${root}/evaluation/${section==='samples'?'samples':'report'}?${new URLSearchParams({reader_view:'true',section,offset:String(offset),limit:'20',...extra})}`,{signal});identity(result);if(result.algorithm_id!==selection.algorithmId||result.version_id!==selection.versionId)throw new Error('独立评测身份不一致');if(result.evaluation_id&&result.evaluation?.evaluation_id&&result.evaluation_id!==result.evaluation.evaluation_id)throw new Error('冻结评测响应身份不一致');return result},
 async versions(selection:ReportSelection,page:number,signal:AbortSignal){const result=await context.get<{ok:boolean;project_id:string;algorithm:{id:string};items:{id:string;version_name?:string}[];total:number;page:number}>(`/api/v12/projects/${encodeURIComponent(context.projectId)}/algorithms/${encodeURIComponent(selection.algorithmId||'')}?asset_view=true&page=${page}&page_size=20`,{signal});identity(result);if(result.algorithm?.id!==selection.algorithmId)throw new Error('对比算法身份不一致');return result},
 async compare(selection:ReportSelection,other:string,signal:AbortSignal,offset=0){const result=await context.get<{ok:boolean;project_id:string;algorithm_id:string;version_id:string;comparison:Record<string,unknown>}>(`${versionRoot(selection)}/evaluation/compare/${encodeURIComponent(other)}?reader_view=true&offset=${offset}&limit=20`,{signal});identity(result);if(result.algorithm_id!==selection.algorithmId||result.version_id!==selection.versionId||result.comparison?.current_version_id!==selection.versionId||result.comparison?.source_version_id!==other)throw new Error('版本对比身份不一致');return result.comparison}};
 function versionRoot(selection:ReportSelection){if(!selection.algorithmId||!selection.versionId)throw new Error('此训练报告尚未关联正式算法版本');return `/api/v12/projects/${encodeURIComponent(context.projectId)}/algorithms/${encodeURIComponent(selection.algorithmId)}/versions/${encodeURIComponent(selection.versionId)}`}

}

export interface EvaluationPage {ok:boolean;project_id:string;algorithm_id:string;version_id:string;state?:string;message?:string;evaluation_id?:string;evaluation?:Record<string,unknown>;items?:Record<string,unknown>[];total?:number;offset?:number;limit?:number;has_next?:boolean;section?:string;filter_evidence_complete?:boolean;diagnostic_low_confidence_threshold?:number}
