import {fetchAiTaskFailures} from './ai-task-actions';

// Same export projection as the Legacy workbench. The v60 candidate page is
// the only failure owner; this module only collects and serializes its rows.
export const AI_FAILURE_EXPORT_FIELDS = [
  'task_id', 'image_id', 'filename', 'model', 'provider', 'backend_instance_id',
  'request_trace_id', 'request_id', 'http_status', 'error_stage', 'error_code',
  'returned_label', 'allowed_labels', 'configured_queries', 'label_match_status',
  'parser_source', 'zero_box', 'response_summary', 'attempt_count', 'error',
  'retry_suggestion', 'error_history',
] as const;

export type AiFailureExportFormat = 'csv' | 'json';
export type AiFailureExportRow = Record<string, unknown>;

export type AiFailureExportOptions = {
  limit?: number;
  isCurrent?: () => boolean;
  onProgress?: (done: number, total: number) => void;
};

function cancelled() {
  const error = new Error('已取消导出');
  error.name = 'AbortError';
  return error;
}

export async function collectAiTaskFailureRows(
  projectId: string,
  taskId: string,
  signal: AbortSignal,
  options: AiFailureExportOptions = {},
): Promise<AiFailureExportRow[]> {
  const {limit = 100, isCurrent = () => true, onProgress = () => {}} = options;
  if (!Number.isInteger(limit) || limit < 1 || limit > 100)
    throw new Error('失败记录分页数量超出边界');
  const rows: AiFailureExportRow[] = [];
  const seen = new Set<string>();
  let cursor = '0';
  let total: number | null = null;
  let revision: string | null = null;

  for (;;) {
    if (signal.aborted || !isCurrent()) throw cancelled();
    const page = await fetchAiTaskFailures(
      projectId, taskId, signal, cursor, {limit, full: true});
    if (signal.aborted || !isCurrent()) throw cancelled();
    if (page.ok !== undefined && page.ok !== true)
      throw new Error('失败记录分页响应状态异常，已停止导出');
    if (page.project_id != null && page.project_id !== projectId)
      throw new Error('AI任务失败分页项目身份不一致');
    if (page.task_id != null && page.task_id !== taskId)
      throw new Error('AI任务失败分页身份不一致');
    if (page.task_error)
      throw new Error(`任务未生成可导出的失败记录：${page.task_error.message || page.task_error.code || '候选结果不可用'}`);

    const pageTotal = Number(page.total);
    const rawRevision = page.review_revision;
    if (typeof rawRevision !== 'number' || !Number.isSafeInteger(rawRevision) || rawRevision < 0)
      throw new Error('失败记录修订号缺失或异常，无法保证导出快照一致，已停止导出');
    const pageRevision = String(rawRevision);
    if (!Number.isSafeInteger(pageTotal) || pageTotal < 0)
      throw new Error('失败记录总数异常，请稍后重试');
    if (total === null) {
      total = pageTotal;
      revision = pageRevision;
    }
    if (pageTotal !== total || pageRevision !== revision)
      throw new Error('导出过程中任务候选结果发生变化，已停止导出以避免缺漏，请重试');
    if (!Array.isArray(page.items) || page.items.length > limit)
      throw new Error('失败图片分页返回数量异常，已停止导出');

    for (const raw of page.items) {
      const item = raw as unknown as Record<string, unknown>;
      const imageId = String(item.image_id || '');
      if (!imageId || seen.has(imageId) || String(item.status || '') !== 'failed')
        throw new Error('失败图片分页返回异常，已停止导出以避免重复或遗漏');
      if (item.project_id != null && String(item.project_id) !== projectId)
        throw new Error('失败图片项目身份不一致，已停止导出');
      if (item.task_id != null && String(item.task_id) !== taskId)
        throw new Error('失败图片任务身份不一致，已停止导出');
      seen.add(imageId);
      rows.push({...item, task_id: item.task_id || taskId});
    }
    if (rows.length > total) throw new Error('失败记录数量不一致，已停止导出');
    onProgress(rows.length, total);
    if (page.next_cursor == null) break;
    const next = String(page.next_cursor);
    const nextOffset = Number(next);
    if (!page.items.length || !/^\d+$/.test(next)
        || nextOffset !== Number(cursor) + page.items.length || nextOffset > total)
      throw new Error('失败图片分页游标异常，已停止导出');
    cursor = next;
  }
  if (total === null || rows.length !== total)
    throw new Error(`失败图片应有 ${total ?? 0} 张，实际取得 ${rows.length} 张，未生成不完整文件`);
  return rows;
}

function exportValue(value: unknown) {
  if (Array.isArray(value)) {
    return value.every(item => item === null || ['string', 'number', 'boolean'].includes(typeof item))
      ? value.join('、') : JSON.stringify(value);
  }
  if (value && typeof value === 'object') return JSON.stringify(value);
  return value ?? '';
}

function csvQuote(value: unknown) {
  let text = String(value ?? '');
  if (/^[\s]*[=+@\-]/.test(text)) text = "'" + text;
  return '"' + text.replace(/"/g, '""') + '"';
}

export function serializeAiFailureRows(
  rows: readonly AiFailureExportRow[], format: AiFailureExportFormat,
) {
  const projected = rows.map(row => Object.fromEntries(
    AI_FAILURE_EXPORT_FIELDS.map(field => [field, row[field] ?? null])));
  if (format === 'json') return JSON.stringify(projected, null, 2);
  return '\ufeff' + [
    AI_FAILURE_EXPORT_FIELDS.map(csvQuote).join(','),
    ...projected.map(row => AI_FAILURE_EXPORT_FIELDS
      .map(field => csvQuote(exportValue(row[field]))).join(',')),
  ].join('\r\n');
}

export function aiFailureExportFilename(
  taskId: string, format: AiFailureExportFormat, count: number,
) {
  return `annotation-errors-${String(taskId).replace(/[^a-zA-Z0-9_-]/g, '_')}-${count}.${format}`;
}

export function downloadAiFailureExport(
  rows: readonly AiFailureExportRow[], format: AiFailureExportFormat, taskId: string,
) {
  const isCsv = format === 'csv';
  const content = serializeAiFailureRows(rows, format);
  const link = document.createElement('a');
  const url = URL.createObjectURL(new Blob([content], {
    type: isCsv ? 'text/csv;charset=utf-8' : 'application/json',
  }));
  link.href = url;
  link.download = aiFailureExportFilename(taskId, format, rows.length);
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
