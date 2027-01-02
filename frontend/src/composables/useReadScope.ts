import {onUnmounted,reactive} from 'vue';
import {browseError} from '../api/model-browse';
import {readCachedSnapshot,refreshReadSnapshot,type ReadSnapshot} from '../app/workspace-read-cache';
export function useReadScope(context:{signal:AbortSignal}){
 const busy=reactive<Record<string,boolean>>({}),errors=reactive<Record<string,string>>({}),errorStatus=reactive<Record<string,number|undefined>>({});
 const cached=reactive<Record<string,boolean>>({});
 const controllers=new Map<string,AbortController>();let alive=true;
 function cancel(key:string){controllers.get(key)?.abort();controllers.delete(key);busy[key]=false;errors[key]='';errorStatus[key]=undefined}
 async function run<T>(key:string,read:(signal:AbortSignal)=>Promise<T>,apply:(value:T)=>void,snapshot?:ReadSnapshot){
  if(!alive)return;cancel(key);const c=new AbortController();controllers.set(key,c);busy[key]=true;errors[key]='';errorStatus[key]=undefined;
  try{
   if(snapshot&&snapshot.showCached!==false){
    const value=readCachedSnapshot<T>(snapshot);
    if(value!==undefined){cached[key]=true;apply(value)}
   }
   const value=await (snapshot?refreshReadSnapshot(snapshot,read,c.signal):read(c.signal));
   if(alive&&!c.signal.aborted){cached[key]=false;apply(value)}
  }
  catch(error){if(alive&&!c.signal.aborted&&!(error instanceof DOMException&&error.name==='AbortError')){errors[key]=browseError(error);errorStatus[key]=(error as {httpStatus?:number}).httpStatus}}
  finally{if(controllers.get(key)===c){controllers.delete(key);busy[key]=false}}
 }
 function dispose(){alive=false;controllers.forEach(c=>c.abort());controllers.clear();context.signal.removeEventListener('abort',dispose)}
 context.signal.addEventListener('abort',dispose,{once:true});onUnmounted(dispose);
 return {busy,errors,errorStatus,cached,run,cancel};
}
