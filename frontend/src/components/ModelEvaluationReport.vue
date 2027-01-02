<script setup lang="ts">
import {computed, onBeforeUnmount, onMounted, ref} from 'vue';
import {browseError} from '../api/model-browse';
import {
  compareEvaluations, comparabilityReason, evaluationImageUrl, independenceLabel, metricText,
  readEvaluationReport, runStatusLabel, type EvaluationComparison, type EvaluationReport,
} from '../api/model-evaluation';
import {useReadScope} from '../composables/useReadScope';
import EvaluationSamplePreview from '../app/EvaluationSamplePreview.vue';
import NativeReportCharts from '../app/NativeReportCharts.vue';
import ReadOnlyFacts from './ReadOnlyFacts.vue';

const props = defineProps<{projectId: string; algorithmId: string; evaluationId: string;
  compareWith?: string}>();
const emit = defineEmits<{close: []}>();

const controller = new AbortController();
onBeforeUnmount(() => controller.abort());
const reads = useReadScope(controller);
const report = ref<EvaluationReport>();
const otherReport = ref<EvaluationReport>();
const comparison = ref<EvaluationComparison>();
const tab = ref<'report' | 'compare'>('report');

const evaluation = computed<Record<string, any>>(() => (report.value?.evaluation || {}) as Record<string, any>);
const metrics = computed(() => evaluation.value.metrics || {});
const perClass = computed(() => evaluation.value.per_class || []);
const identity = computed(() => report.value?.class_identity || {});
const protocol = computed<Record<string, any>>(() => (evaluation.value.protocol || {}) as Record<string, any>);

/** Real counted classes only; a class without GT is shown as not evaluated. */
const scoredClasses = computed(() => perClass.value.filter(
  (row: any) => row.evaluation_status !== 'no_test_ground_truth'));
const totals = computed(() => perClass.value.reduce((acc: any, row: any) => ({
  tp: acc.tp + Number(row.true_positive || 0),
  fp: acc.fp + Number(row.false_positive || 0),
  fn: acc.fn + Number(row.false_negative || 0),
}), {tp: 0, fp: 0, fn: 0}));
/** Micro F1 from real counts; never invented from a single number. */
const microF1 = computed(() => {
  const {tp, fp, fn} = totals.value;
  const denominator = 2 * tp + fp + fn;
  return denominator ? (2 * tp) / denominator : null;
});
const f1Text = computed(() => microF1.value === null ? '未计算' : microF1.value.toFixed(4));

const classLabel = (classId: number | null | undefined): string => {
  if (classId === null || classId === undefined) return '背景';
  const row = perClass.value.find((item: any) => Number(item.class_id) === Number(classId));
  return String(row?.label || classId);
};
const classCode = (classId: number | null | undefined): string => {
  const used = (identity.value.used || []) as {class_id: number; code: string}[];
  const found = used.find(row => Number(row.class_id) === Number(classId));
  return found?.code || '';
};

const images = computed(() => evaluation.value.image_count ?? 0);
const gtBoxes = computed(() => evaluation.value.ground_truth_box_count ?? 0);
const predBoxes = computed(() => evaluation.value.prediction_box_count ?? 0);
const retainedSamples = computed(() => (evaluation.value.error_samples || []) as any[]);
const errorSampleTotal = computed(() => Number(evaluation.value.error_sample_count ?? retainedSamples.value.length));
const samplesTruncated = computed(() => errorSampleTotal.value > retainedSamples.value.length);
const independence = computed(() => report.value?.historical_independence
  || String(evaluation.value.historical_independence || ''));
