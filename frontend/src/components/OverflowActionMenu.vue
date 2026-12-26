<script setup lang="ts">
import {MoreFilled} from '@element-plus/icons-vue';
import {nextTick,ref} from 'vue';

defineProps<{label:string}>();
const dropdown=ref<{handleClose?:()=>void}|null>(null),triggerButton=ref<unknown>(null),open=ref(false);

function triggerElement(){
  const value=triggerButton.value as { $el?: unknown } | HTMLElement | null;
  const element=(value as { $el?: unknown } | null)?.$el ?? value;
  return element instanceof HTMLElement ? element : null;
}
function closeMenu(){
  if(typeof dropdown.value?.handleClose==='function')dropdown.value.handleClose();
  open.value=false;
  void nextTick(()=>triggerElement()?.focus());
}

function activateLink(event:KeyboardEvent){
  if(event.key==='Escape'&&open.value){
    event.preventDefault();event.stopPropagation();closeMenu();return;
  }
  if(event.key!=='Enter'&&event.key!==' ')return;
  const item=event.target;
  if(!(item instanceof HTMLElement)||!item.matches('[role="menuitem"]:not([aria-disabled="true"])'))return;
  const link=item.querySelector<HTMLAnchorElement>('a[href]');
  if(!link)return;
  event.preventDefault();
  event.stopPropagation();
  link.click();
}
function visible(value:boolean){open.value=value}
</script>

<template>
  <el-dropdown ref="dropdown" trigger="click" placement="bottom-end" @visible-change="visible">
    <el-button ref="triggerButton" class="workspace-action-icon" :icon="MoreFilled" :aria-label="label" :title="label"/>
    <template #dropdown>
      <el-dropdown-menu @keydown.capture="activateLink"><slot/></el-dropdown-menu>
    </template>
  </el-dropdown>
</template>
