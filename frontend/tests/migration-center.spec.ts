import {chromium, expect, test} from '@playwright/test';
import {resolve} from 'node:path';
import {writeFileSync} from 'node:fs';

test('migration center keeps task truth legible and collapses raw report JSON', async ({page}) => {
  await page.route('**/app/**', route => {
    const asset = new URL(route.request().url()).pathname.slice('/app/'.length) || 'index.html';
    return route.fulfill({path:resolve('../static/vue-app', asset),
      contentType:asset.endsWith('.css') ? 'text/css' : asset.endsWith('.js') ? 'text/javascript' : 'text/html'});
  });
  await page.addInitScript(() => localStorage.setItem('migration-center-task:p', 'mig-1'));
  const taskId = 'mig-1';
  await page.route('**/api/**', route => {
    const {pathname} = new URL(route.request().url());
    if (pathname === '/api/auth/session') return route.fulfill({json:{authenticated:true,user:{username:'迁移用户'}}});
    if (pathname === '/api/projects') return route.fulfill({json:[{id:'p',name:'目标项目'}]});
    if (pathname === '/api/v63/migration-center/scan') return route.fulfill({json:{
      project_count:2,totals:{'algorithms.algorithms':3,'storage.sources':2,'materials.materials':120,'annotations.annotations':45,'materials.negative_pool_members':6},
      projects:[{project_id:'p',status:'ready',counts:{'materials.materials':120,'annotations.annotations':45,'materials.negative_pool_members':6}}],
      truncated:false}});
    if (pathname === '/api/v63/migration-center/config') return route.fulfill({json:{configured:true,scheme:'postgres'}});
    if (pathname === '/api/v63/migration-center/preflight') return route.fulfill({json:{reachable:true,configured:true,schemas:{algorithm:true,storage:true,u3:true}}});
    if (pathname === '/api/v63/migration-center/tasks') return route.fulfill({status:202,json:{task:{task_id:taskId}}});
    if (pathname === '/api/v63/migration-center/tasks/' + taskId) return route.fulfill({json:{
      task:{status:'FAILED',stage:'committed',progress:100,error:'隔离迁移失败原因'},
      report:{ok:false,failed:{p:'隔离失败项目'},acceptance:{projects_completed:1,projects_failed:1,u1_verified:true,u3_verified:false,storage_verified:false}}}});
    return route.fulfill({status:404,json:{detail:'unexpected endpoint'}});
  });
  await page.setViewportSize({width:1280,height:720});
  await page.goto('/app/#/projects/p/migration-center');
  await expect(page.getByRole('heading',{name:'历史数据迁移中心',exact:true})).toBeVisible();
  await expect(page.locator('.cards')).toContainText('120');
  await expect(page.locator('.task-state')).toHaveText('失败');
  await expect(page.locator('.task-meta')).toContainText('mig-1');
  const report = page.locator('.report-details');
  await expect(report.getByText('完整验收报告（JSON）')).toBeVisible();
  await expect(report.locator('pre')).toBeHidden();
  await report.getByText('完整验收报告（JSON）').click();
  await expect(report.locator('pre')).toBeVisible();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await page.screenshot({path:'../test-results/vue-catalog/migration-center-1280x720.png',fullPage:true,animations:'disabled'});
});

