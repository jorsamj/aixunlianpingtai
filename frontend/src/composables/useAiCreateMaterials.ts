import {computed,ref,shallowRef} from 'vue';
import type {MaterialFilters,MaterialPage} from '../types/materials';
import {materialsApi} from '../api/materials';
import {aiMaterialMembership,freezeAiMaterials,type SelectionInput} from '../api/ai-annotation-create';
import {useReadScope} from './useReadScope';
import {request} from '../app/http';

export function useAiCreateMaterials(projectId:string,controller:AbortController,initial:MaterialFilters,initialIds:string[],
  inherited?:{frozen:{selection_ref:string;count:number};exclusions:string[]}){
  const reads=useReadScope(controller);
  const api=materialsApi({projectId,get:request,signal:controller.signal,memory:{}});
  const page=shallowRef<MaterialPage>();
  const filters=shallowRef(initial);
  const members=shallowRef(new Set<string>());
  const selected=shallowRef(new Set(initialIds)),excluded=shallowRef(new Set(inherited?.exclusions));
  const frozen=shallowRef<{selection_ref:string;count:number}|undefined>(inherited?.frozen);
  const busy=computed(()=>!!(reads.busy.page||reads.busy.freeze));
  const count=computed(()=>(frozen.value?.count??0)-excluded.value.size+selected.value.size);
  const freezeBlockReason=computed(()=>{
    const {storage_source_id,source_batch_id,processing_status,quality_status,created_from,created_to,annotation_state}=filters.value;
    if(filters.value.sample_kind==='positive')return '正样本需要“正式已标注且框数大于 0”的精确成员；当前 AI 冻结合同不能只靠 annotation_state 表达，请逐张或选择本页明确勾选。';
    if(storage_source_id||source_batch_id||processing_status||quality_status||created_from||created_to||annotation_state==='needs_review')
      return '当前来源或质量筛选只支持逐张或本页选取。';
    return '';
  });
  const canFreeze=computed(()=>!freezeBlockReason.value);
  const warning=ref('');
  const error=computed(()=>warning.value||reads.errors.page||reads.errors.freeze);
  function load(number=1,scope=filters.value){
    warning.value='';
    const selection=frozen.value?.selection_ref;
    return reads.run('page',async signal=>{
      const result=await api.list(scope,number,signal);
      const matched=selection?await aiMaterialMembership(projectId,selection,result.items.map(row=>row.id),signal):[];
      return {result,matched};
    },({result,matched})=>{
      page.value=result;
      filters.value=scope;
      members.value=new Set(matched);
    });
  }
  function isSelected(id:string){
    return selected.value.has(id)||(members.value.has(id)&&!excluded.value.has(id));
  }
  function setSelected(id:string,value:boolean){
    if(busy.value||isSelected(id)===value)return;
    warning.value='';
    if(members.value.has(id)){
      if(!value&&excluded.value.size>=10000){warning.value='单次最多排除 10000 张，请缩小冻结范围。';return}
      const next=new Set(excluded.value);
      if(value)next.delete(id);else next.add(id);
      excluded.value=next;
    }else{
      if(value&&selected.value.size>=50000){warning.value='请使用筛选范围冻结来选择更多素材。';return}
      const next=new Set(selected.value);
      if(value)next.add(id);else next.delete(id);
      selected.value=next;
    }
  }
  function selectPage(){for(const row of page.value?.items||[])setSelected(row.id,true)}
  function clear(){
    if(busy.value)return;
    frozen.value=undefined;selected.value=new Set();excluded.value=new Set();members.value=new Set();
  }
  function input():SelectionInput{
    return {image_ids:[...selected.value],previous_ref:frozen.value?.selection_ref,excluded_image_ids:[...excluded.value]};
  }
  async function freeze(){
    if(busy.value||!page.value||!canFreeze.value)return;
    const scope=filters.value;
    if(scope.sample_kind==='positive'){warning.value=freezeBlockReason.value;return;}
    await reads.run('freeze',async signal=>{
      const freezeState=scope.annotation_state||(scope.sample_kind==='negative'?'confirmed_empty':null);
      const result=await freezeAiMaterials(projectId,{
        query:scope.query,labels:[...new Set([...(scope.labels||[]),...(scope.label?.trim()?[scope.label.trim()]:[])])].filter(Boolean),annotation_state:freezeState,
      },{...input(),excluded_image_ids:[]},signal);
      const matched=await aiMaterialMembership(projectId,result.selection_ref,page.value?.items.map(row=>row.id)||[],signal);
      return {result,matched};
    },({result,matched})=>{
      frozen.value=result;
      selected.value=new Set();members.value=new Set(matched);
    });
  }
  return {page,frozen,excluded,busy,error,count,canFreeze,freezeBlockReason,isSelected,setSelected,selectPage,clear,input,freeze,load};
}
