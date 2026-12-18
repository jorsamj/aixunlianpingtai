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
