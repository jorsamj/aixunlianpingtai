import {test,expect,type Page} from '@playwright/test';
import {uxSample} from './ux-sample-evidence';
import {resolve} from 'node:path';
import {writeFileSync} from 'node:fs';
async function assets(page:Page){
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  if(name.includes('..'))throw new Error('unsafe fixture asset');
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.css')?'text/css':name.endsWith('.js')?'text/javascript':'text/html'});
 });
}
function hashParams(value:string){
 return new URLSearchParams(value.slice(value.indexOf('?')+1));
}

for(const body of ['<html>Session expired</html>', '']){
 test(`expired SPA session keeps its deep link with a ${body ? 'gateway HTML' : 'blank'} 401`,async({page})=>{
  await assets(page);
  await page.route('**/api/auth/session',route=>route.fulfill({status:401,contentType:'text/html',body}));
  await page.route('**/login?*',route=>route.fulfill({body:'隔离登录页'}));
  const entry='/app/#/projects/p/algorithms?source=training';
  await page.goto(entry);
  await expect(page).toHaveURL(`/login?next=${encodeURIComponent(entry)}`);
 });
}

test('algorithm library shows the structured API refusal and hides gateway response bodies',async({page})=>{
 await assets(page);
 await page.route('**/api/auth/session',route=>route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}}));
 await page.route('**/api/projects',route=>route.fulfill({json:[{id:'p',name:'隔离项目'}]}));
 const catalog='**/api/v12/projects/p/algorithms?*';
 await page.route(catalog,route=>route.fulfill({status:403,json:{detail:{code:'FORBIDDEN',message:'项目访问已撤销',solution:'请切换项目'}}}));
 await page.goto('/app/#/projects/p/algorithms');
 await expect(page.getByText(/项目访问已撤销.*请切换项目/s)).toBeVisible();
 await page.unroute(catalog);
 await page.route(catalog,route=>route.fulfill({status:502,contentType:'text/html',body:'<html>internal upstream</html>'}));
 await page.reload();
 await expect(page.getByText('请求失败（HTTP 502）',{exact:true})).toBeVisible();
 await expect(page.getByText(/internal upstream/)).toHaveCount(0);
 await page.unroute(catalog);
 await page.route(catalog,route=>route.fulfill({status:204}));
 await page.reload();
 await expect(page.getByText('响应缺少有效 JSON（HTTP 204）',{exact:true})).toBeVisible();
});

test('algorithm cards keep the first visible initial and a neutral monogram when name is missing',async({page},info)=>{
 await assets(page);
 const pageErrors:string[]=[];
 page.on('pageerror',error=>pageErrors.push(error.message));
 const rows=['  安全帽','YOLO','123算法','超长中文名称的算法示例','',null].map((name,index)=>({
  id:`m${index}`,name,algorithm_type:'yolo_ultralytics',source_type:'local',trainable:true,
  version_count:0,successful_training_count:0,industry:'工业',remark:'',
 }));
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/v12/projects/p/algorithms')return route.fulfill({json:{ok:true,project_id:'p',items:rows,total:rows.length,page:1,page_size:20,filter_options:{}}});
  return route.fulfill({status:404,json:{detail:'unhandled fixture request'}});
 });
 await page.goto('/app/#/projects/p/algorithms');
 await page.setViewportSize({width:1440,height:900});
 const libraryHeader=page.locator('.algorithm-library > .algorithm-library-heading');
 const libraryTitle=libraryHeader.getByRole('heading',{name:'算法库',exact:true});
 const syncButton=libraryHeader.getByRole('button',{name:'同步畅联云',exact:true});
 const addButton=libraryHeader.getByRole('button',{name:'新增算法',exact:true});
 await expect(libraryTitle).toBeVisible();
 await expect(syncButton).toBeVisible();
 await expect(addButton).toBeVisible();
 await expect(page.getByRole('heading',{name:'算法库',exact:true})).toHaveCount(1);
 await expect(page.locator('#workspace-page-actions .el-button')).toHaveCount(0);
 const headerBox=await libraryHeader.boundingBox(),titleBox=await libraryTitle.boundingBox(),addBox=await addButton.boundingBox();
 expect(headerBox&&titleBox&&addBox).toBeTruthy();
 expect(titleBox!.y).toBeGreaterThanOrEqual(headerBox!.y-1);
 expect(addBox!.y).toBeGreaterThanOrEqual(headerBox!.y-1);
 expect(addBox!.y+addBox!.height).toBeLessThanOrEqual(headerBox!.y+headerBox!.height+1);
 await page.screenshot({path:info.outputPath('ux-algorithm-local-heading-1440x900.png'),animations:'disabled'});
 const addSize=await addButton.boundingBox();
 await expect(addButton).toHaveCSS('background-color','rgb(49, 91, 232)');
 await addButton.hover();
 await expect(addButton).toHaveCSS('background-color','rgb(37, 79, 210)');
 await expect(addButton).toHaveCSS('box-shadow',/0px 4px 10px/);
 await page.screenshot({path:info.outputPath('ux-algorithm-primary-hover-1440x900.png'),animations:'disabled'});
 await page.mouse.down();
 await expect(addButton).toHaveCSS('background-color','rgb(28, 64, 180)');
 await expect(addButton).toHaveCSS('box-shadow',/inset/);
 await expect(addButton).not.toHaveCSS('box-shadow',/0px 4px 10px/);
 await expect(addButton).toHaveCSS('filter','brightness(0.97)');
 await page.screenshot({path:info.outputPath('ux-algorithm-primary-mousedown-1440x900.png'),animations:'disabled'});
 await page.mouse.move(1,1);
 await expect(page.getByRole('dialog')).toHaveCount(0);
 await page.screenshot({path:info.outputPath('ux-algorithm-primary-drag-out-1440x900.png'),animations:'disabled'});
 await page.mouse.up();
 await expect(addButton).toHaveCSS('background-color','rgb(49, 91, 232)');
 await expect(page.getByRole('dialog')).toHaveCount(0);
 const addSizeAfter=await addButton.boundingBox();
 expect(addSize&&addSizeAfter&&addSize.width===addSizeAfter.width&&addSize.height===addSizeAfter.height).toBe(true);
 await addButton.focus();
 await page.keyboard.press('Tab');
 await page.keyboard.press('Shift+Tab');
 await expect(addButton).toBeFocused();
 expect(await addButton.evaluate(node=>node.matches(':focus-visible'))).toBe(true);
 await expect(addButton).toHaveCSS('outline-style','solid');
 await page.screenshot({path:info.outputPath('ux-algorithm-primary-focus-visible-1440x900.png'),animations:'disabled'});
 await page.mouse.move(1,1);
 const cards=page.locator('.algorithm-card');
 await expect(cards).toHaveCount(6);
 await expect(cards.locator('.algorithm-mark')).toHaveText(['安','Y','1','超','算','算']);
 await page.evaluate(()=>{
  (globalThis as any).__v4DialogMotion=[];
  document.addEventListener('animationstart',(event:any)=>{
   const node=event.target as Element,style=getComputedStyle(node);
   (globalThis as any).__v4DialogMotion.push({name:event.animationName,duration:style.animationDuration,delay:style.animationDelay,target:String(node.className)});
  },true);
 });
 await cards.first().locator('.algorithm-title-link').click();
 const algorithmDialog=page.getByRole('dialog');
 await expect(algorithmDialog).toBeVisible();
 await expect.poll(()=>page.evaluate(()=>(globalThis as any).__v4DialogMotion.some((event:any)=>event.name==='modal-fade-in'&&event.duration==='0.2s'))).toBe(true);
 await expect.poll(()=>page.evaluate(()=>(globalThis as any).__v4DialogMotion.some((event:any)=>event.name==='dialog-fade-in'&&event.duration==='0.2s'))).toBe(true);
 const dialogMotion=await page.evaluate(()=>(globalThis as any).__v4DialogMotion);
 await info.attach('algorithm-dialog-motion-events.json',{body:JSON.stringify(dialogMotion,null,2),contentType:'application/json'});
 await expect(algorithmDialog.locator('.algorithm-detail-summary')).toContainText('尚未训练');
 await expect(algorithmDialog.locator('.algorithm-detail-summary')).toContainText('当前版本 未提供');
 const technicalInfo=algorithmDialog.locator('details.algorithm-metadata');
 const rawId=technicalInfo.getByText('m0',{exact:true});
 await expect(technicalInfo).not.toHaveAttribute('open');
 await expect(rawId).toBeHidden();
 await technicalInfo.locator('summary').click();
 await expect(rawId).toBeVisible();
 await technicalInfo.locator('summary').click();
 await expect(rawId).toBeHidden();
 await page.keyboard.press('Escape');
 await expect(algorithmDialog).toBeHidden();
 await expect.poll(()=>page.evaluate(()=>(globalThis as any).__v4DialogMotion.some((event:any)=>event.name==='modal-fade-out'&&event.duration==='0.14s'))).toBe(true);
 await expect.poll(()=>page.evaluate(()=>(globalThis as any).__v4DialogMotion.some((event:any)=>event.name==='dialog-fade-out'&&event.duration==='0.14s'))).toBe(true);
 await expect(cards.first().locator('.algorithm-title-link')).toBeFocused();
 await cards.nth(5).click();
 await expect(page.getByRole('dialog',{name:'未命名算法',exact:true})).toBeVisible();
 await page.keyboard.press('Escape');
 await expect(page.getByRole('dialog')).toBeHidden();
 expect(pageErrors).toEqual([]);
});

