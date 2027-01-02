<script setup lang="ts">
import {computed, onBeforeUnmount, onMounted, ref} from 'vue';
import {browseError} from '../api/model-browse';
import {independenceLabel, metricText, runStatusLabel} from '../api/model-evaluation';
import {useModelEvaluationWorkspace} from '../composables/useModelEvaluationWorkspace';
import TrainingMaterials from '../app/TrainingMaterials.vue';
import EvaluationTaskPanel from './EvaluationTaskPanel.vue';
import ModelEvaluationReport from './ModelEvaluationReport.vue';
import {useWorkspace} from '../app/main';

const props = defineProps<{projectId:string; algorithmId:string; versionId?:string}>();
const emit = defineEmits<{close:[]}>();

const controller = new AbortController();
onBeforeUnmount(() => controller.abort());
// The draft and its frozen journals are scoped to the verified operator. The store
// property is read inside a computed so a late session load or an account switch is
// reflected instead of freezing the first render's empty name.
const username = computed(() => String(useWorkspace().username || ''));
const workspace = useModelEvaluationWorkspace(
  () => ({projectId: props.projectId, algorithmId: props.algorithmId, operator: username.value}),
  {signal: controller.signal},
);
/** Business words for the Task-authority reason behind a non-formal status. */
function authorityText(row: Record<string, any>): string {
  const reasons: string[] = (row.task_authority?.reasons || []).map(String);
  const state = String(row.task_authority?.state || '');
  if (state === 'staged_result') return '结果已暂存，任务尚未结束';
  if (state === 'task_missing') return '对应任务不存在，无法确认真实完成';
  if (state === 'generation_mismatch') return '执行代次与记录不一致';
  if (state === 'identity_mismatch') return '任务身份与记录不一致';
  if (state === 'evidence_mismatch') return '报告证据与冻结记录不一致';
  if (state === 'task_failed') return '对应任务已失败';
  if (state === 'task_cancelled') return '对应任务已取消';
  const known: Record<string, string> = {
    task_missing: '任务不存在', generation_mismatch: '代次不一致',
    task_kind_mismatch: '任务类型不符', task_project_mismatch: '任务项目不符',
    task_not_terminal: '任务未结束', evaluation_id: '报告评测身份不符',
    plan_digest: '计划摘要不符', model_sha256: '权重摘要不符',
    benchmark_scope: '评测基准不符', report_digest: '报告摘要不符',
    plan_identity: '计划身份不符', execution_generation: '报告代次不符',
  };
  return reasons.map(reason => known[reason] || reason).join('；');
}

const {
  reads, versions, selected, eligibility, history, historyTotal, historyOffset, historyVersion,
  historyStatus, historyQuery, historyPageSize, form, counts,
  selection, pickerIdentity, draftScope, scopeNotice, setSelection, clearSelection,
  canPreview, canSubmit, previewDigest, submitted, submitError, loadHistory,
  applyHistoryFilters, preview, submit,
} = workspace;

// The workspace summary is not a parent reference: a combined evaluation cohort is a
// test-role union, not one ordinary source. Re-opening the picker therefore seeds the
// ticked members only; the real sources and journals are restored by the SEL owner.
const pickerInitial = computed(() => (selection.value.ids.length || selection.value.count
  ? {ids: [...selection.value.ids], reference: '', count: selection.value.count}
  : undefined));

/** What the server excluded and why, in business words. */
const qualificationNotes = computed(() => {
  const value = eligibility.value;
  if (!value || !value.counts) return [] as string[];
  const notes: string[] = [];
  const counts = value.counts;
  if (counts.selected > counts.unique) {
    notes.push(`重复选择 ${counts.selected - counts.unique} 张已自动去重`);
  }
  if (counts.excluded_historical_exposure) {
    notes.push(`${counts.excluded_historical_exposure} 张因该算法已用于训练/验证而终身排除`);
  }
  if (counts.excluded_unqualified) {
    notes.push(`${counts.excluded_unqualified} 张缺少正式 GT（未标注或范围不完整），不能参与评测`);
  }
  if (counts.assumed_unseen) {
    notes.push(`${counts.assumed_unseen} 张的历史使用证据不完整，独立性只能标记为未证实`);
  }
  if (!counts.final_evaluation_set) notes.push('当前没有可评测素材，无法提交独立评测');
  return notes;
});

