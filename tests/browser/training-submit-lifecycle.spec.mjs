import {test, expect} from '@playwright/test';

// Exercise the production submit owner against real DOM nodes and an isolated API
// ledger. The full-app training-label-selector suite covers the canonical Modal stack.
const taskId='train_aaaaaaaaaaaaaaaaaaaa';
test('terminal rejection returns feedback to form flow without covering configuration', async ({page}) => {
  await mount(page,'reject');
  await page.getByRole('button',{name:'开始训练'}).click();
  await page.evaluate(()=>window.submitPromise);
  const feedback=page.locator('[data-training-submit-feedback]');
  await expect(feedback).toHaveAttribute('data-tone','error');
  await expect(feedback).toHaveCSS('position','relative');
  await expect(page.locator('#tr429Target')).toBeEnabled();
  await expect(page.locator('.train429-create')).not.toHaveClass(/training-submit-active/);
  await page.screenshot({path:'test-results/training-terminal-rejection.png',fullPage:true});
  await page.evaluate(()=>window.submitRuntime.destroy());
});
async function mount(page, mode) {
  const ledger=new Map();
  const recoveryCounts=new Map();
  let posts=0;
  await page.route('**/__training_submit_fixture',route=>route.fulfill({contentType:'text/html',body:'<!doctype html><html><head><link rel="stylesheet" href="/static/styles.css"><style>.hidden{display:none}</style></head><body><div id="fixture"></div></body></html>'}));
  await page.route('**/api/v12/projects/fixture-project/train/start',async route=>{
    posts++;
    const payload=route.request().postDataJSON();
    const task={task_id:payload.task_id,kind:'TRAINING',task_type:'TRAINING',status:'QUEUED',project_id:'fixture-project',algorithm_id:'alg-1'};
    if(mode.startsWith('http-'))return route.fulfill({status:Number(mode.slice(5)),json:{code:'TRAIN_TEST_REJECTED',message:'isolated rejection'}});
    if(mode==='bad-json'){ledger.set(task.task_id,task);return route.fulfill({contentType:'application/json',body:'{broken'});}
    if(mode==='reject') return route.fulfill({status:409,json:{message:'GT 核验失败'}});
    if(!['unknown','pending-unknown'].includes(mode)) ledger.set(task.task_id,task);
    if(['recover','unknown','verify-pending'].includes(mode)) return route.abort('failed');
    if(mode.startsWith('pending-')) return;
    await expect.poll(()=>page.evaluate(()=>window.releasePost)).toBeTruthy();
    return route.fulfill({json:{ok:true,task}});
  });
  await page.route('**/training-create-recovery/**',async route=>{
    const pathname=new URL(route.request().url()).pathname;
    const parts=pathname.split('/').filter(Boolean);
    const release=parts.at(-1)==='release';
    const id=decodeURIComponent(parts[release?parts.length-2:parts.length-1]||'');
    if(mode==='verify-pending'||mode==='pending-unknown')return;
    const recoveryCount=(recoveryCounts.get(id)||0)+1;recoveryCounts.set(id,recoveryCount);
    const task=ledger.get(id);
    if(task)return route.fulfill({json:{ok:true,state:'created',can_clear_pending:true,task}});
    if(release)return route.fulfill({json:{ok:true,state:'released',can_clear_pending:true,reuse_task_id:false,message:'原创建身份已退役'}});
    if(mode==='unknown'&&!release&&recoveryCount>1)return route.fulfill({status:404,json:{detail:'not found'}});
    if(mode.startsWith('http-')||mode==='unknown')return route.fulfill({json:{ok:true,state:'unknown',can_clear_pending:false,message:'训练创建仍在受理中'}});
    return route.fulfill({json:{ok:true,state:'not_created',can_clear_pending:false,release_required:true,message:'等待退役原创建身份'}});
  });
  await page.route('**/api/v62/projects/fixture-project/tasks/*',route=>{
    if(mode==='verify-pending')return;
    const task=ledger.get(decodeURIComponent(new URL(route.request().url()).pathname.split('/').at(-1)));
    return route.fulfill({status:task?200:404,json:task?{task}:{detail:'not found'}});
  });
  await page.goto('/__training_submit_fixture');
  await page.evaluate(async ({mode,taskId})=>{
    const {installTrainingSubmitRuntime}=await import('/static/modules/training-submit.js');
    const {createTrainingDraft,trainingDraftToRequest}=await import('/static/modules/training-draft.js');
    window.openFixture=()=>{
      document.querySelector('#fixture').innerHTML=`<div id="modal" role="dialog"><div class="train429-create"><input id="tr429TaskId" value="${taskId}"><select id="tr429Target"><option value="local">local</option></select><select id="tr429Alg"><option value="detect">detect</option></select><div class="train-submit-feedback" data-training-submit-feedback hidden><div class="train-submit-visual"><i></i></div><b data-training-submit-title></b><span data-training-submit-detail></span><ol><li data-training-submit-step></li></ol></div><div class="train428-footer"><button class="btn primary">开始训练</button></div></div></div>`;
    };
    window.openFixture();window.releasePost=false;window.closeCalls=0;window.accepted=[];window.notices=[];window.refreshStarted=false;window.refreshFinished=false;
    window.preflightCalls=0;window.negativePreviewCalls=0;
    const draft=createTrainingDraft({algorithmId:'alg-1',materialIds:['m1','m2'],newLabelCodes:['person'],resource:{strategy:'manual',device:'cpu'},config:{model:'yolo11n.pt'}});
    const state={algorithms:[{id:'alg-1'}],targets:[{id:'local',type:'local',framework:'ultralytics',status:'ready',algorithms:[{key:'detect',base_model:'yolo11n.pt'}]}],trainingDevicesV3:{options:[{id:'cpu',available:true}]}};
    window.fixtureState=state;window.failReadiness=false;window.submitRuntime=installTrainingSubmitRuntime({getState:()=>{if(window.failReadiness)throw new Error('isolated readiness failure');return state;},projectId:()=> 'fixture-project',trainingDraftRuntime:{sync:()=>draft,current:()=>draft,base:()=>({blocked:false})},trainingDraftToRequest,
      materialSummaryRuntime:mode==='review-no-receipt'?{
        compatibilityFor:()=>({ready:true,compatible:false,issue_count:2,affected_image_count:2,issue_counts:{partial_review_scope:2}}),
        refreshCompatibility:async()=>{window.preflightCalls++;return {compatible:false,issue_count:2,affected_image_count:2,issue_counts:{partial_review_scope:2}};},
        confirmPendingNegatives:async()=>{window.negativePreviewCalls++;return {accepted:true,receiptIssued:false};},
        updateAdmissionDiagnosis(){},openAdmissionDiagnosis:()=>true,
      }:undefined,
      closeModal:()=>{window.closeCalls++;document.getElementById('modal').classList.add('hidden');},
      trainingTaskRuntime:{acceptCreatedTask:task=>window.accepted.push(task)},notify:text=>window.notices.push(text),
      reloadRelated:async()=>{window.refreshStarted=true;if(mode==='refresh-error')throw new Error('isolated refresh unavailable');await new Promise(resolve=>{window.finishRefresh=resolve;});window.refreshFinished=true;},
    });
    document.querySelector('button').onclick=()=>{window.submitPromise=window.submitRuntime.submit();};
  },{mode,taskId});
  return {ledger,posts:()=>posts,setMode:value=>{mode=value;}};
}

