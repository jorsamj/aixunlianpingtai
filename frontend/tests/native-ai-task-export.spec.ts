import {expect,test,type Page} from '@playwright/test';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {fixture} from './fixture';

const task={id:'task-export',project_id:'p',name:'导出隔离任务',status:'AWAITING_CONFIRMATION',phase:'awaiting_confirmation',progress_percent:100,created_at:'2026-12-15T09:30:00',finished_at:'2026-12-15T09:31:00',statistics_known:true,total_count:3,completed_count:3,remaining_count:0,counts:{total:3,success:0,empty:0,failed:3,accepted:0,rejected:0,unreviewed:0,boxes:0,gt_committed:0}};

const failure=(id:string)=>({
  image_id:id,status:'failed',filename:`${id}.png`,error:'隔离失败：模型返回无法解析',error_code:'MODEL_RESPONSE_INVALID',
  error_stage:'inference',http_status:422,attempt_count:2,retry_suggestion:'核对模型返回与标签配置。',
  returned_label:'person',allowed_labels:['person','vehicle'],configured_queries:['person'],label_match_status:'rejected',
  parser_source:'model',zero_box:false,response_summary:{ok:false,detail:'historical diagnostic'},
  error_history:[{error_code:'MODEL_RESPONSE_INVALID',returned_label:'person',request_trace_id:`trace-${id}`}],
});

async function assets(page:Page){
  await page.route('**/app/**',route=>{
    const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
  });
}

async function mockTask(page:Page, items:Record<string,unknown>[]|null=null, exportDelay=0, errorCursor:string|null=null, errorStatus=500, exportQueries?:URLSearchParams[], exportMutation?:(page:Record<string,unknown>,cursor:string|null)=>Record<string,unknown>){
  const rows=items||[failure('f1'),failure('f2'),failure('f3')];
  await page.route('**/api/**',async route=>{
    const url=new URL(route.request().url()),path=url.pathname,query=url.searchParams;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v60/projects/p/annotation-tasks'){
      return route.fulfill({json:{ok:true,project_id:'p',items:[task],next_cursor:null}});
    }
    if(path==='/api/v60/projects/p/annotation-tasks/task-export'){
      return route.fulfill({json:{ok:true,project_id:'p',task}});
    }
    if(path==='/api/v60/projects/p/annotation-tasks/task-export/candidates'){
      if(query.get('reader_view')==='true'){
        return route.fulfill({json:{ok:true,project_id:'p',task_id:'task-export',items:rows,total:rows.length,next_cursor:null,review_revision:7}});
      }
      exportQueries?.push(query);
      if(exportDelay)await new Promise(resolve=>setTimeout(resolve,exportDelay));
      if(errorCursor&&query.get('cursor')===errorCursor)return route.fulfill({status:errorStatus,json:{detail:'隔离失败读取被拒绝'}});
      const full=!rows.length
        ?{items:[],total:0,next_cursor:null,review_revision:0}
        :query.get('cursor')==='2'
          ?{items:[rows[2]],total:rows.length,next_cursor:null,review_revision:7}
          :{items:rows.slice(0,2),total:rows.length,next_cursor:'2',review_revision:7};
      return route.fulfill({json:exportMutation?exportMutation(full as Record<string,unknown>,query.get('cursor')):full});
    }
    return route.fulfill({status:404,json:{detail:`unexpected ${path}`}});
  });
}

async function openExport(page:Page){
  await assets(page);
  await page.goto('/app/#/projects/p/ai/tasks');
  await page.getByRole('button',{name:'查看进度',exact:true}).click();
  await expect(page.getByRole('button',{name:'导出全部失败记录',exact:true})).toBeVisible();
}

test('native AI task detail exports every failed page as CSV and JSON with historical evidence',async({page},info)=>{
  const exportQueries:URLSearchParams[]=[];
  await mockTask(page,null,0,null,500,exportQueries);
  await openExport(page);
  await expect(page.getByText('失败 / 未完成素材（3）',{exact:true})).toBeVisible();
  await page.setViewportSize({width:1440,height:900});
  await page.screenshot({path:info.outputPath('ai-task-export-1440x900.png'),animations:'disabled'});

  const csvDownload=page.waitForEvent('download');
  await page.getByRole('button',{name:'导出全部失败记录',exact:true}).click();
  await page.getByRole('menuitem',{name:'导出 CSV',exact:true}).click();
  const csv=await csvDownload;
  expect(csv.suggestedFilename()).toBe('annotation-errors-task-export-3.csv');
  const csvPath=await csv.path();
  const csvText=readFileSync(csvPath!,'utf8');
  expect(csvText).toContain('"image_id"');
  expect(csvText).toContain('"f1"');
  expect(csvText).toContain('"f3"');
  expect(csvText).toContain('error_history');
  expect(csvText).toContain('response_summary');
  expect(csvText).toContain('allowed_labels');
  expect(csvText).toContain('"task_id"');
  expect(exportQueries.map(query=>({limit:query.get('limit'),cursor:query.get('cursor'),reader:query.get('reader_view')}))).toEqual([
    {limit:'100',cursor:'0',reader:null},
    {limit:'100',cursor:'2',reader:null},
  ]);

  const jsonDownload=page.waitForEvent('download');
  await page.getByRole('button',{name:'导出全部失败记录',exact:true}).click();
  await page.getByRole('menuitem',{name:'导出 JSON',exact:true}).click();
  const json=await jsonDownload;
  expect(json.suggestedFilename()).toBe('annotation-errors-task-export-3.json');
  const jsonPath=await json.path();
  const parsed=JSON.parse(readFileSync(jsonPath!,'utf8'));
  expect(parsed).toHaveLength(3);
  expect(parsed[0]).toMatchObject({task_id:'task-export',image_id:'f1'});
  expect(parsed[0].error_history[0]).toMatchObject({error_code:'MODEL_RESPONSE_INVALID',request_trace_id:'trace-f1'});
  expect(parsed[0].response_summary).toEqual({ok:false,detail:'historical diagnostic'});
  expect(parsed[0].allowed_labels).toEqual(['person','vehicle']);
});

