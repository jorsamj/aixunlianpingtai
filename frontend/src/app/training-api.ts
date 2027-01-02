import {readIteration,readTrainingSource,type IterationSource} from '../api/training-iteration';
import {request} from './http';
import type {AlgorithmSummary, ModelVersion} from '../types/model-browse';
import {withRequestDeadline} from '../../../static/modules/api.js';
import {trainingDraftToRequest} from '../../../static/modules/training-draft.js';
import {
  benchmarkReuseContext, buildTrainingStartPayload, collectTrainingAdmissionBlockers,
  isCanonicalTrainingTaskId, supplementCandidateContext, validateTrainingCreatedResponse,
  validateTrainingDevice,
} from '../../../static/modules/training-submit.js';

export interface TrainingEngine {
  key: string;
  name?: string;
  short_name?: string;
  base_model?: string;
  default_epochs?: number;
  default_imgsz?: number;
  default_batch?: number;
}

export interface TrainingMotherModel {
  value: string;
  label?: string;
  model_status?: string;
  trainable?: boolean;
  downloadable?: boolean;
}

export interface TrainingTarget {
  id: string;
  name: string;
  type: string;
  framework: string;
  status: string;
  server_id?: string;
  scheduler_owned?: boolean;
  algorithms: TrainingEngine[];
  base_models: TrainingMotherModel[];
  algorithm_base_models?: TrainingMotherModel[];
}

export interface TrainingRevision {
  repository_revision: number;
  annotation_revision: number;
  usage_revision: number;
  negative_pool_revision: number;
  negative_confirmation_revision: number;
}

export interface TrainingSelectionSummary {
  requested_count: number;
  matched_count: number;
  repository_revision: number;
  annotation_revision: number;
  eligible_count: number;
  pending_annotation_count: number;
  positive_label_codes: string[];
  label_counts: Record<string, number>;
  selection_reference: boolean;
  selection_validation?: TrainingRevision & {
    requested_count: number;
    eligible_count: number;
    excluded_count: number;
    unknown_count: number;
  };
}

export interface TrainingSelectionReference {
  selection_ref: string;
  count: number;
  role: string;
  history_policy: string;
  positive_selection_ref?: string;
  positive_count?: number;
}

export interface TrainingMaterialRow {
  selectable?: boolean;
  id: string;
  name?: string;
  filename?: string;
  thumbnail_url?: string;
  content_url?: string;
  annotation_state?: string;
  sample_role?: string;
  training_usage?: {state?: string; coverage?: string};
}

export interface TrainingMaterialPage {
  items: TrainingMaterialRow[];
  total: number | null;
  page: number;
  page_size: number;
  has_next: boolean;
  total_pages: number | null;
  repository_revision: number;
  annotation_revision: number;
  usage_revision: number;
}

export interface TrainingPreflight {
  ready: boolean;
  algorithm: TrainingAsset;
  drift_detected?: boolean;
  drift_fields?: string[];
}

export interface TrainingBaseResolution {
  ok?: boolean;
  project_id?: string;
  algorithm_id?: string;
  external?: boolean;
  creation_base?: Record<string, unknown>;
  latest_version?: Record<string, unknown> | null;
  latest_trainable_version?: Record<string, unknown> | null;
  effective_base_version?: Record<string, unknown> | null;
  blocked_reason?: string;
  latest_block_detail?: string;
  version_count?: number;
}

export interface TrainingBaseIdentity {
  projectId: string;
  algorithmId: string;
  versionId: string;
  digest: string;
  weightId: string;
  allowed: boolean;
}

function trustedTrainingDigest(value: unknown) {
  const raw = String(value || '').trim().toLowerCase();
  return /^[0-9a-f]{64}$/.test(raw) ? raw : '';
}

export function trainingBaseIdentity(
  projectId: string, algorithmId: string, asset: any, creationBase: any,
): TrainingBaseIdentity {
  const versionId = String(creationBase?.version_id || '').trim();
  const versions = Array.isArray(asset?.versions) ? asset.versions : [];
  const version = versions.find((row: any) =>
    String(row?.id || row?.version_id || '').trim() === versionId) || {};
  return {
    projectId: String(projectId || ''),
    algorithmId: String(algorithmId || ''),
    versionId,
    digest: trustedTrainingDigest(
      version?.pretrained_sha256 || version?.model_sha256 || version?.sha256 || version?.model_file?.sha256,
    ),
    weightId: String(
      version?.pretrained_source_weight_id || version?.external_weight_id || '',
    ).trim(),
    allowed: creationBase?.allowed === true,
  };
}

export function formalTrainingBase(creationBase: any) {
  const creation = creationBase && typeof creationBase === 'object' ? creationBase : null;
  if (!creation) {
    return {hasAny: false, hasPrevious: false, blocked: true, versionId: '', error: '无法读取正式训练基座'};
  }
  const versionId = String(creation.version_id || '').trim();
  if (creation.allowed === true) {
    return {hasAny: true, hasPrevious: Boolean(versionId), blocked: false, versionId};
  }
  return {
    hasAny: true, hasPrevious: false, blocked: true, versionId: '',
    error: String(creation.message || creation.code || '正式训练基座不可用'),
  };
}

export async function loadTrainingBaseResolution(
  projectId: string, algorithmId: string, signal?: AbortSignal,
) {
  const result = await request<TrainingBaseResolution>(
    `/api/v63/external-algorithm-platform/projects/${encodeURIComponent(projectId)}/algorithms/${encodeURIComponent(algorithmId)}/base-resolution`,
    {signal},
  );
  if (!result || typeof result !== 'object' || result.ok === false ||
      (result.project_id && String(result.project_id) !== String(projectId)) ||
      (result.algorithm_id && String(result.algorithm_id) !== String(algorithmId))) {
    throw new Error('正式训练基座响应身份不一致');
  }
  return result;
}

