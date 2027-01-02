import {expect,test,type Page,type Route} from '@playwright/test';
import {resolve} from 'node:path';

function deferred<T=void>(){
 let resolve!: (value:T|PromiseLike<T>)=>void;
 const promise=new Promise<T>(r=>{resolve=r});
 return {promise,resolve};
}

async function serveApp(page:Page){
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
}

for(const pollOrder of ['poll-before-page','page-before-poll'] as const){
 test(`Vue discovery keeps paged candidates across background resource poll (${pollOrder})`,async({page})=>{
  await page.clock.install({time:new Date('2026-12-27T04:00:00Z')});
  await serveApp(page);
  const resource={id:'local-rk',name:'本机RKNN',kind:'rockchip',mode:'local',status:'ready',config_revision:'loc-1',
   detection:{state:'checking',checked_at:'2026-12-27T03:59:00Z'}};
  const observed='2026-12-27T00:00:00Z',expires='2026-12-29T00:00:00Z';
  let resourceRequests=0;
  let holdResources=false;
  let heldResourceRoute:Route|null=null;
  let resourceGate=deferred();
  let holdNextPrevious=false;
  let heldDiscoverRoute:Route|null=null;
  let previousGate=deferred();
  const writes:string[]=[];
  const pagedItem=(candidateId:string)=>({candidate_id:candidateId,source:'local',mode:'local',kind:'rockchip',resource_id:'local-rk',node_id:'',environment_id:'local-rk',
   display_name:'本机RKNN',sdk_version:'2.3.2',targets:['rockchip'],chip_capabilities:[],state:'available',reason_code:'',reason:'',
   observed_at:observed,expires_at:expires,evidence_source:'local_cached_observation',selectable:true});
  const pagePayload=(query:any,items:any[],offset:number,hasMore:boolean)=>({ok:true,project_id:'p',read_only:true,observed_at:observed,
   query:{mode:query.mode??null,kind:query.kind??'',sdk_version:query.sdk_version??'',source:query.source??'',chip:query.chip??'',precision:query.precision??'',
    resource_id:query.resource_id??'',node_id:query.node_id??'',environment_id:query.environment_id??'',live_remote:query.live_remote??false,limit:100,offset},
   total:101,matched:101,page:{limit:100,offset,returned:items.length,has_more:hasMore},counts:{available:items.length,checking:0,not_checked:0,expired:0,unavailable:0},
   failures:[],target_notices:[],items});
  await page.route('**/api/**',async route=>{
   const request=route.request(),path=new URL(request.url()).pathname;
   if(request.method()!=='GET'&&!path.includes('/conversion-environment/discover'))writes.push(request.method()+' '+path);
   if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
   if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
   if(path.startsWith('/api/v66/projects/')&&path.endsWith('/conversion-environment/discover')){
    const query=request.postDataJSON();
    if(query.chip==='paged'&&(query.offset??0)>=100){
     return route.fulfill({json:pagePayload(query,[pagedItem('ce_tail')],100,false)});
    }
    if(query.chip==='paged'){
     const items=Array.from({length:100},(_,i)=>pagedItem('ce_local_'+i));
     if(holdNextPrevious){
      holdNextPrevious=false;heldDiscoverRoute=route;previousGate.resolve();
      return;
     }
     return route.fulfill({json:pagePayload(query,items,0,true)});
    }
    return route.fulfill({json:pagePayload(query,[],0,false)});
   }
   if(path==='/api/v39/deploy/resources'){
    resourceRequests++;
    if(holdResources){
     holdResources=false;heldResourceRoute=route;resourceGate.resolve();
     return;
    }
    const items=[{...resource,detection:{...resource.detection}},{id:'unrelated-rk',name:'其他RKNN',kind:'rockchip',mode:'local',status:'ready',config_revision:'other-1',detection:{state:'available',checked_at:'2026-12-27T03:59:00Z'}}];
    return route.fulfill({json:{ok:true,items:resourceRequests===1?[items[0]]:items}});
   }
   return route.fulfill({json:{ok:true,items:[]}});
  });
  await page.goto('/app/#/projects/p/conversion-environment');
  await expect.poll(()=>resourceRequests).toBe(1);
  const panel=page.getByLabel('转换环境只读发现');
  await panel.getByRole('textbox',{name:'按目标芯片反查',exact:true}).fill('paged');
  await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
  await expect(panel.locator('[data-candidate-id]')).toHaveCount(100);
  await panel.getByRole('button',{name:'下一页',exact:true}).click();
  await expect(panel.locator('[data-candidate-id]')).toHaveCount(1);
  await expect(panel).toContainText('当前页显示 1 条（偏移 100，每页 100）');
  const pollOnce=async()=>{
   resourceGate=deferred();holdResources=true;
   await page.clock.runFor(3000);
   await resourceGate.promise;
   if(!heldResourceRoute)throw new Error('后台资源轮询未发出请求');
   await heldResourceRoute.fulfill({json:{ok:true,items:[
    {...resource,detection:{state:'available',checked_at:'2026-12-27T04:00:00Z'}},
   ]}});
   heldResourceRoute=null;
   await expect(page.locator('.environment-grid')).toContainText('工具检测通过');
   await expect(page.locator('.environment-summary > div').filter({hasText:'检测通过'}).locator('dd')).toHaveText('1');
  };
  previousGate=deferred();holdNextPrevious=true;
  await panel.getByRole('button',{name:'上一页',exact:true}).click();
  await previousGate.promise;
  if(pollOrder==='poll-before-page'){
   await pollOnce();
   heldDiscoverRoute!.fulfill({json:{ok:true,project_id:'p',read_only:true,observed_at:observed,
    query:{mode:null,kind:'',sdk_version:'',source:'',chip:'paged',precision:'',resource_id:'',node_id:'',environment_id:'',live_remote:false,limit:100,offset:0},
    total:101,matched:101,page:{limit:100,offset:0,returned:100,has_more:true},counts:{available:100,checking:0,not_checked:0,expired:0,unavailable:0},
    failures:[],target_notices:[],items:Array.from({length:100},(_,i)=>pagedItem('ce_local_'+i))}});
   heldDiscoverRoute=null;
   await expect(panel.locator('[data-candidate-id]')).toHaveCount(100);
  }else{
   heldDiscoverRoute!.fulfill({json:{ok:true,project_id:'p',read_only:true,observed_at:observed,
    query:{mode:null,kind:'',sdk_version:'',source:'',chip:'paged',precision:'',resource_id:'',node_id:'',environment_id:'',live_remote:false,limit:100,offset:0},
    total:101,matched:101,page:{limit:100,offset:0,returned:100,has_more:true},counts:{available:100,checking:0,not_checked:0,expired:0,unavailable:0},
    failures:[],target_notices:[],items:Array.from({length:100},(_,i)=>pagedItem('ce_local_'+i))}});
   heldDiscoverRoute=null;
   await expect(panel.locator('[data-candidate-id]')).toHaveCount(100);
   await pollOnce();
   await expect(panel.locator('[data-candidate-id]')).toHaveCount(100);
  }
  await expect(panel).toContainText('当前页显示 100 条（偏移 0，每页 100）');
  await expect(panel).toContainText('只读发现匹配 101 / 共 101 个环境候选');
  await expect(panel).toContainText('关联资源证据已变化');
  await expect(panel).toContainText('请重新读取环境信息');
  await expect(panel.getByRole('button',{name:'编辑已登记资源',exact:true}).first()).toBeDisabled();
  await expect(page.locator('.environment-summary > div').first().locator('dd')).toHaveText('1');
  await page.screenshot({path:'../artifacts/test-runs/CL-R4-P5/final-05-resource-evidence-changed-disabled.png',animations:'disabled'});
  // Re-reading the environment binds the retained paged candidates to the current resource evidence.
  await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
  await expect(panel.locator('[data-candidate-id]')).toHaveCount(100);
  await expect(panel).toContainText('当前页显示 100 条（偏移 0，每页 100）');
  await expect(panel).not.toContainText('关联资源证据已变化');
  const recoveredEdit=panel.getByRole('button',{name:'编辑已登记资源',exact:true}).first();
  await expect(recoveredEdit).toBeEnabled();
  await page.screenshot({path:'../artifacts/test-runs/CL-R4-P5/final-05-recovered-candidate-editable.png',animations:'disabled'});
  await recoveredEdit.click();
  const recoveredEditor=page.getByRole('dialog',{name:'编辑部署资源',exact:true});
  await expect(recoveredEditor).toBeVisible();
  await recoveredEditor.getByRole('button',{name:'取消',exact:true}).click();
  await expect(recoveredEditor).toHaveCount(0);
  expect(writes).toEqual([]);
 });
}

