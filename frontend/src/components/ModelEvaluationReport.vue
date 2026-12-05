<script setup lang="ts">
import {computed, onBeforeUnmount, onMounted, ref} from 'vue';
import {browseError} from '../api/model-browse';
import {
  compareEvaluations, comparabilityReason, independenceLabel, metricText, readEvaluationReport,
  runStatusLabel, type EvaluationComparison, type EvaluationReport,
} from '../api/model-evaluation';
import {useReadScope} from '../composables/useReadScope';
import ReadOnlyFacts from './ReadOnlyFacts.vue';

const props = defineProps<{projectId: string; algorithmId: string; evaluationId: string;
  compareWith?: string}>();
const emit = defineEmits<{close: []}>();

const controller = new AbortController();
onBeforeUnmount(() => controller.abort());
const reads = useReadScope(controller);
const report = ref<EvaluationReport>();
const comparison = ref<EvaluationComparison>();
const tab = ref<'report' | 'compare'>('report');

const evaluation = computed(() => report.value?.evaluation || {});
const metrics = computed(() => evaluation.value.metrics || {});
const perClass = computed(() => evaluation.value.per_class || []);
const samples = computed(() => (evaluation.value.error_samples || []).slice(0, 20));
const noMetric = computed(() => Object.keys(metrics.value).length === 0);

const METRIC_LABELS: Record<string, string> = {
  'metrics/precision(B)': 'Precision', 'metrics/recall(B)': 'Recall',
  'metrics/mAP50(B)': 'mAP50', 'metrics/mAP50-95(B)': 'mAP50-95',
};

function loadReport() {
  return reads.run('report', signal => readEvaluationReport(
    props.projectId, props.algorithmId, props.evaluationId, signal,
  ), value => { report.value = value; });
}

function loadComparison() {
  const ids = [props.evaluationId, props.compareWith].filter((value): value is string => Boolean(value));
  if (ids.length < 2) return Promise.resolve();
  return reads.run('compare', signal => compareEvaluations(
    props.projectId, props.algorithmId, ids, signal,
  ), value => { comparison.value = value; });
}

onMounted(() => {
  if (props.compareWith) tab.value = 'compare';
  void loadReport();
  void loadComparison();
});
</script>

