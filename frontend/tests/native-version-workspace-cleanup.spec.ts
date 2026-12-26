import {test,expect,type Page} from '@playwright/test';
import {resolve} from 'node:path';
import {versionWorkspaceCleanupKey} from '../src/api/version-workspace-cleanup-journal';

type FixtureState={mode:'eligible'|'blocked'|'timeout'|'deny';done:boolean;gets:number;posts:any[];
 taskId?:string;attempt?:number;snapshotId?:string;knownStatus?:'deleted'|'already_clean';getStatus?:number;
 nestedStatus?:'deleted'|'already_clean'};

async function installVersionFixture(page:Page,state:FixtureState){
 const project='p',algorithm='a',version='v';
 const workspace=`/api/v62/projects/${project}/training-tasks/algorithms/${algorithm}/versions/${version}/workspace`;
 const versionRow={id:version,algorithm_id:algorithm,version_name:'版本 V1',version_no:'1.0.0',
  training_status:'SUCCEEDED',framework:'ultralytics',source_type:'LOCAL',has_model:true,training_job_id:'t',
  metrics:{map50:0.75},artifact_verified:true};
 const algorithmRow={id:algorithm,name:'隔离训练算法',remark:'',industry:'工业',algorithm_type:'yolo_ultralytics',
  source_type:'local',editable:true,current_version_id:version,version_count:1,version_name:'版本 V1'};
 const preview=(done=false)=>({
  ok:true,project_id:project,algorithm_id:algorithm,version_id:version,task_id:state.taskId||'t',attempt:state.attempt??1,
  snapshot_id:state.snapshotId||'a'.repeat(64),
  eligible:state.mode==='blocked'&&!done?false:true,
  blockers:state.mode==='blocked'&&!done?['ACTIVE_CONSUMER','RECOVERY_DEPENDENCY']:[],
  reason_details:state.mode==='blocked'&&!done?{ACTIVE_CONSUMER:'仍被活动任务引用',RECOVERY_DEPENDENCY:'仍存在恢复依赖'}:{},
  temporary_logical_bytes:done?0:2048,physical_space_released:null,scope:'task_work_bundle_only',
  known_result:done?({status:state.knownStatus||'deleted',deleted_logical_bytes:2048,candidate_logical_bytes:2048,physical_space_released:null}):null,
  workspace:{eligible:true,blockers:[],task_id:state.taskId||'t',...(state.nestedStatus?{status:state.nestedStatus}:{})},
 });
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.css')?'text/css':name.endsWith('.js')?'text/javascript':'text/html'});
 });
 await page.route('**/api/**',async route=>{
  const url=new URL(route.request().url()),path=url.pathname,method=route.request().method();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.592'}});
  if(path==='/api/projects')return route.fulfill({json:[{id:project,name:'隔离项目'}]});
  if(path===workspace){
   state.gets++;
   if(state.getStatus)return route.fulfill({status:state.getStatus,json:{detail:'权威回执暂不可用'}});
   return route.fulfill({json:preview(state.done)});
  }
  if(path===workspace+'/cleanup'&&method==='POST'){
   state.posts.push(route.request().postDataJSON());
   if(state.mode==='timeout')return route.fulfill({status:503,json:{detail:'服务端暂未确认'}});
   if(state.mode==='blocked'||state.mode==='deny')return route.fulfill({status:409,json:{detail:'protected'}});
   state.done=true;
   return route.fulfill({json:preview(true)});
  }
  if(path.includes('/external-weights'))return route.fulfill({json:{ok:true,items:[]}});
  if(path.includes('/version-states'))return route.fulfill({json:{ok:true,current:null,latest:null,latest_trainable:null,latest_pretrained:null}});
  const root=`/api/v12/projects/${project}/algorithms`;
  if(path===root)return route.fulfill({json:{ok:true,project_id:project,items:[algorithmRow],total:1,page:1,page_size:20,filter_options:{}}});
  if(path===root+'/'+algorithm){
   if(url.searchParams.has('version_id'))return route.fulfill({json:{ok:true,project_id:project,algorithm_id:algorithm,algorithm:algorithmRow,
    version:versionRow,artifacts:{items:[],total:0,truncated:false},items:[],total:0,page:1,page_size:20}});
   return route.fulfill({json:{ok:true,project_id:project,algorithm:algorithmRow,items:[versionRow],total:1,page:1,page_size:20,latest_created_version:versionRow}});
  }
  throw new Error('Unexpected request '+path);
 });
}

