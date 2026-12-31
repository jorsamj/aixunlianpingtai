import {resolve} from 'node:path';
import {test, expect, type Page} from '@playwright/test';

async function assets(page: Page) {
  await page.route('**/app/**', route => {
    const name = new URL(route.request().url()).pathname.slice('/app/'.length) || 'index.html';
    return route.fulfill({
      path: resolve('../static/vue-app', name),
      contentType: name.endsWith('.js') ? 'text/javascript' : name.endsWith('.css') ? 'text/css' : 'text/html',
    });
  });
}

const lightweight = {
  id: 'risk-job-1', target: 'sophon', target_name: '算能 BMODEL', status: 'failed', stage: '转换失败',
  progress: 100, task_id: 'task-risk-1', task_status: 'FAILED', durable_status: 'FAILED',
  conversion_status: 'failed', validation_status: 'failed', numeric_status: 'failed', publication_status: 'not_published',
  runtime_verified: false, hardware_verified: false, source_name: 'best.pt', resource_name: '本机算能',
  created_at: '2026-12-31T08:00:00Z', started_at: '2026-12-31T08:00:01Z', finished_at: '2026-12-31T08:02:00Z',
  error_code: 'SOPHON_OUTPUT_BINDING_FAILED',
  error: 'TPU IR 输出归属未确认；独立源 ONNX 对照已执行并记录数值差异',
  params: {chip: 'bm1688', precision: 'fp16'}, requested_params: {chip: 'bm1688', precision: 'fp16'},
  source_identity: {source_id: 'version::a::v', sha256: 'a'.repeat(64), algorithm_id: 'a', version_id: 'v'},
  outputs: [],
  sophon_risk_continuation: {
    schema: 'sophon-risk-continuation-v1', job_id: 'risk-job-1', attempt: 2,
    chip: 'bm1688', precision: 'fp16', available: true, status: 'eligible', reasons: [],
    risk: {
      compiler_output_mapping: 'MISSING', tpu_ir_mapping: 'UNCONFIRMED',
      candidate_names: ['output0_Concat', 'output0_Concat_f32'],
      not_executed: [{stage: 'TPU IR 输出归档', check: 'final_output_mapping', reason: 'competing_sdk_alias_candidates'}],
      differences: [{
        stage: 'FP16_SOURCE_ONNX_COMPARISON', sample_id: 'rgb-gradient', output_name: 'output0',
        metric: 'coordinate_max_abs_error', actual: 0.5, reference_threshold: 0.25, message: 'fixture numeric difference',
      }],
      unfinished_verifications: ['真实图片诊断与目标板端推理未验证'],
    },
    artifact: null, labels: [], confirmation: null,
  },
};

const full = {
  ...lightweight.sophon_risk_continuation,
  artifact: {name: 'model_bm1688_fp16.bmodel', sha256: 'c'.repeat(64), size_bytes: 4096},
  labels: ['car'],
};
const artifactUrl = '/api/projects/p/files/models/artifacts/art-risk-1/model_bm1688_fp16.bmodel';
const confirmed = {
  ...full, available: false, status: 'send_sent',
  confirmation: {confirmation_id: 'cid-risk-1', confirmed_by: '隔离用户', confirmed_at: '2026-12-31T08:10:00Z'},
  archive: {status: 'archived', manifest_name: 'manifest.json'},
  registration: {status: 'registered', artifact_id: 'art-risk-1', download_url: artifactUrl,
    artifact: {artifact_id: 'art-risk-1', file_name: 'model_bm1688_fp16.bmodel', sha256: 'c'.repeat(64), size_bytes: 4096, target: 'sophon', chip_code: 'bm1688'}},
  download: {status: 'available', url: artifactUrl},
  send: {status: 'sent', target: '新畅联', external_weight_id: 'weight-1', external_algo_version_id: 'ev-1'},
};

