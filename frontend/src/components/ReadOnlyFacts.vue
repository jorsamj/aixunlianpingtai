<script setup lang="ts">
import {shownValue} from '../api/model-browse';
const props=defineProps<{fields:[string,unknown][];compact?:boolean;twoColumn?:boolean;truncate?:string[]}>();
const text=(value:unknown)=>typeof value==='boolean'?(value?'是':'否'):shownValue(value);
const truncated=(label:string)=>props.truncate?.includes(label)??false;
</script>
<template>
  <dl class="readonly-facts" :class="{compact,twoColumn}">
    <template v-for="([label,value],index) in fields" :key="index">
      <dt>{{ label }}</dt>
      <dd :class="{ellipsis:truncated(label)}" :title="truncated(label)?text(value):undefined">{{ text(value) }}</dd>
    </template>
  </dl>
</template>
<style scoped>
/* Variants only: the default fact layout stays with the existing global contract. */
.readonly-facts.compact{grid-template-columns:108px minmax(0,1fr);gap:4px 10px;font-size:12.5px;margin-block:6px}
.readonly-facts.compact dt{font-size:11.5px}
.readonly-facts.twoColumn{grid-template-columns:max-content minmax(0,1fr) max-content minmax(0,1fr)}
.readonly-facts dd.ellipsis{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;user-select:all;min-width:0}
@media(max-width:960px){.readonly-facts.twoColumn{grid-template-columns:150px minmax(0,1fr)}}
</style>