test('version detail cleanup previews only on open, confirms once and reads back the authoritative deleted receipt',async({page})=>{
 const state:FixtureState={mode:'eligible',done:false,gets:0,posts:[]};
 await installVersionFixture(page,state);
 await page.goto('/app/#/projects/p/algorithms?algorithm=a&version=v');
 const detail=page.getByRole('dialog',{name:'模型版本详情',exact:true});
 await expect(detail).toBeVisible();
 await expect(detail.getByRole('button',{name:'清理训练副本',exact:true})).toBeVisible();
 expect(state.gets).toBe(0);
 await detail.getByRole('button',{name:'清理训练副本',exact:true}).click();
 const cleanup=page.getByRole('dialog',{name:'清理训练副本',exact:true});
 await expect(cleanup).toBeVisible();
 await expect(cleanup).toContainText('预检结果：可清理');
 await expect(cleanup).toContainText('原训练任务：t');
 await expect(cleanup).toContainText('可回收范围：仅训练临时副本 work/bundle');
 await expect(cleanup).toContainText('临时副本逻辑大小：2.0 KB');
 await expect(cleanup).toContainText('物理释放量：未提供（不以逻辑大小代替）');
 expect(state.gets).toBe(1);expect(state.posts).toHaveLength(0);
 await expect(detail.getByRole('button',{name:'关闭',exact:true})).toBeDisabled();
 await cleanup.getByRole('button',{name:'确认清理训练副本',exact:true}).dblclick();
 await expect(cleanup).toContainText('已回收训练临时副本：逻辑 2.0 KB');
 expect(state.posts).toHaveLength(1);
 expect(state.posts[0]).toEqual({confirm:'release_training_workspace',attempt:1,snapshot_id:'a'.repeat(64)});
 expect(state.gets).toBe(2);
 await expect(cleanup.getByRole('button',{name:'确认清理训练副本',exact:true})).toBeDisabled();
 await expect(detail.getByRole('button',{name:'关闭',exact:true})).toBeDisabled();
 await cleanup.getByRole('button',{name:'关闭',exact:true}).click();
 await expect(cleanup).toBeHidden();
 await expect(detail.getByRole('button',{name:'关闭',exact:true})).toBeEnabled();

 state.mode='blocked';state.done=false;state.posts.length=0;
 await detail.getByRole('button',{name:'清理训练副本',exact:true}).click();
 await expect(cleanup).toBeVisible();
 await expect(cleanup).toContainText('预检结果：不可清理');
 await expect(cleanup).toContainText('仍被活动任务引用（ACTIVE_CONSUMER）');
 await expect(cleanup.getByRole('button',{name:'确认清理训练副本',exact:true})).toBeDisabled();
 expect(state.posts).toHaveLength(0);
 await cleanup.getByRole('button',{name:'关闭',exact:true}).click();
});

test('version cleanup timeout and unknown readback uses GET only on the original scope until authoritative result appears',async({page})=>{
 const state:FixtureState={mode:'timeout',done:false,gets:0,posts:[]};
 await installVersionFixture(page,state);
 await page.goto('/app/#/projects/p/algorithms?algorithm=a&version=v');
 const detail=page.getByRole('dialog',{name:'模型版本详情',exact:true});
 await expect(detail).toBeVisible();
 await detail.getByRole('button',{name:'清理训练副本',exact:true}).click();
 const cleanup=page.getByRole('dialog',{name:'清理训练副本',exact:true});
 await expect(cleanup).toContainText('预检结果：可清理');
 await cleanup.getByRole('button',{name:'确认清理训练副本',exact:true}).click();
 await expect(cleanup).toContainText('清理结果待核对');
 await expect(cleanup.getByRole('button',{name:'核对原范围结果',exact:true})).toBeVisible();
 await expect(cleanup.getByRole('button',{name:'确认清理训练副本',exact:true})).toBeDisabled();
 expect(state.posts).toHaveLength(1);expect(state.gets).toBe(2);
 state.done=true;
 await cleanup.getByRole('button',{name:'核对原范围结果',exact:true}).click();
 await expect(cleanup).toContainText('已回收训练临时副本：逻辑 2.0 KB');
 await expect(cleanup.getByRole('button',{name:'核对原范围结果',exact:true})).toHaveCount(0);
 expect(state.posts).toHaveLength(1);expect(state.gets).toBe(3);
});