test('algorithm trainable toggle preserves unsubmitted query, industry and source filters',async({page},info)=>{
 await assets(page);
 const rows=[
  {id:'safe',name:'安全帽识别',algorithm_type:'yolo_ultralytics',source_type:'internal',trainable:true,industry:'消防',version_count:0,successful_training_count:0},
  {id:'fire',name:'明火检测',algorithm_type:'yolo_ultralytics',source_type:'external',trainable:false,industry:'工业',version_count:0,successful_training_count:0},
  {id:'enter',name:'人员闯入',algorithm_type:'yolo_ultralytics',source_type:'internal',trainable:true,industry:'安防',version_count:0,successful_training_count:0},
 ];
 const algorithmRequests:URL[]=[];
 await page.route('**/api/**',route=>{
  const url=new URL(route.request().url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.602'}});
  if(path==='/api/v12/projects/p/algorithms'){
   algorithmRequests.push(url);
   const query=url.searchParams.get('query')||'',training=url.searchParams.get('training_state')||'all';
   const industry=url.searchParams.get('industry')||'',source=url.searchParams.get('source_type')||'';
   const items=rows.filter(row=>(!query||row.name.includes(query))&&(training!=='trainable'||row.trainable)&&(!industry||row.industry===industry)&&(!source||row.source_type===source));
   return route.fulfill({json:{ok:true,project_id:'p',items,total:items.length,page:1,page_size:10,
    filter_options:{industry:['消防','工业','安防'],algorithm_type:['yolo_ultralytics']}}});
  }
  return route.fulfill({status:404,json:{detail:'unhandled fixture request'}});
 });
 await page.goto('/app/#/projects/p/algorithms');
 const cards=page.locator('.algorithm-card');
 const count=page.locator('.algorithm-result-count strong');
 const search=page.getByRole('textbox',{name:'搜索算法',exact:true});
 const toggle=page.getByRole('button',{name:'仅看可训练',exact:true});
 const toggleIcon=toggle.locator('.el-icon');
 const toggleBefore=await toggle.boundingBox();
 const callsBeforePointer=algorithmRequests.length;
 await expect(page.locator('.project-identity')).toHaveText('隔离项目');
 await expect(page.locator('.project-identity')).toHaveAttribute('aria-label','当前项目');
 await expect(page.getByRole('combobox',{name:'当前项目',exact:true})).toHaveCount(0);
 await expect(cards).toHaveCount(3);
 await expect(toggle).toHaveAttribute('aria-pressed','false');
 await expect(toggle).toHaveCSS('background-color','rgb(255, 255, 255)');
 await expect(toggle).toHaveCSS('border-color','rgb(220, 227, 237)');
 await expect(toggle).not.toHaveClass(/is-loading|is-disabled/);
 await expect(toggleIcon.locator('svg')).toHaveCSS('visibility','hidden');
 const offMark=await toggleIcon.evaluate(node=>{const style=getComputedStyle(node,'::after');return {content:style.content,width:style.borderTopWidth,style:style.borderTopStyle,radius:style.borderRadius,color:style.color}});
 expect(offMark.content).not.toBe('none');
 expect(offMark.content).not.toBe('normal');
 expect(offMark.width).not.toBe('0px');
 expect(offMark.style).toBe('solid');
 expect(offMark.radius).toBe('50%');
 await page.screenshot({path:info.outputPath('ux-algorithm-trainable-off-1440x900.png'),animations:'disabled'});
 const toggleBox=await toggle.boundingBox();
 if(!toggleBox)throw new Error('仅看可训练按钮未渲染');
 await page.mouse.move(toggleBox.x+toggleBox.width/2,toggleBox.y+toggleBox.height/2);
 await expect(toggle).toHaveCSS('background-color','rgb(237, 244, 255)');
 await page.screenshot({path:info.outputPath('ux-algorithm-trainable-off-hover-1440x900.png'),animations:'disabled'});
 await page.mouse.down();
 await expect(toggle).toHaveCSS('background-color','rgb(223, 232, 248)');
 await expect(toggle).toHaveCSS('box-shadow',/inset/);
 await expect(toggleIcon.locator('svg')).toHaveCSS('visibility','hidden');
 await page.screenshot({path:info.outputPath('ux-algorithm-trainable-off-active-1440x900.png'),animations:'disabled'});
 await page.mouse.move(1,1);
 await page.mouse.up();
 await expect(toggle).toHaveCSS('background-color','rgb(255, 255, 255)');
 await expect(toggle).toHaveAttribute('aria-pressed','false');
 expect(algorithmRequests.length).toBe(callsBeforePointer);
 await toggle.focus();
 await page.keyboard.press('Tab');
 await page.keyboard.press('Shift+Tab');
 await expect(toggle).toBeFocused();
 expect(await toggle.evaluate(node=>node.matches(':focus-visible'))).toBe(true);
 await expect(toggle).toHaveCSS('outline-style','solid');
 await page.screenshot({path:info.outputPath('ux-algorithm-trainable-off-focus-1440x900.png'),animations:'disabled'});
 await page.mouse.move(1,1);
 await search.fill('安全帽');
 await toggle.click();
 await expect.poll(()=>algorithmRequests.at(-1)?.searchParams.get('training_state')).toBe('trainable');
 expect(algorithmRequests.at(-1)?.searchParams.get('query')).toBe('安全帽');
 await expect(search).toHaveValue('安全帽');
 await expect(toggle).toHaveAttribute('aria-pressed','true');
 await page.mouse.move(1,1);
 await expect(toggle).toHaveCSS('background-color','rgb(49, 91, 232)');
 await expect(toggle).toHaveCSS('color','rgb(255, 255, 255)');
 await expect(toggleIcon.locator('svg')).toHaveCSS('visibility','visible');
 expect(await toggleIcon.evaluate(node=>getComputedStyle(node,'::after').content)).toBe('none');
 expect(toggleBefore&&(await toggle.boundingBox())?.width===toggleBefore.width).toBe(true);
 await expect(toggle).toHaveCSS('transition-duration', /0\.14s/);
 await page.screenshot({path:info.outputPath('ux-algorithm-trainable-selected-1440x900.png'),animations:'disabled'});
 const queryButton=page.getByRole('button',{name:'查询',exact:true});
 const queryBox=await queryButton.boundingBox();
 if(!queryBox)throw new Error('查询按钮未渲染');
 const requestCountBeforeDrag=algorithmRequests.length;
 await page.mouse.move(queryBox.x+queryBox.width/2,queryBox.y+queryBox.height/2);
 await expect(queryButton).toHaveCSS('background-color','rgb(237, 244, 255)');
 await page.screenshot({path:info.outputPath('ux-algorithm-secondary-hover-1440x900.png'),animations:'disabled'});
 await page.mouse.down();
 await expect(queryButton).toHaveCSS('background-color','rgb(223, 232, 248)');
 await expect(queryButton).toHaveCSS('box-shadow', /inset/);
 await page.screenshot({path:info.outputPath('ux-algorithm-secondary-active-1440x900.png'),animations:'disabled'});
 await page.mouse.move(1,1);
 await page.mouse.up();
 await expect.poll(()=>algorithmRequests.length).toBe(requestCountBeforeDrag);
 await page.mouse.move(1,1);
 await expect(count).toHaveText('1');
 await expect(cards).toHaveCount(1);
 await expect(cards).toContainText('安全帽识别');
 await page.getByRole('button',{name:'重置',exact:true}).click();
 await expect(search).toHaveValue('');
 await expect(cards).toHaveCount(3);
 const trainingSelect=page.locator('.algorithm-filter-list .el-select').nth(3);
 await trainingSelect.click();
 await page.getByRole('option',{name:'可训练',exact:true}).click();
 await expect(toggle).toHaveAttribute('aria-pressed','true');
 await toggle.click();
 await expect.poll(()=>algorithmRequests.at(-1)?.searchParams.get('training_state')).toBe('all');
 await expect(toggle).toHaveAttribute('aria-pressed','false');
 await expect(toggleIcon.locator('svg')).toHaveCSS('visibility','hidden');
 await expect(page.locator('.algorithm-filter-meta')).not.toContainText('训练状态 · 可训练');
 await page.locator('.algorithm-filter-list .el-select').nth(1).click();
 await page.getByRole('option',{name:'消防',exact:true}).click();
 await page.locator('.algorithm-filter-list .el-select').nth(2).click();
 await page.getByRole('option',{name:'本平台',exact:true}).click();
 await toggle.click();
 await expect.poll(()=>algorithmRequests.at(-1)?.searchParams.get('training_state')).toBe('trainable');
 const direct=algorithmRequests.at(-1)!;
 expect(direct.searchParams.get('industry')).toBe('消防');
 expect(direct.searchParams.get('source_type')).toBe('internal');
 expect(direct.searchParams.get('query')).toBe('');
 await expect(page.locator('.algorithm-filter-meta')).toContainText('行业 · 消防');
 await expect(page.locator('.algorithm-filter-meta')).toContainText('来源 · 本平台');
 await expect(page.locator('.algorithm-filter-meta')).toContainText('训练状态 · 可训练');
 await expect(cards).toHaveCount(1);
 await expect(count).toHaveText('1');
 await trainingSelect.click();
 await page.getByRole('option',{name:'训练中',exact:true}).click();
 await expect(toggle).toHaveAttribute('aria-pressed','false');
 await expect.poll(()=>algorithmRequests.at(-1)?.searchParams.get('training_state')).toBe('training');
 await expect(page.locator('.algorithm-filter-meta')).toContainText('训练状态 · 训练中');
 await toggle.click();
 await expect.poll(()=>algorithmRequests.at(-1)?.searchParams.get('training_state')).toBe('trainable');
 await expect(toggle).toHaveAttribute('aria-pressed','true');
 expect(algorithmRequests.at(-1)?.searchParams.get('industry')).toBe('消防');
 expect(algorithmRequests.at(-1)?.searchParams.get('source_type')).toBe('internal');
 await expect(cards).toHaveCount(1);
 await expect(count).toHaveText('1');
 await page.getByRole('button',{name:'清空筛选',exact:true}).click();
 await expect(cards).toHaveCount(3);
 await expect(toggle).toHaveAttribute('aria-pressed','false');
 await expect(toggleIcon.locator('svg')).toHaveCSS('visibility','hidden');
 expect(toggleBefore&&(await toggle.boundingBox())?.width===toggleBefore.width).toBe(true);
 await page.emulateMedia({reducedMotion:'reduce'});
 await expect(toggle).toHaveCSS('transition-duration','0s');
 await page.emulateMedia({reducedMotion:null});
});

test('algorithm trainable toggle preserves server totals, pagination, empty and failure identity',async({page})=>{
 await assets(page);
 const trainable=Array.from({length:13},(_,index)=>({id:`safe-${index}`,name:`可训练算法 ${String(index+1).padStart(2,'0')}`,algorithm_type:'yolo_ultralytics',
  source_type:'internal',trainable:true,industry:'消防',version_count:0,successful_training_count:0}));
 const other=Array.from({length:4},(_,index)=>({id:`other-${index}`,name:`其他算法 ${index+1}`,algorithm_type:'yolo_ultralytics',
  source_type:'external',trainable:false,industry:'工业',version_count:0,successful_training_count:0}));
 const training=[{...trainable[0],id:'training-a',name:'训练中样本A'},{...trainable[1],id:'training-b',name:'训练中样本B'}];
 const requests:URL[]=[];
 let failNext=false;
 await page.route('**/api/**',route=>{
  const url=new URL(route.request().url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.614'}});
  if(path==='/api/v12/projects/p/algorithms'){
   requests.push(url);
   if(failNext){failNext=false;return route.fulfill({status:503,json:{detail:'隔离读取失败'}})}
   const state=url.searchParams.get('training_state')||'',query=url.searchParams.get('query')||'';
   const selected=query==='无结果'?[]:state==='trainable'?trainable:state==='training'?training:[...trainable,...other];
   const pageNo=Math.max(1,Number(url.searchParams.get('page'))||1);
   const items=selected.slice((pageNo-1)*10,pageNo*10);
   return route.fulfill({json:{ok:true,project_id:'p',items,total:selected.length,page:pageNo,page_size:10,
    filter_options:{industry:['消防','工业'],algorithm_type:['yolo_ultralytics']}}});
  }
  return route.fulfill({status:404,json:{detail:'unhandled fixture request'}});
 });
 await page.goto('/app/#/projects/p/algorithms');
 const cards=page.locator('.algorithm-card'),count=page.locator('.algorithm-result-count strong');
 const toggle=page.getByRole('button',{name:'仅看可训练',exact:true});
 const trainingSelect=page.locator('.algorithm-filter-list .el-select').nth(3);
 await expect(cards).toHaveCount(10);
 await expect(count).toHaveText('17');
 await page.locator('.pagination .btn-next').click();
 await expect.poll(()=>hashParams(page.url()).get('page')).toBe('2');
 await expect(cards).toHaveCount(7);
 await expect(count).toHaveText('17');
 expect(requests.at(-1)?.searchParams.get('page')).toBe('2');
 await toggle.click();
 await expect.poll(()=>hashParams(page.url()).get('training_state')).toBe('trainable');
 await expect.poll(()=>hashParams(page.url()).has('page')).toBe(false);
 await expect(cards).toHaveCount(10);
 await expect(count).toHaveText('13');
 await expect(toggle).toHaveAttribute('aria-pressed','true');
 expect(requests.at(-1)?.searchParams.get('training_state')).toBe('trainable');
 await page.locator('.pagination .btn-next').click();
 await expect.poll(()=>hashParams(page.url()).get('page')).toBe('2');
 await expect(cards).toHaveCount(3);
 await expect(count).toHaveText('13');
 expect(requests.at(-1)?.searchParams.get('training_state')).toBe('trainable');
 expect(requests.at(-1)?.searchParams.get('page')).toBe('2');
 await page.goBack();
 await expect.poll(()=>hashParams(page.url()).get('training_state')).toBe('trainable');
 await expect.poll(()=>hashParams(page.url()).has('page')).toBe(false);
 await expect(cards).toHaveCount(10);
 await expect(toggle).toHaveAttribute('aria-pressed','true');
 const search=page.getByRole('textbox',{name:'搜索算法',exact:true});
 await search.fill('无结果');
 await page.getByRole('button',{name:'查询',exact:true}).click();
 await expect(cards).toHaveCount(0);
 await expect(count).toHaveText('0');
 await expect(page.getByText('暂无匹配算法',{exact:true})).toBeVisible();
 await expect(page.locator('.algorithm-filter-meta')).toContainText('训练状态 · 可训练');
 await expect(toggle).toHaveAttribute('aria-pressed','true');
 failNext=true;
 await toggle.click();
 await expect(toggle).toHaveAttribute('aria-pressed','false');
 const failure=page.getByRole('alert').filter({hasText:'隔离读取失败'});
 await expect(failure).toBeVisible();
 await expect(failure).toContainText('保留上次读取成功的算法列表。');
 await expect(cards).toHaveCount(0);
 await toggle.click();
 await expect(toggle).toHaveAttribute('aria-pressed','true');
 await expect(failure).toHaveCount(0);
 await expect.poll(()=>requests.at(-1)?.searchParams.get('training_state')).toBe('trainable');
});

test('algorithm trainable toggle ignores a late trainable response after a newer toggle',async({page})=>{
 await assets(page);
 const trainable=Array.from({length:3},(_,index)=>({id:`safe-${index}`,name:`可训练算法 ${index+1}`,algorithm_type:'yolo_ultralytics',
  source_type:'internal',trainable:true,industry:'消防',version_count:0,successful_training_count:0}));
 const other=Array.from({length:2},(_,index)=>({...trainable[0],id:`other-${index}`,name:`其他算法 ${index+1}`,source_type:'external',trainable:false}));
 const all=[...trainable,...other];
 const requests:URL[]=[];
 let holdTrainable=false,releaseTrainable:()=>{},trainableStarted=false,lateReleased=false;
 await page.route('**/api/**',async route=>{
  const url=new URL(route.request().url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.614'}});
  if(path==='/api/v12/projects/p/algorithms'){
   requests.push(url);
   const state=url.searchParams.get('training_state')||'';
   if(state==='trainable'&&holdTrainable){
    trainableStarted=true;
    await new Promise<void>(resolve=>{releaseTrainable=resolve});
    lateReleased=true;
    try{
     return await route.fulfill({json:{ok:true,project_id:'p',items:trainable,total:trainable.length,page:1,page_size:10,
      filter_options:{industry:['消防'],algorithm_type:['yolo_ultralytics']}}});
    }catch{return;}
   }
   const selected=state==='training'?training:state==='trainable'?trainable:all;
   return route.fulfill({json:{ok:true,project_id:'p',items:selected,total:selected.length,page:1,page_size:10,
    filter_options:{industry:['消防'],algorithm_type:['yolo_ultralytics']}}});
  }
  return route.fulfill({status:404,json:{detail:'unhandled fixture request'}});
 });
 await page.goto('/app/#/projects/p/algorithms');
 const cards=page.locator('.algorithm-card'),count=page.locator('.algorithm-result-count strong');
 const toggle=page.getByRole('button',{name:'仅看可训练',exact:true});
 await expect(cards).toHaveCount(5);
 holdTrainable=true;
 await toggle.click();
 await expect.poll(()=>trainableStarted).toBe(true);
 expect(requests.at(-1)?.searchParams.get('training_state')).toBe('trainable');
 await toggle.click();
 await expect.poll(()=>hashParams(page.url()).has('training_state')).toBe(false);
 await expect(cards).toHaveCount(5);
 await expect(count).toHaveText('5');
 await expect(toggle).toHaveAttribute('aria-pressed','false');
 expect(requests.at(-1)?.searchParams.get('training_state')).toBe('all');
 holdTrainable=false;
 releaseTrainable();
 await expect.poll(()=>lateReleased).toBe(true);
 await page.waitForTimeout(150);
 await expect(cards).toHaveCount(5);
 await expect(cards.filter({hasText:'其他算法 1'})).toHaveCount(1);
 await expect(count).toHaveText('5');
 await expect(page).not.toHaveURL(/training_state=trainable/);
});


test('independent cards use canonical API for CRUD, versions and refresh without loading legacy code',async({page})=>{
 await assets(page);const calls:string[]=[],errors:string[]=[];page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>calls.push(new URL(r.url()).pathname));
 const records=Array.from({length:21},(_,i)=>({id:`a${i}`,name:`算法 ${i}`,remark:'',industry:'工业',algorithm_type:'yolo_ultralytics',source_type:'local',editable:true,current_version_id:i===0?'v1':'',version_count:i===0?2:i===2?undefined:0,trainable:true,training_status:i===0?'SUCCEEDED':undefined,map50_percent:i===0?75:undefined,successful_training_count:i===0?2:0,
  latest_created_version:i===0?{id:'v2',version_name:'待确认 V2'}:undefined}));
 let writes=0,holdBasic=false,basicHeld=false,releaseBasic=()=>{};
 await page.route('**/api/**',async route=>{
  const url=new URL(route.request().url()),method=route.request().method(),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'原会话'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'原项目'}]});
  if(path.endsWith('/versions/v1/external-weights'))return route.fulfill({json:{ok:true,items:[{weight_id:'weight-1',file_name:'edge.rknn',processing_label:'待处理'}]}});
  const root='/api/v12/projects/p/algorithms',id=decodeURIComponent(path.slice(root.length+1));
  if(method==='POST'){writes++;const row={...records[0],...route.request().postDataJSON(),id:'created',current_version_id:'',version_count:0};records.unshift(row);return route.fulfill({json:{ok:true,algorithm:{id:row.id}}})}
  if(method==='PUT'){writes++;Object.assign(records.find(row=>row.id===id)!,route.request().postDataJSON());return route.fulfill({json:{ok:true,algorithm:{id}}})}
  if(path===root){const rows=records.filter(row=>row.name.includes(url.searchParams.get('query')||'')),p=Number(url.searchParams.get('page')||1),size=Number(url.searchParams.get('page_size')||20);return route.fulfill({json:{ok:true,project_id:'p',items:rows.slice((p-1)*size,p*size),total:rows.length,page:p,page_size:size,filter_options:{industry:['工业'],algorithm_type:['yolo_ultralytics']}}})}
  const algorithm=records.find(row=>row.id===id),version={id:'v1',algorithm_id:id,version_name:'原版本 V1',training_status:'SUCCEEDED',framework:'ultralytics',source_type:'EXTERNAL_IMPORT',has_model:true,metrics:{map50:0.75}};
  if(url.searchParams.has('basic_only')){if(holdBasic){basicHeld=true;await new Promise<void>(r=>{releaseBasic=r})}return route.fulfill({json:{ok:true,project_id:'p',algorithm}}).catch(()=>{})}
  if(url.searchParams.has('version_id'))return route.fulfill({json:{ok:true,project_id:'p',algorithm_id:id,version,artifacts:{items:[],total:0,truncated:false}}});
  return route.fulfill({json:{ok:true,project_id:'p',algorithm,items:id==='a0'?[version,{...version,id:'v2',version_name:'待确认 V2',training_status:'FAILED',metrics:{}}]:[],total:id==='a0'?2:0,latest_created_version:id==='a0'?{id:'v2',version_name:'待确认 V2'}:null,page:1,page_size:20}});
 });
 await page.goto('/app/#/projects/p/algorithms');await expect(page.locator('.algorithm-card')).toHaveCount(10);await page.locator('.pagination .btn-next').click();await page.locator('.pagination .btn-next').click();await expect(page.locator('.algorithm-card')).toHaveCount(1);await page.locator('.pagination .btn-prev').click();await page.locator('.pagination .btn-prev').click();await expect(page.locator('.algorithm-card')).toHaveCount(10);
 await page.screenshot({path:'../test-results/vue-catalog/native-algorithm-library.png',animations:'disabled'});
 const card=(name:string)=>page.locator('.algorithm-card').filter({has:page.getByRole('link',{name,exact:true})});
 await expect(page.locator('.algorithm-card').first()).toContainText('75.0%');
 await expect(card('算法 0').getByText('2 个版本',{exact:true})).toBeVisible();
 await expect(card('算法 1').getByText('0 个版本',{exact:true})).toBeVisible();
 await expect(card('算法 2').locator('.algorithm-identity-meta')).not.toContainText('个版本');
 await page.getByRole('textbox',{name:/搜索算法/}).scrollIntoViewIfNeeded();
 await uxSample(page,'algorithm-library-states');
 await page.getByRole('link',{name:'算法 0',exact:true}).click();await expect(page.getByRole('region',{name:'算法详情与版本'}).getByText('原版本 V1',{exact:true})).toBeVisible();await expect(page.getByRole('row',{name:/待确认 V2/})).toBeVisible();await uxSample(page,'algorithm-versions');await page.getByRole('row',{name:/原版本 V1/}).getByRole('button',{name:'详情',exact:true}).click();await expect(page.getByRole('heading',{name:'模型版本详情',exact:true})).toBeVisible();await uxSample(page,'algorithm-version-drawer');const detail=page.getByRole('dialog',{name:'模型版本详情',exact:true});
 await expect(detail.getByRole('region',{name:'版本保存指标',exact:true}).locator(':scope > .readonly-facts .fact-text')).toHaveText('0.75');
 const weights=detail.getByRole('region',{name:'新畅联权重',exact:true});
 await expect(weights.getByRole('listitem')).toContainText('edge.rknn · 待处理');
 await expect(weights.getByRole('button',{name:'重试待处理权重'})).toBeEnabled();
 await expect(detail.getByRole('link',{name:'下载模型',exact:true})).toHaveAttribute('href','/api/v12/projects/p/algorithms/a0/versions/v1/download');
 await detail.getByRole('button',{name:'关闭此对话框',exact:true}).click();
 await expect(detail).toBeHidden();
 const conversion=page.getByRole('row',{name:/原版本 V1/}).getByRole('button',{name:'转换',exact:true});await conversion.click();
 const conversionRecords=page.getByRole('dialog',{name:'转换记录',exact:true});await expect(conversionRecords).toBeVisible();
 await conversionRecords.getByRole('button',{name:'新建转换',exact:true}).click();await expect(page).toHaveURL(/algorithm=a0&conversions=v1&convert_version=v1/);
 await page.getByRole('dialog',{name:'创建模型转换',exact:true}).getByRole('button',{name:'关闭此对话框',exact:true}).click();await expect(page).not.toHaveURL(/convert_version=/);
 await conversionRecords.getByRole('button',{name:'关闭',exact:true}).click();await expect(conversionRecords).toBeHidden();
 await page.reload();await expect(page.getByText('原版本 V1',{exact:true})).toBeVisible();
 await page.getByRole('dialog',{name:'算法 0',exact:true}).getByRole('button',{name:'关闭',exact:true}).click();
 await page.getByRole('button',{name:'新增算法',exact:true}).click();await page.getByRole('textbox',{name:'算法名称',exact:true}).fill('新本地算法');await page.getByRole('button',{name:'保存并核验',exact:true}).click();await expect(page.getByRole('dialog',{name:'新本地算法',exact:true}).getByRole('heading',{name:'新本地算法',exact:true})).toBeVisible();expect(writes).toBe(1);
 const algorithmDetails=page.getByRole('region',{name:'算法详情与版本',exact:true});await algorithmDetails.getByRole('button',{name:'更多操作：新本地算法',exact:true}).click();await uxSample(page,'algorithm-more-menu');await page.getByRole('menuitem',{name:'基本编辑',exact:true}).click();await expect(page.getByRole('textbox',{name:'算法名称',exact:true})).toHaveValue('新本地算法');await page.getByRole('textbox',{name:'算法名称',exact:true}).fill('修改后算法');await page.getByRole('button',{name:'保存并核验',exact:true}).click();await expect(page.getByRole('dialog',{name:'修改后算法',exact:true}).getByRole('heading',{name:'修改后算法',exact:true})).toBeVisible();await expect(algorithmDetails).toBeVisible();expect(writes).toBe(2);
 await page.getByRole('dialog',{name:'修改后算法',exact:true}).getByRole('button',{name:'关闭',exact:true}).click();
 await page.getByRole('textbox',{name:'搜索算法',exact:true}).fill('修改后');await page.getByRole('button',{name:'查询',exact:true}).click();await expect(page.locator('.algorithm-card')).toHaveCount(1);await page.reload();await expect(page.getByRole('textbox',{name:'搜索算法',exact:true})).toHaveValue('修改后');
 await page.goBack();await expect(page.locator('.algorithm-card')).toHaveCount(10);
  holdBasic=true;await page.getByRole('button',{name:'更多操作：修改后算法',exact:true}).click();await page.getByRole('menuitem',{name:'基本编辑',exact:true}).click();await expect.poll(()=>basicHeld).toBe(true);
  const pendingEditor=page.getByRole('dialog',{name:'算法基本信息',exact:true});
  await pendingEditor.getByRole('button',{name:'关闭此对话框',exact:true}).click();await expect(pendingEditor).toBeHidden();
  const detailDialog=page.getByRole('dialog',{name:'修改后算法',exact:true});
  if(await detailDialog.isVisible())await detailDialog.getByRole('button',{name:'关闭',exact:true}).click();
  await page.getByRole('button',{name:'新增算法',exact:true}).click();releaseBasic();await expect(page.getByRole('textbox',{name:'算法名称',exact:true})).toHaveValue('');
 expect(calls.some(url=>url==='/static/app.js'||url==='/static/main.mjs')).toBe(false);expect(errors).toEqual([]);
});
test('project switch aborts old reads and rejects an unlisted project',async({page})=>{
 await assets(page);let held=false,aborted=false,releaseRead=()=>{};
 page.on('requestfailed',r=>{if(r.url().includes('/projects/p/algorithms'))aborted=true});
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'同源会话'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'},{id:'q',name:'项目 Q'}]});
  const project=path.includes('/projects/p/')?'p':'q';if(project==='p'){held=true;await new Promise<void>(r=>{releaseRead=r})}
  await route.fulfill({json:{ok:true,project_id:project,items:[],total:0,page:1,page_size:20}}).catch(()=>{});
 });
 await page.goto('/app/#/projects/p/algorithms');await expect.poll(()=>held).toBe(true);await page.getByRole('combobox',{name:'当前项目'}).focus();await page.getByRole('combobox',{name:'当前项目'}).press('ArrowDown');await expect(page.getByRole('option',{name:'项目 Q',exact:true})).toBeVisible();await uxSample(page,'workspace-project-options');await page.getByRole('option',{name:'项目 Q',exact:true}).click();await expect(page).toHaveURL(/projects\/q\/algorithms/);releaseRead();await expect.poll(()=>aborted).toBe(true);
 await page.goto('/app/#/projects/foreign/algorithms');await expect(page.getByText('页面不存在，请从侧栏选择业务入口。')).toBeVisible();
});
test('anonymous shell returns to the existing login with its route preserved',async({page})=>{
 await assets(page);await page.route('**/api/auth/session',route=>route.fulfill({json:{authenticated:false}}));await page.goto('/app/#/projects/p/algorithms');await expect(page).toHaveURL(/\/login\?next=.*app/);
});

