<script setup lang="ts">
import {computed, onBeforeUnmount, ref, watch} from 'vue';
import {request} from './http';
import {historicalTrainPage, trainingMaterialRevision, type HistoricalTrainMember,
  type HistoricalTrainPage, type HistoricalTrainPick} from './training-api';

const props = defineProps<{
  projectId: string;
  algorithmId: string;
  versionId: string;
  newLabels: string[];
  disabled: boolean;
  applySelection: (selection: HistoricalTrainPick) => Promise<void>;
}>();
const open = ref(false);
const busy = ref(false);
const error = ref('');
const current = ref<HistoricalTrainPage | null>(null);
const page = ref(1);
const pageSize = 24;
const maxExplicit = 2000;
const labels = ref<string[]>([]);
const selected = ref(new Map<string, {page: number; sha: string}>());
const snapshot = ref<{task: string; digest: string} | null>(null);
const pageCount = computed(() => Math.max(1, Math.ceil((current.value?.total || 0) / pageSize)));
const selectedCount = computed(() => selected.value.size);
let operation: AbortController | undefined;
onBeforeUnmount(() => operation?.abort());
watch(() => JSON.stringify([props.versionId, props.newLabels]), () => {
  operation?.abort();
  busy.value = false;
  open.value = false;
});

function verifySnapshot(result: HistoricalTrainPage) {
  if (result.version_id !== props.versionId) throw new Error('返回的历史 Train 版本与本次继承版本不一致。');
  if (result.status !== 'ok' || !result.task_id || !/^[0-9a-f]{64}$/.test(result.snapshot_id || '')) {
    throw new Error(result.message || '该版本暂无可核验的冻结 Train。');
  }
  if (snapshot.value && (snapshot.value.digest !== result.snapshot_id || snapshot.value.task !== result.task_id)) {
    throw new Error('来源任务或 Snapshot 已变化，请重新打开核验。');
  }
  snapshot.value = {task: result.task_id, digest: result.snapshot_id!};
}

async function run(work: (signal: AbortSignal) => Promise<void>) {
  if (busy.value) return;
  const controller = new AbortController();
  operation = controller;
  busy.value = true;
  error.value = '';
  try {
    await work(controller.signal);
  } catch (cause) {
    if (!controller.signal.aborted) error.value = (cause as Error).message;
  } finally {
    if (operation === controller) busy.value = false;
  }
}

async function readPage(number: number, signal: AbortSignal) {
  const result = await historicalTrainPage(props.projectId, props.algorithmId, props.versionId,
    number, pageSize, labels.value, signal);
  signal.throwIfAborted();
  verifySnapshot(result);
  return result;
}

function show() {
  selected.value = new Map();
  snapshot.value = null;
  current.value = null;
  page.value = 1;
  open.value = true;
  void run(async signal => {
    const params = new URLSearchParams({algorithm_id: props.algorithmId, base_version_id: props.versionId});
    const inherited = await request<{base_version_id: string; labels: {code: string}[]}>(
      `/api/v62/projects/${encodeURIComponent(props.projectId)}/training-labels/inherited?${params}`, {signal});
    signal.throwIfAborted();
    if (inherited.base_version_id !== props.versionId) throw new Error('继承标签与当前来源版本不一致。');
    labels.value = [...new Set([...inherited.labels.map(label => label.code), ...props.newLabels])];
    current.value = await readPage(1, signal);
  });
}

function loadPage(number: number) {
  void run(async signal => {
    current.value = await readPage(number, signal);
    page.value = number;
  });
}

function toggle(row: HistoricalTrainMember, checked: boolean) {
  if (!checked) {
    selected.value.delete(row.id);
  } else if (row.reusable && selectedCount.value < maxExplicit) {
    selected.value.set(row.id, {page: page.value, sha: row.content_sha256});
  }
}

function confirm() {
  if (!snapshot.value || !selectedCount.value) return;
  void run(async signal => {
    const revision = await trainingMaterialRevision(props.projectId, props.algorithmId, signal);
    // Historical membership must still match the exact snapshot immediately
    // before the selection owner validates and freezes these explicit IDs.
    const byPage = new Map<number, string[]>();
    for (const [id, member] of selected.value) {
      const ids = byPage.get(member.page) || [];
      ids.push(id);
      byPage.set(member.page, ids);
    }
    for (const [number, ids] of byPage) {
      const result = await readPage(number, signal);
      const eligible = new Map(result.items.filter(row => row.reusable).map(row => [row.id, row.content_sha256]));
      if (ids.some(id => eligible.get(id) !== selected.value.get(id)?.sha)) {
        throw new Error('所选历史 Train 成员的身份或资格已变化，请重新打开核验。');
      }
    }
    signal.throwIfAborted();
    const source = snapshot.value!;
    await props.applySelection({versionId: props.versionId, taskId: source.task, snapshotId: source.digest,
      ids: [...selected.value.keys()], revision});
    open.value = false;
  });
}

function close() {
  if (!busy.value) open.value = false;
}

const annotationLabels: Record<string, string> = {
  annotated: '已正式标注',
  confirmed_empty: '已正式确认零框',
  unannotated: '无正式标注',
};
</script>

