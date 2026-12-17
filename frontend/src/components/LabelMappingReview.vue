<script setup lang="ts">
import {computed,ref,watch} from 'vue';
import {
  applyExactLabelCodeMatches, buildManualLabelMapping, bulkSetLabelMapping, createLabelMappingReview,
  filterCanonicalLabels, labelMappingReviewPage, labelMappingReviewSummary, labelSampleOverlay,
  reconcileLabelMappingReview, setLabelMapping, setLabelMappingReviewPage, setLabelMappingReviewSearch,
  setLabelMappingSelected, setLabelMappingTargetSearch,
} from '../../../static/modules/label-mapping-review.js';
import type {LabelMappingReview, LabelMappingRow} from '../../../static/modules/label-mapping-review.js';
import {request} from '../app/http';

interface LabelOption { code: string; display_name?: string; status?: string; active?: boolean }
interface Sample {
  filename?: string; preview_url?: string; content_url?: string; width?: number; height?: number;
  bbox?: unknown;
}
const props = defineProps<{
  projectId: string; taskId: string; classes: unknown[]; labels: LabelOption[]; compact?: boolean;
}>();
const emit = defineEmits<{ validity: [valid: boolean, unmapped: number] }>();
const review = ref<LabelMappingReview | null>(null);
const search = ref(''), targetSearch = ref(''), bulkTarget = ref(''), error = '';
const errorText = ref('');
const samples = ref<{ name: string; rows: Sample[] } | null>(null);
const sampleBusy = ref(false), sampleError = ref('');
let boundTask = '';

const page = computed(() => review.value ? labelMappingReviewPage(review.value) : null);
const summary = computed(() => labelMappingReviewSummary(review.value || createLabelMappingReview([])));
const activeLabels = computed(() => filterCanonicalLabels(props.labels));
const targetOptions = computed(() => filterCanonicalLabels(
  props.labels, targetSearch.value,
  [...(bulkTarget.value ? [bulkTarget.value] : []), ...(page.value?.rows.map(row => row.code).filter(Boolean) || [])],
));
const allPageSelected = computed(() => !!page.value?.rows.length && page.value.rows.every(row => row.selected));
const sampleOverlay = (bbox: unknown) => labelSampleOverlay(bbox);

function publish() {
  emit('validity', summary.value.unmapped === 0, summary.value.unmapped);
}
function initialize() {
  const task = String(props.taskId || '');
  if (!task) {
    review.value = null; publish(); return;
  }
  if (boundTask !== task) {
    boundTask = task;
    search.value = ''; targetSearch.value = ''; bulkTarget.value = '';
    review.value = createLabelMappingReview(props.classes);
  } else {
    review.value = reconcileLabelMappingReview(review.value, props.classes);
  }
  applyExactLabelCodeMatches(review.value, props.labels);
  publish();
}
watch(
  [() => props.taskId, () => JSON.stringify(props.classes), () => JSON.stringify(props.labels.map(label => [label.code, label.display_name, label.status]))],
  initialize, { immediate: true },
);
function changeSearch() {
  if (!review.value) return;
  setLabelMappingReviewSearch(review.value, search.value);
}
function changeTargetSearch() {
  if (!review.value) return;
  setLabelMappingTargetSearch(review.value, targetSearch.value);
}
function remap(row: LabelMappingRow, code: string) {
  try {
    if (review.value) setLabelMapping(review.value, row.classId, code);
    errorText.value = '';
  } catch (cause) {
    errorText.value = cause instanceof Error ? cause.message : '标签映射失败';
  }
}
function selectRow(row: LabelMappingRow, selected: boolean) {
  if (review.value) setLabelMappingSelected(review.value, row.classId, selected);
}
function togglePage() {
  if (!review.value || !page.value) return;
  for (const row of page.value.rows) setLabelMappingSelected(review.value, row.classId, !allPageSelected.value);
}
function bulkMap() {
  if (!review.value) return;
  try {
    bulkSetLabelMapping(review.value, bulkTarget.value);
    bulkTarget.value = '';
    errorText.value = '';
    publish();
  } catch (cause) {
    errorText.value = cause instanceof Error ? cause.message : '批量映射失败';
  }
}
function turnPage(delta: number) {
  if (!review.value || !page.value) return;
  setLabelMappingReviewPage(review.value, page.value.page + delta);
}
async function showSamples(row: LabelMappingRow) {
  if (sampleBusy.value) return;
  sampleBusy.value = true; sampleError.value = '';
  try {
    const value = await request<{ samples?: Sample[] }>(
      `/api/v61/projects/${encodeURIComponent(props.projectId)}/label-review/${encodeURIComponent(props.taskId)}/classes/${encodeURIComponent(row.classId)}/samples?limit=8`,
    );
    if (!Array.isArray(value.samples)) throw new Error('样本响应无效');
    samples.value = { name: row.name || row.classId, rows: value.samples };
  } catch (cause) {
    sampleError.value = cause instanceof Error ? cause.message : '样本读取失败';
  } finally { sampleBusy.value = false; }
}
function buildMapping(): Record<string, string> {
  if (!review.value) throw new Error('当前任务没有类别映射');
  return buildManualLabelMapping(review.value);
}
defineExpose({ buildMapping, summary });
</script>

