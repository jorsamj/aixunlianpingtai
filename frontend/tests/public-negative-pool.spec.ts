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
 await expect(page.locator('.stale-note')).toHaveText('显示上次读取的素材，请重新查询。');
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

import { expect, test, type Page } from '@playwright/test';
import { resolve } from 'node:path';

test('filtered pool removal freezes the applied filter and keeps an excluded row', async ({page}) => {
 const pool='/api/v61/projects/p/negative-pool';
 const url=pool+'/members/filtered-removal';
 const chosen={plan_id:'a'.repeat(32),confirmation_credential:'b'.repeat(43),selection_digest:'c'.repeat(64)};
 let revision='8',writes=0,checks=0,remaining=['keep','remove'];
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice(5)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.615'}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path===pool+'/categories')return route.fulfill({json:{items:[]}});
  if(path===pool)return route.fulfill({json:{project_id:'p',items:remaining.map(id=>({id,filename:id+'.jpg',
   negative_pool:{review_status:'confirmed_empty',categories:[]}})),total:remaining.length,page:1,page_size:48,total_pages:1,
   has_next:false,negative_pool_revision:revision,material_revision:2,annotation_revision:3}});
  if(path===url+'/preview'){
   expect(route.request().postDataJSON()).toEqual({filters:{query:'仓库',category_ids:[],uncategorized:false,review_status:''},
    excluded_image_ids:['keep'],revisions:{material_revision:2,annotation_revision:3,negative_pool_revision:'8'}});
   revision='9';
   return route.fulfill({json:{project_id:'p',...chosen,negative_pool_revision:revision,selected_count:1,expires_at:new Date(Date.now()+600000).toISOString()}});
  }
  if(path===url+'/confirm'){
   expect(route.request().postDataJSON()).toEqual({...chosen,confirmed:true});
   writes++;remaining=['keep'];revision='10';return route.abort('failed');
  }
  if(path===url+'/status'){
   expect(route.request().postDataJSON()).toEqual(chosen);
   checks++;
   return route.fulfill({json:{project_id:'p',plan_id:chosen.plan_id,selection_digest:chosen.selection_digest,state:'COMPLETED',removed:1}});
  }
  if(path==='/api/v62/projects/p/material-batches/estimate'){
   const body=route.request().postDataJSON();
   const scope={filters:{query:'仓库',category_ids:[],uncategorized:false,review_status:''},excluded_image_ids:[],
    revisions:{material_revision:2,annotation_revision:3,negative_pool_revision:'10'}};
   expect(body).toEqual({operation:'DELETE_INDEX',selection_spec:{scope:'FILTERED',repository_revision:2},options:{negative_pool_scope:scope}});
   return route.fulfill({json:{supported:true,count:1,selection_spec:body.selection_spec,deletion_preview:{plan_id:'isolated-delete-plan',
    confirmation_credential:'fixture',selected_count:1,delete_count:1,selection_digest:`sha256:${chosen.selection_digest}:1`,
    gt_count:1,current_test_count:0,historical_reference_count:1,active_reference_count:0,
    negative_pool_scope:{...scope,selected_count:1,selection_digest:chosen.selection_digest}}}});
  }
  if(path.includes('/content'))return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>'});
  throw new Error('Unexpected request '+path);
 });
 await page.goto('/app/#/projects/p/materials/negative-pool');
 await expect(page.getByRole('button',{name:'按筛选移出公共池',exact:true})).toHaveCount(0);
 const search=page.getByRole('textbox',{name:'搜索素材'});
 await search.fill('仓库');await search.press('Enter');
 const open=page.getByRole('button',{name:'按筛选移出公共池',exact:true});
 await expect(open).toBeEnabled();
 await page.getByRole('checkbox',{name:'keep.jpg'}).press('Space');
 await open.click();
 const dialog=page.getByRole('dialog',{name:'按筛选移出公共池'});
 await dialog.getByRole('checkbox',{name:'从筛选范围中排除已勾选的 1 张'}).press('Space');
 await dialog.getByRole('button',{name:'预览范围'}).click();
 await expect(dialog.getByText('已冻结 1 张素材，本次只移出这批素材。')).toBeVisible();
 await dialog.getByRole('button',{name:'确认移出',exact:true}).click();
 const receipt=page.getByRole('button',{name:'核对筛选移出回执'});
 await expect(receipt).toBeEnabled();
 await page.reload();await receipt.click();
 await expect(page.getByText('已将 1 张素材移出公共池。')).toBeVisible();
 await expect(page.locator('.pool-grid').getByText('keep.jpg',{exact:true})).toBeVisible();
 await expect(page.getByRole('checkbox',{name:'remove.jpg'})).toHaveCount(0);
 expect(writes).toBe(1);expect(checks).toBe(1);
 await search.fill('仓库');await search.press('Enter');
 await page.getByRole('button',{name:'按筛选删除素材',exact:true}).click();
 await page.getByRole('button',{name:'生成删除预检',exact:true}).click();
 const deleteDialog=page.getByRole('dialog',{name:'删除素材',exact:true});
 await expect(deleteDialog.getByText('历史引用：1 张 · 活动引用：0 张')).toBeVisible();
 await expect(deleteDialog.getByRole('button',{name:'确认删除',exact:true})).toBeEnabled();
 await deleteDialog.getByRole('button',{name:'取消',exact:true}).click();
});

