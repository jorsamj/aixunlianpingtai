import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

test('scene detail shows authoritative detections and result image',async({page},info)=>{
  const task={task_id:'task-1',status:'SUCCEEDED',model_name:'模型 A',input_image_url:'/api/v61/projects/p/deployment-tests/task-1/input',
    detection_batch:{batch_id:'batch-1',item_index:0,item_total:1,side:'A'}};
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v61/projects/p/deployment-tests')return route.fulfill({json:{ok:true,project_id:'p',items:[task],next_cursor:''}});
    if(path==='/api/v61/projects/p/deployment-tests/task-1')return route.fulfill({json:{...task,result:{image_url:'/api/v61/projects/p/deployment-tests/task-1/result',detections:[{label:'smoke',confidence:.91,x1:5,y1:6,x2:50,y2:60}]}}});
    return route.fulfill({json:{ok:true,items:[]}});
  });
  await page.goto('/app/#/projects/p/scenario-validation');
  await expect(page.getByRole('row').filter({hasText:'task-1'})).toBeVisible();
  await expect(page.getByRole('row').filter({hasText:'task-1'})).toContainText('已完成');
  await page.setViewportSize({width:1280,height:720});
  await page.screenshot({path:info.outputPath('scenario-validation-table-1280x720.png'),animations:'disabled'});
  await page.getByRole('button',{name:'详情'}).click();
  const drawer=page.getByRole('dialog',{name:'场景检测详情'});
  await expect(drawer).toBeVisible();
  await expect(drawer.getByText('检测明细（1）')).toBeVisible();
  await expect(drawer).toContainText('smoke');
  await expect(drawer).toContainText('91.0%');
  await expect(drawer).toContainText('[5, 6, 50, 60]');
  await expect(drawer.getByRole('img',{name:'场景检测结果图'})).toHaveAttribute('src','/api/v61/projects/p/deployment-tests/task-1/result');
});
