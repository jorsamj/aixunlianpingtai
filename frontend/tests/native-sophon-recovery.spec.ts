import {expect, test} from '@playwright/test';
import {createHash} from 'node:crypto';
import {resolve} from 'node:path';

const jobId = 'bm1688-failed';
const jobs = '/api/v39/projects/p/deploy/jobs';
const source = {
  id: jobId, project_id: 'p', source_id: 'frozen-model', source_name: 'frozen.pt',
  target: 'sophon', target_name: 'Sophon BM1688', resource_id: 'sdk-local',
  resource: {kind: 'local', name: '隔离资源'}, task_id: 'failed-task',
  status: 'failed', task_status: 'FAILED', durable_status: 'FAILED', error: 'OFFICIAL FAIL',
  requested_params: {chip: 'bm1688', precision: 'fp16', sophon_resume_onnx_from: 'old-job'},
  source_trace: {sha256: 'a'.repeat(64)}, sophon_resume: ['onnx', 'bmodel'],
  sophon_diagnostic_available: true,
};
const files = ['first', 'second', 'third'].map(name => ({
  name: `${name}.png`, mimeType: 'image/png', buffer: Buffer.concat([
    Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jG3cAAAAASUVORK5CYII=', 'base64'),
    Buffer.from(name),
  ]),
}));
const digests = files.map(file => createHash('sha256').update(file.buffer).digest('hex'));

