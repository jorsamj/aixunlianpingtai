import {computed,ref,type ComputedRef,type Ref} from 'vue';
import {request} from './http';

/** One repeatable view over the existing external-platform sync owner. */
export interface SyncOperation {
  operation_id:string;project_id:string;status:string;sync_type:string;current_phase:string;
  processed_products:number;total_products:number|null;success_count?:number;error_count?:number;
  counts?:Record<string,unknown>;error?:string;detail?:string;finished_at?:string;started_at?:string;
}

interface SyncState {
  operation:Ref<SyncOperation|null>;
  history:Ref<SyncOperation[]>;
  pending:Ref<string|null>;
  minimized:Ref<boolean>;
  reading:Ref<boolean>;
  submitting:Ref<boolean>;
  historyReading:Ref<boolean>;
  readError:Ref<string>;
  actionError:Ref<string>;
  historyError:Ref<string>;
  historyUpdated:Ref<string>;
  active:number;
  timer:number|undefined;
  historyLoaded:boolean;
}

const states=new Map<string,SyncState>();
const root='/api/v63/external-algorithm-platform';

export function syncSafe(value:unknown){
  return String(value??'').replace(/https?:\/\/\S+/g,'[地址已隐藏]')
    .replace(/(?:Bearer\s+)[^\s,;]+/gi,'Bearer [已隐藏]')
    .replace(/(token|password|secret|api[_-]?key|authorization)["']?\s*[:=]\s*[^\s,;}]+/gi,'$1=[已隐藏]')
    .replace(/[A-Za-z]:[\\/][^\s,;]+|(?:\/[\w.\-]+){2,}/g,'[路径已隐藏]').slice(0,800);
}
export function syncStatusLabel(value?:string|null){
  return ({queued:'等待同步',running:'正在同步',success:'同步成功',partial:'部分成功',partial_success:'部分成功',
    failed:'同步失败',pending:'待核验',unknown:'结果未知'} as Record<string,string>)[String(value||'').toLowerCase()]||String(value||'')||'状态未提供';
}
export function syncPhaseLabel(value?:string|null){
  return ({queued:'等待执行同步',fetch_categories:'读取算法品目',fetch_products:'读取算法产品',
    fetch_compute_platforms:'读取算力环境',fetch_analyses:'读取分析方式',fetch_analysis_index:'读取分析方式索引',
    cache_commit:'保存主数据缓存',algorithm_mirror_commit:'更新算法库',history_commit:'保存同步历史',
    completed:'同步完成',failed:'同步失败'} as Record<string,string>)[String(value||'')]||String(value||'')||'阶段未提供';
}
export function syncStatusTone(value?:string|null){
  const status=String(value||'').toLowerCase();
  return status==='success'?'success':status==='failed'?'danger':
    ['partial','partial_success'].includes(status)?'warning':
    ['running','queued'].includes(status)?'info':'info';
}

function syncKey(actorKey:string,projectId:string){return JSON.stringify([actorKey,projectId])}
function sessionKey(actorKey:string,projectId:string){return 'changlian-sync:'+syncKey(actorKey,projectId)}

export function useChanglianSync(projectId:string,actorKey:string){
  const key=syncKey(actorKey,projectId);
  let state=states.get(key);
  if(!state){
    const pending:Ref<string|null>=ref(null);
    try{pending.value=sessionStorage.getItem(sessionKey(actorKey,projectId))}catch{pending.value='unavailable'}
    state={
      operation:ref<SyncOperation|null>(null),history:ref<SyncOperation[]>([]),pending,minimized:ref(false),
      reading:ref(false),submitting:ref(false),historyReading:ref(false),readError:ref(''),actionError:ref(''),
      historyError:ref(''),historyUpdated:ref(''),active:0,timer:undefined,historyLoaded:false,
    };
    states.set(key,state);
  }
  const current=state;
  const syncActive=computed(()=>['queued','running'].includes(String(current.operation.value?.status||'').toLowerCase()));
  const isOngoing=computed(()=>syncActive.value||current.pending.value!==null);
  const projectQuery='?project_id='+encodeURIComponent(projectId);

  function clearTimer(){if(current.timer!==undefined){window.clearTimeout(current.timer);current.timer=undefined}}
  function schedule(){
    clearTimer();
    if(current.active>0&&syncActive.value&&typeof window!=='undefined')
      current.timer=window.setTimeout(()=>{current.timer=undefined;void readOperation()},2400);
  }
  function apply(value:SyncOperation|null){
    if(!value)return;
    if(value.project_id!==projectId||!value.operation_id)throw new Error('同步回执项目身份不一致');
    current.operation.value=value;
    if(current.pending.value!==null&&current.pending.value!=='unavailable'&&value.operation_id!==current.pending.value
      &&value.sync_type==='manual'){
      try{sessionStorage.removeItem(sessionKey(actorKey,projectId))}catch{/* The in-memory identity still wins. */}
      current.pending.value=null;
    }
  }
  async function readOperation(){
    if(current.reading.value)return;
    if(current.pending.value==='unavailable'){current.readError.value='浏览器无法读取原同步待核记录。';return}
    current.reading.value=true;current.readError.value='';
    try{
      const value=await request<{ok:boolean;operation:SyncOperation|null}>(root+'/sync-operation'+projectQuery);
      if(value.ok!==true)throw new Error('同步回执不可用');
      apply(value.operation);
    }catch(cause){
      current.readError.value='无法读取同步状态：'+(syncSafe((cause as Error).message)||'请稍后重试');
    }finally{
      current.reading.value=false;
      schedule();
    }
  }
  async function loadHistory(){
    if(current.historyReading.value)return;
    current.historyReading.value=true;current.historyError.value='';
    try{
      const value=await request<{ok:boolean;items?:SyncOperation[]}>(root+'/sync-history?limit=20');
      if(value.ok!==true||!Array.isArray(value.items))throw new Error('同步历史响应格式无效');
      current.history.value=value.items.filter(row=>row&&typeof row==='object');
      current.historyLoaded=true;
      current.historyUpdated.value=new Date().toLocaleTimeString('zh-CN',{hour12:false});
    }catch(cause){current.historyError.value='无法读取同步历史：'+syncSafe((cause as Error).message)}
    finally{current.historyReading.value=false}
  }
  async function start(){
    if(current.submitting.value||current.reading.value)return false;
    if(syncActive.value||current.pending.value!==null)return false;
    current.submitting.value=true;current.actionError.value='';
    try{
      const before=await request<{ok:boolean;operation:SyncOperation|null}>(root+'/sync-operation'+projectQuery);
      if(before.ok!==true)throw new Error('同步状态不可用');
      apply(before.operation);
      if(syncActive.value||current.pending.value!==null)return false;
      const previous=before.operation?.operation_id||'';
      try{sessionStorage.setItem(sessionKey(actorKey,projectId),previous);current.pending.value=previous}
      catch{current.pending.value='unavailable';throw new Error('浏览器无法保存原同步请求身份，本次未提交。')}
      const result=await request<{ok:boolean;accepted?:boolean;operation?:SyncOperation|null}>(
        root+'/sync'+projectQuery,{method:'POST'});
      if(result.ok!==true||!result.operation)throw new Error('同步结果待核验');
      apply(result.operation);
      if(result.accepted===false){
        try{sessionStorage.removeItem(sessionKey(actorKey,projectId))}catch{/* ignore storage failure */}
        current.pending.value=null;
      }
      return true;
    }catch(cause){
      current.actionError.value='同步提交未完成：'+syncSafe((cause as Error).message);
      return false;
    }finally{
      current.submitting.value=false;
      schedule();
    }
  }
  /** Read one original operation, then poll only its real active status. */
  function resume(){
    current.active+=1;
    if(current.pending.value!==null||syncActive.value)void readOperation();
    else schedule();
  }
  function stop(){if(current.active>0)current.active-=1;clearTimer()}
  function requestStatus(){return readOperation()}
  function closeDialogForOngoing(){current.minimized.value=isOngoing.value;return current.minimized.value}
  function openDialog(){current.minimized.value=false}
  function minimize(){current.minimized.value=true}
  function restore(){current.minimized.value=false}
  return {
    operation:current.operation,history:current.history,pending:current.pending,minimized:current.minimized,
    reading:current.reading,submitting:current.submitting,historyReading:current.historyReading,
    readError:current.readError,actionError:current.actionError,historyError:current.historyError,historyUpdated:current.historyUpdated,
    syncActive,isOngoing,projectId,actorKey,start,readOperation,loadHistory,resume,stop,
    requestStatus,closeDialogForOngoing,openDialog,minimize,restore,
  } as {
    operation:Ref<SyncOperation|null>;history:Ref<SyncOperation[]>;pending:Ref<string|null>;minimized:Ref<boolean>;
    reading:Ref<boolean>;submitting:Ref<boolean>;historyReading:Ref<boolean>;readError:Ref<string>;actionError:Ref<string>;historyError:Ref<string>;historyUpdated:Ref<string>;
    syncActive:ComputedRef<boolean>;isOngoing:ComputedRef<boolean>;projectId:string;actorKey:string;
    start:()=>Promise<boolean>;readOperation:()=>Promise<void>;loadHistory:()=>Promise<void>;resume:()=>void;stop:()=>void;
    requestStatus:()=>Promise<void>;closeDialogForOngoing:()=>boolean;openDialog:()=>void;minimize:()=>void;restore:()=>void;
  };
}