test('filtered pool restore previews formal versions and reads back a lost response', async ({page}) => {
 const pool='/api/v61/projects/p/negative-pool';
 const url=pool+'/annotations/filtered-restore';
 const identity={plan_id:'a'.repeat(32),confirmation_credential:'b'.repeat(43),selection_digest:'c'.repeat(64)};
 const source='d'.repeat(64);
 let revision='8',writes=0,reads=0;
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice(5)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.615'}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path===pool+'/categories')return route.fulfill({json:{items:[]}});
  if(path===pool)return route.fulfill({json:{project_id:'p',items:['keep','restore'].map(id=>({id,filename:id+'.jpg',
   negative_pool:{review_status:writes?'unannotated':'confirmed_empty',categories:[]}})),total:3,page:1,page_size:2,
   total_pages:2,has_next:true,negative_pool_revision:revision,material_revision:2,annotation_revision:writes?4:3}});
  if(path===url+'/preview'){
   expect(route.request().postDataJSON()).toEqual({filters:{query:'仓库',category_ids:[],uncategorized:false,review_status:''},
    excluded_image_ids:['keep'],revisions:{material_revision:2,annotation_revision:3,negative_pool_revision:'8'}});
   revision='9';
   return route.fulfill({json:{project_id:'p',...identity,negative_pool_revision:revision,selected_count:2,
    expires_at:new Date(Date.now()+600000).toISOString(),already_pending:1,items:[{image_id:'restore',version:4,box_count:1,
     annotation_state:'annotated',source_content_sha256:source,content_digest:'e'.repeat(64)}]}});
  }
  if(path===url+'/confirm'){
   expect(route.request().postDataJSON()).toEqual({...identity,confirmed:true});
   writes++;
   return route.abort('failed');
  }
  if(path===url+'/status'){
   expect(route.request().postDataJSON()).toEqual(identity);
   reads++;
   return route.fulfill({json:{project_id:'p',plan_id:identity.plan_id,selection_digest:identity.selection_digest,state:'READBACK',
    items:[{image_id:'restore',version:5,pending:true,source_content_sha256:source}]}});
  }
  if(path.includes('/content'))return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg"/>'});
  throw new Error('Unexpected request '+path);
 });
 await page.goto('/app/#/projects/p/materials/negative-pool');
 await expect(page.getByText('第 1 页 · 共 3 张')).toBeVisible();
 const search=page.getByRole('textbox',{name:'搜索素材'});
 await search.fill('仓库');await search.press('Enter');
 const open=page.getByRole('button',{name:'按筛选恢复待标注',exact:true});
 await expect(open).toBeEnabled();
 await page.getByRole('checkbox',{name:'keep.jpg'}).press('Space');
 await open.click();
 const dialog=page.getByRole('dialog',{name:'按筛选恢复待标注'});
 await dialog.getByRole('checkbox',{name:'从筛选范围中排除已勾选的 1 张'}).press('Space');
 await dialog.getByRole('button',{name:'预览范围'}).click();
 await expect(dialog.getByText('1 张将恢复为待标注，1 张已经是待标注。')).toBeVisible();
 const confirm=dialog.getByRole('button',{name:'确认恢复',exact:true});
 await expect(confirm).toBeDisabled();
 await dialog.getByRole('checkbox',{name:'确认恢复所列正式标注版本'}).press('Space');
 await confirm.click();
 const readback=page.getByRole('button',{name:'核对筛选恢复结果'});
 await expect(readback).toBeEnabled();
 await page.reload();
 await readback.click();
 await expect(page.getByText('已核对 1 张当前为待标注。')).toBeVisible();
 await expect(page.locator('.pool-grid').getByText('restore.jpg',{exact:true})).toBeVisible();
 expect(writes).toBe(1);
 expect(reads).toBe(1);
});

