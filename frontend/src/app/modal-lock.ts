// Shared finalization for modal scroll locks. Only release the body lock when
// every overlay is genuinely gone; an interrupted leave or a nested dialog may
// still own the same body class.
export function releaseStaleModalLockIfIdle(){
 if(typeof document==='undefined'||!document.body.classList.contains('el-popup-parent--hidden'))return false;
 const stillOpen=[...document.querySelectorAll<HTMLElement>('.el-overlay')].some(node=>{
  const style=getComputedStyle(node);
  return node.getClientRects().length>0&&style.display!=='none'&&style.visibility!=='hidden';
 });
 if(stillOpen)return false;
 document.body.classList.remove('el-popup-parent--hidden');
 document.body.style.removeProperty('width');
 return true;
}

let releaseTimer:number|undefined;

export function scheduleModalLockRelease(){
 if(releaseTimer!==undefined)window.clearTimeout(releaseTimer);
 // Let Element Plus finish its 200ms lockscreen cleanup. At check time a
 // reopened or nested overlay may already own the body lock again.
 releaseTimer=window.setTimeout(()=>{
  releaseTimer=undefined;
  releaseStaleModalLockIfIdle();
 },240);
}
