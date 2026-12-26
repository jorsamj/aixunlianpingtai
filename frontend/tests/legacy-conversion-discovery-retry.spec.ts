import {expect,test} from '@playwright/test';
import {mkdirSync,readFileSync} from 'node:fs';
import {resolve} from 'node:path';

test.use({viewport:{width:1440,height:900}});

test('legacy static source retry uses a scoped read and keeps same-source failures without changing main counts',async({page})=>{
 await page.setContent(`<button data-read-conversion-discovery>读取环境信息</button>
  <select id="deployDiscoveryMode"><option value=""></option></select>
  <select id="deployDiscoveryKind"><option value=""></option></select>
  <input id="deployDiscoverySdkVersion"><select id="deployDiscoveryPrecision"><option value=""></option></select>
  <input id="deployDiscoveryChip"><input id="deployDiscoveryLive" type="checkbox">
  <datalist id="deployDiscoveryVersionOptions"></datalist><div id="deployConversionDiscovery"></div>`);
 const source=readFileSync(resolve('../static/app.js'),'utf8');
 const start=source.indexOf('  window.readConversionDiscovery=async()=>{');
 const end=source.indexOf('\n  function deployResourceForm',start);
 expect(start).toBeGreaterThan(0);expect(end).toBeGreaterThan(start);
 await page.evaluate((code)=>{
  const calls:any[]=[];
  (window as any).__legacyCalls=calls;
  (window as any).esc=(value:unknown)=>String(value??'');
  (window as any).pid=()=> 'p';
  const item=(id:string,version='2.3.2')=>({candidate_id:id,resource_id:'local-rk',selectable:true,display_name:'隔离候选',mode:'local',kind:'rockchip',state:'available',sdk_version:version,targets:['rockchip'],chip_capabilities:[{chip:'rk3588',precisions:['fp16']}],evidence_source:'local_cached_observation',observed_at:'2026-12-24T00:00:00Z',reason:''});
  const failure=(resource_id:string,message:string)=>({source:'resources',resource_id,code:'resource_candidate_invalid',message});
  (window as any).api=async(_url:string,options:any)=>{
   const query=JSON.parse(options.body||'{}');calls.push({method:options.method,query});
   const baseQuery={mode:query.mode??null,kind:query.kind??'',sdk_version:query.sdk_version??'',source:query.source??'',chip:query.chip??'',precision:query.precision??'',resource_id:query.resource_id??'',node_id:query.node_id??'',environment_id:query.environment_id??'',live_remote:query.live_remote??false,limit:query.limit??100,offset:query.offset??0};
   const payload={ok:true,read_only:true,project_id:'p',query:baseQuery,matched:2,total:2,
    counts:{available:2,checking:0,not_checked:0,expired:0,unavailable:0},scope:{resources_snapshot:'read',agent_registry:'read',local_runtime:'read',configured_python:'not_configured',configured_containers:'not_configured',live_remote:'not_requested'},target_notices:[],
    failures:[failure('broken','隔离损坏行'),failure('still-bad','另一个仍坏')],
    items:[item('ce_main_1'),item('ce_main_2')],page:{limit:100,offset:0,returned:2,has_more:false}};
   if(query.source==='resources'&&query.resource_id==='broken'){
    return {...payload,matched:1,total:1,counts:{available:1,checking:0,not_checked:0,expired:0,unavailable:0},items:[item('ce_retry','2.3.9')],failures:[failure('still-bad','另一个仍坏')],page:{limit:100,offset:0,returned:1,has_more:false}};
   }
   if(query.source==='resources'&&query.resource_id==='still-bad'){
    if((window as any).__legacyEmptyFailure===true){
     return {...payload,matched:0,total:0,counts:{available:0,checking:0,not_checked:0,expired:0,unavailable:0},items:[],failures:[],page:{limit:100,offset:0,returned:0,has_more:false}};
    }
    if((window as any).__legacyUnrelatedFailure===true){
     return {...payload,matched:0,total:0,counts:{available:0,checking:0,not_checked:0,expired:0,unavailable:0},items:[],
      failures:[{source:'resources',code:'resource_candidate_invalid',message:'另一条无ID损坏行'}],page:{limit:100,offset:0,returned:0,has_more:false}};
    }
    if((window as any).__legacyFileFailure===true){
     return {...payload,matched:0,total:0,counts:{available:0,checking:0,not_checked:0,expired:0,unavailable:0},items:[],
      failures:[{source:'resources',code:'resource_snapshot_unreadable',message:'资源快照不可读或格式损坏，未尝试修复：JSONDecodeError'}],
      scope:{...payload.scope,resources_snapshot:'unavailable'},page:{limit:100,offset:0,returned:0,has_more:false}};
    }
    return {...payload,matched:0,total:0,counts:{available:0,checking:0,not_checked:0,expired:0,unavailable:0},items:[],failures:[failure('still-bad','仍然失败的新原因')],page:{limit:100,offset:0,returned:0,has_more:false}};
   }
   return payload;
  };
  window.eval(code);
  const readButton=document.querySelector('[data-read-conversion-discovery]') as HTMLButtonElement;
  readButton.onclick=()=>void (window as any).readConversionDiscovery();
 },source.slice(start,end));
 const out=page.locator('#deployConversionDiscovery');
 await page.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect(out).toContainText('只读发现匹配 2 / 共 2');
 await expect(out.locator('> ul > li[data-candidate-id]')).toHaveCount(2);
 await expect(out.locator('[data-failure-list] li')).toHaveCount(2);
 await out.getByRole('button',{name:'重试此来源',exact:true}).first().click();
 await expect.poll(()=>page.evaluate(()=>(window as any).__legacyCalls)).toHaveLength(2);
 expect(await page.evaluate(()=>(window as any).__legacyCalls[1])).toEqual({method:'POST',query:{source:'resources',resource_id:'broken'}});
 await expect(out.locator('> ul > li[data-candidate-id]')).toHaveCount(2);
 await expect(out).toContainText('只读发现匹配 2 / 共 2');
 await expect(out.locator('[data-recovered-list] [data-recovered-id="ce_retry"]')).toHaveCount(1);
 await expect(out.locator('[data-recovered-list]').getByRole('button',{name:'编辑已登记资源',exact:true})).toBeEnabled();
 await expect(out.locator('[data-failure-list] li')).toHaveCount(1);
 await expect(out.locator('[data-failure-list]')).toContainText('另一个仍坏');
 expect(await page.evaluate(()=>(window as any)._conversionDiscoveryLastResult.failures[0].resource_id)).toBe('still-bad');
 await expect(out.locator('[data-failure-list]')).toContainText('有 1 项读取不完整');
 await expect(out.locator('[data-retry-notice]')).toContainText('来源重试成功，已展示恢复候选；主列表计数保持不变');
 await expect(page.locator('#deployDiscoveryVersionOptions option')).toHaveCount(2);
 const second=out.getByRole('button',{name:'重试此来源',exact:true});
 await expect(second).toHaveCount(1);await expect(second).toBeEnabled();
 await second.click();
 await expect.poll(()=>page.evaluate(()=>(window as any).__legacyCalls)).toHaveLength(3);
 expect(await page.evaluate(()=>(window as any).__legacyCalls[2])).toEqual({method:'POST',query:{source:'resources',resource_id:'still-bad'}});
 await expect(out.locator('[data-retry-notice]')).toContainText('来源重试仍失败');
 await expect(out.locator('[data-failure-list]')).toContainText('仍然失败的新原因');
 await expect(out.locator('[data-failure-list] li')).toHaveCount(1);
 await expect(out.locator('[data-failure-list]').getByRole('button',{name:'重试此来源',exact:true})).toBeEnabled();
 expect((await page.evaluate(()=>(window as any).__legacyCalls)).every((call:any)=>call.method==='POST'&&call.query&&!String(call.query.resource_id||'').startsWith('write'))).toBe(true);
 await expect(out.locator('[data-candidate-id]')).toHaveCount(2);
 await expect(out.locator('[data-recovered-list] [data-recovered-id="ce_retry"]')).toHaveCount(1);
 await page.evaluate(()=>{(window as any).__legacyFileFailure=true});
 const third=out.getByRole('button',{name:'重试此来源',exact:true});
 await third.click();
 await expect.poll(()=>page.evaluate(()=>(window as any).__legacyCalls)).toHaveLength(4);
 expect(await page.evaluate(()=>(window as any).__legacyCalls[3])).toEqual({method:'POST',query:{source:'resources',resource_id:'still-bad'}});
 await expect(out.locator('[data-retry-notice]')).toContainText('来源整体读取失败，影响整个来源');
 await expect(out.locator('[data-failure-list]').getByRole('button',{name:'重试此来源',exact:true})).toBeEnabled();
 await expect(out.locator('[data-failure-list]')).toContainText('资源快照不可读');
 await expect(out.locator('[data-failure-list]')).toContainText('影响范围：整个来源（本来源全部对象）');
 await expect(out.locator('[data-discovery-scope]')).toContainText('读取范围：资源快照读取失败 · Agent注册表已读取 · 当前宿主已读取');
 await expect(out.locator('[data-candidate-id]')).toHaveCount(2);
 await expect(out).toContainText('只读发现匹配 2 / 共 2');
 await expect(out.locator('[data-recovered-list] [data-recovered-id="ce_retry"]')).toHaveCount(1);
 await out.getByRole('button',{name:'重试此来源',exact:true}).click();
 await expect.poll(()=>page.evaluate(()=>(window as any).__legacyCalls)).toHaveLength(5);
 expect(await page.evaluate(()=>(window as any).__legacyCalls[4])).toEqual({method:'POST',query:{source:'resources',resource_id:'still-bad'}});
 await expect(out.locator('[data-retry-notice]')).toContainText('来源整体读取失败，影响整个来源');
 await page.evaluate(()=>{(window as any).__legacyFileFailure=false;(window as any).__legacyUnrelatedFailure=true});
 await out.getByRole('button',{name:'重试此来源',exact:true}).click();
 await expect.poll(()=>page.evaluate(()=>(window as any).__legacyCalls)).toHaveLength(6);
 expect(await page.evaluate(()=>(window as any).__legacyCalls[5])).toEqual({method:'POST',query:{source:'resources',resource_id:'still-bad'}});
 await expect(out.locator('[data-retry-notice]')).toContainText('来源重试未返回当前对象结果；原失败保留');
 await expect(out.locator('[data-failure-list]')).toContainText('资源快照不可读');
 await expect(out.locator('[data-failure-list]')).not.toContainText('另一条无ID损坏行');
 await expect(out.locator('[data-failure-list]')).toContainText('影响范围：整个来源（本来源全部对象）');
 await expect(out.locator('[data-discovery-scope]')).toContainText('读取范围：资源快照读取失败');
 await expect(out.locator('[data-failure-list]').getByRole('button',{name:'重试此来源',exact:true})).toBeEnabled();
 await expect(out.locator('[data-candidate-id]')).toHaveCount(2);
 await expect(out.locator('[data-recovered-list] [data-recovered-id="ce_retry"]')).toHaveCount(1);
 await page.evaluate(()=>{(window as any).__legacyUnrelatedFailure=false;(window as any).__legacyEmptyFailure=true});
 await expect(out.locator('[data-failure-list]').getByRole('button',{name:'重试此来源',exact:true})).toBeEnabled();
 await out.getByRole('button',{name:'重试此来源',exact:true}).click();
 await expect.poll(()=>page.evaluate(()=>(window as any).__legacyCalls)).toHaveLength(7);
 expect(await page.evaluate(()=>(window as any).__legacyCalls[6])).toEqual({method:'POST',query:{source:'resources',resource_id:'still-bad'}});
 await expect(out.locator('[data-retry-notice]')).toContainText('来源重试成功，此来源没有可展示候选。');
 await expect(out.locator('[data-failure-list]')).toHaveCount(0);
 await expect(out.locator('[data-discovery-scope]')).toContainText('读取范围：资源快照已读取 · Agent注册表已读取 · 当前宿主已读取');
 await expect(out.locator('[data-candidate-id]')).toHaveCount(2);
 await expect(out.locator('[data-recovered-list] [data-recovered-id="ce_retry"]')).toHaveCount(1);
 mkdirSync(resolve('../artifacts/test-runs/post148-p1-file-source-legacy'),{recursive:true});
 await page.screenshot({path:resolve('../artifacts/test-runs/post148-p1-file-source-legacy/legacy-retry-1440.png'),fullPage:true});
});
