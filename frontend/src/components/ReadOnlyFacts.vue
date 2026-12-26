<script setup lang="ts">
import {ref} from 'vue';
import {shownValue} from '../api/model-browse';
const props=defineProps<{fields:[string,unknown][];compact?:boolean;twoColumn?:boolean;truncate?:string[]}>();
const text=(value:unknown)=>typeof value==='boolean'?(value?'是':'否'):shownValue(value);
const truncated=(label:string)=>props.truncate?.includes(label)??false;
const hasValue=(value:unknown)=>value!==null&&value!==undefined&&value!==''&&!(Array.isArray(value)&&value.length===0);
const copied=ref('');
async function copyText(label:string,value:string){
  try{await navigator.clipboard.writeText(value);copied.value=label}catch{copied.value=''}
}
</script>
<template>
  <dl class="readonly-facts" :class="{compact,twoColumn}">
    <template v-for="([label,value],index) in fields" :key="index">
      <dt>{{ label }}</dt>
      <dd :class="{ellipsis:truncated(label)}" :title="truncated(label)?text(value):undefined">
        <span class="fact-text">{{ text(value) }}</span>
        <button v-if="truncated(label)&&hasValue(value)" type="button" class="fact-copy"
          :aria-label="`复制${label}`" @click="copyText(label,text(value))">{{ copied===label?'已复制':'复制' }}</button>
      </dd>
    </template>
  </dl>
</template>
<style scoped>
/* Variants only: the default fact layout stays with the existing global contract. */
.readonly-facts.compact{grid-template-columns:108px minmax(0,1fr);gap:4px 10px;font-size:12.5px;margin-block:6px}
.readonly-facts.compact dt{font-size:11.5px}
.readonly-facts.twoColumn{grid-template-columns:max-content minmax(0,1fr) max-content minmax(0,1fr)}
.readonly-facts dd.ellipsis{display:flex;align-items:center;gap:6px;min-width:0;white-space:nowrap}
.readonly-facts dd.ellipsis .fact-text{min-width:0;overflow:hidden;text-overflow:ellipsis;user-select:all;white-space:nowrap}
.fact-copy{flex:none;border:1px solid var(--workspace-line);border-radius:4px;background:transparent;color:var(--workspace-muted);font-size:11px;line-height:1.6;padding:0 5px;cursor:pointer}
.fact-copy:hover{color:var(--workspace-ink)}
@media(max-width:960px){.readonly-facts.twoColumn{grid-template-columns:150px minmax(0,1fr)}}
</style>