test('workspace revalidates a sibling tab session change and removes a revoked project',async({page,context})=>{
 await assets(page);
 let provider='local',projects=[{id:'p',name:'项目 P'}],hold=false,readHeld=false,aborted=false;
 let releaseRead=()=>{};
 page.on('requestfailed',request=>{
  if(request.url().includes('/projects/p/algorithms'))aborted=true;
 });
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider,user:{username:'同名操作人'}}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'browser-test'}});
  if(path==='/api/projects')return route.fulfill({json:projects});
  if(path==='/api/v12/projects/p/algorithms'&&hold){
   readHeld=true;
   await new Promise<void>(resolve=>{releaseRead=resolve});
  }
  return route.fulfill({json:{ok:true,project_id:'p',items:[],total:0,page:1,page_size:20}}).catch(()=>{});
 });
 const sibling=await context.newPage();
 await sibling.route('**/session-change-fixture',route=>route.fulfill({body:'另一标签页'}));
 await sibling.goto('/session-change-fixture');
 const announce=()=>sibling.evaluate(()=>{
  const channel=new BroadcastChannel('changlian-session-changed');
  channel.postMessage(null);
  channel.close();
 });
 hold=true;
 await page.goto('/app/#/projects/p/algorithms');
 await expect(page.getByText('本地账号',{exact:true})).toBeVisible();
 await expect.poll(()=>readHeld).toBe(true);

 projects=[];
 await announce();
 await expect(page.getByText('页面不存在，请从侧栏选择业务入口。')).toBeVisible();
 await expect(page.getByRole('button',{name:'新增算法'})).toHaveCount(0);
 await expect.poll(()=>aborted).toBe(true);
 releaseRead();

 hold=false;
 projects=[{id:'p',name:'项目 P'},{id:'q',name:'项目 Q'}];
 const granted=page.waitForResponse(response=>new URL(response.url()).pathname==='/api/projects'&&response.ok());
 await announce();
 await granted;
 await expect(page.locator('.app-content')).toHaveAttribute('aria-busy','false');
 await page.goto('/app/#/projects/p/algorithms');
 await expect(page.getByRole('heading',{name:'算法库',exact:true})).toBeVisible();
 provider='changlian';
 projects=[{id:'q',name:'项目 Q'}];
 await announce();
 await expect(page.getByText('畅联云账号',{exact:true})).toBeVisible();
 await expect(page.getByText('页面不存在，请从侧栏选择业务入口。')).toBeVisible();
 await expect(page.getByRole('button',{name:'新增算法'})).toHaveCount(0);
});