test('public pool restores a confirmed batch and reconciles a lost response without resubmitting', async ({page}) => {
 const pool='/api/v61/projects/p/negative-pool';
 const restore=pool+'/annotations/restore-pending';
 const items=['m1','m2'].map((image_id,index)=>({image_id,version:3+index,box_count:index,annotation_state:index?'annotated':'confirmed_empty',
  content_digest:`version-${index}`,source_content_sha256:`source-${index}`}));
 let writes=0,applied=false;
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice(5)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.615'}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path===pool+'/categories')return route.fulfill({json:{items:[]}});
  if(path===pool)return route.fulfill({json:{project_id:'p',items:items.map(item=>({id:item.image_id,filename:item.image_id+'.jpg',
   negative_pool:{review_status:applied?'unannotated':item.annotation_state,categories:[]}})),total:2,page:1,page_size:48,total_pages:1,
   has_next:false,negative_pool_revision:'8',material_revision:applied?2:1,annotation_revision:applied?2:1}});
  if(path===restore+'/preflight'){
   expect(route.request().postDataJSON()).toEqual({image_ids:['m1','m2'],expected_revision:'8'});
   return route.fulfill({json:{items,already_pending:0,negative_pool_revision:'8'}});
  }
  if(path===restore){
   expect(route.request().postDataJSON()).toEqual({image_ids:['m1','m2'],expected_revision:'8',items,confirmed:true,operation_id:expect.stringMatching(/^[a-f0-9]{32}$/)});
   writes++;applied=true;return route.abort('failed');
  }
  if(path===restore+'/status'){
   expect(route.request().postDataJSON()).toEqual({image_ids:['m1','m2']});
   return route.fulfill({json:{items:items.map(item=>({...item,version:item.version+1,pending:applied}))}});
  }
  if(path.includes('/content'))return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>'});
  throw new Error('Unexpected request '+path);
 });
 await page.goto('/app/#/projects/p/materials/negative-pool');
 for(const material of ['m1.jpg','m2.jpg'])await page.getByRole('checkbox',{name:material}).press('Space');
 await page.getByRole('button',{name:'批量恢复待标注',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'批量恢复待标注'});
 await expect(dialog.getByText('2 张将恢复为待标注，0 张已经是待标注。')).toBeVisible();
 await expect(dialog.getByRole('button',{name:'确认恢复',exact:true})).toBeDisabled();
 await dialog.getByRole('checkbox',{name:'确认恢复所列正式标注版本'}).press('Space');
 await dialog.getByRole('button',{name:'确认恢复',exact:true}).click();
 const check=page.getByRole('button',{name:'核对批量恢复结果'});
 await expect(check).toBeEnabled();
 await page.reload();
 await check.click();
 await expect(page.getByText('已核对 2 张当前为待标注。')).toBeVisible();
 await expect(page.locator('.pool-grid').getByText('未标注',{exact:true})).toHaveCount(2);
 await expect(check).toHaveCount(0);
 expect(writes).toBe(1);
});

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
 await expect(page.getByRole('status').filter({hasText:'操作已核实'})).toHaveText('操作已核实');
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

