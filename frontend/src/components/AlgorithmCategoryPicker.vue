<script setup lang="ts">
import {computed,ref,watch} from 'vue';
import type {AlgorithmCategory} from '../types/model-browse';

const props=defineProps<{modelValue:string[];categories:AlgorithmCategory[];actorKey:string;projectId:string}>();
const emit=defineEmits<{'update:modelValue':[value:string[]];apply:[value:string[]]}>();
type Node={id:string;name:string;path:string;depth:number;parentId:string;hasChildren:boolean};
const open=ref(false),query=ref(''),activePath=ref<string[]>([]),draft=ref<string[]>([]),recent=ref<string[]>([]),view=ref<'tree'|'recent'>('tree');
const storageKey=computed(()=>`cl_vue_algorithm_category_recent_v1:${JSON.stringify([props.actorKey,props.projectId])}`);
const nodes=computed<Node[]>(()=>{
 const byParent=new Map<string,AlgorithmCategory[]>(),ids=new Set(props.categories.map(row=>String(row.id)));
 for(const row of props.categories){const parent=String(row.parentId||'');const key=ids.has(parent)?parent:'';byParent.set(key,[...(byParent.get(key)||[]),row])}
 const result:Node[]=[];
 function visit(parentId:string,parentPath:string,depth:number,ancestry:Set<string>){for(const row of byParent.get(parentId)||[]){const id=String(row.id);if(!id||ancestry.has(id))continue;const path=parentPath?`${parentPath} / ${row.name}`:row.name;const children=byParent.get(id)||[];result.push({id,name:row.name,path,depth,parentId,hasChildren:children.length>0});visit(id,path,depth+1,new Set([...ancestry,id]))}}
 visit('','',0,new Set());return result;
});
const byId=computed(()=>new Map(nodes.value.map(row=>[row.id,row])));
const filtered=computed(()=>{const q=query.value.trim().toLocaleLowerCase();return q?nodes.value.filter(row=>`${row.name} ${row.path}`.toLocaleLowerCase().includes(q)):[]});
const columns=computed(()=>{const result:Node[][]=[];let parent='';for(let depth=0;depth<12;depth++){const rows=nodes.value.filter(row=>row.parentId===parent);if(!rows.length)break;result.push(rows);const next=activePath.value[depth];if(!next||!rows.some(row=>row.id===next))break;parent=next}return result});
const selectedRows=computed(()=>draft.value.map(id=>byId.value.get(id)).filter((row):row is Node=>!!row));
function restoreRecent(){try{const value=JSON.parse(localStorage.getItem(storageKey.value)||'[]');recent.value=Array.isArray(value)?value.filter(id=>typeof id==='string'&&byId.value.has(id)).slice(0,8):[]}catch{recent.value=[]}}
watch([storageKey,byId],restoreRecent,{immediate:true});
function begin(){draft.value=[...props.modelValue];query.value='';activePath.value=[];view.value='tree';restoreRecent();open.value=true}
function setBranch(row:Node){activePath.value=[...activePath.value.slice(0,row.depth),row.id]}
function toggle(id:string){const node=byId.value.get(id);if(!node)return;const descendants=nodes.value.filter(row=>{let parent=row.parentId;while(parent){if(parent===id)return true;parent=byId.value.get(parent)?.parentId||''}return false}).filter(row=>!row.hasChildren).map(row=>row.id);const ids=descendants.length?descendants:[id];const all=ids.every(value=>draft.value.includes(value));draft.value=all?draft.value.filter(value=>!ids.includes(value)):[...new Set([...draft.value,...ids])];}
function clear(){draft.value=[]}
function apply(){const value=[...draft.value];emit('update:modelValue',value);emit('apply',value);if(value.length){recent.value=[...value.filter(id=>byId.value.has(id)),...recent.value.filter(id=>!value.includes(id))].slice(0,8);try{localStorage.setItem(storageKey.value,JSON.stringify(recent.value))}catch{}}open.value=false}
function cancel(){open.value=false}
function remove(id:string){draft.value=draft.value.filter(value=>value!==id)}
function recentRows(){return recent.value.map(id=>byId.value.get(id)).filter((row):row is Node=>!!row)}
</script>

