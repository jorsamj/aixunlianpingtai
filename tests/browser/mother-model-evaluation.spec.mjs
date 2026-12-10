import {test, expect} from '@playwright/test';

// Shared request records: the route stubs fill them and the test asserts
// what the page actually asked for (e.g. history must be read-only).
const gtBodies = [];
const reportPosts = [];
const reportListGets = [];
const reportDetailGets = [];

const PROJECT_NAME = () => `母模型评测验收-${Date.now()}`;

const MODELS = {
  items: [{
    asset_id: 'pt_browser_mother', label: '浏览器母模型 yolo11n', name: 'yolo11n.pt',
    sha256: 'a'.repeat(64), size_bytes: 5_600_000, framework: 'ultralytics',
    task: 'detect', architecture: 'yolo11n', nc: 2, source: 'upload',
    verification_method: 'official_release_sha256',
    names: [{class_id: 0, name: 'person'}, {class_id: 1, name: 'fire'}],
  }],
  limits: {img_sizes: [320, 480, 640, 800, 960, 1280], max_runs: 8,
    defaults: {imgsz: 640, confidence: 0.25, iou: 0.7}},
};

function batchPayload() {
  return {
    ok: true,
    batch: {
      batch_id: 'mmeval_browser', project_id: 'p', name: '浏览器评测', mode: 'review',
      dataset_id: 'ds_browser', categories: ['person', 'fire'], sample_count: 1,
      samples: [{sample_id: 'mmes_browser', filename: 'frame.png', dataset_id: 'ds_browser',
        sha256: 'b'.repeat(64), size_bytes: 100, width: 320, height: 240,
        storage_ref: 'mother-eval-samples/ds_browser/mmes_browser.png'}],
      runs: [{
        run_id: 'mmret_browser', task_id: 'mmret_browser', asset_id: 'pt_browser_mother',
        label: '浏览器母模型 yolo11n', model_sha256: 'a'.repeat(64),
        params: {imgsz: 640, confidence: 0.25, iou: 0.7, device: 'cpu',
          metric_confidence: 0.001},
        status: 'succeeded', plan_digest: 'c'.repeat(64), result_digest: 'd'.repeat(64),
        category_mapping: {mapping: [{category: 'person', source_class_id: 0,
          source_name: 'person', match: 'exact_name'}], unsupported_categories: ['fire']},
        summary: {sample_count: 1, processed_count: 1, failed_count: 0, detection_count: 2,
          total_ms: 812.5, phases_measured: false, metrics: null,
          review: {reviewed: 0, unreviewed: 1, correct: 0, false_positive: 0,
            false_negative: 0, both: 0}},
      }],
      status: 'succeeded', reviews: {}, reviewed_sample_count: 0,
      created_at: '2026-12-09T17:00:00+00:00',
    },
  };
}

const SAMPLE_ROWS = {
  ok: true, run_id: 'mmret_browser', page: 1, page_size: 60, total: 1, has_next: false,
  items: [{
    sample_id: 'mmes_browser', image_sha256: 'b'.repeat(64), width: 320, height: 240,
    asset_id: 'pt_browser_mother', model_sha256: 'a'.repeat(64),
    params: {imgsz: 640, confidence: 0.25, iou: 0.7, device: 'cpu'},
    status: 'succeeded', detection_count: 2, inference_ms: 210.4,
    detections: [
      {class_id: 0, class_name: 'person', confidence: 0.91, xyxy: [12, 20, 160, 220]},
      {class_id: 1, class_name: 'fire', confidence: 0.44, xyxy: [180, 30, 300, 200]},
    ],
    review: null,
  }],
};

