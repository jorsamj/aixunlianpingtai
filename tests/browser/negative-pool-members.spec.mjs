import {test,expect} from '@playwright/test';
import {mkdir} from 'node:fs/promises';

async function screenshot(page,name){await mkdir('test-results-pool559',{recursive:true});await expect.poll(()=>page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);const form=page.locator('#negativePoolMembers');const rect=await form.boundingBox();expect(rect.x).toBeGreaterThanOrEqual(0);expect(rect.x+rect.width).toBeLessThanOrEqual(page.viewportSize().width);await page.screenshot({path:`test-results-pool559/${name}.png`})}

function bitmap(index,width=16,height=16){
 const b=Buffer.alloc(54+width*height*3,index%200+30);
 b.fill(0,0,54);b.write('BM');b.writeUInt32LE(b.length,2);b.writeUInt32LE(54,10);b.writeUInt32LE(40,14);
 b.writeInt32LE(width,18);b.writeInt32LE(height,22);b.writeUInt16LE(1,26);b.writeUInt16LE(24,28);b.writeUInt32LE(index,54);
 return b;
}
function warehouseFrame(index){
 const width=240,height=160,buffer=bitmap(index,width,height);
 const rect=(left,top,right,bottom,[r,g,b])=>{
  for(let y=top;y<bottom;y++)for(let x=left;x<right;x++){
   const offset=54+((height-y-1)*width+x)*3;
   buffer[offset]=b;buffer[offset+1]=g;buffer[offset+2]=r;
  }
 };
 rect(0,0,width,103,[67,82,93]);rect(0,103,width,height,[132,129,113]);
 for(let x=8;x<210;x+=52){
  rect(x,18,x+47,102,[39,51,63]);
  for(let y=35;y<103;y+=22){
   rect(x+3,y-12,x+19,y,[162,121,77]);rect(x+22,y-15,x+42,y,[187,155,102]);
   rect(x,y,x+47,y+2,[198,201,193]);
  }
 }
 const x=18+(index*17)%165,y=88+Math.floor(index/6)*3;
 rect(x,y,x+52,y+22,[226,169,49]);rect(x+6,y-13,x+22,y+7,[166,193,199]);
 rect(x+42,y-14,x+47,y+27,[37,47,53]);rect(x+5,y+17,x+17,y+30,[29,33,40]);
 rect(x+32,y+17,x+43,y+30,[29,33,40]);
 return buffer;
}
test('real SQLite category catalog searches 100 and 300 entries and recovers the original category receipt',async({page,request},info)=>{
 test.setTimeout(90000);
 const created=await request.post('/api/projects',{data:{name:'真实分类目录规模',labels:[{code:'person'}]}});
 expect(created.ok()).toBe(true);
 const project=(await created.json()).id;
 const base=`/api/v61/projects/${project}/negative-pool`;
 const categoryUrl=base+'/categories';
 const read=async()=>await (await request.get(categoryUrl)).json();
 const longName='仓库照明遮挡与镜面反光条件下的叉车巡检负样本分类';
 const nameAt=index=>`场景 ${String(index).padStart(3,'0')}${index===299?' '+longName:''}`;
 const registered=[];
 async function seed(until){
  while(registered.length<until){
   const result=await request.post(categoryUrl,{data:{name:nameAt(registered.length)}});
   expect(result.ok()).toBe(true);
   registered.push(await result.json());
  }
  const catalog=await read();
  expect(catalog.items.map(item=>item.id)).toEqual(registered.map(item=>item.id));
 }
 await seed(100);
 const uploaded=await request.post(`/api/projects/${project}/images`,{multipart:{
  dataset_id:'default',files:{name:'warehouse-category.bmp',mimeType:'image/bmp',buffer:warehouseFrame(12)},
 }});
 expect(uploaded.ok()).toBe(true);
 const imageId=(await uploaded.json()).uploaded[0].id;
 const add=await request.post(base+'/members',{data:{action:'add',image_ids:[imageId],
  category_ids:[registered[0].id,registered[99].id],operation_id:'category-scale-member',
  expected_revision:(await read()).category_revision,operation_kind:'negative_pool.members.v2'}});
 expect(add.ok()).toBe(true);
 await page.setViewportSize({width:1280,height:720});
 const route=`/app/#/projects/${project}/materials/negative-pool`;
 const filter=page.getByRole('combobox',{name:'分类筛选'});
 async function searchCategory(query,expected){
  await filter.click();
  expect(await page.getByRole('option').count()).toBeLessThan(40);
  await filter.fill(query);
  await expect(page.getByRole('option').filter({hasText:expected})).toBeVisible();
 }
 await page.goto(route);
 await expect(page.getByRole('img',{name:'warehouse-category.bmp'})).toHaveJSProperty('naturalWidth',240);
 await searchCategory('场景 099',nameAt(99));
 await page.screenshot({path:info.outputPath('real-category-search-100-1280x720.png'),animations:'disabled'});
 await filter.press('ArrowDown');
 await filter.press('Enter');
 await filter.press('Escape');
 await page.getByRole('button',{name:'查询',exact:true}).click();
 await expect(page.locator('[aria-label="已应用筛选"]')).toContainText(nameAt(99));

 await seed(300);
 await page.reload();
 await expect(page.getByRole('img',{name:'warehouse-category.bmp'})).toHaveJSProperty('naturalWidth',240);
 await searchCategory('镜面反光',longName);
 await expect(page.getByRole('option').filter({hasText:longName}).locator('.category-option')).toHaveAttribute('title',nameAt(299));
 await page.screenshot({path:info.outputPath('real-category-search-300-1280x720.png'),animations:'disabled'});
 await page.keyboard.press('Escape');
 await page.getByRole('button',{name:'管理分类',exact:true}).click();
 const manager=page.getByRole('dialog',{name:'负样本分类管理'});
 await expect(manager.getByText('共 300 条')).toBeVisible();
 await manager.locator('.el-pager').getByText('15',{exact:true}).click();
 const last=manager.getByRole('row').filter({hasText:longName});
 await expect(last.getByText(nameAt(299))).toHaveAttribute('title',nameAt(299));
 await last.scrollIntoViewIfNeeded();
 await page.screenshot({path:info.outputPath('real-category-last-page-1280x720.png'),animations:'disabled'});
 const search=manager.getByRole('textbox',{name:'搜索分类'});
 await search.fill(nameAt(99));
 const referenced=manager.getByRole('row').filter({hasText:nameAt(99)});
 await expect(referenced.getByRole('cell',{name:'1',exact:true})).toBeVisible();
 let patchBody,patchCount=0;
 await page.route(`**${categoryUrl}/${registered[99].id}`,async route=>{
  patchCount++;
  patchBody=route.request().postDataJSON();
  const committed=await route.fetch();
  expect(committed.ok()).toBe(true);
  await route.abort();
 });
 await referenced.getByRole('button',{name:'停用',exact:true}).click();
 await page.getByRole('button',{name:'确认停用',exact:true}).click();
 await expect(manager.getByText(/待核验写入/)).toBeVisible();
 await manager.getByRole('button',{name:'刷新',exact:true}).click();
 await expect(referenced.getByRole('button',{name:'启用',exact:true})).toBeVisible();
 await expect(manager.getByRole('button',{name:'新增分类',exact:true})).toBeDisabled();
 await page.reload();
 await page.getByRole('button',{name:'管理分类',exact:true}).click();
 await manager.getByRole('button',{name:'查原操作回执',exact:true}).click();
 await expect(manager.getByRole('button',{name:'新增分类',exact:true})).toBeEnabled();
 expect(patchCount).toBe(1);
 const current=await read();
 expect(current.items.find(item=>item.id===registered[99].id)).toMatchObject({enabled:0,material_count:1});
 const receipt=await (await request.get(base+'/category-operations/'+patchBody.operation_id)).json();
 expect(receipt).toMatchObject({id:registered[99].id,previous_revision:patchBody.expected_revision,
  negative_pool_revision:current.category_revision,enabled:0,project_id:project});
 const replay=await request.patch(categoryUrl+'/'+registered[99].id,{data:patchBody});
 expect(await replay.json()).toEqual(receipt);
 const conflict=await request.patch(categoryUrl+'/'+registered[99].id,{data:{...patchBody,enabled:true}});
 expect(conflict.status()).toBe(409);
 const stale=await request.post(categoryUrl,{data:{name:'旧修订不可新建',operation_id:'category-stale',
  expected_revision:patchBody.expected_revision}});
 expect(stale.status()).toBe(409);
 expect((await stale.json()).code).toBe('CATEGORY_REVISION_CHANGED');
 expect((await request.post(categoryUrl,{data:{name:nameAt(99)}})).status()).toBe(400);
 const linked=await request.post(base+'/members/readback',{data:{image_ids:[imageId],expected_revision:current.category_revision}});
 expect((await linked.json()).items).toEqual([{image_id:imageId,is_member:true,category_ids:[registered[0].id,registered[99].id].sort()}]);
});
test('Vue public pool preserves authoritative member state across two stale tabs',async({page,request},info)=>{
 const response=await request.post('/api/projects',{data:{name:'公共池双页隔离',labels:[{code:'person'}]}});
 expect(response.ok()).toBeTruthy();
 const project=(await response.json()).id;
 const base=`/api/v61/projects/${project}/negative-pool`;
 const upload=await request.post(`/api/projects/${project}/images`,{multipart:{
  files:{name:'isolation.bmp',mimeType:'image/bmp',buffer:bitmap(11)},dataset_id:'default',
 }});
 expect(upload.ok()).toBeTruthy();
 const id=(await upload.json()).uploaded[0].id;
 const cat=await request.post(base+'/categories',{data:{name:'同项目操作范围验证'}});
 expect(cat.ok()).toBeTruthy();
 const category=(await cat.json()).id;
 const otherCategory=(await (await request.post(base+'/categories',{data:{name:'保留已有引用'}})).json()).id;
 expect(otherCategory).toBeTruthy();
 const inventory=async()=> (await (await request.get(base+'?reader_view=true&page=1&page_size=48')).json());
 const prior=(await inventory()).negative_pool_revision;
 const seeded=await request.post(base+'/members',{data:{action:'add',image_ids:[id],category_ids:[category,otherCategory],
  operation_kind:'negative_pool.members.v2',operation_id:'isolated-initial-add',expected_revision:prior}});
 expect(seeded.ok()).toBeTruthy();
 const disabled=await request.patch(base+'/categories/'+otherCategory,{data:{enabled:false}});
 expect(disabled.ok()).toBeTruthy();
 const stateBefore=(await inventory());
 const linked=await request.post(base+'/members/readback',{data:{image_ids:[id],expected_revision:stateBefore.negative_pool_revision}});
 expect(linked.ok()).toBeTruthy();
 expect((await linked.json()).items).toEqual([{image_id:id,is_member:true,category_ids:[category,otherCategory].sort()}]);
 const route=`/app/#/projects/${project}/materials/negative-pool`;
 const second=await page.context().newPage();
 try{
  for(const tab of [page,second]){
   await tab.goto(route);
   if(tab===page){
    await page.setViewportSize({width:1440,height:900});
    await expect(page.getByRole('img',{name:'isolation.bmp'})).toHaveJSProperty('naturalWidth',16);
    await page.getByRole('button',{name:'预览 isolation.bmp',exact:true}).click();
    const detail=page.getByRole('dialog',{name:'素材详情'});
    await expect(detail.getByRole('img',{name:'isolation.bmp'})).toHaveJSProperty('naturalWidth',16);
    await page.keyboard.press('Escape');
    await expect(detail).toBeHidden();
    await page.screenshot({path:info.outputPath('public-pool-1440x900.png')});
    await page.getByRole('button',{name:'管理分类',exact:true}).click();
    const manager=page.getByRole('dialog',{name:'负样本分类管理'});
    await manager.getByRole('button',{name:'新增分类',exact:true}).click();
    const editor=page.getByRole('dialog',{name:'新增分类'});
    await editor.getByRole('textbox',{name:'新分类名称'}).fill('隔离新增分类');
    await editor.getByRole('button',{name:'保存分类'}).click();
    await expect(editor).toBeHidden();
    const created=await (await request.get(base+'/categories')).json();
    const createdId=created.items.find(row=>row.name==='隔离新增分类')?.id;
    expect(createdId).toBeTruthy();
    const createdRow=manager.getByRole('row').filter({hasText:'隔离新增分类'});
    await createdRow.getByRole('button',{name:'改名',exact:true}).click();
    const nameInput=manager.getByRole('textbox',{name:'分类名称'});
    await expect(nameInput).toHaveValue('隔离新增分类');
    await nameInput.fill('隔离改名分类');
    await manager.getByRole('button',{name:'保存',exact:true}).click();
    const renamed=manager.getByRole('row').filter({hasText:'隔离改名分类'});
    await renamed.getByRole('button',{name:'停用',exact:true}).click();
    await page.getByRole('button',{name:'确认停用',exact:true}).click();
    await expect(renamed.getByRole('button',{name:'启用',exact:true})).toBeVisible();
    const updated=await (await request.get(base+'/categories')).json();
    expect(updated.items.find(row=>row.id===createdId)).toMatchObject({name:'隔离改名分类',enabled:0});
    await page.screenshot({path:info.outputPath('category-management-1440x900.png')});
    await page.keyboard.press('Escape');
    await expect(manager).toBeHidden();
    await page.getByRole('button',{name:'查询',exact:true}).click();
    await expect(page.getByRole('img',{name:'isolation.bmp'})).toBeVisible();
   }
   await tab.locator('.el-checkbox').filter({hasText:'isolation.bmp'}).click({timeout:10000});
   await expect(tab.getByRole('checkbox',{name:'isolation.bmp'})).toBeChecked();
   await tab.getByRole('button',{name:'移出公共池',exact:true}).click();
  }
  const remove=tab=>tab.getByRole('dialog',{name:'确认公共池操作'}).getByRole('button',{name:'确认',exact:true});
  await remove(page).click();
  await expect(page.getByText('操作已核实',{exact:true})).toBeVisible();
  const collision=second.waitForResponse(r=>r.url().endsWith(base+'/members')&&r.request().method()==='POST');
  await remove(second).click();
  const failed=await collision;
  expect(failed.status()).toBe(409);
  const packet=failed.request().postDataJSON();
  expect(packet.image_ids).toEqual([id]);
  expect((await request.get(base+'/operations/'+packet.operation_id+'?operation_kind=negative_pool.members.v2')).status()).toBe(404);
  const state=await inventory();
  expect(state.total).toBe(0);
  const result=await request.post(base+'/members/readback',{data:{image_ids:[id],expected_revision:state.negative_pool_revision}});
  expect(result.ok()).toBeTruthy();
  expect((await result.json()).items).toEqual([{image_id:id,is_member:false,category_ids:[]}]);
  await second.reload();
  await expect(second.getByText('当前条件下没有素材')).toBeVisible();
  await second.setViewportSize({width:1440,height:900});
  await second.screenshot({path:info.outputPath('public-pool-stale-reload-1440x900.png')});
 }finally{await second.close()}
});
test('public pool desktop gallery pages 48 distinct isolated images and reviews off-page selections',async({page,request},info)=>{
 const project=await (await request.post('/api/projects',{data:{name:'公共池图库四页',labels:[{code:'person'}]}})).json();
 const base=`/api/v61/projects/${project.id}/negative-pool`;
 const multipart=new FormData();
 for(let index=0;index<48;index++){
  multipart.append('files',new Blob([warehouseFrame(index)],{type:'image/bmp'}),`warehouse-${String(index+1).padStart(2,'0')}.bmp`);
 }
 const encoded=new Response(multipart);
 const uploaded=await request.post(`/api/projects/${project.id}/images`,{
  data:Buffer.from(await encoded.arrayBuffer()),headers:{'Content-Type':encoded.headers.get('content-type')},
 });
 expect(uploaded.ok()).toBeTruthy();
 const images=(await uploaded.json()).uploaded;
 expect(images).toHaveLength(48);
 const current=(await (await request.get(base)).json()).negative_pool_revision;
 const seeded=await request.post(base+'/members',{data:{action:'add',image_ids:images.map(row=>row.id),
  operation_kind:'negative_pool.members.v2',operation_id:'desktop-48-frames',expected_revision:current}});
 expect(seeded.ok()).toBeTruthy();
 for(const width of [1280,1366,1440,1920]){
  const height={1280:720,1366:768,1440:900,1920:1080}[width];
  await page.setViewportSize({width,height});
  if(width===1280){
   await page.goto(`/app/#/projects/${project.id}/materials/negative-pool`);
   await expect(page.getByText('第 1 页 · 共 48 张')).toBeVisible();
   await page.locator('.pool-pagination .el-select__wrapper').click();
   await page.getByRole('option',{name:'每页 12 张',exact:true}).click();
  }
  const gallery=page.locator('.project-pool .pool-grid');
  await expect(gallery.locator('article')).toHaveCount(12);
  await page.locator('.pool-heading').scrollIntoViewIfNeeded();
  const first=gallery.getByRole('img').first();
  await expect(first).toHaveJSProperty('naturalWidth',240);
  expect(await gallery.evaluate(node=>getComputedStyle(node).gridTemplateColumns.split(' ').length)).toBe(4);
  await page.screenshot({path:info.outputPath(`public-pool-gallery-${width}x${height}.png`),animations:'disabled'});
 }
 await page.setViewportSize({width:1440,height:900});
 await page.getByRole('button',{name:'收起菜单',exact:true}).click();
 await expect(page.getByRole('button',{name:'展开菜单',exact:true})).toBeVisible();
 await page.screenshot({path:info.outputPath('public-pool-gallery-collapsed-1440x900.png'),animations:'disabled'});
 const name=await page.locator('.pool-grid img').first().getAttribute('alt');
 await page.getByRole('checkbox',{name,exact:true}).press('Space');
 await page.screenshot({path:info.outputPath('public-pool-selected-1440x900.png'),animations:'disabled'});
 await page.getByRole('button',{name:'下一页',exact:true}).click();
 await expect(page.getByText('第 2 页 · 共 48 张')).toBeVisible();
 await page.getByRole('button',{name:'下一页',exact:true}).click();
 await expect(page.getByText('第 3 页 · 共 48 张')).toBeVisible();
 await page.getByRole('button',{name:'下一页',exact:true}).click();
 await expect(page.getByText('第 4 页 · 共 48 张')).toBeVisible();
 await expect(page.getByRole('button',{name:'下一页',exact:true})).toBeDisabled();
 await page.getByRole('button',{name:'查看已选',exact:true}).click();
 const review=page.getByRole('dialog',{name:'已选素材'});
 await review.getByRole('row').filter({hasText:name}).getByRole('button',{name:'查看详情'}).click();
 await expect(page.getByRole('dialog',{name:'素材详情'}).getByRole('img',{name,exact:true})).toHaveJSProperty('naturalWidth',240);
 const algorithmName='仓库通道车辆与行人识别';
 const created=await request.post(`/api/v12/projects/${project.id}/algorithms`,{
  data:{name:algorithmName,algorithm_type:'yolo_ultralytics'},
 });
 expect(created.ok()).toBeTruthy();
 const algorithm=(await created.json()).algorithm;
 const revision=(await (await request.get(base)).json()).negative_pool_revision;
 const added=await request.post(base+'/members',{data:{action:'add',image_ids:images.map(row=>row.id),
  algorithm_id:algorithm.id,operation_id:'desktop-algorithm-48-frames',expected_revision:revision,report_counts:true}});
 expect(added.ok()).toBeTruthy();
 const algorithmPage=(await (await request.get(base+`?membership_scope=algorithm&algorithm_id=${algorithm.id}`)).json());
 expect(algorithmPage).toMatchObject({scope_kind:'algorithm',total:48});
 const pathname=`/app/#/projects/${project.id}/materials/algorithm-negative-pool`;
 await page.goto(pathname);
 await page.getByRole('button',{name:'选择算法',exact:true}).click();
 const search=page.getByRole('textbox',{name:'搜索算法'});
 await search.fill('车辆与行人');
 await search.press('Enter');
 await page.getByRole('button',{name:algorithmName,exact:true}).click();
 const workbench=page.getByRole('region',{name:'算法负样本池'});
 await expect(workbench.locator('.pool-grid article')).toHaveCount(48);
 await expect(workbench.getByRole('button',{name:'移出池内选择'})).toHaveCount(0);
 await expect(page.getByRole('navigation',{name:'负样本池导航'})).toBeVisible();
 await page.setViewportSize({width:1280,height:720});
 for(let index=0;index<4;index++){
  await expect(workbench.locator('.pool-grid img').nth(index)).toHaveJSProperty('naturalWidth',240);
 }
 await page.screenshot({path:info.outputPath('algorithm-pool-native-shell-1280x720.png'),animations:'disabled'});
});
async function fixture(page,request,count=201){
 const project=await(await request.post('/api/projects',{data:{name:`Pool members ${Date.now()}`,labels:[{code:'person'}]}})).json();
 const algorithm=(await(await request.post(`/api/v12/projects/${project.id}/algorithms`,{data:{name:'pool algorithm',algorithm_type:'yolo_ultralytics'}})).json()).algorithm;
 const ids=[];
 for(let i=0;i<count;i+=50){
  const form=new FormData();for(let n=i;n<Math.min(count,i+50);n++)form.append('files',new Blob([bitmap(n)],{type:'image/bmp'}),`member-${n}.bmp`);
  const encoded=new Response(form);
  const response=await request.post(`/api/projects/${project.id}/images`,{data:Buffer.from(await encoded.arrayBuffer()),headers:{'Content-Type':encoded.headers.get('content-type')}});
  expect(response.ok(),await response.text()).toBeTruthy();ids.push(...(await response.json()).uploaded.map(x=>x.id));
 }
 // Browser-only FormData serialization uses one consistent boundary.
 expect(ids).toHaveLength(count);
 await page.route('**/api/v53/bootstrap/snapshot**',route=>{const url=new URL(route.request().url());url.searchParams.set('preferred_project_id',project.id);return route.continue({url:String(url)})});
 await page.addInitScript(()=>localStorage.setItem('mc_train_ui_state_v34',JSON.stringify({page:'数据集'})));
 await page.goto('/');await expect.poll(()=>page.evaluate(()=>typeof state!=='undefined'&&state.uiReady&&Boolean(window.NegativePoolRuntime))).toBe(true);
 return {project,algorithm,ids};
}
async function start(page,f){
 await page.evaluate(ids=>window.NegativePoolRuntime.joinSelected(ids),f.ids);
 const form=page.locator('#negativePoolMembers');if(await form.locator('[name=annotation_confirmed]').count())await form.locator('[name=annotation_confirmed]').check();await form.getByRole('button',{name:'确认转入',exact:true}).focus();await expect(form.getByRole('button',{name:'确认转入',exact:true})).toBeFocused();await page.keyboard.press('Enter');return form;
}
test('201 original members use two bounded requests, accurate duplicate counts and no per-image GT reads',async({page,request})=>{
 await page.setViewportSize({width:1920,height:1080});
 const f=await fixture(page,request);let annotationReads=0;const sizes=[];
 page.on('request',r=>{if(r.url().includes('/annotations/'))annotationReads++;if(r.url().endsWith('/negative-pool/members'))sizes.push(r.postDataJSON().image_ids.length)});
 let form=await start(page,f);await expect(form).toContainText('新增 201');expect(sizes).toEqual([200,1]);expect(annotationReads).toBe(0);
 await form.getByRole('button',{name:'关闭',exact:true}).click();form=await start(page,f);await expect(form).toContainText('已存在 201');await expect(form).toContainText('新增 0');await screenshot(page,'members-1920');
});
test('failed batch retries alone; committed timeout is verified without inventing original additions',async({page,request})=>{
 await page.setViewportSize({width:1366,height:900});await page.emulateMedia({reducedMotion:'reduce'});
 const f=await fixture(page,request);let tail=0;const sizes=[];
 await page.route('**/negative-pool/members',async route=>{const body=route.request().postDataJSON();sizes.push(body.image_ids.length);if(body.image_ids.length===1&&tail++===0)return route.fulfill({status:400,json:{detail:'isolated batch conflict'}});return route.continue()});
 const form=await start(page,f);await expect(form).toContainText('失败 1');await expect(form).toContainText('isolated batch conflict');
 await form.getByRole('button',{name:'重试失败 / 核验待确认批次'}).click();await expect(form).toContainText('新增 201');expect(sizes).toEqual([200,1,1]);
 await form.getByRole('button',{name:'关闭',exact:true}).click();await page.unroute('**/negative-pool/members');
 let lost=true;await page.route('**/negative-pool/members',async route=>{if(lost){lost=false;await route.fetch();return route.abort('failed')}return route.continue()});
 const again=await start(page,{...f,ids:[f.ids[0]]});await expect(again).toContainText('待核验 1');await again.getByRole('button',{name:'重试失败 / 核验待确认批次'}).click();await expect(again).toContainText('首次变更数量未提供或无法确认');await expect(again).toContainText('新增 未知');await expect(again).toContainText('已存在 未知');await screenshot(page,'members-1366');
});
test.describe('touch member cancellation',()=>{
test.use({viewport:{width:768,height:900},hasTouch:true});
test('leaving the page permanently stops subsequent member chunks and late refresh',async({page,request})=>{
 const f=await fixture(page,request);let release,started;const held=new Promise(r=>release=r),seen=new Promise(r=>started=r);let calls=0;
 await page.route('**/negative-pool/members',async route=>{calls++;started();await held;return route.continue()});
 const form=await start(page,f);await seen;await form.getByRole('button',{name:'停止后续批次'}).tap();await expect(form).toContainText('已停止后续批次');release();await expect(form).toContainText('新增 200');await expect(form).toContainText('未处理 1');await expect(form.locator('[type=submit]')).not.toBeVisible();expect(calls).toBe(1);await screenshot(page,'members-768');await form.getByRole('button',{name:'关闭',exact:true}).tap();
 let releaseNext,startedNext;const nextHeld=new Promise(r=>releaseNext=r),nextSeen=new Promise(r=>startedNext=r);await page.unroute('**/negative-pool/members');await page.route('**/negative-pool/members',async route=>{calls++;startedNext();await nextHeld;return route.continue()});
 await start(page,f);await nextSeen;await page.evaluate(async()=>{await setPage('算法列表');await setPage('数据集')});const oldText=await page.locator('#negativePoolMembers').textContent();releaseNext();await page.waitForTimeout(700);expect(calls).toBe(2);expect(await page.evaluate(()=>state.page)).toBe('数据集');expect(await page.locator('#negativePoolMembers').textContent()).toBe(oldText);
});
});

