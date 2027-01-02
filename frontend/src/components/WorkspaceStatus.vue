<script lang="ts">
export type StatusTone = 'success' | 'ready' | 'running' | 'pending' | 'warning' | 'failed' | 'disabled' | 'unknown';
</script>

<script setup lang="ts">
import {Check, CircleClose, Clock, Minus, QuestionFilled, Warning} from '@element-plus/icons-vue';

const icons = {success: Check, running: Clock, warning: Warning, failed: CircleClose, disabled: Minus, unknown: QuestionFilled};
defineProps<{tone: StatusTone; label: string}>();
</script>

<template>
  <span class="workspace-status" :data-tone="tone">
    <el-icon v-if="tone !== 'ready' && tone !== 'pending'" aria-hidden="true">
      <component :is="icons[tone]"/>
    </el-icon>
    <span v-else class="workspace-status-dot" aria-hidden="true"/>
    <span>{{ label }}</span>
  </span>
</template>
