import {expect,test,type Page} from '@playwright/test';
import {resolve} from 'node:path';

async function serveSpa(page:Page){
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
}

const asset={asset_id:'pt_'+'a'.repeat(24),file_name:'yolo11n-verified.pt',name:'已校验母模型甲',sha256:'b'.repeat(64),
 size_bytes:5600000,validation_status:'VERIFIED',validation_error:'',trainable:true};
const inventory={node_id:'node-a',display_name:'训练节点A',online:true,install_available:true,items:[]};
const installation={task_id:'minstall_1',asset_id:asset.asset_id,node_id:'node-a',status:'QUEUED',stage:'排队中',
 progress:0,created_at:'2026-12-06T00:00:00Z',installed:false};

function mock(page:Page,{installable=true,installations=[installation] as any[]}={}){
 const calls:{path:string;body:any}[]=[];
 return {calls,mock:page.route('**/api/**',async route=>{
  const request=route.request(),path=new URL(request.url()).pathname;
  if(request.method()!=='GET')calls.push({path,body:request.postDataJSON?.()});
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v63/base-models/assets')return route.fulfill({json:{items:[asset]}});
  if(path==='/api/v62/training-devices')return route.fulfill({json:{ok:true,python_executable:'/usr/bin/python3',
   torch_version:'2.12.1',ultralytics_version:'8.4.127',cuda_version:null,cuda_available:false,gpus:[],
   cpu_name:'隔离 CPU',recommended:'auto',work_dir:'/srv/train',conda_env:'/opt/conda/envs/train',
   weights_dir:'/srv/weights',datasets_dir:'/srv/datasets',runs_dir:'/srv/runs',probed_at:'2026-12-06T09:00:00Z'}});
  if(path==='/api/v63/base-models/node-inventory')return route.fulfill({json:{items:[{...inventory,install_available:installable}]}});
  if(path==='/api/v63/base-models/installations')return route.fulfill({json:{items:installations,next_cursor:null}});
  if(path.endsWith('/install'))return route.fulfill({status:202,json:{ok:true,deduplicated:false,task_id:'minstall_2',status:'QUEUED'}});
  if(path.endsWith('/cancel'))return route.fulfill({json:{ok:true,task_id:'minstall_1'}});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 })};
}

test('training environment page cancels a queued mother-model installation explicitly',async({page})=>{
 await serveSpa(page);
 const {calls}=mock(page);
 await page.goto('/app/#/projects/p/nodes/environments');
 await expect(page.getByRole('heading',{name:'母模型安装任务',exact:true})).toBeVisible();
 await expect(page.getByLabel('选择母模型资产').first()).toBeVisible();
 await page.locator('.install-controls .el-select').nth(0).click();
 await page.getByRole('option',{name:/已校验母模型甲/}).click();
 await page.locator('.install-controls .el-select').nth(1).click();
 await page.getByRole('option',{name:/训练节点A/}).click();
 await page.getByRole('button',{name:'安装到节点',exact:true}).click();
 await expect.poll(()=>calls.filter(call=>call.path.endsWith('/install'))).toHaveLength(1);
 expect(calls.find(call=>call.path.endsWith('/install'))?.body).toEqual({node_id:'node-a'});
 await expect(page.getByText(/安装任务已提交/).first()).toBeVisible();
 await page.getByRole('button',{name:'取消',exact:true}).first().click();
 await page.getByRole('button',{name:'取消任务',exact:true}).click();
 await expect.poll(()=>calls.filter(call=>call.path.endsWith('/cancel'))).toHaveLength(1);
 expect(calls.find(call=>call.path.endsWith('/cancel'))?.path).toBe('/api/v63/base-models/installations/minstall_1/cancel');
 await expect(page.getByText(/已请求取消安装任务 minstall_1/).first()).toBeVisible();
});

test('training environment shows the real probed directories and timestamp',async({page})=>{
 await serveSpa(page);
 mock(page);
 await page.goto('/app/#/projects/p/nodes/environments');
 await page.getByRole('button',{name:'读取训练环境',exact:true}).click();
 await expect(page.getByText('/srv/weights')).toBeVisible();
 await expect(page.getByText('/srv/datasets')).toBeVisible();
 await expect(page.getByText('/srv/train')).toBeVisible();
 await expect(page.getByText('/opt/conda/envs/train')).toBeVisible();
 await expect(page.getByText('8.4.127')).toBeVisible();
 await expect(page.getByText('最近探测')).toBeVisible();
 await page.setViewportSize({width:1440,height:900});
 await page.screenshot({path:'../test-results/vue-catalog/training-environment-probe-1440x900.png',fullPage:true,animations:'disabled'});
});

test('a node without install capability disables installation with the real reason',async({page})=>{
 await serveSpa(page);
 mock(page,{installable:false,installations:[]});
 await page.goto('/app/#/projects/p/nodes/environments');
 await expect(page.getByText(/安装不可用：在线 Agent 未启用模型安装能力/)).toBeVisible();
 await expect(page.getByRole('button',{name:'安装到节点',exact:true})).toBeDisabled();
 await expect(page.getByRole('button',{name:'取消',exact:true})).toHaveCount(0);
});
