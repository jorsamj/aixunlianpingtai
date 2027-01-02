import {expect,test,type Page} from '@playwright/test';
import {resolve} from 'node:path';

const appRoot=resolve('../static/vue-app');
const baseNode={connection_mode:'agent',status:'ONLINE',os_name:'Linux',architecture:'aarch64',agent_version:'agent-test-1',last_heartbeat_at:'2026-11-24T06:00:00Z',
 last_error:'上一次心跳上报缺少磁盘信息',allowed_capabilities:['training','conversion'],reported_capabilities:['conversion'],effective_capabilities:['conversion'],
 resources:{gpu:{gpus:[{id:'gpu0',name:'RTX 4070',memory_total_bytes:8589934592,memory_used_bytes:1073741824,memory_free_bytes:7516192768,utilization_percent:12}]},cpu:{usage_percent:17},memory:{usage_percent:50,used_bytes:4294967296,total_bytes:8589934592,available_bytes:4294967296}},
 durable_tasks:[{task_id:'persist-task-1',kind:'MODEL_CONVERSION',stage:'验证环境',progress:12}],workers:[{worker_id:'worker-1',online:true,roles:['training']}],reported_active_tasks:[],token_version:1};
const nodeA={...baseNode,node_id:'node-a',display_name:'节点 A'};
const nodeB={...baseNode,node_id:'node-b',display_name:'节点 B',token_version:2};