for (const stage of ['onnx', 'bmodel', 'diagnostic'] as const) {
  test(`BM1688 follows the formal ${stage} action and preserves its request identity`, async ({page}, testInfo) => {
    await page.setViewportSize(stage === 'bmodel' ? {width: 390, height: 844} : {width: 1440, height: 900});
    await page.route('**/app/**', route => {
      const name = new URL(route.request().url()).pathname.slice('/app/'.length) || 'index.html';
      return route.fulfill({path: resolve('../static/vue-app', name), contentType: name.endsWith('.js') ? 'text/javascript' : name.endsWith('.css') ? 'text/css' : 'text/html'});
    });
    const isDiagnostic = stage === 'diagnostic';
    const checkpoint = stage === 'onnx' ? 'onnx' : 'bmodel';
    const marker = `sophon_resume_${checkpoint}_from`;
    let writes = 0, reads = 0, requestId = '';
    const newJob = () => ({
      ...source, id: 'bm1688-new', request_id: requestId, task_id: 'new-task', status: 'queued',
      requested_params: {
        chip: 'bm1688', precision: 'fp16',
        [marker]: jobId,
        ...(isDiagnostic ? {sophon_diagnostic_sha256: digests} : {}),
      },
    });
    await page.route('**/api/**', async route => {
      const request = route.request(), path = new URL(request.url()).pathname;
      if (path === '/api/auth/session') return route.fulfill({json: {authenticated: true, user: {username: '隔离用户'}}});
      if (path === '/api/projects') return route.fulfill({json: [{id: 'p', name: '项目 P'}]});
      if (path === `${jobs}/${jobId}`) return route.fulfill({json: {
        ...source, sophon_resume: [checkpoint], sophon_diagnostic_available: isDiagnostic,
      }});
      if (path === `${jobs}/${jobId}/log`) return route.fulfill({body: 'OFFICIAL FAIL'});
      if (request.method() === 'POST') {
        let supplied: string;
        if (isDiagnostic) {
          expect(path).toBe(`${jobs}/${jobId}/numeric-validations`);
          const body = await new Response(request.postDataBuffer(), {headers: {'content-type': request.headers()['content-type']}}).formData();
          expect(body.get('promote_sophon')).toBe('true');
          const samples = body.getAll('files') as File[];
          expect(samples.map(file => file.name)).toEqual(files.map(file => file.name));
          expect(await Promise.all(samples.map(async file => createHash('sha256').update(Buffer.from(await file.arrayBuffer())).digest('hex')))).toEqual(digests);
          supplied = String(body.get('request_id'));
        } else {
          expect(path).toBe(jobs);
          const body = request.postDataJSON();
          expect(body).toMatchObject({source_id: source.source_id, resource_id: source.resource_id, target: 'sophon'});
          expect(body.params).toEqual({chip: 'bm1688', precision: 'fp16', [marker]: jobId});
          supplied = body.request_id;
        }
        expect(supplied).toMatch(/^[A-Za-z0-9_-]{12,80}$/);
        writes++;
        if (writes === 1) {
          requestId = supplied;
          return route.abort();
        }
        expect(supplied).toBe(requestId);
        return route.fulfill({json: {ok: true, job: newJob()}});
      }
      if (path === `${jobs}/by-request/${requestId}`) {
        reads++;
        return route.fulfill({json: isDiagnostic ? {ok: true, found: false, pending: false} : {ok: true, found: true, pending: false, job: newJob()}});
      }
      return route.fulfill({status: 404, json: {detail: `unexpected ${path}`}});
    });
    await page.goto(`/app/#/projects/p/conversions/${jobId}`);
    await page.getByRole('tab',{name:'执行日志',exact:true}).click();
    const card = page.getByRole('region', {name: 'Sophon 检查点与诊断'});
    await expect(card).toBeVisible();
    await expect(card.getByRole('button', {name: checkpoint === 'onnx' ? '从 BModel 续跑' : '从 ONNX 续跑'})).toHaveCount(0);
    if (!isDiagnostic) await expect(card.getByRole('button', {name: '发起诊断样本验证'})).toHaveCount(0);
    await card.getByRole('button', {name: isDiagnostic ? '发起诊断样本验证' : `从 ${stage === 'onnx' ? 'ONNX' : 'BModel'} 续跑`}).click();
    const dialog = page.getByRole('dialog', {name: '确认 Sophon 转换请求'});
    if (isDiagnostic) {
      await dialog.getByLabel('诊断图片').setInputFiles([files[0], files[1], {...files[0], name: 'duplicate.png'}]);
      await dialog.getByRole('button', {name: '确认提交'}).click();
      await expect(dialog.getByText('诊断图片内容必须互不相同')).toBeVisible();
      await dialog.getByLabel('诊断图片').setInputFiles(files);
      await expect(dialog.locator('img')).toHaveCount(3);
      await dialog.screenshot({path: testInfo.outputPath('sophon-diagnostic-confirmation.png')});
    }
    expect(writes).toBe(0);
    await dialog.getByRole('button', {name: '确认提交'}).click();
    await expect(card.getByText('提交回执待核验')).toBeVisible();
    await page.reload();
    await page.getByRole('tab',{name:'执行日志',exact:true}).click();
    await card.getByRole('button', {name: '核对原请求'}).click();
    if (isDiagnostic) {
      const retry = card.getByRole('button', {name: '重试同一请求'});
      await retry.click();
      await dialog.getByLabel('诊断图片').setInputFiles([...files].reverse());
      await dialog.getByRole('button', {name: '确认提交'}).click();
      await expect(dialog.getByText('诊断图片内容或顺序与原请求不同')).toBeVisible();
      expect(writes).toBe(1);
      await dialog.getByLabel('诊断图片').setInputFiles(files);
      await dialog.getByRole('button', {name: '确认提交'}).click();
    }
    await expect(card.getByRole('link', {name: '查看新任务 bm1688-new'})).toHaveAttribute('href', /projects\/p\/conversions\/bm1688-new$/);
    await expect(page.getByRole('alert').filter({hasText: 'OFFICIAL FAIL'})).toBeVisible();
    const fits = await card.evaluate(element => element.scrollWidth <= element.clientWidth && element.getBoundingClientRect().right <= innerWidth);
    expect(fits).toBe(true);
    expect(writes).toBe(isDiagnostic ? 2 : 1);
    expect(reads).toBe(1);
    await card.screenshot({path: testInfo.outputPath(`sophon-${stage}-receipt.png`)});
  });
}

