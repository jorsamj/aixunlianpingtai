import {test, expect} from '@playwright/test';

test('Legacy conversion dialog shows source, publication, integrity, qualification and real chip name', async ({page}, testInfo) => {
  await page.goto('/');
  await expect.poll(() => page.evaluate(() => Boolean(window.openNewConvertLegacy428 && typeof state !== 'undefined' && state.uiReady))).toBe(true);
  const pid = await page.evaluate(() => state.project.id);
  await page.route('**/api/v39/deploy/resources?detect_missing=false', route => route.fulfill({json: {items: [{
    id: 'res-sophon', name: '算能 SDK', status: 'ready', targets: ['sophon'],
    supported_chips: ['bm1688'], supported_precisions: ['fp16'],
  }]}}));
  await page.route('**/api/v42/projects/*/algorithms/*/versions/*/deployments?**', route => route.fulfill({json: {
    version: {id: 'v1', version_name: 'V1', model_name: 'best.pt', stored_path: 'C:/isolated/best.pt',
              model_origin: 'local_training', source_type: 'LOCAL'},
    items: [],
  }}));
  await page.route('**/api/v39/projects/*/deploy/source-models', route => route.fulfill({json: {
    items: [{id: 'version::a1::v1', model_source_label: '本平台训练',
             publication_status: '已发布', artifact_status: '已验证',
             qualification_status: 'ready'}], blocked: [],
  }}));
  await page.evaluate(() => window.openNewConvertLegacy428('a1', 'v1'));
  const facts = page.locator('[data-conv428-source-facts]');
  await expect(facts).toContainText('本平台训练');
  await expect(facts).toContainText('已发布');
  await expect(facts).toContainText('已验证');
  await expect(facts).toContainText('可转换');
  const chip = await page.evaluate(() => window.chipDisplayName428({name: '9f1c3b7e-1234-4abc-8def-0123456789ab', code: 'bm1688'}));
  expect(chip).toBe('BM1688');
  await page.screenshot({path: testInfo.outputPath('legacy-conversion-source.png'), fullPage: true, animations: 'disabled'});
});
