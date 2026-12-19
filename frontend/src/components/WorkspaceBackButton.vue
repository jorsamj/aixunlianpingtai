<script setup lang="ts">
import {ArrowLeft} from '@element-plus/icons-vue';
defineProps<{label:string;secondary?:boolean}>();
defineEmits<{click:[]}>();
</script>
<template>
 <button type="button" class="workspace-back-button" :class="{secondary}" :aria-label="label" :title="label" @click="$emit('click')">
  <el-icon aria-hidden="true"><ArrowLeft/></el-icon><span>{{label}}</span>
 </button>
</template>
<style scoped>
.workspace-back-button{
 display:inline-flex;align-items:center;gap:6px;min-height:34px;padding:0 12px;
 border:1px solid var(--ui-border);border-radius:var(--ui-radius-control);
 background:var(--workspace-surface);color:var(--ui-primary-strong);font:inherit;font-size:13px;font-weight:650;
 cursor:pointer;white-space:nowrap;transition:background-color var(--ui-motion-fast) var(--ui-ease),border-color var(--ui-motion-fast) var(--ui-ease);
}
.workspace-back-button:hover{background:var(--ui-primary-soft);border-color:var(--ui-primary-light-6)}
.workspace-back-button:focus-visible{outline:2px solid var(--ui-focus);outline-offset:2px}
.workspace-back-button.secondary{color:var(--workspace-muted);font-weight:600}
.workspace-back-button :deep(.el-icon){font-size:14px}
</style>
