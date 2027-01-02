<script setup lang="ts">
import {computed, onMounted, onUnmounted, reactive, ref, watch} from 'vue';
import {request} from './http';
import {useWorkspace} from './main';
import {storageError, storageResponseUnknown, type StorageSource} from './storage-management';
import LabelMappingReview from '../components/LabelMappingReview.vue';
import {readLabels, type ProjectLabel} from '../api/label-management';

const {projectId, source, legacy} = defineProps<{projectId: string; source: StorageSource; legacy: string}>();
const emit = defineEmits<{close: []}>();
const scope = new AbortController();
const root = `/api/v61/projects/${encodeURIComponent(projectId)}`;
const creation = `${root}/storage-sources/${encodeURIComponent(source.id)}/rescans`;
const legacyKey = `mc_storage_rescan_${projectId}_${source.id}`;
const pendingKey = 'storage-rescan-create:' + JSON.stringify([useWorkspace().actorKey, projectId, source.id]);
const taskId = ref('');
const createUnknown = ref(false);
try {
  taskId.value = localStorage.getItem(legacyKey) || '';
  createUnknown.value = sessionStorage.getItem(pendingKey) === 'pending';
} catch {
  createUnknown.value = true;
}
const readError = ref('');
const error = ref('');
const busy = ref(false);
const reading = ref(false);
const writeUnknown = ref(false);
type ScanFormat = 'images' | 'yolo' | 'coco' | 'voc';
type Mode = 'local' | 'agent';
interface ScanTask {
  task_id: string; project_id: string; status: string; stage?: string; accepted?: boolean | null;
  execution_mode: Mode; import_format: ScanFormat; worker_id?: string; error?: unknown;
  counts?: Record<string, number>; examples?: Record<string, string[]>;
  annotation_counts?: Record<string, number>; annotation_examples?: Record<string, string[]>;
  applied?: number; annotation_applied?: number;
  external_classes?: unknown[];
  quality?: { boxes?: number; issues?: Record<string, number> };
}
interface Preflight {
  local_available: boolean; agent_available: boolean;
  local_supported_formats: ScanFormat[]; agent_supported_formats: ScanFormat[];
  eligible_nodes: {node_id: string; display_name?: string}[];
}
const task = ref<ScanTask>();
const preflight = ref<Preflight>();
const step = ref(1);
const preflightLoading = ref(false);
const preflightError = ref('');
const form = reactive<{mode: Mode; format: ScanFormat; yaml: string}>({mode: 'local', format: 'images', yaml: ''});
const policy = reactive({newImages: true, missing: true, changed: true, annotationChanged: true, annotationRemoved: false, annotationConflicts: false});
const labels = ref<ProjectLabel[]>([]);
const acceptQuality = ref(false);
const mappingValid = ref(true), mappingUnmapped = ref(0);
const mappingRef = ref<InstanceType<typeof LabelMappingReview> | null>(null);
const terminal = new Set(['SUCCEEDED', 'PARTIAL_SUCCESS', 'FAILED', 'CANCELLED', 'BLOCKED_BY_ENVIRONMENT', 'BLOCKED_BY_HARDWARE']);
const completion = computed(() => !!task.value && terminal.has(task.value.status));
// Only a task that actually applied images or annotations has collected results;
// a failed or cancelled task must not be presented as an import result.
const collected = computed(() => {
  const current = task.value;
  if (!current || !['SUCCEEDED', 'PARTIAL_SUCCESS'].includes(String(current.status))) return false;
  const applied = Number(current.applied ?? 0);
  const annotations = Number(current.annotation_applied ?? 0);
  return (Number.isFinite(applied) && applied > 0) || (Number.isFinite(annotations) && annotations > 0);
});
const waiting = computed(() => task.value?.status === 'AWAITING_CONFIRMATION' && task.value.accepted !== true);
const detection = computed(() => ['yolo', 'coco', 'voc'].includes(String(task.value?.import_format || '')));
const externalClasses = computed(() => Array.isArray(task.value?.external_classes) ? task.value.external_classes : []);
const qualityIssues = computed(() => Object.entries(task.value?.quality?.issues || {}).filter(([, count]) => Number(count) > 0));
const canConfirm = computed(() => waiting.value
  && (!detection.value || ((!qualityIssues.value.length || acceptQuality.value) && (mappingValid.value || !externalClasses.value.length))));
