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

const LABEL_ORDER = ['fire', 'smoke', 'spark', 'cn_smoke', 'cn_fire'];

async function seedLabeledProject(request, suffix) {
  const project = await (await request.post('/api/projects', {data: {
    name: `母模型映射刷新-${suffix}-${Date.now()}`,
    labels: LABEL_ORDER.map(code => ({code, display_name: code})),
  }})).json();
  const images = [];
  for (const [name, label, color] of [
    ['fire-map.bmp', 'fire', [190, 70, 50]],
    ['smoke-map.bmp', 'smoke', [70, 90, 190]],
    ['spark-map.bmp', 'spark', [220, 180, 40]],
    ['cn-smoke-map.bmp', 'cn_smoke', [60, 80, 170]],
    ['cn-fire-map.bmp', 'cn_fire', [170, 60, 40]],
  ]) {
    const upload = await request.post(`/api/projects/${project.id}/images`, {multipart: {
      dataset_id: 'default', files: {name, mimeType: 'image/bmp', buffer: bmp(100, 80, color)},
    }});
    const image = (await upload.json()).uploaded[0];
    images.push(image);
    const save = await request.post(`/api/projects/${project.id}/annotations/${image.id}`, {data: {boxes: [{
      class_id: LABEL_ORDER.indexOf(label), label, x1: 10, y1: 10, x2: 70, y2: 60,
    }], expected_version: image.annotation_version, source_content_sha256: image.content_sha256}});
    expect(save.ok()).toBeTruthy();
  }
  const created = await (await request.post(`/api/v12/projects/${project.id}/algorithms`, {data: {
    name: `母模型映射实时算法-${suffix}`, industry: '工业安全', algorithm_type: 'yolo_ultralytics', remark: '',
  }})).json();
  return {project, imageIds: images.map(item => item.id), algorithmId: created.algorithm.id};
}

const COCO80_NAMES = Array.from({length: 80}, (_, index) => `coco_${index + 1}`);
const OFFICIAL_80_MODEL = {
  value: 'official-yolo11n.pt', name: 'official-yolo11n.pt', label: '官方 yolo11n.pt',
  model_status: 'FOUND', trainable: true, public_mother_eligible: true, source: 'upload',
  framework: 'ultralytics', names: COCO80_NAMES, nc: 80,
  verification_method: 'official_release_sha256', validation_status: 'VERIFIED',
};
const OFFICIAL_SMALL_MODEL = {
  value: 'official-yolo11s.pt', name: 'official-yolo11s.pt', label: '官方 yolo11s.pt',
  model_status: 'FOUND', trainable: true, public_mother_eligible: true, source: 'upload',
  framework: 'ultralytics', names: ['person', 'bicycle'], nc: 2,
  verification_method: 'official_release_sha256', validation_status: 'VERIFIED',
};
const THIRD_TWO_MODEL = {
  value: 'third-fire-smoke.pt', name: 'third-fire-smoke.pt', label: '第三方烟火母模型',
  model_status: 'FOUND', trainable: true, public_mother_eligible: true, source: 'upload',
  framework: 'ultralytics', names: ['Fire', 'Smoke'], nc: 2,
};
const THIRD_EIGHTY_MODEL = {
  value: 'third-80.pt', name: 'third-80.pt', label: '第三方 80 类母模型',
  model_status: 'FOUND', trainable: true, public_mother_eligible: true, source: 'upload',
  framework: 'ultralytics', names: COCO80_NAMES, nc: 80,
  verification_method: 'unprivileged_bwrap', validation_status: 'VERIFIED',
};
const DISGUISED_MODEL = {
  value: 'yolo11n.pt', name: 'yolo11n.pt', label: '伪装成官方文件名的第三方权重',
  model_status: 'FOUND', trainable: true, public_mother_eligible: true, source: 'upload',
  framework: 'ultralytics', names: ['Fire', 'Smoke'], nc: 2,
  verification_method: 'unprivileged_bwrap', validation_status: 'VERIFIED',
};

