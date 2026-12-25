import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import {test, expect} from '@playwright/test';

// Isolated UI contract fixtures. These are not SDK compilation or hardware evidence.
const uiCatalog={
  revision:1,
  vendors:[{id:'v-atlas',name:'华为 Atlas',template_id:'atlas-atc'},{id:'v-rk',name:'瑞芯微',template_id:'rknn'},{id:'v-s',name:'算能',template_id:'tpu-mlir'}],
  templates:[{id:'atlas-atc',adapter:'ascend'},{id:'rknn',adapter:'rockchip'},{id:'tpu-mlir',adapter:'sophon'}],
  chips:[['Ascend310P3','v-atlas'],['rk3568','v-rk'],['rk3576','v-rk'],['bm1684x','v-s'],['bm1688','v-s']].map(([id,vendor_id])=>({id,vendor_id,name:id.startsWith('bm')||id.startsWith('rk')?id.toUpperCase():id,sdk_code:id,enabled:true}))
};
// Secondary catalog actions are deliberately grouped under the same row's "更多" menu.
async function clickCatalogSecondary(row,label) {
  const more=row.locator('.catalog-more');
  if (!(await more.evaluate(el=>el.open))) await more.locator('summary').click();
  await row.getByRole('button',{name:label,exact:true}).click();
}
function rknnCatalog(resourceId) {
  return {
    ...uiCatalog,
    templates: uiCatalog.templates.map(template => ({...template, implemented: true})),
    chip_capabilities: Object.fromEntries(uiCatalog.chips.filter(chip => chip.vendor_id === 'v-rk').map(chip => [chip.id, {
      resources: [{
        resource_id: resourceId,
        last_checked_at: '2026-12-25T00:00:00Z',
        detection_state: 'available',
        status_label: '可转换',
      }],
    }])),
  };
}
test.beforeEach(async({page})=>{
  await page.route('**/api/v39/deploy/catalog',route=>route.fulfill({json:uiCatalog}));
  await page.route('**/api/v39/projects/*/deploy/resolve',async route=>{
    const body=route.request().postDataJSON(),p=body.params||{};
    const context=await page.evaluate(()=>({resources:state.conv428Resources||[],defaults:state.conv428ModelDefaults||{}}));
    const resource=context.resources.find(r=>r.id===body.resource_id);
    const chips=uiCatalog.chips.filter(c=>c.vendor_id===p.local_vendor_id),chip=chips.find(c=>c.id===p.local_chip_id);
    const matrix=resource?.chip_capabilities||resource?.precision_capabilities;
    const entry=matrix&&chip?(matrix[chip.sdk_code]||matrix[chip.id]||matrix[String(chip.id).toLowerCase()]):undefined;
    const explicit=Array.isArray(entry)?entry:(Array.isArray(entry?.precisions)?entry.precisions:[]);
    const allowed=body.target==='sophon'?['fp16']:body.target==='rockchip'?(matrix?[...new Set(explicit.map(value=>String(value).toLowerCase()).filter(value=>['fp16','int8'].includes(value)))]:['fp16','int8']):['fp16','fp32'];
    const supported=resource?.status==='ready'&&[...(resource.supported_chips||[]),...(resource.detected_soc_versions||[])].includes(chip?.sdk_code)&&(!matrix||allowed.length>0);
    const precision=p.precision||allowed[0],ready=!!supported&&allowed.includes(precision);
    const height=p.input_height||p.input_size||context.defaults.input_height||context.defaults.input_size||640;
    const width=p.input_width||p.input_size||context.defaults.input_width||context.defaults.input_size||640;
    await route.fulfill({json:{ready,status:ready?'convertible':'not_convertible',errors:ready?[]:['没有已检测通过的芯片合同或尚未选择目标'],
      allowed_precisions:allowed,parameter_sources:{precision:p.precision?'用户自定义':'SDK/芯片约束'},
      params:{...p,chip:chip?.sdk_code,soc_version:body.target==='ascend'?chip?.sdk_code:undefined,precision,
        input_width:width,input_height:height,batch:1,num_core:1,dynamic:false,
        preprocessing:p.preprocessing||{owner:'caller',pixel_format:'rgb',mean:[0,0,0],scale:[1/255,1/255,1/255],letterbox:true}},
      chip_options:chips.map(c=>({...c,status_label:resource?.status==='ready'?'可转换':'转换服务不可用'}))}});
  });
});


async function selectIsolatedTestProject(page, projectId) {
  await page.route('**/api/v53/bootstrap/snapshot**', async route => {
    const url = new URL(route.request().url());
    url.searchParams.set('preferred_project_id', projectId);
    await route.continue({url: url.toString()});
  });
}


function bmp(width = 128, height = 96) {
  const rowBytes = Math.ceil(width * 3 / 4) * 4;
  const buffer = Buffer.alloc(54 + rowBytes * height);
  buffer.write('BM', 0, 'ascii');
  buffer.writeUInt32LE(buffer.length, 2);
  buffer.writeUInt32LE(54, 10);
  buffer.writeUInt32LE(40, 14);
  buffer.writeInt32LE(width, 18);
  buffer.writeInt32LE(height, 22);
  buffer.writeUInt16LE(1, 26);
  buffer.writeUInt16LE(24, 28);
  buffer.writeUInt32LE(rowBytes * height, 34);
  buffer.fill(120, 54);
  return buffer;
}


test('vision providers, candidate review, and vendor target parameters are explicit', async ({page, request}) => {
  const project = await (await request.post('/api/projects', {data: {
    name: `模型转换浏览器-${Date.now()}`,
    labels: [{code: 'fire', display_name: '明火'}]
  }})).json();
  const upload = await request.post(`/api/projects/${project.id}/images`, {multipart: {
    dataset_id: 'default', files: {name: 'candidate.bmp', mimeType: 'image/bmp', buffer: bmp()}
  }});
  const image = (await upload.json()).uploaded[0];
  const annotation = await request.post(`/api/projects/${project.id}/annotations/${image.id}`, {data: {boxes: [{
    class_id: 0, label: 'fire', x1: 10, y1: 8, x2: 90, y2: 70
  }], expected_version: image.annotation_version, source_content_sha256: image.content_sha256}});
  expect(annotation.ok(), await annotation.text()).toBeTruthy();
  const configured = await request.post('/api/v35/model-configs', {data: {
    name: '浏览器默认视觉模型', provider_type: 'ollama', provider_adapter: 'ollama',
    model_kind: 'vlm', detect_url: 'http://127.0.0.1:11434', model_name: 'qwen2.5vl:3b',
    default_for_annotation: true
  }});
  expect(configured.ok()).toBeTruthy();
  const vendorAlgorithmId = 'vendor-target-algorithm';
  const vendorVersionId = 'vendor-target-version';
  await page.route(`**/api/v42/projects/${project.id}/algorithms/${vendorAlgorithmId}/versions/${vendorVersionId}/deployments*`, route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      algorithm: {id: vendorAlgorithmId, name: '厂商转换参数'},
      version: {id: vendorVersionId, version_name: '20260924080000', model_name: 'best.pt', stored_path: '/models/best.pt'},
      items: []
    })
  }));
  await page.route(/\/api\/v39\/deploy\/resources(?:\?.*)?$/, route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({items: [
      {id:'onnx-ready', name:'Ultralytics ONNX', kind:'ultralytics', mode:'local', status:'ready', targets:['onnx'], message:'ONNX ready'},
      {id:'paddle-ready', name:'Paddle Export', kind:'paddle', mode:'local', status:'ready', targets:['paddle_inference'], message:'Paddle ready'},
      {id:'trt-ready', name:'TensorRT 4090', kind:'tensorrt', mode:'local', status:'ready', targets:['tensorrt'], message:'TensorRT ready'},
      {id:'atlas-ready', name:'Atlas CANN', kind:'ascend', mode:'local', status:'ready', targets:['ascend'], detected_soc_versions:['Ascend310P3'], message:'CANN ready'},
      {id:'rknn-ready', name:'RKNN Toolkit', kind:'rockchip', mode:'local', status:'ready', targets:['rockchip'], supported_chips:['rk3568','rk3576'], supported_precisions:['fp16','int8'], message:'RKNN ready'},
      {id:'sophon-ready', name:'TPU-MLIR', kind:'sophon', mode:'local', status:'ready', targets:['sophon'], supported_chips:['bm1684x','bm1688','cv186x'], supported_precisions:['fp16'], message:'Sophon ready'}
    ]})
  }));
  await page.addInitScript(projectId => {
    localStorage.setItem('mc_train_ui_state_v34', JSON.stringify({projectId, page: '模型配置'}));
  }, project.id);
  await selectIsolatedTestProject(page, project.id);
  await page.goto('/');
  await expect.poll(() => page.evaluate(() => state.uiReady === true)).toBe(true);

  await page.evaluate(() => window.setPage('模型配置'));
  await page.locator('[data-model-config-panel]').getByRole('button', {name: '新增视觉模型', exact: true}).click();
  const modelDialog = page.getByRole('dialog');
  await expect(modelDialog.locator('#mcProviderAdapter')).toBeVisible();
  await expect(modelDialog.locator('#mcProviderAdapter option')).toHaveText([
    /火山方舟/, /阿里云千问/, /OpenAI 兼容/, /Ollama/, /WeVisOne/
  ]);
  await expect(modelDialog.locator('#mcApiKey')).toHaveValue('');
  await expect(modelDialog.locator('#mcAnnPrompt')).toBeVisible();
  await modelDialog.getByRole('button', {name: '取消'}).click();

  await page.evaluate(() => window.setPage('自动标注及清洗'));
  await page.getByRole('button', {name: /创建AI标注任务/}).click();
  const createAiDialog = page.getByRole('dialog', {name: '创建AI自动标注任务'});
  await expect(createAiDialog.getByText('浏览器默认视觉模型', {exact: true})).toBeVisible();
  await createAiDialog.locator('#ai429LabelGrid button', {hasText:'fire'}).click();
  await expect(createAiDialog.locator('#ai429Labels')).toHaveValue('fire');
  await createAiDialog.locator('summary').filter({hasText:'高级设置'}).click();
  const reference=createAiDialog.locator('#ai429RefGrid button').first();
  await expect(reference).toBeVisible();
  await reference.click();
  await expect.poll(()=>page.evaluate(()=>state.ai429RefSelected.size)).toBe(1);
  await expect(createAiDialog.locator('#ai429Labels')).toHaveValue('fire');
  await expect(createAiDialog.locator('#ai429ReferenceCount')).toContainText('仅记录，不发送给模型，不改变任务标签');
  await createAiDialog.getByRole('button', {name: '取消'}).click();

  await page.route(`**/api/v60/projects/${project.id}/annotation-tasks/fake-task/candidates?*`, route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      total: 1,
      items: [{
        image_id: image.id,
        filename: image.filename,
        url: image.url,
        status: 'success',
        boxes: [{label: 'fire', confidence: 0.95, x1: 10, y1: 8, x2: 90, y2: 70}]
      }]
    })
  }));
  await page.evaluate(() => window.reviewAiLabel427('fake-task'));
  const reviewPage = page.locator('.ai-review-page-shell');
  // Compact review layout deliberately hides this explanatory paragraph;
  // the safety statement still must exist in the canonical page contract.
  await expect(reviewPage.getByText(/不会自动写入正式标注/)).toHaveText(/不会自动写入正式标注/);
  await expect(reviewPage.locator('.data412-box')).toBeVisible();
  await reviewPage.getByText('整批任务操作',{exact:true}).click();
  await expect(reviewPage.getByRole('button',{name:/通过剩余全部/})).toBeVisible();
  await reviewPage.getByRole('button', {name: '暂不处理'}).click();
  await expect(reviewPage).toHaveCount(0);

  await page.evaluate(([aid, vid]) => window.openVersionConvert428(aid, vid), [vendorAlgorithmId, vendorVersionId]);
  const versionDialog = page.getByRole('dialog', {name: '版本转换'});
  await expect(versionDialog).toBeVisible();
  await versionDialog.getByRole('button', {name: '选择转换目标'}).click();
  const conversionDialog = page.getByRole('dialog', {name: '新建版本转换'});
  await expect(conversionDialog).toBeVisible();
  await expect(conversionDialog.locator('input[name="conv428Target"]')).toHaveCount(6);

  await conversionDialog.locator('input[name="conv428Target"][value="onnx"]').check();
  await expect(conversionDialog.locator('#conv428Opset')).toBeVisible();
  await expect(conversionDialog.locator('.conversion560-advanced #conv428OnnxFields')).toHaveCount(0);
  await expect(conversionDialog.locator('#conv428Resource')).toContainText('Ultralytics ONNX');

  await conversionDialog.locator('input[name="conv428Target"][value="paddle_inference"]').check();
  await expect(conversionDialog.locator('#conv428Resource')).toContainText('Paddle Export');

  await conversionDialog.locator('input[name="conv428Target"][value="ascend"]').check();
  await expect(conversionDialog.locator('#conv428Chip')).toHaveValue('Ascend310P3');

  await conversionDialog.locator('input[name="conv428Target"][value="rockchip"]').check();
  await expect(conversionDialog.locator('#conv428Chip')).toHaveValue('');
  await expect(conversionDialog.locator('[data-convert-submit]')).toBeDisabled();
  await conversionDialog.locator('#conv428Chip').selectOption('rk3568');
  await expect(conversionDialog.locator('.convert428-resource-status')).toContainText('RKNN Toolkit');

  await conversionDialog.locator('input[name="conv428Target"][value="tensorrt"]').check();
  await expect(conversionDialog.locator('#conv428TargetEnvironment')).toBeVisible();
  await expect(conversionDialog.locator('.conversion560-advanced #conv428TensorRtFields')).toHaveCount(0);
  await expect.poll(()=>conversionDialog.locator('#conv428Precision option[value="bf16"]:enabled').count()).toBe(0);

  await conversionDialog.locator('input[name="conv428Target"][value="sophon"]').check();
  await expect.poll(()=>conversionDialog.locator('#conv428Precision option[value="bf16"]:enabled').count()).toBe(0);
  await expect(conversionDialog.locator('#conv428Precision option[value="int8"]')).toBeDisabled();
  await expect(conversionDialog.locator('#conv428Chip option')).toHaveText(['请选择目标芯片',/BM1684X.*可转换/,/BM1688.*可转换/]);
  await conversionDialog.locator('#conv428Chip').selectOption('bm1688');
  await expect(conversionDialog.locator('#conv428Chip')).toHaveValue('bm1688');
  await conversionDialog.locator('#conv428Chip').selectOption('bm1684x');
  await expect(conversionDialog.locator('#conv428Width')).toBeVisible();
  await expect(conversionDialog.locator('#conv428Height')).toBeVisible();
  await expect(conversionDialog.locator('#conv428SophonBatch')).toHaveValue('1');
  await expect(conversionDialog.locator('#conv428Preprocess')).toBeVisible();
  await expect(conversionDialog.locator('.conversion560-advanced #conv428Preprocess')).toHaveCount(0);
});

