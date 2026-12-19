import {uxSample} from './ux-sample-evidence';
test('public pool paging trusts the server and a slow read never wins', async ({page}) => {
 const pool='/api/v61/projects/p/negative-pool';
 let revision='5';
 let releaseSlow:()=>void=()=>{};
 const slow=new Promise<void>(resolve=>{releaseSlow=resolve});
 const row=(id:string)=>({id,filename:id+'.jpg',width:640,height:480,
  thumbnail_url:`/api/v61/projects/p/materials/${id}/content/thumbnail`,annotation_state:'confirmed_empty',
  negative_pool:{review_status:'confirmed_empty',categories:[]}});
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice(5)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',async route=>{
  const request=route.request(),url=new URL(request.url()),path=url.pathname;
  const query=url.searchParams.get('query')||'';
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.592'}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path===pool+'/categories')return route.fulfill({status:503,json:{detail:'分类读取失败'}});
  if(path===pool){
   if(query==='slow')await slow;
   if(query==='fail')return route.fulfill({status:500,json:{detail:'公共池读取失败'}});
   const number=Number(url.searchParams.get('page')||1);
   const items=[row(query==='slow'?'slow-page':number===2?'page-two':'page-one')];
   return route.fulfill({json:{project_id:'p',items,total:60,page:number,page_size:48,total_pages:2,has_next:number===1,negative_pool_revision:revision,material_revision:1,annotation_revision:2}});
  }
  if(path==='/api/v61/projects/p/materials')return route.fulfill({json:{project_id:'p',items:[row('catalog-row')],total:1,page:1,page_size:48,total_pages:1,has_next:false}});
  if(path.includes('/content'))return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>'});
  throw new Error('Unexpected request '+path);
 });
 const gallery=page.locator('.pool-grid');
 await page.goto('/app/#/projects/p/materials/negative-pool');
 await expect(gallery.getByText('page-one.jpg',{exact:true})).toBeVisible();
 await expect(page.getByRole('alert').filter({hasText:'分类读取失败'})).toBeVisible();
 await expect(page.getByRole('button',{name:'重试分类'})).toBeVisible();
 await page.getByRole('checkbox',{name:/page-one/}).press('Space');
 await expect(page.getByRole('group',{name:'已选素材操作'})).toContainText('已选 1 张');
 await page.reload();
 await expect(page.getByRole('checkbox',{name:/page-one/})).toBeChecked();
 revision='6';
 await page.reload();
 await expect(page.getByText('负样本池修订已变化，请重新选择素材。')).toBeVisible();
 await expect(page.getByRole('checkbox',{name:/page-one/})).not.toBeChecked();
 await page.getByRole('checkbox',{name:/page-one/}).press('Space');
 // The total and the next-page affordance come from the server contract.
 await expect(page.getByText('第 1 页 · 共 60 张')).toBeVisible();
 await expect(page.getByRole('button',{name:'下一页',exact:true})).toBeEnabled();
 await page.getByRole('button',{name:'下一页',exact:true}).click();
 await expect(page.getByText('page-two.jpg',{exact:true})).toBeVisible();
 await page.getByRole('button',{name:'查看已选',exact:true}).click();
 const selected=page.getByRole('dialog',{name:'已选素材'});
 await expect(selected.getByRole('row').filter({hasText:'page-one.jpg'})).toBeVisible();
 await selected.getByRole('button',{name:'关闭',exact:true}).click();
 await expect(selected).toBeHidden();
 // A read started earlier must not overwrite a newer browse.
 await page.getByRole('textbox',{name:'搜索素材'}).fill('slow');
 await page.getByRole('button',{name:'查询',exact:true}).click();
 await page.getByRole('button',{name:'添加素材',exact:true}).click();
 await expect(page.getByText('catalog-row.jpg',{exact:true})).toBeVisible();
 await expect(page.getByRole('group',{name:'已选素材操作'})).toHaveCount(0);
 releaseSlow();
 await expect(page.getByText('slow-page.jpg',{exact:true})).toHaveCount(0);
 await expect(page.getByText('catalog-row.jpg',{exact:true})).toBeVisible();
 // A failed read keeps the last successful page and says it is stale.
 await page.getByRole('button',{name:'返回公共池',exact:true}).click();
 await page.getByRole('textbox',{name:'搜索素材'}).fill('');
 await page.getByRole('button',{name:'查询',exact:true}).click();
 await expect(gallery.getByText('page-one.jpg',{exact:true})).toBeVisible();
 await page.getByRole('textbox',{name:'搜索素材'}).fill('fail');
 await page.getByRole('button',{name:'查询',exact:true}).click();
 await expect(page.getByText('公共池读取失败')).toBeVisible();
 await expect(page.getByText('以下仍是上一次成功读取的结果，不代表当前筛选条件。')).toBeVisible();
 await expect(gallery.getByText('page-one.jpg',{exact:true})).toBeVisible();
 await expect(page.getByText('第 1 页 · 共 60 张')).toBeVisible();
});