test('unknown algorithm writes survive refresh, stay project scoped and clear only after authoritative verification',async({page})=>{
 await assets(page);let writes=0,failRead=true,rejectWrite=false;
 const record={id:'committed',name:'待核算法',remark:'',industry:'',algorithm_type:'',editable:true,source_type:'local'};
 await page.route('**/api/**',async route=>{
  const request=route.request(),url=new URL(request.url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'同源会话'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'},{id:'q',name:'项目 Q'}]});
  if(request.method()==='POST'){writes++;if(rejectWrite)return route.fulfill({status:400,json:{detail:'明确拒绝'}});Object.assign(record,request.postDataJSON());return route.abort('failed')}
  if(url.searchParams.has('basic_only'))return failRead?route.fulfill({status:503,json:{detail:'读取暂不可用'}}):route.fulfill({json:{ok:true,project_id:'p',algorithm:record}});
  return route.fulfill({json:{ok:true,project_id:path.includes('/projects/p/')?'p':'q',algorithm:record,items:[],total:0,page:1,page_size:10}});
 });
 await page.goto('/app/#/projects/p/algorithms');await page.getByRole('button',{name:'新增算法',exact:true}).click();await page.getByRole('textbox',{name:'算法名称',exact:true}).fill(record.name);await page.getByRole('button',{name:'保存并核验',exact:true}).click();
 await expect(page.getByRole('button',{name:'新增算法',exact:true})).toBeDisabled();expect(writes).toBe(1);
 await page.reload();await expect(page.getByText('保存结果尚未核验，请先核对，勿重复提交。',{exact:true})).toBeVisible();await expect(page.getByRole('button',{name:'新增算法',exact:true})).toBeDisabled();
 await page.goto('/app/#/projects/q/algorithms');await expect(page.getByRole('button',{name:'新增算法',exact:true})).toBeEnabled();
 await page.goto('/app/#/projects/p/algorithms');await expect(page.getByRole('button',{name:'新增算法',exact:true})).toBeDisabled();
 await page.getByRole('textbox',{name:'待核算法 ID',exact:true}).fill(record.id);await page.getByRole('button',{name:'核对保存结果',exact:true}).click();await expect(page.getByText('读取暂不可用',{exact:true})).toBeVisible();expect(writes).toBe(1);
 failRead=false;record.name='不匹配的记录';await page.getByRole('button',{name:'核对保存结果',exact:true}).click();await expect(page.getByText('权威记录与待核内容不同，请核对原记录。',{exact:true})).toBeVisible();await expect(page.getByRole('button',{name:'新增算法',exact:true})).toBeDisabled();
 record.name='待核算法';await page.getByRole('button',{name:'核对保存结果',exact:true}).click();await expect(page.getByRole('heading',{name:'待核算法',exact:true})).toBeVisible();expect(writes).toBe(1);
 await page.reload();await expect(page.getByRole('heading',{name:'待核算法',exact:true})).toBeVisible();
 await page.getByRole('dialog',{name:'待核算法',exact:true}).getByRole('button',{name:'关闭',exact:true}).click();await expect(page.getByRole('button',{name:'新增算法',exact:true})).toBeEnabled();
 rejectWrite=true;await page.getByRole('button',{name:'新增算法',exact:true}).click();await page.getByRole('textbox',{name:'算法名称',exact:true}).fill('拒绝提交');await page.getByRole('button',{name:'保存并核验',exact:true}).click();await expect(page.getByText('明确拒绝',{exact:true})).toBeVisible();await page.reload();await expect(page.getByRole('button',{name:'新增算法',exact:true})).toBeEnabled();expect(writes).toBe(2);
});


test('library filters stay server scoped, expanding avoids list reload, and version notes use verified PUT',async({page})=>{
 await assets(page);let listCalls=0,note='原备注',writes=0,rollbacks=0;const queries:URLSearchParams[]=[];
 const algorithm={id:'a',name:'算法 A',provider_type:'',editable:true,remark:'算法说明',algorithm_type:'yolo_ultralytics',industry:'工业',source_type:'local',trainable:true,current_version_id:'v',rollback_target_version_id:'older',current_version:{id:'v',version_name:'当前 V1'},version_count:2,successful_training_count:12,map50_percent:0,updated_at:'2026-11-18'};
 const versions=[{id:'v',algorithm_id:'a',version_name:'当前 V1',training_status:'SUCCEEDED',has_model:true,has_lineage:true,has_evaluation:true},{id:'older',algorithm_id:'a',version_name:'历史版本',has_model:true}];
 await page.route('**/api/**',async route=>{
  const request=route.request(),url=new URL(request.url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'原会话'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'},{id:'q',name:'项目 Q'}]});
  if(request.method()==='PUT'){expect(path).toBe('/api/v12/projects/p/algorithms/a/versions/v');expect(Object.keys(request.postDataJSON())).toEqual(['remark']);note=request.postDataJSON().remark;writes++;return route.fulfill({json:{ok:true}})}
  if(request.method()==='POST'&&path.endsWith('/rollback')){
   expect(path).toBe('/api/v12/projects/p/algorithms/a/versions/older/rollback');
   expect(request.postDataJSON()).toEqual({delete_current_version:true,expected_current_version_id:'v'});
   rollbacks++;algorithm.current_version_id='older';algorithm.version_count=1;versions.shift();
   return route.fulfill({json:{ok:true,algorithm_id:'a',operation_id:'rollback-proof',action:'rollback_and_delete',deleted_version_id:'v',
    current_version_id:'older',previous_current_version_id:'v',cleanup_status:'cleanup_completed'}});
  }
  if(path.endsWith('/algorithms')){listCalls++;queries.push(url.searchParams);return route.fulfill({json:{ok:true,project_id:'p',items:[algorithm],total:1,page:1,page_size:10,filter_options:{industry:['工业'],algorithm_type:['yolo_ultralytics']},categories:[{id:'root',name:'父品目',parentId:''},{id:'leaf',name:'叶子品目',parentId:'root'}]}})}
  if(url.searchParams.has('version_id'))return route.fulfill({json:{ok:true,project_id:'p',algorithm_id:'a',version:{...versions[0],remark:note,metrics:{map50:0}},artifacts:{items:[],total:0,truncated:false}}});
  return route.fulfill({json:{ok:true,project_id:'p',algorithm,items:versions,total:versions.length,page:1,page_size:20}});
 });
 await page.goto('/app/#/projects/p/algorithms?sort=metric&training_state=trained&category_ids=leaf');await expect(page.locator('.algorithm-card')).toHaveCount(1);expect(queries.at(-1)?.get('library_view')).toBe('true');expect(queries.at(-1)?.get('sort')).toBe('metric');expect(queries.at(-1)?.get('training_state')).toBe('trained');expect(queries.at(-1)?.get('category_ids')).toBe('leaf');
 await expect(page.locator('.algorithm-card')).toContainText('12');await expect(page.locator('.algorithm-card')).toContainText('0.0%');const before=listCalls;
 await page.getByRole('link',{name:'算法 A',exact:true}).click();await expect(page.getByText('历史版本',{exact:true})).toBeVisible();expect(listCalls).toBe(before);
 const current=page.getByRole('row',{name:/当前 V1/});
 const historical=page.getByRole('row',{name:/历史版本/});
 const currentActions=current.getByRole('button',{name:'版本操作：当前 V1',exact:true});
 await expect(current.getByRole('button',{name:'模型交付',exact:true})).toBeVisible();
 await currentActions.click();
 await expect(page.getByRole('link',{name:'下载模型',exact:true})).toHaveAttribute('href','/api/v12/projects/p/algorithms/a/versions/v/download');
  await expect(page.getByRole('menuitem',{name:'回退本地版本',exact:true})).toHaveCount(0);
 await currentActions.click();
 await current.getByRole('button',{name:'详情',exact:true}).click();await expect(page.getByRole('textbox',{name:'版本备注',exact:true})).toHaveValue('原备注');await page.getByRole('textbox',{name:'版本备注',exact:true}).fill('新备注');await page.getByRole('button',{name:'保存版本备注并核验',exact:true}).click();await expect(page.getByRole('button',{name:'保存版本备注并核验',exact:true})).toBeDisabled();expect(writes).toBe(1);
 await page.getByRole('button',{name:'关闭此对话框',exact:true}).click();
 await historical.getByRole('button',{name:'版本操作：历史版本',exact:true}).click();
  const rollback=page.getByRole('menuitem',{name:'回退本地版本',exact:true});
 await expect(rollback).toHaveCount(1);
 await rollback.click();
 await expect(page.getByRole('dialog',{name:'删除当前版本并回退'})).toContainText('回到版本 历史版本（older）');
 expect(rollbacks).toBe(0);
 await page.getByRole('button',{name:'确认删除当前版本并回退',exact:true}).click();
 await expect(page.getByText(/rollback-proof/)).toBeVisible();
 expect(rollbacks).toBe(1);
 await page.getByRole('dialog',{name:'算法 A',exact:true}).getByRole('button',{name:'关闭',exact:true}).click();await expect(page.getByRole('region',{name:'算法详情与版本',exact:true})).toHaveCount(0);
 await page.reload();await expect(page).toHaveURL(/training_state=trained/);await expect(page.locator('.el-select').filter({has:page.getByRole('combobox',{name:'训练状态',exact:true})})).toContainText('已有训练版本');
 await page.getByRole('button',{name:'清空筛选',exact:true}).click();await expect(page).not.toHaveURL(/training_state=/);await expect.poll(()=>queries.at(-1)?.get('sort')).toBe('comprehensive');
 algorithm.source_type='EXTERNAL';algorithm.provider_type='CHANG_LIAN';
 versions.push({id:'external-history',algorithm_id:'a',version_name:'外部历史版本',has_model:true});
 algorithm.version_count=versions.length;
 await page.reload();
 await page.getByRole('link',{name:'算法 A',exact:true}).click();
 await page.getByRole('button',{name:'版本操作：外部历史版本',exact:true}).click();
 await expect(page.getByRole('menuitem',{name:'退役预检',exact:true})).toBeVisible();
  await expect(page.getByRole('menuitem',{name:'回退本地版本',exact:true})).toHaveCount(0);
 await expect(page.getByRole('menuitem',{name:'删除版本',exact:true})).toHaveCount(0);
 await page.getByRole('dialog',{name:'算法 A',exact:true}).getByRole('button',{name:'更多操作：算法 A',exact:true}).click();
 await expect(page.getByRole('menuitem',{name:'删除算法',exact:true})).toHaveCount(0);
 await page.getByRole('menuitem',{name:'基本信息',exact:true}).click();
 await expect(page.getByRole('textbox',{name:'算法名称',exact:true})).toBeDisabled();
});


test('algorithm catalog picker supports anchored multi-level selection, cancellation and scoped recent items',async({page},info)=>{
 await assets(page);
 let username='picker-user';
 const categories=[{id:'industry',name:'工业',parentId:''},{id:'vision',name:'视觉设备',parentId:'industry'},
  {id:'counting',name:'人员计数',parentId:'vision'},{id:'quality',name:'质量检测',parentId:'industry'},
  {id:'medical',name:'医疗',parentId:''}];
 const requests:string[]=[];
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'},{id:'q',name:'项目 Q'}]});
  if(path.endsWith('/algorithms')){const project=path.includes('/projects/q/')?'q':'p';requests.push(project+'|'+new URL(route.request().url()).searchParams.get('category_ids'));return route.fulfill({json:{ok:true,project_id:project,items:[],total:0,page:1,page_size:10,categories,filter_options:{algorithm_type:[],industry:[]}}});}
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/algorithms');
 const trigger=page.getByRole('button',{name:'算法品目',exact:true});
 await trigger.click();
 const picker=page.getByRole('region',{name:'选择算法品目',exact:true});
 await expect(picker.locator('.category-columns')).toBeVisible();
 await expect(trigger).toHaveAttribute('aria-expanded','true');
 await expect(page.getByRole('dialog')).toHaveCount(0);
 const anchor=await trigger.boundingBox(),dropdown=await picker.boundingBox();
 expect(anchor&&dropdown).not.toBeNull();
 expect(dropdown!.x).toBeLessThan(anchor!.x+anchor!.width);
 expect(dropdown!.x+dropdown!.width).toBeGreaterThan(anchor!.x);
 expect(dropdown!.y).toBeGreaterThanOrEqual(anchor!.y+anchor!.height);
 await picker.getByRole('button',{name:/工业/}).click();
 await picker.getByRole('button',{name:/视觉设备/}).click();
 await expect(picker.locator('.category-columns .el-checkbox').filter({hasText:'人员计数'})).toBeVisible();
 await picker.getByRole('textbox',{name:'搜索算法品目'}).fill('工业 / 视觉设备 / 人员计数');
 await picker.locator('.category-search-results label').filter({hasText:'人员计数'}).locator('.el-checkbox').click();
 await expect(picker.getByText('已选择 1 项',{exact:true})).toBeVisible();
 await page.getByRole('heading',{name:'算法库',exact:true}).click();
 await expect(picker).toBeHidden();
 await expect.poll(()=>requests.at(-1)).toBe('p|');
 await trigger.click();
 await expect(picker.getByText('已选择 0 项',{exact:true})).toBeVisible();
 await picker.getByRole('textbox',{name:'搜索算法品目'}).fill('人员计数');
 await picker.locator('.category-search-results label').filter({hasText:'人员计数'}).locator('.el-checkbox').click();
 await picker.getByRole('textbox',{name:'搜索算法品目'}).fill('质量检测');
 await picker.locator('.category-search-results label').filter({hasText:'质量检测'}).locator('.el-checkbox').click();
 await expect(picker.getByText('已选择 2 项',{exact:true})).toBeVisible();
 await picker.getByRole('textbox',{name:'搜索算法品目'}).clear();
 await picker.getByRole('button',{name:'工业',exact:true}).click();
 await picker.getByRole('button',{name:'视觉设备',exact:true}).click();
 await page.screenshot({path:info.outputPath('algorithm-category-dropdown.png'),animations:'disabled'});
 await picker.getByRole('button',{name:'确定',exact:true}).click();
 await expect.poll(()=>requests.at(-1)?.split('|')[1].split(',').sort()).toEqual(['counting','quality']);
 await expect(page.locator('.category-selected-tags')).toContainText('人员计数');
 await expect(page.locator('.category-selected-tags')).toContainText('质量检测');
 const pRecentKey='cl_vue_algorithm_category_recent_v1:'+JSON.stringify(['["","picker-user"]','p']);
 await expect.poll(()=>page.evaluate(key=>localStorage.getItem(key),pRecentKey)).toBe('["counting","quality"]');
 await page.goto('/app/#/projects/q/algorithms');
 await page.getByRole('button',{name:'算法品目',exact:true}).click();
 await picker.getByRole('button',{name:'最近使用',exact:true}).click();
 await expect(picker.getByText('暂无最近使用的品目',{exact:true})).toBeVisible();
 await page.goto('/app/#/projects/p/algorithms');
 await page.getByRole('button',{name:'算法品目',exact:true}).click();
 await picker.getByRole('button',{name:'最近使用',exact:true}).click();
 await expect(picker.locator('.category-search-results')).toContainText('工业 / 视觉设备 / 人员计数');
 username='other-user';
 await page.reload();
 await page.getByRole('button',{name:'算法品目',exact:true}).click();
 await picker.getByRole('button',{name:'最近使用',exact:true}).click();
 await expect(picker.getByText('暂无最近使用的品目',{exact:true})).toBeVisible();
});

test('ChangLian data preview reads products, versions and weights only on explicit actions',async({page})=>{
 await assets(page);
 const provider='/api/v63/external-algorithm-platform/provider';
 const calls:string[]=[];
 const product='9223372036854775801',version='9223372036854775802',weight='9223372036854775803';
 await page.route('**/api/**',route=>{
  const request=route.request(),url=new URL(request.url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/system/version')return route.fulfill({json:{version:'fixture'}});
  expect(path.startsWith(provider)).toBe(true);
  expect(request.method()).toBe('GET');
  calls.push(path.slice(provider.length)+url.search);
  if(path===provider+'/products')return route.fulfill({json:{response:{code:200,data:url.searchParams.get('status')==='1'?[{productId:product,productName:'安全帽'}]:[]}}});
  if(path===provider+'/versions/by-product/'+product)return route.fulfill({json:{response:{code:200,data:[{algoVersionId:version,versionName:'交付版本'}]}}});
  if(path===provider+'/weights/by-version/'+version)return route.fulfill({json:{response:{code:200,data:[{weightId:weight,fileName:'model.rknn'}]}}});
  if(path===provider+'/weights/'+weight)return route.fulfill({json:{response:{code:200,data:{weightId:weight,productId:product,algoVersionId:version,fileName:'model.rknn',tags:['安全帽']}}}});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/changlian-data');
 await expect(page.getByText('尚未读取畅联云')).toBeVisible();
 expect(calls).toEqual([]);
 await page.getByRole('button',{name:'读取畅联云',exact:true}).click();
 await expect(page.getByRole('button',{name:'安全帽',exact:true})).toBeVisible();
 expect(calls.sort()).toEqual(['/products?status=0','/products?status=1']);
 await page.getByRole('button',{name:'安全帽',exact:true}).click();
 await page.getByRole('button',{name:'交付版本',exact:true}).click();
 await page.getByRole('button',{name:'model.rknn',exact:true}).click();
 await expect(page.getByRole('dialog',{name:'权重文件详情'})).toContainText(weight);
 expect(calls.slice(2)).toEqual(['/versions/by-product/'+product,'/weights/by-version/'+version,'/weights/'+weight+'?withTags=true']);
});

test('workspace sign-in preserves provider controls, keyboard focus and error feedback',async({page})=>{
 await page.route('**/api/auth/session',route=>route.fulfill({json:{authenticated:false}}));
 const requests:Record<string,unknown>[]=[];
 await page.route('**/api/auth/login',route=>{
  requests.push(route.request().postDataJSON());
  return route.fulfill({status:401,json:{detail:'隔离环境：请核对账号和密码'}});
 });
 await page.goto('/static/login.html?next=%2Fapp%2F');
 const local=page.getByRole('button',{name:'本地登录',exact:true});
 const cloud=page.getByRole('button',{name:'畅联云登录',exact:true});
 await expect(local).toHaveAttribute('aria-pressed','true');
 await uxSample(page,'workspace-login-local');
 await cloud.focus();
 await cloud.press('Enter');
 await expect(cloud).toHaveAttribute('aria-pressed','true');
 await page.getByText('验证码信息（如畅联云要求）',{exact:true}).click();
 await page.getByLabel('用户名').fill('local-fixture');
 await page.locator('#loginPassword').fill('fixture-value');
 await page.getByLabel('验证码',{exact:true}).fill('fixture-code');
 await page.getByRole('button',{name:'登录',exact:true}).click();
 await expect(page.getByRole('alert')).toHaveText('隔离环境：请核对账号和密码');
 expect(requests).toEqual([{provider:'changlian',username:'local-fixture',password:'fixture-value',code:'fixture-code'}]);
 await uxSample(page,'workspace-login-provider-error');
 await local.click();
 await expect(page.getByLabel('验证码',{exact:true})).toBeHidden();
 await expect(page.locator('#loginPassword')).toBeEmpty();
 await expect(page.getByRole('alert')).toBeHidden();
});

test('overview and quality present the same scoped coverage and real failure links',async({page})=>{
 await assets(page);
 let holdSnapshot=false,snapshotCalls=0,releaseSnapshot:()=>void=()=>{};
 await page.route('**/api/**',async route=>{
  const url=new URL(route.request().url());
  expect(route.request().method()).toBe('GET');
  if(url.pathname==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(url.pathname==='/api/projects')return route.fulfill({json:[{id:'p',name:'巡检项目'}]});
  if(url.pathname==='/api/v53/bootstrap/snapshot'){
   expect(url.searchParams.get('preferred_project_id')).toBe('p');
   snapshotCalls++;
   if(holdSnapshot)await new Promise<void>(resolve=>{releaseSnapshot=resolve});
   return route.fulfill({json:{ok:true,project:{id:'p'},datasets:[{id:'d'}],algorithms_total:4,
    material_summary:{total:120,annotated:90,boxes:320},generated_at:'2026-12-04T12:00:00'}});
  }
  if(url.pathname.endsWith('/tasks/summary'))return route.fulfill({json:{ok:true,project_id:'p',window_days:7,total:8,prepare_total:2,counts:{FAILED:1,SUCCEEDED:7}}});
  if(url.pathname.endsWith('/tasks'))return route.fulfill({json:{ok:true,project_id:'p',next_cursor:null,
   items:[{task_id:'failed-one',project_id:'p',kind:'TRAINING',algorithm_name:'道路异物检测',status:'FAILED',error:'输入检查失败'}]}});
  if(url.pathname.endsWith('/annotation-tasks'))return route.fulfill({json:{ok:true,project_id:'p',items:[],next_cursor:null}});
  return route.fulfill({status:404,json:{detail:'unexpected '+url.pathname}});
 });
 await page.goto('/app/#/projects/p/overview');
 const failures=page.getByRole('region',{name:'待处理失败任务'});
 await expect(failures.getByText('输入检查失败',{exact:true})).toBeVisible();
 await expect(failures.getByRole('link',{name:'道路异物检测'})).toHaveAttribute('href',/task=failed-one/);
 await expect(page.getByText('75.0%',{exact:true})).toBeVisible();
 const refreshCore=page.getByRole('button',{name:'刷新概况',exact:true});
 expect(snapshotCalls).toBe(1);
 holdSnapshot=true;
 await refreshCore.evaluate(node=>{(node as HTMLButtonElement).click();(node as HTMLButtonElement).click()});
 await expect.poll(()=>snapshotCalls).toBe(2);
 await page.waitForTimeout(200);
 expect(snapshotCalls).toBe(2);
 await expect(refreshCore).toBeDisabled();
 holdSnapshot=false;
 releaseSnapshot();
 await expect(refreshCore).toBeEnabled();
 await uxSample(page,'overview-project-health');
 await page.getByRole('link',{name:'质量中心',exact:true}).click();
 await expect(page.getByRole('progressbar',{name:'素材标注覆盖率'})).toHaveAttribute('aria-valuenow','75');
 await uxSample(page,'quality-annotation-coverage');
});

test('quality centre restores filter and batch identity across reload, failure and return',async({page},info)=>{
 await assets(page);
 await page.setViewportSize({width:1280,height:720});
 const row=(id:string)=>({id,filename:`${id}.png`,split:'train',annotation_state:'unannotated',box_count:0});
 const issue=[row('issue-1')];
 const pending=[row('pending-1'),row('pending-2')];
 const processed=Array.from({length:31},(_,index)=>row(`processed-${index+1}`));
 const all=Array.from({length:30},(_,index)=>row(`all-${index+1}`));
 const materialRequests:{quality_status:string;cursor:string}[]=[];
 let failPendingOnce=false;
 await page.route('**/api/**',async route=>{
  const url=new URL(route.request().url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.614'}});
  if(path==='/api/v53/bootstrap/snapshot')return route.fulfill({json:{ok:true,project:{id:'p'},datasets:[],
   algorithms_total:0,material_summary:{total:65,annotated:0,boxes:0},generated_at:'2026-12-23T10:00:00+08:00'}});
  if(path==='/api/v62/projects/p/tasks/summary')return route.fulfill({json:{ok:true,project_id:'p',window_days:7,total:0,counts:{}}});
  if(path==='/api/v62/projects/p/tasks')return route.fulfill({json:{ok:true,project_id:'p',items:[],next_cursor:null,filter_options:{status:[]}}});
  if(path==='/api/v62/projects/p/smart-material-audit/status')return route.fulfill({json:{enabled:false,message:'隔离环境未启用智能分析'}});
  const materialId=path.match(/^\/api\/projects\/p\/annotations\/(all-\d+)$/)?.[1];
  if(materialId)return route.fulfill({json:{ok:true,project_id:'p',image:row(materialId),
   annotation:{annotation_state:'unannotated',boxes:[]},boxes_total:0,boxes_truncated:false}});
  if(path==='/api/v61/projects/p/materials'){
   const qualityStatus=url.searchParams.get('quality_status')||'';
   const cursor=url.searchParams.get('cursor')||'';
   materialRequests.push({quality_status:qualityStatus,cursor});
   if(failPendingOnce&&qualityStatus==='pending_decision'){
    failPendingOnce=false;
    return route.fulfill({status:503,json:{detail:'隔离读取失败'}});
   }
   let items=qualityStatus===''?all:qualityStatus==='issue'?issue:qualityStatus==='pending_decision'?pending:
    qualityStatus==='processed'?processed.slice(0,30):issue;
   let nextCursor:string|null=null;
   if(qualityStatus==='processed'){
    if(cursor==='processed-2'){items=processed.slice(30);nextCursor=null}
    else{items=processed.slice(0,30);nextCursor='processed-2'}
   }
   return route.fulfill({json:{ok:true,project_id:'p',items,next_cursor:nextCursor,total:items.length}});
  }
  return route.fulfill({status:404,json:{detail:'unhandled fixture request '+path}});
 });
 await page.goto('/app/#/projects/p/overview');
 await page.getByRole('link',{name:'质量中心',exact:true}).click();
 await page.getByRole('tab',{name:'素材与标注',exact:true}).click();
 const filterSelect=page.locator('.quality-centre .tools .el-select').first();
 await expect(page.getByRole('tab',{name:'素材与标注',exact:true})).toHaveAttribute('aria-selected','true');
 await expect(filterSelect).toContainText('质量问题');
 await expect(page.getByRole('row').filter({hasText:'issue-1.png'})).toBeVisible();
 expect(materialRequests).toEqual([{quality_status:'issue',cursor:''}]);
 await expect.poll(()=>hashParams(page.url()).get('quality_status')).toBe('issue');
 await filterSelect.click();
 await page.getByRole('option',{name:'待处理',exact:true}).click();
 await expect(page.getByRole('row').filter({hasText:'pending-1.png'})).toBeVisible();
 await expect.poll(()=>hashParams(page.url()).get('quality_status')).toBe('pending_decision');
 expect(materialRequests.at(-1)).toEqual({quality_status:'pending_decision',cursor:''});
 await page.reload();
 await expect(filterSelect).toContainText('待处理');
 await expect(page.getByRole('row').filter({hasText:'pending-1.png'})).toBeVisible();
 expect(materialRequests.at(-1)).toEqual({quality_status:'pending_decision',cursor:''});
 await filterSelect.click();
 await page.getByRole('option',{name:'质量问题',exact:true}).click();
 await expect(page.getByRole('row').filter({hasText:'issue-1.png'})).toBeVisible();
 failPendingOnce=true;
 await filterSelect.click();
 await page.getByRole('option',{name:'待处理',exact:true}).click();
 await expect(page.locator('.quality-centre .el-alert--error')).toBeVisible();
 await expect(page.getByRole('row').filter({hasText:'issue-1.png'})).toHaveCount(0);
 await expect(page.getByRole('row').filter({hasText:'pending-1.png'})).toHaveCount(0);
 await page.getByRole('button',{name:'重试素材读取',exact:true}).click();
 await expect(page.getByRole('row').filter({hasText:'pending-1.png'})).toBeVisible();
 await expect(page.locator('.quality-centre .el-alert--error')).toHaveCount(0);
 expect(materialRequests.slice(-2)).toEqual([
  {quality_status:'pending_decision',cursor:''},
  {quality_status:'pending_decision',cursor:''},
 ]);
 await filterSelect.click();
 await page.getByRole('option',{name:'全部',exact:true}).click();
 await expect(page.getByRole('row').filter({hasText:'all-1.png'})).toBeVisible();
 await expect.poll(()=>hashParams(page.url()).get('quality_status')).toBe('all');
 expect(materialRequests.at(-1)).toEqual({quality_status:'',cursor:''});
 const beforeTab=materialRequests.length;
 await page.getByRole('tab',{name:'训练与评测',exact:true}).click();
 await expect(page.getByRole('tab',{name:'训练与评测',exact:true})).toHaveAttribute('aria-selected','true');
 await page.getByRole('tab',{name:'素材与标注',exact:true}).click();
 await expect(filterSelect).toContainText('全部');
 await expect(page.getByRole('row').filter({hasText:'all-1.png'})).toBeVisible();
 expect(materialRequests.length).toBe(beforeTab);
 await page.reload();
 await expect(filterSelect).toContainText('全部');
 await expect(page.getByRole('row').filter({hasText:'all-1.png'})).toBeVisible();
 expect(materialRequests.at(-1)).toEqual({quality_status:'',cursor:''});
 await page.evaluate(()=>window.scrollTo({top:420,behavior:'instant'}));
 await expect.poll(()=>page.evaluate(()=>window.scrollY)).toBeGreaterThan(0);
 const scroll=await page.evaluate(()=>Math.round(window.scrollY));
 const target=await page.locator('.quality-centre .el-table__body tbody tr').evaluateAll(rows=>{
  for(const row of rows){
   const rect=row.getBoundingClientRect();
   if(rect.top<90||rect.bottom>window.innerHeight-30)continue;
   const link=Array.from(row.querySelectorAll('a')).find(node=>node.textContent?.includes('素材详情'));
   if(link){const box=link.getBoundingClientRect();return {text:row.textContent||'',x:box.x+box.width/2,y:box.y+box.height/2}}
  }
  return null;
 });
 expect(target).toBeTruthy();
 await page.mouse.click(target!.x,target!.y);
 await expect(page).toHaveURL(/\/projects\/p\/materials\?/);
 const drilled=hashParams(page.url());
 const materialId=drilled.get('detail');
 expect(materialId).toMatch(/^all-\d+$/);
 const back=drilled.get('back')||'';
 expect(back).toContain('/projects/p/quality?');
 const backParams=hashParams(back);
 expect(backParams.get('tab')).toBe('issues');
 expect(backParams.get('quality_status')).toBe('all');
 expect(backParams.get('return_scroll')).toBe(String(scroll));
 const material=page.getByRole('dialog',{name:`${materialId}.png`,exact:true});
 await expect(material).toBeVisible();
 await page.keyboard.press('Escape');
 await expect(material).toBeHidden();
 await page.getByRole('button',{name:'返回质量中心',exact:true}).click();
 await expect.poll(()=>hashParams(page.url()).get('quality_status')).toBe('all');
 await expect(page.getByRole('row').filter({hasText:'all-1.png'})).toHaveCount(1);
 await expect.poll(()=>page.evaluate(()=>Math.round(window.scrollY))).toBe(scroll);
 await filterSelect.click();
 await page.getByRole('option',{name:'已处理',exact:true}).click();
 await expect(page.getByRole('row').filter({hasText:'processed-1.png'})).toBeVisible();
 expect(hashParams(page.url()).has('return_scroll')).toBe(false);
 await page.getByRole('button',{name:'下一批',exact:true}).click();
 await expect(page.getByRole('row').filter({hasText:'processed-31.png'})).toBeVisible();
 expect(hashParams(page.url()).get('cursor')).toBe('processed-2');
 expect(materialRequests.at(-1)).toEqual({quality_status:'processed',cursor:'processed-2'});
 const batchLink=page.getByRole('row').filter({hasText:'processed-31.png'}).getByRole('link',{name:'素材详情',exact:true});
 const batchHref=await batchLink.getAttribute('href');
 expect(batchHref).toBeTruthy();
 const nestedBack=hashParams(batchHref!).get('back')||'';
 expect(hashParams(nestedBack).get('cursor')).toBe('processed-2');
 expect(hashParams(nestedBack).get('quality_status')).toBe('processed');
 await page.reload();
 await expect(page.getByRole('row').filter({hasText:'processed-31.png'})).toBeVisible();
 await expect(page.getByRole('row').filter({hasText:'processed-1.png'})).toHaveCount(0);
 expect(materialRequests.at(-1)).toEqual({quality_status:'processed',cursor:'processed-2'});
 await page.getByRole('button',{name:'回到首批',exact:true}).click();
 await expect(page.getByRole('row').filter({hasText:'processed-1.png'})).toBeVisible();
 expect(hashParams(page.url()).has('cursor')).toBe(false);
 await page.screenshot({path:info.outputPath('ux-quality-filter-batch-return-1280x720.png'),animations:'disabled'});
 await page.goto('/app/#/projects/p/quality?tab=issues&quality_status=not-a-filter');
 await expect(page.getByRole('tab',{name:'素材与标注',exact:true})).toHaveAttribute('aria-selected','true');
 await expect(page.locator('.quality-centre .tools .el-select').first()).toContainText('质量问题');
 await expect.poll(()=>hashParams(page.url()).get('quality_status')).toBe('issue');
 await expect(page.getByRole('row').filter({hasText:'issue-1.png'})).toBeVisible();
 expect(materialRequests.at(-1)).toEqual({quality_status:'issue',cursor:''});
 await page.goto('/app/#/projects/p/quality');
 await page.reload();
 await expect(page.getByRole('tab',{name:'质量概览',exact:true})).toHaveAttribute('aria-selected','true');
 const beforeTabClick=materialRequests.length;
 await page.getByRole('tab',{name:'素材与标注',exact:true}).click();
 await expect(page.getByRole('row').filter({hasText:'issue-1.png'})).toBeVisible();
 expect(materialRequests.length-beforeTabClick).toBe(1);
 await expect.poll(()=>hashParams(page.url()).get('quality_status')).toBe('issue');
});

test('quality centre binds return_scroll to project, tab, filter and cursor',async({page},info)=>{
 await assets(page);
 await page.setViewportSize({width:1280,height:720});
 const row=(id:string)=>({id,filename:`${id}.png`,split:'train',annotation_state:'unannotated',box_count:0});
 const pending=Array.from({length:30},(_,index)=>row(`pending-${index+1}`));
 const processed=Array.from({length:31},(_,index)=>row(`processed-${index+1}`));
 const all=Array.from({length:30},(_,index)=>row(`all-${index+1}`));
 const qAll=Array.from({length:30},(_,index)=>row(`q-all-${index+1}`));
 const materialRequests:{project:string;quality_status:string;cursor:string}[]=[];
 let failPending=false,failProcessedCursor=false;
 await page.route('**/api/**',async route=>{
  const url=new URL(route.request().url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目 P'},{id:'q',name:'隔离项目 Q'}]});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.614'}});
  if(path==='/api/v53/bootstrap/snapshot'){
   const projectId=url.searchParams.get('preferred_project_id')||'p';
   return route.fulfill({json:{ok:true,project:{id:projectId},datasets:[],algorithms_total:0,material_summary:{total:31,annotated:0,boxes:0},generated_at:'2026-12-23T10:00:00+08:00'}});
  }
  if(/^\/api\/v62\/projects\/[pq]\/tasks\/summary$/.test(path)){
   const projectId=path.split('/')[4];
   return route.fulfill({json:{ok:true,project_id:projectId,window_days:7,total:0,counts:{}}});
  }
  if(/^\/api\/v62\/projects\/[pq]\/tasks$/.test(path)){
   const projectId=path.split('/')[4];
   return route.fulfill({json:{ok:true,project_id:projectId,items:[],next_cursor:null,filter_options:{status:[]}}});
  }
  if(/^\/api\/v62\/projects\/[pq]\/smart-material-audit\/status$/.test(path))return route.fulfill({json:{enabled:false,message:'隔离环境未启用智能分析'}});
  const materials=path.match(/^\/api\/v61\/projects\/([pq])\/materials$/);
  if(materials){
   const project=materials[1],qualityStatus=url.searchParams.get('quality_status')||'',cursor=url.searchParams.get('cursor')||'';
   materialRequests.push({project,quality_status:qualityStatus,cursor});
   if(project==='p'&&qualityStatus==='pending_decision'&&failPending){failPending=false;return route.fulfill({status:503,json:{detail:'待处理范围暂不可用'}})}
   if(project==='p'&&qualityStatus==='processed'&&cursor==='processed-2'&&failProcessedCursor){failProcessedCursor=false;return route.fulfill({status:503,json:{detail:'已处理第二批暂不可用'}})}
   if(project==='q')return route.fulfill({json:{ok:true,project_id:'q',items:qAll,next_cursor:null,total:qAll.length}});
   let items=qualityStatus==='pending_decision'?pending:qualityStatus==='processed'?(cursor==='processed-2'?processed.slice(30):processed.slice(0,30)):all,nextCursor:string|null=null;
   if(qualityStatus==='processed'&&cursor!=='processed-2')nextCursor='processed-2';
   return route.fulfill({json:{ok:true,project_id:'p',items,next_cursor:nextCursor,total:qualityStatus==='processed'?processed.length:items.length}});
  }
  return route.fulfill({status:404,json:{detail:'unhandled fixture request '+path}});
 });
 const fresh=async(hash:string)=>{await page.goto('about:blank');await page.goto('/app/#'+hash)};
 const scrollY=()=>page.evaluate(()=>Math.round(window.scrollY));
 const filterSelect=page.locator('.quality-centre .tools .el-select').first();
 const observations:Record<string,unknown>={};
 failPending=true;
 await fresh('/projects/p/quality?tab=issues&quality_status=pending_decision&return_scroll=420');
 await expect(page.locator('.quality-centre .el-alert--error')).toBeVisible();
 expect(await scrollY()).toBe(0);
 observations.pendingFailureScroll=await scrollY();
 await page.screenshot({path:info.outputPath('quality-scroll-identity-failed-1280x720.png'),animations:'disabled'});
 await page.getByRole('button',{name:'重试素材读取',exact:true}).click();
 await expect(page.getByRole('row').filter({hasText:'pending-1.png'})).toBeVisible();
 await expect.poll(scrollY).toBe(420);
 observations.sameIdentityRetryScroll=await scrollY();
 await page.screenshot({path:info.outputPath('quality-scroll-identity-restored-1280x720.png'),animations:'disabled'});
 expect(materialRequests.slice(-2)).toEqual([{project:'p',quality_status:'pending_decision',cursor:''},{project:'p',quality_status:'pending_decision',cursor:''}]);
 failPending=true;
 await fresh('/projects/p/quality?tab=issues&quality_status=pending_decision&return_scroll=420');
 await expect(page.locator('.quality-centre .el-alert--error')).toBeVisible();
 expect(await scrollY()).toBe(0);
 await filterSelect.click();
 await page.getByRole('option',{name:'全部',exact:true}).click();
 await expect(page.getByRole('row').filter({hasText:'all-1.png'})).toBeVisible();
 await page.waitForTimeout(150);
 expect(await scrollY()).toBe(0);
 observations.filterInvalidatedScroll=await scrollY();
 await page.screenshot({path:info.outputPath('quality-scroll-identity-filter-invalidated-1280x720.png'),animations:'disabled'});
 expect(hashParams(page.url()).get('quality_status')).toBe('all');
 expect(hashParams(page.url()).has('return_scroll')).toBe(false);
 expect(materialRequests.at(-1)).toEqual({project:'p',quality_status:'',cursor:''});
 failProcessedCursor=true;
 await fresh('/projects/p/quality?tab=issues&quality_status=processed&cursor=processed-2&return_scroll=420');
 await expect(page.locator('.quality-centre .el-alert--error')).toBeVisible();
 expect(await scrollY()).toBe(0);
 const firstBatch=page.getByRole('button',{name:'回到首批',exact:true});
 await expect(firstBatch).toBeEnabled();
 await firstBatch.click();
 await expect(page.getByRole('row').filter({hasText:'processed-1.png'})).toBeVisible();
 await page.waitForTimeout(150);
 expect(await scrollY()).toBe(0);
 observations.cursorInvalidatedScroll=await scrollY();
 await page.screenshot({path:info.outputPath('quality-scroll-identity-cursor-invalidated-1280x720.png'),animations:'disabled'});
 expect(hashParams(page.url()).get('quality_status')).toBe('processed');
 expect(hashParams(page.url()).has('cursor')).toBe(false);
 expect(hashParams(page.url()).has('return_scroll')).toBe(false);
 expect(materialRequests.at(-1)).toEqual({project:'p',quality_status:'processed',cursor:''});
 failPending=true;
 await fresh('/projects/p/quality?tab=issues&quality_status=pending_decision&return_scroll=420');
 await expect(page.locator('.quality-centre .el-alert--error')).toBeVisible();
 expect(await scrollY()).toBe(0);
 await page.evaluate(()=>{window.location.hash='#/projects/q/quality?tab=issues&quality_status=all'});
 await expect(page.getByRole('row').filter({hasText:'q-all-1.png'})).toBeVisible();
 await page.waitForTimeout(150);
 expect(await scrollY()).toBe(0);
 observations.projectInvalidatedScroll=await scrollY();
 await page.screenshot({path:info.outputPath('quality-scroll-identity-project-invalidated-1280x720.png'),animations:'disabled'});
 expect(materialRequests.at(-1)).toEqual({project:'q',quality_status:'',cursor:''});
 writeFileSync(info.outputPath('quality-scroll-identity-observations.json'),JSON.stringify({observations,materialRequests},null,2));
 await info.attach('quality-scroll-identity-observations.json',{body:JSON.stringify({observations,materialRequests},null,2),contentType:'application/json'});
});

test('quality centre coalesces duplicate drilldown and isolates a late source project response',async({page})=>{
 await assets(page);
 await page.addInitScript(()=>{
  const nativeFetch=window.fetch.bind(window);
  (globalThis as any).__qualityMaterialFetches=0;
  window.fetch=((input:RequestInfo|URL,init?:RequestInit)=>{
   const url=typeof input==='string'?input:input instanceof URL?input.href:input.url;
   if(url.includes('/api/v61/projects/p/materials'))(globalThis as any).__qualityMaterialFetches++;
   return nativeFetch(input,init);
  }) as typeof fetch;
 });
 const requests:{project:string;quality_status:string;cursor:string}[]=[];
 let releaseA:()=>void=()=>{};
 let holdA=true;
 let lateAResponseAttempted=false;
 await page.route('**/api/**',async route=>{
  const url=new URL(route.request().url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 A'},{id:'q',name:'项目 B'}]});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.614'}});
  if(path==='/api/v53/bootstrap/snapshot'){
   const project=url.searchParams.get('preferred_project_id');
   return route.fulfill({json:{ok:true,project:{id:project},datasets:[],algorithms_total:0,
    material_summary:{total:project==='p'?2:1,annotated:0,boxes:0},generated_at:'2026-12-23T10:00:00+08:00'}});
  }
  if(path==='/api/v62/projects/p/tasks'||path==='/api/v62/projects/q/tasks')return route.fulfill({json:{ok:true,project_id:path.includes('/q/')?'q':'p',items:[],next_cursor:null,filter_options:{status:[]}}});
  const auditStatus=path.match(/^\/api\/v62\/projects\/(p|q)\/smart-material-audit\/status$/);
  if(auditStatus)return route.fulfill({json:{enabled:false,message:'隔离环境未启用智能分析'}});
  const match=path.match(/^\/api\/v61\/projects\/(p|q)\/materials$/);
  if(match){
   const project=match[1],qualityStatus=url.searchParams.get('quality_status')||'',cursor=url.searchParams.get('cursor')||'';
   requests.push({project,quality_status:qualityStatus,cursor});
   if(project==='p'&&qualityStatus==='pending_decision'){
    if(holdA){
     await new Promise<void>(resolve=>{releaseA=resolve});
     lateAResponseAttempted=true;
    }
    try{return await route.fulfill({json:{ok:true,project_id:project,items:[{id:'a-pending',filename:'a-pending.png'}],next_cursor:null,total:1}})}catch{return}
   }
   const items=project==='q'?[{id:'b-pending',filename:'b-pending.png'}]:[{id:'a-issue',filename:'a-issue.png'}];
   return route.fulfill({json:{ok:true,project_id:project,items,next_cursor:null,total:items.length}});
  }
  return route.fulfill({status:404,json:{detail:'unhandled fixture request '+path}});
 });
 await page.goto('/app/#/projects/p/quality');
 await expect(page.getByRole('progressbar',{name:'素材标注覆盖率'})).toBeVisible();
 const pendingButton=page.getByRole('button',{name:'查看待处理',exact:true});
 await pendingButton.evaluate((node:HTMLButtonElement)=>{node.click();node.click()});
 await expect.poll(()=>page.evaluate(()=>(globalThis as any).__qualityMaterialFetches as number)).toBe(1);
 await page.waitForTimeout(250);
 expect(await page.evaluate(()=>(globalThis as any).__qualityMaterialFetches as number)).toBe(1);
 expect(requests.filter(entry=>entry.project==='p'&&entry.quality_status==='pending_decision')).toHaveLength(1);
 await expect(page.getByRole('row').filter({hasText:'a-pending.png'})).toHaveCount(0);
 const sourceFilters=page.locator('.quality-centre .tools .el-select').first();
 await sourceFilters.click();
 await page.getByRole('option',{name:'质量问题',exact:true}).click();
 await expect(page.getByRole('row').filter({hasText:'a-issue.png'})).toBeVisible();
 holdA=false;
 releaseA();
 await expect.poll(()=>lateAResponseAttempted).toBe(true);
 await expect(page.getByRole('row').filter({hasText:'a-issue.png'})).toBeVisible();
 await expect(page.getByRole('row').filter({hasText:'a-pending.png'})).toHaveCount(0);
 await expect.poll(()=>hashParams(page.url()).get('quality_status')).toBe('issue');
 await page.getByRole('combobox',{name:'当前项目',exact:true}).click();
 await page.getByRole('option',{name:'项目 B',exact:true}).click();
 await expect(page).toHaveURL(/\/projects\/q\/quality/);
 await expect(page.getByRole('progressbar',{name:'素材标注覆盖率'})).toBeVisible();
 await expect(page.getByText('a-pending.png',{exact:true})).toHaveCount(0);
 await page.getByRole('tab',{name:'素材与标注',exact:true}).click();
 await expect(page.getByRole('row').filter({hasText:'b-pending.png'})).toBeVisible();
 await expect(page.getByRole('row').filter({hasText:'a-pending.png'})).toHaveCount(0);
 await expect(page).toHaveURL(/\/projects\/q\/quality/);
});

test('algorithm create and card edit open one dialog while detail edit keeps its base layer',async({page},info)=>{
 await assets(page);
 const algorithm={id:'m0',name:'隔离算法',algorithm_type:'yolo_ultralytics',source_type:'internal',editable:true,
  trainable:true,industry:'工业',remark:'',version_count:0,successful_training_count:0};
 await page.route('**/api/**',route=>{
  const url=new URL(route.request().url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.614'}});
  if(path==='/api/v12/projects/p/algorithms')return route.fulfill({json:{ok:true,project_id:'p',items:[algorithm],total:1,page:1,page_size:10,
   filter_options:{industry:['工业'],algorithm_type:['yolo_ultralytics']}}});
  if(path==='/api/v12/projects/p/algorithms/m0'){
   if(url.searchParams.get('basic_only')==='true')return route.fulfill({json:{ok:true,project_id:'p',algorithm}});
   return route.fulfill({json:{ok:true,project_id:'p',algorithm,items:[],total:0,page:1,page_size:20,versions_deferred:false}});
  }
  return route.fulfill({status:404,json:{detail:'unhandled fixture request '+path}});
 });
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/algorithms');
 await expect(page.locator('.algorithm-card')).toHaveCount(1);
 const overlays=page.locator('.el-overlay-dialog:visible');
 const detailDialog=page.locator('.algorithm-detail-dialog:visible');
 const addDialog=page.getByRole('dialog',{name:'新增算法',exact:true});
 const editDialog=page.getByRole('dialog',{name:'编辑算法',exact:true});
 await page.getByRole('button',{name:'新增算法',exact:true}).click();
 await expect(addDialog).toBeVisible();
 await expect(overlays).toHaveCount(1);
 await expect(detailDialog).toHaveCount(0);
 await page.screenshot({path:info.outputPath('after-algorithm-add-single-dialog-1440x900.png'),animations:'disabled'});
 await addDialog.getByRole('button',{name:'取消',exact:true}).click();
 await expect(addDialog).toBeHidden();
 await expect(overlays).toHaveCount(0);
 const card=page.locator('.algorithm-card').filter({hasText:'隔离算法'});
 await card.getByRole('button',{name:'更多操作：隔离算法',exact:true}).click();
 await page.getByRole('menuitem',{name:'基本编辑',exact:true}).click();
 await expect(editDialog).toBeVisible();
 await expect(overlays).toHaveCount(1);
 await expect(detailDialog).toHaveCount(0);
 await page.screenshot({path:info.outputPath('after-algorithm-card-edit-single-dialog-1440x900.png'),animations:'disabled'});
 await editDialog.getByRole('button',{name:'取消',exact:true}).click();
 await expect(editDialog).toBeHidden();
 await expect(overlays).toHaveCount(0);
 await page.locator('.algorithm-title-link').click();
 const actualDetail=page.getByRole('dialog',{name:'隔离算法',exact:true});
 await expect(actualDetail).toBeVisible();
 await actualDetail.getByRole('button',{name:'更多操作：隔离算法',exact:true}).click();
 await page.getByRole('menuitem',{name:'基本编辑',exact:true}).click();
 await expect(editDialog).toBeVisible();
 await expect(actualDetail).toBeVisible();
 await expect(overlays).toHaveCount(2);
 await page.screenshot({path:info.outputPath('after-algorithm-detail-edit-two-dialogs-1440x900.png'),animations:'disabled'});
 await page.keyboard.press('Escape');
 await expect(editDialog).toBeHidden();
 await expect(actualDetail).toBeVisible();
 await expect.poll(()=>page.evaluate(()=>document.body.classList.contains('el-popup-parent--hidden'))).toBe(true);
 await page.keyboard.press('Escape');
 await expect(actualDetail).toBeHidden();
 await expect.poll(()=>page.evaluate(()=>document.body.classList.contains('el-popup-parent--hidden'))).toBe(false);
});

for(const withoutFinalAnimation of [false,true]){
test(`algorithm detail dialog survives interrupted transitions and Esc closes only the top editor${withoutFinalAnimation?' without a final animation event':''}`,async({page},info)=>{
 await assets(page);
 const algorithm={id:'m0',name:'隔离算法',algorithm_type:'yolo_ultralytics',source_type:'internal',editable:true,
  trainable:true,industry:'工业',remark:'',version_count:0,successful_training_count:0};
 await page.route('**/api/**',route=>{
  const url=new URL(route.request().url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.614'}});
  if(path==='/api/v12/projects/p/algorithms')return route.fulfill({json:{ok:true,project_id:'p',items:[algorithm],total:1,page:1,page_size:10,
   filter_options:{industry:['工业'],algorithm_type:['yolo_ultralytics']}}});
  if(path==='/api/v12/projects/p/algorithms/m0'){
   if(url.searchParams.get('basic_only')==='true')return route.fulfill({json:{ok:true,project_id:'p',algorithm}});
   return route.fulfill({json:{ok:true,project_id:'p',algorithm,items:[],total:0,page:1,page_size:20,versions_deferred:false}});
  }
  return route.fulfill({status:404,json:{detail:'unhandled fixture request '+path}});
 });
 await page.goto('/app/#/projects/p/algorithms');
 await expect(page.locator('.algorithm-card')).toHaveCount(1);
 const title=page.locator('.algorithm-title-link');
 const detailDialog=page.getByRole('dialog',{name:'隔离算法',exact:true});
 const editorDialog=page.getByRole('dialog',{name:'编辑算法',exact:true});
 await page.evaluate(()=>{
  (globalThis as any).__v4LayerEvents=[];
  for(const type of ['animationstart','animationend','transitionrun','transitionstart','transitionend']){
   document.addEventListener(type,(event:any)=>{
    const node=event.target as Element,style=getComputedStyle(node);
    (globalThis as any).__v4LayerEvents.push({type,name:event.animationName||event.propertyName||'',duration:type.startsWith('animation')?style.animationDuration:style.transitionDuration,target:String(node.className),at:Math.round(performance.now())});
   },true);
  }
 });
 await title.click();
 await page.waitForFunction(()=>document.querySelectorAll('.dialog-fade-enter-active').length>0);
 await page.waitForTimeout(50);
 await page.keyboard.press('Escape');
 await expect(detailDialog).toBeHidden();
 await expect(page.locator('.el-overlay-dialog:visible')).toHaveCount(0);
 await expect(title).toBeFocused();
 await expect.poll(()=>page.evaluate(()=>document.body.classList.contains('el-popup-parent--hidden'))).toBe(false);
 for(let cycle=0;cycle<3;cycle++){
  await title.click();
  await expect(detailDialog).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(detailDialog).toBeHidden();
  await expect.poll(()=>page.evaluate(()=>document.body.classList.contains('el-popup-parent--hidden'))).toBe(false);
  await expect(title).toBeFocused();
 }
 await title.click();
 await expect(detailDialog).toBeVisible();
 await page.keyboard.press('Escape');
 await expect(title).toBeFocused();
 const reopenDuringLeave=await page.locator('.dialog-fade-leave-active').count()>0;
 expect(reopenDuringLeave,'the title link is focused and the leaving overlay is still animating').toBe(true);
 await title.press('Enter');
 await expect(detailDialog).toBeVisible();
 const reopenState={reopenDuringLeave};
 await page.waitForTimeout(250);
 await expect(detailDialog).toBeVisible();
 await expect.poll(()=>page.evaluate(()=>document.body.classList.contains('el-popup-parent--hidden'))).toBe(true);
 await detailDialog.getByRole('button',{name:'更多操作：隔离算法',exact:true}).click();
 await page.getByRole('menuitem',{name:'基本编辑',exact:true}).click();
 await expect(editorDialog).toBeVisible();
 await page.waitForTimeout(250);
 await expect(detailDialog).toBeVisible();
 await expect(page.locator('.el-overlay-dialog:visible')).toHaveCount(2);
 await expect.poll(()=>page.evaluate(()=>document.body.classList.contains('el-popup-parent--hidden'))).toBe(true);
 await page.evaluate(()=>{document.body.style.width='321px'});
 const widthWhileNested=await page.evaluate(()=>document.body.style.width);
 expect(widthWhileNested).toBe('321px');
 const layerZ=await page.evaluate(()=>{
  const z=selector=>Number(getComputedStyle(document.querySelector(selector)?.closest('.el-overlay')??document.querySelector(selector)??document.body).zIndex)||0;
  return {detail:z('.algorithm-detail-dialog'),editor:z('.algorithm-editor')};
 });
 expect(layerZ.editor).toBeGreaterThan(layerZ.detail);
 await page.screenshot({path:info.outputPath('algorithm-editor-over-detail-1440x900.png'),animations:'disabled'});
 await page.keyboard.press('Escape');
 await expect(editorDialog).toBeHidden();
 await expect(detailDialog).toBeVisible();
 await expect(page.locator('.el-overlay-dialog:visible')).toHaveCount(1);
 await page.waitForTimeout(300);
 await expect(detailDialog).toBeVisible();
 await expect.poll(()=>page.evaluate(()=>document.body.classList.contains('el-popup-parent--hidden'))).toBe(true);
 expect(await page.evaluate(()=>document.body.style.width)).toBe(widthWhileNested);
 const focusAfterNestedClose=await page.evaluate(()=>{
  const node=document.activeElement;return node instanceof HTMLElement?{tag:node.tagName,label:node.getAttribute('aria-label'),text:(node.textContent||'').trim().slice(0,80),insideDetail:!!node.closest('.algorithm-detail-dialog')}:null;
 });
 expect(focusAfterNestedClose,`focus after nested close ${JSON.stringify(focusAfterNestedClose)}`).toMatchObject({tag:'BUTTON',label:'更多操作：隔离算法',insideDetail:true});
 await page.screenshot({path:info.outputPath('algorithm-detail-focus-restored-1440x900.png'),animations:'disabled'});
 // The last dialog can leave without emitting animationend. Exercise that
 // path while the earlier cycles still verify the normal motion timings.
 const noFinalAnimation=withoutFinalAnimation?await page.addStyleTag({content:`
  .dialog-fade-leave-active:has(.algorithm-detail-dialog),
  .dialog-fade-leave-active:has(.algorithm-detail-dialog) .el-overlay-dialog,
  .dialog-fade-leave-active .algorithm-detail-dialog{animation:none!important}
  body{min-height:160vh}
 `}):null;
 const finalCloseAt=await page.evaluate(()=>performance.now());
 await page.keyboard.press('Escape');
 await expect(detailDialog).toBeHidden();
 await expect(title).toBeFocused();
 await expect(page.locator('.el-overlay-dialog:visible')).toHaveCount(0);
 await expect.poll(()=>page.evaluate(()=>document.body.classList.contains('el-popup-parent--hidden'))).toBe(false);
 await expect.poll(()=>page.evaluate(()=>document.body.style.width)).toBe('');
 const events=await page.evaluate(()=>(globalThis as any).__v4LayerEvents);
 if(noFinalAnimation){
  expect(events.some((event:any)=>event.at>=Math.ceil(finalCloseAt)&&event.name==='dialog-fade-out')).toBe(false);
  const scrollBefore=await page.evaluate(()=>window.scrollY);
  await page.mouse.move(1080,600);
  await page.mouse.wheel(0,160);
  await expect.poll(()=>page.evaluate(()=>window.scrollY)).toBeGreaterThan(scrollBefore);
  await page.evaluate(()=>window.scrollTo(0,0));
  await noFinalAnimation.evaluate(node=>node.remove());
 }
 writeFileSync(info.outputPath('algorithm-dialog-layer-events.json'),JSON.stringify({reopenState,focusAfterNestedClose,events},null,2));
 await info.attach('algorithm-dialog-layer-events.json',{body:JSON.stringify({reopenState,focusAfterNestedClose,events},null,2),contentType:'application/json'});
 expect(events.some((event:any)=>event.type==='animationstart'&&event.name==='dialog-fade-in'&&event.duration==='0.2s')).toBe(true);
 expect(events.some((event:any)=>event.type==='animationstart'&&event.name==='dialog-fade-out'&&event.duration==='0.14s')).toBe(true);
 await page.emulateMedia({reducedMotion:'reduce'});
 await page.evaluate(()=>{
  (globalThis as any).__v4ReducedDialog={media:matchMedia('(prefers-reduced-motion: reduce)').matches,samples:[] as {target:string;duration:string}[]};
  const record=(node:Element)=>{
   const overlay=node.closest('.el-overlay');
   if(!overlay?.classList.contains('dialog-fade-enter-active')||!overlay.querySelector('.algorithm-detail-dialog'))return;
   for(const part of [overlay,overlay.querySelector('.el-overlay-dialog'),overlay.querySelector('.el-dialog')]){
    if(!(part instanceof HTMLElement))continue;
    (globalThis as any).__v4ReducedDialog.samples.push({target:String(part.className),duration:getComputedStyle(part).animationDuration});
   }
  };
  const observer=new MutationObserver(records=>{
   for(const mutation of records){
    if(mutation.type==='attributes'&&mutation.target instanceof Element)record(mutation.target);
    else if(mutation.type==='childList')for(const node of mutation.addedNodes)if(node instanceof Element)record(node);
   }
  });
  (globalThis as any).__v4ReducedDialogObserver=observer;
  observer.observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:['class','style']});
 });
 await title.click();
 await expect(detailDialog).toBeVisible();
 await page.waitForTimeout(300);
 const reducedMotion=await page.evaluate(()=>{
  (globalThis as any).__v4ReducedDialogObserver?.disconnect();
  return (globalThis as any).__v4ReducedDialog;
 });
 expect(reducedMotion.media).toBe(true);
 expect(reducedMotion.samples.length).toBeGreaterThan(0);
 expect([...new Set(reducedMotion.samples.map((row:any)=>row.duration))]).toEqual(['1e-05s']);
 expect(reducedMotion.samples.some((row:any)=>row.target.includes('el-dialog'))).toBe(true);
 await page.keyboard.press('Escape');
 await expect(detailDialog).toBeHidden();
 await expect(title).toBeFocused();
 await expect(page.locator('.el-overlay-dialog:visible')).toHaveCount(0);
 await expect.poll(()=>page.evaluate(()=>document.body.classList.contains('el-popup-parent--hidden'))).toBe(false);
 await page.emulateMedia({reducedMotion:null});
});
}

test('AI configuration marks retained visual model rows stale after refresh failure and clears them on recovery',async({page},info)=>{
 await assets(page);
 let readModels=0,fail=false,promptReads=0,failPrompts=false,promptSaved=false,capacityChecks=0,failCapacity=false,holdNextModel=false,holdPromptRetry=false,promptHeld=false;
 let releaseHeldModel:(()=>void)|undefined;
 let releasePromptRetry:(()=>void)|undefined;
 let current={id:'cfg-stale',name:'上次成功的视觉配置',model_name:'vision-test-1',provider_adapter:'local_openai',provider_type:'local_openai',enabled:true,
  default_for_annotation:false,base_url:'http://127.0.0.1:8000/v1',detect_url:'http://127.0.0.1:8000/v1',has_api_key:true,
  last_test:{status:'protocol_passed',checked_at:'2026-12-22T01:00:00Z'},coordinate_validation:{status:'verified'}};
 const prompt={id:'tpl-stale',name:'上次成功模板',version:1,version_id:'v1',framework:'common',labels:['person'],save_format:'internal',model_config_id:'cfg-stale',updated_at:'2026-12-22 01:00'};
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.614'}});
  if(path==='/api/v35/model-configs'){
   readModels++;
   if(holdNextModel){
    holdNextModel=false;
    await new Promise<void>(resolve=>{releaseHeldModel=resolve});
   }
   return fail?route.fulfill({status:503,json:{message:'模型配置暂不可用'}}):route.fulfill({json:{items:[current]}});
  }
  if(path==='/api/v35/prompt-templates'){
   if(route.request().method()==='POST'){
    promptSaved=true;
    return route.fulfill({json:{...prompt,id:'tpl-new',name:'新保存模板',version:2,version_id:'v2'}});
   }
   promptReads++;
   if(failPrompts)return route.fulfill({status:503,json:{message:'提示词模板暂不可用'}});
   if(holdPromptRetry){holdPromptRetry=false;promptHeld=true;await new Promise<void>(resolve=>{releasePromptRetry=resolve})}
   return route.fulfill({json:{items:promptSaved?[prompt,{...prompt,id:'tpl-new',name:'新保存模板',version:2,version_id:'v2'}]:[prompt]}});
  }
  if(path==='/api/v35/model-configs/cfg-stale/capacity-check'){
   capacityChecks++;
   return failCapacity?route.fulfill({status:503,json:{message:'容量检查暂不可用'}}):route.fulfill({json:{ok:true,policy:{concurrency:2,evidence_status:'operator_attested'},message:'容量证据来自隔离夹具'}});
  }
  return route.fulfill({status:404,json:{detail:'unhandled fixture request '+path}});
 });
 await page.goto('/app/#/projects/p/ai-configuration');
 const modelPanel=page.locator('.settings-panel');
 const previous=modelPanel.getByText('上次成功的视觉配置',{exact:true});
 await expect(previous).toBeVisible();
 await expect(page.locator('.ai-prompt').getByText('上次成功模板',{exact:true})).toBeVisible();
 await expect(page.locator('.model-load-stale')).toHaveCount(0);
 await page.setViewportSize({width:390,height:844});
 expect(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth),'AI configuration must not overflow at 390px').toBeLessThanOrEqual(1);
 await expect(modelPanel.getByRole('button',{name:'刷新视觉模型',exact:true})).toBeVisible();
 await expect(modelPanel.getByRole('button',{name:'测试与诊断',exact:true})).toBeVisible();
 await page.screenshot({path:info.outputPath('ai-configuration-390x844.png'),animations:'disabled'});
 await page.setViewportSize({width:1440,height:900});
 fail=true;
 await modelPanel.getByRole('button',{name:'刷新视觉模型',exact:true}).click();
 await expect(modelPanel.getByText('模型配置读取失败，请重试。',{exact:true})).toBeVisible();
 const stale=page.locator('.model-load-stale');
 await expect(stale).toContainText('当前显示上次成功读取的视觉模型配置');
 await expect(stale).toContainText('本次刷新失败，列表可能不是最新');
 await expect(previous).toBeVisible();
 fail=false;
 current={...current,name:'恢复后的视觉配置',model_name:'vision-test-2'};
 await modelPanel.getByRole('button',{name:'刷新视觉模型',exact:true}).click();
 await expect(modelPanel.getByText('恢复后的视觉配置',{exact:true})).toBeVisible();
 await expect(previous).toHaveCount(0);
 await expect(stale).toHaveCount(0);
 await expect(modelPanel.getByText('模型配置读取失败，请重试。',{exact:true})).toHaveCount(0);
 expect(readModels).toBe(3);
 const promptPanel=page.locator('.ai-prompt');
 failPrompts=true;
 await promptPanel.getByRole('button',{name:'新增模板',exact:true}).click();
 const promptDialog=page.getByRole('dialog',{name:'新增模型标注模板',exact:true});
 await promptDialog.getByRole('textbox',{name:/模板名称/}).fill('新保存模板');
 await promptDialog.getByRole('button',{name:'保存模板',exact:true}).click();
 const promptError=promptPanel.getByRole('alert').filter({hasText:'提示词模板读取失败，请重试。'});
 await expect(promptError).toBeVisible();
 const promptStale=promptPanel.locator('.prompt-load-stale');
 await expect(promptStale).toContainText('当前显示上次成功读取的提示词模板');
 await expect(promptStale).toContainText('本次刷新失败，列表可能不是最新');
 await expect(promptPanel.getByText('上次成功模板',{exact:true})).toBeVisible();
 failPrompts=false;
 const retryPrompts=promptPanel.getByRole('button',{name:'重试',exact:true});
 const beforeRetryLoading=await retryPrompts.boundingBox();
 holdPromptRetry=true;
 await retryPrompts.click();
 await expect(retryPrompts).toHaveClass(/is-loading/);
 await expect(retryPrompts).toBeDisabled();
 await expect(promptPanel).toHaveAttribute('aria-busy','true');
 const duringRetryLoading=await retryPrompts.boundingBox();
 expect(beforeRetryLoading&&duringRetryLoading&&Math.abs(duringRetryLoading.width-beforeRetryLoading.width)).toBeLessThanOrEqual(1);
 await expect.poll(()=>promptHeld).toBe(true);
 releasePromptRetry?.();
 await expect(promptPanel.getByText('新保存模板',{exact:true})).toBeVisible();
 await expect(promptStale).toHaveCount(0);
 await expect(promptError).toHaveCount(0);
 await expect(promptPanel.getByRole('button',{name:'重试',exact:true})).toHaveCount(0);
 await expect(promptPanel).toHaveAttribute('aria-busy','false');
 expect(promptReads).toBe(3);
 await modelPanel.getByRole('button',{name:'测试与诊断',exact:true}).click();
 const diagnosticDialog=page.getByRole('dialog',{name:/模型测试与诊断/});
 await expect(diagnosticDialog).toBeVisible();
 const capacityStatus=diagnosticDialog.getByRole('status').filter({hasText:'有效并发'});
 await expect(capacityStatus).toContainText('有效并发 1 · 容量未知');
 const capacityButton=diagnosticDialog.getByRole('button',{name:'检查已保存容量证据',exact:true});
 await capacityButton.click();
 await expect(capacityStatus).toContainText('有效并发 2 · 运维证据已核对');
 await expect(capacityStatus).toContainText('容量证据来自隔离夹具');
 failCapacity=true;
 await capacityButton.click();
 const capacityError=diagnosticDialog.getByText('容量证据读取失败，请重试。',{exact:true});
 await expect(capacityError).toBeVisible();
 await expect(capacityStatus).toContainText('有效并发 1 · 容量未知');
 await expect(capacityStatus).not.toContainText('容量证据来自隔离夹具');
 failCapacity=false;
 await capacityButton.click();
 await expect(capacityStatus).toContainText('有效并发 2 · 运维证据已核对');
 await expect(capacityError).toHaveCount(0);
 expect(capacityChecks).toBe(3);
 await page.keyboard.press('Escape');
 await expect(diagnosticDialog).toBeHidden();
 const refreshModels=modelPanel.getByRole('button',{name:'刷新视觉模型',exact:true});
 const beforeLoading=await refreshModels.boundingBox();
 holdNextModel=true;
 await refreshModels.click();
 await expect(refreshModels).toHaveClass(/is-loading/);
 await expect(refreshModels).toBeDisabled();
 await expect(modelPanel).toHaveAttribute('aria-busy','true');
 const duringLoading=await refreshModels.boundingBox();
 expect(beforeLoading&&duringLoading&&Math.abs(duringLoading.width-beforeLoading.width)).toBeLessThanOrEqual(1);
 expect(typeof releaseHeldModel).toBe('function');
 releaseHeldModel?.();
 await expect(refreshModels).not.toHaveClass(/is-loading/);
 await expect(refreshModels).toBeEnabled();
 await expect(modelPanel).toHaveAttribute('aria-busy','false');
 expect(readModels).toBe(4);
});