test('version conversion shows configured compiler resources and their readiness', async ({page, request}) => {
  const project = await (await request.post('/api/projects', {data: {
    name: `转换资源浏览器-${Date.now()}`,
    labels: [{code: 'fire', display_name: '明火'}]
  }})).json();
  const algorithmId = 'algorithm-resource-test';
  const versionId = 'version-resource-test';
  await page.route(`**/api/v42/projects/${project.id}/algorithms/${algorithmId}/versions/${versionId}/deployments*`, route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      algorithm: {id: algorithmId, name: '转换资源算法'},
      version: {id: versionId, version_name: '20260829120000', model_name: 'best.pt', stored_path: 'C:\\models\\best.pt'},
      items: []
    })
  }));
  await page.route(/\/api\/v39\/deploy\/resources(?:\?.*)?$/, route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({items: [
      {id: 'rknn-windows', name: 'Windows RKNN-Toolkit2', kind: 'rockchip', mode: 'local', status: 'missing', targets: [], message: '未检测到 RKNN-Toolkit2；建议配置 Linux/WSL2 或远程转换节点'},
      {id: 'atlas-remote', name: 'Atlas 远程转换节点', kind: 'ascend', mode: 'remote', status: 'unchecked', targets: [], message: '尚未检测远程服务'}
    ]})
  }));
  await page.addInitScript(projectId => {
    localStorage.setItem('mc_train_ui_state_v34', JSON.stringify({projectId, page: '工作台'}));
  }, project.id);
  await selectIsolatedTestProject(page, project.id);
  await page.goto('/');
  await expect.poll(() => page.evaluate(() => state.uiReady === true)).toBe(true);
  await page.evaluate(async () => { if (window.__clInit) await window.__clInit(); });
  await expect(page.getByRole('button', {name: /算法库/})).toBeVisible();
  await page.evaluate(([aid, vid]) => window.openVersionConvert428(aid, vid), [algorithmId, versionId]);
  const historyDialog = page.getByRole('dialog', {name: '版本转换'});
  await expect(historyDialog).toBeVisible();
  await historyDialog.getByRole('button', {name: '选择转换目标'}).click();
  const createDialog = page.getByRole('dialog', {name: '新建版本转换'});
  await expect(createDialog).toBeVisible();
  await createDialog.locator('input[name="conv428Target"][value="rockchip"]').check();
  await expect(createDialog.locator('.convert428-resource-status')).toContainText('Windows RKNN-Toolkit2');
  await expect(createDialog.locator('.convert428-resource-status')).toContainText('未检测到 RKNN-Toolkit2');
  // Resource configuration stays in the original deployment resource page;
  // the conversion modal exposes explicit SDK detection and a refresh entry.
  await expect(createDialog.getByRole('button', {name: '检测当前资源'})).toBeVisible();
  await expect(createDialog.getByRole('button', {name: '刷新资源'})).toBeVisible();
  await createDialog.getByRole('button', {name: '取消'}).click();
  await expect(historyDialog).toBeVisible();
});

test('module graph is cache-busted and exposes platform helpers', async ({page, request}) => {
  const main = await request.get('/static/main.mjs');
  expect(await main.text()).toMatch(/\.\/modules\/materials\.js\?v=\d+/);

  await page.goto('/');
  await expect.poll(() => page.evaluate(() => state.uiReady === true)).toBe(true);
  await expect.poll(() => page.evaluate(() => typeof window.PlatformCore?.materials?.labelDisplay)).toBe('function');
});


test('deployment resource editor exposes service-node Agent for RKNN', async ({page, request}) => {
  const project = await (await request.post('/api/projects', {data: {
    name: `RKNN-Agent-资源-${Date.now()}`,
    labels: []
  }})).json();
  const algorithmId = 'algorithm-rknn-agent-resource';
  const versionId = 'version-rknn-agent-resource';

  await page.route(`**/api/v42/projects/${project.id}/algorithms/${algorithmId}/versions/${versionId}/deployments*`, route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      algorithm: {id: algorithmId, name: 'RKNN Agent 算法'},
      version: {id: versionId, version_name: '20260924070000', model_name: 'best.pt', stored_path: '/models/best.pt'},
      items: []
    })
  }));
  await page.route(/\/api\/v39\/deploy\/resources(?:\?.*)?$/, route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({items: [{
      id: 'rknn-agent-ui',
      name: 'RKNN 服务节点 Agent',
      kind: 'rockchip',
      mode: 'agent',
      status: 'ready',
      targets: ['rockchip'],
      last_checked_at: '2026-12-25T00:00:00Z',
      detection: {state: 'available', checked_at: '2026-12-25T00:00:00Z'},
      supported_chips: ['rk3568', 'rk3576'],
      supported_precisions: ['fp16', 'int8'],
      chip_capabilities: {rk3568: {precisions: ['fp16', 'int8']}, rk3576: {precisions: ['fp16']}},
      agent_nodes: [{node_id: 'rknn-agent-01', display_name: 'RKNN Agent 01'}]
    }]})
  }));
  await page.route('**/api/v39/deploy/catalog',route=>route.fulfill({json:rknnCatalog('rknn-agent-ui')}));

  await selectIsolatedTestProject(page, project.id);
  await page.addInitScript(() => {
    localStorage.setItem('mc_train_ui_state_v34', JSON.stringify({page: '算法列表'}));
  });
  await page.goto('/');
  await expect.poll(() => page.evaluate(() => state.uiReady === true)).toBe(true);
  await expect.poll(
    () => page.evaluate(() => typeof state !== 'undefined' && state.uiReady === true && typeof window.openDeployResourceModal === 'function'),
    {timeout: 20_000},
  ).toBe(true);

  await page.evaluate(() => window.openDeployResourceModal());
  const dialog = page.getByRole('dialog', {name: '新增部署资源'});
  await expect(dialog).toBeVisible();
  await expect(dialog.locator('#drMode option')).toHaveText([
    '本机',
    '远程转换服务器',
    '服务节点 Agent',
  ]);
  await dialog.locator('#drMode').selectOption('agent');
  await dialog.locator('#drKind').selectOption('rockchip');
  await expect(dialog.locator('#drLocal')).toHaveClass(/hidden/);
  await expect(dialog.locator('#drRemote')).toHaveClass(/hidden/);
  await dialog.getByRole('button', {name: '关闭'}).click();

  // The retired deployment-center page is intentionally not restored. Verify the
  // same Agent and RKNN chip contract through the canonical version-conversion owner.
  await page.evaluate(([aid, vid]) => window.openVersionConvert428(aid, vid), [algorithmId, versionId]);
  const historyDialog = page.getByRole('dialog', {name: '版本转换'});
  await expect(historyDialog).toBeVisible();
  await historyDialog.getByRole('button', {name: '选择转换目标'}).click();

  const createDialog = page.getByRole('dialog', {name: '新建版本转换'});
  await expect(createDialog).toBeVisible();
  await createDialog.locator('input[name="conv428Target"][value="rockchip"]').check();
  await expect(createDialog.locator('#conv428Resource')).toHaveValue('rknn-agent-ui');
  await expect(createDialog.locator('#conv428Resource')).toContainText('RKNN 服务节点 Agent');
  await expect(createDialog.locator('#conv428Chip')).toHaveValue('');
  await expect(createDialog.locator('[data-convert-submit]')).toBeDisabled();
  await createDialog.locator('#conv428Chip').selectOption('rk3568');
  expect(await createDialog.locator('#conv428Chip').evaluate(node => node.tagName)).toBe('SELECT');
  await expect(createDialog.locator('#conv428Chip option')).toHaveText(['请选择目标芯片',/RK3568.*可转换/,/RK3576.*可转换/]);
  await expect(createDialog.locator('.convert428-resource-status')).toContainText('RK3568');
  await expect(createDialog.locator('.convert428-resource-status')).toContainText('RK3576');
  await createDialog.locator('#conv428Chip').selectOption('rk3576');
  await expect(createDialog.locator('#conv428Precision option[value="fp16"]')).toBeEnabled();
  await expect(createDialog.locator('#conv428Precision option[value="int8"]')).toBeDisabled();
});

