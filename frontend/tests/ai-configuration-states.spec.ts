import {test,expect,type Page} from '@playwright/test';
import {resolve} from 'node:path';

async function assets(page:Page){
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.css')?'text/css':name.endsWith('.js')?'text/javascript':'text/html'});
 });
}
const model={id:'cfg-layout',name:'隔离视觉模型',model_name:'vision-layout',provider_type:'local_openai',provider_adapter:'local_openai',enabled:true,
 base_url:'http://127.0.0.1:18000',detect_url:'http://127.0.0.1:18000/detect',api_protocol:'auto',structured_output:'auto',coordinate_contract_version:1,
 coordinate_config_revision:'rev-layout',capabilities:['detect','segment','matting'],has_api_key:true,default_for_annotation:true,
 last_test:{status:'protocol_passed',checked_at:'2026-12-23T10:00:00+08:00'},coordinate_validation:{status:'verified',reason:'隔离夹具先前已验证'}};

test('AI configuration prioritizes models/actions and moves credential and reference notes into related fields',async({page},info)=>{
 await assets(page);
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname,method=route.request().method();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.614'}});
  if(path==='/api/v35/model-configs'&&method==='GET')return route.fulfill({json:{items:[model]}});
  if(path==='/api/v35/prompt-templates'&&method==='GET')return route.fulfill({json:{items:[]}});
  return route.fulfill({status:404,json:{detail:'unhandled '+method+' '+path}});
 });
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/ai-configuration');
 const panel=page.locator('.settings-panel');
 await expect(panel.getByText('隔离视觉模型',{exact:true})).toBeVisible();
 await expect(page.locator('#workspace-page-actions .el-button')).toHaveCount(0);
 await expect(panel.getByRole('button',{name:'新增视觉模型',exact:true})).toBeVisible();
 await expect(panel.locator('.el-table').first()).toBeVisible();
 await expect(panel.getByRole('button',{name:'测试与诊断',exact:true})).toBeVisible();
 await expect(panel.getByRole('button',{name:'配置',exact:true})).toBeVisible();
 await expect(panel.getByRole('button',{name:'停用',exact:true})).toBeVisible();
 await expect(panel.getByRole('button',{name:'删除',exact:true})).toBeVisible();
 await expect(panel).toContainText('坐标已人工确认');
 await expect(page.locator('.reference-note')).toHaveCount(0);
 await expect(page.getByText('参考素材与凭据说明',{exact:true})).toHaveCount(0);
 await expect(page.getByText('通用模型的参考素材 ID 仅随任务保存，当前推理使用待标注的单张图片。凭据和删除引用保护由服务端执行。',{exact:true})).toHaveCount(0);
 await expect(page.locator('body')).not.toContainText('sk-super-secret');
 await page.screenshot({path:info.outputPath('ai-config-main-prioritized-1440x900.png'),animations:'disabled'});
 await panel.getByRole('button',{name:'配置',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'编辑视觉模型配置',exact:true});
 await expect(dialog).toBeVisible();
 await expect(dialog).toContainText('凭据由服务端托管、不回显；已冻结任务继续使用原凭据，删除引用保护由服务端执行。');
 await expect(dialog).toContainText('原凭据保留给已冻结任务');
 await expect(dialog).not.toContainText('sk-super-secret');
 await dialog.locator('details.advanced > summary').click();
 await expect(dialog.getByText('参考素材 ID 仅随任务保存；当前推理使用待标注的单张图片。',{exact:true})).toBeVisible();
 await page.screenshot({path:info.outputPath('ai-config-field-policy-notes-1440x900.png'),animations:'disabled'});
});

test('AI configuration keeps empty, permission, read failure and unavailable states distinct from verified model data',async({page})=>{
 await assets(page);
 let mode:'permission'|'read-failure'|'unavailable'|'configured'|'empty'='permission';
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname,method=route.request().method();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.614'}});
  if(path==='/api/v35/prompt-templates'&&method==='GET')return route.fulfill({json:{items:[]}});
  if(path==='/api/v35/model-configs'&&method==='GET'){
   if(mode==='permission')return route.fulfill({status:403,json:{detail:{code:'FORBIDDEN',message:'无权读取模型配置',solution:'请联系管理员授权'}}});
   if(mode==='read-failure')return route.fulfill({status:503,json:{detail:'模型配置读取失败'}});
   if(mode==='unavailable')return route.abort('failed');
   return route.fulfill({json:{items:mode==='configured'?[model]:[]}});
  }
  return route.fulfill({status:404,json:{detail:'unhandled '+method+' '+path}});
 });
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/ai-configuration');
 const panel=page.locator('.settings-panel');
 for(const failure of ['permission','read-failure','unavailable'] as const){
  if(failure!=='permission'){mode=failure;await panel.getByRole('button',{name:'刷新视觉模型',exact:true}).click()}
  await expect(panel.getByRole('alert').filter({hasText:'模型配置读取失败，请重试。'})).toBeVisible();
  await expect(panel.getByRole('row').filter({hasText:'隔离视觉模型'})).toHaveCount(0);
  await expect(panel.getByText('坐标已人工确认',{exact:true})).toHaveCount(0);
  await expect(panel.getByText('暂无视觉模型',{exact:true})).toBeVisible();
  await expect(panel.locator('.model-summary')).toHaveCount(0);
  await expect(panel.locator('.reference-note')).toHaveCount(0);
 }
 mode='configured';
 await panel.getByRole('button',{name:'刷新视觉模型',exact:true}).click();
 await expect(panel.getByText('隔离视觉模型',{exact:true})).toBeVisible();
 await expect(panel.getByRole('alert').filter({hasText:'模型配置读取失败，请重试。'})).toHaveCount(0);
 await expect(panel.locator('.el-table').first()).toBeVisible();
 mode='empty';
 await panel.getByRole('button',{name:'刷新视觉模型',exact:true}).click();
 await expect(panel.getByText('隔离视觉模型',{exact:true})).toHaveCount(0);
 await expect(panel.getByText('暂无视觉模型',{exact:true})).toBeVisible();
 await expect(panel.locator('.model-summary')).toHaveCount(0);
 await expect(panel.getByRole('alert').filter({hasText:'模型配置读取失败，请重试。'})).toHaveCount(0);
});
