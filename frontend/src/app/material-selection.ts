import {summarizeAiMaterials} from '../api/ai-annotation-create';

interface ExplicitSelection {
  ids: string[];
  revision: number;
}

export interface PoolTransferSnapshot extends ExplicitSelection {
  id: string;
  actor: string;
  project: string;
}

export function materialSelectionKey(actor: string, project: string) {
  return 'materials.selection:' + JSON.stringify([actor, project]);
}

export function poolTransferKey(actor: string, project: string) {
  return materialSelectionKey(actor, project) + ':pool-transfer';
}

export function validMaterialRevision(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0;
}

export function readMaterialSelection(actor: string, project: string): ExplicitSelection | undefined {
  if (!actor || !project) return;
  const value = JSON.parse(sessionStorage.getItem(materialSelectionKey(actor, project)) || 'null');
  if (!validMaterialRevision(value?.revision) || !Array.isArray(value.ids) ||
      !value.ids.length || value.ids.some((id: unknown) => typeof id !== 'string' || !id.trim()) ||
      new Set(value.ids).size !== value.ids.length) return;
  return value;
}

// Keep one explicit editor queue per actor/project per browser tab. Replacing
// it invalidates old routes instead of reinterpreting them as a new selection.
export function startAnnotationQueue(actor: string, project: string): { id: string; ids: string[] } | undefined {
  const selection = readMaterialSelection(actor, project);
  if (!selection) return;
  const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), value => value.toString(16).padStart(2, '0')).join('');
  sessionStorage.setItem(materialSelectionKey(actor, project) + ':annotation', JSON.stringify({id, ...selection}));
  return {id, ids: selection.ids};
}

export function readAnnotationQueue(actor: string, project: string, id: unknown): string[] {
  if (!actor || !project || typeof id !== 'string' || !/^[a-f0-9]{32}$/.test(id)) return [];
  const value = JSON.parse(sessionStorage.getItem(materialSelectionKey(actor, project) + ':annotation') || 'null');
  if (value?.id !== id || !validMaterialRevision(value.revision) || !Array.isArray(value.ids) ||
      value.ids.some((item: unknown) => typeof item !== 'string' || !item.trim()) ||
      new Set(value.ids).size !== value.ids.length) return [];
  return value.ids;
}

export function saveMaterialSelection(actor: string, project: string, ids: string[], revision?: number) {
  if (!actor || !project) throw new Error('无法确认素材选择所属账号和项目');
  const key = materialSelectionKey(actor, project);
  if (ids.length && validMaterialRevision(revision)) {
    sessionStorage.removeItem(key + ':filtered');
    sessionStorage.setItem(key, JSON.stringify({ids, revision}));
  } else sessionStorage.removeItem(key);
  // A changed material-library selection supersedes an older explicit pool
  // transfer snapshot; never reinterpret the new selection through an old URL.
  sessionStorage.removeItem(poolTransferKey(actor, project));
}

export function startPoolTransfer(actor: string, project: string, ids: string[], revision: number): PoolTransferSnapshot {
  if (!actor || !project) throw new Error('无法确认公共池转入所属账号和项目');
  if (!validMaterialRevision(revision)) throw new Error('素材库目录修订尚未确认，请刷新后重试。');
  if (!Array.isArray(ids) || !ids.length || ids.length > 200 || ids.some(id => typeof id !== 'string' || !id.trim()) ||
      new Set(ids).size !== ids.length) throw new Error('原批量转入范围无效或超过一次入池 200 张上限。');
  const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), value => value.toString(16).padStart(2, '0')).join('');
  const snapshot: PoolTransferSnapshot = { id, actor, project, ids: [...ids], revision };
  sessionStorage.setItem(poolTransferKey(actor, project), JSON.stringify(snapshot));
  return snapshot;
}

export function readPoolTransfer(actor: string, project: string, id: unknown): PoolTransferSnapshot | undefined {
  if (!actor || !project || typeof id !== 'string' || !/^[a-f0-9]{32}$/.test(id)) return;
  const value = JSON.parse(sessionStorage.getItem(poolTransferKey(actor, project)) || 'null');
  if (!value || value.id !== id || value.actor !== actor || value.project !== project ||
      !validMaterialRevision(value.revision) || !Array.isArray(value.ids) || !value.ids.length ||
      value.ids.length > 200 || value.ids.some((item: unknown) => typeof item !== 'string' || !item.trim()) ||
      new Set(value.ids).size !== value.ids.length) return;
  return value;
}

export function clearPoolTransfer(actor: string, project: string, id?: string): boolean {
  if (!actor || !project) return false;
  const key = poolTransferKey(actor, project);
  if (id !== undefined) {
    const current = JSON.parse(sessionStorage.getItem(key) || 'null');
    if (current?.id !== id) return false;
  }
  sessionStorage.removeItem(key);
  return true;
}

export async function confirmMaterialSelection(project: string, ids: string[], signal: AbortSignal) {
  const result = await summarizeAiMaterials(project, {image_ids: ids, excluded_image_ids: []}, signal);
  if (result.count !== ids.length || !validMaterialRevision(result.repository_revision))
    throw new Error('无法核对当前素材成员和目录修订');
  return result.repository_revision;
}
