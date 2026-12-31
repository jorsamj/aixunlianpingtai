import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

const project='clean-media';
const root=`/api/v47/projects/${project}`;
const svg='<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="1200"><rect width="1600" height="1200" fill="#edf1f5"/><text x="40" y="90" font-size="48">Isolated cleaning preview</text></svg>';

async function assets(page){
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
}

test('cleaning preview opens navigable zoomable image details and restores review selection on close',async({page},testInfo)=>{
 await assets(page);
 await page.route('**/api/**',async route=>{
  const url=new URL(route.request().url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'reviewer'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:project,name:'隔离项目'}]});
  if(path===root+'/clean-tasks')return route.fulfill({json:{items:[{id:'clean-task',name:'图片清洗任务',status:'awaiting_confirmation',status_text:'等待确认',progress:100,processed_images:2,total_images:2,flagged_images:2}]}});
  if(path===root+'/clean-tasks/clean-task/result')return route.fulfill({json:{task:{id:'clean-task',name:'图片清洗任务',status:'awaiting_confirmation',status_text:'等待确认'},result:{items:[
   {image_id:'c1',filename:'clean-1.svg',name:'clean-1.svg',url:`/api/v61/projects/${project}/materials/c1/content`,thumbnail_url:`/api/v61/projects/${project}/materials/c1/content/thumbnail`,content_sha256:'a'.repeat(64),status:'flagged',item_state:'pending',suggest_delete:true,issues:[{name:'疑似模糊'}]},
   {image_id:'c2',filename:'clean-2.svg',name:'clean-2.svg',url:`/api/v61/projects/${project}/materials/c2/content`,thumbnail_url:`/api/v61/projects/${project}/materials/c2/content/thumbnail`,content_sha256:'b'.repeat(64),status:'flagged',item_state:'pending',suggest_delete:false,issues:[{name:'分辨率正常'}]},
  ],page:1,page_size:20,total:2,scanned:2,suggested:1,failed:0,issue_options:[]}}});
  if(/^\/api\/v61\/projects\/clean-media\/materials\/c[12]\/content(?:\/thumbnail)?$/.test(path))return route.fulfill({contentType:'image/svg+xml',body:svg});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto(`/app/#/projects/${project}/ai/cleaning?task_id=clean-task`);
 await expect(page.getByRole('link',{name:'clean-1.svg',exact:true})).toHaveAttribute('href',
  `/api/v61/projects/${project}/materials/c1/content?expected_sha256=${'a'.repeat(64)}`);
 const openPreview=page.getByRole('button',{name:'预览 clean-1.svg',exact:true});
 await expect(openPreview).toBeVisible();
 const selected=page.getByRole('checkbox',{name:'选择 clean-2.svg'});
 await page.locator('.el-table__row').filter({hasText:'clean-2.svg'}).locator('.el-checkbox').click();
 await openPreview.click();
 const preview=page.getByRole('dialog',{name:'clean-1.svg'});
 await page.setViewportSize({width:1440,height:900});
 await page.screenshot({path:testInfo.outputPath('cleaning-image-detail-1440x900.png'),animations:'disabled'});
 await expect(preview).toContainText('服务端条目状态');
 await expect(preview).toContainText('建议剔除');
 await expect(preview).toContainText('未选为剔除');
 await preview.getByRole('button',{name:'放大图片'}).click();
 await preview.getByRole('button',{name:'放大图片'}).click();
 const viewport=preview.locator('.media-scroll');
 await expect(viewport.locator('img')).toHaveAttribute('alt','clean-1.svg');
 const box=await viewport.boundingBox();expect(box).not.toBeNull();
 await page.mouse.move(box.x+box.width/2,box.y+box.height/2);
 await page.mouse.down();await page.mouse.move(box.x+box.width/2,box.y+box.height/2-55);await page.mouse.up();
 await expect.poll(()=>viewport.evaluate(element=>element.scrollTop)).toBeGreaterThan(0);
 await preview.getByRole('button',{name:'下一张'}).click();
 const second=page.getByRole('dialog',{name:'clean-2.svg'});
 await expect(second).toContainText('已选为剔除');
 await expect(second.getByRole('button',{name:'上一张'})).toBeEnabled();
 await page.getByRole('button',{name:'关闭图片'}).click();
 await expect(page.locator('.cleaning-section')).toBeVisible();
 await expect(selected).toBeChecked();
});
