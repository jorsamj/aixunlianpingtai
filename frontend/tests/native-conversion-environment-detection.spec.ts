import {expect,test,type Page} from '@playwright/test';
import {resolve} from 'node:path';

async function serve(page:Page,items:any[]){
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v39/deploy/resources'&&route.request().method()==='GET')return route.fulfill({json:{ok:true,items}});
  return route.fulfill({json:{ok:true,items:[]}});
 });
}
const resource=(id:string,name:string,extra:Record<string,unknown>)=>({id,name,kind:'rockchip',mode:'local',status:'ready',targets:['rockchip'],remark:'',...extra});

test('conversion detection start and result-read keep independent loading, identity and no duplicate start',async({page})=>{
 const item=resource('start-one','独立加载资源',{detection:{state:'not_checked'}});
 let starts=0,reads=0,releaseStart:()=>void=()=>{},releaseRead:()=>void=()=>{};
 const startGate=new Promise<void>(resolve=>{releaseStart=resolve}),readGate=new Promise<void>(resolve=>{releaseRead=resolve});
 await serve(page,[item]);
 await page.route('**/api/v39/deploy/resources/start-one/detect/start',async route=>{
  starts++;await startGate;return route.fulfill({json:{...item,status:'ready',detection:{state:'checking',checked_at:null}}});
 });
 await page.route('**/api/v39/deploy/resources/start-one/detect/status',async route=>{
  reads++;await readGate;return route.fulfill({json:{...item,status:'ready',detection:{state:'available',checked_at:'2026-12-24T04:00:00Z'}}});
 });
 await page.goto('/app/#/projects/p/conversion-environment');
 const card=page.locator('.environment-resource').filter({hasText:'独立加载资源'});
 const start=card.getByRole('button',{name:'检测',exact:true});
 const read=card.getByRole('button',{name:'读取检测结果',exact:true});
 await start.click();
 await expect.poll(()=>starts).toBe(1);
 await expect(start).toHaveClass(/is-loading/);
 await expect(start).toHaveAttribute('aria-busy','true');
 await expect(read).not.toHaveClass(/is-loading/);
 await expect(read).toHaveAttribute('aria-busy','false');
 await expect(read).toBeDisabled();
 releaseStart();
 await expect(card.locator('.el-tag')).toHaveText('检测中');
 await expect(start).toBeDisabled();
 await expect(read).toBeEnabled();
 await expect(read).not.toHaveClass(/is-loading/);
 expect(starts).toBe(1);
 await read.click();
 await expect.poll(()=>reads).toBe(1);
 await expect(read).toHaveClass(/is-loading/);
 await expect(read).toHaveAttribute('aria-busy','true');
 await expect(start).toBeDisabled();
 await expect(start).not.toHaveClass(/is-loading/);
 releaseRead();
 await expect(card.locator('.el-tag')).toHaveText('检测通过');
 await expect(card).toContainText('当前检测通过');
 expect(starts).toBe(1);
 expect(reads).toBe(1);
});