test('RKNN converted_unverified job exposes board verification and upgrades after real task success', async ({page, request}) => {
  const project = await (await request.post('/api/projects', {data: {
    name: `RKNN板端验证-${Date.now()}`,
    labels: []
  }})).json();
  const algorithmId = 'rknn-board-algorithm';
  const versionId = 'rknn-board-version';
  let hardwarePost = null;
  let taskReads = 0;
  let jobVerified = false;
  let releaseHardwareSuccess;
  const hardwareSuccessGate = new Promise(resolve => { releaseHardwareSuccess = resolve; });

  await page.route(`**/api/v42/projects/${project.id}/algorithms/${algorithmId}/versions/${versionId}/deployments*`, route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      algorithm: {id: algorithmId, name: 'RKNN 板端算法'},
      version: {id: versionId, version_name: '20260924090000', model_name: 'best.pt', stored_path: '/models/best.pt'},
      items: [{
        id: 'rk-job-1',
        source_name: 'best.pt',
        target: 'rockchip',
        target_name: '瑞芯微 RKNN',
        status: 'done',
        stage: jobVerified ? 'hardware_verified' : 'converted_unverified',
        progress: 100,
        conversion_status: jobVerified ? 'hardware_verified' : 'converted_unverified',
        validation_status: jobVerified ? 'hardware_verified' : 'converted_unverified',
        hardware_verified: jobVerified,
        runtime_verified: jobVerified,
        hardware_verification: jobVerified ? {
          task_id: 'rk-board-task-1',
          execution_generation: 1,
          verified_at: '2026-09-19T01:02:03+00:00',
          node_id: 'rk3568-board-01',
          chip: 'rk3568',
          rknn_lite_version: '2.3.2',
          inference_ms: 12.34,
          output_count: 3,
          output_shapes: [[1, 84, 8400]]
        } : null,
        params: {chip: 'rk3568', precision: 'fp16'},
        resource_name: 'RKNN Agent',
        outputs: [{name:'model_rk3568.rknn', size_mb:1, exists:true, download_url:'/fake/model.rknn'}],
        package_url: '/fake/deploy.zip'
      }]
    })
  }));
  await page.route(`**/api/v39/projects/${project.id}/deploy/jobs/rk-job-1/hardware-tests/preflight`, async route => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        ok: true,
        ready: true,
        already_verified: false,
        chip: 'rk3568',
        model: {
          file_name: 'model_rk3568.rknn',
          size_bytes: 1024,
          sha256: 'a'.repeat(64)
        },
        board_nodes: [{
          node_id: 'rk3568-board-01',
          display_name: 'RK3568 验收板',
          build_id: 'board-build',
          chip: 'rk3568',
          rknn_lite_version: '2.3.2'
        }],
        reason: '',
        solution: ''
      })
    });
  });
  await page.route(`**/api/v39/projects/${project.id}/deploy/jobs/rk-job-1/hardware-tests`, async route => {
    hardwarePost = route.request().postDataBuffer();
    await route.fulfill({
      status: 202,
      contentType: 'application/json',
      body: JSON.stringify({
        id: 'rk-board-task-1',
        task_id: 'rk-board-task-1',
        status: 'QUEUED',
        phase: 'QUEUED',
        progress_percent: 0
      })
    });
  });
  await page.route(`**/api/v39/projects/${project.id}/deploy/jobs/rk-job-1/hardware-tests/report*`, async route => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        ok: true,
        report_version: 1,
        status: 'passed',
        acceptance_scope: 'rknn_runtime_hardware',
        model: {file_name: 'model_rk3568.rknn', size_bytes: 1024, sha256: 'a'.repeat(64)},
        target: {chip: 'rk3568', precision: 'fp16'},
        board: {node_id: 'rk3568-board-01', rknn_lite_version: '2.3.2'},
        verification: {
          task_id: 'rk-board-task-1',
          execution_generation: 1,
          verified_at: '2026-09-19T01:02:03+00:00',
          engine: 'rknn-lite2',
          input: {file_name: 'board-test.bmp', size_bytes: 1234, sha256: 'b'.repeat(64)},
          inference_ms: 12.34,
          output_count: 3,
          output_shapes: [[1, 84, 8400]]
        },
        accuracy_verified: false,
        statement: '本报告仅证明该 RKNN 产物已在匹配 Rockchip 板卡上完成 RKNNLite Runtime 推理验证，不代表算法准确率或业务效果验收。'
      })
    });
  });
  await page.route(`**/api/v62/projects/${project.id}/tasks/rk-board-task-1`, async route => {
    taskReads += 1;
    const done = taskReads >= 2;
    if (done) {
      await hardwareSuccessGate;
      jobVerified = true;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        id: 'rk-board-task-1',
        task_id: 'rk-board-task-1',
        status: done ? 'SUCCEEDED' : 'RUNNING',
        phase: done ? 'FINALIZING' : 'RKNN_LITE_INFERENCE',
        progress_percent: done ? 100 : 45,
        worker_id: 'agent:rk3568-board-01'
      })
    });
  });

  await selectIsolatedTestProject(page, project.id);
  await page.addInitScript(() => {
    localStorage.setItem('mc_train_ui_state_v34', JSON.stringify({
      page: '算法列表'
    }));
  });
  await page.goto('/');
  await expect.poll(() => page.evaluate(() => state.uiReady === true)).toBe(true);
  await expect.poll(async () => page.evaluate(expectedProjectId => ({
    uiReady: state.uiReady === true,
    projectId: String(state.project?.id || ''),
    opener: typeof window.openVersionConvert428,
    expectedProjectId: String(expectedProjectId),
  }), project.id)).toEqual({
    uiReady: true,
    projectId: String(project.id),
    opener: 'function',
    expectedProjectId: String(project.id),
  });
  await page.evaluate(([aid, vid]) => window.openVersionConvert428(aid, vid), [algorithmId, versionId]);

  const historyDialog = page.getByRole('dialog', {name: '版本转换'});
  await expect(historyDialog).toBeVisible();
  const job = historyDialog.locator('.convert428-job', {hasText: '瑞芯微 RKNN'});
  await expect(job.getByText('转换完成 · 待板端验证')).toBeVisible();
  await expect(job.getByText(/RKNN 文件已生成/)).toBeVisible();
  await job.getByRole('button', {name: '板端验证'}).click();
  const dialog = page.getByRole('dialog', {name: 'RKNN 板端验证'});
  await expect(dialog.getByText(/验收条件已满足/)).toBeVisible();
  await expect(dialog.getByText(/RK3568 验收板 · RKNNLite 2\.3\.2/)).toBeVisible();
  await expect(dialog.getByRole('button', {name: '开始板端验证'})).toBeEnabled();
  await dialog.locator('#rknnVerifyFile').setInputFiles({
    name: 'board-test.bmp',
    mimeType: 'image/bmp',
    buffer: bmp(64, 64)
  });
  await dialog.getByRole('button', {name: '开始板端验证'}).click();

  const live = dialog.locator('[data-rknn-verify-live]');
  await expect(live).toBeVisible();
  await page.evaluate(() => {
    window.__rknnVerifyStableShell = document.querySelector('[data-rknn-verify-live]');
    window.__rknnVerifyStableBar = document.querySelector('[data-rknn-verify-bar]');
  });
  await expect.poll(() => taskReads).toBeGreaterThan(0);
  await expect(live).toContainText('45%', {timeout: 5_000});
  await expect(live.locator('[data-rknn-verify-bar]')).toHaveAttribute('data-progress', '45.00');
  expect(await page.evaluate(() => ({
    shell: window.__rknnVerifyStableShell === document.querySelector('[data-rknn-verify-live]'),
    bar: window.__rknnVerifyStableBar === document.querySelector('[data-rknn-verify-bar]'),
  }))).toEqual({shell:true, bar:true});
  releaseHardwareSuccess();
  await expect.poll(() => taskReads, {timeout: 5_000}).toBeGreaterThanOrEqual(2);
  expect(hardwarePost).not.toBeNull();
  await expect(page.getByRole('dialog', {name: 'RKNN 板端验证'})).toHaveCount(0);
  await expect(job.getByText(/实机已验证/)).toBeVisible();
  await expect(job.getByText(/推理 12\.34 ms/)).toBeVisible();
  await expect(job.getByRole('button', {name: '板端验证'})).toHaveCount(0);
  await job.getByRole('button', {name: '验收报告'}).click();
  const reportDialog = page.getByRole('dialog', {name: 'RKNN 实机验收报告'});
  await expect(reportDialog.getByText('板端 Runtime 验收通过')).toBeVisible();
  await expect(reportDialog.getByText('rk3568-board-01')).toBeVisible();
  await expect(reportDialog.getByText('2.3.2')).toBeVisible();
  await expect(reportDialog.getByText(/不代表算法准确率/)).toBeVisible();
  await expect(reportDialog.getByRole('link', {name: '下载 JSON 报告'})).toHaveAttribute('href', /hardware-tests\/report\?download=true/);
});


