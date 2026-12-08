import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {execFileSync} from 'node:child_process';
import {test, expect} from '@playwright/test';
import {returnToTrainingConfiguration} from './helpers/training-admission.mjs';

function bmp(width = 100, height = 80, rgb = [90, 140, 210]) {
  const rowBytes = Math.ceil(width * 3 / 4) * 4;
  const buffer = Buffer.alloc(54 + rowBytes * height);
  buffer.write('BM', 0, 'ascii');
  buffer.writeUInt32LE(buffer.length, 2);
  buffer.writeUInt32LE(54, 10);
  buffer.writeUInt32LE(40, 14);
  buffer.writeInt32LE(width, 18);
  buffer.writeInt32LE(height, 22);
  buffer.writeUInt16LE(1, 26);
  buffer.writeUInt16LE(24, 28);
  buffer.writeUInt32LE(rowBytes * height, 34);
  for (let offset = 54; offset < buffer.length; offset += 3) {
    buffer[offset] = rgb[2]; buffer[offset + 1] = rgb[1]; buffer[offset + 2] = rgb[0];
  }
  return buffer;
}

async function revealPickerAction(picker, name) {
  const button = picker.getByRole('button', {name, exact: true, includeHidden: true});
  const disclosure = button.locator('xpath=ancestor::details[1]');
  if (await disclosure.count() && !await disclosure.first().evaluate(node => node.open)) {
    await disclosure.first().locator(':scope > summary').click();
  }
  return button;
}

async function seedLabeledProject(request, suffix) {
  const project = await (await request.post('/api/projects', {data: {
    name: `母模型映射刷新-${suffix}-${Date.now()}`,
    labels: [{code: 'fire', display_name: '明火'}, {code: 'smoke', display_name: '烟雾'}],
  }})).json();
  const images = [];
  for (const [name, label, color] of [
    ['fire-map.bmp', 'fire', [190, 70, 50]],
    ['smoke-map.bmp', 'smoke', [70, 90, 190]],
  ]) {
    const upload = await request.post(`/api/projects/${project.id}/images`, {multipart: {
      dataset_id: 'default', files: {name, mimeType: 'image/bmp', buffer: bmp(100, 80, color)},
    }});
    const image = (await upload.json()).uploaded[0];
    images.push(image);
    const save = await request.post(`/api/projects/${project.id}/annotations/${image.id}`, {data: {boxes: [{
      class_id: label === 'fire' ? 0 : 1, label, x1: 10, y1: 10, x2: 70, y2: 60,
    }], expected_version: image.annotation_version, source_content_sha256: image.content_sha256}});
    expect(save.ok()).toBeTruthy();
  }
  const created = await (await request.post(`/api/v12/projects/${project.id}/algorithms`, {data: {
    name: `母模型映射实时算法-${suffix}`, industry: '工业安全', algorithm_type: 'yolo_ultralytics', remark: '',
  }})).json();
  return {project, imageIds: images.map(item => item.id), algorithmId: created.algorithm.id};
}

const FIRE_SMOKE_MODEL = {
  value: 'legacy-fire-smoke.pt', name: 'legacy-fire-smoke.pt', label: '烟火双类别母模型',
  model_status: 'FOUND', trainable: true, public_mother_eligible: true, source: 'upload',
  framework: 'ultralytics', names: ['Fire', 'Smoke'], nc: 2,
};
const PERSON_MODEL = {
  value: 'legacy-person.pt', name: 'legacy-person.pt', label: '人员单类别母模型',
  model_status: 'FOUND', trainable: true, public_mother_eligible: true, source: 'upload',
  framework: 'ultralytics', names: ['Person'], nc: 1,
};

async function mockTrainingResources(page, models) {
  await page.route('**/api/training_options**', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({targets: [{
      id: 'browser-ultralytics', name: '浏览器测试 Ultralytics', type: 'local', framework: 'ultralytics',
      status: 'ready',
      algorithms: [{key: 'yolo_detect', name: 'Ultralytics Detect', base_model: models[0].name,
        default_epochs: 10, default_imgsz: 640, default_batch: 2}],
      base_models: models,
    }]}),
  }));
  await page.route('**/api/v62/training-devices', route => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({recommended: 'cpu', options: [{id: 'cpu', label: 'CPU', available: true}]}),
  }));
  await page.route('**/api/system/recommendation', route => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({ok: true, recommendation: {device: 'cpu', batch: 2, workers: 0, precision: 'auto', safe_batch_max: 32}}),
  }));
  await page.route('**/api/v62/projects/*/training-materials/compatibility', route => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({compatible: true, issue_count: 0, items: [], issue_counts: {}, filtered_count: 0, next_cursor: null}),
  }));
}

