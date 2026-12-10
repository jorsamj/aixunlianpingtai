import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const module = readFileSync(
  new URL('../../static/modules/mother-model-evaluation.js', import.meta.url), 'utf8');
const app = readFileSync(new URL('../../static/app.js', import.meta.url), 'utf8');
const html = readFileSync(new URL('../../static/index.html', import.meta.url), 'utf8');

test('the quality centre exposes the mother-model evaluation next to advanced evaluation', () => {
  assert.match(app, /MotherModelEvaluationRuntime\.open\(\)/);
  assert.match(app, /高级评测<\/button><button class="btn soft" onclick="MotherModelEvaluationRuntime\.open\(\)">母模型评测/);
  assert.match(html, /mother-model-evaluation\.js/);
  assert.match(html, /mother-model-evaluation\.css/);
});

test('the workspace talks only to the formal project-scoped owner', () => {
  assert.match(module,
    /\/api\/v62\/projects\/\$\{encodeURIComponent\(projectId\)\}\/mother-model-evaluations/);
  assert.match(module, /mother-model-evaluations/);
  assert.doesNotMatch(module, /YOLO\(|torch|ultralytics/);
  // No client-side guess about accuracy or a champion model.
  assert.doesNotMatch(module, /accuracy|mAP\s*[:=]/i);
  assert.match(module, /尚未计算正式指标|没有 GT 的类别显示未计算/);
});

test('the workspace supports create, review, comparison and export', () => {
  for (const hook of ['data-mmeval-files', 'data-mmeval-model', 'data-mmeval-imgsz',
    'data-mmeval-create', 'data-mmeval-review', 'data-mmeval-export',
    'data-mmeval-run', 'data-mmeval-prev', 'data-mmeval-next']) {
    assert.match(module, new RegExp(hook), hook);
  }
  assert.match(module, /detections/);
  assert.match(module, /原图像素坐标/);
  // Bounded refresh: one timer, cleared on close, never an unbounded poll loop.
  assert.match(module, /clearTimeout\(state\.timer\)/);
  assert.match(module, /setTimeout\(/);
});

test('the metrics panel creates a frozen report with an explicit range', () => {
  assert.match(module, /data-mmeval-metrics/);
  assert.match(module, /metric-reports/);
  assert.match(module, /data-mmeval-metric-range/);
  assert.match(module, /共同支持类别/);
  assert.match(module, /完整目标类别/);
  assert.match(module, /低置信度\(0\.001\)全集/);
  assert.match(module, /gt_sample_count|gtCount/);
});

test('the comparison panel renders every selected run, not just the first', () => {
  // The old implementation read only record.runs[0]; the panel must build a row
  // per run from the formal report's individual and comparable metrics.
  assert.doesNotMatch(module, /\(record\.runs \|\| \[\]\)\[0\]/);
  assert.match(module, /individual_metrics/);
  assert.match(module, /comparable_metrics/);
  assert.match(module, /common_sample_count|comparison_sample_count/);
  assert.match(module, /mAP50-95/);
  assert.match(module, /失败率/);
  assert.match(module, /data-mmeval-metric-mode/);
  // The two metric modes are explicitly separated and never mixed in one table.
  assert.match(module, /查看个体指标/);
  assert.match(module, /查看共同样本指标/);
  assert.match(module, /没有共同有效样本/);
  assert.match(module, /尚未完成合法 GT/);
});

test('history reports are read through GET only and never recomputed', () => {
  assert.match(module, /data-mmeval-reports/);
  assert.match(module, /data-mmeval-report-id/);
  assert.match(module, /async function loadReports\(\)/);
  assert.match(module, /async function openReport\(reportId\)/);
  // The history reader must not POST a new report.
  const openReport = module.slice(module.indexOf('async function openReport('));
  const body = openReport.slice(0, openReport.indexOf('\n}'));
  assert.doesNotMatch(body, /method: 'POST'/);
  assert.match(body, /metric-reports\//);
});

test('the viewer pages through every result of a run', () => {
  // The old loader always asked for page 1 of 60, so images after the first page
  // were unreachable. The loader now consumes the real paging contract.
  assert.doesNotMatch(module, /samples\?page=1&page_size=60/);
  assert.match(module, /samples\?page=\$\{page\}&page_size=\$\{size\}/);
  assert.match(module, /body\.has_next|state\.hasNext/);
  assert.match(module, /body\.has_previous|state\.hasPrevious/);
  assert.match(module, /async function stepSample\(delta\)/);
  // The counter shows the position inside the whole run, not inside the page.
  assert.match(module, /state\.offset \|\| 0\) \+ state\.sampleIndex \+ 1/);
});

test('the viewer filters by the user threshold, not by the metric threshold', () => {
  // The worker stores predictions down to the AP confidence (0.001); showing them all
  // would flood the viewer with false positives.
  assert.match(module, /Number\(box\.confidence \|\| 0\) >= viewing/);
  assert.match(module, /data-mmeval-confidence/);
  assert.match(module, /data-mmeval-iou/);
  // The chosen parameters travel with the create request.
  assert.match(module, /confidence: Number\(state\.confidence\)/);
  assert.match(module, /iou: Number\(state\.iou\)/);
});
