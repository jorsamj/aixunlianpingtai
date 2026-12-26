import {computed,ref,shallowRef} from 'vue';
import type {MaterialFilters,MaterialPage} from '../types/materials';
import {materialsApi} from '../api/materials';
import {
  aiMaterialMembership,aiSelectionFilters,freezeAiMaterialsFiltered,newAiSelectionRequestId,readAiSelectionReceipt,
  isLegacyAiFrozen,type AiEditedSelectionRequest,type AiSelectionReceipt,type LegacyAiFrozen,
} from '../api/ai-annotation-create';
import {
  clearAiSelectionJournal,filteredJournalMatchesReceipt,isDefiniteAiSelectionRejection,
  materialFiltersFromAiSelection,readAiSelectionJournal,sameAiSelectionFilters,saveAiSelectionJournal,
  type AiFilteredSelectionJournal,type AiSelectionConfigSnapshot,
} from '../api/ai-selection-journal';
import {useReadScope} from './useReadScope';
import {request} from '../app/http';

export interface InheritedAiMaterials {frozen?:AiSelectionReceipt|LegacyAiFrozen|null;exclusions?:string[];selectionVersion?:number}

export function useAiCreateMaterials(projectId:string,controller:AbortController,initial:MaterialFilters,initialIds:string[],
  inherited?:InheritedAiMaterials,actorKey=''){
  const reads=useReadScope(controller);
  const api=materialsApi({projectId,get:request,signal:controller.signal,memory:{}});
  const initialDialogLookup=actorKey?readAiSelectionJournal('dialog-filtered',projectId,actorKey):{state:'none' as const};
  const initialDialogJournal=initialDialogLookup.state==='pending'?initialDialogLookup.journal:undefined;
  const initialDialogSnapshot=initialDialogJournal?.snapshot;
  const page=shallowRef<MaterialPage>();
  const filters=shallowRef<MaterialFilters>(initialDialogJournal?materialFiltersFromAiSelection(initialDialogJournal.filters):initial);
  const members=shallowRef(new Set<string>());
  const selected=shallowRef(new Set(initialDialogSnapshot&&'selected' in initialDialogSnapshot
    ?initialDialogSnapshot.selected||[]:initialIds));
  const excluded=shallowRef(new Set(initialDialogSnapshot&&'excluded' in initialDialogSnapshot
    ?initialDialogSnapshot.excluded||[]:inherited?.exclusions));
  const frozen=shallowRef<AiSelectionReceipt|LegacyAiFrozen|undefined>(
    initialDialogSnapshot&&'frozen' in initialDialogSnapshot
      ?initialDialogSnapshot.frozen||undefined:inherited?.frozen||undefined);
  const legacyFrozen=computed(()=>isLegacyAiFrozen(frozen.value));
  const pendingFreeze=ref<AiFilteredSelectionJournal|undefined>(initialDialogJournal);
  const pendingFilterProblem=ref(initialDialogLookup.state==='foreign'||initialDialogLookup.state==='invalid'
    ?initialDialogLookup.message:'');
  const selectionVersion=ref(initialDialogSnapshot?.selection_version??inherited?.selectionVersion??0);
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
  function sameIds(actual:Iterable<string>,expected:string[]){
    const values=[...actual].sort();
    const target=[...expected].sort();
    return values.length===target.length&&values.every((value,index)=>value===target[index]);
  }
  function dialogFilterSnapshotMatches(journal:AiFilteredSelectionJournal){
    const snapshot=journal.snapshot;
    if(!sameAiSelectionFilters(aiSelectionFilters(filters.value),journal.filters))return false;
    if(selectionVersion.value!==(snapshot?.selection_version??0))return false;
    if(!sameIds(selected.value,snapshot?.selected||[]))return false;
    if(!sameIds(excluded.value,snapshot?.excluded||[]))return false;
    const expectedFrozen=snapshot?.frozen??null;
    if((frozen.value?.selection_ref||null)!==(expectedFrozen?.selection_ref||null))return false;
    if((frozen.value?.count??null)!==(expectedFrozen?.count??null))return false;
    if((frozen.value?.repository_revision??null)!==(expectedFrozen?.repository_revision??null))return false;
    return true;
  }
  function acceptFilterReceipt(journal:AiFilteredSelectionJournal,result:AiSelectionReceipt,matched:string[]){
    clearAiSelectionJournal('dialog-filtered',projectId,journal.request_id);
    pendingFreeze.value=undefined;pendingFilterProblem.value='';
    frozen.value=result;selected.value=new Set();excluded.value=new Set();members.value=new Set(matched);
    warning.value='';changed();
  }
  async function verifyPendingFilter(){
    if(busy.value)return;
    const found=readAiSelectionJournal('dialog-filtered',projectId,actorKey);
    if(found.state!=='pending'){
      if(found.state!=='none'){pendingFilterProblem.value=found.message;warning.value=found.message;}
      return;
    }
    const journal=found.journal;pendingFreeze.value=journal;
    await reads.run('freeze',async signal=>{
      let result:AiSelectionReceipt;
      try{
        result=await readAiSelectionReceipt(projectId,journal.request_id,signal);
      }catch(cause){
        if(signal.aborted)throw cause;
        if((cause as {httpStatus?:number}).httpStatus===404)
          throw new Error('冻结结果待核对：暂未找到原冻结回执，原请求仍保留；请稍后再次“核对原冻结”。');
        throw cause;
      }
      if(!filteredJournalMatchesReceipt(journal,result)||!dialogFilterSnapshotMatches(journal))
        throw new Error('原冻结回执属于先前的选择或与保存的请求不一致，未应用；可保留当前选择或放弃原冻结。');
      const matched=await membership(result.selection_ref,page.value?.items.map(row=>row.id)||[],signal);
      return {result,matched};
    },({result,matched})=>{acceptFilterReceipt(journal,result,matched)});
  }
  function discardPendingFilter(){
    if(busy.value)return;
    const found=readAiSelectionJournal('dialog-filtered',projectId,actorKey);
    if(found.state!=='pending')return;
    try{
      clearAiSelectionJournal('dialog-filtered',projectId,found.journal.request_id);
      pendingFreeze.value=undefined;pendingFilterProblem.value='';
      warning.value='已明确放弃原冻结待核对；当前选择仍保留，可重新发起冻结。';
    }catch{warning.value='原冻结待核对记录未能清除，请重新核对。';}
  }
  async function freeze(extras?:{configuration?:AiSelectionConfigSnapshot;reference_ids?:string[]}){
    if(busy.value||!page.value||!canFreeze.value)return;
    const found=readAiSelectionJournal('dialog-filtered',projectId,actorKey);
    if(found.state==='pending'){pendingFreeze.value=found.journal;await verifyPendingFilter();return;}
    if(found.state!=='none'){pendingFilterProblem.value=found.message;warning.value=found.message;return;}
    pendingFreeze.value=undefined;pendingFilterProblem.value='';
    if(frozen.value&&!window.confirm('以当前筛选结果替换已冻结的素材范围？原基线的明确排除与追加将按新筛选重置。'))return;
    const scope=filters.value,revision=page.value.repository_revision!;
    const requestId=newAiSelectionRequestId();
    const journal:AiFilteredSelectionJournal={version:1,kind:'dialog-filtered',operation:'filtered',
      request_id:requestId,project_id:projectId,actor_key:actorKey,
      expected_repository_revision:revision,expected_count:page.value.total,created_at:Date.now(),
      filters:aiSelectionFilters(scope),excluded_image_ids:[],
      snapshot:{frozen:frozen.value??null,selected:[...selected.value],excluded:[...excluded.value],
        selection_version:selectionVersion.value,configuration:extras?.configuration,reference_ids:extras?.reference_ids}};
    await reads.run('freeze',async signal=>{
      saveAiSelectionJournal(journal);
      pendingFreeze.value=journal;
      let result:AiSelectionReceipt;
      try{
        result=await freezeAiMaterialsFiltered(projectId,{request_id:requestId,
          expected_repository_revision:revision,filters:journal.filters,excluded_image_ids:[]},signal);
      }catch(cause){
        if(signal.aborted)throw cause;
        if(isDefiniteAiSelectionRejection(cause)){
          clearAiSelectionJournal('dialog-filtered',projectId,requestId);
          pendingFreeze.value=undefined;
          throw cause;
        }
        try{
          result=await readAiSelectionReceipt(projectId,requestId,signal);
        }catch(readCause){
          if(signal.aborted)throw readCause;
          if((readCause as {httpStatus?:number}).httpStatus===404)
            throw new Error('冻结结果待核对：暂未找到原冻结回执，原请求仍保留；请稍后再次“核对原冻结”。');
          throw readCause;
        }
      }
      if(result.repository_revision!==revision||!filteredJournalMatchesReceipt(journal,result)
        ||!dialogFilterSnapshotMatches(journal))
        throw new Error('原冻结回执与保存的请求身份、范围或版本不一致，未应用；可保留当前选择或放弃原冻结。');
      const matched=await membership(result.selection_ref,page.value?.items.map(row=>row.id)||[],signal);
      return {result,matched};
    },({result,matched})=>{acceptFilterReceipt(journal,result,matched)});
  }
  return {page,frozen,legacyFrozen,selected,excluded,busy,error,count,canFreeze,freezeBlockReason,hasDelta,selectionVersion,
    appliedFilters:filters,pendingFreeze,pendingFilterProblem,isSelected,setSelected,selectPage,unselectPage,clear,input,freeze,load,
    verifyPendingFilter,discardPendingFilter,invalidateEditedDraft:invalidateDraft,nextEditedRequest,finalToken,acceptsFinalReceipt};
}