test('Vue discovery keeps paged candidates across unchanged background resource poll',async({page})=>{
 await page.clock.install({time:new Date('2026-12-27T04:00:00Z')});
 await serveApp(page);
 const resource={id:'local-rk',name:'本机RKNN',kind:'rockchip',mode:'local',status:'ready',config_revision:'loc-1',
  detection:{state:'checking',checked_at:'2026-12-27T03:59:00Z'}};
 const observed='2026-12-27T00:00:00Z',expires='2026-12-29T00:00:00Z';
 const writes:string[]=[];
 const candidate=(id:string)=>({candidate_id:id,source:'local',mode:'local',kind:'rockchip',resource_id:'local-rk',node_id:'',environment_id:'local-rk',
  display_name:'本机RKNN',sdk_version:'2.3.2',targets:['rockchip'],chip_capabilities:[],state:'available',reason_code:'',reason:'',
  observed_at:observed,expires_at:expires,evidence_source:'local_cached_observation',selectable:true});
 const payload=(query:any,items:any[],offset:number,hasMore:boolean)=>({ok:true,project_id:'p',read_only:true,observed_at:observed,
  query:{mode:query.mode??null,kind:query.kind??'',sdk_version:query.sdk_version??'',source:query.source??'',chip:query.chip??'',precision:query.precision??'',
   resource_id:query.resource_id??'',node_id:query.node_id??'',environment_id:query.environment_id??'',live_remote:query.live_remote??false,limit:100,offset},
  total:101,matched:101,page:{limit:100,offset,returned:items.length,has_more:hasMore},counts:{available:items.length,checking:0,not_checked:0,expired:0,unavailable:0},
  failures:[],target_notices:[],items});
 let resourceRequests=0,holdResource=false;
 let heldResourceRoute:Route|null=null;
 let resourceGate=deferred();
 await page.route('**/api/**',async route=>{
  const request=route.request(),path=new URL(request.url()).pathname;
  if(request.method()!=='GET'&&!path.includes('/conversion-environment/discover'))writes.push(request.method()+' '+path);
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path.startsWith('/api/v66/projects/')&&path.endsWith('/conversion-environment/discover')){
   const query=request.postDataJSON();
   if(query.chip==='paged'){
    if((query.offset??0)>=100)return route.fulfill({json:payload(query,[candidate('ce_tail')],100,false)});
    return route.fulfill({json:payload(query,Array.from({length:100},(_,i)=>candidate('ce_same_'+i)),0,true)});
   }
   return route.fulfill({json:payload(query,[],0,false)});
  }
  if(path==='/api/v39/deploy/resources'){
   resourceRequests++;
   if(holdResource){
    holdResource=false;heldResourceRoute=route;resourceGate.resolve();
    return;
   }
   return route.fulfill({json:{ok:true,items:[{...resource,detection:{...resource.detection}}]}});
  }
  return route.fulfill({json:{ok:true,items:[]}});
 });
 await page.goto('/app/#/projects/p/conversion-environment');
 await expect.poll(()=>resourceRequests).toBe(1);
 const panel=page.getByLabel('转换环境只读发现');
 await panel.getByRole('textbox',{name:'按目标芯片反查',exact:true}).fill('paged');
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(100);
 await panel.getByRole('button',{name:'下一页',exact:true}).click();
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(1);
 await expect(panel).toContainText('当前页显示 1 条（偏移 100，每页 100）');
 resourceGate=deferred();holdResource=true;
 await page.clock.runFor(3000);
 await resourceGate.promise;
 if(!heldResourceRoute)throw new Error('后台资源轮询未发出请求');
 await heldResourceRoute.fulfill({json:{ok:true,items:[{...resource,detection:{...resource.detection}}]}});
 heldResourceRoute=null;
 await expect.poll(()=>resourceRequests).toBe(2);
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(1);
 await expect(panel).toContainText('当前页显示 1 条（偏移 100，每页 100）');
 await expect(panel).not.toContainText('关联资源证据已变化');
 await expect(panel.getByRole('button',{name:'编辑已登记资源',exact:true})).toBeEnabled();
 await panel.getByRole('button',{name:'上一页',exact:true}).click();
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(100);
 await expect(panel.getByRole('button',{name:'编辑已登记资源',exact:true}).first()).toBeEnabled();
 await expect(panel).not.toContainText('关联资源证据已变化');
 expect(writes).toEqual([]);
});