<template>
 <section class="label-mapping-review" aria-label="外部类别映射平台标签">
  <header class="mapping-heading" :class="{compact:props.compact}">
   <div v-if="!props.compact"><h3>类别映射</h3><p>保持外部类别 ID，把真实类别映射到平台已有标签。同名英文编码自动关联；其余需逐项确认。</p></div>
   <el-tag :type="summary.unmapped ? 'warning' : 'success'" effect="plain">{{summary.mapped}} / {{summary.total}} 已映射</el-tag>
  </header>
  <el-alert v-if="errorText" :title="errorText" type="error" :closable="false"/>
  <div class="mapping-tools">
   <el-input v-model="search" aria-label="搜索外部标签" placeholder="搜索外部标签或类别 ID" clearable @change="changeSearch"/>
   <el-input v-model="targetSearch" aria-label="搜索平台标签" placeholder="搜索平台标签" clearable @change="changeTargetSearch"/>
   <el-select v-model="bulkTarget" filterable aria-label="批量映射到平台标签" placeholder="批量映射到…" :disabled="!summary.selected">
    <el-option v-for="label in activeLabels" :key="label.code" :label="label.display_name ? `${label.display_name} · ${label.code}` : label.code" :value="label.code"/>
   </el-select>
   <el-button :disabled="!summary.selected || !bulkTarget" @click="bulkMap">映射选中类别</el-button>
  </div>
  <div class="mapping-summary" aria-label="映射摘要">
   <span>外部标签 <b>{{summary.total}}</b></span><span>未映射 <b>{{summary.unmapped}}</b></span>
   <span>图片引用 <b>{{summary.images}}</b></span><span>标注框 <b>{{summary.boxes}}</b></span>
   <span>已勾选 <b>{{summary.selected}}</b></span>
  </div>
  <p class="mapping-note">{{summary.unmapped ? `还有 ${summary.unmapped} 个外部类别未映射，全部人工确认后才能提交。` : '所有外部类别均已映射。'}}</p>
  <el-table v-if="page" :data="page.rows" row-key="classId" empty-text="没有匹配的外部类别">
   <el-table-column width="44">
    <template #header><el-checkbox :model-value="allPageSelected" aria-label="选择本页全部类别" :indeterminate="page.rows.some(row=>row.selected)&&!allPageSelected" @change="togglePage"/></template>
    <template #default="{row}"><el-checkbox :model-value="row.selected" :aria-label="`选择类别 ${row.name||row.classId}`" @change="(value:unknown)=>selectRow(row,!!value)"/></template>
   </el-table-column>
   <el-table-column label="外部类别" min-width="170"><template #default="{row}"><strong>{{row.name||`类别 ${row.classId}`}}</strong><small class="mapping-secondary">ID {{row.classId}} · {{row.imageCount}} 张 / {{row.boxCount}} 框</small></template></el-table-column>
   <el-table-column label="平台标签" min-width="190">
    <template #default="{row}">
     <el-select filterable clearable placeholder="选择平台标签" :model-value="row.code||''" :aria-label="`${row.name||row.classId}的平台标签`" @update:model-value="(code:string)=>remap(row,code)">
      <el-option v-for="label in targetOptions" :key="label.code" :label="label.display_name ? `${label.display_name} · ${label.code}` : label.code" :value="label.code"/>
     </el-select>
     <el-tag v-if="row.code" size="small" type="success" effect="plain">已映射</el-tag><el-tag v-else size="small" type="warning" effect="plain">待选择</el-tag>
    </template>
   </el-table-column>
   <el-table-column label="操作" width="100"><template #default="{row}"><el-button class="workspace-action-soft" :loading="sampleBusy" @click="showSamples(row)">查看样本</el-button></template></el-table-column>
  </el-table>
  <nav v-if="page&&page.pageCount>1" class="mapping-pagination" aria-label="类别映射分页">
   <el-button :disabled="page.page<=1" @click="turnPage(-1)">上一页</el-button>
   <span>第 {{page.page}} / {{page.pageCount}} 页 · 共 {{page.filtered}} 条</span>
   <el-button :disabled="page.page>=page.pageCount" @click="turnPage(1)">下一页</el-button>
  </nav>
  <el-dialog :model-value="!!samples" :title="samples?`真实样本 · ${samples.name}`:'真实样本'" width="min(980px,calc(100vw - 48px))" align-center append-to-body @close="samples=null">
   <el-alert v-if="sampleError" :title="sampleError" type="error" :closable="false"/>
   <div v-if="samples" class="sample-grid">
    <article v-for="(sample,index) in samples.rows" :key="(sample.filename||'')+index" class="sample-card">
     <div class="sample-image">
      <img :src="sample.preview_url||sample.content_url" :alt="sample.filename||`样本 ${index+1}`" loading="lazy" decoding="async">
      <i v-if="sample.bbox" class="sample-box" :style="{ left: sampleOverlay(sample.bbox).left+'%', top: sampleOverlay(sample.bbox).top+'%', width: sampleOverlay(sample.bbox).width+'%', height: sampleOverlay(sample.bbox).height+'%' }"/>
     </div>
     <footer><strong>{{sample.filename||`样本 ${index+1}`}}</strong><small>{{sample.width||'未知'}} × {{sample.height||'未知'}}</small></footer>
    </article>
    <el-empty v-if="!samples.rows.length" description="当前类别没有可显示样本"/>
   </div>
   <template #footer><el-button @click="samples=null">关闭</el-button></template>
  </el-dialog>
 </section>
