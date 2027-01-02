<script setup lang="ts">
import {onBeforeUnmount, onMounted} from 'vue';
import {browseError} from '../api/model-browse';
import {retirementStageLabel} from '../api/version-retirement';
import {useVersionRetirement} from '../composables/useVersionRetirement';

const props = defineProps<{projectId:string; algorithmId:string; algorithmName?:string; currentVersionId?:string; versionId?:string}>();
const emit = defineEmits<{close:[]}>();

// Requests are cancelled on unmount, on project switch and on a newer read.
const controller = new AbortController();
onBeforeUnmount(() => controller.abort());

const panel = useVersionRetirement(props, {signal: controller.signal});
const {
  reads, preflight, presence, missingEvidence, diagnosis, action, canOfferRollback, rollbackIsAdjacent,
  exclusives, shared, unknown, objectClassesProvided, cacheInventory, cacheStateLabel, weightsLabel,
  objectCandidates, blockers, warnings, productionBlocked,
  nothingToRelease, canConfirm, confirmDisabledReason, loadPreflight, loadStatus,
} = panel;

const stage = () => retirementStageLabel(diagnosis.value?.operation?.stage || '');
const percent = () => {
  const progress = diagnosis.value?.operation?.cleanup_progress;
  if (!progress || progress.total <= 0) return undefined;
  // Only a proven terminal count is shown; never an estimated animation.
  return Math.round(((progress.deleted + progress.retained) / progress.total) * 100);
};

onMounted(() => { void loadPreflight(); void loadStatus(); });
</script>

