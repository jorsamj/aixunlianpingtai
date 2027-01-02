/**
 * Training-report metric credibility (FP-01.5 / field feedback #20).
 *
 * A near-perfect Val mAP50 is a warning, not a success claim. This pure helper
 * decides whether the report needs a credibility notice and which evidence must
 * be re-checked. It only uses facts the report already carries; it never invents
 * a dataset size, a Test result or a leakage verdict.
 */

/** Normalize a metric that may be stored as 0..1 or 0..100. */
export function metricRatio(value) {
  const number = Number(value);
  if (!Number.isFinite(number) || number < 0) return null;
  return number > 1 ? number / 100 : number;
}

/** Total frozen members across roles, when every role count is trustworthy. */
export function reportSampleTotal(report) {
  const distribution = report && typeof report === 'object' ? report.sample_distribution : null;
  if (!distribution || typeof distribution !== 'object') return 0;
  let total = 0;
  for (const counts of Object.values(distribution)) {
    if (!counts || typeof counts !== 'object') return 0;
    const positive = Number(counts.positive ?? 0);
    const negative = Number(counts.confirmed_negative ?? 0);
    if (!Number.isFinite(positive) || !Number.isFinite(negative)) return 0;
    total += positive + negative;
  }
  return total;
}

/**
 * Return `null` when the report needs no caution, otherwise the facts to show.
 * The threshold is 0.99 (99%); anything lower keeps the ordinary report.
 */
export function trainingMetricCredibility(report) {
  const ratio = metricRatio(report?.val_metrics?.map50);
  if (ratio === null || ratio < 0.99) return null;
  const total = reportSampleTotal(report);
  const notes = [];
  if (total > 0 && total < 100) {
    notes.push(`本次冻结样本仅 ${total} 张，样本量偏小，高 mAP 不能代表现场泛化能力。`);
  }
  const testStatus = String(report?.test_status || '');
  if (!testStatus || testStatus === 'not_generated') {
    notes.push('尚无独立 Test 评测记录，不能用 Val 指标替代正式评测。');
  }
  if (report?.duplicate_review) {
    notes.push('本次选择经过重复内容调整，请核对排除范围是否覆盖了同源素材。');
  }
  notes.push('请核对：Train/Val 是否同源、是否存在重复内容、类别映射是否覆盖全部目标、继承模型是否已见过 Val 素材。');
  return {
    ratio,
    display: `${(ratio * 100).toFixed(2)}%`,
    sampleTotal: total,
    notes,
  };
}