// The SEL workbench is the only way to produce a frozen evaluation cohort.
const picker = ref(false);
// Independent report/compare surface, addressed by Evaluation ID.
const reportTarget = ref<{evaluationId: string; compareWith?: string}>();
// One evaluation Task, read through the existing task owner.
const taskTarget = ref<string>('');
const compareIds = ref<string[]>([]);
const compareNotice = ref('');
const COMPARE_LIMIT = 2;
function toggleCompare(id: string) {
  if (compareIds.value.includes(id)) {
    compareIds.value = compareIds.value.filter(value => value !== id);
    compareNotice.value = '';
    return;
  }
  if (compareIds.value.length >= COMPARE_LIMIT) {
    // Never silently replace a record the user already chose.
    compareNotice.value = `一次最多比较 ${COMPARE_LIMIT} 条评测记录，请先取消一条已选记录。`;
    return;
  }
  compareNotice.value = '';
  compareIds.value = [...compareIds.value, id];
}
function openReport(id: string) {
  reportTarget.value = {evaluationId: id};
}
function openCompare() {
  if (compareIds.value.length !== 2) return;
  reportTarget.value = {evaluationId: compareIds.value[0], compareWith: compareIds.value[1]};
}
function changeHistoryPage(page: number) {
  void loadHistory(Math.max(0, (page - 1) * historyPageSize),
    historyVersion.value, historyStatus.value, historyQuery.value);
}
/** Business name of a version; the raw id stays as secondary identity. */
function versionLabel(id: string): string {
  const row = versions.value.find(item => item.id === id);
  return row?.version_name || '';
}
// The draft identity is derived from the live scope (project, algorithm, operator,
// purpose and model set) inside the composable, so a project, algorithm, operator or
// model-set switch cannot inherit another scope's journal.
const pickerDraftScope = draftScope;
const selectionSourceText = computed(() => {
  const summary = selection.value.summary as Record<string, unknown> | null;
  const sources = summary?.sources;
  if (!Array.isArray(sources) || !sources.length) return '';
  return sources
    .map(row => (row && typeof row === 'object'
      ? String((row as Record<string, unknown>).kind || '') : ''))
    .filter(Boolean)
    .map(kind => (kind === 'project' ? '项目公共负样本池'
      : kind === 'algorithm' ? '当前算法负样本池' : '普通素材'))
    .join(' · ');
});

function onSelectionConfirmed(value: {reference?: string; count?: number; ids?: string[];
                                        summary?: Record<string, unknown> | null}) {
  picker.value = false;
  if (!value || typeof value.reference !== 'string' || !value.reference) {
    // Ticked rows, pool sources and filtered freezes all produce a frozen receipt;
    // a result without one is an incomplete selection, not a reason to ask the user
    // to freeze every filtered row.
    submitError.value = '选材工作台没有返回冻结回执，请重新选择评测素材后再确认。';
    picker.value = true;
    return;
  }
  submitError.value = '';
  setSelection(value);
}

onMounted(() => {
  // The composable restores the draft for this exact scope before the first render
  // of the selection summary; only an explicitly addressed version is applied on top.
  if (props.versionId && !selected.value.length) selected.value = [props.versionId];
});
</script>

