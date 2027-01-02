import {expect,test,type Page} from '@playwright/test';
import {resolve} from 'node:path';

const svg='<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"><rect width="64" height="64" fill="#e4e4e7"/></svg>';
async function assets(page:Page){
 await page.route('**/app/**',route=>{
  const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
 });
}
const materialRow=(id='all-1')=>({id,filename:id+'.png',width:64,height:64,annotation_state:'annotated',box_count:1,labels:['smoke'],
 content_url:`/api/v61/projects/p/materials/${id}/content`,thumbnail_url:`/api/v61/projects/p/materials/${id}/content/thumbnail`,annotation_preview:[{label:'smoke',x1:2,y1:2,x2:16,y2:16}]});
async function commonApi(page:Page,handler:(route:any,url:URL,method:string)=>Promise<boolean>){
 await page.route('**/api/**',async route=>{
  const req=route.request(),url=new URL(req.url()),path=url.pathname,method=req.method();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.615'}});
  if(path==='/api/v12/projects/p/labels')return route.fulfill({json:{items:[{code:'smoke',display_name:'烟雾',class_id:0}]}});
  if(path==='/api/projects/p/datasets')return route.fulfill({json:{ok:true,project_id:'p',items:[]}});
  if(path==='/api/v61/storage-sources')return route.fulfill({json:{items:[]}});
  if(path.includes('/content'))return route.fulfill({contentType:'image/svg+xml',body:svg});
  if(path==='/api/v61/projects/p/materials/annotation-counts')return route.fulfill({json:{total:1,annotated:1,unannotated:0,confirmed_empty:0,unknown:0}});
  if(await handler(route,url,method))return;
  if(path==='/api/v61/projects/p/materials')return route.fulfill({json:{ok:true,project_id:'p',page:1,page_size:48,total_pages:1,has_next:false,repository_revision:7,items:[]}});
  if(path==='/api/v61/projects/p/negative-pool')return route.fulfill({json:{project_id:'p',page:1,page_size:48,total:0,total_pages:1,has_next:false,items:[],negative_pool_revision:'3',material_revision:1,annotation_revision:2}});
  if(path==='/api/v61/projects/p/negative-pool/categories')return route.fulfill({json:{items:[],category_revision:'2',category_operations_supported:true}});
  return route.fulfill({status:404,json:{detail:'unexpected '+method+' '+path}});
 });
}

test('category manual refresh always performs an authoritative GET and preserves a lost-response pending write',async({page})=>{
 await assets(page);
 let categories=[{id:'c1',name:'场景 099',enabled:true,material_count:1}],revision='1',gets=0,patches=0;
 await commonApi(page,async(route,url,method)=>{
  const path=url.pathname;
  if(path==='/api/v61/projects/p/negative-pool/categories'&&method==='GET'){
   gets++;
   await route.fulfill({json:{items:categories,category_revision:revision,category_operations_supported:true}});return true;
  }
  if(path==='/api/v61/projects/p/negative-pool/categories/c1'&&method==='PATCH'){
   patches++;
   categories=[{...categories[0],enabled:false,material_count:1}];revision='2';
   await route.abort('failed');
   return true;
  }
  return false;
 });
 await page.goto('/app/#/projects/p/materials/negative-pool');
 await expect(page.getByRole('heading',{name:'项目公共负样本池',exact:true})).toBeVisible();
 await expect.poll(()=>gets).toBe(1);
 // Ordinary browsing between views reuses the valid category snapshot.
 await page.getByRole('navigation',{name:'素材库样本分类'}).getByRole('link',{name:'正样本',exact:true}).click();
 await expect(page.getByRole('heading',{name:'素材库',exact:true}).first()).toBeVisible();
 await page.goBack();
 await expect(page.getByRole('heading',{name:'项目公共负样本池',exact:true})).toBeVisible();
 expect(gets).toBe(1);
 await page.getByRole('button',{name:'管理分类',exact:true}).click();
 const manager=page.getByRole('dialog',{name:'负样本分类管理',exact:true});
 await expect(manager).toBeVisible();
 await manager.getByRole('button',{name:'刷新',exact:true}).click();
 await expect.poll(()=>gets).toBe(2);
 const row=manager.getByRole('row').filter({hasText:'场景 099'});
 await expect(row.getByRole('button',{name:'停用',exact:true})).toBeVisible();
 await row.getByRole('button',{name:'停用',exact:true}).click();
 await page.getByRole('button',{name:'确认停用',exact:true}).click();
 await expect(manager.getByText(/待核验写入/)).toBeVisible();
 expect(patches).toBe(1);
 // PATCH committed server-side while the browser lost the response; refresh must be real GET.
 await manager.getByRole('button',{name:'刷新',exact:true}).click();
 await expect.poll(()=>gets).toBe(3);
 await expect(row.getByRole('button',{name:'启用',exact:true})).toBeVisible();
 await expect(manager.getByRole('button',{name:'新增分类',exact:true})).toBeDisabled();
 await expect(manager.getByText(/待核验写入/)).toBeVisible();
});