test('Vue discovery rejects a linked candidate after its resource revision changes',async({page})=>{
 await page.clock.install({time:new Date('2026-12-27T04:00:00Z')});
 await serveApp(page);
 const writes:string[]=[];
 let resource={id:'local-rk',name:'本机RKNN',kind:'rockchip',mode:'local',status:'ready',config_revision:'loc-1',remark:'',
  detection:{state:'checking',checked_at:'2026-12-27T03:59:00Z'}};
 let readCount=0;
 await page.route('**/api/**',route=>{
  const request=route.request(),path=new URL(request.url()).pathname;
  if(request.method()!=='GET'&&!path.includes('/conversion-environment/discover'))writes.push(request.method()+' '+path);
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path.startsWith('/api/v66/projects/')&&path.endsWith('/conversion-environment/discover')){
   const query=request.postDataJSON();
   return route.fulfill({json:{ok:true,project_id:'p',read_only:true,observed_at:'2026-12-27T00:00:00Z',
    query:{mode:query.mode??null,kind:query.kind??'',sdk_version:query.sdk_version??'',source:query.source??'',chip:query.chip??'',precision:query.precision??'',
     resource_id:query.resource_id??'',node_id:query.node_id??'',environment_id:query.environment_id??'',live_remote:query.live_remote??false,limit:100,offset:0},
    total:1,matched:1,page:{limit:100,offset:0,returned:1,has_more:false},counts:{available:1,checking:0,not_checked:0,expired:0,unavailable:0},failures:[],target_notices:[],
    items:[{candidate_id:'ce_linked',source:'local',mode:'local',kind:'rockchip',resource_id:'local-rk',node_id:'',environment_id:'local-rk',
     display_name:'本机RKNN',sdk_version:'2.3.2',targets:['rockchip'],chip_capabilities:[],state:'available',reason_code:'',reason:'',
     observed_at:'2026-12-27T00:00:00Z',expires_at:'2026-12-29T00:00:00Z',evidence_source:'local_cached_observation',selectable:true}]}});
  }
  if(path==='/api/v39/deploy/resources'){
   readCount++;
   return route.fulfill({json:{ok:true,items:[{...resource,detection:{...resource.detection}}]}});
  }
  if(path==='/api/v39/deploy/resources/local-rk'&&request.method()==='PUT'){
   const body=request.postDataJSON();
   return route.fulfill({json:{...resource,...body}});
  }
  return route.fulfill({json:{ok:true,items:[]}});
 });
 await page.goto('/app/#/projects/p/conversion-environment');
 await expect.poll(()=>readCount).toBe(1);
 const panel=page.getByLabel('转换环境只读发现');
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(1);
 await expect(panel.getByRole('button',{name:'编辑已登记资源',exact:true})).toBeEnabled();
 await panel.getByRole('button',{name:'编辑已登记资源',exact:true}).click();
 const editor=page.getByRole('dialog',{name:'编辑部署资源',exact:true});
 await expect(editor).toBeVisible();
 await editor.getByRole('textbox',{name:'备注',exact:true}).fill('关联资源变更前填写');
 resource={...resource,config_revision:'loc-2',name:'本机RKNN 已变更',detection:{state:'available',checked_at:'2026-12-27T04:00:00Z'}};
 await page.getByRole('button',{name:'刷新资源列表',exact:true}).evaluate((button:HTMLButtonElement)=>button.click());
 await expect.poll(()=>readCount).toBe(2);
 await expect(page.locator('.environment-grid')).toContainText('本机RKNN 已变更');
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(1);
 await expect(panel).toContainText('关联资源证据已变化');
 await expect(panel.getByRole('button',{name:'编辑已登记资源',exact:true})).toBeDisabled();
 await editor.getByRole('button',{name:'保存并返回',exact:true}).click();
 await expect(editor.getByRole('alert')).toContainText('候选证据已过期或失效');
 expect(writes).toEqual([]);
});

test('Vue discovery drops late responses after query or project switch',async({page})=>{
 await page.clock.setFixedTime(new Date('2026-12-27T04:00:00Z'));
 await serveApp(page);
 const writes:string[]=[];
 const pendingRoutes:Route[]=[];
 const item=(candidateId:string,resourceId:string)=>({candidate_id:candidateId,source:'local',mode:'local',kind:'rockchip',resource_id:resourceId,node_id:'',environment_id:resourceId,
  display_name:candidateId,sdk_version:'2.3.2',targets:['rockchip'],chip_capabilities:[],state:'available',reason_code:'',reason:'',
  observed_at:'2026-12-27T00:00:00Z',expires_at:'2026-12-29T00:00:00Z',evidence_source:'local_cached_observation',selectable:true});
 const payload=(project:string,candidate:ReturnType<typeof item>,query:any)=>({ok:true,project_id:project,read_only:true,observed_at:'2026-12-27T00:00:00Z',
  query:{mode:query.mode??null,kind:query.kind??'',sdk_version:query.sdk_version??'',source:query.source??'',chip:query.chip??'',precision:query.precision??'',
   resource_id:query.resource_id??'',node_id:query.node_id??'',environment_id:query.environment_id??'',live_remote:query.live_remote??false,limit:100,offset:0},
  total:1,matched:1,page:{limit:100,offset:0,returned:1,has_more:false},counts:{available:1,checking:0,not_checked:0,expired:0,unavailable:0},failures:[],target_notices:[],items:[candidate]});
 await page.route('**/api/**',async route=>{
  const request=route.request(),path=new URL(request.url()).pathname;
  if(request.method()!=='GET'&&!path.includes('/conversion-environment/discover'))writes.push(request.method()+' '+path);
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'},{id:'q',name:'项目 Q'}]});
  if(path.startsWith('/api/v66/projects/')&&path.endsWith('/conversion-environment/discover')){
   const projectId=path.split('/')[4];
   const query=request.postDataJSON();
   if(query.chip==='slow'&&projectId==='p'){pendingRoutes.push(route);return;}
   if(projectId==='q')return route.fulfill({json:payload('q',item('ce_q','q-rk'),query)});
   return route.fulfill({json:payload('p',item('ce_fast','p-rk'),query)});
  }
  if(path==='/api/v39/deploy/resources'){
   return route.fulfill({json:{ok:true,items:[{id:'p-rk',name:'P RKNN',kind:'rockchip',mode:'local',status:'ready',config_revision:'p-1',detection:{state:'available',checked_at:'2026-12-27T03:59:00Z'}}]}});
  }
  return route.fulfill({json:{ok:true,items:[]}});
 });
 await page.goto('/app/#/projects/p/conversion-environment');
 const panel=page.getByLabel('转换环境只读发现');
 const chip=panel.getByRole('textbox',{name:'按目标芯片反查',exact:true});
 await chip.fill('slow');
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect.poll(()=>pendingRoutes.length).toBe(1);
 const querySlow=pendingRoutes.shift()!;
 await chip.fill('fast');
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect(panel.locator('[data-candidate-id="ce_fast"]')).toHaveCount(1);
 await querySlow.fulfill({json:payload('p',item('ce_slow','p-rk'),{chip:'slow'})}).catch(()=>{});
 await expect(panel.locator('[data-candidate-id="ce_fast"]')).toHaveCount(1);
 await expect(panel.locator('[data-candidate-id="ce_slow"]')).toHaveCount(0);
 await chip.fill('slow');
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect.poll(()=>pendingRoutes.length).toBe(1);
 const projectSlow=pendingRoutes.shift()!;
 await page.goto('/app/#/projects/q/conversion-environment');
 await chip.fill('ignored');
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect(panel.locator('[data-candidate-id="ce_q"]')).toHaveCount(1);
 await projectSlow.fulfill({json:payload('p',item('ce_slow','p-rk'),{chip:'slow'})}).catch(()=>{});
 await expect(panel.locator('[data-candidate-id="ce_q"]')).toHaveCount(1);
 await expect(panel.locator('[data-candidate-id="ce_slow"]')).toHaveCount(0);
 expect(writes).toEqual([]);
});

