import {test,expect,type Page,type Route} from '@playwright/test';
import {resolve} from 'node:path';
import {writeFileSync} from 'node:fs';

async function assets(page:Page){
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.css')?'text/css':name.endsWith('.js')?'text/javascript':'text/html'});
 });
}
const rows=Array.from({length:4},(_,index)=>({id:`m${index+1}`,filename:`quality-${index+1}.bmp`,split:index===0?'val':'train',annotation_state:index===3?'unannotated':'annotated',box_count:index===3?0:1}));
const baseQuality=()=>({
 overall_score:85.2,weights:{annotation_completeness:.2,box_validity:.2,label_balance:.2,duplicate_control:.15,resolution_quality:.15,split_coverage:.1},
 scores:{'标注完整度':75,'标注有效性':100,'标签均衡度':100,'重复控制':100,'分辨率质量':100,'划分完整度':0},
 radar:[
  {key:'annotation_completeness',score:75,explanation:'3/4 张素材包含有效标注'},
  {key:'box_validity',score:100,explanation:'有效框 4 个，无效框 0 个'},
  {key:'label_balance',score:100,explanation:'各标签框数量的最小值与最大值之比'},
  {key:'duplicate_control',score:100,explanation:'发现 0 张重复素材'},
  {key:'resolution_quality',score:100,explanation:'0 张低于 640×480'},
  {key:'split_coverage',score:0,explanation:'训练/试验/评测三类用途覆盖 1 类'},
 ],
 suggestions:['缺少试验集素材，无法独立验证训练效果。','缺少评测集素材，无法进行最终泛化评测。'],
 images:4,count:4,annotated_images:3,box_count:4,invalid_boxes:0,label_images:{person:2,vehicle:2,smoke:0},label_counts:{person:2,vehicle:2},split_counts:{train:3,val:1,test:0,unassigned:0},
});
type CheckBody={image_ids:string[];max_samples:number};
async function qualityApp(page:Page,reply:(route:Route,index:number,body:CheckBody)=>Promise<void>|void,projectIds=['p']){
 await assets(page);
 const checks:CheckBody[]=[];
 await page.route('**/api/**',async route=>{
  const url=new URL(route.request().url()),path=url.pathname,method=route.request().method();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:projectIds.map(id=>({id,name:`隔离项目 ${id}`}))});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.614'}});
  if(path==='/api/v53/bootstrap/snapshot')return route.fulfill({json:{ok:true,project:{id:url.searchParams.get('preferred_project_id')},datasets:[],algorithms_total:0,material_summary:{total:4,annotated:3,boxes:4},generated_at:'2026-12-23T10:00:00+08:00'}});
  if(/^\/api\/v62\/projects\/[a-z]+\/tasks\/summary$/.test(path))return route.fulfill({json:{ok:true,project_id:path.split('/')[4],window_days:7,total:0,counts:{}}});
  if(/^\/api\/v62\/projects\/[a-z]+\/tasks$/.test(path))return route.fulfill({json:{ok:true,project_id:path.split('/')[4],items:[],next_cursor:null,filter_options:{status:[]}}});
  if(/^\/api\/v62\/projects\/[a-z]+\/smart-material-audit\/status$/.test(path))return route.fulfill({json:{enabled:false,message:'隔离环境未启用智能分析'}});
  if(/^\/api\/v61\/projects\/[a-z]+\/materials$/.test(path))return route.fulfill({json:{ok:true,project_id:path.split('/')[4],items:rows,next_cursor:null,total:rows.length}});
  const post=path.match(/^\/api\/v44\/projects\/([a-z]+)\/data-quality$/);
  if(post&&method==='POST'){
   const body=route.request().postDataJSON() as CheckBody;checks.push(body);
   return reply(route,checks.length,body);
  }
  return route.fulfill({status:404,json:{detail:`unhandled ${method} ${path}`}});
 });
 return checks;
}