test('Legacy mother-model class mapping follows the live training draft without a manual refresh', async ({page, request}) => {
  const {project, imageIds} = await seedLabeledProject(request, '实时');
  await mockTrainingResources(page, [FIRE_SMOKE_MODEL, PERSON_MODEL]);

  await page.addInitScript(() => {
    window.MC_TRAIN_ADMISSION_MODE = 'synchronous';
    localStorage.setItem('mc_train_ui_state_v34', JSON.stringify({page: '算法列表'}));
  });
  await page.route('**/api/v53/bootstrap/snapshot**', async route => {
    const url = new URL(route.request().url());
    url.searchParams.set('preferred_project_id', project.id);
    await route.fallback({url: String(url)});
  });
  await page.goto('/');
  await expect.poll(() => page.evaluate(() => state.uiReady === true)).toBe(true);
  await expect.poll(async () => page.evaluate(() => window.TrainingLabelRuntime?.build || null))
    .toBe('module-4226464');

  await page.locator('[data-algorithm-card]', {hasText: '母模型映射实时算法-实时'})
    .getByRole('button', {name: '训练', exact: true}).click();
  const dialog = page.getByRole('dialog', {name: '创建训练任务', exact: true});
  await expect(dialog).toBeVisible({timeout: 10_000});
  await returnToTrainingConfiguration(page);

  const mapping = dialog.locator('#tr429BaseLabelMapping');
  await expect(mapping).toBeVisible();
  // (1) No training label yet is a neutral guidance state, not a count conflict.
  await expect(mapping).toContainText('待选择训练标签');
  await expect(mapping).toContainText('当前母模型包含 2 个原始类别');
  await expect(mapping).not.toContainText('类别数量不同');
  await expect(mapping.locator('select[data-base-label-source]')).toHaveCount(0);

  // (2) Select materials that carry the Fire/Smoke formal ground truth.
  await dialog.getByRole('button', {name: '选择训练素材'}).click();
  const picker = page.getByRole('dialog', {name: '选择本次训练素材'});
  await (await revealPickerAction(picker, '全选全部可用素材')).click();
  await expect(picker.locator('#trV3PickerCount')).toContainText(`已选 ${imageIds.length} 张`);
  await picker.getByRole('button', {name: '确认选择'}).click();
  await expect(dialog).toBeVisible();

  const labels = dialog.locator('#trainingLabelContractPanel');
  const fire = labels.locator('input[data-training-label-code="fire"]');
  const smoke = labels.locator('input[data-training-label-code="smoke"]');
  await expect(fire).toBeVisible();
  await expect(smoke).toBeVisible();
  await expect(mapping).toContainText('待选择训练标签');

  // (3)(4)(5) Checking labels updates the mapping immediately, no manual call.
  await fire.check();
  await expect(mapping).toContainText('类别数量不同');
  await expect(mapping).not.toContainText('映射通过');
  await smoke.check();
  await expect(mapping).toContainText('映射通过');
  await expect(mapping).not.toContainText('类别数量不同');
  const source0 = mapping.locator('select[data-base-label-source="0"]');
  const source1 = mapping.locator('select[data-base-label-source="1"]');
  await expect(source0).toHaveValue('fire');
  await expect(source1).toHaveValue('smoke');
  await expect(mapping.locator('.base-label-map-row').nth(0)).toContainText('自动匹配');
  await expect.poll(() => page.evaluate(() => state.trainingDraft?.newLabelCodes || [])).toEqual(['fire', 'smoke']);

  // (6) Unchecking one label must update at once and drop the stale mapping.
  await smoke.uncheck();
  await expect(mapping).toContainText('类别数量不同');
  await expect(mapping).not.toContainText('映射通过');
  await expect.poll(() => page.evaluate(() => state.trainingDraft?.newLabelCodes || [])).toEqual(['fire']);
  await expect.poll(() => page.evaluate(() =>
    (state.trainingDraft?.config?.base_label_mapping || []).map(row => row.target_code))).not.toContain('smoke');

  // (7) Re-checking restores the correct mapping.
  await smoke.check();
  await expect(mapping).toContainText('映射通过');
  await expect(source0).toHaveValue('fire');
  await expect(source1).toHaveValue('smoke');

  // (8) The formal request contract carries the labels and the explicit mapping.
  await source0.selectOption('fire');
  await source1.selectOption('smoke');
  await expect(mapping).toContainText('映射通过');
  const contract = await page.evaluate(() =>
    window.PlatformCore.trainingDraft.trainingDraftToRequest(state.trainingDraft, {}));
  expect(contract.train_labels).toEqual(['fire', 'smoke']);
  expect(contract.train_image_ids).toEqual(imageIds);
  expect(contract.base_label_mapping).toEqual([
    {source_class_id: 0, source_name: 'Fire', target_code: 'fire'},
    {source_class_id: 1, source_name: 'Smoke', target_code: 'smoke'},
  ]);

  // Duplicate targets are refused: the draft keeps the last valid mapping and
  // the control snaps back instead of persisting an ambiguous contract.
  await source1.selectOption('fire');
  await expect(page.locator('#toast')).toContainText('同一个训练标签不能映射到多个原始类别');
  await expect(source1).toHaveValue('smoke');
  await expect(mapping).toContainText('映射通过');
  await expect.poll(() => page.evaluate(() =>
    (state.trainingDraft?.config?.base_label_mapping || []).map(row => row.target_code))).toEqual(['fire', 'smoke']);
  const refused = await page.evaluate(() =>
    window.PlatformCore.trainingDraft.trainingDraftToRequest(state.trainingDraft, {}));
  expect(refused.base_label_mapping).toEqual([
    {source_class_id: 0, source_name: 'Fire', target_code: 'fire'},
    {source_class_id: 1, source_name: 'Smoke', target_code: 'smoke'},
  ]);

  // (9) Switching the mother model never reuses the previous model's mapping.
  await dialog.locator('#tr429MotherModel').selectOption(PERSON_MODEL.value);
  await expect.poll(() => page.evaluate(() => String(state.trainingDraft?.config?.model || '')))
    .toBe(PERSON_MODEL.value);
  await expect(mapping).toContainText('类别数量不同');
  await expect(mapping).not.toContainText('映射通过');
  await expect(mapping).not.toContainText('Fire');
  await expect.poll(() => page.evaluate(() => state.trainingDraft?.config?.base_label_mapping ?? null)).toBeNull();
  await dialog.locator('#tr429MotherModel').selectOption(FIRE_SMOKE_MODEL.value);
  await expect(mapping).toContainText('映射通过');
  await expect(source0).toHaveValue('fire');
  await expect(source1).toHaveValue('smoke');

  // (10) Closing and reopening rebuilds the neutral state from the canonical
  // draft; no stale mapping or previously selected label survives.
  await page.evaluate(() => window.closeModal());
  await page.locator('[data-algorithm-card]', {hasText: '母模型映射实时算法-实时'})
    .getByRole('button', {name: '训练', exact: true}).click();
  const reopened = page.getByRole('dialog', {name: '创建训练任务', exact: true});
  await expect(reopened).toBeVisible({timeout: 10_000});
  const reopenedMapping = reopened.locator('#tr429BaseLabelMapping');
  await expect(reopenedMapping).toBeVisible();
  await expect(reopenedMapping).toContainText('待选择训练标签');
  await expect(reopenedMapping).not.toContainText('类别数量不同');
  await expect(reopenedMapping.locator('select[data-base-label-source]')).toHaveCount(0);
  await expect.poll(() => page.evaluate(() =>
    (state.trainingDraft?.config?.base_label_mapping || []).length)).toBe(0);
  await expect.poll(() => page.evaluate(() => state.trainingDraft?.newLabelCodes || [])).toEqual([]);
});


