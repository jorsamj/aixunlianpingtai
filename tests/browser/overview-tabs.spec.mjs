import {test, expect} from '@playwright/test';
import {execFileSync} from 'node:child_process';

test('real overview retains project-scoped GT metrics through a refresh failure',async({page,request},info)=>{
  const create=async name=>{
    const response=await request.post('/api/projects',{data:{name,labels:[{code:'person',display_name:'人员'}]}});
    expect(response.ok()).toBe(true);
    return (await response.json()).id;
  };
  const project=await create('总览隔离指标'),other=await create('总览对照项目');
  const queryOf=value=>new URLSearchParams(value.slice(value.indexOf('?')+1));
  const issueRequests=[];
  page.on('request',request=>{
    const url=new URL(request.url());
    if(url.pathname===`/api/v61/projects/${project}/materials`)issueRequests.push(url);
  });
  const add=async (target,index)=>{
    const buffer=execFileSync('python',['-c',
      "from PIL import Image,ImageDraw; import sys; im=Image.new('RGB',(120,90),'#d8e4ed'); ImageDraw.Draw(im).rectangle((10+int(sys.argv[1])*4,12,72,68),fill='#3f6580'); im.save(sys.stdout.buffer,'PNG')",String(index)]);
    const response=await request.post(`/api/projects/${target}/images`,{multipart:{dataset_id:'default',files:{
      name:`overview-${index}.png`,mimeType:'image/png',buffer,
    }}});
    expect(response.ok()).toBe(true);
    return (await response.json()).uploaded[0];
  };
  const annotated=await add(project,1);
  const pendingMaterial=await add(project,2);
  await add(other,3);
  const gt=await request.post(`/api/projects/${project}/annotations/${annotated.id}`,{data:{
    boxes:[{class_id:0,label:'person',x1:14,y1:12,x2:72,y2:68}],annotation_state:'annotated',
    expected_version:annotated.annotation_version,source_content_sha256:annotated.content_sha256,
  }});
  expect(gt.ok(),await gt.text()).toBe(true);
  const algorithm=await request.post(`/api/v12/projects/${project}/algorithms`,{data:{
    name:'总览指标归属核验',algorithm_type:'yolo_ultralytics',
  }});
  expect(algorithm.ok(),await algorithm.text()).toBe(true);
  await page.setViewportSize({width:1280,height:720});
  await page.goto(`/app/#/projects/${project}/overview`);
  const metrics=page.locator('dl[aria-label="项目生产指标"]');
  const amount=label=>metrics.locator('div').filter({has:page.getByText(label,{exact:true})}).locator('dd');
  await expect(amount('素材')).toHaveText('2');
  await expect(amount('已标注')).toHaveText('1');
  await expect(amount('标注框')).toHaveText('1');
  await expect(amount('标注率')).toHaveText('50.0%');
  await expect(amount('算法总数')).toHaveText('1');
  await expect(metrics.locator('dt')).toHaveText(['标注率','已标注','素材','标注框','算法总数','数据集']);
  const primaryMetric=metrics.locator('div').filter({has:page.getByText('标注率',{exact:true})});
  const secondaryMetric=metrics.locator('div').filter({has:page.getByText('算法总数',{exact:true})});
  await expect(primaryMetric).toHaveClass(/is-primary/);
  await expect(primaryMetric.locator('dd')).toHaveCSS('font-size','28px');
  await expect(secondaryMetric).toHaveClass(/is-secondary/);
  await expect(secondaryMetric.locator('dd')).toHaveCSS('font-size','20px');
  const noFailures=page.getByRole('region',{name:'待处理失败任务',exact:true});
  await expect(noFailures).toContainText('当前读取范围内没有待处理失败任务。');
  await expect(noFailures).not.toHaveClass(/has-failures/);
  let fail=true;
  await page.route('**/api/v53/bootstrap/snapshot**',route=>{
    if(!fail||new URL(route.request().url()).searchParams.get('core')!=='true')return route.continue();
    fail=false;
    return route.abort('failed');
  });
  const overview=page.getByRole('region',{name:'算法生产总览',exact:true});
  const refresh=overview.getByRole('button',{name:'刷新概况',exact:true});
  await refresh.click();
  await expect(overview.getByRole('alert')).toBeVisible();
  await expect(overview.getByRole('status')).toContainText('以下为最近一次成功读取的指标；当前刷新失败，不代表最新值。');
  await expect(amount('标注率')).toHaveText('50.0%');
  const secondPending=await add(project,4);
  await refresh.click();
  await expect(overview.getByRole('alert')).toHaveCount(0);
  await expect(overview.getByRole('status')).toHaveCount(0);
  await expect(amount('素材')).toHaveText('3');
  await expect(amount('标注率')).toHaveText('33.3%');
  await page.screenshot({path:info.outputPath('overview-formal-material-denominator.png'),animations:'disabled'});
  await overview.getByRole('link',{name:'算法库',exact:true}).click();
  await expect(page.getByText('总览指标归属核验',{exact:true})).toBeVisible();
  // G02.1 real-backend quality centre: the coverage denominator is the same
  // project-scoped 3/1 truth. The material tab defaults to 质量问题, so choose
  // 全部 to inspect the real drill-down set; only this project's files appear and
  // the detail link keeps the real material identity.
  await page.goto(`/app/#/projects/${project}/quality`);
  const coverage=page.getByRole('progressbar',{name:'素材标注覆盖率'});
  await expect(coverage).toHaveAttribute('aria-valuenow','33');
  const measures=page.locator('dl.measures');
  await expect(measures.locator('div').filter({has:page.getByText('素材',{exact:true})}).locator('dd')).toHaveText('3');
  await expect(measures.locator('div').filter({has:page.getByText('已标注',{exact:true})}).locator('dd')).toHaveText('1');
  await page.getByRole('button',{name:'查看质量问题',exact:true}).click();
  await expect(page.getByRole('tab',{name:'素材与标注',exact:true})).toHaveAttribute('aria-selected','true');
  const filterSelect=page.locator('.quality-centre .tools .el-select').first();
  await expect(filterSelect).toContainText('质量问题');
  await expect.poll(()=>queryOf(page.url()).get('quality_status')).toBe('issue');
  await expect.poll(()=>issueRequests.some(url=>url.searchParams.get('quality_status')==='issue')).toBe(true);
  await page.reload();
  await expect(page.getByRole('tab',{name:'素材与标注',exact:true})).toHaveAttribute('aria-selected','true');
  await expect(filterSelect).toContainText('质量问题');
  expect(issueRequests.at(-1).searchParams.get('quality_status')).toBe('issue');
  await filterSelect.click();
  await page.getByRole('option',{name:'全部',exact:true}).click();
  const materialRow=page.getByRole('row').filter({hasText:'overview-1.png'});
  await expect(materialRow).toBeVisible({timeout:30000});
  await expect(materialRow).toContainText('已标注');
  await expect(materialRow).toContainText('未提供');
  await expect(page.getByRole('row').filter({hasText:'overview-2.png'})).toContainText('未标注');
  await expect(page.getByRole('row').filter({hasText:'overview-3.png'})).toHaveCount(0);
  await expect(materialRow.getByRole('link',{name:'素材详情',exact:true})).toHaveAttribute('href',/detail=/);
  await page.screenshot({path:info.outputPath('quality-centre-real-coverage-drilldown.png'),animations:'disabled'});
  await page.route(`**/api/v62/projects/${project}/tasks?**`,route=>route.fulfill({json:{
    ok:true,project_id:project,items:[{task_id:'quality-failed-task',project_id:project,kind:'TRAINING',status:'FAILED',algorithm_id:'quality-algorithm',version_id:'quality-version'}],
    next_cursor:null,filter_options:{status:['FAILED']},
  }}));
  await page.getByRole('tab',{name:'训练与评测',exact:true}).click();
  await expect(page.getByRole('link',{name:'查看恢复资格',exact:true})).toHaveAttribute('href',/\/training\/tasks\?.*task=quality-failed-task/);
  await page.screenshot({path:info.outputPath('quality-centre-task-recovery-1280x720.png'),animations:'disabled'});
  await page.getByRole('link',{name:'高级评测',exact:true}).click();
  await expect(page.locator('[data-advanced-evaluation]').getByRole('heading',{name:'模型深度评测',exact:true})).toBeVisible();
  await expect(page.getByRole('link',{name:'返回质量中心',exact:true})).toBeVisible();
  await page.screenshot({path:info.outputPath('quality-centre-legacy-advanced-evaluation-1280x720.png'),animations:'disabled'});
  await page.getByRole('link',{name:'返回质量中心',exact:true}).click();
  await expect(page).toHaveURL(new RegExp(`/app/#/projects/${project}/quality(?:$|[?])`));
  await expect(page.getByRole('heading',{name:'标注与训练质量',exact:true})).toBeVisible();
  await page.getByRole('link',{name:'场景实测任务',exact:true}).click();
  await expect(page).toHaveURL(new RegExp(`/projects/${project}/scenario-validation(?:$|[?])`));
  await expect(page.getByRole('button',{name:'新建场景检测',exact:true})).toBeVisible();
  await page.goBack();
  await expect(page.getByRole('heading',{name:'标注与训练质量',exact:true})).toBeVisible();
  await page.getByRole('link',{name:'母模型评测',exact:true}).click();
  await expect(page).toHaveURL(new RegExp(`/projects/${project}/quality/mother-model-evaluations(?:$|[?])`));
  await expect(page.getByRole('heading',{name:'评测历史',exact:true})).toBeVisible();
  await page.goBack();
  await expect(page.getByRole('heading',{name:'标注与训练质量',exact:true})).toBeVisible();
  await page.getByRole('link',{name:'标签审计',exact:true}).click();
  await expect(page).toHaveURL(new RegExp(`/projects/${project}/labels(?:$|[?])`));
  await expect(page.getByRole('region',{name:'标签管理',exact:true})).toBeVisible();
  await page.goBack();
  await expect(page.getByRole('heading',{name:'标注与训练质量',exact:true})).toBeVisible();
  await page.getByRole('link',{name:'清洗与治理',exact:true}).click();
  await expect(page).toHaveURL(new RegExp(`/projects/${project}/ai/cleaning(?:$|[?])`));
  await expect(page.getByRole('region',{name:'素材清洗任务',exact:true})).toBeVisible();
  await page.goBack();
  await expect(page.getByRole('heading',{name:'标注与训练质量',exact:true})).toBeVisible();
  await page.getByRole('tab',{name:'质量概览',exact:true}).click();
  await page.getByRole('button',{name:'查看待处理',exact:true}).click();
  await expect(page.getByRole('tab',{name:'素材与标注',exact:true})).toHaveAttribute('aria-selected','true');
  const pendingFilter=page.locator('.quality-centre .tools .el-select').first();
  await expect(pendingFilter).toContainText('待处理');
  await expect.poll(()=>queryOf(page.url()).get('quality_status')).toBe('pending_decision');
  await expect.poll(()=>issueRequests.some(url=>url.searchParams.get('quality_status')==='pending_decision')).toBe(true);
  const pendingRow=page.getByRole('row').filter({hasText:'overview-2.png'});
  await expect(pendingRow).toBeVisible();
  await expect(page.getByRole('row').filter({hasText:'overview-4.png'})).toBeVisible();
  await expect(page.getByRole('row').filter({hasText:'overview-1.png'})).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole('tab',{name:'素材与标注',exact:true})).toHaveAttribute('aria-selected','true');
  await expect(pendingFilter).toContainText('待处理');
  await expect(page.getByRole('row').filter({hasText:'overview-2.png'})).toBeVisible();
  await expect(page.getByRole('row').filter({hasText:'overview-4.png'})).toBeVisible();
  await expect(page.getByRole('row').filter({hasText:'overview-1.png'})).toHaveCount(0);
  expect(issueRequests.at(-1).searchParams.get('quality_status')).toBe('pending_decision');
  await page.screenshot({path:info.outputPath('quality-centre-pending-after-reload.png'),animations:'disabled'});
  await page.getByRole('row').filter({hasText:'overview-2.png'}).getByRole('link',{name:'素材详情',exact:true}).click();
  await expect(page).toHaveURL(new RegExp(`/projects/${project}/materials\\?.*detail=${pendingMaterial.id}`));
  await expect(page.locator('.detail-overview')).toBeVisible({timeout:30000});
  const detailReturn=queryOf(page.url()).get('back')||'';
  expect(queryOf(detailReturn).get('quality_status')).toBe('pending_decision');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog',{name:'overview-2.png',exact:true})).toBeHidden();
  await page.locator('.app-header .workspace-back-button').click();
  await expect(page).toHaveURL(new RegExp(`/projects/${project}/quality\\?.*tab=issues`));
  await expect(page.getByRole('tab',{name:'素材与标注',exact:true})).toHaveAttribute('aria-selected','true');
  await expect(pendingFilter).toContainText('待处理');
  await expect(page.getByRole('row').filter({hasText:'overview-2.png'})).toBeVisible();
  await expect(page.getByRole('row').filter({hasText:'overview-1.png'})).toHaveCount(0);
  await page.getByRole('row').filter({hasText:'overview-2.png'}).getByRole('link',{name:'标注',exact:true}).click();
  await expect(page).toHaveURL(new RegExp(`/projects/${project}/materials/annotate\\?.*image=${pendingMaterial.id}`));
  await expect(page.getByRole('region',{name:'正式人工标注编辑',exact:true})).toBeVisible({timeout:30000});
  const annotateReturn=queryOf(page.url()).get('back')||'';
  expect(queryOf(annotateReturn).get('quality_status')).toBe('pending_decision');
  await page.locator('.app-header .workspace-back-button').click();
  await expect(page).toHaveURL(new RegExp(`/projects/${project}/quality\\?.*tab=issues`));
  await expect(page.getByRole('tab',{name:'素材与标注',exact:true})).toHaveAttribute('aria-selected','true');
  await expect(pendingFilter).toContainText('待处理');
  await expect(page.getByRole('row').filter({hasText:'overview-2.png'})).toBeVisible();
  await expect(page.getByRole('row').filter({hasText:'overview-4.png'})).toBeVisible();
  await expect(page.getByRole('row').filter({hasText:'overview-1.png'})).toHaveCount(0);
  await page.screenshot({path:info.outputPath('quality-centre-pending-returned-from-annotation.png'),animations:'disabled'});
});