test('quality check uses real response contract, is single-flight and marks retained results stale until recovery',async({page},info)=>{
 let releaseFirst=()=>{},releaseSecond=()=>{};
 const firstGate=new Promise<void>(resolve=>{releaseFirst=resolve});
 const secondGate=new Promise<void>(resolve=>{releaseSecond=resolve});
 const fresh=()=>({...baseQuality(),overall_score:91.4,images:4,
  scores:{'标注完整度':100,'标注有效性':100,'标签均衡度':100,'重复控制':100,'分辨率质量':100,'划分完整度':50},
  radar:baseQuality().radar.map(item=>item.key==='annotation_completeness'?{...item,score:100,explanation:'4/4 张素材包含有效标注'}:item.key==='split_coverage'?{...item,score:50,explanation:'训练/试验/评测三类用途覆盖 2 类'}:item),
  label_images:{person:2,vehicle:2,smoke:1},suggestions:['缺少评测集素材，无法进行最终泛化评测。']});
 const checks=await qualityApp(page,async(route,index)=>{
  if(index===1){await firstGate;return route.fulfill({json:{ok:true,quality:baseQuality()}})}
  if(index===2)return route.fulfill({status:503,json:{detail:'隔离质量检查暂不可用'}});
  if(index===3){await secondGate;return route.fulfill({json:{ok:true,quality:fresh()}})}
  return route.fulfill({status:404,json:{detail:'unexpected check'}});
 });
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/quality?tab=issues&quality_status=all');
 const check=page.getByRole('button',{name:'检查本页素材',exact:true});
 const result=page.getByRole('region',{name:'本页质量检查结果'});
 await expect(page.getByRole('row').filter({hasText:'quality-1.bmp'})).toBeVisible();
 await expect(check).toBeEnabled();
 await page.screenshot({path:info.outputPath('quality-chart-before-1440x900.png'),animations:'disabled'});
 await check.dblclick();
 await expect.poll(()=>checks.length).toBe(1);
 await expect(check).toBeDisabled();
 await expect(check).toHaveClass(/is-loading/);
 await expect(page.getByText('正在检查本页 4 张素材…',{exact:true})).toBeVisible();
 await expect(result).toHaveCount(0);
 expect(checks[0]).toEqual({image_ids:['m1','m2','m3','m4'],max_samples:4});
 releaseFirst();
 await expect(result).toBeVisible();
 await expect(result.getByRole('heading',{name:'本页检查结果',exact:true})).toBeVisible();
 await expect(result).toContainText('请求 4 张 · 服务端实际返回 4 张');
 await expect(result).not.toContainText('本页检查结果 · 张');
 await expect(result.locator('.quality-overall')).toContainText('85.2 / 100');
 await expect(result).toContainText('服务端综合权重：标注完整度 20%');
 await expect(result).toContainText('3/4 张素材包含有效标注');
 await expect(result).toContainText('有效框 4 个，无效框 0 个');
 await expect(result).toContainText('缺少试验集素材，无法独立验证训练效果。');
 const chart=result.locator('.scores');
 await expect(chart.locator('canvas')).toBeVisible();
 const chartBox=await chart.boundingBox();
 expect(chartBox?.width).toBeGreaterThan(300);expect(chartBox?.height).toBe(220);
 const chartValues=JSON.parse(await chart.getAttribute('data-chart-values')||'[]');
 expect(chartValues).toEqual([
  {label:'标注完整度',value:75},{label:'标注有效性',value:100},{label:'标签均衡度',value:100},{label:'重复控制',value:100},{label:'分辨率质量',value:100},{label:'划分完整度',value:0},
 ]);
 await expect(chart).toHaveAttribute('aria-label',/标注完整度 75\.0.*划分完整度 0\.0/);
 for(const [label,count,rate] of [['person','2','50.0%'],['vehicle','2','50.0%'],['smoke','0','0.0%']] as const){
  const row=result.locator('.el-table__row').filter({hasText:label});
  await expect(row).toContainText(count);await expect(row).toContainText(rate);
 }
 await expect(result).not.toContainText(/服务端计算时间|计算时间|检查时间/);
 await page.screenshot({path:info.outputPath('quality-chart-success-1440x900.png'),animations:'disabled'});
 await check.click();
 await expect(page.getByRole('alert').filter({hasText:'隔离质量检查暂不可用'})).toBeVisible();
 await expect(result).toBeVisible();
 await expect(result.locator('.quality-overall')).toContainText('85.2 / 100');
 await expect(result.locator('.quality-result-stale')).toContainText('最近一次检查失败；下方保留上次成功结果，可能已过期');
 await expect(result.locator('.quality-result-stale')).toBeVisible();
 await expect(page.getByRole('button',{name:'重试本页检查',exact:true})).toBeVisible();
 await expect(page.getByRole('button',{name:'重试素材读取',exact:true})).toHaveCount(0);
 expect(checks.length).toBe(2);
 await page.screenshot({path:info.outputPath('quality-chart-failure-stale-1440x900.png'),animations:'disabled'});
 await page.getByRole('button',{name:'重试本页检查',exact:true}).click();
 await expect.poll(()=>checks.length).toBe(3);
 await expect(page.locator('.quality-centre .el-alert--error')).toHaveCount(0);
 await expect(result.locator('.quality-overall')).toContainText('85.2 / 100');
 await expect(result.locator('.quality-result-stale')).toContainText('正在重新检查本页；下方保留上次成功结果，并非本次检查结果，可能已过期。');
 await expect(page.getByRole('button',{name:'重试本页检查',exact:true})).toHaveCount(0);
 releaseSecond();
 await expect(result.locator('.quality-overall')).toContainText('91.4 / 100');
 await expect(result).toContainText('4/4 张素材包含有效标注');
 await expect(result.locator('.quality-result-stale')).toHaveCount(0);
 await expect(result.locator('.el-table__row').filter({hasText:'smoke'})).toContainText('25.0%');
 expect(JSON.parse(await chart.getAttribute('data-chart-values')||'[]')).toContainEqual({label:'标注完整度',value:100});
 expect(checks).toEqual([1,2,3].map(()=>({image_ids:['m1','m2','m3','m4'],max_samples:4})));
 await page.screenshot({path:info.outputPath('quality-chart-retry-recovered-1440x900.png'),animations:'disabled'});
 writeFileSync(info.outputPath('quality-check-observations.json'),JSON.stringify({clickAttempts:1,requests:checks.map((body,index)=>({index:index+1,image_ids:body.image_ids,max_samples:body.max_samples})),retainedStaleOverall:85.2,recoveredOverall:91.4},null,2));
});

