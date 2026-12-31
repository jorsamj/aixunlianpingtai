import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFileSync} from 'node:fs';

const source=readFileSync(new URL('../../static/app.js',import.meta.url),'utf8');
const cardStart=source.indexOf('  function deployResourceHasRknnCombination(r){');
const cardEnd=source.indexOf('  window.renderDeployResources=function(){',cardStart);
assert.ok(cardStart>0&&cardEnd>cardStart);
const pill=source.split('\n').find(line=>line.trim().startsWith('function statusPill(s)'));
assert.ok(pill);
const ctx={esc:value=>String(value??''),targetName:value=>String(value),statusPill:null};
vm.runInNewContext(source.slice(cardStart,cardEnd)+'\n'+pill,ctx);
const card=row=>ctx.deployResourceCard(row);

test('legacy deployment card paints only canonical ready evidence and exposes detection failures',()=>{
 const base={id:'r1',name:'隔离资源',kind:'rockchip',mode:'local',status:'ready',targets:['rockchip']};
 const combination={...base,version:'2.3.2',supported_chips:['rk3568','rk3576'],supported_precisions:['fp16','int8'],
  chip_capabilities:{rk3568:{precisions:['int8']},rk3576:{precisions:['fp16']}}};
 const available=card({...combination,detection:{state:'available'}});
 assert.match(available, /is-ready/);
 assert.match(available, />可用</);
 const singleLegacy=card({...base,version:'2.3.2',supported_chips:['rk3568'],supported_precisions:['fp16','int8'],
  detection:{state:'available'}});
 assert.match(singleLegacy, /is-ready/);
 assert.match(singleLegacy, />可用</);
 for(const evidence of [
  {...base,version:'2.3.2',supported_chips:['rk3568','rk3576'],supported_precisions:['fp16','int8']},
  {...base,version:'2.3.2',supported_chips:['rk3568'],supported_precisions:['fp16'],chip_capabilities:{}},
  {...base,supported_chips:['rk3568'],supported_precisions:['fp16'],chip_capabilities:{rk3568:{precisions:['fp16']}}},
 ]){
  const incomplete=card({...evidence,detection:{state:'available'}});
  assert.doesNotMatch(incomplete,/is-ready|>可用</);
  assert.match(incomplete,/工具检测通过，芯片精度待核验/);
 }
 for(const [state,label] of [['expired','检测已过期'],['checking','检测中'],['failed','检测请求失败'],['unavailable','工具不可用'],['not_checked','待检测']]){
  const html=card({...base,detection:{state,error:state==='failed'?'探测请求超时':undefined}});
  assert.doesNotMatch(html,/is-ready/);
  assert.match(html,new RegExp(label));
  if(state==='failed')assert.match(html,/探测请求超时/);
 }
 const conflict=card({...base,status:'unchecked',detection:{state:'available'}});
 assert.doesNotMatch(conflict,/is-ready|>可用</);
 assert.match(conflict,/待核验/);
 assert.doesNotMatch(conflict,/工具检测通过/);
 const legacy=card(combination);
 assert.match(legacy,/is-ready/);
 assert.match(legacy,/>可用</);
 const legacyMissingVersion=card({...combination,version:''});
 assert.doesNotMatch(legacyMissingVersion,/is-ready|>可用</);
 assert.match(legacyMissingVersion,/缺少 SDK 版本/);
 for(const [status,label] of [['missing','不可用'],['unavailable','不可用'],['failed','失败'],['unchecked','未检测']]){
  const oldRecord=card({...base,status});
  assert.doesNotMatch(oldRecord,/is-ready/);
  assert.match(oldRecord,new RegExp(`>${label}<`));
 }
});