for (const rejection of [409, 422] as const) {
  test(`S6 explicit ${rejection} BMODEL refusal returns to checkpoints and allows a new legal ONNX recovery`, async ({page}) => {
    await page.setViewportSize({width: 1440, height: 900});
    await page.route('**/app/**', route => {
      const name = new URL(route.request().url()).pathname.slice('/app/'.length) || 'index.html';
      return route.fulfill({path: resolve('../static/vue-app', name), contentType: name.endsWith('.js') ? 'text/javascript' : name.endsWith('.css') ? 'text/css' : 'text/html'});
    });
    const detail = rejection === 409
      ? '没有可安全续验的 BMODEL，请选择已核验的 ONNX 检查点'
      : '诊断图片格式不符合续验要求，请纠正后重新提交';
    const writes: {requestId: string; params: Record<string, unknown>}[] = [];
    let reads = 0;
    await page.route('**/api/**', async route => {
      const request = route.request(), path = new URL(request.url()).pathname;
      if (path === '/api/auth/session') return route.fulfill({json: {authenticated: true, user: {username: '隔离用户'}}});
      if (path === '/api/projects') return route.fulfill({json: [{id: 'p', name: '项目 P'}]});
      if (path === `${jobs}/${jobId}`) return route.fulfill({json: source});
      if (path === `${jobs}/${jobId}/log`) return route.fulfill({body: 'OFFICIAL FAIL'});
      if (request.method() === 'POST') {
        expect(path).toBe(jobs);
        const body = request.postDataJSON();
        writes.push({requestId: body.request_id, params: body.params});
        if (writes.length === 1) return route.fulfill({status: rejection, json: {detail}});
        return route.fulfill({json: {ok: true, job: {
          ...source, id: 'bm1688-onnx-new', request_id: body.request_id, task_id: 'onnx-new-task', status: 'queued',
          requested_params: body.params,
        }}});
      }
      if (path.includes(`${jobs}/by-request/`)) {
        reads++;
        return route.fulfill({status: 500, json: {detail: '明确拒绝后不应自动查询/重放旧请求'}});
      }
      return route.fulfill({status: 404, json: {detail: `unexpected ${path}`}});
    });
    await page.goto(`/app/#/projects/p/conversions/${jobId}`);
    await page.getByRole('tab', {name: '执行日志', exact: true}).click();
    const card = page.getByRole('region', {name: 'Sophon 检查点与诊断'});
    await card.getByRole('button', {name: '从 BModel 续跑'}).click();
    const dialog = page.getByRole('dialog', {name: '确认 Sophon 转换请求'});
    await expect(dialog).toContainText('来源任务');
    await expect(dialog).toContainText(`${jobId}（保留原失败任务）`);
    await expect(dialog).toContainText('目标芯片');
    await expect(dialog).toContainText('bm1688');
    await expect(dialog).toContainText('精度');
    await expect(dialog).toContainText('fp16');
    await expect(dialog).toContainText('当前阶段');
    await expect(dialog).toContainText('从已有 BMODEL 检查点继续独立验证');
    await expect(dialog).toContainText('下一阶段');
    await dialog.getByRole('button', {name: '确认提交'}).click();
    await expect(page.getByRole('alert').filter({hasText: detail})).toBeVisible();
    await expect(page.getByRole('alert').filter({hasText: '服务端明确未受理本次请求，已返回检查点操作'})).toBeVisible();
    await expect(card.getByText('原请求编号')).toHaveCount(0);
    await expect(card.getByRole('button', {name: '核对原请求'})).toHaveCount(0);
    await expect(card.getByRole('button', {name: '从 BModel 续跑'})).toBeVisible();
    await expect(card.getByRole('button', {name: '从 ONNX 续跑'})).toBeVisible();
    expect(writes).toHaveLength(1);
    expect(writes[0].params).toEqual({chip: 'bm1688', precision: 'fp16', sophon_resume_bmodel_from: jobId});
    expect(reads).toBe(0);
    expect(await page.evaluate(() => Object.keys(sessionStorage).filter(key => key.startsWith('sophon-recovery:')))).toEqual([]);
    await page.reload();
    await page.getByRole('tab', {name: '执行日志', exact: true}).click();
    await expect(card.getByRole('button', {name: '核对原请求'})).toHaveCount(0);
    await card.getByRole('button', {name: '从 ONNX 续跑'}).click();
    await expect(dialog).toContainText('从已核验的 ONNX 检查点恢复后续编译与验证');
    await expect(dialog).toContainText('创建新的转换任务，并重新通过正式编译及数值验证');
    await dialog.getByRole('button', {name: '确认提交'}).dblclick();
    await expect(card.getByRole('link', {name: '查看新任务 bm1688-onnx-new'})).toBeVisible();
    expect(writes).toHaveLength(2);
    expect(writes[1].params).toEqual({chip: 'bm1688', precision: 'fp16', sophon_resume_onnx_from: jobId});
    expect(writes[1].requestId).not.toBe(writes[0].requestId);
    expect(reads).toBe(0);
  });
}

