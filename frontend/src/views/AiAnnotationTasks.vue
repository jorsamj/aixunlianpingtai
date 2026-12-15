<script setup lang="ts">
import {onMounted,reactive,ref} from 'vue';
import type {AiTaskContext,AiTask,AiTaskPage,AiFailurePage} from '../types/ai-tasks';
import {aiTasksApi} from '../api/ai-tasks';
import {useReadScope} from '../composables/useReadScope';
import PageHeader from '../components/PageHeader.vue';
import ReadOnlyFacts from '../components/ReadOnlyFacts.vue';
import MaterialPreview from '../components/MaterialPreview.vue';
import OverflowActionMenu from '../components/OverflowActionMenu.vue';
import {nativeWorkspaceHref} from './native-workspace';
const props=defineProps<{context:AiTaskContext}>(),reads=useReadScope(props.context),api=aiTasksApi(props.context),saved=props.context.memory.aiTasks;
const filters=reactive({q:saved?.q||'',status:saved?.status||''}),cursors=ref(saved?.cursors||['']),index=ref(saved?.index||0),page=ref<AiTaskPage|null>(null),task=ref<AiTask|null>(null),drawer=ref(false),failures=ref<AiFailurePage|null>(null),failureCursors=ref(['0']),failureIndex=ref(0);
const statuses:Record<string,string>={QUEUED:'排队中',WAITING_RESOURCE:'等待资源',RUNNING:'运行中',CANCEL_REQUESTED:'正在取消',AWAITING_CONFIRMATION:'等待确认',PARTIAL_SUCCESS:'部分成功',SUCCEEDED:'已完成',CANCELLED:'已取消',FAILED:'失败',BLOCKED_BY_ENVIRONMENT:'环境不可用',BLOCKED_BY_HARDWARE:'硬件不可用'};
const statusTone=(value?:string):'success'|'warning'|'danger'|'info'=>({
  SUCCEEDED:'success',FAILED:'danger',BLOCKED_BY_ENVIRONMENT:'danger',BLOCKED_BY_HARDWARE:'danger',
  QUEUED:'warning',WAITING_RESOURCE:'warning',CANCEL_REQUESTED:'warning',AWAITING_CONFIRMATION:'warning',PARTIAL_SUCCESS:'warning',
}[String(value||'').toUpperCase()] as 'success'|'warning'|'danger'|'info'|undefined)||'info';
const display=(value:unknown)=>value===null||value===undefined?'未知':String(value);
// One shared builder for every Embedded -> SPA handoff. The return target keeps
// the original Legacy context (including the task-page marker) for the formal
// workspace's safe same-origin return validation.
const handoff=(path:string,options:{query?:Record<string,string|undefined>;returnQuery?:Record<string,string|undefined>}={})=>nativeWorkspaceHref(
  props.context.projectId,path,'自动标注及清洗',{...options,returnQuery:{vue_ai_tasks:'1'}});
