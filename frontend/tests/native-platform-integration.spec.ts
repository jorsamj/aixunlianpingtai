import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

test('platform integration is grouped into overview, sync, publish and diagnostics',async({page})=>{
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/v63/external-algorithm-platform/config')return route.fulfill({json:{ok:true,config:{
   provider:'CHANG_LIAN',provider_name:'新畅联',base_url:'https://external.invalid',mode:'manual',
   enabled:true,sync_enabled:false,publish_enabled:false,last_synced_at:'2026-12-06T00:00:00Z',endpoints:{},
  }}});
  if(path==='/api/v64/external-publish/config')return route.fulfill({json:{ok:true,config:{
   revision:1,mapping_diagnostics:{},storage_sources:[],targets:{},
  }}});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/platform-integration');
 const headings=page.locator('h2.platform-group');
 await expect(headings).toHaveText(['对接概览与连接','同步设置','发布配置','高级诊断']);
 // Advanced technical material stays available but is grouped under diagnostics.
 const diagnostics=page.locator('h2.platform-group').nth(3).locator('xpath=following-sibling::*[1]');
 await expect(diagnostics).toHaveAttribute('aria-label','平台联调诊断');
 await expect(diagnostics.getByRole('button',{name:'测试已保存连接',exact:true})).toBeVisible();
 await expect(diagnostics.getByRole('button',{name:'读取联调诊断',exact:true})).toBeVisible();
 // Connection tests/diagnostics live in 高级诊断, not in the sync business flow.
 await expect(page.locator('[aria-label="平台测试与同步"]').getByRole('button',{name:'测试已保存连接'})).toHaveCount(0);
 const endpoints=page.locator('[aria-label="平台接口路径配置"]');
 await expect(endpoints).toBeAttached();
 await expect(page.getByRole('heading',{name:'平台接口路径',exact:true})).toBeVisible();
});