test('partial removal clears only committed selections; late upload cannot open a new member dialog',async({page,request},info)=>{
 await page.setViewportSize({width:1366,height:900});
 const f=await fixture(page,request);const base=`/api/v61/projects/${f.project.id}/negative-pool`;
 expect((await request.post(base+'/members',{data:{image_ids:f.ids,algorithm_id:f.algorithm.id}})).ok()).toBe(true);
 await page.evaluate(()=>window.NegativePoolRuntime.open());
 await expect(page.locator('.negative-pool-card')).toHaveCount(48);
 const card=page.locator('.negative-pool-card').first();
 await card.getByText('详情',{exact:true}).click();
 await expect(card.locator('.negative-pool-card-status')).toHaveText('待标注');
 await expect(card.locator('.negative-pool-card-status')).not.toContainText('存在正式目标标注');
 await page.screenshot({path:info.outputPath('pool-qualification-1366.png')});
 await expect(card.locator('.negative-pool-qualification')).toHaveCount(0);
 await page.getByRole('button',{name:'全选当前结果',exact:true}).click();await expect(page.locator('#negativePoolSelection')).toContainText('201');
 let failedIds=[];await page.route('**/negative-pool/members',route=>{const body=route.request().postDataJSON();if(body.action==='remove'&&body.image_ids.length===1){failedIds=body.image_ids;return route.fulfill({status:400,json:{detail:'isolated removal failure'}})}return route.continue()});
 await page.locator('.negative-pool-more summary').click();await page.getByRole('button',{name:'移出负样本池',exact:true}).click();const members=page.locator('#negativePoolMembers');await members.getByRole('button',{name:'确认移出',exact:true}).click();await expect(members).toContainText('已移出 200');await expect(members).toContainText('失败 1');await expect.poll(()=>page.evaluate(()=>window.NegativePoolRuntime.getSelected())).toEqual(failedIds);await expect(page.locator('#negativePoolSelection')).toContainText('已选 1 张');
 await members.getByRole('button',{name:'关闭',exact:true}).click();await page.unroute('**/negative-pool/members');
 let release,started;const held=new Promise(r=>release=r),seen=new Promise(r=>started=r);await page.route(`**/api/projects/${f.project.id}/images`,async route=>{if(route.request().method()!=='POST')return route.continue();started();await held;return route.continue()});
 await page.getByRole('button',{name:'上传负样本',exact:true}).click();const upload=page.locator('#negativePoolDialog');await upload.locator('[name=files]').setInputFiles({name:'late.bmp',mimeType:'image/bmp',buffer:bitmap(990)});await upload.getByRole('button',{name:'确认',exact:true}).click();await seen;await upload.getByRole('button',{name:'取消',exact:true}).click();await page.evaluate(async()=>{await setPage('算法列表');await setPage('数据集')});release();await page.waitForTimeout(700);await expect(page.locator('#negativePoolMembers')).toHaveCount(0);
});
