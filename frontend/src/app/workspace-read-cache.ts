export type ReadSnapshotGroup='algorithms'|'versions'|'training-tasks'|'materials'|'negative-pool'|'conversion-catalog'|'conversion-resources'|'conversion-history';
export type ReadSnapshot={projectId:string;group:ReadSnapshotGroup;identity:string;ttlMs:number;showCached?:boolean};
type Entry={group:ReadSnapshotGroup;expires:number;value:unknown;family?:string;revision?:string};
type Flight={group:ReadSnapshotGroup;controller:AbortController;promise:Promise<unknown>;readers:number};
type RefreshOptions<T>={force?:boolean;family?:string;revisionOf?:(value:T)=>string|undefined};

const capacity=48;
const entries=new Map<string,Entry>();
const flights=new Map<string,Flight>();
const familyStates=new Map<string,{epoch:number;revision?:string}>();
// Pending async work is tracked per project-scoped task token, not merely per
// group: A + B can both change materials, and A finishing must not make a list
// read between B's updates cacheable again.
const pendingTasks=new Map<ReadSnapshotGroup,Map<string,number>>();
let pendingSequence=0;
let actor='',project='',scopeVersion=0;

export function activateReadSnapshotScope(nextActor:string,nextProject:string){
  if(nextActor===actor&&nextProject===project)return;
  const actorChanged=nextActor!==actor;
  actor=nextActor;project=nextProject;scopeVersion++;
  entries.clear();
  familyStates.clear();
  if(actorChanged)pendingTasks.clear();
  for(const flight of flights.values())flight.controller.abort();
  flights.clear();
}

/** HTTP request wrappers capture this before issuing a request so a response
 *  from a previous account/project generation cannot mutate the new scope. */
export function readSnapshotScopeVersion(){return scopeVersion}
export function isReadSnapshotScopeCurrent(version:number){return version===scopeVersion}

function keyFor(snapshot:ReadSnapshot){
  return actor&&snapshot.projectId===project
    ?JSON.stringify([snapshot.group,snapshot.identity]):'';
}

function projectAllowed(projectId:string|undefined){
  return projectId===undefined||projectId===project;
}

function tokenFor(projectId:string,taskId:string){
  return `${projectId}:${taskId}`;
}

function hasPendingTask(group:ReadSnapshotGroup,projectId=project){
  const tasks=pendingTasks.get(group);
  if(!tasks)return false;
  const prefix=projectId+':';
  for(const token of tasks.keys())if(token.startsWith(prefix))return true;
  return false;
}

export function readCachedSnapshot<T>(snapshot:ReadSnapshot):T|undefined{
  const key=keyFor(snapshot),entry=entries.get(key);
  if(!entry)return undefined;
  entries.delete(key);
  if(entry.expires<=Date.now())return undefined;
  entries.set(key,entry);
  return structuredClone(entry.value) as T;
}

export function invalidateReadSnapshots(groups:ReadSnapshotGroup[],projectId?:string){
  if(!projectAllowed(projectId))return;
  for(const [key,entry] of entries)if(groups.includes(entry.group))entries.delete(key);
  for(const [key,flight] of flights)if(groups.includes(flight.group)){
    flights.delete(key);
    flight.controller.abort();
  }
}

/** Register an actually accepted async task. Duplicate acceptance for the
 *  same task id is idempotent; unrelated task ids remain independent. */
export function beginReadSnapshotTask(groups:ReadSnapshotGroup[],projectId:string,taskId?:string){
  if(!projectAllowed(projectId))return '';
  const id=taskId&&String(taskId).trim()?String(taskId).trim():`auto:${++pendingSequence}`;
  const token=tokenFor(projectId,id);
  let added=false;
  for(const group of groups){
    let tasks=pendingTasks.get(group);
    if(!tasks){tasks=new Map();pendingTasks.set(group,tasks)}
    if(!tasks.has(token)){tasks.set(token,Date.now());added=true}
  }
  if(added)invalidateReadSnapshots(groups,projectId);
  return token;
}

/** Complete only the named task. Duplicate completion and unrelated task ids
 *  are no-ops; another still-pending task keeps cache reuse disabled. */
export function completeReadSnapshotTask(groups:ReadSnapshotGroup[],projectId:string,taskId?:string){
  if(!projectAllowed(projectId)||!taskId)return false;
  const token=tokenFor(projectId,String(taskId).trim());
  let removed=false;
  for(const group of groups){
    const tasks=pendingTasks.get(group);
    if(tasks?.delete(token)){
      removed=true;
      if(!tasks.size)pendingTasks.delete(group);
    }
  }
  if(removed)invalidateReadSnapshots(groups,projectId);
  return removed;
}