const nativeTasksHref=handoff('ai/tasks'),nativeCreateHref=handoff('ai/create'),nativeCleaningHref=handoff('ai/cleaning');
function nativeReviewHref(id:string){return handoff(`ai/tasks/${encodeURIComponent(id)}/review`)}
function nativeTaskHref(id:string){return handoff('ai/tasks',{query:{task:id}})}
function remember(){props.context.memory.aiTasks={...filters,cursors:[...cursors.value],index:index.value}}
function close(){reads.cancel('detail');reads.cancel('failures');drawer.value=false;task.value=null;failures.value=null;failureIndex.value=0;failureCursors.value=['0']}
function load(){remember();close();return reads.run('tasks',signal=>api.list(filters.q,filters.status,cursors.value[index.value]||'',signal),value=>{page.value=value})}
function search(){cursors.value=[''];index.value=0;void load()}
function next(){if(!page.value?.next_cursor)return;cursors.value=cursors.value.slice(0,index.value+1);cursors.value.push(page.value.next_cursor);index.value++;void load()}
function detail(row:AiTask){close();drawer.value=true;void reads.run('detail',signal=>api.detail(row.id,signal),value=>{task.value=value})}
function loadFailures(){if(!task.value)return;const id=task.value.id;void reads.run('failures',signal=>api.failures(id,failureCursors.value[failureIndex.value]||'0',signal),value=>{failures.value=value})}
function nextFailure(){if(!failures.value?.next_cursor)return;failureCursors.value=failureCursors.value.slice(0,failureIndex.value+1);failureCursors.value.push(failures.value.next_cursor);failureIndex.value++;loadFailures()}
function legacy(action:'create'|'detail',id?:string){remember();close();props.context.legacyAi(action,id)}
function legacyReview(id:string){remember();close();props.context.openAiReview(id)}
onMounted(()=>void load());
</script>
<template>
<section class="catalog-preview ai-tasks" aria-label="AI标注任务中心">
  <PageHeader title="AI 标注任务" eyebrow="智能标注 / 项目任务" description="查看任务状态与失败图片；新建、重试和完整导出在正式任务工作区完成。" badge="只读" @back="context.returnToManagement"/>
  <nav class="preview-actions ai-entry" aria-label="任务操作">
    <el-button tag="a" type="primary" :href="nativeCreateHref">新建任务</el-button>
    <el-button tag="a" class="workspace-action-secondary" :href="nativeTasksHref">任务工作区</el-button>
    <el-button tag="a" class="workspace-action-tertiary" :href="nativeCleaningHref">清洗任务</el-button>
    <OverflowActionMenu label="更多任务入口">
      <el-dropdown-item @click="legacy('create')">旧版创建入口</el-dropdown-item>
    </OverflowActionMenu>
  </nav>
  <form class="filters" @submit.prevent="search">
    <el-input v-model="filters.q" maxlength="120" aria-label="搜索AI标注任务" placeholder="任务 ID、名称或模型名称"/>
    <el-select v-model="filters.status" aria-label="AI任务状态">
      <el-option label="全部状态" value=""/>
      <el-option v-for="(label,value) in statuses" :key="value" :label="label" :value="value"/>
    </el-select>
    <el-button native-type="submit" type="primary" :disabled="reads.busy.tasks">查询任务</el-button>
    <el-button class="workspace-action-ghost" :disabled="reads.busy.tasks" @click="load">刷新</el-button>
  </form>
  <el-alert v-if="reads.errors.tasks" :title="reads.errors.tasks" type="error" :closable="false"/>
  <p v-if="reads.errors.tasks&&page" class="ai-note">下方为上次读取的结果，请重试刷新。</p>
  <el-alert v-if="page?.indexing" :title="`历史搜索索引准备中：已索引 ${display(page.indexed)}，待处理 ${display(page.remaining)}；请稍后刷新。当前空列表不是零条匹配。`" type="info" :closable="false"/>
  <p v-if="page?.statistics_indexing" class="ai-note">部分历史统计正在准备；缺失事实显示未知。</p>
  <el-skeleton v-if="!page&&reads.busy.tasks" :rows="8" animated/>
  <el-table v-if="page&&!page.indexing" :data="page.items" row-key="id" empty-text="当前条件下没有任务">
    <el-table-column label="任务 / 模型" min-width="220">
      <template #default="{row}">
        <strong class="ai-ellipsis" :title="row.name||row.id">{{ row.name||row.id }}</strong>
        <small class="ai-secondary ai-ellipsis" :title="row.id">{{ row.id }}</small>
        <small class="ai-secondary ai-ellipsis" :title="row.model_config_name||row.model_provider">{{ row.model_config_name||'模型名称未提供' }} · {{ row.model_provider||'提供方未提供' }}</small>
      </template>
    </el-table-column>
    <el-table-column label="状态" min-width="140">
      <template #default="{row}">
        <el-tag effect="plain" :type="statusTone(row.status)">{{ statuses[row.status]||row.status }}</el-tag>
        <small class="ai-secondary">{{ row.phase||'阶段未提供' }}</small>
      </template>
    </el-table-column>
    <el-table-column label="生成 / 失败" min-width="170">
      <template #default="{row}">
        <span>已处理 {{ display(row.completed_count) }} / {{ display(row.total_count) }}</span>
        <small class="ai-secondary">失败 {{ display(row.counts.failed) }} · 待处理 {{ display(row.remaining_count) }}</small>
        <small class="ai-secondary">正式 GT 提交 {{ display(row.counts.gt_committed) }}</small>
      </template>
    </el-table-column>
    <el-table-column prop="created_at" label="创建时间" min-width="170"/>
    <el-table-column label="操作" width="196" fixed="right">
      <template #default="{row}">
        <div class="ai-row-actions">
          <el-button link type="primary" @click="detail(row)">查看详情</el-button>
          <el-button v-if="row.status==='AWAITING_CONFIRMATION'" tag="a" link type="primary" :href="nativeReviewHref(row.id)">进入审核</el-button>
          <OverflowActionMenu :label="`更多操作：${row.name||row.id}`">
            <el-dropdown-item><a tabindex="-1" :href="nativeTaskHref(row.id)">在正式工作区打开</a></el-dropdown-item>
            <el-dropdown-item v-if="row.status==='AWAITING_CONFIRMATION'" @click="legacyReview(row.id)">旧版审核</el-dropdown-item>
            <el-dropdown-item @click="legacy('detail',row.id)">旧版管理</el-dropdown-item>
          </OverflowActionMenu>
        </div>
      </template>
    </el-table-column>
  </el-table>
  <footer v-if="page&&!page.indexing" class="preview-pagination">
    <span>第 {{ index+1 }} 页 · 本页 {{ page.items.length }} 条 · 总数未提供</span>
    <div class="preview-actions">
      <el-button :disabled="!index||reads.busy.tasks" @click="index--;load()">上一页</el-button>
      <el-button :disabled="!page.next_cursor||reads.busy.tasks" @click="next">下一页</el-button>
    </div>
  </footer>
  <el-drawer :model-value="drawer" title="AI 标注任务详情" size="min(920px,100vw)" :append-to-body="false" :lock-scroll="false" :before-close="close">
    <el-skeleton v-if="reads.busy.detail" :rows="8" animated/>
    <el-alert v-else-if="reads.errors.detail" :title="reads.errors.detail" type="error" :closable="false"/>
    <template v-else-if="task">
      <h2>{{ task.name||task.id }}</h2>
      <ReadOnlyFacts :fields="[['任务 ID',task.id],['状态',statuses[task.status]||task.status],['持久状态',task.persisted_status],['阶段',task.phase],['模型',task.model_config_name],['模型提供方',task.model_provider],['总图片数',display(task.total_count)],['已处理',display(task.completed_count)],['待处理',display(task.remaining_count)],['失败',display(task.counts.failed)],['候选成功',display(task.counts.success)],['合法零框',display(task.counts.empty)],['人工接受',display(task.counts.accepted)],['正式 GT 提交',display(task.counts.gt_committed)],['Worker',task.worker_id],['等待原因',task.resource_wait_reason],['错误',task.error]]"/>
      <h3>逐图失败记录</h3>
      <el-button :disabled="reads.busy.failures" @click="loadFailures">读取失败图片</el-button>
      <el-alert v-if="reads.errors.failures" :title="reads.errors.failures" type="error" :closable="false"/>
      <el-skeleton v-if="reads.busy.failures" :rows="4" animated/>
      <template v-if="failures">
        <el-alert v-if="failures.task_error" :title="failures.task_error.message||'任务未生成逐图记录，不能据此认定无失败'" type="warning" :closable="false"/>
        <p class="ai-note">当前失败候选 {{ failures.total }} 张</p>
        <div class="failure-grid">
          <article v-for="row in failures.items" :key="row.image_id">
            <MaterialPreview :image="{...row,id:row.image_id}" :project-id="context.projectId" :show-boxes="false"/>
            <h4>{{ row.filename }}</h4>
            <p>{{ row.error_code||'错误码未提供' }} · HTTP {{ display(row.http_status) }}</p>
            <p>{{ row.error||'原因未提供' }}</p>
            <p>{{ row.retry_suggestion||'请到任务工作区检查配置并重试' }}</p>
          </article>
        </div>
        <div class="preview-actions">
          <el-button :disabled="!failureIndex||reads.busy.failures" @click="failureIndex--;loadFailures()">上一页失败图</el-button>
          <span>第 {{ failureIndex+1 }} 页</span>
          <el-button :disabled="!failures.next_cursor||reads.busy.failures" @click="nextFailure">下一页失败图</el-button>
        </div>
      </template>
    </template>
    <template #footer>
      <el-button @click="close">返回任务列表</el-button>
      <el-button v-if="task" @click="legacy('detail',task.id)">旧版工作台</el-button>
      <el-button v-if="task" tag="a" class="workspace-action-tertiary" :href="nativeTaskHref(task.id)">在任务工作区打开</el-button>
      <el-button v-if="task?.status==='AWAITING_CONFIRMATION'" tag="a" type="primary" :href="nativeReviewHref(task.id)">进入审核</el-button>
    </template>
  </el-drawer>