test('quality check keeps legacy, empty, missing-score and malformed responses distinct and recoverable',async({page},info)=>{
 let current:()=>({status?:number;json?:unknown})|Promise<{status?:number;json?:unknown}>=()=>({status:500,json:{detail:'unused'}});
 const checks=await qualityApp(page,async(route,index)=>{
  const reply=await current();return route.fulfill(reply.status?{status:reply.status,json:reply.json}:{json:{ok:true,quality:reply.json}});
 });
 const empty={...baseQuality(),images:0,overall_score:30,annotated_images:0,box_count:0,label_counts:{},scores:{'标注完整度':0,'标注有效性':0,'标签均衡度':0,'重复控制':100,'分辨率质量':100,'划分完整度':0},radar:[
  {key:'annotation_completeness',score:0,explanation:'0/0 张素材包含有效标注'},{key:'box_validity',score:0,explanation:'有效框 0 个，无效框 0 个'},
  {key:'label_balance',score:0,explanation:'各标签框数量的最小值与最大值之比'},{key:'duplicate_control',score:100,explanation:'发现 0 张重复素材'},
  {key:'resolution_quality',score:100,explanation:'0 张低于 640×480'},{key:'split_coverage',score:0,explanation:'训练/试验/评测三类用途覆盖 0 类'},
 ],suggestions:baseQuality().suggestions,label_images:{person:0}};
 const sequence:Array<()=>{status?:number;json?:unknown}>=[
  ()=>({status:503,json:{detail:'首次检查暂不可用'}}),
  ()=>({json:{count:3,score:72.2,warnings:['旧版提示'],scores:{'覆盖质量':72.2,'未知维度':null},label_images:{person:1,vehicle:0}}}),
  ()=>({json:{...baseQuality(),label_images:{}}}),
  ()=>({json:{...baseQuality(),overall_score:null,scores:{'标注完整度':null,'标注有效性':null,'标签均衡度':null,'重复控制':null,'分辨率质量':null,'划分完整度':null},radar:baseQuality().radar.map(item=>({...item,score:null})),label_images:{person:null}}}),
  ()=>({json:empty}),
  ()=>({json:{overall_score:101,scores:{'标注完整度':75}}}),
  ()=>({json:baseQuality()}),
 ];
 current=()=>sequence.shift()!();
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/quality?tab=issues&quality_status=all');
 const check=page.getByRole('button',{name:'检查本页素材',exact:true});
 const result=page.getByRole('region',{name:'本页质量检查结果'});
 await expect(page.getByRole('row').filter({hasText:'quality-1.bmp'})).toBeVisible();
 await check.click();
 await expect(page.getByRole('alert').filter({hasText:'首次检查暂不可用'})).toBeVisible();
 await expect(result).toHaveCount(0);
 await expect(page.getByRole('button',{name:'重试本页检查',exact:true})).toBeVisible();
 await expect(page.getByRole('button',{name:'重试素材读取',exact:true})).toHaveCount(0);
 await page.getByRole('button',{name:'重试本页检查',exact:true}).click();
 await expect(result).toBeVisible();
 await expect(result).toContainText('请求 4 张 · 服务端实际返回 3 张');
 await expect(result.locator('.quality-overall')).toContainText('72.2 / 100');
 await expect(result).toContainText('旧版提示');
 expect(JSON.parse(await result.locator('.scores').getAttribute('data-chart-values')||'[]')).toEqual([{label:'覆盖质量',value:72.2},{label:'未知维度',value:null}]);
 await expect(result.locator('.scores')).toHaveAttribute('aria-label',/未知维度 未提供/);
 await expect(result.locator('.quality-score-value').filter({hasText:'未提供'})).toHaveCount(1);
 await check.click();
 await expect(result.locator('.el-table__empty-block')).toContainText('本次检查没有返回标签记录。');
 await expect(result).toContainText('服务端实际返回 4 张');
 await check.click();
 await expect(result).toContainText('服务端未返回有效评分');
 await expect(result.locator('.scores')).toHaveCount(0);
 await expect(result.locator('.quality-overall')).toContainText('未提供');
 await expect(result.locator('.quality-score-value')).toHaveCount(6);
 for(const value of await result.locator('.quality-score-value').allTextContents())expect(value.trim()).toBe('未提供');
 await expect(result.locator('.el-table__row').filter({hasText:'person'})).toContainText('未提供');
 await check.click();
 await expect(result).toContainText('请求 4 张 · 服务端实际返回 0 张');
 await expect(result.getByRole('alert')).toContainText('本次没有可评估素材');
 await expect(result).toContainText('服务端默认计算结果不等同于有效评分');
 await expect(result.locator('.quality-overall')).toHaveCount(0);
 await expect(result.locator('.scores')).toHaveCount(0);
 await expect(result.locator('.quality-dimensions')).toHaveCount(0);
 await expect(result.locator('.quality-zero-raw summary')).toHaveText('查看服务端默认计算原值（非质量结论）');
 await page.screenshot({path:info.outputPath('quality-zero-sample-warning-1440x900.png'),animations:'disabled'});
 await result.locator('.quality-zero-raw summary').click();
 await expect(result.locator('.quality-zero-raw')).toContainText('服务端原始综合值：30.0 / 100');
 await expect(result.locator('.quality-raw-dimensions')).toContainText('重复控制：100.0 / 100');
 await page.screenshot({path:info.outputPath('quality-zero-sample-raw-details-1440x900.png'),animations:'disabled'});
 const zeroLabel=result.locator('.el-table__row').filter({hasText:'person'});
 await expect(zeroLabel).toContainText('0');await expect(zeroLabel).toContainText('—');
 await expect(result).toContainText('返回 0 张或计数缺失时不计算比例');
 await check.click();
 await expect(page.getByRole('alert').filter({hasText:'综合评分不是0–100的有效评分'})).toBeVisible();
 await expect(result).toContainText('服务端实际返回 0 张');
 await expect(result.locator('.quality-result-stale')).toContainText('最近一次检查失败');
 await page.getByRole('button',{name:'重试本页检查'}).click();
 await expect(result).toContainText('服务端实际返回 4 张');
 await expect(result.locator('.quality-overall')).toContainText('85.2 / 100');
 await expect(result.locator('.quality-result-stale')).toHaveCount(0);
 await expect(page.locator('.quality-centre .el-alert--error')).toHaveCount(0);
 expect(checks).toHaveLength(7);
 expect(new Set(checks.map(body=>JSON.stringify(body))).size).toBe(1);
 expect(checks[0]).toEqual({image_ids:['m1','m2','m3','m4'],max_samples:4});
});

