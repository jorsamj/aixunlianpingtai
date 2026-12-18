<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,watch} from 'vue';
import {Check,CircleClose,Clock,Refresh,Warning} from '@element-plus/icons-vue';
import {useChanglianSync,syncPhaseLabel,syncSafe,syncStatusLabel,syncStatusTone} from './changlian-sync';

const props=defineProps<{modelValue:boolean;projectId:string;actorKey:string}>();
const emit=defineEmits<{'update:modelValue':[value:boolean];synced:[]}>();
const sync=useChanglianSync(props.projectId,props.actorKey);
const op=computed(()=>sync.operation.value);
const status=computed(()=>(op.value?.status||'').toLowerCase());
const active=computed(()=>sync.isOngoing.value);
const completed=computed(()=>['success','partial','partial_success','failed'].includes(status.value));
const outcomeIcon=computed(()=>['success'].includes(status.value)?Check:['failed'].includes(status.value)?CircleClose:['partial','partial_success'].includes(status.value)?Warning:Clock);
const phase=computed(()=>syncPhaseLabel(op.value?.current_phase));
const processed=computed(()=>Number.isFinite(Number(op.value?.processed_products))?Number(op.value?.processed_products):null);
const total=computed(()=>{
  const value=op.value?.total_products;
  return typeof value==='number'&&Number.isFinite(value)&&value>=0?value:null;
});
const realProductPercent=computed(()=>{
  if(!op.value||!['fetch_analyses','fetch_analysis_index'].includes(op.value.current_phase))return null;
  if(total.value===null||!total.value||processed.value===null)return null;
  return Math.max(0,Math.min(100,Math.round(processed.value/total.value*100)));
});
const showBar=computed(()=>sync.minimized.value&&(active.value||!!op.value||sync.pending.value!==null));
const errorText=computed(()=>op.value?.error?syncSafe(op.value.error):sync.readError.value||sync.actionError.value);
let lastStatus=status.value;
watch(status,()=>{
  const previous=lastStatus;lastStatus=status.value;
  if(['queued','running'].includes(previous)&&['success','partial','partial_success'].includes(status.value))emit('synced');
});
function onVisibility(value:boolean){
  if(!value)sync.closeDialogForOngoing();
  emit('update:modelValue',value);
}
function beforeClose(done:()=>void){sync.closeDialogForOngoing();done()}
function minimize(){sync.minimize();emit('update:modelValue',false)}
function restore(){sync.restore();emit('update:modelValue',true);void sync.readOperation()}
async function begin(){
  if(!window.confirm('从新畅联同步当前项目主数据？'))return;
  if(!(await sync.start()))void sync.readOperation();
}
watch(()=>props.modelValue,open=>{
  if(open){sync.openDialog();void sync.readOperation();void sync.loadHistory()}
});
onMounted(()=>{
  sync.resume();
  if(!props.modelValue&&(active.value||sync.pending.value!==null))sync.minimize();
  if(props.modelValue)void sync.readOperation();
});
onBeforeUnmount(()=>sync.stop());
</script>

<template>
  <el-dialog :model-value="props.modelValue" width="min(620px,calc(100vw - 32px))" align-center append-to-body
    class="changlian-sync-dialog" :close-on-click-modal="false" :before-close="beforeClose"
    @update:model-value="onVisibility">
    <template #header="{titleId}">
      <div class="sync-dialog-heading">
        <div><h2 :id="titleId" class="el-dialog__title">同步畅联云</h2><p>同步当前项目的新畅联算法数据</p></div>
        <el-button class="workspace-action-secondary" :disabled="sync.submitting.value" @click="minimize">最小化</el-button>
      </div>
    </template>
    <div class="sync-dialog-body">
      <div class="sync-hero" :class="{'is-active':active}">
        <span class="sync-orbit" aria-hidden="true">
          <el-icon :class="{'sync-spin':active}"><component :is="active?Refresh:completed?outcomeIcon:Clock"/></el-icon>
        </span>
        <div>
          <h3>{{ active ? '正在同步算法数据' : completed ? syncStatusLabel(status) : sync.pending.value!==null ? '原同步提交待核验' : '准备同步算法数据' }}</h3>
          <p v-if="active || op">{{ phase }}<template v-if="op"> · {{ syncStatusLabel(status) }}</template></p>
          <p v-else-if="sync.pending.value!==null">存在结果未知的原同步请求，请先核对原任务状态。</p>
          <p v-else>先读取当前状态，确认没有进行中的同步后再开始。</p>
        </div>
      </div>
      <div v-if="active || (op&&!completed)" class="sync-progress" aria-live="polite">
        <el-progress v-if="realProductPercent!==null" :percentage="realProductPercent" :stroke-width="8" :show-text="false"/>
        <el-progress v-else :percentage="100" :indeterminate="true" :duration="3" :stroke-width="8" :show-text="false"/>
        <p>{{ realProductPercent!==null ? '算法产品读取进度' : '阶段进行中' }}<template v-if="op"> · 已处理 {{ processed??'未提供' }} / 总数 {{ total??'待统计' }}</template></p>
      </div>
      <dl v-if="op" class="sync-facts">
        <div><dt>同步状态</dt><dd><el-tag :type="syncStatusTone(status)" effect="plain">{{ syncStatusLabel(status) }}</el-tag></dd></div>
        <div><dt>当前阶段</dt><dd>{{ phase }}</dd></div>
        <div><dt>已处理算法产品</dt><dd>{{ processed??'未提供' }} / {{ total??'待统计' }}</dd></div>
        <div><dt>成功 / 失败</dt><dd>{{ op.success_count??'未提供' }} / {{ op.error_count??'未提供' }}</dd></div>
        <div v-if="op.finished_at"><dt>完成时间</dt><dd>{{ String(op.finished_at).replace('T',' ').slice(0,19) }}</dd></div>
      </dl>
      <el-alert v-if="sync.pending.value!==null" title="原同步提交结果待核验，不会自动重新提交。" type="warning" :closable="false"/>
      <el-alert v-if="errorText" :title="errorText" type="error" :closable="false"/>
      <el-alert v-if="sync.readError.value&&sync.operation.value&&!active" :title="sync.readError.value" type="warning" :closable="false"/>
      <el-alert v-if="status==='success'" :title="`已完成同步${op?.success_count!=null?`，成功 ${op.success_count} 个算法产品`:''}。`" type="success" :closable="false"/>
      <p v-if="sync.operation.value?.counts&&Object.keys(sync.operation.value.counts).length" class="sync-counts-note">
        实际同步结果已保存在原任务回执中；刷新算法库后页面会保留当前筛选和分页。
      </p>
    </div>
    <template #footer>
      <el-button :disabled="sync.submitting.value" @click="onVisibility(false)">关闭</el-button>
      <el-button v-if="!active" :loading="sync.reading.value" class="workspace-action-secondary" @click="sync.requestStatus()">核对同步状态</el-button>
      <el-button v-if="active" class="workspace-action-secondary" :loading="sync.reading.value" @click="minimize">最小化</el-button>
      <el-button v-else type="primary" :loading="sync.submitting.value" :disabled="sync.pending.value!==null||sync.reading.value" @click="begin">{{ status==='failed'?'重新发起同步':'开始同步' }}</el-button>
    </template>
  </el-dialog>
  <button v-if="showBar" type="button" class="sync-task-bar" aria-live="polite" aria-label="畅联云同步任务，展开同步弹窗" @click="restore">
    <span class="sync-task-icon" :class="{'sync-spin':active}" aria-hidden="true"><el-icon><Refresh/></el-icon></span>
    <span class="sync-task-copy"><strong>畅联云同步</strong><small>{{ syncStatusLabel(status) }}<template v-if="op"> · {{ phase }}</template></small></span>
    <span class="sync-task-expand">展开</span>
  </button>