test('three overview tabs preserve production owner, render scoped facts and fail closed on telemetry', async ({page}) => {
  const pageErrors=[];
  page.on('pageerror',error=>pageErrors.push(error.message));
  await page.setViewportSize({width:1366,height:768});
  const algorithms=[
    {id:'overview-smoke',name:'消防烟雾',algorithm_type:'yolo_ultralytics',industry:'消防',versions:[{id:'v1'}]},
    {id:'overview-guard',name:'人员闯入',algorithm_type:'yolo_ultralytics',industry:'安防',versions:[]},
  ];
  const nodes=[
    {node_id:'center-1',display_name:'中央 GPU 节点',placement:'center',status:'ONLINE',online:true,
      resources:{cpu:{usage_percent:87},memory:{usage_percent:35,total_bytes:100,used_bytes:35},
        disk:{usage_percent:20,total_bytes:100,used_bytes:20},
        gpu:{gpus:[{index:0,uuid:'gpu-1',name:'NVIDIA A800',utilization_percent:8,
          memory_total_bytes:1000,memory_used_bytes:100}]}}},
    {node_id:'edge-1',display_name:'边缘离线节点',placement:'edge',status:'OFFLINE',online:false,
      resources:{cpu:{usage_percent:100},gpu:{gpus:[{uuid:'stale'}]}}},
  ];
  let failNodes=false;
  let algorithmGets=0;
  await page.route(/\/api\/v12\/projects\/[^/]+\/algorithms(?:\?.*)?$/,async route=>{
    algorithmGets++;
    await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({ok:true,items:algorithms})});
  });
  await page.route(/\/api\/v42\/projects\/[^/]+\/quality-overview(?:\?.*)?$/,async route=>{
    await route.fulfill({status:200,contentType:'application/json',
      body:JSON.stringify({ok:true,algorithms:[{id:'overview-smoke',metrics:{precision:0.9,recall:0.8,map50:0.88}}],datasets:[]})});
  });
  await page.route(/\/api\/v63\/service-nodes(?:\?.*)?$/,async route=>{
    await route.fulfill({status:failNodes?503:200,contentType:'application/json',
      body:JSON.stringify(failNodes?{detail:'temporarily unavailable'}:{items:nodes,supported_capabilities:[]})});
  });
  await page.route(/\/api\/v62\/gpu-runtime(?:\?.*)?$/,async route=>{
    await route.fulfill({status:200,contentType:'application/json',
      body:JSON.stringify({gpus:[{node_id:'center-1',gpu_uuid:'gpu-1',metrics_fresh:true,
        telemetry_available:true,free_bytes:900}],telemetry:{fresh_gpu_count:1}})});
  });
  await page.route(/\/api\/v63\/service-nodes\/controller-snapshot$/,async route=>{
    await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({name:'控制端（本机）',sampled_at:new Date().toISOString(),resources:{cpu:{usage_percent:12},memory:{usage_percent:22},disk:{usage_percent:33},gpu:{gpus:[]}}})});
  });
  await page.route(/\/api\/v61\/storage-sources(?:\?.*)?$/,async route=>{
    await route.fulfill({status:200,contentType:'application/json',
      body:JSON.stringify({items:[{type:'local'},{type:'oss'}]})});
  });

  await page.goto('/');
  await expect.poll(()=>page.evaluate(()=>Boolean(state.uiReady)),{timeout:20000}).toBe(true);
  await page.evaluate(()=>window.setPage('总览'));
  const tabs=page.locator('[data-overview-tabs]');
  await expect(tabs.getByRole('tab')).toHaveCount(2);
  await expect(tabs.getByRole('tab',{name:'算法一张图'})).toHaveAttribute('aria-selected','true');
  await expect(page.locator('#view')).toContainText('算法生产总览');
  await expect(page.getByRole('button',{name:'消防烟雾'}).first()).toBeVisible();
  await expect(page.locator('.ov348-stat').filter({hasText:'算法总数'})).toContainText('2');
  await expect(page.locator('.ov348-stat').filter({hasText:'有版本算法'})).toContainText('1');
  await expect(page.locator('.ov348-accuracy').first()).toContainText('88.0%');
  await expect(page.locator('#view')).toContainText('尚未接入生产推理调用次数');
  expect(algorithmGets).toBeGreaterThan(0);

  // Three consecutive clicks on the algorithm tab show complete UI-only fixtures.
  for(let i=0;i<3;i++)await tabs.getByRole('tab',{name:'算法一张图'}).click();
  await expect(page.locator('[data-overview-demo="true"]')).toBeVisible();
  await expect(page.locator('#view')).not.toContainText('演示数据模式');
  await expect(page.locator('#view')).not.toContainText('模拟');
  await expect(page.locator('.ov352-source')).toHaveCount(0);
  await expect(page.locator('[data-overview-demo-exit]')).toHaveCount(0);
  await expect(page.locator('.ov348-footnote')).toContainText('界面样例数据');
  await expect(page.locator('.ov352-dashboard')).toBeVisible();
  await expect(page.locator('#view')).not.toContainText('不参与真实统计或任务调度');
  await expect(page.locator('[data-overview-demo-exit]')).toHaveCount(0);
  await expect(page.locator('.ov348-stat').filter({hasText:'算法总数'})).toContainText('8');
  await expect(page.locator('.ov348-stat').filter({hasText:'策略准确率'})).toContainText('94.6%');
  await expect(page.locator('.ov348-panel').filter({hasText:'高频使用算法排行'})).toContainText('12,840 次');
  await expect(page.locator('.ov348-panel').filter({hasText:'各单位算法运行状况'})).toContainText('生产车间');
  await expect(page.locator('#view')).not.toContainText('算法生产总览');
  await page.reload();
  await expect.poll(()=>page.evaluate(()=>Boolean(state.uiReady)),{timeout:20000}).toBe(true);
  await page.evaluate(()=>window.setPage('总览'));
  await expect(page.locator('[data-overview-demo]')).toHaveCount(0);
  await expect(page.locator('#view')).toContainText('算法生产总览');
  await expect(page.locator('.ov348-stat').filter({hasText:'算法总数'})).toContainText('2');
  await expect(page.locator('.ov348-stat').filter({hasText:'策略准确率'})).toContainText('—');

  await tabs.getByRole('tab',{name:'算力一张图'}).click();
  await expect(page.locator('#view')).toContainText('控制端 · 本机资源');
  await expect(page.locator('.ov348-gpu')).toContainText('NVIDIA A800');
  await expect(page.locator('.ov348-stat').filter({hasText:'候选空闲 GPU'})).toContainText('—');
  await expect(page.locator('.ov348-node')).toHaveCount(2);
  await expect(page.locator('.ov348-node').last()).toContainText('非在线节点');
  await expect(page.locator('.ov348-panel').filter({hasText:'资源风险节点占比'})).toContainText('2 / 2');
  await page.locator('[data-overview-placement="edge"]').click();
  await expect(page.locator('.ov348-node')).toHaveCount(1);
  await expect(page.locator('.ov348-node')).toContainText('边缘离线节点');
  await page.locator('[data-overview-placement="all"]').click();
  await expect(page.locator('.ov348-node')).toHaveCount(2);

  await page.setViewportSize({width:1920,height:1080});
  await expect(tabs.getByRole('tab',{name:'算力一张图'})).toBeVisible();
  await page.setViewportSize({width:1366,height:768});
  await expect(tabs.getByRole('tab',{name:'算力一张图'})).toBeVisible();

  // Triple-click is a UI-only presentation mode; real telemetry is restored when exiting.
  await tabs.getByRole('tab',{name:'算力一张图'}).click();
  await tabs.getByRole('tab',{name:'算力一张图'}).click();
  await tabs.getByRole('tab',{name:'算力一张图'}).click();
  await expect(page.locator('[data-overview-demo="true"]')).toBeVisible();
  await expect(page.locator('#view')).not.toContainText('演示数据模式');
  await expect(page.locator('#view')).not.toContainText('模拟');
  await expect(page.locator('.ov352-source')).toHaveCount(0);
  await expect(page.locator('[data-overview-demo-exit]')).toHaveCount(0);
  await expect(page.locator('.ov348-footnote')).toContainText('界面样例数据');
  await expect(page.locator('.ov352-dashboard')).toBeVisible();
  await expect(page.locator('#view')).not.toContainText('不参与真实统计或任务调度');
  await expect(page.locator('[data-overview-demo-exit]')).toHaveCount(0);
  await expect(page.locator('.ov348-node')).toHaveCount(3);
  await expect(page.locator('#view')).toContainText('GPU 训练服务器 A');
  await expect(page.locator('.ov352-compute-intro')).toBeVisible();
  await expect(page.locator('.ov352-device-grid .ov348-panel')).toHaveCount(2);
  await expect(page.locator('#view')).toContainText('820.5 GB');
  await expect(page.locator('#view')).not.toContainText('中央 GPU 节点');
  await page.reload();
  await expect.poll(()=>page.evaluate(()=>Boolean(state.uiReady)),{timeout:20000}).toBe(true);
  await page.evaluate(()=>window.setPage('总览'));
  // Reload resets the in-memory active tab to algorithm, not the last compute tab.
  // Check the live default first, then explicitly return to compute telemetry.
  await expect(page.locator('[data-overview-demo]')).toHaveCount(0);
  await expect(tabs.getByRole('tab',{name:'算法一张图'})).toHaveAttribute('aria-selected','true');
  await tabs.getByRole('tab',{name:'算力一张图'}).click();
  await expect(tabs.getByRole('tab',{name:'算力一张图'})).toHaveAttribute('aria-selected','true');
  await expect(page.locator('.ov348-node')).toHaveCount(2);
  failNodes=true;
  await page.locator('[data-overview-refresh]').click();
  await expect(page.locator('.ov348-error')).toContainText('nodes: HTTP 503');
  await expect(page.locator('.ov348-node')).toHaveCount(0);
  await tabs.getByRole('tab',{name:'算法一张图'}).click();
  await expect(tabs.getByRole('tab',{name:'算法一张图'})).toHaveAttribute('aria-selected','true');
  await expect(page.locator('#view')).toContainText('算法生产总览');
  expect(pageErrors).toEqual([]);
});
