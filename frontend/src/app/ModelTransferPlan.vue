<script setup lang="ts">
/**
 * Model-initialization panel for the Vue training workspace.
 *
 * It is a view over the same server contract the Legacy form uses: the preview
 * endpoint returns the plan the creation request will freeze, and the user's
 * three-state decisions (auto / mapped / new) are written back to the shared
 * training draft. No weight strategy is computed here.
 */
import {computed, ref, watch} from 'vue';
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
}>();
const emit = defineEmits<{
  (event: 'update:strategy', value: string): void;
  (event: 'update:mappings', value: MappingRow[]): void;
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

async function load(model: string, signal: AbortSignal) {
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
        signal,
      });
    if (signal.aborted) return;
    preview.value = response.preview || null;
  } catch (loadError) {
    if (signal.aborted) return;
    preview.value = null;
    error.value = String((loadError as Error)?.message || loadError);
  } finally {
    if (!signal.aborted) loading.value = false;
  }
}
watch(
  () => [props.model, props.algorithmId, props.projectId, JSON.stringify(props.trainLabels || []),
    props.baseVersionId, props.strategy, JSON.stringify(props.mappings || []),
    JSON.stringify(props.advancedLabelConfig || []), props.pretrained],
  (inputs, previous, onCleanup) => {
    preview.value = null;
    error.value = '';
    const model = String(props.model || '').trim();
    loading.value = Boolean(props.projectId && props.algorithmId && model);
    if (previous?.length && (inputs[0]!==previous[0]||inputs[4]!==previous[4]) && props.mappings?.length) {
      sourceChanged.value = true;
      emit('update:mappings', []);
      return;
    }
    if (!loading.value) return;
    const controller = new AbortController();
    const timer = setTimeout(() => { void load(model, controller.signal); }, 280);
    onCleanup(() => {
      clearTimeout(timer);
      controller.abort();
    });
  },
  {immediate: true, deep: false},
);

function decide(row: TransferClassRow, value: string) {
  const rows = (props.mappings || []).filter(item => item.target_code !== row.target_code);
  if (value === 'new') rows.push({mode: 'new', target_code: row.target_code});
  else if (value !== 'auto' && value !== '') {
    rows.push({mode: 'mapped', target_code: row.target_code, source_class_id: Number(value)});
  }
  sourceChanged.value = false;
  emit('update:mappings', rows);
}
function currentDecision(row: TransferClassRow): string {
  if (row.decision === 'new') return 'new';
  if (row.decision === 'manual' && row.source_class_id !== null) return String(row.source_class_id);
  return 'auto';
}

</script>

<template>
  <div class="model-transfer-plan" data-vue-model-transfer-plan>
    <h3>模型初始化</h3>
    <p v-if="!model" class="mtp-hint">请选择来源模型后查看初始化计划。</p>
    <template v-else>
      <div class="mtp-strategy">
        <span>初始化策略</span>
        <el-select aria-label="初始化策略" :model-value="strategy || 'auto'" @change="emit('update:strategy', $event)">
          <el-option v-for="item in STRATEGIES" :key="item.value" :value="item.value" :label="item.label"
                     :disabled="item.value === 'scratch' && hasPreviousVersion"/>
        </el-select>
      </div>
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
          <thead><tr><th scope="col">目标标签</th><th scope="col">来源类别</th></tr></thead>
          <tbody>
            <tr v-for="row in summary && preview ? preview.classes || [] : []" :key="row.target_code">
              <th scope="row">{{row.target_output_name || row.target_code}} <small>#{{row.target_class_id}}</small></th>
              <td>
                <el-select :aria-label="`${row.target_code} 的来源类别`" filterable
                           :model-value="currentDecision(row)" @change="decide(row, $event)">
                  <el-option value="auto" label="自动匹配（推荐）"/>
                  <el-option value="new" label="学习新类别"/>
                  <el-option v-for="source in sourceClasses" :key="source.class_id" :value="String(source.class_id)"
                             :label="`${source.name} · #${source.class_id}`"/>
                </el-select>
                <small v-if="row.decision==='automatic'&&row.source_class_id!==null">
                  {{row.source_name}} · #{{row.source_class_id}}
                </small>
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
.model-transfer-plan { display:flex; flex-direction:column; gap:var(--ui-space-2); padding:var(--ui-space-3); border:1px solid var(--ui-border); border-radius:var(--ui-radius-panel); background:var(--ui-surface); }
.model-transfer-plan h3 { margin:0; font-size:var(--ui-font-body); color:var(--ui-text); }
.mtp-strategy { display:grid; gap:var(--ui-space-1); font-size:var(--ui-font-small); color:var(--ui-text-secondary); }
.mtp-facts { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:6px 12px; margin:0; }
.mtp-facts dt { font-size:var(--ui-font-small); color:var(--ui-text-secondary); }
.mtp-facts dd { margin:0; font-size:var(--ui-font-small); font-weight:600; color:var(--ui-text); overflow-wrap:anywhere; }
.mtp-table { width:100%; border-collapse:collapse; font-size:12px; }
.mtp-table th, .mtp-table td { padding:var(--ui-space-1); border-bottom:1px solid var(--ui-border); text-align:left; }
.mtp-table th { color:var(--ui-text-secondary); font-weight:600; }
.mtp-table td { width:60%; }
.mtp-table small { display:block; color:var(--ui-text-secondary); overflow-wrap:anywhere; }
.mtp-hint { margin:0; font-size:var(--ui-font-small); color:var(--ui-text-secondary); line-height:var(--ui-leading); }
.mtp-error { color:var(--ui-danger); }
.mtp-warn { color:var(--ui-warning); }
</style>
