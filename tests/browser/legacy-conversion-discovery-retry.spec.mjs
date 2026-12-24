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
    const failures=respond(query,discovers-1);
    const echo={mode:query.mode??null,kind:query.kind??'',sdk_version:query.sdk_version??'',source:query.source??'',chip:query.chip??'',precision:query.precision??'',resource_id:query.resource_id??'',node_id:query.node_id??'',environment_id:query.environment_id??'',live_remote:query.live_remote??false,limit:query.limit??100,offset:query.offset??0};
    await route.fulfill({json:{ok:true,read_only:true,project_id:projectId,observed_at:'2026-12-25T00:00:00Z',query:echo,total:0,matched:0,
      counts:{available:0,checking:0,not_checked:0,expired:0,unavailable:0},items:[],failures,
      target_notices:[],scope:{resources_snapshot:'unavailable',agent_registry:'not_requested',local_runtime:'not_requested',configured_python:'not_requested',configured_containers:'not_requested',live_remote:'not_requested'},
      page:{limit:echo.limit,offset:echo.offset,returned:0,has_more:false}}});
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