test('legacy detect action has its own busy state and canonical response toast',async()=>{
 let resolveRequest;const pending=new Promise(resolve=>{resolveRequest=resolve});
 const button={disabled:false,attrs:{},innerHTML:'',textContent:'检测',setAttribute(key,value){this.attrs[key]=value}};
 const state={deployResources:[{id:'r1',name:'隔离资源',status:'ready',detection:{state:'expired'}}]};
 const toasts=[];let renders=0;
 const line=source.split('\n').find(line=>line.trim().startsWith('window.detectDeployResource=async'));
 assert.ok(line);
 const env={window:null,state,document:{querySelectorAll:()=>[{dataset:{resourceId:'r1'},querySelector:()=>button}]},
  api:()=>pending,renderDeployResources:()=>{renders++},toast:value=>toasts.push(String(value)),
  deployResourceState:ctx.deployResourceState};
 env.window=env;vm.runInNewContext(line,env);
 const running=env.detectDeployResource('r1');
 assert.equal(button.disabled,true);
 assert.equal(button.attrs['aria-busy'],'true');
 assert.match(button.innerHTML,/tiny-spinner.*检测中/);
 resolveRequest({id:'r1',status:'ready',detection:{state:'expired',error:'环境证据已过期'}});
 await running;
 assert.equal(button.disabled,false);
 assert.equal(button.attrs['aria-busy'],'false');
 assert.equal(button.textContent,'检测');
 assert.equal(renders,1);
 assert.match(toasts.at(-1),/环境证据已过期/);
 assert.doesNotMatch(toasts.at(-1),/部署资源可用/);
});

