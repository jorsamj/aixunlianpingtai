import {request, requestText} from '../app/http.ts';
import type {
  ConversionCatalog,
  ConversionContractResult,
  ConversionJobDetail,
  ConversionJobRequest,
  ConversionNumericHistoryEntry,
  ConversionSource,
  DeployResource,
  SophonRecoveryIntent,
  SophonRecoveryMode,
  SophonQualityContinuationIntent,
} from '../types/conversion-job';

const projectRoot = (projectId: string) =>
  `/api/v39/projects/${encodeURIComponent(projectId)}`;

// Dynamic vendor/chip/template dictionary owned by the existing conversion
// catalog API. The native page never keeps a copy of these records.
export async function loadConversionCatalog(signal: AbortSignal) {
  const value = await request<ConversionCatalog>('/api/v39/deploy/catalog', {signal});
  if (!value || !Array.isArray(value.vendors) || !Array.isArray(value.chips) ||
      !Array.isArray(value.templates)) throw new Error('转换字典响应格式无效');
  return value;
}

// Cached resource facts only: no SDK probe is started by opening the form.
export async function loadConversionResources(signal: AbortSignal) {
  const value = await request<{ok?: boolean; items?: DeployResource[]}>(
    '/api/v39/deploy/resources?detect_missing=false', {signal},
  );
  if (value?.ok !== true || !Array.isArray(value.items))
    throw new Error('转换资源响应格式无效');
  return value.items;
}

export async function loadConversionSources(
  projectId: string, signal: AbortSignal, options: {sourceId: string} | {search: string; offset: number},
) {
  const query = 'sourceId' in options
    ? new URLSearchParams({source_id: options.sourceId})
    : new URLSearchParams({search: options.search, offset: String(options.offset), limit: '30'});
  const value = await request<{ok?: boolean; items?: ConversionSource[]; blocked?: ConversionSource[]; next_offset?: number | null}>(
    `${projectRoot(projectId)}/deploy/source-models?${query}`, {signal},
  );
  if (value?.ok !== true || !Array.isArray(value.items))
    throw new Error('转换源模型响应格式无效');
  return {items: value.items, blocked: Array.isArray(value.blocked) ? value.blocked : [],
    nextOffset: typeof value.next_offset === 'number' ? value.next_offset : null};
}

// Same preview/admission contract the original create dialog resolves.
export async function resolveConversion(
  projectId: string, body: ConversionJobRequest, signal: AbortSignal,
) {
  const value = await request<ConversionContractResult>(
    `${projectRoot(projectId)}/deploy/resolve`,
    {method: 'POST', signal, body: JSON.stringify(body)},
  );
  if (!value || typeof value.ready !== 'boolean' || typeof value.status !== 'string')
    throw new Error('转换合同响应格式无效');
  return value;
}

// Existing conversion task creation owner. Idempotency is the caller's
// request_id; the response is checked against the submitted identity.
export async function createConversionJob(
  projectId: string, body: ConversionJobRequest, signal: AbortSignal,
) {
  const value = await request<{ok?: boolean; job?: ConversionJobDetail}>(
    `${projectRoot(projectId)}/deploy/jobs`,
    {method: 'POST', signal, body: JSON.stringify(body)},
  );
  const job = value?.job;
  if (value?.ok !== true || !job?.id) throw new Error('转换任务创建回执不完整');
  if (job.project_id !== projectId || job.source_id !== body.source_id)
    throw new Error('转换任务回执与当前项目或源模型不一致');
  if (body.request_id && job.request_id !== body.request_id)
    throw new Error('转换任务回执与当前请求 ID 不一致');
  return job;
}

export async function loadConversionJob(
  projectId: string, jobId: string, signal: AbortSignal,
) {
  const job = await request<ConversionJobDetail>(
    `${projectRoot(projectId)}/deploy/jobs/${encodeURIComponent(jobId)}`, {signal},
  );
  if (job?.id !== jobId || (job.project_id && job.project_id !== projectId))
    throw new Error('转换任务响应身份不一致');
  return job;
}

