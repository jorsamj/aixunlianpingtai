import {request} from '../app/http';
import type {MaterialBox,MaterialFilters} from '../types/materials';
import type {AiTask} from '../types/ai-tasks';

export interface AiCreateModel {id:string;name?:string;model_name?:string;provider_type?:string;provider_adapter?:string;enabled?:boolean;prompt_template_id?:string;default_for_annotation?:boolean;annotation_prompt_template?:string;wevisone_label_queries?:Record<string,string>}
export interface AiCreatePrompt {id:string;name:string;prompt?:string;enabled?:boolean;version?:number;model_config_id?:string;labels?:string[]}
export interface AiCreateBody {
  image_ids:string[];selection_ref?:string;excluded_image_ids?:string[];source_batch_id?:string;
  labels_text:string;reference_image_ids:string[];threshold:number;overwrite:boolean;task_name:string;
  model_config_id:string;prompt_template_id:string|null;prompt_override:string;business_instruction:string;
  request_id?:string;
}
export interface SelectionInput {image_ids:string[];previous_ref?:string;excluded_image_ids:string[]}
export const AI_SELECTION_REQUEST_TYPE='ai_annotation_material_selection_v61';
export type AiSelectionMode='filtered'|'edited';
export interface AiSelectionFilters {
  query?:string;
  labels?:string[];
  annotation_state?:string|null;
  sample_kind?:'positive'|'negative'|'all'|null;
  storage_source_id?:string[];
  processing_status?:string|null;
  annotated?:boolean|null;
  source_batch_id?:string|null;
  quality_status?:string|null;
  created_from?:string|null;
  created_to?:string|null;
  dataset_id?:string|null;
}
export interface AiSelectionReceipt {
  version?:number;
  request_type?:string;
  request_id:string;
  project_id:string;
  selection_ref:string;
  count:number;
  repository_revision:number;
  state_counts:Record<string,number>;
  sha256?:string;
  mode?:AiSelectionMode;
  filters?:AiSelectionFilters;
  excluded_count?:number;
  effective_count?:number;
  candidate_count?:number;
  previous_ref?:string;
  baseline_revision?:number;
  baseline_sha256?:string;
  added_count?:number;
  added_sha256?:string;
  excluded_sha256?:string;
}
export interface LegacyAiFrozen {selection_ref:string;count:number;repository_revision:number}
export interface AiFilteredSelectionRequest {
  request_id:string;
  expected_repository_revision:number;
  filters:AiSelectionFilters;
  excluded_image_ids?:string[];
}
export interface AiEditedSelectionRequest {
  request_id:string;
  expected_repository_revision:number;
  previous_ref:string;
  added_image_ids?:string[];
  excluded_image_ids?:string[];
}
interface Summary {count:number;state_counts:Record<string,number>;repository_revision:number}
export interface CreatePreview {
  image:{id:string;filename:string;width:number;height:number;url?:string};boxes:MaterialBox[];
  preview_only:boolean;latency_ms:number;baseline?:{boxes?:MaterialBox[]};model?:string;diagnostics?:unknown;
}
const root=(project:string)=>`/api/v60/projects/${encodeURIComponent(project)}`;
const v61root=(project:string)=>`/api/v61/projects/${encodeURIComponent(project)}`;
function post<T>(url:string,body:unknown,signal?:AbortSignal){
  return request<T>(url,{method:'POST',body:JSON.stringify(body),signal});
}
function safeCount(value:unknown):value is number{return typeof value==='number'&&Number.isSafeInteger(value)&&value>=0}
export function newAiSelectionRequestId(){
  if(typeof crypto.randomUUID==='function')return crypto.randomUUID();
  const bytes=crypto.getRandomValues(new Uint8Array(16));
  bytes[6]=(bytes[6]&0x0f)|0x40;bytes[8]=(bytes[8]&0x3f)|0x80;
  const hex=Array.from(bytes,value=>value.toString(16).padStart(2,'0')).join('');
  return `${hex.slice(0,8)}-${hex.slice(8,12)}-${hex.slice(12,16)}-${hex.slice(16,20)}-${hex.slice(20)}`;
}
export function checkedAiSelectionReceipt(project:string,value:unknown,requestId?:string,mode?:AiSelectionMode):AiSelectionReceipt{
  const receipt=value as Partial<AiSelectionReceipt>|null;
  if(!receipt||typeof receipt!=='object'||receipt.project_id!==project
    ||typeof receipt.selection_ref!=='string'||!receipt.selection_ref
    ||typeof receipt.request_id!=='string'||!receipt.request_id
    ||!safeCount(receipt.count)||receipt.count<1
    ||!safeCount(receipt.repository_revision)
    ||!receipt.state_counts||typeof receipt.state_counts!=='object'
    ||Object.values(receipt.state_counts).some(total=>!safeCount(total))
    ||Object.values(receipt.state_counts).reduce((a,b)=>a+b,0)!==receipt.count)throw new Error('素材冻结回执身份或计数无效');
  if(receipt.version!==1||receipt.request_type!==AI_SELECTION_REQUEST_TYPE
    ||(receipt.mode!=='filtered'&&receipt.mode!=='edited')
    ||!receipt.filters||typeof receipt.filters!=='object'||Array.isArray(receipt.filters)
    ||typeof receipt.sha256!=='string'||!/^[a-f0-9]{64}$/.test(receipt.sha256))throw new Error('素材冻结回执版本或完整身份无效');
  if(receipt.mode==='edited'&&(typeof receipt.previous_ref!=='string'||!receipt.previous_ref))throw new Error('素材冻结回执缺少原基线');
  if(requestId&&receipt.request_id!==requestId)throw new Error('素材冻结回执请求身份不一致');
  if(mode&&receipt.mode!==mode)throw new Error('素材冻结回执模式不一致');
  return receipt as AiSelectionReceipt;
}
export function isAiSelectionReceipt(project:string,value:unknown):value is AiSelectionReceipt{
  try{const receipt=checkedAiSelectionReceipt(project,value);return typeof receipt.request_id==='string'&&!!receipt.request_id}catch{return false}
}
export function isLegacyAiFrozen(value:unknown):value is LegacyAiFrozen{
  if(!value||typeof value!=='object'||Array.isArray(value))return false;
  if(Object.keys(value).sort().join(',')!=='count,repository_revision,selection_ref')return false;
  const legacy=value as Partial<LegacyAiFrozen>;
  return typeof legacy.selection_ref==='string'&&!!legacy.selection_ref
    &&safeCount(legacy.count)&&legacy.count!>0&&safeCount(legacy.repository_revision);
}
export function aiSelectionFilters(filters:MaterialFilters & {annotated?:boolean}):AiSelectionFilters{
  const labels=[...new Set([...(filters.labels||[]),...(filters.label?.trim()?[filters.label.trim()]:[])])].filter(Boolean);
  const out:AiSelectionFilters={};
  if(filters.query.trim())out.query=filters.query.trim();
  if(labels.length)out.labels=labels;
  if(filters.annotation_state)out.annotation_state=filters.annotation_state;
  if(filters.sample_kind)out.sample_kind=filters.sample_kind as AiSelectionFilters['sample_kind'];
  if(filters.storage_source_id.trim())out.storage_source_id=[filters.storage_source_id.trim()];
  for(const key of ['processing_status','source_batch_id','quality_status','created_from','created_to','dataset_id'] as const){
    const value=filters[key];if(typeof value==='string'&&value.trim())out[key]=value.trim();
  }
  if(typeof filters.annotated==='boolean')out.annotated=filters.annotated;
  return out;
}
export async function freezeAiMaterialsFiltered(project:string,requestValue:AiFilteredSelectionRequest,signal:AbortSignal){
  const body={mode:'filtered' as const,...requestValue};
  const result=await post<AiSelectionReceipt>(v61root(project)+'/annotation-selections',body,signal);
  return checkedAiSelectionReceipt(project,result,requestValue.request_id,'filtered');
}
export async function freezeAiMaterialsEdited(project:string,requestValue:AiEditedSelectionRequest,signal:AbortSignal){
  const body={mode:'edited' as const,...requestValue};
  const result=await post<AiSelectionReceipt>(v61root(project)+'/annotation-selections',body,signal);
  const receipt=checkedAiSelectionReceipt(project,result,requestValue.request_id,'edited');
  if(receipt.previous_ref&&receipt.previous_ref!==requestValue.previous_ref)throw new Error('素材冻结回执基线不一致');
  if(receipt.repository_revision!==requestValue.expected_repository_revision)throw new Error('素材冻结回执版本不一致');
  return receipt;
}
export async function readAiSelectionReceipt(project:string,requestId:string,signal:AbortSignal){
  const result=await request<AiSelectionReceipt>(v61root(project)+'/annotation-selections/by-request/'+encodeURIComponent(requestId),{signal,cache:'no-store'});
  return checkedAiSelectionReceipt(project,result,requestId);
}
export function aiCreateInputs(signal:AbortSignal){
  return Promise.all([
    request<{items:AiCreateModel[]}>('/api/v35/model-configs',{signal}),
    request<{items:AiCreatePrompt[]}>('/api/v35/prompt-templates',{signal}),
  ]);
}
export function renderAiPrompt(input:{prompt:string;labels:{code:string;display_name_zh:string}[];image_width:number;image_height:number;business_instruction:string},signal:AbortSignal){
  return post<{rendered_prompt:string}>('/api/v35/prompt-templates/preview',input,signal);
}
export async function freezeAiMaterials(project:string,filters:{query:string;labels:string[];annotation_state:string|null},current:SelectionInput,signal:AbortSignal){
  const result=await post<Summary&{selection_ref:string}>(root(project)+'/annotation-selections',{...filters,...current},signal);
  if(!result.selection_ref||!Number.isSafeInteger(result.count)||result.count<1)throw new Error('未取得有效的冻结范围');
  return result;
}
export function summarizeAiMaterials(project:string,current:SelectionInput,signal:AbortSignal){
  return post<Summary>(root(project)+'/annotation-selections/summary',current,signal);
}
export async function aiMaterialMembership(project:string,ref:string,ids:string[],signal:AbortSignal){
  const result=await post<{items:string[]}>(root(project)+'/annotation-selections/membership',{selection_ref:ref,image_ids:ids},signal);
  if(!Array.isArray(result.items)||result.items.some(id=>!ids.includes(id)))throw new Error('冻结范围成员响应无效');
  return result.items;
}
export async function previewAiImage(project:string,body:AiCreateBody,id:string,signal:AbortSignal){
  const {labels_text,model_config_id,prompt_template_id,prompt_override,business_instruction,threshold,reference_image_ids,overwrite}=body;
  const result=await request<CreatePreview>(root(project)+'/annotation-preview',{method:'POST',signal,
    body:JSON.stringify({image_ids:[id],labels_text,model_config_id,prompt_template_id,prompt_override,business_instruction,
      threshold,overwrite,...(reference_image_ids.length?{reference_image_ids}:{})})},190000);
  if(result.preview_only!==true||result.image?.id!==id||!Array.isArray(result.boxes))throw new Error('试跑结果与所选素材不一致');
  return result;
}
function checkedTask(task:AiTask,project:string){
  if(!task.id||task.project_id!==project)throw new Error('创建回执任务或项目身份不一致');
  return task;
}
export async function createAiTask(project:string,body:AiCreateBody){
  return checkedTask(await post<AiTask>(root(project)+'/annotation-tasks',body),project);
}
export async function readAiCreateReceipt(project:string,id:string,signal:AbortSignal){
  return checkedTask(await request<AiTask>(root(project)+'/annotation-tasks/by-request/'+encodeURIComponent(id),{signal,cache:'no-store'}),project);
}
