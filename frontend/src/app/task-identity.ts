/** Shared identity contract for storage-import task responses.
 *  The formal API always returns a non-empty task_id, owning project_id and
 *  kind MATERIAL_IMPORT; the page and shared cache observation must agree. */
export function isMaterialImportTask(value:unknown,projectId:string,expectedTaskId?:string){
  if(!value||typeof value!=='object')return false;
  const record=value as Record<string,unknown>;
  const taskId=typeof record.task_id==='string'?record.task_id:'';
  return !!taskId.trim()&&record.project_id===projectId&&record.kind==='MATERIAL_IMPORT'&&
    (expectedTaskId===undefined||taskId===expectedTaskId);
}
