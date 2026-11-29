import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

test('unreadable deletion recovery storage fails closed',async({page})=>{
  let writes=0;
  await page.addInitScript(()=>{
    const original=Storage.prototype.getItem;
    Storage.prototype.getItem=function(key:string){
      if(String(key).startsWith('ai-material-delete:'))throw new Error('storage unavailable');
      return original.call(this,key);
    };
  });
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',route=>{
    const request=route.request(),url=new URL(request.url()),path=url.pathname;
    if(!['GET','HEAD'].includes(request.method()))writes++;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path.endsWith('/materials'))return route.fulfill({json:{ok:true,project_id:'p',page:1,page_size:48,total:1,total_pages:1,has_next:false,items:[{id:'m1',filename:'m1.png',width:32,height:32,annotation_state:'annotated',box_count:1,content_sha256:'a'.repeat(64),quality_status:'processed',storage_source_id:'local',content_url:'/api/v61/projects/p/materials/m1/content',thumbnail_url:'/api/v61/projects/p/materials/m1/content/thumbnail',annotation_preview:[]}]}});
    if(path.endsWith('/labels'))return route.fulfill({json:{items:[{code:'fire',class_id:0}]}});
    if(path.includes('/stats'))return route.fulfill({json:{ok:true}});
    return route.fulfill({json:{ok:true,items:[]}});
  });
  await page.goto('/app/#/projects/p/materials');
  await expect(page.getByText('存在未完成的素材删除任务')).toBeVisible();
  await page.getByRole('button',{name:'选择本页'}).click();
  await page.getByRole('button',{name:/删除所选 1 张/}).click();
  await expect(page.getByText(/本地删除恢复记录/)).toBeVisible();
  expect(writes).toBe(0);
});