test('S6 unknown, pending, unregistered and identity-conflict reads retain one original request id until matching acceptance', async ({page}) => {
  await page.setViewportSize({width: 1440, height: 900});
  await page.route('**/app/**', route => {
    const name = new URL(route.request().url()).pathname.slice('/app/'.length) || 'index.html';
    return route.fulfill({path: resolve('../static/vue-app', name), contentType: name.endsWith('.js') ? 'text/javascript' : name.endsWith('.css') ? 'text/css' : 'text/html'});
  });
  let requestId = '', writes = 0, reads = 0;
  const acceptedJob = () => ({
    ...source, id: 'bm1688-unknown-new', request_id: requestId, task_id: 'unknown-new-task', status: 'queued',
    requested_params: {chip: 'bm1688', precision: 'fp16', sophon_resume_bmodel_from: jobId},
  });
  await page.route('**/api/**', async route => {
    const request = route.request(), path = new URL(request.url()).pathname;
    if (path === '/api/auth/session') return route.fulfill({json: {authenticated: true, user: {username: '隔离用户'}}});
    if (path === '/api/projects') return route.fulfill({json: [{id: 'p', name: '项目 P'}]});
    if (path === `${jobs}/${jobId}`) return route.fulfill({json: source});
    if (path === `${jobs}/${jobId}/log`) return route.fulfill({body: 'OFFICIAL FAIL'});
    if (request.method() === 'POST') {
      expect(path).toBe(jobs);
      const body = request.postDataJSON();
      requestId = body.request_id;
      writes++;
      return route.abort('failed');
    }
    if (path === `${jobs}/by-request/${requestId}`) {
      reads++;
      if (reads === 1) return route.fulfill({json: {ok: true, found: false, pending: true}});
      if (reads === 2) return route.fulfill({json: {ok: true, found: false, pending: false}});
      if (reads === 3) return route.fulfill({json: {ok: true, found: true, pending: false,
        job: {...acceptedJob(), source_id: 'different-source-identity'}}});
      return route.fulfill({json: {ok: true, found: true, pending: false, job: acceptedJob()}});
    }
    return route.fulfill({status: 404, json: {detail: `unexpected ${path}`}});
  });
  await page.goto(`/app/#/projects/p/conversions/${jobId}`);
  await page.getByRole('tab', {name: '执行日志', exact: true}).click();
  const card = page.getByRole('region', {name: 'Sophon 检查点与诊断'});
  await card.getByRole('button', {name: '从 BModel 续跑'}).click();
  const dialog = page.getByRole('dialog', {name: '确认 Sophon 转换请求'});
  await dialog.getByRole('button', {name: '确认提交'}).click();
  await expect(card.getByText('提交回执待核验')).toBeVisible();
  await expect(card.locator('code')).toHaveText(requestId);
  await expect(card.getByRole('button', {name: '核对原请求'})).toBeVisible();
  await expect(card.getByRole('button', {name: '从 ONNX 续跑'})).toHaveCount(0);
  expect(writes).toBe(1);
  const storedBefore = await page.evaluate(() => Object.keys(sessionStorage).filter(key => key.startsWith('sophon-recovery:')).map(key => sessionStorage.getItem(key)));
  expect(storedBefore).toHaveLength(1);
  expect(JSON.parse(storedBefore[0]).requestId).toBe(requestId);
  await page.reload();
  await page.getByRole('tab', {name: '执行日志', exact: true}).click();
  await expect(card.locator('code')).toHaveText(requestId);
  await expect(card.getByRole('button', {name: '从 ONNX 续跑'})).toHaveCount(0);
  await card.getByRole('button', {name: '核对原请求'}).click();
  await expect(card.getByText('服务端正在处理原请求，保留原请求编号待后续核验。')).toBeVisible();
  await expect(card.locator('code')).toHaveText(requestId);
  await expect(card.getByRole('button', {name: '重试同一请求'})).toHaveCount(0);
  await expect(card.getByRole('button', {name: '从 ONNX 续跑'})).toHaveCount(0);
  await card.getByRole('button', {name: '核对原请求'}).click();
  await expect(card.getByText(/核验未发现回执，原请求仍可能待处理或未落库/)).toBeVisible();
  await expect(card.getByRole('button', {name: '重试同一请求'})).toBeVisible();
  await expect(card.locator('code')).toHaveText(requestId);
  await expect(card.getByRole('button', {name: '从 ONNX 续跑'})).toHaveCount(0);
  await card.getByRole('button', {name: '核对原请求'}).click();
  await expect(card.getByRole('alert').filter({hasText: 'Sophon 转换回执与原请求身份不一致'})).toBeVisible();
  await expect(card.locator('code')).toHaveText(requestId);
  await expect(card.getByRole('button', {name: '核对原请求'})).toBeVisible();
  await expect(card.getByRole('button', {name: '从 ONNX 续跑'})).toHaveCount(0);
  await card.getByRole('button', {name: '核对原请求'}).click();
  await expect(card.getByRole('link', {name: '查看新任务 bm1688-unknown-new'})).toBeVisible();
  await expect(card.locator('code')).toHaveText(requestId);
  expect(writes).toBe(1);
  expect(reads).toBe(4);
});

