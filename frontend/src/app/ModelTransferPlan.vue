<script setup lang="ts">
/**
 * Model-initialization panel for the Vue training workspace.
 *
 * It is a view over the same server contract the Legacy form uses: the preview
 * endpoint returns the plan the creation request will freeze, and the user's
 * three-state decisions (auto / mapped / new) are written back to the shared
 * training draft. No weight strategy is computed here.
 */
import {computed, onBeforeUnmount, ref, watch} from 'vue';
import {request} from './http';

type TransferClassRow = {
  target_class_id: number;
  target_code: string;
  target_output_name: string;
  source_class_id: number | null;
  source_name: string | null;
  status: string;
  decision?: string;
};
type TransferPreview = {
  resolved_strategy?: string;
  explanation?: string;
  mapped_class_count?: number;
  new_class_count?: number;
  plan_digest?: string;
  source?: {label?: string; asset_id?: string; base_version_id?: string; nc?: number; kind?: string};
  target?: {nc?: number};
  classes?: TransferClassRow[];
  source_classes?: Array<{class_id: number; name: string}>;
};
type MappingRow = {mode: string; target_code: string; source_class_id?: number};

const props = defineProps<{
  projectId: string;
  algorithmId: string;
  model: string;
  trainLabels: string[];
  baseVersionId?: string;
  strategy?: string;
  advancedLabelConfig?: unknown[];
  pretrained?: boolean;
  mappings?: MappingRow[];
  hasPreviousVersion?: boolean;
  allowModelChoice?: boolean;
}>();
const emit = defineEmits<{
  (event: 'update:strategy', value: string): void;
  (event: 'update:mappings', value: MappingRow[]): void;
  (event: 'update:model', value: string): void;
}>();

const STRATEGY_LABELS: Record<string, string> = {
  full_inherit: '完整继承',
  mapped_transfer: '智能迁移',
  reset_class_outputs: '通用权重迁移',
  scratch: '从零训练',
};
const STRATEGIES = [
  {value: 'auto', label: '智能迁移（推荐）'},
  {value: 'reset_class_outputs', label: '通用权重迁移（不继承类别输出）'},
  {value: 'scratch', label: '从零训练（不加载来源权重）'},
];
const preview = ref<TransferPreview | null>(null);
const loading = ref(false);
const error = ref('');
const sourceChanged = ref(false);
const editing = ref('');
const filter = ref('');
let requestId = 0;
let timer: ReturnType<typeof setTimeout> | null = null;

const summary = computed(() => {
  const value = preview.value;
  if (!value?.resolved_strategy) return null;
  return {
    strategyLabel: STRATEGY_LABELS[value.resolved_strategy] || value.resolved_strategy,
    sourceLabel: value.source?.label || value.source?.asset_id || '当前来源模型',
    sourceNc: Number(value.source?.nc || 0),
    targetNc: Number(value.target?.nc || 0),
    mapped: Number(value.mapped_class_count || 0),
    fresh: Number(value.new_class_count || 0),
    explanation: String(value.explanation || ''),
  };
});
const sourceClasses = computed(() => preview.value?.source_classes || []);
const filteredSources = computed(() => {
  const needle = filter.value.trim().toLowerCase();
  return sourceClasses.value.filter(row => !needle || row.name.toLowerCase().includes(needle));
});