test('an initial public-pool read failure is not rendered as an empty pool', async ({page}) => {
 const pool='/api/v61/projects/p/negative-pool';
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice(5)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.592'}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path===pool+'/categories')return route.fulfill({json:{items:[]}});
  if(path===pool)return route.fulfill({status:500,json:{detail:'公共池读取失败'}});
  throw new Error('Unexpected request '+path);
 });
 await page.goto('/app/#/projects/p/materials/negative-pool');
 await expect(page.getByText('公共池读取失败')).toBeVisible();
 await expect(page.locator('.project-pool .el-empty')).toHaveCount(0);
 await expect(page.getByText('第 1 页 · 共 — 张')).toBeVisible();
});

import { expect, test } from '@playwright/test';
import { resolve } from 'node:path';

test('public pool searches 300 virtualized categories and preserves unresolved management writes', async ({page},info) => {
 const pool='/api/v61/projects/p/negative-pool';
 const categoryQueries:string[][]=[];
 const longName='仓库照明遮挡与镜面反光等特殊采集环境分类';
 const categories=Array.from({length:300},(_,index)=>({
  id:index===299?'c':`cat-${index}`,name:index===299?longName:`分类 ${index}`,enabled:index!==298,material_count:index===299?3:0,
 }));
 let writes=0,scale=100;
 const row={id:'reflection',filename:'reflection.jpg',width:640,height:480,
  thumbnail_url:'/api/v61/projects/p/materials/reflection/content/thumbnail',annotation_state:'confirmed_empty',
  negative_pool:{review_status:'confirmed_empty',categories:[{id:'c',name:'反光'}]}};
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice(5)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',async route=>{
  const url=new URL(route.request().url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.592'}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path===pool+'/categories'){
   if(route.request().method()==='POST'){
    writes++;
    return route.abort('failed');
   }
   return route.fulfill({json:{items:categories.slice(0,scale),category_revision:'4',category_operations_supported:true}});
  }
  if(path===pool){
   categoryQueries.push(url.searchParams.getAll('category_id'));
   return route.fulfill({json:{project_id:'p',items:[row],total:3,page:1,page_size:48,total_pages:1,has_next:false,negative_pool_revision:'4'}});
  }
  if(path.includes('/content'))return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>'});
  throw new Error('Unexpected request '+path);
 });
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/materials/negative-pool');
 const category=page.getByRole('combobox',{name:'分类筛选'});
 await category.click();
 await category.fill('分类 99');
 await expect(page.getByRole('option',{name:/分类 99/})).toBeVisible();
 await page.screenshot({path:info.outputPath('category-search-100-1440.png'),animations:'disabled'});
 scale=300;
 await page.reload();
 await category.click();
 expect(await page.getByRole('option').count()).toBeLessThan(40);
 await category.fill('镜面反光');
 const option=page.getByRole('option').filter({hasText:longName});
 await expect(option).toContainText('3 张');
 await page.screenshot({path:info.outputPath('category-search-300-1440.png'),animations:'disabled'});
 await option.click();
 await page.keyboard.press('Escape');
 await page.getByRole('button',{name:'查询',exact:true}).click();
 await expect.poll(()=>categoryQueries.at(-1)).toEqual(['c']);
 await expect(page.locator('[aria-label="已应用筛选"]')).toContainText(longName);
 await page.getByRole('button',{name:'管理分类',exact:true}).click();
 const manager=page.getByRole('dialog',{name:'负样本分类管理'});
 await expect(manager).toBeVisible();
 await expect(manager.getByText('共 300 条')).toBeVisible();
 await page.screenshot({path:info.outputPath('category-management-300-1440.png'),animations:'disabled'});
 await manager.getByRole('textbox',{name:'搜索分类'}).fill('分类 298');
 await expect(manager.getByRole('row').filter({hasText:'分类 298'})).toContainText('停用');
 await manager.getByRole('button',{name:'新增分类',exact:true}).click();
 const editor=page.getByRole('dialog',{name:'新增分类'});
 await editor.getByRole('textbox',{name:'新分类名称'}).fill('断网保留分类');
 await editor.getByRole('button',{name:'保存分类'}).click();
 await expect.poll(()=>writes).toBe(1);
 await page.reload();
 await page.getByRole('button',{name:'管理分类',exact:true}).click();
 await expect(manager.getByRole('alert').filter({hasText:'待核验写入'})).toContainText('断网保留分类');
 await manager.getByRole('button',{name:'刷新',exact:true}).click();
 await expect(manager.getByRole('button',{name:'新增分类',exact:true})).toBeDisabled();
 expect(writes).toBe(1);
});