test('Vue conversion history previews on open, cancels without writes, and confirms once', async ({page}) => {
  await assets(page);
  let previewCalls = 0, historyReads = 0, confirmedState = false;
  const confirmBodies: Record<string, unknown>[] = [];
  const writes: string[] = [];
  page.on('request', request => {
    if (!['GET', 'HEAD'].includes(request.method())) writes.push(`${request.method()} ${new URL(request.url()).pathname}`);
  });
  await page.route('**/api/**', async route => {
    const request = route.request(), url = new URL(request.url()), path = url.pathname;
    if (path === '/api/auth/session') return route.fulfill({json: {authenticated: true, user: {username: '隔离用户'}}});
    if (path === '/api/projects') return route.fulfill({json: [{id: 'p', name: '项目 P'}]});
    if (path === '/api/v42/projects/p/algorithms/a/versions/v/deployments') {
      historyReads++;
      const projection = confirmedState ? confirmed : lightweight.sophon_risk_continuation;
      return route.fulfill({json: {
        ok: true, project_id: 'p', algorithm_id: 'a', version_id: 'v',
        version: {id: 'v', version_name: '版本 V1'}, total: 1, page: 1, page_size: 20,
        complete: true, filter_options: {status: ['failed'], target: ['sophon'], chip: ['bm1688'], precision: ['fp16'], csc: []},
        diagnostics: [], items: [{...lightweight, sophon_risk_continuation: projection}],
      }});
    }
    if (path === '/api/v39/projects/p/deploy/jobs/risk-job-1/risk-continuation/preview') {
      expect(request.method()).toBe('GET');
      previewCalls++;
      return route.fulfill({json: confirmedState ? confirmed : full});
    }
    if (path === '/api/v39/projects/p/deploy/jobs/risk-job-1/risk-continuation') {
      expect(request.method()).toBe('POST');
      confirmBodies.push(request.postDataJSON());
      confirmedState = true;
      return route.fulfill({json: confirmed});
    }
    if (path === '/api/projects/p/files/models/artifacts/art-risk-1/model_bm1688_fp16.bmodel') {
      return route.fulfill({body: 'fake-bmodel'});
    }
    return route.fulfill({status: 404, json: {detail: `unexpected ${path}`}});
  });
  await page.goto('/app/#/projects/p/algorithms/a/versions/v/conversions?algorithm_name=' +
    encodeURIComponent('算法 A') + '&version_name=' + encodeURIComponent('版本 V1'));
  const row = page.getByRole('row').filter({has: page.locator('[data-risk-trigger="risk-job-1"]')});
  await expect(row).toBeVisible();
  const trigger = row.locator('[data-risk-trigger="risk-job-1"]');
  await expect(trigger).toHaveText('确认风险并继续');
  expect(previewCalls).toBe(0);
  expect(writes).toEqual([]);

  await trigger.click();
  const dialog = page.locator('[data-sophon-risk-dialog]');
  await expect(dialog).toBeVisible();
  await expect.poll(() => previewCalls).toBe(1);
  await expect(dialog).toContainText('复用原任务同一 attempt 的 BMODEL 与已留存证据');
  await expect(dialog).toContainText('自动发送本次登记的单个 BModel 权重到新畅联');
  await expect(dialog).toContainText('真实图片诊断与目标板端推理未验证');
  await expect(dialog.locator('[data-risk-ack]')).toBeVisible();
  await dialog.getByRole('button', {name: '取消', exact: true}).click();
  await expect(dialog).toBeHidden();
  expect(confirmBodies).toHaveLength(0);

  await trigger.click();
  await expect.poll(() => previewCalls).toBe(2);
  await dialog.locator('[data-risk-ack]').click();
  await expect(dialog.locator('[data-risk-submit]')).toBeEnabled();
  await dialog.locator('[data-risk-submit]').click();
  await expect.poll(() => confirmBodies.length).toBe(1);
  expect(confirmBodies[0]).toMatchObject({
    schema: 'sophon-risk-continuation-v1', action: 'confirm_and_continue', acknowledged: true,
    expected_attempt: 2, artifact_sha256: 'c'.repeat(64),
  });
  await expect(dialog).toBeHidden();
  await expect.poll(() => historyReads).toBeGreaterThanOrEqual(2);
  const refreshed = page.getByRole('row').filter({has: page.locator('[data-risk-download="risk-job-1"]')});
  await expect(refreshed).toBeVisible();
  await expect(refreshed.locator('[data-risk-download="risk-job-1"]')).toHaveAttribute('href', artifactUrl);
  await expect(refreshed).toContainText('已发送新畅联');
  expect(confirmBodies).toHaveLength(1);
  expect(writes.filter(item => item.includes('/risk-continuation'))).toEqual(['POST /api/v39/projects/p/deploy/jobs/risk-job-1/risk-continuation']);
});
