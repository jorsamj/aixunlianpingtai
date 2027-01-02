import type {MaterialContext,MaterialFilters,MaterialPage,MaterialDetail} from '../types/materials';
export type AnnotationCounts={total:number;annotated:number;unannotated:number;confirmed_empty:number;unknown:number};
export function materialQuery(filters:MaterialFilters,page:number){
 const q=new URLSearchParams({reader_view:'true',page:String(page),page_size:'48'});
 for(const [key,value] of Object.entries(filters)){
  const parameter=key==='labels'?'label':key;
  if(Array.isArray(value)){
   for(const item of value)if(typeof item==='string'&&item.trim())q.append(parameter,item.trim());
  }else if(typeof value==='string'&&value.trim())q.append(parameter,value.trim());
 }
 return q;
}
export function materialMediaUrl(value:unknown,project:string,id:string,kind:'thumbnail'|'content') {if(typeof value!=='string')return '';const expected=`/api/v61/projects/${encodeURIComponent(project)}/materials/${encodeURIComponent(id)}/content`;try{const u=new URL(value,'https://material.invalid');if(u.origin!=='https://material.invalid'||u.hash||!([expected+(kind==='thumbnail'?'/thumbnail':'')].concat(kind==='thumbnail'?[`/api/v62/projects/${encodeURIComponent(project)}/training-materials/${encodeURIComponent(id)}/thumbnail`]:[])).includes(u.pathname))return '';return u.pathname+u.search}catch{return ''}}
export function materialsApi(context:MaterialContext){
 const base=`/api/v61/projects/${encodeURIComponent(context.projectId)}/materials`;
 function identity(value:{ok:boolean;project_id:string}){
  if(!value?.ok||value.project_id!==context.projectId)throw new Error('素材响应项目身份不一致');
 }
 async function list(filters:MaterialFilters,page:number,signal:AbortSignal){
  const result=await context.get<MaterialPage>(`${base}?${materialQuery(filters,page)}`,{signal});
  identity(result);
  if(!Array.isArray(result.items)||result.page!==page||result.items.some(row=>!row.id)||new Set(result.items.map(row=>row.id)).size!==result.items.length)
   throw new Error('素材列表响应无效');
  return result;
 }
 async function listAtOrBefore(filters:MaterialFilters,page:number,signal:AbortSignal){
  try{return await list(filters,page,signal)}
  catch(cause){
   // The numbered repository contract returns the last available page on this specific 400.
   const error=cause as {httpStatus?:number;message?:string};
   const end=/^page (\d+) exceeds total_pages (\d+)$/.exec(error.message||'');
   const last=Number(end?.[2]);
   if(signal.aborted||error.httpStatus!==400||Number(end?.[1])!==page||!Number.isSafeInteger(last)||last<1||last>=page)throw cause;
   return list(filters,last,signal);
  }
 }
 async function filteredRevision(filters:MaterialFilters,signal:AbortSignal,expectedRevision?:number){
  const parameters=materialQuery(filters,1);
  for(const key of ['reader_view','page','page_size'])parameters.delete(key);
  parameters.set('narrow','true');parameters.set('limit','1');
  if(expectedRevision!==undefined)parameters.set('expected_revision',String(expectedRevision));
  const result=await context.get<{total:number;repository_revision:number}>(`${base}/ids?${parameters}`,{signal});
  if(!Number.isSafeInteger(result.total)||!Number.isSafeInteger(result.repository_revision))
   throw new Error('无法核对筛选范围版本，请刷新素材');
  if(expectedRevision!==undefined&&result.repository_revision!==expectedRevision)
   throw new Error('素材列表修订已变化，请刷新后重新全选');
  return result;
 }
 async function annotationCounts(filters:MaterialFilters,signal:AbortSignal){
  const parameters=materialQuery(filters,1);
  for(const key of ['reader_view','page','page_size'])parameters.delete(key);
  const result=await context.get<AnnotationCounts>(`${base}/annotation-counts?${parameters}`,{signal});
  if(!result||!['total','annotated','unannotated','confirmed_empty','unknown'].every(key=>Number.isSafeInteger(result[key as keyof AnnotationCounts])))
   throw new Error('素材标注统计响应无效');
  return result;
 }
 async function statusCounts(signal:AbortSignal){
  const result=await context.get<{total:number;annotated:number;boxes:number;unprocessed:number;processed:number;revision:number}>(`${base}/status-counts`,{signal});
  if(!result||!['total','annotated','boxes','unprocessed','processed'].every(key=>Number.isSafeInteger((result as Record<string,unknown>)[key])))throw new Error('素材统计响应无效');
  return result;
 }
 async function detail(id:string,signal:AbortSignal){
  const result=await context.get<MaterialDetail>(`/api/projects/${encodeURIComponent(context.projectId)}/annotations/${encodeURIComponent(id)}?reader_view=true`,{signal});
  identity(result);
  if(result.image?.id!==id||!Array.isArray(result.annotation?.boxes))throw new Error('素材详情身份不一致');
  return result;
 }
 return {list,listAtOrBefore,filteredRevision,detail,statusCounts,annotationCounts};
}