export async function loadConversionNumericHistory(projectId:string,jobId:string,signal:AbortSignal) {
  const value = await request<{ok:boolean;items:ConversionNumericHistoryEntry[]}>(
    `${projectRoot(projectId)}/deploy/jobs/${encodeURIComponent(jobId)}/numeric-validations`,{signal},
  );
  if (value?.ok !== true || !Array.isArray(value.items) || value.items.length > 20 ||
      value.items.some(row=>!row?.id || row.conversion_job_id!==jobId || row.task?.task_id!==row.id ||
        row.task?.project_id!==projectId || row.task?.kind!=='MODEL_CONVERSION'))
    throw new Error('数值验证历史响应身份不一致');
  return value.items;
}

export async function stopConversionJob(projectId: string, jobId: string, signal: AbortSignal) {
  const value = await request<{ok?: boolean}>(
    `${projectRoot(projectId)}/deploy/jobs/${encodeURIComponent(jobId)}/stop`, {method: 'POST', signal},
  );
  if (value?.ok !== true) throw new Error('转换停止请求回执不完整');
}

const numericRoot = (projectId: string, jobId: string) =>
  `${projectRoot(projectId)}/deploy/jobs/${encodeURIComponent(jobId)}/numeric-validations`;

export async function resolveNumericVerificationId(projectId: string, jobId: string, requestId: string) {
  if (!globalThis.crypto?.subtle) return '';
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(`${projectId}:${jobId}:${requestId}`));
  return 'nv_' + Array.from(new Uint8Array(digest).slice(0, 12), byte => byte.toString(16).padStart(2, '0')).join('');
}

function verifyNumericReceipt(
  value: ConversionNumericHistoryEntry & {ok?: boolean}, projectId: string, jobId: string, verificationId: string,
) {
  if (value?.ok !== true || !/^nv_[a-f0-9]{24}$/.test(value.id) || (verificationId && value.id !== verificationId) ||
      value.conversion_job_id !== jobId || value.task?.task_id !== value.id || value.task?.project_id !== projectId ||
      value.task?.kind !== 'MODEL_CONVERSION') throw new Error('数值验证回执身份不一致');
  return value;
}

export async function loadNumericValidation(projectId: string, jobId: string, verificationId: string, signal: AbortSignal) {
  const value = await request<ConversionNumericHistoryEntry & {ok?: boolean}>(
    `${numericRoot(projectId, jobId)}/${encodeURIComponent(verificationId)}`, {signal},
  );
  return verifyNumericReceipt(value, projectId, jobId, verificationId);
}

export async function findNumericValidation(projectId: string, jobId: string, requestId: string, signal: AbortSignal) {
  const value = await request<ConversionNumericHistoryEntry & {ok?: boolean}>(
    `${numericRoot(projectId, jobId)}/by-request/${encodeURIComponent(requestId)}`, {signal},
  );
  return verifyNumericReceipt(value, projectId, jobId, '');
}

export async function createNumericValidation(
  projectId: string, jobId: string, verificationId: string, body: FormData, signal: AbortSignal,
) {
  const value = await request<ConversionNumericHistoryEntry & {ok?: boolean}>(
    numericRoot(projectId, jobId), {method: 'POST', body, signal},
  );
  return verifyNumericReceipt(value, projectId, jobId, verificationId);
}

// Formal application registration binds the request identity to the logged-in
// server actor before any creation POST is allowed to run.
export async function registerConversionRequest(
  projectId: string, body: ConversionJobRequest, signal: AbortSignal,
) {
  const value = await request<{
    ok?: boolean; state?: string; project_id?: string; request_id?: string; request_identity?: string;
  }>(`${projectRoot(projectId)}/deploy/job-requests`, {
    method: 'POST', signal, body: JSON.stringify(body),
  });
  if (value?.ok !== true || !['registered', 'existing'].includes(String(value.state || '')) ||
      value.project_id !== projectId || value.request_id !== body.request_id ||
      !/^[0-9a-f]{64}$/.test(String(value.request_identity || ''))) {
    throw Object.assign(new Error('转换申请登记回执身份不完整'), { code: 'CONVERSION_REGISTER_RESPONSE_INVALID' });
  }
  return value;
}

