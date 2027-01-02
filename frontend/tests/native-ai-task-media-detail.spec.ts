import {expect,test,type Page} from '@playwright/test';
import {resolve} from 'node:path';

async function assets(page:Page){
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
}
const task={id:'task-media',project_id:'p',name:'图片查看任务',status:'AWAITING_CONFIRMATION',phase:'awaiting_confirmation',progress_percent:100,statistics_known:true,total_count:2,completed_count:2,remaining_count:0,counts:{total:2,success:0,empty:0,failed:2,accepted:1,rejected:0,unreviewed:1}};
const svg='<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="1200"><rect width="1600" height="1200" fill="#e8edf3"/><text x="40" y="90" font-size="48">Isolated preview fixture</text></svg>';

test('AI task failure filenames open a navigable image detail with service status and preserve the task drawer',async({page})=>{
 await assets(page);
 await page.route('**/api/**',async route=>{
  const url=new URL(route.request().url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'reviewer'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/v60/projects/p/annotation-tasks')return route.fulfill({json:{ok:true,project_id:'p',items:[task],next_cursor:null}});
  if(path==='/api/v60/projects/p/annotation-tasks/task-media')return route.fulfill({json:{ok:true,project_id:'p',task}});
  if(path==='/api/v60/projects/p/annotation-tasks/task-media/candidates')return route.fulfill({json:{ok:true,project_id:'p',task_id:'task-media',total:2,next_cursor:null,review_revision:7,items:[
   {image_id:'f1',filename:'failure-1.svg',thumbnail_url:'/api/v61/projects/p/materials/f1/content/thumbnail',status:'failed',error:'隔离错误',width:1600,height:1200},
   {image_id:'f2',filename:'failure-2.svg',thumbnail_url:'/api/v61/projects/p/materials/f2/content/thumbnail',status:'failed',error:'隔离错误',width:1600,height:1200},
  ]}});
  if(/^\/api\/v61\/projects\/p\/materials\/f[12]\/content$/.test(path))return route.fulfill({contentType:'image/svg+xml',body:svg});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/ai/tasks');
 await page.getByRole('button',{name:'查看进度',exact:true}).click();
 const taskDialog=page.getByRole('dialog',{name:'AI 标注任务详情'});
 await expect(taskDialog.getByRole('button',{name:'failure-1.svg',exact:true})).toBeVisible();
 await taskDialog.getByRole('button',{name:'failure-1.svg',exact:true}).click();
 const preview=page.getByRole('dialog',{name:'failure-1.svg'});
 await expect(preview.getByText('服务端条目状态')).toBeVisible();
 await expect(preview).toContainText('已审核数量');
 await expect(preview.getByText('failed',{exact:true})).toBeVisible();
 await expect(preview.getByRole('button',{name:'上一张'})).toBeDisabled();
 await preview.getByRole('button',{name:'放大图片'}).click();
 await expect(preview.locator('.media-world')).toHaveCSS('--media-zoom','1.25');
 await preview.getByRole('button',{name:'下一张'}).click();
 await expect(page.getByRole('dialog',{name:'failure-2.svg'})).toBeVisible();
 await page.getByRole('button',{name:'关闭图片'}).click();
 await expect(taskDialog).toBeVisible();
 await expect(taskDialog.getByRole('button',{name:'failure-1.svg',exact:true})).toBeVisible();
});
