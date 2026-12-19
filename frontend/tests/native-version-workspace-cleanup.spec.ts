import {test,expect,type Page} from '@playwright/test';
import {resolve} from 'node:path';

type FixtureState={mode:'eligible'|'blocked'|'timeout';done:boolean;gets:number;posts:any[]};

async function installVersionFixture(page:Page,state:FixtureState){
 const project='p',algorithm='a',version='v';
 const workspace=`/api/v62/projects/${project}/training-tasks/algorithms/${algorithm}/versions/${version}/workspace`;
 const versionRow={id:version,algorithm_id:algorithm,version_name:'版本 V1',version_no:'1.0.0',
  training_status:'SUCCEEDED',framework:'ultralytics',source_type:'LOCAL',has_model:true,training_job_id:'t',
  metrics:{map50:0.75},artifact_verified:true};
 const algorithmRow={id:algorithm,name:'隔离训练算法',remark:'',industry:'工业',algorithm_type:'yolo_ultralytics',
  source_type:'local',editable:true,current_version_id:version,version_count:1,version_name:'版本 V1'};
 const preview=(done=false)=>({
  ok:true,project_id:project,algorithm_id:algorithm,version_id:version,task_id:'t',attempt:1,snapshot_id:'a'.repeat(64),
  eligible:state.mode==='blocked'&&!done?false:true,
  blockers:state.mode==='blocked'&&!done?['ACTIVE_CONSUMER','RECOVERY_DEPENDENCY']:[],
  reason_details:state.mode==='blocked'&&!done?{ACTIVE_CONSUMER:'仍被活动任务引用',RECOVERY_DEPENDENCY:'仍存在恢复依赖'}:{},
  temporary_logical_bytes:done?0:2048,physical_space_released:null,scope:'task_work_bundle_only',
  known_result:done?{status:'deleted',deleted_logical_bytes:2048,candidate_logical_bytes:2048,physical_space_released:null}:null,
  workspace:{eligible:true,blockers:[],task_id:'t'},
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
   return route.fulfill({json:preview(state.done)});
  }
  if(path===workspace+'/cleanup'&&method==='POST'){
   state.posts.push(route.request().postDataJSON());
   if(state.mode==='timeout')return route.fulfill({status:503,json:{detail:'服务端暂未确认'}});
   if(state.mode==='blocked')return route.fulfill({status:409,json:{detail:'protected'}});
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
