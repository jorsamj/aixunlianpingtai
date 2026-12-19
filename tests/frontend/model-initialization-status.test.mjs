import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const runtime = readFileSync(
  new URL('../../static/modules/training-recovery-runtime.js', import.meta.url), 'utf8');

test('the task detail uses the formal initialization status vocabulary', () => {
  for (const status of ['historical', 'pending', 'initializing', 'awaiting_remote_result',
    'verified', 'failed', 'invalid_evidence']) {
    assert.match(runtime, new RegExp(`\\b${status}:`), status);
  }
  assert.match(runtime, /MODEL_INIT_STATUS_LABELS/);
  // A managed task is never labelled historical just because job.json has no
  // projection: the status slot is filled from the formal endpoint.
  assert.match(runtime, /data-training-model-init-status/);
  assert.doesNotMatch(runtime, /data-training-model-init="historical">历史任务未记录初始化详情/);
});

test('the status reader is bounded, bound to the open task and cancellable', () => {
  assert.match(runtime, /\/tasks\/\$\{encodeURIComponent\(taskId\)\}\/model-initialization/);
  assert.match(runtime, /initStatusRequest/);
  assert.match(runtime, /String\(openTaskId\) !== taskId/);
  assert.match(runtime, /timeoutMs: 12000/);
});