test('a 403 material list clears visible data and cache while a temporary 500 retains the last trusted snapshot and a write 403 does not revoke reads',async({page})=>{
 await assets(page);
 let mode:'ok'|'500'|'403'='ok',listReads=0,renameReads=0;
 await commonApi(page,async(route,url,method)=>{
  const path=url.pathname;
  if(path==='/api/v61/projects/p/materials'&&method==='GET'){
   listReads++;
   if(mode==='500'){await route.fulfill({status:500,json:{detail:'隔离临时读取失败'}});return true}
   if(mode==='403'){await route.fulfill({status:403,json:{detail:'DENIED'}});return true}
   await route.fulfill({json:{ok:true,project_id:'p',page:1,page_size:48,total_pages:1,has_next:false,repository_revision:7,items:[materialRow()]}});return true;
  }
  if(path==='/api/v47/projects/p/images/all-1'&&method==='PUT'){
   renameReads++;
   await route.fulfill({status:403,json:{detail:'WRITE_DENIED'}});return true;
  }
  return false;
 });
 await page.goto('/app/#/projects/p/materials?sample_kind=positive');
 await expect(page.getByText('all-1.png',{exact:true})).toBeVisible();
 expect(listReads).toBe(1);
 // Temporary 500 keeps the last accessible snapshot with an explicit error.
 mode='500';
 await page.getByRole('button',{name:'更多操作',exact:true}).click();
 await page.getByRole('menuitem',{name:'刷新素材',exact:true}).click();
 await expect(page.getByRole('alert').filter({hasText:'隔离临时读取失败'})).toBeVisible();
 await expect(page.getByText('all-1.png',{exact:true})).toBeVisible();
 expect(listReads).toBe(2);
 // 403 clears the protected list and selection.
 mode='403';
 await page.getByRole('button',{name:'更多操作',exact:true}).click();
 await page.getByRole('menuitem',{name:'刷新素材',exact:true}).click();
 await expect(page.getByRole('alert').filter({hasText:'DENIED'})).toBeVisible();
 await expect(page.locator('.material-card')).toHaveCount(0);
 await expect(page.getByText('all-1.png',{exact:true})).toHaveCount(0);
 expect(listReads).toBe(3);
 // Returning to the view must perform another authoritative read rather than reuse old rows.
 const nav=page.getByRole('navigation',{name:'素材库样本分类'});
 await nav.getByRole('link',{name:'负样本',exact:true}).click();
 await expect(page).toHaveURL(/materials\/negative-pool/);
 await nav.getByRole('link',{name:'正样本',exact:true}).click();
 await expect(page).toHaveURL(/sample_kind=positive/);
 await expect.poll(()=>listReads).toBe(4);
 await expect(page.locator('.material-card')).toHaveCount(0);
 // Permission restored: explicit refresh reads authoritative data.
 mode='ok';
 await page.getByRole('button',{name:'更多操作',exact:true}).click();
 await page.getByRole('menuitem',{name:'刷新素材',exact:true}).click();
 await expect(page.getByText('all-1.png',{exact:true})).toBeVisible();
 expect(listReads).toBe(5);
 // A single write 403 is rejected without clearing the readable list or logging out.
 const card=page.locator('.material-card').first();
 await card.hover();
 await page.getByRole('button',{name:'更多操作 all-1.png',exact:true}).click();
 await page.getByRole('menuitem',{name:'改名',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'修改素材名称',exact:true});
 await dialog.locator('input').fill('renamed.png');
 await dialog.locator('button[type=submit]').click();
 await expect(dialog.getByRole('alert').filter({hasText:'WRITE_DENIED'})).toBeVisible();
 expect(renameReads).toBe(1);
 await dialog.getByRole('button',{name:'取消',exact:true}).click();
 await expect(page.getByText('all-1.png',{exact:true})).toBeVisible();
 expect(page.url()).toContain('/materials');
 expect(listReads).toBe(5);
});