test('unreviewed GT keeps the real modal open without an identical second preflight or training POST',async({page})=>{
  const fixture=await mount(page,'review-no-receipt');
  await page.getByRole('button',{name:'开始训练'}).click();
  await page.evaluate(()=>window.submitPromise);
  expect(await page.evaluate(()=>window.preflightCalls)).toBe(1);
  expect(await page.evaluate(()=>window.negativePreviewCalls)).toBe(1);
  expect(fixture.posts()).toBe(0);
  await expect(page.getByRole('dialog')).toBeVisible();
  await expect(page.locator('.train428-footer .btn.primary')).toBeEnabled();
  await page.evaluate(()=>window.submitRuntime.destroy());
});

for(const mode of ['slow-refresh','refresh-error','reject','manual-close','replacement','recover','unknown','pending-recover','pending-unknown']) {
  test(`training creation modal identity and durable outcome: ${mode}`,async({page})=>{
    const fixture=await mount(page,mode);
    if(mode.startsWith('pending-')) await page.clock.install();
    await page.getByRole('button',{name:'开始训练'}).click();
    if(mode.startsWith('pending-')) {
      await expect.poll(()=>fixture.posts()).toBe(1);
      await page.clock.fastForward(30001);
    } else if(!['recover','unknown','reject'].includes(mode)) {
      await expect(page.getByRole('button',{name:'正在创建训练任务…'})).toBeDisabled();
      await expect(page.getByRole('button',{name:'正在创建训练任务…'})).toHaveAttribute('aria-busy','true');
      // Repeated calls while pending must not produce another POST.
      await page.evaluate(()=>window.submitRuntime.submit());
      if(mode==='manual-close')await page.evaluate(()=>document.getElementById('modal').classList.add('hidden'));
      if(mode==='replacement')await page.evaluate(()=>window.openFixture());
      await page.evaluate(()=>{window.releasePost=true;});
    }
    await page.evaluate(()=>window.submitPromise);
    expect(fixture.posts()).toBe(1);
    if(['reject','unknown','pending-unknown'].includes(mode)) {
      await expect(page.getByRole('dialog')).toBeVisible();
      expect(await page.evaluate(()=>window.closeCalls)).toBe(0);
      expect(fixture.ledger.size).toBe(0);
      if(['unknown','pending-unknown'].includes(mode)) {
        await page.evaluate(()=>window.submitRuntime.submit());
        expect(fixture.posts()).toBe(1);
        expect(await page.evaluate(()=>window.notices.join(' '))).toContain('不要重复创建');
      }
    } else {
      expect(fixture.ledger.get(taskId)?.status).toBe('QUEUED');
      expect(await page.evaluate(()=>window.accepted[0]?.task_id)).toBe(taskId);
      if(mode==='replacement') {
        await expect(page.getByRole('dialog')).toBeVisible();
        expect(await page.evaluate(()=>window.closeCalls)).toBe(0);
      } else {
        await expect(page.getByRole('dialog')).not.toBeVisible();
        expect(await page.evaluate(()=>window.closeCalls)).toBe(mode==='manual-close'?0:1);
      }
      expect(await page.evaluate(()=>window.refreshFinished)).toBe(false);
      if(mode==='refresh-error')await expect.poll(()=>page.evaluate(()=>window.notices.join(' '))).toContain('列表刷新失败');
      // A new modal opened after success must survive all background work.
      await page.evaluate(()=>{window.openFixture();window.finishRefresh?.();});
      await expect(page.getByRole('dialog')).toBeVisible();
      expect(await page.evaluate(()=>window.closeCalls)).toBe(['replacement','manual-close'].includes(mode)?0:1);
    }
    await page.evaluate(()=>window.submitRuntime.destroy());
  });
}