test('RKNN Agent INT8 conversion submits frozen calibration selection from the UI', async ({page, request}) => {
  const project = await (await request.post('/api/projects', {data: {
    name: `RKNN-INT8-${Date.now()}`,
    labels: [{code: 'fire', display_name: '明火'}]
  }})).json();
  const algorithmId = 'algorithm-rknn-int8';
  const versionId = 'version-rknn-int8';
  let submitted = null;
  let created = false;

  await page.route(`**/api/v42/projects/${project.id}/algorithms/${algorithmId}/versions/${versionId}/deployments*`, route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      algorithm: {id: algorithmId, name: 'RKNN INT8 算法'},
      version: {id: versionId, version_name: '20260918193000', model_name: 'best.pt', stored_path: 'models/best.pt'},
      items: created ? [{id: 'rknn-int8-job', target: 'rockchip', target_name: '瑞芯微 RKNN', status: 'running', stage: 'RKNN 编译中', progress: 37, message: '正在生成 RKNN 产物', params: {chip: 'rk3568', precision: 'int8'}, resource_name: 'RKNN Agent · RK3568', outputs: []}] : []
    })
  }));
  await page.route(/\/api\/v39\/deploy\/resources(?:\?.*)?$/, route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({items: [{
      id: 'rknn-agent-int8',
      name: 'RKNN Agent · RK3568',
      kind: 'rockchip',
      mode: 'agent',
      status: 'ready',
      targets: ['rockchip'],
      message: '检测到 1 个在线 Agent 可执行 RKNN 转换',
      last_checked_at: '2026-12-25T00:00:00Z',
      detection: {state: 'available', checked_at: '2026-12-25T00:00:00Z'},
      supported_chips: ['rk3568', 'rk3576'],
      supported_precisions: ['fp16', 'int8'],
      chip_capabilities: {rk3568: {precisions: ['fp16', 'int8']}, rk3576: {precisions: ['fp16']}},
      agent_nodes: [{node_id: 'node-rknn', display_name: 'RKNN 转换节点'}]
    }]})
  }));
  await page.route('**/api/v39/deploy/catalog',route=>route.fulfill({json:rknnCatalog('rknn-agent-int8')}));
  await page.route(`**/api/v39/projects/${project.id}/deploy/jobs`, async route => {
    if (route.request().method() !== 'POST') {
      await route.continue();
      return;
    }
    submitted = route.request().postDataJSON();
    created = true;
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ok: true, job: {id: 'rknn-int8-job', status: 'queued'}})
    });
  });

  await selectIsolatedTestProject(page, project.id);
  await page.addInitScript(() => {
    localStorage.clear();
    localStorage.setItem('mc_train_ui_state_v34', JSON.stringify({page: '工作台'}));
  });
  await page.goto('/');
  await expect.poll(() => page.evaluate(() => state.uiReady === true)).toBe(true);
  await page.evaluate(async () => { if (window.__clInit) await window.__clInit(); });
  await page.evaluate(() => {
    state.datasets = [{id: 'calibration-dataset', name: 'INT8 校准集'}];
    state.datasetId = 'calibration-dataset';
  });
  await page.evaluate(([aid, vid]) => window.openVersionConvert428(aid, vid), [algorithmId, versionId]);

  const historyDialog = page.getByRole('dialog', {name: '版本转换'});
  await expect(historyDialog).toBeVisible();
  await historyDialog.getByRole('button', {name: '选择转换目标'}).click();

  const dialog = page.getByRole('dialog', {name: '新建版本转换'});
  await dialog.locator('input[name="conv428Target"][value="rockchip"]').check();
  await expect(dialog.locator('#conv428Resource')).toHaveValue('rknn-agent-int8');
  await expect(dialog.locator('#conv428Chip')).toHaveValue('');
  await expect(dialog.locator('[data-convert-submit]')).toBeDisabled();
  await dialog.locator('#conv428Chip').selectOption('rk3576');
  await expect(dialog.locator('#conv428Precision option[value="fp16"]')).toBeEnabled();
  await expect(dialog.locator('#conv428Precision option[value="int8"]')).toBeDisabled();
  await dialog.locator('#conv428Chip').selectOption('rk3568');
  await expect(dialog.locator('#conv428Precision option[value="fp32"]')).toBeDisabled();
  await expect(dialog.locator('#conv428Precision option[value="int8"]')).toBeEnabled();

  await dialog.locator('#conv428Precision').selectOption('int8');
  await expect(dialog.locator('#conv428Calibration')).toBeVisible();
  await expect(dialog.locator('.conversion560-advanced #conv428Calibration')).toHaveCount(0);
  await expect(dialog.locator('#conv428CalibrationDataset')).toHaveValue('calibration-dataset');
  await dialog.locator('#conv428CalibrationSplit').selectOption('val');
  await dialog.locator('#conv428CalibrationCount').fill('64');
  await dialog.getByRole('button', {name: '开始转换'}).click();

  await expect.poll(() => submitted).not.toBeNull();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole('dialog', {name: '版本转换'})).toHaveCount(1);
  await expect(historyDialog.locator('[data-conversion-percent]')).toContainText('37%');
  await expect(historyDialog.locator('[data-conversion-message]')).toContainText('正在生成 RKNN 产物');
  expect(submitted).toMatchObject({
    source_id: `version::${algorithmId}::${versionId}`,
    target: 'rockchip',
    resource_id: 'rknn-agent-int8',
    params: {
      precision: 'int8',
      input_size: 640,
      chip: 'rk3568'
    },
    dataset_id: 'calibration-dataset',
    calibration_split: 'val',
    calibration_count: 64
  });
});


test('Sophon submits explicit rectangular FP16 parameters and keeps BMODEL hardware validation pending', async ({page,request}) => {
  const project=await (await request.post('/api/projects',{data:{name:`Sophon UI-${Date.now()}`,labels:[{code:'smoke'}]}})).json();
  let ready=false,submitted=null,created=false;
  await selectIsolatedTestProject(page,project.id);
  await page.route(/\/api\/v39\/deploy\/resources(?:\?.*)?$/,route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({items:[{
    id:'sophon-remote',name:'独立 TPU-MLIR',kind:'sophon',mode:'remote',status:ready?'ready':'missing',
    targets:ready?['sophon']:[],supported_chips:ready?['bm1684x','bm1688']:[],supported_precisions:ready?['fp16']:[],
    version:ready?'v1.30.2-20260831':'',message:ready?'TPU-MLIR自检通过':'TPU_MLIR_NOT_FOUND：model_deploy.py缺失'}]})}));
  await page.route(`**/api/v42/projects/${project.id}/algorithms/sophon-a/versions/v1/deployments*`,route=>route.fulfill({
    status:200,contentType:'application/json',body:JSON.stringify({algorithm:{id:'sophon-a',name:'烟火算法'},
      version:{id:'v1',version_name:'v1',model_name:'best.pt',stored_path:'/isolated/best.pt',
        conversion_defaults:{input_size:800,input_width:800,input_height:800,training_precision:'fp32'}},
      items:created?[{id:'sophon-job',target:'sophon',target_name:'算能 Sophon',resource_name:'独立 TPU-MLIR',
        status:'blocked_by_hardware',task_status:'BLOCKED_BY_HARDWARE',validation_status:'converted_unverified',
        task_id:'sophon-job',progress:100,stage:'等待目标硬件验证',message:'BMODEL已生成，尚未实机验证',
        params:{chip:'bm1688',precision:'fp16',input_width:640,input_height:384},
        outputs:[{name:'model_bm1688_fp16.bmodel',available:true,path:'/isolated/model.bmodel',size_bytes:123,download_url:'/isolated/model.bmodel'}]}]:[]})}));
  await page.route(`**/api/v39/projects/${project.id}/deploy/jobs`,async route=>{
    submitted=route.request().postDataJSON();created=true;
    await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({ok:true,job:{id:'sophon-job',task_status:'QUEUED'}})});
  });
  await page.goto('/');
  await expect.poll(()=>page.evaluate(()=>state.uiReady===true)).toBe(true);
  await page.evaluate(()=>window.openNewConvert428('sophon-a','v1'));
  const dialog=page.getByRole('dialog',{name:'新建版本转换'});
  await dialog.locator('[name="conv428Target"][value="sophon"]').check();
  await expect(dialog.locator('#conv428Warn')).toContainText('没有已检测通过');
  await expect(dialog.locator('[data-convert-submit]')).toBeDisabled();
  await expect(dialog.locator('#conv428ResourceStatus')).toContainText('model_deploy.py缺失');
  ready=true;await dialog.getByRole('button',{name:'刷新资源',exact:true}).click();
  await expect(dialog.locator('#conv428ResourceStatus')).toContainText('v1.30.2-20260831');
  await expect(dialog.locator('#conv428Chip option')).toHaveText(['请选择目标芯片',/BM1684X.*可转换/,/BM1688.*可转换/]);
  await expect(dialog.locator('#conv428Width')).toHaveValue('800');
  await expect(dialog.locator('#conv428Height')).toHaveValue('800');
  await dialog.locator('#conv428Chip').selectOption('bm1688');
  await dialog.locator('#conv428Width').fill('640');await dialog.locator('#conv428Height').fill('384');await dialog.locator('#conv428Height').blur();
  await expect(dialog.locator('[data-convert-submit]')).toBeEnabled();
  await expect(dialog.locator('#conv428Precision')).toHaveValue('fp16');
  await expect(dialog.locator('#conv428Precision option[value="int8"]')).toBeDisabled();
  await expect(dialog.locator('#conv428Calibration')).toBeHidden();
  await dialog.getByRole('button',{name:'开始转换',exact:true}).click();
  await expect.poll(()=>submitted).not.toBeNull();
  expect(submitted).toMatchObject({source_id:'version::sophon-a::v1',target:'sophon',resource_id:'sophon-remote',
    params:{chip:'bm1688',precision:'fp16',input_width:640,input_height:384,batch:1,num_core:1,dynamic:false,
      preprocessing:{owner:'caller',pixel_format:'rgb',mean:[0,0,0],letterbox:true}}});
  expect(submitted.params).not.toHaveProperty('input_size');
  expect(submitted.params.preprocessing.scale).toHaveLength(3);
  const history=page.getByRole('dialog',{name:'版本转换'});
  await expect(history).toContainText('model_bm1688_fp16.bmodel');
  await expect(history).toContainText('尚未实机验证');
});

test('Legacy Sophon log submits candidate resume and diagnostic images through existing endpoints', async ({page,request}) => {
  const project=await (await request.post('/api/projects',{data:{name:`Sophon resume-${Date.now()}`,labels:[]}})).json();
  await selectIsolatedTestProject(page,project.id);
  const id='a'.repeat(24), base=`/api/v39/projects/${project.id}/deploy/jobs`;
  const job={id,target:'sophon',status:'failed',stage:'模拟推理超时',source_name:'best.pt',
    source_id:'version::algorithm::v1',resource_id:'local-sophon',requested_params:{chip:'bm1688'},
    sophon_resume:['bmodel','onnx'],sophon_diagnostic_available:true};
  let resume,diagnostic;
  await page.route(`**${base}`,async route=>{
    if(route.request().method()==='POST'){
      resume=route.request().postDataJSON();
      return route.fulfill({json:{ok:true,job:{id:'resume-job'}}});
    }
    return route.fulfill({json:{items:[job]}});
  });
  await page.route(`**${base}/${id}/log`,route=>route.fulfill({body:'SIMULATION_TIMEOUT'}));
  await page.route(`**${base}/${id}`,route=>route.fulfill({json:job}));
  await page.route(`**${base}/${id}/numeric-validations`,route=>{
    diagnostic=route.request().postData();
    return route.fulfill({json:{ok:true,job:{id:'diagnostic-job'}}});
  });
  await page.goto('/');
  await expect.poll(()=>page.evaluate(()=>state.uiReady===true)).toBe(true);
  await page.evaluate(job=>{state.deployJobs=[job];return window.openDeployLog(job.id)},job);
  const dialog=page.getByRole('dialog',{name:/转换日志/});
  await dialog.getByRole('button',{name:'续验 BModel'}).click();
  await expect.poll(()=>resume?.params?.sophon_resume_bmodel_from).toBe(id);
  expect(resume.request_id).toMatch(/^sophon_/);
  page.once('dialog',confirm=>confirm.accept());
  const chooserPromise=page.waitForEvent('filechooser');
  await dialog.getByRole('button',{name:'提交诊断图片并验证'}).click();
  const chooser=await chooserPromise;
  await chooser.setFiles(['positive','negative','near'].map(name=>({
    name:`${name}.png`,mimeType:'image/png',buffer:Buffer.from(name),
  })));
  await expect.poll(()=>diagnostic).toContain('name="promote_sophon"');
  expect(diagnostic).toContain('filename="near.png"');
});