watch(task, value => {
  if (!value) return;
  step.value = value.status === 'AWAITING_CONFIRMATION' && value.accepted !== true ? 2
    : value.accepted === true || terminal.has(value.status) ? 4 : 1;
}, {immediate: true});
function mappingValidity(valid: boolean, unmapped: number) {
  mappingValid.value = valid;
  mappingUnmapped.value = unmapped;
}
const formats = computed(() => (form.mode === 'agent' ? preflight.value?.agent_supported_formats : preflight.value?.local_supported_formats) || []);
const canStart = computed(() => !!preflight.value && (form.mode === 'agent' ? preflight.value.agent_available : preflight.value.local_available)
  && formats.value.includes(form.format) && !createUnknown.value && (!taskId.value || completion.value));
const canCancel = computed(() => !!task.value && !completion.value && task.value.status !== 'CANCEL_REQUESTED');
const formatLabels: Record<ScanFormat, string> = {images: '仅图片', yolo: '图片 + YOLO 标注', coco: '图片 + COCO 标注', voc: '图片 + Pascal VOC 标注'};
const statusLabels: Record<string, string> = {
  QUEUED: '排队中', WAITING_RESOURCE: '等待执行资源', RUNNING: '执行中', AWAITING_CONFIRMATION: '待确认',
  SUCCEEDED: '已完成', PARTIAL_SUCCESS: '部分完成', FAILED: '失败', CANCELLED: '已取消',
  CANCEL_REQUESTED: '正在取消', BLOCKED_BY_ENVIRONMENT: '环境阻塞', BLOCKED_BY_HARDWARE: '硬件阻塞',
};
const countLabels: Record<string, string> = {
  NEW: '新增图片', MISSING: '缺失图片', CHANGED: '变化图片', UNCHANGED: '未变图片', INVALID: '异常图片', SKIPPED: '跳过',
  ANNOTATION_NEW: '新增标注', ANNOTATION_CHANGED: '标注变化', ANNOTATION_REMOVED: '标注缺失',
  ANNOTATION_UNCHANGED: '标注未变', ANNOTATION_CONFLICT: '标注冲突', ANNOTATION_INVALID: '标注异常',
};
const counts = computed(() => Object.entries({...task.value?.counts, ...task.value?.annotation_counts}));
const primaryDifferenceKeys = new Set(['NEW', 'CHANGED', 'MISSING', 'ANNOTATION_INVALID']);
const otherCounts = computed(() => counts.value.filter(([key]) => !primaryDifferenceKeys.has(key)));
const examples = computed(() => Object.entries({...task.value?.examples, ...task.value?.annotation_examples}).filter(([, items]) => items.length));
const endpoint = () => `${root}/storage-rescans/${encodeURIComponent(taskId.value)}`;
let timer: number | undefined;

