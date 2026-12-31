<script setup lang="ts">
import {Loading} from '@element-plus/icons-vue';
import {formatBuildIdentity} from '../app/build-identity';
import type {AsyncLoadFailure} from '../app/async-load';

const props = withDefaults(defineProps<{
  phase: 'loading' | 'error';
  label: string;
  failure?: AsyncLoadFailure | null;
  retrying?: boolean;
}>(), {failure: null, retrying: false});
const emit = defineEmits<{retry: []; refresh: []}>();
</script>

<template>
  <div v-if="props.phase === 'loading'" class="async-load-feedback is-loading" role="status" aria-live="polite" :aria-label="`正在加载${props.label}`" :data-async-load="props.label">
    <el-icon class="async-load-icon is-spinning" aria-hidden="true"><Loading /></el-icon>
    <div class="async-load-copy">
      <strong>正在加载{{ props.label }}…</strong>
      <p>正在读取前端资源，请稍候。</p>
    </div>
  </div>
  <div v-else class="async-load-feedback is-error" role="alert" aria-live="assertive" :aria-label="`无法加载${props.label}`" :data-async-load="props.label" :data-async-error="props.failure?.kind || 'component'" :data-attempts="props.failure?.attempts ?? 0" :data-identity-changed="props.failure?.identityChanged ? 'true' : 'false'" :data-missing-asset="props.failure?.missingFromCurrentBuild ? 'true' : 'false'">
    <div class="async-load-copy">
      <strong>无法加载{{ props.label }}</strong>
      <p>{{ props.failure?.message || `前端资源加载失败：无法读取${props.label}所需前端资源。请重试或刷新页面。` }}</p>
      <dl v-if="props.failure?.currentIdentity" class="async-load-identity">
        <div><dt>当前页面构建</dt><dd>{{ formatBuildIdentity(props.failure.pageIdentity) }}</dd></div>
        <div><dt>当前服务前端构建</dt><dd>{{ formatBuildIdentity(props.failure.currentIdentity) }}</dd></div>
      </dl>
      <code v-if="props.failure?.detail" class="async-load-detail">{{ props.failure.detail }}</code>
      <div class="async-load-actions">
        <el-button v-if="props.failure?.retryable !== false" type="primary" :loading="props.retrying" @click="emit('retry')">重试加载</el-button>
        <el-button @click="emit('refresh')">刷新页面</el-button>
      </div>
      <p v-if="props.failure?.retryExhausted" class="async-load-limit" role="status">已达到重试上限，请刷新页面后重试。</p>
    </div>
  </div>
</template>

<style scoped>
.async-load-feedback{display:flex;align-items:flex-start;gap:12px;min-width:0;padding:20px;border:1px solid var(--ui-border-soft,var(--el-border-color-light));border-radius:var(--ui-radius-panel,10px);background:var(--ui-surface,var(--el-bg-color));color:var(--ui-text,var(--el-text-color-primary));line-height:1.6}
.async-load-feedback.is-error{border-color:var(--el-color-danger-light-5,var(--ui-border));background:var(--el-color-danger-light-9,var(--ui-surface-muted))}
.async-load-icon{flex:0 0 auto;margin-top:3px;font-size:18px;color:var(--ui-primary-strong,var(--el-color-primary))}
.async-load-icon.is-spinning{animation:async-load-spin 1.1s linear infinite}
@keyframes async-load-spin{to{transform:rotate(360deg)}}
.async-load-copy{display:grid;gap:6px;min-width:0;flex:1 1 auto}
.async-load-copy strong{font-size:14px;font-weight:600}
.async-load-copy p{margin:0;color:var(--ui-text-secondary,var(--el-text-color-secondary));font-size:13px;overflow-wrap:anywhere}
.async-load-identity{margin:2px 0 0;display:grid;gap:4px;font-size:12px}
.async-load-identity>div{display:grid;grid-template-columns:120px minmax(0,1fr);gap:8px}
.async-load-identity dt{color:var(--ui-text-secondary,var(--el-text-color-secondary))}
.async-load-identity dd{margin:0;font-family:var(--ui-font-code,ui-monospace,monospace);overflow-wrap:anywhere}
.async-load-detail{display:block;padding:6px 8px;border-radius:6px;background:var(--ui-surface-muted,var(--el-fill-color-light));color:var(--ui-text-secondary,var(--el-text-color-secondary));font-family:var(--ui-font-code,ui-monospace,monospace);font-size:11px;line-height:1.5;overflow-wrap:anywhere}
.async-load-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:4px}
.async-load-actions .el-button+.el-button{margin-left:0}
.async-load-limit{color:var(--el-color-warning-dark-2,var(--ui-text-secondary))}
@media (max-width:600px){.async-load-feedback{padding:14px}.async-load-identity>div{grid-template-columns:1fr;gap:1px}}
</style>
