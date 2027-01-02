import {expect,test,type Page} from '@playwright/test';
import {resolve} from 'node:path';
import {writeFileSync} from 'node:fs';

async function assets(page:Page){
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.css')?'text/css':name.endsWith('.js')?'text/javascript':'text/html'});
 });
}
async function activeSnapshot(page:Page,key:string){
 return page.evaluate(key=>{
  const active=document.activeElement instanceof HTMLElement?document.activeElement:null;
  const dialog=active?.closest<HTMLElement>('.el-dialog');
  const overlays=[...document.querySelectorAll<HTMLElement>('.el-overlay')].filter(element=>element.getClientRects().length>0&&getComputedStyle(element).display!=='none'&&getComputedStyle(element).visibility!=='hidden');
  return {key,tag:active?.tagName||null,inEditor:!!active?.closest('.algorithm-editor'),inDetail:!!active?.closest('.algorithm-detail-dialog'),dialog:dialog?.querySelector('.el-dialog__title')?.textContent||dialog?.getAttribute('aria-label')||null,overlays:overlays.length,
   label:active?.getAttribute('aria-label')||active?.textContent?.replace(/\s+/g,' ').trim().slice(0,70)||null};
 },key);
}

test('algorithm editor focus stays in the top layer for create, card edit, detail edit, errors, readonly and saving',async({page},info)=>{
 let holdBasicOnce=false,heldBasic=false,releaseBasic=()=>{},failBasicOnce=false,basicReads=0;
 let holdPut=false,heldPut=false,releasePut=()=>{},putGate=new Promise<void>(resolve=>{releasePut=resolve}),putHeld=false,putSuccess=0;
 const algorithm={id:'m0',name:'隔离算法',algorithm_type:'yolo_ultralytics',source_type:'internal',editable:true,current_version_id:'v1',version_count:1,trainable:true,industry:'工业',remark:'',successful_training_count:1};
 const readonly={id:'m1',name:'只读算法',algorithm_type:'yolo_ultralytics',source_type:'internal',editable:false,current_version_id:'',version_count:0,trainable:false,industry:'工业',remark:'',successful_training_count:0};
 const version={id:'v1',algorithm_id:'m0',version_name:'原版本 V1',training_status:'SUCCEEDED',framework:'ultralytics',source_type:'LOCAL',has_model:true};
 await assets(page);
 await page.route('**/api/**',async route=>{
  const url=new URL(route.request().url()),path=url.pathname,method=route.request().method();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.614'}});
  if(path==='/api/v12/projects/p/algorithms')return route.fulfill({json:{ok:true,project_id:'p',items:[algorithm,readonly],total:2,page:1,page_size:10,filter_options:{industry:['工业'],algorithm_type:['yolo_ultralytics']}}});
  if(path==='/api/v12/projects/p/algorithms/m0'&&method==='PUT'){
   putHeld=true;await putGate;putSuccess++;const body=route.request().postDataJSON();algorithm.name=body.name;algorithm.industry=body.industry;algorithm.algorithm_type=body.algorithm_type;algorithm.remark=body.remark;return route.fulfill({json:{ok:true,algorithm}});
  }
  if(path==='/api/v12/projects/p/algorithms/m0'){
   if(url.searchParams.get('basic_only')==='true'){
    basicReads++;
    if(failBasicOnce){failBasicOnce=false;return route.fulfill({status:503,json:{detail:'隔离基本信息暂时不可用'}})}
    if(holdBasicOnce){holdBasicOnce=false;heldBasic=true;await new Promise<void>(resolve=>{releaseBasic=resolve})}
    return route.fulfill({json:{ok:true,project_id:'p',algorithm:algorithm.name==='隔离算法保存中'?{...algorithm,name:'隔离算法保存中'}:algorithm}});
   }
   return route.fulfill({json:{ok:true,project_id:'p',algorithm,items:[version],total:1,page:1,page_size:20,versions_deferred:false}});
  }
  if(path==='/api/v12/projects/p/algorithms/m1'){
   if(url.searchParams.get('basic_only')==='true')return route.fulfill({json:{ok:true,project_id:'p',algorithm:readonly}});
   return route.fulfill({json:{ok:true,project_id:'p',algorithm:readonly,items:[],total:0,page:1,page_size:20,versions_deferred:false}});
  }
  return route.fulfill({status:404,json:{detail:'unhandled '+method+' '+path}});
 });
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/algorithms');
 await expect(page.locator('.algorithm-card')).toHaveCount(2);
 await page.evaluate(()=>{
  (globalThis as any).__focusTimeline=[];
  for(const type of ['focusin','focusout']){
   document.addEventListener(type,(event:any)=>{
    const target=event.target instanceof Element?event.target:null,related=event.relatedTarget instanceof Element?event.relatedTarget:null;
    const describe=(node:Element|null)=>node?`${node.tagName}.${String(node.className).slice(0,55)}|${node.getAttribute('aria-label')||node.textContent?.replace(/\s+/g,' ').trim().slice(0,30)||''}`:'null';
    (globalThis as any).__focusTimeline.push({type,at:Math.round(performance.now()),target:describe(target),related:describe(related),active:describe(document.activeElement instanceof Element?document.activeElement:null)});
   },true);
  }
 });
 const timeline:Record<string,unknown>[]=[];
 const snap=async(key:string)=>{const value=await activeSnapshot(page,key);timeline.push(value);return value};
 const add=page.getByRole('button',{name:'新增算法',exact:true});
 const cardMore=page.getByRole('button',{name:'更多操作：隔离算法',exact:true});
 const editDialog=page.getByRole('dialog',{name:'编辑算法',exact:true});
 const visibleEditor=page.locator('.el-dialog.algorithm-editor:visible');
 await add.click();
 await expect(page.getByRole('dialog',{name:'新增算法',exact:true})).toBeVisible();
 await expect.poll(async()=>(await activeSnapshot(page,'poll')).inEditor).toBe(true);
 let state=await snap('new-open');
 expect(state).toMatchObject({inEditor:true,inDetail:false,dialog:'新增算法',overlays:1});
 expect(['INPUT','BUTTON','DIV']).toContain(state.tag);
 await page.keyboard.press('Tab');
 state=await snap('new-tab');
 expect(state).toMatchObject({inEditor:true,inDetail:false,dialog:'新增算法',overlays:1});
 await page.screenshot({path:info.outputPath('after-algorithm-new-focus-1440x900.png'),animations:'disabled'});
 await page.keyboard.press('Escape');
 await expect(page.getByRole('dialog',{name:'新增算法',exact:true})).toBeHidden();
 await expect(add).toBeFocused();
 state=await snap('new-closed');
 expect(state).toMatchObject({inEditor:false,overlays:0});
 holdBasicOnce=true;
 await cardMore.click();
 await page.getByRole('menuitem',{name:'基本编辑',exact:true}).click();
 await expect(visibleEditor).toHaveCount(1);
 await expect.poll(()=>heldBasic).toBe(true);
 await expect.poll(async()=>(await activeSnapshot(page,'poll')).inEditor).toBe(true);
 state=await snap('card-slow-basic');
 expect(state).toMatchObject({inEditor:true,inDetail:false,overlays:1});
 expect(['算法基本信息','编辑算法']).toContain(state.dialog);
 await page.screenshot({path:info.outputPath('after-algorithm-card-edit-slow-focus-1440x900.png'),animations:'disabled'});
 releaseBasic();
 await expect(editDialog).toBeVisible();
 await expect(editDialog.getByRole('textbox',{name:'算法名称',exact:true})).toHaveValue('隔离算法');
 state=await snap('card-basic-loaded');
 expect(state).toMatchObject({inEditor:true,dialog:'编辑算法',overlays:1});
 const tabStops:string[]=[];
 for(let index=0;index<14;index++){
  await page.keyboard.press('Tab');
  state=await snap(`card-tab-${index+1}`);
  expect(state).toMatchObject({inEditor:true,inDetail:false,dialog:'编辑算法',overlays:1});
  tabStops.push(String(state.label));
 }
 expect(new Set(tabStops).size).toBeGreaterThanOrEqual(3);
 expect(tabStops.slice(1).includes(tabStops[0]),'Tab focus cycles back inside the top editor').toBe(true);
 for(let index=0;index<8;index++){
  await page.keyboard.press('Shift+Tab');
  state=await snap(`card-shift-tab-${index+1}`);
  expect(state).toMatchObject({inEditor:true,inDetail:false,dialog:'编辑算法',overlays:1});
 }
 await page.screenshot({path:info.outputPath('after-algorithm-card-edit-focus-trapped-1440x900.png'),animations:'disabled'});
 await page.keyboard.press('Escape');
 await expect(visibleEditor).toHaveCount(0);
 await expect(cardMore).toBeFocused();
 state=await snap('card-esc-closed');
 expect(state).toMatchObject({tag:'BUTTON',inEditor:false,overlays:0,label:'更多操作：隔离算法'});
 failBasicOnce=true;
 await cardMore.click();
 await page.getByRole('menuitem',{name:'基本编辑',exact:true}).click();
 await expect(visibleEditor.getByRole('alert').filter({hasText:'隔离基本信息暂时不可用'})).toBeVisible();
 await expect.poll(async()=>(await activeSnapshot(page,'poll')).inEditor).toBe(true);
 state=await snap('card-basic-503');
 expect(state).toMatchObject({inEditor:true,dialog:'算法基本信息',overlays:1});
 await page.screenshot({path:info.outputPath('after-algorithm-basic-503-focus-1440x900.png'),animations:'disabled'});
 await page.keyboard.press('Escape');
 await expect(visibleEditor).toHaveCount(0);
 await expect(cardMore).toBeFocused();
 const readonlyMore=page.getByRole('button',{name:'更多操作：只读算法',exact:true});
 await readonlyMore.click();
 await page.getByRole('menuitem',{name:'基本编辑',exact:true}).click();
 const readonlyDialog=page.getByRole('dialog',{name:'算法基本信息',exact:true});
 await expect(readonlyDialog).toBeVisible();
 await expect.poll(async()=>(await activeSnapshot(page,'poll')).inEditor).toBe(true);
 state=await snap('readonly-open');
 expect(state).toMatchObject({inEditor:true,inDetail:false,dialog:'算法基本信息',overlays:1});
 await expect(readonlyDialog.getByRole('textbox',{name:'算法名称',exact:true})).toBeDisabled();
 await page.screenshot({path:info.outputPath('after-algorithm-readonly-focus-1440x900.png'),animations:'disabled'});
 await page.keyboard.press('Escape');
 await expect(readonlyDialog).toBeHidden();
 await expect(readonlyMore).toBeFocused();
 await page.locator('.algorithm-title-link').filter({hasText:'隔离算法'}).click();
 const detailDialog=page.getByRole('dialog',{name:'隔离算法',exact:true});
 await expect(detailDialog).toBeVisible();
 const detailMore=detailDialog.getByRole('button',{name:'更多操作：隔离算法',exact:true});
 await detailMore.click();
 await page.getByRole('menuitem',{name:'基本编辑',exact:true}).click();
 await expect(editDialog).toBeVisible();
 await expect.poll(async()=>(await activeSnapshot(page,'poll')).inEditor).toBe(true);
 state=await snap('detail-edit-open');
 expect(state).toMatchObject({inEditor:true,inDetail:false,dialog:'编辑算法',overlays:2});
 for(let index=0;index<10;index++){
  await page.keyboard.press(index%2?'Shift+Tab':'Tab');
  state=await snap(`detail-tab-${index+1}`);
  expect(state).toMatchObject({inEditor:true,inDetail:false,dialog:'编辑算法',overlays:2});
 }
 await page.screenshot({path:info.outputPath('after-algorithm-detail-edit-focus-trapped-1440x900.png'),animations:'disabled'});
 await page.keyboard.press('Escape');
 await expect(editDialog).toBeHidden();
 await expect(detailDialog).toBeVisible();
 await expect(detailMore).toBeFocused();
 state=await snap('detail-edit-esc');
 expect(state).toMatchObject({inEditor:false,inDetail:true,dialog:'隔离算法',overlays:1,label:'更多操作：隔离算法'});
 await page.keyboard.press('Escape');
 await expect(detailDialog).toBeHidden();
 holdPut=true;
 await cardMore.click();
 await page.getByRole('menuitem',{name:'基本编辑',exact:true}).click();
 await expect(editDialog).toBeVisible();
 const nameInput=editDialog.getByRole('textbox',{name:'算法名称',exact:true});
 await expect(nameInput).toHaveValue('隔离算法');
 await nameInput.fill('隔离算法保存中');
 await editDialog.getByRole('button',{name:'保存并核验',exact:true}).click();
 await expect.poll(()=>putHeld).toBe(true);
 await expect.poll(async()=>(await activeSnapshot(page,'poll')).inEditor).toBe(true);
 state=await snap('saving-held');
 expect(state).toMatchObject({inEditor:true,dialog:'编辑算法',overlays:1});
 await expect(editDialog.getByRole('button',{name:'保存并核验',exact:true})).toBeDisabled();
 await expect(editDialog.getByRole('button',{name:'取消',exact:true})).toBeDisabled();
 await expect(visibleEditor).toHaveCount(1);
 await page.screenshot({path:info.outputPath('after-algorithm-saving-focus-1440x900.png'),animations:'disabled'});
 await page.keyboard.press('Escape');
 await page.waitForTimeout(250);
 await expect(editDialog).toBeVisible();
 state=await snap('saving-escape');
 expect(state).toMatchObject({inEditor:true,dialog:'编辑算法',overlays:1});
 releasePut();
 await expect(editDialog).toBeHidden();
 await expect.poll(()=>putSuccess).toBe(1);
 const focusEvents=await page.evaluate(()=>(globalThis as any).__focusTimeline);
 writeFileSync(info.outputPath('algorithm-editor-focus-timeline.json'),JSON.stringify({timeline,tabStops,focusEvents,basicReads,putSuccess},null,2));
 await info.attach('algorithm-editor-focus-timeline.json',{body:JSON.stringify({timeline,tabStops,focusEvents,basicReads,putSuccess},null,2),contentType:'application/json'});
});