</section>
</template>
<style scoped>
.filters{display:flex;flex-wrap:wrap;gap:var(--ui-space-3);margin:var(--ui-space-4) 0}.filters>.el-input{flex:1;min-width:180px}.filters>.el-select{width:190px}
.ai-entry{flex-wrap:wrap;gap:var(--ui-space-2)}
.ai-entry :deep(.el-button){margin:0}
.ai-secondary{display:block;color:var(--workspace-muted);font-size:12px;margin-top:4px;overflow-wrap:anywhere}
.ai-ellipsis{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ai-note{font-size:13px;color:var(--workspace-muted)}
.ai-row-actions{display:flex;align-items:center;gap:var(--ui-space-2);white-space:nowrap}
.ai-row-actions :deep(.el-button){margin:0}
.ai-tasks :deep(.el-table__row){cursor:pointer}
.failure-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:var(--ui-space-3);margin:var(--ui-space-4) 0}
.failure-grid article{border:1px solid var(--workspace-line);border-radius:var(--ui-radius-control);padding:var(--ui-space-3);overflow-wrap:anywhere;min-width:0}
.failure-grid h4{margin:var(--ui-space-2) 0 4px;font-size:14px;overflow-wrap:anywhere}
.failure-grid p{font-size:13px;color:var(--workspace-muted);margin:4px 0}
</style>