test('storage management marks retained sources stale on failed refresh and clears the read error after recovery',async({page})=>{
 await assets(page);
 let readSources=0,fail=false,holdNextSource=false,artifactReads=0,holdArtifact=false,artifactHeld=false;
 let releaseHeldSource:(()=>void)|undefined;
 let releaseArtifact:(()=>void)|undefined;
 let current={id:'local-stale',name:'上次成功的存储源',type:'local',config:{root:'/data/stale'},enabled:true,is_default:false,secret_configured:false,health_status:'HEALTHY',last_checked_at:'2026-12-22T01:00:00Z'};
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.614'}});
  if(path==='/api/v61/storage-sources'){
   readSources++;
   if(holdNextSource){
    holdNextSource=false;
    await new Promise<void>(resolve=>{releaseHeldSource=resolve});
   }
   return fail?route.fulfill({status:503,json:{detail:'存储源暂不可用'}}):route.fulfill({json:{items:[current]}});
  }
  if(path==='/api/v62/projects/p/storage/lifecycle-summary')return route.fulfill({json:{ok:true,project_id:'p',metrics:{}}});
  if(path==='/api/v64/model-artifacts/config'){
   artifactReads++;
   if(holdArtifact){holdArtifact=false;artifactHeld=true;await new Promise<void>(resolve=>{releaseArtifact=resolve})}
   return route.fulfill({json:{ok:true,config:{}}});
  }
  return route.fulfill({status:404,json:{detail:'unhandled fixture request '+path}});
 });
 await page.goto('/app/#/projects/p/storage');
 const sourcesPanel=page.getByRole('region',{name:'素材存储',exact:true});
 const previous=sourcesPanel.getByText('上次成功的存储源',{exact:true});
 await expect(previous).toBeVisible();
 await expect(page.locator('.storage-read-stale')).toHaveCount(0);
 fail=true;
 const sourceRefresh=page.getByRole('button',{name:'刷新存储源',exact:true});
 await expect(page.locator('#workspace-page-actions .el-button')).toHaveCount(0);
 await expect(sourcesPanel.getByRole('button',{name:'新增存储源',exact:true})).toBeVisible();
 await sourceRefresh.click();
 await expect(sourcesPanel.getByText('读取存储来源失败（HTTP 503）',{exact:true})).toBeVisible();
 const stale=page.locator('.storage-read-stale');
 await expect(stale).toContainText('当前显示上次成功读取的存储来源快照');
 await expect(stale).toContainText('本次刷新失败，列表可能不是最新');
 await expect(previous).toBeVisible();
 fail=false;
 current={...current,name:'恢复后的存储源',config:{root:'/data/recovered'}};
 await sourceRefresh.click();
 await expect(sourcesPanel.getByText('恢复后的存储源',{exact:true})).toBeVisible();
 await expect(previous).toHaveCount(0);
 await expect(stale).toHaveCount(0);
 await expect(sourcesPanel.getByText('读取存储来源失败（HTTP 503）',{exact:true})).toHaveCount(0);
 expect(readSources).toBe(3);
 const refreshSources=sourceRefresh;
 const beforeSourceLoading=await refreshSources.boundingBox();
 holdNextSource=true;
 await refreshSources.click();
 await expect(refreshSources).toHaveClass(/is-loading/);
 await expect(refreshSources).toBeDisabled();
 await expect(page.getByRole('region',{name:'存储管理',exact:true})).toHaveAttribute('aria-busy','true');
 const duringSourceLoading=await refreshSources.boundingBox();
 expect(beforeSourceLoading&&duringSourceLoading&&Math.abs(duringSourceLoading.width-beforeSourceLoading.width)).toBeLessThanOrEqual(1);
 expect(typeof releaseHeldSource).toBe('function');
 releaseHeldSource?.();
 await expect(refreshSources).not.toHaveClass(/is-loading/);
 await expect(refreshSources).toBeEnabled();
 await expect(page.getByRole('region',{name:'存储管理',exact:true})).toHaveAttribute('aria-busy','false');
 expect(readSources).toBe(4);
 await page.getByRole('button',{name:'产物归档',exact:true}).click();
 await expect(page.getByRole('button',{name:'刷新存储源',exact:true})).toHaveCount(0);
 await expect(page.getByRole('button',{name:'新增存储源',exact:true})).toHaveCount(0);
 const refreshArtifact=page.getByRole('button',{name:'刷新归档配置',exact:true});
 const beforeArtifactLoading=await refreshArtifact.boundingBox();
 holdArtifact=true;
 await refreshArtifact.click();
 await expect(refreshArtifact).toHaveClass(/is-loading/);
 await expect(refreshArtifact).toBeDisabled();
 await expect(page.getByRole('region',{name:'存储管理',exact:true})).toHaveAttribute('aria-busy','true');
 const duringArtifactLoading=await refreshArtifact.boundingBox();
 expect(beforeArtifactLoading&&duringArtifactLoading&&Math.abs(duringArtifactLoading.width-beforeArtifactLoading.width)).toBeLessThanOrEqual(1);
 await expect.poll(()=>artifactHeld).toBe(true);
 releaseArtifact?.();
 await expect(refreshArtifact).not.toHaveClass(/is-loading/);
 await expect(refreshArtifact).toBeEnabled();
 await expect(page.getByRole('region',{name:'存储管理',exact:true})).toHaveAttribute('aria-busy','false');
 expect(artifactReads).toBe(2);
});

