<script setup lang="ts">
import {onBeforeUnmount, shallowRef, watch} from 'vue';
import {ElDialog} from 'element-plus';
import {Search} from '@element-plus/icons-vue';
import {request} from './http';

const props = defineProps<{projectId: string; algorithmId: string}>();
const open = defineModel<boolean>({required: true});
const emit = defineEmits<{select: [id: string]}>();

type AlgorithmOption = {id: string; name?: string};
const pageSize = 20;
const rows = shallowRef<AlgorithmOption[]>([]);
const queryDraft = shallowRef('');
let submittedQuery = '';
const page = shallowRef(1);
const total = shallowRef(0);
const busy = shallowRef(false);
const error = shallowRef('');
let inFlight: AbortController | undefined;

async function loadPage(nextPage: number) {
  inFlight?.abort();
  const controller = new AbortController();
  inFlight = controller;
  page.value = nextPage;
  busy.value = true;
  error.value = '';
  const query = new URLSearchParams({summary_only: 'true', asset_view: 'true',
    page: String(nextPage), page_size: String(pageSize), query: submittedQuery});
  try {
    const result = await request<{items: AlgorithmOption[]; total: number}>(
      `/api/v12/projects/${encodeURIComponent(props.projectId)}/algorithms?${query}`, {signal: controller.signal});
    if (controller.signal.aborted) return;
    rows.value = result.items || [];
    total.value = result.total || 0;
  } catch (cause) {
    if (!controller.signal.aborted) error.value = (cause as Error).message;
  } finally {
    if (inFlight === controller) {
      inFlight = undefined;
      busy.value = false;
    }
  }
}

function submitSearch() {
  submittedQuery = queryDraft.value.trim();
  void loadPage(1);
}

watch(open, opened => {
  if (opened && !rows.value.length && !busy.value) void loadPage(page.value);
}, {immediate: true});
onBeforeUnmount(() => inFlight?.abort());
</script>

<template>
  <component :is="algorithmId ? ElDialog : 'section'"
    v-bind="algorithmId ? {appendToBody: true, modelValue: open, title: '选择训练算法', width: 'min(560px, 95vw)'} : {class: 'inline-algorithm-picker', ariaLabel: '选择训练算法'}"
    @update:model-value="open = $event">
    <div class="algorithm-picker">
      <form class="algorithm-search" @submit.prevent="submitSearch">
        <el-input v-model="queryDraft" aria-label="搜索算法" placeholder="输入算法名称或 ID" clearable/>
        <el-button :icon="Search" native-type="submit" :loading="busy">搜索</el-button>
      </form>
      <el-alert v-if="error" :title="error" type="error" :closable="false"/>
      <div v-loading="busy" class="algorithm-options" aria-label="算法搜索结果">
        <button v-for="row in rows" :key="row.id" type="button" class="algorithm-option"
          :disabled="row.id === algorithmId || busy || !!error" @click="emit('select', row.id)">
          <span><strong>{{row.name || row.id}}</strong><small v-if="row.name && row.name !== row.id">{{row.id}}</small></span>
          <span v-if="row.id === algorithmId" class="current-algorithm">当前算法</span>
        </button>
        <el-empty v-if="!busy && !error && !rows.length" description="没有匹配的算法" :image-size="64"/>
      </div>
      <div v-if="total > pageSize" class="algorithm-pages">
        <span>共 {{total}} 项</span>
        <el-pagination layout="prev, pager, next" :current-page="page" :total="total" :page-size="pageSize"
          :disabled="busy || !!error" @current-change="loadPage"/>
      </div>
    </div>
  </component>
</template>

<style scoped>
.algorithm-picker { display:grid;gap:10px; }
.algorithm-search { display:flex;gap:8px; }
.algorithm-options { min-height:56px;max-height:min(42vh,320px);overflow:auto;display:grid;align-content:start;gap:3px; }
.algorithm-option { display:flex;justify-content:space-between;align-items:center;gap:10px;text-align:left;background:transparent;color:var(--workspace-text);border:1px solid transparent;border-radius:8px;padding:8px 10px;cursor:pointer; }
.algorithm-option span:first-child { min-width:0;display:grid;gap:2px; }
.algorithm-option strong,.algorithm-option small { overflow:hidden;text-overflow:ellipsis;white-space:nowrap; }
.algorithm-option small,.current-algorithm,.algorithm-pages { color:var(--workspace-muted);font-size:12px; }
.algorithm-option:disabled { cursor:default; }
.algorithm-option:not(:disabled):hover,.algorithm-option:focus-visible { border-color:var(--workspace-line);background:var(--workspace-page); }
.algorithm-pages { display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap; }
</style>