/** Only a Task-authoritative, evidence-verified report is a formal success. */
const reportAuthority = computed(() => (report.value as any)?.report_authority || {});
const formalSuccess = computed(() => reportAuthority.value.authoritative_success === true);
const authorityNotice = computed(() => {
  if (formalSuccess.value) return '';
  const state = String(reportAuthority.value.state || '');
  if (state === 'staged_result') return '结果已由执行者写入，但对应任务尚未成功结束：当前仅供诊断，不作为正式评测结论。';
  if (state === 'task_failed') return '对应任务已失败：报告内容保留为历史证据，但不作为正式评测结论。';
  if (state === 'task_cancelled') return '对应任务已取消：报告内容保留为历史证据，但不作为正式评测结论。';
  if (state === 'task_missing') return '对应任务已不存在：无法确认真实完成，报告不做正式结论。';
  if (state === 'generation_mismatch') return '报告执行代次与任务不一致：结果不作为正式评测结论。';
  if (state === 'evidence_mismatch') return '报告证据与冻结记录不一致：结果不作为正式评测结论。';
  return '该评测尚未取得正式成功权威，结果仅供诊断。';
});
const finishedText = computed(() => report.value?.finished_at || '尚未产出结果');
const statusText = computed(() => runStatusLabel(
  String(report.value?.effective_status || report.value?.status || '')).text);

const issue = ref<'all' | 'fp' | 'fn'>('all');
const classFilter = ref('');
const page = ref(1);
const pageSize = 6;
const expanded = ref('');
const filteredSamples = computed(() => retainedSamples.value.filter((row: any) => {
  if (classFilter.value) {
    const labels = [...(row.fp_labels || []), ...(row.fn_labels || [])].map(String);
    if (!labels.includes(classFilter.value)) return false;
  }
  if (issue.value === 'fp') return Number(row.fp_count || 0) > 0;
  if (issue.value === 'fn') return Number(row.fn_count || 0) > 0;
  return true;
}));
const pageCount = computed(() => Math.max(1, Math.ceil(filteredSamples.value.length / pageSize)));
const pageRows = computed(() => filteredSamples.value.slice((page.value - 1) * pageSize, page.value * pageSize));

function setIssue(value: 'all' | 'fp' | 'fn') {
  issue.value = value;
  page.value = 1;
}

/** Frozen bytes only when the sample carries a real content identity. */
function frozenUrl(row: any): string {
  const digest = String(row?.image_content_sha256 || '');
  const imageId = String(row?.image_id || '');
  if (!/^[0-9a-f]{64}$/i.test(digest) || !imageId) return '';
  return evaluationImageUrl(props.projectId, props.algorithmId, props.evaluationId, imageId);
}

const numberOr = (value: unknown): number | null =>
  typeof value === 'number' && Number.isFinite(value) ? value : null;

/** Frozen boxes are normalized centre form; the preview draws pixel corners. */
function previewSample(row: any): Record<string, unknown> {
  const width = numberOr(row.image_width) || 0;
  const height = numberOr(row.image_height) || 0;
  const toPixels = (rows: any[]) => (rows || []).flatMap((box: any) => {
    const coords = Array.isArray(box?.box) ? box.box : [];
    if (coords.length !== 4 || !width || !height) return [];
    const numbers = coords.map(Number);
    if (!numbers.every(Number.isFinite)) return [];
    // The published evidence may store normalized centre boxes or pixel corners;
    // accept the real payload instead of assuming one representation.
    const normalized = numbers.every((value: number) => Math.abs(value) <= 1.0001);
    const [cx, cy, w, h] = numbers;
    return [{
      ...box,
      label: box.label || classLabel(box.class_id),
      box: normalized
        ? [Math.round((cx - w / 2) * width), Math.round((cy - h / 2) * height),
          Math.round((cx + w / 2) * width), Math.round((cy + h / 2) * height)]
        : [Math.round(cx), Math.round(cy), Math.round(w), Math.round(h)],
    }];
  });
  return {
    ...row,
    filename: row.image || row.image_id,
    width, height,
    gt_boxes: toPixels(row.gt_boxes),
    pred_boxes: toPixels(row.pred_boxes),
  };
}

const hasCurveEvidence = computed(() =>
  evaluation.value.confidence_curve_protocol === 'same_class_confidence_first_iou_0.5_grid_0.05'
  && Array.isArray(evaluation.value.confidence_curves) && evaluation.value.confidence_curves.length > 0);
const hasConfusion = computed(() =>
  evaluation.value.confusion_matrix?.protocol === 'confidence_first_class_agnostic_iou_0.5');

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

