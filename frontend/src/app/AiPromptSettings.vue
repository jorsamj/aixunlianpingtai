<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { useRoute } from 'vue-router';
import { Refresh } from '@element-plus/icons-vue';
import { renderAiPrompt } from '../api/ai-annotation-create';
import { deletePrompt, readPrompts, savePrompt, type ModelConfig, type PromptConfig, type PromptSettings } from '../api/ai-configuration';
import { useWorkspace } from './main';

const props = defineProps<{ models: ModelConfig[]; prompts: PromptConfig[]; loading: boolean; loadError: string; updated?: string }>();
const emit = defineEmits<{ refresh: []; retry: [] }>();
const route = useRoute(), workspace = useWorkspace();
type PendingPrompt = {
  version: 1;
  kind: 'create' | 'update' | 'delete';
  templateId: string;
  templateName: string;
  draft: PromptSettings | null;
  baselineIds: string[];
  submittedAt: string;
};
const pending = ref<PendingPrompt | null>(null);
const pendingVerified = ref(false);
const observedPrompts = ref<PromptConfig[] | null>(null);
const pendingStoragePrefix = 'ai-prompt-pending:v1:';
const open = ref(false);
const id = ref('');
const busy = ref(false);
const error = ref('');
const status = ref('');
const preview = ref('');
const labelsText = ref('');
const draft = ref<PromptSettings>(defaults());
const controller = new AbortController();
let previewEpoch = 0;
function invalidatePreview(){ previewEpoch++; preview.value = ''; }
watch([() => draft.value.prompt, labelsText], () => invalidatePreview());

