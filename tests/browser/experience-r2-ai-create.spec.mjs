import {test, expect} from '@playwright/test';
import {execFileSync} from 'node:child_process';

function image(color) {
  return execFileSync('python', ['-c', String.raw`
import sys
from PIL import Image
Image.new('RGB', (128, 96), sys.argv[1]).save(sys.stdout.buffer, format='PNG')
`, color]);
}

test('R2 AI creation restores model and label selection cards with config preview', async ({page, request}, info) => {
  test.setTimeout(120_000);
  const setup = await request.post('/api/projects', {
    data: {name: '体验整改 R2 AI 创建隔离验收', labels: [
      {code: 'fire', display_name: '明火'}, {code: 'smoke', display_name: '烟雾'},
    ]},
  });
  expect(setup.ok(), await setup.text()).toBe(true);
  const projectId = (await setup.json()).id;
  const modelName = '体验验收视觉模型';
  const model = await request.post('/api/v35/model-configs', {data: {
    name: modelName, provider_type: 'local_openai', provider_adapter: 'local_openai', model_kind: 'vlm',
    base_url: 'http://fixture.invalid', model_name: 'vision-r2', enabled: true,
  }});
  expect(model.ok(), await model.text()).toBe(true);
  for (const [name, color] of [['source-a.png', '#5079bc'], ['source-b.png', '#57a580']]) {
    const uploaded = await request.post(`/api/projects/${projectId}/images`, {multipart: {
      dataset_id: 'default', files: {name, mimeType: 'image/png', buffer: image(color)},
    }});
    expect(uploaded.ok(), await uploaded.text()).toBe(true);
  }

  await page.setViewportSize({width: 1440, height: 900});
  await page.goto(`/app/#/projects/${projectId}/ai/create`);
  const dialog = page.getByRole('dialog', {name: '创建 AI 自动标注任务', exact: true});
  await expect(dialog).toBeVisible({timeout: 30000});
  const scope = page.getByRole('region', {name: '待标注素材范围'});
  await expect(scope.getByText('source-a.png', {exact: true})).toBeVisible({timeout: 30000});
  const row = scope.locator('article').filter({hasText: 'source-a.png'});
  await row.locator('.el-checkbox').click();
  await expect(row.getByRole('checkbox', {name: 'source-a.png', exact: true})).toBeChecked();
  await row.getByRole('button', {name: '试跑此图', exact: true}).click();
  const modelCard = page.getByRole('radio', {name: modelName, exact: true});
  await expect(modelCard).toBeVisible({timeout: 30000});
  await expect(modelCard).toHaveAttribute('aria-checked', 'true');
  await expect(page.getByRole('radiogroup', {name: '视觉模型'})).toContainText('通用视觉');
  await expect(page.getByRole('radiogroup', {name: '视觉模型'})).toContainText('local_openai');
  await expect(dialog.getByRole('button', {name: '下一步', exact: true})).toBeInViewport();
  await expect(dialog.getByRole('button', {name: '取消', exact: true})).toBeInViewport();
  await page.screenshot({path: info.outputPath('experience-r2-ai-create-model-cards-1440x900.png'), animations: 'disabled'});

  await modelCard.click();
  await page.getByRole('button', {name: '明火 fire', exact: true}).click();
  await page.getByRole('button', {name: '烟雾 smoke', exact: true}).click();
  await expect(page.getByRole('button', {name: '明火 fire', exact: true})).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByRole('button', {name: '烟雾 smoke', exact: true})).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByRole('region', {name: '审核标签'})).toContainText('已选 2 / 100');
  await expect(page.getByRole('heading', {name: '单图试跑', exact: true})).toBeVisible();
  await page.getByRole('textbox', {name: '搜索标签', exact: true}).scrollIntoViewIfNeeded();
  await page.screenshot({path: info.outputPath('experience-r2-ai-create-label-cards-1440x900.png'), animations: 'disabled'});
  await page.getByText('提示词和业务要求', {exact: true}).click();
  await expect(page.getByRole('button', {name: '恢复默认提示词', exact: true})).toBeVisible();
  await expect(page.getByRole('button', {name: '运行单图试跑', exact: true})).toBeVisible();
  await page.getByRole('button', {name: '运行单图试跑', exact: true}).scrollIntoViewIfNeeded();
  await expect(dialog.getByRole('button', {name: '下一步', exact: true})).toBeInViewport();
  await expect(dialog.getByRole('button', {name: '上一步', exact: true})).toBeInViewport();
  await expect(dialog.getByRole('button', {name: '取消', exact: true})).toBeInViewport();
  await page.screenshot({path: info.outputPath('experience-r2-ai-create-config-preview-1440x900.png'), animations: 'disabled'});
  await dialog.getByRole('button', {name: '下一步', exact: true}).click();
  await expect(dialog.getByRole('button', {name: '确认创建任务', exact: true})).toBeVisible({timeout: 30000});
  const verifiedSummary = dialog.locator('.create-summary');
  await expect(verifiedSummary).toContainText('已选素材');
  await expect(verifiedSummary).not.toContainText('已核对素材');
  await expect(dialog.getByRole('button', {name: '确认创建任务', exact: true})).toBeInViewport();
  await expect(dialog.getByRole('button', {name: '上一步', exact: true})).toBeInViewport();
  await expect(dialog.getByRole('button', {name: '取消', exact: true})).toBeInViewport();
  const shortConfirm=await page.evaluate(()=>{
    const rect=(selector)=>document.querySelector(selector)?.getBoundingClientRect();
    const dialog=rect('.ai-create-dialog'),footer=rect('.ai-create-dialog .create-footer');
    return {viewportHeight:innerHeight, dialogHeight:dialog?.height??Infinity,
      dialogBottom:dialog?.bottom??Infinity, footerBottom:footer?.bottom??Infinity};
  });
  expect(shortConfirm.dialogHeight).toBeLessThan(700);
  expect(shortConfirm.dialogBottom-shortConfirm.footerBottom).toBeLessThanOrEqual(8);
  expect(shortConfirm.footerBottom).toBeLessThanOrEqual(shortConfirm.viewportHeight);
  await page.screenshot({path: info.outputPath('experience-r2-final-ai-create-confirm-short-1440x900.png'), animations: 'disabled'});
});
