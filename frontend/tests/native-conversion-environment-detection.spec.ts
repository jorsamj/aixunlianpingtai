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

test('conversion resource card delegates confirmed deletion for the selected resource only',async({page})=>{
 const items=[resource('saved-sdk','已登记资源',{}),resource('builtin-sdk','内置资源',{builtin:true})];
 const deleted:string[]=[];
 await serve(page,items);
 await page.route('**/api/v39/deploy/resources/*',route=>{
  if(route.request().method()!=='DELETE')return route.fallback();
  const id=new URL(route.request().url()).pathname.split('/').at(-1)!;
  deleted.push(id);
  const index=items.findIndex(item=>item.id===id);
  if(index>=0)items.splice(index,1);
  return route.fulfill({json:{ok:true}});
 });
 await page.goto('/app/#/projects/p/conversion-environment');
 const saved=page.locator('.environment-resource').filter({has:page.getByRole('heading',{name:'已登记资源',exact:true})});
 const builtin=page.locator('.environment-resource').filter({has:page.getByRole('heading',{name:'内置资源',exact:true})});
 await expect(builtin).toBeVisible();
 await expect(builtin.getByRole('button',{name:'编辑',exact:true})).toHaveCount(0);
 await expect(builtin.getByRole('button',{name:'删除',exact:true})).toHaveCount(0);
 const remove=saved.getByRole('button',{name:'删除',exact:true});
 const confirmation=page.getByRole('dialog',{name:'删除转换资源'});
 await remove.click();
 await expect(confirmation).toContainText('已登记资源');
 await confirmation.getByRole('button',{name:'取消',exact:true}).click();
 await expect(confirmation).toBeHidden();
 expect(deleted).toEqual([]);
 await remove.click();
 await confirmation.getByRole('button',{name:'删除',exact:true}).click();
 await expect(saved).toHaveCount(0);
 await expect(builtin).toBeVisible();
 expect(deleted).toEqual(['saved-sdk']);
});

test('conversion status summary keeps labels readable on a narrow screen',async({page},info)=>{
 await page.setViewportSize({width:390,height:844});
 await serve(page,[resource('saved-sdk','已登记资源',{detection:{state:'failed'}})]);
 await page.goto('/app/#/projects/p/conversion-environment');
 const summary=page.getByLabel('转换资源概览');
 await expect(summary.locator('dt')).toHaveCount(9);
 const metrics=await summary.getByText('检测请求失败',{exact:true}).evaluate(label=>{
  const text=document.createRange();
  text.selectNodeContents(label);
  return {width:label.getBoundingClientRect().width,lines:text.getClientRects().length};
 });
 expect(metrics.width).toBeGreaterThanOrEqual(72);
 expect(metrics.lines).toBeLessThanOrEqual(1);
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
 await page.screenshot({path:info.outputPath('conversion-environment-summary-390x844.png'),animations:'disabled'});
});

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
 await expect(card.locator('.el-tag')).toHaveText('工具检测通过');
 await expect(card).toContainText('工具检测通过，芯片精度待核验');
 await expect(card).not.toContainText('当前检测通过');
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
 await expect(card.locator('.environment-capability')).toHaveAttribute('data-capability','confirmed');
 await expect(card.locator('.environment-combos')).toHaveCount(0);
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

