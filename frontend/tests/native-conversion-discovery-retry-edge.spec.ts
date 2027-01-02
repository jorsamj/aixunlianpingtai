import {expect,test,type Page} from '@playwright/test';
import {mkdirSync} from 'node:fs';
import {resolve} from 'node:path';

type Failure={source?:string;resource_id?:string;node_id?:string;code?:string;message:string};
type Outcome={failures?:Failure[];items?:any[];scope?:Record<string,string>};
type Reply = Failure[] | Outcome | null;
async function openEnvironment(page:Page,reply:(query:any,index:number)=>Reply|Promise<Reply>){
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
   const answer=await reply(query,queries.length-1),failures=Array.isArray(answer)?answer:answer?.failures||[];
   const items=Array.isArray(answer)||!answer?[]:answer.items||[];
   const echo={mode:query.mode??null,kind:query.kind??'',sdk_version:query.sdk_version??'',source:query.source??'',chip:query.chip??'',precision:query.precision??'',resource_id:query.resource_id??'',node_id:query.node_id??'',environment_id:query.environment_id??'',live_remote:query.live_remote??false,limit:query.limit??100,offset:query.offset??0};
   const unavailable=items.filter(item=>item.state==='unavailable').length;
   const scope={resources_snapshot:failures.some(f=>f.code==='resource_snapshot_unreadable'||f.code==='invalid_snapshot')?'unavailable':'read',agent_registry:'not_requested',local_runtime:'not_requested',configured_python:'not_requested',configured_containers:'not_requested',live_remote:'not_requested',...(Array.isArray(answer)||!answer?{}:answer.scope||{})};
   return route.fulfill({json:{ok:true,read_only:true,project_id:'p',observed_at:'2026-12-25T00:00:00Z',query:echo,total:items.length,matched:items.length,
    counts:{available:items.length-unavailable,checking:0,not_checked:0,expired:0,unavailable},items,failures,target_notices:[],scope,
    page:{limit:echo.limit,offset:echo.offset,returned:items.length,has_more:false}}});
  }
  if(path==='/api/v39/deploy/resources'&&method==='GET')return route.fulfill({json:{ok:true,items:[]}});
  return route.fulfill({json:{ok:true,items:[]}});
 });
 await page.goto('/app/#/projects/p/conversion-environment');
 const panel=page.getByLabel('转换环境只读发现');
 await expect(panel.getByRole('button',{name:'读取环境信息',exact:true})).toBeVisible();
 return {panel,queries,writes};
}

test('full discovery reload discards an in-flight retry for the same filters',async({page})=>{
 const failure:Failure={source:'resources',resource_id:'A',code:'resource_candidate_invalid',message:'旧资源读取失败'};
 const recovered={candidate_id:'ce_retired',source:'local',mode:'local',kind:'rockchip',resource_id:'A',node_id:'',
  environment_id:'runtime-a',display_name:'旧重试候选',sdk_version:'2.3.2',targets:['rockchip'],chip_capabilities:[],
  state:'available',reason_code:'',reason:'已有证据',observed_at:'2026-12-25T00:00:00Z',expires_at:'',
  evidence_source:'local_cached_observation',selectable:true};
 let releaseRetry!:()=>void;
 let releaseReload!:()=>void;
 const retryGate=new Promise<void>(resolve=>{releaseRetry=resolve});
 const reloadGate=new Promise<void>(resolve=>{releaseReload=resolve});
 const {panel,queries,writes}=await openEnvironment(page,async(query,index)=>{
  if(index===0)return [failure];
  if(query.source){await retryGate;return {items:[recovered]}}
  await reloadGate;
  return {failures:[{...failure,message:'最新完整读取结果'}]};
 });
 const read=panel.getByRole('button',{name:'读取环境信息',exact:true});
 await read.click();
 const retryRequest=page.waitForRequest(request=>request.url().includes('/conversion-environment/discover')&&request.postDataJSON()?.source==='resources');
 await panel.getByRole('button',{name:'重试此来源',exact:true}).click();
 await expect.poll(()=>queries.length).toBe(2);
 await read.click();
 await expect.poll(()=>queries.length).toBe(3);
 releaseRetry();
 const retryResponse=await (await retryRequest).response();
 if(retryResponse)await retryResponse.finished();
 await expect(panel.getByText('上次成功读取',{exact:false})).toBeVisible();
 await expect(panel.getByLabel('来源重试恢复的候选')).toHaveCount(0);
 releaseReload();
 await expect(panel).toContainText('最新完整读取结果');
 await expect(panel.getByLabel('来源重试恢复的候选')).toHaveCount(0);
 await expect(page.getByText('来源重试成功，已展示恢复候选；主列表计数保持不变。',{exact:true})).toHaveCount(0);
 expect(writes).toEqual([]);
});

test('overlapping retries for different resources reconcile both results',async({page})=>{
 const failures:Failure[]=['A','B'].map(resource_id=>({source:'resources',resource_id,code:'resource_candidate_invalid',message:`${resource_id} 读取失败`}));
 let releaseA!:()=>void;
 const gateA=new Promise<void>(resolve=>{releaseA=resolve});
 const {panel,queries,writes}=await openEnvironment(page,async(query,index)=>{
  if(index===0)return failures;
  if(query.resource_id==='A')await gateA;
  return [];
 });
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 const row=(id:string)=>panel.locator(`li[data-failure-resource-id="${id}"]`);
 await row('A').getByRole('button',{name:'重试此来源'}).click();
 await expect.poll(()=>queries.length).toBe(2);
 await row('B').getByRole('button',{name:'重试此来源'}).click();
 await expect(row('B')).toHaveCount(0);
 await expect(row('A')).toHaveCount(1);
 releaseA();
 await expect(panel.locator('.environment-discovery-failures li')).toHaveCount(0);
 expect(queries.map(query=>query.resource_id??'')).toEqual(['','A','B']);
 expect(writes).toEqual([]);
});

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