test('unknown cleanup intent survives closing, reopening and reload with POST still once until original-scope terminal proof',async({page})=>{
 const state:FixtureState={mode:'timeout',done:false,gets:0,posts:[]};
 await installVersionFixture(page,state);
 await page.goto('/app/#/projects/p/algorithms?algorithm=a&version=v');
 const detail=page.getByRole('dialog',{name:'模型版本详情',exact:true});
 await expect(detail).toBeVisible();
 const openButton=detail.getByRole('button',{name:'清理训练副本',exact:true});
 await openButton.click();
 const cleanup=page.getByRole('dialog',{name:'清理训练副本',exact:true});
 const confirm=cleanup.getByRole('button',{name:'确认清理训练副本',exact:true});
 await expect(confirm).toBeEnabled();
 await confirm.click();
 await expect(cleanup).toContainText('清理结果待核对');
 expect(state.posts).toHaveLength(1);expect(state.gets).toBe(2);
 expect(await page.evaluate(()=>Object.keys(localStorage).filter(key=>key.startsWith('version-workspace-cleanup-v1:')))).toHaveLength(1);
 await cleanup.getByRole('button',{name:'关闭',exact:true}).click();
 await expect(cleanup).toBeHidden();
 await openButton.click();
 await expect(cleanup).toBeVisible();
 await expect(cleanup).toContainText('待核对');
 await expect(confirm).toBeDisabled();
 expect(state.posts).toHaveLength(1);expect(state.gets).toBe(3);
 await cleanup.getByRole('button',{name:'关闭',exact:true}).click();
 await page.reload();
 await expect(detail).toBeVisible();
 await openButton.click();
 await expect(cleanup).toBeVisible();
 await expect(cleanup).toContainText('待核对');
 await expect(confirm).toBeDisabled();
 await expect(cleanup.getByRole('button',{name:'核对原范围结果',exact:true})).toBeVisible();
 expect(state.posts).toHaveLength(1);expect(state.gets).toBe(4);
 state.done=true;state.knownStatus='already_clean';
 await cleanup.getByRole('button',{name:'核对原范围结果',exact:true}).click();
 await expect(cleanup).toContainText('没有待回收的训练临时副本');
 await expect(confirm).toBeDisabled();
 expect(state.posts).toHaveLength(1);expect(state.gets).toBe(5);
 expect(await page.evaluate(()=>Object.keys(localStorage).filter(key=>key.startsWith('version-workspace-cleanup-v1:')))).toHaveLength(0);
});

test('pending cleanup GET identity drift keeps the original intent unconfirmed and never resubmits',async({page})=>{
 const state:FixtureState={mode:'timeout',done:false,gets:0,posts:[]};
 await installVersionFixture(page,state);
 await page.goto('/app/#/projects/p/algorithms?algorithm=a&version=v');
 const detail=page.getByRole('dialog',{name:'模型版本详情',exact:true});
 await expect(detail).toBeVisible();
 await detail.getByRole('button',{name:'清理训练副本',exact:true}).click();
 const cleanup=page.getByRole('dialog',{name:'清理训练副本',exact:true});
 const confirm=cleanup.getByRole('button',{name:'确认清理训练副本',exact:true});
 await confirm.click();
 await expect(cleanup).toContainText('清理结果待核对');
 const check=cleanup.getByRole('button',{name:'核对原范围结果',exact:true});
 const expectDrift=async()=>{
  await expect(cleanup).toContainText('原预检身份已变化');
  await expect(cleanup).toContainText('预检结果：不可清理');
  await expect(confirm).toBeDisabled();
  await expect(check).toBeVisible();
  expect(state.posts).toHaveLength(1);
  expect(await page.evaluate(key=>localStorage.getItem(key)!==null,versionWorkspaceCleanupKey(JSON.stringify(['','tester']),'p','a','v'))).toBe(true);
 };
 const gets=state.gets;
 state.taskId='other-task';await check.click();await expectDrift();expect(state.gets).toBe(gets+1);
 state.taskId='t';state.attempt=2;await check.click();await expectDrift();expect(state.gets).toBe(gets+2);
 state.attempt=1;state.snapshotId='b'.repeat(64);await check.click();await expectDrift();expect(state.gets).toBe(gets+3);
 state.snapshotId='a'.repeat(64);state.done=true;await check.click();
 await expect(cleanup).toContainText('已回收训练临时副本：逻辑 2.0 KB');
 await expect(confirm).toBeDisabled();
 expect(state.posts).toHaveLength(1);expect(state.gets).toBe(gets+4);
});