async function prepare(page, request) {
  

  const project = await (await request.post('/api/projects', {
    data: {name: PROJECT_NAME(), labels: [{code: 'person', display_name: '人员'}]},
  })).json();
  await page.addInitScript(() => {
    localStorage.setItem('mc_train_ui_state_v34', JSON.stringify({page: '质量中心'}));
  });
  await page.route('**/api/v53/bootstrap/snapshot**', async route => {
    const url = new URL(route.request().url());
    url.searchParams.set('preferred_project_id', project.id);
    await route.fallback({url: String(url)});
  });
  await page.route('**/mother-model-evaluations**', async route => {
    const url = route.request().url();
    const method = route.request().method();
    if (method === 'POST' && /\/datasets\/[^/]+\/samples/.test(url)) {
      await route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({
        ok: true, dataset_id: 'ds_browser', rejected: [],
        accepted: [{sample_id: 'mmes_browser', dataset_id: 'ds_browser',
          filename: 'frame.png', sha256: 'b'.repeat(64), size_bytes: 100,
          width: 320, height: 240,
          storage_ref: 'mother-eval-samples/ds_browser/mmes_browser.png'}],
      })});
      return;
    }
    if (method === 'POST' && /\/reviews$/.test(url)) {
      await route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({
        ok: true, reviewed_sample_count: 1,
        review: {run_id: 'mmret_browser', sample_id: 'mmes_browser', state: 'correct',
          note: '', box_keys: [], revision: 1},
      })});
      return;
    }
    if (method === 'POST' && /\/ground-truth$/.test(url)) {
      gtBodies.push(route.request().postDataJSON?.() || {});
      await route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({
        ok: true, gt_annotated_count: 1,
        ground_truth: {sample_id: 'mmes_browser', state: gtBodies.at(-1).state,
          boxes: gtBodies.at(-1).boxes, revision: 1},
      })});
      return;
    }
    if (method === 'POST' && /\/metric-reports$/.test(url)) {
      reportPosts.push(url);
      const asked = route.request().postDataJSON?.() || {};
      const askedRange = asked.range === 'common' ? 'common' : 'full';
      const runRow = (runId, label, imgsz, map50) => ({
        run: {run_id: runId, label, imgsz},
        policy_version: 'mother_eval_metrics_v1', map50, map50_95: map50,
        evaluated_sample_ids: ['mmes_browser'],
        coverage: {sample_count: 1, evaluated_samples: 1, failed_samples: 0,
          excluded_unannotated: 0, status: '已完成'},
        per_category: {
          person: {gt_count: 1, prediction_count: 1, tp: 1, fp: 0, fn: 0,
            precision: map50, recall: map50, f1: map50, ap50: map50, ap50_95: map50,
            uncomputable: ''},
        },
        totals: {ground_truth_count: 1, prediction_count: 1, tp: 1, fp: 0, fn: 0},
      });
      await route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({
        ok: true,
        report: {
          report_id: 'mmer_browser', created_at: '2026-12-09T17:00:00+00:00',
          created_by: 'browser', gt_sample_count: 1, gt_digest: 'f'.repeat(64),
          report_digest: 'e'.repeat(64), evidence_status: 'formal',
          comparison_sample_count: 1, compared_on_common_set: true,
          scope: {range: askedRange, categories: ['person', 'fire'],
            excluded_categories: askedRange === 'common' ? ['fire'] : []},
          protocol: {working_confidence: 0.25, ap_confidence: 0.001, match_iou: 0.5,
            policy_version: 'mother_eval_metrics_v1'},
          individual_metrics: [
            runRow('mmret_a', '浏览器母模型 A', 640, 0.9),
            runRow('mmret_b', '浏览器母模型 B', 512, 0.8)],
          comparable_metrics: [
            runRow('mmret_a', '浏览器母模型 A', 640, 1),
            runRow('mmret_b', '浏览器母模型 B', 512, 1)],
          predictions: [
            {run_id: 'mmret_a', task_id: 'mmret_a', result_ref: 'attempt-1/result.json',
             execution_attempt: 1, result_digest: 'a'.repeat(64), shards: []},
            {run_id: 'mmret_b', task_id: 'mmret_b', result_ref: 'attempt-1/result.json',
             execution_attempt: 1, result_digest: 'b'.repeat(64), shards: []}],
          runs: [runRow('mmret_a', '浏览器母模型 A', 640, 1),
            runRow('mmret_b', '浏览器母模型 B', 512, 1)],
        },
      })});
      return;
    }
    if (method === 'GET' && /\/metric-reports$/.test(url)) {
      reportListGets.push(url);
      await route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({
        ok: true, items: [{report_id: 'mmer_history', created_at: '2026-12-09T16:00:00+00:00',
          range: 'full', categories: ['person', 'fire'], gt_sample_count: 1,
          common_sample_count: 1, evidence_status: 'formal',
          report_digest: 'd'.repeat(64)}],
      })});
      return;
    }
    if (method === 'GET' && /\/metric-reports\/mmer_history$/.test(url)) {
      reportDetailGets.push(url);
      await route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({
        ok: true,
        report: {report_id: 'mmer_history', created_at: '2026-12-09T16:00:00+00:00',
          gt_sample_count: 1, gt_digest: 'f'.repeat(64), report_digest: 'd'.repeat(64),
          evidence_status: 'formal', comparison_sample_count: 1,
          scope: {range: 'full', categories: ['person', 'fire']},
          individual_metrics: [], comparable_metrics: [], predictions: [],
          runs: [{run: {run_id: 'mmret_a', label: '浏览器母模型 A', imgsz: 640},
            map50: 1, map50_95: 1, coverage: {sample_count: 1, evaluated_samples: 1,
              failed_samples: 0}, per_category: {}}]},
      })});
      return;
    }
    if (method === 'POST') {
      await route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({
        ...batchPayload(),
        tasks: [{task_id: 'mmret_browser', plan_digest: 'c'.repeat(64)}],
      })});
      return;
    }
    if (url.includes('/models')) {
      await route.fulfill({status: 200, contentType: 'application/json',
        body: JSON.stringify({ok: true, ...MODELS})});
      return;
    }
    if (/\/runs\/[^/]+\/metrics/.test(url)) {
      await route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({
        ok: true, run_id: 'mmret_browser',
        metrics: {
          policy_version: 'mother_eval_metrics_v1', categories: ['person', 'fire'],
          per_category: {
            person: {gt_count: 1, prediction_count: 1, tp: 1, fp: 0, fn: 0,
              precision: 1, recall: 1, f1: 1, ap50: 1, ap50_95: 1, uncomputable: ''},
            fire: {gt_count: 0, prediction_count: 0, tp: 0, fp: 0, fn: 0,
              precision: null, recall: null, f1: null, ap50: null, ap50_95: null,
              uncomputable: 'NO_GROUND_TRUTH'},
          },
          totals: {ground_truth_count: 1, prediction_count: 1, tp: 1, fp: 0, fn: 0},
          map50: 1, map50_95: 1,
          coverage: {evaluated_samples: 1, failed_samples: 0, excluded_unannotated: 0},
          protocol: {ap_confidence: 0.001},
        },
      })});
      return;
    }
    if (/\/runs\/[^/]+\/samples/.test(url)) {
      await route.fulfill({status: 200, contentType: 'application/json',
        body: JSON.stringify(SAMPLE_ROWS)});
      return;
    }
    if (/mmeval_browser$/.test(url)) {
      await route.fulfill({status: 200, contentType: 'application/json',
        body: JSON.stringify(batchPayload())});
      return;
    }
    await route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({
      ok: true, items: [batchPayload().batch], next_cursor: '', total: 1})});
  });
  await page.goto('/');
  await expect.poll(() => page.evaluate(() => state.uiReady === true)).toBe(true);
  page.__gtBodies = gtBodies;
  return project;
}