test('native AI task export reports empty failures without creating a file',async({page})=>{
  await mockTask(page,[]);
  await openExport(page);
  let downloads=0;
  page.on('download',()=>{downloads++});
  await page.getByRole('button',{name:'导出全部失败记录',exact:true}).click();
  await page.getByRole('menuitem',{name:'导出 CSV',exact:true}).click();
  await expect(page.getByRole('alert').filter({hasText:'当前没有可导出的失败图片'})).toBeVisible();
  expect(downloads).toBe(0);
});

test('native AI task export stops on a later-page failure without using a partial file',async({page})=>{
  await mockTask(page,null,0,'2');
  await openExport(page);
  let downloads=0;
  page.on('download',()=>{downloads++});
  await page.getByRole('button',{name:'导出全部失败记录',exact:true}).click();
  await page.getByRole('menuitem',{name:'导出 CSV',exact:true}).click();
  await expect(page.getByRole('alert').filter({hasText:'导出失败'})).toBeVisible();
  expect(downloads).toBe(0);
});

test('native AI task export surfaces a forbidden failure page without downloading',async({page})=>{
  await mockTask(page,null,0,'0',403);
  await openExport(page);
  let downloads=0;
  page.on('download',()=>{downloads++});
  await page.getByRole('button',{name:'导出全部失败记录',exact:true}).click();
  await page.getByRole('menuitem',{name:'导出 JSON',exact:true}).click();
  await expect(page.getByRole('alert').filter({hasText:'导出失败'})).toBeVisible();
  expect(downloads).toBe(0);
});

