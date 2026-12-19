import {expect, test} from '@playwright/test';
import {resolve} from 'node:path';

test('external migration preflights a scope and resumes the original task', async ({page}) => {
  await page.route('**/app/**', route => {
    const asset = new URL(route.request().url()).pathname.slice('/app/'.length) || 'index.html';
    return route.fulfill({path:resolve('../static/vue-app', asset),
      contentType:asset.endsWith('.css') ? 'text/css' : asset.endsWith('.js') ? 'text/javascript' : 'text/html'});
  });
  const prefix = '/api/v63/external-algorithm-platform';
  const taskId = 'extmigration_' + 'a'.repeat(40);
  const revision = 'b'.repeat(64);
  const product = {product_id:'p1', name:'目标算法'};
  let started = 0, retried = 0;
  const methods: string[] = [];
  await page.route('**/api/**', route => {
    const request = route.request();
    const {pathname, searchParams} = new URL(request.url());
    if (pathname === '/api/auth/session') return route.fulfill({json:{authenticated:true,user:{username:'迁移用户'}}});
    if (pathname === '/api/projects') return route.fulfill({json:[{id:'p',name:'目标项目'}]});
    if (pathname === prefix + '/config') return route.fulfill({json:{config:{mode:'external'}}});
    if (pathname === prefix + '/migration/products') {
      expect(searchParams.get('project_id')).toBe('p');
      return route.fulfill({json:{connection:{provider:'新畅联',base_url:'https://source.example.test'},items:[product]}});
    }
    if (pathname === prefix + '/migration/preflight') {
      expect(request.postDataJSON()).toEqual({product_ids:['p1']});
      return route.fulfill({json:{project_id:'p',task_id:taskId,revision,can_start:true,
        counts:{algorithms_new:1,versions_new:2,weights_to_download:2},items:[{...product,state:'NEW'}]}});
    }
    const receipt = (status: string) => ({task_id:taskId,project_id:'p',status,stage:'committed',
      result:{metadata:{versions_imported:2},weights:{downloaded:1,remaining:retried ? 0 : 1}}});
    if (pathname === prefix + '/migration/tasks') {
      expect(request.postDataJSON()).toEqual({product_ids:['p1'],revision});
      started++;
      return route.fulfill({status:202,json:receipt('PARTIAL_SUCCESS')});
    }
    if (pathname === prefix + '/migration/tasks/' + taskId) {
      methods.push(request.method());
      return route.fulfill({json:receipt(retried ? 'SUCCEEDED' : 'PARTIAL_SUCCESS')});
    }
    if (pathname === prefix + '/migration/tasks/' + taskId + '/retry') {
      expect(request.method()).toBe('POST');
      retried++;
      return route.fulfill({status:202,json:receipt('SUCCEEDED')});
    }
    return route.fulfill({status:404,json:{detail:'unexpected endpoint'}});
  });
  await page.goto('/app/#/projects/p/platform-integration');
  await page.getByRole('link',{name:'新畅联迁移',exact:true}).click();
  await expect(page.getByRole('heading',{name:'新畅联迁移',exact:true})).toHaveCount(1);
  await expect(page.getByRole('heading',{name:'新畅联迁移',level:1,exact:true})).toBeVisible();
  await expect(page.getByRole('link',{name:'返回平台对接',exact:true})).toHaveAttribute('href','#/projects/p/platform-integration');
  await expect(page.getByText('https://source.example.test',{exact:false})).toBeVisible();
  const productPicker=page.getByRole('combobox',{name:'选择算法产品'});
  await productPicker.press('ArrowDown');
  await expect(productPicker).toHaveAttribute('aria-expanded','true');
  await page.getByRole('option',{name:'目标算法 · p1'}).click();
  await page.getByRole('button',{name:'只读预检'}).click();
  await expect(page.getByText('待新增版本',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'确认迁移'}).click();
  await expect(page.getByText('部分成功',{exact:false})).toBeVisible();
  await page.reload();
  await expect(page.getByRole('heading',{name:'迁移报告'})).toBeVisible();
  await page.getByRole('button',{name:'继续原任务'}).click();
  await expect(page.getByText(taskId + ' · 完成',{exact:false})).toBeVisible();
  expect(started).toBe(1);
  expect(retried).toBe(1);
  expect(methods).toEqual(['GET']);
});
