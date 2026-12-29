<script setup lang="ts">
import {computed, ref, watch} from 'vue';
import {ArrowDown, ArrowUp} from '@element-plus/icons-vue';
import {request} from './http';
import {orderedTransferClasses, type AdvancedOutputLabel, type TransferClassRow, type TransferPreview} from './training-output-labels';

type EditorRow = TransferClassRow & {outputName: string};

const props = defineProps<{
  projectId: string;
  algorithmId: string;
  baseVersionId: string;
  preview: TransferPreview | null;
  config: AdvancedOutputLabel[];
}>();
const emit = defineEmits<{apply: [config: AdvancedOutputLabel[]]}>();
const open = ref(false);
const query = ref('');
const rows = ref<EditorRow[]>([]);
const original = ref<AdvancedOutputLabel[]>([]);
const inheritedPrefix = ref<number | null>(null);
const previewRows = computed(() => orderedTransferClasses(props.preview));
const entries = computed(() => rows.value.map((row, class_id) =>
  ({code: row.target_code, class_id, output_name: row.outputName.trim()})));
const changed = computed(() => JSON.stringify(entries.value) !== JSON.stringify(original.value));
const visibleRows = computed(() => {
  const term = query.value.trim().toLowerCase();
  const indexed = rows.value.map((row, index) => ({row, index}));
  if (!term) return indexed;
  return indexed.filter(({row, index}) => [row.target_code, row.outputName, row.source_name,
    row.source_class_id, index].some(value => String(value ?? '').toLowerCase().includes(term)));
});
const validation = computed(() => {
  const names = new Set<string>();
  for (const [id, entry] of entries.value.entries()) {
    const name = entry.output_name;
    if (!name) return `类别 ${id} 的模型输出名称不能为空。`;
    if (Array.from(name).length > 120 || /[\u0000-\u001f]/u.test(name)) {
      return `类别 ${id} 的模型输出名称最多 120 个字符，且不能包含控制字符。`;
    }
    const folded = name.toLowerCase();
    if (names.has(folded)) return `模型输出名称重复：${name}`;
    names.add(folded);
  }
  return '';
});

const inheritedOrHeadLockedPrefix = computed(() => {
  if (props.baseVersionId) return inheritedPrefix.value ?? rows.value.length;
  const sourceCount = props.preview?.source?.nc;
  const targetCount = props.preview?.target?.nc;
  const verifiedRebuild = (props.preview?.resolved_strategy === 'scratch' &&
    props.preview?.source?.kind === 'architecture_only') ||
    (typeof sourceCount === 'number' && sourceCount > 0 && sourceCount !== targetCount);
  return verifiedRebuild ? 0 : rows.value.length;
});

watch(() => props.preview?.plan_digest, () => { open.value = false; });
watch(open, (shown, _, onCleanup) => {
  if (!shown || !props.baseVersionId || !rows.value.length) return;
  const controller = new AbortController();
  onCleanup(() => controller.abort());
  const version = props.baseVersionId;
  const params = new URLSearchParams({algorithm_id: props.algorithmId, base_version_id: version});
  const endpoint = `/api/v62/projects/${encodeURIComponent(props.projectId)}/training-labels/inherited?${params}`;
  void request<{has_previous_version: boolean; base_version_id: string; labels: {code: string; class_id: number}[]}>(
    endpoint, {signal: controller.signal},
  ).then(result => {
    if (controller.signal.aborted || result.base_version_id !== version || !result.has_previous_version) return;
    const prefix = [...result.labels].sort((left, right) => left.class_id - right.class_id);
    if (prefix.length && prefix.every((label, index) => label.class_id === index &&
      rows.value[index]?.target_code === label.code)) inheritedPrefix.value = prefix.length;
  }).catch(() => {
    // Keep class IDs locked when the formal inherited prefix cannot be verified.
  });
});

function show() {
  rows.value = previewRows.value.map(row => ({...row, outputName: row.target_output_name}));
  original.value = entries.value;
  inheritedPrefix.value = null;
  query.value = '';
  open.value = true;
}

function canMove(index: number, direction: number) {
  const target = index + direction;
  return !query.value.trim() && index >= inheritedOrHeadLockedPrefix.value &&
    target >= inheritedOrHeadLockedPrefix.value && target < rows.value.length;
}

function move(index: number, direction: number) {
  if (!canMove(index, direction)) return;
  const [row] = rows.value.splice(index, 1);
  rows.value.splice(index + direction, 0, row);
}

function apply() {
  if (validation.value || !changed.value || !rows.value.length) return;
  emit('apply', entries.value);
  open.value = false;
}

function reset() {
  emit('apply', []);
  open.value = false;
}

const decisionLabels: Record<string, string> = {
  manual: '显式关联',
  automatic: '自动匹配',
  new: '显式新建',
  unmatched: '未匹配，重新初始化',
  reset: '重新初始化',
};
</script>

