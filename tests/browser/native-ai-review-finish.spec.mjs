import {test,expect} from '@playwright/test';
import {spawn,execFileSync,execFile} from 'node:child_process';
import {mkdtempSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createServer} from 'node:net';
import {promisify} from 'node:util';

const execFileAsync=promisify(execFile);

// G12.2: the independent Vue review workspace must keep the normal "结束整批"
// operation. It is not a new business rule: the existing /decisions contract
// keeps accepted candidates, rejects the still-undecided ones, and resumes the
// durable review commit. This chain also proves the lost-ACK recovery path and
// the authoritative PARTIAL_SUCCESS readback from TaskRepository.
test('原生 Vue 结束整批保留已采用候选、拒绝未决并在丢 ACK 后按原回执恢复', async ({page,request},info) => {
  test.setTimeout(180000);
  const data = mkdtempSync(join(tmpdir(), 'ai-review-native-finish-'));
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const socket = createServer();
  await new Promise(resolve => socket.listen(0, '127.0.0.1', resolve));
  const port = socket.address().port;
  await new Promise(resolve => socket.close(resolve));
  const origin = 'http://127.0.0.1:' + port;
  const server = spawn('python', ['-m', 'uvicorn', 'app:app', '--host', '127.0.0.1',
    '--port', String(port)], {env, windowsHide: true, stdio: 'ignore'});
  try {
    await expect.poll(async () => {
      try { return (await request.get(origin + '/api/health')).status(); } catch { return 0; }
    }, {timeout: 30000}).toBe(200);

    const created = await request.post(origin + '/api/projects', {
      data: {name: '原生结束整批隔离项目', labels: [{code: 'fire', display_name: '明火'}]},
    });
    expect(created.ok()).toBe(true);
    const project = (await created.json()).id;
    const buffer = execFileSync('python', ['-c',
      "from PIL import Image,ImageDraw;import io,sys;im=Image.new('RGB',(640,480),'#dde5ed');"
      + "ImageDraw.Draw(im).rectangle((40,50,400,430),fill='#c05030');b=io.BytesIO();"
      + "im.save(b,'JPEG');sys.stdout.buffer.write(b.getvalue())"]);
    const upload = await request.post(origin + `/api/projects/${project}/images`, {multipart: {
      files: {name: 'finish-mixed.jpg', mimeType: 'image/jpeg', buffer}, dataset_id: 'default',
    }});
    expect(upload.ok(), await upload.text()).toBe(true);
    const image = (await upload.json()).uploaded[0];

    const task = 'native-finish-batch';
    const seed = String.raw`
import app, sys
from platform_core.task_runtime import TaskRecord, TaskKind, TaskStatus
from platform_core.annotation_candidates import CandidateStore
project, task, image, sha = sys.argv[1:]
r = app.shared_task_repository(); art = app.shared_task_artifacts()
art.atomic_write_json(task, 'request.json', {'image_ids': [image], 'labels': ['fire'],
                                            'task_name': '隔离结束整批'})
r.create(TaskRecord.new(task, project, TaskKind.AI_ANNOTATION, 'request.json', 'isolated-finish'))
store = CandidateStore(art, task_id=task); store.initialize(labels=['fire'], total_images=2)
store.append_items([
 {'image_id': image, 'filename': 'finish-mixed.jpg', 'status': 'success',
  'boxes': [{'id': 'box-a', 'label': 'fire', 'x1': 40, 'y1': 50, 'x2': 400, 'y2': 430}],
  'width': 640, 'height': 480, 'source_content_sha256': sha},
 {'image_id': 'missing-image', 'status': 'failed', 'boxes': [],
  'error': '隔离部分失败原因', 'error_code': 'MODEL_REQUEST_CONTRACT_INVALID',
  'error_stage': 'model_request', 'http_status': 422, 'request_id': 'isolated-finish',
  'attempt_count': 1, 'retry_suggestion': '检查query字段'},
])
lease = r.claim_next('fixture', {TaskKind.AI_ANNOTATION}, set())
r.finish(task, lease.lease_token, TaskStatus.AWAITING_CONFIRMATION, 'candidates/manifest.json')
print('SEEDED')
`;
    const seeded = execFileSync('python', ['-c', seed, project, task, image.id, image.content_sha256],
      {encoding: 'utf8', env});
    expect(seeded.trim()).toBe('SEEDED');

    const base = origin + `/api/v60/projects/${project}/annotation-tasks/${task}`;
    let batchPosts = 0, lostAck = true;
    await page.route(new RegExp(`/annotation-tasks/${task}/decisions$`), async route => {
      const body = route.request().postDataJSON();
      if (!body || body.single_candidate !== false) return route.continue();
      batchPosts += 1;
      if (lostAck) {
        lostAck = false;
        // Let the real server write its idempotent receipt, but drop the response:
        // the browser must recover by querying the original request identity.
        await route.fetch();
        await route.abort('failed');
        return;
      }
      return route.continue();
    });

    await page.goto(origin + `/app/#/projects/${project}/ai/tasks/${task}/review`);
    await expect(page.getByRole('heading', {name: '候选图片'})).toBeVisible({timeout: 30000});
    const card = page.locator('.review-candidate').filter({hasText: 'finish-mixed.jpg'});
    await expect(card).toHaveCount(1);
    await card.locator('.review-image-link').click();
    await expect(page.getByRole('button', {name: '采用候选', exact: true})).toBeEnabled({timeout: 15000});
    await page.getByRole('button', {name: '采用候选', exact: true}).click();
    await expect(page.locator('.review-inspector-state')).toHaveText('已采用候选', {timeout: 30000});

    const finish = page.getByRole('button', {name: '结束整批', exact: true});
    await expect(finish).toBeEnabled({timeout: 15000});
    await finish.click();
    const dialog = page.getByRole('dialog', {name: '结束本批审核'});
    await expect(dialog).toBeVisible();
    await expect(dialog).toContainText('已采用待提交');
    await expect(dialog).toContainText('未决候选');
    await page.screenshot({path: info.outputPath('native-ai-review-finish-dialog-1280x720.png'),
      animations: 'disabled'});
    await dialog.getByRole('button', {name: '取消', exact: true}).click();
    await expect(dialog).toBeHidden();
    expect(batchPosts).toBe(0);

    await finish.click();
    await dialog.getByRole('button', {name: '确认结束整批', exact: true}).click();
    await expect(page.getByText(/提交结果未确认：请核验原操作/)).toBeVisible({timeout: 30000});
    await expect(page.locator('.review-finish-status')).not.toContainText('已正式入库');
    await page.screenshot({path: info.outputPath('native-ai-review-finish-ack-lost-1280x720.png'),
      animations: 'disabled'});
    expect(batchPosts).toBe(1);
    await page.getByRole('button', {name: '核验原操作', exact: true}).click();
    await expect(page.getByText(/整批已结束/)).toBeVisible({timeout: 30000});
    await page.screenshot({path: info.outputPath('native-ai-review-finish-ack-recovered-1280x720.png'),
      animations: 'disabled'});
    expect(batchPosts).toBe(1);

    await execFileAsync('python', ['task_worker.py', '--data-dir', data, '--roles', 'annotation', '--once'],
      {encoding: 'utf8', timeout: 60000, env});
    const detail = () => request.get(base).then(response => response.json());
    await expect.poll(async () => (await detail()).status, {timeout: 30000}).toBe('PARTIAL_SUCCESS');
    const finished = await detail();
    expect(finished.summary.gt_committed).toBe(1);
    expect(finished.summary.failed).toBe(1);
    await expect(page.locator('.review-heading p')).toContainText('部分成功', {timeout: 30000});
    await expect(page.locator('.review-finish-status')).toContainText('已正式入库 1 张', {timeout: 30000});

    const candidates = await (await request.get(base + '/candidates')).json();
    expect(candidates.items.filter(row => row.gt_committed).map(row => row.image_id)).toEqual([image.id]);
    expect(candidates.items.find(row => row.image_id === 'missing-image').status).toBe('failed');
    await page.screenshot({path: info.outputPath('native-ai-review-finish-final-1280x720.png'),
      animations: 'disabled'});
  } finally {
    server.kill();
  }
});
