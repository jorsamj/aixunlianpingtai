<script setup lang="ts">
import {computed,nextTick,ref,useId,watch} from 'vue';
import {ArrowDown,Search} from '@element-plus/icons-vue';
import type {ButtonInstance,InputInstance} from 'element-plus';
import type {AlgorithmCategory} from '../types/model-browse';

const props=defineProps<{modelValue:string[];categories:AlgorithmCategory[];actorKey:string;projectId:string}>();
const emit=defineEmits<{'update:modelValue':[value:string[]];apply:[value:string[]]}>();
type Node={id:string;name:string;path:string;depth:number;parentId:string;hasChildren:boolean};
const open=ref(false),query=ref(''),activePath=ref<string[]>([]),draft=ref<string[]>([]),recent=ref<string[]>([]),view=ref<'tree'|'recent'>('tree');
const columnScroller=ref<HTMLElement>();
const trigger=ref<ButtonInstance>(),searchInput=ref<InputInstance>();
const pickerId=useId();
const storageKey=computed(()=>`cl_vue_algorithm_category_recent_v1:${JSON.stringify([props.actorKey,props.projectId])}`);
const nodes=computed<Node[]>(()=>{
 const byParent=new Map<string,AlgorithmCategory[]>(),ids=new Set(props.categories.map(row=>String(row.id)));
 for(const row of props.categories){const parent=String(row.parentId||'');const key=ids.has(parent)?parent:'';byParent.set(key,[...(byParent.get(key)||[]),row])}
 const result:Node[]=[];
 function visit(parentId:string,parentPath:string,depth:number,ancestry:Set<string>){for(const row of byParent.get(parentId)||[]){const id=String(row.id);if(!id||ancestry.has(id))continue;const path=parentPath?`${parentPath} / ${row.name}`:row.name;const children=byParent.get(id)||[];result.push({id,name:row.name,path,depth,parentId,hasChildren:children.length>0});visit(id,path,depth+1,new Set([...ancestry,id]))}}
 visit('','',0,new Set());return result;
});
const byId=computed(()=>new Map(nodes.value.map(row=>[row.id,row])));
const recentRows=computed(()=>recent.value.map(id=>byId.value.get(id)).filter((row):row is Node=>!!row));
const filtered=computed(()=>{const q=query.value.trim().toLocaleLowerCase();return q?nodes.value.filter(row=>`${row.name} ${row.path}`.toLocaleLowerCase().includes(q)):[]});
const columns=computed(()=>{const result:Node[][]=[];let parent='';for(let depth=0;depth<12;depth++){const rows=nodes.value.filter(row=>row.parentId===parent);if(!rows.length)break;result.push(rows);const next=activePath.value[depth];if(!next||!rows.some(row=>row.id===next))break;parent=next}return result});
const selectedRows=computed(()=>draft.value.map(id=>byId.value.get(id)).filter((row):row is Node=>!!row));
function restoreRecent(){try{const value=JSON.parse(localStorage.getItem(storageKey.value)||'[]');recent.value=Array.isArray(value)?value.filter(id=>typeof id==='string'&&byId.value.has(id)).slice(0,8):[]}catch{recent.value=[]}}
watch([storageKey,byId],restoreRecent,{immediate:true});
function begin(){draft.value=[...props.modelValue];query.value='';activePath.value=[];view.value='tree';restoreRecent()}
function setBranch(row:Node){
 activePath.value=[...activePath.value.slice(0,row.depth),row.id];
 void nextTick(()=>{
  const rail=columnScroller.value,column=rail?.lastElementChild;
  if(rail&&column&&column.getBoundingClientRect().right>rail.getBoundingClientRect().right)rail.scrollLeft=rail.scrollWidth;
 });
}
function selectionIds(id:string){
 const node=byId.value.get(id);
 if(!node)return [];
 if(!node.hasChildren)return [id];
 return nodes.value.filter(row=>{
  if(row.hasChildren)return false;
  for(let parent=row.parentId;parent;parent=byId.value.get(parent)?.parentId||'')if(parent===id)return true;
  return false;
 }).map(row=>row.id);
}
function checked(id:string){
 const ids=selectionIds(id);
 return ids.length>0&&ids.every(value=>draft.value.includes(value));
}
function partiallyChecked(id:string){
 return !checked(id)&&selectionIds(id).some(value=>draft.value.includes(value));
}
function toggle(id:string){
 const ids=selectionIds(id);
 draft.value=checked(id)?draft.value.filter(value=>!ids.includes(value)):[...new Set([...draft.value,...ids])];
}
function clear(){draft.value=[]}
function apply(){
 const value=[...draft.value];
 emit('update:modelValue',value);
 emit('apply',value);
 if(value.length){
  recent.value=[...value.filter(id=>byId.value.has(id)),...recent.value.filter(id=>!value.includes(id))].slice(0,8);
  try{localStorage.setItem(storageKey.value,JSON.stringify(recent.value))}catch{/* Optional preference. */}
 }
 cancel();
}
function cancel(){
 open.value=false;
 void nextTick(()=>trigger.value?.$el.focus({preventScroll:true}));
}
function remove(id:string){draft.value=draft.value.filter(value=>value!==id)}
</script>

