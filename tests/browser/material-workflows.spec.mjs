import {test, expect} from '@playwright/test';
import {readFileSync,writeFileSync} from 'node:fs';


function bmp(width = 100, height = 80, rgb = [42, 120, 210]) {
  const rowBytes = Math.ceil(width * 3 / 4) * 4;
  const pixelBytes = rowBytes * height;
  const buffer = Buffer.alloc(54 + pixelBytes);
  buffer.write('BM', 0, 'ascii');
  buffer.writeUInt32LE(buffer.length, 2);
  buffer.writeUInt32LE(54, 10);
  buffer.writeUInt32LE(40, 14);
  buffer.writeInt32LE(width, 18);
  buffer.writeInt32LE(height, 22);
  buffer.writeUInt16LE(1, 26);
  buffer.writeUInt16LE(24, 28);
  buffer.writeUInt32LE(pixelBytes, 34);
  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      const offset = 54 + y * rowBytes + x * 3;
      buffer[offset] = rgb[2];
      buffer[offset + 1] = rgb[1];
      buffer[offset + 2] = rgb[0];
    }
  }
  return buffer;
}

async function createMaterialProject(request, name) {
  const response = await request.post('/api/projects', {
    data: {
      name,
      description: 'browser material workflow',
      labels: [
        {code: 'person', display_name: '人员', color: '#ef4444'},
        {code: 'vehicle', display_name: '车辆', color: '#3b82f6'}
      ]
    }
  });
  expect(response.ok()).toBeTruthy();
  return response.json();
}

async function uploadImage(request, projectId, filename, color) {
  const response = await request.post(`/api/projects/${projectId}/images`, {
    multipart: {
      dataset_id: 'default',
      files: {name: filename, mimeType: 'image/bmp', buffer: bmp(100, 80, color)}
    }
  });
  expect(response.ok()).toBeTruthy();
  const result = await response.json();
  expect(result.uploaded_count).toBe(1);
  return result.uploaded[0];
}

async function selectProject(page, projectId) {
  await page.route('**/api/v53/bootstrap/snapshot**', async route => {
    const url = new URL(route.request().url());
    url.searchParams.set('preferred_project_id', projectId);
    await route.fallback({url: url.toString()});
  });
  await page.addInitScript(() => {
    localStorage.setItem('mc_train_ui_state_v34', JSON.stringify({page: '数据集'}));
  });
}

// Annotorious may replace the SVG rect during its post-gesture projection.
// A visible assertion can pass on the previous node immediately before that
// replacement. Keep the real non-zero geometry and drag/resize assertions,
// but retry the read across this short, bounded render transition.
async function annotationBounds(locator) {
  let bounds = null;
  await expect(async () => {
    bounds = await locator.boundingBox();
    expect(bounds).not.toBeNull();
    expect(bounds.width).toBeGreaterThan(0);
    expect(bounds.height).toBeGreaterThan(0);
  }).toPass({timeout: 5000});
  return bounds;
}

test('manual annotation saves, survives reload, and updates the thumbnail', async ({page, request}) => {
  const project = await createMaterialProject(request, `标注回归-${Date.now()}`);
  const image = await uploadImage(request, project.id, 'annotation-flow.bmp', [42, 120, 210]);
  await request.post(`/api/v52/projects/${project.id}/images/mark-ready`, {
    data: {image_ids: [image.id]}
  });
  await selectProject(page, project.id);

  await page.goto('/');
  await page.getByRole('button', {name: /数据集/}).click();
  await page.getByRole('button', {name: /已处理/}).click();
  const card = page.locator('.data412-card', {hasText: 'annotation-flow.bmp'});
  await expect(card).toBeVisible();
  await card.getByRole('button', {name: '标注'}).click();

  const dialog = page.getByRole('dialog', {name: '图片标注工作台', exact: true});
  await expect(dialog).toBeVisible();
  await expect(page.locator('.annotation-workbench-modal')).toBeVisible();
  await expect(dialog.locator('#annLabels')).toBeVisible();
  await expect(dialog.locator('#annBoxes')).toBeVisible();
  await expect(dialog.locator('.ann420-toolbar-primary')).toBeVisible();
  const workbenchOutcome = await Promise.race([
    expect(dialog.locator('#annSaveState')).toHaveText('已保存').then(() => 'ready'),
    expect(page.getByText('打开标注失败：LABEL_SCHEMA_CACHE_TTL_MS is not defined')).toBeVisible().then(() => 'ttl-error'),
  ]);
  expect(workbenchOutcome).toBe('ready');
  await expect(dialog.getByRole('button', {name: '管理标签'})).toHaveCount(0);
  await expect(dialog.getByText('当前标签', {exact: true})).toHaveCount(0);
  await expect(dialog.getByLabel('绘制标签')).toBeVisible();
  await expect(dialog.getByLabel('绘制标签').locator('option')).toHaveText(['人员 · person', '车辆 · vehicle']);
  await expect(dialog.getByText('连续标注', {exact: true})).toBeVisible();
  await expect(dialog.locator('#annStage svg.a9s-annotationlayer')).toHaveCount(1);
  const imageBox = await dialog.locator('#annImg').boundingBox();
  expect(imageBox).not.toBeNull();
  await page.mouse.move(imageBox.x + imageBox.width * 0.2, imageBox.y + imageBox.height * 0.2);
  await page.mouse.down();
  await page.mouse.move(imageBox.x + imageBox.width * 0.75, imageBox.y + imageBox.height * 0.75, {steps: 5});
  await page.mouse.up();
  await expect(dialog.locator('#annStage .a9s-annotation:is([data-id],.selected)')).toHaveCount(1);

  const box = dialog.locator('#annStage .a9s-annotation:is([data-id],.selected) .a9s-inner').first();
  await expect(box).toBeVisible();
  const beforeMove = await annotationBounds(box);
  await dialog.locator('[data-ann-mode="select"]').click();
  await page.mouse.click(beforeMove.x+beforeMove.width/2,beforeMove.y+beforeMove.height/2);
  await expect.poll(()=>page.evaluate(()=>state.activeBox)).toBe(0);
  const moveDx = Math.max(6, imageBox.width * 0.08);
  const moveDy = Math.max(5, imageBox.height * 0.08);
  await page.mouse.move(beforeMove.x + beforeMove.width / 2, beforeMove.y + beforeMove.height / 2);
  await page.mouse.down();
  await page.mouse.move(
    beforeMove.x + beforeMove.width / 2 + moveDx,
    beforeMove.y + beforeMove.height / 2 + moveDy,
    {steps: 4}
  );
  await page.mouse.up();
  const afterMove = await annotationBounds(box);
  expect(afterMove.x).toBeGreaterThan(beforeMove.x + 2);
  expect(afterMove.y).toBeGreaterThan(beforeMove.y + 2);

  await expect(dialog.locator('.a9s-annotation.selected [role=button]:visible').first()).toBeVisible();
  const beforeResize = await annotationBounds(box);
  const gtBeforeResize=await page.evaluate(()=>({...state.ann.boxes[0]}));
  // At high zoom, painted SVG bounds include the interaction stroke and do
  // not identify a corner handle. Use the actual public SVG circle center;
  // the touch rendering deliberately omits corner-specific CSS classes.
  const handleBox = await dialog.locator('.a9s-annotation.selected circle[role="button"]:visible').evaluateAll(handles=>{
    const bottomRight=handles.toSorted((a,b)=>(Number(b.getAttribute('cx'))+Number(b.getAttribute('cy')))-(Number(a.getAttribute('cx'))+Number(a.getAttribute('cy'))))[0];
    return bottomRight.getBoundingClientRect().toJSON();
  });
  expect(handleBox).not.toBeNull();
  await page.mouse.move(handleBox.x + handleBox.width / 2, handleBox.y + handleBox.height / 2);
  await page.mouse.down();
  await page.mouse.move(
    handleBox.x + handleBox.width / 2 + moveDx,
    handleBox.y + handleBox.height / 2 + moveDy,
    {steps: 4}
  );
  await page.mouse.up();
  await expect.poll(()=>page.evaluate(()=>state.ann.boxes[0].x2-state.ann.boxes[0].x1)).toBeGreaterThan(gtBeforeResize.x2-gtBeforeResize.x1);
  await expect.poll(()=>page.evaluate(()=>state.ann.boxes[0].y2-state.ann.boxes[0].y1)).toBeGreaterThan(gtBeforeResize.y2-gtBeforeResize.y1);
  const afterResize = await annotationBounds(box);
  expect(afterResize.width).toBeGreaterThan(beforeResize.width + 2);
  expect(afterResize.height).toBeGreaterThan(beforeResize.height + 2);

  await dialog.getByRole('button', {name: '100%', exact: true}).click();
  const zoomImageBox=await dialog.locator('#annImg').boundingBox();
  await page.mouse.move(zoomImageBox.x + 2, zoomImageBox.y + 2);
  await page.mouse.wheel(0, -120);
  await expect(dialog.locator('#zoomText')).toHaveText('110%');
  await dialog.getByRole('button', {name: '100%', exact: true}).click();
  await expect(dialog.locator('#zoomText')).toHaveText('100%');
  await dialog.getByRole('button', {name: '适应窗口', exact: true}).click();
  await expect(dialog.locator('#zoomText')).toHaveText(/^\d+%$/);
  await expect(dialog.locator('#annStage')).toHaveAttribute('style', /transform:.*scale\(/);

  await dialog.getByRole('button', {name: '删除框', exact: true}).click();
  await expect(dialog.locator('#annStage .a9s-annotation:is([data-id],.selected)')).toHaveCount(0);
  await expect(dialog.locator('#ann420SaveReview')).toHaveText('确认本图无目标');
  await expect(dialog.locator('#ann420ConfirmEmpty')).toHaveCount(0);
  await dialog.getByRole('button', {name: '撤销', exact: true}).click();
  await expect(dialog.locator('#annStage .a9s-annotation:is([data-id],.selected)')).toHaveCount(1);

  await dialog.getByRole('button', {name: '保存并继续'}).click();
  await expect(dialog.getByText('已保存 · 1框')).toBeVisible();

  const savedResponse = await request.get(`/api/projects/${project.id}/annotations/${image.id}`);
  const saved = await savedResponse.json();
  expect(saved.boxes).toHaveLength(1);
  expect(saved.boxes[0].label).toBe('person');

  await page.reload();
  await page.getByRole('button', {name: /数据集/}).click();
  await page.getByRole('button', {name: /已处理/}).click();
  const reloadedCard = page.locator('.data412-card', {hasText: 'annotation-flow.bmp'});
  await expect(reloadedCard.locator('.data412-box')).toHaveCount(0);
  await page.getByText('显示标注框',{exact:true}).click();
  await expect(reloadedCard.locator('.data412-box')).toHaveCount(1);
  await expect(reloadedCard.getByText(/人工标注 · 1框/)).toBeVisible();
});

test('annotation paints stale cached labels before authoritative label revalidation completes', async ({page, request}) => {
  const project = await createMaterialProject(request, `标签首屏-${Date.now()}`);
  const image = await uploadImage(request, project.id, 'cached-labels.bmp', [110, 150, 190]);
  await request.post(`/api/v52/projects/${project.id}/images/mark-ready`, {
    data: {image_ids: [image.id]}
  });
  const labelsResponse = await request.get(`/api/v12/projects/${project.id}/labels`);
  expect(labelsResponse.ok()).toBeTruthy();
  const cachedLabels = (await labelsResponse.json()).items || [];
  expect(cachedLabels.length).toBeGreaterThan(0);

  let releaseLabels;
  const labelGate = new Promise(resolve => { releaseLabels = resolve; });
  let labelGets = 0;

  await page.route('**/api/v53/bootstrap/snapshot**', async route => {
    const url = new URL(route.request().url());
    url.searchParams.set('preferred_project_id', project.id);
    const response = await route.fetch({url: url.toString()});
    const snapshot = await response.json();
    snapshot.labels = [];
    await route.fulfill({response, json: snapshot});
  });
  await page.route(`**/api/v12/projects/${project.id}/labels`, async route => {
    if (route.request().method() !== 'GET') return route.continue();
    labelGets += 1;
    await labelGate;
    const authoritative = cachedLabels.map(label => (
      label.code === 'person' ? {...label, display_name: '人员（权威）'} : label
    ));
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({items: authoritative}),
    });
  });
  await page.addInitScript(({projectId, labels}) => {
    localStorage.setItem('mc_train_ui_state_v34', JSON.stringify({page: '数据集'}));
    localStorage.setItem(`mc_label_schema_v1:${projectId}`, JSON.stringify({
      ts: Date.now() - 3 * 60 * 1000,
      items: labels,
    }));
  }, {projectId: project.id, labels: cachedLabels});

  await page.goto('/');
  await page.getByRole('button', {name: /数据集/}).click();
  await page.getByRole('button', {name: /已处理/}).click();
  const card = page.locator('.data412-card', {hasText: 'cached-labels.bmp'});
  await expect(card).toBeVisible();
  await card.getByRole('button', {name: '标注'}).click();

  const dialog = page.getByRole('dialog', {name: '图片标注工作台', exact: true});
  await expect(dialog).toBeVisible({timeout: 1_000});
  const selector = dialog.getByLabel('绘制标签');
  await expect(selector).toBeVisible();
  await expect(selector.locator('option')).toHaveText(['人员 · person', '车辆 · vehicle']);
  await expect.poll(() => labelGets).toBe(1);

  releaseLabels();
  await expect(selector.locator('option')).toHaveText(['人员（权威） · person', '车辆 · vehicle'], {timeout: 5_000});
  expect(await page.evaluate(projectId => {
    const cached = JSON.parse(localStorage.getItem(`mc_label_schema_v1:${projectId}`) || 'null');
    return cached?.items?.find(label => label.code === 'person')?.display_name || null;
  }, project.id)).toBe('人员（权威）');
});


