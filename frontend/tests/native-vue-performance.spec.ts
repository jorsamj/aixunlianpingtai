import {test,expect,type Page} from '@playwright/test';
import {mkdirSync,writeFileSync} from 'node:fs';
import {resolve} from 'node:path';

async function assets(page:Page){
  await page.route('**/app/**',route=>{
    const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
    if(name.includes('..'))throw new Error('unsafe fixture asset');
    return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.css')?'text/css':name.endsWith('.js')?'text/javascript':'text/html'});
  });
}

test('Vue /app/ algorithms first paint and version expansion stay bounded',async({page})=>{
  await assets(page);
  const started=Date.now();
  const api:string[]=[];
  let firstCardAt=0;
  await page.route('**/api/**',async route=>{
    const url=new URL(route.request().url()),path=url.pathname;
    api.push(path);
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'perf'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'性能项目'}]});
    const root='/api/v12/projects/p/algorithms';
    const records=Array.from({length:20},(_,i)=>({id:`a${i}`,name:`算法 ${i}`,editable:true,source_type:'local',
      algorithm_type:'yolo_ultralytics',current_version_id:'v1',version_count:2,trainable:true,
      training_status:'SUCCEEDED',map50_percent:70+i/10,current_version:{id:'v1',version_name:'当前 V1'},
      latest_created_version:{id:'v2',version_name:'最新 V2'}}));
    if(path===root){
      const p=Number(url.searchParams.get('page')||1),size=Number(url.searchParams.get('page_size')||20);
      return route.fulfill({json:{ok:true,project_id:'p',items:records.slice((p-1)*size,p*size),
        total:records.length,page:p,page_size:size,filter_options:{}}});
    }
    const id=path.slice(root.length+1);
    const algorithm=records.find(row=>row.id===id)||records[0];
    if(url.searchParams.has('basic_only'))return route.fulfill({json:{ok:true,project_id:'p',algorithm}});
    if(url.searchParams.has('version_id'))return route.fulfill({json:{ok:true,project_id:'p',algorithm_id:id,
      version:{id:'v1',algorithm_id:id,version_name:'当前 V1',training_status:'SUCCEEDED',has_model:true,metrics:{map50:0.72}},
      artifacts:{items:[],total:0,truncated:false}}});
    return route.fulfill({json:{ok:true,project_id:'p',algorithm,
      items:[{id:'v1',algorithm_id:id,version_name:'当前 V1',training_status:'SUCCEEDED',has_model:true,metrics:{map50:0.72}},
             {id:'v2',algorithm_id:id,version_name:'最新 V2',training_status:'FAILED',metrics:{}}],
      total:2,latest_created_version:{id:'v2',version_name:'最新 V2'},page:1,page_size:20}});
  });
  await page.goto('/app/#/projects/p/algorithms');
  await expect(page.locator('.algorithm-card')).toHaveCount(10);
  firstCardAt=Date.now()-started;
  const domCards=await page.locator('.algorithm-card').count();
  await page.locator('.algorithm-card').first().getByRole('button',{name:/算法 0/}).first().click();
  const expandStarted=Date.now();
  await expect(page.locator('.algorithm-card').first().getByText('最新 V2',{exact:false}).first()).toBeVisible();
  const expandMs=Date.now()-expandStarted;
  const navigation=await page.evaluate(()=>{
    const entry=performance.getEntriesByType('navigation')[0] as PerformanceNavigationTiming|undefined;
    return {domContentLoaded:entry?.domContentLoadedEventEnd??null,load:entry?.loadEventEnd??null,
      resources:performance.getEntriesByType('resource').length};
  });
  const report={kind:'MOCK_BROWSER',scope:'Vue /app/ algorithms; mocked API and local built assets; not production',
    viewport:page.viewportSize(),first_card_ms:firstCardAt,expand_ms:expandMs,dom_cards:domCards,
    api_requests:api.length,navigation};
  mkdirSync('../test-results/vue-perf',{recursive:true});
  writeFileSync('../test-results/vue-perf/native-vue-performance.json',JSON.stringify(report,null,2));
  console.log('VUE_APP_PERF',JSON.stringify(report));
  expect(domCards).toBe(10);
  expect(firstCardAt).toBeLessThan(8000);
  expect(expandMs).toBeLessThan(4000);
  expect(api.length).toBeLessThan(30);
});