test('only the current actor, project and version can restore or display a cleanup intent',async({page})=>{
 const state:FixtureState={mode:'eligible',done:false,gets:0,posts:[]};
 await installVersionFixture(page,state);
 const key=(actor:string,project:string,version:string)=>versionWorkspaceCleanupKey(JSON.stringify(['',actor]),project,'a',version);
 const intents=[[key('other','p','v'),{version:1,actor_key:JSON.stringify(['','other']),project_id:'p',algorithm_id:'a',version_id:'v',
   task_id:'other-actor-task',attempt:1,snapshot_id:'c'.repeat(64),created_at:1}],
  [key('tester','q','v'),{version:1,actor_key:JSON.stringify(['','tester']),project_id:'q',algorithm_id:'a',version_id:'v',
   task_id:'other-project-task',attempt:1,snapshot_id:'d'.repeat(64),created_at:1}],
  [key('tester','p','other-version'),{version:1,actor_key:JSON.stringify(['','tester']),project_id:'p',algorithm_id:'a',version_id:'other-version',
   task_id:'other-version-task',attempt:1,snapshot_id:'e'.repeat(64),created_at:1}]] as const;
 await page.addInitScript(values=>{for(const [storageKey,value] of values)localStorage.setItem(storageKey,JSON.stringify(value))},intents);
 await page.goto('/app/#/projects/p/algorithms?algorithm=a&version=v');
 const detail=page.getByRole('dialog',{name:'模型版本详情',exact:true});
 await expect(detail).toBeVisible();
 await detail.getByRole('button',{name:'清理训练副本',exact:true}).click();
 const cleanup=page.getByRole('dialog',{name:'清理训练副本',exact:true});
 await expect(cleanup).toContainText('预检结果：可清理');
 await expect(cleanup).toContainText('原训练任务：t');
 await expect(cleanup).not.toContainText('待核对');
 await expect(cleanup).not.toContainText('other-actor-task');
 await expect(cleanup.getByRole('button',{name:'确认清理训练副本',exact:true})).toBeEnabled();
 expect(state.posts).toHaveLength(0);expect(state.gets).toBe(1);
 expect(await page.evaluate(()=>Object.keys(localStorage).filter(key=>key.startsWith('version-workspace-cleanup-v1:')))).toHaveLength(3);
 await cleanup.getByRole('button',{name:'关闭',exact:true}).click();
 await expect(cleanup).toBeHidden();
});

test('deterministic cleanup rejection clears its write intent and shows the cause',async({page})=>{
 const state:FixtureState={mode:'deny',done:false,gets:0,posts:[]};
 await installVersionFixture(page,state);
 await page.goto('/app/#/projects/p/algorithms?algorithm=a&version=v');
 const detail=page.getByRole('dialog',{name:'模型版本详情',exact:true});
 await expect(detail).toBeVisible();
 await detail.getByRole('button',{name:'清理训练副本',exact:true}).click();
 const cleanup=page.getByRole('dialog',{name:'清理训练副本',exact:true});
 await cleanup.getByRole('button',{name:'确认清理训练副本',exact:true}).click();
 await expect(cleanup).toContainText('protected');
 await expect(cleanup.getByRole('button',{name:'确认清理训练副本',exact:true})).toBeEnabled();
 expect(state.posts).toHaveLength(1);
 expect(await page.evaluate(()=>Object.keys(localStorage).filter(key=>key.startsWith('version-workspace-cleanup-v1:')))).toHaveLength(0);
});

