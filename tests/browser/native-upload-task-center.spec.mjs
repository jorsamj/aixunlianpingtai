import {test, expect} from '@playwright/test';
import {spawn, execFileSync} from 'node:child_process';
import {mkdtempSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createServer} from 'node:net';

const JPEG = Buffer.from('/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAoHBwgHBgoICAgLCgoLDhgQDg0NDh0VFhEYIx8lJCIfIiEmKzcvJik0KSEiMEExNDk7Pj4+JS5ESUM8SDc9Pjv/2wBDAQoLCw4NDhwQEBw7KCIoOzs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozv/wAARCADwAUADASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwD1CiiitDMKKKKACiiigAooooAKKKKACiiigAooooA//2Q==', 'base64');

function freePort() {
  return new Promise(resolve => {
    const socket = createServer();
    socket.listen(0, '127.0.0.1', () => {
      const {port} = socket.address();
      socket.close(() => resolve(port));
    });
  });
}
async function startIsolated(env) {
  const port = await freePort();
  const origin = `http://127.0.0.1:${port}`;
  const child = spawn('python', ['-m', 'uvicorn', 'app:app', '--host', '127.0.0.1',
    '--port', String(port), '--log-level', 'info'], {env, stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true});
  await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('isolated server startup timeout')), 40000);
    child.once('exit', code => { clearTimeout(timer); reject(new Error(`isolated server exited ${code}`)); });
    const onData = chunk => { if (String(chunk).includes('Uvicorn running on')) { clearTimeout(timer); resolve(); } };
    child.stdout.on('data', onData);
    child.stderr.on('data', onData);
  });
  const worker = spawn('python', ['task_worker.py', '--data-dir', env.MC_TRAIN_DATA_DIR, '--roles', 'storage', '--worker-id', `browser-storage-${process.pid}-${port}`], {env, stdio: 'ignore', windowsHide: true});
  child.worker = worker;
  return {origin, child};
}
function zipBuffer() {
  return execFileSync('python', ['-c', `
import io, sys, zipfile
from PIL import Image
jpeg = io.BytesIO()
Image.new("RGB", (48, 32), "#526b82").save(jpeg, format="JPEG")
z = io.BytesIO()
with zipfile.ZipFile(z, 'w', compression=zipfile.ZIP_STORED) as archive:
    archive.writestr('images/one.jpg', jpeg.getvalue())
    archive.writestr('images/two.jpg', jpeg.getvalue())
sys.stdout.buffer.write(z.getvalue())
`], {maxBuffer: 4 * 1024 * 1024});
}

