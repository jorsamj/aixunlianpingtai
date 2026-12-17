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