function ensureTask(result: ScanTask, expected?: string) {
  if (!/^[a-f0-9]{12}$/.test(result?.task_id) || result.project_id !== projectId || (expected && result.task_id !== expected)) {
    throw new Error('Unverified scan task identity');
  }
  return result;
}
function schedule() {
  window.clearTimeout(timer);
  if (!scope.signal.aborted && !document.hidden && !busy.value && task.value && !completion.value && !waiting.value) {
    timer = window.setTimeout(() => void readTask(), 2400);
  }
}
async function readTask() {
  if (!taskId.value || reading.value) return;
  const expected = taskId.value;
  reading.value = true;
  readError.value = '';
  try {
    const result = ensureTask(await request<ScanTask>(endpoint(), {signal: scope.signal}), expected);
    if (!scope.signal.aborted && taskId.value === expected) task.value = result;
  } catch (cause) {
    if (!scope.signal.aborted) readError.value = storageError(cause, '读取扫描任务失败');
  } finally {
    reading.value = false;
    if (!readError.value) schedule();
  }
}
function syncFormat() {
  if (!formats.value.includes(form.format)) form.format = 'images';
}
async function readPreflight() {
  if (preflightLoading.value) return;
  preflightLoading.value = true;
  preflightError.value = '';
  try {
    preflight.value = await request<Preflight>(creation + '/preflight', {signal: scope.signal});
    if (form.mode === 'agent' && !preflight.value.agent_available) form.mode = 'local';
    syncFormat();
  } catch (cause) {
    preflight.value = undefined;
    if (!scope.signal.aborted) preflightError.value = storageError(cause, '读取可用扫描资源失败');
  } finally {
    preflightLoading.value = false;
  }
}
async function start() {
  if (!canStart.value || busy.value || reading.value) return;
  busy.value = true;
  error.value = '';
  let sent = false;
  try {
    sessionStorage.setItem(pendingKey, 'pending');
    sent = true;
    const body = {execution_mode: form.mode, import_format: form.format, dataset_yaml: form.format === 'yolo' ? form.yaml.trim() : ''};
    const result = ensureTask(await request<ScanTask>(creation, {method: 'POST', body: JSON.stringify(body)}));
    taskId.value = result.task_id;
    task.value = result;
    localStorage.setItem(legacyKey, result.task_id);
    sessionStorage.removeItem(pendingKey);
    Object.assign(policy, {newImages: true, missing: true, changed: true});
    writeUnknown.value = false;
  } catch (cause) {
    createUnknown.value = !sent || storageResponseUnknown(cause);
    if (sent && !createUnknown.value) sessionStorage.removeItem(pendingKey);
    error.value = createUnknown.value
      ? '任务提交结果无法核实。原扫描接口无按请求恢复入口，当前标签页已暂停重复提交。'
      : storageError(cause, '创建扫描任务失败');
  } finally {
    busy.value = false;
    schedule();
  }
}
async function changeTask(action: 'confirm' | 'cancel') {
  if (busy.value || reading.value || readError.value || writeUnknown.value) return;
  if (action === 'confirm' && !canConfirm.value) return;
  if (action === 'cancel' && !canCancel.value) return;
  busy.value = true;
  error.value = '';
  window.clearTimeout(timer);
  try {
    let body: string | undefined;
    if (action === 'confirm') {
      const payload: Record<string, unknown> = {
        new: policy.newImages ? 'import' : 'ignore',
        missing: policy.missing ? 'mark_unavailable' : 'ignore',
        changed: policy.changed ? 'update' : 'ignore',
      };
      if (detection.value) {
        payload.annotation_changed = policy.annotationChanged ? 'update' : 'ignore';
        payload.annotation_removed = policy.annotationRemoved ? 'clear' : 'keep';
        payload.annotation_conflicts = policy.annotationConflicts ? 'overwrite' : 'keep';
        payload.accept_quality_report = acceptQuality.value;
        payload.label_mapping = externalClasses.value.length && mappingRef.value ? mappingRef.value.buildMapping() : {};
      }
      body = JSON.stringify(payload);
    }
    task.value = ensureTask(await request<ScanTask>(endpoint() + '/' + action, {method: 'POST', body}), taskId.value);
  } catch (cause) {
    writeUnknown.value = storageResponseUnknown(cause);
    error.value = writeUnknown.value ? '操作结果未知。请读取原任务状态核对。' : storageError(cause, '扫描任务操作失败');
  } finally {
    busy.value = false;
    if (!scope.signal.aborted) await readTask();
  }
}
function onVisibility() {
  if (document.hidden) window.clearTimeout(timer);
  else if (!busy.value) schedule();
}
watch(taskId, () => {
  acceptQuality.value = false;
  mappingValid.value = true;
  mappingUnmapped.value = 0;
});
onMounted(() => {
  void readPreflight();
  void readTask();
  void readLabels(projectId, scope.signal).then(value => { labels.value = value.items; }).catch(() => {});
  document.addEventListener('visibilitychange', onVisibility);
});
onUnmounted(() => {
  scope.abort();
  window.clearTimeout(timer);
  document.removeEventListener('visibilitychange', onVisibility);
});
</script>

