import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';
import {writeFileSync} from 'node:fs';

test('scene detail shows authoritative detections and result image',async({page},info)=>{
  const task={task_id:'task-1',status:'SUCCEEDED',model_name:'模型 A',input_image_url:'/api/v61/projects/p/deployment-tests/task-1/input',
    detection_batch:{batch_id:'batch-1',item_index:0,item_total:1,side:'A'}};
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v61/projects/p/deployment-tests')return route.fulfill({json:{ok:true,project_id:'p',items:[task],next_cursor:''}});
    if(path==='/api/v61/projects/p/deployment-tests/task-1')return route.fulfill({json:{...task,result:{image_url:'/api/v61/projects/p/deployment-tests/task-1/result',detections:[{label:'smoke',confidence:.91,x1:5,y1:6,x2:50,y2:60}]}}});
    return route.fulfill({json:{ok:true,items:[]}});
  });
  await page.goto('/app/#/projects/p/scenario-validation');
  await expect(page.getByRole('row').filter({hasText:'task-1'})).toBeVisible();
  await expect(page.getByRole('row').filter({hasText:'task-1'})).toContainText('已完成');
  await page.setViewportSize({width:1280,height:720});
  await page.screenshot({path:info.outputPath('scenario-validation-table-1280x720.png'),animations:'disabled'});
  await page.getByRole('button',{name:'详情'}).click();
  const drawer=page.getByRole('dialog',{name:'场景检测详情'});
  await expect(drawer).toBeVisible();
  await expect(drawer.getByText('检测明细（1）')).toBeVisible();
  await expect(drawer).toContainText('smoke');
  await expect(drawer).toContainText('91.0%');
  await expect(drawer).toContainText('[5, 6, 50, 60]');
  await expect(drawer.getByRole('img',{name:'场景检测结果图'})).toHaveAttribute('src','/api/v61/projects/p/deployment-tests/task-1/result');
});

