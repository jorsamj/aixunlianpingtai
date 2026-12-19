import {expect, test} from '@playwright/test';
import {resolve} from 'node:path';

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