test('image-first annotation workspace keeps one class picker and explicit collapsed review at every viewport', async ({page, request}, testInfo) => {
  const project = await createMaterialProject(request, `标注冲突复核布局-${Date.now()}`);
  const image = await uploadImage(request, project.id, 'review-layout.bmp', [72, 132, 198]);
  await request.post(`/api/v52/projects/${project.id}/images/mark-ready`, {data: {image_ids: [image.id]}});
  await selectProject(page, project.id);
  await page.goto('/');
  await page.getByRole('button', {name: /数据集/}).click();
  await page.getByRole('button', {name: /已处理/}).click();
  await page.locator('.data412-card', {hasText: 'review-layout.bmp'}).getByRole('button', {name: '标注'}).click();
  const dialog = page.getByRole('dialog', {name: '图片标注工作台', exact: true});
  const review = dialog.locator('#ann420ReviewPanel');
  await expect(review).toHaveJSProperty('open', false);
  await expect(review.locator('summary')).toContainText('未检查类别');
  await expect(dialog.getByLabel('绘制标签')).toHaveCount(1);
  await expect(dialog.locator('.ann420-inspector #ann420Label')).toBeVisible();
  await expect(dialog.locator('#annLabels [data-ann-label-code]')).toHaveCount(2);
  const before = await (await request.get(`/api/projects/${project.id}/annotations/${image.id}`)).json();
  await review.locator('summary').click();
  await expect(review.locator('input:checked')).toHaveCount(0);
  const after = await (await request.get(`/api/projects/${project.id}/annotations/${image.id}`)).json();
  expect(after.annotation_scope).toEqual(before.annotation_scope);
  await review.locator('summary').click();
  await page.emulateMedia({reducedMotion: 'reduce'});
  for (const [width, height] of [[1920,1080],[1440,900],[1366,768],[375,812]]) {
    await page.setViewportSize({width,height});
    await dialog.locator('#annImg').scrollIntoViewIfNeeded();
    await dialog.getByRole('button', {name:'适应窗口',exact:true}).click();
    const geometry = await dialog.evaluate(el => {
      const canvas=el.querySelector('.ann-canvas-wrap').getBoundingClientRect();
      const image=el.querySelector('#annImg').getBoundingClientRect();
      return {canvasWidth:canvas.width,canvasHeight:canvas.height,imageWidth:image.width,pageWidth:document.documentElement.scrollWidth};
    });
    expect(geometry.pageWidth).toBeLessThanOrEqual(width);
    expect(geometry.canvasWidth).toBeGreaterThan(width > 1000 ? width * .48 : 280);
    expect(geometry.canvasHeight).toBeGreaterThan(width > 1000 ? 400 : 240);
    expect(geometry.imageWidth).toBeGreaterThan(Math.min(geometry.canvasWidth * .65, 390));
    expect(geometry.imageWidth).toBeLessThan(geometry.canvasWidth);
    const fitZoom = await dialog.locator('#zoomText').textContent();
    await dialog.getByTitle('放大', {exact:true}).click();
    expect(parseInt(await dialog.locator('#zoomText').textContent())).toBeGreaterThanOrEqual(parseInt(fitZoom));
    await dialog.getByRole('button', {name:'适应窗口',exact:true}).click();
    await page.screenshot({path:testInfo.outputPath(`annotation-workspace-${width}.png`)});
  }
});

