import {withRequestDeadline} from '../../../static/modules/api.js';
import {login,request,requestText} from '../app/http.ts';
import {digestHex,sha256Bytes} from './file-digest.ts';

type InferenceParams={imgsz:number;confidence:number;iou:number;device?:string};
type PublishedEvidence={published:boolean;legacy:boolean};

export type EvaluationModel={
  asset_id:string;label:string;sha256:string;nc:number;source:string;verification_method:string;
  names:{class_id:number;name:string}[];
};

export type EvaluationSample={
  sample_id:string;dataset_id:string;filename:string;sha256:string;size_bytes:number;
  width:number;height:number;content_type?:string;storage_ref?:string;
};

export type EvaluationRun={
  run_id:string;task_id:string;asset_id:string;label:string;model_sha256:string;
  params:InferenceParams;status:string;attempt?:number;plan_digest?:string;
  category_mapping?:{unsupported_categories:string[]};
  summary?:{
    sample_count:number;processed_count:number;failed_count:number;detection_count:number;
    total_ms:number|null;phases_measured:boolean|null;
    evidence:PublishedEvidence&{valid:boolean;result_digest?:string;code?:string};
  };
};

export type EvaluationBatch={
  batch_id:string;project_id:string;name:string;dataset_id:string;sample_count:number;
  samples:EvaluationSample[];runs:EvaluationRun[];status:string;created_at:string;
  idempotency_key?:string;mode?:string;reviewed_sample_count?:number;
};

export type EvaluationResult={
  sample_id:string;status:string;error?:string;image_sha256?:string;model_sha256?:string;
  width?:number;height?:number;asset_id?:string;params?:InferenceParams;
  execution_attempt?:number;plan_digest?:string;detection_count?:number;inference_ms?:number;
  detections?:{class_id:number;class_name:string;confidence:number;xyxy:[number,number,number,number]}[];
};

export type EvaluationResultPage={
  ok:true;run_id:string;page:number;page_size:number;offset:number;total:number;
  has_next:boolean;has_previous:boolean;evidence:PublishedEvidence;items:EvaluationResult[];
};

export type EvaluationCreate={
  name:string;dataset_id:string;samples:EvaluationSample[];idempotency_key:string;
  runs:({asset_id:string}&InferenceParams)[];categories?:string[];mode?:'review';
};

type EvaluationMetricReportSummary={
  report_id:string;created_at?:string;range?:string;categories?:string[];
  gt_sample_count?:number;report_digest?:string;map50?:(number|null)[];
};

type EvaluationMetricRun={
  run?:{run_id:string;label:string;imgsz:number};
  coverage?:{status?:string;evaluated_samples?:number;failed_samples?:number;frozen_samples?:number};
  map50?:number|null;map50_95?:number|null;precision?:number|null;recall?:number|null;
  f1?:number|null;tp?:number|null;fp?:number|null;fn?:number|null;
  per_category?:Record<string,{
    gt_count?:number;tp?:number;fp?:number;fn?:number;
    precision?:number|null;recall?:number|null;ap50?:number|null;
  }>;
};

export type EvaluationMetricReport={
  report_id:string;created_at?:string;report_digest?:string;evidence_status?:string;
  scope?:{range?:string;categories?:string[];excluded_categories?:string[]};
  protocol?:{working_confidence?:number;ap_confidence?:number;match_iou?:number;policy_version?:string};
  gt_sample_count?:number;comparison_sample_count?:number;total_frozen_samples?:number;
  individual_metrics?:EvaluationMetricRun[];comparable_metrics?:EvaluationMetricRun[];
};

