import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

test('SPA external publish verifies remote state without submitting a local publish',async({page},info)=>{
  const algorithm={id:'a',name:'外部交付算法 A',algorithm_type:'yolo_ultralytics',source_type:'external',provider_type:'CHANG_LIAN',external_product_id:'product-1',trainable:false,version_count:1,current_version_id:'v'};
  const version={id:'v',algorithm_id:'a',version_name:'版本 V1',training_status:'SUCCEEDED',external_publish_status:'PUBLISHED'};
  const status={
    ok:true,project_id:'p',
    algorithm:{id:'a',name:'外部交付算法 A',external_product_id:'product-1'},
    version:{id:'v',version_name:'版本 V1',external_publish_status:'PUBLISHED'},
    publication:{status:'PUBLISHED',publication_key:'pub-1',attempts:1,updated_at:'2026-12-16T10:00:00Z',published_at:'2026-12-16T10:00:00Z',remote_checked_at:'2026-12-16T11:00:00Z',external_algo_version_id:'ev-1'},
    artifacts:[{artifact_id:'art-1',file_name:'best.pt',target:'original',publish_mapping_status:'mapped',sync_status:'SYNCED',storage_status:'UPLOADED',delivery_role:'CONFIRMED_OWNER',review_required:false,sha256:'a'.repeat(64),size_bytes:1024}],
    discovered:[{artifact_id:'art-1',file_name:'best.pt',target:'original',publish_mapping_status:'mapped'}],
    weight_delivery_status:'SYNCED',requires_sync:false,mapped_artifact_count:1,blocked_artifact_count:0,ignored_artifact_count:0,deferred_conversion_count:0,
    transport_ready:true,identity_ready:true,publish_ready:true,conversion_active:false,
  };
  let remoteChecks=0,publishWrites=0,statusReads=0,holdStatus=false,statusHeld=false,releaseStatus=()=>{};
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',async route=>{
    const url=new URL(route.request().url()),path=url.pathname,method=route.request().method();
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'tester'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/system/version')return route.fulfill({json:{version:'fixture'}});
    if(path==='/api/v12/projects/p/algorithms')return route.fulfill({json:{ok:true,project_id:'p',items:[algorithm],total:1,page:1,page_size:20,filter_options:{}}});
    if(path==='/api/v12/projects/p/algorithms/a')return route.fulfill({json:url.searchParams.has('version_id')?status:{ok:true,project_id:'p',algorithm,items:[version],total:1,page:1,page_size:20,versions_deferred:false}});
    if(path==='/api/v64/external-publish/projects/p/algorithms/a/versions/v/remote-check'&&method==='POST'){
      remoteChecks+=1;
      return route.fulfill({json:{ok:true,checked:true,reason:'matched',message:''}});
    }
    if(path.endsWith('/publish')&&method==='POST'){publishWrites+=1;return route.fulfill({json:{ok:true}})}
    if(path==='/api/v64/external-publish/projects/p/algorithms/a/versions/v'&&method==='GET'){
      statusReads+=1;
      if(holdStatus){holdStatus=false;statusHeld=true;await new Promise<void>(resolve=>{releaseStatus=resolve})}
      return route.fulfill({json:status});
    }
    return route.fulfill({json:{ok:true,items:[]}});
  });
  await page.setViewportSize({width:1440,height:900});
  await page.goto('/app/#/projects/p/external-publish?algorithm=a&version=v');
  await expect(page.getByRole('heading',{name:'交付状态',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'核对远端状态',exact:true}).click();
  await expect(page.getByText('远端对账完成；当前仍以发布记录与权重交付状态为准。',{exact:true})).toBeVisible();
  await expect.poll(()=>remoteChecks).toBe(1);
  expect(publishWrites).toBe(0);
  expect(statusReads).toBeGreaterThanOrEqual(2);
  await page.screenshot({path:info.outputPath('external-publish-remote-check-1440x900.png'),animations:'disabled'});
  const refreshAllButton=page.getByRole('button',{name:'刷新',exact:true});
  const beforeLoading=await refreshAllButton.boundingBox();
  const statusReadsBefore=statusReads;
  holdStatus=true;
  await refreshAllButton.click();
  await expect(refreshAllButton).toHaveClass(/is-loading/);
  await expect(refreshAllButton).toBeDisabled();
  const duringLoading=await refreshAllButton.boundingBox();
  expect(beforeLoading&&duringLoading&&Math.abs(duringLoading.width-beforeLoading.width)).toBeLessThanOrEqual(1);
  await expect.poll(()=>statusHeld).toBe(true);
  releaseStatus();
  await expect(refreshAllButton).not.toHaveClass(/is-loading/);
  await expect(refreshAllButton).toBeEnabled();
  await expect.poll(()=>statusReads).toBeGreaterThan(statusReadsBefore);
});

