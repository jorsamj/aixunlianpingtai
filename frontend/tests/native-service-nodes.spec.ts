import {expect,test,type Page} from '@playwright/test';
import {resolve} from 'node:path';

async function assets(page:Page){
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
}
const node={node_id:'node-arm',display_name:'边缘测试节点',connection_mode:'agent',status:'ONLINE',os_name:'Linux',architecture:'aarch64',
 agent_version:'agent-test-1',last_heartbeat_at:'2026-11-24T06:00:00Z',last_error:'最近一次心跳上报缺少磁盘信息',
 allowed_capabilities:['training','conversion'],reported_capabilities:['conversion'],effective_capabilities:['conversion'],
 resources:{cpu:{usage_percent:17},memory:{usage_percent:50,total_bytes:8589934592,available_bytes:4294967296,used_bytes:4294967296}},
 durable_tasks:[{task_id:'persist-task-1',kind:'MODEL_CONVERSION',stage:'验证产物',progress:12}],workers:[]};

test('native service nodes page exposes the authorized node management actions',async({page},info)=>{
 const writes:string[]=[];page.on('request',r=>{if(!['GET','HEAD'].includes(r.method()))writes.push(r.method()+' '+new URL(r.url()).pathname)});
 await assets(page);
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v63/service-nodes')return route.fulfill({json:{items:[node],supported_capabilities:['training','conversion']}});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/nodes');
 await expect(page.getByRole('heading',{level:1,name:'算力与节点',exact:true})).toBeVisible();
 const card=page.getByRole('article',{name:'边缘测试节点',exact:true});
 await expect(card).toContainText('在线');
 await expect(card).toContainText('2026-11-24T06:00:00Z');
 await expect(card.getByLabel('当前有效能力')).toContainText('conversion');
 await expect(card).toContainText('最近一次心跳上报缺少磁盘信息');
  const nodeSelect=page.getByRole('combobox',{name:'选择操作节点',exact:true});
  await card.locator('summary').first().focus();
  await page.keyboard.press('Enter');
  await expect(card).toContainText('persist-task-1');
  await expect(card).not.toHaveAttribute('aria-current','true');
  await card.focus();await page.keyboard.press('Enter');
  await expect(card).toHaveAttribute('aria-current','true');
  await expect(page.locator('.node-actions .el-select').filter({has:nodeSelect})).toContainText('边缘测试节点');
  await expect(page.getByRole('button',{name:'删除节点',exact:true})).toBeEnabled();
  await page.keyboard.press('Space');
  await expect(card).toHaveAttribute('aria-current','true');
  await page.keyboard.press('Tab');
  await expect(card.locator('summary').first()).toBeFocused();
  expect(await card.locator('summary').first().evaluate(element=>(element.parentElement as HTMLDetailsElement|null)?.open===true)).toBe(true);
  await page.keyboard.press('Shift+Tab');
  await expect(card).toBeFocused();
  await expect(card).toHaveAttribute('aria-current','true');
 for(const name of ['连接测试','轮换令牌','编辑节点','删除节点','新增节点']){
  await expect(page.getByRole('button',{name,exact:true})).toBeVisible();
 }
 await page.setViewportSize({width:1440,height:900});
 const actionNode=page.getByRole('combobox',{name:'选择操作节点',exact:true});
 await page.locator('.node-actions .el-select__wrapper').click();
 await page.getByRole('option',{name:'边缘测试节点',exact:true}).click();
 const deleteButton=page.getByRole('button',{name:'删除节点',exact:true});
 await expect(deleteButton).toBeEnabled();
 await deleteButton.click();
 const deleteDialog=page.getByRole('dialog',{name:'删除节点',exact:true});
 await expect(deleteDialog).toBeVisible();
 await expect(deleteDialog).toContainText('删除节点登记“node-arm”？活动任务、租约或服务端保护存在时将被拒绝。');
 const confirmDelete=deleteDialog.getByRole('button',{name:'删除',exact:true});
 const cancelDelete=deleteDialog.getByRole('button',{name:'取消',exact:true});
 for(const button of [confirmDelete,cancelDelete]){
  await expect(button).toBeVisible();
  await expect(button).toBeEnabled();
  await expect(button).toBeInViewport();
 }
 await page.screenshot({path:info.outputPath('service-node-delete-confirm.png'),animations:'disabled',fullPage:true});
 await cancelDelete.click();
 await expect(deleteDialog).toBeHidden();
 await expect(card).toBeVisible();
 await expect(page.locator('.el-select').filter({has:actionNode})).toContainText('边缘测试节点');
 await expect(deleteButton).toBeFocused();
 expect(writes).toEqual([]);
 await expect(page.getByRole('button',{name:'停止任务',exact:true})).toHaveCount(0);
 await page.getByRole('textbox',{name:'搜索节点',exact:true}).fill('不存在的节点');
 await expect(page.getByText('没有匹配的服务节点',{exact:true})).toBeVisible();
 expect(writes).toEqual([]); // no write is issued before an explicit action
 await page.goto('/app/#/projects/p/legacy/服务节点');
 await expect(page).toHaveURL(/\/app\/#\/projects\/p\/legacy\//);
 await expect(page.getByRole('heading',{level:1,name:'算力与节点',exact:true})).toBeVisible();
 const main=page.getByRole('main');
 const summary=main.getByRole('link',{name:'服务节点总览',exact:true});
 await expect(summary).toHaveAttribute('href','#/projects/p/nodes');
 await expect(main.locator('a[href="#/projects/p/nodes"]')).toHaveCount(1);
 const workbench=main.getByRole('link',{name:'打开算力与节点工作台',exact:true});
 await expect(workbench).toBeVisible();
 await expect(workbench).toHaveAttribute('href',/spa_handoff=1&project_id=p&page=%E6%9C%8D%E5%8A%A1%E8%8A%82%E7%82%B9/);
 await summary.click();
 await expect(page).toHaveURL(/\/projects\/p\/nodes$/);
 await expect(card).toBeVisible();
 // FP-03 visual evidence: creating a node now collects the Agent address.
 await page.getByRole('button',{name:'新增节点',exact:true}).click();
 const createDialog=page.getByRole('dialog',{name:'新增服务节点'});
 await expect(createDialog).toBeVisible();
 await createDialog.getByLabel('Agent 地址').first().fill('http://10.0.0.12:8722');
 await page.setViewportSize({width:1440,height:900});
 await page.screenshot({path:'../test-results/vue-catalog/service-node-agent-url-1440x900.png',animations:'disabled'});
 await page.keyboard.press('Escape');
 await expect(createDialog).toBeHidden();
 expect(writes).toEqual([]);
});

