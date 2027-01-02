import {test, expect} from '@playwright/test';

const jobCard = () => `
  <div class="convert428-v2">
    <div class="convert428-top">算法版本转换</div>
    <div class="convert428-summary"><div><span>筛选结果总数</span><b>1</b></div></div>
    <form class="convert428-history-filters">
      <select name="status"><option value="">全部</option><option value="done">已完成</option></select>
    </form>
    <div class="convert428-job-list">
      <article class="convert428-job" data-conversion-job-id="job-1" data-conversion-status="done">
        <header><div class="convert428-job-title"><b>算能 BMODEL</b></div></header>
        <div class="convert428-actions"><button type="button">下载</button></div>
        <details class="convert428-job-details"><summary>配置</summary></details>
      </article>
    </div>
  </div>`;

async function mount(page, record) {
  await page.goto('about:blank');
  await page.setContent('<!doctype html><html><body><div id="root"></div></body></html>');
  await page.evaluate(value => {
    window.versionConversionJob428 = id => (id === 'job-1' ? value : undefined);
  }, record);
  await page.addScriptTag({path: 'static/modules/conversion-delivery-state.js'});
  await page.addScriptTag({path: 'static/modules/conversion-workbench-ui.js'});
  await page.evaluate(card => { document.getElementById('root').innerHTML = card; }, jobCard());
  await expect(page.locator('.convert428-job .conversion-ui-open')).toHaveCount(1);
}

test('a registered artifact and a requested publish read as separate facts', async ({page}) => {
  await mount(page, {
    id: 'job-1', status: 'done', target: 'sophon', hardware_verified: false,
    manifest_integrity: {status: 'digest_verified'},
    delivery_chain: {
      artifact_registration: {status: 'registered', artifacts_registered: 2,
        artifact_ids: ['art-1', 'art-2'], reason: ''},
      publish_request: {status: 'requested', reason: ''},
    },
  });
  await expect(page.locator('[data-conversion-delivery]')).toHaveCount(1);
  const block = page.locator('[data-conversion-delivery]');
  await expect(block).toContainText('产物清单完整性');
  await expect(block).toContainText('摘要已校验');
  await expect(block).toContainText('已登记 2 个产物');
  await expect(block).toContainText('已请求自动发布');
  // Compilation and registration never upgrade real hardware verification.
  await expect(block).toContainText('未验证（软件模拟不等同板端）');
  await expect(block.locator('[data-delivery-state="ok"]')).toHaveCount(3);
});

test('a broken manifest blocks delivery and an empty registration is not success', async ({page}) => {
  await mount(page, {
    id: 'job-1', status: 'done', target: 'sophon', hardware_verified: false,
    manifest_integrity: {status: 'digest_mismatch'},
    delivery_chain: {
      artifact_registration: {status: 'failed', artifacts_registered: 0, artifact_ids: [],
        error_code: 'ValueError', reason: 'manifest_digest 与不可变字段重算结果不一致'},
      publish_request: {status: 'not_requested', reason: '自动发布未启用'},
    },
  });
  await expect(page.locator('[data-conversion-delivery]')).toHaveCount(1);
  const block = page.locator('[data-conversion-delivery]');
  await expect(block).toContainText('摘要不一致，暂不可发布');
  await expect(block).toContainText('登记失败');
  await expect(block).toContainText('重算结果不一致');
  // "Not requested" is a skip, never a red failure.
  await expect(block).toContainText('未请求自动发布');
  await expect(block.locator('[data-delivery-state="blocked"]')).toHaveCount(2);
  await expect(block.locator('[data-delivery-state="skip"]')).toHaveCount(1);
});

test('a conversion without a bound version says so instead of pretending to be queued', async ({page}) => {
  await mount(page, {
    id: 'job-1', status: 'done', target: 'onnx', hardware_verified: false,
    manifest_integrity: {status: 'digest_recorded'},
    delivery_chain: {
      artifact_registration: {status: 'version_missing', artifacts_registered: 0,
        artifact_ids: [], reason: '目标算法版本不存在，未登记任何产物'},
    },
  });
  await expect(page.locator('[data-conversion-delivery]')).toHaveCount(1);
  const block = page.locator('[data-conversion-delivery]');
  await expect(block).toContainText('摘要已记录，待消费方复核');
  await expect(block).toContainText('目标算法版本不存在');
  await expect(block).toContainText('未登记任何产物');
});

test('a historical record without delivery evidence shows nothing invented', async ({page}) => {
  await mount(page, {id: 'job-1', status: 'done', target: 'onnx'});
  await expect(page.locator('[data-conversion-delivery]')).toHaveCount(0);
});

test('re-decoration never duplicates the delivery block', async ({page}) => {
  await mount(page, {
    id: 'job-1', status: 'done', target: 'sophon', hardware_verified: false,
    manifest_integrity: {status: 'digest_verified'},
    delivery_chain: {
      artifact_registration: {status: 'registered', artifacts_registered: 1,
        artifact_ids: ['art-1'], reason: ''},
      publish_request: {status: 'not_requested', reason: '自动发布未启用'},
    },
  });
  await page.evaluate(async () => {
    for (let index = 0; index < 5; index += 1) {
      document.body.append(document.createElement('span'));
      await new Promise(resolve => setTimeout(resolve, 0));
    }
  });
  await expect(page.locator('[data-conversion-delivery]')).toHaveCount(1);
  await expect(page.locator('[data-conversion-delivery] .conversion560-delivery-row')).toHaveCount(4);
});