test('conversion environment separates tool detection from confirmed chip precision combinations',async({page})=>{
 const version='2.3.2';
 const items=[
  resource('chip-matrix','逐芯片矩阵',{version,supported_chips:['rk3568','rk3576'],supported_precisions:['fp16','int8'],
   chip_capabilities:{rk3568:{precisions:['int8']},rk3576:{precisions:['fp16']}},detection:{state:'available'}}),
  resource('tool-only-multi','多芯片缺矩阵',{version,supported_chips:['rk3568','rk3576'],supported_precisions:['fp16','int8'],
   detection:{state:'available'}}),
  resource('single-legacy','单芯片工具级',{version,supported_chips:['rk3568'],supported_precisions:['fp16','int8'],
   detection:{state:'available'}}),
  resource('empty-matrix','逐芯片矩阵为空',{version,supported_chips:['rk3568'],supported_precisions:['fp16'],
   chip_capabilities:{},detection:{state:'available'}}),
  resource('missing-sdk','单芯片缺 SDK 版本',{supported_chips:['rk3568'],supported_precisions:['fp16'],
   detection:{state:'available'}}),
  resource('blank-sdk','有矩阵但 SDK 版本为空',{version:'  ',supported_chips:['rk3568'],supported_precisions:['fp16'],
   chip_capabilities:{rk3568:{precisions:['fp16']}},detection:{state:'available'}}),
 ];
 await serve(page,items);
 await page.goto('/app/#/projects/p/conversion-environment');
 await expect(page.locator('.environment-resource').first()).toBeVisible();
 await expect(page.getByText('实际可运行')).toHaveCount(0);
 const matrixCard=page.locator('.environment-resource').filter({has:page.getByRole('heading',{name:'逐芯片矩阵',exact:true})});
 await expect(matrixCard.locator('.el-tag')).toHaveText('工具检测通过');
 await expect(matrixCard.locator('.environment-capability')).toHaveAttribute('data-capability','confirmed');
 await expect(matrixCard.locator('.environment-combos li')).toHaveCount(2);
 await expect(matrixCard.locator('.environment-combos')).toContainText('rk3568');
 await expect(matrixCard.locator('.environment-combos')).toContainText('INT8');
 await expect(matrixCard.locator('.environment-combos')).toContainText('rk3576');
 await expect(matrixCard.locator('.environment-combos')).toContainText('FP16');
 const toolOnly=page.locator('.environment-resource').filter({hasText:'多芯片缺矩阵'});
 await expect(toolOnly.locator('.el-tag')).toHaveText('工具检测通过');
 await expect(toolOnly.locator('.environment-capability')).toHaveAttribute('data-capability','evidence_incomplete');
 await expect(toolOnly).toContainText('工具检测通过，芯片精度待核验');
 await expect(toolOnly).toContainText('缺少逐芯片精度证据');
 await expect(toolOnly.locator('.environment-combos')).toHaveCount(0);
 await expect(toolOnly.locator('.el-tag')).not.toHaveClass(/el-tag--success/);
 const single=page.locator('.environment-resource').filter({hasText:'单芯片工具级'});
 await expect(single.locator('.environment-capability')).toHaveAttribute('data-capability','confirmed');
 await expect(single.locator('.environment-combos li')).toHaveCount(1);
 await expect(single.locator('.environment-combos')).toContainText('rk3568');
 await expect(single.locator('.environment-combos')).toContainText('FP16 / INT8');
 const emptyMatrix=page.locator('.environment-resource').filter({hasText:'逐芯片矩阵为空'});
 await expect(emptyMatrix.locator('.environment-capability')).toHaveAttribute('data-capability','evidence_incomplete');
 await expect(emptyMatrix).toContainText('工具检测通过，芯片精度待核验');
 await expect(emptyMatrix).toContainText('逐芯片精度证据为空');
 await expect(emptyMatrix.locator('.environment-combos')).toHaveCount(0);
 for(const name of ['单芯片缺 SDK 版本','有矩阵但 SDK 版本为空']){
  const card=page.locator('.environment-resource').filter({has:page.getByRole('heading',{name,exact:true})});
  await expect(card.locator('.el-tag')).toHaveText('工具检测通过');
  await expect(card.locator('.environment-capability')).toHaveAttribute('data-capability','evidence_incomplete');
  await expect(card).toContainText('缺少 SDK 版本');
  await expect(card.locator('.environment-combos')).toHaveCount(0);
 }
});

test('conversion environment first resource evidence and detect action fit the first screen',async({page},info)=>{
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
 let starts=0;
 await serve(page,items);
 await page.route('**/api/v39/deploy/resources/available/detect/start',route=>{
  starts++;
  return route.fulfill({json:{...items[0],detection:{state:'checking',checked_at:null}}});
 });
 await page.goto('/app/#/projects/p/conversion-environment');
 const first=page.locator('.environment-resource').first();
 await expect(first).toBeVisible();
 await expect(page.getByRole('button',{name:'刷新资源列表',exact:true})).toHaveAttribute('title','重读已登记资源及其上次检测状态');
 await expect(page.getByRole('button',{name:'检测本机工具',exact:true})).toHaveAttribute('title','针对本机触发工具检测');
 const discovery=page.getByLabel('转换环境只读发现');
 await expect(discovery.getByText('环境发现',{exact:true})).toBeVisible();
 await expect(discovery.getByText('按条件查看候选及已有证据，不登记资源、不触发 SDK 检测、不保存密钥。')).toBeVisible();
 await expect(first.getByRole('button',{name:'读取检测结果',exact:true})).toHaveAttribute('title',/^只读 .+ 的检测回执$/);
 for(const [width,height] of [[1440,900],[1280,720]]){
  await page.setViewportSize({width,height});
  await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  const layout=await page.evaluate(()=>{
   const card=document.querySelector('.environment-resource') as HTMLElement;
   const box=(selector:string)=>{const el=card.querySelector(selector);if(!el)return null;const b=el.getBoundingClientRect();return {top:Math.round(b.top),bottom:Math.round(b.bottom),left:Math.round(b.left),right:Math.round(b.right)}};
   return {scrollWidth:document.documentElement.scrollWidth,innerWidth,
    cardTop:Math.round(card.getBoundingClientRect().top),headline:card.querySelector('.environment-capability-headline')?.textContent||'',
    capability:box('.environment-capability'),gap:box('.environment-capability-gap'),
    tag:box('.el-tag'),buttons:[...card.querySelectorAll('button')].map(el=>{const b=el.getBoundingClientRect();return {text:el.textContent,top:Math.round(b.top),bottom:Math.round(b.bottom)}})};
  });
  expect(layout.scrollWidth,`width ${width}`).toBeLessThanOrEqual(layout.innerWidth);
  expect(layout.cardTop).toBeLessThan(height);
  expect(layout.capability?.bottom).toBeLessThan(height);
  expect(layout.headline).toBe('工具检测通过，芯片精度待核验');
  const detect=first.getByRole('button',{name:'检测',exact:true});
  await expect(detect).toBeInViewport();
  const box=await detect.boundingBox();
  expect(box&&box.y+box.height,`detect ${width}`).toBeLessThanOrEqual(height);
  await page.screenshot({path:info.outputPath(`conversion-environment-first-screen-${width}x${height}.png`),animations:'disabled'});
 }
 const detect=first.getByRole('button',{name:'检测',exact:true});
 await detect.click();
 await expect.poll(()=>starts).toBe(1);
 await expect(first.locator('.el-tag')).toHaveText('检测中');
});