test('project pool restores an unknown write by scoped receipt', async ({page}) => {
 const pool='/api/v61/projects/p/negative-pool';
 let writes=0, receipts=0, readbacks=0, operationId='', present=false, account='tester';
 let failReadAfterReceipt=false;
 let releaseRead:()=>void=()=>{};
 const delayedRead=new Promise<void>(resolve=>{releaseRead=resolve});
 const row={id:'reflection',filename:'reflection.jpg',width:640,height:480,thumbnail_url:'/api/v61/projects/p/materials/reflection/content/thumbnail',annotation_state:'unannotated',
  negative_pool:{review_status:'unannotated',categories:[{id:'c',name:'反光'}]}};
 const examples=[row,...[{id:'shadow',width:480,height:640},{id:'background',width:720,height:360}].map(item=>({...row,...item,filename:item.id+'.svg',thumbnail_url:`/api/v61/projects/p/materials/${item.id}/content/thumbnail`}))];
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice(5)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',async route=>{
  const request=route.request(),url=new URL(request.url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:account}}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.592'}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'},{id:'q',name:'第二项目'}]});
  if(path===pool+'/categories')return route.fulfill({json:{items:[{id:'c',name:'反光',enabled:true}]}});
  if(path==='/api/v61/projects/q/negative-pool/categories')return route.fulfill({json:{items:[]}});
  if(path==='/api/v61/projects/q/negative-pool')return route.fulfill({json:{project_id:'q',negative_pool_revision:'9',items:[{...row,id:'q-background',filename:'second-project.jpg'}],total:1}});
  if(path===pool&&url.searchParams.get('query')==='delayed')await delayedRead;
  if(path===pool&&failReadAfterReceipt)return route.fulfill({status:503,json:{detail:'操作已生效，图库暂时无法刷新'}});
  if(path===pool)return route.fulfill({json:{project_id:'p',negative_pool_revision:present?'1':'0',items:present?examples:[],total:present?examples.length:0}});
  if(path.includes('/content')){const item=examples.find(value=>path.includes('/'+value.id+'/'));const width=item?.width||640,height=item?.height||480;return route.fulfill({contentType:'image/svg+xml',body:`<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}"><rect width="100%" height="100%" fill="#ccd5d8"/><path d="M0 ${height*.7}H${width}V${height}H0z" fill="#647880"/><circle cx="${width*.5}" cy="${height*.45}" r="${Math.min(width,height)*.16}" fill="#d8ab67"/></svg>`})}
  if(path.endsWith('/materials'))return route.fulfill({json:{project_id:'p',items:examples,total:examples.length}});
  if(path===pool+'/members/preflight'){
   expect(request.postDataJSON().image_ids).toEqual(['reflection']);
   return route.fulfill({json:{count:1,items:[{image_id:'reflection',version:7,box_count:3}],annotation_versions:{reflection:7}}});
  }
  if(path===pool+'/members'){
   const packet=request.postDataJSON();
   expect(packet.algorithm_id).toBeUndefined();
   expect(packet.operation_kind).toBe('negative_pool.members.v2');
   expect(packet.image_ids).toEqual(['reflection']);
   expect(packet.clear_annotations).toBe(true);
   expect(packet.annotation_versions).toEqual({reflection:7});
   writes++;
   if(writes>1){
    expect(packet.operation_id).toBe(operationId);
    failReadAfterReceipt=true;
    return route.fulfill({json:{project_id:'p',operation_id:operationId,operation_kind:'negative_pool.members.v2',
     action:'add',affected:1,negative_pool_revision:'1',gt_conversion_status:'completed',cleared_annotations:1}});
   }
   operationId=packet.operation_id;present=true;
   return route.fulfill({status:503,json:{detail:'回执暂不可用'}});
  }
  if(path===pool+'/operations/'+operationId){
   receipts++;
   expect(account).toBe('tester');
   expect(url.searchParams.get('operation_kind')).toBe('negative_pool.members.v2');
   return route.fulfill({json:{project_id:'p',operation_id:operationId,operation_kind:'negative_pool.members.v2',
    action:'add',affected:1,added:1,already_present:0,negative_pool_revision:'1',gt_conversion_status:writes===1?'pending':'completed'}});
  }
  if(path===pool+'/members/readback'){
   expect(request.postDataJSON()).toEqual({image_ids:['reflection'],expected_revision:'1'});
   readbacks++;
   return route.fulfill({json:{project_id:'p',negative_pool_revision:'1',
    items:[{image_id:'reflection',is_member:readbacks>1,category_ids:['c']}]}});
  }
  throw new Error('Unexpected request '+path);
 });
 await page.goto('/app/#/projects/p/materials/negative-pool');
 await expect(page.getByRole('heading',{name:'项目公共负样本池'}).first()).toBeVisible();
 await page.getByRole('button',{name:'添加素材',exact:true}).click();
 await uxSample(page,'public-negative-pool-material-selection');
 await expect(page.getByRole('group',{name:'已选素材操作'})).toHaveCount(0);
 await page.getByText('reflection.jpg',{exact:true}).click();
 await expect(page.getByRole('group',{name:'已选素材操作'})).toContainText('已选 1 张');
 await uxSample(page,'public-negative-pool-selected');
 await page.getByRole('button',{name:'加入公共池'}).click();
 const transfer=page.getByRole('dialog',{name:'确认公共池操作'});
 await expect(transfer).toContainText('1 张有正式标注，共 3 个目标框');
 const submit=transfer.getByRole('button',{name:'确认',exact:true});
 await expect(submit).toBeDisabled();
 await page.setViewportSize({width:1440,height:900});
 await page.screenshot({path:'../test-results/vue-catalog/public-pool-gt-confirmation-1440x900.png',animations:'disabled'});
 await transfer.getByText('确认清理所列版本的当前正式标注',{exact:true}).click();
 await expect(transfer.getByRole('checkbox',{name:'确认清理所列版本的当前正式标注'})).toBeChecked();
 await submit.click();
 await expect(page.getByRole('button',{name:'查询待确认操作回执'})).toBeVisible();
 const recover=page.getByRole('button',{name:'查询待确认操作回执'});
 // The former project-only key has no authenticated owner.
 await page.evaluate(()=>sessionStorage.setItem('public-negative-pool:p','{}'));
 account='other-user';
 await page.reload();
 await expect(page.getByText('reflection.jpg',{exact:true})).toBeVisible();
 await expect(recover).toHaveCount(0);
 expect(receipts).toBe(0);
 account='tester';
 await page.reload();
 await expect(recover).toBeVisible();
 await page.getByRole('textbox',{name:'搜索素材'}).fill('delayed');
 const reading=page.waitForRequest(r=>new URL(r.url()).searchParams.get('query')==='delayed');
 await page.getByRole('button',{name:'查询',exact:true}).click();
 await reading;
 await page.locator('.session-tools .el-select__wrapper').click();
 await page.getByRole('option',{name:'第二项目'}).click();
 await expect(page).toHaveURL(/projects\/q\/materials\/negative-pool/);
 await expect(page.locator('.app-header')).toContainText('第二项目');
 await expect(page.getByText('second-project.jpg',{exact:true})).toBeVisible();
 releaseRead();
 await expect(page.getByText('reflection.jpg',{exact:true})).toHaveCount(0);
 await expect(page.getByRole('textbox',{name:'搜索素材'})).toHaveValue('');
 await expect(recover).toHaveCount(0);
 await page.locator('.session-tools .el-select__wrapper').click();
 await page.getByRole('option',{name:'隔离项目'}).click();
 await recover.click();
 await expect(page.getByRole('status')).toHaveText(/已入池，当前正式标注尚待清理/);
 await page.screenshot({path:'../test-results/vue-catalog/public-pool-gt-pending-1440x900.png',animations:'disabled'});
 await page.getByRole('button',{name:'按原请求继续处理'}).click();
 await expect(page.getByRole('alert')).toContainText('已保留待核请求');
 await expect(recover).toBeVisible();
 expect(writes).toBe(2);
 await recover.click();
 await expect(page.getByRole('status')).toHaveText('操作已核实');
 await expect(page.getByText('操作已生效，图库暂时无法刷新',{exact:true})).toBeVisible();
 await expect(recover).toHaveCount(0);
 await page.getByText('reflection.jpg',{exact:true}).click();
 await expect(page.getByRole('button',{name:'移出公共池'})).toBeDisabled();
 await page.setViewportSize({width:1440,height:900});
 await page.screenshot({path:'../test-results/vue-catalog/public-pool-verified-refresh-failed-1440x900.png',animations:'disabled'});
 failReadAfterReceipt=false;
 await page.getByRole('button',{name:'查询',exact:true}).click();
 await expect(page.getByRole('button',{name:'移出公共池'})).toBeEnabled();
 await expect(page.getByText('reflection.jpg',{exact:true})).toBeVisible();
 await uxSample(page,'public-negative-pool');
 await expect(page.getByText('reflection.jpg',{exact:true})).toBeVisible();
 expect(writes).toBe(2);
 expect(receipts).toBe(2);
 expect(readbacks).toBe(2);
});