test('quality label coverage uses image counts, allows multi-label totals and rejects abnormal counts',async({page},info)=>{
 const {label_images,...withoutImages}=baseQuality();
 const checks=await qualityApp(page,(route,index)=>{
  if(index===1)return route.fulfill({json:{ok:true,quality:{...baseQuality(),images:1,label_images:{person:1},label_counts:{person:3}}}});
  if(index===2)return route.fulfill({json:{ok:true,quality:{...baseQuality(),images:1,label_images:{person:1,vehicle:1},label_counts:{person:3,vehicle:1}}}});
  if(index===3)return route.fulfill({json:{ok:true,quality:{...withoutImages,images:1,label_counts:{person:3}}}});
  if(index===4)return route.fulfill({json:{ok:true,quality:{...baseQuality(),images:4,label_images:{person:0}}}});
  if(index===5)return route.fulfill({json:{ok:true,quality:{...baseQuality(),images:1,label_images:{person:2},label_counts:{person:2}}}});
  if(index===6)return route.fulfill({json:{ok:true,quality:{...baseQuality(),images:4,label_images:{person:-1}}}});
  return route.fulfill({json:{ok:true,quality:baseQuality()}});
 });
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/quality?tab=issues&quality_status=all');
 const check=page.getByRole('button',{name:'检查本页素材',exact:true});
 const result=page.getByRole('region',{name:'本页质量检查结果'});
 await expect(page.getByRole('row').filter({hasText:'quality-1.bmp'})).toBeVisible();
 await check.click();
 await expect(result).toContainText('请求 4 张 · 服务端实际返回 1 张');
 const cells=async(label:string)=>(await result.locator('.el-table__row').filter({hasText:label}).locator('td').allTextContents()).map(text=>text.trim());
 expect(await cells('person')).toEqual(['person','1','100.0%']);
 await expect(result).not.toContainText('300.0%');
 await expect(result).toContainText('覆盖图片数只取服务端 label_images');
 await page.screenshot({path:info.outputPath('quality-label-single-image-multibox-1440x900.png'),animations:'disabled'});
 await check.click();
 await expect(result.locator('.el-table__row')).toHaveCount(2);
 expect(await cells('person')).toEqual(['person','1','100.0%']);
 expect(await cells('vehicle')).toEqual(['vehicle','1','100.0%']);
 await page.screenshot({path:info.outputPath('quality-label-single-image-multilabel-1440x900.png'),animations:'disabled'});
 await check.click();
 await expect(result).toContainText('服务端实际返回 1 张');
 await expect(result.locator('.el-table__row')).toHaveCount(0);
 await expect(result.locator('.el-table__empty-block')).toContainText('服务端未提供标签覆盖数据。');
 await expect(result).not.toContainText('person');
 await expect(result).not.toContainText('300.0%');
 await check.click();
 await expect(result.locator('.el-table__row').filter({hasText:'person'})).toHaveCount(1);
 expect(await cells('person')).toEqual(['person','0','0.0%']);
 await check.click();
 await expect(page.getByRole('alert').filter({hasText:'质量检查响应无效：person覆盖图片数不能超过实际返回图片数'})).toBeVisible();
 await expect(result.locator('.quality-result-stale')).toContainText('最近一次检查失败');
 expect(await cells('person')).toEqual(['person','0','0.0%']);
 await page.getByRole('button',{name:'重试本页检查',exact:true}).click();
 await expect(page.getByRole('alert').filter({hasText:'质量检查响应无效：person覆盖数量不是非负整数'})).toBeVisible();
 expect(await cells('person')).toEqual(['person','0','0.0%']);
 await page.getByRole('button',{name:'重试本页检查',exact:true}).click();
 await expect(result.locator('.quality-overall')).toContainText('85.2 / 100');
 expect(await cells('person')).toEqual(['person','2','50.0%']);
 await expect(result.locator('.quality-result-stale')).toHaveCount(0);
 await expect(page.locator('.quality-centre .el-alert--error')).toHaveCount(0);
 expect(checks).toHaveLength(7);
 expect(checks.every(body=>JSON.stringify(body)===JSON.stringify({image_ids:['m1','m2','m3','m4'],max_samples:4}))).toBe(true);
});