function defaults(): PromptSettings {
  return {
    name: '', model_config_id: '', framework: 'common', task_type: '目标检测',
    labels: ['fire'], threshold: 0.5, save_format: 'internal', output_schema: 'bbox_json',
    prompt: '请检测图片中的目标，返回JSON：{"objects":[{"label":"fire","confidence":0.9,"bbox":[x1,y1,x2,y2]}]}。只返回JSON，不要解释。',
    remark: '', overwrite: false,
  };
}
function edit(item?: PromptConfig) {
  if (pending.value) return;
  const initial = defaults();
  id.value = item?.id ?? '';
  draft.value = {
    name: item?.name ?? initial.name, model_config_id: item?.model_config_id ?? initial.model_config_id,
    framework: item?.framework ?? initial.framework, task_type: item?.task_type ?? initial.task_type,
    labels: item?.labels ?? initial.labels, threshold: item?.threshold ?? initial.threshold,
    save_format: item?.save_format ?? initial.save_format, output_schema: item?.output_schema ?? initial.output_schema,
    prompt: item?.prompt ?? initial.prompt, remark: item?.remark ?? initial.remark,
    overwrite: item?.overwrite ?? initial.overwrite,
  };
  labelsText.value = draft.value.labels.join(',');
  error.value = '';
  invalidatePreview();
  open.value = true;
}
function labels() {
  return labelsText.value.split(/[,，\n]/).map(value => value.trim()).filter(Boolean);
}
function promptDraftSnapshot(): PromptSettings {
  return { ...draft.value, labels: labels() };
}
function sanitizePromptDraft(value: any): PromptSettings {
  const fallback = defaults();
  const text = (key: keyof PromptSettings, otherwise: string) =>
    typeof value?.[key] === 'string' ? value[key] : otherwise;
  return {
    name: text('name', fallback.name), model_config_id: text('model_config_id', fallback.model_config_id),
    framework: text('framework', fallback.framework), task_type: text('task_type', fallback.task_type),
    labels: Array.isArray(value?.labels) ? value.labels.filter((item: any) => typeof item === 'string') : fallback.labels,
    threshold: typeof value?.threshold === 'number' && Number.isFinite(value.threshold) ? value.threshold : fallback.threshold,
    save_format: text('save_format', fallback.save_format), output_schema: text('output_schema', fallback.output_schema),
    prompt: text('prompt', fallback.prompt), remark: text('remark', fallback.remark),
    overwrite: value?.overwrite === true,
  };
}
function pendingKey() {
  const projectId = String(route.params.projectId || '');
  if (!workspace.actorKey || !projectId) return '';
  return pendingStoragePrefix + JSON.stringify([workspace.actorKey, projectId]);
}
function readPendingPrompt(): PendingPrompt | null {
  const key = pendingKey();
  if (!key) return null;
  try {
    const value = JSON.parse(sessionStorage.getItem(key) || 'null');
    if (!value || value.version !== 1 || !['create', 'update', 'delete'].includes(value.kind) ||
        typeof value.templateId !== 'string' || typeof value.templateName !== 'string' ||
        !Array.isArray(value.baselineIds) || !value.baselineIds.every((id: unknown) => typeof id === 'string') ||
        (value.kind === 'delete' ? value.draft != null : !value.draft || typeof value.draft !== 'object'))
      return null;
    return {
      version: 1, kind: value.kind, templateId: value.templateId, templateName: value.templateName,
      draft: value.kind === 'delete' ? null : sanitizePromptDraft(value.draft),
      baselineIds: [...value.baselineIds], submittedAt: String(value.submittedAt || ''),
    };
  } catch { return null; }
}
function persistPendingPrompt(record: PendingPrompt) {
  const key = pendingKey();
  if (!key) return false;
  try { sessionStorage.setItem(key, JSON.stringify(record)); return true; } catch { return false; }
}
function removePendingPrompt() {
  const key = pendingKey();
  if (!key) return false;
  try { sessionStorage.removeItem(key); return true; } catch { return false; }
}
function isDefinitePromptRejection(failure: unknown) {
  const value = (failure && typeof failure === 'object' ? failure : {}) as { httpStatus?: unknown; outcome?: unknown };
  return typeof value.httpStatus === 'number' && value.httpStatus >= 400 && value.httpStatus < 500 &&
    value.httpStatus !== 408 && value.httpStatus !== 429 && value.outcome !== 'UNKNOWN';
}
function pendingKindLabel() {
  return pending.value?.kind === 'create' ? '新增' : pending.value?.kind === 'update' ? '编辑' : '删除';
}
function pendingVerificationText() {
  const current = pending.value, rows = observedPrompts.value;
  if (!current || !pendingVerified.value || !rows) return '';
  const ids = new Set(rows.map(row => String(row.id)));
  if (current.kind === 'create') {
    const baseline = new Set(current.baselineIds);
    const candidates = rows.filter(row => !baseline.has(String(row.id)));
    return candidates.length
      ? `最新列表回读：提交前未知的新模板 ${candidates.length} 条：${candidates.map(row => `${row.name || '未命名'}（${row.id}）`).join('、')}。这只是列表差异，不能证明上次创建成功，也不会自动认领。`
      : '最新列表回读：未发现提交前未知的新模板。这不能证明上次创建失败或成功。';
  }
  if (current.kind === 'update') {
    const row = rows.find(item => String(item.id) === current.templateId);
    return row
      ? `最新列表回读：模板 ID ${current.templateId} 当前仍在列表（${row.name || '未命名'}）。这不能确认上次编辑是否已落盘。`
      : `最新列表回读：模板 ID ${current.templateId} 当前不在列表。这不能证明上次编辑已成功或失败。`;
  }
  return ids.has(current.templateId)
    ? `最新列表回读：模板 ID ${current.templateId} 当前仍在列表。这不能确认上次删除是否已落盘。`
    : `最新列表回读：模板 ID ${current.templateId} 当前不在列表。这不能证明上次删除成功；请人工核对。`;
}
function restorePendingPrompt() {
  const record = readPendingPrompt();
  pending.value = record;
  pendingVerified.value = false;
  observedPrompts.value = null;
  if (!record) return;
  if (record.kind === 'delete') {
    error.value = '删除结果待核验：已保留原删除意图，尚未自动重复删除；请读取最新列表复核。';
    open.value = false;
    return;
  }
  id.value = record.templateId;
  draft.value = sanitizePromptDraft(record.draft);
  labelsText.value = draft.value.labels.join(',');
  error.value = `保存结果待核验：${record.kind === 'create' ? '新增' : '编辑'}回执未知，已保留原模板草稿，尚未自动重复提交。`;
  open.value = true;
}
async function verifyPendingPrompt() {
  if (!pending.value || busy.value) return;
  busy.value = true;
  try {
    const result = await readPrompts(controller.signal);
    if (!Array.isArray(result?.items)) throw new Error('提示词模板列表响应格式无效');
    observedPrompts.value = result.items;
    pendingVerified.value = true;
    error.value = '读取最新列表完成；尚未核验本次操作结果，请人工核对下方差异。';
  } catch (failure) {
    if (!controller.signal.aborted) {
      pendingVerified.value = false;
      error.value = `读取最新列表复核失败，待核验记录已保留：${failure instanceof Error ? failure.message : String(failure)}`;
    }
  } finally { busy.value = false; }
}
function finishPendingPrompt() {
  const current = pending.value;
  if (!current || !pendingVerified.value || busy.value) return;
  if (!removePendingPrompt()) {
    error.value = '无法清除待核验记录，原操作意图仍保留；请刷新后继续人工核对。';
    return;
  }
  pending.value = null;
  pendingVerified.value = false;
  observedPrompts.value = null;
  error.value = '';
  if (current.kind === 'delete') {
    status.value = '已结束待核验，未确认上次删除成功。';
  } else {
    status.value = current.kind === 'create'
      ? '已结束待核验，未确认上次创建成功；草稿仍保留，可重新保存为一次新的主动操作。'
      : '已结束待核验，未确认上次编辑成功；草稿仍保留，可重新保存为一次新的主动操作。';
  }
  emit('refresh');
}
async function run(action: () => Promise<void>) {
  if (busy.value) return;
  busy.value = true;
  error.value = '';
  status.value = '';
  try {
    await action();
  } catch (failure) {
    if (!controller.signal.aborted) error.value = failure instanceof Error ? failure.message : '操作失败，请重试。';
  } finally {
    busy.value = false;
  }
}
async function save() {
  if (busy.value || pending.value) return;
  if (!draft.value.name.trim() || !draft.value.prompt.trim() || !Number.isFinite(draft.value.threshold) || draft.value.threshold < 0 || draft.value.threshold > 1) {
    error.value = '请填写模板名称、提示词和 0 至 1 之间的置信度阈值。';
    return;
  }
  const creating = !id.value, expectedId = id.value, snapshot = promptDraftSnapshot();
  const baselineIds = props.prompts.map(row => String(row.id));
  busy.value = true;
  error.value = '';
  status.value = '';
  try {
    const saved = await savePrompt(expectedId, snapshot, controller.signal);
    if (!saved?.id || (creating ? baselineIds.includes(String(saved.id)) : String(saved.id) !== expectedId))
      throw Object.assign(new Error('保存响应缺少或错配模板 ID'), { outcome: 'UNKNOWN' });
    open.value = false;
    status.value = '已保存模型标注模板。';
    emit('refresh');
  } catch (failure) {
    if (controller.signal.aborted) return;
    if (isDefinitePromptRejection(failure)) {
      error.value = failure instanceof Error ? failure.message : '保存被服务端明确拒绝。';
    } else {
      const record: PendingPrompt = {
        version: 1, kind: creating ? 'create' : 'update', templateId: expectedId,
        templateName: snapshot.name, draft: snapshot, baselineIds, submittedAt: new Date().toISOString(),
      };
      pending.value = record;
      pendingVerified.value = false;
      observedPrompts.value = null;
      const stored = persistPendingPrompt(record);
      error.value = `保存结果待核验：${failure instanceof Error ? failure.message : String(failure)}。已保留模板草稿，尚未自动重复提交；请读取最新列表人工复核。${stored ? '' : '浏览器未能保存待核验记录，刷新后可能丢失；当前页面仍会阻止重复提交。'}`;
    }
  } finally { busy.value = false; }
}
function remove(item: PromptConfig) {
  if (busy.value || pending.value) return;
  if (!window.confirm(`确认删除模板“${item.name}”？`)) return;
  const baselineIds = props.prompts.map(row => String(row.id));
  busy.value = true;
  error.value = '';
  status.value = '';
  return (async () => {
    try {
    const result = await deletePrompt(item.id, controller.signal);
      if (result?.ok !== true) throw Object.assign(new Error('删除响应未明确成功'), { outcome: 'UNKNOWN' });
    status.value = '已删除模板。';
    emit('refresh');
    } catch (failure) {
      if (controller.signal.aborted) return;
      if (isDefinitePromptRejection(failure)) {
        error.value = failure instanceof Error ? failure.message : '删除被服务端明确拒绝。';
      } else {
        const record: PendingPrompt = {
          version: 1, kind: 'delete', templateId: item.id, templateName: item.name || item.id,
          draft: null, baselineIds, submittedAt: new Date().toISOString(),
        };
        pending.value = record;
        pendingVerified.value = false;
        observedPrompts.value = null;
        const stored = persistPendingPrompt(record);
        error.value = `删除结果待核验：${failure instanceof Error ? failure.message : String(failure)}。已保留原删除意图，尚未自动重复删除；请读取最新列表人工复核。${stored ? '' : '浏览器未能保存待核验记录，刷新后可能丢失；当前页面仍会阻止重复删除。'}`;
      }
    } finally { busy.value = false; }
  })();
}
function renderPreview() {
  const epoch = ++previewEpoch;
  const signature = JSON.stringify([draft.value.prompt, labels()]);
  preview.value = '';
  return run(async () => {
    const result = await renderAiPrompt({
      prompt: draft.value.prompt, labels: labels().map(code => ({ code, display_name_zh: code })),
      image_width: 640, image_height: 480, business_instruction: '',
    }, controller.signal);
    if (epoch !== previewEpoch || signature !== JSON.stringify([draft.value.prompt, labels()])) return;
    preview.value = result.rendered_prompt;
  });
}
onMounted(() => { restorePendingPrompt(); });
watch([() => workspace.actorKey, () => String(route.params.projectId || '')], () => {
  pending.value = null; pendingVerified.value = false; observedPrompts.value = null;
  open.value = false; error.value = ''; status.value = '';
  restorePendingPrompt();
});
onBeforeUnmount(() => controller.abort());
</script>

