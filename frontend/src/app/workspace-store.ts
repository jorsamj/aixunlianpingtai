import {ref} from 'vue';
import {defineStore} from 'pinia';
import type {LocationQueryRaw} from 'vue-router';
import {request,login} from './http';
import {activateReadSnapshotScope} from './workspace-read-cache';
export interface Project {id:string;name:string}
export interface WorkspaceSession {authenticated:boolean;provider?:string;user?:{username:string}}
export function readWorkspaceSession(signal?:AbortSignal){
  return request<WorkspaceSession>('/api/auth/session',{signal,cache:'no-store'});
}
export function workspaceActorKey(session:WorkspaceSession){
  return session.authenticated&&session.user?.username
    ? JSON.stringify([session.provider||'',session.user.username]) : '';
}
export const workspaceSessionNotice='changlian-session-changed';
export const savedBrowseView=new Map<string,{query:LocationQueryRaw;top:number}>();
export const browseQueryKeys:Record<string,string[]>={
  'training-tasks':['query','status','kind','group','algorithm','priority','cursor','previous'],
  materials:['query','label','annotation_state','sample_kind','processing_status','quality_status',
    'storage_source_id','source_batch_id','created_from','created_to','dataset_id','page','layout','density'],
  algorithms:['query','algorithm_type','industry','source_type','training_state','category_ids','sort','page'],
};
export function notifyWorkspaceSessionChange(){
  try{
    const channel=new BroadcastChannel(workspaceSessionNotice);
    channel.postMessage(null);
    channel.close();
  }catch{/* Focus also rechecks the session. */}
}
export function mergeCompatibleReportBack(query:Record<string,string|string[]|undefined>,projectId:string,backgroundPath:string){
  const back=query.back;
  if(typeof back!=='string')return;
  try{
    const url=new URL(back,window.location.origin);
    const prefix=`/projects/${projectId}/`;
    if(url.origin!==window.location.origin||!url.pathname.startsWith(prefix))return;
    query.report_legacy_back='1';
    if(url.pathname===prefix+backgroundPath)for(const [key,value] of url.searchParams)query[key]=value;
  }catch{/* A non-path return context stays a no-op; report close falls back safely. */}
}
export const useWorkspace=defineStore('workspace',()=>{
  const projects=ref<Project[]>([]),username=ref(''),actorKey=ref('');
  const checking=ref(false),invalidated=ref(false);
  let ready:Promise<void>|undefined;
  let accessCheck:Promise<void>|undefined;
  let accessController:AbortController|undefined;
  function load(){return ready??=(async()=>{
    const session=await readWorkspaceSession();
    if(!session.authenticated){login();throw new Error('请先登录')}
    // Reuse the existing session renewal owner instead of adding another timer.
    void import('../../../static/auth-session.js');
    username.value=session.user?.username||'';
    actorKey.value=workspaceActorKey(session);
    projects.value=await request<Project[]>('/api/projects');
  })().catch(error=>{ready=undefined;throw error})}
  function invalidate(){
    activateReadSnapshotScope('','');
    savedBrowseView.clear();
    invalidated.value=true;
    projects.value=[];
    username.value='';
    actorKey.value='';
  }
  function refreshAccess(replacePending=false){
    if(invalidated.value||!ready||!actorKey.value)return Promise.resolve();
    if(accessCheck&&!replacePending)return accessCheck;
    accessController?.abort();
    const controller=new AbortController();
    accessController=controller;
    checking.value=true;
    const currentActor=actorKey.value;
    const check=(async()=>{
      try{
        const session=await readWorkspaceSession(controller.signal);
        controller.signal.throwIfAborted();
        if(!session.authenticated){invalidate();login();return}
        if(workspaceActorKey(session)!==currentActor){invalidate();location.reload();return}
        const allowed=await request<Project[]>('/api/projects',{signal:controller.signal,cache:'no-store'});
        controller.signal.throwIfAborted();
        projects.value=allowed;
      }catch(error){
        if(controller.signal.aborted)return;
        if((error as {httpStatus?:number}).httpStatus===401)invalidate();
        else throw error;
      }finally{
        if(accessController===controller){accessCheck=undefined;checking.value=false}
      }
    })();
    accessCheck=check;
    return check;
  }
  async function waitForAccess(){
    await load();
    while(accessCheck)await accessCheck;
  }
  return {projects,username,actorKey,checking,invalidated,load,refreshAccess,waitForAccess};
});