<template>
  <el-dialog :model-value="true" title="外部版本退役预检" width="min(840px, calc(100vw - 32px))"
    align-center append-to-body class="retirement-dialog" :close-on-click-modal="false" @close="emit('close')">
    <div class="retirement-shell">
      <header class="retirement-head">
        <div class="retirement-identity">
          <span class="retirement-eyebrow">算法身份</span>
          <strong class="retirement-algorithm-name">{{ algorithmName || algorithmId }}</strong>
          <code class="retirement-algorithm-id">{{ algorithmId }}</code>
          <span class="retirement-version-scope">
            <template v-if="versionId">目标版本 {{ versionId }}<template v-if="currentVersionId"> · 当前版本 {{ currentVersionId }}</template></template>
            <template v-else>未指定退役版本 · 仅查看操作诊断</template>
          </span>
        </div>
        <p class="lead">
          <template v-if="versionId">退役会删除所选版本及其可证明独占的存储产物。</template>
          共享资产会被保留，无法证明独占的资产一律阻断。
        </p>
      </header>

      <el-alert type="warning" :closable="false" show-icon
        title="正式退役执行尚未开放：预检与诊断可用，执行仍受 HTTP 409 保护。" />

      <section v-if="versionId" class="retirement-card" aria-label="退役目标">
        <header class="card-head">
          <h3>退役目标</h3>
          <el-radio-group v-model="action" size="small" aria-label="退役方式">
            <el-radio-button value="delete_version">删除历史版本</el-radio-button>
            <el-radio-button v-if="canOfferRollback" value="rollback">相邻版本回退</el-radio-button>
          </el-radio-group>
        </header>
        <p v-if="preflight" class="summary-line">
          待退役 {{ preflight.retirement_version_id || versionId }}
          · 已查制品 {{ preflight.artifact_count ?? 0 }}
        </p>
        <dl class="facts">
          <div><dt>当前版本</dt><dd>{{ preflight?.persisted_current_version_id || currentVersionId || '未记录' }}</dd></div>
          <div><dt>退役版本</dt><dd>{{ preflight?.retirement_version_id || versionId }}</dd></div>
          <div v-if="action === 'rollback'"><dt>回退目标</dt>
            <dd>{{ preflight?.authoritative_previous_version_id || '待确定' }}</dd></div>
          <div><dt>相邻关系</dt>
            <dd>
              <el-tag v-if="action === 'rollback' && rollbackIsAdjacent" type="success" effect="plain">合法相邻版本</el-tag>
              <el-tag v-else-if="action === 'rollback' && preflight" type="danger" effect="plain">非相邻，禁止回退</el-tag>
              <span v-else>仅删除，不切换当前版本</span>
            </dd></div>
          <div><dt>新畅联关联版本</dt>
            <dd>{{ preflight?.retirement_external_version_id || '不涉及外部平台' }}</dd></div>
          <div><dt>关联 Weight</dt><dd>{{ weightsLabel }}</dd></div>
        </dl>
      </section>

      <section v-if="versionId" class="retirement-card" aria-label="资产影响">
        <header class="card-head"><h3>资产影响</h3>
          <span class="hint">仅统计已证明的范围</span></header>
        <p v-if="reads.errors.preflight" role="alert" class="error">{{ browseError(new Error(reads.errors.preflight)) }}</p>
        <el-skeleton v-else-if="reads.busy.preflight && !preflight" :rows="4" animated/>
        <template v-else-if="preflight">
          <p v-if="missingEvidence.length" class="hint evidence-missing">
            本回执未提供：{{ missingEvidence.join('、') }}。未提供的证据按未知处理，不作为“无引用”。
          </p>
          <div v-if="objectClassesProvided" class="stat-row">
            <div class="stat"><span class="stat-value">{{ exclusives.length }}</span><span class="stat-label">已证明独占</span></div>
            <div class="stat"><span class="stat-value">{{ shared.length }}</span><span class="stat-label">共享，将保留</span></div>
            <div class="stat"><span class="stat-value">{{ unknown.length }}</span><span class="stat-label">未知，阻断清理</span></div>
            <div class="stat"><span class="stat-value">{{ preflight.active_references.length }}</span><span class="stat-label">活动引用</span></div>
          </div>
          <p v-else class="hint">对象引用分类未提供，无法判断独占与共享。</p>
          <p v-if="nothingToRelease && objectClassesProvided" class="hint">本次退役不需要清理独占文件。</p>
          <div class="section-grid">
            <div>
              <h4>活动引用</h4>
              <ul v-if="preflight.active_references.length" class="list">
                <li v-for="item in preflight.active_references" :key="item.kind + item.id">
                  {{ item.reason || item.kind }}<small>{{ item.id }}</small>
                </li>
              </ul>
              <p v-else-if="!presence.activeReferences" class="hint">活动引用证据未提供。</p>
              <p v-else class="hint">没有发现活动引用。</p>
            </div>
            <div>
              <h4>下载缓存</h4>
              <p class="hint">下载缓存引用 {{ cacheStateLabel }}</p>
              <ul v-if="cacheInventory.length" class="list">
                <li v-for="item in cacheInventory" :key="item.label">{{ item.label }} {{ item.count }}</li>
              </ul>
            </div>
          </div>
          <div v-if="objectCandidates.length" class="candidate-list">
            <h4>待核对的对象引用候选</h4>
            <ul class="list">
              <li v-for="item in objectCandidates" :key="item.label">{{ item.label }} {{ item.count }}</li>
            </ul>
          </div>
          <details v-if="presence.objects && preflight.object_evidence.length" class="diagnostics-details">
            <summary>对象明细（{{ preflight.object_evidence.length }}）</summary>
            <ul class="list mono">
              <li v-for="item in preflight.object_evidence" :key="item.artifact_id || item.object_key">
                {{ item.object_key }}<small>{{ item.bucket }} · {{ item.state === 'EXCLUSIVE' ? '独占' : item.state === 'SHARED' ? '共享' : '未知' }}</small>
              </li>
            </ul>
          </details>
        </template>
      </section>

      <section v-if="versionId && preflight" class="retirement-card" aria-label="检查结果">
        <header class="card-head"><h3>检查结果</h3>
          <el-tag :type="preflight.preflight_passed ? 'success' : 'danger'" effect="plain">
            {{ preflight.preflight_passed ? '预检通过' : '预检未通过' }}
          </el-tag>
        </header>
        <ul v-if="blockers.length" class="blockers">
          <li v-for="item in blockers" :key="item.code">
            <strong>{{ item.text }}</strong>
            <small>{{ item.code }}<template v-if="item.detail"> · {{ item.detail }}</template></small>
          </li>
        </ul>
        <ul v-if="productionBlocked.length" class="blockers">
          <li v-for="item in productionBlocked" :key="item.code">
            <strong>{{ item.reason }}</strong><small>{{ item.code }}</small>
          </li>
        </ul>
        <ul v-if="warnings.length" class="warnings">
          <li v-for="item in warnings" :key="item.code">{{ item.text }}<small>{{ item.code }}</small></li>
        </ul>
        <p v-if="!blockers.length && !warnings.length && preflight.preflight_passed" class="hint">
          未发现阻断项，证据范围完整。
        </p>
        <el-button size="small" :loading="reads.busy.preflight" @click="loadPreflight">重新预检</el-button>
      </section>

      <section class="retirement-card" aria-label="退役操作状态">
        <header class="card-head"><h3>退役操作</h3>
          <el-button text :loading="reads.busy.status" @click="loadStatus">查询退役状态</el-button>
        </header>
        <p v-if="reads.errors.status" role="alert" class="error">{{ browseError(new Error(reads.errors.status)) }}</p>
        <template v-else-if="diagnosis?.operation">
          <p class="operation-line" :class="'tone-' + stage().tone">
            {{ diagnosis.operation.operation_id }} · {{ stage().text }}
          </p>
          <dl class="facts">
            <div><dt>退役版本</dt><dd>{{ diagnosis.operation.retirement_version_id }}</dd></div>
            <div><dt>目标版本</dt><dd>{{ diagnosis.operation.target_version_id || '无需切换' }}</dd></div>
            <div><dt>最近更新</dt><dd>{{ diagnosis.operation.updated_at }}</dd></div>
          </dl>
          <div v-if="diagnosis.operation.cleanup_progress" class="cleanup">
            <el-progress v-if="percent() !== undefined" :percentage="percent()" :stroke-width="6" :show-text="false"/>
            <p class="hint">
              清理清单 {{ diagnosis.operation.cleanup_progress.total }} · 已删除 {{ diagnosis.operation.cleanup_progress.deleted }}
              · 已保留 {{ diagnosis.operation.cleanup_progress.retained }}
              · 等待读回 {{ diagnosis.operation.cleanup_progress.authorized_pending }}
              · 待处理 {{ diagnosis.operation.cleanup_progress.pending }}
            </p>
          </div>
          <p v-if="diagnosis.operation.cleanup_blocker" class="error" role="status">
            {{ diagnosis.operation.cleanup_blocker.message }}
          </p>
          <p v-if="diagnosis.operation.local_cas_conflict" class="warning-text" role="status">
            本地版本在远端退役后发生变化，需要人工核对后再推进；系统不会自动重建远端版本。
          </p>
        </template>
        <p v-else-if="diagnosis" class="hint">该算法没有进行中的退役操作。</p>
      </section>

    </div>
    <template #footer>
      <div class="retirement-foot">
        <span v-if="!canConfirm" class="hint">{{ confirmDisabledReason }}</span>
        <el-button @click="emit('close')">关闭</el-button>
        <el-tooltip :content="confirmDisabledReason" placement="top">
          <span class="confirm-wrap">
            <el-button type="primary" disabled>确认退役</el-button>
          </span>
        </el-tooltip>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped>