test('public pool authoritative query updates the browser snapshot and cached revisit keeps the latest revision',async({page})=>{
 await assets(page);
 let poolReads=0,expectedRevision='',memberWrites=0;
 const row=(id:string)=>({id,filename:id+'.png',width:64,height:64,thumbnail_url:`/api/v61/projects/p/materials/${id}/content/thumbnail`,
  annotation_state:'confirmed_empty',negative_pool:{review_status:'confirmed_empty',categories:[]}});
 await commonApi(page,async(route,url,method)=>{
  const path=url.pathname;
  if(path==='/api/v61/projects/p/negative-pool'&&method==='GET'){
   poolReads++;
   const latest=poolReads>1;
   await route.fulfill({json:{project_id:'p',page:1,page_size:48,total:1,total_pages:1,has_next:false,
    items:[row(latest?'r2':'r1')],negative_pool_revision:latest?'4':'3',material_revision:1,annotation_revision:2}});
   return true;
  }
  if(path==='/api/v61/projects/p/negative-pool/members'&&method==='POST'){
   memberWrites++;expectedRevision=String(route.request().postDataJSON().expected_revision);
   await route.fulfill({status:409,json:{detail:'公共池修订已变化，请重新查询'}});return true;
  }
  return false;
 });
 await page.goto('/app/#/projects/p/materials/negative-pool');
 await expect(page.locator('.pool-grid')).toContainText('r1.png');
 expect(poolReads).toBe(1);
 await page.getByRole('button',{name:'查询',exact:true}).click();
 await expect(page.locator('.pool-grid')).toContainText('r2.png');
 expect(poolReads).toBe(2);
 // Switching away and back inside TTL must reuse the authoritative r2/rev4 snapshot, never r1/rev3.
 const nav=page.getByRole('navigation',{name:'素材库样本分类'});
 await nav.getByRole('link',{name:'正样本',exact:true}).click();
 await expect(page.getByRole('heading',{name:'素材库',exact:true}).first()).toBeVisible();
 await nav.getByRole('link',{name:'负样本',exact:true}).click();
 await expect(page.locator('.pool-grid')).toContainText('r2.png');
 await expect(page.locator('.pool-grid')).not.toContainText('r1.png');
 expect(poolReads).toBe(2);
 // A cached snapshot still exposes the authoritative revision to member writes.
 await page.locator('.pool-grid .el-checkbox').first().click();
 await page.getByRole('button',{name:'移出公共池',exact:true}).click();
 const confirm=page.getByRole('dialog',{name:'确认公共池操作',exact:true});
 await confirm.getByRole('button',{name:'确认',exact:true}).click();
 await expect(page.getByRole('alert').filter({hasText:'公共池修订已变化'})).toBeVisible();
 expect(memberWrites).toBe(1);
 expect(expectedRevision).toBe('4');
 await expect(page.locator('.pool-grid')).toContainText('r2.png');
});

