import {expect,test,type Page} from '@playwright/test';
import {mkdirSync} from 'node:fs';
import {resolve} from 'node:path';

type Failure={source?:string;resource_id?:string;node_id?:string;code?:string;message:string};
async function openEnvironment(page:Page,reply:(query:any,index:number)=>Failure[]|null){
 const queries:any[]=[];const writes:string[]=[];
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',async route=>{
  const request=route.request(),path=new URL(request.url()).pathname,method=request.method();
  if(method!=='GET'&&!path.includes('/conversion-environment/discover'))writes.push(method+' '+path);
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path.startsWith('/api/v66/projects/p/conversion-environment/discover')){
   const query=request.postDataJSON();queries.push(query);
   const failures=reply(query,queries.length-1);
   const echo={mode:query.mode??null,kind:query.kind??'',sdk_version:query.sdk_version??'',source:query.source??'',chip:query.chip??'',precision:query.precision??'',resource_id:query.resource_id??'',node_id:query.node_id??'',environment_id:query.environment_id??'',live_remote:query.live_remote??false,limit:query.limit??100,offset:query.offset??0};
   return route.fulfill({json:{ok:true,read_only:true,project_id:'p',observed_at:'2026-12-25T00:00:00Z',query:echo,total:0,matched:0,
    counts:{available:0,checking:0,not_checked:0,expired:0,unavailable:0},items:[],failures:failures||[],target_notices:[],
    scope:{resources_snapshot:failures?.some(f=>f.code==='resource_snapshot_unreadable'||f.code==='invalid_snapshot')?'unavailable':'read',agent_registry:'not_requested',local_runtime:'not_requested',configured_python:'not_requested',configured_containers:'not_requested',live_remote:'not_requested'},
    page:{limit:echo.limit,offset:echo.offset,returned:0,has_more:false}}});
  }
  if(path==='/api/v39/deploy/resources'&&method==='GET')return route.fulfill({json:{ok:true,items:[]}});
  return route.fulfill({json:{ok:true,items:[]}});
 });
 await page.goto('/app/#/projects/p/conversion-environment');
 const panel=page.getByLabel('转换环境只读发现');
 await expect(panel.getByRole('button',{name:'读取环境信息',exact:true})).toBeVisible();
 return {panel,queries,writes};
}

test('repeated source-wide retries stay singular and recovery clears only the retried source-wide failure',async({page})=>{
 const {panel,queries,writes}=await openEnvironment(page,(_query,index)=>{
  if(index<3)return [{source:'resources',code:'resource_snapshot_unreadable',message:'资源快照不可读：JSONDecodeError'}];
  return [];
 });
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect(panel.locator('.environment-discovery-failures li')).toHaveCount(1);
 await expect(panel).toContainText('有 1 项读取不完整');
 for(const expected of [2,3]){
  await panel.getByRole('button',{name:'重试此来源',exact:true}).click();
  await expect.poll(()=>queries.length).toBe(expected);
  await expect(panel.locator('.environment-discovery-failures li')).toHaveCount(1);
  await expect(panel.getByRole('button',{name:'重试此来源',exact:true})).toHaveCount(1);
  await expect(panel).toContainText('有 1 项读取不完整');
  await expect(panel).toContainText('资源快照不可读');
 }
 await panel.getByRole('button',{name:'重试此来源',exact:true}).click();
 await expect.poll(()=>queries.length).toBe(4);
 expect(queries.map(query=>({source:query.source??'',resource_id:query.resource_id??''}))).toEqual([
  {source:'',resource_id:''},{source:'resources',resource_id:''},{source:'resources',resource_id:''},{source:'resources',resource_id:''}]);
 await expect(panel.locator('.environment-discovery-failures li')).toHaveCount(0);
 await expect(panel.getByRole('button',{name:'重试此来源',exact:true})).toHaveCount(0);
 await expect(panel).toContainText('读取范围：资源快照已读取');
 await expect(page.getByText('来源重试成功，此来源没有可展示候选。',{exact:true})).toBeVisible();
 expect(writes).toEqual([]);
 mkdirSync(resolve('../artifacts/test-runs/post168-p1-retry-continuous'),{recursive:true});
 await page.screenshot({path:resolve('../artifacts/test-runs/post168-p1-retry-continuous/vue-empty.png'),fullPage:true});
});

test('resource-scoped retry accepts resource_file invalid_snapshot without dropping siblings or duplicating failures',async({page})=>{
 const initial:Failure[]=[{source:'resources',resource_id:'A',code:'resource_candidate_invalid',message:'A记录无效'},
  {source:'resources',resource_id:'B',code:'resource_candidate_invalid',message:'B记录无效'}];
 const invalid:Failure={source:'resource_file',code:'invalid_snapshot',message:'资源快照格式无效：必须是数组'};
 const {panel,queries,writes}=await openEnvironment(page,(_query,index)=>index===0?initial:[invalid]);
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect(panel.locator('.environment-discovery-failures li')).toHaveCount(2);
 await expect(panel.getByText('单条资源配置无效',{exact:false})).toHaveCount(2);
 await panel.getByRole('button',{name:'重试此来源',exact:true}).first().click();
 await expect.poll(()=>queries.length).toBe(2);
 expect(queries[1]).toMatchObject({source:'resources',resource_id:'A'});
 await expect(panel.locator('.environment-discovery-failures li')).toHaveCount(2);
 await expect(panel).toContainText('资源快照格式无效');
 await expect(panel).not.toContainText('A记录无效');
 await expect(panel).toContainText('B记录无效');
 await expect(panel).toContainText('影响范围：整个来源（本来源全部对象）');
 await expect(panel).toContainText('读取范围：资源快照读取失败');
 await expect(panel.getByRole('button',{name:'重试此来源',exact:true})).toHaveCount(2);
 mkdirSync(resolve('../artifacts/test-runs/post168-p1-retry-invalid'),{recursive:true});
 await page.screenshot({path:resolve('../artifacts/test-runs/post168-p1-retry-invalid/vue-alias-A.png'),fullPage:true});
 await panel.getByRole('button',{name:'重试此来源',exact:true}).first().click();
 await expect.poll(()=>queries.length).toBe(3);
 expect(queries[2]).toMatchObject({source:'resource_file',resource_id:'A'});
 await expect(panel.locator('.environment-discovery-failures li')).toHaveCount(2);
 await expect(panel.getByRole('button',{name:'重试此来源',exact:true})).toHaveCount(2);
 await panel.getByRole('button',{name:'重试此来源',exact:true}).nth(1).click();
 await expect.poll(()=>queries.length).toBe(4);
 expect(queries[3]).toMatchObject({source:'resources',resource_id:'B'});
 await expect(panel.locator('.environment-discovery-failures li')).toHaveCount(2);
 await expect(panel.getByRole('button',{name:'重试此来源',exact:true})).toHaveCount(2);
 await expect(panel).not.toContainText('读取来源未完成');
 expect(writes).toEqual([]);
 await page.screenshot({path:resolve('../artifacts/test-runs/post168-p1-retry-invalid/vue-alias-both.png'),fullPage:true});
});