test('explicit pool transfer snapshot confirms only its current ids and removes only processed ids after success', async ({page}) => {
 const pool='/api/v61/projects/p/negative-pool';
 const actorKey=JSON.stringify(['','tester']);
 const storageKey='materials.selection:'+JSON.stringify([actorKey,'p']);
 const transferKey=storageKey+':pool-transfer',transferId='a'.repeat(32);
 const transfer={id:transferId,actor:actorKey,project:'p',ids:['m1','m2'],revision:7};
 const summaries:any[]=[],preflights:any[]=[],writes:any[]=[],readbacks:any[]=[];
 const rows=['m1','m2'].map(id=>({id,filename:id+'.jpg',width:640,height:480,
  thumbnail_url:`/api/v61/projects/p/materials/${id}/content/thumbnail`,annotation_state:'annotated',box_count:1}));
 await page.addInitScript(([key,value])=>sessionStorage.setItem(key,value),[storageKey,JSON.stringify({ids:['m1','m2'],revision:7})]);
 await page.addInitScript(([key,value])=>sessionStorage.setItem(key,value),[transferKey,JSON.stringify(transfer)]);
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
 await page.goto(`/app/#/projects/p/materials/negative-pool?pool_transfer=${transferId}&back=${encodeURIComponent(back)}`);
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
 expect(await page.evaluate(key=>sessionStorage.getItem(key),transferKey)).toBeNull();
 expect(await page.evaluate(()=>location.hash)).not.toContain('pool_transfer=');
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

async function simplePoolFixture(page:Page, options:{project?:string;account?:string;revision?:number;summaryRevision?:number}={}) {
 const project=options.project||'p',account=options.account||'tester';
 const revision=options.revision??7,summaryRevision=options.summaryRevision??revision;
 const pool=`/api/v61/projects/${project}/negative-pool`;
 const rows=['m1','m2'].map(id=>({id,filename:id+'.jpg',width:32,height:32,annotation_state:'annotated',box_count:1,
  thumbnail_url:`/api/v61/projects/${project}/materials/${id}/content/thumbnail`,negative_pool:{review_status:'annotated',categories:[]}}));
 const calls={summaries:0,preflights:0,writes:0,readbacks:0};
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice(5)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',async route=>{
  const request=route.request(),url=new URL(request.url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:account}}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.592'}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'},{id:'q',name:'第二项目'}]});
  if(path===pool+'/categories')return route.fulfill({json:{items:[]}});
  if(path===pool&&request.method()==='GET')return route.fulfill({json:{project_id:project,items:rows,total:rows.length,page:1,page_size:48,
   total_pages:1,has_next:false,negative_pool_revision:'4',material_revision:revision,annotation_revision:1}});
  if(path===`/api/v61/projects/${project}/materials`)return route.fulfill({json:{ok:true,project_id:project,items:rows,total:rows.length,
   page:1,page_size:48,total_pages:1,has_next:false,repository_revision:revision,material_revision:revision,annotation_revision:1,negative_pool_revision:'4'}});
  if(path===`/api/v60/projects/${project}/annotation-selections/summary`){
   calls.summaries++;const body=request.postDataJSON();
   return route.fulfill({json:{count:body.image_ids.length,repository_revision:summaryRevision,state_counts:{annotated:body.image_ids.length}}});
  }
  if(path===pool+'/members/preflight'){calls.preflights++;return route.fulfill({json:{count:0,items:[],annotation_versions:{}}})}
  if(path===pool+'/members'){calls.writes++;return route.fulfill({status:503,json:{detail:'本回归不应到达提交'}})}
  if(path===pool+'/members/readback'){calls.readbacks++;return route.fulfill({status:503,json:{detail:'本回归不应到达读回'}})}
  if(path.endsWith('/annotation-counts'))return route.fulfill({json:{total:rows.length,annotated:rows.length,unannotated:0,confirmed_empty:0,unknown:0}});
  if(path.endsWith('/labels'))return route.fulfill({json:{items:[{code:'fire',class_id:1}]}});
  if(path==='/api/v61/storage-sources')return route.fulfill({json:{items:[{id:'default_local',name:'本地存储',type:'local',enabled:true,is_default:true}]}});
  if(path==='/api/projects/p/datasets')return route.fulfill({json:{ok:true,project_id:'p',items:[{id:'default',name:'默认数据集'}]}});
  if(path.includes('/content'))return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"/>'});
  throw new Error('Unexpected request '+path);
 });
 return calls;
}

