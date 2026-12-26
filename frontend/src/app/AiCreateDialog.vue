<script setup lang="ts">
import {nextTick,ref,watch} from 'vue';
import AiCreateView from './AiCreate.vue';

const props=defineProps<{modelValue:boolean}>();
const emit=defineEmits<{'update:modelValue':[value:boolean]}>();

const createView=ref<{hasActiveWork?:()=>boolean}|null>(null);
const notice=ref('');
let returnFocus:HTMLElement|null=null;

watch(()=>props.modelValue,open=>{
  if(!open)return;
  notice.value='';
  returnFocus=document.activeElement instanceof HTMLElement?document.activeElement:null;
});

function close(done?:()=>void){
  if(createView.value?.hasActiveWork?.()){
    notice.value='任务正在提交或恢复原请求，请先核对该请求状态，不能直接关闭。';
    return;
  }
  notice.value='';
  done?.();
  emit('update:modelValue',false);
}
function beforeClose(done:()=>void){close(done)}
function cancel(){close()}
function closed(){
  notice.value='';
  const target=returnFocus;
  returnFocus=null;
  void nextTick(()=>{if(target?.isConnected)target.focus()});
}
</script>

<template>
  <el-dialog :model-value="props.modelValue" title="创建 AI 自动标注任务"
    width="min(1240px,calc(100vw - 48px))" align-center append-to-body class="ai-create-dialog"
    :close-on-click-modal="false" :before-close="beforeClose" @closed="closed">
    <el-alert v-if="notice" :title="notice" type="warning" :closable="false"/>
    <AiCreateView v-if="props.modelValue" ref="createView" dialog-mode @cancel="cancel"/>
  </el-dialog>
</template>

<style>
.el-dialog.ai-create-dialog{display:flex;flex-direction:column;align-self:center;max-height:calc(100dvh - 24px);margin-block:12px;overflow:hidden}
.el-dialog.ai-create-dialog>.el-dialog__header{flex:0 0 auto;padding:18px 44px 12px 20px}
.el-dialog.ai-create-dialog>.el-dialog__body{display:flex;flex-direction:column;flex:0 1 auto;min-height:0;padding:0;overflow:hidden}
.el-dialog.ai-create-dialog>.el-dialog__body>.el-alert{flex:0 0 auto;margin:12px 20px 0}
.el-dialog.ai-create-dialog>.el-dialog__body>.vue-ai-annotation-create{flex:0 1 auto;min-height:0}
@media(max-width:640px){.el-dialog.ai-create-dialog{max-height:calc(100dvh - 16px);margin-block:8px}.el-dialog.ai-create-dialog>.el-dialog__header{padding:14px 40px 10px 16px}}
</style>
