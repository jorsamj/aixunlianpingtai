import {uxSample} from './ux-sample-evidence';
import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

test('single scenario submission carries a valid batch, side and stable creation id',async({page})=>{
  let posted='';
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',async route=>{
    const request=route.request(),url=new URL(request.url()),path=url.pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v61/projects/p/deployment-tests'&&request.method()==='GET')return route.fulfill({json:{ok:true,project_id:'p',items:[],next_cursor:''}});
    if(path==='/api/v12/projects/p/algorithms')return route.fulfill({json:{items:[{id:'a',name:'火焰算法',current_version_id:'v'}],total:1}});
    if(path==='/api/v12/projects/p/algorithms/a')return route.fulfill({json:{items:[{id:'v',version_name:'v1',training_status:'done',artifact_verified:true}]}});
    if(path==='/api/v16/inference_envs')return route.fulfill({json:{items:[{id:'env',name:'Ultralytics',status:'ready'}]}});
    if(path==='/api/v61/projects/p/deployment-tests'&&request.method()==='POST'){
      posted=request.postDataBuffer()?.toString('utf8')||'';
      return route.fulfill({json:{ok:true,task_id:'task-1'}});
    }
    return route.fulfill({status:404,json:{detail:'unexpected '+path}});
  });
  await page.goto('/app/#/projects/p/scenario-validation');
  await page.getByRole('button',{name:'新建场景检测'}).click();
  await page.locator('.scenario-create .el-select').nth(1).click();
  await expect(page.getByRole('option',{name:'火焰算法'})).toBeVisible();
  await uxSample(page,'scenario-algorithm-options');
  await page.getByRole('option',{name:'火焰算法'}).click();
  await page.getByLabel('待检测图片').setInputFiles({name:'scene.png',mimeType:'image/png',buffer:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+nmZcAAAAASUVORK5CYII=','base64')});
  await page.getByRole('button',{name:'提交检测任务'}).click();
  await expect.poll(()=>posted.length).toBeGreaterThan(0);
  expect(posted).toContain('name="creation_id"');
  expect(posted).toContain('name="detection_batch_id"');
  expect(posted).toContain('name="detection_item_index"\r\n\r\n0\r\n');
  expect(posted).toContain('name="detection_item_total"\r\n\r\n1\r\n');
  expect(posted).toContain('name="detection_side"\r\n\r\nA\r\n');
  expect(posted).toContain('name="detection_sides"\r\n\r\nA\r\n');
  expect(posted).toContain('name="model_scope"\r\n\r\nscenario\r\n');
  expect(posted).toContain('name="inference_env_id"\r\n\r\nenv\r\n');
});


test('batch scenario keeps one batch and distinct creation ids per image',async({page})=>{
  const posted:string[]=[];
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',async route=>{
    const request=route.request(),path=new URL(request.url()).pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v61/projects/p/deployment-tests'&&request.method()==='GET')return route.fulfill({json:{ok:true,project_id:'p',items:[],next_cursor:''}});
    if(path==='/api/v12/projects/p/algorithms')return route.fulfill({json:{items:[{id:'a',name:'火焰算法',current_version_id:'v'}],total:1}});
    if(path==='/api/v12/projects/p/algorithms/a')return route.fulfill({json:{items:[{id:'v',version_name:'v1',training_status:'done',artifact_verified:true}]}});
    if(path==='/api/v16/inference_envs')return route.fulfill({json:{items:[{id:'env',name:'Ultralytics',status:'ready'}]}});
    if(path==='/api/v61/projects/p/deployment-tests'&&request.method()==='POST'){
      posted.push(request.postDataBuffer()?.toString('utf8')||'');
      return route.fulfill({json:{ok:true,task_id:`task-${posted.length}`}});
    }
    return route.fulfill({status:404,json:{detail:'unexpected '+path}});
  });
  await page.goto('/app/#/projects/p/scenario-validation');
  await page.getByRole('button',{name:'新建场景检测'}).click();
  await page.locator('.scenario-create .el-select').nth(0).click();
  await page.getByRole('option',{name:'批量单模型'}).click();
  await page.locator('.scenario-create .el-select').nth(1).click();
  await page.getByRole('option',{name:'火焰算法'}).click();
  const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+nmZcAAAAASUVORK5CYII=','base64');
  await page.getByLabel('待检测图片').setInputFiles([
    {name:'a.png',mimeType:'image/png',buffer:png},
    {name:'b.png',mimeType:'image/png',buffer:png},
  ]);
  await page.getByRole('button',{name:'提交检测任务'}).click();
  await expect.poll(()=>posted.length).toBe(2);
  const batch=(body:string)=>body.match(/name="detection_batch_id"\r\n\r\n([^\r]+)/)?.[1];
  const creation=(body:string)=>body.match(/name="creation_id"\r\n\r\n([^\r]+)/)?.[1];
  expect(batch(posted[0])).toBe(batch(posted[1]));
  expect(creation(posted[0])).not.toBe(creation(posted[1]));
  expect(posted[0]).toContain('name="detection_item_index"\r\n\r\n0\r\n');
  expect(posted[1]).toContain('name="detection_item_index"\r\n\r\n1\r\n');
  expect(posted[0]).toContain('name="detection_item_total"\r\n\r\n2\r\n');
  expect(posted[0]).toContain('name="detection_side"\r\n\r\nA\r\n');
});


