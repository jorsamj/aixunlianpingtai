<script setup lang="ts">
import type {useMaterialDelete} from '../composables/useMaterialDelete';

defineProps<{deletion:ReturnType<typeof useMaterialDelete>}>();
</script>

<template>
 <el-dialog align-center :model-value="deletion.state.dialog" title="删除素材" width="min(540px,92vw)" :close-on-click-modal="!deletion.state.busy" :show-close="!deletion.state.busy" @close="deletion.close()">
  <template v-if="deletion.state.estimate?.deletion_preview">
   <p v-if="deletion.state.mode==='project'">本次将清空项目素材库：删除素材索引及对应正式 GT；原图字节保留，本次释放空间 0。</p>
   <p v-else>本次删除 {{ deletion.state.estimate.count }} 张素材，将退休素材索引及正式 GT；原图字节保留，本次释放空间 0。</p>
   <p>正式 GT：{{ deletion.state.estimate.deletion_preview.gt_count ?? '未核验' }} 张 · 当前 Test：{{ deletion.state.estimate.deletion_preview.current_test_count ?? '未核验' }} 张</p>
   <p>历史引用：{{ deletion.state.estimate.deletion_preview.historical_reference_count ?? '未核验' }} 张 · 活动引用：{{ deletion.state.estimate.deletion_preview.active_reference_count ?? '未核验' }} 张</p>
   <p v-if="deletion.state.estimate.deletion_preview.reference_diagnostics_state==='UNAVAILABLE'">引用诊断暂不可用，数量保持未核验，不代表没有引用。</p>
  </template>
  <p v-if="deletion.state.task">任务状态：{{ deletion.statusLabel.value }} · 成功 {{ deletion.state.task.succeeded ?? 0 }} / {{ deletion.state.task.total ?? 1 }} 张</p>
  <p v-if="deletion.state.summary.seen">逐项结果：成功 {{ deletion.state.summary.succeeded }} · 失败 {{ deletion.state.summary.failed }} · 未处理 {{ deletion.state.summary.pending }} · 处理中 {{ deletion.state.summary.running }}<template v-if="deletion.state.summary.conflict"> · 证据冲突 {{ deletion.state.summary.conflict }}</template>（已读 {{ deletion.state.summary.seen }} / 应有 {{ deletion.state.summary.required }}）</p>
  <p v-if="deletion.state.notice" role="status">{{deletion.state.notice}}</p>
  <p v-if="deletion.state.error" role="alert">{{deletion.state.error}}</p>
  <template #footer>
   <el-button :disabled="deletion.state.busy" @click="deletion.close()">取消</el-button>
   <el-button v-if="deletion.terminal.value&&deletion.state.unknown" :loading="deletion.state.busy" @click="deletion.verifyResults()">核验删除结果</el-button>
   <el-button type="danger" :disabled="!deletion.state.estimate||deletion.state.busy||!!deletion.state.task||deletion.state.unknown||!!deletion.state.pendingPlanId" :loading="deletion.state.busy" @click="deletion.confirm()">{{ deletion.state.mode==='project'?'确认清空项目':'确认删除' }}</el-button>
  </template>
 </el-dialog>
</template>