// Close an unaccepted application through the same formal owner. It never
// creates a job or deletes prepared evidence.
export async function closeConversionRequest(
  projectId: string, requestId: string, body: ConversionJobRequest, signal: AbortSignal,
) {
  const value = await request<{
    ok?: boolean; state?: string; closed?: boolean; idempotent?: boolean;
    found?: boolean; job?: ConversionJobDetail;
  }>(`${projectRoot(projectId)}/deploy/jobs/by-request/${encodeURIComponent(requestId)}/close`, {
    method: 'POST', signal, body: JSON.stringify(body),
  });
  if (value?.ok !== true || !['closed', 'created'].includes(String(value.state || '')) ||
      typeof value.closed !== 'boolean' || (value.state === 'closed' && value.closed !== true) ||
      (value.state === 'created' && (value.closed !== false || !value.job?.id))) {
    throw Object.assign(new Error('转换申请关闭响应身份不完整'), { code: 'CONVERSION_CLOSE_RESPONSE_INVALID' });
  }
  return value;
}

// Read-only recovery of an unconfirmed creation; no new request ID is minted.
export async function findConversionByRequest(
  projectId: string, requestId: string, signal: AbortSignal,
) {
  const value = await request<{
    ok?: boolean; found?: boolean; pending?: boolean; job?: ConversionJobDetail;
  }>(
    `${projectRoot(projectId)}/deploy/jobs/by-request/${encodeURIComponent(requestId)}`,
    {signal, cache: 'no-store'},
  );
  if (value?.ok !== true || typeof value.found !== 'boolean')
    throw new Error('转换请求核验响应格式无效');
  return value;
}

const sophonCheckpoint = (mode: SophonRecoveryMode) => mode === 'onnx' ? 'onnx' : 'bmodel';
const sophonReference = (mode: SophonRecoveryMode) => `sophon_resume_${sophonCheckpoint(mode)}_from`;

export function canRecoverSophon(job: ConversionJobDetail | null, projectId: string, mode: SophonRecoveryMode) {
  return !!job && job.project_id === projectId && job.target === 'sophon' && job.status === 'failed' &&
    !!job.task_id && !!job.source_id && !!job.resource_id && !!job.requested_params &&
    typeof job.source_trace?.sha256 === 'string' && /^[a-f0-9]{64}$/.test(job.source_trace.sha256) &&
    (mode !== 'diagnostic' || job.sophon_diagnostic_available === true) &&
    Array.isArray(job.sophon_resume) && job.sophon_resume.includes(sophonCheckpoint(mode));
}

export type SophonRefusalKind = 'not_accepted' | 'in_progress' | 'conflict' | 'unknown';

/**
 * Classify only the structured refusal signals returned by the existing
 * conversion API. A generic 409 or a network error never proves "not
 * accepted"; the caller must retain the original request identity.
 */
export function classifySophonRefusal(error: unknown): SophonRefusalKind {
  const value = (error && typeof error === 'object' ? error : {}) as {
    httpStatus?: unknown; outcome?: unknown; code?: unknown;
  };
  const status = value.httpStatus;
  if (typeof status !== 'number' || ![400, 409, 413, 422].includes(status) ||
      value.outcome === 'UNKNOWN' || value.outcome === 'PENDING') return 'unknown';
  const code = typeof value.code === 'string' ? value.code.trim() : '';
  if (status === 409 && code === 'CONVERSION_CREATE_IN_PROGRESS') return 'in_progress';
  if (status === 400 || status === 413 || status === 422) return 'not_accepted';
  if (status === 409) {
    // The current backend wraps ordinary HTTPException(409) as CONFLICT. It
    // can mean either an explicit checkpoint refusal or an unclear existing
    // creation record, so only an authoritative read-back may resolve it.
    if (code === 'CONFLICT' || code === 'HTTP_409') return 'conflict';
    // Legacy plain-detail responses had no structured code and are retained
    // as the explicit refusal contract used by older servers/fixtures.
    if (!code) return 'not_accepted';
  }
  return 'unknown';
}

