import {summarizeAiMaterials} from '../api/ai-annotation-create';

interface ExplicitSelection {
  ids: string[];
  revision: number;
}

export function materialSelectionKey(actor: string, project: string) {
  return 'materials.selection:' + JSON.stringify([actor, project]);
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

export function saveMaterialSelection(actor: string, project: string, ids: string[], revision?: number) {
  if (!actor || !project) throw new Error('无法确认素材选择所属账号和项目');
  const key = materialSelectionKey(actor, project);
  if (ids.length && validMaterialRevision(revision)) {
    sessionStorage.removeItem(key + ':filtered');
    sessionStorage.setItem(key, JSON.stringify({ids, revision}));
  } else sessionStorage.removeItem(key);
}

export async function confirmMaterialSelection(project: string, ids: string[], signal: AbortSignal) {
  const result = await summarizeAiMaterials(project, {image_ids: ids, excluded_image_ids: []}, signal);
  if (result.count !== ids.length || !validMaterialRevision(result.repository_revision))
    throw new Error('无法核对当前素材成员和目录修订');
  return result.repository_revision;
}
