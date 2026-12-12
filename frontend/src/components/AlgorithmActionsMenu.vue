<script setup lang="ts">
import OverflowActionMenu from './OverflowActionMenu.vue';

defineProps<{name:string; external:boolean; editDisabled:boolean; integrationHref:string}>();
const emit=defineEmits<{report:[]; edit:[]; remove:[]}>();
</script>

<template>
  <OverflowActionMenu :label="`更多操作：${name}`">
    <el-dropdown-item @click="emit('report')">算法报告</el-dropdown-item>
    <el-dropdown-item :disabled="editDisabled&&!external" @click="emit('edit')">{{ external?'基本信息':'基本编辑' }}</el-dropdown-item>
    <el-dropdown-item v-if="external"><a :href="integrationHref" tabindex="-1">外部同步与联调</a></el-dropdown-item>
    <el-dropdown-item v-else divided class="workspace-menu-danger" @click="emit('remove')">删除算法</el-dropdown-item>
  </OverflowActionMenu>
</template>