test('professional annotation workbench survives repeated open-close cycles and keeps essential controls visible at 1366x768', async ({page, request}) => {
  await page.setViewportSize({width: 1366, height: 768});
  const project = await createMaterialProject(request, `标注台稳定性-${Date.now()}`);
  const image = await uploadImage(request, project.id, 'workbench-stability.bmp', [72, 132, 198]);
  await request.post(`/api/v52/projects/${project.id}/images/mark-ready`, {
    data: {image_ids: [image.id]}
  });
  await selectProject(page, project.id);

  await page.goto('/');
  await page.getByRole('button', {name: /数据集/}).click();
  await page.getByRole('button', {name: /已处理/}).click();
  const card = page.locator('.data412-card', {hasText: 'workbench-stability.bmp'});
  await expect(card).toBeVisible();

  const dialog = page.getByRole('dialog', {name: '图片标注工作台', exact: true});
  for (let cycle = 0; cycle < 20; cycle += 1) {
    await card.getByRole('button', {name: '标注'}).click();
    await expect(dialog).toBeVisible();
    await expect(dialog.locator('#annSaveState')).toHaveText('已保存');
    await dialog.getByRole('button', {name: '关闭', exact: true}).click();
    await expect(dialog).toBeHidden();
  }

  await card.getByRole('button', {name: '标注'}).click();
  await expect(dialog).toBeVisible();
  await expect(dialog.locator('#annSaveState')).toHaveText('已保存');

  await dialog.locator('#ann420ReviewPanel > summary').click();
  const essential = [
    dialog.getByRole('button', {name: '保存并继续', exact: true}),
    dialog.locator('#ann420SaveReview'),
    dialog.getByRole('button', {name: '← 上一张', exact: true}),
    dialog.getByRole('button', {name: '下一张 →', exact: true}),
    dialog.getByLabel('绘制标签'),
    dialog.getByRole('button', {name: '撤销', exact: true}),
    dialog.getByRole('button', {name: '重做', exact: true}),
    dialog.getByRole('button', {name: '删除框', exact: true}),
    dialog.getByRole('button', {name: '100%', exact: true}),
    dialog.getByRole('button', {name: '适应窗口', exact: true}),
    dialog.locator('#annLabels'),
    dialog.locator('#annBoxes'),
  ];
  for (const control of essential) {
    await expect(control).toBeVisible();
    const rect = await control.boundingBox();
    expect(rect).not.toBeNull();
    expect(rect.x).toBeGreaterThanOrEqual(0);
    expect(rect.y).toBeGreaterThanOrEqual(0);
    expect(rect.x + rect.width).toBeLessThanOrEqual(1366);
    expect(rect.y + rect.height).toBeLessThanOrEqual(768);
  }

  await expect(dialog.locator('#annStage svg.a9s-annotationlayer')).toHaveCount(1);
  const imageBox = await dialog.locator('#annImg').boundingBox();
  expect(imageBox).not.toBeNull();
  await page.mouse.move(imageBox.x + imageBox.width * 0.2, imageBox.y + imageBox.height * 0.2);
  await page.mouse.down();
  await page.mouse.move(imageBox.x + imageBox.width * 0.7, imageBox.y + imageBox.height * 0.7, {steps: 5});
  await page.mouse.up();
  await expect(dialog.locator('#annStage .a9s-annotation:is([data-id],.selected)')).toHaveCount(1);
  await expect(dialog.locator('#annBoxes [data-ann-box-key]')).toHaveCount(1);

  await page.setViewportSize({width: 1920, height: 1080});
  await expect(dialog).toBeVisible();
  const desktopCard = await page.locator('.annotation-workbench-modal').boundingBox();
  const desktopCanvas = await dialog.locator('.ann-canvas-wrap').boundingBox();
  const desktopInspector = await dialog.locator('.ann420-inspector').boundingBox();
  expect(desktopCard).not.toBeNull();
  expect(desktopCanvas).not.toBeNull();
  expect(desktopInspector).not.toBeNull();
  expect(desktopCard.width).toBeLessThanOrEqual(1880);
  expect(desktopCard.height).toBeLessThanOrEqual(1080-24);
  expect(desktopCard.x).toBeGreaterThanOrEqual(12);
  expect(desktopCard.y).toBeGreaterThanOrEqual(12);
  expect(desktopCanvas.width).toBeGreaterThan(600);
  expect(desktopCanvas.height).toBeGreaterThan(400);
  expect(desktopInspector.x + desktopInspector.width).toBeLessThanOrEqual(1920);
});


test('closing the base annotation workbench persists dirty boxes before teardown', async ({page, request}) => {
  const project = await createMaterialProject(request, `标注关闭保存-${Date.now()}`);
  const image = await uploadImage(request, project.id, 'close-save.bmp', [80, 150, 210]);
  await request.post(`/api/v52/projects/${project.id}/images/mark-ready`, {
    data: {image_ids: [image.id]}
  });
  await selectProject(page, project.id);

  await page.goto('/');
  await page.getByRole('button', {name: /数据集/}).click();
  await page.getByRole('button', {name: /已处理/}).click();
  const card = page.locator('.data412-card', {hasText: 'close-save.bmp'});
  await card.getByRole('button', {name: '标注'}).click();

  const dialog = page.getByRole('dialog', {name: '图片标注工作台', exact: true});
  await expect(dialog).toBeVisible();
  await expect(dialog.locator('#annStage svg.a9s-annotationlayer')).toHaveCount(1);
  const imageBox = await dialog.locator('#annImg').boundingBox();
  expect(imageBox).not.toBeNull();
  await page.mouse.move(imageBox.x + imageBox.width * 0.2, imageBox.y + imageBox.height * 0.2);
  await page.mouse.down();
  await page.mouse.move(imageBox.x + imageBox.width * 0.7, imageBox.y + imageBox.height * 0.7, {steps: 4});
  await page.mouse.up();
  await expect(dialog.locator('#annSaveState')).toHaveText('未保存');

  await dialog.getByRole('button', {name: '关闭', exact: true}).click();
  await expect(dialog).toBeHidden();

  const saved = await request.get(`/api/projects/${project.id}/annotations/${image.id}`);
  expect(saved.ok()).toBe(true);
  const body = await saved.json();
  expect(body.annotation?.boxes || []).toHaveLength(1);
  expect(body.annotation?.annotation_state).toBe('annotated');
});

test('batch annotation requires explicit label review before confirming consecutive empty images', async ({page, request}) => {
  const project = await createMaterialProject(request, `连续空标注-${Date.now()}`);
  const first = await uploadImage(request, project.id, 'queue-one.bmp', [90, 120, 180]);
  const second = await uploadImage(request, project.id, 'queue-two.bmp', [180, 120, 90]);
  await request.post(`/api/v52/projects/${project.id}/images/mark-ready`, {
    data: {image_ids: [first.id, second.id]}
  });
  await selectProject(page, project.id);

  await page.goto('/');
  await page.getByRole('button', {name: /数据集/}).click();
  await page.getByRole('button', {name: /已处理/}).click();
  const cards = page.locator('.data412-card');
  await cards.filter({hasText: 'queue-one.bmp'}).getByRole('checkbox').check();
  await cards.filter({hasText: 'queue-two.bmp'}).getByRole('checkbox').check();
  await page.locator('#materialBulk549').getByRole('button', {name: '人工标注',exact:true}).click();

  const dialog = page.getByRole('dialog', {name: '图片标注工作台', exact: true});
  await expect(dialog.getByText('1 / 2', {exact: true})).toBeVisible();
  await expect(dialog.locator('#ann420Filename')).toHaveText('queue-one.bmp');

  const firstConfirm = dialog.locator('#ann420SaveReview');
  await expect(firstConfirm).toHaveText('确认本图无目标');
  await expect(firstConfirm).toBeDisabled();
  const firstPending = dialog.locator('#ann420PendingLabels input[type="checkbox"]');
  await expect(firstPending).toHaveCount(2);
  await expect(firstPending.nth(0)).not.toBeChecked();
  await expect(firstPending.nth(1)).not.toBeChecked();
  await dialog.locator('#ann420ReviewPanel > summary').click();
  await dialog.getByRole('button', {name: '显式全选未检查类别', exact: true}).click();
  await firstConfirm.click();
  await expect(dialog.getByRole('button', {name: '✓ 已确认负样本'})).toBeVisible();
  await dialog.locator('#ann420Next').click();

  await expect(dialog.getByText('2 / 2', {exact: true})).toBeVisible();
  await expect(dialog.locator('#ann420Filename')).toHaveText('queue-two.bmp');
  const secondConfirm = dialog.locator('#ann420SaveReview');
  await expect(secondConfirm).toHaveText('确认本图无目标');
  await expect(secondConfirm).toBeDisabled();
  const secondPending = dialog.locator('#ann420PendingLabels input[type="checkbox"]');
  await expect(secondPending).toHaveCount(2);
  await expect(secondPending.nth(0)).not.toBeChecked();
  await expect(secondPending.nth(1)).not.toBeChecked();
  if(!await dialog.locator('#ann420ReviewPanel').evaluate(el=>el.open))await dialog.locator('#ann420ReviewPanel > summary').click();
  await dialog.getByRole('button', {name: '显式全选未检查类别', exact: true}).click();
  await secondConfirm.click();
  await expect(dialog.getByRole('button', {name: '✓ 已确认负样本'})).toBeVisible();

  for (const image of [first, second]) {
    const response = await request.get(`/api/projects/${project.id}/annotations/${image.id}`);
    expect(response.ok()).toBeTruthy();
    const annotation = await response.json();
    expect(annotation.boxes).toEqual([]);
    expect(annotation.annotation_state).toBe('confirmed_empty');
    expect(annotation.annotation_scope).toEqual(['person', 'vehicle']);
  }
});

test('late annotation response cannot replace the newer image in the stable workbench', async ({page, request}) => {
  const project = await createMaterialProject(request, `标注竞态-${Date.now()}`);
  const first = await uploadImage(request, project.id, 'stale-one.bmp', [75, 130, 190]);
  const second = await uploadImage(request, project.id, 'stale-two.bmp', [190, 130, 75]);
  await request.post(`/api/v52/projects/${project.id}/images/mark-ready`, {
    data: {image_ids: [first.id, second.id]}
  });
  await selectProject(page, project.id);

  let releaseFirst;
  const firstGate = new Promise(resolve => { releaseFirst = resolve; });
  let firstSeenResolve;
  const firstSeen = new Promise(resolve => { firstSeenResolve = resolve; });
  let delayed = false;
  await page.route(`**/api/projects/${project.id}/annotations/*`, async route => {
    const req = route.request();
    if (req.method() === 'GET' && new URL(req.url()).pathname.endsWith(`/annotations/${first.id}`) && !delayed) {
      delayed = true;
      firstSeenResolve();
      await firstGate;
    }
    await route.continue();
  });

  await page.goto('/');
  await page.getByRole('button', {name: /数据集/}).click();
  await page.getByRole('button', {name: /已处理/}).click();
  const cards = page.locator('.data412-card');
  await cards.filter({hasText: 'stale-one.bmp'}).getByRole('checkbox').check();
  await cards.filter({hasText: 'stale-two.bmp'}).getByRole('checkbox').check();
  await page.locator('#materialBulk549').getByRole('button', {name: '人工标注',exact:true}).click();

  await firstSeen;
  const dialog = page.getByRole('dialog', {name: '图片标注工作台', exact: true});
  await expect(dialog.locator('#ann420Filename')).toHaveText('stale-one.bmp');
  await dialog.locator('#ann420Next').click();
  await expect(dialog.locator('#ann420Filename')).toHaveText('stale-two.bmp');
  await expect(dialog.locator('#annSaveState')).toHaveText('已保存');

  const lateResponse = page.waitForResponse(res =>
    res.request().method() === 'GET' &&
    new URL(res.url()).pathname.endsWith(`/annotations/${first.id}`)
  );
  releaseFirst();
  await lateResponse;
  await expect(dialog.locator('#ann420Filename')).toHaveText('stale-two.bmp');
  await expect(dialog.getByText('2 / 2', {exact: true})).toBeVisible();
});

