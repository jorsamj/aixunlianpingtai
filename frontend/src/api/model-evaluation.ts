/** Independent model evaluation read/write client. */
import {request, requestText} from '../app/http';

export type EvaluationVersionOption = {
  id: string;
  version_name?: string;
  framework?: string;
  training_status?: string;
  model_sha256?: string;
  current?: boolean;
};

export type EvaluationCounts = {
  selected: number; unique: number; legal_positive: number; legal_negative: number;
  excluded_historical_exposure: number; excluded_unqualified: number;
  assumed_unseen: number; final_evaluation_set: number;
};

export type EvaluationModelIdentity = {
  version_id: string;
  version_name?: string;
  model_sha256?: string;
  class_digest?: string;
  class_count?: number;
  /** The model's own ordered class codes (its output identity). */
  class_codes?: string[];
  /** The codes this cohort actually scores. */
  cohort_class_codes?: string[];
};

export type EvaluationEligibility = {
  ok: boolean;
  algorithm_id: string;
  versions: EvaluationModelIdentity[];
  counts: EvaluationCounts;
  historical_independence: string;
  history_coverage: string;
  final_image_count: number;
  blocked: boolean;
  /** The exact scope the user confirms; empty when nothing is eligible. */
  preview_digest: string;
  protocol: Record<string, unknown>;
  ground_truth_codes: string[];
};

export type EvaluationTaskAuthority = {
  state: string;
  formal_success: boolean;
  effective_status: string;
  task_id: string;
  task_status: string;
  /** Generation that produced the published result. */
  execution_generation: number;
  production_generation?: number;
  /** Generation the Task is running now; a legal re-claim may be newer. */
  task_attempt: number;
  task_generation?: number;
  recovered?: boolean;
  reasons: string[];
};

export type EvaluationRun = {
  evaluation_id: string;
  batch_id: string;
  version_id: string;
  task_id: string;
  evaluation_name: string;
  status: 'QUEUED' | 'RUNNING' | 'SUCCEEDED' | 'FAILED' | 'CANCELLED';
  model_sha256: string;
  benchmark_scope_id: string;
  historical_independence: string;
  protocol: Record<string, unknown>;
  metrics: Record<string, number>;
  per_class: {class_id: number; label: string; map50?: number | null; evaluation_status?: string}[];
  error: string;
  created_at: string;
  finished_at: string;
  /** Task authority projection; when the Task ends first this wins. */
  task_status?: string;
  /** Business success is only formal when the Task authority and evidence agree. */
  effective_status?: 'QUEUED' | 'RUNNING' | 'SUCCEEDED' | 'FAILED' | 'CANCELLED' | 'UNVERIFIED';
  formal_success?: boolean;
  task_authority?: EvaluationTaskAuthority;
};

export type EvaluationRunPage = {
  ok: boolean;
  total: number;
  has_next: boolean;
  items: EvaluationRun[];
};

export type EvaluationCreateResult = {
  ok: boolean;
  batch_id: string;
  plan_digest: string;
  benchmark_scope_id: string;
  historical_independence: string;
  image_count: number;
  evaluations: {evaluation_id: string; version_id: string; task_id: string; status: string}[];
  idempotent?: boolean;
};

const base = (projectId: string, algorithmId: string) =>
  '/api/v65/projects/' + encodeURIComponent(projectId) + '/algorithms/' +
  encodeURIComponent(algorithmId) + '/model-evaluations';

export function previewEligibility(
  projectId: string, algorithmId: string,
  body: {version_ids: string[]; selection_ref: string; protocol?: string;
    operating_conf?: number; iou_thresholds?: number[]; name?: string; description?: string},
  signal?: AbortSignal,
): Promise<EvaluationEligibility> {
  return request<EvaluationEligibility>(base(projectId, algorithmId) + '/eligibility-preview', {
    method: 'POST', body: JSON.stringify(body), signal,
  });
}

