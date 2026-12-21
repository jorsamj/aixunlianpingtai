import {uxSample} from './ux-sample-evidence';
import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

test('native delivery reads the existing publish status and assets',async({page},info)=>{
  let posts=0;
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v64/external-publish/projects/p/algorithms/a/versions/v')return route.fulfill({json:{ok:true,project_id:'p',algorithm_id:'a',version_id:'v',publication:{status:'DRAFT'},requires_sync:true,identity_ready:true,transport_ready:true,publish_ready:true,mapped_artifact_count:1,blocked_artifact_count:0,discovered:[{artifact_id:'art-1',file_name:'model.onnx',target:'onnx',publish_mapping_status:'mapped'}],artifacts:[{artifact_id:'art-1',file_name:'model.onnx',target:'onnx',sync_status:'PENDING',delivery_role:'AUTOMATIC_CURRENT',included_in_delivery:true,size_bytes:12,sha256:'a'.repeat(64)}]}});
    if(path.endsWith('/publish')&&route.request().method()==='POST'){posts+=1;return route.fulfill({json:{ok:true}})}
    return route.fulfill({json:{ok:true,items:[]}});
  });
  await page.goto('/app/#/projects/p/algorithms/a/versions/v/delivery');
  await expect(page.locator('.model-delivery')).toBeVisible();
  await expect(page.getByText('model.onnx')).toBeVisible();
  await expect(page.getByLabel('当前交付阶段').getByText('预检通过，尚未发布',{exact:true})).toBeVisible();
  await expect(page.getByText('预检通过，尚未发布',{exact:true})).toHaveCount(1);
  await expect(page.getByText('自动当前交付',{exact:true})).toBeVisible();
  await page.setViewportSize({width:1280,height:720});
  await page.screenshot({path:info.outputPath('model-delivery-1280x720.png'),animations:'disabled'});
  await page.getByRole('button',{name:/确认同步/}).click();
  const confirm=page.getByRole('dialog',{name:'确认版本交付'});
  await expect(confirm).toBeVisible();
  await uxSample(page,'version-delivery-confirmation');
  await expect(confirm).toContainText('项目 p · 算法 a · 版本 v');
  expect(posts).toBe(0);
  await confirm.getByRole('button',{name:'取消'}).click();
  await expect(confirm).toBeHidden();
  expect(posts).toBe(0);
  await page.getByRole('button',{name:/确认同步/}).click();
  if(process.env.MC_UI3E_EVIDENCE)for(const [width,height] of [[1280,720],[1440,900],[1920,1080]]){
    await page.setViewportSize({width,height});
    await page.screenshot({path:resolve(process.env.MC_UI3E_EVIDENCE,`delivery-confirm-${width}x${height}.png`),animations:'disabled'});
  }
  await confirm.getByRole('button',{name:'确认提交'}).click();
  await expect.poll(()=>posts).toBe(1);
  await expect(page.getByLabel('当前交付阶段').getByText('等待发布状态读回',{exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:/确认同步/})).toBeDisabled();
});


test('native delivery keeps an unresolved journal publish-blocked after reload',async({page})=>{
  await page.addInitScript(()=>localStorage.setItem('native-model-delivery:v1:p:a:v',JSON.stringify({projectId:'p',algorithmId:'a',versionId:'v',state:'UNKNOWN'})));
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v64/external-publish/projects/p/algorithms/a/versions/v')return route.fulfill({json:{ok:true,project_id:'p',algorithm_id:'a',version_id:'v',publication:{status:'DRAFT'},requires_sync:true,identity_ready:true,transport_ready:true,publish_ready:true,mapped_artifact_count:1,discovered:[],artifacts:[]}});
    return route.fulfill({json:{ok:true,items:[]}});
  });
  await page.goto('/app/#/projects/p/algorithms/a/versions/v/delivery');
 await expect(page.getByLabel('当前交付阶段').getByText('发布结果尚未确认',{exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:/确认同步/})).toBeDisabled();
});


