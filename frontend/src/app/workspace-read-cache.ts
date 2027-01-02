export type ReadSnapshotGroup='algorithms'|'versions'|'training-tasks'|'materials'|'negative-pool'|'conversion-catalog'|'conversion-resources'|'conversion-history';
export type ReadSnapshot={projectId:string;group:ReadSnapshotGroup;identity:string;ttlMs:number;showCached?:boolean};
type Entry={group:ReadSnapshotGroup;expires:number;value:unknown};
type Flight={group:ReadSnapshotGroup;controller:AbortController;promise:Promise<unknown>;readers:number};

const capacity=48;
const entries=new Map<string,Entry>();
const flights=new Map<string,Flight>();
const pendingRevalidation=new Set<ReadSnapshotGroup>();
let actor='',project='';

export function activateReadSnapshotScope(nextActor:string,nextProject:string){
  if(nextActor===actor&&nextProject===project)return;
  actor=nextActor;project=nextProject;
  entries.clear();
  pendingRevalidation.clear();
  for(const flight of flights.values())flight.controller.abort();
  flights.clear();
}

function keyFor(snapshot:ReadSnapshot){
  return actor&&snapshot.projectId===project
    ?JSON.stringify([snapshot.group,snapshot.identity]):'';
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
  if(projectId!==undefined&&projectId!==project)return;
  for(const [key,entry] of entries)if(groups.includes(entry.group))entries.delete(key);
  for(const [key,flight] of flights)if(groups.includes(flight.group)){
    flights.delete(key);
    flight.controller.abort();
  }
}

/** Async work was accepted for these read groups; do not reuse cache until its
 *  completion is reported, because a GET while the task is still running must
 *  never become the cached truth after the task finishes. */
export function requireReadSnapshotRevalidation(groups:ReadSnapshotGroup[],projectId?:string){
  if(projectId!==undefined&&projectId!==project)return;
  for(const group of groups)pendingRevalidation.add(group);
  invalidateReadSnapshots(groups,projectId);
}

/** A known async task reached a terminal state: resume cache reuse and force
 *  the next read to observe the completed server state. */
export function completeReadSnapshotRevalidation(groups:ReadSnapshotGroup[],projectId?:string){
  if(projectId!==undefined&&projectId!==project)return;
  for(const group of groups)pendingRevalidation.delete(group);
  invalidateReadSnapshots(groups,projectId);
}

export function readSnapshot<T>(snapshot:ReadSnapshot,read:(signal:AbortSignal)=>Promise<T>,signal:AbortSignal):Promise<{value:T;source:'cache'|'network'}>{
  signal.throwIfAborted();
  if(!pendingRevalidation.has(snapshot.group)){
    const cached=readCachedSnapshot<T>(snapshot);
    if(cached!==undefined)return Promise.resolve({value:cached,source:'cache'});
  }
  return refreshReadSnapshot(snapshot,read,signal).then(value=>({value,source:'network' as const}));
}

export async function refreshReadSnapshot<T>(
  snapshot:ReadSnapshot,read:(signal:AbortSignal)=>Promise<T>,signal:AbortSignal,
):Promise<T>{
  signal.throwIfAborted();
  const key=keyFor(snapshot);
  if(!key)return read(signal);
  let flight=flights.get(key);
  if(!flight){
    const controller=new AbortController();
    const promise=Promise.resolve().then(()=>read(controller.signal)).then(value=>{
      controller.signal.throwIfAborted();
      if(flights.get(key)?.controller===controller){
        if(!pendingRevalidation.has(snapshot.group)){
          entries.delete(key);
          entries.set(key,{group:snapshot.group,expires:Date.now()+snapshot.ttlMs,value:structuredClone(value)});
          while(entries.size>capacity)entries.delete(entries.keys().next().value!);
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
