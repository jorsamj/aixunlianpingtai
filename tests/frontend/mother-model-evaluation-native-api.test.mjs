import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import test from 'node:test';
import { motherModelEvaluation } from '../../frontend/src/api/mother-model-evaluation.ts';

const project = 'isolated project';
const api = motherModelEvaluation(project);
const root = '/api/v62/projects/isolated%20project/mother-model-evaluations';
const bytes = Uint8Array.of(137, 80, 78, 71);
const sample = {
  sample_id: 'mmes_sample', dataset_id: 'ds_input', filename: 'fixture.png',
  size_bytes: bytes.length, sha256: createHash('sha256').update(bytes).digest('hex'),
  width: 1, height: 1, content_type: 'image/png',
};

test('the native reader requires actual matching frozen image bytes', async t => {
  let response = bytes;
  t.mock.method(globalThis, 'fetch', async url => {
    assert.equal(url, root + '/datasets/ds_input/samples/mmes_sample/image');
    return new Response(response, { headers: { 'Content-Type': 'image/png' } });
  });
  const verified = await api.image(sample);
  assert.equal(verified.type, 'image/png');
  assert.deepEqual(new Uint8Array(await verified.arrayBuffer()), bytes);
  response = Uint8Array.of(137, 80, 78, 72);
  await assert.rejects(api.image(sample), /摘要/);
  response = Uint8Array.of(137, 80, 78, 71, 0);
  await assert.rejects(api.image(sample), /字节/);
});

test('the native reader refuses an unrelated project or result run', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', async url => {
    if (url === root + '/batch') {
      return Response.json({ ok: true, batch: { batch_id: 'batch', project_id: 'other' } });
    }
    assert.equal(url, root + '/batch/runs/selected/samples?page=3&page_size=24');
    return Response.json({ ok: true, run_id: 'different', page: 3, page_size: 24 });
  });
  await assert.rejects(api.batch('batch'), /身份/);
  await assert.rejects(api.results('batch', { run_id: 'selected' }, 3, 24), /身份/);
  assert.equal(fetch.mock.callCount(), 2);
});

test('published rows must belong to the requested model, plan and execution attempt', async t => {
  const run = { run_id: 'selected', asset_id: 'asset', model_sha256: 'model', plan_digest: 'plan', attempt: 2 };
  const item = { asset_id: run.asset_id, model_sha256: run.model_sha256, plan_digest: run.plan_digest,
    execution_attempt: run.attempt, sample_id: sample.sample_id, status: 'succeeded', detections: [] };
  t.mock.method(globalThis, 'fetch', async () => Response.json({
    ok: true, run_id: run.run_id, page: 1, page_size: 24, offset: 0,
    evidence: { published: true, legacy: false }, items: [item],
  }));
  assert.equal((await api.results('batch', run, 1, 24)).items[0].sample_id, sample.sample_id);
  item.execution_attempt = 1;
  await assert.rejects(api.results('batch', run, 1, 24), /身份/);
});

test('an unbound create receipt preserves an unknown outcome for original-request recovery', async t => {
  const payload = { name: 'fixture', dataset_id: sample.dataset_id, idempotency_key: 'request-key',
    samples: [sample], runs: [{ asset_id: 'asset', imgsz: 640, confidence: .25, iou: .7 }] };
  const batch = { project_id: project, batch_id: 'batch', dataset_id: sample.dataset_id,
    idempotency_key: payload.idempotency_key };
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, root);
    assert.equal(options.method, 'POST');
    assert.deepEqual(JSON.parse(options.body), payload);
    return Response.json({ ok: true, batch });
  });
  assert.equal((await api.create(payload)).batch.batch_id, 'batch');
  batch.idempotency_key = 'other-key';
  await assert.rejects(api.create(payload), { code: 'MOTHER_EVAL_RESPONSE_IDENTITY', outcome: 'UNKNOWN' });
});