test('conversion detection summary, conflict safety and every filter use the same canonical classification',async({page})=>{
 const items=[
  resource('available','正常通过',{detection:{state:'available'}}),
  resource('tool-missing','工具不可用',{detection:{state:'unavailable',error:'未发现 RKNN 工具链'}}),
  resource('request-failed','请求失败',{detection:{state:'failed',error:'探测请求超时'}}),
  resource('checking','检测进行中',{detection:{state:'checking'}}),
  resource('not-checked','尚未检测',{detection:{state:'not_checked'}}),
  resource('expired','证据过期',{detection:{state:'expired'}}),
  resource('conflict','冲突待核验',{status:'unchecked',detection:{state:'available'}}),
  resource('unknown','未知状态',{detection:{state:'mystery'}}),
 ];
 await serve(page,items);
 await page.goto('/app/#/projects/p/conversion-environment');
 const summary=page.locator('.environment-summary');
 const count=async(label:string)=>Number((await summary.locator('div').filter({hasText:label}).locator('dd').textContent())?.trim());
 expect(await count('检测通过')).toBe(1);
 expect(await count('检测未通过')).toBe(2);
 expect(await count('工具不可用')).toBe(1);
 expect(await count('检测请求失败')).toBe(1);
 expect(await count('检测中')).toBe(1);
 expect(await count('待检测')).toBe(1);
 expect(await count('已过期')).toBe(1);
 expect(await count('待核验')).toBe(2);
 const conflict=page.locator('.environment-resource').filter({hasText:'冲突待核验'});
 await expect(conflict.locator('.el-tag')).toHaveText('待核验');
 await expect(conflict).toContainText('当前未证实');
 await expect(conflict).not.toContainText('检测通过');
 await expect(page.locator('.environment-resource').filter({hasText:'请求失败'})).toContainText('探测请求超时');
 const select=page.getByRole('combobox',{name:'按检测状态筛选',exact:true}).locator('xpath=ancestor::div[contains(@class,"el-select__wrapper")][1]');
 const choose=async(label:string)=>{
  await select.click();await page.getByRole('option',{name:label,exact:true}).click();
  await expect(page.locator('.environment-resource')).toHaveCount(label==='检测未通过（全部）'?2:label==='工具不可用（检测未通过）'?1:label==='检测请求失败（检测未通过）'?1:label==='检测中'?1:label==='待检测'?1:label==='检测已过期'?1:label==='待核验'?2:1);
 };
 await choose('检测未通过（全部）');
 await expect(page.locator('.environment-filters')).toContainText('2 / 8 项');
 await choose('工具不可用（检测未通过）');
 await expect(page.locator('.environment-resource')).toContainText('工具不可用');
 await choose('检测请求失败（检测未通过）');
 await expect(page.locator('.environment-resource')).toContainText('请求失败');
 await choose('检测中');
 await choose('待检测');
 await choose('检测已过期');
 await choose('待核验');
 await expect(page.locator('.environment-resource')).toHaveCount(2);
 await choose('检测通过');
 await expect(page.locator('.environment-resource')).toContainText('正常通过');
});

test('conversion environment shows each Agent node own chips and precision without pooling combinations',async({page})=>{
 const item=resource('agent-pool','Agent 独立能力池',{
  mode:'agent',targets:['rockchip'],supported_chips:['rk3588','rk3576'],supported_precisions:['fp16','int8'],
  detection:{state:'available'},
  agent_nodes:[
   {node_id:'node-a',display_name:'节点甲',sdk_version:'2.3.2',supported_chips:['rk3588'],supported_precisions:['fp16','int8']},
   {node_id:'node-b',display_name:'节点乙',sdk_version:'2.3.1',supported_chips:['rk3576'],supported_precisions:['fp16']},
  ],
 });
 const matrixItem=resource('agent-matrix','Agent 逐芯片矩阵',{mode:'agent',targets:['rockchip'],
  supported_chips:['rk3588','rk3576'],supported_precisions:['fp16','int8'],detection:{state:'available'},
 agent_nodes:[{node_id:'node-matrix',display_name:'矩阵节点',sdk_version:'2.3.3',supported_chips:['rk3588','rk3576'],
   supported_precisions:['fp16','int8'],chip_capabilities:{rk3588:{precisions:['fp16']},rk3576:{precisions:['int8']}}}]});
 await serve(page,[item,matrixItem]);
 await page.goto('/app/#/projects/p/conversion-environment');
 const card=page.locator('.environment-resource').filter({hasText:'Agent 独立能力池'});
 await expect(card).toContainText('节点甲');
 await expect(card).toContainText('节点乙');
 const rows=card.locator('.agent-node-row');
 await expect(rows).toHaveCount(2);
 await expect(rows.filter({hasText:'节点甲'})).toContainText('支持芯片：rk3588 · 支持精度：fp16 / int8');
 await expect(rows.filter({hasText:'节点乙'})).toContainText('支持芯片：rk3576 · 支持精度：fp16');
 await expect(rows.filter({hasText:'节点甲'})).not.toContainText('rk3576');
 await expect(rows.filter({hasText:'节点乙'})).not.toContainText('int8');
 await expect(rows.filter({hasText:'节点甲'})).toContainText('SDK 版本：2.3.2');
 await expect(rows.filter({hasText:'节点乙'})).toContainText('SDK 版本：2.3.1');
 await expect(card).toContainText('由平台调度候选节点，不锁定单机');
 const matrixCard=page.locator('.environment-resource').filter({hasText:'Agent 逐芯片矩阵'});
 await expect(matrixCard).toContainText('节点汇总精度（不代表逐节点组合）');
 await expect(matrixCard.locator('.agent-node-row')).toContainText('支持精度：rk3588(fp16)；rk3576(int8)');
 await expect(matrixCard.locator('.agent-node-row')).not.toContainText('支持精度：fp16 / int8');
 await expect(matrixCard.locator('.agent-node-row')).toContainText('SDK 版本：2.3.3');
});