for (const fault of ['initial-render', 'finally-render']) {
  test(`training submit recovers actual DOM after ${fault} exception`, async ({page}) => {
    const errors=[];page.on('pageerror',error=>errors.push(error.message));
    const fixture=await mount(page,'reject');
    await page.evaluate(fault=>{
      if(fault==='initial-render')window.failReadiness=true;
      else {
        const fetch=window.fetch;
        window.fetch=async(...args)=>{const result=await fetch(...args);window.failReadiness=true;return result;};
      }
    },fault);
    await page.getByRole('button',{name:'开始训练'}).click();
    await expect.poll(()=>page.evaluate(()=>window.submitRuntime.isSubmitting())).toBe(false);
    const button=page.locator('.train428-footer .btn.primary');
    await expect(button).toBeEnabled();
    await expect(button).toHaveAttribute('aria-busy','false');
    expect(await page.evaluate(()=>window.notices.join(' '))).toContain(fault==='initial-render'?'failure':'GT 核验失败');
    expect(errors).toEqual([]);
    expect(fixture.posts()).toBe(fault==='initial-render'?0:1);
  });
}

for(const status of [400,409,422,500]){
  test(`HTTP ${status} stops spinner and preserves config without duplicate POST`,async({page})=>{
    const fixture=await mount(page,`http-${status}`);
    await page.getByRole('button',{name:'开始训练'}).click();
    await page.evaluate(()=>window.submitPromise);
    await expect(page.locator('.train428-footer .btn.primary')).toHaveAttribute('aria-busy','false');
    await expect(page.locator('[data-training-submit-feedback]')).toHaveAttribute('aria-busy','false');
    await expect(page.locator('[data-training-submit-detail]')).toContainText('isolated rejection');
    expect(await page.locator('#tr429TaskId').inputValue()).toBe(taskId);
    expect(fixture.posts()).toBe(1);
    if(status<500)await expect(page.locator('.train428-footer .btn.primary')).toBeEnabled();
    else await expect(page.locator('[data-training-query-result]')).toBeVisible();
  });
}

