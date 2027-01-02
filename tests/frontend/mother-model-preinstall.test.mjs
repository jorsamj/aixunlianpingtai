import {runInNewContext} from 'node:vm';
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const resources = readFileSync(new URL('../../static/modules/resource-discovery.js', import.meta.url), 'utf8');
const app = readFileSync(new URL('../../static/app.js', import.meta.url), 'utf8');
const backend = readFileSync(new URL('../../app.py', import.meta.url), 'utf8');
const catalogApi = readFileSync(new URL('../../platform_core/runtime_catalog_api.py', import.meta.url), 'utf8');
const catalogService = readFileSync(new URL('../../platform_core/runtime_catalog_service.py', import.meta.url), 'utf8');
const controlPlane = readFileSync(new URL('../../platform_core/remote_training_tasks.py', import.meta.url), 'utf8');

test('training resources allow explicit trusted .pt preload into the existing durable model directory', () => {
  assert.match(resources,/data-rd-prepared-models/);
  assert.match(resources,/preparedMotherModels\(\)/);
  assert.match(resources,/uploadResourceMotherModel\(this\)/);
  assert.match(resources,/\/api\/v63\/base-models\/upload/);
  assert.match(backend,/root = DATA_DIR \/ "models"/);
  assert.match(backend,/app\.include_router\(create_runtime_catalog_router_4\(_runtime_catalog_service,\s*browser_actor=lambda request: _verified_operation_actor\(request\)\)\)/);
  assert.match(catalogApi,/@router\.post\('\/api\/v63\/base-models\/upload'\)[\s\S]*?return await service\(\)\.upload_preinstalled_base_model\(\s*file, project_id=project_id, algorithm_id=algorithm_id\s*\)/);
  const upload = catalogService.split('async def upload_preinstalled_base_model(')[1].split('\n    def ')[0];
  assert.match(upload,/root = data_dir \/ "models"/);
  assert.match(upload,/sha256_file\(path\)/);
  assert.match(upload,/os\.replace\(temp, path\)/);
  assert.match(upload,/_verify_official_mother_model_checkpoint\(\s*asset_path\s*\)/);
});

test('algorithm-scoped upload requires a complete scope and cannot replace an inherited base', () => {
  assert.match(catalogApi,/project_id: str = Form\(""\)/);
  assert.match(catalogApi,/algorithm_id: str = Form\(""\)/);
  assert.match(catalogService,/if bool\(project_id\) != bool\(algorithm_id\)/);
  assert.match(catalogService,/def _require_scoped_upload_algorithm/);
  assert.match(catalogService,/已有历史版本，必须自动继承最新正式有效 PT/);
  assert.match(catalogService,/algorithm_scope/);
  assert.match(catalogService,/public_mother_eligible/);
  assert.match(catalogService,/claim_mother_model_asset/);
  assert.match(catalogService,/MotherModelAssetConflict/);
});

test('mother-model verifier displays distinct environment, interrupted and model errors without extra modal owners', () => {
  assert.match(resources,/verificationEnvironment=assets\?\.verification_environment/);
  assert.match(resources,/PT_SANDBOX_NOT_CONFIGURED/);
  assert.match(resources,/PT_VERIFY_DEPENDENCY_MISSING/);
  assert.match(resources,/PT_VERIFY_INTERRUPTED/);
  assert.match(resources,/校验运行环境已配置/);
  assert.match(resources,/校验已中断/);
  assert.match(catalogService,/_public_mother_model_asset_status\(item\)/);
  assert.match(catalogService,/_mother_model_verifier_environment\(\)/);
  assert.doesNotMatch(resources,/window\.openMotherModelVerifierModal\s*=/);
});

test('first train task selects an actually prepared model; iteration remains version-owned', () => {
  assert.match(app,/id="tr429MotherModel"/);
  assert.match(app,/selectTrainingMotherModel429/);
  assert.match(app,/base\.hasPrevious/);
  assert.match(app,/model_status\|\|''\)\.toUpperCase\(\)==='FOUND'/);
  assert.match(backend,/payload\.model = frozen_mother_model/);
  assert.match(backend,/raw_request\["model"\] = frozen_mother_model/);
});

test('remote scheduler offers local preinstalled weights not downloadable official names', () => {
  assert.match(catalogService,/scheduler_models = _prepared_mother_model_rows\(\)/);
  assert.match(backend,/return _runtime_catalog_service\(\)\.training_options\(project_id=project_id, algorithm_id=algorithm_id\)/);
  assert.match(controlPlane,/REMOTE_TRAINING_BASE_MODEL_NOT_PREPARED/);
  assert.match(controlPlane,/self\._stage_direct_model\(/);
});

test('training resource rehydration delegates inherited base-model display to the single renderer', () => {
  const start = app.indexOf('window.applyTrainingCreationResources=function()');
  const end = app.indexOf('function eligibleFor(role)', start);
  assert.ok(start !== -1 && end > start);
  const resourceRefresh = app.slice(start, end);
  assert.match(resourceRefresh, /window\.syncTrainingMotherModel429\(\)/);
  assert.doesNotMatch(resourceRefresh, /modelSelect\.value\s*=/);
  assert.match(app, /window\.syncTrainingMotherModel429=syncMotherModel429/);
  assert.match(app, /select\.innerHTML=`<option value="">\$\{esc\(details\.versionName\)\} · \$\{esc\(details\.fileName\)\}<\/option>`/);
  assert.match(app, /loadTrainingBaseResolution429/);
  assert.match(app, /tr429BaseVersionFacts/);
});

test('unverified uploaded weights remain visible but disabled in first-training model picker', () => {
  assert.match(app, /window\.visibleTrainingTargets429=visibleTargets429/);
  assert.match(app, /m\.source==='preinstalled'/);
  assert.match(app, /id="tr429MotherModelHint"/);
  const select = {}, hint = {}, config = {};
  const target = {type:'local',environment_status:'AVAILABLE',base_models:[
    {value:'pending.pt',model_status:'FOUND',validation_status:'UNVERIFIED',trainable:false},
    {value:'official.pt',model_status:'FOUND',validation_status:'VERIFIED',trainable:true},
  ]};
  const context = {
    document:{getElementById:id=>id==='tr429MotherModel'?select:hint},
    window:{TrainingDraftRuntime:{update:({config:next})=>Object.assign(config,next)}},
    state:{},selectedTarget429:()=>target,cfg429:()=>config,esc:String,
  };
  const start = app.indexOf('  function preparedModels429(');
  const end = app.indexOf('  window.syncTrainingMotherModel429=',start);
  runInNewContext(app.slice(start,end)+'\nsyncMotherModel429();',context);
  assert.match(select.innerHTML, /value="pending.pt" disabled>.*等待安全校验/);
  assert.match(select.innerHTML, /value="official.pt"\s*>.*已就绪/);
  assert.equal(config.model,'official.pt');
  target.environment_status='UNAVAILABLE';
  runInNewContext('syncMotherModel429();',context);
  assert.match(select.innerHTML, /value="official.pt" disabled>.*本机训练环境尚不可用/);
  assert.match(hint.textContent, /本机训练环境尚不可用/);
  assert.equal(config.model,'');
  assert.match(resources, /官方可信 YOLO11n\/s\/m 权重按发布 SHA256 自动校验/);
});

test('pending public asset does not advertise direct training', () => {
  assert.match(resources, /公共资格未通过，不能直接用于训练/);
  assert.doesNotMatch(resources, /<p>\$\{escapeHtml\(row\.local_usage\?\.message/);
});
