/* Delivery-chain presentation truth for the existing conversion owner.
 *
 * Four independent facts are projected, never merged: manifest integrity,
 * artifact registration, the external publish request and real hardware
 * verification. A finished compilation never implies any of the others.
 * Presentation only: nothing here writes, retries or calls a remote owner. */
(() => {
  'use strict';
  const MANIFEST_STATE_TEXT = {
    digest_verified: ['ok', '摘要已校验'],
    digest_recorded: ['pending', '摘要已记录，待消费方复核'],
    digest_mismatch: ['blocked', '摘要不一致，暂不可发布'],
    legacy_unverified_digest: ['unknown', '历史清单未记录摘要'],
    source_manifest_sha_mismatch: ['blocked', '源清单摘要不一致'],
    source_manifest_missing: ['blocked', '缺少不可变源清单'],
  };
  const DELIVERY_STAGE_TEXT = {
    artifact_registration: {
      registered: ['ok', '已登记'], failed: ['blocked', '登记失败'],
      no_matching_artifacts: ['blocked', '无可登记的正式产物'],
      version_missing: ['blocked', '目标算法版本不存在'],
      version_retired: ['unknown', '版本已退休，未登记产物'],
      not_bound: ['unknown', '未绑定正式版本'], not_applicable: ['skip', '本状态无需登记'],
      skipped: ['skip', '未执行'],
    },
    publish_request: {
      requested: ['ok', '已请求自动发布'], not_requested: ['skip', '未请求自动发布'],
      failed: ['blocked', '发布请求失败'], skipped: ['skip', '未执行'],
    },
  };
  const DELIVERY_STAGE_LABEL = {artifact_registration: '模型产物登记', publish_request: '新畅联发布请求'};

  function deliveryChainState(record) {
    if (!record || typeof record !== 'object') return [];
    const rows = [];
    const integrity = String(record.manifest_integrity?.status || '');
    if (integrity && MANIFEST_STATE_TEXT[integrity]) {
      const [state, text] = MANIFEST_STATE_TEXT[integrity];
      rows.push({label: '产物清单完整性', value: text, state});
    }
    const chain = record.delivery_chain && typeof record.delivery_chain === 'object' ? record.delivery_chain : {};
    for (const key of ['artifact_registration', 'publish_request']) {
      const stage = chain[key];
      if (!stage || typeof stage !== 'object') continue;
      const mapped = DELIVERY_STAGE_TEXT[key][String(stage.status || '')];
      if (!mapped) continue;
      const [state, text] = mapped;
      const reason = String(stage.reason || '').trim();
      const count = Number(stage.artifacts_registered || 0);
      const detail = state === 'ok' && count > 0 ? `${text} ${count} 个产物` : text;
      rows.push({label: DELIVERY_STAGE_LABEL[key],
        value: reason && state !== 'ok' ? `${detail}：${reason}` : detail, state});
    }
    if (rows.length) {
      rows.push({
        label: '真实硬件验证',
        value: record.hardware_verified === true ? '已记录真实硬件验证' : '未验证（软件模拟不等同板端）',
        state: record.hardware_verified === true ? 'ok' : 'unknown',
      });
    }
    return rows;
  }

  const api = Object.freeze({deliveryChainState});
  if (typeof window !== 'undefined') window.ConversionDeliveryState = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})();
