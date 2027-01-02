import {test, expect} from '@playwright/test';
import {mkdirSync} from 'node:fs';
import {resolve} from 'node:path';

async function openLegacyEnvironment(page,respond) {
  await page.setViewportSize({width:1440,height:900});
  await page.addInitScript(() => localStorage.setItem('cl_v427_advanced','1'));
  const queries=[];const writes=[];let discovers=0;
  await page.route(/\/api\/v66\/projects\/[^/]+\/conversion-environment\/discover$/,async route=>{
    const request=route.request();
    if(request.method()!=='POST'){writes.push(request.method());return route.fulfill({status:405,json:{detail:'read only'}})}
    const projectId=decodeURIComponent(new URL(request.url()).pathname.split('/')[4]);
    const query=request.postDataJSON();queries.push(query);discovers++;
    const answer=respond(query,discovers-1),failures=Array.isArray(answer)?answer:answer?.failures||[];
    const items=Array.isArray(answer)||!answer?[]:answer.items||[];
    const echo={mode:query.mode??null,kind:query.kind??'',sdk_version:query.sdk_version??'',source:query.source??'',chip:query.chip??'',precision:query.precision??'',resource_id:query.resource_id??'',node_id:query.node_id??'',environment_id:query.environment_id??'',live_remote:query.live_remote??false,limit:query.limit??100,offset:query.offset??0};
    const unavailable=items.filter(item=>item.state==='unavailable').length;
    const baseScope={resources_snapshot:'unavailable',agent_registry:'not_requested',local_runtime:'not_requested',configured_python:'not_requested',configured_containers:'not_requested',live_remote:'not_requested'};
    const scope={...baseScope,...(Array.isArray(answer)||!answer?{}:answer.scope||{})};
    await route.fulfill({json:{ok:true,read_only:true,project_id:projectId,observed_at:'2026-12-25T00:00:00Z',query:echo,total:items.length,matched:items.length,
      counts:{available:items.length-unavailable,checking:0,not_checked:0,expired:0,unavailable},items,failures,
      target_notices:[],scope,page:{limit:echo.limit,offset:echo.offset,returned:items.length,has_more:false}}});
  });
  await page.goto('/');
  await expect(page.locator('#title')).toBeVisible({timeout:15000});
  const advanced=page.getByRole('button',{name:'展开高级功能',exact:true});
  if(await advanced.count())await advanced.click();
  const nav=page.getByRole('button',{name:/模型转换环境/});
  await expect(nav).toBeVisible({timeout:10000});
  await nav.click();
  const read=page.getByRole('button',{name:'读取环境信息',exact:true});
  await expect(read).toBeVisible({timeout:10000});
  const out=page.locator('#deployConversionDiscovery');
  return {out,read,queries,writes};
}

