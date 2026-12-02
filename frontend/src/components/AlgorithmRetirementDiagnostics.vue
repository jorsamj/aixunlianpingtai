<script setup lang="ts">
import {computed, onBeforeUnmount, onMounted, ref, watch} from 'vue';
import {browseError} from '../api/model-browse';
import {request} from '../app/http';
import {useReadScope} from '../composables/useReadScope';

const props = defineProps<{projectId:string; algorithmId:string; currentVersionId?:string; versionId?:string}>();
const emit = defineEmits<{close:[]}>();
const controller = new AbortController();
onBeforeUnmount(() => controller.abort());
const reads = useReadScope(controller);
const ids = [props.projectId, props.algorithmId].map(encodeURIComponent);
const base = '/api/v12/projects/' + ids[0] + '/algorithms/' + ids[1] + '/version-retirement';
type Identity = {project_id:string; algorithm_id:string};
type Blocker = {code:string; message:string; detail?:string};
type UnknownObjectEvidence = {
  legacy_publication_candidates?:number;
  aliased_catalog_candidates?:number;
  aliased_publication_candidates?:number;
};
type Preflight = {identity:Identity; execution_enabled:false; retirement_version_id:string;
  persisted_current_version_id:string; authoritative_previous_version_id:string;
  artifact_count:number; cache_reference_state:string; preflight_passed:boolean;
  cache_references?: {kind?:string; count?:number}[];
  active_references:{kind:string; id:string; reason?:string}[];
  shared_object_evidence:unknown[]; exclusive_object_evidence:unknown[];
  unknown_object_evidence:UnknownObjectEvidence[];
  blockers:Blocker[]; warnings:Blocker[];
};
type Diagnosis = Identity & {execution_enabled:false; operation:null|{operation_id:string; stage:string; gate_state:string;
  retirement_version_id:string; target_version_id:string; local_cas_conflict:boolean; algorithm_revision:number;
  cleanup_progress?: {total:number; deleted:number; retained:number; authorized_pending:number; pending:number};
  cleanup_blocker?: Blocker;
  expected_algorithm_revision:number; current_version_id:string; expected_current_version_id:string}};
const plan = ref<Preflight>();
const diagnosis = ref<Diagnosis>();
const action = ref<'rollback'|'delete_version'>('delete_version');
const objectCandidateLabels = new Map<keyof UnknownObjectEvidence, string>([
  ['legacy_publication_candidates', '有历史发布引用候选的制品'],
  ['aliased_catalog_candidates', '有同址 OSS 制品引用候选的制品'],
  ['aliased_publication_candidates', '有同址 OSS 历史发布引用候选的制品'],
]);
const cacheReferenceLabels = new Map<string, string>([
  ['CROSS_PROJECT_ARTIFACT', '跨项目制品引用'],
  ['DOWNLOAD_LOCK_PRESENT', '已发现下载锁'],
  ['FROZEN_TRAINING_CACHE', '本项目冻结训练缓存引用'],
  ['VERSION_WEIGHT_CACHE', '本项目其他版本 Weight 缓存引用'],
  ['CROSS_PROJECT_WEIGHT_CACHE', '跨项目 Weight 缓存引用'],
  ['HISTORICAL_FROZEN_TRAINING_CACHE', '本项目历史训练缓存引用'],
  ['CROSS_PROJECT_FROZEN_TRAINING_CACHE', '跨项目冻结训练缓存引用'],
  ['WEIGHT_DOWNLOAD_AUTHORIZED', '有效 Weight 下载授权'],
  ['WEIGHT_DOWNLOAD_UNRESOLVED', '待核对 Weight 下载授权'],
]);
const objectCandidates = computed(() => [...objectCandidateLabels].flatMap(([field, label]) => {
  const count = plan.value?.unknown_object_evidence.filter(item => (item[field] ?? 0) > 0).length;
  return count ? [{label, count}] : [];
}));
const cacheReferences = computed(() => (plan.value?.cache_references ?? []).flatMap(({kind, count}) => {
  const label = kind ? cacheReferenceLabels.get(kind) : undefined;
  return label && typeof count === 'number' && Number.isSafeInteger(count) && count > 0
    ? [{label, count}]
    : [];
}));
const stages:Record<string,string> = {
  REQUESTED:'已请求', PREFLIGHTED:'预检已记录', PREPARED:'已建立退役保护', REMOTE_SEND_AUTHORIZED:'已记录远端发送授权',
  REMOTE_RETIRE_UNKNOWN:'远端结果未知', REMOTE_RETIRED:'远端已退役',
  LOCAL_SWITCH_PENDING:'等待本地版本核对', LOCAL_SWITCHED:'本地版本已切换',
  REMOTE_RETIRED_LOCAL_CONFLICT:'远端已退役，本地版本冲突', ASSET_CLEANUP_PENDING:'等待资产清理',
  MANUAL_INTERVENTION_REQUIRED:'需要人工诊断', COMPLETED:'完成', CLEANED:'清理完成',
  CANCELLED:'已取消', BLOCKED:'已阻断', FAILED_RETRYABLE:'失败，待恢复',
};
function check(identity:Identity, enabled:boolean) {
  if (enabled !== false || identity.project_id !== props.projectId || identity.algorithm_id !== props.algorithmId)
    throw new Error('退役诊断回执身份不一致');
}
function refreshStatus() {
  const id = diagnosis.value?.operation?.operation_id;
  const query = '?' + new URLSearchParams(id ? {operation_id:id} : {include_latest:'true'});
  return reads.run('status', signal => request<Diagnosis>(base + '/status' + query, {signal}), value => {
    check(value, value.execution_enabled);
    diagnosis.value = value;
  });
}
function refreshPlan() {
  const version = props.versionId;
  if (!version) return;
  plan.value = undefined;
  const params = new URLSearchParams({mode:'confirmed', action:action.value, expected_current_version_id:props.currentVersionId||''});
  params.set(action.value === 'rollback' ? 'target_version_id' : 'retirement_version_id', version);
  return reads.run('plan', signal => request<Preflight>(base + '/preflight?' + params, {signal}), value => {
    check(value.identity, value.execution_enabled);
    plan.value = value;
  });
}
watch(action, () => { void refreshPlan(); });
onMounted(() => { void refreshPlan(); void refreshStatus(); });
</script>