test('public pool catalog entry never overwrites ordinary snapshots and pagination or filter requests stay isolated',async({page})=>{
 await assets(page);
 const poolRequests:string[]=[],mainPoolRequests:string[]=[];
 let catalogReads=0;
 const row=(id:string)=>({id,filename:id+'.png',width:64,height:64,thumbnail_url:`/api/v61/projects/p/materials/${id}/content/thumbnail`,
  annotation_state:'confirmed_empty',negative_pool:{review_status:'confirmed_empty',categories:[]}});
 await commonApi(page,async(route,url,method)=>{
  const path=url.pathname;
  if(path==='/api/v61/projects/p/negative-pool'&&method==='GET'){
   const query=url.searchParams.get('query')||'',pageNo=url.searchParams.get('page')||'1';
   poolRequests.push(`${query}:${pageNo}:${url.searchParams.get('page_size')||''}`);
   if(url.searchParams.get('page_size')==='48')mainPoolRequests.push(`${query}:${pageNo}`);
   if(query==='alpha'){await route.fulfill({json:{project_id:'p',page:1,page_size:48,total:1,total_pages:1,has_next:false,items:[row('alpha1')],negative_pool_revision:'5',material_revision:1,annotation_revision:2}});return true}
   if(query==='beta'){await route.fulfill({json:{project_id:'p',page:1,page_size:48,total:1,total_pages:1,has_next:false,items:[row('beta1')],negative_pool_revision:'6',material_revision:1,annotation_revision:2}});return true}
   const second=pageNo==='2';
   await route.fulfill({json:{project_id:'p',page:Number(pageNo),page_size:48,total:96,total_pages:2,has_next:!second,
    items:[row(second?'r2':'r1')],negative_pool_revision:'3',material_revision:1,annotation_revision:2}});return true;
  }
  if(path==='/api/v61/projects/p/materials'&&method==='GET'){
   catalogReads++;
   await route.fulfill({json:{ok:true,project_id:'p',page:1,page_size:48,total:1,total_pages:1,has_next:false,repository_revision:7,items:[row('catalog-only')]}});return true;
  }
  return false;
 });
 await page.goto('/app/#/projects/p/materials/negative-pool');
 await expect(page.locator('.pool-grid')).toContainText('r1.png');
 expect(mainPoolRequests).toEqual([':1']);
 // Item-picker mode reads /materials; returning must not replace or pollute the ordinary pool snapshot.
 await page.getByRole('button',{name:'添加素材',exact:true}).click();
 await expect(page.getByRole('heading',{name:'选择入池素材',exact:true})).toBeVisible();
 await expect(page.locator('.pool-grid')).toContainText('catalog-only.png');
 expect(catalogReads).toBe(1);
 await page.getByRole('button',{name:'返回公共池',exact:true}).click();
 await expect(page.getByRole('heading',{name:'项目公共负样本池',exact:true})).toBeVisible();
 await expect(page.locator('.pool-grid')).toContainText('r1.png');
 await expect(page.locator('.pool-grid')).not.toContainText('catalog-only.png');
 expect(mainPoolRequests).toEqual([':1']);
 // Pages and filters are independent identities; a prior page/filter cannot be rendered for another.
 await page.getByRole('button',{name:'下一页',exact:true}).click();
 await expect(page.locator('.pool-grid')).toContainText('r2.png');
 await expect(page.locator('.pool-grid')).not.toContainText('r1.png');
 await page.getByRole('button',{name:'上一页',exact:true}).click();
 await expect(page.locator('.pool-grid')).toContainText('r1.png');
 await expect(page.locator('.pool-grid')).not.toContainText('r2.png');
 const search=page.getByRole('textbox',{name:'搜索素材',exact:true});
 await search.fill('alpha');
 await expect(page.locator('.pool-grid')).toContainText('alpha1.png');
 await search.fill('beta');
 await expect(page.locator('.pool-grid')).toContainText('beta1.png');
 await expect(page.locator('.pool-grid')).not.toContainText('alpha1.png');
 expect(poolRequests.some(item=>item==='alpha:1:48')).toBe(true);
 expect(poolRequests.some(item=>item==='beta:1:48')).toBe(true);
});