export interface TrainingAsset extends AlgorithmSummary {
  versions?: (ModelVersion & {
    supplement_data_candidate_set?: {candidate_set_id: string; material_ids: string[]};
  })[];
}

export interface TrainingBenchmark {
  available: boolean;
  reason?: string;
  algorithm_id?: string;
  source_version_id?: string;
  source_version_name?: string;
  scope_id?: string;
  snapshot_id?: string;
  test_image_count?: number;
  binding_level?: string;
}

export interface TrainingNegativePreview {
  counts: Record<string, number>;
  pending_count: number;
  pending_scope_count?: number;
  coverage?: {partial_coverage_count?: number};
  base_training_mode?: string;
  proof_digest: string;
  pending_preview?: Record<string, unknown>[];
  preview_offset?: number;
}

export interface TrainingDevice {
  id: string;
  label: string;
  type: string;
  available: boolean;
}

function materialsPath(projectId: string) {
  return '/api/v62/projects/' + encodeURIComponent(projectId) + '/training-materials';
}

function algorithmPath(projectId: string, algorithmId: string) {
  return '/api/v12/projects/' + encodeURIComponent(projectId) + '/algorithms/' + encodeURIComponent(algorithmId);
}

function post<T>(url: string, payload: Record<string, unknown>, signal?: AbortSignal) {
  return request<T>(url, {method: 'POST', body: JSON.stringify(payload), signal});
}

export function loadTrainingOptions(projectId: string, algorithmId = '', signal?: AbortSignal) {
  return request<{
    targets: TrainingTarget[];
    training_presets?: {
      schema_version: number;
      revision: string;
      modes: Record<string, {first?: Record<string, number>; iteration?: Record<string, number>}>;
    };
  }>('/api/training_options?' + new URLSearchParams({
    project_id: projectId, ...(algorithmId ? {algorithm_id: algorithmId} : {}),
  }), {signal});
}

export function loadTrainingRecommendation(signal?: AbortSignal) {
  return request<{
    ok: boolean;
    worker_verified: boolean;
    recommendation_source: string;
    recommendation: {device: string; model: string; epochs: number; imgsz: number; batch: number; reason: string};
  }>('/api/system/recommendation', {signal});
}

export function loadTrainingDevices(signal?: AbortSignal) {
  return request<{ok?: boolean; error?: string | null; options: TrainingDevice[]; recommended?: string}>('/api/v62/training-devices', {signal});
}

export async function loadTrainingAsset(projectId: string, algorithmId: string, signal?: AbortSignal) {
  const result = await request<{ok: boolean; algorithm: TrainingAsset}>(algorithmPath(projectId, algorithmId), {signal});
  if (result.ok !== true || result.algorithm?.id !== algorithmId) throw new Error('训练算法响应身份不一致');
  return result.algorithm;
}

export function loadTrainingBenchmark(projectId: string, algorithmId: string, signal?: AbortSignal) {
  return request<TrainingBenchmark>(algorithmPath(projectId, algorithmId) + '/benchmark-reuse', {signal});
}

export async function checkTrainingPreflight(projectId: string, algorithmId: string, signal?: AbortSignal) {
  const query = new URLSearchParams({project_id: projectId, algorithm_id: algorithmId});
  const result = await request<TrainingPreflight>('/api/v63/external-algorithm-platform/training-preflight?' + query, {signal});
  if (result.ready !== true || result.algorithm?.id !== algorithmId) {
    throw new Error('训练算法不存在、已下架或当前没有可训练的视觉分析配置');
  }
  return result;
}

export function trainingMaterialRevision(projectId: string, algorithmId: string, signal?: AbortSignal) {
  const query = new URLSearchParams({algorithm_asset_id: algorithmId});
  return request<TrainingRevision>(materialsPath(projectId) + '/revision?' + query, {signal});
}

export function listTrainingMaterials(projectId: string, payload: Record<string, unknown>, signal?: AbortSignal) {
  return post<TrainingMaterialPage>(materialsPath(projectId) + ((payload.sample_role||payload.role_view) ? '/role-page' : '/page'), payload, signal);
}

export function summarizeTrainingSelection(projectId: string, payload: Record<string, unknown>, signal?: AbortSignal) {
  return post<TrainingSelectionSummary>(materialsPath(projectId) + '/selection-summary', payload, signal);
}

export function freezeTrainingSelection(projectId: string, payload: Record<string, unknown>, signal?: AbortSignal) {
  return post<TrainingSelectionReference>(materialsPath(projectId) + '/selection-reference', {...payload, role: 'train'}, signal);
}

export interface HistoricalTrainMember {
  id: string;
  filename: string;
  content_sha256: string;
  snapshot_content_sha256: string;
  annotation_state: string;
  box_count: number;
  labels: string[];
  reusable: boolean;
  reasons: string[];
}

export type HistoricalTrainPage = {
  status: 'ok' | 'unavailable';
  version_id: string;
  version_name: string;
  task_id?: string;
  snapshot_id?: string;
  items: HistoricalTrainMember[];
  total: number;
  eligible_on_page: number;
  message?: string;
};

export type HistoricalTrainPick = {
  versionId: string;
  taskId: string;
  snapshotId: string;
  ids: string[];
  revision: TrainingRevision;
};

export function historicalTrainPage(projectId: string, algorithmId: string, versionId: string,
  page: number, pageSize: number, labelCodes: string[], signal?: AbortSignal) {
  const query = new URLSearchParams({algorithm_asset_id: algorithmId, version_id: versionId,
    page: String(page), page_size: String(pageSize)});
  for (const code of labelCodes) query.append('train_labels', code);
  return request<HistoricalTrainPage>(`${materialsPath(projectId)}/historical-train?${query}`, {signal});
}

export function trainingSelectionRequestId() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, value => value.toString(16).padStart(2, '0')).join('');
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-');
}