<template>
  <div class="advanced-label-entry">
    <el-button :disabled="!previewRows.length && !config.length" @click="show">高级输出标签</el-button>
    <span v-if="config.length" role="status">已自定义 {{ config.length }} 项</span>
  </div>
  <el-dialog align-center v-model="open" title="高级输出标签" width="min(900px, 94vw)" append-to-body
    :close-on-click-modal="false">
    <template v-if="rows.length">
      <p>项目标签与正式 GT 保持原编码。模型输出名称仅应用于本次训练。</p>
      <p v-if="inheritedOrHeadLockedPrefix" class="locked-note">
        {{ baseVersionId && inheritedPrefix !== null
          ? `前 ${inheritedOrHeadLockedPrefix} 个继承类别的 ID 与顺序已锁定。`
          : '当前计划锁定类别 ID 与顺序。' }}
      </p>
      <el-input v-model="query" clearable aria-label="筛选输出标签" placeholder="搜索类别、编码或名称" />
      <div class="table-region" role="region" aria-label="输出标签列表" tabindex="0">
        <table>
          <thead>
            <tr>
              <th scope="col">来源类别 ID / 名称</th>
              <th scope="col">映射</th>
              <th scope="col">训练类别 ID</th>
              <th scope="col">项目标签编码</th>
              <th scope="col">模型输出名称</th>
              <th scope="col">顺序</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="{row, index} in visibleRows" :key="row.target_code">
              <td data-label="来源">{{ row.source_class_id == null ? '—' : `${row.source_class_id} / ${row.source_name || '—'}` }}</td>
              <td data-label="映射">{{ decisionLabels[row.decision || ''] || '—' }}</td>
              <td data-label="训练 ID">{{ index }}</td>
              <th scope="row" data-label="项目标签"><code>{{ row.target_code }}</code></th>
              <td data-label="模型输出"><el-input v-model="row.outputName" :aria-label="`${row.target_code} 模型输出名称`" /></td>
              <td data-label="顺序">
                <span v-if="index < inheritedOrHeadLockedPrefix">已锁定</span>
                <div v-else class="order-controls">
                  <el-button :icon="ArrowUp" :aria-label="`上移 ${row.target_code}`" :disabled="!canMove(index, -1)"
                    @click="move(index, -1)" />
                  <el-button :icon="ArrowDown" :aria-label="`下移 ${row.target_code}`" :disabled="!canMove(index, 1)"
                    @click="move(index, 1)" />
                </div>
              </td>
            </tr>
          </tbody>
        </table>
        <p v-if="!visibleRows.length" role="status">没有匹配的输出标签。</p>
      </div>
      <el-alert v-if="validation" :title="validation" type="error" :closable="false" />
    </template>
    <p v-else>当前模型迁移计划未返回有效结果。可恢复默认输出标签后重新核验。</p>
    <template #footer>
      <div class="editor-actions">
        <el-button v-if="config.length" @click="reset">恢复默认</el-button>
        <el-button @click="open = false">取消</el-button>
        <el-button type="primary" :disabled="!!validation || !changed || !rows.length" @click="apply">应用输出标签</el-button>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped>
.advanced-label-entry { display:flex; flex-wrap:wrap; align-items:center; gap:var(--ui-space-2); margin-top:var(--ui-space-3); }
.locked-note { color:var(--workspace-muted); }
.table-region { overflow:auto; max-block-size:46dvh; margin-block:var(--ui-space-3); }
table { width:100%; min-width:690px; border-collapse:collapse; text-align:left; }
th, td { padding:var(--ui-space-2); border-bottom:1px solid var(--workspace-line); overflow-wrap:anywhere; }
thead th { position:sticky; top:0; z-index:1; background:var(--workspace-surface); }
td .el-input { min-width:135px; }
.order-controls, .editor-actions { display:flex; flex-wrap:wrap; gap:var(--ui-space-2); }
.order-controls { flex-wrap:nowrap; }
.editor-actions { justify-content:flex-end; }
.order-controls .el-button, .editor-actions .el-button { margin:0; }
@media (max-width:720px) {
  table { display:block; min-width:0; }
  thead { position:absolute; inline-size:1px; block-size:1px; overflow:hidden; clip-path:inset(50%); }
  tbody, tr { display:block; }
  tr { padding-block:var(--ui-space-2); border-bottom:1px solid var(--workspace-line); }
  th[data-label], td[data-label] {
    display:grid; grid-template-columns:5rem minmax(0,1fr); align-items:center;
    padding:4px 0; border:0;
  }
  [data-label]::before { content:attr(data-label); font-weight:600; color:var(--workspace-muted); }
  td .el-input { min-width:0; }
}
</style>