function clearTimer() {
  if (timer) clearTimeout(timer);
  timer = null;
}
async function load() {
  const model = String(props.model || '').trim();
  if (!props.projectId || !props.algorithmId || !model) {
    preview.value = null;
    return;
  }
  const id = ++requestId;
  loading.value = true;
  error.value = '';
  try {
    const body = {
      model,
      train_labels: props.trainLabels || [],
      base_version_id: String(props.baseVersionId || ''),
      transfer_strategy: String(props.strategy || 'auto'),
      advanced_label_config: props.advancedLabelConfig || [],
      pretrained: props.pretrained !== false,
      base_label_mapping: props.mappings || [],
    };
    const endpoint = `/api/v62/projects/${encodeURIComponent(props.projectId)}`
      + `/algorithms/${encodeURIComponent(props.algorithmId)}/transfer-plan`;
    const response = await request<{preview: TransferPreview | null; reason?: string}>(
      endpoint, {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body),
      });
    if (id !== requestId) return;
    const next = response.preview || null;
    const key = `${next?.source?.asset_id || ''}|${next?.source?.base_version_id || ''}|${next?.source?.nc ?? ''}`;
    if (preview.value && key && key !== `${preview.value.source?.asset_id || ''}|${preview.value.source?.base_version_id || ''}|${preview.value.source?.nc ?? ''}`
        && (props.mappings || []).length) {
      sourceChanged.value = true;
      emit('update:mappings', []);
    }
    preview.value = next;
  } catch (loadError) {
    if (id !== requestId) return;
    preview.value = null;
    error.value = String((loadError as Error)?.message || loadError);
  } finally {
    if (id === requestId) loading.value = false;
  }
}
function schedule() {
  clearTimer();
  timer = setTimeout(() => { void load(); }, 280);
}
watch(
  () => [props.model, props.algorithmId, props.projectId, (props.trainLabels || []).join(','),
    props.baseVersionId, props.strategy, JSON.stringify(props.mappings || []),
    JSON.stringify(props.advancedLabelConfig || []), props.pretrained],
  () => { if (preview.value) preview.value = null; schedule(); },
  {immediate: true, deep: false},
);
onBeforeUnmount(() => { clearTimer(); requestId += 1; });

function decide(row: TransferClassRow, value: string) {
  const rows = (props.mappings || []).filter(item => item.target_code !== row.target_code);
  if (value === 'new') rows.push({mode: 'new', target_code: row.target_code});
  else if (value !== 'auto' && value !== '') {
    rows.push({mode: 'mapped', target_code: row.target_code, source_class_id: Number(value)});
  }
  sourceChanged.value = false;
  editing.value = '';
  filter.value = '';
  emit('update:mappings', rows);
}
function currentDecision(row: TransferClassRow): string {
  if (row.decision === 'new') return 'new';
  if (row.status === 'mapped' && row.source_class_id !== null) return String(row.source_class_id);
  return 'auto';
}

type ModelOption = {value: string; label: string; source?: string; status?: string};
const modelOptions = ref<ModelOption[]>([]);
const modelQuery = ref('');
const modelError = ref('');
const filteredModels = computed(() => {
  const needle = modelQuery.value.trim().toLowerCase();
  return modelOptions.value.filter(row => !needle
    || `${row.label} ${row.value}`.toLowerCase().includes(needle));
});
async function loadModelOptions() {
  if (!props.allowModelChoice || !props.projectId || !props.algorithmId) return;
  try {
    const body = await request<{targets?: Array<{base_models?: Array<Record<string, unknown>>}>}>(
      `/api/training_options?project_id=${encodeURIComponent(props.projectId)}`
      + `&algorithm_id=${encodeURIComponent(props.algorithmId)}`);
    const rows: ModelOption[] = [];
    for (const target of body?.targets || []) {
      for (const item of target?.base_models || []) {
        const value = String(item?.value || '').trim();
        if (!value) continue;
        if (item?.trainable === false) continue;
        rows.push({
          value,
          label: String(item?.label || value),
          source: String(item?.source || ''),
          status: String(item?.model_status || ''),
        });
      }
    }
    modelOptions.value = rows;
    modelError.value = rows.length ? '' : '当前没有通过校验的母模型可选';
  } catch (error) {
    modelError.value = `母模型列表读取失败：${String((error as Error)?.message || error)}`;
  }
}
watch(() => [props.projectId, props.algorithmId, props.allowModelChoice], () => {
  void loadModelOptions();
}, {immediate: true});
</script>