test('legacy Agent discovery blocks expiry before opening and before saving a draft',async({page},info)=>{
  const fixtureTime=minute=>new Date(Date.UTC(2026,11,27,2,minute));
  await page.clock.setFixedTime(fixtureTime(0));
  const mutations=[];
  await page.route('**/api/v39/deploy/resources',route=>{
    const request=route.request();
    if(request.method()!=='POST')return route.fallback();
    mutations.push({candidate:request.headers()['x-conversion-discovery-candidate'],body:request.postDataJSON()});
    return route.fulfill({json:{ok:true}});
  });
  const {out,read}=await openLegacyEnvironment(page,(_query,index)=>({items:[{
    candidate_id:`ce_agent_expiry_${index}`,source:'agent',mode:'agent',kind:'rockchip',resource_id:'',
    node_id:'fixture-node',environment_id:'fixture-environment',display_name:'隔离节点',sdk_version:'2.3.2',
    targets:['rockchip'],chip_capabilities:[],state:'available',selectable:true,
    observed_at:fixtureTime(index*2).toISOString(),expires_at:fixtureTime(index*2+1).toISOString(),evidence_source:'agent_report',
  }]}));
  const add=out.getByRole('button',{name:'基于此候选新增资源',exact:true});
  const save=page.getByRole('button',{name:'保存并返回',exact:true});
  await read.click();
  await expect(add).toBeVisible();
  await page.clock.setFixedTime(fixtureTime(2));
  await add.click();
  await expect(save).toBeHidden();
  await expect(page.locator('#toast')).toContainText('请重新读取环境信息');
  expect(mutations).toEqual([]);

  await read.click();
  await add.click();
  await expect(save).toBeVisible();
  await page.locator('#drRemark').fill('到期前已填写的备注');
  await page.clock.setFixedTime(fixtureTime(4));
  await save.click();
  await expect(save).toBeVisible();
  await expect(page.locator('#drRemark')).toHaveValue('到期前已填写的备注');
  await expect(page.locator('#toast')).toContainText('请重新读取环境信息');
  expect(mutations).toEqual([]);
  await page.screenshot({path:info.outputPath('legacy-expired-draft-blocked.png'),animations:'disabled'});

  await page.reload();
  await page.getByRole('button',{name:/模型转换环境/}).click();
  await read.click();
  await add.click();
  await save.click();
  await expect.poll(()=>mutations.map(mutation=>mutation.candidate)).toEqual(['ce_agent_expiry_2']);
  await expect(save).toBeHidden();
  await page.getByRole('button',{name:'新增部署资源',exact:true}).click();
  await page.locator('#drName').fill('手工资源');
  await save.click();
  await expect.poll(()=>mutations.map(mutation=>mutation.candidate)).toEqual(['ce_agent_expiry_2',undefined]);
  expect(mutations[1].body.name).toBe('手工资源');
});

test('real legacy source retries remain singular through failure replay and empty-array recovery',async({page})=>{
  const {out,read,queries,writes}=await openLegacyEnvironment(page,(_query,index)=>
    index<3?[{source:'resources',code:'resource_snapshot_unreadable',message:'资源快照不可读：JSONDecodeError'}]:[]);
  await read.click();
  await expect(out.locator('[data-failure-list] li')).toHaveCount(1);
  await expect(out.locator('[data-failure-summary]')).toContainText('有 1 项读取不完整');
  for(const expected of [2,3]){
    await out.getByRole('button',{name:'重试此来源',exact:true}).click();
    await expect.poll(()=>queries.length).toBe(expected);
    await expect(out.locator('[data-failure-list] li')).toHaveCount(1);
    await expect(out.locator('[data-failure-summary]')).toContainText('有 1 项读取不完整');
    await expect(out.getByRole('button',{name:'重试此来源',exact:true})).toHaveCount(1);
    await expect(out.locator('[data-failure-list]')).toContainText('资源快照不可读');
    await expect(page.getByText(/资源快照不可读：JSONDecodeError/)).toBeVisible();
  }
  await out.getByRole('button',{name:'重试此来源',exact:true}).click();
  await expect.poll(()=>queries.length).toBe(4);
  expect(queries.map(query=>({source:query.source??'',resource_id:query.resource_id??''}))).toEqual([
    {source:'',resource_id:''},{source:'resources',resource_id:''},{source:'resources',resource_id:''},{source:'resources',resource_id:''}]);
  await expect(out.locator('[data-failure-list]')).toHaveCount(0);
  await expect(out.getByRole('button',{name:'重试此来源',exact:true})).toHaveCount(0);
  await expect(out.locator('[data-discovery-scope]')).toContainText('读取范围：资源快照读取失败');
  await expect(out.locator('[data-retry-notice]')).toContainText('来源重试成功，此来源没有可展示候选。');
  expect(writes).toEqual([]);
  mkdirSync(resolve('artifacts/test-runs/post168-p1-retry-real-legacy'),{recursive:true});
  await page.screenshot({path:resolve('artifacts/test-runs/post168-p1-retry-real-legacy/legacy-empty.png'),fullPage:true});
});