<template>
  <section class="panel ai-prompt" :aria-busy="loading">
    <header class="section-head">
      <h2>通用提示词模板</h2>
      <el-button :disabled="loading || busy || !!pending" @click="edit()">新增模板</el-button>
    </header>
    <p v-if="loadError" role="alert">{{ loadError }} <el-button :icon="Refresh" :loading="loading" @click="emit('retry')">重试</el-button></p>
    <p v-if="loadError&&prompts.length" class="prompt-load-stale" role="status">当前显示上次成功读取的提示词模板（{{updated||'读取时间未提供'}}）；本次刷新失败，列表可能不是最新。</p>
    <p v-if="!open && error" role="alert">{{ error }}</p>
    <p v-if="status" role="status">{{ status }}</p>
    <section v-if="pending && !open" class="prompt-pending" role="status">
      <strong>{{ pendingKindLabel() }}结果待核验 · {{ pending.templateName || pending.templateId }}</strong>
      <p>尚未核验本次{{ pending.kind === 'create' ? '创建' : pending.kind === 'update' ? '编辑' : '删除' }}结果；已保留原操作意图，不会自动重复提交。</p>
      <p v-if="pendingVerificationText()">{{ pendingVerificationText() }}</p>
      <el-button :loading="busy" @click="verifyPendingPrompt">读取最新列表复核</el-button>
      <el-button :disabled="!pendingVerified || busy" @click="finishPendingPrompt">结束待核验</el-button>
    </section>
    <el-table v-loading="loading" :data="prompts" empty-text="暂无提示词模板" aria-label="通用提示词模板列表">
      <el-table-column prop="name" label="名称" min-width="150" show-overflow-tooltip />
      <el-table-column label="版本" min-width="118">
        <template #default="{ row }">
          <span v-if="row.version">v{{ row.version }}</span>
          <span v-else>未提供</span>
          <small v-if="row.version_id" class="prompt-version-id" :title="row.version_id">{{ row.version_id.slice(0, 10) }}</small>
        </template>
      </el-table-column>
      <el-table-column prop="framework" label="框架" min-width="100" />
      <el-table-column label="标签" min-width="120" show-overflow-tooltip>
        <template #default="{ row }">{{ row.labels?.join('、') || '—' }}</template>
      </el-table-column>
      <el-table-column prop="save_format" label="保存格式" min-width="98" />
      <el-table-column label="关联模型" min-width="140" show-overflow-tooltip>
        <template #default="{ row }">{{ row.model_config_id ? models.find(model => model.id === row.model_config_id)?.name || row.model_config_id : '不指定' }}</template>
      </el-table-column>
      <el-table-column label="最近更新" min-width="150" show-overflow-tooltip>
        <template #default="{ row }">{{ row.updated_at || '未提供' }}</template>
      </el-table-column>
      <el-table-column label="操作" width="160" fixed="right">
        <template #default="{ row }">
          <el-button size="small" :disabled="busy || !!pending" @click="edit(row)">编辑</el-button>
          <el-button size="small" :disabled="busy || !!pending" @click="remove(row)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>
    <el-dialog align-center v-model="open" :title="id ? '编辑模型标注模板' : '新增模型标注模板'" width="min(700px, 95vw)" :close-on-click-modal="false" :close-on-press-escape="!busy" :show-close="!busy" destroy-on-close>
      <el-form label-position="top" class="prompt-form" :disabled="busy || !!pending" @submit.prevent="save">
        <el-form-item label="模板名称" required><el-input v-model="draft.name" /></el-form-item>
        <el-form-item label="关联模型">
          <el-select v-model="draft.model_config_id">
            <el-option label="不指定" value="" />
            <el-option v-if="draft.model_config_id && !props.models.some(model => model.id === draft.model_config_id)" :label="draft.model_config_id" :value="draft.model_config_id" />
            <el-option v-for="model in models" :key="model.id" :label="model.name || model.id" :value="model.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="训练框架">
          <el-select v-model="draft.framework">
            <el-option label="通用" value="common" />
            <el-option label="Ultralytics / YOLO" value="ultralytics" />
            <el-option label="飞桨 / PaddleDetection" value="paddle" />
          </el-select>
        </el-form-item>
        <el-form-item label="保存格式">
          <el-select v-model="draft.save_format">
            <el-option label="仅保存平台标注" value="internal" />
            <el-option label="YOLO 训练格式" value="yolo" />
            <el-option label="Paddle / COCO 训练格式" value="paddle" />
          </el-select>
        </el-form-item>
        <el-form-item label="目标标签（逗号分隔）"><el-input v-model="labelsText" /></el-form-item>
        <el-form-item label="置信度阈值"><el-input-number v-model="draft.threshold" :min="0" :max="1" :step="0.05" /></el-form-item>
        <el-form-item label="提示词" class="full" required><el-input v-model="draft.prompt" type="textarea" :rows="7" /></el-form-item>
        <el-form-item label="备注" class="full"><el-input v-model="draft.remark" /></el-form-item>
      </el-form>
      <p v-if="error" role="alert">{{ error }}</p>
      <p v-if="status" role="status">{{ status }}</p>
      <section v-if="pending" class="prompt-pending" role="status">
        <strong>{{ pendingKindLabel() }}结果待核验 · {{ pending.templateName || pending.templateId }}</strong>
        <p>尚未核验本次{{ pending.kind === 'create' ? '创建' : pending.kind === 'update' ? '编辑' : '删除' }}结果；已保留原操作意图，不会自动重复提交。</p>
        <p v-if="pendingVerificationText()">{{ pendingVerificationText() }}</p>
        <el-button :loading="busy" @click="verifyPendingPrompt">读取最新列表复核</el-button>
        <el-button :disabled="!pendingVerified || busy" @click="finishPendingPrompt">结束待核验</el-button>
      </section>
      <section v-if="preview" aria-label="提示词渲染预览">
        <h3>渲染预览 · 640 × 480</h3>
        <pre>{{ preview }}</pre>
      </section>
      <template #footer>
        <el-button :disabled="busy" @click="open = false">取消</el-button>
        <el-button :disabled="busy || !!pending" @click="renderPreview">预览提示词</el-button>
        <el-button type="primary" :loading="busy" :disabled="busy || !!pending" @click="save">保存模板</el-button>
      </template>
    </el-dialog>
  </section>
</template>

<style scoped>
.ai-prompt { padding: 18px; min-width: 0; }
.section-head { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; justify-content: space-between; margin-bottom: 12px; }
.section-head h2 { margin: 0; font-size: 18px; }
.prompt-form { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(240px, 100%), 1fr)); gap: 0 16px; }
.full { grid-column: 1 / -1; }
.ai-prompt pre { white-space: pre-wrap; overflow-wrap: anywhere; max-height: 260px; overflow: auto; }
.prompt-version-id { display: block; color: var(--workspace-muted, #71717a); font-size: 11px; font-variant-numeric: tabular-nums; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.prompt-load-stale { margin: 0 0 10px; color: var(--ui-danger); font-size: 12px; line-height: 1.6; }
</style>