type ModelsResponse={
  ok:true;items:EvaluationModel[];
  limits:{img_sizes:number[];max_runs:number;defaults:InferenceParams};
};
type UploadResponse={
  ok:true;dataset_id:string;accepted:EvaluationSample[];rejected:{filename:string;error:string}[];
};
type HistoryResponse={ok:true;items:EvaluationBatch[];next_cursor:string|null;total:number};
type CreateResponse={
  ok:true;batch:EvaluationBatch;tasks:{task_id:string;plan_digest:string}[];replayed:boolean;
};
type CancelResponse={ok:true;cancelled:number}|{ok:true;run_id:string;status:'cancelling';already_requested:boolean};

// The upload owner admits at most 20 MiB per image; cap preview allocation at that boundary.
const maxSampleBytes=20*1024*1024;
const sha256=/^[a-f0-9]{64}$/i;
const segment=encodeURIComponent;
const identityError=(mutation=false)=>Object.assign(new Error('评测响应的身份与原请求不一致。'),{
  code:'MOTHER_EVAL_RESPONSE_IDENTITY',
  outcome:mutation?'UNKNOWN':undefined,
});

async function verifiedImage(url:string,sample:EvaluationSample,signal?:AbortSignal):Promise<Blob>{
  const {size_bytes:size,sha256:digest}=sample;
  if(!Number.isSafeInteger(size)||size<=0||size>maxSampleBytes||!sha256.test(digest))
    throw new Error('冻结图片缺少有效的字节长度或摘要。');

  return await withRequestDeadline(async (requestSignal:AbortSignal)=>{
    const response=await fetch(url,{signal:requestSignal,credentials:'same-origin',cache:'no-store'});
    if(!response.ok){
      await response.body?.cancel().catch(()=>{});
      if(response.status===401)login();
      throw Object.assign(new Error(`评测图片读取失败（HTTP ${response.status}）`),{httpStatus:response.status});
    }
    // The sample owner derives its MIME type by decoding the bytes. The image
    // endpoint's FileResponse may instead infer a type from the upload filename.
    const type=(sample.content_type||response.headers.get('Content-Type'))?.split(';',1)[0].trim().toLowerCase();
    if(!type||!/^image\/[a-z0-9.+-]+$/.test(type)||type==='image/svg+xml'){
      await response.body?.cancel().catch(()=>{});
      throw new Error('评测图片响应缺少有效的栅格图片类型。');
    }
    const reader=response.body?.getReader();
    if(!reader)throw new Error('评测图片没有返回字节。');
    const bytes=new Uint8Array(size);
    let cursor=0;
    try{
      while(true){
        const {done,value}=await reader.read();
        if(done)break;
        if(cursor+value.byteLength>size)throw new Error('评测图片字节长度与冻结记录不一致。');
        bytes.set(value,cursor);
        cursor+=value.byteLength;
      }
    }finally{
      void reader.cancel().catch(()=>{});
      reader.releaseLock();
    }
    if(cursor!==size)throw new Error('评测图片字节长度与冻结记录不一致。');
    if(digestHex(await sha256Bytes(bytes.buffer))!==digest.toLowerCase())
      throw new Error('评测图片摘要与冻结记录不一致。');
    return new Blob([bytes],{type});
  },{signal});
}