test('real legacy resource retry shows resource_file invalid_snapshot and keeps the sibling visible',async({page})=>{
  const initial=[{source:'resources',resource_id:'A',code:'resource_candidate_invalid',message:'A记录无效'},
    {source:'resources',resource_id:'B',code:'resource_candidate_invalid',message:'B记录无效'}];
  const invalid={source:'resource_file',code:'invalid_snapshot',message:'资源快照格式无效：必须是数组'};
  const {out,read,queries,writes}=await openLegacyEnvironment(page,(_query,index)=>index===0?initial:[invalid]);
  await read.click();
  await expect(out.locator('[data-failure-list] li')).toHaveCount(2);
  await out.getByRole('button',{name:'重试此来源',exact:true}).first().click();
  await expect.poll(()=>queries.length).toBe(2);
  expect(queries[1]).toMatchObject({source:'resources',resource_id:'A'});
  await expect(out.locator('[data-failure-list] li')).toHaveCount(2);
  await expect(out.locator('[data-failure-list]')).toContainText('资源快照格式无效');
  await expect(out.locator('[data-failure-list]')).not.toContainText('A记录无效');
  await expect(out.locator('[data-failure-list]')).toContainText('B记录无效');
  await expect(out.locator('[data-failure-list]')).toContainText('影响范围：整个来源（本来源全部对象）');
  await expect(out.locator('[data-failure-summary]')).toContainText('有 2 项读取不完整');
  await expect(out.getByRole('button',{name:'重试此来源',exact:true})).toHaveCount(2);
  await expect(out.locator('[data-discovery-scope]')).toContainText('读取范围：资源快照读取失败');
  mkdirSync(resolve('artifacts/test-runs/post168-p1-retry-real-legacy'),{recursive:true});
  await page.screenshot({path:resolve('artifacts/test-runs/post168-p1-retry-real-legacy/legacy-alias-A.png'),fullPage:true});
  await out.getByRole('button',{name:'重试此来源',exact:true}).first().click();
  await expect.poll(()=>queries.length).toBe(3);
  expect(queries[2]).toMatchObject({source:'resource_file',resource_id:'A'});
  await expect(out.locator('[data-failure-list] li')).toHaveCount(2);
  await expect(out.locator('[data-failure-summary]')).toContainText('有 2 项读取不完整');
  await out.getByRole('button',{name:'重试此来源',exact:true}).nth(1).click();
  await expect.poll(()=>queries.length).toBe(4);
  expect(queries[3]).toMatchObject({source:'resources',resource_id:'B'});
  await expect(out.locator('[data-failure-list] li')).toHaveCount(2);
  await expect(out.getByRole('button',{name:'重试此来源',exact:true})).toHaveCount(2);
  expect(writes).toEqual([]);
 await page.screenshot({path:resolve('artifacts/test-runs/post168-p1-retry-real-legacy/legacy-alias-both.png'),fullPage:true});
});