<template>
 <div class="algorithm-category-picker">
  <el-popover v-model:visible="open" trigger="click" placement="bottom-start" role="group"
    width="min(740px,calc(100vw - 28px))" popper-class="algorithm-category-dropdown"
    :show-arrow="false" :persistent="false" :offset="5" :hide-after="0"
    @before-enter="begin" @after-enter="searchInput?.focus()">
   <template #reference>
    <el-button ref="trigger" class="category-picker-trigger" aria-label="算法品目"
      :aria-expanded="open" :aria-controls="open?pickerId:undefined">
     算法品目<el-tag v-if="modelValue.length" size="small" effect="plain">{{modelValue.length}}</el-tag>
     <el-icon aria-hidden="true" class="category-trigger-icon" :class="{'is-open':open}"><ArrowDown/></el-icon>
    </el-button>
   </template>
   <section :id="pickerId" class="category-picker" aria-label="选择算法品目" @keydown.esc.prevent.stop="cancel">
    <div class="category-search">
     <el-input ref="searchInput" v-model="query" :prefix-icon="Search" aria-label="搜索算法品目" placeholder="搜索品目名称或分类路径" clearable @input="view='tree'"/>
     <nav class="category-tabs" aria-label="最近选择">
      <button type="button" :aria-pressed="view==='recent'" @click="view=view==='recent'?'tree':'recent';query=''">最近使用</button>
      <button v-for="row in recentRows" :key="row.id" type="button" class="recent-category"
        :aria-pressed="checked(row.id)" :title="row.path" @click="toggle(row.id)">{{row.name}}</button>
     </nav>
    </div>
    <div v-if="query.trim()||view==='recent'" class="category-search-results" :aria-label="query.trim()?'品目搜索结果':'最近使用品目'">
     <label v-for="row in (query.trim()?filtered:recentRows)" :key="row.id">
      <el-checkbox :model-value="checked(row.id)" :indeterminate="partiallyChecked(row.id)" @change="toggle(row.id)"/>
      <span>{{row.name}}</span><small>{{row.path}}</small>
     </label>
     <el-empty v-if="!(query.trim()?filtered:recentRows).length" :description="query.trim()?'没有匹配的算法品目':'暂无最近使用的品目'" :image-size="56"/>
    </div>
    <div v-else ref="columnScroller" class="category-columns" aria-label="多级算法品目">
     <section class="category-column category-root">
      <button type="button" class="category-branch is-active" @click="activePath=[]">全部<span aria-hidden="true">›</span></button>
     </section>
     <section v-for="(column,index) in columns" :key="index" class="category-column">
      <div v-for="row in column" :key="row.id" class="category-row" :class="{'is-active':activePath[index]===row.id}">
       <template v-if="row.hasChildren">
        <button type="button" class="category-branch" :title="row.name" @click="setBranch(row)">{{row.name}}<span aria-hidden="true">›</span></button>
       </template>
       <el-checkbox v-else :model-value="checked(row.id)" :label="row.name" @change="toggle(row.id)"/>
      </div>
     </section>
    </div>
    <div class="category-footer">
     <div class="category-picked" aria-label="已选择品目"><strong>已选择 {{draft.length}} 项</strong>
      <el-tag v-for="row in selectedRows" :key="row.id" size="small" :title="row.path" closable @close="remove(row.id)">{{row.name}}</el-tag>
     </div>
     <div class="category-actions"><el-button @click="clear">清空</el-button><el-button @click="cancel">取消</el-button><el-button type="primary" @click="apply">确定</el-button></div>
    </div>
   </section>
  </el-popover>
  <div v-if="modelValue.length" class="category-selected-tags" aria-label="已应用算法品目"><el-tag v-for="row in modelValue.map(id=>byId.get(id)).filter(Boolean)" :key="row!.id" closable @close="emit('apply',modelValue.filter(id=>id!==row!.id))">{{row!.name}}</el-tag></div>
 </div>