test('material filters come from the label library and unchecked data exposes independent annotation actions', async ({page, request}) => {
  const project = await createMaterialProject(request, `素材筛选-${Date.now()}`);
  const person = await uploadImage(request, project.id, 'person.bmp', [180, 70, 70]);
  const vehicle = await uploadImage(request, project.id, 'vehicle.bmp', [70, 90, 180]);
  await uploadImage(request, project.id, 'unprocessed.bmp', [80, 170, 90]);
  for (const [image, classId, label] of [[person, 0, 'person'], [vehicle, 1, 'vehicle']]) {
    const response = await request.post(`/api/projects/${project.id}/annotations/${image.id}`, {
      data: {boxes: [{class_id: classId, label, x1: 10, y1: 10, x2: 70, y2: 60}],
        expected_version: image.annotation_version, source_content_sha256: image.content_sha256}
    });
    expect(response.ok()).toBeTruthy();
  }
  await selectProject(page, project.id);

  await page.goto('/');
  await page.getByRole('button', {name: /数据集/}).click();
  await page.getByRole('button', {name: '未检查',exact:true}).click();
  await page.locator('.data412-card').filter({hasText:'unprocessed.bmp'}).getByRole('checkbox').check();
  await expect(page.locator('#materialBulk549').getByRole('button',{name:'人工标注',exact:true})).toBeVisible();
  await expect(page.locator('#materialBulk549').getByRole('button',{name:'AI预标注',exact:true})).toBeVisible();
  await expect(page.locator('#materialBulk549').getByRole('button',{name:'质量检查',exact:true})).toBeVisible();
  await page.getByRole('button', {name: /已处理/}).click();
  await page.locator('details.material-filters549 > summary').click();
  const labelSearch=page.getByRole('textbox',{name:'搜索素材标签'});
  await labelSearch.fill('person');
  await expect(page.locator('.data426-chips [data-label-code="person"]')).toBeVisible();
  await page.locator('.data426-chips [data-label-code="person"]').click();
  await page.getByRole('textbox',{name:'搜索素材标签'}).fill('vehicle');
  await expect(page.locator('.data426-chips [data-label-code="vehicle"]')).toBeVisible();
  await page.locator('.data426-chips [data-label-code="vehicle"]').click();
  await expect(page.locator('.data412-card')).toHaveCount(2);
});

test('single and multi-image uploads always end with cleaning decisions', async ({page, request}) => {
  const pageErrors = [];
  page.on('pageerror', error => pageErrors.push(error.message));
  const project = await createMaterialProject(request, `上传决策-${Date.now()}`);
  await selectProject(page, project.id);
  await page.goto('/');
  await page.getByRole('button', {name: /数据集/}).click();

  await page.locator('.data426-head button[onclick="openDataUpload426()"]').click();
  await page.locator('#up426Images').setInputFiles({
    name: 'single.bmp', mimeType: 'image/bmp', buffer: bmp(100, 80, [80, 120, 210])
  });
  const workspace=page.locator('[data-upload-confirmation]');
  await expect(workspace.getByRole('heading',{name:'完成图片上传'})).toBeVisible();
  await expect(workspace.locator('.uc-summary')).toContainText('成功入库 1 张');
  await expect(workspace.locator('.uc-grid article')).toHaveCount(1);
  await workspace.locator('input[name="uc-kind"][value="positive"]').check();
  await workspace.locator('[data-uc-label="person"]').check();
  const readyTaskRequest=page.waitForRequest(req=>req.method()==='POST'&&/\/upload-batches\/[^/]+\/decisions$/.test(new URL(req.url()).pathname));
  await workspace.locator('[data-upload-action=all]').check();
  await workspace.getByRole('button',{name:'确定并进入标注',exact:true}).click();
  const submittedReadyTask=await readyTaskRequest;
  const readyPayload=submittedReadyTask.postDataJSON();
  expect(readyPayload.clean_image_ids).toEqual([]);
  expect(readyPayload.ready_image_ids).toHaveLength(1);
  await expect(page.locator('.ann420-stable')).toBeVisible();
  const readyReceipt=await(await request.get(new URL(submittedReadyTask.url()).pathname.replace(/\/decisions$/,''))).json();
  expect(readyReceipt.items[0].decision).toBe('ready');
  expect(readyReceipt.items[0].image.annotation_state).toBe('unannotated');
  await page.evaluate(()=>window.closeModal());
  await workspace.getByRole('button',{name:'稍后处理',exact:true}).click();

  await page.locator('.data426-head button[onclick="openDataUpload426()"]').click();
  await page.locator('#up426Images').setInputFiles([
    {name:'multi-one.bmp',mimeType:'image/bmp',buffer:bmp(100,80,[160,80,80])},
    {name:'multi-two.bmp',mimeType:'image/bmp',buffer:bmp(100,80,[80,160,80])}
  ]);
  await expect(workspace.locator('.uc-summary')).toContainText('成功入库 2 张');
  await expect(workspace.locator('.uc-grid article')).toHaveCount(2);
  await workspace.locator('input[name="uc-kind"][value="positive"]').check();
  await workspace.locator('[data-uc-label="person"]').check();
  await workspace.locator('[data-upload-action=all]').check();
  const cleanResponse=page.waitForResponse(res=>res.request().method()==='POST'&&/\/upload-batches\/[^/]+\/decisions$/.test(new URL(res.url()).pathname));
  await workspace.getByRole('button',{name:'清洗后继续',exact:true}).click();
  const clean=await cleanResponse;expect(clean.ok()).toBeTruthy();
  const payload=clean.request().postDataJSON();
  expect(payload.clean_image_ids).toHaveLength(2);expect(payload.ready_image_ids).toEqual([]);
  const cleaned=await clean.json();expect(cleaned.clean_task_id).toBeTruthy();
  expect(cleaned.items.every(item=>item.decision==='clean')).toBe(true);
  await expect(workspace.getByRole('button',{name:'查看清洗进度'})).toHaveCount(2);
  expect(pageErrors).toEqual([]);
});


test('label management create and edit stay page-scoped without loading the full material pool', async ({page, request}) => {
  const project = await createMaterialProject(request, `标签管理-${Date.now()}`);
  await selectProject(page, project.id);

  let usageGets = 0;
  const countUsage = req => {
    if (req.method() !== 'GET') return;
    const url = new URL(req.url());
    if (url.pathname === `/api/v54/projects/${project.id}/label-schema`) usageGets += 1;
  };
  page.on('request', countUsage);

  await page.goto('/');
  await page.getByRole('button', {name: /标签管理/}).click();
  await expect(page.locator('.label414-shell')).toBeVisible();
  await expect.poll(() => usageGets).toBeGreaterThan(0);
  await expect.poll(() => page.evaluate(() => Number(state.label414UsageLoadedAt || 0))).toBeGreaterThan(0);
  const firstVisitUsageGets = usageGets;

  await page.evaluate(() => window.setPage('工作台'));
  await expect(page.locator('#title')).toContainText('总览');
  await page.evaluate(() => window.setPage('标签管理'));
  await expect(page.locator('.label414-shell')).toBeVisible();
  await page.waitForTimeout(150);
  expect(usageGets).toBe(firstVisitUsageGets);

  const saveRequests = [];
  const capture = req => {
    const url = new URL(req.url());
    if (url.pathname.startsWith('/api/')) saveRequests.push(`${req.method()} ${url.pathname}${url.search}`);
  };
  page.on('request', capture);

  await page.getByRole('button', {name: '＋ 新建标签'}).click();
  let dialog = page.getByRole('dialog', {name: '新建标签'});
  await expect(dialog).toBeVisible();
  await dialog.locator('#label414Code').fill('helmet');
  await dialog.locator('#label414Cn').fill('安全帽');
  await dialog.locator('#label414Aliases').fill('toukui1、toukui2');
  await dialog.locator('#label414Hotkey').fill('3');
  await dialog.getByRole('button', {name: '保存', exact: true}).click();

  await expect(dialog).toBeHidden();
  const row = page.locator('.label414-row', {hasText: 'helmet'}).last();
  await expect(row).toBeVisible();
  await expect(row).toContainText('安全帽');
  await expect(row).toContainText('toukui1');
  await expect(row).toContainText('toukui2');

  expect(saveRequests.some(value =>
    value.startsWith(`GET /api/projects/${project.id}/images`)
  )).toBe(false);

  let releaseUsageRefresh;
  const usageRefreshGate = new Promise(resolve => { releaseUsageRefresh = resolve; });
  let heldUsageRefresh = false;
  await page.route(`**/api/v54/projects/${project.id}/label-schema`, async route => {
    if (route.request().method() !== 'GET' || heldUsageRefresh) return route.continue();
    heldUsageRefresh = true;
    await usageRefreshGate;
    await route.continue();
  });

  await row.getByRole('button', {name: '编辑'}).click();
  dialog = page.getByRole('dialog', {name: '编辑标签'});
  await expect(dialog).toBeVisible();
  await expect(dialog.locator('#label414Code')).toHaveValue('helmet');
  await expect(dialog.locator('#label414Cn')).toHaveValue('安全帽');
  await dialog.locator('#label414Cn').fill('安全头盔');
  await dialog.locator('#label414Aliases').fill('toukui1、helmet_old');
  const editResponses = [];
  const observeEditResponse = response => {
    const url = new URL(response.url());
    if (response.request().method() === 'PUT' &&
        url.pathname.startsWith(`/api/v12/projects/${project.id}/labels/`)) {
      editResponses.push(response);
    }
  };
  page.on('response', observeEditResponse);
  await dialog.getByRole('button', {name: '保存', exact: true}).click();

  try {
    await expect(dialog).toBeHidden();
  } catch (error) {
    const responseDetails = await Promise.all(editResponses.map(async response => ({
      status: response.status(),
      body: (await response.text().catch(() => 'body unavailable')).slice(0, 1000),
    })));
    const toast = await page.locator('#toast').textContent().catch(() => '');
    throw new Error(`${error.message}\n编辑标签 PUT 反馈: ${JSON.stringify(responseDetails)}；页面提示: ${toast}`);
  } finally {
    page.off('response', observeEditResponse);
  }
  const edited = page.locator('.label414-row', {hasText: 'helmet'}).last();
  await expect(edited).toContainText('安全头盔');
  await expect(edited).toContainText('helmet_old');
  await expect.poll(() => heldUsageRefresh).toBe(true);
  releaseUsageRefresh();
  await page.unroute(`**/api/v54/projects/${project.id}/label-schema`);

  const labelsResponse = await request.get(`/api/v12/projects/${project.id}/labels`);
  expect(labelsResponse.ok()).toBeTruthy();
  const labels = (await labelsResponse.json()).items || [];
  const helmet = labels.find(item => item.code === 'helmet');
  expect(helmet).toBeTruthy();
  expect(helmet.display_name).toBe('安全头盔');
  expect(helmet.aliases).toContain('helmet_old');

  page.off('request', capture);
  page.off('request', countUsage);
});


