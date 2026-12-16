<script setup lang="ts">
import OverflowActionMenu from './OverflowActionMenu.vue';
import type {RouteLocationRaw} from 'vue-router';

defineProps<{name:string; external:boolean; editDisabled:boolean; integrationTo:RouteLocationRaw}>();
const emit=defineEmits<{report:[]; edit:[]; remove:[]}>();
</script>

<template>
  <OverflowActionMenu :label="`更多操作：${name}`">
    <el-dropdown-item @click="emit('report')">算法报告</el-dropdown-item>
    <el-dropdown-item :disabled="editDisabled&&!external" @click="emit('edit')">{{ external?'基本信息':'基本编辑' }}</el-dropdown-item>
    <el-dropdown-item v-if="external"><router-link :to="integrationTo" tabindex="-1">外部同步与联调</router-link></el-dropdown-item>
    <el-dropdown-item v-else divided class="workspace-menu-danger" @click="emit('remove')">删除算法</el-dropdown-item>
  </OverflowActionMenu>
</template>