const poolTransferTestActor=JSON.stringify(['','tester']);
function poolTransferTestKey(actor:unknown,project:string){return 'materials.selection:'+JSON.stringify([actor,project])+':pool-transfer'}
function poolTransferTestMaterialKey(actor:unknown,project:string){return 'materials.selection:'+JSON.stringify([actor,project])}
function poolTransferTestSnapshot(actor:unknown,project:string,id:string,ids=['m1','m2'],revision=7){
 return {id,actor,project,ids,revision};
}

test('material library switches between the positive and negative sample tabs',async({page})=>{
 await simplePoolFixture(page);
 await page.goto('/app/#/projects/p/materials?annotation_state=unannotated');
 const tabs=page.getByRole('navigation',{name:'素材库样本分类'});
 const positive=tabs.getByRole('link',{name:'正样本',exact:true});
 const negative=tabs.getByRole('link',{name:'负样本',exact:true});
 await expect(page.getByRole('heading',{name:'素材库',exact:true}).first()).toBeVisible();
 const positiveRequest=page.waitForRequest(request=>{
  const url=new URL(request.url());
  return url.pathname==='/api/v61/projects/p/materials'&&url.searchParams.get('sample_kind')==='positive';
 });
 await positive.click();
 expect(new URL((await positiveRequest).url()).searchParams.get('annotation_state')).toBeNull();
 await expect(positive).toHaveAttribute('aria-current','page');
 await expect(page.getByRole('button',{name:'上传素材',exact:true})).toBeVisible();
 await negative.click();
 await expect(page).toHaveURL(/materials\/negative-pool/);
 await expect(negative).toHaveAttribute('aria-current','page');
 await expect(page.getByRole('heading',{name:'素材库',exact:true}).first()).toBeVisible();
 await expect(page.getByRole('button',{name:'管理分类',exact:true})).toBeVisible();
 await expect(page.getByRole('group',{name:'已选素材操作',exact:true})).toHaveCount(0);
 await uxSample(page,'material-library-negative-tab');
 await page.getByRole('link',{name:'全部已确认负样本'}).click();
 await expect(page).toHaveURL(/sample_kind=negative/);
 await expect(page.getByRole('region',{name:'素材库',exact:true})).toBeVisible();
 await expect(negative).toHaveAttribute('aria-current','page');
 await positive.click();
 await expect(page).toHaveURL(/sample_kind=positive/);
 await expect(positive).toHaveAttribute('aria-current','page');
 await expect(page.getByRole('tab',{name:'正样本',exact:true})).toHaveCount(0);
 await expect(page.locator('.material-scope-bar')).toContainText('当前范围：正样本');
 await expect(page.getByRole('tab',{name:'全部',exact:true})).toBeVisible();
 await page.setViewportSize({width:390,height:844});
 await expect(positive).toBeInViewport({ratio:1});
 await expect(negative).toBeInViewport({ratio:1});
});