export function completeReadSnapshotTasks(groups:ReadSnapshotGroup[],projectId:string,taskIds:Array<string|undefined>){
  if(!projectAllowed(projectId))return false;
  let removed=false;
  for(const taskId of new Set(taskIds.filter((id): id is string=>typeof id==='string'&&!!id.trim()))){
    const token=tokenFor(projectId,taskId.trim());
    for(const group of groups){
      const tasks=pendingTasks.get(group);
      if(tasks?.delete(token)){
        removed=true;
        if(!tasks.size)pendingTasks.delete(group);
      }
    }
  }
  if(removed)invalidateReadSnapshots(groups,projectId);
  return removed;
}

export function hasPendingReadSnapshotTasks(groups:ReadSnapshotGroup[],projectId?:string){
  if(!projectAllowed(projectId))return false;
  return groups.some(group=>hasPendingTask(group));
}

export function readSnapshot<T>(snapshot:ReadSnapshot,read:(signal:AbortSignal)=>Promise<T>,signal:AbortSignal,options?:RefreshOptions<T>):Promise<{value:T;source:'cache'|'network'}>{
  signal.throwIfAborted();
  if(!hasPendingTask(snapshot.group,snapshot.projectId)){
    const cached=readCachedSnapshot<T>(snapshot);
    if(cached!==undefined)return Promise.resolve({value:cached,source:'cache'});
  }
  return refreshReadSnapshot(snapshot,read,signal,options).then(value=>({value,source:'network' as const}));
}

function familyKeyFor(snapshot:ReadSnapshot,family:string){
  return JSON.stringify([scopeVersion,snapshot.group,snapshot.projectId,family]);
}

function putCachedSnapshot<T>(key:string,snapshot:ReadSnapshot,value:T,family?:string,revision?:string){
  if(family&&revision!==undefined){
    for(const [otherKey,entry] of entries){
      if(otherKey!==key&&entry.group===snapshot.group&&entry.family===family&&
        entry.revision!==undefined&&entry.revision!==revision)entries.delete(otherKey);
    }
  }
  const entry:Entry={group:snapshot.group,expires:Date.now()+snapshot.ttlMs,value:structuredClone(value)};
  if(family)entry.family=family;
  if(revision!==undefined)entry.revision=revision;
  entries.delete(key);
  entries.set(key,entry);
  while(entries.size>capacity)entries.delete(entries.keys().next().value!);
}

export async function refreshReadSnapshot<T>(
  snapshot:ReadSnapshot,read:(signal:AbortSignal)=>Promise<T>,signal:AbortSignal,options:RefreshOptions<T>={},
):Promise<T>{
  signal.throwIfAborted();
  const key=keyFor(snapshot);
  if(!key)return read(signal);
  let flight=flights.get(key);
  if(flight&&options.force){
    // An explicit authoritative refresh must not join an older in-flight read,
    // and the older response must not overwrite the newer cache entry.
    flights.delete(key);
    flight.controller.abort();
    flight=undefined;
  }
  if(!flight){
    const controller=new AbortController();
    const family=options.family;
    const familyKey=family?familyKeyFor(snapshot,family):'';
    const startEpoch=familyKey?(familyStates.get(familyKey)?.epoch||0):0;
    const promise=Promise.resolve().then(()=>read(controller.signal)).then(value=>{
      controller.signal.throwIfAborted();
      if(flights.get(key)?.controller===controller&&!hasPendingTask(snapshot.group,snapshot.projectId)){
        let revision:string|undefined;
        if(familyKey&&options.revisionOf){
          const raw=options.revisionOf(value);
          revision=raw===undefined||raw===null?'':String(raw);
          if(!revision)revision=undefined;
        }
        const state=familyKey?familyStates.get(familyKey):undefined;
        const staleFamily=!!familyKey&&!!state&&state.epoch!==startEpoch&&
          !(revision!==undefined&&state.revision===revision);
        if(!staleFamily){
          putCachedSnapshot(key,snapshot,value,family,revision);
          if(familyKey)familyStates.set(familyKey,{epoch:(state?.epoch||0)+1,revision});
        }
      }
      return value;
    }).finally(()=>{
      if(flights.get(key)?.controller===controller)flights.delete(key);
    });
    flight={group:snapshot.group,controller,promise,readers:0};
    flights.set(key,flight);
  }
  const shared=flight;
  shared.readers++;
  let cancel!:()=>void;
  try{
    const cancelled=new Promise<never>((_resolve,reject)=>{
      cancel=()=>reject(signal.reason);
      signal.addEventListener('abort',cancel,{once:true});
    });
    return structuredClone(await Promise.race([shared.promise,cancelled])) as T;
  }finally{
    signal.removeEventListener('abort',cancel);
    if(--shared.readers===0&&flights.get(key)===shared){
      flights.delete(key);
      shared.controller.abort();
    }
  }
}