test('native upload task center keeps image receipts, ZIP jobs and project identity separate', async ({page, request}, info) => {
  test.setTimeout(240_000);
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-upload-tasks-'));
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const {origin, child} = await startIsolated(env);
  try {
    const project = await (await request.post(origin + '/api/projects', {
      data: {name: '统一上传任务', labels: [{code: 'fire', display_name: '明火'}]},
    })).json();
    const other = await (await request.post(origin + '/api/projects', {
      data: {name: '另一个项目', labels: [{code: 'fire', display_name: '明火'}]},
    })).json();

    const requestId = 'e2e-image-batch-0001';
    const uploaded = await request.post(`${origin}/api/projects/${project.id}/images`, {
      multipart: {
        files: {name: 'task-1.jpg', mimeType: 'image/jpeg', buffer: JPEG},
        dataset_id: 'default', upload_request_id: requestId,
      },
    });
    expect(uploaded.ok()).toBeTruthy();
    expect((await uploaded.json()).batch_id).toBe(requestId);

    const archive = zipBuffer();
    const session = await request.post(
      `${origin}/api/v19/projects/${project.id}/datasets/default/import/uploads`,
      {data: {file_name: 'raw-e2e.zip', file_size: archive.length, fingerprint: 'e2e-zip-fingerprint', folder_confirmation:true}});
    expect(session.ok()).toBeTruthy();
    const uploadId = (await session.json()).upload_id;
    const part = await request.put(
      `${origin}/api/v19/projects/${project.id}/import/uploads/${uploadId}/parts/0`,
      {data: archive, headers: {'Content-Type': 'application/octet-stream'}});
    expect(part.ok(), `${part.status()} ${await part.text()}`).toBeTruthy();
    expect((await request.post(
      `${origin}/api/v19/projects/${project.id}/import/uploads/${uploadId}/complete`)).status()).toBe(202);
    await expect.poll(async () => (await (await request.get(
      `${origin}/api/v19/projects/${project.id}/import/jobs/${uploadId}`)).json()).status,
    {timeout: 30000}).toBe('selecting');

    const auth = await (await request.get(origin + '/api/auth/session')).json();
    const actorKey = JSON.stringify([auth.provider || '', auth.user?.username || '']);
    const key = `material-upload-session:v2:${encodeURIComponent(actorKey)}:${encodeURIComponent(project.id)}`;
    await page.addInitScript(([storageKey, value]) => localStorage.setItem(storageKey, value), [key,
      JSON.stringify({projectId: project.id, owner: actorKey, totalFiles: 1, requestIds: [requestId],
        batchIds: [requestId], status: 'SUCCEEDED', failed: 0})]);
    await page.goto(`${origin}/app/#/projects/${project.id}/materials/tasks`);
    await expect(page.getByRole('heading', {name: '上传任务', level: 1})).toBeVisible({timeout: 30000});
    const imageRow = page.getByRole('row').filter({hasText: '图片上传批次'});
    await expect(imageRow).toContainText('服务器已入库');
    await expect(imageRow).toContainText('成功 1 · 失败 0 · 待确认 1');
    await expect(imageRow).toContainText(requestId);
    const zipRow = page.getByRole('row').filter({hasText: 'raw-e2e.zip'});
    await expect(zipRow).toContainText('等待标签确认');
    await expect(zipRow).toContainText(`import_job_id ${uploadId}`);
    await expect(zipRow).toContainText('查看 / 标签确认');
    for (const [width, height] of [[1440, 900], [1366, 768], [1280, 720]]) {
      await page.setViewportSize({width, height});
      await expect(imageRow).toBeVisible();
      await expect(zipRow).toBeVisible();
      await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      await page.screenshot({path: info.outputPath(`upload-task-center-${width}x${height}.png`), animations: 'disabled'});
    }

    await zipRow.getByRole('button', {name: '查看 / 标签确认'}).click();
    await expect(page).toHaveURL(new RegExp(`/materials\\?.*job=${uploadId}`));
    const review = page.getByRole('dialog',{name:'ZIP 导入确认'});
    await expect(review).toBeVisible({timeout: 45000});
    await expect(review).toContainText('raw-e2e.zip');
    await expect(review.locator('[data-review-key]')).toHaveAttribute('data-review-key',uploadId);
    await expect(review.getByRole('button',{name:'核对导入范围',exact:true})).toBeEnabled();
    await review.getByRole('button',{name:'核对导入范围',exact:true}).click();
    await review.getByRole('button',{name:'确认导入',exact:true}).click();
    await expect.poll(async()=> (await (await request.get(`${origin}/api/v19/projects/${project.id}/import/jobs/${uploadId}`)).json()).status,
      {timeout:60000}).toBe('done');
    await page.goto(`${origin}/app/#/projects/${other.id}/materials/zip?job=${uploadId}`);
    await expect(page.getByText('当前任务详情不可用，请刷新后重试')).toBeVisible();
    await expect(review).toHaveCount(0);

    await page.goto(`${origin}/app/?p=${other.id}#/projects/${other.id}/materials/tasks`);
    await expect(page.getByRole('heading', {name: '上传任务', level: 1})).toBeVisible();
    await expect(page.getByText('当前账号与项目没有可核验的上传批次')).toBeVisible({timeout: 30000});
    await expect(page.getByText('raw-e2e.zip')).toHaveCount(0);
    await expect(page.getByText(requestId)).toHaveCount(0);
  } finally { child.kill(); child.worker?.kill(); }
});