export function combineTrainingSelections(projectId: string, payload: Record<string, unknown> & {
  request_id: string;
  expected_revisions: TrainingRevision;
}, signal?: AbortSignal) {
  return post<TrainingSelectionReference>(materialsPath(projectId) + '/selection-union',payload,signal);
}

export function selectionMembership(projectId: string, payload: Record<string, unknown>, signal?: AbortSignal) {
  return post<{items: string[]}>(materialsPath(projectId) + '/selection-membership', payload, signal);
}

export async function findSelectionMembers(
  projectId: string, scope: Record<string, unknown>, ids: string[], signal?: AbortSignal,
) {
  const matched = new Set<string>();
  for (let offset = 0; offset < ids.length; offset += 100) {
    const page = await selectionMembership(projectId, {...scope, image_ids: ids.slice(offset, offset + 100)}, signal);
    for (const id of page.items) matched.add(id);
  }
  return matched;
}

// A frozen selection reference deliberately omits the browser-side id list, and the
// evidence owners now consume it server-side. Members are never paged into the browser
// just to restate a frozen scope.

export function trainingCompatibility<T = Record<string, unknown>>(projectId: string, payload: Record<string, unknown>, signal?: AbortSignal) {
  return post<T>(materialsPath(projectId) + '/compatibility', payload, signal);
}

export function previewTrainingNegatives(projectId: string, payload: Record<string, unknown>, signal?: AbortSignal) {
  return post<TrainingNegativePreview>(materialsPath(projectId) + '/negative-preview', payload, signal);
}

export function confirmTrainingNegatives(projectId: string, payload: Record<string, unknown>, proofDigest: string, signal?: AbortSignal) {
  return post<{confirmed_count: number; receipt_ids: string[]; selection_ref?:string; count?:number}>(materialsPath(projectId) + '/confirm-negatives', {
    ...payload, confirmed: true, proof_digest: proofDigest,
  }, signal);
}

const trainingRevisionKeys = ['repository_revision', 'annotation_revision', 'usage_revision', 'negative_pool_revision', 'negative_confirmation_revision'] as const;

export async function verifyTrainingSelection(
  projectId: string,
  payload: Record<string, unknown> & {algorithm_asset_id: string},
  expectedRevision: Partial<TrainingRevision>,
  expectedCount: number,
  signal?: AbortSignal,
) {
  const before = await trainingMaterialRevision(projectId, payload.algorithm_asset_id, signal);
  if (trainingRevisionKeys.some(key => expectedRevision[key] != null && expectedRevision[key] !== before[key])) {
    throw new Error('素材证据版本已变化，请刷新后重新选择');
  }

  const frozen = Boolean(payload.train_selection_ref || payload.test_selection_ref);
  const summary = await summarizeTrainingSelection(projectId, {
    ...payload, summary_only: true, validate_selection: !frozen,
  }, signal);
  if (summary.requested_count !== expectedCount || summary.matched_count !== expectedCount ||
      summary.repository_revision !== before.repository_revision || summary.annotation_revision !== before.annotation_revision) {
    throw new Error('素材数量或版本已变化，请刷新后重新选择');
  }
  if (frozen) {
    if (summary.selection_reference !== true) throw new Error('服务器未确认冻结选择，请重新选择');
  } else {
    const validation = summary.selection_validation;
    if (!validation || validation.requested_count !== expectedCount || validation.eligible_count !== expectedCount ||
        validation.excluded_count !== 0 || (payload.role === 'test' && validation.unknown_count !== 0) ||
        trainingRevisionKeys.some(key => validation[key] !== before[key])) {
      throw new Error('所选素材资格或证据版本已变化，请刷新后重新选择');
    }
  }

  const after = await trainingMaterialRevision(projectId, payload.algorithm_asset_id, signal);
  if (trainingRevisionKeys.some(key => after[key] !== before[key])) {
    throw new Error('素材证据版本已变化，请刷新后重新选择');
  }
  return summary;
}

export interface TrainingCreationReceipt {
  projectId: string;
  algorithmId: string;
  taskId: string;
  scope?: string;
}

export type TrainingCreationRecoveryState =
  | 'created' | 'in_progress' | 'unknown' | 'not_created' | 'released' | 'deleted';

export interface TrainingCreationRecoveryResult {
  receipt: TrainingCreationReceipt;
  state: TrainingCreationRecoveryState;
  canClearPending: boolean;
  releaseRequired: boolean;
  reuseTaskId: boolean;
  message: string;
  prepareStatus: string;
  task: any | null;
  decision: Record<string, any>;
  receiptCurrent: boolean;
  receiptCleared: boolean;
}

const trainingCreationReceiptKey = (projectId: string, scope?: string) => 'training-create-pending:' + (scope || projectId);
const creationReceipts = new Map<string, TrainingCreationReceipt>();

function validTrainingCreationReceipt(value: unknown, projectId: string, scope?: string): value is TrainingCreationReceipt {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false;
  const saved = value as Record<string, unknown>;
  if (saved.projectId !== projectId
      || typeof saved.algorithmId !== 'string' || !saved.algorithmId
      || !isCanonicalTrainingTaskId(saved.taskId)) return false;
  if (saved.scope !== undefined) {
    if (typeof saved.scope !== 'string' || scope === undefined || saved.scope !== scope) return false;
  }
  return true;
}

function readPersistentTrainingCreation(projectId: string, scope?: string): TrainingCreationReceipt | null {
  const key = trainingCreationReceiptKey(projectId, scope);
  let raw: string | null;
  try {
    raw = sessionStorage.getItem(key);
  } catch {
    throw new Error('训练创建回执不可读取，请核验训练任务后再继续');
  }
  if (raw === null) return null;
  try {
    const saved = JSON.parse(raw);
    if (validTrainingCreationReceipt(saved, projectId, scope)) return saved;
  } catch {
    // Invalid JSON is handled by the same fail-closed identity error below.
  }
  throw new Error('训练创建回执不可读取，请核验训练任务后再继续');
}