test('public pool 403 clears rows and cache while 500 keeps them; cached selection uses authoritative revision and preserves legal selection on rejection',async({page})=>{
 await assets(page);
 let mode:'ok'|'500'|'403'='ok',poolReads=0,memberWrites=0,expectedRevision='';
 const row={id:'r1',filename:'r1.png',width:64,height:64,thumbnail_url:'/api/v61/projects/p/materials/r1/content/thumbnail',
  annotation_state:'confirmed_empty',negative_pool:{review_status:'confirmed_empty',categories:[]}};
 await commonApi(page,async(route,url,method)=>{
  const path=url.pathname;
  if(path==='/api/v61/projects/p/negative-pool'&&method==='GET'){
   poolReads++;
   if(mode==='500'){await route.fulfill({status:500,json:{detail:'隔离公共池临时失败'}});return true}
   if(mode==='403'){await route.fulfill({status:403,json:{detail:'公共池 DENIED'}});return true}
   await route.fulfill({json:{project_id:'p',page:1,page_size:48,total:1,total_pages:1,has_next:false,items:[row],
    negative_pool_revision:'3',material_revision:1,annotation_revision:2}});return true;
  }
  if(path==='/api/v61/projects/p/negative-pool/members'&&method==='POST'){
   memberWrites++;
   const body=route.request().postDataJSON();expectedRevision=String(body.expected_revision);
   await route.fulfill({status:409,json:{detail:'公共池修订已变化，请重新查询'}});return true;
  }
  return false;
 });
 await page.goto('/app/#/projects/p/materials/negative-pool');
 await expect(page.locator('.pool-grid')).toContainText('r1.png');
 expect(poolReads).toBe(1);
 // Cached revisit: no new list request, normal browsing/selection remains usable.
 const nav=page.getByRole('navigation',{name:'素材库样本分类'});
 await nav.getByRole('link',{name:'正样本',exact:true}).click();
 await expect(page.getByRole('heading',{name:'素材库',exact:true}).first()).toBeVisible();
 await nav.getByRole('link',{name:'负样本',exact:true}).click();
 await expect(page.locator('.pool-grid')).toContainText('r1.png');
 expect(poolReads).toBe(1);
 await page.locator('.pool-grid .el-checkbox').first().click();
 await expect(page.getByRole('group',{name:'已选素材操作'})).toContainText('已选 1 张');
 await page.getByRole('button',{name:'移出公共池',exact:true}).click();
 const confirm=page.getByRole('dialog',{name:'确认公共池操作',exact:true});
 await expect(confirm).toContainText('r1.png');
 await confirm.getByRole('button',{name:'确认',exact:true}).click();
 await expect(page.getByRole('alert').filter({hasText:'公共池修订已变化'})).toBeVisible();
 expect(memberWrites).toBe(1);
 expect(expectedRevision).toBe('3');
 await expect(page.locator('.pool-grid .el-checkbox').first()).toBeChecked();
 // Temporary 500 on explicit query retains the rows.
 mode='500';
 await page.getByRole('button',{name:'查询',exact:true}).click();
 await expect(page.getByRole('alert').filter({hasText:'隔离公共池临时失败'})).toBeVisible();
 await expect(page.locator('.pool-grid')).toContainText('r1.png');
 // Explicit 403 clears protected rows; re-query must hit the server again.
 mode='403';
 const before=poolReads;
 await page.getByRole('button',{name:'查询',exact:true}).click();
 await expect(page.getByRole('alert').filter({hasText:'公共池 DENIED'})).toBeVisible();
 await expect(page.locator('.pool-grid')).not.toContainText('r1.png');
 await expect(page.locator('.pool-grid .el-checkbox')).toHaveCount(0);
 await page.getByRole('button',{name:'查询',exact:true}).click();
 await expect.poll(()=>poolReads).toBeGreaterThan(before+1);
 await expect(page.locator('.pool-grid .el-checkbox')).toHaveCount(0);
 mode='ok';
 await page.getByRole('button',{name:'查询',exact:true}).click();
 await expect(page.locator('.pool-grid')).toContainText('r1.png');
});