<template>
  <el-dialog align-center :model-value="true" :title="`存储源重新扫描 / 恢复 · ${source.name}`" width="min(1040px, calc(100vw - 48px))"
    :close-on-click-modal="!busy" :close-on-press-escape="!busy" :show-close="!busy" @close="emit('close')">
    <el-alert v-if="error || createUnknown" :title="error || '本标签页有提交结果未知的扫描，已暂停重复提交。'" type="warning" :closable="false"/>
    <el-alert v-if="preflightError" :title="preflightError" type="error" :closable="false"/>
    <el-alert v-if="readError" :title="readError" type="error" :closable="false"/>
    <nav class="rescan-stepper" aria-label="存储重扫步骤">
      <ol>
        <li v-for="(label,index) in ['扫描配置','差异确认','类别映射','应用结果']" :key="label"
          :class="{current:step===index+1,done:step>index+1}" :aria-current="step===index+1?'step':undefined">
          <span class="rescan-step-number" aria-hidden="true">{{index+1}}</span><span>{{label}}</span>
        </li>
      </ol>
    </nav>
    <div class="rescan-current">
      <section v-show="step===1" class="rescan-section" aria-label="扫描配置">
        <header class="rescan-section-head"><div><h3>扫描配置</h3><p>选择执行位置与扫描内容；只创建扫描任务，不直接应用差异。</p></div></header>
        <form id="rescan-config-form" class="algorithm-form" @submit.prevent="start">
          <label>执行位置<el-select v-model="form.mode" aria-label="执行位置" :disabled="busy || !preflight || (!!taskId && !completion)" @change="syncFormat">
            <el-option label="中央 Worker" value="local"/>
            <el-option label="远程 Agent" value="agent" :disabled="!preflight?.agent_available"/>
          </el-select></label>
          <label>扫描内容<el-select v-model="form.format" aria-label="扫描内容" :disabled="busy || !preflight || (!!taskId && !completion)">
            <el-option v-for="format in formats" :key="format" :label="formatLabels[format]" :value="format"/>
          </el-select></label>
          <label v-if="form.format === 'yolo'">YOLO data.yaml
            <el-input v-model="form.yaml" aria-label="YOLO data.yaml" placeholder="可留空自动发现" :disabled="busy || (!!taskId && !completion)"/>
          </label>
          <div class="rescan-resource-row">
            <p v-if="preflight">远程 Agent {{ preflight.agent_available ? '可用' : '不可用' }}
              <template v-if="preflight.eligible_nodes?.length"> · {{ preflight.eligible_nodes.map(node => node.display_name || node.node_id).join('、') }}</template>
            </p>
            <el-button :loading="preflightLoading" :disabled="busy" @click="readPreflight">刷新执行资源</el-button>
          </div>
        </form>
        <div v-if="taskId&&!task" class="rescan-running" role="status">正在读取原扫描任务 {{ taskId }}…</div>
        <div v-else-if="task&&!waiting&&!completion" class="rescan-running" role="status">
          <p class="rescan-task-status"><strong>{{ statusLabels[task.status] || task.status }}</strong> · {{ formatLabels[task.import_format] || task.import_format }}<br>
            任务 {{ task.task_id }} · {{ task.execution_mode === 'agent' ? '远程 Agent' : '中央 Worker' }}<template v-if="task.worker_id"> · Worker {{ task.worker_id }}</template></p>
          <el-progress :percentage="100" :indeterminate="true" :duration="2.4" :stroke-width="8" :show-text="false"/>
          <p v-if="counts.length" class="rescan-counts">{{ counts.map(([key, count]) => `${countLabels[key] || key} ${count}`).join(' · ') }}</p>
        </div>
      </section>
      <section v-show="step===2" class="rescan-section" aria-label="差异确认">
        <header class="rescan-section-head"><div><h3>差异确认</h3><p>核对扫描发现的图片与标注差异，并明确选择同步策略。</p></div></header>
        <template v-if="task">
          <p class="rescan-task-status"><strong>{{ statusLabels[task.status] || task.status }}</strong> · {{ formatLabels[task.import_format] || task.import_format }}<br>
            任务 {{ task.task_id }} · {{ task.execution_mode === 'agent' ? '远程 Agent' : '中央 Worker' }}<template v-if="task.worker_id"> · Worker {{ task.worker_id }}</template></p>
          <section class="rescan-difference-summary" aria-label="差异分类与数量">
            <div><span>新增图片</span><strong>{{ task.counts?.NEW ?? '未提供' }}</strong></div>
            <div><span>变化图片</span><strong>{{ task.counts?.CHANGED ?? '未提供' }}</strong></div>
            <div><span>缺失图片</span><strong>{{ task.counts?.MISSING ?? '未提供' }}</strong></div>
            <div><span>标注异常</span><strong>{{ task.annotation_counts?.ANNOTATION_INVALID ?? '未提供' }}</strong></div>
          </section>
          <details v-if="otherCounts.length" class="rescan-example rescan-other-counts">
            <summary>其他差异</summary>
            <p class="rescan-counts rescan-other-differences">{{ otherCounts.map(([key, count]) => `${countLabels[key] || key} ${count}`).join(' · ') }}</p>
          </details>
          <el-alert v-if="task.error" title="任务报告错误。请在存储配置核对任务。" type="error" :closable="false"/>
          <details v-for="[key, items] in examples" :key="key" class="rescan-example">
            <summary>{{ countLabels[key] || key }}示例</summary>
            <ul><li v-for="(item, index) in items" :key="index">{{ item }}</li></ul>
          </details>
          <template v-if="waiting">
            <div class="rescan-policy-group">
              <h4>图片同步策略</h4>
              <div><el-checkbox v-model="policy.newImages" :disabled="busy">建立新增图片索引</el-checkbox></div>
              <div><el-checkbox v-model="policy.missing" :disabled="busy">缺失图片标记不可用</el-checkbox></div>
              <div><el-checkbox v-model="policy.changed" :disabled="busy">更新图片内容变化</el-checkbox></div>
            </div>
            <template v-if="detection">
              <div class="rescan-policy-group">
                <h4>外部标注同步策略</h4>
                <div><el-checkbox v-model="policy.annotationChanged" :disabled="busy">同步已有图片的新增和变化标注</el-checkbox></div>
                <div><el-checkbox v-model="policy.annotationRemoved" :disabled="busy">外部标注删除时清空平台标注</el-checkbox></div>
                <div><el-checkbox v-model="policy.annotationConflicts" :disabled="busy">覆盖与平台人工修改冲突的标注</el-checkbox></div>
                <p class="rescan-safety-note">“清空平台标注”和“覆盖人工修改”默认未勾选，不会自动确认。它们会改写平台已有标注，请在核对差异后主动选择。</p>
              </div>
              <div class="rescan-quality">
                <h4>标注数据质量报告</h4>
                <p>有效框 {{task.quality?.boxes??'未提供'}} · 异常项 {{qualityIssues.length}}</p>
                <ul v-if="qualityIssues.length" class="quality-issues">
                  <li v-for="[code,count] in qualityIssues" :key="code">{{code}}：{{count}}</li>
                </ul>
                <el-checkbox v-if="qualityIssues.length" v-model="acceptQuality" :disabled="busy">已确认标注质量报告（异常项不会被自动视为通过）</el-checkbox>
              </div>
            </template>
          </template>
          <p v-else-if="task.accepted === true" class="rescan-note">已确认应用，任务仍在执行；等待后端完成。</p>
          <p v-else-if="!completion" class="rescan-note">任务尚未完成差异扫描；等待状态更新后再确认策略。</p>
          <p v-else class="rescan-note">任务已结束，不再进入确认应用。</p>
        </template>
        <p v-else class="rescan-note">先完成扫描配置，再在此核对差异与同步策略。</p>
      </section>
      <section v-show="step===3" class="rescan-section" aria-label="类别映射">
        <header class="rescan-section-head"><div><h3>类别映射</h3><p>把扫描到的外部类别映射到本平台标签；未映射或映射无效时不能提交。</p></div></header>
        <template v-if="task && waiting && detection">
          <LabelMappingReview v-if="externalClasses.length" ref="mappingRef" compact :project-id="projectId" :task-id="task.task_id"
            :classes="externalClasses" :labels="labels"
            @validity="mappingValidity"/>
          <p v-if="mappingUnmapped" class="mapping-block">{{mappingUnmapped}} 个外部类别尚未映射，不能提交同步确认。</p>
          <p v-else-if="!externalClasses.length" class="rescan-note">本次扫描未发现需要映射的外部类别。</p>
        </template>
        <p v-else-if="!task" class="rescan-note">完成差异扫描后显示外部类别映射。</p>
        <p v-else-if="!detection" class="rescan-note">本次仅扫描图片，不需要外部类别映射。</p>
        <p v-else-if="!waiting" class="rescan-note">类别映射只在当前轮次等待确认时提交；任务已结束或已进入应用阶段。</p>
        <p v-else class="rescan-note">本次没有待映射的外部类别。</p>
        <p v-if="waiting" class="rescan-note">确认后由现有后端应用差异，仍会复核任务状态、类别映射与质量门槛。</p>
      </section>
      <section v-show="step===4" class="rescan-section" aria-label="应用结果">
        <header class="rescan-section-head"><div><h3>应用结果</h3><p>确认后由现有后端应用差异；这里只展示真实任务回执。</p></div></header>
        <template v-if="completion">
          <template v-if="collected">
            <dl class="rescan-result-facts">
              <div><dt>任务状态</dt><dd>{{ statusLabels[task?.status||''] || task?.status || '未提供' }}</dd></div>
              <div><dt>已应用图片项</dt><dd>{{ task?.applied ?? '未提供' }}</dd></div>
              <div><dt>已应用标注项</dt><dd>{{ task?.annotation_applied ?? '未提供' }}</dd></div>
              <div><dt>异常项</dt><dd>{{ qualityIssues.length || (task?.error?'有错误':'0') }}</dd></div>
            </dl>
            <p v-if="task?.error" class="rescan-note">任务记录了错误，请核对原任务或存储配置。</p>
            <p v-if="task?.status==='PARTIAL_SUCCESS'" class="rescan-note">本次任务部分成功；已应用项与未完成项以原任务回执为准。</p>
            <p class="rescan-link"><el-button class="workspace-action-soft" tag="router-link" :to="{name:'materials',params:{projectId}}">返回素材库查看归集结果</el-button></p>
          </template>
          <p v-else class="rescan-note">本次任务未收集到可确认的应用结果（{{ statusLabels[task?.status||''] || task?.status || '状态未提供' }}）。</p>
        </template>
        <template v-else-if="task?.accepted === true">
          <p>已确认应用，等待后端完成。</p>
          <el-progress :percentage="100" :indeterminate="true" :duration="2.4" :stroke-width="8" :show-text="false"/>
        </template>
        <p v-else class="rescan-note">尚未确认应用；请先核对扫描结果与同步策略。</p>
      </section>
    </div>
    <template #footer>
      <div class="rescan-dialog-footer">
        <el-button v-if="taskId" :loading="reading" :disabled="busy" @click="readTask">刷新任务</el-button>
        <el-button v-if="canCancel" :disabled="busy || reading || !!readError || writeUnknown" @click="changeTask('cancel')">取消任务</el-button>
        <el-button v-if="!busy" tag="a" :href="legacy">旧版存储配置</el-button>
        <span class="rescan-footer-spacer"/>
        <el-button v-if="step===2" :disabled="busy" @click="step=1">上一步</el-button>
        <el-button v-if="step===3" :disabled="busy" @click="step=2">上一步</el-button>
        <el-button v-if="step===1" native-type="submit" form="rescan-config-form" type="primary" :loading="busy" :disabled="!canStart || busy || reading">开始扫描</el-button>
        <el-button v-if="step===2" :disabled="busy || !waiting" @click="step=3">下一步</el-button>
        <el-button v-if="step===3" type="primary" :loading="busy" :disabled="busy || reading || !!readError || writeUnknown || !canConfirm" @click="changeTask('confirm')">确认应用</el-button>
        <el-button v-if="step===4&&completion" :disabled="busy" @click="step=1">返回扫描配置</el-button>
        <el-button :disabled="busy" @click="emit('close')">关闭</el-button>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped>