<template>
 <div class="algorithm-category-picker">
  <el-button class="category-picker-trigger" aria-label="算法品目" @click="begin">算法品目<el-tag v-if="modelValue.length" size="small" effect="plain">{{modelValue.length}}</el-tag></el-button>
  <div v-if="modelValue.length" class="category-selected-tags" aria-label="已应用算法品目"><el-tag v-for="row in modelValue.map(id=>byId.get(id)).filter(Boolean)" :key="row!.id" closable @close="emit('apply',modelValue.filter(id=>id!==row!.id))">{{row!.name}}</el-tag></div>
  <el-dialog v-model="open" title="选择算法品目" width="min(920px,calc(100vw - 32px))" align-center append-to-body class="algorithm-category-dialog" @close="cancel">
   <div class="category-picker"><el-input v-model="query" aria-label="搜索算法品目" placeholder="搜索品目名称或分类路径" clearable @input="view='tree'"/>
    <nav class="category-tabs"><button type="button" :aria-current="view==='tree'?'page':undefined" @click="view='tree';query=''">全部品目</button><button type="button" :aria-current="view==='recent'?'page':undefined" @click="view='recent';query=''">最近使用</button><span>已选择 {{draft.length}} 项</span></nav>
    <div v-if="query.trim()" class="category-search-results" aria-label="品目搜索结果"><label v-for="row in filtered" :key="row.id"><el-checkbox :model-value="draft.includes(row.id)" @change="toggle(row.id)"/><span>{{row.name}}</span><small>{{row.path}}</small></label><el-empty v-if="!filtered.length" description="没有匹配的算法品目" :image-size="56"/></div>
    <div v-else-if="view==='recent'" class="category-search-results" aria-label="最近使用品目"><label v-for="row in recentRows()" :key="row.id"><el-checkbox :model-value="draft.includes(row.id)" @change="toggle(row.id)"/><span>{{row.name}}</span><small>{{row.path}}</small></label><el-empty v-if="!recentRows().length" description="暂无最近使用的品目" :image-size="56"/></div>
    <div v-else class="category-columns" aria-label="多级算法品目"><section v-for="(column,index) in columns" :key="index" class="category-column"><button v-for="row in column" :key="row.id" type="button" class="category-row" :class="{'is-active':activePath[index]===row.id}" @click="row.hasChildren?setBranch(row):undefined"><el-checkbox :model-value="draft.includes(row.id)" @click.stop @change="toggle(row.id)"/><span :title="row.name">{{row.name}}</span><span v-if="row.hasChildren" aria-hidden="true">›</span></button><p v-if="!column.length" class="category-empty">暂无下级品目</p></section></div>
    <div class="category-picked" aria-label="已选择品目"><span>已选择</span><el-tag v-for="row in selectedRows" :key="row.id" closable @close="remove(row.id)">{{row.name}}<small> · {{row.path}}</small></el-tag><span v-if="!selectedRows.length">未选择</span></div>
   </div>
   <template #footer><el-button @click="clear">清空</el-button><el-button @click="cancel">取消</el-button><el-button type="primary" @click="apply">确定</el-button></template>
  </el-dialog>
 </div>
</template>

<style scoped>
.algorithm-category-picker{display:flex;align-items:center;gap:8px;min-width:0;flex-wrap:wrap}
.category-picker-trigger{gap:8px;min-width:144px;justify-content:space-between}
.category-selected-tags{display:flex;gap:6px;flex-wrap:wrap}
.category-picker{display:grid;gap:12px}
.category-tabs{display:flex;align-items:center;gap:8px;border-bottom:1px solid var(--ui-border);padding-bottom:8px}
.category-tabs button{border:0;background:transparent;color:var(--ui-text-secondary);padding:7px 10px;cursor:pointer;border-radius:6px}
.category-tabs button[aria-current=page]{color:var(--ui-text);background:var(--ui-surface-muted);font-weight:600}
.category-tabs span{margin-left:auto;color:var(--ui-text-secondary);font-size:13px}
.category-columns{display:flex;overflow:auto;min-height:270px;border:1px solid var(--ui-border);border-radius:8px}
.category-column{flex:1 0 190px;max-width:260px;padding:6px;border-right:1px solid var(--ui-border)}
.category-column:last-child{border-right:0}
.category-row{display:flex;align-items:center;gap:8px;width:100%;min-height:38px;padding:5px 8px;border:0;border-radius:5px;background:transparent;text-align:left;color:var(--ui-text);cursor:pointer}
.category-row:hover,.category-row.is-active{background:var(--ui-surface-muted)}
.category-row>span:nth-last-child(2){flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.category-row>span:last-child{color:var(--ui-text-secondary)}
.category-empty{padding:8px;color:var(--ui-text-secondary);font-size:13px}
.category-search-results{display:grid;gap:2px;max-height:300px;overflow:auto;border:1px solid var(--ui-border);border-radius:8px;padding:6px}
.category-search-results label{display:grid;grid-template-columns:22px minmax(120px,.4fr) minmax(180px,1fr);align-items:center;gap:8px;padding:7px;border-radius:5px}
.category-search-results label:hover{background:var(--ui-surface-muted)}
.category-search-results small{color:var(--ui-text-secondary);overflow-wrap:anywhere}
.category-picked{display:flex;align-items:center;gap:7px;flex-wrap:wrap;min-height:32px;color:var(--ui-text-secondary);font-size:13px}
.category-picked>span:first-child{font-weight:600;color:var(--ui-text)}
.category-picked small{font-size:11px;color:var(--ui-text-secondary)}
@media(max-width:640px){.category-search-results label{grid-template-columns:22px 1fr}.category-search-results small{grid-column:2}.category-column{flex-basis:160px}}
</style>
