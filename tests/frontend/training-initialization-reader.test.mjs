import test from 'node:test';
import assert from 'node:assert/strict';
import {trainingReaderApi} from '../../frontend/src/api/training-reader.ts';

test('initialization evidence uses the formal project and task route with the read signal', async () => {
  const signal = new AbortController().signal;
  const evidence = {
    ok: true, task_id: 'train-1', status: 'historical', available: false, source: '',
    receipt: null, verification: {valid: false, code: 'TRANSFER_RECEIPT_MISSING'},
    plan: null, contract: {status: 'historical', source: ''}, attempt: 0,
  };
  const reader = trainingReaderApi({projectId: 'project one', memory: {}, get: async (url, options) => {
    assert.equal(url, '/api/v62/projects/project%20one/tasks/train-1/model-initialization');
    assert.equal(options.signal, signal);
    return evidence;
  }});
  assert.deepEqual(await reader.modelInitialization('train-1', signal), evidence);
});

test('initialization reader rejects unbound and contradictory verified evidence', async () => {
  for (const evidence of [
    {task_id: 'another-task', status: 'pending'},
    {task_id: 'train-1', status: 'verified', available: true, verification: {valid: false},
      receipt: {task_id: 'train-1', status: 'verified'}},
    {task_id: 'train-1', status: 'verified', available: true, verification: {valid: true},
      receipt: {task_id: 'another-task', status: 'verified'}},
  ]) {
    const reader = trainingReaderApi({projectId: 'p', memory: {}, get: async () => ({
      ok: true, attempt: 1, verification: {valid: false}, ...evidence,
    })});
    await assert.rejects(() => reader.modelInitialization('train-1', new AbortController().signal), /回执/);
  }
});