export function pendingTrainingCreation(projectId: string, scope?: string): TrainingCreationReceipt | null {
  const key = trainingCreationReceiptKey(projectId, scope);
  const memory = creationReceipts.get(key) || null;
  // The persisted receipt is the durable owner. Memory is only a cache and can
  // never resurrect a removed receipt or override a newer persisted identity.
  const stored = readPersistentTrainingCreation(projectId, scope);
  if (memory) {
    if (!validTrainingCreationReceipt(memory, projectId, scope)) {
      if (stored) {
        creationReceipts.set(key, stored);
        return stored;
      }
      throw new Error('训练创建回执状态不一致，请刷新后核验训练任务');
    }
    if (!stored) throw new Error('训练创建回执状态不一致，请刷新后核验训练任务');
    if (memory.algorithmId !== stored.algorithmId || memory.taskId !== stored.taskId || memory.projectId !== stored.projectId) {
      // A newer persisted receipt wins; stale memory must not block or clear it.
      creationReceipts.set(key, stored);
      return stored;
    }
    creationReceipts.set(key, stored);
    return stored;
  }
  if (stored) {
    creationReceipts.set(key, stored);
    return stored;
  }
  return null;
}

function rememberTrainingCreation(receipt: TrainingCreationReceipt, scope?: string) {
  const key = trainingCreationReceiptKey(receipt.projectId, scope);
  const stored = scope === undefined ? receipt : {...receipt, scope};
  sessionStorage.setItem(key, JSON.stringify(stored));
  creationReceipts.set(key, stored);
}

function receiptMismatchError() {
  return Object.assign(
    new Error('训练创建回执已变化，请核验当前待处理任务状态'),
    {receiptMismatch: true},
  );
}

function assertExpectedReceiptCurrent(receipt: TrainingCreationReceipt, scope?: string) {
  if (!validTrainingCreationReceipt(receipt, receipt.projectId, scope)) throw receiptMismatchError();
  if (!receiptMatchesCurrent(receipt, scope)) throw receiptMismatchError();
}

function receiptMatchesCurrent(receipt: TrainingCreationReceipt, scope?: string) {
  if (receipt.scope !== undefined && scope !== undefined && receipt.scope !== scope) return false;
  try {
    const pending = pendingTrainingCreation(receipt.projectId, scope);
    return Boolean(pending && pending.projectId === receipt.projectId
      && pending.algorithmId === receipt.algorithmId && pending.taskId === receipt.taskId);
  } catch {
    return false;
  }
}

function clearTrainingCreation(receipt: TrainingCreationReceipt, scope?: string) {
  const key = trainingCreationReceiptKey(receipt.projectId, scope);
  // Always verify the persisted receipt before removing the key; stale memory
  // must never be permitted to delete a replacement receipt.
  const stored = readPersistentTrainingCreation(receipt.projectId, scope);
  if (!stored
      || stored.projectId !== receipt.projectId
      || stored.algorithmId !== receipt.algorithmId
      || stored.taskId !== receipt.taskId) return false;
  try {
    sessionStorage.removeItem(key);
    if (sessionStorage.getItem(key) !== null) throw new Error('receipt still present');
  } catch {
    throw new Error('训练创建回执清理失败，原回执仍保留，请刷新后重新核验');
  }
  creationReceipts.delete(key);
  return true;
}

async function postTrainingCreation(projectId: string, payload: Record<string, unknown>) {
  const url = '/api/v12/projects/' + encodeURIComponent(projectId) + '/train/start';
  return withRequestDeadline(async signal => {
    const response = await fetch(url, {
      method: 'POST', credentials: 'same-origin', signal,
      headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
    });
    const body = await response.json();
    if (response.ok) return body as unknown;
    const detail = body?.detail;
    const code = body?.code || detail?.code || body?.error?.code;
    const message = body?.message || detail?.message || body?.error?.message ||
      (typeof detail === 'string' ? detail : '');
    const definiteRejection = [400, 401, 403, 404, 409, 422].includes(response.status) &&
      typeof message === 'string' && Boolean(message.trim()) && code !== 'TRAINING_CREATE_IN_PROGRESS';
    throw Object.assign(new Error(message || '训练任务创建未获明确响应'), {definiteRejection});
  }, {mutation: true});
}

function validatedTask(body: unknown, receipt: TrainingCreationReceipt, persistedLookup = false) {
  const task = validateTrainingCreatedResponse(body, receipt.taskId, {...receipt, persistedLookup});
  if (String(task.project_id || '') !== receipt.projectId && String(task.project_id || '')) {
    throw new Error('训练创建返回的项目身份不一致，请查询任务状态');
  }
  if (persistedLookup && String(task.algorithm_id || task.algorithm_asset_id || '') !== receipt.algorithmId) {
    throw new Error('训练创建返回的算法身份不一致，请查询任务状态');
  }
  return task;
}

function validatedRecoveryDecision(body: unknown, receipt: TrainingCreationReceipt): TrainingCreationRecoveryResult {
  if (!body || typeof body !== 'object' || Array.isArray(body)) {
    throw new Error('训练创建恢复响应结构无效，已保留原回执');
  }
  const record = body as Record<string, any>;
  if (String(record.project_id || '') !== receipt.projectId
      || String(record.algorithm_id || '') !== receipt.algorithmId
      || String(record.task_id || '') !== receipt.taskId) {
    throw new Error('训练创建恢复响应身份不一致，已保留原回执');
  }
  const allowed: TrainingCreationRecoveryState[] = ['created', 'in_progress', 'unknown', 'not_created', 'released', 'deleted'];
  const state = String(record.state || '').trim() as TrainingCreationRecoveryState;
  if (!allowed.includes(state)) throw new Error('训练创建恢复状态无效，已保留原回执');
  let task: any | null = null;
  if (state === 'created') {
    if (!record.task) throw new Error('训练创建恢复响应缺少任务身份，已保留原回执');
    task = validatedTask({ok: true, task: record.task}, receipt, true);
  }
  const canClearPending = record.can_clear_pending === true && (state === 'created' || state === 'released' || state === 'deleted');
  return {
    receipt,
    state,
    canClearPending,
    releaseRequired: record.release_required === true || state === 'not_created',
    reuseTaskId: record.reuse_task_id === true && state !== 'released',
    message: String(record.message || ''),
    prepareStatus: String(record.prepare_status || ''),
    task,
    decision: record,
    receiptCurrent: true,
    receiptCleared: false,
  };
}