test('formal deployment menu persists vendor chips and selects BM1684 FP32 through the existing conversion dialog',async({page,request},testInfo)=>{
  const current=await (await request.get('/api/v39/deploy/catalog')).json();
  const data={vendors:[{id:'local-s',name:'算能',template_id:'tpu-mlir',enabled:true},{id:'local-other',name:'其他厂商',template_id:'rknn',enabled:true}],
    chips:[{id:'chip-84',vendor_id:'local-s',name:'BM1684',code:'local84',sdk_code:'bm1684',constraint_id:'tpu-mlir-1.30.2',enabled:true},
           {id:'chip-88',vendor_id:'local-s',name:'BM1688',code:'local88',sdk_code:'bm1688',constraint_id:'tpu-mlir-1.30.2',enabled:true},
           {id:'chip-84x',vendor_id:'local-s',name:'BM1684X',code:'local84x',sdk_code:'bm1684x',constraint_id:'tpu-mlir-1.30.2',enabled:true}],
    expected_revision:current.revision};
  const saved=await request.put('/api/v39/deploy/catalog',{data});
  expect(saved.ok(),await saved.text()).toBeTruthy();
  await page.unroute('**/api/v39/deploy/catalog');
  const project=await (await request.post('/api/projects',{data:{name:'动态BM1684-'+Date.now(),labels:[{code:'fire'}]}})).json();
  await selectIsolatedTestProject(page,project.id);
  await page.route(/\/api\/v39\/deploy\/resources(?:\?.*)?$/,r=>r.fulfill({json:{items:[{id:'sdk',kind:'sophon',name:'独立SDK',mode:'remote',status:'ready',targets:['sophon'],version:'v1.30.2-20260831',supported_chips:['bm1684','bm1688'],supported_precisions:['fp16','fp32']}]}}));
  await page.route('**/api/v42/projects/*/algorithms/dynamic-a/versions/v1/deployments*',r=>r.fulfill({json:{algorithm:{id:'dynamic-a',name:'动态转换'},version:{id:'v1',model_name:'best.pt',stored_path:'/isolated/best.pt',conversion_defaults:{input_size:800,input_width:800,input_height:800,training_precision:'fp32'}},items:[]}}));
  await page.route('**/api/v39/projects/*/deploy/resolve',async route=>{
    const p=route.request().postDataJSON().params,chip=data.chips.find(c=>c.id===p.local_chip_id),precision=chip?.sdk_code==='bm1684'?'fp32':'fp16';
    await route.fulfill({json:{ready:!!chip&&(!p.precision||p.precision===precision),errors:chip?[]:['请选择目标芯片'],allowed_precisions:[precision],
      template:current.templates.find(t=>t.id==='tpu-mlir'),parameter_sources:{precision:'SDK/芯片约束',input_shape:'训练成果继承'},
      chip_options:data.chips.filter(c=>c.vendor_id===p.local_vendor_id).map(c=>({...c,status_label:'可转换'})),
      params:{...p,chip:chip?.sdk_code,precision,batch:1,num_core:1,dynamic:false,input_width:p.input_width||800,input_height:p.input_height||800,
        template_id:'tpu-mlir',template_version:1,preprocessing:{owner:'caller',pixel_format:'rgb',mean:[0,0,0],scale:[1/255,1/255,1/255],letterbox:true}}}});
  });
  let submitted;
  await page.route('**/api/v39/projects/*/deploy/jobs',async route=>{submitted=route.request().postDataJSON();await route.fulfill({json:{ok:true,job:{id:'isolated'}}})});
  await page.goto('/');await expect.poll(()=>page.evaluate(()=>state.uiReady===true)).toBe(true);
  const nav=page.locator('#nav');
  await nav.getByRole('button',{name:'展开高级功能',exact:true}).click();
  await expect(nav.getByRole('button',{name:/模型转换环境/})).toBeVisible({timeout:5000});
  await nav.getByRole('button',{name:/模型转换环境/}).click();
  await expect(page.locator('#title')).toHaveText('模型转换环境');
  await expect(nav.getByRole('button',{name:/模型转换环境/})).toHaveClass(/active/);
  for(const name of ['厂商与芯片字典','检测本机工具','新增部署资源'])await expect(page.getByRole('button',{name,exact:true})).toBeVisible();
  await page.getByRole('button',{name:'厂商与芯片字典',exact:true}).click();
  const editor=page.locator('#conversion-catalog-host');
  await expect(editor.locator('[data-catalog-vendor]')).toHaveCount(2);
  await editor.locator('[data-catalog-vendor="local-s"] .catalog-name').click();
  await expect(editor.locator('[data-catalog-chip]')).toHaveCount(3);
  await expect(editor.locator('[name="sdk_code"]')).toHaveCount(0);
  for(const chip of ['BM1684','BM1684X'])await expect(editor.locator('[data-catalog-chip]').filter({has:page.locator('strong',{hasText:new RegExp('^'+chip+'$')})})).toBeVisible();
  await editor.getByRole('button',{name:'+ 新增厂商',exact:true}).click();
  let form=page.locator('[data-catalog-dialog]');
  await expect(form.locator('details')).not.toHaveAttribute('open');
  await expect(form.locator('[name="id"]')).toHaveCount(0);
  await form.locator('[name="name"]').fill('瑞芯微');
  await form.locator('[name="template_id"]').selectOption('rknn');
  await form.getByRole('button',{name:'保存厂商',exact:true}).click();
  await expect(form).toHaveCount(0);
  await expect(editor.locator('[data-catalog-vendor]')).toHaveCount(3);
  const vendorId=await editor.locator('[data-catalog-vendor].selected').getAttribute('data-catalog-vendor');
  await editor.getByRole('button',{name:'+ 新增芯片',exact:true}).click();
  await form.locator('[name="name"]').fill('RK3568');
  await expect(form.locator('[name="sdk_code"]')).toBeHidden();
  await page.screenshot({path:testInfo.outputPath('catalog-known-chip-short-form.png'),fullPage:false});
  await form.getByRole('button',{name:'保存芯片',exact:true}).click();
  await expect(form).toHaveCount(0);
  await expect(editor.locator('[data-catalog-chip]')).toHaveCount(1);
  const persisted=await (await request.get('/api/v39/deploy/catalog')).json();
  const chipId=persisted.chips.find(c=>c.vendor_id===vendorId).id;
  expect(persisted.vendors).toHaveLength(3);expect(persisted.chips).toHaveLength(4);
  expect(persisted.chips.map(c=>c.id)).toEqual(expect.arrayContaining(['chip-84','chip-88','chip-84x',chipId]));
  expect(persisted.chips.find(c=>c.id===chipId)).toMatchObject({sdk_code:'rk3568',constraint_id:'rknn-verified'});
  expect(persisted.vendors.find(v=>v.id===vendorId)).toMatchObject({name:'瑞芯微',template_id:'rknn',enabled:true});
  Object.assign(data,{vendors:persisted.vendors,chips:persisted.chips});
  await page.reload();await expect(page.locator('#title')).toHaveText('模型转换环境');
  await expect(nav.getByRole('button',{name:/模型转换环境/})).toHaveClass(/active/);
  await nav.getByRole('button',{name:/AI 辅助配置/}).click();
  await expect(page.locator('#title')).toHaveText('AI 辅助配置');
  await expect(page.getByRole('button',{name:'厂商与芯片字典',exact:true})).toHaveCount(0);
  await nav.getByRole('button',{name:/模型转换环境/}).click();
  await page.locator('#advancedPageTabs').getByRole('tab',{name:'厂商与芯片字典',exact:true}).click();
  await expect(editor.locator('[data-catalog-vendor]')).toHaveCount(3);
  await editor.locator('[data-catalog-vendor="local-s"] .catalog-name').click();
  await expect(editor.locator('[data-catalog-chip]')).toHaveCount(3);
  for(const name of ['BM1684','BM1684X'])await expect(editor.locator('[data-catalog-chip]').filter({has:page.locator('strong',{hasText:new RegExp('^'+name+'$')})})).toBeVisible();
  await editor.locator(`[data-catalog-vendor="${vendorId}"] .catalog-name`).click();
  await expect(editor.locator('[data-catalog-chip]')).toHaveCount(1);await expect(editor.locator('[data-catalog-chip]')).toContainText('RK3568');
  await page.screenshot({path:testInfo.outputPath('deployment-catalog-formal-menu.png'),fullPage:false});
  await page.evaluate(()=>window.openNewConvert428('dynamic-a','v1'));
  const dialog=page.getByRole('dialog',{name:'新建版本转换'});
  await expect(dialog.locator('[name="conv428Target"]')).toHaveCount(6);
  await dialog.locator(`[data-vendor-id="${vendorId}"]`).check();
  await expect(dialog.locator(`#conv428Chip option[value="${chipId}"]`)).toContainText('RK3568');
  await dialog.locator('#conv428Chip').selectOption(chipId);
  await expect(dialog.locator('#conv428Chip')).toHaveValue(chipId);
  await dialog.locator('[data-vendor-id="local-s"]').check();
  await expect(dialog.locator('#conv428Chip')).toHaveValue('');
  await expect(dialog.locator('[data-convert-submit]')).toBeDisabled();
  await dialog.locator('#conv428Chip').selectOption('chip-84');
  await expect(dialog.locator('#conv428Precision')).toHaveValue('fp32');
  await expect(dialog.locator('#conv428Precision option[value="fp16"]')).toBeDisabled();
  await expect(dialog.locator('#conv428Warn')).toContainText('SDK/芯片约束');
  await dialog.locator('#conv428Width').fill('640');await dialog.locator('#conv428Height').fill('384');await dialog.locator('#conv428Height').blur();
  await expect(dialog.locator('[data-convert-submit]')).toBeEnabled();
  await expect(dialog.locator('#conv428OnnxFields')).toBeHidden();
  await expect(dialog.locator('#conv428TensorRtFields')).toBeHidden();
  await page.screenshot({path:testInfo.outputPath('dynamic-bm1684-ui.png'),fullPage:false});
  await dialog.getByRole('button',{name:'开始转换',exact:true}).click();
  await expect.poll(()=>submitted).toBeTruthy();
  expect(submitted.params).toMatchObject({local_vendor_id:'local-s',local_chip_id:'chip-84',chip:'bm1684',precision:'fp32',input_width:640,input_height:384,batch:1});
});