function isolatedPython(projectId, source) {
  const roots=fs.readdirSync(os.tmpdir()).filter(name=>name.startsWith('xjalgo-browser-')).map(name=>path.join(os.tmpdir(),name)).filter(root=>fs.existsSync(path.join(root,'projects',projectId)));
  expect(roots).toHaveLength(1);
  return execFileSync('python',['-c',source],{encoding:'utf8',env:{...process.env,MC_TRAIN_DATA_DIR:roots[0],MC_PLATFORM_VERSION:'browser-test',YOLO_CONFIG_DIR:path.join(roots[0],'ultralytics')}}).trim();
}

async function openAlgorithm(page, request, suffix) {
  const project = await (await request.post('/api/projects', {data: {name: `基座映射-${suffix}-${Date.now()}`, labels: [{code: 'fire', display_name: '明火'}]}})).json();
  const algorithm = await (await request.post(`/api/v12/projects/${project.id}/algorithms`, {data: {name: `基座映射隔离算法-${suffix}`, algorithm_type: 'yolo_ultralytics'}})).json();
  return {project, algorithm: algorithm.algorithm};
}

test('Legacy training displays the real inherited version file and blocks mother switching', async ({page, request}) => {
  const {project, algorithm} = await openAlgorithm(page, request, '继承');
  const version = JSON.parse(isolatedPython(project.id, `import app,hashlib,json
from pathlib import Path
from platform_core.algorithms import save_algorithms
p=app.project_dir(${JSON.stringify(project.id)})
model=p/'models'/'inherited-version.pt'
model.parent.mkdir(parents=True,exist_ok=True)
model.write_bytes(b'inherited-version-file'*64)
sha=hashlib.sha256(model.read_bytes()).hexdigest()
version={'id':'v-inherited','version_name':'20260101000000','stored_path':str(model),'model_name':model.name,'size_bytes':model.stat().st_size,'sha256':sha,'framework':'ultralytics','training_status':'SUCCEEDED','artifact_verified':True,'trainable':True}
save_algorithms(app.algorithms_file(${JSON.stringify(project.id)}),[{'id':${JSON.stringify(algorithm.id)},'name':'基座映射隔离算法-继承','algorithm_type':'yolo_ultralytics','source_type':'LOCAL','current_version_id':'v-inherited','versions':[version]}])
print(json.dumps(version))`));
  await page.addInitScript(()=>localStorage.setItem('mc_train_ui_state_v34',JSON.stringify({page:'算法列表'})));
  await page.route('**/api/v53/bootstrap/snapshot**',async route=>{const url=new URL(route.request().url());url.searchParams.set('preferred_project_id',project.id);await route.fallback({url:String(url)})});
  await page.goto('/');
  await expect.poll(()=>page.evaluate(()=>state.uiReady===true)).toBe(true);
  await page.locator('[data-algorithm-card]',{hasText:'基座映射隔离算法-继承'}).getByRole('button',{name:'训练',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'创建训练任务',exact:true});
  await expect(dialog).toBeVisible();
  const facts=page.locator('#tr429BaseVersionFacts');
  await expect(facts).toContainText(version.version_name);
  await expect(facts).toContainText(version.model_name);
  await expect(facts).toContainText(`${(version.size_bytes/1024/1024).toFixed(2)} MB`);
  const mother=page.locator('#tr429MotherModel');
  await expect(mother).toBeDisabled();
  await expect(mother).toContainText(version.model_name);
  await expect(page.locator('#tr429MotherModelHint')).toContainText('只读继承');
});