<template>
  <el-drawer :model-value="true" :with-header="false" size="min(880px,100vw)"
    class="evaluation-report" @close="emit('close')">
    <div class="report-shell">
      <header class="report-head">
        <div>
          <p class="eyebrow">独立模型评测</p>
          <h2>{{ evaluation.evaluation_name || '评测报告' }}</h2>
          <p class="hint">按评测身份读取；与训练报告相互独立，不覆盖原训练 Test。</p>
        </div>
        <el-button text aria-label="关闭评测报告" @click="emit('close')">关闭</el-button>
      </header>

      <el-radio-group v-if="compareWith" v-model="tab" size="small">
        <el-radio-button value="report">本评测报告</el-radio-button>
        <el-radio-button value="compare">同基准比较</el-radio-button>
      </el-radio-group>

      <p v-if="reads.errors.report" role="alert" class="error">{{ browseError(new Error(reads.errors.report)) }}</p>
      <el-skeleton v-else-if="reads.busy.report && !report" :rows="5" animated/>

      <template v-if="tab === 'report' && report">
        <section class="report-card">
          <header class="card-head"><h3>评测概况</h3>
            <el-tag :type="runStatusLabel(report.status).tone" effect="plain">{{ runStatusLabel(report.status).text }}</el-tag>
          </header>
          <ReadOnlyFacts :fields="[
            ['评测 ID', report.evaluation_id], ['模型版本', report.version_id],
            ['样本数', evaluation.image_count], ['可信度', independenceLabel(report.historical_independence)],
            ['冻结基准', report.benchmark_scope_id], ['模型摘要', report.model_sha256],
          ]"/>
        </section>

        <section class="report-card">
          <header class="card-head"><h3>主要指标</h3></header>
          <p v-if="noMetric" class="hint">该评测尚未生成指标。</p>
          <dl v-else class="metric-grid">
            <div v-for="(value, key) in metrics" :key="key">
              <dt>{{ METRIC_LABELS[key] || key }}</dt><dd>{{ value }}</dd>
            </div>
          </dl>
          <details v-if="evaluation.protocol" class="diagnostics-details">
            <summary>评测协议与基准</summary>
            <pre class="mono">{{ {protocol: evaluation.protocol, benchmark: evaluation.benchmark_scope} }}</pre>
          </details>
        </section>

        <section class="report-card">
          <header class="card-head"><h3>类别指标</h3><span class="hint">仅显示本次评测已记录的类别</span></header>
          <el-table :data="perClass" size="small" empty-text="没有已记录类别指标">
            <el-table-column label="类别" min-width="120">
              <template #default="{row}">{{ row.label || row.class_id }}</template>
            </el-table-column>
            <el-table-column label="状态" width="130">
              <template #default="{row}">
                <span class="hint">{{ row.evaluation_status === 'no_test_ground_truth' ? '本次无 GT' : '已评测' }}</span>
              </template>
            </el-table-column>
            <el-table-column label="Precision" width="110">
              <template #default="{row}">{{ row.precision ?? '未记录' }}</template>
            </el-table-column>
            <el-table-column label="Recall" width="100">
              <template #default="{row}">{{ row.recall ?? '未记录' }}</template>
            </el-table-column>
            <el-table-column label="mAP50" width="100">
              <template #default="{row}">{{ row.map50 ?? '未记录' }}</template>
            </el-table-column>
            <el-table-column label="GT / 预测" min-width="110">
              <template #default="{row}">{{ row.ground_truth_count ?? 0 }} / {{ row.prediction_count ?? 0 }}</template>
            </el-table-column>
          </el-table>
        </section>

        <section class="report-card">
          <header class="card-head"><h3>误报与漏报样本</h3>
            <span class="hint">框证据来自本次评测冻结结果</span></header>
          <p v-if="!samples.length" class="hint">本次评测没有记录样本级证据。</p>
          <ul v-else class="sample-list">
            <li v-for="(row, index) in samples" :key="row.image_id || index">
              <div class="sample-head">
                <strong>{{ row.image || row.image_id }}</strong>
                <span class="hint">FP {{ row.fp_count ?? 0 }} · FN {{ row.fn_count ?? 0 }}</span>
              </div>
              <details>
                <summary>查看 GT 与预测框</summary>
                <p class="hint">GT：{{ (row.gt_boxes || []).length }} 个 · 预测：{{ (row.pred_boxes || []).length }} 个</p>
                <pre class="mono">{{ {gt: row.gt_boxes, predictions: row.pred_boxes} }}</pre>
              </details>
            </li>
          </ul>
          <p class="hint">原图预览需要按本次评测身份提供的图片证据；当前评测未持久化图片字节。</p>
        </section>
      </template>

      <template v-if="tab === 'compare'">
        <p v-if="reads.errors.compare" role="alert" class="error">{{ browseError(new Error(reads.errors.compare)) }}</p>
        <el-skeleton v-else-if="reads.busy.compare && !comparison" :rows="4" animated/>
        <template v-else-if="comparison">
          <section class="report-card">
            <header class="card-head"><h3>可比性结论</h3>
              <el-tag :type="comparison.strict_rank_eligible ? 'success' : 'warning'" effect="plain">
                {{ comparison.strict_rank_eligible ? '满足严格比较' : '不可直接排名' }}
              </el-tag>
            </header>
            <p v-if="comparison.non_comparable_reasons.length" class="hint">
              不可比原因：{{ comparison.non_comparable_reasons.map(comparabilityReason).join('；') }}
            </p>
            <p v-else class="hint">两项评测共享同一冻结评测集、正式 GT、协议与已核验类别身份。</p>
          </section>

          <section class="report-card">
            <header class="card-head"><h3>版本指标对照</h3></header>
            <el-table :data="comparison.evaluations" size="small">
              <el-table-column label="评测" min-width="170">
                <template #default="{row}">
                  <strong>{{ row.version_id }}</strong><small class="mono">{{ row.evaluation_id }}</small>
                </template>
              </el-table-column>
              <el-table-column label="状态" width="90">
                <template #default="{row}">{{ runStatusLabel(row.status).text }}</template>
              </el-table-column>
              <el-table-column label="mAP50" width="100">
                <template #default="{row}">{{ metricText(row.metrics, 'metrics/mAP50(B)') }}</template>
              </el-table-column>
              <el-table-column label="可信度" min-width="150">
                <template #default="{row}"><span class="hint">{{ independenceLabel(row.historical_independence) }}</span></template>
              </el-table-column>
            </el-table>
            <p v-if="!comparison.strict_rank_eligible" class="hint">
              不满足严格合同，以上仅为描述性对照，不构成最佳版本或提升幅度结论。
            </p>
          </section>
        </template>
      </template>
    </div>
  </el-drawer>
</template>

<style scoped>
.report-shell { display: flex; flex-direction: column; gap: var(--ui-space-3); min-width: 0; }
.report-head { display: flex; justify-content: space-between; align-items: flex-start; gap: var(--ui-space-3); }
.report-head h2 { margin: 2px 0 4px; font-size: var(--ui-font-heading); font-weight: var(--ui-weight-heading); color: var(--ui-text); }
.eyebrow { margin: 0; font-size: var(--ui-font-small); color: var(--ui-text-secondary); letter-spacing: .04em; }
.report-card { border: 1px solid var(--ui-border); border-radius: var(--ui-radius-panel); background: var(--ui-surface); padding: var(--ui-space-3); display: flex; flex-direction: column; gap: var(--ui-space-2); }
.card-head { display: flex; align-items: center; justify-content: space-between; gap: var(--ui-space-2); }
.card-head h3 { margin: 0; font-size: var(--ui-font-body); font-weight: var(--ui-weight-heading); color: var(--ui-text); }
.metric-grid { margin: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: var(--ui-space-2); }
.metric-grid dt { font-size: var(--ui-font-small); color: var(--ui-text-secondary); }
.metric-grid dd { margin: 2px 0 0; font-size: 18px; font-weight: var(--ui-weight-heading); color: var(--ui-text); }
.sample-list { margin: 0; padding: 0; list-style: none; display: flex; flex-direction: column; gap: var(--ui-space-2); }
.sample-head { display: flex; justify-content: space-between; gap: var(--ui-space-2); }
.hint { margin: 0; font-size: var(--ui-font-small); color: var(--ui-text-secondary); }
.error { margin: 0; font-size: 13px; color: var(--ui-danger); }
.mono { display: block; font-family: ui-monospace, monospace; font-size: 11px; color: var(--ui-text-secondary); overflow-wrap: anywhere; }
.diagnostics-details summary { cursor: pointer; font-size: 13px; color: var(--ui-text-secondary); }
</style>