<template>
  <el-drawer :model-value="true" :with-header="false" size="min(820px,100vw)"
    class="evaluation-workspace" :close-on-click-modal="false" @close="emit('close')">
    <div class="workspace-shell">
      <header class="workspace-head">
        <div>
          <p class="eyebrow">独立模型评测</p>
          <h2>用新的评测素材评估已有模型版本</h2>
          <p class="lead">本次操作只读取模型并打分，不训练、不生成新版本、不覆盖训练报告。</p>
        </div>
        <el-button text aria-label="关闭独立评测" @click="emit('close')">关闭</el-button>
      </header>

      <section class="workspace-card" aria-label="评测基本信息">
        <header class="card-head"><h3>1. 评测基本信息</h3></header>
        <label class="field"><span>评测名称</span>
          <el-input v-model="form.name" maxlength="160" show-word-limit placeholder="例如：2026-12 现场复核" />
        </label>
        <label class="field"><span>评测说明（可选）</span>
          <el-input v-model="form.description" type="textarea" :rows="2" maxlength="2000" placeholder="记录本次评测的现场背景" />
        </label>
      </section>

      <section class="workspace-card" aria-label="选择模型版本">
        <header class="card-head"><h3>2. 选择模型版本</h3>
          <span class="hint">可多选，每个版本生成独立评测记录</span></header>`r`n        <el-alert v-if="scopeNotice" type="warning" :closable="false" show-icon :title="scopeNotice"/>
        <p v-if="reads.errors.versions" role="alert" class="error">{{ browseError(new Error(reads.errors.versions)) }}</p>
        <el-skeleton v-else-if="reads.busy.versions && !versions.length" :rows="3" animated/>
        <el-select v-else v-model="selected" multiple filterable clearable collapse-tags collapse-tags-tooltip
          :max-collapse-tags="3" placeholder="选择算法版本" class="version-select" aria-label="模型版本">
          <el-option v-for="row in versions" :key="row.id" :value="row.id"
            :label="(row.version_name || row.id) + (row.training_status ? ' · ' + row.training_status : '')"
            :disabled="row.framework !== 'ultralytics'">
            <div class="option-body">
              <span class="option-title">{{ row.version_name || row.id }}</span>
              <span class="option-meta">{{ row.framework || '框架未知' }}
                <template v-if="row.framework !== 'ultralytics'"> · 本期仅支持 PT 检测模型</template>
              </span>
            </div>
          </el-option>
          <template #empty><p class="hint">没有可用模型版本</p></template>
        </el-select>
      </section>

      <section class="workspace-card" aria-label="评测数据">
        <header class="card-head"><h3>3. 评测数据</h3>
          <span class="hint">素材来自正式选中集（普通素材），负样本池不参与评测</span></header>
        <p class="hint">
          通过现有素材选择工作台选择具有正式标注的普通素材；负样本池素材仅用于训练，
          不会出现在评测选材中。逐张勾选或按筛选冻结都由服务端完成，评测资格以服务端核验为准。
        </p>
        <div class="selection-row">
          <el-button type="primary" plain @click="picker = true">
            {{ selection.reference ? '重新选择评测素材' : '选择评测素材' }}
          </el-button>
          <span v-if="selection.reference" class="selection-summary">
            已确认 {{ selection.count }} 张
            <template v-if="selectionSourceText"> · {{ selectionSourceText }}</template>
          </span>
          <el-button v-if="selection.reference" link @click="clearSelection">清除评测素材</el-button>
        </div>
        <details v-if="selection.reference" class="diagnostics-details">
          <summary>冻结引用（技术身份）</summary>
          <p class="mono">{{ selection.reference }}</p>
        </details>
        <el-button :disabled="!canPreview" :loading="reads.busy.eligibility" @click="preview">检查素材资格</el-button>
        <p v-if="!selection.reference" class="hint">请先通过素材选择工作台确认评测素材。</p>
        <p v-if="reads.errors.eligibility" role="alert" class="error">{{ browseError(new Error(reads.errors.eligibility)) }}</p>
        <div v-if="counts" class="count-grid">
          <div class="count"><span class="count-value">{{ counts.final_evaluation_set }}</span><span class="count-label">最终可评测</span></div>
          <div class="count"><span class="count-value">{{ counts.legal_positive }}</span><span class="count-label">合法正样本</span></div>
          <div class="count"><span class="count-value">{{ counts.legal_negative }}</span><span class="count-label">合法负样本</span></div>
          <div class="count"><span class="count-value">{{ counts.excluded_historical_exposure }}</span><span class="count-label">历史已暴露（排除）</span></div>
          <div class="count"><span class="count-value">{{ counts.excluded_unqualified }}</span><span class="count-label">无正式标注（排除）</span></div>
          <div class="count"><span class="count-value">{{ counts.assumed_unseen }}</span><span class="count-label">独立性未证实</span></div>
        </div>
        <ul v-if="qualificationNotes.length" class="notes qualification-notes">
          <li v-for="note in qualificationNotes" :key="note">{{ note }}</li>
        </ul>
        <p v-if="eligibility" class="hint">
          可信度：{{ independenceLabel(eligibility.historical_independence) }}
          <template v-if="eligibility.blocked"> · 当前没有可评测素材</template>
          <template v-else-if="eligibility.ground_truth_codes?.length">
            · 评测类别：{{ eligibility.ground_truth_codes.join('、') }}
          </template>
        </p>
        <div v-if="eligibility && !eligibility.blocked" class="identity-list" aria-label="本次评测的模型身份">
          <p class="hint">本次确认的模型身份</p>
          <p v-for="row in eligibility.versions" :key="row.version_id" class="identity-row">
            <span>{{ row.version_name || row.version_id }}</span>
            <span class="hint">权重 {{ (row.model_sha256 || '').slice(0, 12) }}…
              · {{ row.class_count || (row.class_codes || []).length }} 类
              <template v-if="row.cohort_class_codes?.length">（本次评分 {{ row.cohort_class_codes.length }} 类）</template>
            </span>
          </p>
        </div>
        <p v-if="eligibility && !eligibility.blocked" class="hint">
          已确认评测范围：{{ previewDigest ? '已生成确认摘要，可提交' : '请确认模型与范围' }}
        </p>
      </section>

      <section class="workspace-card" aria-label="评测参数">
        <header class="card-head"><h3>4. 评测参数</h3></header>
        <div class="param-grid">
          <label class="field"><span>评测协议</span>
            <el-input :model-value="form.protocol" disabled />
          </label>
          <label class="field"><span>置信度阈值</span>
            <el-input-number v-model="form.operatingConf" :min="0.01" :max="1" :step="0.05" :precision="2" />
          </label>
          <label class="field"><span>IoU 阈值（逗号分隔）</span>
            <el-input v-model="form.iouThresholds" placeholder="0.5,0.75" />
          </label>
        </div>
      </section>

      <section class="workspace-card confirm-card" aria-label="提交评测">
        <header class="card-head"><h3>5. 提交确认</h3></header>
        <ul class="notes">
          <li>本次操作不会训练模型，也不会修改当前版本、权重或原训练报告。</li>
          <li>历史已暴露于该算法的素材会被排除，无法通过重新上传绕过。</li>
          <li>多版本使用同一冻结评测集与类别映射，无法比对时会明确标记。</li>
        </ul>
        <p v-if="submitError" role="alert" class="error">{{ submitError }}</p>
        <el-alert v-if="submitted" type="success" :closable="false" show-icon
          :title="`已受理 ${submitted.evaluations} 个版本的独立评测（${submitted.imageCount} 张素材）`" />
        <div class="actions">
          <el-button :disabled="!canSubmit || reads.busy.submit" type="primary" :loading="reads.busy.submit"
            @click="submit">发起独立评测</el-button>
          <span class="hint" v-if="!canSubmit">请先选择模型版本与评测素材，并完成资格检查</span>
          <el-button v-if="previewDigest && !reads.busy.eligibility" link @click="preview">重新核验范围</el-button>
        </div>
      </section>

      <section class="workspace-card" aria-label="评测历史">
        <header class="card-head"><h3>评测历史</h3>
          <el-button text :loading="reads.busy.history" @click="loadHistory()">刷新</el-button></header>
        <div class="history-filters">
          <el-input v-model="historyQuery" clearable maxlength="160" placeholder="按评测名称搜索"
            aria-label="评测名称搜索" class="history-search" @keyup.enter="applyHistoryFilters"/>
          <el-select v-model="historyStatus" clearable placeholder="全部状态" aria-label="评测状态"
            class="history-select" @change="applyHistoryFilters">
            <el-option value="QUEUED" label="排队中"/>
            <el-option value="RUNNING" label="评测中"/>
            <el-option value="SUCCEEDED" label="已完成"/>
            <el-option value="FAILED" label="评测失败"/>
            <el-option value="CANCELLED" label="已取消"/>
            <el-option value="UNVERIFIED" label="待核验"/>
          </el-select>
          <el-select v-model="historyVersion" clearable placeholder="全部模型版本" aria-label="模型版本"
            class="history-select" @change="applyHistoryFilters">
            <el-option v-for="row in versions" :key="row.id" :value="row.id"
              :label="row.version_name || row.id"/>
          </el-select>
          <el-button :loading="reads.busy.history" @click="applyHistoryFilters">筛选</el-button>
        </div>
        <p v-if="reads.errors.history" role="alert" class="error">{{ browseError(new Error(reads.errors.history)) }}</p>
        <el-empty v-else-if="!history.length && !reads.busy.history" description="暂无独立评测记录" :image-size="60" />
        <el-table v-else :data="history" size="small" row-key="evaluation_id" empty-text="暂无记录">
          <el-table-column label="比较" width="64">
            <template #default="{row}">
              <el-checkbox :aria-label="`比较 ${row.evaluation_id}`"
                :model-value="compareIds.includes(row.evaluation_id)"
                @change="toggleCompare(row.evaluation_id)"/>
            </template>
          </el-table-column>
          <el-table-column label="评测" min-width="150">
            <template #default="{row}">
              <strong>{{ row.evaluation_name || '独立评测' }}</strong>
              <small class="mono">{{ row.evaluation_id }}</small>
            </template>
          </el-table-column>
          <el-table-column label="模型版本" min-width="110">
            <template #default="{row}">
              {{ versionLabel(row.version_id) }}
              <small class="mono">{{ row.version_id }}</small>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="100">
            <template #default="{row}">
              <el-tag :type="runStatusLabel(row.effective_status || row.status).tone" effect="plain">
                {{ runStatusLabel(row.effective_status || row.status).text }}</el-tag>
              <small v-if="row.effective_status === 'UNVERIFIED' || row.effective_status === 'RUNNING'"
                class="mono">{{ authorityText(row) }}</small>
            </template>
          </el-table-column>
          <el-table-column label="mAP50" width="100">
            <template #default="{row}">{{ metricText(row.metrics, 'metrics/mAP50(B)') }}</template>
          </el-table-column>
          <el-table-column label="可信度" min-width="150">
            <template #default="{row}"><span class="hint">{{ independenceLabel(row.historical_independence) }}</span></template>
          </el-table-column>
          <el-table-column label="时间" min-width="150" prop="created_at" />
          <el-table-column label="操作" min-width="160">
            <template #default="{row}">
              <el-button link @click="openReport(row.evaluation_id)">查看报告</el-button>
              <el-button v-if="row.task_id" link @click="taskTarget = row.task_id">任务</el-button>
            </template>
          </el-table-column>
        </el-table>
        <div class="history-foot">
          <span class="hint">共 {{ historyTotal }} 条</span>
          <el-button size="small" :disabled="historyOffset === 0 || reads.busy.history"
            @click="changeHistoryPage(Math.max(1, Math.floor(historyOffset / historyPageSize)))">上一页</el-button>
          <span class="hint">第 {{ Math.floor(historyOffset / historyPageSize) + 1 }} 页</span>
          <el-button size="small" :disabled="historyOffset + history.length >= historyTotal || reads.busy.history"
            @click="changeHistoryPage(Math.floor(historyOffset / historyPageSize) + 2)">下一页</el-button>
          <el-button size="small" :disabled="compareIds.length !== 2" @click="openCompare">同基准比较</el-button>
          <span class="hint">已选 {{ compareIds.length }} / {{ COMPARE_LIMIT }}</span>
        </div>
        <p v-if="compareNotice" class="hint" role="status">{{ compareNotice }}</p>
      </section>
    </div>
  </el-drawer>
  <!-- The existing SEL workbench, reused as-is for the evaluation cohort. -->
  <el-dialog :model-value="picker" title="选择评测素材" width="90%" top="5vh"
    class="evaluation-material-dialog"
    :close-on-click-modal="false" append-to-body @close="picker = false">
    <TrainingMaterials v-if="picker" :key="pickerDraftScope"
      :project-id="projectId" :draft-scope="pickerDraftScope" :identity="pickerIdentity"
      role="test" :hide-full-workbench="true"
      selection-purpose="model_evaluation" :evaluation-model-version-ids="selected"
      :initial="pickerInitial"
      @confirm="onSelectionConfirmed" @cancel="picker = false"/>
    <template #footer>
      <span class="hint">在选材工作台内点击确认后，评测范围才会生效。</span>
    </template>
  </el-dialog>
  <ModelEvaluationReport v-if="reportTarget" :key="reportTarget.evaluationId + ':' + (reportTarget.compareWith || '')"
    :project-id="projectId" :algorithm-id="algorithmId" :evaluation-id="reportTarget.evaluationId"
    :compare-with="reportTarget.compareWith" @close="reportTarget = undefined"/>
  <EvaluationTaskPanel v-if="taskTarget" :key="taskTarget" :project-id="projectId" :task-id="taskTarget"
    @close="taskTarget = ''"/>
