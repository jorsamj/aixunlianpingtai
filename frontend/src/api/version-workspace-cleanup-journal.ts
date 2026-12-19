export interface VersionWorkspaceCleanupIntent {
  version: 1;
  actor_key: string;
  project_id: string;
  algorithm_id: string;
  version_id: string;
  task_id: string;
  attempt: number;
  snapshot_id: string;
  created_at: number;
}

export type VersionWorkspaceCleanupLookup =
  | { state: 'none' }
  | { state: 'pending'; intent: VersionWorkspaceCleanupIntent }
  | { state: 'invalid'; message: string };

function text(value: unknown, max = 256): value is string {
  return typeof value === 'string' && !!value.trim() && value.length <= max;
}

function intentKey(actorKey: string, projectId: string, algorithmId: string, versionId: string) {
  return 'version-workspace-cleanup-v1:' + encodeURIComponent(JSON.stringify([actorKey, projectId, algorithmId, versionId]));
}

function validIntent(value: unknown, actorKey: string, projectId: string, algorithmId: string, versionId: string):
  value is VersionWorkspaceCleanupIntent {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false;
  const row = value as Partial<VersionWorkspaceCleanupIntent> & Record<string, unknown>;
  return row.version === 1 && row.actor_key === actorKey && row.project_id === projectId
    && row.algorithm_id === algorithmId && row.version_id === versionId
    && text(row.task_id) && typeof row.attempt === 'number' && Number.isSafeInteger(row.attempt) && row.attempt >= 0
    && text(row.snapshot_id, 512) && typeof row.created_at === 'number' && Number.isFinite(row.created_at);
}

export function versionWorkspaceCleanupKey(actorKey: string, projectId: string, algorithmId: string, versionId: string) {
  return intentKey(actorKey, projectId, algorithmId, versionId);
}

export function readVersionWorkspaceCleanupIntent(actorKey: string, projectId: string, algorithmId: string, versionId: string):
  VersionWorkspaceCleanupLookup {
  if (!text(actorKey) || !text(projectId) || !text(algorithmId) || !text(versionId)) {
    return { state: 'invalid', message: '无法确认当前账号和版本范围，未恢复清理待核记录，也未发送新的清理请求。' };
  }
  let raw: string | null;
  try { raw = localStorage.getItem(intentKey(actorKey, projectId, algorithmId, versionId)); }
  catch { return { state: 'invalid', message: '浏览器无法读取清理待核记录，未发送新的清理请求。' }; }
  if (!raw) return { state: 'none' };
  let value: unknown;
  try { value = JSON.parse(raw); }
  catch { return { state: 'invalid', message: '清理待核记录损坏，不能重新提交；请保留当前页面并人工核对。' }; }
  if (!validIntent(value, actorKey, projectId, algorithmId, versionId)) {
    return { state: 'invalid', message: '清理待核记录身份不完整或不属于当前账号/版本，不能重新提交。' };
  }
  return { state: 'pending', intent: value };
}

export function saveVersionWorkspaceCleanupIntent(intent: VersionWorkspaceCleanupIntent): void {
  if (!validIntent(intent, intent.actor_key, intent.project_id, intent.algorithm_id, intent.version_id)) {
    throw new Error('清理操作身份不完整，未发送清理请求。');
  }
  const key = intentKey(intent.actor_key, intent.project_id, intent.algorithm_id, intent.version_id);
  let raw: string;
  try { raw = JSON.stringify(intent); } catch { throw new Error('无法保存本次清理操作身份，未发送清理请求。'); }
  try {
    localStorage.setItem(key, raw);
    if (localStorage.getItem(key) !== raw) throw new Error('write not readable');
  } catch {
    throw new Error('无法保存本次清理操作身份，未发送清理请求；当前预检未被提交。');
  }
}

export function sameVersionWorkspaceCleanupIntent(
  left: VersionWorkspaceCleanupIntent, right: VersionWorkspaceCleanupIntent,
) {
  return left.actor_key === right.actor_key && left.project_id === right.project_id
    && left.algorithm_id === right.algorithm_id && left.version_id === right.version_id
    && left.task_id === right.task_id && left.attempt === right.attempt && left.snapshot_id === right.snapshot_id;
}

export function clearVersionWorkspaceCleanupIntent(intent: VersionWorkspaceCleanupIntent): boolean {
  const key = intentKey(intent.actor_key, intent.project_id, intent.algorithm_id, intent.version_id);
  try {
    const raw = localStorage.getItem(key);
    if (raw === null) return true;
    const current = JSON.parse(raw) as unknown;
    if (!validIntent(current, intent.actor_key, intent.project_id, intent.algorithm_id, intent.version_id)
        || !sameVersionWorkspaceCleanupIntent(current, intent)) return false;
    localStorage.removeItem(key);
    return localStorage.getItem(key) === null;
  } catch { return false; }
}

export interface VersionWorkspaceCleanupPreviewIdentity {
  project_id?: unknown;
  algorithm_id?: unknown;
  version_id?: unknown;
  task_id?: unknown;
  attempt?: unknown;
  snapshot_id?: unknown;
  known_result?: { status?: unknown } | null;
  workspace?: { status?: unknown } | null;
}

export function sameVersionWorkspacePreviewIdentity(
  intent: VersionWorkspaceCleanupIntent, preview: VersionWorkspaceCleanupPreviewIdentity,
) {
  return preview.project_id === intent.project_id && preview.algorithm_id === intent.algorithm_id
    && preview.version_id === intent.version_id && preview.task_id === intent.task_id
    && preview.attempt === intent.attempt && preview.snapshot_id === intent.snapshot_id;
}

export function isVersionWorkspaceCleanupTerminal(preview: VersionWorkspaceCleanupPreviewIdentity) {
  return ['deleted', 'already_clean'].includes(String(preview.known_result?.status || preview.workspace?.status || ''));
}
