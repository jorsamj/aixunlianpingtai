import {test, expect} from '@playwright/test';

const markup = `<div class="train429-create" data-algorithm-id="alg-adv">
  <details id="trainAdvancedLabels429" class="train-advanced-labels">
    <summary><span>高级标签配置</span><small>类别 ID、输出名称与顺序</small></summary>
    <div class="train-advanced-labels-body">
      <div class="train-advanced-label-actions">
        <button type="button" class="btn mini" data-advanced-name="lower">全部小写</button>
        <button type="button" class="btn mini" data-advanced-name="upper">全部大写</button>
        <button type="button" class="btn mini" data-advanced-name="title">首字母大写</button>
        <button type="button" class="btn mini" data-advanced-name="mother" disabled>跟随母模型</button>
        <button type="button" class="btn mini" data-advanced-name="previous" disabled>跟随上一版本</button>
        <button type="button" class="btn mini" data-advanced-name="reset">恢复默认</button>
      </div>
      <div class="train-advanced-label-table-wrap"><table class="train-advanced-label-table"><thead><tr><th>类别 ID</th><th>原始编码</th><th>原始名称</th><th>模型输出名称</th><th>母模型原始类别</th><th>状态</th><th>排序</th></tr></thead><tbody data-advanced-label-rows></tbody></table></div>
      <div class="train-advanced-label-status" data-advanced-label-status></div>
      <div class="train-advanced-label-preview" data-advanced-label-preview></div>
    </div>
  </details>
</div>`;

async function install(page) {
  await page.goto('/');
  await expect.poll(() => page.evaluate(() => Boolean(window.TrainingDraftRuntime && window.renderAdvancedLabels429 && typeof state !== 'undefined' && state.uiReady))).toBe(true);
  await page.evaluate(markup => {
    document.body.insertAdjacentHTML('beforeend', markup);
    state.labels = [
      {code: 'fire', display_name: '明火'},
      {code: 'smoke', display_name: '烟雾'},
    ];
    window.TrainingDraftRuntime.update({
      algorithmId: 'alg-adv', trainingMode: 'full', materialIds: ['a', 'b'],
      newLabelCodes: ['fire', 'smoke'], advancedLabelConfig: [],
      config: {model: 'asset:test-model'},
    });
    window.renderAdvancedLabels429();
  }, markup);
}

test('advanced labels stay collapsed, preview without submitting, and preserve focus while editing', async ({page}, testInfo) => {
  await install(page);
  const details = page.locator('#trainAdvancedLabels429');
  await expect(details).not.toHaveAttribute('open', '');
  expect(await page.evaluate(() => window.TrainingDraftRuntime.current().advancedLabelConfig)).toEqual([]);
  await details.locator('summary').click();
  await expect(details.locator('[data-advanced-label-rows] tr')).toHaveCount(2);
  const output = details.locator('[data-advanced-code="fire"] [data-advanced-output]');
  await output.click();
  await output.pressSequentially('X');
  expect(await page.evaluate(() => document.activeElement?.matches('[data-advanced-output]'))).toBe(true);
  await output.fill('Fire');
  await output.blur();
  await expect(output).toHaveValue('Fire');
  expect(await page.evaluate(() => window.TrainingDraftRuntime.current().advancedLabelConfig)).toEqual([
    {code: 'fire', class_id: 0, output_name: 'Fire'},
    {code: 'smoke', class_id: 1, output_name: 'smoke'},
  ]);
  await details.locator('[data-advanced-code="smoke"] [data-advanced-output]').fill('Smoke');
  await details.locator('[data-advanced-code="smoke"] [data-advanced-output]').blur();
  await details.locator('[data-advanced-name="upper"]').evaluate(button => button.click());
  await expect(details.locator('[data-advanced-code="fire"] [data-advanced-output]')).toHaveValue('FIRE');
  await details.locator('[data-advanced-name="reset"]').click();
  expect(await page.evaluate(() => window.TrainingDraftRuntime.current().advancedLabelConfig)).toEqual([]);
  await expect(details.locator('[data-advanced-code="fire"] [data-advanced-output]')).toHaveValue('fire');
  await details.screenshot({path: testInfo.outputPath('advanced-labels.png')});
});

