import {uxSample} from './ux-sample-evidence.ts';
import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

const route=(task='review-a',project='review-project')=>`/app/#/projects/${project}/ai/tasks/${task}/review`;
const project={id:'review-project',name:'审核项目'};
const other={id:'other-project',name:'其他项目'};
const task=(id,projectId,status='AWAITING_CONFIRMATION')=>({project_id:projectId,
  task:{id,project_id:projectId,name:'隔离审核 '+id,status}});
const candidate=index=>({image_id:'image-'+index,filename:'候选 '+index+'.jpg',width:640,height:480,
  status:'success',boxes:[{label:'person',x1:64,y1:64,x2:352,y2:336,confidence:0.8}]});
const svg='<svg xmlns="http://www.w3.org/2000/svg" width="640" height="480" viewBox="0 0 80 60"><path fill="#bccdd4" d="M0 0h80v60H0z"/><path fill="#969b95" d="M0 10h80v34H0z"/><path fill="#4a5559" d="M0 44h80v16H0z"/><path fill="#414e52" d="M47 18h22v23H47z"/><path stroke="#d9c18b" d="M0 53h80" stroke-dasharray="8 5"/><circle fill="#d1a480" cx="26" cy="15" r="4"/><path fill="#bd762a" d="M21 20h10l2 12H19z"/><path fill="#253746" d="M21 32h5v10h-5zm6 0h5v10h-5z"/></svg>';
async function waitReviewThumbs(page){
  await expect.poll(()=>page.evaluate(()=>{
    const nodes=[...document.querySelectorAll('.review-candidate .media-scroll')].filter(node=>{
      const rect=node.getBoundingClientRect();
      return rect.width>0&&rect.height>0&&rect.bottom>0&&rect.top<window.innerHeight&&rect.right>0&&rect.left<window.innerWidth;
    });
    return nodes.length>0&&nodes.every(node=>{
      const image=node.querySelector('img');
      return node.getAttribute('aria-busy')==='false'&&image?.complete===true&&image.naturalWidth>0;
    });
  }),{timeout:30000}).toBe(true);
}
async function fixture(page){
  await page.route('**/app/**',r=>{
    const path=new URL(r.request().url()).pathname.slice('/app/'.length)||'index.html';
    return r.fulfill({path:resolve('../static/vue-app',path),
      contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  const session={authenticated:true,provider:'local',user:{username:'reviewer'}};
  await page.route('**/api/auth/session',r=>r.fulfill({json:session}));
  await page.route('**/api/projects',r=>r.fulfill({json:[project,other]}));
  const media=[];
  await page.route('**/api/v61/projects/*/materials/*/content**',r=>{
    media.push(new URL(r.request().url()).pathname);
    return r.fulfill({contentType:'image/svg+xml',body:svg});
  });
  return {media,session};
}

test('原生审核读取 24 张分页及失败诊断，三个视口保留原工作台入口',async({page})=>{
  const {media}=await fixture(page);
  const reads=[],writes=[];
  await page.route('**/api/v60/projects/*/annotation-tasks/**',r=>{
    const {pathname,searchParams}=new URL(r.request().url());
    if(r.request().method()!=='GET'){writes.push(pathname);return r.abort()}
    if(pathname.endsWith('/review-a')){
      expect(searchParams.get('reader_view')).toBe('true');
      return r.fulfill({json:task('review-a',project.id)});
    }
    if(pathname.endsWith('/candidates')){
      expect(searchParams.get('limit')).toBe('24');
      const filter=searchParams.get('filter'),cursor=searchParams.get('cursor');
      reads.push([filter,cursor]);
      const items=filter==='failed'?[{...candidate(99),status:'failed',boxes:[],error:'候选生成失败'}]:
        Array.from({length:24},(_,i)=>candidate(Number(cursor)+i));
      return r.fulfill({json:{items,total:filter==='failed'?1:20000,
        next_cursor:filter==='failed'?null:String(Number(cursor)+24),review_revision:5,summary:{failed:1}}});
    }
    if(pathname.endsWith('/image-0'))return r.fulfill({json:{item:{...candidate(0),draft_revision:2,
      original_boxes:[{label:'original',x1:32,y1:32,x2:192,y2:240}]}}});
    if(pathname.endsWith('/image-99'))return r.fulfill({json:{item:{...candidate(99),status:'failed',boxes:[],
      error:'候选生成失败',error_stage:'inference',http_status:502}}});
    if(pathname.endsWith('/image-99/diagnostics')){
      reads.push(['diagnostics',null]);
      return r.fulfill({json:{image_id:'image-99',status:'available',diagnostics:{model_name:'隔离模型',latency_ms:0}}});
    }
    return r.abort();
  });
  await page.setViewportSize({width:1920,height:1080});
  await page.goto(route());
  const taskIdentity=page.locator('.review-heading').getByTitle('review-a',{exact:true});
  await expect(taskIdentity).toBeVisible();
  await expect(taskIdentity).toContainText('待人工审核');
  const cards=page.locator('.review-candidate');
  await expect(cards).toHaveCount(24);
  await expect(page.getByText('20000 张',{exact:true})).toBeVisible();
  expect(reads).toEqual([['all',null]]);
  expect(media.filter(path=>path.endsWith('/thumbnail')).length).toBeLessThanOrEqual(24);
  expect(media.filter(path=>path.endsWith('/content'))).toHaveLength(0);
  const queue=page.getByRole('region',{name:'候选队列'});
  await expect(queue).toBeVisible();
  await expect(page.getByRole('button',{name:'列表',exact:true})).toHaveCount(0);
  await expect(page.getByRole('button',{name:'网格',exact:true})).toHaveCount(0);
  expect(await queue.evaluate(node=>node.scrollHeight>node.clientHeight&&getComputedStyle(node).overflowY==='auto')).toBe(true);
  await page.getByRole('button',{name:'候选 0.jpg'}).click();
  const inspector=page.getByRole('complementary',{name:'当前图片检查'});
  await expect(inspector.getByText('草稿版本 2')).toBeVisible();
  await page.evaluate(()=>{
    const layer=document.createElement('div');
    layer.id='modal-shortcut-probe';
    layer.setAttribute('role','alertdialog');
    layer.setAttribute('aria-modal','true');
    layer.textContent='确认操作';
    document.body.append(layer);
    const event=new KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true,cancelable:true});
    document.body.dispatchEvent(event);
    layer.dataset.passthrough=String(!event.defaultPrevented);
  });
  await expect(page.locator('#modal-shortcut-probe')).toHaveAttribute('data-passthrough','true');
  await expect(inspector.getByText('草稿版本 2')).toBeVisible();
  await page.locator('#modal-shortcut-probe').evaluate(layer=>layer.remove());
  const canvas=page.getByRole('region',{name:'当前候选图像'});
  await expect(canvas.locator('svg rect')).toHaveCount(1);
  await expect.poll(()=>canvas.locator('img').evaluate(img=>img.naturalWidth)).toBeGreaterThan(0);
  await waitReviewThumbs(page);
  await uxSample(page,'ai-review-dense-candidates');
  await expect(inspector.locator('img')).toHaveCount(0);
  await inspector.getByRole('button',{name:'原始候选框'}).click();
  await expect(inspector.getByRole('list',{name:'候选框'})).toContainText('original');
  await inspector.getByRole('button',{name:'关闭检查'}).click();
  await page.getByRole('button',{name:'下一页'}).click();
  await expect(cards.first()).toContainText('候选 24.jpg');
  await page.getByRole('button',{name:'上一页'}).click();
  await expect(cards.first()).toContainText('候选 0.jpg');
  await page.getByRole('button',{name:/^失败/}).click();
  await expect(cards).toHaveCount(1);
  expect(reads).toEqual([['all',null],['all','24'],['all',null],['failed',null]]);

  for(const [width,height] of [[2560,1440],[1920,1080],[1366,768],[768,1024]]){
    await page.setViewportSize({width,height});
    await page.getByRole('button',{name:'候选 99.jpg'}).focus();
    await page.keyboard.press('Enter');
    await expect(page.getByRole('heading',{name:'当前图片检查'})).toBeFocused();
    await expect(page.getByText('502',{exact:true})).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    if(width!==768){
      expect(await page.locator('.review-columns').evaluate(el=>getComputedStyle(el).gridTemplateColumns.split(' ').length)).toBe(3);
      const widths=await page.locator('.review-columns').evaluate(el=>Array.from(el.children).map(child=>child.getBoundingClientRect().width));
      expect(widths[0]).toBeGreaterThanOrEqual(220);
      expect(widths[0]).toBeLessThanOrEqual(260);
      expect(widths[2]).toBeGreaterThanOrEqual(280);
      expect(widths[2]).toBeLessThanOrEqual(340);
      await waitReviewThumbs(page);
      await page.screenshot({path:`../test-results/vue-catalog/review-workspace-${width}.png`,animations:'disabled'});
      await page.getByRole('button',{name:'关闭检查'}).click();
    }
  }
  expect(reads.filter(([operation])=>operation==='diagnostics')).toHaveLength(0);
  await page.getByRole('button',{name:'读取诊断'}).click();
  await expect(page.getByText('隔离模型',{exact:true})).toBeVisible();
  await expect(page.getByText('0',{exact:true})).toBeVisible();
  expect(reads.filter(([operation])=>operation==='diagnostics')).toHaveLength(1);
  expect(writes).toEqual([]);
  await page.getByRole('button',{name:'关闭检查'}).click();
  await expect(page.getByText('其他入口',{exact:true})).toHaveCount(0);
  await expect(page.getByRole('link',{name:'完整审核工作台'})).toHaveCount(0);
});

test('原生审核拒绝错配身份，切项目与离页取消在途读取',async({page})=>{
  const {session}=await fixture(page);
  const candidateRequests=[];
  const pending=[];
  let pendingFreeze;
  await page.route('**/api/v60/projects/*/annotation-tasks/**',async r=>{
    const parts=new URL(r.request().url()).pathname.split('/');
    const projectId=parts[4],id=parts[6];
    if(parts.length===7)return r.fulfill({json:task(id,id==='wrong'?'foreign-project':projectId,
      id==='empty'?'FAILED':'AWAITING_CONFIRMATION')});
    if(parts[7]==='review-selection'){pendingFreeze=r;return}
    candidateRequests.push(id);
    if(id==='account'&&session.user.username!=='reviewer')return r.fulfill({json:{
      items:[candidate(session.user.username==='reviewer-two'?2:3)],total:1,next_cursor:null,review_revision:1,
    }});
    if(id==='empty')return r.fulfill({json:{items:[],total:0,next_cursor:null,review_revision:0,
      task_error:{code:'CANDIDATES_NOT_GENERATED',message:'尚未生成候选结果'}}});
    pending.push(r);
  });
  const navigate=async(target)=>page.evaluate(hash=>{location.hash=hash},target.split('#')[1]);
  await page.goto(route('wrong'));
  await expect(page.getByRole('alert')).toContainText('任务编号不一致');
  expect(candidateRequests).toEqual([]);
  await navigate(route('slow'));
  await expect.poll(()=>candidateRequests).toEqual(['slow']);
  const cancelled=page.waitForEvent('requestfailed',{predicate:r=>r.url().includes('/slow/candidates')});
  await navigate(route('empty',other.id));
  await cancelled;
  const emptyIdentity=page.locator('.review-heading').getByTitle('empty',{exact:true});
  await expect(emptyIdentity).toBeVisible();
  await expect(emptyIdentity).toContainText('失败');
  await expect(page.getByText('尚未生成候选结果')).toBeVisible();
  await expect(page.getByText('0 张',{exact:true})).toHaveCount(0);

  await navigate(route('leave',other.id));
  await expect.poll(()=>candidateRequests).toEqual(['slow','empty','leave']);
  const left=page.waitForEvent('requestfailed',{predicate:r=>r.url().includes('/leave/candidates')});
  await navigate('/app/#/unknown-path');
  await left;
  await Promise.allSettled(pending.map(r=>r.fulfill({json:{items:[candidate(1)]}})));
  await expect(page.getByText('页面不存在，请从侧栏选择业务入口。')).toBeVisible();
  await expect(page.locator('.review-candidate')).toHaveCount(0);

  await navigate(route('account'));
  await expect.poll(()=>candidateRequests.at(-1)).toBe('account');
  const accountCancelled=page.waitForEvent('requestfailed',{predicate:r=>r.url().includes('/account/candidates')});
  await page.evaluate(()=>{
    Object.defineProperty(document,'hidden',{value:true,configurable:true});
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await accountCancelled;
  session.user.username='reviewer-two';
  await page.evaluate(()=>{
    delete document.hidden;
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await expect(page.getByText('reviewer-two',{exact:true})).toBeVisible();
  await expect(page.locator('.review-candidate')).toHaveCount(1);
  await expect(page.getByRole('button',{name:'候选 2.jpg'})).toBeVisible();

  await page.getByRole('button',{name:'选择全部筛选结果'}).click();
  await expect.poll(()=>!!pendingFreeze).toBe(true);
  const freezeCancelled=page.waitForEvent('requestfailed',{predicate:r=>r.url().endsWith('/review-selection')});
  await page.evaluate(()=>{
    Object.defineProperty(document,'hidden',{value:true,configurable:true});
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await freezeCancelled;
  session.user.username='reviewer-three';
  await page.evaluate(()=>{
    delete document.hidden;
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await pendingFreeze.fulfill({json:{selection_id:'a'.repeat(32),filter:'all',purpose:'gt',
    review_revision:1,filtered_total:1,count:1,reasons:{}}}).catch(()=>{});
  await expect(page.getByText('reviewer-three',{exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'候选 3.jpg'})).toBeVisible();
  // Switching account drops the in-flight freeze instead of showing a zero-count selection surface.
  await expect(page.locator('.review-selection').getByText(/已选 \d+ 张/)).toHaveCount(0);
  await expect(page.getByText(/可操作 1 张/)).toHaveCount(0);
});

test('正式入库仅接受有权威策略的有界显式范围',async({page})=>{
  const {session}=await fixture(page);
  const rows=Array.from({length:101},(_,index)=>({...candidate(index),review_state:'active'}));
  // Current page is selectable, but detail for the first image fails the batch preflight.
  const writes=[];
  await page.route('**/api/v12/projects/*/labels',route=>route.fulfill({json:{items:[{code:'person',class_id:0}]}}));
  await page.route('**/api/v60/projects/*/annotation-tasks/**',route=>{
    const url=new URL(route.request().url());
    const tail=url.pathname.split('/').slice(6);
    if(route.request().method()!=='GET'){writes.push(url.pathname);return route.abort()}
    if(tail.length===1){
      const payload=task(tail[0],url.pathname.split('/')[4]);
      if(tail[0]!=='unknown-policy')payload.task.review_scope_policy=
        tail[0]==='per-image'?'per_image_required':'task_uniform_legacy';
      return route.fulfill({json:payload});
    }
    if(tail.length===3){
      const index=Number(tail[2].split('-').at(-1));
      return route.fulfill({json:{review_revision:1,item:{...rows[index],
        manual_review_required:index===0,draft_revision:1,draft:{auto_resolution:index===0,actor:'reviewer'},
      }}});
    }
    const start=Number(url.searchParams.get('cursor')||0);
    return route.fulfill({json:{items:rows.slice(start,start+24),total:rows.length,
      next_cursor:start+24<rows.length?String(start+24):null,review_revision:1,summary:{}}});
  });
  const controls=page.getByRole('region',{name:'候选选择'});
  const formal=controls.getByRole('button',{name:/^正式入库已选/});
  for(const id of ['unknown-policy','per-image']){
    await page.goto(route(id));
    await controls.getByRole('button',{name:'选择本页'}).click();
    await expect(formal).toBeDisabled();
  }
  await page.goto(route('bounded-formal'));
  await page.getByRole('checkbox',{name:'选择 候选 0.jpg',exact:true}).check();
  await page.getByRole('checkbox',{name:'选择 候选 1.jpg',exact:true}).check();
  await formal.click();
  await expect(controls).toContainText('整批未提交');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  for(let pageIndex=0;pageIndex<5;pageIndex++){
    await controls.getByRole('button',{name:'选择本页'}).click();
    if(pageIndex<4)await page.getByRole('button',{name:'下一页'}).click();
  }
  await expect(formal).toHaveText('正式入库已选 101 张');
  await expect(formal).toBeDisabled();
  await page.evaluate(async ({projectId,taskId})=>{
    const actorKey=JSON.stringify(['local','reviewer']);
    const scope={actorKey,projectId,taskId};
    const key='ai-review-formal:v1:'+JSON.stringify([actorKey,projectId,taskId]);
    const body={commit:true,commit_selected:true,single_candidate:false,accept_unmentioned:false,
      reject_unmentioned:false,label_mapping:{},review_revision:1,request_id:'formal-scope-fixture-001',
      decisions:[{image_id:'image-0',accepted:true}]};
    const bytes=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(JSON.stringify([key,body])));
    const digest=Array.from(new Uint8Array(bytes),b=>b.toString(16).padStart(2,'0')).join('');
    localStorage.setItem(key,JSON.stringify({scope,body,digest}));
  },{projectId:project.id,taskId:'bounded-formal'});
  const recover=controls.getByRole('button',{name:'核验原入库请求'});
  await page.reload();
  await expect(recover).toBeVisible();
  await page.goto(route('bounded-formal',other.id));
  await expect(controls.getByRole('button',{name:'选择本页'})).toBeEnabled();
  await expect(recover).toHaveCount(0);
  session.user.username='another-reviewer';
  await page.goto(route('bounded-formal'));
  await page.reload();
  await expect(page.getByText('another-reviewer',{exact:true})).toBeVisible();
  await expect(controls.getByRole('button',{name:'选择本页'})).toBeEnabled();
  await expect(recover).toHaveCount(0);
  expect(writes).toEqual([]);
});

test('迟到的结束整批回执不能污染已切换的任务',async({page})=>{
  await fixture(page);
  const state={task:'review-a'};
  let release;
  const held=new Promise(resolve=>{release=resolve});
  const finishBodies=[];
  await page.route('**/api/v60/projects/*/annotation-tasks/**',async r=>{
    const {pathname}=new URL(r.request().url()),method=r.request().method();
    if(method==='GET'&&pathname.endsWith('/'+state.task))return r.fulfill({json:task(state.task,project.id)});
    if(method==='GET'&&pathname.endsWith('/candidates'))return r.fulfill({json:{items:[candidate(0)],total:1,next_cursor:null,review_revision:1,summary:{remaining_reviewable:1}}});
    if(method==='POST'&&pathname.endsWith('/decisions')){
      finishBodies.push(r.request().postDataJSON());
      await held;
      return r.fulfill({json:{ok:true,queued_for_commit:false,applied_images:1,boxes_added:1,
        task:{id:'review-a',project_id:project.id,status:'SUCCEEDED'}}});
    }
    if(method==='GET'&&pathname.includes('/candidates/image-0'))return r.fulfill({json:{item:candidate(0),review_revision:1}});
    return r.fulfill({json:{ok:true}});
  });
  await page.goto(route('review-a'));
  await expect(page.locator('.review-heading').getByTitle('review-a')).toBeVisible();
  await page.getByRole('button',{name:'结束整批',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'结束本批审核'});
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button',{name:'确认结束整批',exact:true}).click();
  await expect.poll(()=>finishBodies.length).toBe(1);
  state.task='review-b';
  await page.evaluate(()=>{location.hash='#/projects/review-project/ai/tasks/review-b/review'});
  await expect(page.locator('.review-heading').getByTitle('review-b')).toBeVisible();
  release();
  await page.waitForTimeout(150);
  await expect(page.locator('.review-heading').getByTitle('review-b')).toBeVisible();
  await expect(page.getByText(/整批已结束/)).toHaveCount(0);
  expect(finishBodies[0].reject_unmentioned).toBe(true);
});

test('结束整批回执 404 只允许同一请求编号重试',async({page})=>{
  await fixture(page);
  const posts=[];
  await page.route('**/api/v60/projects/*/annotation-tasks/**',async r=>{
    const {pathname}=new URL(r.request().url()),method=r.request().method();
    if(method==='GET'&&pathname.endsWith('/review-missing'))return r.fulfill({json:task('review-missing',project.id)});
    if(method==='GET'&&pathname.endsWith('/candidates'))return r.fulfill({json:{items:[candidate(0)],total:1,next_cursor:null,review_revision:1,summary:{remaining_reviewable:1}}});
    if(method==='GET'&&pathname.includes('/candidates/image-0'))return r.fulfill({json:{item:candidate(0),review_revision:1}});
    if(method==='GET'&&pathname.includes('/decisions/by-request/'))return r.fulfill({status:404,json:{detail:'尚无该审核操作的持久回执'}});
    if(method==='POST'&&pathname.endsWith('/decisions')){
      posts.push(r.request().postDataJSON());
      if(posts.length===1)return r.abort('failed');
      return r.fulfill({json:{ok:true,queued_for_commit:false,applied_images:0,boxes_added:0,
        task:{id:'review-missing',project_id:project.id,status:'SUCCEEDED'}}});
    }
    return r.fulfill({json:{ok:true}});
  });
  await page.goto(route('review-missing'));
  await page.getByRole('button',{name:'结束整批',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'结束本批审核'});
  await dialog.getByRole('button',{name:'确认结束整批',exact:true}).click();
  await expect(page.getByText(/提交结果未确认/)).toBeVisible();
  expect(posts).toHaveLength(1);
  await page.getByRole('button',{name:'核验原操作',exact:true}).click();
  const retry=page.getByRole('button',{name:'重试原提交（同编号）',exact:true});
  await expect(retry).toBeVisible();
  await retry.click();
  await expect(page.getByText(/整批已结束/)).toBeVisible();
  expect(posts).toHaveLength(2);
  expect(posts[1].request_id).toBe(posts[0].request_id);
});

test('缺少跨标签锁时提前禁用结束整批',async({page})=>{
  await page.addInitScript(()=>{
    try{Object.defineProperty(Navigator.prototype,'locks',{value:undefined,configurable:true})}catch{}
  });
  await fixture(page);
  await page.route('**/api/v60/projects/*/annotation-tasks/**',r=>{
    const {pathname}=new URL(r.request().url());
    if(pathname.endsWith('/review-no-lock'))return r.fulfill({json:task('review-no-lock',project.id)});
    if(pathname.endsWith('/candidates'))return r.fulfill({json:{items:[candidate(0)],total:1,next_cursor:null,review_revision:1,summary:{remaining_reviewable:1}}});
    if(pathname.includes('/candidates/image-0'))return r.fulfill({json:{item:candidate(0),review_revision:1}});
    return r.fulfill({json:{ok:true}});
  });
  await page.goto(route('review-no-lock'));
  await expect(page.getByRole('button',{name:'结束整批',exact:true})).toBeDisabled();
  await expect(page.getByText(/不支持跨标签恢复锁/)).toBeVisible();
});

test('原生审核仅在 returnTo 为同源业务路径时显示返回来源',async({page})=>{
  await fixture(page);
  await page.route('**/api/v60/projects/*/annotation-tasks/**',r=>{
    const {pathname}=new URL(r.request().url());
    if(pathname.endsWith('/review-return'))return r.fulfill({json:task('review-return',project.id)});
    if(pathname.endsWith('/candidates'))return r.fulfill({json:{items:[candidate(0)],total:1,next_cursor:null,review_revision:1,summary:{remaining_reviewable:1}}});
    if(pathname.includes('/candidates/image-0'))return r.fulfill({json:{item:candidate(0),review_revision:1}});
    return r.fulfill({json:{ok:true}});
  });
  const valid='/legacy/workbench?page=%E6%A0%87%E6%B3%A8&project_id=review-project';
  await page.goto(`${route('review-return')}?returnTo=${encodeURIComponent(valid)}`);
  await page.getByRole('button',{name:'更多兼容入口',exact:true}).click();
  await expect(page.getByRole('link',{name:/返回旧版/})).toHaveAttribute('href',valid);
  for(const bad of ['//evil.example/x','https://evil.example/x','/api/v60/projects/review-project','/app/#/projects/review-project']){
    await page.goto(`${route('review-return')}?returnTo=${encodeURIComponent(bad)}`);
    await expect(page.getByRole('button',{name:'更多兼容入口',exact:true})).toHaveCount(0);
  }
});
