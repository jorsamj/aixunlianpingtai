import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

test('corrupt rotation recovery blocks a new rotation',async({page})=>{
  let writes=0;
  await page.addInitScript(()=>sessionStorage.setItem('scenario-rotation:p','{broken'));
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',route=>{
    const request=route.request(),path=new URL(request.url()).pathname;
    if(!['GET','HEAD'].includes(request.method()))writes++;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v63/service-nodes')return route.fulfill({json:{items:[{node_id:'node-1',display_name:'节点 1',connection_mode:'agent',status:'ONLINE',token_version:2,allowed_capabilities:[],reported_capabilities:[],effective_capabilities:[]}],supported_capabilities:[]}});
    return route.fulfill({json:{ok:true,items:[]}});
  });
  await page.goto('/app/#/projects/p/nodes');
  await expect(page.getByText('轮换恢复记录损坏，失败关闭；这不证明原轮换未执行')).toBeVisible();
  await page.locator('.node-actions .el-select').click();
  await page.getByRole('option',{name:'节点 1'}).click();
  await page.getByRole('button',{name:'轮换令牌'}).click();
  await expect(page.getByText('轮换恢复记录损坏，失败关闭；这不证明原轮换未执行')).toBeVisible();
  expect(writes).toBe(0);
});
