import {request} from '../app/http';

export interface UploadBatchReceipt {
  id: string;
  project_id?: string;
  upload_request_status?: string;
  upload_request_error?: string | null;
  upload_material_total?: number;
  upload_elapsed_seconds?: number;
  items?: {image_id?: string; image?: {id?: string; filename?: string}; missing?: boolean}[];
  upload_failed?: {name?: string; filename?: string; reason?: string}[];
  upload_request_manifest?: unknown[];
}

export async function getUploadBatchReceipt(
  projectId: string, requestId: string, signal: AbortSignal,
) {
  const receipt=await request<UploadBatchReceipt>(
    `/api/v55/projects/${encodeURIComponent(projectId)}/upload-batches/${encodeURIComponent(requestId)}`,
    {signal},
  );
  if(receipt?.id!==requestId||(receipt.project_id!=null&&receipt.project_id!==projectId))
    throw new Error('上传批次回执与原请求身份不一致');
  if(!receipt.upload_request_status&&!Array.isArray(receipt.items))
    throw new Error('上传批次回执缺少状态和素材明细');
  return receipt;
}

export function projectLabels(projectId: string, signal: AbortSignal) {
  return request<{
    id?: string;
    labels?: {code: string; display_name?: string; name?: string}[];
    project?: {id: string; labels?: {code: string; display_name?: string; name?: string}[]};
  }>(`/api/projects/${encodeURIComponent(projectId)}`, {signal});
}