async function assets(page:Page){
 await page.route('**/app/**',route=>{
  const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
  return route.fulfill({path:resolve(appRoot,path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
 });
}
async function api(page:Page,state:{items:any[];writes:string[];methodDelete?:string}){
 await page.route('**/api/**',async route=>{
  const req=route.request(),path=new URL(req.url()).pathname,method=req.method();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v63/service-nodes'&&method==='GET')return route.fulfill({json:{items:state.items,supported_capabilities:['training','conversion']}});
  if(path.startsWith('/api/v63/service-nodes/')&&method==='DELETE'){
   const id=path.split('/').pop()!;state.writes.push('DELETE '+id);
   if(state.methodDelete==='mismatch')return route.fulfill({json:{ok:true,node_id:'other-node'}});
   if(state.methodDelete==='reject')return route.fulfill({status:409,json:{detail:'活动任务或租约保护拒绝删除'}});
   state.items=state.items.filter(node=>node.node_id!==id);
   return route.fulfill({json:{ok:true,node_id:id}});
  }
  return route.fulfill({json:{ok:true,items:[]}});
 });
}

test('compact node cards show core facts only and full evidence remains reachable in the detail dialog',async({page})=>{
 const state={items:[nodeA,nodeB,{...nodeB,node_id:'node-c',display_name:'节点 C'},{...nodeB,node_id:'node-d',display_name:'节点 D'}],writes:[] as string[]};
 await assets(page);await api(page,state);
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/nodes');
 const a=page.getByRole('article',{name:'节点 A',exact:true});
 await expect(a).toBeVisible();
 await expect(a).toContainText('节点 A');
 await expect(a).toContainText('在线');
 await expect(a).toContainText('RTX 4070');
 await expect(a).toContainText('中央 1 · 上报 0');
 await expect(a).toContainText('存在异常');
 await expect(a).not.toContainText('上一次心跳上报缺少磁盘信息');
 await expect(a.getByRole('button',{name:'查看详情',exact:true})).toBeVisible();
 await expect(a.getByRole('button',{name:'编辑节点 节点 A',exact:true})).toBeVisible();
 await expect(a.getByRole('button',{name:'删除节点 节点 A',exact:true})).toBeVisible();
 const columns=await page.locator('.node-card-grid').evaluate(el=>getComputedStyle(el).gridTemplateColumns.split(' ').length);
 expect(columns).toBeGreaterThanOrEqual(3);
 await a.getByRole('button',{name:'查看详情',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'节点详情 · 节点 A',exact:true});
 await expect(dialog).toBeVisible();
 await expect(dialog).toContainText('上一次心跳上报缺少磁盘信息');
 await expect(dialog).toContainText('persist-task-1');
 await expect(dialog).toContainText('worker-1');
 await expect(dialog).toContainText('Linux / aarch64');
 await expect(dialog.getByLabel('当前有效能力')).toContainText('conversion');
 await dialog.getByRole('button',{name:'关闭',exact:true}).click();
 await expect(dialog).toBeHidden();
 await page.setViewportSize({width:1366,height:768});
 await expect.poll(()=>page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 await page.screenshot({path:'../artifacts/test-runs/CL-R4-P5/node-compact-after-1366x768.png',animations:'disabled',fullPage:true});
 // Touch entry remains discoverable without hover.
 await page.emulateMedia({reducedMotion:'reduce'});
 await page.setViewportSize({width:390,height:844});
 const quick=page.locator('.node-card-compact').first().locator('.node-card-quick');
 await expect(quick.getByRole('button',{name:/编辑节点/})).toBeVisible();
 await expect(quick.getByRole('button',{name:/删除节点/})).toBeVisible();
});

test('delete confirmation is bound to the original node and invalidates when selection changes or returns',async({page})=>{
 const state={items:[{...nodeA},{...nodeB}],writes:[] as string[]};
 await assets(page);await api(page,state);
 await page.goto('/app/#/projects/p/nodes');
 const cardA=page.getByRole('article',{name:'节点 A',exact:true});
 const cardB=page.getByRole('article',{name:'节点 B',exact:true});
 await expect(cardA).toBeVisible();
 const dialogFor=()=>page.getByRole('dialog',{name:'删除节点',exact:true});
 // Switch to B during A confirmation -> zero DELETE.
 await cardA.hover();
 await cardA.getByRole('button',{name:'删除节点 节点 A',exact:true}).click();
 await expect(dialogFor()).toContainText('删除节点登记“node-a”');
 await page.evaluate(()=>{
  const target=[...document.querySelectorAll('article.node-card')].find(el=>el.getAttribute('aria-label')==='节点 B') as HTMLElement;
  target.dispatchEvent(new MouseEvent('click',{bubbles:true}));
 });
 await expect(cardB).toHaveAttribute('aria-current','true');
 await dialogFor().getByRole('button',{name:'删除',exact:true}).click();
 await expect(dialogFor()).toBeHidden();
 await page.waitForTimeout(100);
 expect(state.writes).toEqual([]);
 // A -> B -> A during confirmation must not revive the superseded confirmation.
 await cardA.hover();
 await cardA.getByRole('button',{name:'删除节点 节点 A',exact:true}).click();
 await page.evaluate(()=>{
  for(const label of ['节点 B','节点 A']){
   const target=[...document.querySelectorAll('article.node-card')].find(el=>el.getAttribute('aria-label')===label) as HTMLElement;
   target.dispatchEvent(new MouseEvent('click',{bubbles:true}));
  }
 });
 await expect(cardA).toHaveAttribute('aria-current','true');
 await dialogFor().getByRole('button',{name:'删除',exact:true}).click();
 await expect(dialogFor()).toBeHidden();
 await page.waitForTimeout(100);
 expect(state.writes).toEqual([]);
 // A fresh confirmation for A sends exactly one DELETE for A.
 await cardA.hover();
 await cardA.getByRole('button',{name:'删除节点 节点 A',exact:true}).click();
 await expect(dialogFor()).toContainText('删除节点登记“node-a”');
 await dialogFor().getByRole('button',{name:'删除',exact:true}).click();
 await expect.poll(()=>state.writes).toEqual(['DELETE node-a']);
 await expect(page.getByRole('article',{name:'节点 A',exact:true})).toHaveCount(0);
 await expect(cardB).toHaveCount(1);
 // Response identity mismatch is never treated as success.
 state.items=[{...nodeA}];state.writes=[];state.methodDelete='mismatch';
 await page.reload();
 await expect(cardA).toBeVisible();
 await page.locator('.node-actions .el-select__wrapper').click();
 await page.getByRole('option',{name:'节点 A',exact:true}).click();
 await page.getByRole('button',{name:'删除节点',exact:true}).click();
 await dialogFor().getByRole('button',{name:'删除',exact:true}).click();
 await expect(page.getByText(/删除响应节点身份不一致|删除节点失败/)).toBeVisible();
 await expect(page.getByRole('article',{name:'节点 A',exact:true})).toHaveCount(1);
 expect(state.writes).toEqual(['DELETE node-a']);
});
