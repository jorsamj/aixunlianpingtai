import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

test('algorithm-library model delivery exposes legal rollback and remote reconciliation',async({page},info)=>{
  const algorithm={id:'a',name:'交付回退算法 A',algorithm_type:'yolo_ultralytics',source_type:'local',trainable:true,version_count:2,current_version_id:'v',current_version:{id:'v',version_name:'版本 V2'},rollback_target_version_id:'t',editable:true};
  const versions=[{id:'t',algorithm_id:'a',version_name:'版本 V1',training_status:'SUCCEEDED',framework:'ultralytics',has_model:true},{id:'v',algorithm_id:'a',version_name:'版本 V2',training_status:'SUCCEEDED',framework:'ultralytics',has_model:true}];
  const versionsPage={ok:true,project_id:'p',algorithm,items:versions,total:2,page:1,page_size:20,versions_deferred:false};
  const status={ok:true,project_id:'p',algorithm_id:'a',version_id:'v',algorithm:{id:'a',name:algorithm.name},version:{id:'v',version_name:'版本 V2'},publication:{status:'DRAFT'},requires_sync:true,identity_ready:true,transport_ready:true,publish_ready:true,mapped_artifact_count:1,blocked_artifact_count:0,discovered:[{artifact_id:'art-1',file_name:'model.onnx',target:'onnx',publish_mapping_status:'mapped'}],artifacts:[{artifact_id:'art-1',file_name:'model.onnx',target:'onnx',sync_status:'PENDING',delivery_role:'AUTOMATIC_CURRENT',included_in_delivery:true,size_bytes:12,sha256:'a'.repeat(64)}]};
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',route=>{
    const url=new URL(route.request().url()),path=url.pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'tester'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/system/version')return route.fulfill({json:{version:'fixture'}});
    if(path==='/api/v12/projects/p/algorithms')return route.fulfill({json:{ok:true,project_id:'p',items:[algorithm],total:1,page:1,page_size:10,filter_options:{}}});
    if(path==='/api/v12/projects/p/algorithms/a')return route.fulfill({json:url.searchParams.has('version_id')?status:versionsPage});
    if(path==='/api/v64/external-publish/projects/p/algorithms/a/versions/v')return route.fulfill({json:status});
    return route.fulfill({json:{ok:true,items:[]}});
  });
  await page.setViewportSize({width:1440,height:900});
  await page.goto('/app/#/projects/p/algorithms?algorithm=a&delivery_version=v');
  const dialog=page.getByRole('dialog',{name:'模型交付',exact:true});
  await expect(dialog).toBeVisible();
  await expect(dialog.getByText('model.onnx')).toBeVisible();
  await expect(dialog.getByRole('button',{name:'关闭',exact:true})).toHaveCount(1);
  await expect(dialog.getByRole('button',{name:'刷新状态',exact:true})).toHaveCount(1);
  await expect(dialog.getByRole('button',{name:'确认同步到新畅联',exact:true})).toHaveCount(1);
  await page.screenshot({path:info.outputPath('model-delivery-dialog-footer-1440x900.png'),animations:'disabled'});
  await dialog.getByRole('button',{name:'更多交付操作',exact:true}).click();
  await expect(page.getByRole('menuitem',{name:'核对远端状态',exact:true})).toBeVisible();
  await expect(page.getByRole('menuitem',{name:'回退本地版本',exact:true})).toBeVisible();
  await page.screenshot({path:info.outputPath('model-delivery-rollback-1440x900.png'),animations:'disabled'});
});