test('S6 409 CONVERSION_CREATE_IN_PROGRESS keeps the original request id and only reads it back', async ({page}, testInfo) => {
  await page.setViewportSize({width: 1440, height: 900});
  await page.route('**/app/**', route => {
    const name = new URL(route.request().url()).pathname.slice('/app/'.length) || 'index.html';
    return route.fulfill({path: resolve('../static/vue-app', name), contentType: name.endsWith('.js') ? 'text/javascript' : name.endsWith('.css') ? 'text/css' : 'text/html'});
  });
  let requestId = '', writes = 0, reads = 0;
  const acceptedJob = () => ({
    ...source, id: 'bm1688-in-progress-new', request_id: requestId, task_id: 'in-progress-task', status: 'queued',
    requested_params: {chip: 'bm1688', precision: 'fp16', sophon_resume_bmodel_from: jobId},
  });
  await page.route('**/api/**', async route => {
    const request = route.request(), path = new URL(request.url()).pathname;
    if (path === '/api/auth/session') return route.fulfill({json: {authenticated: true, user: {username: '隔离用户'}}});
    if (path === '/api/projects') return route.fulfill({json: [{id: 'p', name: '项目 P'}]});
    if (path === `${jobs}/${jobId}`) return route.fulfill({json: source});
    if (path === `${jobs}/${jobId}/log`) return route.fulfill({body: 'OFFICIAL FAIL'});
    if (request.method() === 'POST') {
      const body = request.postDataJSON();
      requestId = body.request_id;
      writes++;
      return route.fulfill({status: 409, json: {
        ok: false, code: 'CONVERSION_CREATE_IN_PROGRESS', message: '相同转换请求正在创建，请按请求 ID 查询结果',
        detail: requestId, solution: '请保留原请求 ID，不要换一个 ID 重复提交。',
      }});
    }
    if (path === `${jobs}/by-request/${requestId}`) {
      reads++;
      return route.fulfill({json: {ok: true, found: true, pending: false, job: acceptedJob()}});
    }
    return route.fulfill({status: 404, json: {detail: `unexpected ${path}`}});
  });
  await page.goto(`/app/#/projects/p/conversions/${jobId}`);
  await page.getByRole('tab', {name: '执行日志', exact: true}).click();
  const card = page.getByRole('region', {name: 'Sophon 检查点与诊断'});
  await card.getByRole('button', {name: '从 BModel 续跑'}).click();
  await page.getByRole('dialog', {name: '确认 Sophon 转换请求'}).getByRole('button', {name: '确认提交'}).click();
  await expect(card.getByText('CONVERSION_CREATE_IN_PROGRESS').or(card.getByText(/正在创建相同/))).toBeVisible();
  await expect(card.locator('code')).toHaveText(requestId);
  await expect(card.getByRole('button', {name: '核对原请求'})).toBeVisible();
  await expect(card.getByRole('button', {name: '从 ONNX 续跑'})).toHaveCount(0);
  await expect(page.getByText('服务端明确未受理本次请求，已返回检查点操作')).toHaveCount(0);
  await card.screenshot({path: testInfo.outputPath('sophon-409-in-progress.png')});
  expect(writes).toBe(1);
  expect(reads).toBe(0);
  expect(await page.evaluate(() => Object.keys(sessionStorage).filter(key => key.startsWith('sophon-recovery:')))).toHaveLength(1);
  await page.reload();
  await page.getByRole('tab', {name: '执行日志', exact: true}).click();
  await expect(card.locator('code')).toHaveText(requestId);
  await expect(card.getByRole('button', {name: '从 ONNX 续跑'})).toHaveCount(0);
  await card.getByRole('button', {name: '核对原请求'}).click();
  await expect(card.getByRole('link', {name: '查看新任务 bm1688-in-progress-new'})).toBeVisible();
  await expect(card.locator('code')).toHaveText(requestId);
  expect(writes).toBe(1);
  expect(reads).toBe(1);
});