</template>

<style scoped>
.algorithm-category-picker{display:flex;align-items:center;gap:8px;min-width:0;flex-wrap:wrap}
.category-picker-trigger{gap:8px;min-width:144px;justify-content:space-between}
.category-selected-tags{display:flex;gap:6px;flex-wrap:wrap}
.category-trigger-icon{margin-inline-start:8px}
.category-trigger-icon.is-open{rotate:180deg}
:global(.el-popover.algorithm-category-dropdown){padding:0;border-radius:8px;overflow:hidden}
.category-search{padding:12px 14px 8px;border-bottom:1px solid var(--ui-border)}
.category-tabs{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-top:8px}
.category-tabs button{border:0;background:transparent;color:var(--ui-text-secondary);padding:4px 8px;cursor:pointer;border-radius:16px;font-size:12px}
.category-tabs .recent-category,.category-tabs button[aria-pressed=true]{color:var(--ui-text);background:var(--ui-surface-muted)}
.category-columns{display:flex;overflow:auto;height:min(310px,45dvh)}
.category-column{flex:0 0 33.333%;min-width:150px;padding:7px;border-right:1px solid var(--ui-border);overflow:auto}
.category-column:last-child{border-right:0}
.category-row,.category-branch{display:flex;align-items:center;gap:8px;width:100%;min-height:36px;border:0;border-radius:6px;background:transparent;text-align:left;color:var(--ui-text)}
.category-branch{justify-content:space-between;padding:6px 10px;cursor:pointer;font:inherit}
.category-row :deep(.el-checkbox){padding-inline:10px;max-width:100%}
.category-row:hover,.category-row.is-active,.category-branch.is-active{background:var(--ui-surface-muted)}
.category-search-results{display:grid;gap:2px;min-height:min(230px,34dvh);max-height:min(310px,45dvh);overflow:auto;padding:6px 14px}
.category-search-results label{display:grid;grid-template-columns:22px minmax(120px,.4fr) minmax(180px,1fr);align-items:center;gap:8px;padding:7px;border-radius:5px}
.category-search-results label:hover{background:var(--ui-surface-muted)}
.category-search-results small{color:var(--ui-text-secondary);overflow-wrap:anywhere}
.category-picked{display:flex;align-items:center;gap:7px;flex-wrap:wrap;min-height:32px;color:var(--ui-text-secondary);font-size:13px}
.category-footer{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;padding:10px 14px;border-top:1px solid var(--ui-border)}
.category-actions{margin-left:auto;display:flex;flex-shrink:0;gap:8px}
.category-actions :deep(.el-button){margin:0}
@media(max-width:640px){.category-search-results label{grid-template-columns:22px 1fr}.category-search-results small{grid-column:2}.category-column{flex-basis:160px}.category-root{flex-basis:84px;min-width:84px}}
</style>
