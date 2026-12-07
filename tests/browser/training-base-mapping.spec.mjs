import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {execFileSync} from 'node:child_process';
import {test, expect} from '@playwright/test';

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