test('migration center shows target state before cards, gates starts on configured true and explains domain errors', async ({page}) => {
  await page.route('**/app/**', route => {
    const asset = new URL(route.request().url()).pathname.slice('/app/'.length) || 'index.html';
    return route.fulfill({path:resolve('../static/vue-app', asset),contentType:asset.endsWith('.css')?'text/css':asset.endsWith('.js')?'text/javascript':'text/html'});
  });
  let scanRelease!:()=>void, configRelease!:()=>void;
  const scanGate=new Promise<void>(done=>scanRelease=done),configGate=new Promise<void>(done=>configRelease=done);
  let scanPending=true,configMode='pending';
  let scanCalls=0, taskPosts:any[]=[], confirmMessage='';
  const scanResult={project_count:3,totals:{'algorithms.algorithms':0,'storage.sources':2,'materials.materials':120,'annotations.annotations':0,'materials.negative_pool_members':0},truncated:false,projects:[
    {project_id:'ready-project',status:'READY',counts:{'materials.materials':120,'annotations.annotations':0,'materials.negative_pool_members':0}},
    {project_id:'unreadable-project',status:'UNREADABLE',error:'sqlite3.OperationalError: NOT NULL constraint failed: materials.filename',counts:{}},
    {project_id:'unknown-project',status:'CUSTOM_STATUS',counts:{}},
  ]};
  await page.route('**/api/**',async route=>{
    const request=route.request(),pathname=new URL(request.url()).pathname,method=request.method();
    if(pathname==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'迁移用户'}}});
    if(pathname==='/api/projects')return route.fulfill({json:[{id:'p',name:'目标项目'}]});
    if(pathname==='/api/v63/migration-center/scan'){scanCalls++;if(scanPending)await scanGate;return route.fulfill({json:scanResult});}
    if(pathname==='/api/v63/migration-center/config'){
      if(configMode==='pending')await configGate;
      if(scanPending&&configMode==='pending')scanPending=false;
      if(configMode==='fail')return route.fulfill({status:503,json:{detail:'隔离 PostgreSQL DSN 无法解析'}});
      return route.fulfill({json:{configured:configMode==='configured',scheme:'postgres'}});
    }
    if(pathname==='/api/v63/migration-center/preflight')return route.fulfill({json:{reachable:true,configured:false,schemas:{algorithm:false,storage:false,u3:false}}});
    if(pathname==='/api/v63/migration-center/tasks'){
      if(method==='POST'){taskPosts.push(request.postDataJSON());return route.fulfill({status:202,json:{task:{task_id:'mig-created'}}})}
      return route.fulfill({status:404,json:{detail:'unexpected task read'}});
    }
    if(pathname==='/api/v63/migration-center/tasks/mig-created')return route.fulfill({json:{task:{status:'SUCCEEDED',stage:'done',progress:100},report:{ok:true,failed:{},acceptance:{projects_completed:3,projects_failed:0,u1_verified:true,u3_verified:true,storage_verified:true}}}});
    if(pathname==='/api/v63/migration-center/tasks/mig-old')return route.fulfill({json:{task:{status:'FAILED',stage:'committed',progress:100,error:'隔离迁移失败原因'},report:{ok:false,failed:{p:'隔离失败项目'},acceptance:{projects_completed:1,projects_failed:1,u1_verified:true,u3_verified:false,storage_verified:false}}}});
    return route.fulfill({status:404,json:{detail:'unexpected endpoint'}});
  });
  await page.setViewportSize({width:1280,height:720});
  await page.goto('/app/#/projects/p/migration-center');
  const target=page.locator('.migration-target');
  await expect(target).toContainText('迁移目标状态未读取');
  await expect(target).toContainText('尚未读取迁移目标状态');
  await expect(page.locator('.cards article strong')).toHaveText(Array(6).fill('未读取'));
  await expect(page.getByRole('button',{name:'开始迁移',exact:true})).toBeDisabled();
  configMode='unconfigured';scanPending=false;configRelease();scanRelease();
  await expect(target).toContainText('迁移目标未配置');
  await expect(target).toContainText('迁移目标未配置，可先扫描历史数据。');
  await expect(page.getByRole('button',{name:'检查迁移目标',exact:true})).toHaveClass(/el-button--primary/);
  await expect(page.getByRole('button',{name:'扫描历史数据',exact:true})).toBeEnabled();
  await expect(page.getByRole('button',{name:'开始迁移',exact:true})).toBeDisabled();
  expect(scanCalls).toBeGreaterThan(0);
  const beforeRescan=scanCalls;await page.getByRole('button',{name:'扫描历史数据',exact:true}).click();await expect.poll(()=>scanCalls).toBeGreaterThan(beforeRescan);
  await page.getByRole('button',{name:'开始迁移',exact:true}).evaluate(element=>element.click());
  expect(taskPosts).toEqual([]);
  await expect(page.locator('.cards article').filter({hasText:'算法'}).locator('strong')).toHaveText('0');
  await expect(page.locator('.cards article').filter({hasText:'正式标注'}).locator('strong')).toHaveText('0');
  await expect(page.locator('.cards article').filter({hasText:'素材'}).locator('strong')).toHaveText('120');
  const unreadable=page.locator('.el-table__row').filter({hasText:'unreadable-project'});
  const ready=page.locator('.el-table__row').filter({hasText:'ready-project'});
  const unknown=page.locator('.el-table__row').filter({hasText:'unknown-project'});
  await expect(unreadable.locator('.domain-status')).toHaveText('无法读取');
  await expect(ready.locator('.domain-status')).toHaveText('可读取');
  await expect(unknown.locator('.domain-status')).toHaveText('CUSTOM_STATUS');
  await expect(unreadable).toContainText('数据缺少必填字段。');
  await expect(unreadable.locator('pre')).toBeHidden();
  await unreadable.getByText('数据缺少必填字段。',{exact:true}).click();
  await expect(unreadable.locator('pre')).toContainText('NOT NULL constraint failed');
  expect(await unreadable.locator('.domain-status').evaluate(element=>getComputedStyle(element).whiteSpace)).toBe('nowrap');
  await expect(ready.locator('td').nth(2)).toHaveText('120');
  await expect(ready.locator('td').nth(3)).toHaveText('0');
  await expect(unreadable.locator('td').nth(2)).toHaveText('—');
  await page.screenshot({path:'../test-results/vue-catalog/migration-center-unconfigured-1280x720.png',fullPage:true,animations:'disabled'});

  configMode='fail';await page.reload();
  await expect(page.locator('.migration-target')).toContainText('迁移目标状态读取失败');
  await expect(page.locator('.migration-target')).toContainText('迁移目标状态读取失败，请先检查迁移目标后重试。');
  await expect(page.locator('.migration-target')).toContainText('原始错误');
  await expect(page.getByRole('button',{name:'开始迁移',exact:true})).toBeDisabled();

  await page.evaluate(()=>localStorage.setItem('migration-center-task:p','mig-old'));
  configMode='unconfigured';await page.reload();
  await expect(page.locator('.task-state')).toHaveText('失败',{timeout:10000});
  await expect(page.getByRole('button',{name:'下载验收报告',exact:true})).toBeEnabled();
  await expect(page.getByRole('button',{name:'继续迁移（保留已完成项目）',exact:true})).toBeDisabled();
  await expect(page.getByRole('button',{name:'重试失败项（1）',exact:true})).toBeDisabled();
  const download=page.waitForEvent('download');
  await page.getByRole('button',{name:'下载验收报告',exact:true}).click();
  expect((await download).suggestedFilename()).toBe('migration-report-mig-old.json');
  expect(taskPosts).toEqual([]);

  await page.evaluate(()=>localStorage.removeItem('migration-center-task:p'));
  configMode='configured';await page.reload();
  await expect(page.locator('.migration-target')).toContainText('迁移目标已配置');
  await expect(page.getByRole('button',{name:'开始迁移',exact:true})).toBeEnabled();
  await expect(page.getByRole('button',{name:'开始迁移',exact:true})).toHaveClass(/el-button--primary/);
  page.once('dialog',dialog=>{confirmMessage=dialog.message();void dialog.accept();});
  const createRequest=page.waitForRequest(request=>request.method()==='POST'&&new URL(request.url()).pathname==='/api/v63/migration-center/tasks');
  await page.getByRole('button',{name:'开始迁移',exact:true}).click();
  await createRequest;
  expect(confirmMessage).toBe('确认创建历史数据迁移任务？原始 SQLite 与文件不会被删除。');
  expect(taskPosts).toEqual([{project_ids:[]}]);
  await expect(page.locator('.task-state')).toHaveText('已完成',{timeout:10000});
});