test('algorithm library opens external publish as a dialog without replacing the background page',async({page},info)=>{
  const algorithm={id:'a',name:'外部交付算法 A',algorithm_type:'yolo_ultralytics',source_type:'external',provider_type:'CHANG_LIAN',external_product_id:'product-1',trainable:false,version_count:2,current_version_id:'v2'};
  const version={id:'v',algorithm_id:'a',version_name:'版本 V1',training_status:'SUCCEEDED',external_publish_status:'PUBLISHED'};
  const version2={id:'v2',algorithm_id:'a',version_name:'版本 V2',training_status:'SUCCEEDED',external_publish_status:'PUBLISHED'};
  const versionsPage={ok:true,project_id:'p',algorithm,items:[version,version2],total:2,page:1,page_size:20,versions_deferred:false};
  const status={
    ok:true,project_id:'p',
    algorithm:{id:'a',name:'外部交付算法 A',external_product_id:'product-1'},
    version:{id:'v',version_name:'版本 V1',external_publish_status:'DRAFT'},
    publication:{status:'DRAFT',publication_key:'pub-1',attempts:0,updated_at:'2026-12-16T10:00:00Z',remote_checked_at:null},
    artifacts:[{artifact_id:'art-1',file_name:'best.pt',target:'original',publish_mapping_status:'mapped',sync_status:'PENDING',storage_status:'UPLOADED',delivery_role:'AUTOMATIC_CURRENT',review_required:false,sha256:'a'.repeat(64),size_bytes:1024}],
    discovered:[{artifact_id:'art-1',file_name:'best.pt',target:'original',publish_mapping_status:'mapped'}],
    weight_delivery_status:'PENDING',requires_sync:false,mapped_artifact_count:1,blocked_artifact_count:0,ignored_artifact_count:0,deferred_conversion_count:0,
    transport_ready:true,identity_ready:true,publish_ready:true,conversion_active:false,
  };
  let publishWrites=0,statusReads=0;
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',route=>{
    const url=new URL(route.request().url()),path=url.pathname,method=route.request().method();
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'tester'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/system/version')return route.fulfill({json:{version:'fixture'}});
    if(path==='/api/v12/projects/p/algorithms')return route.fulfill({json:{ok:true,project_id:'p',items:[algorithm],total:1,page:1,page_size:20,filter_options:{}}});
    if(path==='/api/v12/projects/p/algorithms/a')return route.fulfill({json:versionsPage});
    if(path==='/api/v64/external-publish/projects/p/algorithms/a/versions/v'&&method==='GET'){
      statusReads+=1;
      return route.fulfill({json:status});
    }
    if(path.endsWith('/publish')&&method==='POST'){publishWrites+=1;return route.fulfill({json:{ok:true}})}
    return route.fulfill({json:{ok:true,items:[]}});
  });
  await page.setViewportSize({width:1440,height:900});
  await page.goto('/app/#/projects/p/algorithms?algorithm=a');
  await expect(page.getByRole('link',{name:'外部交付算法 A',exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'版本操作：版本 V2',exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'版本操作：版本 V1',exact:true})).toBeVisible();
  await page.screenshot({path:info.outputPath('algorithm-detail-versions-1440x900.png'),animations:'disabled'});
  await page.getByRole('button',{name:'版本操作：版本 V1',exact:true}).click();
  await page.getByRole('menuitem',{name:'外部发布',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'外部发布',exact:true});
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('heading',{name:'交付状态',exact:true})).toBeVisible();
  await expect(dialog.getByText('本地版本记录',{exact:true})).toBeVisible();
  await expect(dialog.getByText('远端发布记录',{exact:true})).toBeVisible();
  await expect(dialog.getByText('实际差异',{exact:true})).toBeVisible();
  await expect(dialog.getByRole('button',{name:'确认发布当前版本',exact:true})).toBeVisible();
  expect(publishWrites).toBe(0);
  expect(statusReads).toBeGreaterThanOrEqual(1);
  await page.screenshot({path:info.outputPath('external-publish-dialog-1440x900.png'),animations:'disabled'});
  await dialog.getByRole('button',{name:'关闭',exact:true}).click();
  await expect(dialog).toBeHidden();
  const hash=await page.evaluate(()=>location.hash);
  expect(hash).toContain('/projects/p/algorithms');
  expect(hash).toContain('algorithm=a');
  expect(hash).not.toContain('external_publish_version');
});
