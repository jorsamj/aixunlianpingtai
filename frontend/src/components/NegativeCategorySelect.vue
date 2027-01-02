<script setup lang="ts" generic="T extends string | string[]">
import {computed} from 'vue';
import type {PoolCategory} from '../types/negative-pool';

const model=defineModel<T>({required:true});
const props=withDefaults(defineProps<{
  categories:PoolCategory[];
  label:string;
  placeholder?:string;
  multiple?:boolean;
  multipleLimit?:number;
  assign?:boolean;
  loading?:boolean;
  disabled?:boolean;
  readError?:string;
}>(),{placeholder:'全部分类'});
const options=computed(()=>props.categories.map(row=>({
  value:row.id,label:row.name,count:row.material_count,
  inactive:row.enabled===false||row.enabled===0,
  disabled:props.assign&&(row.enabled===false||row.enabled===0),
})));
const selectionTitle=computed(()=>{
  const value=model.value;
  return Array.isArray(value)?undefined:options.value.find(option=>option.value===value)?.label;
});
</script>

<template>
 <el-select-v2 v-model="model" class="negative-category-select" :aria-label="label" :placeholder="placeholder" :title="selectionTitle"
   :options="options" :multiple="multiple" :multiple-limit="multipleLimit" :disabled="disabled" :loading="loading"
   :no-data-text="readError?'分类读取失败':'暂无分类'" no-match-text="没有匹配的分类"
   clearable filterable collapse-tags :max-collapse-tags="1" :value-on-clear="''" :height="288" :item-height="36">
  <template #default="{item}">
   <span class="category-option" :title="item.label">
    <span class="category-option-name">{{item.label}}</span>
    <small v-if="typeof item.count==='number'">{{item.count}} 张</small>
    <small v-if="item.inactive">停用</small>
   </span>
  </template>
 </el-select-v2>
</template>

<style scoped>
.negative-category-select{width:100%;min-width:0}
.negative-category-select :deep(.el-select__placeholder){pointer-events:none}
.category-option{display:flex;align-items:center;gap:8px;width:100%;min-width:0}
.category-option-name{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.category-option small{flex:none;color:var(--ui-text-secondary);font-size:12px}
</style>