test('public pool category filters are multi-select, separately applied and mutually exclusive with uncategorized', async ({page}) => {
 const pool='/api/v61/projects/p/negative-pool';
 const queries:{cats:string[];unc:boolean;search:string;page:number}[]=[];
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice(5)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',async route=>{
  const url=new URL(route.request().url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.592'}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path===pool+'/categories')return route.fulfill({json:{items:[
   {id:'cat-a',name:'分类 A',enabled:true,material_count:1},
   {id:'cat-b',name:'分类 B',enabled:true,material_count:1},
   {id:'cat-c',name:'分类 C',enabled:true,material_count:1},
  ]}});
  if(path===pool){
   const number=Number(url.searchParams.get('page')||1);
   const entry={cats:url.searchParams.getAll('category_id'),unc:url.searchParams.get('uncategorized')==='true',
    search:url.searchParams.get('query')||'',page:number};
   queries.push(entry);
   const items=[{id:`row-${number}`,filename:`row-${number}.jpg`,width:640,height:480,
    thumbnail_url:`/api/v61/projects/p/materials/row-${number}/content/thumbnail`,annotation_state:'confirmed_empty',
    negative_pool:{review_status:'confirmed_empty',categories:[]}}];
   return route.fulfill({json:{project_id:'p',items,total:5,page:number,page_size:48,total_pages:2,
    has_next:number===1,negative_pool_revision:'4',material_revision:5,annotation_revision:6}});
  }
  if(path.includes('/content'))return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>'});
  throw new Error('Unexpected request '+path);
 });
 await page.goto('/app/#/projects/p/materials/negative-pool');
 await expect(page.getByText('row-1.jpg',{exact:true})).toBeVisible();
 expect(queries).toHaveLength(1);
 const category=page.getByRole('combobox',{name:'分类筛选'});
 const pick=async name=>{
  await category.click();
  await category.fill(name);
  await page.getByRole('option').filter({hasText:name}).click();
 };
 await pick('分类 A');
 await category.fill('分类 B');
 await page.getByRole('option').filter({hasText:'分类 B'}).click();
 await page.keyboard.press('Escape');
 expect(queries).toHaveLength(1); // still the old applied query while the draft has two categories
 await page.getByRole('textbox',{name:'搜索素材'}).fill('ret');
 await page.getByRole('button',{name:'查询',exact:true}).click();
 await expect.poll(()=>queries.at(-1)).toEqual({cats:['cat-a','cat-b'],unc:false,search:'ret',page:1});
 const applied=page.locator('[aria-label="已应用筛选"]');
 await expect(applied).toContainText('分类 A');
 await expect(applied).toContainText('分类 B');
 await expect(applied).toContainText('搜索：ret');
 await page.getByRole('button',{name:'下一页',exact:true}).click();
 await expect(page.getByText('row-2.jpg',{exact:true})).toBeVisible();
 await page.getByRole('button',{name:'移除筛选 分类：分类 A'}).click();
 await expect.poll(()=>queries.at(-1)).toMatchObject({cats:['cat-b'],unc:false,page:1});
 await expect(applied).not.toContainText('分类 A');
 await page.getByRole('button',{name:'清空分类'}).click();
 await expect.poll(()=>queries.at(-1)).toMatchObject({cats:[],unc:false,page:1});
 await page.locator('label.el-checkbox').filter({hasText:'未分类'}).click();
 await page.getByRole('button',{name:'查询',exact:true}).click();
 await expect.poll(()=>queries.at(-1)).toMatchObject({cats:[],unc:true,search:'ret',page:1});
 await expect(applied).toContainText('分类：未分类');
 await pick('分类 A');
 await page.keyboard.press('Escape');
 await expect(page.getByRole('checkbox',{name:'未分类'})).not.toBeChecked();
 expect(queries.at(-1)).toMatchObject({cats:[],unc:true});
 await page.getByRole('button',{name:'查询',exact:true}).click();
 await expect.poll(()=>queries.at(-1)).toMatchObject({cats:['cat-a'],unc:false,search:'ret',page:1});
 await expect(applied).not.toContainText('未分类');
});

