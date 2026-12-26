import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

test('A/B comparison uses the bounded 100-row query for the other page',async({page})=>{
  const first={task_id:'task-a',status:'SUCCEEDED',model_name:'模型 A',detection_batch:{batch_id:'batch-x',item_index:0,item_total:1,side:'A'}};
  const other={task_id:'task-b',status:'SUCCEEDED',model_name:'模型 B',detection_batch:{batch_id:'batch-x',item_index:0,item_total:1,side:'B'}};
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',route=>{
    const url=new URL(route.request().url()),path=url.pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v61/projects/p/deployment-tests')return route.fulfill({json:{ok:true,project_id:'p',items:url.searchParams.get('limit')==='100'?[first,other]:[first],next_cursor:''}});
    if(path==='/api/v61/projects/p/deployment-tests/task-a')return route.fulfill({json:{...first,input_image_url:'/api/v61/projects/p/deployment-tests/task-a/input',result:{detections:[{label:'smoke',confidence:.9,x1:1,y1:2,x2:30,y2:40}]}}});
    if(path==='/api/v61/projects/p/deployment-tests/task-b')return route.fulfill({json:{...other,input_image_url:'/api/v61/projects/p/deployment-tests/task-b/input',result:{detections:[{label:'smoke',confidence:.8,x1:1,y1:2,x2:30,y2:40},{label:'fire',confidence:.7,x1:2,y1:3,x2:32,y2:42}]}}});
    return route.fulfill({json:{ok:true,items:[]}});
  });
  await page.goto('/app/#/projects/p/scenario-validation');
  await page.getByRole('button',{name:'A/B 对比'}).click();
  const dialog=page.getByRole('dialog',{name:'A/B 检测结果对比'});
  await expect(dialog).toContainText('检测数量：A=1 / B=2 · 差值 1');
  await expect(dialog).toContainText('B 独有 fire');
});