test('previous and next navigation auto-save the current annotation', async ({page, request}) => {
  const project = await createMaterialProject(request, `标注前后切换-${Date.now()}`);
  const first = await uploadImage(request, project.id, 'nav-one.bmp', [70, 120, 200]);
  const second = await uploadImage(request, project.id, 'nav-two.bmp', [200, 120, 70]);
  await request.post(`/api/v52/projects/${project.id}/images/mark-ready`, {
    data: {image_ids: [first.id, second.id]}
  });
  await selectProject(page, project.id);

  await page.goto('/');
  await page.getByRole('button', {name: /数据集/}).click();
  await page.getByRole('button', {name: /已处理/}).click();
  const cards = page.locator('.data412-card');
  await cards.filter({hasText: 'nav-one.bmp'}).getByRole('checkbox').check();
  await cards.filter({hasText: 'nav-two.bmp'}).getByRole('checkbox').check();
  await page.locator('#materialBulk549').getByRole('button', {name: '人工标注',exact:true}).click();

  const dialog = page.getByRole('dialog', {name: '图片标注工作台', exact: true});
  await expect(dialog.locator('#ann420Filename')).toHaveText('nav-one.bmp');
  await expect(dialog.locator('#annStage svg.a9s-annotationlayer')).toHaveCount(1);
  const imageBox = await dialog.locator('#annImg').boundingBox();
  expect(imageBox).not.toBeNull();
  await page.mouse.move(imageBox.x + imageBox.width * 0.2, imageBox.y + imageBox.height * 0.2);
  await page.mouse.down();
  await page.mouse.move(imageBox.x + imageBox.width * 0.7, imageBox.y + imageBox.height * 0.7, {steps: 4});
  await page.mouse.up();
  await expect(dialog.locator('#annStage .a9s-annotation:is([data-id],.selected)')).toHaveCount(1);
  await expect(dialog.locator('#annSaveState')).toHaveText('未保存');

  await dialog.locator('#ann420Next').click();
  await expect(dialog.locator('#ann420Filename')).toHaveText('nav-two.bmp');
  await expect(dialog.getByText('2 / 2', {exact: true})).toBeVisible();

  const savedResponse = await request.get(`/api/projects/${project.id}/annotations/${first.id}`);
  expect(savedResponse.ok()).toBeTruthy();
  const saved = await savedResponse.json();
  expect(saved.boxes).toHaveLength(1);

  await dialog.locator('#ann420Prev').click();
  await expect(dialog.locator('#ann420Filename')).toHaveText('nav-one.bmp');
  await expect(dialog.getByText('1 / 2', {exact: true})).toBeVisible();
  await expect(dialog.locator('#annStage .a9s-annotation:is([data-id],.selected)')).toHaveCount(1);
  await expect(dialog.locator('#annSaveState')).toHaveText('已保存');
});

test('a stale annotation tab cannot replace the formal GT saved by another tab', async ({page, context, request}, info) => {
  const project = await createMaterialProject(request, `标注跨标签页-${Date.now()}`);
  const image = await uploadImage(request, project.id, 'annotation-cas.bmp', [38, 113, 192]);
  const ready = await request.post(`/api/v52/projects/${project.id}/images/mark-ready`, {data: {image_ids: [image.id]}});
  expect(ready.ok()).toBe(true);
  await selectProject(page, project.id);

  const other = await context.newPage();
  async function open(tab) {
    await tab.goto('/');
    await tab.getByRole('button', {name: /数据集/}).click();
    await tab.getByRole('button', {name: /已处理/}).click();
    await tab.locator('.data412-card', {hasText: image.filename}).getByRole('button', {name: '标注'}).click();
    const dialog = tab.getByRole('dialog', {name: '图片标注工作台', exact: true});
    await expect(dialog.locator('#annSaveState')).toHaveText('已保存');
    await expect(dialog.locator('#annStage svg.a9s-annotationlayer')).toHaveCount(1);
    return dialog;
  }
  async function draw(tab, dialog, start, end) {
    const viewport = await annotationBounds(dialog.locator('#annImg'));
    await tab.mouse.move(viewport.x + viewport.width * start, viewport.y + viewport.height * start);
    await tab.mouse.down();
    await tab.mouse.move(viewport.x + viewport.width * end, viewport.y + viewport.height * end, {steps: 4});
    await tab.mouse.up();
    await expect(dialog.locator('#annSaveState')).toHaveText('未保存');
  }
  const primary = await open(page);
  const stale = await open(other);
  const endpoint = `/api/projects/${project.id}/annotations/${image.id}`;
  const read = async () => {
    const response = await request.get(endpoint);
    expect(response.ok()).toBe(true);
    return response.json();
  };
  const observeWrite = tab => tab.waitForResponse(response =>
    response.request().method() === 'POST' && new URL(response.url()).pathname === endpoint);

  await draw(other, stale, .52, .86);
  await draw(page, primary, .18, .46);
  const shapes = primary.locator('#annStage .a9s-annotation:is([data-id],.selected)');
  await page.keyboard.press('Control+z');
  await expect(shapes).toHaveCount(0);
  await page.keyboard.press('Control+Shift+z');
  await expect(shapes).toHaveCount(1);
  const accepted = observeWrite(page);
  await primary.getByRole('button', {name: '保存并继续'}).click();
  const firstWrite = await accepted;
  expect(firstWrite.ok(), await firstWrite.text()).toBe(true);
  const original = await read();
  expect(original.boxes).toHaveLength(1);

  const rejected = observeWrite(other);
  await stale.getByRole('button', {name: '保存并继续'}).click();
  const staleWrite = await rejected;
  expect(staleWrite.status()).toBe(409);
  expect(staleWrite.request().postDataJSON().expected_version).toBe(firstWrite.request().postDataJSON().expected_version);
  expect(staleWrite.request().postDataJSON().source_content_sha256).toBe(image.content_sha256);
  expect(await read()).toMatchObject({boxes: original.boxes, version: original.version});
  await other.screenshot({path: info.outputPath('annotation-formal-gt-conflict.png'), animations: 'disabled'});
});

test('Vue formal annotation keeps the material sample kind and dataset', async ({page, request}, info) => {
  const project = await createMaterialProject(request, `标注队列样本范围-${Date.now()}`);
  const positive = await uploadImage(request, project.id, 'positive-scope.bmp', [40, 70, 110]);
  const negative = await uploadImage(request, project.id, 'negative-scope.bmp', [61, 89, 117]);
  await uploadImage(request, project.id, 'unmarked-scope.bmp', [66, 91, 121]);
  for (const [image, boxes] of [[positive, [{class_id:0,label:'person',x1:18,y1:14,x2:72,y2:64}]], [negative, []]]) {
    const response = await request.post(`/api/projects/${project.id}/annotations/${image.id}`, {data:{
      boxes, annotation_state:boxes.length ? 'annotated' : 'confirmed_empty', reviewed_label_codes:['person'],
      expected_version:image.annotation_version, source_content_sha256:image.content_sha256,
    }});
    expect(response.ok(), await response.text()).toBe(true);
  }
  const library = `/app/#/projects/${project.id}/materials?sample_kind=positive&dataset_id=default`;
  await page.goto(library);
  await expect(page.locator('.material-card')).toHaveCount(1);
  await page.getByRole('button', {name:'预览 positive-scope.bmp', exact:true}).click();
  const drawer = page.locator('.el-dialog').filter({has:page.locator('.detail-overview')});
  const readQueue = page.waitForRequest(req => new URL(req.url()).pathname === `/api/v61/projects/${project.id}/materials`);
  await drawer.getByRole('button', {name:'标注', exact:true}).click();
  const query = new URL((await readQueue).url()).searchParams;
  expect(query.get('sample_kind')).toBe('positive');
  expect(query.get('dataset_id')).toBe('default');
  const queue = page.locator('.queue-list button');
  await expect(queue).toHaveCount(1);
  await expect(queue.first()).toHaveAccessibleName('positive-scope.bmp');
  const editor = page.getByRole('region', {name:'正式人工标注编辑'});
  const saved = page.waitForResponse(res => res.request().method() === 'POST' &&
    new URL(res.url()).pathname === `/api/projects/${project.id}/annotations/${positive.id}`);
  await editor.locator('.editor-objects article select').selectOption('vehicle');
  expect((await saved).ok()).toBe(true);
  await expect(editor.getByText('已自动保存正式标注', {exact:true})).toBeVisible();
  await expect(queue).toHaveCount(1);
  await page.getByRole('button', {name:'返回素材库', exact:true}).click();
  await expect(page).toHaveURL(/materials\?.*sample_kind=positive.*dataset_id=default/);
  await expect(drawer.getByRole('heading', {name:'positive-scope.bmp'})).toBeVisible();
  await drawer.getByRole('button', {name:'关闭', exact:true}).click();
  await expect(page.locator('.material-card')).toHaveCount(1);
  await page.screenshot({path:info.outputPath('material-positive-return.png'), animations:'disabled'});
});

