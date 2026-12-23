import {expect,test,type Page} from '@playwright/test';
import {resolve} from 'node:path';
import {uxSample} from './ux-sample-evidence';

async function assets(page:Page){
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
}
const base={project_id:'p',task_id:'t',kind:'TRAINING',progress_percent:40,created_at:'2026-11-24T09:00:00',
 algorithm_id:'a',algorithm_name:'算法 A',version_id:'v'};

function mockApi(page:Page,state:{task:Record<string,unknown>;writes:string[];pauseStatus?:number;logStatus?:number;logHold?:()=>Promise<void>;recoveryAvailable?:boolean;recoveryStatus?:number}){
 return page.route('**/api/**',async route=>{
  const url=new URL(route.request().url()),path=url.pathname,method=route.request().method();
  if(method!=='GET')state.writes.push(method+' '+path);
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v62/projects/p/tasks'&&method==='GET')
   return route.fulfill({json:{ok:true,project_id:'p',items:[state.task],next_cursor:null,filter_options:{status:['RUNNING','PAUSED','QUEUED','SUCCEEDED'],kind:['TRAINING']}}});
  if(path==='/api/v62/projects/p/tasks/t'&&method==='GET')
   return route.fulfill({json:{ok:true,project_id:'p',task:state.task}});
  if(path==='/api/v62/projects/p/training-tasks/t/recovery'&&method==='GET'){
   if(state.recoveryStatus)return route.fulfill({status:state.recoveryStatus,json:{detail:'恢复证据读取失败'}});
   return route.fulfill({json:{ok:true,recovery:{task_id:'t',project_id:'p',task_status:String(state.task.status),
    available:state.recoveryAvailable===true,recoverable:false,checkpoint_available:false,recovery_action:null,
    ...(state.recoveryAvailable?{primary_error_code:'MODEL_VALIDATION_FAILED',diagnosis:{code:'MODEL_VALIDATION_FAILED',title:'最终模型验证失败',summary:'训练结果未通过最终模型验证。',suggestions:['查看验证日志。']}}:{})}}});
  }
  if(path==='/api/projects/p/jobs/t/log'){
   if(state.logHold)await state.logHold();
   return state.logStatus
    ?route.fulfill({status:state.logStatus,json:{detail:'日志读取失败'}})
    :route.fulfill({contentType:'text/plain',body:Array.from({length:100},(_,index)=>'epoch '+(index+1)+' loss 0.4').join('\n')});
  }
  if(path==='/api/v48/projects/p/jobs/t/pause'&&method==='POST'){
   if(state.pauseStatus&&state.pauseStatus>=400)return route.fulfill({status:state.pauseStatus,json:{detail:'只有训练中的任务可以暂停'}});
   state.task={...state.task,status:'PAUSED',phase:'paused'};
   return route.fulfill({json:{id:'t',project_id:'p',status:'paused',paused_at:'2026-11-24T09:05:00Z'}});
  }
  if(path==='/api/v48/projects/p/jobs/t/resume'&&method==='POST'){
   state.task={...state.task,status:'RUNNING',phase:'training'};
   return route.fulfill({json:{id:'t',project_id:'p',status:'running',resumed_at:'2026-11-24T09:06:00Z'}});
  }
  if(path==='/api/v48/projects/p/jobs/t/promote'&&method==='POST')
   return route.fulfill({json:{id:'t',project_id:'p',status:'queued',promoted_at:'2026-11-24T09:05:00Z',queue_priority:0}});
  if(path==='/api/v12/projects/p/jobs/t'&&method==='DELETE'){
   state.task={...state.task,status:'SUCCEEDED'};
   return route.fulfill({json:{ok:true}});
  }
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
}

test('training detail retains previous logs and distinguishes evidence from recovery permission',async({page})=>{
 const state={task:{...base,status:'FAILED',phase:'training',error:'final validation exit 1'},writes:[] as string[],logStatus:0,recoveryAvailable:true};
 await assets(page);
 await mockApi(page,state);
 await page.goto('/app/#/projects/p/training/tasks?task=t');
 const drawer=page.getByRole('dialog',{name:'任务详情'});
 const overview=drawer.getByRole('region',{name:'当前任务状态'});
 const eligibility=overview.getByRole('status').filter({hasText:'恢复资格'});
 await expect(eligibility).toContainText('恢复证据可用，服务端未授权恢复');
 await expect(eligibility).toBeInViewport();
 await expect(overview.getByText('最终模型验证失败',{exact:true})).toBeVisible();
 const technicalEvidence=drawer.getByText(/恢复证据：证据可用，服务端未标记可恢复/);
 await expect(technicalEvidence).toBeHidden();
 await expect(drawer.getByRole('button',{name:'恢复结果校验',exact:true})).toHaveCount(0);
 await uxSample(page,'training-task-recovery-not-authorized');
 await drawer.getByRole('tab',{name:'日志与诊断'}).click();
 await drawer.getByText('技术诊断',{exact:true}).click();
 await expect(technicalEvidence).toBeVisible();
 await expect(drawer.getByText('final validation exit 1',{exact:true})).toBeVisible();
 await drawer.getByText('技术诊断',{exact:true}).click();
 const logs=drawer.getByRole('region',{name:'训练日志'});
 await expect(logs.locator('pre')).toContainText('epoch 1 loss 0.4');
  await expect.poll(()=>logs.locator('pre').evaluate(node=>node.scrollHeight>node.clientHeight)).toBe(true);
  state.logStatus=503;
  let releaseLog=()=>{};
  state.logHold=()=>new Promise<void>(resolve=>{releaseLog=resolve});
  const refreshLog=logs.getByRole('button',{name:'刷新日志'});
  const beforeLogLoading=await refreshLog.boundingBox();
  await refreshLog.click();
  await expect(refreshLog).toHaveClass(/is-loading/);
  await expect(refreshLog).toBeDisabled();
  await expect(logs).toHaveAttribute('aria-busy','true');
  const duringLogLoading=await refreshLog.boundingBox();
  expect(beforeLogLoading&&duringLogLoading&&Math.abs(duringLogLoading.width-beforeLogLoading.width)).toBeLessThanOrEqual(1);
  state.logHold=undefined;
  releaseLog();
  await expect(refreshLog).not.toHaveClass(/is-loading/);
  await expect(refreshLog).toBeEnabled();
  await expect(logs).toHaveAttribute('aria-busy','false');
  await expect(logs.getByRole('alert')).toContainText('日志读取失败');
 await expect(logs.getByRole('alert')).toContainText('以下为上次读取内容');
 await expect(logs.getByText('暂无日志',{exact:true})).toHaveCount(0);
 await expect(logs.locator('pre')).toContainText('epoch 1 loss 0.4');
 expect(state.writes).toEqual([]);
 await uxSample(page,'training-task-log-read-failed');
 state.logStatus=0;
 await logs.getByRole('button',{name:'刷新日志'}).click();
 await expect(logs.getByRole('alert')).toHaveCount(0);
 await expect(logs.locator('pre')).toContainText('epoch 100 loss 0.4');
 expect(state.writes).toEqual([]);
 if(process.env.MC_UI3C_EVIDENCE){
  for(const [width,height] of [[1280,720],[1440,900],[1920,1080]]){
   await page.setViewportSize({width,height});
   await drawer.locator('pre').scrollIntoViewIfNeeded();
   await page.screenshot({path:`${process.env.MC_UI3C_EVIDENCE}/task-log-error-${width}x${height}.png`,animations:'disabled'});
  }
  await page.goto('/app/#/projects/p/training/tasks');
  const status=page.getByRole('combobox',{name:'状态',exact:true});
  for(const [width,height] of [[1280,720],[1440,900],[1920,1080]]){
   await page.setViewportSize({width,height});
   await status.press('ArrowDown');
   await expect(page.getByRole('option',{name:'全部状态'})).toBeVisible();
   await page.getByRole('option',{name:'全部状态',exact:true}).hover();
   await page.screenshot({path:`${process.env.MC_UI3C_EVIDENCE}/task-status-open-${width}x${height}.png`,animations:'disabled'});
   await page.keyboard.press('Escape');
  }
 }
});

test('a failed recovery eligibility read does not allow recovery',async({page})=>{
 const state={task:{...base,status:'FAILED',phase:'training'},writes:[] as string[],recoveryStatus:503};
 await assets(page);
 await mockApi(page,state);
 await page.goto('/app/#/projects/p/training/tasks?task=t');
 const drawer=page.getByRole('dialog',{name:'任务详情'});
 const overview=drawer.getByRole('region',{name:'当前任务状态'});
 await expect(overview.getByRole('status').filter({hasText:'恢复资格'})).toContainText('恢复资格读取失败');
 await expect(drawer.getByRole('button',{name:'恢复结果校验',exact:true})).toHaveCount(0);
 expect(state.writes).toEqual([]);
});

test('native training page pauses and resumes through the real v48 lifecycle endpoints',async({page})=>{
 const state={task:{...base,status:'RUNNING',phase:'training'},writes:[] as string[]};
 await assets(page);
 await mockApi(page,state);
 await page.goto('/app/#/projects/p/training/tasks?task=t');
 const drawer=page.getByRole('dialog',{name:'任务详情'});
 await expect(drawer.getByRole('button',{name:'暂停训练',exact:true})).toBeVisible();
 expect(state.writes).toEqual([]);
 await drawer.getByRole('button',{name:'暂停训练',exact:true}).click();
 await expect(page.getByText('暂停请求已受理')).toBeVisible();
 await expect.poll(()=>state.writes.filter(row=>row.endsWith('/pause')).length).toBe(1);
 await expect(drawer.getByRole('button',{name:'继续训练',exact:true})).toBeVisible({timeout:5000});
 await drawer.getByRole('button',{name:'继续训练',exact:true}).click();
 await expect(page.getByText('继续训练请求已受理')).toBeVisible();
 await expect.poll(()=>state.writes.filter(row=>row.endsWith('/resume')).length).toBe(1);
});

test('native training page promotes queued tasks and deletes only terminal records',async({page})=>{
 const state={task:{...base,status:'QUEUED',phase:'queued'},writes:[] as string[]};
 await assets(page);
 await mockApi(page,state);
 await page.goto('/app/#/projects/p/training/tasks?task=t');
 let drawer=page.getByRole('dialog',{name:'任务详情'});
 await expect(drawer.getByRole('button',{name:'插队（排到最前）',exact:true})).toBeVisible();
 await drawer.getByRole('button',{name:'插队（排到最前）',exact:true}).click();
 await expect(page.getByText('已请求将任务排到当前训练资源队列最前')).toBeVisible();
 await expect.poll(()=>state.writes.filter(row=>row.endsWith('/promote')).length).toBe(1);
 await expect(drawer.getByRole('button',{name:'更多任务操作',exact:true})).toBeVisible();
 await drawer.getByRole('button',{name:'更多任务操作',exact:true}).click();
 await expect(page.getByRole('menuitem',{name:'删除任务记录',exact:true})).toHaveCount(0);
 await drawer.locator('.task-brief-header h2').click();
 await expect(drawer).toBeVisible();
 state.task={...state.task,status:'SUCCEEDED',phase:'finished'};
 await drawer.getByRole('button',{name:'刷新详情',exact:true}).click();
 await drawer.getByRole('button',{name:'更多任务操作',exact:true}).click();
 const removeRecord=page.getByRole('menuitem',{name:'删除任务记录',exact:true});
 await expect(removeRecord).toBeVisible({timeout:5000});
 page.on('dialog',dialog=>void dialog.accept());
 await removeRecord.click();
 await expect(page.getByText('已结束的训练任务记录已删除')).toBeVisible();
 await expect.poll(()=>state.writes.filter(row=>row==='DELETE /api/v12/projects/p/jobs/t').length).toBe(1);
 await expect(drawer).toBeHidden();
});

test('rejected training lifecycle writes show the server reason and are never auto-repeated',async({page})=>{
 const state={task:{...base,status:'RUNNING',phase:'training'},writes:[] as string[],pauseStatus:409};
 await assets(page);
 await mockApi(page,state);
 await page.goto('/app/#/projects/p/training/tasks?task=t');
 const drawer=page.getByRole('dialog',{name:'任务详情'});
 await drawer.getByRole('button',{name:'暂停训练',exact:true}).click();
 await expect(page.getByText(/暂停请求未受理：只有训练中的任务可以暂停/)).toBeVisible();
 await page.waitForTimeout(1200);
 expect(state.writes.filter(row=>row.endsWith('/pause')).length).toBe(1);
});

test('known training failure detail localizes the reason and keeps raw evidence in technical diagnostics',async({page},info)=>{
 const raw='ENOSPC: no space left on device, write /isolated/private/training-cache';
 const state={task:{...base,status:'FAILED',phase:'training',error:raw},writes:[] as string[],recoveryAvailable:false};
 await assets(page);
 await mockApi(page,state);
 await page.goto('/app/#/projects/p/training/tasks?task=t');
 const drawer=page.getByRole('dialog',{name:'任务详情'});
 const overview=drawer.getByRole('region',{name:'当前任务状态'});
 await expect(overview).toContainText('磁盘空间不足');
 await expect(overview).toContainText('释放训练磁盘空间后重试，或核对任务恢复资格。');
 await expect(overview).not.toContainText('ENOSPC');
 await drawer.getByRole('tab',{name:'日志与诊断'}).click();
 const technical=drawer.getByText(raw,{exact:true});
 await expect(technical).toBeHidden();
 await drawer.getByText('技术诊断',{exact:true}).click();
 await expect(technical).toBeVisible();
 await expect(drawer).toContainText('磁盘空间不足');
 await page.screenshot({path:info.outputPath('training-detail-localized-failure-1440x900.png'),animations:'disabled'});
});