test('real legacy dual configured failures refresh as a group without counting an existing main candidate as recovered',async({page})=>{
  const host={candidate_id:'ce_host',source:'local',mode:'local',kind:'rockchip',resource_id:'local-rk',node_id:'',
    environment_id:'/venv/python',display_name:'本机RKNN',sdk_version:'2.3.2',targets:['rockchip'],
    chip_capabilities:[{chip:'rk3588',precisions:['fp16','int8'],evidence_source:'sdk_probe'}],state:'available',reason_code:'',reason:'已有证据',
    observed_at:'2026-12-25T00:00:00Z',expires_at:'2026-12-31T00:00:00Z',evidence_source:'local_cached_observation',selectable:true};
  const pythonFailure={source:'local_runtime',code:'configured_python_metadata_unreadable',message:'授权解释器静态元数据读取失败'};
  const containerFailure={source:'local_runtime',code:'configured_container_manifest_unreadable',message:'容器轻量清单不可读'};
  const {out,read,queries,writes}=await openLegacyEnvironment(page,(_query,index)=>{
    if(index<=2)return {failures:[pythonFailure,containerFailure],items:[host],scope:{resources_snapshot:'read',local_runtime:'unavailable',configured_python:'unavailable',configured_containers:'unavailable'}};
    if(index===3)return {failures:[containerFailure],items:[host],scope:{resources_snapshot:'not_requested',local_runtime:'read',configured_python:'read',configured_containers:'unavailable'}};
    return {failures:[],items:[host],scope:{resources_snapshot:'not_requested',local_runtime:'read',configured_python:'read',configured_containers:'read'}};
  });
  await read.click();
  await expect(out.locator('[data-failure-list] li')).toHaveCount(2);
  await expect(out.getByRole('button',{name:'重试此来源',exact:true})).toHaveCount(2);
  await expect(out.locator('[data-failure-summary]')).toContainText('有 2 项读取不完整');
  await expect(out.locator('[data-recovered-list]')).toHaveCount(0);
  await expect(out).toContainText('本机RKNN');
  for(const expected of [2,3]){
    await out.getByRole('button',{name:'重试此来源',exact:true}).first().click();
    await expect.poll(()=>queries.length).toBe(expected);
    await expect(out.locator('[data-failure-list] li')).toHaveCount(2);
    await expect(out.getByRole('button',{name:'重试此来源',exact:true})).toHaveCount(2);
    await expect(out.locator('[data-failure-summary]')).toContainText('有 2 项读取不完整');
    await expect(out.locator('[data-failure-list]')).toContainText('授权解释器清单读取失败');
    await expect(out.locator('[data-failure-list]')).toContainText('容器轻量清单读取失败');
    await expect(out.locator('[data-recovered-list]')).toHaveCount(0);
    await expect(out.locator('[data-retry-notice]')).toContainText('来源整体读取失败，影响整个来源');
  }
  await out.getByRole('button',{name:'重试此来源',exact:true}).first().click();
  await expect.poll(()=>queries.length).toBe(4);
  await expect(out.locator('[data-failure-list] li')).toHaveCount(1);
  await expect(out.getByRole('button',{name:'重试此来源',exact:true})).toHaveCount(1);
  await expect(out.locator('[data-failure-summary]')).toContainText('有 1 项读取不完整');
  await expect(out.locator('[data-failure-list]')).not.toContainText('授权解释器清单读取失败');
  await expect(out.locator('[data-failure-list]')).toContainText('容器轻量清单读取失败');
  await expect(out.locator('[data-recovered-list]')).toHaveCount(0);
  await expect(out.locator('[data-retry-notice]')).toContainText('来源整体读取失败，影响整个来源');
  await out.getByRole('button',{name:'重试此来源',exact:true}).click();
  await expect.poll(()=>queries.length).toBe(5);
  await expect(out.locator('[data-failure-list]')).toHaveCount(0);
  await expect(out.getByRole('button',{name:'重试此来源',exact:true})).toHaveCount(0);
  await expect(out.locator('[data-recovered-list]')).toHaveCount(0);
  await expect(out).toContainText('本机RKNN');
  await expect(out.locator('[data-discovery-scope]')).toBeVisible();
  await expect(out.locator('[data-discovery-scope]')).toContainText('读取范围：资源快照已读取 · Agent注册表本次未请求 · 当前宿主已读取 · 授权解释器清单已读取 · 容器清单已读取');
  await expect(out.locator('[data-retry-notice]')).toContainText('来源重试成功，已清除来源失败；主列表保持不变。');
  await expect(out.locator('[data-retry-notice]')).toBeVisible();
  expect(queries.slice(1).every(query=>query.source==='local_runtime'&&!query.resource_id&&!query.node_id)).toBe(true);
  expect(writes).toEqual([]);
  await page.screenshot({path:resolve('artifacts/test-runs/post168-p1-retry-real-legacy/legacy-dual-recovered.png'),fullPage:true});
});