test('catalog CRUD preserves hidden identities, references, pending chips, and concurrent edits',async({page,request},testInfo)=>{
  await page.unroute('**/api/v39/deploy/catalog');
  const project=await (await request.post('/api/projects',{data:{name:'字典管理-'+Date.now(),labels:[{code:'fire'}]}})).json();
  await selectIsolatedTestProject(page,project.id);
  await page.goto('/');await expect.poll(()=>page.evaluate(()=>state.uiReady===true)).toBe(true);
  const nav=page.locator('#nav');
  if(await nav.getByRole('button',{name:'展开高级功能',exact:true}).count())await nav.getByRole('button',{name:'展开高级功能',exact:true}).click();
  await nav.getByRole('button',{name:/模型转换环境/}).click();
  await page.locator('#advancedPageTabs').getByRole('tab',{name:'厂商与芯片字典',exact:true}).click();
  const editor=page.locator('#conversion-catalog-host'),form=page.locator('[data-catalog-dialog]');
  await expect(editor.getByRole('button',{name:'+ 新增厂商'})).toBeVisible();
  const before=await (await request.get('/api/v39/deploy/catalog')).json();
  let writes=0;page.on('request',r=>{if(r.url().endsWith('/catalog/operations')&&r.method()==='POST')writes++});
  await editor.getByRole('button',{name:'+ 新增厂商',exact:true}).click();
  await form.locator('[name="name"]').fill('待适配厂商');await form.locator('[name="template_id"]').selectOption('cambricon');
  await form.getByRole('button',{name:'保存厂商',exact:true}).click();await expect(form).toHaveCount(0);
  const vendor=editor.locator('[data-catalog-vendor]').filter({hasText:'待适配厂商'});
  await expect(vendor).toContainText('暂未适配');const vendorId=await vendor.getAttribute('data-catalog-vendor');
  await editor.getByRole('button',{name:'+ 新增芯片',exact:true}).click();
  await form.locator('[name="name"]').fill('Mystery 9000');await expect(form.locator('[name="sdk_code"]')).toHaveValue('');
  await form.getByRole('button',{name:'保存芯片',exact:true}).click();await expect(form).toHaveCount(0);
  const chip=editor.locator('[data-catalog-chip]').filter({hasText:'Mystery 9000'});await expect(chip).toContainText('待适配');
  const chipId=await chip.getAttribute('data-catalog-chip');expect(chipId).not.toBe(vendorId);expect(writes).toBe(2);
  await editor.getByRole('searchbox',{name:'搜索芯片',exact:true}).fill('Mystery');
  await editor.locator('[data-filter="chips"]').getByRole('button',{name:'查询',exact:true}).click();await expect(editor.locator('[data-catalog-chip]')).toHaveCount(1);
  await clickCatalogSecondary(chip,'停用');await expect(chip).toContainText('已停用');
  const after=await (await request.get('/api/v39/deploy/catalog')).json();
  for(const v of before.vendors)expect(after.vendors.find(x=>x.id===v.id)).toEqual(v);
  for(const c of before.chips)expect(after.chips.find(x=>x.id===c.id)).toEqual(c);
  expect(after.chips.find(x=>x.id===chipId)).toMatchObject({sdk_code:'',constraint_id:'',enabled:false});
  await clickCatalogSecondary(chip,'编辑');await expect(form.locator('details')).not.toHaveAttribute('open');
  await form.locator('summary').click();await expect(form.locator('[name="id"]')).toHaveAttribute('readonly','');for(const key of ['code','sdk_code'])await expect(form.locator(`[name="${key}"]`)).toBeEditable();
  await form.locator('[name="name"]').fill('Stale draft');
  const changed=await request.put('/api/v39/deploy/catalog',{data:{vendors:after.vendors.map(v=>v.id===vendorId?{...v,name:'另一用户已修改'}:v),chips:after.chips,expected_revision:after.revision}});expect(changed.ok()).toBeTruthy();
  await form.getByRole('button',{name:'保存芯片',exact:true}).click();await expect(form.getByRole('alert')).toContainText('revision');await expect(form.getByRole('alert')).toContainText('刷新');
  await expect(form.locator('[name="name"]')).toHaveValue('Stale draft');
  const still=await (await request.get('/api/v39/deploy/catalog')).json();expect(still.chips.find(c=>c.id===chipId).name).toBe('Mystery 9000');expect(still.vendors.find(v=>v.id===vendorId).name).toBe('另一用户已修改');
  await form.getByRole('button',{name:'取消',exact:true}).click();await editor.getByRole('button',{name:'刷新字典',exact:true}).click();
  await expect(page.locator('.v424-modal-layer')).toHaveCount(0);
  await clickCatalogSecondary(chip,'启用');await expect(chip).toContainText('已启用');
  await page.reload();await expect(editor.locator('[data-catalog-vendor]')).not.toHaveCount(0);
  const vrow=editor.locator(`[data-catalog-vendor="${vendorId}"]`);await vrow.locator('.catalog-name').click();await expect(chip).toContainText('已启用');
  await clickCatalogSecondary(vrow,'编辑');await expect(form.locator('[name="template_id"]')).toBeDisabled();await form.locator('[name="name"]').fill('显示名称已修改');await form.getByRole('button',{name:'保存厂商',exact:true}).click();await expect(vrow).toContainText('显示名称已修改');
  await clickCatalogSecondary(vrow,'删除');await expect(form).toContainText('不能物理删除');await form.getByRole('button',{name:'取消',exact:true}).click();
  await page.setViewportSize({width:1100,height:850});await page.screenshot({path:testInfo.outputPath('catalog-crud-desktop.png'),fullPage:true});
  await page.setViewportSize({width:760,height:850});await page.screenshot({path:testInfo.outputPath('catalog-crud-narrow.png'),fullPage:true});
  await clickCatalogSecondary(chip,'删除');await form.getByRole('button',{name:'确认删除',exact:true}).click();await expect(chip).toHaveCount(0);
  await clickCatalogSecondary(vrow,'删除');await form.getByRole('button',{name:'确认删除',exact:true}).click();await expect(vrow).toHaveCount(0);
  const final=await (await request.get('/api/v39/deploy/catalog')).json();expect(final.chips.find(c=>c.id===chipId)).toBeUndefined();expect(final.vendors.find(v=>v.id===vendorId)).toBeUndefined();
  for(const c of before.chips)expect(final.chips.find(x=>x.id===c.id)).toEqual(c);
});

test('catalog isolated actions and late save results preserve a newer form',async({page,request})=>{
 await page.unroute('**/api/v39/deploy/catalog');
 const project=await (await request.post('/api/projects',{data:{name:'字典异步-'+Date.now(),labels:[]}})).json();await selectIsolatedTestProject(page,project.id);
 await page.goto('/');await expect.poll(()=>page.evaluate(()=>state.uiReady===true)).toBe(true);
 const nav=page.locator('#nav');if(await nav.getByRole('button',{name:'展开高级功能',exact:true}).count())await nav.getByRole('button',{name:'展开高级功能',exact:true}).click();await nav.getByRole('button',{name:/模型转换环境/}).click();
  await page.locator('#advancedPageTabs').getByRole('tab',{name:'厂商与芯片字典',exact:true}).click();
 const host=page.locator('#conversion-catalog-host'),form=page.locator('[data-catalog-dialog]');
 let release,arrived=false,writes=0;
 const gate=new Promise(resolve=>release=resolve);
 await page.route('**/api/v39/deploy/catalog/operations',async route=>{writes++;const response=await route.fetch();arrived=true;await gate;await route.fulfill({response})});
 await host.getByRole('button',{name:'+ 新增厂商',exact:true}).click();await form.locator('[name="name"]').fill('Late vendor');await form.getByRole('button',{name:'保存厂商'}).click();
 await expect.poll(()=>arrived).toBe(true);await page.keyboard.press('Escape');await expect(form).toHaveCount(0);
 await host.getByRole('button',{name:'+ 新增厂商',exact:true}).click();await form.locator('[name="name"]').fill('New draft');release();
 await expect(host.locator('[data-slot="notice"]')).toContainText('后台保存已完成');await expect(form.locator('[name="name"]')).toHaveValue('New draft');expect(writes).toBe(1);
 await form.getByRole('button',{name:'取消',exact:true}).click();
 await expect(page.locator('body')).not.toContainText('动作未注册');await expect(page.locator('.v424-modal-layer')).toHaveCount(0);
});

test('catalog server filters pages and safely replays an unknown save outcome',async({page,request})=>{
 await page.unroute('**/api/v39/deploy/catalog');
 let current=await (await request.get('/api/v39/deploy/catalog')).json();
 for(let i=0;i<11;i++){
  const response=await request.post('/api/v39/deploy/catalog/operations',{data:{entity:'vendors',action:'create',operation_id:`paging-${i}`,expected_revision:current.revision,record:{name:`Page ${String(i).padStart(2,'0')}`,template_id:'rknn',enabled:i%2===0}}});expect(response.ok()).toBeTruthy();current=await response.json();
 }
 const project=await (await request.post('/api/projects',{data:{name:'字典分页-'+Date.now(),labels:[]}})).json();await selectIsolatedTestProject(page,project.id);
 await page.goto('/');await expect.poll(()=>page.evaluate(()=>state.uiReady===true)).toBe(true);
 const nav=page.locator('#nav');if(await nav.getByRole('button',{name:'展开高级功能',exact:true}).count())await nav.getByRole('button',{name:'展开高级功能',exact:true}).click();await nav.getByRole('button',{name:/模型转换环境/}).click();
  await page.locator('#advancedPageTabs').getByRole('tab',{name:'厂商与芯片字典',exact:true}).click();
 const host=page.locator('#conversion-catalog-host'),filter=host.locator('[data-filter="vendors"]'),form=page.locator('[data-catalog-dialog]');
 await filter.getByRole('searchbox').fill('Page');await filter.getByRole('button',{name:'查询',exact:true}).click();
 await expect(host.locator('[data-catalog-vendor]')).toHaveCount(10);await host.locator('[data-slot="vendors-pager"]').getByRole('button',{name:'下一页'}).click();await expect(host.locator('[data-catalog-vendor]')).toHaveCount(1);await expect(host.locator('[data-catalog-vendor]')).toContainText('Page 10');
 await filter.locator('[name="vendors-enabled"]').selectOption('true');await filter.locator('[name="vendors-template_id"]').selectOption('rknn');await filter.getByRole('button',{name:'查询',exact:true}).click();await expect(host.locator('[data-catalog-vendor]')).toHaveCount(6);
 const bodies=[];
 await page.route('**/api/v39/deploy/catalog/operations',async route=>{bodies.push(route.request().postDataJSON());const response=await route.fetch();if(bodies.length===1)await route.fulfill({status:503,json:{code:'UPSTREAM_ERROR',message:'response unavailable'}});else await route.fulfill({response})});
 await host.getByRole('button',{name:'+ 新增厂商',exact:true}).click();await form.locator('[name="name"]').fill('Retry once');await form.getByRole('button',{name:'保存厂商'}).click();await expect(form.getByRole('alert')).toContainText('原操作');await expect(form.locator('[name="name"]')).toBeDisabled();
 await form.getByRole('button',{name:'保存厂商'}).click();await expect(form).toHaveCount(0);expect(bodies).toHaveLength(2);expect(bodies[1]).toEqual(bodies[0]);
 const saved=await (await request.get('/api/v39/deploy/catalog')).json();expect(saved.vendors.filter(v=>v.name==='Retry once')).toHaveLength(1);
 await host.getByRole('button',{name:'+ 新增厂商',exact:true}).click();await form.locator('[name="name"]').fill('Retry once');await form.getByRole('button',{name:'保存厂商'}).click();await expect(form.getByRole('alert')).toContainText('名称已存在');await expect(form.locator('[name="name"]')).toBeEnabled();await form.getByRole('button',{name:'取消',exact:true}).click();
 await expect(page.locator('body')).not.toContainText('动作未注册');
});