.quality-issues{margin:0;padding-inline-start:18px;color:var(--ui-warning);font-size:12px;line-height:1.7}
.mapping-block{margin:0;color:var(--ui-warning);font-size:12px}
.rescan-link .el-button{margin:0}
.rescan-sections{display:grid;gap:12px;min-width:0}
.rescan-section{min-width:0;padding:12px 14px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-panel);background:var(--ui-surface)}
.rescan-section-head{display:flex;align-items:flex-start;gap:10px;margin-bottom:8px}
.rescan-step-number{display:inline-grid;place-items:center;flex:none;min-width:22px;height:22px;padding:0 5px;border-radius:999px;background:var(--ui-primary-soft);color:var(--ui-primary-strong);font-size:12px;font-weight:650}
.rescan-section h3{margin:0;font-size:15px}
.rescan-section h4{margin:10px 0 5px;font-size:13px}
.rescan-section-head p{margin:2px 0 0;color:var(--ui-text-secondary);font-size:12px;line-height:1.5}
.rescan-section .algorithm-form{margin:8px 0 0}
.rescan-task-status{margin:0 0 4px;font-size:13px;line-height:1.6}
.rescan-counts{margin:0 0 6px;color:var(--ui-text-secondary);font-size:12px;line-height:1.6}
.rescan-example{margin-top:6px}
.rescan-policy-group{padding-top:4px}
.rescan-policy-group div{margin-block:2px}
.rescan-safety-note{margin:7px 0 0;padding:7px 9px;border:1px solid var(--ui-status-warning-border,var(--ui-border));border-radius:var(--ui-radius-control);background:var(--ui-status-warning-bg,var(--ui-field-bg));color:var(--ui-warning);font-size:12px;line-height:1.6}
.rescan-quality{margin-top:6px}
.rescan-quality p{margin:4px 0}
.rescan-note{margin:6px 0 0;color:var(--ui-text-secondary);font-size:13px;line-height:1.6}
.rescan-stepper ol{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin:0 0 14px;padding:0;list-style:none}
.rescan-stepper li{display:flex;align-items:center;gap:8px;min-width:0;padding:8px 10px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-control);background:var(--ui-surface);color:var(--ui-text-secondary);font-size:12px}
.rescan-stepper li.current{border-color:var(--ui-primary);background:var(--ui-primary-soft);color:var(--ui-primary-strong);font-weight:650}
.rescan-stepper li.done{color:var(--ui-success)}
.rescan-stepper li.done .rescan-step-number{background:var(--ui-status-success-bg);color:var(--ui-success)}
.rescan-stepper li.current .rescan-step-number{background:var(--ui-primary);color:#fff}
.rescan-current{min-width:0}
.rescan-resource-row{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.rescan-resource-row p{margin:0;color:var(--ui-text-secondary);font-size:12px;line-height:1.5}
.rescan-resource-row .el-button{margin:0}
.rescan-running{display:grid;gap:8px;margin-top:14px;padding:12px 14px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-panel);background:var(--ui-field-bg)}
.rescan-running .rescan-task-status{margin:0}
.rescan-difference-summary{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin:10px 0}
.rescan-difference-summary>div{display:grid;gap:3px;min-width:0;padding:9px 10px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-control);background:var(--ui-field-bg)}
.rescan-difference-summary span{color:var(--ui-text-secondary);font-size:12px}
.rescan-difference-summary strong{font-size:17px;font-variant-numeric:tabular-nums}
.rescan-result-facts{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin:4px 0 12px}
.rescan-result-facts>div{min-width:0;padding:9px 10px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-control);background:var(--ui-field-bg)}
.rescan-result-facts dt{color:var(--ui-text-secondary);font-size:12px}
.rescan-result-facts dd{margin:4px 0 0;font-weight:650;font-size:13px;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
.rescan-dialog-footer{display:flex;align-items:center;flex-wrap:wrap;justify-content:flex-end;gap:8px;width:100%}
.rescan-dialog-footer .el-button{margin:0}
.rescan-footer-spacer{flex:1 1 auto;min-width:8px}
@media(max-width:760px){.rescan-stepper ol{grid-template-columns:repeat(2,minmax(0,1fr))}.rescan-difference-summary,.rescan-result-facts{grid-template-columns:repeat(2,minmax(0,1fr))}.rescan-footer-spacer{display:none}}
</style>