test('material library bulk prefill confirms only the current explicit ids and removes only processed ids after success', async ({page}) => {
 const pool='/api/v61/projects/p/negative-pool';
 const actorKey=JSON.stringify(['','tester']);
 const storageKey='materials.selection:'+JSON.stringify([actorKey,'p']);
 const summaries:any[]=[],preflights:any[]=[],writes:any[]=[],readbacks:any[]=[];
 const rows=['m1','m2'].map(id=>({id,filename:id+'.jpg',width:640,height:480,
  thumbnail_url:`/api/v61/projects/p/materials/${id}/content/thumbnail`,annotation_state:'annotated',box_count:1}));
 await page.addInitScript(([key,value])=>sessionStorage.setItem(key,value),[storageKey,JSON.stringify({ids:['m1','m2'],revision:7})]);
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice(5)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',async route=>{
  const request=route.request(),url=new URL(request.url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.592'}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path===pool+'/categories')return route.fulfill({json:{items:[{id:'c1',name:'分类 A',enabled:true}]}});
  if(path==='/api/v60/projects/p/annotation-selections/summary'){
   const body=request.postDataJSON();summaries.push(body);
   return route.fulfill({json:{count:body.image_ids.length,repository_revision:7,state_counts:{annotated:body.image_ids.length}}});
  }
  if(path==='/api/v61/projects/p/materials'){
   return route.fulfill({json:{ok:true,project_id:'p',items:rows,total:2,page:1,page_size:48,total_pages:1,
    has_next:false,repository_revision:7,material_revision:7,annotation_revision:1,negative_pool_revision:'4'}});
  }
  if(path===pool+'/members/preflight'){
   const body=request.postDataJSON();preflights.push(body);
   return route.fulfill({json:{count:0,items:[],annotation_versions:{}}});
  }
  if(path===pool+'/members'){
   const body=request.postDataJSON();writes.push(body);
   return route.fulfill({json:{project_id:'p',operation_id:body.operation_id,operation_kind:'negative_pool.members.v2',
    action:'add',affected:body.image_ids.length,negative_pool_revision:'1',gt_conversion_status:'completed'}});
  }
  if(path===pool+'/members/readback'){
   const body=request.postDataJSON();readbacks.push(body);
   return route.fulfill({json:{project_id:'p',negative_pool_revision:'1',
    items:body.image_ids.map((id:string)=>({image_id:id,is_member:true,category_ids:[]}))}});
  }
  if(path.includes('/content'))return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>'});
  throw new Error('Unexpected request '+path);
 });
 const back='/app/#/projects/p/materials?foo=bar';
 await page.goto(`/app/#/projects/p/materials/negative-pool?back=${encodeURIComponent(back)}`);
 await expect(page.getByText('选择入池素材',{exact:true})).toBeVisible();
 await expect(page.locator('.pool-selection-summary')).toContainText('素材库已选 2 张');
 await expect.poll(()=>summaries.length).toBe(1);
 expect(summaries[0]).toEqual({image_ids:['m1','m2'],excluded_image_ids:[]});
 expect(preflights).toEqual([]);expect(writes).toEqual([]);
 await page.getByRole('checkbox',{name:'m1.jpg',exact:true}).press('Space');
 await expect(page.locator('.pool-selection-summary')).toContainText('素材库已选 1 张');
 await page.getByRole('button',{name:'加入公共池',exact:true}).click();
 const confirm=page.getByRole('dialog',{name:'确认公共池操作'});
 await expect(confirm).toBeVisible();
 await expect.poll(()=>preflights.length).toBe(1);
 expect(preflights[0].image_ids).toEqual(['m2']);
 expect(writes).toEqual([]);
 await confirm.getByRole('button',{name:'确认',exact:true}).click();
 await expect(page.getByText('操作已核实',{exact:true})).toBeVisible();
 expect(writes).toHaveLength(1);expect(writes[0].image_ids).toEqual(['m2']);
 expect(writes[0].operation_kind).toBe('negative_pool.members.v2');
 expect(writes[0].algorithm_id).toBeUndefined();
 expect(readbacks).toHaveLength(1);expect(readbacks[0].image_ids).toEqual(['m2']);
 const remaining=await page.evaluate(key=>{const raw=sessionStorage.getItem(key);return raw?JSON.parse(raw):null},storageKey);
 expect(remaining).toEqual({ids:['m1'],revision:7});
 expect(await page.evaluate(()=>location.hash)).toContain('back=');
});