test('Legacy no-version training keeps a non-default public mother after mode and material changes', async ({page, request}) => {
  const {project, algorithm} = await openAlgorithm(page, request, '首次');
  const assets = JSON.parse(isolatedPython(project.id, `import app,hashlib,json
from pathlib import Path
from platform_core import mother_model_assets
p=app.project_dir(${JSON.stringify(project.id)})
result=[]
for name,body in (('first-public.pt',b'first-public-model'*64),('second-public.pt',b'second-public-model'*64)):
 model=p/'models'/name;model.parent.mkdir(parents=True,exist_ok=True);model.write_bytes(body)
 sha=hashlib.sha256(model.read_bytes()).hexdigest()
 asset=mother_model_assets.initial_asset(app.DATA_DIR,model,sha,source='upload')
 mother_model_assets.put_asset(app.DATA_DIR,{'asset_id':asset['asset_id'],'name':name,'path':str(model.resolve()),'size_bytes':model.stat().st_size,'sha256':sha,'validation_status':'VERIFIED','trainable':True,'public_mother_eligible':True,'algorithm_scope':None,'public_mother_code':'','public_mother_detail':''})
 result.append({'asset_id':asset['asset_id'],'value':'asset:'+asset['asset_id'],'name':name})
print(json.dumps(result))`));
  await page.addInitScript(()=>localStorage.setItem('mc_train_ui_state_v34',JSON.stringify({page:'算法列表'})));
  await page.route('**/api/v53/bootstrap/snapshot**',async route=>{const url=new URL(route.request().url());url.searchParams.set('preferred_project_id',project.id);await route.fallback({url:String(url)})});
  await page.route('**/api/training_options**',route=>route.fulfill({json:{targets:[{id:'local',name:'隔离 CPU',type:'local',framework:'ultralytics',status:'ready',environment_status:'AVAILABLE',algorithms:[{key:'yolo_detect',name:'Detect',base_model:assets[0].name,default_epochs:1,default_imgsz:640}],base_models:assets.map(asset=>({value:asset.value,name:asset.name,label:asset.name,model_status:'FOUND',trainable:true,public_mother_eligible:true,source:'upload'}))}]}}));
  await page.goto('/');
  await expect.poll(()=>page.evaluate(()=>state.uiReady===true)).toBe(true);
  await page.locator('[data-algorithm-card]',{hasText:'基座映射隔离算法-首次'}).getByRole('button',{name:'训练',exact:true}).click();
  const dialogs=page.getByRole('dialog',{name:'创建训练任务',exact:true});
  await expect(dialogs).toBeVisible();
  const mother=page.locator('#tr429MotherModel');
  await expect(mother).toBeEnabled();
  await expect(mother.locator('option')).toHaveCount(assets.length);
  const chosen=assets[1].value;
  await mother.selectOption(chosen);
  await page.evaluate(()=>window.setTrainingModeV3?.('complex'));
  await page.evaluate(()=>window.TrainingDraftRuntime?.update?.({materialIds:[]}));
  await expect(mother).toHaveValue(chosen);
  await expect(page.evaluate(()=>state.trainingDraft?.config?.model)).resolves.toBe(chosen);
});
