import {test, expect} from '@playwright/test';

const lightweight = {
  id: 'risk-job-1', target: 'sophon', target_name: '算能 BMODEL', status: 'failed', stage: '转换失败',
  progress: 100, source_name: 'best.pt', resource_name: '本机算能',
  created_at: '2026-12-31T08:00:00Z', started_at: '2026-12-31T08:00:01Z', finished_at: '2026-12-31T08:02:00Z',
  error_code: 'SOPHON_OUTPUT_BINDING_FAILED', error: 'TPU IR 输出归属未确认',
  params: {chip: 'bm1688', precision: 'fp16'}, requested_params: {chip: 'bm1688', precision: 'fp16'},
  source_identity: {source_id: 'version::a::v', sha256: 'a'.repeat(64), algorithm_id: 'a', version_id: 'v'},
  outputs: [],
  sophon_risk_continuation: {
    schema: 'sophon-risk-continuation-v1', job_id: 'risk-job-1', attempt: 2,
    chip: 'bm1688', precision: 'fp16', available: true, status: 'eligible', reasons: [],
    risk: {
      tpu_ir_mapping: 'UNCONFIRMED', candidate_names: ['output0_Concat', 'output0_Concat_f32'],
      not_executed: [{stage: 'TPU IR 输出归档', check: 'final_output_mapping', reason: 'competing_sdk_alias_candidates'}],
      differences: [{stage: 'FP16_SOURCE_ONNX_COMPARISON', sample_id: 'rgb-gradient', output_name: 'output0',
        metric: 'coordinate_max_abs_error', actual: 0.5, reference_threshold: 0.25}],
      unfinished_verifications: ['真实图片诊断与目标板端推理未验证'],
    },
    artifact: null, labels: [], confirmation: null,
  },
};
const artifactUrl = '/api/projects/p/files/models/artifacts/art-risk-1/model_bm1688_fp16.bmodel';
const full = {
  ...lightweight.sophon_risk_continuation,
  artifact: {name: 'model_bm1688_fp16.bmodel', sha256: 'c'.repeat(64), size_bytes: 4096},
  labels: ['car'],
};
const confirmed = {
  ...full, available: false, status: 'send_sent',
  confirmation: {confirmation_id: 'cid-risk-1', confirmed_by: '隔离用户', confirmed_at: '2026-12-31T08:10:00Z'},
  archive: {status: 'archived', manifest_name: 'manifest.json'},
  registration: {status: 'registered', artifact_id: 'art-risk-1', download_url: artifactUrl},
  download: {status: 'available', url: artifactUrl},
  send: {status: 'sent', target: '新畅联', external_weight_id: 'weight-1', external_algo_version_id: 'ev-1'},
};

test('Legacy conversion history previews full evidence, cancels safely and confirms once', async ({page, request}) => {
  const project = await (await request.post('/api/projects', {data: {name: `Sophon risk-${Date.now()}`, labels: []}})).json();
  const pid = project.id;
  let previewCalls = 0, confirmedState = false;
  const confirmBodies = [];
  await page.route(/\/api\/v42\/projects\/[^/]+\/algorithms\/a\/versions\/v\/deployments\?/, route => {
    const items = [{...lightweight, sophon_risk_continuation: confirmedState ? confirmed : lightweight.sophon_risk_continuation}];
    return route.fulfill({json: {
      ok: true, algorithm: {id: 'a', name: '算法 A'},
      version: {id: 'v', version_name: '版本 V1', stored_path: '/isolated/best.pt', model_name: 'best.pt'},
      page: 1, page_size: 20, total: 1, total_pages: 1, complete: true, unreadable_count: 0, items,
    }});
  });
  await page.route(/\/api\/v39\/projects\/[^/]+\/deploy\/jobs\?/, route => route.fulfill({json: {ok: true, items: []}}));
  await page.route(/\/api\/v39\/projects\/[^/]+\/deploy\/jobs\/risk-job-1\/risk-continuation\/preview$/, route => {
    expect(route.request().method()).toBe('GET');
    previewCalls++;
    return route.fulfill({json: confirmedState ? confirmed : full});
  });
  await page.route(/\/api\/v39\/projects\/[^/]+\/deploy\/jobs\/risk-job-1\/risk-continuation$/, route => {
    expect(route.request().method()).toBe('POST');
    confirmBodies.push(route.request().postDataJSON());
    confirmedState = true;
    return route.fulfill({json: confirmed});
  });
  await page.goto('/');
  await expect.poll(() => page.evaluate(() => state.uiReady === true)).toBe(true);
  await page.evaluate(() => window.openVersionConvert428('a', 'v'));
  const history = page.locator('[data-version-conversion-aid="a"]:visible').last();
  await expect(history).toBeVisible();
  const trigger = history.locator('[data-risk-trigger="risk-job-1"]');
  await expect(trigger).toHaveText('确认风险并继续');
  expect(previewCalls).toBe(0);
  await trigger.click();
  const riskDialog = page.locator('[data-sophon-risk-dialog]:visible').last();
  await expect(riskDialog).toBeVisible();
  await expect.poll(() => previewCalls).toBe(1);
  await expect(riskDialog).toContainText('复用原任务同一 attempt 的 BMODEL 与已留存证据');
  await expect(riskDialog).toContainText('自动发送本次登记的单个 BModel 权重到新畅联');
  await riskDialog.getByRole('button', {name: '取消', exact: true}).click();
  await expect(riskDialog).toBeHidden();
  expect(confirmBodies).toHaveLength(0);

  await page.evaluate(() => window.openVersionConvert428('a', 'v'));
  await expect(history).toBeVisible();
  await history.locator('[data-risk-trigger="risk-job-1"]').click();
  await expect.poll(() => previewCalls).toBe(2);
  await expect(riskDialog).toBeVisible();
  await riskDialog.locator('#sophonRiskAck').check();
  await expect(riskDialog.locator('#sophonRiskSubmit')).toBeEnabled();
  await riskDialog.locator('#sophonRiskSubmit').click();
  await expect.poll(() => confirmBodies.length).toBe(1);
  expect(confirmBodies[0]).toMatchObject({
    schema: 'sophon-risk-continuation-v1', action: 'confirm_and_continue', acknowledged: true,
    expected_attempt: 2, artifact_sha256: 'c'.repeat(64),
  });
  await expect(riskDialog).toBeHidden();
  await page.evaluate(() => window.openVersionConvert428('a', 'v'));
  await expect(history).toBeVisible();
  const download = history.locator('[data-risk-download="risk-job-1"]');
  await expect(download).toBeVisible();
  await expect(download).toHaveAttribute('href', artifactUrl);
  await expect(history).toContainText('已发送新畅联');
  expect(confirmBodies).toHaveLength(1);
});
