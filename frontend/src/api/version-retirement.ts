/** Version retirement read models and the business language shown to operators. */
import {request} from '../app/http';

export type RetirementAction = 'rollback' | 'delete_version';

export type RetirementBlocker = {code: string; message: string; detail?: string};

export type RetirementObjectEvidence = {
  storage_source_id: string;
  bucket: string;
  object_key: string;
  state: 'EXCLUSIVE' | 'SHARED' | 'UNKNOWN';
  reason?: string;
  proof_basis?: string;
  tooltip?: string;
  generation?: {sha256?: string; size_bytes?: number};
  artifact_id?: string;
  /** Positive-but-incomplete candidate counts reported for an unproven object. */
  legacy_publication_candidates?: number;
  aliased_catalog_candidates?: number;
  aliased_publication_candidates?: number;
  catalog_candidates?: number;
};

export type RetirementPreflight = {
  ok: boolean;
  mode: 'confirmed' | 'discovery';
  /** False while D12 stays closed; the panel never guesses it open. */
  execution_enabled: boolean;
  http_409_protection: boolean;
  action: RetirementAction;
  checked_at: string;
  algorithm_revision: number;
  identity: {project_id: string; algorithm_id: string; algorithm_provider?: string; algorithm_source_type?: string};
  persisted_current_version_id: string;
  inferred_current_version_id: string;
  requested_target_version_id: string;
  authoritative_previous_version_id: string;
  previous_version_available: boolean;
  rollback_target_is_previous: boolean;
  retirement_version_id: string;
  external_identity_state: string;
  retirement_external_version_id: string;
  external_weight_ids: string[];
  artifact_count: number;
  object_evidence: RetirementObjectEvidence[];
  shared_object_evidence: RetirementObjectEvidence[];
  exclusive_object_evidence: RetirementObjectEvidence[];
  unknown_object_evidence: RetirementObjectEvidence[];
  cache_references: {kind?: string; count?: number}[];
  cache_reference_state: string;
  active_references: {kind: string; id: string; reason?: string}[];
  frozen_task_references: {id: string; kind?: string}[];
  evidence_complete: boolean;
  evidence_scope: Record<string, string>;
  production_blocked_references: {scope: string; reason: string; code: string}[];
  blockers: RetirementBlocker[];
  warnings: RetirementBlocker[];
  preflight_passed: boolean;
  plan_summary: Record<string, unknown>;
};

export type RetirementCleanupProgress = {
  total: number; deleted: number; retained: number; authorized_pending: number; pending: number;
};

export type RetirementOperation = {
  operation_id: string;
  action: RetirementAction;
  stage: string;
  gate_state: string;
  retirement_version_id: string;
  target_version_id: string;
  expected_current_version_id: string;
  expected_algorithm_revision: number;
  current_version_id: string;
  algorithm_revision: number;
  updated_at: string;
  local_cas_conflict: boolean;
  cleanup_progress?: RetirementCleanupProgress;
  cleanup_blocker?: RetirementBlocker;
};

export type RetirementDiagnosis = {
  ok: boolean;
  execution_enabled: boolean;
  project_id: string;
  algorithm_id: string;
  operation: RetirementOperation | null;
};

const base = (projectId: string, algorithmId: string) =>
  '/api/v12/projects/' + encodeURIComponent(projectId) + '/algorithms/' +
  encodeURIComponent(algorithmId) + '/version-retirement';

export function readRetirementPreflight(
  projectId: string,
  algorithmId: string,
  query: {action: RetirementAction; expectedCurrentVersionId: string; versionId: string},
  signal?: AbortSignal,
): Promise<RetirementPreflight> {
  const params = new URLSearchParams({
    mode: 'confirmed',
    action: query.action,
    expected_current_version_id: query.expectedCurrentVersionId,
  });
  params.set(query.action === 'rollback' ? 'target_version_id' : 'retirement_version_id', query.versionId);
  return request<RetirementPreflight>(base(projectId, algorithmId) + '/preflight?' + params, {signal});
}

export function readRetirementStatus(
  projectId: string,
  algorithmId: string,
  query: {operationId?: string; includeLatest?: boolean},
  signal?: AbortSignal,
): Promise<RetirementDiagnosis> {
  const params = new URLSearchParams();
  if (query.operationId) params.set('operation_id', query.operationId);
  else if (query.includeLatest) params.set('include_latest', 'true');
  const suffix = params.toString() ? '?' + params : '';
  return request<RetirementDiagnosis>(base(projectId, algorithmId) + '/status' + suffix, {signal});
}

/** Business-facing wording for a persisted stage. Never invents progress. */
export function retirementStageLabel(stage: string): {text: string; tone: 'waiting' | 'running' | 'done' | 'attention' | 'blocked'} {
  switch (stage) {
    case 'REQUESTED': return {text: '已登记，等待预检', tone: 'waiting'};
    case 'PREFLIGHTED': return {text: '预检已记录', tone: 'waiting'};
    case 'PREPARED': return {text: '已建立退役保护，等待执行', tone: 'waiting'};
    case 'REMOTE_SEND_AUTHORIZED': return {text: '发送授权已记录，等待核对远端', tone: 'running'};
    case 'REMOTE_RETIRE_UNKNOWN': return {text: '正在核对远端结果', tone: 'attention'};
    case 'REMOTE_RETIRED': return {text: '远端已退役', tone: 'running'};
    case 'LOCAL_SWITCH_PENDING': return {text: '本地版本切换中', tone: 'running'};
    case 'LOCAL_SWITCHED': return {text: '本地版本已切换', tone: 'running'};
    case 'ASSET_CLEANUP_PENDING': return {text: '资产清理中', tone: 'running'};
    case 'CLEANED': return {text: '资产已清理，等待最终核对', tone: 'running'};
    case 'MANUAL_INTERVENTION_REQUIRED': return {text: '需要人工核对', tone: 'attention'};
    case 'REMOTE_RETIRED_LOCAL_CONFLICT': return {text: '远端已退役，本地版本冲突', tone: 'attention'};
    case 'BLOCKED': return {text: '已阻断，等待处理', tone: 'blocked'};
    case 'FAILED_RETRYABLE': return {text: '执行失败，等待恢复', tone: 'blocked'};
    case 'COMPLETED': return {text: '完成', tone: 'done'};
    case 'CANCELLED': return {text: '已取消', tone: 'done'};
    default: return {text: stage || '状态未知', tone: 'attention'};
  }
}

