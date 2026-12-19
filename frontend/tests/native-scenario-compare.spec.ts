import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

test('A/B comparison stays within one detection batch and distinguishes failed sides',async({page})=>{
  const tasks=[
    {task_id:'task-a',status:'SUCCEEDED',model_name:'模型 A',detection_batch:{batch_id:'batch-1',item_index:0,item_total:2,side:'A'}},
    {task_id:'task-b',status:'SUCCEEDED',model_name:'模型 B',detection_batch:{batch_id:'batch-1',item_index:0,item_total:2,side:'B'}},
    {task_id:'task-c',status:'SUCCEEDED',model_name:'模型 A',detection_batch:{batch_id:'batch-1',item_index:1,item_total:2,side:'A'}},
    {task_id:'task-d',status:'SUCCEEDED',model_name:'模型 B',detection_batch:{batch_id:'batch-1',item_index:1,item_total:2,side:'B'}},
    {task_id:'task-e',status:'SUCCEEDED',model_name:'模型 A',detection_batch:{batch_id:'batch-3',item_index:0,item_total:1,side:'A'}},
    {task_id:'task-f',status:'FAILED',model_name:'模型 B',detection_batch:{batch_id:'batch-3',item_index:0,item_total:1,side:'B'}},
  ];
  const detail=(index:number,detections:Record<string,unknown>[])=>({...tasks[index],input_image_url:`/api/v61/projects/p/deployment-tests/${tasks[index].task_id}/input`,result:{image_url:`/api/v61/projects/p/deployment-tests/${tasks[index].task_id}/result`,detections}});
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v61/projects/p/deployment-tests')return route.fulfill({json:{ok:true,project_id:'p',items:tasks,next_cursor:''}});
    if(path.endsWith('/result'))return route.fulfill({contentType:'image/png',body:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+nmZcAAAAASUVORK5CYII=','base64')});
    if(path.endsWith('/input'))return route.fulfill({contentType:'image/png',body:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+nmZcAAAAASUVORK5CYII=','base64')});
    if(path==='/api/v61/projects/p/deployment-tests/task-a')return route.fulfill({json:detail(0,[{label:'smoke',confidence:.91,x1:5,y1:6,x2:50,y2:60}])});
    if(path==='/api/v61/projects/p/deployment-tests/task-b')return route.fulfill({json:detail(1,[{label:'fire',confidence:.82,x1:8,y1:9,x2:55,y2:66},{label:'smoke',confidence:.74,x1:20,y1:21,x2:70,y2:72}])});
    if(path==='/api/v61/projects/p/deployment-tests/task-c')return route.fulfill({json:detail(2,[{label:'person',confidence:.7,x1:1,y1:2,x2:30,y2:40}])});
    if(path==='/api/v61/projects/p/deployment-tests/task-d')return route.fulfill({json:detail(3,[{label:'person',confidence:.66,x1:2,y1:3,x2:31,y2:41}])});
    if(path==='/api/v61/projects/p/deployment-tests/task-e')return route.fulfill({json:detail(4,[{label:'person',confidence:.7,x1:1,y1:2,x2:30,y2:40}])});
    if(path==='/api/v61/projects/p/deployment-tests/task-f')return route.fulfill({json:{...tasks[5],error:'推理失败'}});
    return route.fulfill({json:{ok:true,items:[]}});
  });
  await page.goto('/app/#/projects/p/scenario-validation');
  await expect(page.getByText('batch-1 · A 侧').first()).toBeVisible();
  await page.getByRole('button',{name:'A/B 对比'}).first().click();
  const dialog=page.getByRole('dialog',{name:'A/B 检测结果对比'});
  await expect(dialog).toContainText('检测数量：A=1 / B=2 · 差值 1');
  await expect(dialog).toContainText('类别差异：B 独有 fire');
  await expect(dialog.locator('span[style*="position: absolute"]')).toHaveCount(3);
  await dialog.getByRole('button',{name:'下一张'}).click();
  await expect(dialog).toContainText('batch-1 · 第 2 张');
  await expect(dialog).toContainText('检测数量：A=1 / B=1 · 差值 0');
  await expect(dialog).toContainText('类别差异：无类别差异');
  await page.keyboard.press('Escape');
  await page.getByRole('button',{name:'A/B 对比'}).nth(4).click();
  await expect(dialog).toContainText('batch-3');
  await expect(dialog).toContainText('检测数量：A=1 / B=未提供');
  await expect(dialog).not.toContainText('差值');
});