</template>

<style scoped>
.sync-dialog-heading{display:flex;align-items:center;justify-content:space-between;gap:16px;padding-inline-end:26px}
.sync-dialog-heading h2{margin:0}
.sync-dialog-heading p{margin:4px 0 0;color:var(--ui-text-secondary);font-size:12px}
.sync-dialog-heading :deep(.el-button){margin:0;flex:none}
.sync-dialog-body{display:grid;gap:14px;min-width:0}
.sync-hero{display:flex;align-items:center;gap:14px;padding:16px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-panel);background:var(--ui-field-bg)}
.sync-hero h3{margin:0;font-size:16px}
.sync-hero p{margin:4px 0 0;color:var(--ui-text-secondary);font-size:12.5px;line-height:1.55}
.sync-orbit{display:grid;place-items:center;flex:none;inline-size:46px;block-size:46px;border-radius:50%;background:var(--ui-primary-soft);color:var(--ui-primary-strong);font-size:22px}
.sync-orbit .el-icon{display:inline-flex}
.sync-spin{animation:sync-rotate 1.4s linear infinite}
@keyframes sync-rotate{to{transform:rotate(360deg)}}
.sync-progress{padding:12px 14px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-panel)}
.sync-progress p{margin:8px 0 0;color:var(--ui-text-secondary);font-size:12px;font-variant-numeric:tabular-nums}
.sync-facts{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px 16px;margin:0}
.sync-facts>div{min-width:0;padding:10px 12px;border:1px solid var(--ui-border-soft);border-radius:var(--ui-radius-control);background:var(--ui-surface)}
.sync-facts dt{color:var(--ui-text-secondary);font-size:12px}
.sync-facts dd{margin:4px 0 0;font-size:13px;font-weight:600;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
.sync-facts .el-tag{margin:0}
.sync-counts-note{margin:0;color:var(--ui-text-secondary);font-size:12px;line-height:1.55}
.sync-task-bar{position:fixed;inset-inline-end:20px;inset-block-end:20px;z-index:1200;display:flex;align-items:center;gap:10px;min-inline-size:min(320px,calc(100vw - 32px));max-inline-size:calc(100vw - 32px);padding:10px 12px;border:1px solid var(--ui-border);border-radius:12px;background:var(--ui-surface);color:var(--ui-text);box-shadow:var(--ui-shadow-float);font:inherit;text-align:left;cursor:pointer}
.sync-task-bar:hover{border-color:var(--ui-primary);background:var(--ui-action-neutral-hover)}
.sync-task-bar:focus-visible{outline:2px solid var(--ui-focus);outline-offset:2px}
.sync-task-icon{display:grid;place-items:center;flex:none;inline-size:32px;block-size:32px;border-radius:50%;background:var(--ui-primary-soft);color:var(--ui-primary-strong)}
.sync-task-copy{display:grid;gap:2px;min-width:0;flex:1 1 auto}
.sync-task-copy strong{font-size:13px}
.sync-task-copy small{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--ui-text-secondary);font-size:11.5px}
.sync-task-expand{flex:none;color:var(--ui-primary-strong);font-size:12px;font-weight:650}
@media (prefers-reduced-motion: reduce){.sync-spin{animation:none}}
@media(max-width:560px){.sync-facts{grid-template-columns:minmax(0,1fr)}.sync-dialog-heading{align-items:flex-start;flex-wrap:wrap}.sync-task-bar{inset-inline:16px;inset-block-end:16px;max-inline-size:none}}
</style>
