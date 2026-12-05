/** Independent model evaluation read/write client. */
import {request} from '../app/http';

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

export type EvaluationEligibility = {
  ok: boolean;
  algorithm_id: string;
  versions: {version_id: string; version_name: string}[];
  counts: EvaluationCounts;
  historical_independence: string;
  history_coverage: string;
  final_image_count: number;
  blocked: boolean;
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
  body: {version_ids: string[]; selection_ref: string}, signal?: AbortSignal,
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
  },
): Promise<EvaluationCreateResult> {
  return request<EvaluationCreateResult>(base(projectId, algorithmId), {
    method: 'POST', body: JSON.stringify(body),
  });
}

export function listEvaluations(
  projectId: string, algorithmId: string,
  query: {versionId?: string; offset?: number; limit?: number}, signal?: AbortSignal,
): Promise<EvaluationRunPage> {
  const params = new URLSearchParams();
  if (query.versionId) params.set('version_id', query.versionId);
  params.set('offset', String(query.offset ?? 0));
  params.set('limit', String(query.limit ?? 10));
  return request<EvaluationRunPage>(base(projectId, algorithmId) + '?' + params, {signal});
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
    case 'SUCCEEDED': return {text: '已完成', tone: 'success'};
    case 'FAILED': return {text: '评测失败', tone: 'danger'};
    case 'CANCELLED': return {text: '已取消', tone: 'warning'};
    default: return {text: status || '状态未知', tone: 'warning'};
  }
};

/** Only a recorded, succeeding run with a metric may show a number. */
export const metricText = (metrics: Record<string, number>, key: string): string => {
  const value = metrics?.[key];
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(4) : '尚未生成';
};
