import {test, expect} from '@playwright/test';

async function selectIsolatedTestProject(page, projectId) {
  await page.route('**/api/v53/bootstrap/snapshot**', async route => {
    const url = new URL(route.request().url());
    url.searchParams.set('preferred_project_id', projectId);
    await route.continue({url: url.toString()});
  });
}

for(const reason of ['identity','optional','review']) test(`changlian publish respects core identity and optional metadata: ${reason}`, async ({page, request}) => {
  const project = await (await request.post('/api/projects', {data: {
    name: `畅联云发布预检-${Date.now()}`,
    labels: [{code: 'smoke', display_name: '烟雾'}],
  }})).json();
  const created = await (await request.post(`/api/v12/projects/${project.id}/algorithms`, {data: {
    name: '抽烟检测',
    industry: '测试',
    algorithm_type: 'yolo_ultralytics',
    remark: '',
  }})).json();
  const algorithmId = created.algorithm.id;
  const versionId = 'v-stale-analysis';
  let statusReads = 0;
  let publishWrites = 0;
  let selections = [];
  let releasePublish;
  const publishGate=new Promise(resolve=>{releasePublish=resolve;});

  await page.route('**/api/v64/external-publish/projects/**', async route => {
    const url = new URL(route.request().url());
    if(url.pathname.endsWith('/selection')){
      selections.push(route.request().postDataJSON());
      return route.fulfill({status:410,json:{ok:false,code:'EXTERNAL_WEIGHT_AUTOMATIC_SELECTION'}});
    }
    if (url.pathname.endsWith('/publish')) {
      publishWrites += 1;
      if(reason==='optional')await publishGate;
      return route.fulfill({
        status: reason==='optional'?200:500,
        contentType: 'application/json',
        body: JSON.stringify(reason==='optional'?{ok:true,publication:{status:'PUBLISHED'}}:{detail:'publish must not be called'}),
      });
    }
    statusReads += 1;
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        ok: true,
        project_id:project.id,
        algorithm: {id: algorithmId, name: '抽烟检测', external_product_id: 'product-1'},
        version: {id: versionId, version_name: '20260919233000', external_publish_status: ''},
        publication: reason==='review'?{status:'PARTIAL'}:null,
        weight_delivery_status:reason==='review'?'PARTIAL':undefined,
        artifacts: reason==='review'?[
          {artifact_id:'old-artifact',target:'sophon',file_name:'same.bmodel',external_weight_id:'old-weight',sync_status:'SYNCED',storage_status:'UPLOADED',compute_platform_id:'parent',chip_code:'BM1684X',sha256:'a'.repeat(64)},
          {artifact_id:'new-artifact',target:'sophon',file_name:'same.bmodel',sync_status:'UNKNOWN',storage_status:'UPLOADED',chip_code:'BM1684X',sha256:'b'.repeat(64),review_required:true,requested_artifact_id:selections.length?'new-artifact':'',recovery_plan:{old_weight_id:'old-weight',target_compute_platform_id:'child',reason:'同一芯片存在多个Weight ID',suggested_operation:'READ_ONLY_RECOVERY'}}
        ]:reason==='optional'?[
          {target:'original',file_name:'best.pt',sync_status:publishWrites?'SYNCED':'PENDING',metadata_complete:false,metadata_sync_status:'PENDING',metadata_note:'部分扩展信息未提供：yoloVersion、tags'},
          {target:'rockchip',file_name:'model.rknn',remote_registered:true,external_weight_id:'current-rk-weight',delivery_role:'AUTOMATIC_CURRENT',remote_identity_status:'READ_BACK',sync_status:'SYNCED',compute_platform_id:'rk-child',mapped_chip_code:'RK3576',metadata_sync_status:'PENDING',
            frozen_tags:['smoke','fire'],local_tags:['smoke','fire'],prepared_tags:['smoke','fire'],confirmed_tags:null,remote_tags_status:'NOT_RETURNED',size_bytes:123,sha256:'a'.repeat(64),metadata:{image_width:640,image_height:384,yolo_version:'YOLOv11s',tags:['smoke','fire']}},
        ]:[],
        discovered: [{target: 'rockchip', file_name: 'model.rknn', publish_mapping_status: 'mapped'}],
        mapped_artifact_count: 1,
        blocked_artifact_count: 0,
        ignored_artifact_count: 0,
        transport_ready: true,
        transport_issues: [],
        identity_ready: reason==='optional',
        identity_issues: [{
          code: 'EXTERNAL_VERSION_ANALYSIS_STALE',
          message: '该训练版本绑定的畅联云分析方式已失效',
          detail: 'analysis-old',
          solution: '请立即同步并核对分析方式',
        }],
        publish_ready: reason==='optional',
        conversion_active: false,
      }),
    });
  });

  await selectIsolatedTestProject(page, project.id);
  await page.addInitScript(() => {
    localStorage.setItem('mc_train_ui_state_v34', JSON.stringify({page: '算法列表'}));
  });
  await page.goto('/');
  await expect.poll(async () => page.evaluate(() => state.uiReady === true)).toBe(true);
  await expect.poll(async () => page.evaluate(() => typeof window.ExternalAlgorithmPublishRuntime?.publishVersion))
    .toBe('function');

  await page.getByRole('button', {name: /算法库/}).click();
  await expect(page.locator('#alg412List')).toBeVisible();
  await page.evaluate(({algorithmId, versionId}) => {
    const asset = (state.algorithms || []).find(row => String(row.id) === String(algorithmId));
    if (!asset) throw new Error('algorithm missing from canonical state');
    Object.assign(asset, {
      source_type: 'EXTERNAL',
      provider_type: 'CHANG_LIAN',
      source_name: '新畅联',
      external_product_id: 'product-1',
      external_analysis_id: 'analysis-current',
      external_analysis_ids: ['analysis-current'],
      external_analyses: [{analysis_id: 'analysis-current', analysis_name: '视觉智能分析'}],
      external_active: true,
      versions: [{
        id: versionId,
        version_name: '20260919233000',
        training_status: 'SUCCEEDED',
        artifact_verified: true,
        trainable: true,
        model_name: 'best.pt',
        stored_path: '/models/best.pt',
        external_analysis_id: 'analysis-old',
      }],
      current_version_id: versionId,
    });
    state.alg428Expanded = state.alg428Expanded || {};
    state.alg428Expanded[algorithmId] = true;
    window.renderAlg412?.();
    window.AlgorithmListRuntime?.runDecorators?.();
  }, {algorithmId, versionId});

  const card = page.locator('.alg428-card', {hasText: '抽烟检测'});
  await expect(card).toBeVisible();
  const versionRow = card.locator('.alg428-version-row', {hasText: '20260919233000'});
  await expect(versionRow).toBeVisible();
  const publishButton = versionRow.locator('[data-external-publish-action]');
  await expect(publishButton).toBeVisible();
  await expect(publishButton).toHaveText('新畅联交付');

  await publishButton.click();
  const dialog=page.locator('[data-external-delivery-dialog="1"]');
  await expect(dialog).toBeVisible();
  await expect(versionRow.locator('[data-weight-publication-details]')).toHaveCount(0);
  await expect.poll(() => statusReads).toBe(1);
  // Opening the delivery dialog must be strictly read-only, even when publishable.
  expect(publishWrites).toBe(0);

  if(reason==='review'){
    await expect(dialog).toContainText('需人工核对');
    const technical=dialog.locator('.external-delivery-technical');
    await expect(technical).not.toHaveAttribute('open');
    await technical.locator('summary').first().click();
    const details=technical.locator('[data-weight-publication-details]');
    await expect(details).toContainText('Version PARTIAL / Weight PARTIAL');
    for(const text of ['old-weight','UNKNOWN','UPLOADED','child','同一芯片存在多个Weight ID','远端身份未读回验证','管理员'])await expect(details).toContainText(text);
    await expect(details.locator('[data-weight-select]')).toHaveCount(0);
    expect(selections).toHaveLength(0);expect(publishWrites).toBe(0);expect(statusReads).toBe(1);
    return;
  }

  if(reason==='optional'){
    await expect(dialog.getByRole('button',{name:'确认同步到新畅联'})).toBeEnabled();
    const technical=dialog.locator('.external-delivery-technical');
    await technical.locator('summary').first().click();
    const details=technical.locator('[data-weight-publication-details]');
    await expect(details).toBeVisible();
    page.once('dialog',async confirmation=>{expect(confirmation.type()).toBe('confirm');expect(confirmation.message()).toBe('确认将此版本及预检可同步的权重同步到新畅联吗？');await confirmation.dismiss()});
    await dialog.getByRole('button',{name:'确认同步到新畅联'}).click();
    expect(publishWrites).toBe(0);
    page.once('dialog',async confirmation=>{expect(confirmation.type()).toBe('confirm');await confirmation.accept()});
    await dialog.getByRole('button',{name:'确认同步到新畅联'}).click();
    await expect.poll(()=>publishWrites).toBe(1);
    for(const text of ['部分扩展信息未提供：yoloVersion、tags','RK3576','rk-child','640','384','YOLOv11s','123','a'.repeat(64),'smoke, fire','同步成功','自动当前交付','远端读回已确认','current-rk-weight'])
      await expect(details).toContainText(text);
    for(const text of ['冻结类别','本地类别','准备提交','已确认提交','远端未返回 tags','标签补齐待处理'])await expect(details).toContainText(text);
    await expect(details).not.toContainText('阻断发布');
    releasePublish();
  }

  await expect.poll(() => statusReads).toBe(reason==='identity'?1:2);
  await expect.poll(() => publishWrites).toBe(reason==='identity'?0:1);
  if(reason==='identity'){
    await expect.poll(() => publishWrites).toBe(0);
    await expect(dialog.getByRole('button',{name:'确认同步到新畅联'})).toBeDisabled();
    await expect(dialog.getByText(/分析方式已失效/)).toBeVisible();
  }
  else{
    await expect(page.locator('#toast')).toContainText('模型版本和转换产物已同步到新畅联');
  }
});