test('A/B scenario sends both models with one batch and correct sides',async({page})=>{
  const posted:string[]=[];
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',async route=>{
    const request=route.request(),path=new URL(request.url()).pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v61/projects/p/deployment-tests'&&request.method()==='GET')return route.fulfill({json:{ok:true,project_id:'p',items:[],next_cursor:''}});
    if(path==='/api/v12/projects/p/algorithms')return route.fulfill({json:{items:[{id:'a',name:'算法 A',current_version_id:'va'},{id:'b',name:'算法 B',current_version_id:'vb'}],total:2}});
    if(path==='/api/v12/projects/p/algorithms/a')return route.fulfill({json:{items:[{id:'va',version_name:'A1',training_status:'done',artifact_verified:true}]}});
    if(path==='/api/v12/projects/p/algorithms/b')return route.fulfill({json:{items:[{id:'vb',version_name:'B1',training_status:'done',artifact_verified:true}]}});
    if(path==='/api/v16/inference_envs')return route.fulfill({json:{items:[{id:'env',name:'Ultralytics',status:'ready'}]}});
    if(path==='/api/v61/projects/p/deployment-tests'&&request.method()==='POST'){
      posted.push(request.postDataBuffer()?.toString('utf8')||'');
      return route.fulfill({json:{ok:true,task_id:`task-${posted.length}`}});
    }
    return route.fulfill({status:404,json:{detail:'unexpected '+path}});
  });
  async function pick(name:string,option:string){
    const input=page.getByRole('combobox',{name,exact:true});
    await page.locator('.scenario-create .el-select').filter({has:input}).click();
    await expect(input).toHaveAttribute('aria-expanded','true');
    const controls=await input.getAttribute('aria-controls');
    if(!controls)throw new Error('missing listbox for '+name);
    await page.locator('#'+controls).getByRole('option',{name:option}).click();
    await expect(input).toHaveAttribute('aria-expanded','false');
  }
  const selected=async(label:string)=>page.locator('.scenario-create label').filter({hasText:label}).first().locator('.el-select__selected-item').allTextContents();
  await page.goto('/app/#/projects/p/scenario-validation');
  await page.getByRole('button',{name:'新建场景检测'}).click();
  await page.locator('.scenario-create .el-select').nth(0).click();
  await page.getByRole('option',{name:'A/B 对比'}).click();
  await pick('算法','算法 A');
  await pick('对比算法','算法 B');
  await expect.poll(async()=>(await selected('对比模型版本')).join('')).toContain('B1');
  expect((await selected('模型版本')).join('')).toContain('A1');
  const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+nmZcAAAAASUVORK5CYII=','base64');
  await page.getByLabel('待检测图片').setInputFiles({name:'pair.png',mimeType:'image/png',buffer:png});
  await page.getByRole('button',{name:'提交检测任务'}).click();
  await expect.poll(()=>posted.length).toBe(2);
  const value=(body:string,name:string)=>body.match(new RegExp(`name="${name}"\\r\\n\\r\\n([^\\r]+)`))?.[1];
  expect(value(posted[0],'detection_batch_id')).toBe(value(posted[1],'detection_batch_id'));
  expect(new Set([value(posted[0],'creation_id'),value(posted[1],'creation_id')]).size).toBe(2);
  expect(new Set([value(posted[0],'detection_side'),value(posted[1],'detection_side')])).toEqual(new Set(['A','B']));
  expect(new Set([value(posted[0],'algorithm_id'),value(posted[1],'algorithm_id')])).toEqual(new Set(['a','b']));
  expect(new Set([value(posted[0],'version_id'),value(posted[1],'version_id')])).toEqual(new Set(['va','vb']));
  expect(posted[0]).toContain('name="detection_sides"\r\n\r\nA,B\r\n');
});