test('ordinary public pool menu and deep-link entries with back ignore old library checkboxes',async({page})=>{
 const materialKey=poolTransferTestMaterialKey(poolTransferTestActor,'p');
 const transferKey=poolTransferTestKey(poolTransferTestActor,'p'),transferId='f'.repeat(32);
 await page.addInitScript(([material,stored])=>{
  sessionStorage.setItem(material[0],material[1]);sessionStorage.setItem(stored[0],stored[1]);
 },[[materialKey,JSON.stringify({ids:['m1','m2'],revision:7})],[transferKey,JSON.stringify(poolTransferTestSnapshot(poolTransferTestActor,'p',transferId))]]);
 const calls=await simplePoolFixture(page);
 for(const query of ['',`?back=${encodeURIComponent('/app/#/projects/p/materials?old=1')}`,
   `?back=${encodeURIComponent('/app/#/projects/p/materials')}&returnTo=${encodeURIComponent('/app/#/projects/p/materials')}`]){
  await page.goto('about:blank');
  await page.goto('/app/#/projects/p/materials/negative-pool'+query);
  await expect(page.getByRole('button',{name:'添加素材',exact:true})).toBeVisible();
  await expect(page.getByRole('group',{name:'已选素材操作',exact:true})).toHaveCount(0);
  await expect(page.getByText('选择入池素材',{exact:true})).toHaveCount(0);
  await expect(page.locator('.pool-selection-summary')).toHaveCount(0);
  expect(calls.summaries).toBe(0);expect(calls.preflights).toBe(0);expect(calls.writes).toBe(0);
 }
 expect(await page.evaluate(key=>JSON.parse(sessionStorage.getItem(key)||'null'),materialKey)).toEqual({ids:['m1','m2'],revision:7});
});

test('invalid or superseded pool transfer snapshots are rejected without falling back to library checkboxes',async({page})=>{
 const materialKey=poolTransferTestMaterialKey(poolTransferTestActor,'p');
 const transferKey=poolTransferTestKey(poolTransferTestActor,'p');
 const currentId='b'.repeat(32),oldId='a'.repeat(32);
 await page.addInitScript(([material,stored])=>{
  sessionStorage.setItem(material[0],material[1]);sessionStorage.setItem(stored[0],stored[1]);
 },[[materialKey,JSON.stringify({ids:['m1','m2'],revision:7})],[transferKey,JSON.stringify(poolTransferTestSnapshot(poolTransferTestActor,'p',currentId))]]);
 const calls=await simplePoolFixture(page);
 await page.goto(`/app/#/projects/p/materials/negative-pool?pool_transfer=${oldId}&back=${encodeURIComponent('/app/#/projects/p/materials')}`);
 await expect(page.getByText(/原批量转入快照不存在、无效或已被另一次选择取代/)).toBeVisible();
 await expect(page.getByRole('button',{name:'添加素材',exact:true})).toBeVisible();
 await expect(page.getByRole('group',{name:'已选素材操作',exact:true})).toHaveCount(0);
 expect(calls.summaries).toBe(0);expect(calls.writes).toBe(0);
 expect(await page.evaluate(key=>JSON.parse(sessionStorage.getItem(key)||'null'),materialKey)).toEqual({ids:['m1','m2'],revision:7});
});

test('pool transfer snapshot rejects same actor cross-project and cross-account use',async({browser})=>{
 for(const mismatch of ['project','account'] as const){
  const context=await browser.newContext();const page=await context.newPage();
  const materialKey=poolTransferTestMaterialKey(poolTransferTestActor,'p');
  const transferKey=poolTransferTestKey(poolTransferTestActor,'p');
  const id='c'.repeat(32);
  await page.addInitScript(([material,stored])=>{
   sessionStorage.setItem(material[0],material[1]);sessionStorage.setItem(stored[0],stored[1]);
  },[[materialKey,JSON.stringify({ids:['m1','m2'],revision:7})],[transferKey,JSON.stringify(poolTransferTestSnapshot(poolTransferTestActor,'p',id))]]);
  const targetProject=mismatch==='project'?'q':'p',targetAccount=mismatch==='account'?'other':'tester';
  const calls=await simplePoolFixture(page,{project:targetProject,account:targetAccount});
  await page.goto(`/app/#/projects/${targetProject}/materials/negative-pool?pool_transfer=${id}`);
  await expect(page.getByText(/原批量转入快照不存在、无效或已被另一次选择取代|原批量转入快照无法确认当前账号和范围/)).toBeVisible();
  await expect(page.getByRole('group',{name:'已选素材操作',exact:true})).toHaveCount(0);
  expect(calls.summaries).toBe(0);expect(calls.writes).toBe(0);
  expect(await page.evaluate(key=>JSON.parse(sessionStorage.getItem(key)||'null'),materialKey)).toEqual({ids:['m1','m2'],revision:7});
  await context.close();
 }
});

