import {expect,test,type Page,type Route} from '@playwright/test';
import {resolve} from 'node:path';
import {writeFileSync} from 'node:fs';

const appRoot=resolve('../static/vue-app');
const svg='<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"><rect width="64" height="64" fill="#e4e4e7"/></svg>';

async function appAssets(page:Page){
 await page.route('**/app/**',route=>{
  const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
  return route.fulfill({path:resolve(appRoot,path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
 });
}

function row(id:string,state='annotated'){
 return {id,filename:id+'.png',width:64,height:64,annotation_state:state,box_count:state==='annotated'?1:0,labels:state==='annotated'?['smoke']:[],
  content_url:`/api/v61/projects/p/materials/${id}/content`,thumbnail_url:`/api/v61/projects/p/materials/${id}/content/thumbnail`,
  annotation_preview:state==='annotated'?[{label:'smoke',x1:2,y1:2,x2:16,y2:16}]:[]};
}

async function materialRoutes(page:Page,options:{requests?:URL[];delayFirst?:()=>Promise<void>}={}){
 const requests=options.requests||[];
 let firstMain=true;
 await page.route('**/api/**',async route=>{
  const req=route.request(),url=new URL(req.url()),path=url.pathname,method=req.method();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.615'}});
  if(path==='/api/v61/projects/p/materials'){
   requests.push(url);
   if(firstMain&&options.delayFirst){firstMain=false;await options.delayFirst();}
   const state=url.searchParams.get('sample_kind')==='negative'?'confirmed_empty':'annotated';
   return route.fulfill({json:{ok:true,project_id:'p',page:1,page_size:48,total_pages:1,has_next:false,repository_revision:7,
    items:[row(state==='confirmed_empty'?'negative-1':'all-1',state)]}});
  }
  if(path==='/api/v61/projects/p/materials/annotation-counts'){
   requests.push(url);
   return route.fulfill({json:{total:1,annotated:1,unannotated:0,confirmed_empty:0,unknown:0}});
  }
  if(path==='/api/v61/projects/p/negative-pool'){
   requests.push(url);
   return route.fulfill({json:{project_id:'p',page:1,page_size:48,total:0,total_pages:1,has_next:false,items:[],negative_pool_revision:'3',material_revision:1,annotation_revision:2}});
  }
  if(path==='/api/v61/projects/p/negative-pool/categories')return route.fulfill({json:{items:[],category_revision:'2',category_operations_supported:true}});
  if(path==='/api/v47/projects/p/images/all-1'&&method==='PUT')return route.fulfill({json:{ok:true,image:{id:'all-1',filename:'renamed.png'}}});
  if(path==='/api/v12/projects/p/labels'){requests.push(url);return route.fulfill({json:{items:[{code:'smoke',display_name:'烟雾',class_id:0},{code:'fire',display_name:'火焰',class_id:1},{code:'person',display_name:'人员',class_id:2}]}});}
  if(path==='/api/projects/p/datasets'){requests.push(url);return route.fulfill({json:{ok:true,project_id:'p',items:[]}});}
  if(path==='/api/v61/storage-sources'){requests.push(url);return route.fulfill({json:{items:[]}});}
  if(path.includes('/content'))return route.fulfill({contentType:'image/svg+xml',body:svg});
  throw new Error('unexpected '+method+' '+path+url.search);
 });
 return requests;
}

test('formal material library separates sample scope from valid status tabs and preserves all-material access',async({page})=>{
 await appAssets(page);
 const requests=await materialRoutes(page);
 await page.goto('/app/#/projects/p/materials?sample_kind=positive');
 await page.setViewportSize({width:1440,height:900});
 await expect(page.getByRole('heading',{name:'素材库',exact:true}).first()).toBeVisible();
 await page.screenshot({path:'../artifacts/test-runs/CL-R4-P5/final-06-material-positive-1440x900.png',animations:'disabled'});
 await expect(page.getByRole('tab',{name:'正样本',exact:true})).toHaveCount(0);
 await expect(page.getByRole('tab',{name:'负样本',exact:true})).toHaveCount(0);
 for(const name of ['全部','未检查','已处理'])await expect(page.getByRole('tab',{name,exact:true})).toBeVisible();
 await expect(page.getByRole('tab',{name:'待标注',exact:true})).toHaveCount(0);
 await expect(page.getByRole('tab',{name:'待审核',exact:true})).toHaveCount(0);
 const scope=page.locator('.material-scope-bar');
 await expect(scope).toContainText('当前范围：正样本');
 await expect(page.getByRole('navigation',{name:'素材库样本分类'}).getByRole('link',{name:'正样本',exact:true})).toHaveAttribute('aria-current','page');
 expect(requests.some(url=>url.pathname==='/api/v61/projects/p/materials'&&url.searchParams.get('sample_kind')==='positive')).toBe(true);

 let positiveTabs=page.locator('.material-library').getByRole('tablist',{name:'素材状态',exact:true});
 expect(await positiveTabs.getByRole('tab').allTextContents()).toEqual(['全部','未检查','已处理']);
 await positiveTabs.getByRole('tab',{name:'未检查',exact:true}).click();
 await expect(page).toHaveURL(/sample_kind=positive/);
 await expect(positiveTabs.getByRole('tab',{name:'全部',exact:true})).toBeVisible();
 await positiveTabs.getByRole('tab',{name:'全部',exact:true}).click();
 await expect(page).toHaveURL(/sample_kind=positive/);
 await expect(positiveTabs.getByRole('tab')).toHaveCount(3);
 await scope.getByRole('button',{name:'查看全部素材',exact:true}).click();
 await expect.poll(()=>page.url()).not.toContain('sample_kind=positive');
 await expect(scope).toContainText('当前范围：全部素材');
 await expect(page.getByRole('navigation',{name:'素材库样本分类'}).getByRole('link',{name:'正样本',exact:true})).not.toHaveAttribute('aria-current','page');
 for(const name of ['全部','待标注','待审核','已标注','未检查','已处理'])await expect(page.getByRole('tab',{name,exact:true})).toBeVisible();
 await expect.poll(()=>requests.some(url=>url.pathname==='/api/v61/projects/p/materials'&&!url.searchParams.get('sample_kind'))).toBe(true);
 await page.screenshot({path:'../artifacts/test-runs/CL-R4-P5/final-06-material-all-1440x900.png',animations:'disabled'});

 // Historical incompatible deep link is preserved, explained and can be normalized explicitly.
 const before=requests.length;
 await page.goto('/app/#/projects/p/materials?sample_kind=positive&annotation_state=unannotated');
 await expect(page).toHaveURL(/sample_kind=positive/);
 await expect(page.locator('.material-scope-conflict')).toContainText('不兼容');
 expect(requests.length).toBeGreaterThan(before);
 await expect(page.locator('.material-scope-conflict').getByRole('button',{name:'恢复为当前范围全部',exact:true})).toBeVisible();
 await page.locator('.material-scope-conflict').getByRole('button',{name:'恢复为当前范围全部',exact:true}).click();
 await expect(page).toHaveURL(/sample_kind=positive/);
 await expect(page).not.toHaveURL(/annotation_state=unannotated/);
 await expect(page.locator('.material-scope-conflict')).toHaveCount(0);

 // Ordinary confirmed-negative deep link remains a distinct real scope.
 await page.goto('/app/#/projects/p/materials?sample_kind=negative');
 await page.setViewportSize({width:1440,height:900});
 await expect(scope).toContainText('当前范围：已确认负样本');
 await page.screenshot({path:'../artifacts/test-runs/CL-R4-P5/final-06-material-negative-1440x900.png',animations:'disabled'});
 await expect(page.getByRole('navigation',{name:'素材库样本分类'}).getByRole('link',{name:'负样本',exact:true})).toHaveAttribute('aria-current','page');
 await expect(page.getByRole('tab',{name:'待标注',exact:true})).toHaveCount(0);
 await expect.poll(()=>requests.some(url=>url.pathname==='/api/v61/projects/p/materials'&&url.searchParams.get('sample_kind')==='negative')).toBe(true);
});

test('formal material library and public pool reuse valid snapshots without network revalidation, but manual refresh and writes do not',async({page})=>{
 await appAssets(page);
 const requests:URL[]=[];
 await materialRoutes(page,{requests});
 await page.goto('/app/#/projects/p/materials?sample_kind=positive');
 await expect(page.getByText('all-1.png',{exact:true})).toBeVisible();
 const mainCount=()=>requests.filter(url=>url.pathname==='/api/v61/projects/p/materials').length;
 const countsCount=()=>requests.filter(url=>url.pathname==='/api/v61/projects/p/materials/annotation-counts').length;
 const labelsCount=()=>requests.filter(url=>url.pathname==='/api/v12/projects/p/labels').length;
 const poolCount=()=>requests.filter(url=>url.pathname==='/api/v61/projects/p/negative-pool').length;
 expect(mainCount()).toBe(1);expect(countsCount()).toBe(1);expect(labelsCount()).toBe(1);

 const nav=page.getByRole('navigation',{name:'素材库样本分类'});
 await nav.getByRole('link',{name:'负样本',exact:true}).click();
 await expect(page).toHaveURL(/materials\/negative-pool/);
 await expect.poll(poolCount).toBe(1);
 await nav.getByRole('link',{name:'正样本',exact:true}).click();
 await expect(page.getByText('all-1.png',{exact:true})).toBeVisible();
 expect(mainCount()).toBe(1);expect(countsCount()).toBe(1);expect(labelsCount()).toBe(1);

 // Manual refresh must really hit the server.
 const beforeRefresh=mainCount();
 await page.getByRole('button',{name:'更多操作',exact:true}).click();
 await page.getByRole('menuitem',{name:'刷新素材',exact:true}).click();
 await expect.poll(mainCount).toBeGreaterThan(beforeRefresh);

 // A successful write through the real request wrapper invalidates both snapshots.
 await page.locator('.material-card').first().hover();
 await page.getByRole('button',{name:'更多操作 all-1.png',exact:true}).click();
 await page.getByRole('menuitem',{name:'改名',exact:true}).click();
 const renameDialog=page.getByRole('dialog',{name:'修改素材名称',exact:true});
 await renameDialog.locator('input').fill('renamed.png');
 await renameDialog.locator('button[type=submit]').click();
 await expect(renameDialog).toBeHidden();
 const before=mainCount();
 await nav.getByRole('link',{name:'负样本',exact:true}).click();
 await expect.poll(poolCount).toBeGreaterThan(1);
 await nav.getByRole('link',{name:'正样本',exact:true}).click();
 await expect.poll(mainCount).toBeGreaterThan(before);
});

test('records cold versus cached navigation request counts and content appearance timing',async({page})=>{
 await appAssets(page);
 const requests:URL[]=[];
 await materialRoutes(page,{requests,delayFirst:()=>new Promise<void>(done=>setTimeout(done,300))});
 const count=(path:string)=>requests.filter(url=>url.pathname===path).length;
 let started=Date.now();
 await page.goto('/app/#/projects/p/materials?sample_kind=positive');
 await expect(page.getByText('all-1.png',{exact:true})).toBeVisible();
 const firstPositiveMs=Date.now()-started;
 const firstCounts={main:count('/api/v61/projects/p/materials'),counts:count('/api/v61/projects/p/materials/annotation-counts'),labels:count('/api/v12/projects/p/labels')};
 const nav=page.getByRole('navigation',{name:'素材库样本分类'});
 started=Date.now();
 await nav.getByRole('link',{name:'负样本',exact:true}).click();
 await expect(page.getByRole('heading',{name:'项目公共负样本池',exact:true})).toBeVisible();
 const firstNegativeMs=Date.now()-started;
 const firstPool=count('/api/v61/projects/p/negative-pool');
 started=Date.now();
 await nav.getByRole('link',{name:'正样本',exact:true}).click();
 await expect(page.getByText('all-1.png',{exact:true})).toBeVisible();
 const revisitPositiveMs=Date.now()-started;
 const revisitCounts={main:count('/api/v61/projects/p/materials'),counts:count('/api/v61/projects/p/materials/annotation-counts'),labels:count('/api/v12/projects/p/labels')};
 started=Date.now();
 await nav.getByRole('link',{name:'负样本',exact:true}).click();
 await expect(page.getByRole('heading',{name:'项目公共负样本池',exact:true})).toBeVisible();
 const revisitNegativeMs=Date.now()-started;
 expect(revisitCounts).toEqual(firstCounts);
 expect(count('/api/v61/projects/p/negative-pool')).toBe(firstPool);
 expect(firstPositiveMs).toBeGreaterThanOrEqual(280);
 expect(revisitPositiveMs).toBeLessThan(firstPositiveMs);
 expect(revisitPositiveMs).toBeLessThan(1000);
 writeFileSync('../artifacts/test-runs/CL-R4-P5/final-02-cache-performance.json',JSON.stringify({
  measuredAt:new Date().toISOString(),viewport:{width:1280,height:720},
  scenarios:{
   firstPositive:{initialMain:firstCounts.main,initialCounts:firstCounts.counts,initialLabels:firstCounts.labels,contentMs:firstPositiveMs,networkDelayMs:300},
   firstNegative:{initialPool:firstPool,contentMs:firstNegativeMs},
   revisitPositiveWithin30s:{newMain:revisitCounts.main-firstCounts.main,newCounts:revisitCounts.counts-firstCounts.counts,newLabels:revisitCounts.labels-firstCounts.labels,cumulativeMain:revisitCounts.main,cumulativeCounts:revisitCounts.counts,cumulativeLabels:revisitCounts.labels,contentMs:revisitPositiveMs},
   revisitNegativeWithin30s:{newPool:count('/api/v61/projects/p/negative-pool')-firstPool,contentMs:revisitNegativeMs},
  },
 },null,2));
});

test('label multi-select stays open, supports search/remove/clear, and keeps draft isolated from immediate name search',async({page})=>{
 await appAssets(page);
 const requests=await materialRoutes(page);
 await page.goto('/app/#/projects/p/materials?sample_kind=positive');
 await expect(page.getByText('all-1.png',{exact:true})).toBeVisible();
 await page.getByRole('button',{name:/^筛选/}).click();
 const popover=page.locator('.el-popover').filter({has:page.getByRole('form',{name:'筛选条件'})});
 await expect(popover).toBeVisible();
 for(const name of ['烟雾','火焰','人员']){
  await popover.getByRole('button',{name:new RegExp('^'+name)}).click();
  await expect(popover).toBeVisible();
  await expect(popover.getByRole('button',{name:new RegExp('^'+name)})).toHaveAttribute('aria-pressed','true');
 }
 const selected=popover.getByRole('group',{name:'已选标签'});
 await expect(selected).toContainText('烟雾');await expect(selected).toContainText('火焰');await expect(selected).toContainText('人员');
 await page.setViewportSize({width:1440,height:900});
 await page.screenshot({path:'../artifacts/test-runs/CL-R4-P5/final-02-material-label-multiselect-1440x900.png',animations:'disabled'});
 await selected.getByRole('button',{name:'取消标签 火焰',exact:true}).click();
 await expect(selected).not.toContainText('火焰');
 await popover.getByRole('textbox',{name:'搜索标签'}).fill('烟');
 await expect(popover.getByRole('button',{name:/^烟雾/})).toBeVisible();
 await expect(popover.getByRole('button',{name:/^火焰/})).toHaveCount(0);
 // Immediate material-name search never submits un-applied label draft.
 const beforeSearch=requests.length;
 await page.getByRole('textbox',{name:'素材名称',exact:true}).fill('all');
 await expect.poll(()=>requests.slice(beforeSearch).some(url=>url.searchParams.get('query')==='all')).toBe(true);
 const searchRequest=requests.slice(beforeSearch).find(url=>url.searchParams.get('query')==='all')!;
 expect(searchRequest.searchParams.getAll('label')).toEqual([]);
 expect(popover.getByRole('textbox',{name:'搜索标签'})).toHaveValue('烟');
 await popover.getByRole('textbox',{name:'搜索标签'}).fill('');
 // Apply submits the full current draft (smoke + person).
 await popover.getByRole('button',{name:'应用筛选',exact:true}).click();
 await expect.poll(()=>requests.some(url=>url.searchParams.getAll('label').sort().join(',')==='person,smoke')).toBe(true);
 await expect(page.locator('.material-scope-bar')).toBeVisible();
 await page.getByRole('button',{name:/^筛选/}).click();
 await expect(page.locator('.el-popover').filter({has:page.getByRole('form',{name:'筛选条件'})}).getByRole('group',{name:'已选标签'})).toContainText('烟雾');
 await page.locator('.el-popover').filter({has:page.getByRole('form',{name:'筛选条件'})}).getByRole('button',{name:'清空',exact:true}).click();
});