export function motherModelEvaluation(projectId:string){
  const base=`/api/v62/projects/${segment(projectId)}/mother-model-evaluations`;
  const batchPath=(batchId:string)=>`${base}/${segment(batchId)}`;
  const runPath=(batchId:string,runId:string)=>`${batchPath(batchId)}/runs/${segment(runId)}`;
  const samplePath=(datasetId:string)=>`${base}/datasets/${segment(datasetId)}/samples`;

  return {
    models:(signal?:AbortSignal)=>request<ModelsResponse>(`${base}/models`,{signal}),
    async history(cursor='',signal?:AbortSignal){
      const path=cursor?`${base}?${new URLSearchParams({cursor})}`:base;
      const result=await request<HistoryResponse>(path,{signal});
      if(result.ok!==true||!Array.isArray(result.items)||result.items.some(row=>row?.project_id!==projectId))
        throw identityError();
      return result;
    },
    async batch(batchId:string,signal?:AbortSignal){
      const {ok,batch}=await request<{ok:true;batch:EvaluationBatch}>(batchPath(batchId),{signal});
      if(ok!==true||batch?.project_id!==projectId||batch.batch_id!==batchId)throw identityError();
      return batch;
    },
    async upload(datasetId:string,files:readonly File[],signal?:AbortSignal){
      const form=new FormData();
      for(const file of files)form.append('files',file);
      const result=await request<UploadResponse>(samplePath(datasetId),{method:'POST',body:form,signal},180_000);
      if(result.ok!==true||result.dataset_id!==datasetId||!Array.isArray(result.accepted)
        ||result.accepted.some(row=>row?.dataset_id!==datasetId))throw identityError(true);
      return result;
    },
    async create(payload:EvaluationCreate,signal?:AbortSignal){
      const result=await request<CreateResponse>(base,{method:'POST',body:JSON.stringify(payload),signal});
      if(result.ok!==true||result.batch?.project_id!==projectId||!result.batch.batch_id
        ||result.batch.dataset_id!==payload.dataset_id||result.batch.idempotency_key!==payload.idempotency_key)
        throw identityError(true);
      return result;
    },
    async results(batchId:string,run:EvaluationRun,page:number,pageSize:number,signal?:AbortSignal){
      const query=new URLSearchParams({page:String(page),page_size:String(pageSize)});
      const result=await request<EvaluationResultPage>(`${runPath(batchId,run.run_id)}/samples?${query}`,{signal});
      if(result.ok!==true||result.run_id!==run.run_id||result.page!==page||result.page_size!==pageSize
        ||result.offset!==(page-1)*pageSize||!Array.isArray(result.items)
        ||typeof result.evidence?.published!=='boolean'||typeof result.evidence?.legacy!=='boolean')
        throw identityError();

      if(result.evidence.published&&!result.evidence.legacy&&result.items.some(row=>
        !run.plan_digest||!run.model_sha256||run.attempt==null||row?.asset_id!==run.asset_id
        ||row.plan_digest!==run.plan_digest||row.model_sha256!==run.model_sha256||row.execution_attempt!==run.attempt))
        throw identityError();
      return result;
    },
    async cancel(batchId:string,runId?:string,signal?:AbortSignal){
      const path=runId===undefined?batchPath(batchId):runPath(batchId,runId);
      const result=await request<CancelResponse>(`${path}/cancel`,{method:'POST',signal});
      if(result.ok!==true||(runId===undefined
        ?!('cancelled' in result)||!Number.isInteger(result.cancelled)
        :!('run_id' in result)||result.run_id!==runId||result.status!=='cancelling'))
        throw identityError(true);
      return result;
    },
    async exportCsv(batchId:string,runId:string,signal?:AbortSignal){
      const csv=await requestText(`${runPath(batchId,runId)}/export?format=csv`,{signal,headers:{Accept:'text/csv'}});
      if(!csv.startsWith('run_id,sample_id,filename,status,evidence,'))
        throw new Error('评测导出缺少正式 CSV 表头。');
      return csv;
    },
    reports:(batchId:string,signal?:AbortSignal)=>
      request<{ok:true;items:EvaluationMetricReportSummary[];total:number}>(`${batchPath(batchId)}/metric-reports`,{signal}),
    async report(batchId:string,reportId:string,signal?:AbortSignal){
      const {ok,report}=await request<{ok:true;report:EvaluationMetricReport}>(
        `${batchPath(batchId)}/metric-reports/${segment(reportId)}`,{signal});
      if(ok!==true||report?.report_id!==reportId)throw identityError();
      return report;
    },
    image:(sample:EvaluationSample,signal?:AbortSignal)=>
      verifiedImage(`${samplePath(sample.dataset_id)}/${segment(sample.sample_id)}/image`,sample,signal),
  };
}