test('valid pool transfer with changed server revision is retained but cannot submit',async({page})=>{
 const materialKey=poolTransferTestMaterialKey(poolTransferTestActor,'p');
 const transferKey=poolTransferTestKey(poolTransferTestActor,'p');
 const id='d'.repeat(32);
 await page.addInitScript(([material,stored])=>{
  sessionStorage.setItem(material[0],material[1]);sessionStorage.setItem(stored[0],stored[1]);
 },[[materialKey,JSON.stringify({ids:['m1','m2'],revision:7})],[transferKey,JSON.stringify(poolTransferTestSnapshot(poolTransferTestActor,'p',id))]]);
 const calls=await simplePoolFixture(page,{summaryRevision:8});
 await page.goto(`/app/#/projects/p/materials/negative-pool?pool_transfer=${id}&back=${encodeURIComponent('/app/#/projects/p/materials')}`);
 await expect(page.getByText('选择入池素材',{exact:true})).toBeVisible();
 await expect(page.locator('.pool-selection-summary')).toContainText('素材库已选 2 张');
 await expect(page.getByText(/素材库目录修订已变化.*原批量转入范围仍保留.*不能提交入池/)).toBeVisible();
 await expect(page.getByRole('button',{name:'加入公共池',exact:true})).toBeDisabled();
 await expect.poll(()=>calls.summaries).toBe(1);
 expect(calls.preflights).toBe(0);expect(calls.writes).toBe(0);
 expect(await page.evaluate(key=>JSON.parse(sessionStorage.getItem(key)||'null'),materialKey)).toEqual({ids:['m1','m2'],revision:7});
 expect(await page.evaluate(key=>JSON.parse(sessionStorage.getItem(key)||'null'),transferKey)).toEqual(poolTransferTestSnapshot(poolTransferTestActor,'p',id));
});

test('single material and pool transfer parameters together are ambiguous and never transfer',async({page})=>{
 const materialKey=poolTransferTestMaterialKey(poolTransferTestActor,'p');
 const transferKey=poolTransferTestKey(poolTransferTestActor,'p');
 const id='e'.repeat(32);
 await page.addInitScript(([material,stored])=>{
  sessionStorage.setItem(material[0],material[1]);sessionStorage.setItem(stored[0],stored[1]);
 },[[materialKey,JSON.stringify({ids:['m1','m2'],revision:7})],[transferKey,JSON.stringify(poolTransferTestSnapshot(poolTransferTestActor,'p',id))]]);
 const calls=await simplePoolFixture(page);
 await page.goto(`/app/#/projects/p/materials/negative-pool?material_id=m1&pool_transfer=${id}`);
 await expect(page.getByText('单张素材与批量转入参数不能同时使用，请返回素材库重新选择。')).toBeVisible();
 await expect(page.getByRole('group',{name:'已选素材操作',exact:true})).toHaveCount(0);
 expect(calls.summaries).toBe(0);expect(calls.writes).toBe(0);
 expect(await page.evaluate(key=>JSON.parse(sessionStorage.getItem(key)||'null'),materialKey)).toEqual({ids:['m1','m2'],revision:7});
});