test('catalog missing historical job permits ordinary editing while identity and delete stay protected',async({page,request},testInfo)=>{
  await page.unroute('**/api/v39/deploy/catalog');
  const project=await (await request.post('/api/projects',{data:{name:'历史引用编辑-'+Date.now(),labels:[]}})).json();await selectIsolatedTestProject(page,project.id);
  const catalog=await (await request.get('/api/v39/deploy/catalog')).json();
  const created=await (await request.post('/api/v39/deploy/catalog/operations',{data:{entity:'vendors',action:'create',operation_id:'missing-ref-'+Date.now(),expected_revision:catalog.revision,record:{name:'00 Missing job vendor',template_id:'rknn'}}})).json();
  const id=created.id;let reads=0;const writes=[];
  // Isolated UI projection from the separately tested real missing-file API contract.
  await page.route(`**/api/v39/deploy/catalog/records/vendors/${id}`,async route=>{
    reads++;const response=await route.fetch(),body=await response.json();
    await route.fulfill({json:{...body,references:{check_status:'UNVERIFIED',can_delete:false,reference_count:null,references:[],diagnostic:{code:'CATALOG_REFERENCE_CHECK_FAILED',message:'历史引用未核验',detail:'TASK_JOB_MISSING_CONTRACT_INCOMPLETE: /projects/p/deployment/jobs/old/job.json',solution:'请管理员核验历史任务证据'}}}});
  });
  page.on('request',r=>{if(r.url().endsWith('/catalog/operations')&&r.method()==='POST')writes.push(r.postDataJSON())});
  await page.goto('/');await expect.poll(()=>page.evaluate(()=>state.uiReady===true)).toBe(true);
  const nav=page.locator('#nav');if(await nav.getByRole('button',{name:'展开高级功能',exact:true}).count())await nav.getByRole('button',{name:'展开高级功能',exact:true}).click();await nav.getByRole('button',{name:/模型转换环境/}).click();
  await page.locator('#advancedPageTabs').getByRole('tab',{name:'厂商与芯片字典',exact:true}).click();
  const host=page.locator('#conversion-catalog-host'),row=host.locator(`[data-catalog-vendor="${id}"]`),form=page.locator('[data-catalog-dialog]');
  await clickCatalogSecondary(row,'编辑');await expect(form.locator('[name="name"]')).toBeEditable();await expect(form.locator('[name="template_id"]')).toBeDisabled();
  await expect(form).toContainText('历史引用未核验');await expect(form).toContainText('普通编辑可用');await expect(form).toContainText('删除和改挂暂不可用');
  expect((await form.boundingBox()).width).toBeLessThan(900);
  await page.screenshot({path:testInfo.outputPath('catalog-missing-job-edit.png'),fullPage:false});
  await form.locator('[name="name"]').fill('00 Renamed despite missing job');await form.getByRole('button',{name:'保存厂商',exact:true}).click();await expect(form).toHaveCount(0);await expect(row).toContainText('00 Renamed despite missing job');
  await clickCatalogSecondary(row,'停用');await expect(row).toContainText('已停用');await clickCatalogSecondary(row,'启用');await expect(row).toContainText('已启用');
  await clickCatalogSecondary(row,'删除');await expect(form).toContainText('历史引用未核验');await expect(form.getByRole('button',{name:'确认删除',exact:true})).toHaveCount(0);await form.getByRole('button',{name:'取消',exact:true}).click();
  expect(writes.map(x=>x.action)).toEqual(['update','disable','enable']);expect(reads).toBe(4);
  await nav.getByRole('button',{name:/AI 辅助配置/}).click();await nav.getByRole('button',{name:/模型转换环境/}).click();await expect(row).toContainText('00 Renamed despite missing job');
  await page.locator('#advancedPageTabs').getByRole('tab',{name:'厂商与芯片字典',exact:true}).click();
  await page.reload();await expect(row).toContainText('00 Renamed despite missing job');await expect(row).toContainText('已启用');
  const saved=await (await request.get('/api/v39/deploy/catalog')).json();expect(saved.vendors.find(v=>v.id===id)).toMatchObject({name:'00 Renamed despite missing job',template_id:'rknn',enabled:true});
});


test('Sophon FP32 user parameters survive SDK recheck and truthful execution details',async({page,request},testInfo)=>{
  const project=await (await request.post('/api/projects',{data:{name:`precision-${Date.now()}`,labels:[{code:'smoke'}]}})).json();
  await selectIsolatedTestProject(page,project.id);
  const resource={id:'precision-sdk',kind:'sophon',name:'独立 TPU-MLIR',mode:'remote',status:'ready',targets:['sophon'],
    supported_chips:['bm1684x','bm1688'],supported_precisions:['fp16','fp32'],version:'v1.30.2-20260831'};
  let submitted=null,detects=0,posts=0;
  await page.route(/\/api\/v39\/deploy\/resources(?:\?.*)?$/,r=>r.fulfill({json:{items:[resource]}}));
  await page.route('**/api/v39/deploy/resources/precision-sdk/detect/start',r=>{detects++;return r.fulfill({json:resource})});
  await page.route('**/api/v42/projects/*/algorithms/precision-a/versions/v1/deployments*',r=>r.fulfill({json:{
    algorithm:{id:'precision-a',name:'参数一致性'},version:{id:'v1',version_name:'v1',model_name:'best.pt',stored_path:'/isolated/best.pt',
      conversion_defaults:{input_size:800,input_width:800,input_height:800,training_precision:'fp16'}},
    items:submitted?[{id:'pjob',target:'sophon',resource_name:resource.name,status:'blocked_by_hardware',progress:100,
      params:submitted.params,requested_params:submitted.params,validation_status:'converted_unverified',
      execution_evidence:{source_training_precision:'fp16',compiler_precision:'F32',artifact_precision:null,onnx_export:'exported'},
      outputs:[{name:'latest.bmodel',available:true,path:'/isolated/latest.bmodel'}]}]:[]}}));
  await page.route('**/api/v39/projects/*/deploy/resolve',async r=>{
    const p=r.request().postDataJSON().params,precision=p.precision||'fp16',ready=!!p.local_chip_id;
    await r.fulfill({json:{ready,status:ready?'convertible':'pending_configuration',errors:ready?[]:['请选择芯片'],
      allowed_precisions:['fp16','fp32'],params:{...p,chip:p.local_chip_id,precision,input_width:p.input_width||800,input_height:p.input_height||800,
        preprocessing:p.preprocessing||{owner:'caller',pixel_format:'rgb',mean:[0,0,0],scale:[1/255,1/255,1/255],letterbox:true}},
      parameter_sources:{precision:p.precision?'用户自定义':'SDK/芯片默认'},template:{advanced_fields:[
        {key:'opset',label:'ONNX Opset',type:'number',default:12,locked:true},{key:'num_core',label:'核心数',type:'number',default:1,locked:true}]},
      chip_options:uiCatalog.chips.filter(c=>c.vendor_id==='v-s').map(c=>({...c,status_label:'可转换'}))}});
  });
  await page.route('**/api/v39/projects/*/deploy/jobs',r=>{posts++;submitted=r.request().postDataJSON();return r.fulfill({json:{ok:true,job:{id:'pjob'}}})});
  await page.goto('/');await expect.poll(()=>page.evaluate(()=>state.uiReady===true)).toBe(true);
  await page.evaluate(()=>window.openNewConvert428('precision-a','v1'));
  const dialog=page.getByRole('dialog',{name:'新建版本转换'});
  await dialog.locator('[name="conv428Target"][value="sophon"]').check();
  await dialog.locator('#conv428Chip').selectOption('bm1684x');
  await expect(dialog.locator('#conv428Precision')).toHaveValue('fp16');
  await dialog.getByRole('button',{name:'检测当前资源',exact:true}).click();
  await expect.poll(()=>detects).toBe(1);await expect(dialog.locator('#conv428Chip')).toHaveValue('bm1684x');
  await dialog.locator('#conv428Precision').selectOption('fp32');
  await dialog.locator('#conv428Width').fill('640');await dialog.locator('#conv428Height').fill('384');await dialog.locator('#conv428Height').blur();
  await expect(dialog.locator('#conv428Precision')).toHaveValue('fp32');
  await dialog.locator('#conv428Preprocess > summary').click();
  await dialog.locator('#conv428InputColor').selectOption('bgr');await dialog.locator('#conv428Letterbox').uncheck();
  await expect(dialog.locator('[data-convert-submit]')).toBeEnabled();
  await page.screenshot({path:testInfo.outputPath('sophon-precision-form.png')});
  await dialog.locator('[data-convert-submit]').click();await expect.poll(()=>submitted).not.toBeNull();
  expect(posts).toBe(1);expect(submitted.params).toMatchObject({precision:'fp32',chip:'bm1684x',input_width:640,input_height:384,
    source_color_order:'rgb',input_color_order:'bgr',preprocessing:{pixel_format:'bgr',letterbox:false}});
  const history=page.getByRole('dialog',{name:'版本转换'});await history.locator('.convert428-job-details > summary').click();await history.locator('.convert428-evidence > summary').click();
  await expect(history).toContainText('F32');await expect(history).toContainText('未核验');await expect(history).toContainText('未实机验证');
  await page.screenshot({path:testInfo.outputPath('sophon-precision-evidence.png')});
});


test('existing ONNX keeps its graph and hides inapplicable export controls',async({page,request})=>{
  const project=await (await request.post('/api/projects',{data:{name:`onnx-reuse-${Date.now()}`,labels:[{code:'fire'}]}})).json();
  await selectIsolatedTestProject(page,project.id);let submitted;
  await page.route(/\/api\/v39\/deploy\/resources(?:\?.*)?$/,r=>r.fulfill({json:{items:[{id:'onnx',name:'ONNX',kind:'ultralytics',status:'ready',targets:['onnx']}]}}));
  await page.route('**/api/v42/projects/*/algorithms/reuse-a/versions/v1/deployments*',r=>r.fulfill({json:{algorithm:{id:'reuse-a'},
    version:{id:'v1',version_name:'source-onnx',model_name:'model.onnx',stored_path:'/isolated/model.onnx',conversion_defaults:{source_format:'onnx',input_width:640,input_height:384}},items:[]}}));
  await page.route('**/api/v39/projects/*/deploy/jobs',r=>{submitted=r.request().postDataJSON();return r.fulfill({json:{ok:true,job:{id:'reuse'}}})});
  await page.goto('/');await expect.poll(()=>page.evaluate(()=>state.uiReady===true)).toBe(true);
  await page.evaluate(()=>window.openNewConvert428('reuse-a','v1'));
  const dialog=page.getByRole('dialog',{name:'新建版本转换'});
  for(const id of ['conv428PrecisionField','conv428OnnxFields','conv428InputField'])await expect(dialog.locator('#'+id)).toBeHidden();
  await expect(dialog.locator('#conv428InheritedHint')).toContainText('保留原图');
  await dialog.locator('[data-convert-submit]').click();await expect.poll(()=>submitted).toBeTruthy();
  for(const key of ['precision','opset','dynamic','simplify','input_size'])expect(submitted.params).not.toHaveProperty(key);
});


