import {test,expect} from '@playwright/test';
import {execFileSync,spawn} from 'node:child_process';
import {mkdtempSync,readFileSync} from 'node:fs';
import {writeFile} from 'node:fs/promises';
import {basename,dirname,join,relative} from 'node:path';
import {tmpdir} from 'node:os';
import {createServer} from 'node:net';

const resources=String.raw`
import base64, hashlib, io, json, sys
from contextlib import redirect_stdout
from pathlib import Path
from PIL import Image, ImageDraw
with redirect_stdout(sys.stderr):
    import torch
    from ultralytics import YOLO
    model_root = Path(sys.argv[1]) / 'models'
    model_root.mkdir(exist_ok=True)
    digests = {}
    kinds = {}
    for i, name in enumerate(('bench-a.pt', 'bench-b.pt')):
        path = model_root / name
        torch.manual_seed(91 + i)
        # Synthetic structure-only checkpoint: it proves PT scanning, the safety
        # sandbox, registration and PREPARE, not an official pretrained mother model.
        YOLO('yolo11n.yaml').save(str(path))
        digests[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        kinds[name] = 'synthetic_yolo11n_yaml'
images = []
for position in range(7):
    image = Image.new('RGB', (96, 80), '#c4d6e5')
    draw = ImageDraw.Draw(image)
    draw.rectangle((4, 10, 94, 64), fill='#4b6270')
    draw.rectangle((15+position*7, 24, 32+position*7, 58), fill='#f0a25a')
    draw.line((2, 71, 94, 71), fill='white', width=2)
    data = io.BytesIO()
    image.save(data, 'PNG')
    images.append(base64.b64encode(data.getvalue()).decode())
print(json.dumps({'digests': digests, 'images': images, 'python': sys.executable, 'kinds': kinds}))
`;
const discovery=String.raw`
import app
from platform_core.resource_discovery.tasks import ResourceDiscoveryHandler
from platform_core.task_runtime import Scheduler, TaskKind
scheduler = Scheduler(app.shared_task_repository(), app.shared_task_artifacts(), 'browser-discovery',
                      {TaskKind.RESOURCE_DISCOVERY: ResourceDiscoveryHandler(app.DATA_DIR)}, {'resource.discovery'})
assert scheduler.run_once()
`;
const prepare=String.raw`
import app, json, sys
from platform_core.remote_training_tasks import TrainingPrepareHandler
from platform_core.task_runtime import Scheduler, TaskKind
from platform_core.task_runtime.payload_publications import VERSION_REF
repo, artifacts = app.shared_task_repository(), app.shared_task_artifacts()
task_id, preparation_id = sys.argv[2:]
scheduler = Scheduler(repo, artifacts, 'browser-prepare',
                      {TaskKind.TRAINING_PREPARE: TrainingPrepareHandler(app.DATA_DIR)}, {'training.prepare'})
assert scheduler.run_once()
child = repo.get(preparation_id)
assert child.status.value == 'SUCCEEDED', (child.status.value, child.error, child.attempt)
parent = repo.get(task_id)
payload = artifacts.read_json(task_id, parent.payload_ref)
# The READY publication transfers the frozen target contract onto the parent:
# the preparation gate is replaced by the real execution capability, stage
# becomes 'queued', and the resource key is the one frozen at admission.
expected_capabilities = sorted(set(payload.get('target_required_capabilities') or ['training.ultralytics']))
expected_resource_key = str(payload.get('target_resource_key') or '')
match = VERSION_REF.fullmatch(parent.payload_ref)
receipt = (artifacts.payload_reader.read_payload_publication_receipt(task_id, match['operation'])
           if match else None)
activation = (receipt.metadata or {}).get('activation') if receipt is not None else None
gate_capabilities = {'training.input.ready', 'deployment.input.pending',
                     'training.prepare', 'deployment.prepare'}
diagnostic = {
    'child': {'task_id': child.task_id, 'kind': child.kind.value, 'status': child.status.value,
              'error': child.error, 'attempt': child.attempt},
    'parent': {'task_id': parent.task_id, 'project_id': parent.project_id, 'status': parent.status.value,
               'stage': parent.stage, 'required_capabilities': list(parent.required_capabilities),
               'resource_key': parent.resource_key, 'payload_ref': parent.payload_ref,
               'attempt': parent.attempt, 'error': parent.error},
    'expected': {'stage': 'queued', 'required_capabilities': expected_capabilities,
                 'resource_key': expected_resource_key},
    'publication': {'phase': receipt.identity.data['phase'] if receipt is not None else None,
                    'activation': activation,
                    'fingerprint': receipt.identity.operation_id if receipt is not None else None},
    'training_input_state': payload.get('training_input_state'),
    'input_freeze_ref': payload.get('input_freeze_ref'),
}
print(json.dumps(diagnostic), file=sys.stderr)
assert parent.status.value == 'QUEUED', diagnostic
assert parent.stage == 'queued', diagnostic
assert list(parent.required_capabilities) == expected_capabilities, diagnostic
assert parent.resource_key == expected_resource_key, diagnostic
assert not gate_capabilities.intersection(parent.required_capabilities), diagnostic
assert match is not None and receipt is not None, diagnostic
assert receipt.identity.data['phase'] == 'training.ready', diagnostic
assert receipt.identity.task_id == task_id, diagnostic
assert activation is not None and set(activation) == {'resource_key', 'required_capabilities', 'stage'}, diagnostic
assert activation['resource_key'] == expected_resource_key and activation['stage'] == 'queued', diagnostic
assert sorted(set(activation['required_capabilities'])) == expected_capabilities, diagnostic
assert str(payload.get('training_input_state') or '').upper() == 'READY', diagnostic
frozen = artifacts.read_json(task_id, payload['input_freeze_ref'])
print(json.dumps({'child': child.task_id, 'parent': parent.task_id, 'model': payload.get('mother_model_asset'),
                  'base_version_id': payload.get('base_version_id'),
                  'reference_version_id': payload.get('reference_version_id'),
                  'effective_base_version_id': payload.get('effective_base_version_id'),
                  'train': payload['train_image_ids'], 'test': payload['test_image_ids'],
                  'selection': payload.get('train_selection_ref'), 'images': frozen['images'],
                  'snapshot': frozen['snapshot_id'], 'train_only': frozen['split'].get('train_only_image_ids'),
                  'plan': payload['label_contract']['transfer_plan'], 'diagnostic': diagnostic}))
`;
const train=String.raw`
import app, hashlib, json, os, subprocess, sys
from pathlib import Path
from platform_core.algorithms import list_algorithms
root, task_id, project_id, algorithm_id = sys.argv[1:]
assert os.environ.get('GITHUB_ACTIONS') == 'true' and os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted'
assert Path(root).name.startswith('xjalgo-browser-') and app.DATA_DIR.resolve() == Path(root).resolve()
repo, artifacts = app.shared_task_repository(), app.shared_task_artifacts()
before = repo.get(task_id)
assert before.project_id == project_id and before.status.value == 'QUEUED', before
payload = artifacts.read_json(task_id, before.payload_ref)
assert payload.get('target', 'local') == 'local', payload.get('target')
assert payload.get('requested_device', payload.get('device')) == 'cpu'
assert payload['epochs'] == 1 and payload['imgsz'] == 96
completed = subprocess.run(
    [sys.executable, 'task_worker.py', '--data-dir', root, '--roles', 'training', '--once'],
    capture_output=True, text=True, timeout=150,
    env={**os.environ, 'OMP_NUM_THREADS': '2', 'MKL_NUM_THREADS': '2'},
)
after = repo.get(task_id)
assert completed.returncode == 0 and after.status.value == 'SUCCEEDED', (after.status.value, after.error, completed.stderr[-2500:])
result = artifacts.read_json(task_id, after.result_ref)
version = next(row for item in list_algorithms(Path(root) / 'projects' / project_id / 'algorithms.json')
               if item['id'] == algorithm_id for row in item['versions'] if row['id'] == result['version_id'])
assert version['training_lineage']['task_id'] == task_id and version['snapshot_id'] == result['snapshot_id']
assert version['artifact_verified'] is True
models = {}
for name in ('best', 'last'):
    ref = result[f'{name}_model_ref']
    path = artifacts.artifact_path(task_id, ref)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert any(row['ref'] == ref and row['sha256'] == digest for row in result['verified_models'])
    models[name] = {'sha256': digest, 'size_bytes': path.stat().st_size}
assert result['training_report']['metrics'], result['training_report'].get('metrics')
# Durable trainings keep epoch telemetry in the task metrics database; the formal
# report reader reuses that same owner instead of inventing a report history.
from platform_core.training_metrics import read_metrics
telemetry = read_metrics(artifacts.artifact_path(task_id, 'training-metrics.sqlite3'), include_history=True)
assert telemetry.get('epochs'), telemetry
# The real trainer had both lifecycle wrappers installed, not just intended.
assert telemetry.get('recorder_capabilities') == {
    'final_eval_guard': True, 'checkpoint_recorder': True}, {
    'recorder_capabilities': telemetry.get('recorder_capabilities'),
    'runtime_batch': telemetry.get('runtime_batch'),
    'keys': sorted(telemetry.keys()),
}
# Only real training epochs may appear: final_eval re-enters on_fit_epoch_end with a
# temporarily incremented epoch, which must stay separate validation evidence.
assert [row['epoch'] for row in telemetry['epochs']] == list(range(1, len(telemetry['epochs']) + 1)), telemetry['epochs']
# The hardened runtime stops the trainer once best.pt is stripped and performs the
# formal validation in a separate process, so a worker-side final_validation is
# not a product invariant. When it exists it must describe this phase's real run.
final_validation = telemetry.get('final_validation')
if final_validation is not None:
    assert final_validation.get('phase') == 'training', final_validation
# The archived best.pt identity is recorded from the real save, not inferred.
assert telemetry.get('best_epoch') == 1, telemetry.get('best_epoch')
assert telemetry.get('best_checkpoint_epoch') == 1, telemetry.get('best_checkpoint_epoch')
# The archive carries the recorded save identity: the delivered file is the one
# the recorder saw, at this epoch/phase, with the real size and SHA.
archive = result['training_report'].get('model_archive') or {}
assert archive.get('selection_rule') == 'final_segment_best_else_last', archive
assert archive.get('archived_phase') == 'training', archive
# final_eval strips the optimizer from best.pt before validating it, so the
# archived bytes may bind through the recorded final validation. The epoch must
# still be the real save epoch, never an invented one.
assert archive['best']['identity'] in {
    'recorded_save', 'final_validation_model', 'post_save_rewrite'}, archive
assert archive['best']['evidence'] in {'checkpoint_history', 'final_validation'}, archive
assert archive['best']['phase'] == 'training', archive
assert archive['best']['checkpoint_epoch'] == 1, archive
assert archive['best']['size_bytes'] == models['best']['size_bytes'], archive
assert archive['best'].get('sha256'), archive
assert archive['last']['identity'] in {'recorded_save', 'post_save_rewrite'}, archive
assert archive['last']['evidence'] == 'last_checkpoint_history', archive
latest_epoch = telemetry.get('latest_epoch')
assert isinstance(latest_epoch, dict), latest_epoch
assert archive['last']['checkpoint_epoch'] == int(latest_epoch.get('epoch') or 0), archive
assert archive['last']['phase'] == 'training', archive
assert archive['last']['size_bytes'] == models['last']['size_bytes'], archive
assert result['training_report'].get('best_metrics'), result['training_report'].get('metrics')
assert result['training_report'].get('metrics_basis') == 'archived_best_checkpoint_validation'
evaluated = result['evaluation']
assert evaluated['status'] == 'succeeded' and evaluated['image_count'] == 1
assert evaluated['benchmark_scope']['test_image_count'] == 1
assert evaluated['benchmark_scope']['binding_level'] == 'bundle_verified'
# The independent blind Test must have consumed the archived primary inference
# weight: best.pt when present, otherwise the archived last.pt. This is the
# actual weight identity, not the training base or a filename suffix.
primary_inference_sha256 = models['best']['sha256'] if result.get('best_model_ref') else models['last']['sha256']
assert evaluated.get('model_sha256') == primary_inference_sha256, (
    evaluated.get('model_sha256'), primary_inference_sha256)
# The formal blind benchmark keeps its documented minimum inference size: a small
# training size is raised for the Test inference instead of failing the training.
assert int(evaluated['protocol'].get('predict_imgsz') or 0) >= 128, evaluated.get('protocol')
# Diagnostic evidence for the inherited version: the formal Schema v1 lineage keeps
# its base identity nested at training_lineage.base.version_id, while the version
# row separately carries the top-level base_version_id. Both must name the same
# base; this diagnostic is printed before any browser assertion consumes it.
initialization_path = artifacts.artifact_path(task_id, 'model-initialization.json')
initialization = (
    json.loads(initialization_path.read_text(encoding='utf-8'))
    if initialization_path.exists() else None)
lineage = version.get('training_lineage') or {}
print(json.dumps({'task':task_id,'attempt':after.attempt,'version':version['id'],
                  'lineage':lineage,
                  'lineage_base':lineage.get('base'),
                  'version_base_version_id':version.get('base_version_id'),
                  'version_parent_version_id':version.get('parent_version_id'),
                  'initialization':({
                      key: initialization.get(key) for key in (
                          'status','task_id','execution_attempt','source_sha256',
                          'plan_digest','resolved_strategy','target_nc')
                  } | {'verified': (initialization.get('verification') or {}).get('verified')}
                  ) if isinstance(initialization, dict) else None,
                  'snapshot':result['snapshot_id'],'models':models,'test':evaluated['benchmark_scope'],
                  'protocol':evaluated['protocol'],
                  'model_archive':archive,
                  'metrics_basis':result['training_report'].get('metrics_basis'),
                  'training_metrics':{'best_epoch':telemetry.get('best_epoch'),
                    'best_checkpoint_epoch':telemetry.get('best_checkpoint_epoch'),
                    'best_checkpoint_phase':telemetry.get('best_checkpoint_phase'),
                    'last_checkpoint_epoch':telemetry.get('last_checkpoint_epoch'),
                    'last_checkpoint_phase':telemetry.get('last_checkpoint_phase'),
                    'last_checkpoint_history':telemetry.get('last_checkpoint_history'),
                    'final_validation':telemetry.get('final_validation'),
                    'final_validations':telemetry.get('final_validations'),
                    'checkpoint_history':telemetry.get('checkpoint_history'),
                    'recorder_capabilities':telemetry.get('recorder_capabilities'),
                    'epochs':len(telemetry.get('epochs') or [])},
                  'evaluation':{'status':evaluated.get('status'),'image_count':evaluated.get('image_count'),
                    'ground_truth_box_count':evaluated.get('ground_truth_box_count'),
                    'prediction_box_count':evaluated.get('prediction_box_count'),
                    'error_sample_count':evaluated.get('error_sample_count'),
                    'model_sha256':evaluated.get('model_sha256'),
                    'protocol':evaluated.get('protocol')}}))
`;