test('materials explicit bulk pool action saves a scoped transfer id and a changed selection supersedes the old route',async({page})=>{
 const materialKey=poolTransferTestMaterialKey(poolTransferTestActor,'p');
 const transferKey=poolTransferTestKey(poolTransferTestActor,'p');
 const calls=await simplePoolFixture(page);
 await page.goto('/app/#/projects/p/materials');
 await expect(page.getByRole('region',{name:'素材库',exact:true})).toBeVisible();
 await page.getByRole('button',{name:'选择本页',exact:true}).click();
 await expect(page.getByRole('region',{name:'已选素材操作',exact:true})).toContainText('已选 2 张');
 await page.getByRole('group',{name:'批量操作',exact:true}).getByRole('button',{name:'更多操作',exact:true}).click();
 await page.getByRole('menuitem',{name:'加入负样本池',exact:true}).click();
 await page.waitForURL(/materials\/negative-pool\?pool_transfer=/);
 const snapshot=await page.evaluate(key=>JSON.parse(sessionStorage.getItem(key)||'null'),transferKey);
 expect(snapshot).toMatchObject({actor:poolTransferTestActor,project:'p',ids:['m1','m2'],revision:7});
 expect(snapshot?.id).toMatch(/^[a-f0-9]{32}$/);
 const oldRoute=page.url();
 expect(new URL(oldRoute).hash).toContain('pool_transfer='+snapshot.id);
 expect(new URL(oldRoute).hash).not.toContain('material_id=');
 expect(await page.evaluate(key=>JSON.parse(sessionStorage.getItem(key)||'null'),materialKey)).toEqual({ids:['m1','m2'],revision:7});
 await expect(page.getByText('选择入池素材',{exact:true})).toBeVisible();
 await expect(page.locator('.pool-selection-summary')).toContainText('素材库已选 2 张');
 await expect.poll(()=>calls.summaries).toBe(2);
 await page.goBack();
 await expect(page.getByRole('region',{name:'素材库',exact:true})).toBeVisible();
 await expect(page.getByRole('region',{name:'已选素材操作',exact:true})).toContainText('已选 2 张');
 await page.locator('.material-card').filter({hasText:'m1.jpg'}).locator('.material-card-check .el-checkbox__inner').click();
 await expect(page.getByRole('region',{name:'已选素材操作',exact:true})).toContainText('已选 1 张');
 await expect.poll(()=>page.evaluate(key=>sessionStorage.getItem(key),transferKey)).toBeNull();
 expect(await page.evaluate(key=>JSON.parse(sessionStorage.getItem(key)||'null'),materialKey)).toEqual({ids:['m2'],revision:7});
 await page.goto(oldRoute);
 await expect(page.getByText(/原批量转入快照不存在、无效或已被另一次选择取代/)).toBeVisible();
 await expect(page.getByRole('group',{name:'已选素材操作',exact:true})).toHaveCount(0);
});

test('materials bulk pool action stays on the library and keeps the selection when the transfer snapshot cannot be stored',async({page})=>{
 const materialKey=poolTransferTestMaterialKey(poolTransferTestActor,'p');
 const transferKey=poolTransferTestKey(poolTransferTestActor,'p');
 await simplePoolFixture(page);
 await page.goto('/app/#/projects/p/materials');
 await page.getByRole('button',{name:'选择本页',exact:true}).click();
 await expect(page.getByRole('region',{name:'已选素材操作',exact:true})).toContainText('已选 2 张');
 await expect.poll(()=>page.evaluate(key=>JSON.parse(sessionStorage.getItem(key)||'null'),materialKey)).toEqual({ids:['m1','m2'],revision:7});
 await page.evaluate(key=>{
  const original=Storage.prototype.setItem;
  Storage.prototype.setItem=function(storageKey:string,value:string){
   if(storageKey===key){Storage.prototype.setItem=original;throw new DOMException('Storage unavailable','QuotaExceededError')}
   return original.call(this,storageKey,value);
  };
 },transferKey);
 await page.getByRole('group',{name:'批量操作',exact:true}).getByRole('button',{name:'更多操作',exact:true}).click();
 await page.getByRole('menuitem',{name:'加入负样本池',exact:true}).click();
 await expect(page.getByRole('alert').filter({hasText:'浏览器无法保存本次转入范围，当前选择已保留，请重试。'})).toBeVisible();
 await expect(page).toHaveURL(/\/app\/#\/projects\/p\/materials(?:$|\?)/);
 await expect(page.getByRole('region',{name:'已选素材操作',exact:true})).toContainText('已选 2 张');
 expect(await page.evaluate(key=>sessionStorage.getItem(key),transferKey)).toBeNull();
 expect(await page.evaluate(key=>JSON.parse(sessionStorage.getItem(key)||'null'),materialKey)).toEqual({ids:['m1','m2'],revision:7});
});