test('local Worker and mother-model readiness stay independent of Agent heartbeat and distribution',async({page})=>{
 await assets(page);
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v63/service-nodes')return route.fulfill({json:{items:[{node_id:'local',display_name:'本机节点',
   connection_mode:'local',status:'NEVER_CONNECTED',last_heartbeat_at:null,heartbeat_age_seconds:null,
   workers:[{worker_id:'local-trainer',roles:['training'],online:true}]}]}});
  if(path==='/api/v63/base-models/assets')return route.fulfill({json:{items:[{asset_id:'pt_local',name:'本机权重.pt',
   validation_status:'VERIFIED',public_mother_eligible:true,local_usage:{status:'AVAILABLE',message:'本机可用，可直接选择训练'}}]}});
  if(path==='/api/v63/base-models/node-inventory'||path==='/api/v63/base-models/installations')return route.fulfill({json:{items:[]}});
  return route.fulfill({json:{ok:true,items:[]}});
 });
 await page.goto('/app/#/projects/p/nodes');
 const card=page.getByRole('article',{name:'本机节点',exact:true});
 await expect(card).toContainText('从未收到心跳');
 await expect(card).not.toContainText('刚刚');
 await expect(card).toContainText('Worker 1/1');
 await page.getByRole('link',{name:'训练环境与母模型'}).click();
 await page.getByRole('tab',{name:'母模型资产',exact:true}).click();
 await expect(page.getByRole('row',{name:/本机权重/})).toContainText('本机可用，可直接选择训练');
 await page.getByRole('tab',{name:'节点与安装',exact:true}).click();
 await expect(page.getByRole('region',{name:'节点母模型清单'}).getByText(/没有配置远程分发节点/)).toBeVisible();
});

test('service node actions clear prior receipt on node switch and cannot change selection while busy',async({page})=>{
 await assets(page);
 const nodes=[{...node,node_id:'node-a',display_name:'节点甲'},{...node,node_id:'node-b',display_name:'节点乙',token_version:2}];
 let releaseA!:()=>void;const gateA=new Promise<void>(resolve=>{releaseA=resolve});
 let connectivityA=0,connectivityB=0;
 await page.route('**/api/**',async route=>{
  const request=route.request(),path=new URL(request.url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v63/service-nodes')return route.fulfill({json:{items:nodes,supported_capabilities:['training','conversion']}});
  if(path==='/api/v63/service-nodes/node-a/connectivity-test'){
   connectivityA++;await gateA;
   return route.fulfill({json:{node_id:'node-a',network_tested:true,network_reachable:true,heartbeat_online:true,heartbeat_status:'ONLINE',heartbeat_age_seconds:2,authentication_status:'NOT_CHECKED'}});
  }
  if(path==='/api/v63/service-nodes/node-b/connectivity-test'){
   connectivityB++;
   return route.fulfill({json:{node_id:'node-b',network_tested:true,network_reachable:true,heartbeat_online:true,heartbeat_status:'ONLINE',heartbeat_age_seconds:3,authentication_status:'NOT_CHECKED'}});
  }
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/nodes');
 const a=page.getByRole('article',{name:'节点甲',exact:true}),b=page.getByRole('article',{name:'节点乙',exact:true});
 const select=page.getByRole('combobox',{name:'选择操作节点',exact:true});
 const choose=async(name:string)=>{await page.locator('.node-actions .el-select__wrapper').click();await page.getByRole('option',{name,exact:true}).click()};
 await choose('节点甲');
 await expect(a).toHaveAttribute('aria-current','true');
 await page.getByRole('button',{name:'连接测试',exact:true}).click();
 await expect.poll(()=>connectivityA).toBe(1);
 await expect(select).toBeDisabled();
 await b.locator('h2').click();
 await expect(a).toHaveAttribute('aria-current','true');
 await expect(b).not.toHaveAttribute('aria-current','true');
 releaseA();
 await expect(page.locator('.node-action-result')).toContainText('节点 node-a 连接测试：网络可达');
 await b.locator('h2').click();
 await expect(b).toHaveAttribute('aria-current','true');
 await expect(page.locator('.node-action-result')).toHaveCount(0);
 await expect(page.getByText(/节点 node-a 连接测试/)).toHaveCount(0);
 await page.getByRole('button',{name:'连接测试',exact:true}).click();
 await expect.poll(()=>connectivityB).toBe(1);
 await expect(page.locator('.node-action-result')).toContainText('节点 node-b 连接测试：网络可达');
});