function loadOtherReport() {
  if (!props.compareWith) return Promise.resolve();
  return reads.run('other-report', signal => readEvaluationReport(
    props.projectId, props.algorithmId, props.compareWith as string, signal,
  ), value => { otherReport.value = value; });
}

/** Strict comparison is a server decision; the UI never upgrades it. */
const strictlyComparable = computed(() => comparison.value?.strict_rank_eligible === true);

function classTotals(document: EvaluationReport | undefined) {
  const rows = (document?.evaluation?.per_class || []) as any[];
  return rows.reduce((acc: any, row: any) => ({
    tp: acc.tp + Number(row.true_positive || 0),
    fp: acc.fp + Number(row.false_positive || 0),
    fn: acc.fn + Number(row.false_negative || 0),
  }), {tp: 0, fp: 0, fn: 0});
}
const currentTotals = computed(() => classTotals(report.value));
const otherTotals = computed(() => classTotals(otherReport.value));

/** Per-class side-by-side with deltas only where strict comparison is allowed. */
const classComparison = computed(() => {
  const left = (report.value?.evaluation?.per_class || []) as any[];
  const right = (otherReport.value?.evaluation?.per_class || []) as any[];
  return left.map((row: any) => {
    const match = right.find((item: any) => String(item.label) === String(row.label)
      || Number(item.class_id) === Number(row.class_id));
    const delta = (key: string): number | null => {
      const a = Number(row[key]); const b = Number(match?.[key]);
      if (!Number.isFinite(a) || !Number.isFinite(b)) return null;
      return Number((a - b).toFixed(6));
    };
    return {
      label: row.label || row.class_id,
      current: row, other: match || null,
      deltaMap50: delta('map50'), deltaPrecision: delta('precision'), deltaRecall: delta('recall'),
      deltaFp: match ? Number(row.false_positive || 0) - Number(match.false_positive || 0) : null,
      deltaFn: match ? Number(row.false_negative || 0) - Number(match.false_negative || 0) : null,
    };
  });
});

onMounted(() => {
  if (props.compareWith) tab.value = 'compare';
  void loadReport();
  void loadOtherReport();
  void loadComparison();
});
</script>