async function legacyTaskRecovery(receipt: TrainingCreationReceipt, scope: string | undefined, signal?: AbortSignal) {
  const url = '/api/v62/projects/' + encodeURIComponent(receipt.projectId) + '/tasks/' + encodeURIComponent(receipt.taskId) + '?reader_view=true';
  const body = await request<{task?: unknown}>(url, {signal});
  const task = validatedTask({ok: true, task: body.task || body}, receipt, true);
  return validatedRecoveryDecision({
    ok: true, project_id: receipt.projectId, algorithm_id: receipt.algorithmId, task_id: receipt.taskId,
    state: 'created', can_clear_pending: true, reuse_task_id: true, message: '训练任务已创建', task,
  }, receipt);
}

/**
 * Read-only inspection of a legacy username-scoped receipt. It never clears a
 * key, never releases an identity and never writes to sessionStorage.
 */
export async function inspectLegacyTrainingReceipt(
  projectId: string, receipt: TrainingCreationReceipt, signal?: AbortSignal,
): Promise<TrainingCreationRecoveryResult> {
  if (receipt.projectId !== projectId || !receipt.algorithmId || !isCanonicalTrainingTaskId(receipt.taskId)) {
    throw new Error('训练历史回执身份不完整，无法核对');
  }
  const url = '/api/v62/projects/' + encodeURIComponent(projectId)
    + '/training-create-recovery/' + encodeURIComponent(receipt.taskId)
    + '?algorithm_id=' + encodeURIComponent(receipt.algorithmId);
  const body = await request<unknown>(url, {signal, cache: 'no-store'});
  return validatedRecoveryDecision(body, receipt);
}

/**
 * Query the formal recovery owner for the current pending creation receipt.
 * Read-only: caller decides whether the receipt may be cleared from the
 * server-owned state; malformed/identity-mismatched answers keep it pending.
 */
export async function queryTrainingCreationRecovery(
  projectId: string, signal?: AbortSignal, scope?: string, expectedReceipt?: TrainingCreationReceipt,
): Promise<TrainingCreationRecoveryResult | null> {
  let receipt: TrainingCreationReceipt | null;
  if (expectedReceipt) {
    if (expectedReceipt.projectId !== projectId) throw receiptMismatchError();
    assertExpectedReceiptCurrent(expectedReceipt, scope);
    receipt = expectedReceipt;
  } else {
    receipt = pendingTrainingCreation(projectId, scope);
    if (!receipt) return null;
  }
  const url = '/api/v62/projects/' + encodeURIComponent(projectId)
    + '/training-create-recovery/' + encodeURIComponent(receipt.taskId)
    + '?algorithm_id=' + encodeURIComponent(receipt.algorithmId);
  let body: unknown;
  try {
    body = await request<unknown>(url, {signal});
  } catch (error) {
    const status = (error as {httpStatus?: number})?.httpStatus;
    // Compatibility for older hosts/mocks that do not yet expose the recovery
    // route: fall back to the read-only task identity lookup only when the
    // endpoint itself is absent or unreachable. Structured HTTP errors, invalid
    // payloads and identity mismatches never unlock the receipt.
    if (!signal?.aborted && (status === undefined || status === 404 || status === 405)) {
      try {
        const legacy = await legacyTaskRecovery(receipt, scope, signal);
        return {...legacy, receiptCurrent: receiptMatchesCurrent(receipt, scope), receiptCleared: false};
      } catch {
        throw error;
      }
    }
    throw error;
  }
  const decision = validatedRecoveryDecision(body, receipt);
  return {...decision, receiptCurrent: receiptMatchesCurrent(receipt, scope), receiptCleared: false};
}

function applyRecoveryReceiptState(result: TrainingCreationRecoveryResult, scope?: string) {
  if (!receiptMatchesCurrent(result.receipt, scope)) {
    return {...result, receiptCurrent: false, receiptCleared: false};
  }
  let receiptCleared = false;
  if (result.canClearPending && ['created', 'released', 'deleted'].includes(result.state)) {
    receiptCleared = clearTrainingCreation(result.receipt, scope);
  }
  return {...result, receiptCurrent: true, receiptCleared};
}

/** Query and apply only the formally allowed receipt cleanup (no writes). */
export async function reconcileTrainingCreation(
  projectId: string, signal?: AbortSignal, scope?: string, expectedReceipt?: TrainingCreationReceipt,
): Promise<TrainingCreationRecoveryResult | null> {
  const result = await queryTrainingCreationRecovery(projectId, signal, scope, expectedReceipt);
  if (!result) return null;
  if (!result.receiptCurrent) return result;
  return applyRecoveryReceiptState(result, scope);
}

/**
 * Retire an uncreated planned identity through the existing formal release
 * endpoint. The caller must have shown the user the explicit not_created action;
 * this function never calls train/start or allocates a new task id.
 */
export async function releaseTrainingCreationIdentity(
  projectId: string, signal?: AbortSignal, scope?: string,
): Promise<TrainingCreationRecoveryResult | null> {
  const receipt = pendingTrainingCreation(projectId, scope);
  if (!receipt) return null;
  const url = '/api/v62/projects/' + encodeURIComponent(projectId)
    + '/training-create-recovery/' + encodeURIComponent(receipt.taskId) + '/release'
    + '?algorithm_id=' + encodeURIComponent(receipt.algorithmId);
  try {
    const body = await request<unknown>(url, {method: 'POST', signal});
    const result = validatedRecoveryDecision(body, receipt);
    if (!receiptMatchesCurrent(receipt, scope)) return {...result, receiptCurrent: false, receiptCleared: false};
    return applyRecoveryReceiptState(result, scope);
  } catch (error) {
    if (error && (typeof error === 'object' || typeof error === 'function')) {
      try { (error as {trainingReceipt?: TrainingCreationReceipt}).trainingReceipt = receipt; } catch {}
    }
    throw error;
  }
}

