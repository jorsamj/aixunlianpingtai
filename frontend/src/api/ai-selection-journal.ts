import type {MaterialFilters} from '../types/materials';
import {
  AI_SELECTION_REQUEST_TYPE,type AiSelectionFilters,type AiSelectionReceipt,type LegacyAiFrozen,
} from './ai-annotation-create';

export type AiSelectionJournalKind='materials-filtered'|'dialog-filtered'|'edited';
export interface AiSelectionConfigSnapshot {
  name:string;model:string;template:string;labels:string[];
  threshold:number|undefined;overwrite:boolean;prompt:string;instruction:string;
}
export interface AiSelectionJournalBase {
  version:1;
  kind:AiSelectionJournalKind;
  operation:'filtered'|'edited';
  request_id:string;
  project_id:string;
  actor_key:string;
  expected_repository_revision:number;
  expected_count:number;
  created_at:number;
}
export interface AiFilteredSelectionJournal extends AiSelectionJournalBase {
  kind:'materials-filtered'|'dialog-filtered';
  operation:'filtered';
  filters:AiSelectionFilters;
  excluded_image_ids:string[];
  snapshot?:{
    frozen?:AiSelectionReceipt|LegacyAiFrozen|null;
    selected?:string[];
    excluded?:string[];
    selection_version?:number;
    configuration?:AiSelectionConfigSnapshot;
    reference_ids?:string[];
    materials?:{
      excluded_items:string[];
      selection_revision:number;
      result_total:number;
    };
  };
}
export interface AiEditedSelectionJournal extends AiSelectionJournalBase {
  kind:'edited';
  operation:'edited';
  previous_ref:string;
  added_image_ids:string[];
  excluded_image_ids:string[];
  selection_version:number;
  baseline:AiSelectionReceipt;
  configuration?:AiSelectionConfigSnapshot;
  reference_ids?:string[];
}
export type AiSelectionJournal=AiFilteredSelectionJournal|AiEditedSelectionJournal;
export type AiSelectionJournalLookupFor<T extends AiSelectionJournal>=
  |{state:'none'}
  |{state:'pending';journal:T}
  |{state:'foreign';message:string}
  |{state:'invalid';message:string}
export type AiSelectionJournalLookup=AiSelectionJournalLookupFor<AiSelectionJournal>

