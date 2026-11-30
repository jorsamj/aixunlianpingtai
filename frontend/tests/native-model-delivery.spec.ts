import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

test('native delivery reads the existing publish status and assets',async({page})=>{
  let posts=0;
  page.on('dialog',dialog=>dialog.accept());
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
  await expect(page.getByText('原发布预检通过')).toBeVisible();
  await page.getByRole('button',{name:/确认同步/}).click();
  await expect.poll(()=>posts).toBe(1);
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
  await expect(page.getByText('UNKNOWN · 发布结果尚未确认')).toBeVisible();
  await expect(page.getByRole('button',{name:/确认同步/})).toBeDisabled();
});


test('historical PUBLISHED does not confirm the current publish request',async({page})=>{
  await page.addInitScript(()=>localStorage.setItem('native-model-delivery:v1:p:a:v',JSON.stringify({projectId:'p',algorithmId:'a',versionId:'v',state:'UNKNOWN',requestId:'req-1',beforeAttempts:1,beforeStatus:'PUBLISHED',beforeRequiresSync:false})));
  await page.route('**/app/**',route=>{const path=new URL(route.request().url()).pathname.slice(5)||'index.html';return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});});
  await page.route('**/api/**',route=>{const path=new URL(route.request().url()).pathname;if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true}});if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});if(path==='/api/v64/external-publish/projects/p/algorithms/a/versions/v')return route.fulfill({json:{ok:true,project_id:'p',algorithm_id:'a',version_id:'v',publication:{status:'PUBLISHED',attempts:1},requires_sync:false,identity_ready:true,transport_ready:true,publish_ready:true,mapped_artifact_count:1,discovered:[],artifacts:[]}});return route.fulfill({json:{ok:true,items:[]}});});
  await page.goto('/app/#/projects/p/algorithms/a/versions/v/delivery');
  await expect(page.getByText('UNKNOWN · 发布结果尚未确认')).toBeVisible();
  await expect(page.getByRole('button',{name:/确认同步/})).toBeDisabled();
});

test('unreadable delivery journal fails closed',async({page})=>{
  await page.addInitScript(()=>{const original=Storage.prototype.getItem;Storage.prototype.getItem=function(key){if(String(key).startsWith('native-model-delivery:'))throw new DOMException('blocked','SecurityError');return original.call(this,key)}});
  await page.route('**/app/**',route=>{const path=new URL(route.request().url()).pathname.slice(5)||'index.html';return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});});
  await page.route('**/api/**',route=>{const path=new URL(route.request().url()).pathname;if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true}});if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});if(path==='/api/v64/external-publish/projects/p/algorithms/a/versions/v')return route.fulfill({json:{ok:true,project_id:'p',algorithm_id:'a',version_id:'v',publication:{status:'DRAFT'},requires_sync:true,identity_ready:true,transport_ready:true,publish_ready:true,mapped_artifact_count:1,discovered:[],artifacts:[]}});return route.fulfill({json:{ok:true,items:[]}});});
  await page.goto('/app/#/projects/p/algorithms/a/versions/v/delivery');
  await expect(page.getByText(/交付恢复记录不可读/)).toBeVisible();
  await expect(page.getByRole('button',{name:/确认同步/})).toBeDisabled();
});
