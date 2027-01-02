import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

test('conversion history dialog keeps filter actions together and multiple long record states readable',async({page})=>{
 await page.route('**/app/**',route=>{
  const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
 });
 const algorithm={id:'a',name:'超长算法名称用于验证转换历史弹窗的长名称展示与布局稳定性',algorithm_type:'yolo_ultralytics',source_type:'local',trainable:true,version_count:1,current_version_id:'v',current_version:{id:'v',version_name:'版本 V1'},editable:true};
 const version={id:'v',algorithm_id:'a',version_name:'超长版本名称 V1.2027.01.02 试验发布候选',training_status:'SUCCEEDED',framework:'ultralytics',has_model:true};
 const base={task_id:'task',task_status:'SUCCEEDED',durable_status:'SUCCEEDED',conversion_status:'completed',validation_status:'passed',numeric_status:'matched',publication_status:'recorded',
  runtime_verified:false,hardware_verified:false,source_name:algorithm.name,resource_name:'超长资源名称转换节点与执行环境',worker_id:'worker-1',
  created_at:'2026-11-24T08:00:00',started_at:'2026-11-24T08:01:00',finished_at:'2026-11-24T08:05:00',
  source_identity:{source_id:'source-1',sha256:'a'.repeat(64),algorithm_id:'a',version_id:'v'},params:{chip:'rk3588-long-chip-name',precision:'fp16'},requested_params:{},
  execution_evidence:{node_id:'node-1'},outputs:[],outputs_truncated:false};
 const records=[
  {...base,id:'job-run',target:'rknn',target_name:'RKNN 长时间运行转换',status:'running',stage:'converting',progress:46,finished_at:null},
  {...base,id:'job-wait',target:'sophon',target_name:'算能 BM1688 等待资源转换',status:'queued',stage:'waiting_resource',progress:0,finished_at:null},
  {...base,id:'job-ok',target:'rknn',target_name:'RKNN 已完成转换',status:'done',stage:'finished',progress:100},
  {...base,id:'job-fail',target:'cambricon',target_name:'寒武纪 MLU370 转换失败记录',status:'failed',stage:'failed',progress:62,error:'转换失败：'+'长错误信息没有换行并且包含很长的技术诊断路径 C:/very/long/path/to/conversion/workspace/model.onnx '.repeat(3)},
  {...base,id:'job-risk',target:'sophon',target_name:'算能输出归属待确认',status:'candidate_ready',stage:'finished',progress:100,
   sophon_risk_continuation:{available:true,confirmation:{},send:{status:'sent'},download:{status:'available',url:'/api/v39/projects/p/deploy/jobs/job-risk/download'},risk:{differences:[]}}},
  {...base,id:'job-warn',target:'rknn',target_name:'RKNN 数值有差异候选',status:'candidate_ready',stage:'finished',progress:100,
   sophon_quality_warning:{summary:'数值对照有差异但转换继续',differences:[],unexecuted_checks:['diagnostic_images']}},
 ];
 const historyPage={ok:true,project_id:'p',algorithm_id:'a',version_id:'v',version:{id:'v',version_name:version.version_name},
  total:records.length,page:1,page_size:20,complete:true,filter_options:{status:['running','queued','done','failed','candidate_ready'],target:['rknn','sophon','cambricon'],chip:['rk3588-long-chip-name'],precision:['fp16'],csc:['0']},
  diagnostics:[],items:records};
 const historyRequests:string[]=[];
 await page.route('**/api/**',route=>{
  const req=route.request(),url=new URL(req.url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v12/projects/p/algorithms')return route.fulfill({json:{ok:true,project_id:'p',items:[algorithm],total:1,page:1,page_size:10,filter_options:{algorithm_type:['yolo_ultralytics'],industry:[]}}});
  if(path==='/api/v12/projects/p/algorithms/a')return route.fulfill({json:{ok:true,project_id:'p',algorithm,items:[version],total:1,page:1,page_size:20,versions_deferred:false}});
  if(path==='/api/v42/projects/p/algorithms/a/versions/v/deployments'){historyRequests.push(url.search);return route.fulfill({json:historyPage})}
  return route.fulfill({json:{ok:true,items:[],total:0}});
 });
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/algorithms');
 await page.getByRole('link',{name:algorithm.name,exact:true}).click();
 const row=page.getByRole('row').filter({hasText:'V1.2027.01.02'});
 await row.getByRole('button',{name:'转换',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'转换记录',exact:true});
 await expect(dialog).toBeVisible();
 await expect(dialog.getByRole('region',{name:'版本转换记录列表'})).toBeVisible();
 await expect(dialog.getByRole('button',{name:'查看转换job-run详情',exact:true})).toBeVisible();
 // Filter actions stay on one row instead of leaving clear-filter orphaned.
 const actions=dialog.locator('.history-filter-actions');
 const tops=await actions.locator('.el-button').evaluateAll(nodes=>nodes.map(node=>Math.round(node.getBoundingClientRect().top)));
 expect(new Set(tops).size).toBe(1);
 // Start/end dates are one visual group and share the same row, never split across rows.
 const dateGroup=dialog.getByRole('group',{name:'转换日期范围',exact:true});
 await expect(dateGroup).toBeVisible();
 const startDate=dateGroup.locator('input[aria-label="转换开始日期"]');
 const endDate=dateGroup.locator('input[aria-label="转换结束日期"]');
 const dateWrappers=dateGroup.locator('.el-input__wrapper');
 const datesAt=async()=>{
  const [start,end,startWrap,endWrap,group]=await Promise.all([
   startDate.boundingBox(),endDate.boundingBox(),
   dateWrappers.nth(0).boundingBox(),dateWrappers.nth(1).boundingBox(),dateGroup.boundingBox(),
  ]);
  expect(start&&end&&startWrap&&endWrap&&group).toBeTruthy();
  expect(Math.abs(start!.y-end!.y)).toBeLessThanOrEqual(1);
  expect(start!.x).toBeLessThan(end!.x);
  expect(group!.x).toBeLessThanOrEqual(start!.x+2);
  expect(end!.x+end!.width-group!.x-group!.width).toBeLessThanOrEqual(2);
  expect(startWrap!.x).toBeGreaterThanOrEqual(group!.x-2);
  expect(endWrap!.x+endWrap!.width-group!.x-group!.width).toBeLessThanOrEqual(2);
  const groupRight=group!.x+group!.width;
  const ownsContent=await dateGroup.locator('.el-input').evaluateAll((nodes,right)=>
   nodes.map(node=>node.scrollWidth<=node.clientWidth+2&&node.getBoundingClientRect().right<=right+2),groupRight);
  expect(ownsContent).toEqual([true,true]);
 };
 await datesAt();
 // Risk and long errors are real clickable text, not title-only.
 const riskButton=dialog.locator('.conversion-row-risk').first();
 await expect(riskButton).toBeVisible();
 await expect(riskButton).not.toHaveAttribute('title',/.*/);
 const errorButton=dialog.locator('.conversion-row-error').first();
 await expect(errorButton).toBeVisible();
 await expect(errorButton).toHaveAttribute('aria-label',/查看错误详情/);
 const overflow=await dialog.locator('.conversion-records-table').evaluate(node=>node.scrollWidth<=node.clientWidth+2);
 expect(overflow).toBe(true);
 await expect(errorButton).toBeEnabled();
 await page.screenshot({path:'../artifacts/test-runs/CL-R4-P5/final-04-conversion-multiple-records-1440x900.png',animations:'disabled'});
 // Narrower width may push the date group to another row, but it must wrap as one unit.
 await page.setViewportSize({width:760,height:720});
 await expect(dialog).toBeVisible();
 await datesAt();
 await page.screenshot({path:'../artifacts/test-runs/CL-R4-P5/final-04-conversion-dates-760x720.png',animations:'disabled'});
 // Both date inputs, their native calendar affordance, query and reset stay operable.
 await expect(startDate).toHaveAttribute('type','date');
 await expect(endDate).toHaveAttribute('type','date');
 await expect(startDate).toBeEnabled();
 await expect(endDate).toBeEnabled();
 const startBox=await startDate.boundingBox();
 expect(startBox).toBeTruthy();
 await startDate.click({position:{x:startBox!.width-8,y:startBox!.height/2}});
 await startDate.press('Escape');
 await expect(startDate).toBeFocused();
 await startDate.fill('2026-11-01');
 await endDate.fill('2026-11-30');
 await dialog.getByRole('button',{name:'查询记录',exact:true}).click();
 await expect.poll(()=>historyRequests.at(-1)||'').toContain('created_from=2026-11-01');
 const submitted=new URLSearchParams(historyRequests.at(-1)||'');
 expect(submitted.get('created_to')).toBe('2026-11-30');
 await expect(startDate).toHaveValue('2026-11-01');
 await dialog.getByRole('button',{name:'清空筛选',exact:true}).click();
 await expect(startDate).toHaveValue('');
 await expect(endDate).toHaveValue('');
 await expect.poll(()=>new URLSearchParams(historyRequests.at(-1)||'').get('created_from')||'').toBe('');
 await expect.poll(()=>new URLSearchParams(historyRequests.at(-1)||'').get('created_to')||'').toBe('');
});