test('desktop Vue opens the exact selected annotation queue and restores selection',async({page,request},info)=>{
  const project=await createMaterialProject(request,`选择后直接标注-${Date.now()}`);
  const photo=await request.post(`/api/projects/${project.id}/images`,{multipart:{dataset_id:'default',files:{
    name:'pick-first.jpg',mimeType:'image/jpeg',
    buffer:readFileSync('frontend/tests/fixtures/mother-model-evaluation-nasa-astronaut.jpg'),
  }}});
  expect(photo.ok(),await photo.text()).toBe(true);
  const first=(await photo.json()).uploaded[0];
  const second=await uploadImage(request,project.id,'pick-second.bmp',[81,95,130]);
  const outside=await uploadImage(request,project.id,'pick-outside.bmp',[101,95,130]);
  const seeded=await request.post(`/api/projects/${project.id}/annotations/${first.id}`,{
    data:{boxes:[{class_id:0,label:'person',x1:18,y1:14,x2:72,y2:64}],
      expected_version:first.annotation_version,source_content_sha256:first.content_sha256}
  });
  expect(seeded.ok(),await seeded.text()).toBe(true);
  const annotationUrl=`/api/projects/${project.id}/annotations/${first.id}`;
  const readFormal=async()=>{const response=await request.get(annotationUrl);expect(response.ok(),await response.text()).toBe(true);return response.json()};
  const initialGT=await readFormal();
  expect(initialGT.annotation_state).toBe('annotated');
  expect(initialGT.version).toBeGreaterThanOrEqual(1);
  expect(initialGT.boxes).toHaveLength(1);
  expect(initialGT.boxes[0]).toMatchObject({class_id:0,label:'person'});
  const writesDuringBrowse=[];
  page.on('request',request=>{if(!['GET','HEAD'].includes(request.method()))writesDuringBrowse.push(request.method()+' '+new URL(request.url()).pathname)});
  await page.setViewportSize({width:1280,height:720});
  const path=`/app/#/projects/${project.id}/materials?query=pick&dataset_id=default`;
  await page.goto(path);
  const cards=page.locator('.material-card');
  await expect(cards).toHaveCount(3);
  await expect.poll(()=>cards.first().locator('img').evaluate(img=>img.naturalWidth)).toBeGreaterThan(0);
  const actions=page.locator('.result-tools');
  const bulk=page.locator('.material-bulk-bar');
  await expect(actions.getByRole('button',{name:'标注',exact:true})).toHaveCount(0);
  await page.screenshot({path:info.outputPath('r22-materials-unselected.png'),animations:'disabled'});
  for(const name of ['pick-first.jpg','pick-second.bmp']){
    const card=cards.filter({hasText:name});
    await card.hover();
    await card.locator('.el-checkbox').click();
  }
  await expect(bulk).toContainText('已选 2 张');
  await page.screenshot({path:info.outputPath('r22-materials-selected.png'),animations:'disabled'});
  const bulkAnnotate=bulk.getByRole('button',{name:'批量标注',exact:true});
  await bulkAnnotate.focus();
  let beforeAnnotateScroll=await page.evaluate(()=>({y:window.scrollY,max:Math.max(0,document.documentElement.scrollHeight-window.innerHeight)}));
  if(beforeAnnotateScroll.max>0){
    await page.evaluate(y=>window.scrollTo({top:y,behavior:'instant'}),Math.min(96,beforeAnnotateScroll.max));
    await expect.poll(()=>page.evaluate(()=>window.scrollY)).toBeGreaterThan(0);
    beforeAnnotateScroll=await page.evaluate(()=>({y:window.scrollY,max:Math.max(0,document.documentElement.scrollHeight-window.innerHeight)}));
  }
  if(beforeAnnotateScroll.y>0){
    expect(await page.evaluate(()=>window.scrollY)).toBe(beforeAnnotateScroll.y);
    await page.keyboard.press('Enter');
  }else{
    await bulkAnnotate.click();
  }
  const queue=page.getByRole('complementary').filter({has:page.getByRole('heading',{name:'素材队列'})});
  const items=page.locator('.queue-list button');
  await expect(items).toHaveCount(2);
  await expect(items.first()).toHaveAccessibleName('pick-first.jpg');
  await expect(items.last()).toHaveAccessibleName('pick-second.bmp');
  await expect(queue.getByRole('button',{name:'pick-outside.bmp'})).toHaveCount(0);
  const editor=page.getByRole('region',{name:'正式人工标注编辑'});
  await expect(editor).toBeVisible();
  await expect(editor.locator('.editor-world img')).toHaveAttribute('alt','pick-first.jpg');
  await expect.poll(()=>editor.locator('.editor-world img').evaluate(img=>img.naturalWidth)).toBeGreaterThan(100);
  const firstShapes=editor.locator('.editor-world .a9s-annotation[data-id]');
  await expect(firstShapes).toHaveCount(1);
  await expect(firstShapes).toBeVisible();
  await expect(editor).toContainText('1 个框');
  await expect(editor).toContainText(`标注版本 ${initialGT.version}`);
  await expect(editor.locator('.editor-objects article')).toHaveCount(1);
  await expect(editor.locator('.editor-objects article select')).toHaveValue('person');
  const originalQueue=page.url();
  await page.screenshot({path:info.outputPath('r22-annotation-queue.png'),animations:'disabled'});
  await page.screenshot({path:info.outputPath('material-annotation-formal-gt.png'),animations:'disabled'});
  await page.getByRole('button',{name:'下一张',exact:true}).click();
  await expect(page).toHaveURL(new RegExp(`image=${second.id}(?:&|$)`));
  await expect(editor.locator('.editor-world img')).toHaveCount(1);
  await expect(editor.locator('.editor-world img')).toHaveAttribute('alt','pick-second.bmp');
  await expect.poll(()=>editor.locator('.editor-world img').evaluate(img=>img.naturalWidth)).toBeGreaterThan(0);
  await expect(editor.locator('.editor-world .a9s-annotation[data-id]')).toHaveCount(0);
  await expect(editor.locator('.editor-objects article')).toHaveCount(0);
  await page.getByRole('button',{name:'上一张',exact:true}).click();
  await expect(page).toHaveURL(new RegExp(`image=${first.id}(?:&|$)`));
  expect(page.url()).toBe(originalQueue);
  await expect(editor.locator('.editor-world img')).toHaveCount(1);
  await expect(editor.locator('.editor-world img')).toHaveAttribute('alt','pick-first.jpg');
  await expect.poll(()=>editor.locator('.editor-world img').evaluate(img=>img.naturalWidth)).toBeGreaterThan(100);
  await expect(firstShapes).toHaveCount(1);
  await expect(firstShapes).toBeVisible();
  await expect(editor.locator('.editor-objects article select')).toHaveValue('person');
  await page.reload();
  await expect(items).toHaveCount(2);
  await expect(editor.locator('.editor-world img')).toHaveAttribute('alt','pick-first.jpg');
  await expect(editor.locator('.editor-world .a9s-annotation[data-id]')).toHaveCount(1);
  const savedResponse=page.waitForResponse(response=>response.request().method()==='POST'&&
    new URL(response.url()).pathname===annotationUrl);
  await editor.locator('.editor-objects article select').selectOption('vehicle');
  const save=await savedResponse;
  expect(save.ok(),await save.text()).toBe(true);
  await expect(editor.getByText('已自动保存正式标注',{exact:true})).toBeVisible();
  const savedGT=await readFormal();
  expect(savedGT.version).toBeGreaterThan(initialGT.version);
  expect(savedGT.boxes).toHaveLength(1);
  expect(savedGT.boxes[0]).toMatchObject({class_id:1,label:'vehicle'});
  await page.getByRole('button',{name:'返回素材库',exact:true}).first().click();
  await expect(page).toHaveURL(/materials\?query=pick&dataset_id=default$/);
  await expect(page.locator('.material-card.is-selected')).toHaveCount(2);
  await expect(page.getByRole('checkbox',{name:'选择 pick-first.jpg',exact:true})).toBeChecked();
  await expect(page.getByRole('checkbox',{name:'选择 pick-second.bmp',exact:true})).toBeChecked();
  await expect(page.getByRole('checkbox',{name:'选择 pick-outside.bmp',exact:true})).not.toBeChecked();
  const afterReturnScroll=await page.evaluate(()=>({y:window.scrollY,max:Math.max(0,document.documentElement.scrollHeight-window.innerHeight)}));
  const returnScrollQuery=new URLSearchParams(originalQueue.slice(originalQueue.indexOf('?')+1)).get('return_scroll');
  const scrollRestored=beforeAnnotateScroll.y>0&&afterReturnScroll.y===beforeAnnotateScroll.y;
  if(beforeAnnotateScroll.y>0&&beforeAnnotateScroll.max>0){
    expect(Number(returnScrollQuery)).toBe(beforeAnnotateScroll.y);
    expect(scrollRestored).toBe(true);
    expect(afterReturnScroll.y).toBe(beforeAnnotateScroll.y);
  }
  const afterGT=await readFormal();
  expect(afterGT.annotation_state).toBe(initialGT.annotation_state);
  expect(afterGT.version).toBe(savedGT.version);
  expect(afterGT.boxes).toEqual(savedGT.boxes);
  const readOnlySelectionSummary=`POST /api/v60/projects/${project.id}/annotation-selections/summary`;
  const formalWrite=`POST ${annotationUrl}`;
  expect(writesDuringBrowse).toEqual([formalWrite,readOnlySelectionSummary]);
  writeFileSync(info.outputPath('r23-annotation-return-evidence.json'),JSON.stringify({
    project_id:project.id,first_image_id:first.id,second_image_id:second.id,outside_image_id:outside.id,
    initial_gt_version:initialGT.version,after_gt_version:afterGT.version,initial_gt_boxes:initialGT.boxes,
    writes_during_browse:writesDuringBrowse,gt_write_requests:[formalWrite],original_queue_url:originalQueue,return_url:page.url(),return_scroll_query:returnScrollQuery,
    before_annotate_scroll:beforeAnnotateScroll,after_return_scroll:afterReturnScroll,
    scroll_restored:scrollRestored,
    scroll_position_status:beforeAnnotateScroll.y>0?(scrollRestored?'VERIFIED':'FOUND_GAP'):'NOT_VERIFIED',
  },null,2));
  await page.screenshot({path:info.outputPath('material-annotation-return-selection.png'),animations:'disabled'});
  await cards.filter({hasText:'pick-second.bmp'}).locator('.el-checkbox').click();
  await bulk.getByRole('button',{name:'批量标注',exact:true}).click();
  await expect(items).toHaveCount(1);
  await page.goto(originalQueue);
  await expect(page.getByRole('alert')).toContainText('当前标注选择不可恢复');
  await expect(page.getByRole('region',{name:'正式人工标注编辑'})).toHaveCount(0);
  await page.screenshot({path:info.outputPath('r23-expired-annotation-queue.png'),animations:'disabled'});
  writeFileSync(info.outputPath('r23-project.json'),JSON.stringify({project:project.id}));
});

