import {computed,ref,watch} from 'vue';
import type {TrainingTask} from '../api/training-reader';
import {runTrainingLifecycleAction,stopTrainingTask} from '../api/training-actions';
import {trainingBatchActionEligible} from '../../../static/modules/training-task-runtime.js';

export type BatchLifecycleAction='pause'|'resume'|'stop';
type ItemState='planned'|'pending'|'verified'|'rejected';
type BatchItem={id:string;state:ItemState;message:string};
type Journal={project:string;actor:string;action:BatchLifecycleAction;requestedAt:string;items:BatchItem[]};
export const batchActions=[['pause','暂停'],['resume','继续'],['stop','停止']] as const;
const states:ItemState[]=['planned','pending','verified','rejected'];

export function eligibleTrainingLifecycle(row:TrainingTask,action:BatchLifecycleAction){
  return row.kind==='TRAINING'&&trainingBatchActionEligible({...row},action);
}
function targetObserved(task:TrainingTask,action:BatchLifecycleAction){
  if(action==='pause')return task.status==='PAUSED';
  if(action==='stop')return task.status==='CANCELLED';
  return ['QUEUED','WAITING_RESOURCE','RUNNING','PREPARING','RETRYING'].includes(task.status);
}
function messageOf(error:unknown){return error instanceof Error?error.message:'请求结果未知';}
function knownRejection(error:unknown){
  const body=error as {httpStatus?:number;outcome?:string};
  return body.outcome!=='UNKNOWN'&&[400,403,404,409,422].includes(body.httpStatus??0);
}
function restore(key:string,actor:string,project:string):Journal|null {
  try {
    const entry=JSON.parse(sessionStorage.getItem(key)||'null') as Journal|null;
    if(!entry||entry.actor!==actor||entry.project!==project||!batchActions.some(([action])=>action===entry.action)||
       !Array.isArray(entry.items)||!entry.items.length||entry.items.length>200||
       new Set(entry.items.map(item=>item?.id)).size!==entry.items.length||
       !entry.items.every(item=>typeof item?.id==='string'&&item.id.trim()&&states.includes(item.state)))return null;
    return {...entry,items:entry.items.map(item=>item.state==='planned'
      ?{...item,state:'rejected',message:'上次会话未提交此任务'}:item)};
  }catch{return null}
}

export function useTrainingLifecycleBatch(options:{
  actor:()=>string;project:string;signal:AbortSignal;
  read:(id:string,signal:AbortSignal)=>Promise<TrainingTask>;refresh:()=>Promise<unknown>;
}){
  const journal=ref<Journal|null>(null),busy=ref(false),error=ref('');
  const pending=computed(()=>journal.value?.items.some(item=>item.state==='pending')??false);
  const key=()=>JSON.stringify(['training-lifecycle-v1',options.actor(),options.project]);
  watch(options.actor,actor=>{journal.value=actor?restore(key(),actor,options.project):null;error.value='';},{immediate:true});
  const sameActor=(entry:Journal)=>!options.signal.aborted&&entry.actor===options.actor();
  function store(entry:Journal){
    if(!sameActor(entry))throw new Error('当前账号身份已变化');
    sessionStorage.setItem(key(),JSON.stringify(entry));
    journal.value={...entry,items:entry.items.map(item=>({...item}))};
  }
  async function observe(entry:Journal,item:BatchItem){
    try{
      const current=await options.read(item.id,options.signal);
      item.state=targetObserved(current,entry.action)?'verified':'pending';
      item.message=item.state==='verified'?'已观察到目标状态，无法确认是否由本次请求触发':`当前状态 ${current.status}，继续核验原身份`;
    }catch(error){item.message=messageOf(error);}
    if(sameActor(entry))store(entry);
  }
  async function start(action:BatchLifecycleAction,ids:string[]){
    const actor=options.actor();
    if(!actor||busy.value||pending.value||!ids.length||ids.length>200)return;
    busy.value=true;
    error.value='';
    const entry:Journal={actor,project:options.project,action,requestedAt:new Date().toISOString(),
      items:[...new Set(ids)].map(id=>({id,state:'planned',message:'待提交'}))};
    try{
      store(entry);
      for(const item of entry.items){
        if(!sameActor(entry))break;
        let current:TrainingTask;
        try{current=await options.read(item.id,options.signal)}
        catch(error){
          item.state='rejected';item.message='提交前核验失败，未发送请求。'+messageOf(error);store(entry);continue;
        }
        if(!eligibleTrainingLifecycle(current,action)){
          item.state='rejected';item.message='任务当前状态不允许此操作，未发送请求';store(entry);continue;
        }
        // Record the exact task before its sole POST. Reload only verifies
        // pending items; planned items have no request to replay.
        item.state='pending';item.message='等待服务端状态核验';store(entry);
        try{
          if(action==='stop')await stopTrainingTask(options.project,item.id,options.signal);
          else await runTrainingLifecycleAction(options.project,item.id,action,options.signal);
        }catch(error){
          item.message=messageOf(error);
          if(knownRejection(error))item.state='rejected';
          if(sameActor(entry))store(entry);
        }
        if(item.state==='pending'&&sameActor(entry))await observe(entry,item);
      }
      if(sameActor(entry))await options.refresh();
    }catch(error){if(sameActor(entry))errorMessage(error);}
    finally{busy.value=false}
  }
  function errorMessage(cause:unknown){error.value='操作未继续。'+messageOf(cause);}
  async function verify(){
    const entry=journal.value;
    if(!entry||!sameActor(entry)||busy.value||!pending.value)return;
    busy.value=true;error.value='';
    try{
      for(const item of entry.items){
        if(item.state==='pending'&&sameActor(entry))await observe(entry,item);
      }
      if(sameActor(entry))await options.refresh();
    }catch(error){if(sameActor(entry))errorMessage(error);}
    finally{busy.value=false}
  }
  return {journal,busy,error,pending,start,verify};
}