test('unknown result exposes stable manual query and recovers original durable task without another POST',async({page})=>{
  const fixture=await mount(page,'unknown');
  await page.getByRole('button',{name:'开始训练'}).click();await page.evaluate(()=>window.submitPromise);
  await expect(page.locator('[data-training-submit-title]')).toHaveText('创建结果暂未确认');
  await expect(page.locator('.training-submit-active')).toHaveCount(0);
  fixture.ledger.set(taskId,{task_id:taskId,kind:'TRAINING',status:'QUEUED',project_id:'fixture-project',algorithm_id:'alg-1'});
  await page.getByRole('button',{name:'查询任务状态'}).click();
  await expect(page.getByRole('dialog')).not.toBeVisible();expect(fixture.posts()).toBe(1);
});

test('successful creation with malformed response JSON verifies persisted identity',async({page})=>{
  const fixture=await mount(page,'bad-json');
  await page.getByRole('button',{name:'开始训练'}).click();await page.evaluate(()=>window.submitPromise);
  await expect(page.getByRole('dialog')).not.toBeVisible();expect(fixture.posts()).toBe(1);
});


test('verification timeout becomes a stable unknown state with query action',async({page})=>{
  const errors=[];page.on('pageerror',error=>errors.push(error.message));
  const fixture=await mount(page,'verify-pending');await page.clock.install();
  await page.getByRole('button',{name:'开始训练'}).click();
  await expect(page.locator('[data-training-submit-title]')).toHaveText('正在确认创建结果');
  await page.clock.fastForward(30001);await page.evaluate(()=>window.submitPromise);
  await expect(page.locator('[data-training-submit-title]')).toHaveText('创建结果暂未确认');
  await expect(page.locator('[data-training-submit-feedback]')).toHaveAttribute('aria-busy','false');
  await expect(page.getByRole('button',{name:'查询任务状态'})).toBeVisible();
  expect(fixture.posts()).toBe(1);expect(errors).toEqual([]);
});

for(const failure of ['http','timeout']){
  test(`first-open preparation ${failure} stops its independent loading and retries without replacing the real form`,async({page})=>{
    await mount(page,'reject');
    await page.clock.install();
    await page.evaluate(async failure=>{
      const {installTrainingCreateHydrationRuntime}=await import('/static/modules/training-create-hydration.js');
      window.preparationFail=true;window.realFormOpened=0;
      window.modal=(title,body)=>{document.getElementById('fixture').innerHTML=body;};
      window.closeModal=()=>{document.getElementById('fixture').innerHTML='';};
      const state={targets:[],rec:null};
      window.hydration=installTrainingCreateHydrationRuntime({getState:()=>state,projectId:()=> 'p',openTrainingForm:()=>{window.realFormOpened++;window.modal('创建训练任务','<div class="train429-create" data-training-project-id="p" data-algorithm-id="a"><div data-training-input-status></div><input id="preparationDraft" value="保留本次配置"></div>');},
        request:async url=>{
          if(window.preparationFail){if(failure==='timeout')return new Promise(()=>{});throw new Error('HTTP 500');}
          return url.includes('training_options')?{targets:[{id:'cpu',status:'ready',algorithms:[{key:'detect'}],base_models:[]}]}:{device:'cpu'};
        }});
      window.preparationPromise=window.hydration.start('a');
    },failure);
    if(failure==='timeout')await page.clock.fastForward(30001);
    await page.evaluate(()=>window.preparationPromise);
    await expect(page.locator('[data-training-create-shell]')).toHaveCount(0);
    await expect(page.locator('.train429-create')).toBeVisible();
    await expect(page.locator('[data-training-input="resources"]')).toHaveAttribute('data-status','error');
    await expect(page.locator('[data-training-input="resources"]')).toContainText(failure==='timeout'?'超时':'HTTP 500');
    await expect(page.locator('[data-training-input-retry="resources"]')).toBeEnabled();
    await page.locator('#preparationDraft').fill('失败期间编辑保留');
    await page.evaluate(()=>{window.preparationFail=false;});
    await page.locator('[data-training-input-retry="resources"]').click();
    await expect(page.locator('[data-training-input="resources"]')).toHaveAttribute('data-status','ready');
    await expect(page.locator('[data-training-input="recommendation"]')).toHaveAttribute('data-status','error');
    await page.locator('[data-training-input-retry="recommendation"]').click();
    await expect(page.locator('[data-training-input="recommendation"]')).toHaveAttribute('data-status','ready');
    await expect(page.locator('#preparationDraft')).toHaveValue('失败期间编辑保留');
    await expect.poll(()=>page.evaluate(()=>window.realFormOpened)).toBe(1);
  });
}


