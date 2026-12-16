import {expect, test} from '@playwright/test';

test('Vue reconciles a committed algorithm creation after a gateway loses the receipt', async ({page, request}, testInfo) => {
  const setup = await request.post('/api/projects', {data: {name: 'Vue 算法回执隔离验收'}});
  expect(setup.ok()).toBe(true);
  const {id: projectId} = await setup.json();
  const catalog = `/api/v12/projects/${projectId}/algorithms`;
  const returnTo = '/legacy/algorithms?from=embedded';
  const entry = `/app/#/projects/${projectId}/algorithms?returnTo=${encodeURIComponent(returnTo)}`;
  const name = '工业视觉检测算法 · 回执验证';
  let writes = 0;
  let committedId;

  await page.route(url => url.pathname === catalog, async route => {
    if (route.request().method() !== 'POST') return route.continue();
    writes += 1;
    const response = await route.fetch({maxRetries: 0});
    expect(response.ok()).toBe(true);
    const receipt = await response.json();
    committedId = receipt.algorithm.id;
    await route.fulfill({status: 502, contentType: 'text/html', body: '<html>gateway</html>'});
  });

  await page.setViewportSize({width: 1440, height: 900});
  await page.goto(entry);
  await expect(page.getByRole('button', {name: /返回旧版/, exact: false})).toBeVisible();
  const create = page.getByRole('button', {name: '新增本地算法', exact: true});
  await create.click();
  await page.getByRole('textbox', {name: '算法名称', exact: true}).fill(name);
  await page.getByRole('button', {name: '保存并核验', exact: true}).click();
  await expect(create).toBeDisabled();
  await expect.poll(() => committedId).toBeTruthy();
  await page.reload();
  await expect(page.getByText('保存结果尚未核验，请先核对，勿重复提交。', {exact: true})).toBeVisible();
  await expect(create).toBeDisabled();
  await page.screenshot({path: testInfo.outputPath('native-algorithm-unknown-1440x900.png'), animations: 'disabled'});

  await page.getByRole('textbox', {name: '待核算法 ID', exact: true}).fill(committedId);
  const readback = page.waitForResponse(response => {
    const url = new URL(response.url());
    return response.request().method() === 'GET'
      && url.pathname === `${catalog}/${committedId}` && url.searchParams.has('basic_only');
  });
  await page.getByRole('button', {name: '核对保存结果', exact: true}).click();
  const checked = await readback;
  expect(checked.ok()).toBe(true);
  expect((await checked.json()).algorithm).toMatchObject({id: committedId, name});
  const algorithmDialog = page.getByRole('dialog', {name, exact: true});
  await expect(algorithmDialog).toBeVisible();
  await expect(algorithmDialog.getByRole('heading', {name, exact: true})).toBeVisible();
  await expect(page.getByRole('region',{name:'算法详情与版本',exact:true})).toBeVisible();
  await expect(page.getByText('保存结果尚未核验，请先核对，勿重复提交。', {exact: true})).toBeHidden();
  await page.setViewportSize({width: 1366, height: 768});
  await page.screenshot({path: testInfo.outputPath('native-algorithm-verified-1366x768.png'), animations: 'disabled'});
  expect(writes).toBe(1);
});