/** A blocker explained in product language; the code stays available in details. */
export function retirementBlockerText(blocker: RetirementBlocker): string {
  switch (blocker.code) {
    case 'VERSION_IN_USE': return '该版本仍被训练、转换或交付记录引用，需先处理这些引用。';
    case 'VERSION_FROZEN_BY_TASK': return '仍有冻结的训练请求使用该版本模型，需等待任务结束或核对后处理。';
    case 'VERSION_DEPLOYED': return '平台部署记录仍引用该版本，需先下线相关部署记录。';
    case 'DEPLOYMENT_REFERENCE_PRODUCTION_BLOCKED': return '板端/客户侧部署清单不在本平台，需现场清单核对后才能确认该版本未被外部部署引用。';
    case 'OBJECT_REFERENCE_UNKNOWN': return '存在无法证明独占的存储对象，暂不允许清理。';
    case 'ARTIFACT_OWNERSHIP_UNPROVEN': return '存在归属不明确的模型产物，暂不允许清理。';
    case 'CACHE_EVIDENCE_UNAVAILABLE': return '下载缓存引用无法完整核对，暂不允许清理缓存。';
    case 'REFERENCE_EVIDENCE_UNAVAILABLE': return '部分引用证据无法获取，不能据此判断该资产无人使用。';
    case 'REMOTE_WEIGHTS_INCOMPLETE':
    case 'REMOTE_WEIGHTS_MISSING': return '无法证明该新畅联版本的完整 Weight 清单。';
    case 'REMOTE_WEIGHT_OWNERSHIP_UNPROVEN': return 'Weight 归属未证明，不能视为可安全退役。';
    case 'REMOTE_WEIGHT_OWNERSHIP_CONFLICT': return '存在不属于该版本的 Weight，需在新畅联核对。';
    case 'REMOTE_IDENTITY_MISSING': return '缺少可证明的新畅联版本映射。';
    case 'REMOTE_IDENTITY_CONFLICT':
    case 'REMOTE_PROVIDER_CONFLICT':
    case 'REMOTE_CONNECTION_CONFLICT':
    case 'REMOTE_ANALYSIS_CONFLICT':
    case 'REMOTE_PRODUCT_CONFLICT': return '发布记录与新畅联连接身份不一致，需恢复原连接后重新预检。';
    case 'NO_PREVIOUS_VERSION': return '没有可回退的上一相邻版本。';
    case 'CROSS_VERSION_ROLLBACK_FORBIDDEN': return '只允许回退到上一相邻版本。';
    case 'PREVIOUS_VERSION_UNAVAILABLE': return '上一相邻版本当前不可用，不能跳过它回退。';
    case 'CURRENT_VERSION_DELETE_FORBIDDEN': return '当前版本不能直接删除，请先回退到上一相邻版本。';
    case 'RETIREMENT_ALREADY_IN_PROGRESS': return '该算法已有未完成的退役操作，需先处理完成。';
    case 'EXPECTED_CURRENT_MISMATCH': return '页面上的当前版本已变化，请刷新后重新预检。';
    case 'ALGORITHM_REVISION_CONFLICT': return '算法信息在检查期间发生变化，请刷新后重新预检。';
    case 'MUTATION_RESERVATION_ACTIVE': return '有正在进行的版本数据写入，请稍后重新预检。';
    case 'VERSION_NUMBER_INVALID':
    case 'VERSION_NUMBER_AMBIGUOUS':
    case 'VERSION_NUMBER_DUPLICATE': return '业务版本号无法唯一确定相邻关系，需先整理版本号。';
    case 'LOCAL_MODEL_FILE_MISSING': return '上一版本模型文件缺失，无法回退到该版本。';
    case 'RETIREMENT_PREFLIGHT_EXPIRED': return '预检已过期，请重新预检。';
    default: return blocker.message || '存在未满足的安全条件。';
  }
}

export const cacheReferenceLabel = (kind?: string): string => {
  switch (kind) {
    case 'CROSS_PROJECT_ARTIFACT': return '跨项目制品引用';
    case 'DOWNLOAD_LOCK_PRESENT': return '已发现下载锁';
    case 'FROZEN_TRAINING_CACHE': return '本项目冻结训练缓存引用';
    case 'VERSION_WEIGHT_CACHE': return '本项目其他版本 Weight 缓存引用';
    case 'CROSS_PROJECT_WEIGHT_CACHE': return '跨项目 Weight 缓存引用';
    case 'HISTORICAL_FROZEN_TRAINING_CACHE': return '本项目历史训练缓存引用';
    case 'CROSS_PROJECT_FROZEN_TRAINING_CACHE': return '跨项目冻结训练缓存引用';
    case 'WEIGHT_DOWNLOAD_AUTHORIZED': return '有效 Weight 下载授权';
    case 'WEIGHT_DOWNLOAD_UNRESOLVED': return '待核对 Weight 下载授权';
    default: return '';
  }
};
