import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

const FULL_FIRST={epochs:250,imgsz:800,workers:12,precision:'auto',amp:true,patience:40,
  early_stopping_enabled:false,time:null,optimizer:'auto',lr0:0.01,weight_decay:0.0005,
  mosaic:1,fliplr:0.5,hsv_s:0.7,degrees:0};
const FULL_ITERATION={...FULL_FIRST};
const QUICK={epochs:30,imgsz:640,workers:12,precision:'auto',amp:true,patience:40,
  early_stopping_enabled:false,time:null,optimizer:'auto',lr0:0.01,weight_decay:0.0005,
  mosaic:1,fliplr:0.5,hsv_s:0.7,degrees:0};
const MODES={
  quick:{first:{...QUICK},iteration:{...QUICK,epochs:20},resource:{strategy:'auto',profile:'performance'}},
  full:{first:{...FULL_FIRST},iteration:{...FULL_ITERATION},resource:{strategy:'auto',profile:'performance'}},
  complex:{first:{...QUICK,epochs:250,imgsz:800},iteration:{...QUICK,epochs:150,imgsz:800},resource:{strategy:'auto',profile:'performance'}},
};

async function serve(page:any){
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
}

test('an administrator edits and saves the platform training policy',async({page})=>{
 await serve(page);
 let saved:any=null;
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'管理员'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/training-presets'&&route.request().method()==='GET')
   return route.fulfill({json:{ok:true,can_edit:true,actor:'管理员',
    config:{schema_version:2,revision:'3',updated_at:'2026-12-06T10:00:00Z',updated_by:'管理员',modes:MODES},
    defaults:{schema_version:2,revision:0,updated_at:'',updated_by:'',modes:MODES}}});
  if(path==='/api/training-presets'&&route.request().method()==='PUT'){
   saved=route.request().postDataJSON();
   const modes=JSON.parse(JSON.stringify(saved.modes));
   return route.fulfill({json:{ok:true,config:{schema_version:2,revision:'4',
    updated_at:'2026-12-06T10:05:00Z',updated_by:'管理员',modes}}});
  }
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/training-presets');
 await expect(page.locator('.preset-page h1')).toHaveCount(0);
  await expect(page.getByRole('banner').getByRole('heading',{name:'训练策略',exact:true})).toHaveCount(1);
  await expect(page.getByText('版本 3', {exact: true})).toBeVisible();
  await expect(page.getByText('管理员：可维护全局策略',{exact:true})).toBeVisible();
  await expect(page.getByText('更新于 2026-12-06 18:00',{exact:true})).toBeVisible();
 await page.getByRole('tab',{name:'快速训练',exact:true}).click();
 const firstStage=page.locator('[aria-label="快速训练 · 首次训练"]');
 await expect(firstStage).toBeVisible();
 const epochs=firstStage.locator('.preset-field').filter({hasText:'Epochs'}).locator('input');
 await epochs.fill('33');
 await epochs.blur();
 await expect(page.getByText('有未保存的修改')).toBeVisible();
 await page.getByRole('button',{name:'保存训练策略',exact:true}).click();
 await expect(page.getByText('训练策略已保存；新创建的任务将使用该版本。')).toBeVisible();
 await page.setViewportSize({width:1440,height:900});
 await page.screenshot({path:'../test-results/vue-catalog/training-presets-1440x900.png',fullPage:true,animations:'disabled'});
 expect(saved.expected_revision).toBe(3);
 expect(saved.modes.quick.first.epochs).toBe(33);
  await expect(page.getByText('版本 4', {exact: true})).toBeVisible();
});

test('a read-only account sees the policy but cannot save it',async({page})=>{
 await serve(page);
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'访客'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/training-presets')return route.fulfill({json:{ok:true,can_edit:false,actor:'访客',
   config:{schema_version:2,revision:'7',updated_at:'',updated_by:'',modes:MODES},
   defaults:{schema_version:2,revision:0,updated_at:'',updated_by:'',modes:MODES}}});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/training-presets');
 await expect(page.getByText('当前账号可查看全局策略，个人训练参数在创建任务中配置',{exact:true})).toBeVisible();
 await expect(page.getByRole('button',{name:'保存训练策略',exact:true})).toBeDisabled();
 await expect(page.getByRole('button',{name:'恢复平台默认值',exact:true})).toBeDisabled();
});

test('global policy permission waits for the server and is not misreported as read-only after a failed read',async({page})=>{
 await serve(page);
 let release!:()=>void;
 const held=new Promise<void>(resolve=>{release=resolve});
 let state='held';
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'普通用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/training-presets'){
   if(state==='held'){await held;return route.fulfill({json:{ok:true,can_edit:false,actor:'普通用户',
    config:{schema_version:2,revision:'7',updated_at:'',updated_by:'',modes:MODES},
    defaults:{schema_version:2,revision:0,updated_at:'',updated_by:'',modes:MODES}}})}
   if(state==='failed')return route.fulfill({status:503,json:{detail:'策略读取暂不可用'}});
  }
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/training-presets');
 await expect(page.getByText('正在核验配置权限',{exact:true})).toBeVisible();
 await expect(page.getByText(/当前账号可查看全局策略/)).toHaveCount(0);
 state='ready';release();
 await expect(page.getByText('当前账号可查看全局策略，个人训练参数在创建任务中配置',{exact:true})).toBeVisible();
 state='failed';
 await page.getByRole('button',{name:'刷新',exact:true}).click();
 await expect(page.getByRole('alert').filter({hasText:'策略读取暂不可用'})).toBeVisible();
 await expect(page.getByText('配置权限待核验',{exact:true})).toBeVisible();
 await expect(page.getByText(/当前账号可查看全局策略/)).toHaveCount(0);
 await expect(page.getByRole('button',{name:'保存训练策略',exact:true})).toBeDisabled();
});

test('a concurrent administrator change is reported instead of overwritten',async({page})=>{
 await serve(page);
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'管理员'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/training-presets'&&route.request().method()==='GET')
   return route.fulfill({json:{ok:true,can_edit:true,actor:'管理员',
    config:{schema_version:2,revision:'3',updated_at:'',updated_by:'',modes:MODES},
    defaults:{schema_version:2,revision:0,updated_at:'',updated_by:'',modes:MODES}}});
  if(path==='/api/training-presets'&&route.request().method()==='PUT')
   return route.fulfill({status:409,json:{detail:'训练策略已被其他管理员修改，请刷新后重试'}});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/training-presets');
 await page.getByRole('tab',{name:'快速训练',exact:true}).click();
 const firstStage=page.locator('[aria-label="快速训练 · 首次训练"]');
 const epochs=firstStage.locator('.preset-field').filter({hasText:'Epochs'}).locator('input');
 await epochs.fill('31');
 await epochs.blur();
 await page.getByRole('button',{name:'保存训练策略',exact:true}).click();
 await expect(page.getByText(/其他管理员修改/).first()).toBeVisible();
 await expect(page.getByRole('button',{name:'重新读取',exact:true})).toBeVisible();
});
