import {expect,test,type Page} from '@playwright/test';
import {resolve} from 'node:path';

async function assets(page:Page){
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  if(name.includes('..'))throw new Error('unsafe fixture asset');
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.css')?'text/css':name.endsWith('.js')?'text/javascript':'text/html'});
 });
}

const activeTask={id:'task-1',task_id:'task-1',project_id:'p',operation:'AUDIT_LABEL_INTEGRITY',status:'RUNNING',total:4,processed:1,succeeded:1,failed:0};

async function mockAudit(page:Page,readTask:(count:number)=>unknown){
 await assets(page);
 let reads=0;
 await page.route('**/api/**',async route=>{
  const url=new URL(route.request().url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'operator'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'工程项目'}]});
  if(path.endsWith('/labels')&&route.request().method()==='GET')return route.fulfill({json:{ok:true,items:[],governance:[]}});
  if(path==='/api/v62/projects/p/material-batches')return route.fulfill({json:{items:[activeTask],next_cursor:null}});
  if(path==='/api/v62/projects/p/material-batches/task-1')return route.fulfill({json:readTask(++reads)});
  if(path.endsWith('/task-1/issues'))return route.fulfill({json:{
   groups:[],repair_defaults:{},summary:{scanned_images:4,affected_images:0,issue_count:0},
  }});
  return route.fulfill({status:404,json:{detail:'unexpected fixture request: '+path}});
 });
 await page.goto('/app/#/projects/p/labels?tab=audit');
 await expect(page.getByRole('heading',{name:'标签完整性',exact:true})).toBeVisible();
 return ()=>reads;
}

test('label audit tracks server counts, slows while hidden and stops after terminal status',async({page})=>{
 const count=await mockAudit(page,index=>{
  if(index===1)return activeTask;
  if(index===2)return {...activeTask,processed:3,succeeded:3};
  return {...activeTask,status:'SUCCEEDED',processed:4,succeeded:4};
 });
 await expect(page.getByRole('progressbar')).toHaveAttribute('aria-valuenow','25');
 await page.evaluate(()=>{
  Object.defineProperty(document,'hidden',{configurable:true,value:true});
  document.dispatchEvent(new Event('visibilitychange'));
 });
 await page.waitForTimeout(3200);
 expect(count()).toBe(0);
 await page.evaluate(()=>{
  Object.defineProperty(document,'hidden',{configurable:true,value:false});
  document.dispatchEvent(new Event('visibilitychange'));
 });
 await expect(page.getByRole('progressbar')).toHaveAttribute('aria-valuenow','75');
 await page.waitForTimeout(3200);
 expect(count()).toBe(3);
 await expect(page.locator('.audit-task strong')).toContainText('已完成');
 await expect(page.getByText('已审计 4 张',{exact:false})).toBeVisible();
 await page.waitForTimeout(3200);
 expect(count()).toBe(3);
});

test('label audit shows indeterminate progress when the service has no total',async({page})=>{
 await mockAudit(page,()=>({...activeTask,total:null,processed:undefined}));
 await expect(page.getByRole('progressbar',{name:'任务进度待服务端提供'})).toHaveAttribute('aria-valuetext','进度未知');
 await expect(page.getByText('处理数量待服务端提供')).toBeVisible();
 await expect(page.locator('.el-progress')).toHaveCount(0);
});