<template>
  <el-drawer :model-value="true" :with-header="false" size="min(960px,100vw)"
    class="evaluation-report" @close="emit('close')">
    <div class="report-shell">
      <header class="report-head">
        <div>
          <p class="eyebrow">独立模型评测报告</p>
          <h2>{{ report?.evaluation_name || '评测报告' }}</h2>
          <p class="hint">
            {{ report?.algorithm_name || '算法' }} ·
            {{ report?.version_name || report?.version_id || '模型版本' }} ·
            {{ statusText }}
          </p>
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
        <el-alert v-if="authorityNotice" type="warning" :closable="false" show-icon :title="authorityNotice"/>
        <section class="report-card">
          <header class="card-head"><h3>评测概况</h3>
            <el-tag :type="runStatusLabel(String(report.effective_status || report.status)).tone" effect="plain">
              {{ runStatusLabel(String(report.effective_status || report.status)).text }}</el-tag>
          </header>
          <ReadOnlyFacts :fields="[
            ['评测名称', report.evaluation_name || '未命名评测'],
            ['算法', report.algorithm_name || '未记录'],
            ['模型版本', report.version_name || report.version_id],
            ['权重摘要', (report.model_sha256 || '').slice(0, 16) + '…'],
            ['评测类别', (identity.used || []).map((row: any) => row.code).join('、') || '未记录'],
            ['创建时间', report.created_at || '未记录'],
            ['完成时间', finishedText],
            ['素材数量', images],
            ['正式 GT 框', gtBoxes],
            ['预测框', predBoxes],
            ['评测协议', String(protocol.mode || 'blind_image_only_inference_then_hidden_ground_truth_scoring')],
            ['置信度 / IoU', `${protocol.operating_conf ?? '—'} / ${(protocol.iou_thresholds || []).join(', ') || '—'}`],
            ['独立性', independenceLabel(independence)],
          ]"/>
          <p class="hint">
            本报告只读取本次评测冻结的素材与权重，不包含训练结果，也不能替代原训练报告的 Validation / 独立 Test 结论。
            <template v-if="independence !== 'verified_independent'">
              历史使用证据未完全证实，本报告不作为严格排名依据。
            </template>
          </p>
          <details class="diagnostics-details">
            <summary>技术身份</summary>
            <p class="mono">评测 ID {{ report.evaluation_id }}</p>
            <p class="mono">冻结基准 {{ report.benchmark_scope_id }}</p>
            <p class="mono">计划摘要 {{ report.plan_digest }}</p>
            <p class="mono">任务 {{ report.task_id || '未关联' }}</p>
            <p class="mono">类别身份 {{ identity.digest }}</p>
          </details>
        </section>

        <section class="report-card" aria-label="整体指标">
          <header class="card-head"><h3>整体指标</h3>
            <span class="hint">仅显示本次评测真实计算出的数值</span></header>
          <p v-if="!Object.keys(metrics).length" class="hint">本次评测未产出整体指标。</p>
          <dl v-else class="metric-grid">
            <div v-for="key in ['metrics/precision(B)','metrics/recall(B)','metrics/mAP50(B)','metrics/mAP50-95(B)']"
              :key="key">
              <dt>{{ METRIC_LABELS[key] }}</dt>
              <dd>{{ metrics[key] === undefined ? '未计算' : metricText(metrics, key) }}</dd>
            </div>
            <div><dt>F1（微平均）</dt><dd>{{ f1Text }}</dd></div>
            <div><dt>TP / FP / FN</dt><dd class="counts">{{ totals.tp }} / {{ totals.fp }} / {{ totals.fn }}</dd></div>
          </dl>
          <p class="hint">
            Precision / Recall / mAP 为该评测协议下的宏平均；TP、FP、FN 统计于置信度阈值
            {{ protocol.operating_conf ?? '—' }}、匹配 IoU {{ protocol.matching_iou ?? 0.5 }}。
          </p>
        </section>

        <section class="report-card" aria-label="类别指标">
          <header class="card-head"><h3>类别指标</h3>
            <span class="hint">按模型自身类别映射输出，共 {{ perClass.length }} 类</span></header>
          <el-table :data="perClass" size="small" empty-text="没有已记录的类别指标">
            <el-table-column label="类别" min-width="130">
              <template #default="{row}">
                <strong>{{ row.label || row.class_id }}</strong>
                <small class="mono">{{ classCode(row.class_id) || '—' }}</small>
              </template>
            </el-table-column>
            <el-table-column label="GT" width="70" prop="ground_truth_count" />
            <el-table-column label="TP" width="60" prop="true_positive" />
            <el-table-column label="FP" width="60" prop="false_positive" />
            <el-table-column label="FN" width="60" prop="false_negative" />
            <el-table-column label="Precision" width="100">
              <template #default="{row}">{{ row.precision ?? '未计算' }}</template>
            </el-table-column>
            <el-table-column label="Recall" width="90">
              <template #default="{row}">{{ row.recall ?? '未计算' }}</template>
            </el-table-column>
            <el-table-column label="mAP50" width="90">
              <template #default="{row}">{{ row.map50 ?? '未计算' }}</template>
            </el-table-column>
            <el-table-column label="mAP50-95" width="100">
              <template #default="{row}">{{ row.map50_95 ?? '未计算' }}</template>
            </el-table-column>
            <el-table-column label="证据" min-width="120">
              <template #default="{row}">
                <span class="hint">{{ row.evaluation_status === 'no_test_ground_truth'
                  ? '本次无 GT，未评测' : '已按正式 GT 评测' }}</span>
              </template>
            </el-table-column>
          </el-table>
          <p v-if="scoredClasses.length !== perClass.length" class="hint">
            含 {{ perClass.length - scoredClasses.length }} 个本次没有 GT 的类别：它们的指标为未评测，而不是 0。
          </p>
        </section>

        <section class="report-card" aria-label="曲线与混淆矩阵">
          <header class="card-head"><h3>曲线与混淆矩阵</h3></header>
          <NativeReportCharts v-if="hasCurveEvidence || hasConfusion" :evaluation="evaluation" />
          <p v-else class="hint">
            本次评测未记录置信度阈值采样或混淆矩阵证据，因此不绘制曲线（不会根据单个 Precision 值伪造曲线）。
          </p>
          <p v-if="hasCurveEvidence" class="hint">
            曲线为置信度阈值网格上的真实采样点（{{ evaluation.confidence_curve_protocol }}），不是 AP 积分曲线。
          </p>
        </section>

        <section class="report-card" aria-label="误报漏报样本">
          <header class="card-head"><h3>误报与漏报样本</h3>
            <span class="hint">
              全部错误样本 {{ errorSampleTotal }} 张 · 已保留可查看 {{ retainedSamples.length }} 张
            </span></header>
          <p v-if="samplesTruncated" class="hint">
            样本证据按有界保留策略截断：被截断的 {{ errorSampleTotal - retainedSamples.length }} 张不在本报告中，
            不能把已保留样本当作全部错误样本。
          </p>
          <div class="sample-filters">
            <el-radio-group :model-value="issue" size="small" @change="setIssue">
              <el-radio-button value="all">全部错误样本</el-radio-button>
              <el-radio-button value="fp">仅误报 FP</el-radio-button>
              <el-radio-button value="fn">仅漏检 FN</el-radio-button>
            </el-radio-group>
            <el-select v-model="classFilter" size="small" clearable placeholder="全部类别" aria-label="类别筛选"
              class="class-filter">
              <el-option v-for="label in perClass.map((row: any) => String(row.label || row.class_id))"
                :key="label" :value="label" :label="label"/>
            </el-select>
          </div>
          <p v-if="!retainedSamples.length" class="hint">本次评测没有记录样本级误报/漏报证据。</p>
          <p v-else-if="!pageRows.length" class="hint">当前筛选条件下没有已保留样本。</p>
          <div v-else class="sample-grid">
            <article v-for="row in pageRows" :key="String(row.image_id || row.image)" class="sample">
              <header class="sample-head">
                <strong>{{ row.image || row.image_id }}</strong>
                <span class="hint">FP {{ row.fp_count ?? 0 }} · FN {{ row.fn_count ?? 0 }}</span>
              </header>
              <EvaluationSamplePreview :key="frozenUrl(row)" :src="frozenUrl(row)"
                :sample="previewSample(row)" :expanded="expanded === String(row.image_id)"/>
              <el-button link :disabled="!frozenUrl(row)"
                @click="expanded = expanded === String(row.image_id) ? '' : String(row.image_id)">
                {{ expanded === String(row.image_id) ? '收起原图' : '放大原图并显示 GT / 预测框' }}
              </el-button>
              <p v-if="row.boxes_truncated" class="hint">该样本的框证据已截断，仅显示前 120 个框。</p>
              <p v-if="row.fp_labels?.length" class="hint">误报类别：{{ row.fp_labels.join('、') }}</p>
              <p v-if="row.fn_labels?.length" class="hint">漏检类别：{{ row.fn_labels.join('、') }}</p>
              <p class="mono">内容摘要 {{ (row.image_content_sha256 || '').slice(0, 16) }}…</p>
            </article>
          </div>
          <div v-if="filteredSamples.length > pageSize" class="sample-pages">
            <el-button size="small" :disabled="page === 1" @click="page = Math.max(1, page - 1)">上一页</el-button>
            <span class="hint">第 {{ page }} / {{ pageCount }} 页</span>
            <el-button size="small" :disabled="page >= pageCount" @click="page = Math.min(pageCount, page + 1)">下一页</el-button>
          </div>
          <p class="hint">
            灰色说明：GT 为本次评测冻结的正式标注；预测为本次评测实际推理结果。两者都只属于本次 Evaluation ID。
          </p>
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
            <header class="card-head"><h3>比较对象</h3>
              <span class="hint">按 Evaluation ID 读取，不使用“版本最新评测”</span></header>
            <el-table :data="[report, otherReport].filter(Boolean)" size="small">
              <el-table-column label="评测" min-width="150">
                <template #default="{row}">
                  <strong>{{ row.evaluation_name || '独立评测' }}</strong>
                  <small class="mono">{{ row.evaluation_id }}</small>
                </template>
              </el-table-column>
              <el-table-column label="模型版本" min-width="120">
                <template #default="{row}">{{ row.version_name || row.version_id }}</template>
              </el-table-column>
              <el-table-column label="状态" width="90">
                <template #default="{row}">{{ runStatusLabel(String(row.effective_status || row.status)).text }}</template>
              </el-table-column>
              <el-table-column label="评测基准" min-width="120">
                <template #default="{row}"><span class="mono">{{ (row.benchmark_scope_id || '').slice(0, 12) }}…</span></template>
              </el-table-column>
              <el-table-column label="独立性" min-width="130">
                <template #default="{row}"><span class="hint">{{ independenceLabel(row.historical_independence) }}</span></template>
              </el-table-column>
              <el-table-column label="TP / FP / FN" width="130">
                <template #default="{row}">
                  <template v-if="row.evaluation_id === report?.evaluation_id">
                    {{ currentTotals.tp }} / {{ currentTotals.fp }} / {{ currentTotals.fn }}
                  </template>
                  <template v-else>{{ otherTotals.tp }} / {{ otherTotals.fp }} / {{ otherTotals.fn }}</template>
                </template>
              </el-table-column>
            </el-table>
          </section>

          <section class="report-card">
            <header class="card-head"><h3>类别差异</h3>
              <el-tag :type="strictlyComparable ? 'success' : 'warning'" effect="plain">
                {{ strictlyComparable ? '可计算差异' : '仅描述性对照' }}</el-tag>
            </header>
            <el-table :data="classComparison" size="small" empty-text="没有可对照的类别指标">
              <el-table-column label="类别" min-width="110" prop="label" />
              <el-table-column label="本评测 mAP50" width="120">
                <template #default="{row}">{{ row.current?.map50 ?? '未计算' }}</template>
              </el-table-column>
              <el-table-column label="对照 mAP50" width="120">
                <template #default="{row}">{{ row.other?.map50 ?? '未计算' }}</template>
              </el-table-column>
              <el-table-column label="mAP50 差异" width="110">
                <template #default="{row}">
                  {{ strictlyComparable && row.deltaMap50 !== null ? row.deltaMap50 : '不计算' }}
                </template>
              </el-table-column>
              <el-table-column label="FP 差异" width="90">
                <template #default="{row}">
                  {{ strictlyComparable && row.deltaFp !== null ? row.deltaFp : '不计算' }}
                </template>
              </el-table-column>
              <el-table-column label="FN 差异" width="90">
                <template #default="{row}">
                  {{ strictlyComparable && row.deltaFn !== null ? row.deltaFn : '不计算' }}
                </template>
              </el-table-column>
            </el-table>
            <p v-if="!strictlyComparable" class="hint">
              当前两条评测不满足严格比较合同，因此不计算差异、不给出最佳版本或提升幅度结论。
            </p>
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
              <el-table-column label="严格排名资格" min-width="150">
                <template #default="{row}">
                  <span class="hint">{{ row.strict_rank?.strict_rank_eligible ? '满足' : '不满足' }}</span>
                </template>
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
.metric-grid dd.counts { font-size: 15px; }
.sample-filters { display: flex; gap: var(--ui-space-2); flex-wrap: wrap; align-items: center; }
.class-filter { width: 180px; }
.sample-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: var(--ui-space-3); }
.sample { border: 1px solid var(--ui-border); border-radius: var(--ui-radius-panel); padding: var(--ui-space-2); display: flex; flex-direction: column; gap: 4px; min-width: 0; background: var(--ui-surface-muted); }
.sample-head { display: flex; justify-content: space-between; gap: var(--ui-space-2); }
.sample-pages { display: flex; align-items: center; gap: var(--ui-space-2); }
.hint { margin: 0; font-size: var(--ui-font-small); color: var(--ui-text-secondary); }
.error { margin: 0; font-size: 13px; color: var(--ui-danger); }
.mono { display: block; font-family: ui-monospace, monospace; font-size: 11px; color: var(--ui-text-secondary); overflow-wrap: anywhere; margin: 0; }
.diagnostics-details summary { cursor: pointer; font-size: 13px; color: var(--ui-text-secondary); }
</style>