<template>
  <el-button :disabled="disabled" :title="'沿用上版（上一版本训练素材）'" @click="show"><span aria-hidden="true">沿用上版</span><span class="workspace-sr-only">上一版本训练素材</span></el-button>
  <el-dialog align-center v-model="open" title="上一版本训练素材" width="min(960px, 94vw)" append-to-body
    :close-on-click-modal="false" :close-on-press-escape="!busy" :show-close="!busy">
    <el-alert v-if="error" :title="error" type="error" :closable="false" />
    <p v-if="busy&&!current" role="status">正在读取冻结 Train…</p>
    <template v-if="current && snapshot">
      <dl class="snapshot-facts">
        <div><dt>继承版本</dt><dd>{{ current.version_name || current.version_id }}</dd></div>
        <div><dt>训练任务</dt><dd>{{ snapshot.task }}</dd></div>
        <div><dt>Snapshot</dt><dd><code>{{ snapshot.digest }}</code></dd></div>
      </dl>
      <p role="status">历史 Train {{ current.total }} 张 · 本页可复用 {{ current.eligible_on_page }} 张 · 已选 {{ selectedCount }} 张</p>
      <div class="history-table" role="region" aria-label="冻结 Train 成员" tabindex="0">
        <table>
          <thead><tr><th scope="col">选择</th><th scope="col">素材与历史身份</th><th scope="col">当前正式 GT</th><th scope="col">复用资格</th></tr></thead>
          <tbody>
            <tr v-for="row in current.items" :key="row.id">
              <td data-label="选择">
                <el-checkbox :aria-label="`选择 ${row.filename || row.id}`" :model-value="selected.has(row.id)"
                  :disabled="busy || (!selected.has(row.id) && (!row.reusable || selectedCount >= maxExplicit))"
                  @change="(checked: unknown) => toggle(row, checked === true)" />
              </td>
              <th scope="row" data-label="历史身份">
                <div>
                  {{ row.filename || row.id }}
                  <small>{{ row.id }}</small>
                  <small v-if="row.snapshot_content_sha256" :title="row.snapshot_content_sha256">历史 SHA {{ row.snapshot_content_sha256.slice(0,12) }}…</small>
                </div>
              </th>
              <td data-label="正式 GT">
                <div>{{ annotationLabels[row.annotation_state] || row.annotation_state || '待核验' }} · {{ row.box_count }} 框
                  <small v-if="row.labels.length">{{ row.labels.join('、') }}</small>
                </div>
              </td>
              <td data-label="复用资格">{{ row.reusable ? '文件身份一致，可复用' : (row.reasons.join('；') || '不可复用') }}</td>
            </tr>
          </tbody>
        </table>
        <p v-if="!current.items.length">本页没有历史 Train 成员。</p>
      </div>
      <div class="history-actions">
        <el-button :disabled="busy || page <= 1" @click="loadPage(page - 1)">上一页</el-button>
        <span>第 {{ page }} / {{ pageCount }} 页</span>
        <el-button :disabled="busy || page >= pageCount" @click="loadPage(page + 1)">下一页</el-button>
      </div>
      <p v-if="selectedCount >= maxExplicit">已达到本次 {{ maxExplicit }} 张显式选择上限。</p>
    </template>
    <template #footer>
      <div class="history-actions history-footer">
        <el-button :disabled="busy" @click="close">取消</el-button>
        <el-button type="primary" :loading="busy" :disabled="!selectedCount"
          @click="confirm">冻结并加入本次选择（{{ selectedCount }} 张）</el-button>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped>
.snapshot-facts { display:grid; gap:var(--ui-space-2); }
.snapshot-facts div { display:grid; grid-template-columns:5rem minmax(0,1fr); gap:var(--ui-space-2); }
.snapshot-facts dd { margin:0; overflow-wrap:anywhere; }
.history-table { overflow:auto; max-block-size:44dvh; margin-block:var(--ui-space-3); }
table { width:100%; min-width:620px; border-collapse:collapse; text-align:left; }
th, td { padding:var(--ui-space-2); border-bottom:1px solid var(--workspace-line); overflow-wrap:anywhere; }
thead th { position:sticky; top:0; z-index:1; background:var(--workspace-surface); }
small { display:block; color:var(--workspace-muted); font-weight:normal; }
.history-actions { display:flex; flex-wrap:wrap; align-items:center; gap:var(--ui-space-2); }
.history-actions .el-button { margin:0; }
.history-footer { justify-content:flex-end; }
@media (max-width:680px) {
  table { display:block; min-width:0; }
  thead { position:absolute; inline-size:1px; block-size:1px; overflow:hidden; clip-path:inset(50%); }
  tbody, tr { display:block; }
  tr { padding-block:var(--ui-space-2); border-bottom:1px solid var(--workspace-line); }
  th[data-label], td[data-label] {
    display:grid; grid-template-columns:5rem minmax(0,1fr); align-items:center;
    padding:4px 0; border:0;
  }
  [data-label]::before { content:attr(data-label); font-weight:600; color:var(--workspace-muted); }
}
</style>
