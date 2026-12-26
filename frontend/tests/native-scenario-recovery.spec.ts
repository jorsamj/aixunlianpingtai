import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

test('pending creation recovery distinguishes CREATED from recoverable NOT_CREATED',async({page})=>{
  let recoverPosts=0;
  await page.addInitScript(()=>{
    sessionStorage.setItem('scenario-pending:p',JSON.stringify({
      projectId:'p',
      rows:[
        {id:'created-1',status:'PENDING',batchId:'b',index:0,side:'A',algorithmId:'a',versionId:'v'},
        {id:'staged-1',status:'PENDING',batchId:'b',index:1,side:'A',algorithmId:'a',versionId:'v'},
      ],
    }));
  });
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',async route=>{
    const request=route.request(),path=new URL(request.url()).pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v61/projects/p/deployment-tests')return route.fulfill({json:{ok:true,project_id:'p',items:[],next_cursor:''}});
    if(path==='/api/v12/projects/p/algorithms')return route.fulfill({json:{items:[],total:0}});
    if(path==='/api/v16/inference_envs')return route.fulfill({json:{items:[]}});
    if(path==='/api/v61/projects/p/deployment-test-creations/created-1')return route.fulfill({json:{creation_state:'CREATED',task_id:'task-created',staged_input_available:false}});
    if(path==='/api/v61/projects/p/deployment-test-creations/staged-1')return route.fulfill({json:{creation_state:'NOT_CREATED',task_id:null,staged_input_available:true}});
    if(path==='/api/v61/projects/p/deployment-test-creations/staged-1/recover'&&request.method()==='POST'){recoverPosts++;return route.fulfill({status:202,json:{task_id:'task-staged'}});}
    return route.fulfill({status:404,json:{detail:'unexpected '+path}});
  });
  await page.goto('/app/#/projects/p/scenario-validation');
  await page.getByRole('button',{name:/核验待确认创建/}).click();
  await expect(page.getByText(/已创建\/已恢复 2/)).toBeVisible();
  await expect(page.getByRole('button',{name:/核验待确认创建/})).toHaveCount(0);
  expect(recoverPosts).toBe(1);
});
