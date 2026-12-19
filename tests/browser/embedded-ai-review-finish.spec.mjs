import {test,expect} from '@playwright/test';
import {spawn,execFileSync} from 'node:child_process';
import {mkdtempSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createServer} from 'node:net';

// VUE-MIGRATION-28: the Embedded workbench must expose the same task-level
// finish as the SPA. It delegates the write to the existing Legacy review owner
// (CandidateStore + /decisions + TaskRepository); this test proves that the
// adapter is reachable and that the real annotation worker lands PARTIAL_SUCCESS.
test('Embedded Vue 审核工作台结束整批复用原回执并落定部分成功', async ({page,request},info) => {
  test.setTimeout(180000);
  const data = mkdtempSync(join(tmpdir(), 'ai-review-embedded-finish-'));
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
    let project;
    await expect.poll(async () => {
      const snapshot = await request.get(origin + '/api/v53/bootstrap/snapshot');
      if (snapshot.ok()) project = (await snapshot.json()).project;
      return !!project?.id;
    }, {timeout: 30000}).toBe(true);
    const label = await request.post(origin + `/api/projects/${project.id}/labels`,
      {data: {label: 'fire', display_name: '明火'}});
    expect(label.ok(), await label.text()).toBe(true);
    const buffer = execFileSync('python', ['-c',
      "from PIL import Image,ImageDraw;import io,sys;im=Image.new('RGB',(640,480),'#dde5ed');"
      + "ImageDraw.Draw(im).rectangle((40,50,400,430),fill='#c05030');b=io.BytesIO();"
      + "im.save(b,'JPEG');sys.stdout.buffer.write(b.getvalue())"]);
    const upload = await request.post(origin + `/api/projects/${project.id}/images`, {multipart: {
      files: {name: 'embed-finish.jpg', mimeType: 'image/jpeg', buffer}, dataset_id: 'default',
    }});
    expect(upload.ok(), await upload.text()).toBe(true);
    const image = (await upload.json()).uploaded[0];
    const task = 'embedded-finish-batch';
    const seed = String.raw`
import app, sys
from platform_core.task_runtime import TaskRecord, TaskKind, TaskStatus
from platform_core.annotation_candidates import CandidateStore
project, task, image, sha = sys.argv[1:]
r = app.shared_task_repository(); art = app.shared_task_artifacts()
art.atomic_write_json(task, 'request.json', {'image_ids': [image], 'labels': ['fire']})
r.create(TaskRecord.new(task, project, TaskKind.AI_ANNOTATION, 'request.json', 'isolated-embedded'))
store = CandidateStore(art, task_id=task); store.initialize(labels=['fire'], total_images=2)
store.append_items([
 {'image_id': image, 'filename': 'embed-finish.jpg', 'status': 'success',
  'boxes': [{'id': 'box-a', 'label': 'fire', 'x1': 40, 'y1': 50, 'x2': 400, 'y2': 430}],
  'width': 640, 'height': 480, 'source_content_sha256': sha},
 {'image_id': 'missing-image', 'status': 'failed', 'boxes': [],
  'error': '隔离部分失败原因', 'error_code': 'MODEL_REQUEST_CONTRACT_INVALID',
  'error_stage': 'model_request', 'http_status': 422, 'request_id': 'isolated-embedded',
  'attempt_count': 1},
])
lease = r.claim_next('fixture', {TaskKind.AI_ANNOTATION}, set())
r.finish(task, lease.lease_token, TaskStatus.AWAITING_CONFIRMATION, 'candidates/manifest.json')
print('SEEDED')
`;
    const seeded = execFileSync('python', ['-c', seed, project.id, task, image.id, image.content_sha256],
      {encoding: 'utf8', env});
    expect(seeded.trim()).toBe('SEEDED');

    const base = origin + `/api/v60/projects/${project.id}/annotation-tasks/${task}`;
    const decisions = base + '/decisions';
    await page.setViewportSize({width: 1280, height: 720});
    await page.goto(origin + `/?vue_ai_review=1#ai-review/${task}`);
    const workbench = page.locator('[data-vue-ai-review] .review-workbench');
    await expect(workbench).toBeVisible({timeout: 45000});
    const card = workbench.locator('.candidate').filter({hasText: 'embed-finish.jpg'});
    await expect(card).toHaveCount(1);
    await card.getByRole('button', {name: '采用候选', exact: true}).click();
    await expect(card).toContainText('已采用候选');

    const finish = workbench.getByRole('button', {name: '结束整批', exact: true});
    await expect(finish).toBeEnabled({timeout: 15000});
    await page.screenshot({path: info.outputPath('embedded-ai-review-finish-workbench-1280x720.png'),
      animations: 'disabled'});
    await finish.click();
    const dialog = page.getByRole('dialog', {name: '结束整批审核'});
    await expect(dialog).toBeVisible({timeout: 15000});
    await expect(dialog).toContainText('不是“仅通过已选”');
    for (const label of ['已正式入库', '已采用待提交', '未决候选', '已拒绝', '生成失败']) {
      await expect(dialog).toContainText(label);
    }
    await expect(dialog.getByRole('button', {name: '取消', exact: true})).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    await expect(finish).toBeFocused();
    await finish.click();
    await expect(dialog).toBeVisible({timeout: 15000});
    await page.screenshot({path: info.outputPath('embedded-ai-review-finish-confirm-1280x720.png'),
      animations: 'disabled'});
    const submit = page.waitForResponse(response => response.request().method() === 'POST'
      && response.url() === decisions, {timeout: 60000});
    await dialog.getByRole('button', {name: '确认结束整批', exact: true}).click();
    const body = (await submit).request().postDataJSON();
    expect(body).toMatchObject({commit: true, accept_unmentioned: false, reject_unmentioned: true});
    expect(body.single_candidate ?? false).toBe(false);
    expect(body.commit_selected ?? false).toBe(false);
    expect(body.expected_remaining).toBeGreaterThan(0);
    expect(body.decisions).toEqual([{image_id: image.id, accepted: true}]);

    execFileSync('python', ['task_worker.py', '--data-dir', data, '--roles', 'annotation', '--once'],
      {encoding: 'utf8', timeout: 60000, env});
    const detail = () => request.get(base).then(response => response.json());
    await expect.poll(async () => (await detail()).status, {timeout: 30000}).toBe('PARTIAL_SUCCESS');
    const finished = await detail();
    expect(finished.summary.gt_committed).toBe(1);
    expect(finished.summary.failed).toBe(1);
    const candidates = await (await request.get(base + '/candidates')).json();
    expect(candidates.items.filter(row => row.gt_committed).map(row => row.image_id)).toEqual([image.id]);
    expect(candidates.items.find(row => row.image_id === 'missing-image').status).toBe('failed');
    // Terminal truth must replace the stale APPLYING_REVIEW runtime text.
    await expect(page.getByText('正在统一标签并写入正式标注')).toHaveCount(0);
    await expect(page.locator('#ai60Status')).toHaveText('部分成功');
    await expect(page.locator('#ai60CurrentLabel')).toHaveText('最终状态');
    await expect(page.locator('#ai60Current')).toContainText('任务已结束 · 失败 1 张');
    await page.screenshot({path: info.outputPath('embedded-ai-review-finish-1280x720.png'),
      animations: 'disabled'});

    // A per-image review policy must not expose the batch finish in Embedded either.
    const perImageTask = 'embedded-finish-per-image';
    const seedPerImage = String.raw`
import app, sys
from platform_core.task_runtime import TaskRecord, TaskKind, TaskStatus
from platform_core.annotation_candidates import CandidateStore
project, task, image, sha = sys.argv[1:]
r = app.shared_task_repository(); art = app.shared_task_artifacts()
art.atomic_write_json(task, 'request.json', {'image_ids': [image], 'labels': ['fire'],
  'review_scope_policy': 'per_image_required',
  'per_image_missing_review_scopes': {image: ['fire']},
  'per_image_annotation_versions': {image: 0},
  'per_image_source_hashes': {image: sha}})
r.create(TaskRecord.new(task, project, TaskKind.AI_ANNOTATION, 'request.json', 'isolated-per-image'))
store = CandidateStore(art, task_id=task); store.initialize(labels=['fire'], total_images=1)
store.append_items([{'image_id': image, 'filename': 'embed-finish.jpg', 'status': 'success',
  'boxes': [{'id': 'box-a', 'label': 'fire', 'x1': 40, 'y1': 50, 'x2': 400, 'y2': 430}],
  'width': 640, 'height': 480, 'source_content_sha256': sha,
  'review_scope_policy': 'per_image_required', 'missing_review_scope': ['fire']}])
lease = r.claim_next('fixture', {TaskKind.AI_ANNOTATION}, set())
r.finish(task, lease.lease_token, TaskStatus.AWAITING_CONFIRMATION, 'candidates/manifest.json')
print('SEEDED')
`;
    const perImageSeed = execFileSync('python',
      ['-c', seedPerImage, project.id, perImageTask, image.id, image.content_sha256],
      {encoding: 'utf8', env});
    expect(perImageSeed.trim()).toBe('SEEDED');
    await page.goto(origin + `/?vue_ai_review=1#ai-review/${perImageTask}`);
    await expect(workbench).toBeVisible({timeout: 45000});
    await expect(workbench.getByRole('button', {name: '结束整批', exact: true})).toBeDisabled();
    await page.screenshot({path: info.outputPath('embedded-ai-review-finish-per-image-1280x720.png'),
      animations: 'disabled'});
  } finally {
    server.kill();
  }
});