async function openTraining(page, algorithmName) {
  await page.locator('[data-algorithm-card]', {hasText: algorithmName})
    .getByRole('button', {name: '训练', exact: true}).click();
  const dialog = page.getByRole('dialog', {name: '创建训练任务', exact: true});
  await expect(dialog).toBeVisible({timeout: 10_000});
  // The first paint can precede the async resource and base-model hydration.
  await expect(dialog.locator('#tr429MotherModel')).toBeEnabled();
  await expect.poll(() => page.evaluate(() => window.TrainingDraftRuntime.current()?.config?.model || ''))
    .toMatch(/\.pt$/);
  await returnToTrainingConfiguration(page);
  return dialog;
}

async function selectAllMaterials(page, dialog, imageIds) {
  await dialog.getByRole('button', {name: '选择训练素材'}).click();
  const picker = page.getByRole('dialog', {name: '选择本次训练素材'});
  await (await revealPickerAction(picker, '全选全部可用素材')).click();
  await expect(picker.locator('#trV3PickerCount')).toContainText(`已选 ${imageIds.length} 张`);
  await picker.getByRole('button', {name: '确认选择'}).click();
  await expect(dialog).toBeVisible();
}

async function preparePage(page, project, models) {
  await mockTrainingResources(page, models);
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
}

const requestContract = page => page.evaluate(() =>
  window.PlatformCore.trainingDraft.trainingDraftToRequest(state.trainingDraft, {}));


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

test('Official mother models adapt any custom label count without manual mapping', async ({page, request}) => {
  const {project, imageIds} = await seedLabeledProject(request, '官方');
  await preparePage(page, project, [OFFICIAL_80_MODEL, THIRD_TWO_MODEL]);
  const dialog = await openTraining(page, '母模型映射实时算法-官方');
  const mapping = dialog.locator('#tr429BaseLabelMapping');
  await expect(mapping).toBeVisible();
  await expect(mapping).toContainText('待选择训练标签');
  await expect(mapping).toContainText('请先选择训练素材及本次需要训练的标签');
  await expect(mapping).not.toContainText('类别数量不同');
  await expect(mapping.locator('select[data-base-label-source]')).toHaveCount(0);

  await selectAllMaterials(page, dialog, imageIds);
  const labels = dialog.locator('#trainingLabelContractPanel');
  await expect(labels).toContainText('fire');

  for (const [codes, count] of [[['fire'], 1], [['smoke'], 2], [['spark'], 3]]) {
    for (const code of codes) await labels.locator(`input[data-training-label-code="${code}"]`).check();
    await expect(mapping).toContainText('兼容性检查通过');
    await expect(mapping).toContainText('当前使用官方预训练母模型');
    await expect(mapping).toContainText('无需手动进行类别映射');
    await expect(mapping).toContainText('母模型原始类别 80 类');
    await expect(mapping).toContainText(`本次训练类别 ${count} 类`);
    await expect(mapping).toContainText('类别适配 自动');
    await expect(mapping).not.toContainText('类别数量不同');
    // No 80-class list and no mapping dropdown is ever rendered.
    await expect(mapping.locator('select[data-base-label-source]')).toHaveCount(0);
    await expect(mapping.locator('.base-label-map-row')).toHaveCount(0);
    const contract = await requestContract(page);
    expect(contract.train_labels).toEqual(['fire', 'smoke', 'spark'].slice(0, count));
    expect(contract.base_label_mapping).toBeUndefined();
  }

  // Switching to a third-party mother never carries an old mapping and uses the
  // normal (non-official) compatibility wording.
  await dialog.locator('#tr429MotherModel').selectOption(THIRD_TWO_MODEL.value);
  await expect.poll(() => page.evaluate(() => String(state.trainingDraft?.config?.model || '')))
    .toBe(THIRD_TWO_MODEL.value);
  await expect(mapping).toContainText('支持训练');
  await expect(mapping).toContainText('训练方式 自动类别适配');
  await expect(mapping).not.toContainText('官方预训练');
  await expect.poll(() => page.evaluate(() => state.trainingDraft?.config?.base_label_mapping ?? null)).toBeNull();
  await dialog.locator('#tr429MotherModel').selectOption(OFFICIAL_80_MODEL.value);
  await expect(mapping).toContainText('兼容性检查通过');
});