:global(.retirement-dialog.el-dialog) { max-height:calc(100dvh - 32px); display:flex; flex-direction:column; }
:global(.retirement-dialog > .el-dialog__body) { min-height:0; overflow:auto; }
.retirement-shell { display: flex; flex-direction: column; gap: var(--ui-space-3); min-width: 0; }
.retirement-head { display: flex; flex-direction: column; gap: var(--ui-space-2); }
.retirement-identity { display: flex; align-items: center; flex-wrap: wrap; gap: 4px 8px; min-width: 0; padding: 12px 14px; border: 1px solid var(--ui-border-soft); border-radius: var(--ui-radius-panel); background: var(--ui-surface); }
.retirement-eyebrow { color: var(--ui-primary-strong); font-size: 11px; font-weight: 700; letter-spacing: .06em; }
.retirement-algorithm-name { color: var(--ui-text); font-size: 15px; font-weight: var(--ui-weight-heading); overflow-wrap: anywhere; }
.retirement-algorithm-id { color: var(--ui-text-secondary); font-family: var(--ui-font-code); font-size: 11px; overflow-wrap: anywhere; }
.retirement-version-scope { flex-basis: 100%; color: var(--ui-text-secondary); font-size: var(--ui-font-small); font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.retirement-head h2 { margin: 2px 0 4px; font-size: var(--ui-font-heading); font-weight: var(--ui-weight-heading); color: var(--ui-text); }
.eyebrow { margin: 0; font-size: var(--ui-font-small); color: var(--ui-text-secondary); letter-spacing: .04em; }
.lead { margin: 0; max-width: 58ch; font-size: 13px; color: var(--ui-text-secondary); line-height: var(--ui-leading); }
.summary-line { margin: 0; font-size: 13px; font-weight: var(--ui-weight-label); color: var(--ui-text); }
.operation-line { margin: 0; padding: 6px 10px; border-radius: var(--ui-radius-control);
  border-left: 3px solid var(--ui-border); background: var(--ui-surface-muted);
  font-size: 13px; color: var(--ui-text); }
.operation-line.tone-done { border-left-color: var(--ui-success); }
.operation-line.tone-blocked { border-left-color: var(--ui-danger); }
.operation-line.tone-attention { border-left-color: var(--ui-warning); }
.operation-line.tone-running { border-left-color: var(--ui-primary); }
.candidate-list h4 { margin: 0 0 var(--ui-space-1); font-size: 13px; color: var(--ui-text); }
.evidence-missing { color: var(--ui-warning); }
.retirement-card { border: 1px solid var(--ui-border); border-radius: var(--ui-radius-panel); background: var(--ui-surface); padding: var(--ui-space-3); display: flex; flex-direction: column; gap: var(--ui-space-2); }
.card-head { display: flex; align-items: center; justify-content: space-between; gap: var(--ui-space-2); }
.card-head h3 { margin: 0; font-size: var(--ui-font-body); font-weight: var(--ui-weight-heading); color: var(--ui-text); }
.facts { margin: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: var(--ui-space-2) var(--ui-space-3); }
.facts > div { min-width: 0; }
.facts dt { font-size: var(--ui-font-small); color: var(--ui-text-secondary); }
.facts dd { margin: 2px 0 0; font-size: 13px; color: var(--ui-text); overflow-wrap: anywhere; }
.stat-row { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: var(--ui-space-2); }
.stat { border: 1px solid var(--ui-border); border-radius: var(--ui-radius-control); background: var(--ui-surface-muted); padding: var(--ui-space-2); display: flex; flex-direction: column; gap: 2px; }
.stat-value { font-size: 20px; font-weight: var(--ui-weight-heading); color: var(--ui-text); }
.stat-label { font-size: var(--ui-font-small); color: var(--ui-text-secondary); }
.section-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: var(--ui-space-3); }
.section-grid h4 { margin: 0 0 var(--ui-space-1); font-size: 13px; color: var(--ui-text); }
.list { margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 2px; font-size: 13px; color: var(--ui-text); }
.list small { display: block; color: var(--ui-text-secondary); font-size: var(--ui-font-small); }
.list.mono { font-family: var(--ui-font-code); font-size: 12px; overflow-wrap: anywhere; }
.blockers, .warnings { margin: 0; padding: 0; list-style: none; display: flex; flex-direction: column; gap: var(--ui-space-1); }
.blockers li { border-left: 3px solid var(--ui-danger); padding: 4px 8px; background: var(--ui-surface-muted); border-radius: 4px; font-size: 13px; }
.blockers small, .warnings small { display: block; color: var(--ui-text-secondary); font-size: var(--ui-font-small); }
.warnings li { border-left: 3px solid var(--ui-warning); padding: 4px 8px; font-size: 13px; }
.stage-row { display: flex; align-items: center; gap: var(--ui-space-2); }
.cleanup { display: flex; flex-direction: column; gap: 4px; }
.diagnostics-details { border-top: 1px dashed var(--ui-border); padding-top: var(--ui-space-2); }
.diagnostics-details summary { cursor: pointer; font-size: 13px; color: var(--ui-text-secondary); }
.hint { margin: 0; font-size: var(--ui-font-small); color: var(--ui-text-secondary); }
.error { margin: 0; font-size: 13px; color: var(--ui-danger); }
.warning-text { margin: 0; font-size: 13px; color: var(--ui-warning); }
.retirement-foot { display:flex; align-items:center; justify-content:flex-end; gap:var(--ui-space-2); flex-wrap:wrap; }
.retirement-foot > .hint { margin:0 auto 0 0; text-align:start; }
.confirm-wrap { display: inline-flex; }
@media (max-width: 640px) {
  .stat-row { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
</style>