test('conversion environment marks retained resources stale after failed refresh and recovers actions',async({page})=>{
 await assets(page);
 let readResources=0,fail=false;
 let current={id:'resource-stale',name:'上次成功的转换资源',kind:'sophon',mode:'local',builtin:false,status:'ready',version:'toolkit-1',
  targets:['x86_linux'],supported_chips:['bm1684'],supported_precisions:['fp32'],detection:{state:'available',checked_at:'2026-12-22T01:00:00Z'}};
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.614'}});
  if(path==='/api/v39/deploy/resources'){
   readResources++;
   return fail?route.fulfill({status:503,json:{message:'转换资源暂不可用'}}):route.fulfill({json:{ok:true,items:[current]}});
  }
  return route.fulfill({status:404,json:{detail:'unhandled fixture request '+path}});
 });
 await page.goto('/app/#/projects/p/conversion-environment');
 const environment=page.getByRole('region',{name:'模型转换环境',exact:true});
 const previous=environment.locator('.environment-resource').filter({hasText:'上次成功的转换资源'});
 const add=page.getByRole('button',{name:'新增部署资源',exact:true});
 await expect(previous).toBeVisible();
 await expect(add).toBeEnabled();
 await expect(page.locator('#workspace-page-actions .el-button')).toHaveCount(0);
 await expect(environment.locator('.environment-actions').getByRole('button',{name:'新增部署资源',exact:true})).toBeVisible();
 await expect(environment.locator('.environment-stale')).toHaveCount(0);
 fail=true;
 await environment.getByRole('button',{name:'刷新资源列表',exact:true}).click();
 const stale=environment.locator('.environment-stale');
 await expect(stale).toContainText('当前显示上次成功读取的转换资源快照');
 await expect(stale).toContainText('本次刷新失败，资源状态可能不是最新');
 await expect(previous).toBeVisible();
 await expect(add).toBeDisabled();
 fail=false;
 current={...current,name:'恢复后的转换资源',version:'toolkit-2'};
 await environment.getByRole('button',{name:'刷新资源列表',exact:true}).click();
 await expect(environment.locator('.environment-resource').filter({hasText:'恢复后的转换资源'})).toBeVisible();
 await expect(previous).toHaveCount(0);
 await expect(stale).toHaveCount(0);
 await expect(add).toBeEnabled();
 expect(readResources).toBe(3);
});