test('S6 structured conflict stays unresolved while the original request is pending', async ({page}, testInfo) => {
  await page.setViewportSize({width: 1440, height: 900});
  await page.route('**/app/**', route => {
    const name = new URL(route.request().url()).pathname.slice('/app/'.length) || 'index.html';
    return route.fulfill({path: resolve('../static/vue-app', name), contentType: name.endsWith('.js') ? 'text/javascript' : name.endsWith('.css') ? 'text/css' : 'text/html'});
  });
  let requestId = '', writes = 0, reads = 0;
  await page.route('**/api/**', async route => {
    const request = route.request(), path = new URL(request.url()).pathname;
    if (path === '/api/auth/session') return route.fulfill({json: {authenticated: true, user: {username: '隔离用户'}}});
    if (path === '/api/projects') return route.fulfill({json: [{id: 'p', name: '项目 P'}]});
    if (path === `${jobs}/${jobId}`) return route.fulfill({json: source});
    if (path === `${jobs}/${jobId}/log`) return route.fulfill({body: 'OFFICIAL FAIL'});
    if (request.method() === 'POST') {
      const body = request.postDataJSON();
      requestId = body.request_id;
      writes++;
      return route.fulfill({status: 409, json: {
        ok: false, code: 'CONFLICT', message: '请求存在未确认的受理记录', detail: '必须按原请求 ID 核对', solution: '保留原请求 ID。',
      }});
    }
    if (path === `${jobs}/by-request/${requestId}`) {
      reads++;
      return route.fulfill({json: {ok: true, found: false, pending: reads === 1}});
    }
    return route.fulfill({status: 404, json: {detail: `unexpected ${path}`}});
  });
  await page.goto(`/app/#/projects/p/conversions/${jobId}`);
  await page.getByRole('tab', {name: '执行日志', exact: true}).click();
  const card = page.getByRole('region', {name: 'Sophon 检查点与诊断'});
  await card.getByRole('button', {name: '从 BModel 续跑'}).click();
  await page.getByRole('dialog', {name: '确认 Sophon 转换请求'}).getByRole('button', {name: '确认提交'}).click();
  await expect.poll(() => requestId).toMatch(/^conv_/);
  await expect(card.locator('code')).toHaveText(requestId);
  await expect(card.getByRole('button', {name: '核对原请求'})).toBeVisible();
  await expect(card.getByRole('button', {name: '从 ONNX 续跑'})).toHaveCount(0);
  await expect(page.getByText('服务端明确未受理本次请求，已返回检查点操作')).toHaveCount(0);
  await card.screenshot({path: testInfo.outputPath('sophon-conflict-pending.png')});
  expect(writes).toBe(1);
  expect(reads).toBe(1);
  await card.getByRole('button', {name: '核对原请求'}).click();
  await expect(card.getByText(/核验未发现回执，原请求仍可能待处理或未落库/)).toBeVisible();
  await expect(card.getByRole('button', {name: '重试同一请求'})).toBeVisible();
  await expect(card.locator('code')).toHaveText(requestId);
  expect(writes).toBe(1);
  expect(reads).toBe(2);
});

