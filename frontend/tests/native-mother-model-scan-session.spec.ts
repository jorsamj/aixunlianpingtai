import { expect, test } from '@playwright/test';
import { resolve } from 'node:path';

test('mother-model scan only restores the current provider and account receipt',async({page})=>{
  let provider='local';
  const tasks:string[]=[];
  let scanWrites=0;
  await page.addInitScript(()=>{
    sessionStorage.setItem('mother-model-scan-task','unscoped-evidence');
    sessionStorage.setItem('mother-model-scan-task:'+JSON.stringify(['local','operator','__system__','mother_models']),'local-scan');
  });
  await page.route('**/app/**',route=>{
    const name=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',name)});
  });
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider,user:{username:'operator'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
    if(path.endsWith('/discovered/scan')){scanWrites++;return route.fulfill({status:202,json:{task_id:'new-scan',status:'QUEUED'}})}
    if(path.startsWith('/api/resource-discovery/tasks/')){
      const id=path.split('/').at(-1)!;
      tasks.push(id);
      return route.fulfill({json:{task_id:id,status:'QUEUED'}});
    }
    return route.fulfill({json:{items:[],nodes:[]}});
  });
  await page.goto('/app/#/projects/p/nodes/environments');
  const tab=page.getByRole('tab',{name:'本机扫描',exact:true});
  await tab.click();
  const scan=page.getByRole('region',{name:'本机母模型扫描'});
  await expect(scan.getByRole('status')).toHaveText('中心 Worker · 等待中心 Worker');
  expect(tasks).toEqual(['local-scan']);
  provider='changlian';
  await scan.getByRole('button',{name:'扫描授权目录'}).click();
  await expect(scan.getByText('当前会话已变化，请刷新后重新打开母模型扫描。')).toBeVisible();
  expect(scanWrites).toBe(0);
  await page.reload();
  await tab.click();
  await expect(scan.getByText(/此标签页有旧版扫描或登记记录/)).toBeVisible();
  await expect(scan.getByRole('button',{name:'刷新扫描结果'})).toBeDisabled();
  expect(tasks).toEqual(['local-scan']);
  expect(await page.evaluate(()=>sessionStorage.getItem('mother-model-scan-task'))).toBe('unscoped-evidence');
});
