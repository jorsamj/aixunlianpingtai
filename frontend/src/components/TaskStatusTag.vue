<script setup lang="ts">
import WorkspaceStatus, {type StatusTone} from './WorkspaceStatus.vue';

// Shared task-status label and tone. Pages keep their own business wording only
// when a workflow really differs; the canonical map keeps one vocabulary across
// the overview, quality centre and training task wall.
const labels:Record<string,string>={
  ACCEPTED:'已受理',QUEUED:'排队中',WAITING_RESOURCE:'等待资源',PREPARING:'准备中',RUNNING:'运行中',
  PAUSED:'已暂停',AWAITING_CONFIRMATION:'等待确认',CANCEL_REQUESTED:'已请求取消',CANCELLED:'已取消',
  FAILED:'失败',SUCCEEDED:'已完成',PARTIAL_SUCCESS:'部分成功',
  BLOCKED_BY_ENVIRONMENT:'环境阻断',BLOCKED_BY_HARDWARE:'硬件阻断',
};
const tones:Partial<Record<string,StatusTone>>={
  SUCCEEDED:'success',PARTIAL_SUCCESS:'warning',FAILED:'failed',
  BLOCKED_BY_ENVIRONMENT:'warning',BLOCKED_BY_HARDWARE:'warning',AWAITING_CONFIRMATION:'warning',
  ACCEPTED:'pending',QUEUED:'pending',WAITING_RESOURCE:'pending',PREPARING:'pending',
  RUNNING:'running',PAUSED:'warning',CANCEL_REQUESTED:'pending',CANCELLED:'disabled',
};
defineProps<{status:string}>();
</script>

<template><WorkspaceStatus :tone="tones[status]||'unknown'" :label="labels[status]||status||'未提供'"/></template>