test('mother model evaluation workspace runs the real UI flow', async ({page, request}) => {
  await prepare(page, request);
  await page.evaluate(() => window.MotherModelEvaluationRuntime.open());
  const panel = page.locator('[data-mother-model-evaluation]');
  await expect(panel).toBeVisible();
  await expect(panel).toContainText('母模型评测');
  await expect(panel.locator('.mmeval-table')).toContainText('浏览器评测');

  await panel.locator('[data-mmeval-tab="new"]').click();
  await expect(panel.locator('[data-mmeval-body]')).toContainText('1. 评测素材');
  await expect(panel.locator('[data-mmeval-model]')).toHaveCount(1);
  await panel.locator('[data-mmeval-model]').check();
  await panel.locator('[data-mmeval-files]').setInputFiles({
    name: 'frame.png', mimeType: 'image/png',
    buffer: Buffer.from(
      'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
      'base64'),
  });
  await expect(panel.locator('[data-mmeval-file-count]')).toContainText('已选择 1 张');
  await panel.locator('[data-mmeval-imgsz]').selectOption('800');
  await panel.locator('[data-mmeval-categories]').fill('person, fire');
  await panel.locator('[data-mmeval-create]').click();

  await expect(panel.locator('.mmeval-run-summary')).toContainText('浏览器母模型 yolo11n');
  await expect(panel.locator('.mmeval-run-summary')).toContainText('640px');
  await expect(panel.locator('.mmeval-run-categories')).toContainText('尚未计算正式指标');
  await expect(panel.locator('.mmeval-run-categories')).toContainText('fire');
  await expect(panel.locator('.mmeval-boxes')).toContainText('person');
  await expect(panel.locator('[data-mmeval-canvas]')).toBeVisible();
  await expect(panel.locator('[data-mmeval-export]')).toBeVisible();

  await panel.locator('[data-mmeval-metric-range]').selectOption('common');
  await panel.locator('[data-mmeval-metrics]').click();
  // Every selected model is rendered in the comparison table, not just the first.
  const compare = panel.locator('.mmeval-compare-table');
  await expect(compare).toContainText('浏览器母模型 A');
  await expect(compare).toContainText('浏览器母模型 B');
  await expect(compare).toContainText('512');
  await expect(panel.locator('.mmeval-metrics')).toContainText('正式证据');
  await expect(panel.locator('.mmeval-metrics')).toContainText('共同有效样本 1');
  await expect(panel.locator('.mmeval-metrics')).toContainText('mAP50-95');
  await expect(panel.locator('.mmeval-metrics')).toContainText('共同支持类别');
  // The comparable and individual modes are explicit and never mixed.
  await expect(panel.locator('.mmeval-metric-detail')).toContainText('共同有效样本');
  await panel.locator('[data-mmeval-metric-mode]').click();
  await expect(panel.locator('.mmeval-metric-detail')).toContainText('自身有效样本');
  await panel.locator('[data-mmeval-metric-mode]').click();

  // History is read through GET only: opening a saved report must not recompute.
  const postsBefore = reportPosts.length;
  await panel.locator('[data-mmeval-reports]').first().click();
  await expect(panel.locator('.mmeval-reports')).toContainText('历史指标报告');
  await panel.locator('[data-mmeval-report-id="mmer_history"]').click();
  await expect(panel.locator('.mmeval-metrics')).toContainText('mmer_history');
  expect(reportPosts.length).toBe(postsBefore);
  expect(reportListGets.length).toBeGreaterThan(0);
  expect(reportDetailGets.length).toBeGreaterThan(0);

  await panel.locator('[data-mmeval-review="correct"]').click();
  await expect(panel.locator('[data-mmeval-review="correct"]')).toHaveClass(/primary/);

  // Independent GT: draw a box on the real image, then save it explicitly.
  await panel.locator('[data-mmeval-gt-mode]').click();
  await expect(panel.locator('[data-mmeval-canvas][data-mmeval-gt-canvas]')).toBeVisible();
  const canvas = await panel.locator('[data-mmeval-canvas]').boundingBox();
  await page.mouse.move(canvas.x + 30, canvas.y + 30);
  await page.mouse.down();
  await page.mouse.move(canvas.x + 140, canvas.y + 120, {steps: 6});
  await page.mouse.up();
  await expect(panel).toContainText('已绘制 1 个框');
  await panel.locator('[data-mmeval-gt-save]').click();
  await expect.poll(() => page.__gtBodies.length).toBeGreaterThan(0);
  const gtBody = page.__gtBodies.at(-1);
  expect(gtBody.state).toBe('annotated');
  expect(gtBody.sample_id).toBe('mmes_browser');
  expect(gtBody.boxes).toHaveLength(1);
  expect(gtBody.boxes[0].category).toBe('person');
  const [x1, y1, x2, y2] = gtBody.boxes[0].xyxy;
  expect(x2).toBeGreaterThan(x1);
  expect(y2).toBeGreaterThan(y1);
  expect(x2).toBeLessThanOrEqual(320);
  expect(y2).toBeLessThanOrEqual(240);
  await expect(panel).toContainText('已标注');

  await panel.locator('[data-mmeval-close]').click();
  await expect(panel).toHaveCount(0);
});