test('legacy read environment action is read-only, keeps partial results and restores its own busy state',async()=>{
 const start=source.indexOf('  window.readConversionDiscovery=async()=>{');
 const end=source.indexOf('\n  function deployResourceForm',start);
 assert.ok(start>0&&end>start);
 const button={disabled:false,attrs:{},textContent:'读取环境信息',setAttribute(key,value){this.attrs[key]=value}};
 const out={attrs:{},html:'',setAttribute(key,value){this.attrs[key]=value},set innerHTML(value){this.html=value}};
 let request=null,live=false,mode='',kind='',sdk='',chip='',precision='';
 const ctx={window:null,esc:value=>String(value??''),pid:()=>'p',
  document:{querySelector:()=>button,getElementById:id=>id==='deployDiscoveryLive'?{checked:live}:id==='deployDiscoveryMode'?{value:mode}:id==='deployDiscoveryKind'?{value:kind}:id==='deployDiscoverySdkVersion'?{value:sdk}:id==='deployDiscoveryChip'?{value:chip}:id==='deployDiscoveryPrecision'?{value:precision}:out},api:async(url,options)=>{request={url,options};const q=JSON.parse(options?.body||'{}');return {
   query:{mode:q.mode??null,kind:q.kind??'',sdk_version:q.sdk_version??'',source:q.source??'',chip:q.chip??'',precision:q.precision??'',resource_id:q.resource_id??'',node_id:q.node_id??'',environment_id:q.environment_id??'',live_remote:q.live_remote??false,limit:q.limit??100,offset:q.offset??0},
   ok:true,read_only:true,project_id:'p',scope:{resources_snapshot:'read',agent_registry:'read',local_runtime:'read',configured_python:'not_configured',configured_containers:'not_configured',live_remote:'not_requested'},matched:2,total:3,page:{limit:100,offset:0,returned:2,has_more:false},counts:{available:2,checking:0,not_checked:0,expired:0,unavailable:0},failures:[{source:'resources',resource_id:'broken',code:'resource_candidate_invalid',message:'隔离损坏行'},{source:'resources',resource_id:'still-bad',code:'resource_candidate_invalid',message:'另一个仍失败'}],items:[{candidate_id:'ce_1',resource_id:'local-rk',selectable:true,display_name:'隔离候选',mode:'local',kind:'rockchip',state:'available',sdk_version:'2.3.2',targets:['rockchip'],chip_capabilities:[{chip:'rk3588',precisions:['fp16']}],evidence_source:'local_cached_observation',observed_at:'2026-12-24T00:00:00Z',reason:''},{candidate_id:'ce_2',resource_id:'other.resource',selectable:true,display_name:'非法身份候选',mode:'local',kind:'rockchip',state:'available',sdk_version:'2.3.2',targets:['rockchip'],chip_capabilities:[],evidence_source:'local_cached_observation',observed_at:'2026-12-24T00:00:00Z',reason:''}]};}};
 ctx.window=ctx;vm.runInNewContext(source.slice(start,end),ctx);
 await ctx.readConversionDiscovery();
 assert.equal(request.url,'/api/v66/projects/p/conversion-environment/discover');
 assert.equal(request.options.method,'POST');assert.equal(request.options.body,'{}');
 assert.match(out.html,/只读发现匹配 2 \/ 共 3/);
 assert.match(out.html,/隔离候选/);assert.match(out.html,/有 2 项读取不完整/);
 assert.match(out.html,/瑞芯微 RKNN/);assert.match(out.html,/本机已登记检测/);
 assert.match(out.html,/title="编辑已登记资源：隔离候选"/);
 assert.deepEqual(Array.from(ctx._conversionDiscoveryVersions),['2.3.2']);
 assert.match(out.html,/title="local_cached_observation"/);
 assert.match(out.html,/未登记资源.*未保存密钥/);
 assert.match(out.html,/单条资源配置无效/);assert.match(out.html,/下一步：检查该资源的类型、模式、身份字段或隔离损坏记录后再试/);
 assert.match(out.html,/title="resource_candidate_invalid"/);
 assert.match(out.html,/data-discovery-retry="0"[^>]*>重试此来源/);
 assert.match(out.html,/读取范围：资源快照已读取.*授权解释器清单未配置授权清单.*容器清单未配置授权清单.*远程元数据本次未请求/);
 assert.match(out.html,/编辑已登记资源/);assert.match(out.html,/editDeployResource\('local-rk','ce_1'\)/);
 assert.equal((out.html.match(/editDeployResource\('/g)||[]).length,1);
 assert.doesNotMatch(out.html,/editDeployResource\('other/);
 assert.equal(button.disabled,false);assert.equal(button.attrs['aria-busy'],'false');assert.equal(out.attrs['aria-busy'],'false');
 const discoveredSnapshot=ctx._conversionDiscoveryLastResult;
 const preRetryApi=ctx.api;
 ctx.api=async(url,options)=>{request={url,options};const q=JSON.parse(options.body);return {...discoveredSnapshot,matched:1,total:1,
  items:[{...discoveredSnapshot.items[0],candidate_id:'ce_retry',sdk_version:'2.3.9'}],
  failures:[{source:'resources',resource_id:'still-bad',code:'resource_candidate_invalid',message:'另一个仍失败'}],
  counts:{...discoveredSnapshot.counts,available:1},page:{limit:100,offset:0,returned:1,has_more:false},query:{...discoveredSnapshot.query,source:'resources',resource_id:'broken'}};};
 await ctx.retryConversionDiscoveryFailure(0);
 assert.equal(JSON.parse(request.options.body).source,'resources');
 assert.equal(JSON.parse(request.options.body).resource_id,'broken');
 assert.equal(ctx._conversionDiscoveryLastResult.failures.length,1);
 assert.equal(ctx._conversionDiscoveryLastResult.failures[0].resource_id,'still-bad');
 assert.deepEqual(Array.from(ctx._conversionDiscoveryRecovered).map(item=>item.candidate_id),['ce_retry']);
 assert.match(ctx._conversionDiscoveryRetryNotice,/来源重试成功，已展示恢复候选/);
 assert.equal(ctx._conversionDiscoveryRetryBusy,false);assert.equal(button.disabled,false);
 ctx.api=async(url,options)=>{request={url,options};return {...discoveredSnapshot,matched:1,total:1,
  items:[{...discoveredSnapshot.items[0],candidate_id:'ce_bad'}],
  failures:[{source:'resources',resource_id:'still-bad',code:'resource_candidate_invalid',message:'另一个仍失败'}],
  counts:{...discoveredSnapshot.counts,available:2},page:{limit:100,offset:0,returned:1,has_more:false},
  query:{...discoveredSnapshot.query,source:'resources',resource_id:'still-bad'}};};
 await ctx.retryConversionDiscoveryFailure(0);
 assert.match(ctx._conversionDiscoveryRetryNotice,/来源重试失败：只读发现响应身份或格式无效/);
 assert.deepEqual(Array.from(ctx._conversionDiscoveryRecovered).map(item=>item.candidate_id),['ce_retry']);
 assert.equal(ctx._conversionDiscoveryLastResult.failures[0].resource_id,'still-bad');
 assert.equal(ctx._conversionDiscoveryRetryBusy,false);
 ctx.api=async()=>{throw new Error('隔离重试失败')};
 await ctx.retryConversionDiscoveryFailure(0);
 assert.match(ctx._conversionDiscoveryRetryNotice,/来源重试失败：隔离重试失败/);
 assert.equal(ctx._conversionDiscoveryLastResult.failures[0].resource_id,'still-bad');
 ctx.api=preRetryApi;
 assert.match(source,/id="deployDiscoveryLive"[^>]*type="checkbox"/);
 live=true;await ctx.readConversionDiscovery();
 assert.equal(request.options.body,'{"live_remote":true}');assert.equal(request.options.method,'POST');
 const originalApi=ctx.api;let releaseStale;
 ctx.api=()=>new Promise(resolve=>{releaseStale=resolve});
 const stale=ctx.readConversionDiscovery();
 ctx.clearConversionDiscoveryResult();
 assert.equal(button.disabled,false);assert.match(out.html,/查询条件已变更/);
 const staleResponse=await originalApi('/unused-for-response',{});
 releaseStale(staleResponse);await stale;
 assert.match(out.html,/查询条件已变更/);assert.doesNotMatch(out.html,/隔离候选/);
 assert.match(source,/id="deployDiscoveryLive"[^>]*onchange="clearConversionDiscoveryResult\(\)"/);
 assert.match(source,/id="deployDiscoveryMode"[^>]*aria-label="按运行位置发现"/);
 mode='remote';chip=' rk3588 ';precision='fp16';live=true;ctx.api=originalApi;
 await ctx.readConversionDiscovery();
 assert.equal(request.options.body,'{"mode":"remote","chip":"rk3588","precision":"fp16","live_remote":true}');
 mode='local';live=true;
 await ctx.readConversionDiscovery();
 assert.equal(request.options.body,'{"mode":"local","chip":"rk3588","precision":"fp16"}');
 kind='rockchip';
 await ctx.readConversionDiscovery();
 assert.equal(request.options.body,'{"mode":"local","kind":"rockchip","chip":"rk3588","precision":"fp16"}');
 sdk='2.3.2';
 await ctx.readConversionDiscovery();
 assert.equal(request.options.body,'{"mode":"local","kind":"rockchip","sdk_version":"2.3.2","chip":"rk3588","precision":"fp16"}');
 const validResponse=await originalApi('/unused',{body:'{"mode":"local","kind":"rockchip","sdk_version":"2.3.2","chip":"rk3588","precision":"fp16"}'});
 const manyItems=Array.from({length:100},(_,i)=>({...validResponse.items[0],candidate_id:'many-'+i}));
 const manyResponse={...validResponse,matched:101,total:101,items:manyItems,counts:{...validResponse.counts,available:100},
  page:{limit:100,offset:0,returned:100,has_more:true}};
 ctx.api=async()=>manyResponse;await ctx.readConversionDiscovery();
 assert.match(out.html,/当前页显示 100 条/);assert.match(out.html,/下一页/);assert.doesNotMatch(out.html,/上一页/);
 ctx._conversionDiscoveryOffset=100;
 ctx.api=async(url,options)=>{request={url,options};const q=JSON.parse(options.body);return {...validResponse,matched:101,total:101,
  items:[{...validResponse.items[0],candidate_id:'last-page'}],counts:{...validResponse.counts,available:1},
  page:{limit:100,offset:100,returned:1,has_more:false},query:{...validResponse.query,offset:q.offset??0}}};
 await ctx.readConversionDiscovery();
 assert.equal(JSON.parse(request.options.body).offset,100);
 assert.match(out.html,/当前页显示 1 条/);assert.match(out.html,/上一页/);assert.doesNotMatch(out.html,/下一页/);
 ctx._conversionDiscoveryOffset=0;ctx.api=originalApi;
 ctx.api=async()=>({...validResponse,project_id:'another-project'});
 await ctx.readConversionDiscovery();
 assert.match(out.html,/只读发现响应身份或计数无效/);assert.doesNotMatch(out.html,/编辑已登记资源/);
 ctx.api=async()=>({...validResponse,matched:1});
 await ctx.readConversionDiscovery();
 assert.match(out.html,/只读发现响应身份或计数无效/);assert.doesNotMatch(out.html,/编辑已登记资源/);
 ctx.api=async()=>({...validResponse,counts:{...validResponse.counts,available:1}});
 await ctx.readConversionDiscovery();
 assert.match(out.html,/只读发现响应身份或计数无效/);assert.doesNotMatch(out.html,/编辑已登记资源/);
 ctx.api=async()=>({...validResponse,query:{...validResponse.query,chip:'different-chip'}});
 await ctx.readConversionDiscovery();
 assert.match(out.html,/只读发现响应身份或计数无效/);assert.doesNotMatch(out.html,/编辑已登记资源/);
 const agentItem={...validResponse.items[0],candidate_id:'ce_agent',source:'agent',mode:'agent',resource_id:'',node_id:'node-a',display_name:'节点甲',evidence_source:'agent_report'};
 const agentResponse={...validResponse,matched:1,total:1,items:[agentItem],counts:{...validResponse.counts,available:1},
  page:{limit:100,offset:0,returned:1,has_more:false},query:validResponse.query};
 ctx.api=async()=>agentResponse;await ctx.readConversionDiscovery();
 assert.match(out.html,/基于此候选新增资源/);assert.doesNotMatch(out.html,/编辑已登记资源/);
 let drafted=null,draftCandidate='';ctx.openDeployResourceModal=(form,candidate)=>{drafted=form;draftCandidate=candidate};
 ctx.openDiscoveryAgentResourceDraft(0);
 assert.equal(drafted.name,'节点甲 的转换资源');assert.equal(drafted.kind,'rockchip');assert.equal(drafted.mode,'agent');
 assert.equal(drafted.remark,'');assert.equal(Object.hasOwn(drafted,'node_id'),false);
 assert.equal(draftCandidate,'ce_agent');
 const emptyFiltered={...validResponse,matched:0,items:[],failures:[],counts:{...validResponse.counts,available:0},
  page:{limit:100,offset:0,returned:0,has_more:false},query:validResponse.query};
 ctx.api=async()=>emptyFiltered;await ctx.readConversionDiscovery();
 assert.match(out.html,/当前筛选下没有匹配环境/);assert.match(out.html,/resetConversionDiscoveryFilters\(\)/);
 assert.doesNotMatch(out.html,/当前读取范围未发现已读取/);
 ctx.pid=()=> 'q';
 ctx.api=async()=>({...emptyFiltered,project_id:'q',matched:1,total:1,
  items:[{...validResponse.items[0],candidate_id:'q-candidate',sdk_version:'9.9.9'}],
  counts:{...emptyFiltered.counts,available:1},page:{limit:100,offset:0,returned:1,has_more:false}});
 await ctx.readConversionDiscovery();
 assert.deepEqual(Array.from(ctx._conversionDiscoveryVersions),['9.9.9']);
 assert.equal(ctx._conversionDiscoveryVersionsProject,'q');
});

test('legacy discovery drafts keep their candidate binding until save succeeds',async()=>{
 const start=source.indexOf('  let discoveryResourceDraft=null;');
 const end=source.indexOf('\n  window.deleteDeployResource=',start);
 assert.ok(start>0&&end>start);
 let project='p',request=null,closed=false,refreshed=0,rendered=0;
 const messages=[];
 const values={drMode:'agent',drKind:'rockchip',drName:'节点甲 的转换资源',drRemark:'草稿保存'};
 const resource={id:'existing-rk',kind:'rockchip',mode:'agent',config_revision:'rev-1'};
 const agent={candidate_id:'ce_agent',kind:'rockchip',mode:'agent',state:'available',selectable:true,display_name:'节点甲'};
 const recovered={...agent,candidate_id:'ce_indexed',resource_id:resource.id};
 const ctx={window:null,pid:()=>project,esc:String,modal:()=>{closed=false},state:{deployResources:[resource]},
  document:{getElementById:id=>({value:values[id]??''})},
  api:async(url,options)=>{request={url,options};return {ok:true}},toast:message=>messages.push(message),closeModal:()=>{closed=true},
  refreshDeployResourcesV39:async()=>{refreshed++},renderDeployResources:()=>{rendered++}};
 ctx.window=ctx;vm.runInNewContext(source.slice(start,end),ctx);
 ctx.toggleDeployResourceFields=()=>{};
 ctx._conversionDiscoveryLastResult={project_id:project,items:[agent]};
 ctx._conversionDiscoveryRecovered=[recovered];
 ctx.openDiscoveryAgentResourceDraft(0);
 await ctx.saveDeployResource('');
 assert.equal(request.url,'/api/v39/deploy/resources');assert.equal(request.options.method,'POST');
 assert.equal(request.options.headers['X-Conversion-Discovery-Candidate'],'ce_agent');
 assert.equal(request.options.body,'{"name":"节点甲 的转换资源","kind":"rockchip","mode":"agent","remark":"草稿保存"}');
 assert.equal(closed,true);
 ctx.editDeployResource('existing-rk');
 await ctx.saveDeployResource('existing-rk');
 assert.equal(request.url,'/api/v39/deploy/resources/existing-rk');assert.equal(request.options.method,'PUT');
 assert.equal(Object.hasOwn(request.options.headers,'X-Conversion-Discovery-Candidate'),false);
 ctx.editDeployResource('existing-rk','ce_indexed');
 const acceptedApi=ctx.api;
 ctx.api=async()=>{throw new Error('隔离保存409')};
 await ctx.saveDeployResource('existing-rk');
 assert.equal(closed,false);assert.equal(messages.at(-1),'隔离保存409');
 ctx.api=acceptedApi;
 await ctx.saveDeployResource('existing-rk');
 assert.equal(request.options.headers['X-Conversion-Discovery-Candidate'],'ce_indexed');
 assert.equal(request.options.headers['If-Match'],'rev-1');
 assert.equal(closed,true);
 ctx.editDeployResource('existing-rk','ce_indexed');
 recovered.expires_at='2000-01-01T00:00:00Z';request=null;
 await ctx.saveDeployResource('existing-rk');
 assert.equal(request,null);assert.equal(closed,false);assert.match(messages.at(-1),/候选证据已过期/);
 ctx.closeModal();
 ctx.editDeployResource('existing-rk','ce_indexed');
 assert.equal(closed,true);
 ctx.openDiscoveryAgentResourceDraft(0);
 project='q';
 await ctx.saveDeployResource('');
 assert.equal(request,null);assert.equal(closed,false);assert.match(messages.at(-1),/请重新读取环境信息/);
 assert.equal(refreshed,3);assert.equal(rendered,3);
});