test('a real registered and verified non-default mother model reaches the isolated PREPARE in one browser',async({page,request},info)=>{
  const hostedTraining=process.env.GITHUB_ACTIONS==='true'&&process.env.RUNNER_ENVIRONMENT==='github-hosted';
  // The hosted chain now performs the real single-run CPU training plus the formal
  // report readback inside this one browser scenario (the worker script alone allows
  // 170s). The previous 330s budget was sized for a chain that never got past the
  // confirmation dialog; it no longer describes this flow. No assertion is relaxed.
  test.setTimeout(hostedTraining?900000:180000);
  await page.setViewportSize({width:1280,height:720});
  const label='person';
  const name='门岗安全帽隔离首训';
  const projectResponse=await request.post('/api/projects',{data:{name,labels:[{code:label,display_name:'行人'}]}});
  expect(projectResponse.ok()).toBe(true);
  const project=(await projectResponse.json()).id;
  const api=`/api/v12/projects/${project}`;
  const algorithmResponse=await request.post(api+'/algorithms',{data:{name,algorithm_type:'yolo_ultralytics',industry:'安全'}});
  expect(algorithmResponse.ok()).toBe(true);
  const algorithm=(await algorithmResponse.json()).algorithm.id;
  const received=(method,pathname)=>page.waitForResponse(response=>
    response.request().method()===method&&new URL(response.url()).pathname===pathname,{timeout:60000});
  await page.goto(`/app/#/projects/${project}/nodes/environments`);
  await page.getByRole('tab',{name:'本机扫描',exact:true}).click();
  const scan=page.getByRole('region',{name:'本机母模型扫描',exact:true});
  const scanResult=received('POST','/api/v63/base-models/discovered/scan');
  await scan.getByRole('button',{name:'扫描授权目录',exact:true}).click();
  const accepted=await scanResult;
  expect(accepted.status()).toBe(202);
  const {task_id:scanId,scan_roots:[root]}=await accepted.json();
  const data=dirname(root);
  expect(basename(data)).toMatch(/^xjalgo-browser-/);
  expect(relative(tmpdir(),data)).toBe(basename(data));
  const python=(source,...args)=>execFileSync('python',['-c',source,data,...args],{
    env:{...process.env,MC_TRAIN_DATA_DIR:data,MC_PLATFORM_VERSION:'browser-test',
      MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS:'1',YOLO_CONFIG_DIR:join(data,'ultralytics')},
    timeout:source===train?170000:60000,encoding:'utf8',
  }).trim();
  // Product owners keep diagnostics on stderr; the helper still reads the last JSON
  // document on stdout so a stray informational line can never break the chain.
  const asJson=text=>{
    const line=text.split('\n').reverse()
      .find(row=>row.trim().startsWith('{')&&row.trim().endsWith('}'));
    if(line===undefined)throw new Error('no JSON document on the helper stdout: '+text.slice(-800));
    return JSON.parse(line);
  };
  const input=asJson(python(resources));
  const env=await request.post('/api/ultralytics_env/select',{data:{python_path:input.python}});
  expect(env.ok(),await env.text()).toBe(true);
  python(discovery);
  await scan.getByRole('button',{name:'刷新扫描结果'}).click();
  await expect(scan.getByRole('status')).toContainText('扫描完成');
  await expect(scan.getByText('bench-b.pt',{exact:true})).toBeVisible();
  for(const [width,height] of [[1280,720],[1366,768],[1440,900],[1920,1080]]){
    await page.setViewportSize({width,height});
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    await expect(scan.getByText('bench-b.pt',{exact:true})).toBeInViewport();
    await page.screenshot({path:info.outputPath(`mother-model-discovery-${width}x${height}.png`),animations:'disabled'});
  }
  await page.setViewportSize({width:1280,height:720});
  await scan.getByRole('button',{name:'选择本页',exact:true}).click();
  await scan.getByText('确认所选权重属于通用母模型',{exact:true}).click();
  const registration=received('POST',`/api/v63/base-models/discovered/scans/${scanId}/register`);
  await scan.getByRole('button',{name:'登记并安全校验',exact:true}).click();
  expect((await registration).status()).toBe(202);
  python(discovery);
  await scan.getByRole('button',{name:'刷新登记结果'}).click();
  if(process.platform!=='linux'){
    await expect(scan.getByText(/登记成功 0，失败 2/)).toBeVisible();
    await expect(scan.getByText(/PT_SANDBOX_NOT_CONFIGURED/)).toHaveCount(2);
  }
  const images=[];
  let independent,independent2,negative,negativeImage;
  for(const [i,content] of input.images.entries()){
    const uploaded=await request.post(`/api/projects/${project}/images`,{multipart:{
      dataset_id:'default',files:{name:i===4?'independent-test.png':i===5?'negative-pool.png':i===6?'independent-test-2.png':`train-gate-${i}.png`,
        mimeType:'image/png',buffer:Buffer.from(content,'base64')},
    }});
    expect(uploaded.ok()).toBe(true);
    const image=(await uploaded.json()).uploaded[0];
    if(i===5){negative=image.id;negativeImage=image;continue}
    if(i===4)independent=image.id;
    else if(i===6)independent2=image.id;
    else images.push(image.id);
    const gt=await request.post(`/api/projects/${project}/annotations/${image.id}`,{data:{
      boxes:[{class_id:0,label,x1:15+i*7,y1:24,x2:32+i*7,y2:58}],annotation_state:'annotated',
      reviewed_label_codes:[label],expected_version:image.annotation_version,source_content_sha256:image.content_sha256,
    }});
    expect(gt.ok(),await gt.text()).toBe(true);
  }
  const ready=await request.post(`/api/v52/projects/${project}/images/mark-ready`,{data:{image_ids:[...images,independent,independent2,negative]}});
  expect(ready.ok()).toBe(true);
  const pool=`/api/v61/projects/${project}/negative-pool`;
  const category=await request.post(pool+'/categories',{data:{name:'排除背景目标的负样本'}});
  expect(category.ok()).toBe(true);
  const membership=await request.post(pool+'/members',{data:{
    image_ids:[negative],action:'add',category_ids:[(await category.json()).id],require_empty_gt:true,
  }});
  expect(membership.ok(),await membership.text()).toBe(true);
  expect(await membership.json()).toMatchObject({affected:1});
  // The project pool is the training-only source; the target algorithm pool is the formal
  // negative qualification admitted by PREPARE. Promote the reviewed negative through the same
  // owner instead of relying on the project-wide association.
  const algorithmMembership=await request.post(pool+'/members',{data:{
    image_ids:[negative],action:'add',category_ids:[(await category.json()).id],
    algorithm_id:algorithm,require_empty_gt:true,
  }});
  expect(algorithmMembership.ok(),await algorithmMembership.text()).toBe(true);
  expect(await algorithmMembership.json()).toMatchObject({affected:1});
  const publicMembers=await request.get(pool,{params:{membership_scope:'project',page:1,page_size:10}});
  expect(publicMembers.ok(),await publicMembers.text()).toBe(true);
  const publicPage=await publicMembers.json();
  expect(publicPage).toMatchObject({scope_kind:'project',total:1});
  expect(publicPage.items.map(row=>row.id)).toEqual([negative]);
  const scopedMembers=await request.get(pool,{params:{algorithm_id:algorithm,membership_scope:'algorithm',page:1,page_size:10}});
  expect(scopedMembers.ok(),await scopedMembers.text()).toBe(true);
  const scopedPage=await scopedMembers.json();
  expect(scopedPage).toMatchObject({scope_kind:'algorithm',total:1});
  expect(scopedPage.items.map(row=>row.id)).toEqual([negative]);
  const annotations=`/api/projects/${project}/annotations/${negative}`;
  const beforeReview=await request.get(annotations);
  expect(beforeReview.ok(),await beforeReview.text()).toBe(true);
  const before=(await beforeReview.json()).annotation;
  const review=await request.post(`/api/v62/projects/${project}/training-materials/review-negative`,{data:{
    algorithm_asset_id:algorithm,train_labels:[label],confirmed:true,items:[{
      image_id:negative,expected_version:before.version,source_content_sha256:negativeImage.content_sha256,
    }],
  }});
  expect(review.ok(),await review.text()).toBe(true);
  expect(await review.json()).toMatchObject({succeeded:[negative]});
  const reviewed=await request.get(annotations);
  expect(reviewed.ok(),await reviewed.text()).toBe(true);
  const truth=await reviewed.json();
  expect(truth.image.content_sha256).toBe(negativeImage.content_sha256);
  expect(truth.annotation).toMatchObject({annotation_state:'confirmed_empty',boxes:[]});
  test.skip(process.platform!=='linux','Windows verified the fail-closed checkpoint probe and real negative review. PREPARE requires Linux bubblewrap.');
  await expect(scan.getByText(/登记成功 2，失败 0/),await scan.innerText()).toBeVisible();
  const listed=await request.get('/api/v63/base-models/assets');
  const assets=(await listed.json()).items.filter(item=>Object.values(input.digests).includes(item.sha256));
  expect(assets).toHaveLength(2);
  expect(assets.every(item=>item.validation_status==='VERIFIED'&&item.trainable&&item.public_mother_eligible)).toBe(true);
  const training=page.getByRole('dialog',{name:'创建训练任务',exact:true});
  const mother=training.locator('.el-form-item').filter({hasText:'母模型'});
  const enter=async()=>{
    await page.getByRole('button',{name:'新建训练',exact:true}).click();
    await training.getByRole('button',{name:new RegExp(name)}).click();
    await expect(mother.getByRole('combobox')).toBeVisible();
  };
  await page.goto(`/app/#/projects/${project}/training/tasks`);
  await enter();
  const optionsResponse=await request.get('/api/training_options',{params:{project_id:project,algorithm_id:algorithm}});
  expect(optionsResponse.ok(),await optionsResponse.text()).toBe(true);
  const target=(await optionsResponse.json()).targets.find(item=>item.status==='ready');
  expect(target?.type).toBe('local');
  const options=target.base_models.filter(item=>assets.some(asset=>asset.sha256===item.sha256));
  expect(options).toHaveLength(2);
  const selectedModel=mother.locator('.el-select__selected-item').filter({hasText:options[0].name});
  await expect(selectedModel).toBeVisible();
  const {name:selection}=options[1];
  const model=assets.find(item=>item.sha256===options[1].sha256);
  await mother.locator('.el-select__wrapper').click();
  await page.getByRole('option',{name:new RegExp(selection)}).click();
  await expect(mother).toContainText(selection);
  await expect(training.getByRole('heading',{name:'数据与模型',exact:true})).toBeVisible();
  await training.getByRole('button',{name:/选择训练素材 · 正样本组/}).click();
  const picker=page.getByRole('dialog',{name:'选择训练素材',exact:true});
  await picker.getByRole('textbox',{name:'图片名称',exact:true}).fill('train-gate');
  await picker.getByRole('button',{name:'搜索',exact:true}).click();
  const targetCheckbox=picker.getByRole('checkbox',{name:'选择 train-gate-0.png',exact:true});
  await expect(targetCheckbox).toBeEnabled();
  const targetCard=picker.locator('.training-material-gallery article').filter({
    has: page.getByRole('checkbox',{name:'选择 train-gate-0.png',exact:true}),
  });
  await expect(targetCard).toBeVisible();
  await expect(targetCard).toContainText('train-gate-0.png');
  const freeze=received('POST',`/api/v62/projects/${project}/training-materials/selection-reference`);
  await picker.getByRole('button',{name:'冻结全部筛选结果',exact:true}).click();
  const receipt=await freeze;
  expect(receipt.ok(),await receipt.text()).toBe(true);
  const frozen=await receipt.json();
  expect(frozen.count).toBe(images.length);
  await picker.getByRole('button',{name:'确认选择',exact:true}).click();
  await expect(training.getByRole('button',{name:/正样本组 4 张/})).toBeVisible();
  await training.getByText(label,{exact:true}).click();
  const negativePage=received('POST',`/api/v62/projects/${project}/training-materials/role-page`);
  await training.getByRole('button',{name:/从公共池添加负样本/}).click();
  const poolPage=await negativePage;
  expect(poolPage.ok(),await poolPage.text()).toBe(true);
  expect(poolPage.request().postDataJSON()).toMatchObject({
    algorithm_asset_id:algorithm,role:'train',negative_pool_only:true,negative_pool_scope:'project',
    train_labels:[label],history_policy:'new_for_algorithm',
  });
  expect((await poolPage.json()).items).toEqual([expect.objectContaining({
    id:negative,filename:'negative-pool.png',sample_role:'confirmed_negative',
  })]);
  await expect(picker.getByText('negative-pool.png',{exact:true})).toBeVisible();
  await picker.getByRole('button',{name:'冻结筛选中的正式负样本',exact:true}).click();
  await expect(picker.getByText('已冻结 1 张',{exact:true})).toBeVisible();
  await picker.getByRole('button',{name:'应用负样本选择',exact:true}).click();
  await expect(training.getByRole('button',{name:/从公共池添加负样本 · 1 张/})).toBeVisible();
  await training.locator('.el-form-item').filter({hasText:'划分模式'}).locator('.el-select__wrapper').click();
  await page.getByRole('option',{name:'独立 Test',exact:true}).click();
  await training.getByRole('button',{name:/选择独立 Test/}).click();
  await expect(picker.getByRole('combobox',{name:'素材来源'})).toHaveCount(0);
  await expect(picker.getByText('negative-pool.png',{exact:true})).toHaveCount(0);
  await picker.getByRole('row').filter({hasText:'independent-test.png'}).locator('.el-checkbox').click();
  await picker.getByRole('button',{name:'确认选择',exact:true}).click();
  await expect(training.getByRole('button',{name:/选择独立 Test · 1 张/})).toBeVisible();
  await training.getByRole('button',{name:'下一步',exact:true}).click();
  await expect(training.getByRole('heading',{name:'训练方案',exact:true})).toBeVisible();
  if(hostedTraining){
    await training.getByText('自定义',{exact:true}).click();
    await training.locator('.el-form-item').filter({has:page.getByText('设备',{exact:true})}).locator('.el-select__wrapper').click();
    await page.getByRole('option',{name:/^CPU/}).click();
    const common=training.getByRole('region',{name:'常用训练参数'});
    for(const [label,value] of [['Epochs','1'],['图像尺寸','96']]){
      const input=common.locator('.el-form-item').filter({has:page.getByText(label,{exact:true})}).getByRole('spinbutton');
      await expect(input).toBeVisible({timeout:10000});
      await input.fill(value,{timeout:10000});
      await input.press('Tab',{timeout:10000});
      await expect(input).toHaveValue(value,{timeout:10000});
    }
    // Batch 位于折叠的高级参数区，必须先展开真实可见的直属 summary，不能把嵌套的“参数来源”当作高级参数开关。
    const advancedSummary=training.locator('details.training-advanced > summary').filter({hasText:'高级参数'});
    await expect(advancedSummary).toHaveCount(1);
    const advanced=advancedSummary.locator('..');
    if(!(await advanced.evaluate(node=>node.open)))await advancedSummary.click();
    await expect(advanced).toHaveAttribute('open','');
    const batch=advanced.locator('.el-form-item').filter({has:page.getByText('Batch',{exact:true})}).getByRole('spinbutton');
    await expect(batch).toBeVisible({timeout:10000});
    await batch.fill('1',{timeout:10000});
    await batch.press('Tab',{timeout:10000});
    await expect(batch).toHaveValue('1',{timeout:10000});
    const workers=advanced.locator('.el-form-item').filter({has:page.getByText('Workers',{exact:true})}).getByRole('spinbutton');
    await expect(workers).toBeVisible({timeout:10000});
    await workers.fill('0',{timeout:10000});
    await workers.press('Tab',{timeout:10000});
    await expect(workers).toHaveValue('0',{timeout:10000});
  }
  await training.getByRole('button',{name:'下一步',exact:true}).click();
  await expect(training.getByRole('heading',{name:'确认创建',exact:true})).toBeVisible();
  await training.getByRole('button',{name:'取消',exact:true}).click();
  await expect(training).toBeHidden();
  await page.reload();
  await enter();
  await expect(mother).toContainText(selection);
  await page.screenshot({path:info.outputPath('mother-model-restored-draft-1280x720.png'),animations:'disabled'});
  await expect(training.getByRole('button',{name:/正样本组 4 张/})).toBeVisible();
  await expect(training.getByRole('checkbox',{name:label,exact:true})).toBeChecked();
  await expect(training.getByRole('button',{name:/选择独立 Test · 1 张/})).toBeVisible();
  // 刷新恢复后必须先回到「训练方案」步骤，才能核验该步骤的真实控件；仅托管环境有自定义参数。
  await training.getByRole('button',{name:'下一步',exact:true}).click({timeout:15000});
  await expect(training.getByRole('heading',{name:'训练方案',exact:true})).toBeVisible();
  if(hostedTraining){
    const restoredCommon=training.getByRole('region',{name:'常用训练参数'});
    await expect(restoredCommon).toBeVisible({timeout:10000});
    for(const [label,value] of [['Epochs','1'],['图像尺寸','96']])
      await expect(restoredCommon.locator('.el-form-item').filter({has:page.getByText(label,{exact:true})}).getByRole('spinbutton')).toHaveValue(value,{timeout:10000});
    const restoredAdvancedSummary=training.locator('details.training-advanced > summary').filter({hasText:'高级参数'});
    await expect(restoredAdvancedSummary).toHaveCount(1);
    const restoredAdvanced=restoredAdvancedSummary.locator('..');
    if(!(await restoredAdvanced.evaluate(node=>node.open)))await restoredAdvancedSummary.click({timeout:10000});
    await expect(restoredAdvanced).toHaveAttribute('open','');
    await expect(restoredAdvanced.locator('.el-form-item').filter({has:page.getByText('Batch',{exact:true})}).getByRole('spinbutton')).toHaveValue('1',{timeout:10000});
    await expect(restoredAdvanced.locator('.el-form-item').filter({has:page.getByText('Workers',{exact:true})}).getByRole('spinbutton')).toHaveValue('0',{timeout:10000});
  }
  const backgroundReview=training.getByText('我确认审核本次训练范围内全部背景素材，允许后台正式资格核验',{exact:true});
  await expect(backgroundReview).toBeVisible();
  await backgroundReview.click();
  await training.getByRole('button',{name:'下一步',exact:true}).click();
  await expect(training.getByRole('heading',{name:'确认创建',exact:true})).toBeVisible();
  await expect(training.locator('[data-device-state]')).toHaveAttribute('data-device-state','ready',{timeout:30000});
  await training.getByRole('button',{name:'核验并创建训练',exact:true}).click({timeout:15000});
  const confirmation=page.getByRole('dialog',{name:'确认本次训练',exact:true});
  const start=received('POST',api+'/train/start');
  await confirmation.getByRole('button',{name:'确认核验并创建',exact:true}).click({timeout:15000});
  const admitted=await start;
  expect(admitted.status(),await admitted.text()).toBe(202);
  const {task,preparation_task_id:preparationId}=await admitted.json();
  const taskId=task.task_id;
  const startBody=admitted.request().postDataJSON();
  expect(startBody).toMatchObject({model:`asset:${model.asset_id}`,review_all_training_backgrounds:true});
  if(hostedTraining)expect(startBody).toMatchObject({
    epochs:1,imgsz:96,batch:1,workers:0,device:'cpu',resource_strategy:'manual',
  });
  const prepared=asJson(python(prepare,taskId,preparationId));
  expect(prepared).toMatchObject({child:preparationId,parent:taskId,model:{asset_id:model.asset_id,sha256:model.sha256}});
  expect(prepared.snapshot).toMatch(/^[a-f0-9]{64}$/);
  expect(prepared.selection).toBeTruthy();
  expect(prepared.images.map(row=>row.id).sort()).toEqual([...images,independent,negative].sort());
  expect(prepared.train.sort()).toEqual([...images,negative].sort());
  expect(prepared.test).toEqual([independent]);
  expect(prepared.train_only).toEqual([negative]);
  expect(prepared.plan.source.sha256).toBe(model.sha256);
  await training.getByRole('button',{name:'查看训练任务',exact:true}).click();
  await expect(page.getByRole('dialog',{name:'任务详情',exact:true})).toBeVisible();
  const evidence=info.outputPath('verified-training-input.json');
  await writeFile(evidence,JSON.stringify(prepared,null,2));
  await info.attach('verified-training-input.json',{path:evidence,contentType:'application/json'});
  await page.screenshot({path:info.outputPath('mother-model-prepared-task-1280x720.png'),animations:'disabled'});
  if(hostedTraining){
    const archived=asJson(python(train,taskId,project,algorithm));
    expect(archived).toMatchObject({task:taskId,snapshot:prepared.snapshot});
    // Evidence first: the completed training, model artifacts and the frozen Test evaluation
    // are written before the report read, so a report defect can never hide them.
    const buildSha=process.env.GITHUB_SHA||'';
    const archiveEvidence={...archived,build_sha:buildSha,actual_status:'SUCCEEDED'};
    const archivePath=info.outputPath('verified-training-archive.json');
    await writeFile(archivePath,JSON.stringify(archiveEvidence,null,2));
    await info.attach('verified-training-archive.json',{path:archivePath,contentType:'application/json'});
    const modelPath=info.outputPath('verified-model-artifacts.json');
    await writeFile(modelPath,JSON.stringify({build_sha:buildSha,task:taskId,attempt:archived.attempt,
      version:archived.version,snapshot:archived.snapshot,models:archived.models,
      model_archive:archived.model_archive,metrics_basis:archived.metrics_basis,
      training_metrics:archived.training_metrics,
      fixture_kind:input.kinds,pretrained_fixture:'REAL_PRETRAINED_FIXTURE_PENDING'},null,2));
    await info.attach('verified-model-artifacts.json',{path:modelPath,contentType:'application/json'});
    const evaluationPath=info.outputPath('verified-test-evaluation.json');
    await writeFile(evaluationPath,JSON.stringify({build_sha:buildSha,task:taskId,version:archived.version,
      evaluation:archived.evaluation,benchmark_scope:archived.test,training_metrics:archived.training_metrics},null,2));
    await info.attach('verified-test-evaluation.json',{path:evaluationPath,contentType:'application/json'});
    let reportBody=null,reportFailure=null;
    try{
      const report=await request.get(`/api/v44/projects/${project}/jobs/${taskId}/report`,{
        params:{reader_view:true,algorithm_id:algorithm,version_id:archived.version},
      });
      const text=await report.text();
      expect(report.ok(),text).toBe(true);
      reportBody=JSON.parse(text);
      expect(reportBody).toMatchObject({
        job_id:taskId,version_id:archived.version,history:[expect.objectContaining({epoch:1})],
      });
      // The report separates the recorded best row from the final epoch and never derives
      // best from the last row; a one-epoch run legitimately has best === final.
      expect(['report','history']).toContain(reportBody.metric_source);
      expect(reportBody.result.final_epoch??reportBody.result.completed_epochs).toBe(1);
      expect(Object.keys(reportBody.final_metrics||{}).length).toBeGreaterThan(0);
      expect(Object.keys(reportBody.best_metrics||{}).length).toBeGreaterThan(0);
      expect(reportBody.best_checkpoint_epoch).toBe(1);
      // The report's best metrics are bound to the archived checkpoint identity.
      expect(reportBody.model_binding).toMatchObject({
        basis:'archived_checkpoint',archived_phase:'training',
      });
      expect(['recorded_save','final_validation_model','post_save_rewrite']).toContain(reportBody.model_binding.identity);
      expect(reportBody.model_binding.best).toMatchObject({
        checkpoint_epoch:1,phase:'training',file_name:'best.pt',
      });
      expect(reportBody.history_source).toBe('telemetry');
      // Recorded evaluation counts are exposed without inventing samples.
      expect(reportBody.evaluation_summary).toMatchObject({status:'succeeded',image_count:1});
      // The recorded best identity must match the telemetry the recorder actually wrote.
      expect(archived.training_metrics.best_epoch).toBe(1);
      // The independent Test consumed the same archived primary weight bytes.
      expect(archived.evaluation.model_sha256).toBe(archived.models.best.sha256);
    }catch(error){reportFailure=String(error?.message||error)}
    // The report read is recorded even when it fails; the training evidence above stays valid.
    const readerPath=info.outputPath('verified-report-reader.json');
    await writeFile(readerPath,JSON.stringify({build_sha:buildSha,task:taskId,ok:!reportFailure,
      failure:reportFailure,metric_source:reportBody?.metric_source??null,
      history_source:reportBody?.history_source??null,
      final_epoch:reportBody?.result?.final_epoch??null,
      best_epoch:reportBody?.result?.best_epoch??null,
      final_metrics:reportBody?.final_metrics??null,best_metrics:reportBody?.best_metrics??null,
      model_binding:reportBody?.model_binding??null,
      evaluation_summary:reportBody?.evaluation_summary??null,
      history_total:reportBody?.history_total??null},null,2));
    await info.attach('verified-report-reader.json',{path:readerPath,contentType:'application/json'});
    if(reportFailure)throw new Error(`formal report read failed: ${reportFailure}`);
    // G18.1 product flow: the same non-empty report must be readable through the
    // real PC UI — list → task detail → independent report dialog → close →
    // original task detail tab restored.
    await page.setViewportSize({width:1280,height:720});
    await page.goto(`/app/#/projects/${project}/training/tasks?task=${encodeURIComponent(taskId)}`);
    // Reload so the detail mounts after training and loads the current log instead
    // of the creation-time log cached by the pre-training dialog.
    await page.reload();
    const detailDialog=page.getByRole('dialog',{name:'任务详情',exact:true});
    await expect(detailDialog).toBeVisible({timeout:30000});
    const detailBox=await detailDialog.boundingBox();
    const viewport=page.viewportSize();
    expect(detailBox).not.toBeNull();
    expect(Math.abs(detailBox.x+detailBox.width/2-viewport.width/2)).toBeLessThanOrEqual(2);
    expect(detailBox.x).toBeGreaterThanOrEqual(0);
    expect(detailBox.x+detailBox.width).toBeLessThanOrEqual(viewport.width+1);
    // G17.2 real-backend evidence: the task detail shows this task's real
    // execution attempt and retry identity, and the log tab renders the real
    // training log instead of an empty placeholder.
    const diagnosticsTab=detailDialog.getByRole('tab',{name:'日志与诊断',exact:true});
    await diagnosticsTab.click();
    await expect(diagnosticsTab).toHaveAttribute('aria-selected','true');
    const logPanel=detailDialog.locator('pre[aria-label="训练日志"]');
    await expect(logPanel).toBeVisible({timeout:30000});
    await expect(logPanel).not.toBeEmpty();
    expect((await logPanel.textContent())||'').toMatch(/Ultralytics|epochs completed|Epoch/i);
    // The same labels exist in the model-initialization receipt pane; scope the
    // attempt/retry assertions to the diagnostics pane.
    const diagnosticsPane=detailDialog.getByRole('tabpanel').filter({hasText:'技术诊断'});
    const attemptValue=diagnosticsPane.locator('dt').filter({hasText:'执行尝试'})
      .locator('xpath=following-sibling::dd[1]');
    await expect(attemptValue).toHaveText('1');
    const retryValue=diagnosticsPane.locator('dt').filter({hasText:'重试自'})
      .locator('xpath=following-sibling::dd[1]');
    await expect(retryValue).toHaveText('未提供');
    const originalTab=detailDialog.getByRole('tab',{name:'数据与配置',exact:true});
    await originalTab.click();
    await expect(originalTab).toHaveAttribute('aria-selected','true');
    await detailDialog.getByRole('button',{name:'训练报告',exact:true}).click();
    const reportDialog=page.getByRole('dialog',{name:'训练报告与评测',exact:true});
    await reportDialog.getByText('冻结样本分布与完整技术证据',{exact:true}).click();
    await expect(reportDialog.getByRole('heading',{name:'Val 指标',exact:true})).toBeVisible({timeout:30000});
    const reportBox=await reportDialog.boundingBox();
    expect(reportBox).not.toBeNull();
    expect(Math.abs(reportBox.x+reportBox.width/2-viewport.width/2)).toBeLessThanOrEqual(2);
    expect(reportBox.x).toBeGreaterThanOrEqual(0);
    expect(reportBox.x+reportBox.width).toBeLessThanOrEqual(viewport.width+1);
    await expect(reportDialog.getByRole('heading',{name:'独立 Test 指标',exact:true})).toBeVisible();
    await expect(reportDialog.getByRole('heading',{name:'归档模型绑定证据',exact:true})).toBeVisible();
    const bindingPanel=reportDialog.getByRole('region',{name:'归档模型绑定证据'});
    await expect(bindingPanel).toBeVisible();
    await expect(bindingPanel.locator('dt').filter({hasText:'归档身份'})
      .locator('xpath=following-sibling::dd[1]'))
      .toHaveText(/已记录的真实保存|final_eval 验证模型|保存后最终校验副本/);
    await expect(bindingPanel.locator('dt').filter({hasText:'最近权重身份'})
      .locator('xpath=following-sibling::dd[1]'))
      .toHaveText(/已记录的真实保存|保存后最终校验副本/);
    await expect(bindingPanel.locator('dt').filter({hasText:'最近权重保存轮次'})
      .locator('xpath=following-sibling::dd[1]')).toHaveText('1');
    await expect(reportDialog.getByRole('heading',{name:/归档 best\.pt 指标/})).toBeVisible();
    await page.screenshot({path:info.outputPath('training-report-nonempty-1280x720.png'),animations:'disabled'});
    await reportDialog.getByRole('button',{name:'关闭此对话框',exact:true}).click({timeout:15000});
    await expect(reportDialog).toBeHidden();
    await expect(detailDialog).toBeVisible();
    await expect(originalTab).toHaveAttribute('aria-selected','true');
    await page.screenshot({path:info.outputPath('training-detail-restored-1280x720.png'),animations:'disabled'});
    // G03.1: the version remark is written and read back through the real UI,
    // and the version that is still the algorithm's current version cannot be
    // deleted without the explicit rollback contract.
    await page.goto(`/app/#/projects/${project}/algorithms?algorithm=${encodeURIComponent(algorithm)}&version=${encodeURIComponent(archived.version)}`);
    const remark=page.getByRole('textbox',{name:'版本备注',exact:true});
    await expect(remark).toBeVisible({timeout:30000});
    const remarkValue=`隔离版本备注 ${taskId.slice(-8)}`;
    const remarkSave=page.waitForResponse(response=>response.request().method()==='PUT'
      &&new URL(response.url()).pathname.endsWith(`/versions/${archived.version}`));
    await remark.fill(remarkValue);
    await page.getByRole('button',{name:'保存版本备注并核验',exact:true}).click();
    const saved=await remarkSave;
    expect(saved.ok(),await saved.text()).toBe(true);
    await page.reload();
    const reloadedRemark=page.getByRole('textbox',{name:'版本备注',exact:true});
    await expect(reloadedRemark).toBeVisible({timeout:30000});
    await expect(reloadedRemark).toHaveValue(remarkValue);
    // G15.1: train again from the real first version in the same browser chain.
    await page.goto(`/app/#/projects/${project}/training/tasks`);
    await page.getByRole('button',{name:'新建训练',exact:true}).click();
    await training.getByRole('button',{name:new RegExp(name)}).click();
    const inheritedBase=training.locator('[aria-label="自动继承训练基座"]');
    await expect(inheritedBase).toBeVisible({timeout:30000});
    await expect(training.locator('.el-form-item').filter({hasText:'母模型'})).toHaveCount(0);
    // Inherited training defaults to "new materials for this algorithm"; reuse
    // the first version's frozen Train set through the real historical-material
    // picker instead of expecting the same four files to be "new" again.
    await training.getByRole('button',{name:'上一版本训练素材',exact:true}).click({timeout:15000});
    const historical=page.getByRole('dialog',{name:'上一版本训练素材',exact:true});
    await expect(historical.getByText(/历史 Train [45] 张/)).toBeVisible({timeout:30000});
    // The server marks members that are no longer reusable; select exactly the
    // enabled rows and use their real count instead of assuming all four names.
    const historicalStatus=await historical.getByText(/历史 Train \d+ 张 · 本页可复用 \d+ 张/).innerText();
    const reusable=Number(/本页可复用 (\d+) 张/.exec(historicalStatus)?.[1]||0);
    expect(reusable).toBeGreaterThan(0);
    const historicalRows=historical.locator('tbody tr');
    for(let index=0;index<await historicalRows.count();index++){
      const label=historicalRows.nth(index).locator('label.el-checkbox');
      if(((await label.getAttribute('class'))||'').includes('is-disabled'))continue;
      await label.click({timeout:10000});
    }
    await expect(historical.getByText(new RegExp(`已选 ${reusable} 张`))).toBeVisible({timeout:10000});
    await historical.getByRole('button',{name:/冻结并加入本次选择/}).click({timeout:15000});
    await expect(training.getByRole('button',{name:new RegExp(`正样本组 ${reusable} 张`)})).toBeVisible({timeout:30000});
    // The inherited base already carries its historical train-only negative set;
    // the draft legitimately shows zero explicit negatives, so do not require a
    // new pool selection for the second version.
    await training.locator('.el-form-item').filter({hasText:'划分模式'}).locator('.el-select__wrapper').click();
    await page.getByRole('option',{name:'独立 Test',exact:true}).click();
    await training.getByRole('button',{name:/选择独立 Test/}).click();
    await picker.getByRole('row').filter({hasText:'independent-test-2.png'}).locator('.el-checkbox').click({timeout:15000});
    await picker.getByRole('button',{name:'确认选择',exact:true}).click();
    await expect(training.getByRole('button',{name:/选择独立 Test · 1 张/})).toBeVisible({timeout:30000});
    await training.getByRole('button',{name:'下一步',exact:true}).click({timeout:15000});
    await expect(training.getByRole('heading',{name:'训练方案',exact:true})).toBeVisible();
    if(hostedTraining){
      await training.getByText('自定义',{exact:true}).click();
      await training.locator('.el-form-item').filter({has:page.getByText('设备',{exact:true})}).locator('.el-select__wrapper').click();
      await page.getByRole('option',{name:/^CPU/}).click();
      const secondCommon=training.getByRole('region',{name:'常用训练参数'});
      for(const [field,value] of [['Epochs','1'],['图像尺寸','96']]){
        const input=secondCommon.locator('.el-form-item').filter({has:page.getByText(field,{exact:true})}).getByRole('spinbutton');
        await input.fill(value,{timeout:10000});
        await input.press('Tab',{timeout:10000});
        await expect(input).toHaveValue(value,{timeout:10000});
      }
      const secondAdvancedSummary=training.locator('details.training-advanced > summary').filter({hasText:'高级参数'});
      await expect(secondAdvancedSummary).toHaveCount(1);
      const secondAdvanced=secondAdvancedSummary.locator('..');
      if(!(await secondAdvanced.evaluate(node=>node.open)))await secondAdvancedSummary.click();
      await expect(secondAdvanced).toHaveAttribute('open','');
      for(const [field,value] of [['Batch','1'],['Workers','0']]){
        const input=secondAdvanced.locator('.el-form-item').filter({has:page.getByText(field,{exact:true})}).getByRole('spinbutton');
        await input.fill(value,{timeout:10000});
        await input.press('Tab',{timeout:10000});
        await expect(input).toHaveValue(value,{timeout:10000});
      }
    }
    const secondBackground=training.getByText('我确认审核本次训练范围内全部背景素材，允许后台正式资格核验',{exact:true});
    if(await secondBackground.isVisible().catch(()=>false))await secondBackground.click();
    await training.getByRole('button',{name:'下一步',exact:true}).click({timeout:15000});
    await expect(training.getByRole('heading',{name:'确认创建',exact:true})).toBeVisible();
    await expect(training.locator('[data-device-state]')).toHaveAttribute('data-device-state','ready',{timeout:30000});
    await training.getByRole('button',{name:'核验并创建训练',exact:true}).click({timeout:15000});
    const secondConfirmation=page.getByRole('dialog',{name:'确认本次训练',exact:true});
    const secondStart=received('POST',api+'/train/start');
    await secondConfirmation.getByRole('button',{name:'确认核验并创建',exact:true}).click({timeout:15000});
    const admittedSecond=await secondStart;
    expect(admittedSecond.status(),await admittedSecond.text()).toBe(202);
    const secondStartBody=admittedSecond.request().postDataJSON();
    expect(secondStartBody.base_version_id??secondStartBody.reference_version_id??secondStartBody.effective_base_version_id)
      .toBe(archived.version);
    const secondAdmitted=await admittedSecond.json();
    const secondTask=secondAdmitted.task.task_id;
    const secondPrepared=asJson(python(prepare,secondTask,secondAdmitted.preparation_task_id));
    expect(secondPrepared.base_version_id??secondPrepared.reference_version_id??secondPrepared.effective_base_version_id)
      .toBe(archived.version);
    // Precise frozen initialization contract: the plan's own source identity must
    // name the first version and its archived weight bytes. A substring match over
    // the whole plan JSON is not evidence that the base weights are consumed.
    expect(secondPrepared.plan?.source?.kind).toBe('previous_version');
    expect(secondPrepared.plan?.source?.base_version_id).toBe(archived.version);
    expect(secondPrepared.plan?.source?.sha256).toBe(archived.models.best.sha256);
    expect(secondPrepared.plan?.plan_digest?.length).toBeGreaterThan(0);
    const secondArchived=asJson(python(train,secondTask,project,algorithm));
    // Print the real second-version evidence before asserting it so a missing
    // formal field yields an inspectable trace instead of another blind fix.
    console.log('[inherited-training-second-archive] '+JSON.stringify({
      version:secondArchived.version,
      lineage_base:secondArchived.lineage_base,
      lineage_task:secondArchived.lineage?.task_id,
      version_base_version_id:secondArchived.version_base_version_id,
      version_parent_version_id:secondArchived.version_parent_version_id,
      initialization:secondArchived.initialization,
    }));
    expect(secondArchived.version).not.toBe(archived.version);
    const secondVersion=secondArchived.version;
    // Schema v1 keeps the base identity nested at training_lineage.base.version_id.
    // A flat lineage.base_version_id never existed; reading it reported a false
    // backend defect while PREPARE had already proven the inherited base.
    expect(secondArchived.lineage?.schema_version).toBe(1);
    expect(secondArchived.lineage?.task_id).toBe(secondTask);
    expect(secondArchived.lineage?.base?.version_id).toBe(archived.version);
    // The version row's own top-level projection must agree with the nested
    // lineage: a mismatch here is a real persistence gap, not a test shape issue.
    expect(secondArchived.version_base_version_id).toBe(archived.version);
    expect(secondArchived.version_parent_version_id).toBe(archived.version);
    // The verified initialization receipt consumed the first version's archived
    // weights under exactly the plan PREPARE froze for this second task.
    expect(secondArchived.initialization?.status).toBe('verified');
    expect(secondArchived.initialization?.verified).toBe(true);
    expect(secondArchived.initialization?.task_id).toBe(secondTask);
    expect(secondArchived.initialization?.source_sha256).toBe(archived.models.best.sha256);
    expect(secondArchived.initialization?.plan_digest).toBe(secondPrepared.plan?.plan_digest);
    const secondDetail=await request.get(`/api/v12/projects/${project}/algorithms/${encodeURIComponent(algorithm)}?asset_view=true&version_id=${encodeURIComponent(secondVersion)}`);
    expect(secondDetail.ok(),await secondDetail.text()).toBe(true);
    // G03.1 reference protection now targets the new current version: the formal
    // contract is HTTP 409 with this exact error code, not any generic 4xx.
    const currentDelete=await request.delete(`/api/v12/projects/${project}/algorithms/${encodeURIComponent(algorithm)}/versions/${encodeURIComponent(secondVersion)}`);
    expect(currentDelete.status()).toBe(409);
    expect(await currentDelete.json()).toMatchObject({code:'ALGORITHM_CURRENT_VERSION_DELETE_FORBIDDEN'});
    const stillCurrent=await request.get(`/api/v12/projects/${project}/algorithms/${encodeURIComponent(algorithm)}`);
    expect(stillCurrent.ok(),await stillCurrent.text()).toBe(true);
    expect((await stillCurrent.json()).algorithm.current_version_id).toBe(secondVersion);
    // G03.1 rollback to the first version returns the original operation receipt.
    await page.goto(`/app/#/projects/${project}/algorithms?algorithm=${encodeURIComponent(algorithm)}`);
    const targetRow=page.getByRole('row').filter({hasText:archived.version});
    await expect(targetRow).toBeVisible({timeout:30000});
    await targetRow.locator('button[aria-label^="版本操作"]').click();
    await page.getByRole('menuitem',{name:'回退本地版本',exact:true}).click({timeout:15000});
    const rollbackDialog=page.getByRole('dialog',{name:'删除当前版本并回退',exact:true});
    await expect(rollbackDialog).toBeVisible();
    const rollback=page.waitForResponse(response=>response.request().method()==='POST'
      &&new URL(response.url()).pathname.endsWith(`/versions/${archived.version}/rollback`),{timeout:60000});
    await rollbackDialog.getByRole('button',{name:'确认删除当前版本并回退',exact:true}).click({timeout:15000});
    const rollbackResponse=await rollback;
    expect(rollbackResponse.ok(),await rollbackResponse.text()).toBe(true);
    expect(await rollbackResponse.json()).toMatchObject({
      action:'rollback_and_delete',deleted_version_id:secondVersion,current_version_id:archived.version,
    });
    const afterRollback=await request.get(`/api/v12/projects/${project}/algorithms/${encodeURIComponent(algorithm)}`);
    expect(afterRollback.ok(),await afterRollback.text()).toBe(true);
    expect((await afterRollback.json()).algorithm.current_version_id).toBe(archived.version);
    await page.screenshot({path:info.outputPath('algorithm-version-remark-1280x720.png'),animations:'disabled'});
  }
});

