import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const read = path => readFileSync(new URL('../../' + path, import.meta.url), 'utf8');

test('Vue and legacy frontends share bounded Sophon quality continuation and controlled MagicMind status surfaces', () => {
  const vueDetail = read('frontend/src/app/ConversionDetailPanel.vue');
  const vueApi = read('frontend/src/api/conversion-jobs.ts');
  const legacy = read('static/app.js');
  for (const text of [vueApi, legacy]) {
    assert.match(text, /sophon-quality-continuation-v1/);
    assert.match(text, /continue_compile/);
  }
  assert.match(vueDetail, /confirmQualityContinuation/);
  assert.match(legacy, /continue_compile/);
  assert.match(vueDetail, /确认风险并继续/);
  assert.match(vueDetail, /qualityAcknowledged/);
  assert.match(vueDetail, /sophon_quality_continuation/);
  assert.match(vueDetail, /verifySophonQualityContinuationReceipt|findSophonQualityContinuation/);
  assert.match(vueApi, /submitSophonQualityContinuation/);
  assert.match(vueApi, /findSophonQualityContinuation/);
  assert.match(legacy, /openSophonQualityContinuation/);
  assert.match(legacy, /确认风险并继续/);
  assert.match(legacy, /sophonQualityAck/);
  assert.match(legacy, /人工确认续转任务已创建/);
  const vueHistory = read('frontend/src/views/ConversionHistory.vue');
  assert.match(vueHistory, /row\.sophon_quality_continuation\?\.available/);
  assert.match(vueHistory, /data-quality-trigger/);
  assert.match(vueHistory, /openQualityFromRow/);
  assert.match(vueHistory, /quality-request/);
  assert.match(vueDetail, /qualityRequest/);
  assert.match(read('frontend/src/app/ConversionDetail.vue'), /conversion_quality_open/);
  assert.match(legacy, /job\?\.sophon_quality_continuation\?\.available/);
  assert.match(legacy, /j\.sophon_quality_continuation\?\.available/);
  assert.match(legacy, /确认风险并继续/);
  assert.match(legacy, /state\.conv428Jobs/);
  assert.doesNotMatch(vueHistory, /sophon_quality_confirmation/);
  assert.match(legacy, /sophon_resume_/);
  for (const text of [vueDetail, vueHistory, legacy]) {
    assert.match(text, /sophon_quality_warning/);
  }
  assert.match(vueDetail, /数值对照有差异，转换继续/);
  assert.match(vueHistory, /数值对照有差异，转换继续/);
  assert.match(legacy, /数值对照有差异，转换继续/);
  for (const label of ['实际误差', '对照参考阈值', '未执行验证']) {
    assert.ok(vueDetail.includes(label), `Vue detail warning missing field: ${label}`);
    assert.ok(legacy.includes(label), `legacy warning missing field: ${label}`);
  }
  assert.match(legacy, /sophonWarningDetails428/);
  assert.match(legacy, /未通过（有差异）/);
  for (const text of [vueDetail, vueHistory, legacy]) {
    assert.match(text, /candidate_ready/);
    assert.match(text, /sophon_candidate/);
  }
  for (const label of ['候选已生成 · 数值对照有差异', '100% 仅表示本次转换执行结束']) {
    assert.ok(vueDetail.includes(label), `Vue candidate display missing: ${label}`);
  }
  assert.match(legacy, /候选已生成 · 数值对照有差异/);
  assert.match(legacy, /编译\/转换：已完成/);

  const vueCard = read('frontend/src/app/ConversionEnvironmentResourceCard.vue');
  const vueEditor = read('frontend/src/components/ConversionResourceEditor.vue');
  for (const label of ['未登记', '受控执行入口不可用', '版本不匹配', '镜像身份变化', '离线编译可用', 'HARDWARE_PENDING']) {
    assert.ok(vueCard.includes(label), `Vue resource card missing controlled MagicMind status: ${label}`);
  }
  for (const code of ['MAGICMIND_NOT_REGISTERED', 'MAGICMIND_RUNNER_UNAVAILABLE', 'MAGICMIND_VERSION_MISMATCH',
    'MAGICMIND_IMAGE_IDENTITY_MISMATCH', 'MAGICMIND_IDENTITY_CHANGED']) {
    assert.ok(vueCard.includes(code), `Vue resource card missing reason code: ${code}`);
    assert.ok(legacy.includes(code), `legacy resource card missing reason code: ${code}`);
  }
  assert.match(vueCard, /row\.solution|cambriconProbe\.value\.solution/);
  assert.match(legacy, /deployResourceMessage/);
  assert.match(legacy, /解决动作/);
  assert.match(vueEditor, /宿主 Python 或固定镜像受控容器入口/);
  assert.match(legacy, /宿主 Python 或固定镜像受控容器入口/);
  assert.doesNotMatch(vueDetail, /legacyUrl\(/);
});
