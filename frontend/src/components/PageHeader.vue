<script setup lang="ts">
import WorkspaceBackButton from './WorkspaceBackButton.vue';
defineProps<{title:string;eyebrow:string;description:string;badge:string;backLabel?:string}>();
defineEmits<{back:[]}>();
</script>
<template><header class="preview-heading"><div class="preview-heading-main"><WorkspaceBackButton :label="backLabel||('返回'+title)" @click="$emit('back')"/><div><p class="preview-eyebrow">{{ eyebrow }}</p><h1>{{ title }}</h1><p>{{ description }}</p></div></div><div class="preview-actions"><el-tag type="info" effect="plain">{{ badge }}</el-tag></div></header></template>
<style scoped>
.preview-heading-main{display:flex;align-items:center;gap:16px;min-width:0;flex-wrap:wrap}
.preview-heading-main>div{min-width:0}
</style>
