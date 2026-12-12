import test from 'node:test';
import assert from 'node:assert/strict';
import {trainingBrowserScope} from '../../frontend/src/app/training-browser-scope.ts';

const source={versionId:'v1',evaluationId:'evaluation-a',candidateSetId:'set-a',actionId:'action-a'};
const actor=JSON.stringify(['changlian','same-name']);
const scope=(actorKey=actor, context=source, project='p', algorithm='algorithm-a')=>
  trainingBrowserScope(actorKey,project,algorithm,context);

test('training browser records separate identities including provider and all source fields',()=>{
  const original=scope();
  assert.equal(scope(),original);
  assert.notEqual(scope(JSON.stringify(['local','same-name'])),original);
  assert.notEqual(scope(actor,source,'another-project'),original);
  assert.notEqual(scope(actor,source,'p','another-algorithm'),original);
  for(const field of Object.keys(source)){
    assert.notEqual(scope(actor,{...source,[field]:'other'}),original);
  }
  assert.notEqual(trainingBrowserScope(actor,'p','algorithm-a'),original);
});