/**
 * Backwards-compatible task-only recovery helper. Only a formally validated
 * `created` decision with a real task can return a task object; released and
 * deleted are non-creation outcomes and must never be fabricated into success.
 */
export async function recoverNativeTraining(projectId: string, signal?: AbortSignal, scope?: string) {
  const result = await reconcileTrainingCreation(projectId, signal, scope);
  if (!result) return null;
  if (result.receiptCurrent && result.state === 'created' && result.task) return result.task;
  return null;
}

async function assertContinuationIdentityUsable(
  projectId: string, algorithmId: string, taskId: string, signal?: AbortSignal,
) {
  const receipt: TrainingCreationReceipt = {projectId, algorithmId, taskId};
  const url = '/api/v62/projects/' + encodeURIComponent(projectId)
    + '/training-create-recovery/' + encodeURIComponent(taskId)
    + '?algorithm_id=' + encodeURIComponent(algorithmId);
  let body: unknown;
  try {
    body = await request<unknown>(url, {signal});
  } catch (error) {
    throw new Error('无法核验原继续训练任务身份，请刷新后重试：' + ((error as Error)?.message || '恢复接口不可用'));
  }
  const decision = validatedRecoveryDecision(body, receipt);
  if (decision.state === 'deleted' || decision.state === 'released') {
    throw new Error('原继续训练任务身份已退役或删除，请返回评测页重新确认继续训练');
  }
  if (decision.state === 'created') {
    throw new Error('原继续训练任务已创建，请到训练任务列表查看，避免重复创建');
  }
  if (decision.state !== 'not_created') {
    throw new Error('原继续训练任务状态尚未确认，请稍后重试，不能重复创建');
  }
}

interface NativeTrainingSubmission {
  projectId: string;
  receiptScope?: string;
  asset: TrainingAsset;
  draft: Record<string, any>;
  target: TrainingTarget;
  engine: TrainingEngine;
  devices: TrainingDevice[];
  trainSummary: TrainingSelectionSummary;
  trainRevision?: Partial<TrainingRevision>;
  testSummary?: TrainingSelectionSummary;
  testRevision?: Partial<TrainingRevision>;
  backgroundConfirmed?: boolean;
  benchmark?: TrainingBenchmark;
  stillCurrent: () => boolean;
  signal?: AbortSignal;
  fixedPreview?: any;
  fixedRequestId?: string;
  source?: IterationSource;
  serverPresets?: Record<string, any> | null;
  expectedBaseIdentity?: TrainingBaseIdentity | null;
}

interface CompatibilityResult {
  compatible: boolean;
  skipped?: boolean;
  issue_count?: number;
  issue_counts?: Record<string, number>;
  material_revision: number;
  annotation_revision: number;
}

