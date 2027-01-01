<script setup lang="ts">
import ReadOnlyFacts from '../components/ReadOnlyFacts.vue';

const props = defineProps<{
 open: boolean;
 busy: boolean;
 groups: {title:string;fields:[string,unknown][]}[];
 preview: unknown;
 error: string;
}>();
const emit = defineEmits<{dismiss: []; confirm: []; closed: []}>();

function dismiss() {
 if (!props.busy) emit('dismiss');
}
function onOpenChange(value: boolean) {
 if (!value) dismiss();
}
</script>

<template>
 <el-dialog align-center append-to-body :model-value="open" title="确认本次训练" width="min(720px, 94vw)"
  :close-on-click-modal="false" :close-on-press-escape="!busy" :show-close="!busy"
  @update:model-value="onOpenChange" @closed="emit('closed')">
  <div class="training-confirm-content">
   <el-alert v-if="error" :title="error" type="error" :closable="false"/>
   <section v-for="group in groups" :key="group.title" class="training-confirm-group" :aria-label="group.title">
    <h3>{{group.title}}</h3>
    <ReadOnlyFacts compact two-column :truncate="['素材冻结引用']" :fields="group.fields"/>
   </section>
   <p class="training-confirm-note">实际运行设备、Worker 分配及数据划分以任务核验结果为准。</p>
   <details class="training-confirm-evidence">
    <summary>查看本次核验证据</summary>
    <pre tabindex="0" aria-label="本次核验证据">{{ JSON.stringify(preview, null, 2) }}</pre>
   </details>
  </div>
  <template #footer>
   <el-button :disabled="busy" @click="dismiss">返回修改</el-button>
   <el-button type="primary" :disabled="busy" :loading="busy" :aria-busy="busy" @click="emit('confirm')">确认核验并创建</el-button>
  </template>
 </el-dialog>
</template>

<style scoped>
.training-confirm-content { max-block-size:min(60vh,30rem);overflow:auto;padding-inline-end:4px; }
.training-confirm-group + .training-confirm-group { margin-top:10px;padding-top:8px;border-top:1px solid var(--el-border-color-lighter); }
.training-confirm-group h3 { margin:0 0 2px;font-size:12.5px;font-weight:650;color:var(--ui-text-secondary); }
.training-confirm-note { margin:8px 0 0;font-size:12px;line-height:1.5;color:var(--workspace-muted); }
.training-confirm-evidence summary { color:var(--workspace-muted); }
.training-confirm-evidence pre { max-block-size:min(32vh,16rem);overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px; }
.training-confirm-evidence :focus-visible { outline:2px solid var(--el-color-primary);outline-offset:3px; }
</style>
