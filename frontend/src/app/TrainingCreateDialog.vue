<script setup lang="ts">
import {ref} from 'vue';
import {ElMessage} from 'element-plus';
import TrainingCreate from './TrainingCreate.vue';

defineProps<{visible:boolean;algorithm:string}>();
const emit=defineEmits<{close:[];algorithm:[id:string];created:[id:string];viewTask:[id:string]}>();
const create=ref<InstanceType<typeof TrainingCreate>|null>(null);
function beforeClose(done:()=>void){
 if(create.value?.isCloseBlocked?.()){
  ElMessage.warning('训练正在核验或提交，请等待当前操作完成后再关闭。');
  return;
 }
 done();
}
</script>

<template>
 <el-dialog :model-value="visible" append-to-body destroy-on-close class="training-workflow-dialog training-create-dialog"
   title="创建训练任务" width="min(1280px, calc(100vw - 24px))" align-center :close-on-click-modal="false"
   :before-close="beforeClose" @close="emit('close')">
  <TrainingCreate ref="create" v-if="visible" :key="algorithm" embedded :algorithm="algorithm"
    @cancel="emit('close')" @algorithm="emit('algorithm',$event)" @created="emit('created',$event)"
    @view-task="emit('viewTask',$event)"/>
 </el-dialog>
</template>

<style>
.el-dialog.training-create-dialog{display:flex;flex-direction:column;max-height:calc(100dvh - 24px);margin:auto;padding:0;overflow:hidden}
.el-dialog.training-create-dialog>.el-dialog__header{flex-shrink:0;padding:16px 48px 14px 20px;margin:0;border-bottom:1px solid var(--el-border-color-lighter)}
.el-dialog.training-create-dialog>.el-dialog__body{display:flex;flex:1;min-height:0;overflow:hidden;padding:16px 20px}
@media(max-width:600px){
 .el-dialog.training-create-dialog>.el-dialog__body{flex-direction:column;padding:0}
}
</style>