test('both configured-source failures refresh as one scope and an unchanged main candidate is not reported as recovered',async({page})=>{
 const host={candidate_id:'ce_host',source:'local',mode:'local',kind:'rockchip',resource_id:'local-rk',node_id:'',
  environment_id:'/venv/python',display_name:'本机RKNN',sdk_version:'2.3.2',targets:['rockchip'],
  chip_capabilities:[{chip:'rk3588',precisions:['fp16','int8'],evidence_source:'sdk_probe'}],state:'available',reason_code:'',reason:'已有证据',
  observed_at:'2026-12-25T00:00:00Z',expires_at:'2026-12-31T00:00:00Z',evidence_source:'local_cached_observation',selectable:true};
 const pythonFailure:Failure={source:'local_runtime',code:'configured_python_metadata_unreadable',message:'授权解释器静态元数据读取失败'};
 const containerFailure:Failure={source:'local_runtime',code:'configured_container_manifest_unreadable',message:'容器轻量清单不可读'};
 const both=[pythonFailure,containerFailure];
 const {panel,queries,writes}=await openEnvironment(page,(_query,index)=>{
  if(index<=2)return {failures:both,items:[host],scope:{resources_snapshot:'read',local_runtime:'unavailable',configured_python:'unavailable',configured_containers:'unavailable'}};
  if(index===3)return {failures:[containerFailure],items:[host],scope:{resources_snapshot:'not_requested',local_runtime:'read',configured_python:'read',configured_containers:'unavailable'}};
  return {failures:[],items:[host],scope:{resources_snapshot:'not_requested',local_runtime:'read',configured_python:'read',configured_containers:'read'}};
 });
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect(panel.locator('.environment-discovery-failures li')).toHaveCount(2);
 await expect(panel.getByRole('button',{name:'重试此来源',exact:true})).toHaveCount(2);
 await expect(panel).toContainText('有 2 项读取不完整');
 await expect(panel.locator('.environment-discovery-list')).toContainText('本机RKNN');
 await expect(panel.getByLabel('来源重试恢复的候选')).toHaveCount(0);
 for(const expected of [2,3]){
  await panel.getByRole('button',{name:'重试此来源',exact:true}).first().click();
  await expect.poll(()=>queries.length).toBe(expected);
  await expect(panel.locator('.environment-discovery-failures li')).toHaveCount(2);
  await expect(panel.getByRole('button',{name:'重试此来源',exact:true})).toHaveCount(2);
  await expect(panel).toContainText('有 2 项读取不完整');
  await expect(panel).toContainText('授权解释器清单读取失败');
  await expect(panel).toContainText('容器轻量清单读取失败');
  await expect(panel).toContainText('当前宿主读取失败 · 授权解释器清单读取失败 · 容器清单读取失败');
  await expect(panel.getByLabel('来源重试恢复的候选')).toHaveCount(0);
  await expect(page.getByText('来源重试仍失败，已更新失败原因。',{exact:true})).toBeVisible();
 }
 await panel.getByRole('button',{name:'重试此来源',exact:true}).first().click();
 await expect.poll(()=>queries.length).toBe(4);
 await expect(panel.locator('.environment-discovery-failures li')).toHaveCount(1);
 await expect(panel.getByRole('button',{name:'重试此来源',exact:true})).toHaveCount(1);
 await expect(panel).toContainText('有 1 项读取不完整');
 await expect(panel).not.toContainText('授权解释器清单读取失败');
 await expect(panel).toContainText('容器轻量清单读取失败');
 await expect(panel).toContainText('当前宿主已读取 · 授权解释器清单已读取 · 容器清单读取失败');
 await expect(panel.getByLabel('来源重试恢复的候选')).toHaveCount(0);
 await expect(page.getByText('来源重试仍失败，已更新失败原因。',{exact:true})).toBeVisible();
 await panel.getByRole('button',{name:'重试此来源',exact:true}).click();
 await expect.poll(()=>queries.length).toBe(5);
 await expect(panel.locator('.environment-discovery-failures li')).toHaveCount(0);
 await expect(panel.getByRole('button',{name:'重试此来源',exact:true})).toHaveCount(0);
 await expect(panel.locator('.environment-discovery-list')).toContainText('本机RKNN');
 await expect(panel).toContainText('只读发现匹配 1 / 共 1');
 await expect(panel).toContainText('读取范围：资源快照已读取 · Agent注册表本次未请求 · 当前宿主已读取 · 授权解释器清单已读取 · 容器清单已读取');
 await expect(panel.getByLabel('来源重试恢复的候选')).toHaveCount(0);
 await expect(page.getByText('来源重试成功，已清除来源失败；主列表保持不变。',{exact:true})).toBeVisible();
 expect(queries.slice(1).every(query=>query.source==='local_runtime'&&!query.resource_id&&!query.node_id)).toBe(true);
 expect(writes).toEqual([]);
 mkdirSync(resolve('../artifacts/test-runs/release-item3-vue'),{recursive:true});
 await page.screenshot({path:resolve('../artifacts/test-runs/release-item3-vue/vue-dual-recovered.png'),fullPage:true});
});