test('conversion formal modal survives slow resources and isolated catalog failure with retry',async({page})=>{
  let release,failed=true;
  const barrier=new Promise(resolve=>release=resolve);
  await page.route(/\/api\/v39\/deploy\/resources(?:\?.*)?$/,async route=>{await barrier;await route.fulfill({json:{items:[{id:'onnx-late',name:'ONNX late',kind:'ultralytics',mode:'local',status:'ready',targets:['onnx']}]}})});
  await page.route('**/api/v39/deploy/catalog',route=>route.fulfill(failed?{status:503,json:{message:'catalog isolated failure'}}:{json:uiCatalog}));
  await page.route('**/api/v42/projects/*/algorithms/immediate-a/versions/v1/deployments*',route=>route.fulfill({json:{algorithm:{name:'Immediate source'},version:{id:'v1',version_name:'v1',stored_path:'/isolated/best.pt',model_name:'best.pt',conversion_defaults:{input_size:640}},items:[]}}));
  await page.goto('/');await expect.poll(()=>page.evaluate(()=>state.uiReady===true)).toBe(true);
  await page.evaluate(()=>{void window.openNewConvert428('immediate-a','v1')});
  const dialog=page.getByRole('dialog',{name:'新建版本转换'});
  await expect(dialog).toBeVisible();await expect(dialog.locator('#conv428SourceLoad')).toHaveText('源版本已核验');
  await expect(dialog.locator('#conv428CatalogLoad')).toContainText('catalog isolated failure');
  await dialog.locator('#conv428Input').fill('800');await dialog.locator('#conv428Input').dispatchEvent('change');
  await expect(dialog.locator('[data-convert-submit]')).toBeDisabled();
  failed=false;await dialog.locator('#conv428CatalogLoad').getByRole('button',{name:'重试'}).click();
  await expect(dialog.locator('[data-conversion-vendors]')).toContainText('算能');
  await expect(dialog.locator('#conv428Input')).toHaveValue('800');
  release();await expect(dialog.locator('#conv428Resource')).toHaveValue('onnx-late');
  await expect(dialog.locator('#conv428Input')).toHaveValue('800');
  await expect(dialog).toBeVisible();
});


test('controlled current modal appears before held resource response using recorded baseline evidence',async({page})=>{
 const output='docs/artifacts/conversion-modal-controlled-20261028';
 const recorded=JSON.parse(readFileSync(output+'/timing.json','utf8'));
 const baseline=recorded.results.find(row=>row.mode==='baseline');expect(baseline.modal_observed_ms).toBeGreaterThanOrEqual(1100);
 let measuring=false,released=false;const counts={resources:0,source_history:0,catalog:0};
 await page.route(/\/api\/v39\/deploy\/resources(?:\?.*)?$/,async route=>{if(measuring)counts.resources++;await new Promise(resolve=>setTimeout(resolve,1200));released=true;await route.fulfill({json:{items:[{id:'timing-onnx',name:'ONNX timing',kind:'ultralytics',mode:'local',status:'ready',targets:['onnx']}]}})});
 await page.route('**/api/v39/deploy/catalog',route=>{if(measuring)counts.catalog++;return route.fulfill({json:uiCatalog})});
 await page.route('**/api/v42/projects/*/algorithms/timing-a/versions/v1/deployments*',route=>{if(measuring)counts.source_history++;return route.fulfill({json:{algorithm:{name:'Controlled timing'},version:{id:'v1',version_name:'v1',stored_path:'/isolated/best.pt',model_name:'best.pt',conversion_defaults:{input_size:640}},items:[]}})});
 await page.goto('/');await expect.poll(()=>page.evaluate(()=>state.uiReady===true)).toBe(true);await page.evaluate(()=>{for(const key of Object.keys(localStorage))if(key.includes('verdeploy'))localStorage.removeItem(key)});
 measuring=true;const start=await page.evaluate(()=>{const now=performance.now();void window.openNewConvert428('timing-a','v1');return now});
 await expect(page.getByRole('dialog',{name:'新建版本转换'})).toBeVisible();const appeared=await page.evaluate(()=>performance.now());
 expect(released,'formal form must appear before the held resource response').toBe(false);await expect(page.locator('#conv428Resource')).toHaveValue('timing-onnx');
 expect(counts).toEqual({resources:1,source_history:1,catalog:1});
 writeFileSync(output+'/current-timing-check.json',JSON.stringify({environment:'isolated real Chrome protocol fixtures; NOT production',baseline_evidence:'timing.json from prior measured run; baseline NOT rerun by this test',recorded_baseline_sha:recorded.baseline_sha,recorded_baseline_modal_ms:baseline.modal_observed_ms,current_modal_observed_ms:Math.round(appeared-start),controlled_resource_delay_ms:1200,request_counts:counts},null,2));
});


test('CSC direct target saves acknowledged external contract without claiming device application',async({page})=>{
 await page.setViewportSize({width:1920,height:1440});
 let submitted;
 const capabilities={target:'onnx',capability:'contract_only',presets:['bt601_limited','bt601_full','bt709_limited','bt709_full'],input_formats:['NV12','I420','YUV444'],modes:['none','device_default'],embedded_supported:false,execution_location:'external_preprocessing',board_verification:'NOT VERIFIED'};
 await page.route('**/api/v39/deploy/catalog',route=>route.fulfill({json:{...uiCatalog,csc_capabilities_by_target:{onnx:capabilities}}}));
 await page.route(/\/api\/v39\/deploy\/resources(?:\?.*)?$/,route=>route.fulfill({json:{items:[{id:'csc-onnx',name:'ONNX CSC contract',kind:'ultralytics',mode:'local',status:'ready',targets:['onnx']}]}}));
 await page.route('**/api/v42/projects/*/algorithms/csc-a/versions/v1/deployments*',route=>route.fulfill({json:{algorithm:{name:'CSC external'},version:{id:'v1',version_name:'v1',model_name:'best.pt',stored_path:'/isolated/best.pt',conversion_defaults:{input_size:640}},items:[]}}));
 await page.route('**/api/v39/projects/*/deploy/jobs',route=>{submitted=route.request().postDataJSON();return route.fulfill({json:{ok:true,job:{id:'csc-job'}}})});
 await page.goto('/');await expect.poll(()=>page.evaluate(()=>state.uiReady===true)).toBe(true);await page.evaluate(()=>window.openNewConvert428('csc-a','v1'));
 const dialog=page.getByRole('dialog',{name:'新建版本转换'});await dialog.locator('#conv428CscPreset').selectOption('bt709_full');
 await expect(dialog.locator('#conv428CscExternal')).toBeVisible();await expect(dialog.locator('#conv428CscStatus')).toContainText('未应用到设备');
 await dialog.locator('#conv428CscFormat').selectOption('NV12');await dialog.locator('#conv428CscAck').check();
 await expect(dialog.locator('[data-convert-submit]')).toBeEnabled();await page.screenshot({path:'docs/artifacts/conversion-modal-controlled-20261028/current-csc-create-1920.png'});
 await page.setViewportSize({width:1366,height:768});await dialog.locator('.modal-body').hover();await page.mouse.wheel(0,2200);
 await expect(dialog.locator('[data-convert-submit]')).toBeInViewport();await expect(dialog.locator('[data-convert-submit]')).toBeEnabled();
 expect(await dialog.evaluate(node=>node.scrollWidth<=node.clientWidth&&node.querySelector('.modal-body').scrollWidth<=node.querySelector('.modal-body').clientWidth)).toBe(true);
 await page.screenshot({path:'docs/artifacts/conversion-modal-controlled-20261028/current-csc-create-1366.png'});await dialog.locator('[data-convert-submit]').click();
 await expect.poll(()=>submitted).toBeTruthy();expect(submitted.params.csc).toEqual({preset:'bt709_full',require_embedded:false,input_format:'NV12',deployment_contract_acknowledged:true});
});


test('version history requests bounded server pages and complete filters with truthful totals',async({page})=>{
 await page.setViewportSize({width:1920,height:1440});
 const queries=[];
 await page.route('**/api/v42/projects/*/algorithms/paged-a/versions/v1/deployments*',route=>{
  const q=Object.fromEntries(new URL(route.request().url()).searchParams);queries.push(q);const current=Number(q.page||1),filtered=q.target==='sophon';
  return route.fulfill({json:{algorithm:{name:'Paged history'},version:{id:'v1',version_name:'v1',stored_path:'/isolated/best.pt',model_name:'best.pt'},page:current,page_size:20,total:filtered?2:41,total_pages:filtered?1:3,complete:false,unreadable_count:1,items:[{id:'page-'+current,target:'sophon',target_name:'算能',status:'done',progress:100,created_at:'2026-10-28',source_identity:{sha256:'a'.repeat(64)},execution_evidence:{sdk_version:'isolated-sdk'},params:{chip:'bm1688',precision:'fp16'},outputs:[]}]}})
 });
 await page.goto('/');await expect.poll(()=>page.evaluate(()=>state.uiReady===true)).toBe(true);await page.evaluate(()=>window.openVersionConvert428('paged-a','v1'));
 const dialog=page.getByRole('dialog',{name:'版本转换'});
 await expect(dialog.locator('.convert428-summary')).toContainText('41');expect(queries[0].page_size).toBe('20');
 await expect(dialog.locator('[data-history-notice]')).toContainText('无法读取 1 条');await expect(dialog).toContainText('历史未记录');
 await dialog.getByRole('button',{name:'下一页',exact:true}).click();await expect(dialog.locator('.convert428-history-pager')).toContainText('第 2 / 3 页');expect(queries.at(-1).page).toBe('2');
 await dialog.locator('[name="target"]').selectOption('sophon');await dialog.locator('[name="chip"]').fill('bm1688');await dialog.locator('[name="precision"]').selectOption('fp16');await dialog.locator('[name="csc"]').selectOption('legacy_unknown');
 await expect.poll(()=>queries.at(-1)?.csc).toBe('legacy_unknown');expect(queries.at(-1)).toMatchObject({page:'1',page_size:'20',target:'sophon',chip:'bm1688',precision:'fp16',csc:'legacy_unknown'});
 await expect(dialog.locator('.convert428-history-pager')).toContainText('共 2 条');
 await dialog.locator('.convert428-job-details > summary').click();await dialog.getByRole('button',{name:'刷新',exact:true}).click();await expect(dialog.locator('.convert428-job-details')).toHaveJSProperty('open',true);await dialog.locator('.convert428-evidence > summary').click();await expect(dialog.locator('.convert428-evidence')).toContainText('isolated-sdk');await expect(dialog.locator('.convert428-evidence')).toContainText('a'.repeat(64));await page.screenshot({path:'docs/artifacts/conversion-modal-controlled-20261028/current-history-details-1920.png'});
});