test('material library single prefill uses only that id and GT preflight blocks submission until explicit confirmation', async ({page}) => {
 const pool='/api/v61/projects/p/negative-pool';
 const actorKey=JSON.stringify(['','tester']);
 const storageKey='materials.selection:'+JSON.stringify([actorKey,'p']);
 const preflights:any[]=[],writes:any[]=[];let summaries=0;
 const rows=['single-1','other-2'].map(id=>({id,filename:id+'.jpg',width:640,height:480,
  thumbnail_url:`/api/v61/projects/p/materials/${id}/content/thumbnail`,annotation_state:'annotated',box_count:1}));
 await page.addInitScript(([key,value])=>sessionStorage.setItem(key,value),[storageKey,JSON.stringify({ids:['other-2'],revision:7})]);
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice(5)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',async route=>{
  const request=route.request(),url=new URL(request.url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.592'}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path===pool+'/categories')return route.fulfill({json:{items:[]}});
  if(path==='/api/v60/projects/p/annotation-selections/summary'){summaries++;return route.fulfill({json:{count:1,repository_revision:7}})}
  if(path==='/api/v61/projects/p/materials'){
   return route.fulfill({json:{ok:true,project_id:'p',items:rows,total:2,page:1,page_size:48,total_pages:1,
    has_next:false,repository_revision:7,material_revision:7,annotation_revision:1,negative_pool_revision:'4'}});
  }
  if(path===pool+'/members/preflight'){
   const body=request.postDataJSON();preflights.push(body);
   return route.fulfill({json:{count:1,items:[{image_id:'single-1',version:3,box_count:2}],annotation_versions:{'single-1':3}}});
  }
  if(path===pool+'/members'){
   const body=request.postDataJSON();writes.push(body);
   return route.fulfill({json:{project_id:'p',operation_id:body.operation_id,operation_kind:'negative_pool.members.v2',
    action:'add',affected:1,negative_pool_revision:'1',gt_conversion_status:'completed',cleared_annotations:2}});
  }
  if(path===pool+'/members/readback'){
   const body=request.postDataJSON();
   return route.fulfill({json:{project_id:'p',negative_pool_revision:'1',
    items:body.image_ids.map((id:string)=>({image_id:id,is_member:true,category_ids:[]}))}});
  }
  if(path.includes('/content'))return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>'});
  throw new Error('Unexpected request '+path);
 });
 const back='/app/#/projects/p/materials?foo=bar';
 await page.goto(`/app/#/projects/p/materials/negative-pool?material_id=single-1&back=${encodeURIComponent(back)}`);
 await expect(page.locator('.pool-selection-summary')).toContainText('素材库已选 1 张');
 await expect(page.getByRole('checkbox',{name:'single-1.jpg',exact:true})).toBeChecked();
 expect(summaries).toBe(0);expect(preflights).toEqual([]);expect(writes).toEqual([]);
 await page.getByRole('button',{name:'加入公共池',exact:true}).click();
 const confirm=page.getByRole('dialog',{name:'确认公共池操作'});
 await expect(confirm).toContainText('1 张有正式标注，共 2 个目标框');
 const submit=confirm.getByRole('button',{name:'确认',exact:true});
 await expect(submit).toBeDisabled();
 expect(preflights).toHaveLength(1);expect(preflights[0].image_ids).toEqual(['single-1']);
 expect(writes).toEqual([]);
 await confirm.getByText('确认清理所列版本的当前正式标注',{exact:true}).click();
 await expect(submit).toBeEnabled();
 await submit.click();
 await expect(page.getByText('操作已核实',{exact:true})).toBeVisible();
 expect(writes).toHaveLength(1);
 expect(writes[0]).toMatchObject({image_ids:['single-1'],clear_annotations:true,annotation_versions:{'single-1':3}});
 expect(await page.evaluate(()=>location.hash)).not.toContain('material_id=');
 expect(await page.evaluate(()=>location.hash)).toContain('back=');
 expect(await page.evaluate(key=>{const raw=sessionStorage.getItem(key);return raw?JSON.parse(raw):null},storageKey)).toEqual({ids:['other-2'],revision:7});
});