export function createEvaluation(
  projectId: string, algorithmId: string,
  body: {
    name: string; description: string; version_ids: string[]; selection_ref: string;
    protocol: string; operating_conf: number; iou_thresholds: number[]; request_id: string;
    preview_digest: string;
  },
): Promise<EvaluationCreateResult> {
  return request<EvaluationCreateResult>(base(projectId, algorithmId), {
    method: 'POST', body: JSON.stringify(body),
  });
}

export function listEvaluations(
  projectId: string, algorithmId: string,
  query: {versionId?: string; status?: string; query?: string; offset?: number; limit?: number},
  signal?: AbortSignal,
): Promise<EvaluationRunPage> {
  const params = new URLSearchParams();
  if (query.versionId) params.set('version_id', query.versionId);
  if (query.status) params.set('status', query.status);
  if (query.query) params.set('query', query.query);
  params.set('offset', String(query.offset ?? 0));
  params.set('limit', String(query.limit ?? 10));
  return request<EvaluationRunPage>(base(projectId, algorithmId) + '?' + params, {signal});
}

/** One durable Task of an independent evaluation, read through the task owner. */
export type EvaluationTaskTruth = {
  task_id: string;
  project_id: string;
  kind: string;
  status: string;
  stage?: string;
  progress?: number;
  error?: string;
  created_at?: string;
  started_at?: string;
  finished_at?: string;
  attempt?: number;
  resource_key?: string;
  [key: string]: unknown;
};

export function readEvaluationTask(
  projectId: string, taskId: string, signal?: AbortSignal,
): Promise<EvaluationTaskTruth> {
  return request<EvaluationTaskTruth>('/api/v62/projects/' + encodeURIComponent(projectId) +
    '/tasks/' + encodeURIComponent(taskId), {signal});
}

export function readEvaluationTaskLog(
  projectId: string, taskId: string, signal?: AbortSignal,
): Promise<string> {
  return requestText('/api/projects/' + encodeURIComponent(projectId) + '/jobs/' +
    encodeURIComponent(taskId) + '/log', {signal});
}

export function cancelEvaluationTask(
  projectId: string, taskId: string, signal?: AbortSignal,
): Promise<EvaluationTaskTruth> {
  return request<EvaluationTaskTruth>('/api/v62/projects/' + encodeURIComponent(projectId) +
    '/tasks/' + encodeURIComponent(taskId) + '/cancel', {method: 'POST', signal});
}

export const independenceLabel = (value: string): string =>
  value === 'verified_independent' ? '已验证独立'
    : value === 'assumed_unseen' ? '历史未证实（不计入严格排名）'
      : value === 'known_exposed' ? '已确认暴露'
        : '可信度未知';

export const runStatusLabel = (status: string): {text: string; tone: 'info' | 'success' | 'warning' | 'danger'} => {
  switch (status) {
    case 'QUEUED': return {text: '排队中', tone: 'info'};
    case 'RUNNING': return {text: '评测中', tone: 'info'};
    case 'CANCEL_REQUESTED': return {text: '取消中', tone: 'warning'};
    case 'SUCCEEDED': return {text: '已完成', tone: 'success'};
    case 'FAILED': return {text: '评测失败', tone: 'danger'};
    case 'CANCELLED': return {text: '已取消', tone: 'warning'};
    // The business row claims success but the Task authority or the stored evidence
    // does not, so the result is not a formal success and must not look like one.
    case 'UNVERIFIED': return {text: '待核验', tone: 'warning'};
    default: return {text: status || '状态未知', tone: 'warning'};
  }
};

/** Only a recorded, succeeding run with a metric may show a number. */
export const metricText = (metrics: Record<string, number>, key: string): string => {
  const value = metrics?.[key];
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(4) : '尚未生成';
};