test('native AI task export can be cancelled without downloading a partial file',async({page})=>{
  await mockTask(page,null,1200);
  await openExport(page);
  let downloads=0;
  page.on('download',()=>{downloads++});
  await page.getByRole('button',{name:'导出全部失败记录',exact:true}).click();
  await page.getByRole('menuitem',{name:'导出 CSV',exact:true}).click();
  await expect(page.getByRole('button',{name:'取消导出',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'取消导出',exact:true}).click();
  await expect(page.getByText('已取消导出，未生成文件',{exact:true})).toBeVisible();
  expect(downloads).toBe(0);
});

test('closing the task detail aborts an older export without downloading for the old task',async({page})=>{
  await mockTask(page,null,1200);
  await openExport(page);
  let downloads=0;
  page.on('download',()=>{downloads++});
  await page.getByRole('button',{name:'导出全部失败记录',exact:true}).click();
  await page.getByRole('menuitem',{name:'导出 CSV',exact:true}).click();
  await expect(page.getByRole('button',{name:'取消导出',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'返回任务列表',exact:true}).click();
  await expect(page.getByRole('heading',{level:1,name:'AI 标注任务',exact:true})).toBeVisible();
  await page.waitForTimeout(1300);
  expect(downloads).toBe(0);
});

test('Embedded AI task directory enters the same native workspace with project and return context',async({page})=>{
  await assets(page);
  await mockTask(page);
  await page.route('**/ai-fixture*',route=>route.fulfill({contentType:'text/html',body:fixture}));
  await page.goto('/ai-fixture?vue_ai_tasks=1');
  await page.waitForFunction(()=>window.fixtureReady);
  await page.evaluate(()=>window.setPage('AI标注任务正式浏览'));
 const workspace=page.getByRole('link',{name:'任务工作区',exact:true});
 await expect(workspace).toBeVisible();
 await expect(page.getByRole('link',{name:'新建任务',exact:true})).toHaveAttribute('href',/\/app\/#\/projects\/p\/ai\/create\?returnTo=/);
 await expect(page.getByRole('link',{name:'清洗任务',exact:true})).toHaveAttribute('href',/\/app\/#\/projects\/p\/ai\/cleaning\?returnTo=/);
 const row=page.getByRole('row').filter({hasText:'导出隔离任务'});
 await expect(row.getByRole('link',{name:'进入审核',exact:true})).toHaveAttribute('href',/\/app\/#\/projects\/p\/ai\/tasks\/task-export\/review\?returnTo=/);
 await row.getByRole('button',{name:'更多操作：导出隔离任务',exact:true}).click();
 await expect(page.getByRole('menuitem').getByRole('link',{name:'在正式工作区打开',exact:true})).toHaveAttribute('href',/\/app\/#\/projects\/p\/ai\/tasks\?task=task-export&returnTo=/);
 await expect(page.getByRole('menuitem',{name:'旧版管理',exact:true})).toBeVisible();
 await page.keyboard.press('Escape');
 const href=await workspace.getAttribute('href');
 expect(href).toContain('/app/#/projects/p/ai/tasks?returnTo=');
 await page.getByRole('button',{name:'更多任务入口',exact:true}).click();
 await expect(page.getByRole('menuitem',{name:'旧版创建入口',exact:true})).toBeVisible();
 await page.keyboard.press('Escape');
 await workspace.click();
  await expect(page).toHaveURL(/\/app\/#\/projects\/p\/ai\/tasks\?returnTo=/);
  await expect(page.getByRole('heading',{level:1,name:'AI 标注任务',exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'查看进度',exact:true})).toBeVisible();
  const returnLink=page.getByRole('link',{name:'返回来源',exact:true});
  await expect(returnLink).toHaveAttribute('href',/spa_handoff=1/);
});

test('Embedded AI task directory carries project context into the native cleaning workspace',async({page})=>{
  await assets(page);
  await mockTask(page);
  await page.route('**/ai-fixture*',route=>route.fulfill({contentType:'text/html',body:fixture}));
  await page.goto('/ai-fixture?vue_ai_tasks=1');
  await page.waitForFunction(()=>window.fixtureReady);
  await page.evaluate(()=>window.setPage('AI标注任务正式浏览'));
  await page.getByRole('link',{name:'清洗任务',exact:true}).click();
  await expect(page).toHaveURL(/\/app\/#\/projects\/p\/ai\/cleaning\?returnTo=/);
  await expect(page.locator('section.cleaning')).toBeVisible();
  await expect(page.getByRole('link',{name:'返回来源',exact:true})).toHaveAttribute('href',/spa_handoff=1/);
});

test('native AI task deep link opens the requested task detail and failure evidence',async({page})=>{
  await assets(page);
  await mockTask(page);
  await page.goto('/app/#/projects/p/ai/tasks?task=task-export');
  await expect(page.getByRole('dialog',{name:'AI 标注任务：进度与写操作',exact:true})).toBeVisible();
  await expect(page.getByText('失败 / 未完成素材（3）',{exact:true})).toBeVisible();
});

test('native AI return link accepts only same-origin business paths',async({page})=>{
  await assets(page);
  await mockTask(page);
  const valid='/legacy/workbench?page=%E6%A0%87%E6%B3%A8&project_id=p';
  await page.goto(`/app/#/projects/p/ai/tasks?returnTo=${encodeURIComponent(valid)}`);
  await expect(page.getByRole('link',{name:'返回来源',exact:true})).toHaveAttribute('href',valid);
  for(const bad of ['//evil.example/x','/\\\\evil.example','https://evil.example/x','javascript:alert(1)','/api/v60/projects/p','/app/#/projects/p']){
    await page.goto(`/app/#/projects/p/ai/tasks?returnTo=${encodeURIComponent(bad)}`);
    await expect(page.getByRole('link',{name:'返回来源',exact:true}),bad).toHaveCount(0);
  }
});

test('native AI task export never overrides server identity, ok=false, missing revision or jumped cursors',async({page})=>{
  type ExportMutation=(page:Record<string,unknown>,cursor:string|null)=>Record<string,unknown>;
  let mutation:ExportMutation=(page)=>page;
  await mockTask(page,null,0,null,500,undefined,(full,cursor)=>mutation(full,cursor));
  await openExport(page);
  let downloads=0;
  page.on('download',()=>{downloads++});
  const attempts:[string,ExportMutation,string][]=[
    ['ok=false',page=>({...page,ok:false}),'导出失败'],
    ['foreign project',page=>({...page,project_id:'other'}),'导出失败'],
    ['foreign task',page=>({...page,task_id:'other'}),'导出失败'],
    ['missing revision',page=>{const rest={...page};delete rest.review_revision;return rest},'导出失败'],
    ['jumped cursor',page=>({...page,next_cursor:'3'}),'导出失败'],
    ['revision changed between pages',(page,cursor)=>cursor==='2'?{...page,review_revision:8}:page,'导出失败'],
    ['no candidates but task failed',()=>({items:[],total:0,next_cursor:null,review_revision:0,
      task_error:{code:'CANDIDATES_NOT_GENERATED',message:'任务尚未生成候选结果'}}),'任务尚未生成候选结果'],
  ];
  for(const [name,next,expected] of attempts){
    mutation=next;
    await page.getByRole('button',{name:'导出全部失败记录',exact:true}).click();
    await page.getByRole('menuitem',{name:'导出 JSON',exact:true}).click();
    await expect(page.getByRole('alert').filter({hasText:expected}),name).toBeVisible();
    expect(downloads,name).toBe(0);
  }
});