test('cleanup intent storage failure blocks the POST and shows the boundary',async({page})=>{
 const state:FixtureState={mode:'eligible',done:false,gets:0,posts:[]};
 await installVersionFixture(page,state);
 await page.goto('/app/#/projects/p/algorithms?algorithm=a&version=v');
 const detail=page.getByRole('dialog',{name:'模型版本详情',exact:true});
 await expect(detail).toBeVisible();
 await detail.getByRole('button',{name:'清理训练副本',exact:true}).click();
 const cleanup=page.getByRole('dialog',{name:'清理训练副本',exact:true});
 const confirm=cleanup.getByRole('button',{name:'确认清理训练副本',exact:true});
 await expect(confirm).toBeEnabled();
 await page.evaluate(()=>{
  const original=Storage.prototype.setItem;
  Storage.prototype.setItem=function(key:string,value:string){
   if(key.startsWith('version-workspace-cleanup-v1:')){
    Storage.prototype.setItem=original;throw new DOMException('Storage unavailable','QuotaExceededError');
   }
   return original.call(this,key,value);
  };
 });
 await confirm.click();
 await expect(cleanup).toContainText('无法保存本次清理操作身份，未发送清理请求');
 expect(state.posts).toHaveLength(0);expect(state.gets).toBe(1);
 expect(await page.evaluate(()=>Object.keys(localStorage).filter(key=>key.startsWith('version-workspace-cleanup-v1:')))).toHaveLength(0);
});

test('pending cleanup GET failure stays unconfirmed until the same scope later proves a terminal result',async({page})=>{
 const state:FixtureState={mode:'timeout',done:false,gets:0,posts:[]};
 await installVersionFixture(page,state);
 await page.goto('/app/#/projects/p/algorithms?algorithm=a&version=v');
 const detail=page.getByRole('dialog',{name:'模型版本详情',exact:true});
 await expect(detail).toBeVisible();
 await detail.getByRole('button',{name:'清理训练副本',exact:true}).click();
 const cleanup=page.getByRole('dialog',{name:'清理训练副本',exact:true});
 const confirm=cleanup.getByRole('button',{name:'确认清理训练副本',exact:true});
 await confirm.click();
 await expect(cleanup).toContainText('清理结果待核对');
 const check=cleanup.getByRole('button',{name:'核对原范围结果',exact:true});
 state.getStatus=503;
 await check.click();
 await expect(cleanup).toContainText('待核对：暂未读取到原版本范围的权威结果');
 await expect(confirm).toBeDisabled();
 await expect(check).toBeVisible();
 expect(state.posts).toHaveLength(1);expect(state.gets).toBe(3);
 expect(await page.evaluate(()=>Object.keys(localStorage).filter(key=>key.startsWith('version-workspace-cleanup-v1:')))).toHaveLength(1);
 state.getStatus=undefined;state.done=true;
 await check.click();
 await expect(cleanup).toContainText('已回收训练临时副本：逻辑 2.0 KB');
 await expect(confirm).toBeDisabled();
 expect(state.posts).toHaveLength(1);expect(state.gets).toBe(4);
});

test('nested workspace terminal status without an authoritative GET receipt stays pending and POSTs only once until real terminal proof',async({page})=>{
 const state:FixtureState={mode:'timeout',done:false,gets:0,posts:[]};
 await installVersionFixture(page,state);
 await page.goto('/app/#/projects/p/algorithms?algorithm=a&version=v');
 const detail=page.getByRole('dialog',{name:'模型版本详情',exact:true});
 await expect(detail).toBeVisible();
 await detail.getByRole('button',{name:'清理训练副本',exact:true}).click();
 const cleanup=page.getByRole('dialog',{name:'清理训练副本',exact:true});
 const confirm=cleanup.getByRole('button',{name:'确认清理训练副本',exact:true});
 await confirm.click();
 await expect(cleanup).toContainText('清理结果待核对');
 expect(state.posts).toHaveLength(1);expect(state.gets).toBe(2);
 state.nestedStatus='already_clean';
 await cleanup.getByRole('button',{name:'核对原范围结果',exact:true}).click();
 await expect(cleanup).toContainText('待核对');
 await expect(cleanup).not.toContainText('没有待回收的训练临时副本');
 await expect(confirm).toBeDisabled();
 expect(state.posts).toHaveLength(1);expect(state.gets).toBe(3);
 expect(await page.evaluate(()=>Object.keys(localStorage).filter(key=>key.startsWith('version-workspace-cleanup-v1:')))).toHaveLength(1);
 state.done=true;state.nestedStatus='deleted';
 await cleanup.getByRole('button',{name:'核对原范围结果',exact:true}).click();
 await expect(cleanup).toContainText('已回收训练临时副本：逻辑 2.0 KB');
 await expect(confirm).toBeDisabled();
 expect(state.posts).toHaveLength(1);expect(state.gets).toBe(4);
 expect(await page.evaluate(()=>Object.keys(localStorage).filter(key=>key.startsWith('version-workspace-cleanup-v1:')))).toHaveLength(0);
});