test('scene detail drawer recovers slow/failed reads and keeps focus, scroll lock and motion',async({page},info)=>{
 const tasks=Array.from({length:24},(_,index)=>({task_id:index===0?'open-task':`filler-task-${index}`,status:'SUCCEEDED',model_name:'模型 A',
  detection_batch:{batch_id:'batch-1',item_index:index,item_total:24,side:'A'}}));
 const detailFor=(task:Record<string,unknown>)=>({...task,result:{image_url:`/api/v61/projects/p/deployment-tests/${String(task.task_id)}/result`,
  detections:[{label:'smoke',confidence:.91,x1:5,y1:6,x2:50,y2:60}]}});
 let detailRequests=0,failRemaining=0,holdDetail=false,detailHeld=false,releaseDetail=()=>{};
 await page.route('**/app/**',route=>{
  const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v61/projects/p/deployment-tests')return route.fulfill({json:{ok:true,project_id:'p',items:tasks,next_cursor:''}});
  if(path.startsWith('/api/v61/projects/p/deployment-tests/')){
   const id=decodeURIComponent(path.split('/').pop()||'');
   if(path.endsWith('/result'))return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="64" height="48"/>'});
   detailRequests++;
   if(holdDetail){holdDetail=false;detailHeld=true;await new Promise<void>(resolve=>{releaseDetail=resolve})}
   if(failRemaining>0){failRemaining--;return route.fulfill({status:503,json:{detail:'场景详情暂不可用'}})}
   const task=tasks.find(item=>item.task_id===id);
   return route.fulfill({json:detailFor(task||tasks[0])});
  }
  return route.fulfill({json:{ok:true,items:[]}});
 });
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/scenario-validation');
 await expect(page.getByRole('row').filter({hasText:'open-task'})).toBeVisible();
 await page.evaluate(()=>window.scrollTo({top:180,behavior:'instant'}));
 await expect.poll(()=>page.evaluate(()=>Math.round(window.scrollY))).toBe(180);
 await page.evaluate(()=>{
  (globalThis as any).__scenarioDrawerEvents=[];
  for(const type of ['animationstart','animationend','transitionrun','transitionstart','transitionend','transitioncancel']){
   document.addEventListener(type,(event:any)=>{
    const node=event.target as Element;if(!(node instanceof Element)||!node.closest('.el-overlay,.el-drawer'))return;
    const style=getComputedStyle(node);
    (globalThis as any).__scenarioDrawerEvents.push({type,name:event.animationName||event.propertyName||'',duration:type.startsWith('animation')?style.animationDuration:style.transitionDuration,target:String(node.className),at:Math.round(performance.now())});
   },true);
  }
 });
 const trigger=page.getByRole('row').filter({hasText:'filler-task-15'}).getByRole('button',{name:'详情',exact:true});
 const drawer=page.getByRole('dialog',{name:'场景检测详情'});
 holdDetail=true;
 await trigger.click();
 await expect(drawer).toBeVisible();
 await expect.poll(()=>detailHeld).toBe(true);
 const openedScroll=await page.evaluate(()=>Math.round(window.scrollY));
 expect(openedScroll).toBeGreaterThan(0);
 await expect(drawer.getByRole('status')).toContainText('正在读取场景检测详情…');
 expect(await page.evaluate(()=>{const active=document.activeElement;return active instanceof HTMLElement&&!!active.closest('.el-overlay')})).toBe(true);
 expect(await page.evaluate(()=>document.body.classList.contains('el-popup-parent--hidden'))).toBe(true);
 await page.mouse.move(300,350);await page.mouse.wheel(0,260);await page.waitForTimeout(100);
 expect(await page.evaluate(()=>Math.round(window.scrollY))).toBe(openedScroll);
 releaseDetail();
 await expect(drawer.getByText('检测明细（1）',{exact:true})).toBeVisible();
 await expect(drawer).toContainText('smoke');
 await page.screenshot({path:info.outputPath('scenario-drawer-slow-read-success-1440x900.png'),animations:'disabled'});
 await page.keyboard.press('Escape');
 await expect(drawer).toBeHidden();
 await expect(trigger).toBeFocused();
 await expect.poll(()=>page.evaluate(()=>document.body.classList.contains('el-popup-parent--hidden'))).toBe(false);
 expect(await page.evaluate(()=>Math.round(window.scrollY))).toBe(openedScroll);
 for(let cycle=0;cycle<3;cycle++){
  await trigger.click();
  await expect(drawer).toBeVisible();
  await expect(drawer.getByText('检测明细（1）',{exact:true})).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(drawer).toBeHidden();
  await expect(trigger).toBeFocused();
  await expect.poll(()=>page.evaluate(()=>document.body.classList.contains('el-popup-parent--hidden'))).toBe(false);
 }
 await trigger.click();
 await expect(drawer).toBeVisible();
 await expect(drawer.getByText('检测明细（1）',{exact:true})).toBeVisible();
 await page.keyboard.press('Escape');
 const reopenDuringLeave=await page.locator('.el-drawer-fade-leave-active').count()>0;
 expect(reopenDuringLeave,'drawer is still leaving when the trigger regains focus').toBe(true);
 await expect(trigger).toBeFocused();
 await trigger.press('Enter');
 await expect(drawer).toBeVisible();
 const drawerOverlay=page.locator('.el-overlay.is-drawer').filter({has:drawer});
 await expect(drawerOverlay).not.toHaveClass(/el-drawer-fade-(?:enter|leave)-active/);
 await expect.poll(()=>drawerOverlay.evaluate(node=>
  node.getAnimations({subtree:true}).filter(animation=>animation.pending||animation.playState==='running').length
 )).toBe(0);
 await expect(drawer).toBeVisible();
 await expect.poll(()=>page.evaluate(()=>document.body.classList.contains('el-popup-parent--hidden'))).toBe(true);
 const finalCloseEventIndex=await page.evaluate(()=>(globalThis as any).__scenarioDrawerEvents.length as number);
 await page.keyboard.press('Escape');
 await expect(drawer).toBeHidden();
 await expect(trigger).toBeFocused();
 await expect.poll(()=>page.evaluate(()=>document.body.classList.contains('el-popup-parent--hidden'))).toBe(false);
 const closeState=await page.evaluate(startIndex=>{
  const events=(globalThis as any).__scenarioDrawerEvents as Array<{type:string;name:string;target:string}>;
  const overlay=document.querySelector('.el-overlay.is-drawer');
  const active=document.activeElement as HTMLElement|null;
  const leaveTransitions=events.slice(startIndex).filter(event=>{
   const classes=event.target.split(/\s+/);
   return (event.name==='transform'&&classes.includes('el-drawer'))||
    (event.name==='background-color'&&classes.includes('el-overlay')&&classes.includes('is-drawer'));
  }).map(({name,type})=>({name,type}));
  return {drawerVisible:[...document.querySelectorAll<HTMLElement>('.el-drawer')].some(node=>node.getClientRects().length>0),
   overlayVisible:overlay?overlay.getClientRects().length>0:false,
   bodyLocked:document.body.classList.contains('el-popup-parent--hidden'),bodyWidth:document.body.style.width,
   scrollY:Math.round(window.scrollY),focusedText:active?.textContent?.trim()||'',
   leaveTransitions};
 },finalCloseEventIndex);
 expect(closeState.drawerVisible).toBe(false);
 expect(closeState.overlayVisible).toBe(false);
 expect(closeState.bodyLocked).toBe(false);
 expect(closeState.bodyWidth).toBe('');
 expect(closeState.scrollY).toBe(openedScroll);
 expect(closeState.focusedText).toContain('详情');
 // Chrome may cancel a running transition when the drawer is hidden. Verify
 // that the same real CSS transition ran and settled, alongside the closed UI.
 const settledTransition=closeState.leaveTransitions.some((event,index,events)=>
  ['transitionend','transitioncancel'].includes(event.type)&&events.slice(0,index).some(start=>
   start.name===event.name&&start.type==='transitionrun'));
 expect(settledTransition,`drawer leave transition events ${JSON.stringify(closeState.leaveTransitions)}`).toBe(true);
 const scrollBounds=await page.evaluate(()=>Math.max(0,document.documentElement.scrollHeight-innerHeight));
 const wheelDelta=closeState.scrollY>=scrollBounds-1?-120:120;
 await page.mouse.move(300,450);await page.mouse.wheel(0,wheelDelta);
 await expect.poll(()=>page.evaluate(()=>Math.round(window.scrollY))).not.toBe(closeState.scrollY);
 const unlockedScroll=await page.evaluate(()=>Math.round(window.scrollY));
 await page.evaluate(y=>window.scrollTo(0,y),openedScroll);
 const lockLifecycle={reopenDuringLeave,closed:closeState,wheelDelta,unlockedScroll};
 failRemaining=2;
 const requestsBeforeFailure=detailRequests;
 await trigger.click();
 await expect(drawer).toBeVisible();
 const error=drawer.getByRole('alert');
 await expect(error).toContainText('场景详情暂不可用');
 const retryDetail=drawer.getByRole('button',{name:'重试读取详情',exact:true});
 await expect(retryDetail).toBeVisible();
 await expect.poll(()=>detailRequests).toBe(requestsBeforeFailure+1);
 await page.screenshot({path:info.outputPath('scenario-drawer-read-failure-1440x900.png'),animations:'disabled'});
 await retryDetail.click();
 await expect(error).toContainText('场景详情暂不可用');
 await expect.poll(()=>detailRequests).toBe(requestsBeforeFailure+2);
 await retryDetail.click();
 await expect(drawer.getByText('检测明细（1）',{exact:true})).toBeVisible();
 await expect(error).toHaveCount(0);
 await expect.poll(()=>detailRequests).toBe(requestsBeforeFailure+3);
 await page.screenshot({path:info.outputPath('scenario-drawer-retry-recovered-1440x900.png'),animations:'disabled'});
 await page.keyboard.press('Escape');
 await expect(drawer).toBeHidden();
 await expect(trigger).toBeFocused();
 const styleBeforeReduced=await page.evaluate(()=>{
  const events=(globalThis as any).__scenarioDrawerEvents as Array<{type:string,duration:string,name:string}>;
  return {events,transition:getComputedStyle(document.querySelector('.el-drawer')||document.body).transitionDuration};
 });
 expect(styleBeforeReduced.events.some(event=>event.type==='transitionrun'||event.type==='transitionstart')).toBe(true);
 await page.emulateMedia({reducedMotion:'reduce'});
 await page.evaluate(()=>{(globalThis as any).__scenarioDrawerEvents.length=0});
 await page.evaluate(()=>{
  (globalThis as any).__reducedDrawerStyles=[];
  const seen=new Set<string>(),record=()=>{
   for(const element of document.querySelectorAll('.el-drawer-fade-enter-active,.el-drawer-fade-leave-active,.el-drawer')){
    const style=getComputedStyle(element),key=`${element.className}|${style.transitionDuration}|${style.animationDuration}`;
    if(seen.has(key))continue;seen.add(key);
    (globalThis as any).__reducedDrawerStyles.push({className:String(element.className),transitionDuration:style.transitionDuration,animationDuration:style.animationDuration});
   }
  };
  const observer=new MutationObserver(record);
  observer.observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:['class']});
  (globalThis as any).__reducedDrawerObserver=observer;record();
 });
 await trigger.click();
 await expect(drawer).toBeVisible();
 await expect.poll(()=>page.evaluate(()=>(globalThis as any).__reducedDrawerStyles.some((style:any)=>
  style.className.includes('el-drawer-fade-enter-active')&&style.transitionDuration==='0s'))).toBe(true);
 const reducedStyles=await page.evaluate(()=>{
  (globalThis as any).__reducedDrawerObserver?.disconnect();
  return (globalThis as any).__reducedDrawerStyles;
 });
 await page.keyboard.press('Escape');
 await expect(drawer).toBeHidden();
 await expect(trigger).toBeFocused();
 const events=await page.evaluate(()=>(globalThis as any).__scenarioDrawerEvents);
 const motionEvidence={styleBeforeReduced,reducedStyles,reducedMotionEvents:events,lockLifecycle};
 writeFileSync(info.outputPath('scenario-drawer-motion-events.json'),JSON.stringify(motionEvidence,null,2));
 writeFileSync(info.outputPath('scenario-drawer-lock-lifecycle.json'),JSON.stringify(lockLifecycle,null,2));
 await info.attach('scenario-drawer-motion-events.json',{body:JSON.stringify(motionEvidence,null,2),contentType:'application/json'});
 await page.emulateMedia({reducedMotion:null});
});