for (const mode of ['agent', 'local'] as const) {
 test(`Vue ${mode} discovery rejects a candidate that expires in the resource editor`, async ({page}, info) => {
  await page.setViewportSize(mode==='agent'?{width:390,height:844}:{width:1440,height:900});
  const clock = (minute: number) => new Date(Date.UTC(2026, 11, 27, 4, minute));
  await page.clock.setFixedTime(clock(0));
  const writes: Array<{method: string; candidate: string | undefined; revision: string | undefined}> = [];
  let observations = 0;
  const resource = {id:'fixture-rk', name:'隔离本机资源', kind:'rockchip', mode:'local', config_revision:'fixture-revision', status:'ready'};
  await page.route('**/app/**', route => {
   const path = new URL(route.request().url()).pathname.slice(5) || 'index.html';
   return route.fulfill({path:resolve('../static/vue-app', path), contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**', route => {
   const request = route.request();
   const {pathname} = new URL(request.url());
   if (pathname==='/api/auth/session') return route.fulfill({json:{authenticated:true, user:{username:'隔离用户'}}});
   if (pathname==='/api/projects') return route.fulfill({json:[{id:'p', name:'隔离项目'}]});
   if (pathname==='/api/v66/projects/p/conversion-environment/discover') {
    const index = observations++;
    return route.fulfill({json:{ok:true, read_only:true, project_id:'p', observed_at:clock(index*2).toISOString(),
     query:{mode:null, kind:'', sdk_version:'', source:'', chip:'', precision:'', resource_id:'', node_id:'', environment_id:'', live_remote:false, limit:100, offset:0},
     total:1, matched:1, page:{limit:100, offset:0, returned:1, has_more:false}, counts:{available:1, checking:0, not_checked:0, expired:0, unavailable:0}, failures:[], target_notices:[],
     items:[{candidate_id:`ce_fixture_${index}`,source:mode,mode,kind:'rockchip',resource_id:mode==='agent'?'':resource.id,node_id:mode==='agent'?'fixture-node':'',
      environment_id:'fixture-environment',display_name:'隔离候选',sdk_version:'2.3.2',targets:['rockchip'],chip_capabilities:[],state:'available',reason_code:'',reason:'',
      observed_at:clock(index*2).toISOString(),expires_at:clock(index*2+1).toISOString(),evidence_source:mode==='agent'?'agent_report':'local_cached_observation',selectable:true}]}});
   }
   if (pathname.startsWith('/api/v39/deploy/resources') && request.method()!=='GET') {
    const headers = request.headers();
    writes.push({method:request.method(),candidate:headers['x-conversion-discovery-candidate'],revision:headers['if-match']});
    if (observations===1) return route.fulfill({status:409,json:{detail:'夹具中的服务端已拒绝过期候选'}});
    return route.fulfill({json:{...resource, mode, ...request.postDataJSON()}});
   }
   if (pathname==='/api/v39/deploy/resources') return route.fulfill({json:{ok:true,items:[resource]}});
   return route.fulfill({json:{ok:true,items:[]}});
  });
  await page.goto('/app/#/projects/p/conversion-environment');
  const panel = page.getByLabel('转换环境只读发现');
  const read = panel.getByRole('button',{name:'读取环境信息',exact:true});
  const choose = panel.getByRole('button',{name:mode==='agent'?'基于此候选新增资源':'编辑已登记资源',exact:true});
  const editor = page.getByRole('dialog',{name:mode==='agent'?'新增部署资源':'编辑部署资源',exact:true});
  await read.click();
  await choose.click();
  await editor.getByRole('textbox',{name:'备注',exact:true}).fill('过期前填写的备注');
  await page.clock.setFixedTime(clock(1));
  await editor.getByRole('button',{name:'保存并返回',exact:true}).click();
  await expect(editor.getByRole('alert')).toContainText('候选证据已过期或失效');
  expect(writes).toEqual([]);
  await expect(editor.getByRole('textbox',{name:'备注',exact:true})).toHaveValue('过期前填写的备注');
  await editor.screenshot({path:info.outputPath('expired-candidate-editor.png'),animations:'disabled'});

  await editor.getByRole('button',{name:'取消',exact:true}).click();
  await page.clock.setFixedTime(clock(2));
  await read.click();
  await choose.click();
  await editor.getByRole('button',{name:'保存并返回',exact:true}).click();
  await expect(editor).toBeHidden();
  expect(writes).toEqual([{method:mode==='agent'?'POST':'PUT',candidate:'ce_fixture_1',revision:mode==='agent'?undefined:'fixture-revision'}]);
 });
}

test('conversion environment reads unified candidates without save/detect side effects',async({page})=>{
 // Keep the available candidate inside its recorded evidence window.
 await page.clock.install({time:new Date('2026-12-27T00:00:00Z')});
 const writes:string[]=[];let discoverCalls=0,unrelatedResponses=0,resourceListReads=0;let query:any=null,failNext=false,unrelatedRetry=false,emptyRetry=false,put:any=null,rejectedPut:any=null,agentPost:any=null;
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',async route=>{
  const request=route.request(),path=new URL(request.url()).pathname;
  if(request.method()!=='GET'&&!path.includes('/conversion-environment/discover'))writes.push(request.method()+' '+path);
  if(path.startsWith('/api/v66/projects/')&&path.endsWith('/conversion-environment/discover')){
   const projectId=path.split('/')[4];
   discoverCalls++;
   query=request.postDataJSON();
   if(query.chip==='race')await new Promise(resolve=>setTimeout(resolve,500));
   if(failNext){failNext=false;return route.fulfill({status:503,json:{detail:'isolated discovery unavailable'}})}
   const payload:any={ok:true,project_id:projectId,read_only:true,observed_at:'2026-12-24T05:00:00Z',total:3,matched:3,
    query:{mode:query.mode??null,kind:query.kind??'',sdk_version:query.sdk_version??'',source:query.source??'',chip:query.chip??'',precision:query.precision??'',resource_id:query.resource_id??'',node_id:query.node_id??'',environment_id:query.environment_id??'',live_remote:query.live_remote??false,limit:query.limit??100,offset:query.offset??0},
 counts:{available:2,checking:0,not_checked:0,expired:0,unavailable:1},failures:[{source:'resources',resource_id:'broken',code:'resource_candidate_invalid',message:'快照记录无效'},{source:'resources',resource_id:'still-bad',code:'resource_candidate_invalid',message:'另一个快照记录仍无效'}],
    target_notices:[{template_id:'huawei',name:'华为（待关联真实适配器）',state:'unavailable',reason_code:'not_adapted',reason:'该平台模板尚未适配转换执行；当前没有由其生成可执行候选，未进行真实探测或转换'}],
    scope:{resources_snapshot:'read',agent_registry:'read',local_runtime:'read',configured_python:'not_configured',configured_containers:'not_configured',live_remote:'not_requested'},
    items:[
     {candidate_id:'ce_local',source:'local',mode:'local',kind:'rockchip',resource_id:'local-rk',node_id:'',environment_id:'/venv/python',display_name:'本机RKNN',sdk_version:'2.3.2',targets:['rockchip'],chip_capabilities:[{chip:'rk3588',precisions:['fp16','int8'],evidence_source:'sdk_probe'}],state:'available',reason_code:'',reason:'已有证据',observed_at:'2026-12-24T04:50:00Z',expires_at:'2026-12-31T04:50:00Z',evidence_source:'local_cached_observation',selectable:true},
     {candidate_id:'ce_node',source:'agent',mode:'agent',kind:'rockchip',resource_id:'',node_id:'node-a',environment_id:'node-a',display_name:'节点甲',sdk_version:'2.3.2',targets:['rockchip'],chip_capabilities:[{chip:'rk3588',precisions:['fp16'],evidence_source:'agent_report'}],state:'available',reason_code:'',reason:'节点上报',observed_at:'2026-12-24T04:55:00Z',expires_at:'',evidence_source:'agent_report',selectable:true},
     {candidate_id:'ce_remote',source:'remote',mode:'remote',kind:'rockchip',resource_id:'remote-rk',node_id:'',environment_id:'remote-rk',display_name:'远程不可用',sdk_version:'',targets:[],chip_capabilities:[],state:'unavailable',reason_code:'remote_unavailable',reason:'远程服务不可用：HTTP 502',observed_at:'',expires_at:'',evidence_source:'remote_health',selectable:false},
   ]};
   payload.page={limit:query.limit??100,offset:query.offset??0,returned:payload.items.length,has_more:false};
   if(query.chip==='empty-filter'){
    payload.matched=0;payload.items=[];payload.failures=[];
    payload.counts={available:0,checking:0,not_checked:0,expired:0,unavailable:0};
    payload.page={limit:100,offset:0,returned:0,has_more:false};
   }
   if(query.chip==='no-candidates'){
    payload.matched=0;payload.total=0;payload.items=[];payload.failures=[];
    payload.counts={available:0,checking:0,not_checked:0,expired:0,unavailable:0};
    payload.page={limit:100,offset:0,returned:0,has_more:false};
   }
   if(query.chip==='all-failed'){
    payload.matched=0;payload.total=0;payload.items=[];payload.failures=[{source:'local_runtime',code:'host_runtime_unreadable',message:'隔离本机读取失败'}];
    payload.counts={available:0,checking:0,not_checked:0,expired:0,unavailable:0};
    payload.page={limit:100,offset:0,returned:0,has_more:false};
   }
   if(query.source==='resources'&&query.resource_id==='broken'){
  payload.matched=1;payload.items=[{...payload.items[0],candidate_id:'ce_recovered',sdk_version:'2.3.9'}];payload.failures=[{source:'resources',resource_id:'still-bad',code:'resource_candidate_invalid',message:'另一个快照记录仍无效'}];
    payload.counts={available:1,checking:0,not_checked:0,expired:0,unavailable:0};
    payload.page={limit:100,offset:0,returned:1,has_more:false};
   }
   if(query.source==='resources'&&query.resource_id==='still-bad'){
    if(emptyRetry)return route.fulfill({json:{...payload,matched:0,total:0,items:[],failures:[],counts:{available:0,checking:0,not_checked:0,expired:0,unavailable:0},page:{limit:100,offset:0,returned:0,has_more:false}}});
    if(unrelatedRetry){unrelatedResponses++;return route.fulfill({json:{...payload,matched:0,total:0,items:[],failures:[{source:'resources',code:'resource_candidate_invalid',message:'另一条无ID损坏行'}],
     counts:{available:0,checking:0,not_checked:0,expired:0,unavailable:0},page:{limit:100,offset:0,returned:0,has_more:false}}});}
    payload.matched=0;payload.total=0;payload.items=[];payload.failures=[{source:'resources',code:'resource_snapshot_unreadable',message:'资源快照不可读或格式损坏，未尝试修复：JSONDecodeError'}];
    payload.counts={available:0,checking:0,not_checked:0,expired:0,unavailable:0};
    payload.page={limit:100,offset:0,returned:0,has_more:false};
    payload.scope={...payload.scope,resources_snapshot:'unavailable'};
   }
   if(query.chip==='rk3576')payload.matched=2;
   if(query.chip==='bad-counts')delete payload.counts.expired;
   if(query.chip==='dup-ids')payload.items[1].candidate_id=payload.items[0].candidate_id;
   if(query.chip==='missing-field')delete payload.items[0].source;
   if(query.chip==='wrong-echo')payload.query.chip='different-chip';
   if(query.chip==='bad-failure-source')payload.failures[0].source='not-a-source';
   if(query.chip==='paged'){
    if((query.offset??0)>=100){
     payload.items=[{...payload.items[0],candidate_id:'ce_tail'}];payload.matched=101;payload.total=101;
     payload.counts={available:1,checking:0,not_checked:0,expired:0,unavailable:0};
     payload.page={limit:100,offset:100,returned:1,has_more:false};
    }else{
     payload.items=Array.from({length:100},(_,i)=>({...payload.items[0],candidate_id:'ce_local_'+i}));
     payload.matched=101;payload.total=101;payload.counts={available:100,checking:0,not_checked:0,expired:0,unavailable:0};
     payload.page={limit:100,offset:0,returned:100,has_more:true};
    }
   }
   return route.fulfill({json:payload});
  }
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'},{id:'q',name:'项目 Q'}]});
  if(path==='/api/v39/deploy/resources/local-rk/detect/start'){
   await new Promise(resolve=>setTimeout(resolve,300));
   return route.fulfill({json:{id:'local-rk',name:'本机RKNN',kind:'rockchip',mode:'local',status:'ready',targets:['rockchip'],supported_chips:['rk3588'],supported_precisions:['fp16','int8'],config_revision:'loc-1',detection:{state:'checking',checked_at:'2026-12-24T06:00:00Z'}}});
  }
  if(path==='/api/v39/deploy/resources/local-rk'&&request.method()==='PUT'){
   const body=request.postDataJSON();put={headers:request.headers(),body};
   const requestCandidate=Object.entries(request.headers()).find(([key])=>key.toLowerCase()==='x-conversion-discovery-candidate')?.[1];
   if(body.python_path==='/changed/python'&&requestCandidate){
    rejectedPut=put;
    return route.fulfill({status:409,json:{detail:'已选择的发现证据对应原配置，配置变更不能沿用，请取消并重新读取或检测后再保存，未写入本次修改。'}});
   }
   return route.fulfill({json:{id:'local-rk',name:body.name,kind:body.kind,mode:body.mode,status:'ready',targets:['rockchip'],supported_chips:['rk3588'],supported_precisions:['fp16','int8'],remark:body.remark,config_revision:'loc-1',detection:{state:'available'}}});
  }
  if(path==='/api/v39/deploy/resources'&&request.method()==='POST'){
   const body=request.postDataJSON();agentPost={headers:request.headers(),body};
   return route.fulfill({json:{id:'agent-new-1',name:body.name,kind:body.kind,mode:'agent',status:'unchecked',targets:[],remark:body.remark||'',config_revision:'agent-new-1',detection:{state:'not_checked'}}});
  }
  if(path==='/api/v39/deploy/resources'&&request.method()==='GET'){
   resourceListReads++;
   return route.fulfill({json:{ok:true,items:[{id:'local-rk',name:'本机RKNN',kind:'rockchip',mode:'local',status:'ready',config_revision:'loc-1',remark:'',targets:['rockchip'],supported_chips:['rk3588'],supported_precisions:['fp16','int8'],detection:{state:'available'}}]}});
  }
  return route.fulfill({json:{ok:true,items:[]}});
 });
 await page.goto('/app/#/projects/p/conversion-environment');
 await expect(page.locator('.page-toolbar > p').filter({hasText:'转换资源'})).toHaveCount(0);
 const panel=page.getByLabel('转换环境只读发现');
 await expect(panel).toBeVisible();
 await expect(page.locator('#workspace-page-actions .el-button')).toHaveCount(0);
 await panel.getByRole('textbox',{name:'按目标芯片反查',exact:true}).fill('rk3588');
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect.poll(()=>query).toEqual({chip:'rk3588'});
 await expect(panel).toContainText('只读发现匹配 3 / 共 3 个环境候选');
 await expect(panel).toContainText('有 2 项读取不完整');
 await expect(panel).toContainText('单条资源配置无效');
 await expect(panel).toContainText('下一步：检查该资源的类型、模式、身份字段或隔离损坏记录后再试');
 await expect(panel.locator('[title="resource_candidate_invalid"]')).toHaveCount(2);
 await expect(panel.getByRole('note')).toContainText('华为（待关联真实适配器） · 尚未适配转换执行；未进行真实探测或转换');
 await expect(panel).toContainText('读取范围：资源快照已读取 · Agent注册表已读取 · 当前宿主已读取 · 授权解释器清单未配置授权清单 · 容器清单未配置授权清单 · 远程元数据本次未请求');
 await expect(page.locator('#discoveryVersionOptions option')).toHaveCount(1);
 await expect(page.locator('#discoveryVersionOptions option')).toHaveAttribute('value','2.3.2');
 await panel.getByRole('textbox',{name:'按目标芯片反查',exact:true}).fill('empty-filter');
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect(panel).toContainText('当前筛选下没有匹配环境；可清除筛选或调整条件后重新读取');
 await expect(panel.getByRole('button',{name:'清除筛选',exact:true})).toBeVisible();
 await panel.getByRole('button',{name:'清除筛选',exact:true}).click();
 await expect(panel.getByRole('textbox',{name:'按目标芯片反查',exact:true})).toHaveValue('');
 await panel.getByRole('textbox',{name:'按目标芯片反查',exact:true}).fill('rk3588');
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(3);
 await panel.getByRole('textbox',{name:'按目标芯片反查',exact:true}).fill('no-candidates');
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect(panel).toContainText('当前读取范围未发现已读取的环境候选。未配置的来源不等同于未安装，也不会自动执行检测');
 await panel.getByRole('textbox',{name:'按目标芯片反查',exact:true}).fill('all-failed');
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect(panel).toContainText('本次读取未能取得环境候选，请查看失败来源原因后重试；不会自动检测或登记资源');
 await expect(panel).toContainText('隔离本机读取失败');
 await panel.getByRole('textbox',{name:'按目标芯片反查',exact:true}).fill('rk3588');
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(3);
 await panel.getByRole('button',{name:'重试此来源',exact:true}).first().click();
 await expect.poll(()=>query).toEqual({chip:'rk3588',source:'resources',resource_id:'broken'});
 await expect(page.getByText('来源重试成功，已展示恢复候选；主列表计数保持不变。',{exact:true})).toBeVisible();
 await expect(panel).toContainText('有 1 项读取不完整');
 await expect(panel).toContainText('另一个快照记录仍无效');
 await expect(panel).not.toContainText('快照记录无效');
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(3);
 await expect(panel.getByLabel('来源重试恢复的候选').locator('[data-recovered-id]')).toHaveCount(1);
 await expect(panel.getByLabel('来源重试恢复的候选')).toContainText('来源重试恢复 1 个候选');
 await expect(page.locator('#discoveryVersionOptions option')).toHaveCount(2);
 await expect(page.locator('#discoveryVersionOptions option[value="2.3.9"]')).toHaveCount(1);
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(3);
 await expect(panel).toContainText('本机RKNN');
 await expect(panel).toContainText('节点甲');
 await expect(panel).toContainText('有可用证据');
 await expect(panel).toContainText('瑞芯微 RKNN');
 await expect(panel).toContainText('本机已登记检测');
 await expect(panel.locator('.environment-discovery-list [title^="编辑已登记资源："]')).toHaveCount(1);
 await expect(panel.getByLabel('来源重试恢复的候选').locator('[title^="编辑已登记资源："]')).toHaveCount(1);
 await expect(panel.getByRole('button',{name:'基于此候选新增资源',exact:true})).toHaveAttribute('title','基于 节点甲 新增资源（不锁定节点）');
 await expect(panel.locator('.environment-discovery-list [title="local_cached_observation"]')).toHaveCount(1);
 await expect(panel.locator('.environment-discovery-list [title="2026-12-24T04:50:00Z"]')).toHaveCount(1);
 await expect(panel.getByLabel('来源重试恢复的候选').locator('[title="local_cached_observation"]')).toHaveCount(1);
 await expect(panel).toContainText('不登记资源、不触发 SDK 检测、不保存密钥');
 await expect(panel.locator('.environment-discovery-list').getByRole('button',{name:'编辑已登记资源',exact:true})).toHaveCount(1);
 await expect(panel.getByLabel('来源重试恢复的候选').getByRole('button',{name:'编辑已登记资源',exact:true})).toHaveCount(1);
 await panel.getByRole('button',{name:'重试此来源',exact:true}).click();
 await expect.poll(()=>query).toEqual({chip:'rk3588',source:'resources',resource_id:'still-bad'});
 await expect(page.getByText('来源重试成功，已展示恢复候选；主列表计数保持不变。',{exact:true})).toHaveCount(0);
 await expect(panel).toContainText('资源快照不可读');
 await expect(panel).toContainText('影响范围：整个来源（本来源全部对象）');
 await expect(panel.locator('.environment-discovery-failures li')).toHaveAttribute('data-failure-resource-id','still-bad');
 await expect(panel).toContainText('读取范围：资源快照读取失败');
 await expect(panel).toContainText('读取范围：资源快照读取失败 · Agent注册表已读取 · 当前宿主已读取');
 await expect(panel).toContainText('有 1 项读取不完整');
 await expect(panel.locator('.environment-discovery-list')).toContainText('本机RKNN');
 await expect(panel.getByLabel('来源重试恢复的候选').locator('[data-recovered-id]')).toHaveCount(1);
 await expect(panel.getByRole('button',{name:'重试此来源',exact:true})).toHaveCount(1);
 unrelatedRetry=true;
 const beforeUnrelated=discoverCalls;
 await panel.getByRole('button',{name:'重试此来源',exact:true}).click();
 await expect.poll(()=>discoverCalls).toBe(beforeUnrelated+1);
 await expect.poll(()=>unrelatedResponses).toBe(1);
 await expect.poll(()=>query).toEqual({chip:'rk3588',source:'resources',resource_id:'still-bad'});
 await expect(page.getByText('来源重试成功，已展示恢复候选；主列表计数保持不变。',{exact:true})).toHaveCount(0);
 await expect(page.getByText('来源重试未返回当前对象结果；原失败保留，请重新读取并核验。',{exact:true})).toBeVisible();
 await expect(panel).toContainText('资源快照不可读');
 await expect(panel).not.toContainText('另一条无ID损坏行');
 await expect(panel).toContainText('影响范围：整个来源（本来源全部对象）');
 await expect(panel.locator('.environment-discovery-list')).toContainText('本机RKNN');
 await expect(panel.getByLabel('来源重试恢复的候选').locator('[data-recovered-id]')).toHaveCount(1);
 emptyRetry=true;unrelatedRetry=false;
 await panel.getByRole('button',{name:'重试此来源',exact:true}).click();
 await expect(page.getByText('来源重试成功，此来源没有可展示候选。',{exact:true})).toBeVisible();
 await expect(panel.locator('.environment-discovery-failures li')).toHaveCount(0);
 await expect(panel).toContainText('读取范围：资源快照已读取 · Agent注册表已读取 · 当前宿主已读取');
 await expect(panel.locator('.environment-discovery-list')).toContainText('本机RKNN');
 await expect(panel.getByLabel('来源重试恢复的候选').locator('[data-recovered-id]')).toHaveCount(1);
 await expect(panel.getByRole('button',{name:'基于此候选新增资源',exact:true})).toHaveCount(1);
 await panel.getByRole('button',{name:'基于此候选新增资源',exact:true}).click();
 const newDialog=page.getByRole('dialog',{name:'新增部署资源',exact:true});
 await expect(newDialog).toBeVisible();
 await expect(newDialog.getByRole('textbox',{name:'资源名称',exact:true})).toHaveValue('节点甲 的转换资源');
 await expect(newDialog.getByRole('combobox',{name:'运行位置',exact:true}).locator('xpath=ancestor::div[contains(@class,"el-select__wrapper")][1]')).toContainText('服务节点 Agent');
 await newDialog.getByRole('button',{name:'取消',exact:true}).click();
 await expect(newDialog).toHaveCount(0);
 failNext=true;
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect(panel.getByRole('alert').filter({hasText:'isolated discovery unavailable'})).toBeVisible();
 await expect(panel.getByRole('button',{name:'编辑已登记资源',exact:true})).toBeDisabled();
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(3);
 await expect(panel).toContainText('上次成功读取');
 await expect(panel).toContainText('已失效：当前条件或读取结果不可用于编辑或保存');
 await expect(panel).not.toContainText('其余候选仍可使用');
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect(panel.getByRole('button',{name:'编辑已登记资源',exact:true})).toBeEnabled();
 await expect(panel).toContainText('有 2 项读取不完整；其余候选仍可使用');
 await expect(panel).not.toContainText('上次成功读取');
 await panel.getByRole('textbox',{name:'按目标芯片反查',exact:true}).fill('race');
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await panel.getByRole('textbox',{name:'按目标芯片反查',exact:true}).fill('rk3588');
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect.poll(()=>query).toEqual({chip:'rk3588'});
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(3);
 await page.waitForTimeout(800);
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(3);
 await expect(panel.getByRole('button',{name:'编辑已登记资源',exact:true})).toBeEnabled();
 await expect(panel).not.toContainText('转换环境发现响应身份或格式无效');
 await expect.poll(()=>query).toEqual({chip:'rk3588'});
 await panel.getByRole('button',{name:'编辑已登记资源',exact:true}).click();
 const editor=page.getByRole('dialog',{name:'编辑部署资源',exact:true});
 await expect(editor).toBeVisible();
 await editor.getByRole('button',{name:'取消',exact:true}).click();
 await expect(editor).toHaveCount(0);
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(3);
 await page.getByRole('button',{name:'检测',exact:true}).first().click();
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(0);
 await expect(page.locator('.environment-grid')).toContainText('检测中');
 // Let the single background resource poll settle to the stable available state before reading/paging candidates.
 const beforePoll=resourceListReads;
 await page.clock.runFor(3000);
 await expect.poll(()=>resourceListReads).toBe(beforePoll+1);
 await expect(page.locator('.environment-grid')).toContainText('工具检测通过');
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(0);
 expect(writes).toEqual(['POST /api/v39/deploy/resources/local-rk/detect/start']);
 const liveToggle=panel.getByRole('checkbox',{name:'同时读取远程服务元数据（显式只读）',exact:true});
 const liveControl=panel.locator('.el-checkbox').filter({hasText:'同时读取远程服务元数据（显式只读）'});
 await expect(liveToggle).not.toBeChecked();
 await liveControl.click();
 await expect(liveToggle).toBeChecked();
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(0);
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect.poll(()=>query).toEqual({chip:'rk3588',live_remote:true});
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(3);
 await liveControl.click();
 await expect(liveToggle).not.toBeChecked();
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(0);
 await page.getByRole('combobox',{name:'按运行位置发现',exact:true}).locator('xpath=ancestor::div[contains(@class,"el-select__wrapper")][1]').click();
 await page.getByRole('option',{name:'本机',exact:true}).click();
 await expect(liveToggle).toBeDisabled();
 await expect(liveToggle).not.toBeChecked();
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(0);
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect.poll(()=>query).toEqual({mode:'local',chip:'rk3588'});
 await panel.getByRole('textbox',{name:'按目标芯片反查',exact:true}).fill('rk3576');
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(0);
 await expect(panel).not.toContainText('只读发现匹配 3 / 共 3');
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect(panel.getByRole('alert')).toContainText('转换环境发现响应身份或格式无效');
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(0);
 for(const invalid of ['bad-counts','dup-ids','missing-field','wrong-echo','bad-failure-source']){
  await panel.getByRole('textbox',{name:'按目标芯片反查',exact:true}).fill(invalid);
  await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
  await expect(panel.getByRole('alert')).toContainText('转换环境发现响应身份或格式无效');
  await expect(panel.locator('[data-candidate-id]')).toHaveCount(0);
 }
 await panel.getByRole('textbox',{name:'按目标芯片反查',exact:true}).fill('rk3588');
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(3);
 await page.getByRole('combobox',{name:'按工具链发现',exact:true}).locator('xpath=ancestor::div[contains(@class,"el-select__wrapper")][1]').click();
 await expect(page.getByRole('option',{name:'NVIDIA TensorRT',exact:true})).toHaveCount(1);
 await expect(page.getByRole('option',{name:'Ultralytics 导出',exact:true})).toHaveCount(1);
 await expect(page.getByRole('option',{name:'PaddleDetection 导出',exact:true})).toHaveCount(1);
 await page.getByRole('option',{name:'瑞芯微 RKNN',exact:true}).click();
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(0);
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect.poll(()=>query).toEqual({mode:'local',kind:'rockchip',chip:'rk3588'});
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(3);
 await panel.getByRole('combobox',{name:'按SDK版本筛选',exact:true}).fill('2.3.2');
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(0);
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect.poll(()=>query).toEqual({mode:'local',kind:'rockchip',sdk_version:'2.3.2',chip:'rk3588'});
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(3);
 await panel.getByRole('textbox',{name:'按目标芯片反查',exact:true}).fill('paged');
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(100);
 await expect(panel).toContainText('当前页显示 100 条（偏移 0，每页 100）');
 await panel.getByRole('button',{name:'下一页',exact:true}).click();
 await expect.poll(()=>query).toEqual({mode:'local',kind:'rockchip',sdk_version:'2.3.2',chip:'paged',offset:100});
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(1);
 await expect(panel).toContainText('当前页显示 1 条（偏移 100，每页 100）');
 await panel.getByRole('button',{name:'上一页',exact:true}).click();
 await expect.poll(()=>query).toEqual({mode:'local',kind:'rockchip',sdk_version:'2.3.2',chip:'paged'});
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(100);
 await expect(panel).not.toContainText('关联资源证据已变化');
 await expect(panel.getByRole('button',{name:'编辑已登记资源',exact:true}).first()).toBeEnabled();
 await panel.getByRole('button',{name:'编辑已登记资源',exact:true}).first().click();
 let candidateEditor=page.getByRole('dialog',{name:'编辑部署资源',exact:true});
 await expect(candidateEditor).toBeVisible();
 await page.screenshot({path:'../artifacts/test-runs/CL-R4-P5/final-05-edit-dialog-open-1440x900.png',animations:'disabled'});
 await candidateEditor.getByRole('textbox',{name:'Python 路径',exact:true}).fill('/changed/python');
 await candidateEditor.getByRole('button',{name:'保存并返回',exact:true}).click();
 await expect(candidateEditor).toBeVisible();
 await expect(candidateEditor.getByRole('alert')).toContainText('配置变更不能沿用');
 const rejectedHeaders=Object.fromEntries(Object.entries(rejectedPut?.headers||{}).map(([key,value])=>[key.toLowerCase(),value]));
 expect(rejectedHeaders['x-conversion-discovery-candidate']).toBe('ce_local_0');
 await candidateEditor.getByRole('button',{name:'取消',exact:true}).click();
 await expect(candidateEditor).toHaveCount(0);
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(100);
 await panel.getByRole('button',{name:'编辑已登记资源',exact:true}).first().click();
 candidateEditor=page.getByRole('dialog',{name:'编辑部署资源',exact:true});
 await candidateEditor.getByRole('textbox',{name:'备注',exact:true}).fill('候选证据保存验证');
 await candidateEditor.getByRole('button',{name:'保存并返回',exact:true}).click();
 await expect(candidateEditor).toHaveCount(0);
 const savedHeaders=Object.fromEntries(Object.entries(put?.headers||{}).map(([key,value])=>[key.toLowerCase(),value]));
 expect(savedHeaders['if-match']).toBe('loc-1');
 expect(savedHeaders['x-conversion-discovery-candidate']).toBe('ce_local_0');
 expect(put?.body?.remark).toBe('候选证据保存验证');
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(0);
 await panel.getByRole('textbox',{name:'按目标芯片反查',exact:true}).fill('rk3588');
 await panel.getByRole('button',{name:'读取环境信息',exact:true}).click();
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(3);
 await panel.getByRole('button',{name:'基于此候选新增资源',exact:true}).click();
 const agentDialog=page.getByRole('dialog',{name:'新增部署资源',exact:true});
 await expect(agentDialog).toBeVisible();
 await agentDialog.getByRole('textbox',{name:'备注',exact:true}).fill('Agent候选草稿保存');
 await agentDialog.getByRole('button',{name:'保存并返回',exact:true}).click();
 await expect(agentDialog).toHaveCount(0);
 expect(agentPost?.body).toEqual({name:'节点甲 的转换资源',kind:'rockchip',mode:'agent',remark:'Agent候选草稿保存'});
 const postHeaders=Object.fromEntries(Object.entries(agentPost?.headers||{}).map(([key,value])=>[key.toLowerCase(),value]));
 expect(postHeaders['x-conversion-discovery-candidate']).toBe('ce_node');
 expect(postHeaders['if-match']).toBeUndefined();
 expect(JSON.stringify(agentPost?.body)).not.toContain('node-a');
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(0);
 await page.getByRole('button',{name:'编辑',exact:true}).first().click();
 const manualDialog=page.getByRole('dialog',{name:'编辑部署资源',exact:true});
 await expect(manualDialog).toBeVisible();
 await manualDialog.getByRole('textbox',{name:'Python 路径',exact:true}).fill('/changed/python');
 await manualDialog.getByRole('textbox',{name:'备注',exact:true}).fill('普通手工编辑配置');
 await manualDialog.getByRole('button',{name:'保存并返回',exact:true}).click();
 await expect(manualDialog).toHaveCount(0);
 const manualHeaders=Object.fromEntries(Object.entries(put?.headers||{}).map(([key,value])=>[key.toLowerCase(),value]));
 expect(manualHeaders['x-conversion-discovery-candidate']).toBeUndefined();
 expect(manualHeaders['if-match']).toBe('loc-1');
 expect(put?.body?.python_path).toBe('/changed/python');
 expect(put?.body?.remark).toBe('普通手工编辑配置');
 await page.goto('/app/#/projects/q/conversion-environment');
 await expect(panel).toBeVisible();
 await expect(panel.locator('[data-candidate-id]')).toHaveCount(0);
 await expect(panel).not.toContainText('只读发现匹配 3 / 共 3');
 await expect(page.locator('#discoveryVersionOptions option')).toHaveCount(0);
 await expect(panel.getByRole('button',{name:'编辑已登记资源',exact:true})).toHaveCount(0);
 expect(writes).toEqual(['POST /api/v39/deploy/resources/local-rk/detect/start','PUT /api/v39/deploy/resources/local-rk','PUT /api/v39/deploy/resources/local-rk','POST /api/v39/deploy/resources','PUT /api/v39/deploy/resources/local-rk']);
});