test('S6 structured conflict releases only after the original request is authoritatively absent', async ({page}) => {
  await page.setViewportSize({width: 1440, height: 900});
  await page.route('**/app/**', route => {
    const name = new URL(route.request().url()).pathname.slice('/app/'.length) || 'index.html';
    return route.fulfill({path: resolve('../static/vue-app', name), contentType: name.endsWith('.js') ? 'text/javascript' : name.endsWith('.css') ? 'text/css' : 'text/html'});
  });
  let requestId = '', writes = 0, reads = 0;
  await page.route('**/api/**', async route => {
    const request = route.request(), path = new URL(request.url()).pathname;
    if (path === '/api/auth/session') return route.fulfill({json: {authenticated: true, user: {username: '隔离用户'}}});
    if (path === '/api/projects') return route.fulfill({json: [{id: 'p', name: '项目 P'}]});
    if (path === `${jobs}/${jobId}`) return route.fulfill({json: source});
    if (path === `${jobs}/${jobId}/log`) return route.fulfill({body: 'OFFICIAL FAIL'});
    if (request.method() === 'POST') {
      const body = request.postDataJSON();
      requestId = body.request_id;
      writes++;
      return route.fulfill({status: 409, json: {
        ok: false, code: 'CONFLICT', message: '服务端拒绝继续当前阶段', detail: '按原请求编号核对后再决定', solution: '请核对转换检查点。',
      }});
    }
    if (path === `${jobs}/by-request/${requestId}`) {
      reads++;
      return route.fulfill({json: {ok: true, found: false, pending: false}});
    }
    return route.fulfill({status: 404, json: {detail: `unexpected ${path}`}});
  });
  await page.goto(`/app/#/projects/p/conversions/${jobId}`);
  await page.getByRole('tab', {name: '执行日志', exact: true}).click();
  const card = page.getByRole('region', {name: 'Sophon 检查点与诊断'});
  await card.getByRole('button', {name: '从 BModel 续跑'}).click();
  await page.getByRole('dialog', {name: '确认 Sophon 转换请求'}).getByRole('button', {name: '确认提交'}).click();
  await expect(page.getByRole('alert').filter({hasText: '服务端明确未受理本次请求，已返回检查点操作'})).toBeVisible();
  await expect(card.getByText('原请求编号')).toHaveCount(0);
  await expect(card.getByRole('button', {name: '从 ONNX 续跑'})).toBeVisible();
  expect(writes).toBe(1);
  expect(reads).toBe(1);
  expect(await page.evaluate(() => Object.keys(sessionStorage).filter(key => key.startsWith('sophon-recovery:')))).toEqual([]);
});

for (const corruption of ['parameters', 'task'] as const) {
  test(`S6 accepted receipt must match complete ${corruption} identity before success`, async ({page}) => {
    await page.setViewportSize({width: 1440, height: 900});
    await page.route('**/app/**', route => {
      const name = new URL(route.request().url()).pathname.slice('/app/'.length) || 'index.html';
      return route.fulfill({path: resolve('../static/vue-app', name), contentType: name.endsWith('.js') ? 'text/javascript' : name.endsWith('.css') ? 'text/css' : 'text/html'});
    });
    let requestId = '', writes = 0;
    await page.route('**/api/**', async route => {
      const request = route.request(), path = new URL(request.url()).pathname;
      if (path === '/api/auth/session') return route.fulfill({json: {authenticated: true, user: {username: '隔离用户'}}});
      if (path === '/api/projects') return route.fulfill({json: [{id: 'p', name: '项目 P'}]});
      if (path === `${jobs}/${jobId}`) return route.fulfill({json: source});
      if (path === `${jobs}/${jobId}/log`) return route.fulfill({body: 'OFFICIAL FAIL'});
      if (request.method() === 'POST') {
        const body = request.postDataJSON();
        requestId = body.request_id;
        writes++;
        const receipt = {
          ...source, id: 'bm1688-corrupt-new', request_id: requestId, task_id: 'corrupt-task', status: 'queued',
          requested_params: {chip: 'bm1688', precision: 'fp16', sophon_resume_bmodel_from: jobId},
        };
        if (corruption === 'parameters') receipt.requested_params.chip = 'bm1690';
        else receipt.task_id = '';
        return route.fulfill({json: {ok: true, job: receipt}});
      }
      return route.fulfill({status: 404, json: {detail: `unexpected ${path}`}});
    });
    await page.goto(`/app/#/projects/p/conversions/${jobId}`);
    await page.getByRole('tab', {name: '执行日志', exact: true}).click();
    const card = page.getByRole('region', {name: 'Sophon 检查点与诊断'});
    await card.getByRole('button', {name: '从 BModel 续跑'}).click();
    await page.getByRole('dialog', {name: '确认 Sophon 转换请求'}).getByRole('button', {name: '确认提交'}).click();
    await expect(page.getByText(/原请求身份不一致/)).toBeVisible();
    await expect.poll(() => requestId).toMatch(/^conv_/);
    await expect(card.locator('code')).toHaveText(requestId);
    await expect(card.getByRole('link', {name: /查看新任务/})).toHaveCount(0);
    await expect(card.getByRole('button', {name: '核对原请求'})).toBeVisible();
    expect(writes).toBe(1);
    expect(await page.evaluate(() => Object.keys(sessionStorage).filter(key => key.startsWith('sophon-recovery:')))).toHaveLength(1);
  });
}