test('class id and drag ordering share one state and explicit config reaches the request', async ({page}) => {
  await install(page);
  const details = page.locator('#trainAdvancedLabels429');
  await details.locator('summary').click();
  await details.locator('[data-advanced-code="fire"] [data-advanced-class-id]').selectOption('1');
  let config = await page.evaluate(() => window.TrainingDraftRuntime.current().advancedLabelConfig);
  expect(config).toEqual([
    {code: 'smoke', class_id: 0, output_name: 'smoke'},
    {code: 'fire', class_id: 1, output_name: 'fire'},
  ]);
  await details.locator('[data-advanced-code="fire"]').dragTo(details.locator('[data-advanced-code="smoke"]'));
  config = await page.evaluate(() => window.TrainingDraftRuntime.current().advancedLabelConfig);
  expect(config.map(row => [row.code, row.class_id])).toEqual([['fire', 0], ['smoke', 1]]);
  const request = await page.evaluate(async () => {
    const mod = await import('/static/modules/training-draft.js');
    return mod.trainingDraftToRequest(window.TrainingDraftRuntime.current());
  });
  expect(request.advanced_label_config).toEqual(config);
});

test('explicit advanced config restores after reload and a fresh draft remains clean', async ({page}) => {
  await install(page);
  const details = page.locator('#trainAdvancedLabels429');
  await details.locator('summary').click();
  await details.locator('[data-advanced-code="fire"] [data-advanced-output]').fill('Fire');
  await details.locator('[data-advanced-code="fire"] [data-advanced-output]').blur();
  await page.reload();
  await install(page);
  await expect(page.locator('#trainAdvancedLabels429 [data-advanced-code="fire"] [data-advanced-output]')).toHaveValue('Fire');
  expect(await page.evaluate(() => window.TrainingDraftRuntime.current().advancedLabelConfig)).not.toEqual([]);
  await page.evaluate(() => {
    window.TrainingDraftRuntime.update({algorithmId: 'alg-new', newLabelCodes: ['fire', 'smoke'], advancedLabelConfig: []});
    window.renderAdvancedLabels429();
  });
  expect(await page.evaluate(() => window.TrainingDraftRuntime.current().advancedLabelConfig)).toEqual([]);
});


test('inherited labels appear with their formal output names and follow-previous works', async ({page}) => {
  await page.route('**/training-labels/inherited**', route => route.fulfill({json: {
    has_previous_version: true, base_version_id: 'v1', base_version_name: 'V1',
    labels: [
      {code: 'fire', display_name: '明火', class_id: 0, output_name: 'Fire'},
      {code: 'smoke', display_name: '烟雾', class_id: 1, output_name: 'Smoke'},
    ],
  }}));
  await install(page);
  await page.evaluate(() => {
    window.TrainingDraftRuntime.update({
      algorithmId: 'alg-adv', baseVersionId: 'v1', newLabelCodes: ['water'],
      advancedLabelConfig: [], config: {model: 'asset:test-model'},
    });
    state.trainingDraft.baseVersionId = 'v1';
    window.renderAdvancedLabels429();
  });
  const details = page.locator('#trainAdvancedLabels429');
  await details.locator('summary').click();
  await expect(details.locator('[data-advanced-code="fire"] [data-advanced-output]')).toHaveValue('Fire');
  await expect(details.locator('[data-advanced-code="smoke"] [data-advanced-output]')).toHaveValue('Smoke');
  await expect(details.locator('[data-advanced-code="water"]')).toHaveCount(1);
  const previous = details.locator('[data-advanced-name="previous"]');
  await expect(previous).toBeEnabled();
  await previous.evaluate(button => button.click());
  const config = await page.evaluate(() => window.TrainingDraftRuntime.current().advancedLabelConfig);
  expect(config.map(row => [row.code, row.class_id, row.output_name])).toEqual([
    ['fire', 0, 'Fire'], ['smoke', 1, 'Smoke'], ['water', 2, 'water'],
  ]);
});