test('Vue formal annotation saves across the real queue page boundary and rejects stale GT', async ({page,context,request},info) => {
  const project=await createMaterialProject(request,`Vue 正式标注跨标签页-${Date.now()}`);
  const batch=new FormData();
  batch.set('dataset_id','default');
  for(let i=0;i<48;i++){
    batch.append('files',new Blob([bmp(100,80,[66+i,95,130])],{type:'image/bmp'}),`annotation-queue-${i}.bmp`);
  }
  batch.append('files',new Blob([readFileSync('frontend/tests/fixtures/mother-model-evaluation-nasa-astronaut.jpg')],{type:'image/jpeg'}),'annotation-cas-photo.jpg');
  const upload=await request.post(`/api/projects/${project.id}/images`,{multipart:batch});
  expect(upload.ok(),await upload.text()).toBe(true);
  expect((await upload.json()).uploaded).toHaveLength(49);
  const list=async page=>{
    const response=await request.get(`/api/v61/projects/${project.id}/materials`,{params:{page,page_size:48,reader_view:true}});
    expect(response.ok(),await response.text()).toBe(true);
    return response.json();
  };
  const firstPage=await list(1),secondPage=await list(2);
  expect(firstPage).toMatchObject({page:1,total:49,has_next:true});
  expect(secondPage).toMatchObject({page:2,total:49,has_next:false});
  expect(secondPage.items).toHaveLength(1);
  const first=firstPage.items.at(-1),[second]=secondPage.items;
  const other=await context.newPage();
  const path=`/app/#/projects/${project.id}/materials/annotate?image=${first.id}`;
  async function open(tab){
    await tab.setViewportSize({width:1280,height:720});
    await tab.goto(path);
    const editor=tab.getByRole('region',{name:'正式人工标注编辑'});
    await editor.getByRole('button',{name:'画框',exact:true}).click();
    return editor;
  }
  async function draw(tab,editor,from,to){
    const frame=await annotationBounds(editor.locator('.editor-world img'));
    await tab.mouse.move(frame.x+frame.width*from,frame.y+frame.height*from);
    await tab.mouse.down();
    await tab.mouse.move(frame.x+frame.width*to,frame.y+frame.height*to,{steps:6});
    await tab.mouse.up();
    await expect(editor.getByText('有未保存修改',{exact:true})).toBeVisible();
  }
  const primary=await open(page),stale=await open(other);
  const unexpectedDialogs=[];
  for(const tab of [page,other])tab.on('dialog',async dialog=>{unexpectedDialogs.push(dialog.message());await dialog.dismiss()});
  const endpoint=`/api/projects/${project.id}/annotations/${first.id}`;
  const nextWrite=tab=>tab.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname===endpoint);
  const accepted=nextWrite(page);
  await draw(page,primary,.18,.45);
  const firstWrite=await accepted;
  expect(firstWrite.ok(),await firstWrite.text()).toBe(true);
  await expect(primary.getByText('已自动保存正式标注',{exact:true})).toBeVisible();
  const saved=(await firstWrite.json()).annotation;
  expect(saved.boxes).toHaveLength(1);
  await page.reload();
  await expect(primary.locator('.a9s-annotation[data-id]')).toHaveCount(1);
  await expect(primary.getByRole('button',{name:'画框',exact:true})).toBeEnabled();
  await page.getByRole('button',{name:'下一张',exact:true}).first().click();
  await expect(page).toHaveURL(new RegExp(`image=${second.id}`));
  await expect(page).toHaveURL(/queue_page=2/);
  await expect(primary.locator('.editor-world img')).toHaveAttribute('alt',second.filename);
  await expect.poll(()=>primary.locator('.editor-world img').evaluate(image=>image.naturalWidth)).toBe(second.width);
  const targetRead=await request.get(`/api/projects/${project.id}/annotations/${second.id}`);
  expect(targetRead.ok(),await targetRead.text()).toBe(true);
  expect(await targetRead.json()).toMatchObject({image:{content_sha256:second.content_sha256},boxes:[]});
  const rejected=nextWrite(other);
  await stale.getByRole('button',{name:'画框',exact:true}).click();
  await draw(other,stale,.48,.80);
  const conflict=await rejected;
  expect(conflict.status()).toBe(409);
  expect(conflict.request().postDataJSON()).toMatchObject({expected_version:firstWrite.request().postDataJSON().expected_version,
    source_content_sha256:first.content_sha256});
  await expect(stale.getByText(/已检测到并发修改/)).toBeVisible();
  await expect(stale.getByText('有未保存修改',{exact:true})).toBeVisible();
  await expect(stale.locator('.a9s-annotation[data-id]')).toHaveCount(1);
  expect((await (await request.get(endpoint)).json()).annotation).toEqual(saved);
  const secondEndpoint=`/api/projects/${project.id}/annotations/${second.id}`;
  const acceptedSecond=page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname===secondEndpoint);
  await primary.getByRole('button',{name:'画框',exact:true}).click();
  await draw(page,primary,.25,.52);
  await page.getByRole('button',{name:'上一张',exact:true}).first().click();
  const secondWrite=await acceptedSecond;
  expect(secondWrite.ok(),await secondWrite.text()).toBe(true);
  await expect(page).toHaveURL(new RegExp(`image=${first.id}`));
  expect(unexpectedDialogs).toEqual([]);
  expect((await (await request.get(secondEndpoint)).json()).annotation.boxes).toHaveLength(1);
  await other.screenshot({path:info.outputPath('vue-formal-annotation-cas.png'),animations:'disabled'});
});

test('Vue formal annotation autosaves a last-box deletion as unannotated without confirming a negative',async({page,request},info)=>{
  const project=await createMaterialProject(request,`Vue 删除最后标注框自动保存-${Date.now()}`);
  const image=await uploadImage(request,project.id,'last-box-autosave.bmp',[91,132,168]);
  await selectProject(page,project.id);
  const endpoint=`/api/projects/${project.id}/annotations/${image.id}`;
  const initialVersion=(await (await request.get(endpoint)).json()).annotation.version;
  await page.goto(`/app/#/projects/${project.id}/materials/annotate?image=${image.id}`);
  const editor=page.getByRole('region',{name:'正式人工标注编辑'});
  await editor.getByRole('button',{name:'画框',exact:true}).click();
  const frame=await annotationBounds(editor.locator('.editor-world img'));
  const firstWrite=page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname===endpoint);
  await page.mouse.move(frame.x+frame.width*.2,frame.y+frame.height*.2);
  await page.mouse.down();
  await page.mouse.move(frame.x+frame.width*.65,frame.y+frame.height*.65,{steps:6});
  await page.mouse.up();
  const savedBox=await firstWrite;
  expect(savedBox.ok(),await savedBox.text()).toBe(true);
  expect(savedBox.request().postDataJSON()).toMatchObject({annotation_state:'annotated',expected_version:initialVersion});
  await expect(editor.getByText('已自动保存正式标注',{exact:true})).toBeVisible();
  await expect(editor.locator('.a9s-annotation[data-id]')).toHaveCount(1);
  const firstRead=await (await request.get(endpoint)).json();
  expect(firstRead.annotation).toMatchObject({annotation_state:'annotated',annotation_scope:[]});
  expect(firstRead.annotation.boxes).toHaveLength(1);
  const secondWrite=page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname===endpoint);
  await editor.getByRole('button',{name:'选择第1个框',exact:true}).click();
  await editor.getByRole('button',{name:'删除第1个框',exact:true}).click();
  await expect(editor.locator('.a9s-annotation[data-id]')).toHaveCount(0);
  const cleared=await secondWrite;
  expect(cleared.ok(),await cleared.text()).toBe(true);
  expect(cleared.request().postDataJSON()).toMatchObject({annotation_state:'unannotated',boxes:[],reviewed_label_codes:[]});
  await expect(editor.getByText('已自动保存正式标注',{exact:true})).toBeVisible();
  const after=await (await request.get(endpoint)).json();
  expect(after.annotation).toMatchObject({annotation_state:'unannotated',annotation_scope:[]});
  expect(after.annotation.boxes).toEqual([]);
  const negatives=await (await request.get(`/api/v61/projects/${project.id}/materials`,{params:{sample_kind:'negative',reader_view:true,page:1,page_size:24}})).json();
  expect(negatives.items.some(row=>row.id===image.id)).toBe(false);
  await page.screenshot({path:info.outputPath('vue-formal-last-box-deletion-autosave.png'),animations:'disabled'});
});