</template>

<style>
/* The SEL workbench inside the evaluation dialog must keep its own scroll container
   and its primary action reachable on short viewports; this class only exists here. */
.evaluation-material-dialog .el-dialog__body { max-height: calc(100vh - 190px); overflow: auto; }
.evaluation-material-dialog .training-materials footer {
  position: sticky; bottom: 0; z-index: 2;
  background: var(--el-bg-color, #fff);
}
</style>

<style scoped>
.workspace-shell { display: flex; flex-direction: column; gap: var(--ui-space-3); min-width: 0; }
.workspace-head { display: flex; justify-content: space-between; align-items: flex-start; gap: var(--ui-space-3); }
.workspace-head h2 { margin: 2px 0 4px; font-size: var(--ui-font-heading); font-weight: var(--ui-weight-heading); color: var(--ui-text); }
.eyebrow { margin: 0; font-size: var(--ui-font-small); color: var(--ui-text-secondary); letter-spacing: .04em; }
.lead { margin: 0; font-size: 13px; color: var(--ui-text-secondary); }
.workspace-card { border: 1px solid var(--ui-border); border-radius: var(--ui-radius-panel); padding: var(--ui-space-3); display: flex; flex-direction: column; gap: var(--ui-space-2); background: var(--ui-surface); }
.card-head { display: flex; align-items: center; justify-content: space-between; gap: var(--ui-space-2); }
.card-head h3 { margin: 0; font-size: var(--ui-font-body); font-weight: var(--ui-weight-heading); color: var(--ui-text); }
.field { display: flex; flex-direction: column; gap: 4px; font-size: 13px; color: var(--ui-text); min-width: 0; }
.field > span { font-size: var(--ui-font-small); color: var(--ui-text-secondary); }
.param-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: var(--ui-space-2); }
.version-select { width: 100%; }
.option-body { display: flex; flex-direction: column; }
.option-title { font-size: 13px; color: var(--ui-text); }
.option-meta { font-size: var(--ui-font-small); color: var(--ui-text-secondary); }
.count-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--ui-space-2); }
.count { border: 1px solid var(--ui-border); border-radius: var(--ui-radius-control); background: var(--ui-surface-muted); padding: var(--ui-space-2); display: flex; flex-direction: column; gap: 2px; }
.count-value { font-size: 18px; font-weight: var(--ui-weight-heading); color: var(--ui-text); }
.count-label { font-size: var(--ui-font-small); color: var(--ui-text-secondary); }
.notes { margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 2px; font-size: 13px; color: var(--ui-text-secondary); }
.actions { display: flex; align-items: center; gap: var(--ui-space-2); flex-wrap: wrap; }
.hint { margin: 0; font-size: var(--ui-font-small); color: var(--ui-text-secondary); }
.error { margin: 0; font-size: 13px; color: var(--ui-danger); }
.mono { display: block; font-family: ui-monospace, monospace; font-size: 11px; color: var(--ui-text-secondary); overflow-wrap: anywhere; }
.selection-row { display: flex; align-items: center; gap: var(--ui-space-2); flex-wrap: wrap; }
.selection-summary { font-size: 13px; color: var(--ui-text); font-weight: var(--ui-weight-label); }
.history-filters { display: flex; gap: var(--ui-space-2); flex-wrap: wrap; align-items: center; }
.history-search { width: 220px; }
.history-select { width: 170px; }
.qualification-notes { margin-top: var(--ui-space-1); }
.identity-list { display: flex; flex-direction: column; gap: 2px; padding: var(--ui-space-2); border: 1px solid var(--ui-border); border-radius: var(--ui-radius-control); background: var(--ui-surface-muted); }
.identity-list > p { margin: 0; }
.identity-row { display: flex; justify-content: space-between; gap: var(--ui-space-2); font-size: 13px; }
.history-foot { display: flex; align-items: center; gap: var(--ui-space-2); flex-wrap: wrap; }
@media (max-width: 640px) { .count-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
</style>