<template>
  <el-dialog :model-value="true" :title="versionId ? '外部版本退役预检' : '外部退役诊断'"
    width="min(720px,94vw)" @close="emit('close')">
    <p>正式退役执行已禁用（HTTP 409）。</p>
    <section v-if="versionId" aria-label="退役预检">
      <p>所选版本 {{ versionId }}</p>
      <el-radio-group v-model="action" aria-label="预检操作">
        <el-radio-button value="delete_version">历史版本删除</el-radio-button>
        <el-radio-button v-if="currentVersionId" value="rollback">相邻版本回退</el-radio-button>
      </el-radio-group>
      <el-button :loading="reads.busy.plan" @click="refreshPlan">刷新预检</el-button>
      <p v-if="reads.errors.plan" role="alert">{{ browseError(new Error(reads.errors.plan)) }}</p>
      <template v-if="plan">
        <p>当前版本 {{ plan.persisted_current_version_id || '未知' }} · 相邻存续版本 {{ plan.authoritative_previous_version_id || '未知' }}</p>
        <p>待退役 {{ plan.retirement_version_id || '待确定' }} · 已查制品 {{ plan.artifact_count }}</p>
        <p>对象引用 · 共享 {{ plan.shared_object_evidence.length }} · 独占 {{ plan.exclusive_object_evidence.length }} · 未知 {{ plan.unknown_object_evidence.length }}</p>
        <p v-for="item in objectCandidates" :key="item.label">{{ item.label }} {{ item.count }}</p>
        <p>下载缓存引用 {{ ({UNKNOWN:'未知',NONE:'无',REFERENCED:'有引用'})[plan.cache_reference_state] || '未知' }}</p>
        <ul v-if="cacheReferences.length">
          <li v-for="item in cacheReferences" :key="item.label">{{ item.label }} {{ item.count }}</li>
        </ul>
        <p v-if="plan.preflight_passed">预检已通过</p>
        <ul v-if="plan.blockers.length || plan.warnings.length">
          <li v-for="item in [...plan.blockers, ...plan.warnings]" :key="item.code">{{ item.message }} <small>{{ item.code }}</small></li>
        </ul>
        <ul v-if="plan.active_references.length">
          <li v-for="item in plan.active_references" :key="item.kind + item.id">{{ item.reason || item.kind }} · {{ item.id }}</li>
        </ul>
      </template>
    </section>
    <section aria-label="退役操作">
      <h3>退役操作</h3>
      <p v-if="reads.errors.status" role="alert">{{ browseError(new Error(reads.errors.status)) }}</p>
      <template v-else-if="diagnosis?.operation">
        <p>{{ diagnosis.operation.operation_id }} · {{ stages[diagnosis.operation.stage] || diagnosis.operation.stage }}</p>
        <p>退役版本 {{ diagnosis.operation.retirement_version_id }} · 目标版本 {{ diagnosis.operation.target_version_id || '无需切换' }}</p>
        <p v-if="diagnosis.operation.cleanup_progress">
          清理清单 {{ diagnosis.operation.cleanup_progress.total }} · 已删除 {{ diagnosis.operation.cleanup_progress.deleted }}
          · 已保留 {{ diagnosis.operation.cleanup_progress.retained }} · 等待删除读回 {{ diagnosis.operation.cleanup_progress.authorized_pending }}
          · 待处理 {{ diagnosis.operation.cleanup_progress.pending }}
        </p>
        <p v-if="diagnosis.operation.cleanup_blocker" role="status">
          {{ diagnosis.operation.cleanup_blocker.message }} <small>{{ diagnosis.operation.cleanup_blocker.code }}</small>
        </p>
        <p v-if="diagnosis.operation.local_cas_conflict" role="status">
          本地版本冲突。预期 {{ diagnosis.operation.expected_current_version_id }} @ {{ diagnosis.operation.expected_algorithm_revision }}，
          实际 {{ diagnosis.operation.current_version_id }} @ {{ diagnosis.operation.algorithm_revision }}。
        </p>
      </template>
      <p v-else-if="diagnosis">无待处理退役操作</p>
      <el-button :loading="reads.busy.status" @click="refreshStatus">查询退役状态</el-button>
    </section>
  </el-dialog>
</template>