test('Vue formal annotation guards input shortcuts, keeps chosen label and recovers from image failure',async({page,request},info)=>{
  test.setTimeout(120_000);
  const project=await createMaterialProject(request,`Vue 标注键盘与失败隔离-${Date.now()}`);
  const uploaded=[await uploadImage(request,project.id,'keyboard-first.bmp',[44,112,170]),await uploadImage(request,project.id,'keyboard-next.bmp',[190,116,58])];
  const listed=await request.get(`/api/v61/projects/${project.id}/materials`,{params:{page:1,page_size:24,reader_view:true}});
  expect(listed.ok(),await listed.text()).toBe(true);
  const ordered=(await listed.json()).items.slice(0,2);
  expect(ordered).toHaveLength(2);
  const first=uploaded.find(row=>row.id===ordered[0].id),second=uploaded.find(row=>row.id===ordered[1].id);
  expect(first&&second).toBeTruthy();
  const firstEndpoint=`/api/projects/${project.id}/annotations/${first.id}`;
  const seed=await request.post(firstEndpoint,{data:{
    boxes:[{class_id:0,label:'person',x1:10,y1:10,x2:40,y2:42}],annotation_state:'annotated',
    expected_version:first.annotation_version,source_content_sha256:first.content_sha256,
  }});
  expect(seed.ok(),await seed.text()).toBe(true);
  const writes=[];
  page.on('request',request=>{if(request.method()==='POST'&&new URL(request.url()).pathname.startsWith(`/api/projects/${project.id}/annotations/`))writes.push(request)});
  await page.setViewportSize({width:1440,height:900});
  await page.goto(`/app/#/projects/${project.id}/materials/annotate?image=${first.id}`);
  const editor=page.getByRole('region',{name:'正式人工标注编辑'});
  const shapes=editor.locator('.editor-world .a9s-annotation:is([data-id],.selected)');
  await expect(shapes).toHaveCount(1);
  await expect.poll(()=>editor.locator('.editor-world img').evaluate(image=>image.naturalWidth)).toBe(100);
  await editor.getByRole('button',{name:'选择第1个框',exact:true}).click();
  const labelSearch=editor.getByRole('textbox',{name:'搜索绘制标签',exact:true});
  await labelSearch.fill('person');
  await labelSearch.press('Backspace');
  await expect(labelSearch).toHaveValue('perso');
  await labelSearch.press('Home');
  await labelSearch.press('Delete');
  await expect(labelSearch).toHaveValue('erso');
  await expect(shapes).toHaveCount(1);
  await page.waitForTimeout(1000);
  expect(writes).toHaveLength(0);
  await expect(shapes).toHaveCount(1);
  await expect(editor.locator('.editor-objects article select')).toHaveValue('person');
  await labelSearch.fill('');
  const vehicleChoice=editor.locator('.editor-label-catalog button').filter({hasText:'车辆'});
  await vehicleChoice.click();
  await expect(vehicleChoice).toHaveAttribute('aria-pressed','true');
  await editor.getByRole('button',{name:'画框',exact:true}).click();
  const frame=await annotationBounds(editor.locator('.editor-world img'));
  const saved=page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname===firstEndpoint);
  await page.mouse.move(frame.x+frame.width*.58,frame.y+frame.height*.58);
  await page.mouse.down();
  await page.mouse.move(frame.x+frame.width*.9,frame.y+frame.height*.9,{steps:6});
  await page.mouse.up();
  const write=await saved;
  expect(write.ok(),await write.text()).toBe(true);
  expect(write.request().postDataJSON()).toMatchObject({annotation_state:'annotated'});
  expect(write.request().postDataJSON().boxes.map(box=>box.label)).toEqual(expect.arrayContaining(['person','vehicle']));
  expect(write.request().postDataJSON().boxes.find(box=>box.label==='vehicle')).toMatchObject({class_id:1});
  await expect(shapes).toHaveCount(2);
  expect(await editor.locator('.editor-objects article select').evaluateAll(nodes=>nodes.map(node=>node.value))).toEqual(['person','vehicle']);
  await page.screenshot({path:info.outputPath('vue-formal-label-switch-two-boxes.png'),animations:'disabled'});
  await labelSearch.fill('vehicle');
  await labelSearch.press('Home');
  await labelSearch.press('Delete');
  await expect(labelSearch).toHaveValue('ehicle');
  await expect(shapes).toHaveCount(2);
  await page.waitForTimeout(250);
  expect(writes).toHaveLength(1);
  const deleteWrite=page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname===firstEndpoint);
  await editor.getByRole('button',{name:'选择第2个框',exact:true}).click();
  await page.keyboard.press('Delete');
  const removed=await deleteWrite;
  expect(removed.ok(),await removed.text()).toBe(true);
  expect(removed.request().postDataJSON().boxes.map(box=>box.label)).toEqual(['person']);
  await expect(shapes).toHaveCount(1);
  let remainingContentFailures=2,contentRequests=0;
  const writesBeforeFailure=writes.length;
  const secondContent=new RegExp(`/api/v61/projects/${project.id}/materials/${second.id}/content(?:\\?.*)?$`);
  await page.route(secondContent,route=>{
    contentRequests++;
    if(remainingContentFailures>0){
      remainingContentFailures--;
      return route.fulfill({status:404,json:{detail:'隔离图片内容不可用'}});
    }
    return route.continue();
  });
  await page.getByRole('button',{name:'下一张',exact:true}).click();
  await expect(page).toHaveURL(new RegExp(`image=${second.id}(?:&|$)`));
  await expect(editor.locator('.editor-world img')).toHaveAttribute('alt','keyboard-next.bmp');
  await expect(editor.locator('.editor-overlay')).toContainText('原图读取失败，请重新载入。');
  await expect.poll(()=>contentRequests).toBe(1);
  await expect(editor.locator('.editor-overlay').getByRole('button',{name:'重试组件',exact:true})).toHaveCount(0);
  await expect(editor.locator('.editor-overlay').getByRole('button',{name:'重新载入',exact:true})).toBeVisible();
  await expect(editor.locator('.editor-world .a9s-annotation')).toHaveCount(0);
  await expect(editor.locator('.editor-objects article')).toHaveCount(0);
  expect(writes).toHaveLength(writesBeforeFailure);
  await page.screenshot({path:info.outputPath('vue-formal-image-failure-no-stale-box.png'),animations:'disabled'});
  await editor.getByRole('button',{name:'重新载入',exact:true}).click();
  await expect.poll(()=>contentRequests).toBe(2);
  await expect(editor.locator('.editor-overlay')).toContainText('原图读取失败，请重新载入。');
  await expect(editor.locator('.editor-overlay').getByRole('button',{name:'重试组件',exact:true})).toHaveCount(0);
  await expect(editor.locator('.editor-overlay').getByRole('button',{name:'重新载入',exact:true})).toBeVisible();
  await expect(editor.locator('.editor-world .a9s-annotation')).toHaveCount(0);
  await expect(editor.locator('.editor-objects article')).toHaveCount(0);
  expect(writes).toHaveLength(writesBeforeFailure);
  await page.screenshot({path:info.outputPath('vue-formal-image-failure-persistent.png'),animations:'disabled'});
  await editor.getByRole('button',{name:'重新载入',exact:true}).click();
  await expect.poll(()=>contentRequests).toBe(3);
  await expect(editor.locator('.editor-world img')).toHaveAttribute('alt','keyboard-next.bmp');
  await expect.poll(()=>editor.locator('.editor-world img').evaluate(image=>image.naturalWidth)).toBe(100);
  await expect(editor.getByRole('button',{name:'画框',exact:true})).toBeEnabled();
  await expect(shapes).toHaveCount(0);
  await page.screenshot({path:info.outputPath('vue-formal-image-failure-recovered.png'),animations:'disabled'});
  await page.getByRole('button',{name:'上一张',exact:true}).click();
  await expect(page).toHaveURL(new RegExp(`image=${first.id}(?:&|$)`));
  await expect(editor.locator('.editor-world img')).toHaveAttribute('alt','keyboard-first.bmp');
  await expect.poll(()=>editor.locator('.editor-world img').evaluate(image=>image.naturalWidth)).toBe(100);
  await expect(shapes).toHaveCount(1);
  await expect(editor.locator('.editor-objects article select')).toHaveValue('person');
  await expect(editor.locator('.editor-world .a9s-annotation:is([data-id],.selected)')).toBeVisible();
  expect(writes).toHaveLength(writesBeforeFailure);
});