test('migration center keeps unconfigured reason and actions together in the first viewport at real Chrome 150 percent zoom', async ({}, info) => {
  test.setTimeout(60_000);
  const directory=info.outputPath('profile');
  const context=await chromium.launchPersistentContext(directory,{channel:'chrome',viewport:{width:1280,height:720}});
  try{
    const page=context.pages()[0];
    const settings=await context.newPage();
    await settings.goto('chrome://settings/appearance',{waitUntil:'domcontentloaded'});
    await settings.evaluate(value=>chrome.settingsPrivate.setDefaultZoom(value),1.5);
    await expect.poll(()=>page.evaluate(()=>devicePixelRatio)).toBe(1.5);
    await expect.poll(async()=>Math.abs(await page.evaluate(()=>innerWidth)-1280/1.5)).toBeLessThan(1);
    await page.route('**/app/**',route=>{const asset=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';return route.fulfill({path:resolve('../static/vue-app',asset),contentType:asset.endsWith('.css')?'text/css':asset.endsWith('.js')?'text/javascript':'text/html'});});
    await page.route('**/api/**',route=>{
      const pathname=new URL(route.request().url()).pathname;
      if(pathname==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'迁移用户'}}});
      if(pathname==='/api/projects')return route.fulfill({json:[{id:'p',name:'目标项目'}]});
      if(pathname==='/api/v63/migration-center/scan')return route.fulfill({json:{project_count:1,totals:{'materials.materials':0,'annotations.annotations':0},projects:[{project_id:'p',status:'UNREADABLE',error:'sqlite3.OperationalError: NOT NULL constraint failed: materials.filename',counts:{}}],truncated:false}});
      if(pathname==='/api/v63/migration-center/config')return route.fulfill({json:{configured:false,scheme:'postgres'}});
      if(pathname==='/api/v63/migration-center/preflight')return route.fulfill({json:{reachable:false,configured:false,error:'未配置合法的 PostgreSQL DSN'}});
      return route.fulfill({status:404,json:{detail:'unexpected endpoint'}});
    });
    await page.goto('/app/#/projects/p/migration-center');
    await expect(page.locator('.migration-target')).toContainText('迁移目标未配置，可先扫描历史数据。',{timeout:30000});
    await expect(page.locator('.el-table__row .domain-status')).toHaveText('无法读取');
    const geometry=await page.evaluate(()=>{
      const rect=element=>{const value=element.getBoundingClientRect();return {top:value.top,bottom:value.bottom,left:value.left,right:value.right}};
      const target=document.querySelector('.migration-target'),reason=document.querySelector('.target-reason'),cards=document.querySelector('.cards');
      const buttons=[...document.querySelectorAll('.migration-center header .actions button')].map(button=>({text:button.textContent?.trim(),disabled:button.disabled,primary:button.classList.contains('el-button--primary'),rect:rect(button)}));
      return {innerWidth,innerHeight,dpr:devicePixelRatio,scrollWidth:document.documentElement.scrollWidth,target:rect(target),reason:rect(reason),cards:rect(cards),buttons,statusWord:{text:document.querySelector('.domain-status')?.textContent,rect:rect(document.querySelector('.domain-status')),whiteSpace:getComputedStyle(document.querySelector('.domain-status')).whiteSpace}};
    });
    expect(geometry.dpr).toBe(1.5);expect(geometry.innerWidth).toBe(853);expect(geometry.innerHeight).toBe(480);
    expect(geometry.scrollWidth).toBeLessThanOrEqual(geometry.innerWidth+1);
    expect(geometry.target.top).toBeGreaterThanOrEqual(0);expect(geometry.reason.bottom).toBeLessThanOrEqual(geometry.innerHeight);
    expect(geometry.target.bottom).toBeLessThanOrEqual(geometry.innerHeight);expect(geometry.target.top).toBeLessThan(geometry.cards.top);
    for(const button of geometry.buttons){expect(button.rect.top).toBeGreaterThanOrEqual(0);expect(button.rect.bottom).toBeLessThanOrEqual(geometry.innerHeight);}
    expect(geometry.buttons.find(button=>button.text==='检查迁移目标').primary).toBe(true);
    expect(geometry.buttons.find(button=>button.text==='开始迁移').disabled).toBe(true);
    expect(geometry.buttons.find(button=>button.text==='扫描历史数据').disabled).toBe(false);
    expect(geometry.statusWord.whiteSpace).toBe('nowrap');
    writeFileSync(info.outputPath('migration-center-unconfigured-150pct-geometry.json'),JSON.stringify(geometry,null,2));
    await page.screenshot({path:info.outputPath('migration-center-unconfigured-150pct-1280x720.png'),animations:'disabled'});
  }finally{await context.close();}
});