test('explicit rejection preserves config and a corrected retry creates one durable task',async({page})=>{
  const fixture=await mount(page,'http-422');
  await page.getByRole('button',{name:'开始训练'}).click();await page.evaluate(()=>window.submitPromise);
  await expect(page.locator('[data-training-submit-step][data-status="active"]')).toHaveCount(0);
  fixture.setMode('slow-refresh');await page.evaluate(()=>{window.releasePost=true;});
  await page.locator('.train428-footer .btn.primary').click();await page.evaluate(()=>window.submitPromise);
  await expect(page.getByRole('dialog')).not.toBeVisible();expect(fixture.posts()).toBe(2);expect(fixture.ledger.size).toBe(1);
});

test('completion callback failure cannot turn persisted creation into failure or leave loading',async({page})=>{
  const errors=[];page.on('pageerror',error=>errors.push(error.message));
  const fixture=await mount(page,'slow-refresh');
  await page.evaluate(()=>{window.accepted.push=()=>{throw new Error('isolated completion callback');};window.releasePost=true;});
  await page.getByRole('button',{name:'开始训练'}).click();await page.evaluate(()=>window.submitPromise);
  await expect(page.getByRole('dialog')).not.toBeVisible();
  expect(await page.evaluate(()=>window.submitRuntime.isSubmitting())).toBe(false);
  expect(fixture.ledger.size).toBe(1);expect(fixture.posts()).toBe(1);expect(errors).toEqual([]);
});


test('unknown creation cannot be bypassed by reopening with a new task ID',async({page})=>{
  const fixture=await mount(page,'unknown');await page.getByRole('button',{name:'开始训练'}).click();await page.evaluate(()=>window.submitPromise);
  await page.evaluate(()=>{window.openFixture();document.getElementById('tr429TaskId').value='train_bbbbbbbbbbbbbbbbbbbb';window.submitRuntime.updateReadiness();});
  await page.evaluate(()=>window.submitRuntime.submit());
  expect(fixture.posts()).toBe(1);expect(await page.evaluate(()=>window.notices.at(-1))).toContain(taskId);
  await expect(page.locator('.train428-footer .btn.primary')).toHaveAttribute('aria-busy','false');
});


test('manual query failure shows its actual reason and stays query-only',async({page})=>{
  const fixture=await mount(page,'unknown');await page.getByRole('button',{name:'开始训练'}).click();await page.evaluate(()=>window.submitPromise);
  await page.getByRole('button',{name:'查询任务状态'}).click();
  await expect(page.locator('[data-training-submit-detail]')).toContainText('HTTP 404');
  await expect(page.locator('[data-training-submit-feedback]')).toHaveAttribute('aria-busy','false');
  expect(fixture.posts()).toBe(1);
});


for(const status of ['FAILED','BLOCKED_BY_ENVIRONMENT','SUCCEEDED']){
  test(`persisted ${status} task proves creation without claiming training succeeded`,async({page})=>{
    const fixture=await mount(page,'unknown');await page.getByRole('button',{name:'开始训练'}).click();await page.evaluate(()=>window.submitPromise);
    fixture.ledger.set(taskId,{task_id:taskId,kind:'TRAINING',status,project_id:'fixture-project',algorithm_id:'alg-1'});
    await page.getByRole('button',{name:'查询任务状态'}).click();
    await expect(page.getByRole('dialog')).not.toBeVisible();
    expect(fixture.posts()).toBe(1);expect(await page.evaluate(()=>window.accepted[0].status)).toBe(status);
  });
}


test('reopened training form can query prior unknown task without closing the new draft',async({page})=>{
  const fixture=await mount(page,'unknown');await page.getByRole('button',{name:'开始训练'}).click();await page.evaluate(()=>window.submitPromise);
  await page.evaluate(()=>{window.openFixture();document.getElementById('tr429TaskId').value='train_bbbbbbbbbbbbbbbbbbbb';window.submitRuntime.updateReadiness();});
  fixture.ledger.set(taskId,{task_id:taskId,kind:'TRAINING',status:'QUEUED',project_id:'fixture-project',algorithm_id:'alg-1'});
  await page.getByRole('button',{name:'查询任务状态'}).click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await expect(page.locator('.train428-footer .btn.primary')).toBeEnabled();
  expect(await page.locator('#tr429TaskId').inputValue()).toBe('train_bbbbbbbbbbbbbbbbbbbb');
  expect(fixture.posts()).toBe(1);
});