test('a scoped uploaded PT reaches real CPU first training, initialization and formal version archive',async({request},info)=>{
  const hostedTraining=process.env.GITHUB_ACTIONS==='true'&&process.env.RUNNER_ENVIRONMENT==='github-hosted';
  test.skip(!hostedTraining,'GitHub-hosted Linux CPU fixture only');
  test.setTimeout(900000);
  const data=mkdtempSync(join(tmpdir(),'xjalgo-browser-exclusive-'));
  const env={...process.env,MC_TRAIN_DATA_DIR:data,MC_PLATFORM_VERSION:'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS:'1',YOLO_CONFIG_DIR:join(data,'ultralytics')};
  const socket=createServer();
  await new Promise(resolve=>socket.listen(0,'127.0.0.1',resolve));
  const {port}=socket.address();
  await new Promise(resolve=>socket.close(resolve));
  const origin=`http://127.0.0.1:${port}`;
  const child=spawn('python',['-m','uvicorn','app:app','--host','127.0.0.1','--port',String(port)],
    {env,windowsHide:true,stdio:'ignore'});
  const python=(source,...args)=>execFileSync('python',['-c',source,data,...args],{
    env,timeout:source===train?170000:60000,encoding:'utf8',
  }).trim();
  const asJson=text=>{
    const line=text.split('\n').reverse().find(row=>row.trim().startsWith('{')&&row.trim().endsWith('}'));
    if(line===undefined)throw new Error('no JSON document: '+text.slice(-800));
    return JSON.parse(line);
  };
  const seedAlgorithm=String.raw`
import sys
from pathlib import Path
from platform_core.algorithms import save_algorithms
root=Path(sys.argv[1]); project=sys.argv[2]; algorithm=sys.argv[3]
algorithms=root/'projects'/project/'algorithms.json'
algorithms.parent.mkdir(parents=True, exist_ok=True)
save_algorithms(algorithms,[{
    'id':algorithm,'name':'专属PT首训算法','source_type':'EXTERNAL_IMPORT',
    'provider_type':'CHANGLIAN','versions':[],
}])
`;
  try{
    await expect.poll(async()=>{
      try{return (await request.get(origin+'/api/health')).status()}catch{return 0}
    },{timeout:30000}).toBe(200);
    const projectResponse=await request.post(origin+'/api/projects',{data:{
      name:'专属PT首训隔离',labels:[{code:'person',display_name:'行人'}],
    }});
    expect(projectResponse.ok(),await projectResponse.text()).toBe(true);
    const project=(await projectResponse.json()).id;
    const algorithm='scoped-pt-first';
    python(seedAlgorithm,project,algorithm);
    const input=asJson(python(resources));
    // The isolated Web process has not selected an Ultralytics interpreter yet.
    // Without the same explicit environment selection the public chain performs,
    // training_options reports the local target as warning instead of ready and
    // admission cannot prove the local training runtime.
    const selectedEnv=await request.post(origin+'/api/ultralytics_env/select',{data:{python_path:input.python}});
    expect(selectedEnv.ok(),await selectedEnv.text()).toBe(true);
    const trainIds=[];
    let testId='';
    for(const [index,content] of input.images.slice(0,5).entries()){
      const uploaded=await request.post(origin+`/api/projects/${project}/images`,{multipart:{
        dataset_id:'default',files:{name:`exclusive-${index}.png`,mimeType:'image/png',buffer:Buffer.from(content,'base64')},
      }});
      expect(uploaded.ok(),await uploaded.text()).toBe(true);
      const image=(await uploaded.json()).uploaded[0];
      if(index===4){testId=image.id}else{trainIds.push(image.id)}
      const gt=await request.post(origin+`/api/projects/${project}/annotations/${image.id}`,{data:{
        boxes:[{class_id:0,label:'person',x1:15+index*7,y1:24,x2:32+index*7,y2:58}],
        annotation_state:'annotated',reviewed_label_codes:['person'],
        expected_version:image.annotation_version,source_content_sha256:image.content_sha256,
      }});
      expect(gt.ok(),await gt.text()).toBe(true);
    }
    const ready=await request.post(origin+`/api/v52/projects/${project}/images/mark-ready`,{
      data:{image_ids:[...trainIds,testId]},
    });
    expect(ready.ok(),await ready.text()).toBe(true);
    const payload=readFileSync(join(data,'models','bench-b.pt'));
    const uploaded=await request.post(origin+'/api/v63/base-models/upload',{multipart:{
      project_id:project,algorithm_id:algorithm,
      file:{name:'exclusive.pt',mimeType:'application/octet-stream',buffer:payload},
    }});
    expect(uploaded.ok(),await uploaded.text()).toBe(true);
    const uploadedAsset=await uploaded.json();
    expect(uploadedAsset).toMatchObject({
      algorithm_scope:{project_id:project,algorithm_id:algorithm},public_mother_eligible:false,
      validation_status:'UNVERIFIED',
    });
    const assetId=uploadedAsset.asset_id;
    const verifyStartedAt=Date.now()/1000;
    const verify=await request.post(origin+`/api/v63/base-models/assets/${assetId}/verify`);
    expect(verify.status(),await verify.text()).toBe(202);
    // This endpoint owns a fenced sandbox probe inside the real Web process; it
    // deliberately creates no RESOURCE_DISCOVERY task. Bind the observation to
    // the exact asset identity, SHA and scope returned by the upload, not to an
    // unrelated scheduler task.
    expect(await verify.json()).toMatchObject({
      accepted:true,asset_id:assetId,validation_status:'CHECKING',
    });
    let verifiedAsset=null;
    await expect.poll(async()=>{
      const assets=await request.get(origin+'/api/v63/base-models/assets');
      const row=(await assets.json()).items.find(row=>row.asset_id===assetId);
      verifiedAsset=row?{status:row.validation_status,sha256:row.sha256,
        scope:row.algorithm_scope,started:row.validation_started_at,
        error:row.validation_error,trainable:row.trainable,
        public_mother_eligible:row.public_mother_eligible}:null;
      return verifiedAsset;
    },{timeout:120000,intervals:[250,500,1000,2000]}).toMatchObject({
      status:'VERIFIED',sha256:input.digests['bench-b.pt'],
      scope:{project_id:project,algorithm_id:algorithm},error:'',trainable:true,
      public_mother_eligible:false,
    });
    expect(verifiedAsset.started).toBeGreaterThanOrEqual(verifyStartedAt-1);
    const optionsResponse=await request.get(origin+'/api/training_options',{
      params:{project_id:project,algorithm_id:algorithm},
    });
    expect(optionsResponse.ok(),await optionsResponse.text()).toBe(true);
    const target=(await optionsResponse.json()).targets.find(row=>row.status==='ready');
    expect(target?.algorithm_base_models?.some(row=>row.asset_id===assetId)).toBe(true);
    const started=await request.post(origin+`/api/v12/projects/${project}/train/start`,{data:{
      admission_mode:'background',framework:'ultralytics',algorithm_asset_id:algorithm,
      model:`asset:${assetId}`,split_mode:'independent_test_set',
      train_image_ids:trainIds,test_image_ids:[testId],train_labels:['person'],
      experiment_percent:null,validation_percent:20,device:'cpu',epochs:1,imgsz:96,
      batch:1,workers:0,resource_strategy:'manual',review_all_training_backgrounds:true,
    }});
    expect(started.status(),await started.text()).toBe(202);
    const admission=await started.json();
    const taskId=admission.task?.task_id||admission.task_id;
    const preparationId=admission.preparation_task_id;
    expect(taskId).toBeTruthy();expect(preparationId).toBeTruthy();
    const prepared=asJson(python(prepare,taskId,preparationId));
    expect(prepared.model).toMatchObject({asset_id:assetId,sha256:input.digests['bench-b.pt']});
    expect(prepared.plan.source.sha256).toBe(input.digests['bench-b.pt']);
    expect(prepared.snapshot).toMatch(/^[a-f0-9]{64}$/);
    expect(prepared.plan.plan_digest).toBeTruthy();
    expect(prepared.images.map(row=>row.id).sort()).toEqual([...trainIds,testId].sort());
    expect(prepared.train.sort()).toEqual([...trainIds].sort());
    expect(prepared.test).toEqual([testId]);
    const archived=asJson(python(train,taskId,project,algorithm));
    expect(archived).toMatchObject({task:taskId,snapshot:prepared.snapshot});
    expect(archived.models.best.sha256).toMatch(/^[a-f0-9]{64}$/);
    expect(archived.models.last.sha256).toMatch(/^[a-f0-9]{64}$/);
    expect(archived.evaluation.model_sha256).toBe(archived.models.best.sha256);
    expect(archived.initialization).toMatchObject({
      status:'verified',verified:true,task_id:taskId,
      source_sha256:input.digests['bench-b.pt'],plan_digest:prepared.plan.plan_digest,
    });
    expect(archived.lineage?.task_id).toBe(taskId);
    const versionUrl=`/api/v12/projects/${project}/algorithms/${encodeURIComponent(algorithm)}`;
    const version=await request.get(origin+versionUrl+`?asset_view=true&version_id=${encodeURIComponent(archived.version)}`);
    expect(version.ok(),await version.text()).toBe(true);
    const versionBody=await version.json();
    expect(versionBody).toMatchObject({
      project_id:project,algorithm_id:algorithm,
    });
    expect(versionBody.version).toMatchObject({
      id:archived.version,artifact_verified:true,
    });
    // The same version id is never readable through another project's owner.
    const otherProject=await request.get(origin+`/api/v12/projects/not-${project}/algorithms/${encodeURIComponent(algorithm)}?asset_view=true&version_id=${encodeURIComponent(archived.version)}`);
    expect(otherProject.status()).toBe(404);
  }finally{
    child.kill();
  }
});
