import {onMounted,onUnmounted,watch} from 'vue';

export function useVisibleRefresh(enabled:()=>boolean,refresh:()=>Promise<unknown>|void,intervalMs:number){
  let timer:number|undefined;
  let mounted=false,running=false;
  function schedule(immediate=false){
    window.clearTimeout(timer);
    if(!mounted||running||document.hidden||!enabled())return;
    timer=window.setTimeout(()=>void tick(),immediate?0:intervalMs);
  }
  async function tick(){
    if(!mounted||document.hidden||!enabled())return;
    running=true;
    try{await refresh()}finally{running=false;schedule()}
  }
  const visibility=()=>schedule(!document.hidden);
  watch(enabled,()=>schedule());
  onMounted(()=>{
    mounted=true;
    document.addEventListener('visibilitychange',visibility);
    schedule();
  });
  onUnmounted(()=>{
    mounted=false;
    window.clearTimeout(timer);
    document.removeEventListener('visibilitychange',visibility);
  });
}
