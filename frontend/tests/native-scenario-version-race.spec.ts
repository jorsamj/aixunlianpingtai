import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

test('late version response cannot overwrite the newly selected algorithm',async({page})=>{
  let releaseA!:()=>void;
  const gateA=new Promise<void>(done=>{releaseA=done});
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',async route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v61/projects/p/deployment-tests')return route.fulfill({json:{ok:true,project_id:'p',items:[],next_cursor:''}});
    if(path==='/api/v12/projects/p/algorithms')return route.fulfill({json:{items:[{id:'a',name:'算法 A'},{id:'b',name:'算法 B'}],total:2}});
    if(path==='/api/v12/projects/p/algorithms/a'){await gateA;return route.fulfill({json:{items:[{id:'va',version_name:'A1',training_status:'done',artifact_verified:true}]}});}
    if(path==='/api/v12/projects/p/algorithms/b')return route.fulfill({json:{items:[{id:'vb',version_name:'B1',training_status:'done',artifact_verified:true}]}});
    if(path==='/api/v16/inference_envs')return route.fulfill({json:{items:[{id:'env',name:'Ultralytics',status:'ready'}]}});
    return route.fulfill({json:{ok:true,items:[]}});
  });
  async function pick(name:string,option:string){
    const input=page.getByRole('combobox',{name,exact:true});
    await input.click({force:true});
    const controls=await input.getAttribute('aria-controls');
    await page.locator('#'+controls).getByRole('option',{name:option}).click();
  }
  await page.goto('/app/#/projects/p/scenario-validation');
  await page.getByRole('button',{name:'新建场景检测'}).click();
  await pick('算法','算法 A');
  await pick('算法','算法 B');
  await expect.poll(async()=>page.locator('.scenario-create label').filter({hasText:'模型版本'}).first().locator('.el-select__selected-item').allTextContents()).toContain('B1');
  releaseA();
  await page.waitForTimeout(300);
  const selected=(await page.locator('.scenario-create label').filter({hasText:'模型版本'}).first().locator('.el-select__selected-item').allTextContents()).join('');
  expect(selected).toContain('B1');
  expect(selected).not.toContain('A1');
});