<template>
  <div class="model-transfer-plan" data-vue-model-transfer-plan>
    <h3>模型初始化</h3>
    <template v-if="allowModelChoice">
      <div class="mtp-model">
        <span>来源母模型</span>
        <input v-model="modelQuery" type="search" placeholder="搜索母模型名称" data-vue-model-search>
        <select :value="model" data-vue-model-select
                @change="emit('update:model', ($event.target as HTMLSelectElement).value)">
          <option value="" disabled>请选择母模型</option>
          <option v-for="item in filteredModels" :key="item.value" :value="item.value">
            {{item.label}}<template v-if="item.source"> · {{item.source}}</template><template v-if="item.status"> · {{item.status}}</template>
          </option>
        </select>
      </div>
      <p v-if="modelError" class="mtp-hint mtp-warn">{{modelError}}</p>
      <p class="mtp-hint">首次训练需要选择一个通过校验的母模型；已有正式版本的算法沿用版本继承。</p>
    </template>
    <p v-if="!model" class="mtp-hint">请选择来源模型后查看初始化计划。</p>
    <template v-else>
      <label class="mtp-strategy">
        <span>初始化策略</span>
        <select :value="strategy || 'auto'" @change="emit('update:strategy', ($event.target as HTMLSelectElement).value)">
          <option v-for="item in STRATEGIES" :key="item.value" :value="item.value"
                  :disabled="item.value === 'scratch' && hasPreviousVersion">{{item.label}}</option>
        </select>
      </label>
      <p v-if="hasPreviousVersion" class="mtp-hint">已有正式版本时必须沿用版本继承，不能从零训练。</p>
      <p v-if="loading" class="mtp-hint">正在核验初始化计划…</p>
      <p v-else-if="error" class="mtp-hint mtp-error">{{error}}（预览失败不影响已选配置，提交时服务端会再次核验）</p>
      <template v-else-if="summary">
        <dl class="mtp-facts">
          <div><dt>来源模型</dt><dd>{{summary.sourceLabel}} · {{summary.sourceNc}} 类</dd></div>
          <div><dt>本次目标</dt><dd>{{summary.targetNc}} 类 · {{summary.strategyLabel}}</dd></div>
          <div><dt>计划继承</dt><dd>{{summary.mapped}} 类</dd></div>
          <div><dt>计划新初始化</dt><dd>{{summary.fresh}} 类</dd></div>
        </dl>
        <p class="mtp-hint">{{summary.explanation}}</p>
        <p v-if="sourceChanged" class="mtp-hint mtp-warn">来源模型已变化，原类别映射已清除，请重新确认。</p>
        <table class="mtp-table">
          <thead><tr><th>目标标签</th><th>Class ID</th><th>来源类别</th></tr></thead>
          <tbody>
            <tr v-for="row in summary && preview ? preview.classes || [] : []" :key="row.target_code">
              <td>{{row.target_output_name || row.target_code}}</td>
              <td>{{row.target_class_id}}</td>
              <td>
                <select :value="currentDecision(row)"
                        @change="decide(row, ($event.target as HTMLSelectElement).value)">
                  <option value="auto">自动匹配（推荐）</option>
                  <option value="new">学习新类别</option>
                  <option v-for="source in sourceClasses" :key="source.class_id" :value="String(source.class_id)">
                    {{source.name}} · #{{source.class_id}}
                  </option>
                </select>
              </td>
            </tr>
          </tbody>
        </table>
        <p class="mtp-hint">不同名称的映射表示两个类别业务语义相同，仅用于迁移兼容的类别参数。</p>
      </template>
    </template>
  </div>
</template>

<style scoped>
.model-transfer-plan { display:flex; flex-direction:column; gap:8px; padding:12px; border:1px solid var(--workspace-line, #e5eaf2); border-radius:10px; background:#f8fafc; }
.model-transfer-plan h3 { margin:0; font-size:14px; color:#1f2937; }
.mtp-strategy { display:flex; align-items:center; gap:8px; font-size:12px; color:#475569; }
.mtp-strategy select { flex:1 1 auto; min-width:0; padding:6px 8px; border:1px solid #cbd5e1; border-radius:6px; background:#fff; font-size:12px; color:#1f2937; }
.mtp-facts { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:6px 12px; margin:0; }
.mtp-facts dt { font-size:11px; color:#8290a4; }
.mtp-facts dd { margin:0; font-size:12px; font-weight:600; color:#34445e; overflow-wrap:anywhere; }
.mtp-table { width:100%; border-collapse:collapse; font-size:12px; }
.mtp-table th, .mtp-table td { padding:5px 6px; border-bottom:1px solid #eef2f7; text-align:left; }
.mtp-table th { color:#8290a4; font-weight:600; }
.mtp-table select { width:100%; min-width:0; padding:4px 6px; border:1px solid #cbd5e1; border-radius:5px; background:#fff; font-size:12px; }
.mtp-hint { margin:0; font-size:11px; color:#64748b; line-height:1.5; }
.mtp-model { display:flex; flex-direction:column; gap:6px; font-size:12px; color:#475569; }
.mtp-model input, .mtp-model select { width:100%; min-width:0; padding:6px 8px; border:1px solid #cbd5e1; border-radius:6px; background:#fff; font-size:12px; color:#1f2937; }
.mtp-error { color:#b91c1c; }
.mtp-warn { color:#b45309; }
</style>
