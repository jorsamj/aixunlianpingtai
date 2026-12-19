import {computed,ref,shallowRef} from 'vue';
import type {MaterialFilters,MaterialPage} from '../types/materials';
import {materialsApi} from '../api/materials';
import {
  aiMaterialMembership,aiSelectionFilters,freezeAiMaterialsFiltered,newAiSelectionRequestId,readAiSelectionReceipt,
  isLegacyAiFrozen,type AiEditedSelectionRequest,type AiSelectionReceipt,type LegacyAiFrozen,
} from '../api/ai-annotation-create';
import {useReadScope} from './useReadScope';
import {request} from '../app/http';

export interface InheritedAiMaterials {frozen?:AiSelectionReceipt|LegacyAiFrozen|null;exclusions?:string[]}

export function useAiCreateMaterials(projectId:string,controller:AbortController,initial:MaterialFilters,initialIds:string[],
  inherited?:InheritedAiMaterials){
  const reads=useReadScope(controller);
  const api=materialsApi({projectId,get:request,signal:controller.signal,memory:{}});
  const page=shallowRef<MaterialPage>();
  const filters=shallowRef(initial);
  const members=shallowRef(new Set<string>());
  const selected=shallowRef(new Set(initialIds)),excluded=shallowRef(new Set(inherited?.exclusions));
  const frozen=shallowRef<AiSelectionReceipt|LegacyAiFrozen|undefined>(inherited?.frozen||undefined);
  const legacyFrozen=computed(()=>isLegacyAiFrozen(frozen.value));
  const selectionVersion=ref(0);
  let draftVersion=-1,draftRequestId='';
  const busy=computed(()=>!!(reads.busy.page||reads.busy.freeze));
  const hasDelta=computed(()=>!!frozen.value&&(selected.value.size>0||excluded.value.size>0));
  const count=computed(()=>(frozen.value?.count??0)-excluded.value.size+selected.value.size);
  const freezeBlockReason=computed(()=>{
    if(!page.value||!Number.isSafeInteger(page.value.repository_revision))return '请先查询当前筛选的素材并核对素材库版本后再冻结。';
    return '';
  });
  const canFreeze=computed(()=>!!page.value&&!freezeBlockReason.value);
  const warning=ref('');
  const error=computed(()=>warning.value||reads.errors.page||reads.errors.freeze);
  function invalidateDraft(){draftVersion=-1;draftRequestId=''}
  function changed(){selectionVersion.value+=1;invalidateDraft()}
  async function membership(ref:string,ids:string[],signal:AbortSignal){
    const found:string[]=[];
    for(let offset=0;offset<ids.length;offset+=100){
      const chunk=ids.slice(offset,offset+100);
      found.push(...await aiMaterialMembership(projectId,ref,chunk,signal));
    }
    return [...new Set(found)];
  }
  function load(number=1,scope=filters.value){
    warning.value='';
    const selection=frozen.value?.selection_ref;
    return reads.run('page',async signal=>{
      const result=await api.list(scope,number,signal);
      const matched=selection?await membership(selection,result.items.map(row=>row.id),signal):[];
      return {result,matched};
    },({result,matched})=>{
      if((frozen.value?.selection_ref||'')!==(selection||''))return;
      page.value=result;
      filters.value=scope;
      members.value=new Set(matched);
    });
  }
  function isSelected(id:string){
    return selected.value.has(id)||(members.value.has(id)&&!excluded.value.has(id));
  }
  function onCurrentPage(id:string){return !!page.value?.items.some(row=>row.id===id)}
  function setSelected(id:string,value:boolean){
    if(busy.value||!onCurrentPage(id)||isSelected(id)===value)return false;
    warning.value='';
    if(members.value.has(id)){
      if(!value&&excluded.value.size>=10000){warning.value='单次最多排除 10000 张，请缩小冻结范围。';return false}
      const next=new Set(excluded.value);
      if(value)next.delete(id);else next.add(id);
      excluded.value=next;
    }else{
      if(value&&selected.value.size>=50000){warning.value='请使用筛选范围冻结来选择更多素材。';return false}
      const next=new Set(selected.value);
      if(value)next.add(id);else next.delete(id);
      selected.value=next;
    }
    changed();
    return true;
  }
  function selectPage(){
    if(busy.value)return;
    const rows=page.value?.items||[];
    if(!rows.length)return;
    warning.value='';
    const nextSelected=new Set(selected.value),nextExcluded=new Set(excluded.value);
    for(const row of rows){
      if(isSelected(row.id))continue;
      if(members.value.has(row.id))nextExcluded.delete(row.id);
      else nextSelected.add(row.id);
    }
    if(nextSelected.size>50000){warning.value='请使用筛选范围冻结来选择更多素材。';return}
    if(nextSelected.size===selected.value.size&&nextExcluded.size===excluded.value.size
      &&[...nextSelected].every(id=>selected.value.has(id))&&[...nextExcluded].every(id=>excluded.value.has(id)))return;
    selected.value=nextSelected;excluded.value=nextExcluded;changed();
  }
  function unselectPage(){
    if(busy.value)return;
    const rows=page.value?.items||[];
    if(!rows.length)return;
    warning.value='';
    const nextSelected=new Set(selected.value),nextExcluded=new Set(excluded.value);
    for(const row of rows){
      if(!isSelected(row.id))continue;
      if(members.value.has(row.id))nextExcluded.add(row.id);
      else nextSelected.delete(row.id);
    }
    if(nextExcluded.size>10000){warning.value='单次最多排除 10000 张，请缩小冻结范围。';return}
    if(nextSelected.size===selected.value.size&&nextExcluded.size===excluded.value.size
      &&[...nextSelected].every(id=>selected.value.has(id))&&[...nextExcluded].every(id=>excluded.value.has(id)))return;
    selected.value=nextSelected;excluded.value=nextExcluded;changed();
  }
  function clear(){
    if(busy.value)return;
    if(!frozen.value&&!selected.value.size&&!excluded.value.size&&!members.value.size)return;
    frozen.value=undefined;selected.value=new Set();excluded.value=new Set();members.value=new Set();
    warning.value='';changed();
  }
  function input(){
    return {image_ids:[...selected.value],previous_ref:frozen.value?.selection_ref,excluded_image_ids:[...excluded.value]};
  }
  function nextEditedRequest():AiEditedSelectionRequest|undefined{
    if(!frozen.value||legacyFrozen.value||!hasDelta.value)return undefined;
    const expected=page.value?.repository_revision;
    if(!Number.isSafeInteger(expected))throw new Error('当前素材库版本尚未核对，请刷新当前筛选后再继续。');
    if(draftVersion!==selectionVersion.value||!draftRequestId){
      draftVersion=selectionVersion.value;draftRequestId=newAiSelectionRequestId();
    }
    return {request_id:draftRequestId,expected_repository_revision:expected!,
      previous_ref:frozen.value.selection_ref,added_image_ids:[...selected.value],excluded_image_ids:[...excluded.value]};
  }
  function finalToken(){return {version:selectionVersion.value,baseline_ref:frozen.value?.selection_ref||'',count:count.value}}
  function acceptsFinalReceipt(receipt:AiSelectionReceipt,token:ReturnType<typeof finalToken>){
    return token.version===selectionVersion.value&&token.baseline_ref===(frozen.value?.selection_ref||'')
      &&token.count===count.value&&receipt.count===count.value&&receipt.project_id===projectId
      &&(receipt.previous_ref===undefined||receipt.previous_ref===token.baseline_ref);
  }
  async function freeze(){
    if(busy.value||!page.value||!canFreeze.value)return;
    if(frozen.value&&!window.confirm('以当前筛选结果替换已冻结的素材范围？原基线的明确排除与追加将按新筛选重置。'))return;
    const scope=filters.value,revision=page.value.repository_revision!;
    await reads.run('freeze',async signal=>{
      const requestId=newAiSelectionRequestId();
      let result:AiSelectionReceipt;
      try{
        result=await freezeAiMaterialsFiltered(projectId,{request_id:requestId,
          expected_repository_revision:revision,filters:aiSelectionFilters(scope),excluded_image_ids:[]},signal);
      }catch(cause){
        if(signal.aborted||(cause as {httpStatus?:number}).httpStatus!==undefined)throw cause;
        try{
          result=await readAiSelectionReceipt(projectId,requestId,signal);
          if(result.mode&&result.mode!=='filtered')throw new Error('冻结回执模式不一致');
        }catch(readCause){
          if((readCause as {httpStatus?:number}).httpStatus===404)
            throw new Error('冻结结果尚未找到；已保留原请求 ID，请稍后只核对原请求，未自动重新发布。');
          throw readCause;
        }
      }
      if(result.repository_revision!==revision)throw new Error('筛选范围版本已变化，请刷新并重新全选筛选结果。');
      const matched=await membership(result.selection_ref,page.value?.items.map(row=>row.id)||[],signal);
      return {result,matched};
    },({result,matched})=>{
      frozen.value=result;selected.value=new Set();excluded.value=new Set();members.value=new Set(matched);
      warning.value='';changed();
    });
  }
  return {page,frozen,legacyFrozen,selected,excluded,busy,error,count,canFreeze,freezeBlockReason,hasDelta,selectionVersion,
    isSelected,setSelected,selectPage,unselectPage,clear,input,freeze,load,nextEditedRequest,finalToken,acceptsFinalReceipt};
}