/** Only an explicit non-accepted mutation response can release a recovery intent. */
export function isDefinitiveSophonRefusal(error: unknown) {
  return classifySophonRefusal(error) === 'not_accepted';
}

function stableJson(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(stableJson).join(',')}]`;
  if (value && typeof value === 'object') {
    return `{${Object.keys(value as Record<string, unknown>).sort().map(key =>
      `${JSON.stringify(key)}:${stableJson((value as Record<string, unknown>)[key])}`).join(',')}}`;
  }
  return JSON.stringify(value);
}

/** Exact request parameters the server must echo for this recovery intent. */
export function sophonRecoveryParameters(
  source: ConversionJobDetail,
  intent: Pick<SophonRecoveryIntent, 'mode' | 'jobId' | 'sampleDigests'>,
): Record<string, unknown> {
  if (!source.requested_params || typeof source.requested_params !== 'object' ||
      Array.isArray(source.requested_params)) throw new Error('原任务缺少可核验的请求参数');
  const params: Record<string, unknown> = {...source.requested_params};
  delete params.sophon_resume_bmodel_from;
  delete params.sophon_resume_onnx_from;
  delete params.sophon_diagnostic_sha256;
  if (intent.mode === 'diagnostic') {
    params.sophon_resume_bmodel_from = intent.jobId;
    params.sophon_diagnostic_sha256 = [...intent.sampleDigests];
  } else {
    params[sophonReference(intent.mode)] = intent.jobId;
  }
  return params;
}

function verifySophonReceipt(
  job: ConversionJobDetail | undefined, projectId: string, intent: SophonRecoveryIntent,
  expectedParameters?: Record<string, unknown>,
) {
  if (!job?.id || job.id === intent.jobId || typeof job.task_id !== 'string' || !job.task_id.trim() ||
      job.project_id !== projectId ||
      job.request_id !== intent.requestId || job.target !== 'sophon' || job.source_id !== intent.sourceId ||
      job.resource_id !== intent.resourceId || job.source_trace?.sha256 !== intent.sourceSha256 ||
      job.requested_params?.[sophonReference(intent.mode)] !== intent.jobId ||
      job.requested_params?.[sophonReference(intent.mode === 'onnx' ? 'bmodel' : 'onnx')] != null ||
      JSON.stringify(job.requested_params?.sophon_diagnostic_sha256 ?? []) !== JSON.stringify(intent.sampleDigests) ||
      (expectedParameters && stableJson(job.requested_params) !== stableJson(expectedParameters)))
    throw new Error('Sophon 转换回执与原请求身份不一致');
  return job;
}

export async function submitSophonRecovery(
  projectId: string, source: ConversionJobDetail, intent: SophonRecoveryIntent, files: File[], signal: AbortSignal,
) {
  const expectedParameters = sophonRecoveryParameters(source, intent);
  if (intent.mode === 'diagnostic') {
    const body = new FormData();
    body.set('request_id', intent.requestId);
    body.set('promote_sophon', 'true');
    for (const file of files) body.append('files', file, file.name);
    const value = await request<{ok?: boolean; job?: ConversionJobDetail}>(
      numericRoot(projectId, intent.jobId), {method: 'POST', body, signal},
    );
    return verifySophonReceipt(
      value?.ok === true ? value.job : undefined, projectId, intent, expectedParameters);
  }
  const job = await createConversionJob(projectId, {
    target: 'sophon', source_id: intent.sourceId, resource_id: intent.resourceId,
    request_id: intent.requestId, params: expectedParameters,
  }, signal);
  return verifySophonReceipt(job, projectId, intent, expectedParameters);
}

export async function submitSophonQualityContinuation(
  projectId: string, source: ConversionJobDetail, intent: SophonQualityContinuationIntent, signal: AbortSignal,
) {
  const params = {...(source.requested_params || {})};
  delete params.sophon_resume_bmodel_from;
  delete params.sophon_resume_onnx_from;
  delete params.sophon_diagnostic_sha256;
  params.sophon_resume_onnx_from = intent.originalJobId;
  const payload = {
    source_id: source.source_id,
    target: 'sophon',
    resource_id: source.resource_id,
    request_id: intent.requestId,
    params,
    sophon_quality_confirmation: {
      schema: 'sophon-quality-continuation-v1',
      action: 'continue_compile',
      original_job_id: intent.originalJobId,
      attempt: intent.attempt,
      failure_digest: intent.failureDigest,
      checkpoint_sha256: intent.checkpointSha256,
      acknowledged: true,
    },
  };
  const value = await request<{
    ok?: boolean; job?: ConversionJobDetail; idempotent?: boolean;
    quality_continuation?: {decision_id?: string; action?: string; reused?: boolean};
  }>(`${projectRoot(projectId)}/deploy/jobs`, {
    method: 'POST', signal, body: JSON.stringify(payload),
  });
  const job = value?.job;
  if (value?.ok !== true || !job?.id || job.project_id !== projectId || job.target !== 'sophon' ||
      job.source_id !== source.source_id || !job.task_id ||
      job.requested_params?.sophon_resume_onnx_from !== intent.originalJobId ||
      job.quality_continuation?.decision_id !== intent.decisionId) {
    throw new Error('Sophon 人工确认续转回执与原任务或决策身份不一致');
  }
  return job;
}

export function verifySophonQualityContinuationReceipt(
  job: ConversionJobDetail | undefined, projectId: string, source: ConversionJobDetail,
  intent: SophonQualityContinuationIntent,
) {
  if (!job?.id || job.project_id !== projectId || job.target !== 'sophon' ||
      job.source_id !== source.source_id || !job.task_id ||
      job.requested_params?.sophon_resume_onnx_from !== intent.originalJobId ||
      job.quality_continuation?.decision_id !== intent.decisionId) {
    throw new Error('Sophon 人工确认续转回执与原任务或决策身份不一致');
  }
  return job;
}

export async function findSophonQualityContinuation(
  projectId: string, intent: SophonQualityContinuationIntent, source: ConversionJobDetail, signal: AbortSignal,
) {
  const value = await findConversionByRequest(projectId, intent.requestId, signal);
  if (typeof value.pending !== 'boolean' || (value.found && value.pending))
    throw new Error('Sophon 人工确认续转核验响应格式无效');
  return value.found
    ? {job: verifySophonQualityContinuationReceipt(value.job, projectId, source, intent), pending: false}
    : {job: null, pending: value.pending};
}

export async function findSophonRecovery(
  projectId: string, intent: SophonRecoveryIntent, signal: AbortSignal, source?: ConversionJobDetail | null,
) {
  if (!source) throw new Error('原任务尚未加载，暂时不能核验受理回执');
  const expectedParameters = sophonRecoveryParameters(source, intent);
  const value = await findConversionByRequest(projectId, intent.requestId, signal);
  if (typeof value.pending !== 'boolean' || (value.found && value.pending))
    throw new Error('Sophon 请求核验响应格式无效');
  return value.found
    ? {job: verifySophonReceipt(value.job, projectId, intent, expectedParameters), pending: false}
    : {job: null, pending: value.pending};
}

// Existing plain-text log endpoint through the shared text request owner.
export async function loadConversionLog(
  projectId: string, jobId: string, signal: AbortSignal,
) {
  const text = await requestText(
    `${projectRoot(projectId)}/deploy/jobs/${encodeURIComponent(jobId)}/log`, {signal},
  );
  return text.slice(-160000);
}

export function newConversionRequestId() {
  const uuid = globalThis.crypto?.randomUUID?.().replace(/-/g, '');
  return uuid
    ? `conv_${uuid}`
    : `conv_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 12)}`;
}