test('changlian manual publish succeeds through the canonical algorithm version action', async ({page, request}, info) => {
  const project = await (await request.post('/api/projects', {data: {
    name: `畅联云发布成功-${Date.now()}`,
    labels: [{code: 'smoke', display_name: '烟雾'}],
  }})).json();
  const created = await (await request.post(`/api/v12/projects/${project.id}/algorithms`, {data: {
    name: '抽烟检测发布成功',
    industry: '测试',
    algorithm_type: 'yolo_ultralytics',
    remark: '',
  }})).json();
  const algorithmId = created.algorithm.id;
  const versionId = 'v-publish-ready';
  let statusReads = 0;
  let publishWrites = 0;

  await page.route('**/api/v64/external-publish/projects/**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith('/publish')) {
      publishWrites += 1;
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ok: true, published: 1}),
      });
    }
    statusReads += 1;
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        ok: true,
        algorithm: {id: algorithmId, name: '抽烟检测发布成功', external_product_id: 'product-ready'},
        version: {id: versionId, version_name: '20260924073000', external_publish_status: ''},
        publication: null,
        artifacts: [{target: 'original', file_name: 'best.pt'}],
        discovered: [{target: 'original', file_name: 'best.pt', publish_mapping_status: 'mapped'}],
        mapped_artifact_count: 1,
        blocked_artifact_count: 0,
        ignored_artifact_count: 0,
        transport_ready: true,
        transport_issues: [],
        identity_ready: true,
        identity_issues: [],
        publish_ready: true,
        conversion_active: false,
      }),
    });
  });

  await selectIsolatedTestProject(page, project.id);
  await page.addInitScript(() => {
    localStorage.setItem('mc_train_ui_state_v34', JSON.stringify({page: '算法列表'}));
  });
  await page.goto('/');
  await expect.poll(async () => page.evaluate(() => state.uiReady === true)).toBe(true);
  await expect.poll(async () => page.evaluate(() => typeof window.ExternalAlgorithmPublishRuntime?.publishVersion))
    .toBe('function');

  await page.getByRole('button', {name: /算法库/}).click();
  await expect(page.locator('#alg412List')).toBeVisible();
  await page.evaluate(({algorithmId, versionId}) => {
    const asset = (state.algorithms || []).find(row => String(row.id) === String(algorithmId));
    if (!asset) throw new Error('algorithm missing from canonical state');
    Object.assign(asset, {
      source_type: 'EXTERNAL',
      provider_type: 'CHANG_LIAN',
      source_name: '新畅联',
      external_product_id: 'product-ready',
      external_analysis_id: 'analysis-ready',
      external_analysis_ids: ['analysis-ready'],
      external_analyses: [{analysis_id: 'analysis-ready', analysis_name: '视觉智能分析'}],
      external_active: true,
      versions: [{
        id: versionId,
        version_name: '20260924073000',
        training_status: 'SUCCEEDED',
        artifact_verified: true,
        trainable: true,
        model_name: 'best.pt',
        stored_path: '/models/best.pt',
        external_analysis_id: 'analysis-ready',
      }],
      current_version_id: versionId,
    });
    state.alg428Expanded = state.alg428Expanded || {};
    state.alg428Expanded[algorithmId] = true;
    window.renderAlg412?.();
  }, {algorithmId, versionId});

  const card = page.locator('.alg428-card', {hasText: '抽烟检测发布成功'});
  const versionRow = card.locator('.alg428-version-row', {hasText: '20260924073000'});
  const retirementQuery = new URLSearchParams({algorithm:algorithmId, retirement:'status'});
  await expect(versionRow.getByRole('link',{name:'外部退役诊断'})).toHaveAttribute(
    'href', `/app/#/projects/${encodeURIComponent(project.id)}/algorithms?${retirementQuery}`,
  );
  const publishButton = versionRow.locator('[data-external-publish-action]');
  await expect(publishButton).toBeVisible();
  await expect(publishButton).toHaveText('新畅联交付');

  await publishButton.click();
  const dialog=page.locator('[data-external-delivery-dialog="1"]');
  await expect(dialog).toBeVisible();
  await expect.poll(() => statusReads).toBe(1);
  expect(publishWrites).toBe(0);
  await page.setViewportSize({width:1440,height:900});
  await page.screenshot({path:info.outputPath('external-publish-confirm-1440x900.png'),animations:'disabled'});
  page.once('dialog',async confirmation=>{expect(confirmation.type()).toBe('confirm');expect(confirmation.message()).toBe('确认将此版本及预检可同步的权重同步到新畅联吗？');await confirmation.accept()});
  await dialog.getByRole('button',{name:'确认同步到新畅联'}).click();

  await expect.poll(() => statusReads).toBe(2);
  await expect.poll(() => publishWrites).toBe(1);
  await expect(page.locator('#toast')).toContainText('模型版本和转换产物已同步到新畅联');
});


