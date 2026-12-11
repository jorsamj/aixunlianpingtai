<script setup lang="ts">
import {MoreFilled} from '@element-plus/icons-vue';

defineProps<{label:string}>();

function activateLink(event:KeyboardEvent){
  if(event.key!=='Enter'&&event.key!==' ')return;
  const item=event.target;
  if(!(item instanceof HTMLElement)||!item.matches('[role="menuitem"]:not([aria-disabled="true"])'))return;
  const link=item.querySelector<HTMLAnchorElement>('a[href]');
  if(!link)return;
  event.preventDefault();
  event.stopPropagation();
  link.click();
}
</script>

<template>
  <el-dropdown trigger="click" placement="bottom-end">
    <el-button class="workspace-action-icon" :icon="MoreFilled" :aria-label="label" :title="label"/>
    <template #dropdown>
      <el-dropdown-menu @keydown.capture="activateLink"><slot/></el-dropdown-menu>
    </template>
  </el-dropdown>
</template>