export async function submitNativeTraining(options: NativeTrainingSubmission) {
  const {
    projectId, receiptScope, asset, draft, target, engine, devices, trainSummary, trainRevision,
    testSummary, testRevision, backgroundConfirmed, benchmark, stillCurrent, signal, fixedPreview, fixedRequestId,
    serverPresets, expectedBaseIdentity,
  } = options;
  const ensureCurrent = () => {
    if (signal?.aborted || !stillCurrent()) throw new DOMException('训练配置或窗口已变化，本次检查已取消', 'AbortError');
  };
  ensureCurrent();
  if (pendingTrainingCreation(projectId, receiptScope)) throw new Error('上次训练创建结果尚未确认，请先核验任务状态');
  if (asset.id !== draft.algorithmId || target.status !== 'ready' || !target.algorithms.some(row => row.key === engine.key)) {
    throw new Error('训练算法或训练资源已变化，请重新选择');
  }

  let fresh = await loadTrainingAsset(projectId, asset.id, signal);
  const observedIdentityAssets = [fresh];
  if (String(fresh.source_type).toUpperCase() === 'EXTERNAL' && String(fresh.provider_type).toUpperCase() === 'CHANG_LIAN') {
    fresh = (await checkTrainingPreflight(projectId, fresh.id, signal)).algorithm;
    observedIdentityAssets.push(fresh);
  }
  ensureCurrent();
  let baseResolution: TrainingBaseResolution;
  try {
    baseResolution = await loadTrainingBaseResolution(projectId, fresh.id, signal);
  } catch (cause) {
    if (signal?.aborted) throw cause;
    throw new Error('无法读取正式训练基座，请重新读取训练创建页后再试');
  }
  ensureCurrent();
  const creationBase = baseResolution.creation_base || {};
  const base = formalTrainingBase(creationBase);
  const draftBaseId = String(draft.baseVersionId || '').trim();
  if (creationBase.allowed !== true || base.blocked) {
    throw new Error(String(creationBase.message || '当前训练基座尚未就绪，请重新核对训练配置'));
  }
  if (base.versionId !== draftBaseId) throw new Error('当前可训练版本已变化，请重新核对训练配置');
  if (!expectedBaseIdentity ||
      expectedBaseIdentity.projectId !== String(projectId) ||
      expectedBaseIdentity.algorithmId !== String(fresh.id) ||
      expectedBaseIdentity.allowed !== true) {
    throw new Error('训练基座确认信息已失效，请重新读取训练创建页后再试');
  }
  if (expectedBaseIdentity.versionId !== base.versionId) {
    throw new Error('当前可训练版本已变化，请重新核对训练配置');
  }
  // A later read may omit identity fields that an earlier read already
  // exposed. Never let an incomplete response overwrite a trusted change.
  const observedIdentities = observedIdentityAssets.map(candidate =>
    trainingBaseIdentity(projectId, fresh.id, candidate, creationBase));
  if (observedIdentities.some(currentIdentity =>
       (expectedBaseIdentity.digest && currentIdentity.digest &&
        expectedBaseIdentity.digest !== currentIdentity.digest) ||
       (expectedBaseIdentity.weightId && currentIdentity.weightId &&
        expectedBaseIdentity.weightId !== currentIdentity.weightId))) {
    throw new Error('训练基座权重身份已变化，请重新核对训练配置');
  }
  validateTrainingDevice(draft, devices, target);
  const fixed = draft.splitMode === 'fixed_zip_train_val_test';
  const blockers = collectTrainingAdmissionBlockers({draft, base, target}).filter((row: {code:string}) => !fixed || row.code !== 'materials');
  if (blockers.length) throw new Error(blockers.map((row: {message: string}) => row.message).join('；'));

  const source = options.source;
  const sourceView = source ? await readIteration(source, signal || new AbortController().signal) : undefined;
  const sourceAction = source && sourceView ? readTrainingSource(sourceView, source) : undefined;
  if (source && (source.projectId!==projectId || source.algorithmId!==asset.id || source.versionId!==draft.baseVersionId))
    throw new Error('训练草稿与来源版本不一致');
  ensureCurrent();
  if (sourceAction?.action === 'continue_training' && sourceAction.training_draft?.task_id) {
    await assertContinuationIdentityUsable(projectId, asset.id, String(sourceAction.training_draft.task_id), signal);
  }
  const payload = buildTrainingStartPayload({draft, target, algorithm: engine, trainingDraftToRequest, serverPresets});
  // CLOSE-03: freeze the platform policy revision the task was created from.
  if (serverPresets && serverPresets.revision !== undefined && serverPresets.revision !== null) {
    payload.training_preset_revision = String(serverPresets.revision);
  }
  if (sourceAction?.action==='continue_training') {
    const evidence=sourceAction.source;
    payload.iteration_action={
      action_id:sourceAction.action_id,decision_id:evidence.decision_id,evaluation_id:evidence.evaluation_id,
      version_id:evidence.version_id,dataset_revision_id:evidence.dataset_revision_id,snapshot_id:evidence.snapshot_id,
    };
  }
  const fixedTest = fixed ? null : benchmarkReuseContext({asset: fresh, draft, base, benchmark});
  if (fixedTest) {
    if (draft.testMaterialIds?.length || draft.testSelectionRef) throw new Error('复用固定评测基准时不能同时选择独立试验素材');
    delete payload.test_image_ids;
    delete payload.experiment_percent;
    payload.benchmark_source_version_id = fixedTest.sourceVersionId;
    payload.benchmark_scope_id = fixedTest.scopeId;
  }
  const supplement = fixed ? null : supplementCandidateContext({asset: fresh, draft, base});
  if (supplement?.active) payload.supplement_candidate_set_id = supplement.candidateSetId;
  if (source?.candidateSetId) {
    const candidates = sourceView?.candidate_set?.material_ids || [];
    const sourceRef = String(draft.trainSelectionRef || '');
    let candidatesInTrain = false;
    if (sourceRef && candidates.length) {
      const found: string[] = [];
      for (let offset = 0; offset < candidates.length; offset += 100) {
        const member = await selectionMembership(projectId, {
          algorithm_asset_id: asset.id, base_version_id: payload.base_version_id,
          model: payload.model, framework: payload.framework,
          train_labels: payload.train_labels, history_policy: payload.history_policy,
          role: 'train', selection_ref: sourceRef,
          image_ids: candidates.slice(offset, offset + 100),
        }, signal);
        ensureCurrent();
        found.push(...member.items);
      }
      candidatesInTrain = new Set(found).size === new Set(candidates).size;
    } else {
      candidatesInTrain = !candidates.some(id =>
        !draft.materialIds?.includes(id) || draft.testMaterialIds?.includes(id));
    }
    if (fixed || !candidates.length || !candidatesInTrain)
      throw new Error('来源补数必须保留在明确的 Train 冻结范围内，请核对选择');
    payload.supplement_candidate_set_id = source.candidateSetId;
  }

  const selectionContext = {
    algorithm_asset_id: asset.id, base_version_id: payload.base_version_id, model: payload.model,
    framework: payload.framework, train_labels: payload.train_labels, history_policy: payload.history_policy,
  };
  if (fixed) {
    if (!fixedPreview?.preview_digest || !fixedRequestId) throw new Error('请先预览固定 ZIP 划分');
    const frozen = await post<any>(materialsPath(projectId) + '/zip-fixed-split-freeze', {...selectionContext, zip_source_job_ids:draft.zipSourceJobIds, review_all_training_backgrounds:!!backgroundConfirmed, preview_digest:fixedPreview.preview_digest, request_id:fixedRequestId}, signal);
    ensureCurrent();
    Object.assign(payload, frozen, {split_mode:'fixed_zip_train_val_test',validation_percent:null,experiment_percent:null,admission_mode:'background'});
    delete payload.train_image_ids; delete payload.test_image_ids;
  } else {
  const testIds = (draft.testMaterialIds || []) as string[];
  const testReference = String(draft.testSelectionRef || '');
  const trainIds = (draft.materialIds || []) as string[];
  const reference = String(draft.trainSelectionRef || '');
  const trainCount = reference ? Number(draft.trainSelectionCount) : trainIds.length;
  const evidence = (summary: TrainingSelectionSummary, revision?: Partial<TrainingRevision>) => ({
    repository_revision: summary.repository_revision, annotation_revision: summary.annotation_revision, ...revision,
  });
  const checkedTrain = await verifyTrainingSelection(projectId, {
    ...selectionContext, role: 'train', ...(reference ? {train_selection_ref: reference} : {image_ids: trainIds}),
  }, evidence(trainSummary, trainRevision), trainCount, signal);
  if (draft.duplicateReview && (draft.duplicateReview.material_revision !== checkedTrain.repository_revision || draft.duplicateReview.annotation_revision !== checkedTrain.annotation_revision)) throw new Error('重复素材排除的证据已变化，请重新诊断并确认排除');
  if (testIds.length || testReference) {
    if (!testSummary) throw new Error('独立试验素材尚未核验');
    await verifyTrainingSelection(projectId, {...selectionContext, role: 'test',
      ...(testReference ? {test_selection_ref: testReference} : {image_ids: testIds})},
      evidence(testSummary, testRevision), testReference ? Number(draft.testSelectionCount) : testIds.length, signal);
    if (testReference && trainIds.length) {
      for (let offset = 0; offset < trainIds.length; offset += 100) {
        const members = await selectionMembership(projectId, {
          ...selectionContext, role: 'test', selection_ref: testReference, image_ids: trainIds.slice(offset, offset + 100),
        }, signal);
        if (members.items.length) throw new Error('训练素材与独立试验素材不能重复');
      }
    } else if (reference && testIds.length) {
      for (let offset = 0; offset < testIds.length; offset += 100) {
        const members = await selectionMembership(projectId, {
          ...selectionContext, role: 'train', selection_ref: reference, image_ids: testIds.slice(offset, offset + 100),
        }, signal);
        if (members.items.length) throw new Error('训练素材与独立试验素材不能重复');
      }
    }
  }

  if (reference && !backgroundConfirmed) throw new Error('请明确确认冻结训练范围的后台核验');
  payload.expected_material_revision = checkedTrain.repository_revision;
  payload.expected_annotation_revision = checkedTrain.annotation_revision;
  if (!reference && !testReference) {
    const compatibility = await trainingCompatibility<CompatibilityResult>(projectId, {...payload, limit: 50}, signal);
    if (compatibility.material_revision !== checkedTrain.repository_revision ||
        compatibility.annotation_revision !== checkedTrain.annotation_revision) {
      throw new Error('素材证据版本已变化，请刷新后重新选择');
    }
    const issueCodes = Object.entries(compatibility.issue_counts || {})
      .filter(([, count]) => count > 0).map(([code]) => code);
    const reviewableBackground = backgroundConfirmed && issueCodes.length &&
      issueCodes.every(code => code === 'missing_annotation' || code === 'partial_review_scope');
    if (!reviewableBackground) {
      const issues = collectTrainingAdmissionBlockers({draft, base, target, compatibility: {...compatibility, ready: true}});
      if (issues.length) throw new Error(issues.map((row: {message: string}) => row.message).join('；'));
      if (compatibility.compatible !== true && compatibility.skipped !== true) throw new Error('训练准入检查尚未明确通过');
    }
  }
  }
  if (backgroundConfirmed) {
    payload.admission_mode = 'background';
    payload.review_all_training_backgrounds = true;
  }
  ensureCurrent();
  if (pendingTrainingCreation(projectId, receiptScope)) throw new Error('上次训练创建结果尚未确认，请先核验任务状态');

  const taskId = (sourceAction?.action==='continue_training' ? sourceAction.training_draft?.task_id : undefined) || 'train_' + Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('');
  const receipt = {projectId, algorithmId: asset.id, taskId};
  payload.task_id = taskId;
  rememberTrainingCreation(receipt, receiptScope);
  try {
    const body = await postTrainingCreation(projectId, payload);
    const task = validatedTask(body, receipt);
    let current = false;
    try { current = receiptMatchesCurrent(receipt, receiptScope); } catch {}
    if (!current) throw receiptMismatchError();
    clearTrainingCreation(receipt, receiptScope);
    return task;
  } catch (error) {
    if ((error as {receiptMismatch?: boolean})?.receiptMismatch === true) throw error;
    if ((error as {definiteRejection?: boolean})?.definiteRejection === true) {
      clearTrainingCreation(receipt, receiptScope);
      throw error;
    }
    // Recovery must stay bound to the original submitted receipt A. If the
    // current receipt has already changed/cleared/corrupted, fail closed rather
    // than querying and applying a different pending task B.
    let originalCurrent = false;
    try { originalCurrent = receiptMatchesCurrent(receipt, receiptScope); } catch {}
    if (!originalCurrent) throw receiptMismatchError();
    let recovery: TrainingCreationRecoveryResult | null = null;
    try {
      recovery = await reconcileTrainingCreation(projectId, undefined, receiptScope, receipt);
    } catch (recoveryError) {
      if ((recoveryError as {receiptMismatch?: boolean})?.receiptMismatch === true) throw recoveryError;
      // A failed readback does not prove that the create request was rejected.
    }
    if (recovery?.receiptCurrent === false) throw receiptMismatchError();
    if (recovery?.state === 'created' && recovery.task) return recovery.task;
    if (recovery?.state === 'deleted' || recovery?.state === 'released') {
      const fallback = recovery.state === 'deleted'
        ? '原训练任务已删除，可重新确认创建' : '原创建身份已解除，可重新确认创建';
      throw Object.assign(new Error(recovery.message || fallback), {recoveredState: recovery.state});
    }
    if (recovery?.state === 'not_created') {
      throw Object.assign(
        new Error(recovery.message || '后端未发现原训练任务，需先解除未创建记录'),
        {recoveredState: 'not_created'},
      );
    }
    throw new Error('训练创建结果待核验，请查询任务 ' + taskId);
  }
}

export function fixedZipSources(projectId: string, offset: number, signal?: AbortSignal) { return request<any>(materialsPath(projectId) + '/zip-fixed-sources?' + new URLSearchParams({offset:String(offset),limit:'30'}), {signal}); }
export function previewFixedZip(projectId: string, body: any, signal?: AbortSignal) { return post<any>(materialsPath(projectId) + '/zip-fixed-split-preview', body, signal); }
