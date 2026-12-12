import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {validatePreparedMotherModel} from '../../static/modules/training-submit.js';

const create = readFileSync(new URL('../../frontend/src/app/TrainingCreate.vue', import.meta.url), 'utf8');

test('external no-version training keeps public and own verified weights in the same selector', () => {
  assert.match(create, /baseMode=ref<"authoritative"\|"blocked"\|"mother">/);
  assert.match(create, /baseMode\.value='mother'/);
  assert.match(create, /placeholder="选择母模型"/);
  assert.match(create, /row\.algorithm_scope\?\.project_id===projectId&&row\.algorithm_scope\?\.algorithm_id===algorithmId/);
  assert.match(create, /return \[\.\.\.publicRows,\.\.\.scopedRows\]/);
  assert.doesNotMatch(create, /baseMode==='scoped'/);
  assert.doesNotMatch(create, /uploadScopedPt|applyScopedModelChoice/);
  assert.doesNotMatch(create, /只能使用本算法专属 PT/);
});

test('prepared model validation accepts public and own verified assets and refuses foreign assets', () => {
  const scoped={value:'asset:pt_'+'c'.repeat(24),model_status:'FOUND',trainable:true,
    source:'algorithm_upload',algorithm_scope:{project_id:'p',algorithm_id:'own'}};
  const target={base_models:[{value:'public.pt',model_status:'FOUND',trainable:true}],
    algorithm_base_models:[scoped]};
  const validate=(algorithmId,model)=>validatePreparedMotherModel({draft:{algorithmId,config:{model}},target});
  assert.equal(validate('own','public.pt'),true);
  assert.equal(validate('own',scoped.value),true);
  assert.throws(()=>validate('foreign',scoped.value),/母模型尚未预置/);
  scoped.trainable=false;
  assert.throws(()=>validate('own',scoped.value),/母模型尚未预置/);
});
