import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const read = path => readFileSync(new URL('../../' + path, import.meta.url), 'utf8');

test('Vue and legacy conversion lists expose the same risk-confirmation chain without rewriting failed results', () => {
  const vueHistory = read('frontend/src/views/ConversionHistory.vue');
  const vueApi = read('frontend/src/api/sophon-risk-continuation.ts');
  const legacy = read('static/app.js');
  for (const text of [vueApi, legacy]) {
    assert.match(text, /sophon-risk-continuation-v1/);
    assert.match(text, /confirm_and_continue/);
  }
  assert.match(vueApi, /confirmSophonRiskContinuation/);
  assert.match(vueApi, /previewSophonRiskContinuation/);
  assert.match(vueApi, /risk-continuation\/preview/);
  assert.match(vueHistory, /previewSophonRiskContinuation/);
  assert.match(vueHistory, /riskPreviewLoading/);
  assert.match(vueHistory, /reconcileRiskFromRow/);
  assert.match(vueHistory, /核对发送结果/);
  assert.match(legacy, /risk-continuation\/preview/);
  assert.match(legacy, /reconcileSophonRiskContinuation/);
  assert.match(legacy, /核对发送结果/);
  assert.match(vueApi, /acknowledged/);
  assert.match(vueApi, /expected_attempt/);
  assert.match(vueApi, /artifact_sha256/);
  assert.match(vueHistory, /row\.sophon_risk_continuation\?\.available/);
  assert.match(vueHistory, /data-risk-trigger/);
  assert.match(vueHistory, /openRiskFromRow/);
  assert.match(vueHistory, /riskAcknowledged/);
  assert.match(vueHistory, /submitRiskContinuation/);
  assert.match(vueHistory, /data-risk-download/);
  assert.match(vueHistory, /确认风险并继续/);
  assert.match(vueHistory, /不会重跑转换/);
  assert.match(vueHistory, /data-sophon-risk-dialog/);
  assert.match(legacy, /sophon_risk_continuation\?\.available/);
  assert.match(legacy, /openSophonRiskContinuation/);
  assert.match(legacy, /sophonRiskAck/);
  assert.match(legacy, /sophonRiskSubmit/);
  assert.match(legacy, /data-risk-trigger/);
  assert.match(legacy, /data-risk-download/);
  assert.match(legacy, /确认风险并继续/);
  assert.match(legacy, /不会重跑转换/);
  // Existing quality continuation, logs, inline detail and row menu remain present.
  assert.match(vueHistory, /sophon_quality_continuation/);
  assert.match(vueHistory, /data-conversion-trigger/);
  assert.match(vueHistory, /任务日志/);
  assert.match(legacy, /openSophonQualityContinuation/);
  assert.match(legacy, /openDeployLog/);
});