test('stable vendor mapping uses formal tab, preserves drafts and locks returning panels during one save', async ({page},info) => {
  let writes=0, releaseSave, startedSave, failSave=false, rollbackSave=false;
  const started=new Promise(resolve=>startedSave=resolve);
  let config={mapping_history:[{revision:2,target_mappings:{original:{compute_platform_id:'generic',enabled:true}}}],mapping_revision:3,target_mappings:{original:{compute_platform_id:'generic',enabled:true},rockchip:{compute_platform_id:'legacy',chip_mappings:{RK3568:'legacy-child'},enabled:true}}};
  const catalog={revision:7,vendors:[{id:'local-s',name:'算能业务厂商',template_id:'tpu-mlir',adapter:'sophon',enabled:true},{id:'local-r',name:'瑞芯微业务厂商',template_id:'rknn',adapter:'rockchip',enabled:true}],chips:[{id:'chip84',vendor_id:'local-s',name:'BM1684X',sdk_code:'bm1684x',enabled:true},{id:'chip68',vendor_id:'local-r',name:'RK3568',sdk_code:'rk3568',enabled:true}]};
  const platforms=[{computePlatformId:'generic',computePlatformName:'通用原始模型',parentId:'0'},{computePlatformId:'s-parent',computePlatformName:'算能',parentId:'0'},{computePlatformId:'s-child',computePlatformName:'BM1684X',parentId:'s-parent'},{computePlatformId:'r-parent',computePlatformName:'瑞芯微',parentId:'0'},{computePlatformId:'r-child',computePlatformName:'RK3568',parentId:'r-parent'}];
  await page.route('**/api/v64/external-publish/config',async route=>{
    if(route.request().method()==='PUT'){
      writes++;const body=route.request().postDataJSON();
      if(failSave)return route.fulfill({status:409,json:{detail:'映射版本已变化，请核对草稿'}});
      if(rollbackSave){expect(body.replace_target_mappings).toBe(true);expect(body.target_mappings).not.toHaveProperty('vendor:local-s');expect(body.target_mappings).not.toHaveProperty('vendor:local-r');config={...config,target_mappings:body.target_mappings,mapping_revision:5};return route.fulfill({json:{ok:true,config}})}
      expect(body.expected_revision).toBe(3);expect(body.expected_catalog_revision).toBe(7);
      expect(body.target_mappings['vendor:local-s'].chip_mappings).toEqual({chip84:'s-child'});
      expect(body.target_mappings).not.toHaveProperty('vendor:local-r');
      expect(body.target_mappings.rockchip.chip_mappings).toEqual({RK3568:'legacy-child'});
      startedSave();await new Promise(resolve=>releaseSave=resolve);
      config={...config,target_mappings:body.target_mappings,mapping_revision:4};
    }
    await route.fulfill({json:{ok:true,config,local_catalog:catalog,compute_platforms:platforms,mapping_diagnostics:{vendors:{},legacy_proposals:[]}}});
  });
  await page.goto('/');
  await expect.poll(()=>page.evaluate(()=>typeof window.setPage==='function'&&state.uiReady===true)).toBe(true);
  const enter=async()=>{
    await page.evaluate(()=>window.setPage('平台对接'));
    await page.locator('[data-external-platform-tab="vendor"]').click();
    await expect(page.locator('[data-external-publish-panel="1"]')).toBeVisible();
  };
  await enter();
  const vendor=page.locator('[data-local-vendor="local-s"]');
  const chip=vendor.getByRole('combobox',{name:/对应的新畅联芯片$/});
  const openVendor=async()=>{
    if(!await vendor.evaluate(row=>row.open))await vendor.locator('summary').click();
    await expect(chip).toBeVisible();
  };
  await openVendor();
  await vendor.getByRole('combobox',{name:'新畅联厂商 / 父级分类'}).selectOption('s-parent');
  await chip.selectOption('s-child');
  await page.evaluate(()=>window.setPage('工作台'));await enter();
  await openVendor();
  await expect(chip).toHaveValue('s-child');
  await page.locator('#externalPublishSave').click();await started;
  await page.evaluate(()=>window.setPage('工作台'));await enter();
  await expect(page.locator('#externalPublishSave')).toBeDisabled();
  await openVendor();
  await expect(chip).toBeDisabled();
  releaseSave();await expect(page.locator('#externalPublishSave')).toBeEnabled();
  await expect(chip).toBeVisible();
  await expect(chip).toHaveValue('s-child');
  expect(writes).toBe(1);
  await page.reload();await expect.poll(()=>page.evaluate(()=>typeof window.setPage==='function'&&state.uiReady===true)).toBe(true);await enter();
  await openVendor();
  await page.evaluate(()=>window.ExternalAlgorithmPlatformRuntime.render({reload:false}));
  await expect(chip).toBeVisible();
  await expect(chip).toHaveValue('s-child');
  await expect(page.locator('[data-local-vendor]')).toHaveCount(2);
  await page.screenshot({path:info.outputPath('stable-vendor-mapping.png'),fullPage:true});
  failSave=true;
  await chip.selectOption({label:'尚未绑定'});
  await page.locator('#externalPublishSave').click();
  await expect(page.locator('#externalPublishSave')).toBeEnabled();
  await expect(page.locator('[data-mapping-dirty]')).toContainText('未保存');
  await expect(chip).toHaveValue('');
  expect(config.target_mappings['vendor:local-s'].chip_mappings).toEqual({chip84:'s-child'});
  failSave=false;rollbackSave=true;
  await page.locator('.external-vendor-advanced > summary').click();
  await page.locator('[data-mapping-restore]').click();
  await page.locator('#externalPublishSave').click();
  await expect(page.locator('#externalPublishSave')).toBeEnabled();
  await expect.poll(()=>config.mapping_revision).toBe(5);
  expect(writes).toBe(3);

});