test('refresh restores the pending creation identity and queries it without another POST',async({page})=>{
  const first=await mount(page,'unknown');await page.getByRole('button',{name:'开始训练'}).click();await page.evaluate(()=>window.submitPromise);
  expect(first.posts()).toBe(1);await page.reload();
  const restored=await mount(page,'unknown');
  await expect(page.getByRole('button',{name:'查询任务状态'})).toBeVisible();
  restored.ledger.set(taskId,{task_id:taskId,kind:'TRAINING',status:'QUEUED',project_id:'fixture-project',algorithm_id:'alg-1'});
  await page.getByRole('button',{name:'查询任务状态'}).click();
  await expect(page.getByRole('dialog')).not.toBeVisible();expect(restored.posts()).toBe(0);
});


for(const [status,malformed] of [[500,false],[409,false],[409,true]]) {
test(`HTTP ${status} ${malformed?'malformed JSON':'response body interruption'} queries the original task instead of unlocking a new creation`,async({page})=>{
  const fixture=await mount(page,'unknown');
  fixture.ledger.set(taskId,{task_id:taskId,kind:'TRAINING',status:'QUEUED',project_id:'fixture-project',algorithm_id:'alg-1'});
  await page.evaluate(({status,malformed})=>{
    const fetch=window.fetch;
    window.failedBodyPosts=0;
    window.fetch=(url,options)=>{
      if(String(url).endsWith('/train/start')){
        window.failedBodyPosts++;
        return Promise.resolve({ok:false,status,text:async()=>{if(malformed)return '{broken';throw new TypeError('body connection interrupted');}});
      }
      return fetch(url,options);
    };
  },{status,malformed});
  await page.getByRole('button',{name:'开始训练'}).click();await page.evaluate(()=>window.submitPromise);
  await expect(page.getByRole('dialog')).not.toBeVisible();
  expect(await page.evaluate(()=>window.failedBodyPosts)).toBe(1);
  expect(await page.evaluate(()=>window.accepted.map(task=>task.task_id))).toEqual([taskId]);
});
}

test('external preflight timeout evicts its pending request so retry performs a new request',async({page})=>{
  await mount(page,'unknown');
  await page.route('**/api/v63/external-algorithm-platform/**',route=>route.fulfill({json:{}}));
  const result=await page.evaluate(async()=>{
    const {installExternalAlgorithmPlatformRuntime}=await import('/static/modules/external-algorithm-platform.js');
    const {withRequestDeadline}=await import('/static/modules/api.js');
    const state={algorithms:[{id:'alg-1',name:'old'}]};
    const runtime=installExternalAlgorithmPlatformRuntime({getState:()=>state,projectId:()=> 'fixture-project'});
    let requests=0,release,aborted=false;
    const request=(_url,{signal}={})=>{
      requests++;
      if(requests===1){signal?.addEventListener('abort',()=>{aborted=true;});return new Promise(resolve=>{release=resolve;});}
      return Promise.resolve({ready:true,algorithm:{id:'alg-1',name:'fresh'}});
    };
    let firstError,secondError;
    try{await withRequestDeadline(signal=>runtime.preflightTraining('alg-1',{request,signal}),{timeoutMs:20});}catch(error){firstError=error.code;}
    await Promise.resolve();
    let second;
    try{second=await withRequestDeadline(signal=>runtime.preflightTraining('alg-1',{request,signal}),{timeoutMs:50});}catch(error){secondError=error.code;}
    release({ready:true,algorithm:{id:'alg-1',name:'stale'}});await new Promise(resolve=>setTimeout(resolve,0));
    const result={requests,aborted,firstError,secondError,second:second?.name,current:state.algorithms[0].name,fresh:runtime.trainingPreflightFresh('alg-1')};
    runtime.destroy();return result;
  });
  expect(result).toEqual({requests:2,aborted:true,firstError:'REQUEST_TIMEOUT',second:'fresh',current:'fresh',fresh:true});
});
