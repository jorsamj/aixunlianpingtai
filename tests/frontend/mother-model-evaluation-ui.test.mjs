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
  assert.match(module, /修改 GT 后需重新生成报告/);
  assert.match(module, /gt_digest/);
});