export type EvaluationReport = {
  ok: boolean;
  evaluation_id: string;
  version_id: string;
  status: string;
  historical_independence: string;
  benchmark_scope_id: string;
  model_sha256: string;
  evaluation_name?: string;
  algorithm_name?: string;
  version_name?: string;
  created_at?: string;
  finished_at?: string;
  task_id?: string;
  task_status?: string;
  effective_status?: string;
  plan_digest?: string;
  class_identity?: {digest?: string; labels?: {class_id: number; code: string}[];
    used?: {class_id: number; code: string}[]};
  evaluation: {
    status?: string;
    image_count?: number;
    metrics?: Record<string, number>;
    per_class?: {class_id: number; label?: string; evaluation_status?: string;
      precision?: number | null; recall?: number | null; map50?: number | null;
      map50_95?: number | null; ground_truth_count?: number; prediction_count?: number;
      true_positive?: number; false_positive?: number; false_negative?: number}[];
    error_samples?: {image?: string; image_id?: string; fp_count?: number; fn_count?: number;
      fp_labels?: string[]; fn_labels?: string[];
      image_content_sha256?: string; image_width?: number; image_height?: number;
      boxes_truncated?: boolean;
      pred_boxes?: {class_id: number; label?: string; box: number[]; confidence?: number;
        matched?: boolean | null}[];
      gt_boxes?: {class_id: number; label?: string; box: number[];
        matched?: boolean | null}[]}[];
    error_sample_count?: number;
    ground_truth_box_count?: number;
    prediction_box_count?: number;
    confidence_curve_protocol?: string;
    confidence_curves?: {class_id: number; label?: string;
      points: {confidence: number; precision: number; recall: number; f1: number}[]}[];
    confusion_matrix?: {protocol?: string; operating_conf?: number;
      cells: {actual: number | null; predicted: number | null; count: number}[]};
    protocol?: Record<string, unknown>;
    benchmark_scope?: Record<string, unknown>;
    historical_independence?: string;
    [key: string]: unknown;
  };
};

export type EvaluationComparison = {
  ok: boolean;
  evaluations: {evaluation_id: string; version_id: string; status: string;
    benchmark_scope_id: string; historical_independence: string; model_sha256: string;
    metrics: Record<string, number>;
    strict_rank: {strict_rank_eligible: boolean; reasons: string[]; key?: string | null}}[];
  comparisons: {source_evaluation_id: string; target_evaluation_id: string;
    comparable: boolean; reasons: string[]; metrics: Record<string, unknown>}[];
  strict_rank_eligible: boolean;
  non_comparable_reasons: string[];
};

export function readEvaluationReport(
  projectId: string, algorithmId: string, evaluationId: string, signal?: AbortSignal,
): Promise<EvaluationReport> {
  return request<EvaluationReport>(base(projectId, algorithmId) + '/' +
    encodeURIComponent(evaluationId) + '/report', {signal});
}

/** The frozen original of one retained sample, addressed by Evaluation ID. */
export function evaluationImageUrl(projectId: string, algorithmId: string,
                                   evaluationId: string, imageId: string): string {
  return base(projectId, algorithmId) + '/' + encodeURIComponent(evaluationId) +
    '/images/' + encodeURIComponent(imageId);
}

export function compareEvaluations(
  projectId: string, algorithmId: string, evaluationIds: string[], signal?: AbortSignal,
): Promise<EvaluationComparison> {
  const params = new URLSearchParams({evaluation_ids: evaluationIds.join(',')});
  return request<EvaluationComparison>(
    base(projectId, algorithmId) + '-compare?' + params, {signal},
  );
}

/** Business wording for a strict-comparability rejection reason. */
export const comparabilityReason = (reason: string): string => {
  switch (reason) {
    case 'benchmark_evidence_missing': return '缺少冻结基准证据';
    case 'benchmark_input_binding_missing': return '冻结输入未完成绑定核验';
    case 'benchmark_historical_independence_unverified': return '历史独立性未获证明';
    case 'evaluation_protocol_missing': return '缺少评测协议身份';
    case 'class_identity_ambiguous': return '类别身份歧义或缺失';
    case 'evaluation_missing': return '评测记录不完整或未成功';
    case 'benchmark_mismatch': return '不同冻结评测集，不能直接比较';
    case 'ground_truth_mismatch': return '正式 GT 不一致';
    case 'protocol_mismatch': return '评测协议不一致';
    default: return reason || '不可比原因未提供';
  }
};