</template>

<style scoped>
.label-mapping-review{display:grid;gap:10px;min-inline-size:0}
.mapping-heading{display:flex;justify-content:space-between;gap:12px;align-items:flex-start}
.mapping-heading.compact{justify-content:flex-end}
.mapping-heading h3{margin:0;font-size:15px;font-weight:600}
.mapping-heading p{margin:4px 0 0;color:var(--ui-text-secondary);font-size:12px;line-height:1.5}
.mapping-tools{display:grid;grid-template-columns:minmax(150px,1fr) minmax(150px,1fr) minmax(160px,1fr) auto;gap:8px;align-items:center}
.mapping-tools :deep(.el-select){width:100%}
.mapping-tools :deep(.el-button){margin:0}
.mapping-summary{display:flex;flex-wrap:wrap;gap:6px 16px;color:var(--ui-text-secondary);font-size:12px}
.mapping-summary b{color:var(--ui-text);font-variant-numeric:tabular-nums}
.mapping-note{margin:0;color:var(--ui-text-secondary);font-size:12px}
.mapping-secondary{display:block;color:var(--ui-text-secondary);font-size:11px;margin-top:2px}
.label-mapping-review :deep(.el-tag){margin-inline-start:6px}
.mapping-pagination{display:flex;align-items:center;justify-content:flex-end;gap:8px;color:var(--ui-text-secondary);font-size:12px}
.mapping-pagination :deep(.el-button){margin:0}
.sample-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:12px}
.sample-card{min-width:0;border:1px solid var(--ui-border-soft);border-radius:10px;overflow:hidden;background:var(--ui-surface)}
.sample-image{position:relative;aspect-ratio:4/3;background:var(--ui-surface-muted);overflow:hidden}
.sample-image img{display:block;width:100%;height:100%;object-fit:contain}
.sample-box{position:absolute;border:2px solid var(--ui-success);background:rgb(22 131 93 / 8%)}
.sample-card footer{padding:8px 10px;display:grid;gap:3px;min-width:0}
.sample-card strong,.sample-card small{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sample-card small{color:var(--ui-text-secondary);font-size:11px}
@media(max-width:760px){.mapping-tools{grid-template-columns:1fr 1fr}.mapping-tools .el-button{grid-column:1/-1}}
</style>
