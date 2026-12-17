<script setup lang="ts">
import WorkspaceBackButton from './WorkspaceBackButton.vue';
defineProps<{title:string;eyebrow?:string;description:string;badge?:string;backLabel?:string;hideBack?:boolean}>();
defineEmits<{back:[]}>();
</script>
<template><header class="preview-heading"><div class="preview-heading-main"><WorkspaceBackButton v-if="!hideBack" :label="backLabel||('返回'+title)" @click="$emit('back')"/><div><p v-if="eyebrow" class="preview-eyebrow">{{ eyebrow }}</p><h1>{{ title }}</h1><p>{{ description }}</p></div></div><div v-if="badge" class="preview-actions"><el-tag type="info" effect="plain">{{ badge }}</el-tag></div></header></template>
<style scoped>
.preview-heading-main{display:flex;align-items:center;gap:16px;min-width:0;flex-wrap:wrap}
.preview-heading-main>div{min-width:0}
</style>