test('historical PUBLISHED does not confirm the current publish request',async({page},info)=>{
  await page.addInitScript(()=>localStorage.setItem('native-model-delivery:v1:p:a:v',JSON.stringify({projectId:'p',algorithmId:'a',versionId:'v',state:'UNKNOWN',requestId:'req-1',beforeAttempts:1,beforeStatus:'PUBLISHED',beforeRequiresSync:false})));
  await page.route('**/app/**',route=>{const path=new URL(route.request().url()).pathname.slice(5)||'index.html';return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});});
  const endpoint='/api/v64/external-publish/projects/p/algorithms/a/versions/v';
  const statusGets:string[]=[],publishPosts:string[]=[];
  await page.route('**/api/**',route=>{
    const request=route.request(),path=new URL(request.url()).pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path===endpoint){
      if(request.method()==='GET')statusGets.push(path);
      return route.fulfill({json:{ok:true,project_id:'p',algorithm_id:'a',version_id:'v',publication:{status:'PUBLISHED',attempts:1},requires_sync:false,identity_ready:true,transport_ready:true,publish_ready:true,mapped_artifact_count:1,discovered:[],artifacts:[]}});
    }
    if(path===endpoint+'/publish'&&request.method()==='POST'){publishPosts.push(path);return route.fulfill({status:409,json:{detail:'historical PUBLISHED must not publish the UNKNOWN request'}});}
    return route.fulfill({json:{ok:true,items:[]}});
  });
  await page.setViewportSize({width:1280,height:720});
  await page.goto('/app/#/projects/p/algorithms/a/versions/v/delivery');
  const stage=page.getByLabel('当前交付阶段');
  const publish=page.getByRole('button',{name:'确认同步到新畅联',exact:true});
  const assertUnknown=async()=>{
    await expect(stage.getByText('发布结果尚未确认',{exact:true})).toBeVisible();
    await expect(page.locator('.delivery-header')).toContainText('a');
    await expect(page.locator('.delivery-header')).toContainText('v');
    await expect(page.locator('.delivery-header')).toContainText('项目 p');
    const next=page.getByRole('region',{name:'阻断与下一步',exact:true});
    await expect(next).toContainText('发布请求结果未知，先核验原发布状态与 Version / Weight 身份，不能重复提交。');
    await expect(next).toContainText('查询原发布状态');
    await expect(publish).toBeVisible();
    await expect(publish).toBeDisabled();
    const journal=await page.evaluate(()=>JSON.parse(localStorage.getItem('native-model-delivery:v1:p:a:v')||'null'));
    expect(journal).toMatchObject({projectId:'p',algorithmId:'a',versionId:'v',state:'UNKNOWN',requestId:'req-1'});
    expect(publishPosts).toEqual([]);
  };
  await assertUnknown();
  expect(statusGets).toEqual([endpoint]);
  await page.reload();
  await assertUnknown();
  expect(statusGets).toEqual([endpoint,endpoint]);
  await page.screenshot({path:info.outputPath('model-delivery-unknown-historical-published-1280x720.png'),animations:'disabled'});
  await page.getByRole('button',{name:'刷新状态',exact:true}).click();
  await expect.poll(()=>statusGets.length).toBe(3);
  expect(statusGets).toEqual([endpoint,endpoint,endpoint]);
  await assertUnknown();
});

test('unreadable delivery journal fails closed',async({page})=>{
  await page.addInitScript(()=>{const original=Storage.prototype.getItem;Storage.prototype.getItem=function(key){if(String(key).startsWith('native-model-delivery:'))throw new DOMException('blocked','SecurityError');return original.call(this,key)}});
  await page.route('**/app/**',route=>{const path=new URL(route.request().url()).pathname.slice(5)||'index.html';return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});});
  await page.route('**/api/**',route=>{const path=new URL(route.request().url()).pathname;if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true}});if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});if(path==='/api/v64/external-publish/projects/p/algorithms/a/versions/v')return route.fulfill({json:{ok:true,project_id:'p',algorithm_id:'a',version_id:'v',publication:{status:'DRAFT'},requires_sync:true,identity_ready:true,transport_ready:true,publish_ready:true,mapped_artifact_count:1,discovered:[],artifacts:[]}});return route.fulfill({json:{ok:true,items:[]}});});
  await page.goto('/app/#/projects/p/algorithms/a/versions/v/delivery');
  await expect(page.getByText(/交付恢复记录不可读/)).toBeVisible();
  await expect(page.getByRole('button',{name:/确认同步/})).toBeDisabled();
});