test('Third-party mother mapping follows label count and semantics in real time', async ({page, request}) => {
  const {project, imageIds} = await seedLabeledProject(request, '第三方');
  await preparePage(page, project, [THIRD_TWO_MODEL, OFFICIAL_80_MODEL]);
  const dialog = await openTraining(page, '母模型映射实时算法-第三方');
  const mapping = dialog.locator('#tr429BaseLabelMapping');
  await selectAllMaterials(page, dialog, imageIds);
  const labels = dialog.locator('#trainingLabelContractPanel');
  const fire = labels.locator('input[data-training-label-code="fire"]');
  const smoke = labels.locator('input[data-training-label-code="smoke"]');
  const spark = labels.locator('input[data-training-label-code="spark"]');

  // 2 classes vs 1 label: automatic adaptation, no mapping UI, no warning.
  await fire.check();
  await expect(mapping).toContainText('支持训练');
  await expect(mapping).toContainText('本次训练类别数量与母模型不同');
  await expect(mapping).toContainText('训练方式 自动类别适配');
  await expect(mapping).not.toContainText('类别数量不同');
  await expect(mapping.locator('select[data-base-label-source]')).toHaveCount(0);

  // Same count with matching names: automatic match.
  await smoke.check();
  await expect(mapping).toContainText('自动匹配成功');
  const source0 = mapping.locator('select[data-base-label-source="0"]');
  const source1 = mapping.locator('select[data-base-label-source="1"]');
  await expect(source0).toHaveValue('fire');
  await expect(source1).toHaveValue('smoke');
  expect((await requestContract(page)).base_label_mapping).toBeUndefined();

  // Adding a third label switches to automatic adaptation and drops the mapping.
  await spark.check();
  await expect(mapping).toContainText('支持训练');
  await expect(mapping).toContainText('本次训练类别 3 类');
  await expect(mapping.locator('select[data-base-label-source]')).toHaveCount(0);
  await expect.poll(() => page.evaluate(() => state.trainingDraft?.config?.base_label_mapping ?? null)).toBeNull();
  expect((await requestContract(page)).base_label_mapping).toBeUndefined();

  // Removing it returns to the same-count automatic match.
  await spark.uncheck();
  await expect(mapping).toContainText('自动匹配成功');
  await expect(source0).toHaveValue('fire');
  await expect(source1).toHaveValue('smoke');

  // Chinese labels of the same count cannot be matched automatically.
  await fire.uncheck();
  await smoke.uncheck();
  await labels.locator('input[data-training-label-code="cn_smoke"]').check();
  await labels.locator('input[data-training-label-code="cn_fire"]').check();
  await expect(mapping).toContainText('待确认');
  await expect(mapping).toContainText('请为每个原始类别选择唯一目标标签');
  await expect(mapping).not.toContainText('自动匹配成功');
  await mapping.locator('select[data-base-label-source="0"]').selectOption('cn_fire');
  await expect(mapping).toContainText('待确认');
  await mapping.locator('select[data-base-label-source="1"]').selectOption('cn_smoke');
  await expect(mapping).toContainText('映射已确认');
  const chinese = await requestContract(page);
  expect(chinese.train_labels).toEqual(['cn_smoke', 'cn_fire']);
  // The formal contract carries the three-state decision: a user-selected source
  // is a "mapped" decision, not a bare class id.
  expect(chinese.base_label_mapping).toEqual([
    {mode: 'mapped', source_class_id: 0, source_name: 'Fire', target_code: 'cn_fire'},
    {mode: 'mapped', source_class_id: 1, source_name: 'Smoke', target_code: 'cn_smoke'},
  ]);

  // Duplicate targets are refused and the persisted mapping is untouched.
  await mapping.locator('select[data-base-label-source="0"]').selectOption('cn_smoke');
  await expect(page.locator('#toast')).toContainText('同一个训练标签不能映射到多个原始类别');
  await expect(mapping.locator('select[data-base-label-source="0"]')).toHaveValue('cn_fire');
  await expect.poll(() => page.evaluate(() =>
    (state.trainingDraft?.config?.base_label_mapping || []).map(row => row.target_code)))
    .toEqual(['cn_fire', 'cn_smoke']);

  // Switching mothers clears the mapping and recomputes for the new model.
  await dialog.locator('#tr429MotherModel').selectOption(OFFICIAL_80_MODEL.value);
  await expect(mapping).toContainText('兼容性检查通过');
  await expect.poll(() => page.evaluate(() => state.trainingDraft?.config?.base_label_mapping ?? null)).toBeNull();
  expect((await requestContract(page)).base_label_mapping).toBeUndefined();
  await dialog.locator('#tr429MotherModel').selectOption(THIRD_TWO_MODEL.value);
  await expect(mapping).toContainText('待确认');
  await expect(mapping).not.toContainText('映射已确认');
});

