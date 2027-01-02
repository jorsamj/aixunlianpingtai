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

function materialEchoRows(count=12){
 return Array.from({length:count},(_,index)=>materialRow(`echo-${index+1}`));
}
async function installMaterialEchoApi(page:Page){
 const rows=materialEchoRows();
 let currentHold:{start:()=>void;release:()=>void;gate:Promise<void>}|null=null;
 const control={
  mode:'ok' as 'ok'|'500'|'403',
  revision:7,
  summaryRevision:null as null|(()=>number),
  summaryCount:null as null|((body:{image_ids?:string[]})=>number),
  listReads:0,
  summaryCalls:0,
  lastSummary:null as {image_ids?:string[]}|null,
  holdNext(){
   let start!:()=>void,release!:()=>void;
   const started=new Promise<void>(resolve=>{start=resolve});
   const gate=new Promise<void>(resolve=>{release=resolve});
   currentHold={start,release,gate};
   return {started,release:()=>{release();return gate}};
  },
 };
 await commonApi(page,async(route,url,method)=>{
  const path=url.pathname;
  if(path==='/api/v61/projects/p/materials'&&method==='GET'){
   control.listReads++;
   if(currentHold){
    const hold=currentHold;currentHold=null;hold.start();await hold.gate;
   }
   if(control.mode==='500'){await route.fulfill({status:500,json:{detail:'临时读取失败'}});return true}
   if(control.mode==='403'){await route.fulfill({status:403,json:{detail:'DENIED'}});return true}
   await route.fulfill({json:{ok:true,project_id:'p',page:1,page_size:48,total_pages:1,has_next:false,repository_revision:control.revision,items:rows}});
   return true;
  }
  if(path==='/api/v60/projects/p/annotation-selections/summary'&&method==='POST'){
   control.summaryCalls++;
   const body=route.request().postDataJSON() as {image_ids?:string[]};
   control.lastSummary=body;
   const count=control.summaryCount?control.summaryCount(body):(body.image_ids?.length||0);
   const revision=control.summaryRevision?control.summaryRevision():control.revision;
   await route.fulfill({json:{count,repository_revision:revision}});
   return true;
  }
  if(path==='/api/v61/projects/p/negative-pool/categories'&&method==='GET'){
   await route.fulfill({json:{items:[],category_revision:'2',category_operations_supported:true}});return true;
  }
  if(path==='/api/v62/projects/p/material-batches/estimate'&&method==='POST'){
   const body=route.request().postDataJSON() as {selection_spec?:{image_ids?:string[]}};
   const ids=body.selection_spec?.image_ids||[];
   await route.fulfill({json:{
    supported:true,count:ids.length,
    selection_spec:{scope:'SELECTED',image_ids:ids,repository_revision:control.revision},
    deletion_preview:{plan_id:'plan-echo-pending',confirmation_credential:'confirm-echo',
     gt_count:0,current_test_count:0,historical_reference_count:0,active_reference_count:0,
     reference_diagnostics_state:'complete'},
   }});
   return true;
  }
  if(path==='/api/v62/projects/p/material-batches'&&method==='POST'){
   await route.fulfill({json:{id:'plan-echo-pending',task_id:'plan-echo-pending',project_id:'p',
    operation:'DELETE_INDEX',status:'QUEUED',total:1}});
   return true;
  }
  if(path==='/api/v62/projects/p/material-batches/plan-echo-pending'&&method==='GET'){
   await route.fulfill({json:{id:'plan-echo-pending',task_id:'plan-echo-pending',project_id:'p',
    operation:'DELETE_INDEX',status:'QUEUED',total:1}});
   return true;
  }
  return false;
 });
 return control;
}
async function loadSelectedMaterialAndLeave(page:Page,query='alpha'){
 const cards=page.locator('.material-results .material-card');
 await page.goto(`/app/#/projects/p/materials?query=${query}`);
 await expect(cards).toHaveCount(12);
 const first=cards.first();
 await first.hover();
 await first.locator('.material-card-check').click();
 await expect(page.locator('.material-card.is-selected')).toHaveCount(1);
 await page.evaluate(()=>window.scrollTo(0,260));
 const savedScroll=await page.evaluate(()=>Math.round(window.scrollY));
 expect(savedScroll).toBeGreaterThan(100);
 await page.getByRole('navigation',{name:'素材库样本分类'}).getByRole('link',{name:'负样本',exact:true}).evaluate(element=>(element as HTMLElement).click());
 await expect(page).toHaveURL(/materials\/negative-pool/);
 await expect(page.getByRole('heading',{name:'项目公共负样本池',exact:true})).toBeVisible();
 return {cards,savedScroll};
}
function trackMaterialWrites(page:Page){
 const writes:string[]=[];
 page.on('request',request=>{
  if(!['POST','PUT','PATCH','DELETE'].includes(request.method()))return;
  const path=new URL(request.url()).pathname;
  if(!/\/annotation-selections\/summary$/.test(path))writes.push(`${request.method()} ${path}`);
 });
 return writes;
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

test('cached material echo stays unverified while authority is pending, blocks writes, then restores verified selection',async({page})=>{
 await assets(page);
 const api=await installMaterialEchoApi(page);
 const writes=trackMaterialWrites(page);
 await page.setViewportSize({width:1366,height:768});
 const {cards,savedScroll}=await loadSelectedMaterialAndLeave(page);
 const hold=api.holdNext();
 await page.getByRole('button',{name:'返回素材库',exact:true}).click();
 await hold.started;
 await expect(page).toHaveURL(/materials\?query=alpha/);
 await expect(cards).toHaveCount(12);
 await expect.poll(()=>page.evaluate(()=>Math.round(window.scrollY))).toBe(savedScroll);
 await expect(page.getByText('正在更新素材 · 显示上次读取结果',{exact:true})).toBeVisible();
 expect(api.listReads).toBe(2);
 await expect(page.locator('.material-card.is-selected')).toHaveCount(0);
 await expect(page.locator('.material-bulk-bar')).toHaveCount(0);
 await expect(cards.first().locator('.material-card-check')).toBeDisabled();
 await expect(cards.first().locator('.material-card-actions .workspace-action-soft')).toBeDisabled();
 const selectionTools=page.locator('.selection-tools');
 for(const name of ['多选','选择本页','反选本页'])await expect(selectionTools.getByRole('button',{name,exact:true})).toBeDisabled();
 await page.screenshot({path:'../artifacts/test-runs/CL-R4-P5/final-06-p1z02-echo-held-authority-1366x768.png',animations:'disabled'});
 // Presentation-only layout toggle must also keep list-mode checkboxes disabled.
 await page.getByRole('button',{name:'列表',exact:true}).click();
 await expect(page.locator('.material-list-check').first()).toBeDisabled();
 await page.getByRole('button',{name:'网格',exact:true}).click();
 // A dangerous top-level action remains guarded at the business entry.
 await page.getByRole('button',{name:'更多操作',exact:true}).click();
 await page.getByRole('menuitem',{name:'清空项目素材库',exact:true}).click();
 await expect(page.getByRole('dialog',{name:'清空项目素材库',exact:true})).toHaveCount(0);
 const firstCard=cards.first();
 await firstCard.hover();
 await firstCard.getByRole('button',{name:'更多操作 echo-1.png',exact:true}).click();
 await expect(page.getByRole('menuitem',{name:'AI 预标注',exact:true})).toBeDisabled();
 await expect(page.getByRole('menuitem',{name:'改名',exact:true})).toBeDisabled();
 await expect(page.getByRole('menuitem',{name:'删除',exact:true})).toBeDisabled();
 await expect(page.getByRole('menuitem',{name:'查看图片',exact:true})).toBeEnabled();
 await page.keyboard.press('Escape');
 expect(writes).toEqual([]);
 expect(api.summaryCalls).toBe(0);
 hold.release();
 await expect(page.locator('.material-results')).toHaveAttribute('aria-busy','false');
 await expect(page.locator('.material-card.is-selected')).toHaveCount(1);
 await expect(cards.first().locator('.material-card-check')).toBeEnabled();
 await expect(selectionTools.getByRole('button',{name:'选择本页',exact:true})).toBeEnabled();
 expect(api.summaryCalls).toBe(1);
 expect(api.lastSummary?.image_ids).toEqual(['echo-1']);
 expect(writes).toEqual([]);
 await page.screenshot({path:'../artifacts/test-runs/CL-R4-P5/final-06-p1z02-echo-verified-selection-1366x768.png',animations:'disabled'});
});

test('cached material echo stays locked after a temporary 500, recovers on refresh, and clears on read 403',async({page})=>{
 await assets(page);
 const api=await installMaterialEchoApi(page);
 const writes=trackMaterialWrites(page);
 await page.setViewportSize({width:1366,height:768});
 const {cards}=await loadSelectedMaterialAndLeave(page);
 api.mode='500';
 await page.getByRole('button',{name:'返回素材库',exact:true}).click();
 await expect(page.getByRole('alert').filter({hasText:'临时读取失败'})).toBeVisible();
 await expect(page.locator('.material-results')).toHaveAttribute('aria-busy','false');
 await expect(cards).toHaveCount(12);
 await expect(page.locator('.material-card.is-selected')).toHaveCount(0);
 await expect(cards.first().locator('.material-card-check')).toBeDisabled();
 await expect(page.locator('.selection-tools').getByRole('button',{name:'选择本页',exact:true})).toBeDisabled();
 await page.screenshot({path:'../artifacts/test-runs/CL-R4-P5/final-06-p1z02-500-provisional-locked-1366x768.png',animations:'disabled'});
 api.mode='ok';
 await page.getByRole('button',{name:'更多操作',exact:true}).click();
 await page.getByRole('menuitem',{name:'刷新素材',exact:true}).click();
 await expect(page.locator('.material-results')).toHaveAttribute('aria-busy','false');
 await expect(page.locator('.material-card.is-selected')).toHaveCount(1);
 await expect(cards.first().locator('.material-card-check')).toBeEnabled();
 expect(api.summaryCalls).toBe(1);
 await page.getByRole('navigation',{name:'素材库样本分类'}).getByRole('link',{name:'负样本',exact:true}).click();
 await expect(page).toHaveURL(/materials\/negative-pool/);
 await expect(page.getByRole('heading',{name:'项目公共负样本池',exact:true})).toBeVisible();
 api.mode='403';
 await page.getByRole('button',{name:'返回素材库',exact:true}).click();
 await expect(page.getByRole('alert').filter({hasText:'DENIED'})).toBeVisible();
 await expect(page.locator('.material-card')).toHaveCount(0);
 await expect(page.locator('.material-bulk-bar')).toHaveCount(0);
 await page.screenshot({path:'../artifacts/test-runs/CL-R4-P5/final-06-p1z02-403-cleared-1366x768.png',animations:'disabled'});
 expect(writes).toEqual([]);
});

test('revision change and failed membership confirmation reject cached selection restoration',async({page})=>{
 await assets(page);
 const api=await installMaterialEchoApi(page);
 const writes=trackMaterialWrites(page);
 await page.setViewportSize({width:1366,height:768});
 const {cards}=await loadSelectedMaterialAndLeave(page);
 api.revision=8;
 await page.getByRole('button',{name:'返回素材库',exact:true}).click();
 await expect(page.locator('.material-results')).toHaveAttribute('aria-busy','false');
 await expect(cards).toHaveCount(12);
 await expect(page.locator('.material-card.is-selected')).toHaveCount(0);
 await expect(page.getByText('素材库修订已变化，请重新选择素材。',{exact:true})).toBeVisible();
 expect(api.summaryCalls).toBe(0);
 await expect(cards.first().locator('.material-card-check')).toBeEnabled();
 await page.screenshot({path:'../artifacts/test-runs/CL-R4-P5/final-06-p1z02-revision-rejected-1366x768.png',animations:'disabled'});
 // Same revision but failed membership confirmation must also refuse the old selection.
 await cards.first().hover();
 await cards.first().locator('.material-card-check').click();
 await expect(page.locator('.material-card.is-selected')).toHaveCount(1);
 await page.getByRole('navigation',{name:'素材库样本分类'}).getByRole('link',{name:'负样本',exact:true}).click();
 await expect(page).toHaveURL(/materials\/negative-pool/);
 await expect(page.getByRole('heading',{name:'项目公共负样本池',exact:true})).toBeVisible();
 api.summaryCount=()=>0;
 await page.getByRole('button',{name:'返回素材库',exact:true}).click();
 await expect(page.locator('.material-results')).toHaveAttribute('aria-busy','false');
 await expect(cards).toHaveCount(12);
 await expect(page.locator('.material-card.is-selected')).toHaveCount(0);
 expect(api.summaryCalls).toBe(1);
 await expect(page.getByText('素材库修订已变化，请重新选择素材。',{exact:true})).toBeVisible();
 await page.screenshot({path:'../artifacts/test-runs/CL-R4-P5/final-06-p1z02-membership-rejected-1366x768.png',animations:'disabled'});
 expect(writes).toEqual([]);
});

test('a pending material task prevents the new provisional echo path from showing cached rows',async({page})=>{
 await assets(page);
 const api=await installMaterialEchoApi(page);
 await page.setViewportSize({width:1366,height:768});
 await page.goto('/app/#/projects/p/materials?query=alpha');
 const cards=page.locator('.material-results .material-card');
 await expect(cards).toHaveCount(12);
 const first=cards.first();
 await first.hover();
 await first.locator('.material-card-check').click();
 await expect(page.locator('.material-card.is-selected')).toHaveCount(1);
 await page.getByRole('button',{name:'删除所选 1 张',exact:true}).click();
 const deleteDialog=page.getByRole('dialog',{name:'删除素材',exact:true});
 await expect(deleteDialog).toBeVisible();
 await deleteDialog.getByRole('button',{name:'确认删除',exact:true}).click();
 await expect(deleteDialog).toContainText('排队中');
 await expect(deleteDialog.getByRole('button',{name:'取消',exact:true})).toBeEnabled();
 await deleteDialog.getByRole('button',{name:'取消',exact:true}).click();
 await expect(deleteDialog).toBeHidden();
 await expect.poll(()=>api.listReads).toBe(1);
 // Leave while the accepted task is still pending; its task token must block cache reuse.
 await page.getByRole('navigation',{name:'素材库样本分类'}).getByRole('link',{name:'负样本',exact:true}).click();
 await expect(page).toHaveURL(/materials\/negative-pool/);
 await expect(page.getByRole('heading',{name:'项目公共负样本池',exact:true})).toBeVisible();
 const hold=api.holdNext();
 await page.getByRole('button',{name:'返回素材库',exact:true}).click();
 await hold.started;
 await expect(page).toHaveURL(/materials\?query=alpha/);
 await expect(page.locator('.material-results')).toHaveCount(0);
 await expect(page.locator('.material-card')).toHaveCount(0);
 await page.screenshot({path:'../artifacts/test-runs/CL-R4-P5/final-06-p1z02-pending-no-cache-echo-1366x768.png',animations:'disabled'});
 hold.release();
 await expect(cards).toHaveCount(12);
 expect(api.summaryCalls).toBe(1);
});
