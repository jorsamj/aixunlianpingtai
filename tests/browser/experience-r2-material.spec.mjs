import {chromium, expect, test} from '@playwright/test';
import {execFileSync} from 'node:child_process';
import {mkdtempSync, rmSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';

function image(color) {
  return execFileSync('python', ['-c', String.raw`
import io, sys
from PIL import Image
image = Image.new('RGB', (160, 112), sys.argv[1])
image.save(sys.stdout.buffer, format='PNG')
`, color]);
}

async function upload(request, projectId, name, color) {
  const response = await request.post(`/api/projects/${projectId}/images`, {
    multipart: {dataset_id: 'default', files: {name, mimeType: 'image/png', buffer: image(color)}},
  });
  expect(response.ok(), await response.text()).toBe(true);
  return (await response.json()).uploaded[0];
}

async function annotate(request, projectId, image, boxes, state, labels) {
  const response = await request.post(`/api/projects/${projectId}/annotations/${image.id}`, {
    data: {boxes, annotation_state: state, reviewed_label_codes: labels,
      expected_version: image.annotation_version, source_content_sha256: image.content_sha256},
  });
  expect(response.ok(), await response.text()).toBe(true);
}

async function expectCardBusinessFacts(card, {status, boxes}) {
  const statusRow = card.locator('.material-card-status');
  await expect(statusRow.locator('.workspace-status')).toHaveText(status);
  await expect(statusRow.locator('.workspace-status + span')).toHaveText(boxes);
  const geometry = await card.evaluate(node => {
    const statusRow = node.querySelector('.material-card-status');
    const badge = statusRow.querySelector('.workspace-status');
    const label = badge.querySelector('span:last-child');
    const box = statusRow.querySelector(':scope > span:not(.workspace-status)');
    const actions = node.querySelector('.material-card-actions');
    const rect = element => {
      const bounds = element.getBoundingClientRect();
      return {left: bounds.left, right: bounds.right, top: bounds.top, bottom: bounds.bottom, width: bounds.width, height: bounds.height};
    };
    const metrics = element => ({
      ...rect(element), scrollWidth: element.scrollWidth, clientWidth: element.clientWidth,
      scrollHeight: element.scrollHeight, clientHeight: element.clientHeight,
      overflowX: getComputedStyle(element).overflowX, whiteSpace: getComputedStyle(element).whiteSpace,
    });
    const range = document.createRange();
    range.selectNodeContents(label);
    return {
      card: metrics(node), statusRow: metrics(statusRow), badge: metrics(badge), label: metrics(label),
      labelLines: range.getClientRects().length, labelLineHeight: parseFloat(getComputedStyle(label).lineHeight),
      box: metrics(box), actions: actions ? metrics(actions) : null,
    };
  });
  expect(geometry.card.scrollWidth).toBeLessThanOrEqual(geometry.card.clientWidth + 1);
  for (const part of ['statusRow', 'badge', 'label', 'box']) {
    expect(geometry[part].scrollWidth, `${part} must not clip its business text`).toBeLessThanOrEqual(geometry[part].clientWidth + 1);
    expect(geometry[part].left).toBeGreaterThanOrEqual(geometry.card.left - 1);
    expect(geometry[part].right).toBeLessThanOrEqual(geometry.card.right + 1);
  }
  expect(geometry.labelLines).toBe(1);
  expect(geometry.label.whiteSpace).toBe('nowrap');
  expect(geometry.label.height).toBeLessThanOrEqual(geometry.labelLineHeight * 1.5);
  expect(geometry.box.whiteSpace).toBe('nowrap');
  if (geometry.actions) {
    expect(geometry.actions.left).toBeGreaterThanOrEqual(geometry.card.left - 1);
    expect(geometry.actions.right).toBeLessThanOrEqual(geometry.card.right + 1);
  }
}

async function expectCardActionsAvailable(page, card, filename) {
  await page.mouse.move(1,1);
  await expect.poll(()=>card.locator('.material-card-actions').evaluate(node=>getComputedStyle(node).opacity)).toBe('0');
 await expect.poll(()=>card.locator('.material-card-name').evaluate(node=>getComputedStyle(node).opacity)).toBe('1');
  await card.hover();
  await expect.poll(()=>card.locator('.material-card-actions').evaluate(node=>getComputedStyle(node).opacity)).toBe('1');
  await expect.poll(()=>card.locator('.material-card-name').evaluate(node=>getComputedStyle(node).opacity)).toBe('1');
  await expect(card.getByRole('button', {name: '标注', exact: true})).toBeVisible();
  const more = card.getByRole('button', {name: `更多操作 ${filename}`, exact: true});
  await expect(more).toBeVisible();
  await page.mouse.move(1,1);
  await expect.poll(()=>card.locator('.material-card-actions').evaluate(node=>getComputedStyle(node).opacity)).toBe('0');
  await more.focus();
  await expect.poll(()=>card.locator('.material-card-actions').evaluate(node=>getComputedStyle(node).opacity)).toBe('1');
  await expect.poll(()=>card.locator('.material-card-name').evaluate(node=>getComputedStyle(node).opacity)).toBe('1');
  await page.keyboard.press('Enter');
  const menu = page.getByRole('menu').last();
  await expect(menu).toBeVisible();
  await expect(menu.getByRole('menuitem', {name: '查看图片', exact: true})).toBeVisible();
  await more.click();
  await expect(menu).toBeHidden();
  await expect(more).toBeFocused();
}

test('R2 material library: formal positive/negative tabs, multi-label, detail tabs, modal upload', async ({page, request}, info) => {
  test.setTimeout(180_000);
  const created = await request.post('/api/projects', {
    data: {name: '体验整改 R2 素材隔离验收', labels: [
      {code: 'part', display_name: '零件'}, {code: 'bolt', display_name: '螺栓'},
    ]},
  });
  expect(created.ok()).toBe(true);
  const projectId = (await created.json()).id;
  const positivePart = await upload(request, projectId, 'positive-part.png', '#5079bc');
  const positiveBolt = await upload(request, projectId, 'positive-bolt.png', '#57a580');
  const negative = await upload(request, projectId, 'confirmed-negative.png', '#c98a54');
  const unannotated = await upload(request, projectId, 'unannotated.png', '#8a7ab2');
  const box = {class_id: 0, label: 'part', x1: 20, y1: 18, x2: 110, y2: 82};
  await annotate(request, projectId, positivePart, [box], 'annotated', ['part']);
  await annotate(request, projectId, positiveBolt, [{...box, label: 'bolt'}], 'annotated', ['bolt']);
  await annotate(request, projectId, negative, [], 'confirmed_empty', ['part']);
  expect(unannotated.annotation_state || 'unannotated').toBe('unannotated');

  const base = `/api/v61/projects/${projectId}/materials`;
  const materialsPath = `/app/#/projects/${projectId}/materials`;
  await page.setViewportSize({width: 1440, height: 900});
  await page.goto(materialsPath);
  await expect(page.locator('.material-card')).toHaveCount(4);
  const negativeCard = page.locator('.material-card').filter({hasText: 'confirmed-negative.png'});
  const pendingCard = page.locator('.material-card').filter({hasText: 'unannotated.png'});
  await expectCardBusinessFacts(negativeCard, {status: '已确认无目标', boxes: '0 框'});
  await expectCardBusinessFacts(pendingCard, {status: '待标注', boxes: '0 框'});
  await page.getByRole('button', {name: '紧凑', exact: true}).click();
  await expect(page.getByRole('button', {name: '紧凑', exact: true})).toHaveAttribute('aria-pressed', 'true');
  await expectCardBusinessFacts(negativeCard, {status: '已确认无目标', boxes: '0 框'});
  await expectCardBusinessFacts(pendingCard, {status: '待标注', boxes: '0 框'});
  await page.screenshot({path: info.outputPath('experience-r2-material-compact-business-status-1440x900.png'), animations: 'disabled'});
  await page.getByRole('button', {name: '标准', exact: true}).click();
  await expect(page.getByRole('button', {name: '标准', exact: true})).toHaveAttribute('aria-pressed', 'true');
  const outerNav = page.getByRole('navigation', {name: '素材库样本分类'});
  await expect(outerNav.getByRole('link', {name: '正样本', exact: true})).toBeVisible();
  await expect(outerNav.getByRole('link', {name: '负样本', exact: true})).toBeVisible();
  await expect(page.locator('.material-scope-bar')).toContainText('当前范围：全部素材');
  for (const name of ['全部', '待标注', '待审核', '已标注', '未检查', '已处理']) {
    await expect(page.getByRole('tab', {name, exact: true})).toBeVisible();
  }
  await expect(page.getByRole('tab', {name: '正样本', exact: true})).toHaveCount(0);
  await expect(page.getByRole('tab', {name: '负样本', exact: true})).toHaveCount(0);
  const headerActions = page.locator('.material-library > .material-library-heading .material-top-actions');
  await expect(headerActions.getByRole('button', {name: '上传素材', exact: true})).toBeVisible();
  await expect(headerActions.getByRole('button', {name: '更多操作', exact: true})).toBeVisible();
  await expect.poll(() => page.locator('.material-card .media-scroll').first().getAttribute('aria-busy')).toBe('false');
  await page.screenshot({path: info.outputPath('experience-r2-material-six-tabs-1440x900.png'), animations: 'disabled'});

  const positiveRead = page.waitForResponse(response => {
    const url = new URL(response.url());
    return response.ok() && url.pathname === base && url.searchParams.get('sample_kind') === 'positive';
  });
  await outerNav.getByRole('link', {name: '正样本', exact: true}).click();
  expect((await positiveRead).ok()).toBe(true);
  await expect(page.locator('.material-scope-bar')).toContainText('当前范围：正样本');
  for (const name of ['全部', '未检查', '已处理']) await expect(page.getByRole('tab', {name, exact: true})).toBeVisible();
  await expect(page.getByRole('tab', {name: '待标注', exact: true})).toHaveCount(0);
  await expect(page.locator('.material-card')).toHaveCount(2);
  await expect(page.locator('.material-card')).toContainText(['positive-part.png', 'positive-bolt.png']);
  await expect(page.locator('.material-card')).not.toContainText(['confirmed-negative.png', 'unannotated.png']);
  await page.screenshot({path: info.outputPath('experience-r2-material-positive-filter-1440x900.png'), animations: 'disabled'});
  await page.getByRole('button', {name: '更多选择', exact: true}).click();
  await page.getByRole('menuitem', {name: '全选筛选结果', exact: true}).click();
  await expect(page.locator('.selection-count')).toContainText('已选 2 张');
  await page.getByRole('button', {name: 'AI 预标注', exact: true}).click();
  const aiDialog = page.getByRole('dialog', {name: '创建 AI 自动标注任务', exact: true});
  await expect(aiDialog).toBeVisible({timeout: 30000});
  await expect(page).toHaveURL(/create=1/);
  const aiSummary = aiDialog.locator('.create-scope-summary');
  await expect(aiSummary).toContainText('已选 2 张');
  await expect(aiSummary).toContainText('已冻结基线 2 张');
  await aiDialog.getByRole('button', {name: '取消', exact: true}).click();
  await expect(aiDialog).toBeHidden();
  await expect(page.locator('.selection-count')).toContainText('已选 2 张');
  await page.getByRole('button', {name: '清除选择', exact: true}).click();

  await outerNav.getByRole('link', {name: '负样本', exact: true}).click();
  await expect(page).toHaveURL(/\/materials\/negative-pool/);
  await expect(outerNav.getByRole('link', {name: '负样本', exact: true})).toHaveAttribute('aria-current', 'page');
  const negativeRead = page.waitForResponse(response => {
    const url = new URL(response.url());
    return response.ok() && url.pathname === base && url.searchParams.get('sample_kind') === 'negative';
  });
  await page.getByRole('link', {name: '全部已确认负样本', exact: true}).click();
  expect((await negativeRead).ok()).toBe(true);
  await expect(page.locator('.material-scope-bar')).toContainText('当前范围：已确认负样本');
  await expect(outerNav.getByRole('link', {name: '负样本', exact: true})).toHaveAttribute('aria-current', 'page');
  await expect(page.locator('.material-card')).toHaveCount(1);
  await expect(page.locator('.material-card')).toContainText('confirmed-negative.png');
  await expectCardBusinessFacts(page.locator('.material-card'), {status: '已确认无目标', boxes: '0 框'});
  await expectCardActionsAvailable(page, page.locator('.material-card'), 'confirmed-negative.png');
  await page.screenshot({path: info.outputPath('experience-r2-material-negative-filter-1440x900.png'), animations: 'disabled'});

  await page.locator('.material-scope-bar').getByRole('button', {name: '查看全部素材', exact: true}).click();
  await expect(page).toHaveURL(new RegExp(`/projects/${projectId}/materials$`));
  await expect(page.locator('.material-scope-bar')).toContainText('当前范围：全部素材');
  await expect(page.locator('.material-card')).toHaveCount(4);
  await page.getByRole('button', {name: '筛选', exact: true}).click();
  const popover = page.locator('.filter-popover');
  await expect(popover).toBeVisible();
  await popover.getByRole('button', {name: /^零件/}).click();
  await expect(popover).toBeVisible();
  await popover.getByRole('button', {name: /^螺栓/}).click();
  await expect(popover).toBeVisible();
  await expect(popover.locator('.selected-label')).toHaveCount(2);
  await page.screenshot({path: info.outputPath('experience-r2-material-multi-label-filter-1440x900.png'), animations: 'disabled'});
  const filteredRead = page.waitForResponse(response => {
    const url = new URL(response.url());
    return response.ok() && url.pathname === base
      && url.searchParams.getAll('label').sort().join(',') === 'bolt,part';
  });
  await popover.getByRole('button', {name: '应用筛选', exact: true}).click();
  expect((await filteredRead).ok()).toBe(true);
  await expect(page.locator('.material-card')).toHaveCount(2);
  await expect(page).toHaveURL(/label=bolt&label=part|label=part&label=bolt/);

  const clearPart = page.waitForResponse(response => {
    const url = new URL(response.url());
    return response.ok() && url.pathname === base && url.searchParams.getAll('label').join(',') === 'bolt';
  });
  await page.getByRole('button', {name: '移除筛选 标签：零件', exact: true}).click();
  expect((await clearPart).ok()).toBe(true);
  await page.getByRole('button', {name: '移除筛选 标签：螺栓', exact: true}).click();
  await expect(page).not.toHaveURL(/label=/);
  await expect(page.locator('.material-card')).toHaveCount(4);
  const card = page.locator('.material-card').filter({hasText: 'positive-part.png'});
  await card.hover();
  const detailRead = page.waitForResponse(response => {
    const url = new URL(response.url());
    return response.ok() && url.pathname === `/api/projects/${projectId}/annotations/${positivePart.id}`
      && url.searchParams.has('reader_view');
  });
  await card.getByRole('button', {name: '预览 positive-part.png', exact: true}).click();
  expect((await detailRead).ok()).toBe(true);
  const detail = page.getByRole('dialog', {name: 'positive-part.png', exact: true});
  await expect(detail).toBeVisible();
  await expect(detail.getByRole('tab', {name: '标注信息', exact: true})).toHaveAttribute('aria-selected', 'true');
  await expect(detail.getByRole('tabpanel', {name: '标注信息', exact: true})).toContainText('已标注');
  await expect(detail.getByRole('tabpanel', {name: '标注信息', exact: true})).toContainText('真实框数');
  await expect(detail.getByRole('button', {name: '标注', exact: true})).toHaveClass(/workspace-action-soft/);
  await page.screenshot({path: info.outputPath('experience-r2-material-detail-annotation-1440x900.png'), animations: 'disabled'});

  await detail.getByRole('tab', {name: '素材信息', exact: true}).click();
  await expect(detail.getByRole('tabpanel', {name: '素材信息', exact: true})).toContainText('图片尺寸');
  await expect(detail.getByRole('tabpanel', {name: '素材信息', exact: true})).toContainText('存储来源');
  await page.screenshot({path: info.outputPath('experience-r2-material-detail-material-info-1440x900.png'), animations: 'disabled'});

  const previousHeading = await detail.locator('h2').first().innerText();
  await detail.getByRole('tab', {name: '标注信息', exact: true}).click();
  const currentDetail = page.locator('.el-dialog').filter({has: page.locator('.detail-overview')}).last();
  await page.keyboard.press('ArrowRight');
  await expect.poll(async () => currentDetail.locator('h2').first().innerText()).not.toBe(previousHeading);
  await expect.poll(async () => currentDetail.locator('.detail-media img').evaluate(image => image.naturalWidth)).toBeGreaterThan(0);
  await currentDetail.getByRole('button', {name: '关闭', exact: true}).click();
  await expect(page.locator('.detail-overview')).toBeHidden();

  await page.getByRole('button', {name: '上传素材', exact: true}).click();
  const uploadDialog = page.getByRole('dialog', {name: '上传素材', exact: true});
  await expect(uploadDialog).toBeVisible();
  await expect(uploadDialog.getByRole('tab', {name: '图片上传', exact: true})).toBeVisible();
  await expect(uploadDialog.getByRole('tab', {name: 'ZIP 导入', exact: true})).toBeVisible();
  await expect(uploadDialog.locator('.uppy-host[data-uppy-ready="true"] .uppy-Dashboard')).toBeVisible({timeout: 45000});
  await expect(uploadDialog.locator('.uppy-Dashboard-browse').first()).toBeVisible();
  await page.screenshot({path: info.outputPath('experience-r2-upload-image-dialog-1440x900.png'), animations: 'disabled'});
  await uploadDialog.getByRole('tab', {name: 'ZIP 导入', exact: true}).click();
  await expect(uploadDialog.getByRole('tabpanel', {name: 'ZIP 导入', exact: true})).toBeVisible();
  await page.screenshot({path: info.outputPath('experience-r2-upload-zip-tab-1440x900.png'), animations: 'disabled'});
  await uploadDialog.getByRole('button', {name: '关闭', exact: true}).click();
  await expect(uploadDialog).toBeHidden();
});

test('R2 Vue material detail keeps a long trusted filename and technical dataset identity readable', async ({page, request}, info) => {
  test.setTimeout(120_000);
  const created = await request.post('/api/projects', {data: {name: '体验整改 R2 素材长名称验收', labels: []}});
  expect(created.ok(), await created.text()).toBe(true);
  const projectId = (await created.json()).id;
  const filename = '交通现场_多角度采样_超长名称用于验证素材列表与详情信息完整显示_20261022_original.jpg';
  await upload(request, projectId, filename, '#5079bc');
  await page.setViewportSize({width: 1440, height: 900});
  await page.goto(`/app/#/projects/${projectId}/materials`);
  const card = page.locator('.material-card');
  await expect(card).toHaveCount(1);
  await expect(card).toContainText('交通现场_多角度采样_超长名称');
  const name = card.locator('.material-card-name');
  await expect(name).toHaveAttribute('title', filename);
  const nameStyle = await name.evaluate(element => ({
    overflow: getComputedStyle(element).overflow, whiteSpace: getComputedStyle(element).whiteSpace,
    textOverflow: getComputedStyle(element).textOverflow, scrollWidth: element.scrollWidth, clientWidth: element.clientWidth,
  }));
  expect(nameStyle.overflow).toBe('hidden');
  expect(nameStyle.whiteSpace).toBe('nowrap');
  expect(nameStyle.textOverflow).toBe('ellipsis');
  expect(nameStyle.scrollWidth).toBeGreaterThan(nameStyle.clientWidth);
  const sidebar = page.locator('aside[aria-label="应用侧栏"]');
  await expect(sidebar).not.toHaveClass(/rail-collapsed/);
  await expectCardBusinessFacts(card, {status: '待标注', boxes: '0 框'});
  await expectCardActionsAvailable(page, card, filename);
  await page.screenshot({path: info.outputPath('material-long-name-sidebar-open-1440x900.png'), animations: 'disabled'});
  await page.getByRole('button', {name: '收起菜单', exact: true}).click();
  await expect(sidebar).toHaveClass(/rail-collapsed/);
  await expectCardBusinessFacts(card, {status: '待标注', boxes: '0 框'});
  await expectCardActionsAvailable(page, card, filename);
  await page.screenshot({path: info.outputPath('material-long-name-sidebar-collapsed-1440x900.png'), animations: 'disabled'});
  await page.getByRole('button', {name: '展开菜单', exact: true}).click();
  await expect(sidebar).not.toHaveClass(/rail-collapsed/);
  await card.hover();
  await card.getByRole('button', {name: `预览 ${filename}`, exact: true}).click();
  const detail = page.getByRole('dialog', {name: filename, exact: true});
  await expect(detail).toBeVisible({timeout: 30000});
  const layout = await detail.evaluate(node => ({scrollWidth: node.scrollWidth, clientWidth: node.clientWidth}));
  expect(layout.scrollWidth).toBeLessThanOrEqual(layout.clientWidth + 1);
  await detail.getByRole('tab', {name: '素材信息', exact: true}).click();
  const panel = detail.getByRole('tabpanel', {name: '素材信息', exact: true});
  await expect(panel).toContainText('素材来源');
  await expect(panel).toContainText('原始素材');
  await expect(panel).toContainText('数据集默认数据集');
  await expect(panel.locator('summary').filter({hasText: '技术详情'})).toContainText('技术详情');
  await panel.locator('summary').filter({hasText: '技术详情'}).click();
  await expect(panel).toContainText('数据集 ID');
  await expect(panel).toContainText('素材来源类型');
  await expect(panel.getByRole('button', {name: '复制数据集 ID', exact: true})).toBeVisible();
  await expect(detail).toContainText(filename);
  await page.screenshot({path: info.outputPath('material-long-name-technical-details-1440x900.png'), animations: 'disabled'});
  await page.keyboard.press('Escape');
  await expect(detail).toBeHidden();

  const origin=new URL(page.url()).origin;
  const directory=mkdtempSync(join(tmpdir(),'material-long-name-real-zoom-'));
  const context=await chromium.launchPersistentContext(join(directory,'profile'),{
    channel:'chrome',viewport:{width:1280,height:720},
  });
  try{
    const zoomPage=context.pages()[0];
    const settings=await context.newPage();
    await settings.goto('chrome://settings/appearance',{waitUntil:'domcontentloaded'});
    await settings.evaluate(value=>chrome.settingsPrivate.setDefaultZoom(value),1.25);
    await expect.poll(()=>zoomPage.evaluate(()=>devicePixelRatio)).toBe(1.25);
    await zoomPage.bringToFront();
    await expect.poll(async()=>Math.abs(await zoomPage.evaluate(()=>innerWidth)-1280/1.25)).toBeLessThan(1);
    await expect.poll(async()=>Math.abs(await zoomPage.evaluate(()=>innerHeight)-720/1.25)).toBeLessThan(1);
    await zoomPage.goto(`${origin}/app/#/projects/${projectId}/materials`);

    async function verifyZoom(percent,collapsed){
      const zoom=percent/100;
      const sidebar=zoomPage.locator('aside[aria-label="应用侧栏"]');
      if(collapsed)await expect(sidebar).toHaveClass(/rail-collapsed/);
      else await expect(sidebar).not.toHaveClass(/rail-collapsed/);
      await expect.poll(()=>zoomPage.evaluate(()=>devicePixelRatio)).toBe(zoom);
      const viewport=await zoomPage.evaluate(()=>({
        width:innerWidth,height:innerHeight,dpr:devicePixelRatio,scrollX,scrollY,
        documentWidth:document.documentElement.scrollWidth,
        documentClientWidth:document.documentElement.clientWidth,
      }));
      expect(Math.abs(viewport.width-1280/zoom)).toBeLessThan(1);
      expect(Math.abs(viewport.height-720/zoom)).toBeLessThan(1);
      expect(viewport.documentWidth).toBeLessThanOrEqual(viewport.width+1);
      const card=zoomPage.locator('.material-card');
      await expect(card).toHaveCount(1);
      await expect(card).toBeVisible();
      await expect(card).toContainText('交通现场_多角度采样_超长名称');
      const name=card.locator('.material-card-name');
      await expect(name).toHaveAttribute('title',filename);
      const nameStyle=await name.evaluate(element=>({
        overflow:getComputedStyle(element).overflow,whiteSpace:getComputedStyle(element).whiteSpace,
        textOverflow:getComputedStyle(element).textOverflow,scrollWidth:element.scrollWidth,clientWidth:element.clientWidth,
      }));
      expect(nameStyle.overflow).toBe('hidden');
      expect(nameStyle.whiteSpace).toBe('nowrap');
      expect(nameStyle.textOverflow).toBe('ellipsis');
      expect(nameStyle.scrollWidth).toBeGreaterThan(nameStyle.clientWidth);
      await expectCardActionsAvailable(zoomPage,card,filename);
      const preview=card.getByRole('button',{name:`预览 ${filename}`,exact:true});
      await preview.scrollIntoViewIfNeeded();
      await expect(preview).toBeInViewport();
      await preview.click();
      const detail=zoomPage.getByRole('dialog',{name:filename,exact:true});
      await expect(detail).toBeVisible({timeout:30000});
      await expect(detail).toContainText(filename);
      const detailLayout=await detail.evaluate(node=>({scrollWidth:node.scrollWidth,clientWidth:node.clientWidth}));
      expect(detailLayout.scrollWidth).toBeLessThanOrEqual(detailLayout.clientWidth+1);
      await detail.getByRole('tab',{name:'素材信息',exact:true}).click();
      const panel=detail.getByRole('tabpanel',{name:'素材信息',exact:true});
      await expect(panel).toContainText('素材来源');
      await expect(panel).toContainText('原始素材');
      await expect(panel).toContainText('数据集默认数据集');
      await panel.locator('summary').filter({hasText:'技术详情'}).click();
      await expect(panel).toContainText('数据集 ID');
      await expect(panel).toContainText('素材来源类型');
      const copy=panel.getByRole('button',{name:'复制数据集 ID',exact:true});
      await expect(copy).toBeVisible();
      await copy.scrollIntoViewIfNeeded();
      await expect(copy).toBeInViewport();
      const closeButton=detail.getByRole('button',{name:'关闭',exact:true});
      await expect(closeButton).toBeVisible();
      await expect(closeButton).toBeInViewport();
      const copyBox=await copy.boundingBox();
      const closeBox=await closeButton.boundingBox();
      const within=box=>box&&box.x>=-1&&box.y>=-1
        &&box.x+box.width<=viewport.width+1&&box.y+box.height<=viewport.height+1;
      expect(within(copyBox)).toBe(true);
      expect(within(closeBox)).toBe(true);
      const screenshotSession=await context.newCDPSession(zoomPage);
      const shot=await screenshotSession.send('Page.captureScreenshot',{
        format:'png',fromSurface:true,captureBeyondViewport:false,
      });
      await screenshotSession.detach();
      writeFileSync(info.outputPath(`material-long-name-real-zoom-${percent}pct-1280x720.png`),Buffer.from(shot.data,'base64'));
      writeFileSync(info.outputPath(`material-long-name-real-zoom-${percent}pct-geometry.json`),JSON.stringify({
        percent,viewport,
        sidebarCollapsed:await sidebar.evaluate(node=>node.classList.contains('rail-collapsed')),
        cardName:nameStyle,detail:detailLayout,copyButton:copyBox,closeButton:closeBox,
      },null,2));
      await closeButton.click();
      await expect(detail).toBeHidden();
      await expect(card).toBeVisible();
      await expect(card).toContainText('交通现场_多角度采样_超长名称');
    }

    await verifyZoom(125,false);
    await zoomPage.getByRole('button',{name:'收起菜单',exact:true}).click();
    await expect(zoomPage.locator('aside[aria-label="应用侧栏"]')).toHaveClass(/rail-collapsed/);
    await settings.evaluate(value=>chrome.settingsPrivate.setDefaultZoom(value),1.5);
    await expect.poll(()=>zoomPage.evaluate(()=>devicePixelRatio)).toBe(1.5);
    await zoomPage.bringToFront();
    await expect.poll(async()=>Math.abs(await zoomPage.evaluate(()=>innerWidth)-1280/1.5)).toBeLessThan(1);
    await expect.poll(async()=>Math.abs(await zoomPage.evaluate(()=>innerHeight)-720/1.5)).toBeLessThan(1);
    await verifyZoom(150,true);
  }finally{
    await context.close();
    rmSync(directory,{recursive:true,force:true,maxRetries:3,retryDelay:100});
  }
});

test('material audit entry separates integrity and smart analysis without writes and restores material state', async ({page, request}, info) => {
  test.setTimeout(240_000);
  const created = await request.post('/api/projects', {data: {name: '素材审计真实入口回归', labels: []}});
  expect(created.ok(), await created.text()).toBe(true);
  const projectId = (await created.json()).id;
  const png = image('#5079bc');
  for (let index = 0; index < 49; index++) {
    const uploaded = await request.post(`/api/projects/${projectId}/images`, {multipart: {dataset_id: 'default', files: {
      name: `state-${String(index + 1).padStart(2, '0')}.png`, mimeType: 'image/png', buffer: png,
    }}});
    expect(uploaded.ok(), await uploaded.text()).toBe(true);
  }
  await page.route('**/api/v53/bootstrap/snapshot**', async route => {
    const url = new URL(route.request().url());
    url.searchParams.set('preferred_project_id', projectId);
    await route.fallback({url: url.toString()});
  });

  const returnTo = `/projects/${projectId}/overview`;
  await page.setViewportSize({width: 1440, height: 900});
  await page.goto(`/app/#/projects/${projectId}/materials?returnTo=${encodeURIComponent(returnTo)}`);
  await expect(page.locator('.material-card')).toHaveCount(48);
  const search = page.getByLabel('素材名称', {exact: true});
  const filtered = page.waitForResponse(response => response.ok() && new URL(response.url()).searchParams.get('query') === 'state-');
  await search.fill('state-');
  await search.press('Enter');
  await filtered;
  await page.getByRole('button', {name: '第 2 页', exact: true}).click();
  await expect(page.locator('.material-card')).toHaveCount(1);
  await page.getByRole('button', {name: '列表', exact: true}).click();
  const row = page.locator('.material-list-row').first();
  await expect(row).toBeVisible();
  await row.hover();
  await row.locator('.el-checkbox').click();
  await expect(page.getByRole('region', {name: '已选素材操作'})).toContainText('已选 1 张');
  const originalUrl = page.url();
  const before = await page.evaluate(() => ({search: document.querySelector('input[aria-label="素材名称"]')?.value}));
  expect(before.search).toBe('state-');

  const writes = [];
  page.on('request', request => {
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) writes.push(`${request.method()} ${new URL(request.url()).pathname}`);
  });
  const more = page.locator('.material-action-group').getByRole('button', {name: '更多操作', exact: true});
  async function openAuditDialog() {
    await more.click();
    await page.getByRole('menuitem', {name: '质量与完整性审计', exact: true}).click();
    const dialog = page.getByRole('dialog', {name: '质量与完整性审计', exact: true});
    await expect(dialog).toBeVisible();
    return dialog;
  }
  let dialog = await openAuditDialog();
  await expect(dialog.getByRole('button', {name: '重复与异常素材', exact: true})).toContainText('查看重复、缺失和异常素材及处理范围。');
  await expect(dialog.getByRole('button', {name: '智能分析', exact: true})).toContainText('查看只读分析候选并人工复核。');
  await expect(dialog).not.toContainText('正式标注');
  await dialog.getByRole('button', {name: '取消', exact: true}).click();
  await expect(dialog).toBeHidden();
  await expect(more).toBeFocused();
  expect(page.url()).toBe(originalUrl);
  await expect(page.locator('.material-list-row')).toHaveCount(1);
  await expect(page.locator('.material-list-row input[type="checkbox"]')).toBeChecked();
  await expect(page.getByRole('region', {name: '已选素材操作'})).toContainText('已选 1 张');
  await expect(search).toHaveValue('state-');
  await expect(page.locator('.material-bottom-dock')).toContainText('第 2 / 2 页');
  expect(writes).toEqual([]);

  dialog = await openAuditDialog();
  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
  await expect(more).toBeFocused();
  expect(page.url()).toBe(originalUrl);
  expect(writes).toEqual([]);
  dialog = await openAuditDialog();
  await dialog.locator('.el-dialog__headerbtn').click();
  await expect(dialog).toBeHidden();
  await expect(more).toBeFocused();
  expect(page.url()).toBe(originalUrl);

  dialog = await openAuditDialog();
  const legacyNavigation = page.waitForURL(url => url.pathname === '/' && url.hash === '');
  await dialog.getByRole('button', {name: '重复与异常素材', exact: true}).click();
  await legacyNavigation;
  const legacy = page.locator('#modal:not(.hidden)');
  await expect(legacy).toContainText('重复与异常素材', {timeout: 30000});
  await expect(legacy).toContainText('尚未运行素材完整性审计');
  await expect.poll(() => page.evaluate(() => state.project?.id)).toBe(projectId);
  expect(writes).toEqual([]);
  await page.screenshot({path: info.outputPath('material-audit-integrity-entry.png'), animations: 'disabled'});

  await page.goBack();
  await expect(page).toHaveURL(originalUrl);
  await expect(page.locator('.material-results.list')).toBeVisible();
  await expect(page.locator('.material-list-row')).toHaveCount(1);
  await expect(page.locator('.material-list-row input[type="checkbox"]')).toBeChecked();
  await expect(page.getByRole('region', {name: '已选素材操作'})).toContainText('已选 1 张');
  await expect(search).toHaveValue('state-');
  await expect(page.locator('.material-bottom-dock')).toContainText('第 2 / 2 页');
  await expect.poll(()=>writes.length).toBe(1);
  expect(writes).toEqual([`POST /api/v60/projects/${projectId}/annotation-selections/summary`]);
  const restoreWrites=writes.slice();

  dialog = await openAuditDialog();
  const smart = page.waitForURL(url => {
    if (url.pathname !== '/app/') return false;
    const hash=url.hash.slice(1),at=hash.indexOf('?');
    return at>=0 && hash.startsWith(`/projects/${projectId}/quality`) && new URLSearchParams(hash.slice(at+1)).get('tab') === 'audit';
  });
  await dialog.getByRole('button', {name: '智能分析', exact: true}).click();
  await smart;
  const smartUrl = new URL(page.url());
  const smartHash = smartUrl.hash.slice(1);
  const smartQueryAt = smartHash.indexOf('?');
  const smartPath = smartQueryAt >= 0 ? smartHash.slice(0, smartQueryAt) : smartHash;
  const smartParams = new URLSearchParams(smartQueryAt >= 0 ? smartHash.slice(smartQueryAt + 1) : '');
  expect(smartPath).toBe(`/projects/${projectId}/quality`);
  expect(smartParams.get('tab')).toBe('audit');
  expect(smartParams.get('back')).toBe(new URL(originalUrl).hash.slice(1));
  expect(smartParams.get('returnTo')).toBe(returnTo);
  await expect(page.locator('.smart-audit')).toBeVisible();
  await expect(page.getByRole('tab', {name: '智能审计', exact: true})).toHaveAttribute('aria-selected', 'true');
  expect(writes).toEqual(restoreWrites);
  expect(writes.filter(entry=>/material-integrity|smart-material-audit|data-quality|material-batches|annotations|images|cleaning/.test(entry))).toEqual([]);
});