test('Official identity comes from verified release evidence, never from the file name or class count', async ({page, request}) => {
  const {project, imageIds} = await seedLabeledProject(request, '身份');
  await preparePage(page, project, [DISGUISED_MODEL, THIRD_EIGHTY_MODEL, OFFICIAL_SMALL_MODEL, OFFICIAL_80_MODEL]);
  const dialog = await openTraining(page, '母模型映射实时算法-身份');
  const mapping = dialog.locator('#tr429BaseLabelMapping');
  await selectAllMaterials(page, dialog, imageIds);
  const labels = dialog.locator('#trainingLabelContractPanel');
  await labels.locator('input[data-training-label-code="fire"]').check();
  await labels.locator('input[data-training-label-code="smoke"]').check();

  // (1) A third-party weight named yolo11n.pt stays third-party.
  await expect.poll(() => page.evaluate(() => String(state.trainingDraft?.config?.model || '')))
    .toBe(DISGUISED_MODEL.value);
  await expect(mapping).toContainText('自动匹配成功');
  await expect(mapping).not.toContainText('官方预训练');
  await expect(mapping).not.toContainText('兼容性检查通过');

  // (2) An 80-class third-party model is not official merely by class count.
  await dialog.locator('#tr429MotherModel').selectOption(THIRD_EIGHTY_MODEL.value);
  await expect(mapping).toContainText('支持训练');
  await expect(mapping).toContainText('训练方式 自动类别适配');
  await expect(mapping).not.toContainText('兼容性检查通过');

  // (3) Verified official model with the same class count and different
  // semantics must not silently reuse the head: explicit mapping is required.
  await dialog.locator('#tr429MotherModel').selectOption(OFFICIAL_SMALL_MODEL.value);
  await expect(mapping).toContainText('待确认');
  await expect(mapping).toContainText('当前为官方母模型且本次训练类别数量相同');
  await expect(mapping).toContainText('仅当类别语义及顺序一致');
  await expect(mapping).not.toContainText('兼容性检查通过');
  await expect(mapping.locator('select[data-base-label-source]')).toHaveCount(2);

  // (4) The same verified official family with a different count adapts freely.
  await dialog.locator('#tr429MotherModel').selectOption(OFFICIAL_80_MODEL.value);
  await expect(mapping).toContainText('兼容性检查通过');
  await expect(mapping).toContainText('当前使用官方预训练母模型');
  await expect(mapping.locator('select[data-base-label-source]')).toHaveCount(0);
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
