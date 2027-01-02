import {request} from '../app/http.ts';
import type {SophonRiskContinuation} from '../types/conversion-job';

// Kept outside conversion-jobs.ts so the conversion-history lazy page and the
// dynamically loaded detail panel do not share a static module between them.
export const SOPHON_RISK_CONTINUATION_SCHEMA = 'sophon-risk-continuation-v1';
export const SOPHON_RISK_CONTINUATION_ACTION = 'confirm_and_continue';

const projectRoot = (projectId: string) =>
  `/api/v39/projects/${encodeURIComponent(projectId)}`;

export async function previewSophonRiskContinuation(
  projectId: string, jobId: string, signal?: AbortSignal,
): Promise<SophonRiskContinuation> {
  const value = await request<SophonRiskContinuation>(
    `${projectRoot(projectId)}/deploy/jobs/${encodeURIComponent(jobId)}/risk-continuation/preview`,
    {signal},
  );
  if (value?.schema !== SOPHON_RISK_CONTINUATION_SCHEMA || value?.job_id !== jobId) {
    throw new Error('算能风险确认完整核验回执身份不一致');
  }
  return value;
}

export async function confirmSophonRiskContinuation(
  projectId: string, jobId: string,
  requestBody: {expected_attempt?: number; artifact_sha256?: string; acknowledged: boolean},
  signal?: AbortSignal,
): Promise<SophonRiskContinuation> {
  const value = await request<SophonRiskContinuation>(
    `${projectRoot(projectId)}/deploy/jobs/${encodeURIComponent(jobId)}/risk-continuation`,
    {
      method: 'POST', signal,
      body: JSON.stringify({
        schema: SOPHON_RISK_CONTINUATION_SCHEMA,
        action: SOPHON_RISK_CONTINUATION_ACTION,
        acknowledged: requestBody.acknowledged === true,
        ...(requestBody.expected_attempt != null ? {expected_attempt: requestBody.expected_attempt} : {}),
        ...(requestBody.artifact_sha256 ? {artifact_sha256: requestBody.artifact_sha256} : {}),
      }),
    },
  );
  if (value?.schema !== SOPHON_RISK_CONTINUATION_SCHEMA || value?.job_id !== jobId) {
    throw new Error('算能风险确认继续回执身份不一致');
  }
  return value;
}