const UUID4=/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const verifiedReceipts=new Set<string>();
function verifiedKey(projectId:string,selectionRef:string){return projectId+'\0'+selectionRef}
export function rememberVerifiedSelectionReceipt(projectId:string,selectionRef:string){
  verifiedReceipts.add(verifiedKey(projectId,selectionRef));
}
export function hasVerifiedSelectionReceipt(projectId:string,selectionRef:string){
  return verifiedReceipts.has(verifiedKey(projectId,selectionRef));
}
function journalKey(kind:AiSelectionJournalKind,projectId:string){
  return 'ai-selection-journal-v61:'+kind+':'+encodeURIComponent(projectId);
}
function integer(value:unknown):value is number{return typeof value==='number'&&Number.isSafeInteger(value)&&value>=0}
function strings(value:unknown,max:number):value is string[]{
  return Array.isArray(value)&&value.length<=max&&new Set(value).size===value.length
    &&value.every(item=>typeof item==='string'&&!!item&&item.length<=256);
}
function validJournal(value:unknown,kind:AiSelectionJournalKind,projectId:string):value is AiSelectionJournal{
  if(!value||typeof value!=='object'||Array.isArray(value))return false;
  const entry=value as Partial<AiSelectionJournal>&Record<string,unknown>;
  if(entry.version!==1||entry.kind!==kind||entry.project_id!==projectId
    ||typeof entry.request_id!=='string'||!UUID4.test(entry.request_id)
    ||typeof entry.actor_key!=='string'||!entry.actor_key
    ||!integer(entry.expected_repository_revision)||!integer(entry.expected_count)||entry.expected_count<1
    ||typeof entry.created_at!=='number'||!Number.isFinite(entry.created_at))return false;
  if(kind==='edited'){
    return entry.operation==='edited'&&typeof entry.previous_ref==='string'&&!!entry.previous_ref
      &&strings(entry.added_image_ids,50000)&&strings(entry.excluded_image_ids,10000)
      &&integer(entry.selection_version)
      &&!!entry.baseline&&typeof entry.baseline==='object'&&!Array.isArray(entry.baseline)
      &&(entry.baseline as AiSelectionReceipt).selection_ref===entry.previous_ref;
  }
  if(!entry.filters||typeof entry.filters!=='object'||Array.isArray(entry.filters)
    ||!strings(entry.excluded_image_ids,10000))return false;
  if(kind==='materials-filtered'){
    const snap=(entry as {snapshot?:unknown}).snapshot;
    const materialSnapshot=(snap&&typeof snap==='object'&&!Array.isArray(snap)
      ?(snap as {materials?:unknown}).materials:undefined) as
      {excluded_items?:unknown;selection_revision?:unknown;result_total?:unknown}|undefined;
    if(!materialSnapshot||typeof materialSnapshot!=='object'||Array.isArray(materialSnapshot)
      ||!strings(materialSnapshot.excluded_items,10000)||!integer(materialSnapshot.selection_revision)
      ||!integer(materialSnapshot.result_total))return false;
  }
  return true;
}
export function aiSelectionJournalKey(kind:AiSelectionJournalKind,projectId:string){return journalKey(kind,projectId)}
export function readAiSelectionJournal(kind:'edited',projectId:string,actorKey:string):AiSelectionJournalLookupFor<AiEditedSelectionJournal>;
export function readAiSelectionJournal(kind:'materials-filtered'|'dialog-filtered',projectId:string,actorKey:string):AiSelectionJournalLookupFor<AiFilteredSelectionJournal>;
export function readAiSelectionJournal(kind:AiSelectionJournalKind,projectId:string,actorKey:string):AiSelectionJournalLookup{
  let raw:string|null;
  try{raw=localStorage.getItem(journalKey(kind,projectId))}catch{return {state:'invalid',message:'浏览器无法读取待核冻结记录，请恢复存储后重试。'}}
  if(!raw)return {state:'none'};
  let value:unknown;
  try{value=JSON.parse(raw)}catch{return {state:'invalid',message:'待核冻结记录损坏，未发送新的冻结请求。'}}
  if(!validJournal(value,kind,projectId))
    return {state:'invalid',message:'待核冻结记录不完整，未发送新的冻结请求。'};
  if(!actorKey||value.actor_key!==actorKey)
    return {state:'foreign',message:'此项目有其他操作者尚未核验的冻结记录，请由原操作者核对。'};
  return {state:'pending',journal:value};
}
export function saveAiSelectionJournal(journal:AiSelectionJournal):void{
  let raw:string;
  try{raw=JSON.stringify(journal)}catch{throw new Error('无法保存本次冻结请求的恢复身份，未发送冻结请求。')}
  try{
    localStorage.setItem(journalKey(journal.kind,journal.project_id),raw);
    if(localStorage.getItem(journalKey(journal.kind,journal.project_id))!==raw)
      throw new Error('write not readable');
  }catch{throw new Error('无法保存本次冻结请求的恢复身份，未发送冻结请求。')}
}
export function clearAiSelectionJournal(kind:AiSelectionJournalKind,projectId:string,requestId:string):void{
  const key=journalKey(kind,projectId);
  try{
    const raw=localStorage.getItem(key);
    if(raw!==null){
      const value=JSON.parse(raw) as Partial<AiSelectionJournal>;
      if(value.request_id!==requestId)throw new Error('pending changed');
      localStorage.removeItem(key);
      if(localStorage.getItem(key)!==null)throw new Error('clear failed');
    }
  }catch{throw new Error('冻结回执已核验，但原冻结请求记录未能清除，请重新核对。')}
}
function filterView(filters:AiSelectionFilters|undefined){
  const value=filters||{};
  const key=(input:string|undefined|null)=>typeof input==='string'&&input.trim()?input.trim().toLowerCase():null;
  return {
    query:typeof value.query==='string'?value.query.trim():'',
    labels:[...new Set((value.labels||[]).map(item=>String(item).trim()).filter(Boolean))].sort(),
    annotation_state:key(value.annotation_state),
    sample_kind:key(value.sample_kind),
    storage_source_id:[...new Set((value.storage_source_id||[]).map(item=>String(item).trim()).filter(Boolean))].sort(),
    processing_status:key(value.processing_status),
    annotated:typeof value.annotated==='boolean'?value.annotated:null,
    source_batch_id:key(value.source_batch_id),
    quality_status:key(value.quality_status),
    created_from:typeof value.created_from==='string'&&value.created_from?value.created_from:null,
    created_to:typeof value.created_to==='string'&&value.created_to?value.created_to:null,
    dataset_id:key(value.dataset_id),
  };
}
export function sameAiSelectionFilters(left:AiSelectionFilters|undefined,right:AiSelectionFilters|undefined){
  return JSON.stringify(filterView(left))===JSON.stringify(filterView(right));
}
export function filteredJournalMatchesReceipt(journal:AiFilteredSelectionJournal,receipt:AiSelectionReceipt){
  return receipt.version===1&&receipt.request_type===AI_SELECTION_REQUEST_TYPE
    &&receipt.project_id===journal.project_id&&receipt.request_id===journal.request_id
    &&receipt.mode==='filtered'&&receipt.repository_revision===journal.expected_repository_revision
    &&receipt.count===journal.expected_count
    &&receipt.excluded_count===journal.excluded_image_ids.length
    &&receipt.effective_count===journal.expected_count-journal.excluded_image_ids.length
    &&sameAiSelectionFilters(receipt.filters,journal.filters);
}
export function editedJournalMatchesReceipt(journal:AiEditedSelectionJournal,receipt:AiSelectionReceipt){
  return receipt.version===1&&receipt.request_type===AI_SELECTION_REQUEST_TYPE
    &&receipt.project_id===journal.project_id&&receipt.request_id===journal.request_id
    &&receipt.mode==='edited'&&receipt.repository_revision===journal.expected_repository_revision
    &&receipt.count===journal.expected_count&&receipt.previous_ref===journal.previous_ref
    &&receipt.baseline_sha256===journal.baseline.sha256
    &&receipt.baseline_revision===journal.baseline.repository_revision
    &&receipt.added_count===journal.added_image_ids.length
    &&receipt.excluded_count===journal.excluded_image_ids.length;
}
export function materialFiltersFromAiSelection(filters:AiSelectionFilters):MaterialFilters{
  return {
    query:filters.query||'',labels:[...(filters.labels||[])],
    annotation_state:filters.annotation_state||'',sample_kind:filters.sample_kind||'',
    processing_status:filters.processing_status||'',quality_status:filters.quality_status||'',
    storage_source_id:(filters.storage_source_id||[])[0]||'',source_batch_id:filters.source_batch_id||'',
    created_from:filters.created_from||'',created_to:filters.created_to||'',dataset_id:filters.dataset_id||'',
  };
}
export function isDefiniteAiSelectionRejection(error:unknown){
  const status=(error as {httpStatus?:number}|null)?.httpStatus;
  return typeof status==='number'&&status>=400&&status<500&&![408,425,429].includes(status);
}