test('quality check late project-A responses cannot overwrite project B or a newer A check',async({page},info)=>{
 let releaseP1=()=>{},releaseP2=()=>{},p1Held=false,p2Held=false;
 let p1Gate=new Promise<void>(resolve=>{releaseP1=resolve});
 const p2Gate=new Promise<void>(resolve=>{releaseP2=resolve});
 let pCount=0,qCount=0,switchedToB=false,a1ReleasedAfterB=false,p2Started=false,a1ReleasedAfterP2=false;
 const a1={...baseQuality(),overall_score:11.1,label_images:{person:4},suggestions:['旧项目 A 第一次迟到结果']};
 const a2={...baseQuality(),overall_score:99.9,label_images:{person:2,vehicle:2,smoke:1}};
 const b={...baseQuality(),overall_score:66.6,label_images:{person:1,vehicle:1,smoke:1},suggestions:['项目 B 的本页检查结果']};
 const checks=await qualityApp(page,async route=>{
  const project=new URL(route.request().url()).pathname.split('/')[4];
  if(project==='p'){
   pCount++;
   if(pCount===1){p1Held=true;await p1Gate;a1ReleasedAfterB=switchedToB;a1ReleasedAfterP2=p2Started;await route.fulfill({json:{ok:true,quality:a1}}).catch(()=>{});return}
   p2Held=true;await p2Gate;a1ReleasedAfterP2=p2Started;return route.fulfill({json:{ok:true,quality:a2}});
  }
  qCount++;return route.fulfill({json:{ok:true,quality:b}});
 },['p','q']);
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/quality?tab=issues&quality_status=all');
 const result=page.getByRole('region',{name:'本页质量检查结果'});
 const check=page.getByRole('button',{name:'检查本页素材',exact:true});
 await expect(page.getByRole('row').filter({hasText:'quality-1.bmp'})).toBeVisible();
 await check.click();
 await expect.poll(()=>p1Held).toBe(true);
 await page.getByRole('combobox',{name:'当前项目',exact:true}).click();
 await page.getByRole('option',{name:'隔离项目 q',exact:true}).click();
 await expect(page).toHaveURL(/\/projects\/q\/quality/);
 await expect(page.getByRole('tab',{name:'素材与标注',exact:true})).toBeVisible();
 await page.getByRole('tab',{name:'素材与标注',exact:true}).click();
 await expect(page.getByRole('row').filter({hasText:'quality-1.bmp'})).toBeVisible();
 expect(qCount).toBe(0);
 switchedToB=true;
 releaseP1();
 await expect.poll(()=>a1ReleasedAfterB).toBe(true);
 await page.waitForTimeout(120);
 await expect(result).toHaveCount(0);
 await expect(page.locator('.quality-centre .el-alert--error')).toHaveCount(0);
 await check.click();
 await expect.poll(()=>qCount).toBe(1);
 await expect(result.locator('.quality-overall')).toContainText('66.6 / 100');
 await expect(result).toContainText('项目 B 的本页检查结果');
 await expect(result).not.toContainText('旧项目 A 第一次迟到结果');
 await page.waitForTimeout(120);
 await expect(result.locator('.quality-overall')).toContainText('66.6 / 100');
 await page.goto('about:blank');
 p1Held=false;p2Held=false;switchedToB=false;a1ReleasedAfterB=false;p2Started=false;a1ReleasedAfterP2=false;
 pCount=0;qCount=0;
 p1Gate=new Promise<void>(resolve=>{releaseP1=resolve});
 await page.goto('/app/#/projects/p/quality?tab=issues&quality_status=all');
 await expect(page.getByRole('row').filter({hasText:'quality-1.bmp'})).toBeVisible();
 await page.getByRole('button',{name:'检查本页素材',exact:true}).click();
 await expect.poll(()=>p1Held).toBe(true);
 await page.getByRole('combobox',{name:'当前项目',exact:true}).click();
 await page.getByRole('option',{name:'隔离项目 q',exact:true}).click();
 await expect(page).toHaveURL(/\/projects\/q\/quality/);
 await expect(page.getByRole('tab',{name:'素材与标注',exact:true})).toBeVisible();
 await page.getByRole('combobox',{name:'当前项目',exact:true}).click();
 await page.getByRole('option',{name:'隔离项目 p',exact:true}).click();
 await expect(page).toHaveURL(/\/projects\/p\/quality/);
 await page.getByRole('tab',{name:'素材与标注',exact:true}).click();
 await expect(page.getByRole('row').filter({hasText:'quality-1.bmp'})).toBeVisible();
 await page.getByRole('button',{name:'检查本页素材',exact:true}).click();
 await expect.poll(()=>p2Held).toBe(true);
 expect(pCount).toBe(2);
 p2Started=true;
 releaseP1();
 await expect.poll(()=>a1ReleasedAfterP2).toBe(true);
 await page.waitForTimeout(120);
 await expect(result).toHaveCount(0);
 releaseP2();
 await expect(result.locator('.quality-overall')).toContainText('99.9 / 100');
 await expect(result).not.toContainText('旧项目 A 第一次迟到结果');
 await expect(result).not.toContainText('项目 B 的本页检查结果');
 await expect(result.locator('.el-table__row').filter({hasText:'smoke'})).toContainText('25.0%');
 expect(checks).toHaveLength(4);
 await page.screenshot({path:info.outputPath('quality-check-aba-fresh-result-1440x900.png'),animations:'disabled'});
});
