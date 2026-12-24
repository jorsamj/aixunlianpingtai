import {uxSample} from './ux-sample-evidence';
import {test,expect,type Page} from '@playwright/test';
import {resolve} from 'node:path';
import {writeFileSync} from 'node:fs';

async function assets(page:Page){
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  if(name.includes('..'))throw new Error('unsafe fixture asset');
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.css')?'text/css':name.endsWith('.js')?'text/javascript':'text/html'});
 });
}
const initial=()=>[
 {class_id:0,code:'person',display_name:'人员',color:'#525252',hotkey:'1',aliases:[],affected_images:4,usage_images:4,scope_images:0,usage_boxes:6},
 {class_id:1,code:'worker',display_name:'作业人员',color:'#737373',hotkey:'2',aliases:[],affected_images:3,usage_images:3,scope_images:0,usage_boxes:3},
 {class_id:2,code:'human',display_name:'人员统一',color:'#404040',hotkey:'3',aliases:[],affected_images:0,usage_images:0,scope_images:0,usage_boxes:0},
];

test('label catalog preserves metadata, reference rejection and confirmed writes at desktop sizes',async({page},testInfo)=>{
 await assets(page);let rows=initial(),writes=0,usageReads=0;
 const errors:string[]=[];page.on('pageerror',error=>errors.push(error.message));
 await page.route('**/api/**',async route=>{
  const url=new URL(route.request().url()),method=route.request().method(),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'operator'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'工程项目'}]});
  if(path.endsWith('/label-schema')){usageReads++;return route.fulfill({json:{ok:true,items:rows,governance:rows}})}
  if(path.endsWith('/labels')&&method==='GET')return route.fulfill({json:{ok:true,items:rows.map(({affected_images,usage_images,scope_images,usage_boxes,...row})=>row),governance:rows}});
  if(path.endsWith('/labels')&&method==='POST'){
   const body=route.request().postDataJSON();
   if(body.label==='conflict')return route.fulfill({status:409,json:{detail:'标签编码已存在，请更换编码'}});
   writes++;rows.push({class_id:rows.length,code:body.label,display_name:body.display_name,color:body.color||'#111111',hotkey:'4',aliases:body.aliases,affected_images:0,usage_images:0,scope_images:0,usage_boxes:0});
   return route.fulfill({json:{ok:true}});
  }
  if(/\/labels\/\d+$/.test(path)){
   const id=Number(path.split('/').at(-1)),row=rows.find(row=>row.class_id===id)!;
   if(method==='PUT'){writes++;Object.assign(row,route.request().postDataJSON());return route.fulfill({json:{ok:true}})}
   if(method==='DELETE'){
    writes++;if(row.affected_images)return route.fulfill({status:400,json:{detail:'该标签仍被正式标注或 confirmed_empty 范围引用，请先统一标签后再删除'}});
    rows=rows.filter(row=>row!==row);return route.fulfill({json:{ok:true}});
   }
  }
  return route.fulfill({status:404,json:{detail:'unexpected fixture request: '+path}});
 });
 const returnTo='/legacy/materials?from=embedded';
 await page.goto(`/app/#/projects/p/labels?returnTo=${encodeURIComponent(returnTo)}`);
 await expect(page.getByRole('button',{name:'返回旧版工作区',exact:true})).toBeVisible();
 await expect(page.getByText('人员',{exact:true})).toBeVisible();expect(usageReads).toBe(0);
 await expect(page.getByRole('heading',{name:'标签管理',exact:true})).toHaveCount(1);
 await expect(page.locator('.labels-heading').getByRole('button',{name:'新增标签',exact:true})).toBeVisible();
 await expect(page.locator('#workspace-page-actions .el-button')).toHaveCount(0);
 const refresh=page.getByRole('button',{name:'刷新标签',exact:true});
 await expect(refresh).toHaveAttribute('title','刷新当前项目标签目录');
 await expect(refresh.locator('.el-icon svg')).toBeVisible();
 for(const [width,height] of [[1280,720],[1366,768],[1440,900],[1920,1080],[2560,1440]]){
  await page.setViewportSize({width,height});
  await expect(page.getByRole('button',{name:'新增标签',exact:true})).toBeInViewport();
 await page.screenshot({path:testInfo.outputPath(`labels-${width}.png`),fullPage:true});
 }
 await expect(page.getByRole('row').filter({hasText:'人员统一'})).toContainText('引用未读取');
 await page.getByRole('button',{name:'读取引用统计',exact:true}).click();
 await expect(page.getByRole('row').filter({hasText:'人员统一'})).toContainText('未使用');
 await expect(page.getByRole('row').filter({hasText:'作业人员'})).toContainText('使用中');
 await expect(page.getByRole('row').filter({hasText:'作业人员'})).toContainText('3 / 3');
 const editButton=page.getByRole('row').filter({hasText:'作业人员'}).getByRole('button',{name:'编辑',exact:true});
 const deleteButton=page.getByRole('row').filter({hasText:'作业人员'}).getByRole('button',{name:'删除',exact:true});
 const editBox=await editButton.boundingBox(),deleteBox=await deleteButton.boundingBox();
 expect(editBox&&deleteBox&&deleteBox.x-(editBox.x+editBox.width)).toBeGreaterThanOrEqual(7);
 await page.getByRole('button',{name:'新增标签',exact:true}).click();
 await expect(page.getByRole('dialog')).toBeVisible();
 await uxSample(page,'label-edit-dialog');
 const codeInput=page.getByRole('textbox',{name:'标签编码',exact:true});
 await codeInput.fill('9 无效编码');
 await expect(codeInput).toHaveAttribute('aria-invalid','true');
 await expect(page.getByRole('alert').filter({hasText:'标签编码需以英文字母开头'})).toBeVisible();
 await expect(page.getByRole('button',{name:'保存',exact:true})).toBeDisabled();
 await codeInput.fill('conflict');
 await page.getByRole('textbox',{name:'标签显示名称',exact:true}).fill('冲突标签');
 await page.getByRole('button',{name:'保存',exact:true}).click();
 await expect(page.getByRole('dialog')).toBeVisible();
 await expect(codeInput).toHaveAttribute('aria-invalid','true');
 await expect(page.locator('.label-field-error')).toHaveText('标签编码已存在，请更换编码');
 await codeInput.fill('helmet');
 await page.getByRole('textbox',{name:'标签显示名称',exact:true}).fill('安全帽');
 await expect(codeInput).toHaveAttribute('aria-invalid','false');
 await expect(page.getByRole('alert').filter({hasText:'标签编码需以英文字母开头'})).toHaveCount(0);
 await expect(page.locator('.label-field-error')).toHaveCount(0);
 await page.getByRole('textbox',{name:'标签别名',exact:true}).fill('头盔');await page.getByRole('button',{name:'保存',exact:true}).click();
 await expect(page.getByRole('dialog')).toHaveCount(0);await expect(page.getByText('安全帽',{exact:true})).toBeVisible();
 const row=page.getByRole('row').filter({hasText:'安全帽'});await row.getByRole('button',{name:'编辑',exact:true}).click();
 await page.getByRole('textbox',{name:'标签快捷键',exact:true}).fill('h');await page.getByRole('button',{name:'保存',exact:true}).click();await expect(page.getByRole('dialog')).toHaveCount(0);await expect(row).toContainText('h');
 await page.getByRole('row').filter({hasText:'作业人员'}).getByRole('button',{name:'删除',exact:true}).click();await page.getByRole('button',{name:'确认删除',exact:true}).click();
 await expect(page.getByRole('dialog')).toContainText('仍被正式标注');await page.getByRole('button',{name:'取消',exact:true}).click();
 await row.getByRole('button',{name:'删除',exact:true}).click();await page.getByRole('button',{name:'确认删除',exact:true}).click();await expect(page.getByRole('dialog')).toHaveCount(0);await expect(page.getByText('安全帽',{exact:true})).toHaveCount(0);
 expect(writes).toBe(4);expect(errors).toEqual([]);
 const longName='高速输送带与自动分拣工位西侧回流区域临时遮挡识别类别和夜间特征校对';
 for(const count of [80,300]){
  rows=[...initial(),...Array.from({length:count-3},(_,i)=>({
   class_id:i+3,code:`line_${i+3}`,display_name:i===count-4?longName:`输送线区域 ${i+3}`,
   color:'#404040',hotkey:'',aliases:[],affected_images:0,usage_images:0,scope_images:0,usage_boxes:0,
  }))];
  await page.setViewportSize({width:1280,height:720});
  await page.getByRole('button',{name:'刷新标签',exact:true}).click();
  await expect(page.getByLabel('标签概览')).toContainText(String(count));
  await page.locator('.el-pager').getByText(String(Math.ceil(count/50)),{exact:true}).click();
  const fullName=page.getByText(longName,{exact:true});
  await expect(fullName).toHaveAttribute('title',longName);
  await fullName.scrollIntoViewIfNeeded();
  await expect(fullName).toBeInViewport();
  expect(await fullName.evaluate(element=>getComputedStyle(element).whiteSpace)).toBe('nowrap');
  await page.screenshot({path:testInfo.outputPath(`labels-${count}-1280x720.png`),animations:'disabled'});
 }
});

test('label usage evidence is incomplete until all four reference counts are present',async({page},info)=>{
 await assets(page);
 const rows=[
  {class_id:10,code:'all_missing',display_name:'全部缺失',aliases:[]},
  {class_id:11,code:'empty_missing',display_name:'两项缺失',aliases:[],affected_images:0,usage_boxes:0},
  {class_id:12,code:'scope_missing',display_name:'范围缺失',aliases:[],usage_images:0,usage_boxes:0,affected_images:0},
  {class_id:13,code:'positive',display_name:'正式框引用',aliases:[],usage_images:2,usage_boxes:3,scope_images:2,affected_images:2},
  {class_id:14,code:'scope_only',display_name:'仅范围引用',aliases:[],usage_images:0,usage_boxes:0,scope_images:2,affected_images:2},
  {class_id:15,code:'complete_zero',display_name:'完整零引用',aliases:[],usage_images:0,usage_boxes:0,scope_images:0,affected_images:0},
  {class_id:16,code:'partial_positive',display_name:'部分正向引用',aliases:[],usage_boxes:2},
 ];
 const retired={class_id:99,code:'retired_label',display_name:'历史停用标签',aliases:[],status:'inactive',active:false};
 let schemaReads=0,failSchema=false;
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'operator'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'工程项目'}]});
  if(path.endsWith('/label-schema')){
   schemaReads++;
   if(failSchema)return route.fulfill({status:503,json:{detail:'引用统计隔离失败'}});
   return route.fulfill({json:{ok:true,items:rows,governance:[...rows,retired]}});
  }
  if(path.endsWith('/labels')&&route.request().method()==='GET'){
   const stripped=rows.map(({affected_images,usage_images,scope_images,usage_boxes,...row})=>row);
   return route.fulfill({json:{ok:true,items:stripped,governance:[...stripped,retired]}});
  }
  return route.fulfill({status:404,json:{detail:'unexpected fixture request'}});
 });
 await page.goto('/app/#/projects/p/labels');
 const row=label=>page.getByRole('row').filter({hasText:label}).first();
 const usageSummary=page.locator('.label-summary > div').filter({hasText:'引用统计'}).locator('dd');
 await expect(page.getByText('1 个历史停用标签保留原类别 ID',{exact:true})).toBeVisible();
 await expect(row('全部缺失')).toContainText('引用未读取');
 await expect(page.getByText('历史停用标签',{exact:true})).toHaveCount(0);
 failSchema=true;
 await page.getByRole('button',{name:'读取引用统计',exact:true}).click();
 await expect(page.getByRole('alert').filter({hasText:'引用统计隔离失败'})).toContainText('引用统计读取失败；当前不能根据缺失数据判断标签未被引用。');
 await expect(usageSummary).toHaveText('读取失败');
 await expect(row('全部缺失')).toContainText('引用读取失败');
 await expect(row('全部缺失').locator('td').nth(5)).toHaveText('— / —');
 failSchema=false;
 await page.getByRole('button',{name:'读取引用统计',exact:true}).click();
 await expect(page.getByRole('alert').filter({hasText:'引用统计隔离失败'})).toHaveCount(0);
 await expect(usageSummary).toHaveText('已读取');
 await expect(row('全部缺失')).toContainText('引用数据不完整');
 await expect(row('两项缺失')).toContainText('引用数据不完整');
 await expect(row('范围缺失')).toContainText('引用数据不完整');
 await expect(row('正式框引用')).toContainText('使用中');
 await expect(row('仅范围引用')).toContainText('使用中');
 await expect(row('完整零引用')).toContainText('未使用');
 await expect(row('部分正向引用')).toContainText('使用中');
 await expect(row('完整零引用').locator('.label-usage')).toHaveClass(/usage-idle/);
 await expect(row('仅范围引用').locator('.label-usage')).toHaveClass(/usage-active/);
 await expect(row('全部缺失').locator('.label-usage')).toHaveClass(/usage-unknown/);
 await expect(row('正式框引用').locator('td').nth(5)).toHaveText('2 / 3');
 await expect(row('仅范围引用').locator('td').nth(5)).toHaveText('2 / 0');
 await expect(row('完整零引用').locator('td').nth(5)).toHaveText('0 / 0');
 await expect(row('部分正向引用').locator('td').nth(5)).toContainText('— / 2');
 await expect(row('仅范围引用').locator('td').nth(5).locator('span')).toHaveAttribute('title',/范围引用图片 2/);
 await expect(row('全部缺失').locator('.label-usage')).toHaveAttribute('title',/缺少部分引用统计/);
 await expect(row('全部缺失').locator('td').nth(5).locator('span')).toHaveAttribute('title',/缺失或无效项不按 0 处理/);
 expect(await row('完整零引用').locator('td').nth(5).locator('span').getAttribute('title')).not.toContain('缺失');
 await page.screenshot({path:info.outputPath('label-usage-evidence-1280x720.png'),animations:'disabled'});
 expect(schemaReads).toBe(2);
});

test('label unification keeps exact sources, original task logs, task recovery and cancel truth',async({page},testInfo)=>{
 await assets(page);const rows=initial();let creates=0,cancels=0,previews:number[][]=[],resultReads=0,holdTask=false,taskHeld=false;
 let releaseTask=()=>{};
 let task={task_id:'merge-1',id:'merge-1',project_id:'p',operation:'REMAP_ANNOTATION_LABELS',status:'RUNNING',total:7,processed:2,succeeded:2,failed:0,source_labels:['person','worker'],target_label:'human',retire_sources_on_success:true,log_available:true};
 await page.route('**/api/**',async route=>{
  const url=new URL(route.request().url()),method=route.request().method(),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'operator'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'工程项目'}]});
  if(path.endsWith('/label-schema')||path.endsWith('/labels')&&method==='GET')return route.fulfill({json:{ok:true,items:rows,governance:rows}});
  if(path.endsWith('/unify/preview')){const ids=route.request().postDataJSON().source_class_ids;previews.push(ids);return route.fulfill({json:{ok:true,source_labels:ids.map((id:number)=>rows.find(row=>row.class_id===id)!.code),positive_images:4,scope_images:2,boxes:9,affected_images:7}})}
  if(path.endsWith('/labels/unify')){creates++;expect(route.request().postDataJSON()).toEqual({source_class_ids:[0,1],target_label:'human'});return route.fulfill({json:task})}
  if(path.endsWith('/merge-1/cancel')){cancels++;task={...task,status:'CANCEL_REQUESTED'};return route.fulfill({json:task})}
  if(path.endsWith('/merge-1/results')){resultReads++;return route.fulfill({status:409,json:{detail:'this task has no cleaning results'}})}
  if(path.endsWith('/merge-1')){
   if(holdTask){holdTask=false;taskHeld=true;await new Promise<void>(resolve=>{releaseTask=resolve})}
   return route.fulfill({json:task});
  }
  return route.fulfill({status:404,json:{detail:path}});
 });
 await page.goto('/app/#/projects/p/labels?tab=unify');
 const sources=page.locator('.unify-sources');
 await sources.getByText('人员',{exact:true}).click();
 await expect(sources.getByRole('checkbox',{name:/人员 person/})).toBeChecked();
 await sources.getByText('作业人员',{exact:true}).click();
 await expect(sources.getByRole('checkbox',{name:/作业人员 worker/})).toBeChecked();
 await expect(page.locator('.impact')).toContainText('7');
 await page.getByRole('combobox',{name:'统一目标标签'}).click();await page.getByRole('option',{name:'人员统一 · human'}).click();
 await page.setViewportSize({width:1366,height:768});await page.screenshot({path:testInfo.outputPath('label-unify-1366.png'),fullPage:true});
 await page.getByRole('button',{name:'开始后台统一',exact:true}).click();await expect(page.locator('.unify-task')).toContainText('处理中');
 expect(previews.at(-1)).toEqual([0,1]);expect(creates).toBe(1);
 await page.reload();await expect(page.locator('.unify-task')).toContainText('merge-1');expect(creates).toBe(1);
 await expect(page.getByRole('link',{name:'完整任务日志'})).toHaveAttribute('href','/api/v62/projects/p/material-batches/merge-1/log');expect(resultReads).toBe(0);
 await page.getByRole('button',{name:'取消任务',exact:true}).click();await expect(page.locator('.unify-task')).toContainText('正在取消');expect(cancels).toBe(1);
  task={...task,status:'CANCELLED'};
  const refreshTask=page.getByRole('button',{name:'刷新状态'});
  const beforeLoading=await refreshTask.boundingBox();
  holdTask=true;
  await refreshTask.click();
  await expect(refreshTask).toHaveClass(/is-loading/);
  await expect(refreshTask).toBeDisabled();
  const duringLoading=await refreshTask.boundingBox();
  expect(beforeLoading&&duringLoading&&Math.abs(duringLoading.width-beforeLoading.width)).toBeLessThanOrEqual(1);
  await expect.poll(()=>taskHeld).toBe(true);
  releaseTask();
  await expect(refreshTask).not.toHaveClass(/is-loading/);
  await expect(refreshTask).toBeEnabled();
  await expect(page.locator('.unify-task')).toContainText('已取消');expect(creates).toBe(1);
});

test('unresolved label unify refresh only reads and refuses another task identity',async({page})=>{
 await assets(page);let posts=0;
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(route.request().method()==='POST')posts++;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'operator'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'工程项目'}]});
  if(path.endsWith('/label-schema'))return route.fulfill({json:{ok:true,items:initial()}});
  if(path.endsWith('/other'))return route.fulfill({json:{task_id:'other',id:'other',project_id:'p',operation:'REMAP_ANNOTATION_LABELS',retire_sources_on_success:true,source_labels:['worker'],target_label:'person',status:'SUCCEEDED'}});
  if(path.endsWith('/original'))return route.fulfill({json:{task_id:'original',id:'original',project_id:'p',operation:'REMAP_ANNOTATION_LABELS',retire_sources_on_success:true,source_labels:['person','worker'],target_label:'human',status:'RUNNING'}});
  return route.fulfill({status:404,json:{detail:path}});
 });
 const query=new URLSearchParams({tab:'unify',unify_pending:'1',unify_sources:JSON.stringify(['person','worker']),unify_target:'human'});
 await page.goto('/app/#/projects/p/labels?'+query);
 await expect(page.getByText('创建结果待核对，请勿重复提交。请在原任务记录核对任务 ID 后读取。',{exact:true})).toBeVisible();
 await page.reload();await page.getByRole('textbox',{name:'标签统一任务 ID'}).fill('other');await page.getByRole('button',{name:'读取已有任务'}).click();
 await expect(page.getByText('任务来源及目标标签与原请求不一致',{exact:true})).toBeVisible();await expect(page.getByRole('button',{name:'开始后台统一'})).toBeDisabled();
 await page.getByRole('textbox',{name:'标签统一任务 ID'}).fill('original');await page.getByRole('button',{name:'读取已有任务'}).click();await expect(page.locator('.unify-task')).toContainText('original');expect(posts).toBe(0);
});

test('label audit manual history refresh shows a scoped loading state',async({page})=>{
 await assets(page);
 const auditTask={task_id:'audit-task',id:'audit-task',project_id:'p',operation:'AUDIT_LABEL_INTEGRITY',status:'RUNNING',processed:1,total:4,succeeded:1,failed:0};
 let historyReads=0,holdNext=false,historyHeld=false,releaseHistory=()=>{},holdTask=false,taskHeld=false,releaseTask=()=>{},taskReads=0;
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'operator'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'工程项目'}]});
  if(path.endsWith('/label-schema')||path.endsWith('/labels'))return route.fulfill({json:{ok:true,items:initial(),governance:initial()}});
  if(path==='/api/v62/projects/p/material-batches'){
   historyReads++;
   if(holdNext){holdNext=false;historyHeld=true;await new Promise<void>(resolve=>{releaseHistory=resolve})}
   return route.fulfill({json:{items:[auditTask],next_cursor:'older'}});
  }
  if(path==='/api/v62/projects/p/material-batches/audit-task'){
   taskReads++;
   if(holdTask){holdTask=false;taskHeld=true;await new Promise<void>(resolve=>{releaseTask=resolve})}
   return route.fulfill({json:auditTask});
  }
  return route.fulfill({status:404,json:{detail:'unhandled '+path}});
 });
 await page.goto('/app/#/projects/p/labels?tab=audit');
 await expect(page.getByRole('button',{name:'运行完整性审计',exact:true})).toBeVisible();
 await expect.poll(()=>historyReads).toBe(1);
 const refreshHistoryButton=page.getByRole('button',{name:'刷新任务记录',exact:true});
 const beforeLoading=await refreshHistoryButton.boundingBox();
 holdNext=true;
 await refreshHistoryButton.click();
 await expect(refreshHistoryButton).toHaveClass(/is-loading/);
 await expect(refreshHistoryButton).toBeDisabled();
 await expect(page.getByRole('region',{name:'标签审计与修复',exact:true})).toHaveAttribute('aria-busy','true');
 const duringLoading=await refreshHistoryButton.boundingBox();
 expect(beforeLoading&&duringLoading&&Math.abs(duringLoading.width-beforeLoading.width)).toBeLessThanOrEqual(1);
 await expect.poll(()=>historyHeld).toBe(true);
 releaseHistory();
 await expect(refreshHistoryButton).not.toHaveClass(/is-loading/);
 await expect(refreshHistoryButton).toBeEnabled();
 await expect(page.getByRole('region',{name:'标签审计与修复',exact:true})).toHaveAttribute('aria-busy','false');
 expect(historyReads).toBe(2);
 await page.locator('.audit-records > summary').click();
 historyHeld=false;
 const older=page.getByRole('button',{name:'更早记录',exact:true});
 const beforeOlderLoading=await older.boundingBox();
 holdNext=true;
 await older.click();
 await expect(older).toHaveClass(/is-loading/);
 await expect(older).toBeDisabled();
 const duringOlderLoading=await older.boundingBox();
 expect(beforeOlderLoading&&duringOlderLoading&&Math.abs(duringOlderLoading.width-beforeOlderLoading.width)).toBeLessThanOrEqual(1);
 await expect.poll(()=>historyHeld).toBe(true);
 releaseHistory();
 await expect(older).not.toHaveClass(/is-loading/);
 await expect(older).toBeEnabled();
 expect(historyReads).toBe(3);
 const latest=page.getByRole('button',{name:'返回最新',exact:true});
 const beforeLatestLoading=await latest.boundingBox();
 historyHeld=false;
 holdNext=true;
 await latest.click();
 await expect(latest).toHaveClass(/is-loading/);
 await expect(latest).toBeDisabled();
 const duringLatestLoading=await latest.boundingBox();
 expect(beforeLatestLoading&&duringLatestLoading&&Math.abs(duringLatestLoading.width-beforeLatestLoading.width)).toBeLessThanOrEqual(1);
 await expect.poll(()=>historyHeld).toBe(true);
 releaseHistory();
 await expect(latest).toHaveCount(0);
 await expect(older).toBeEnabled();
 await expect(refreshHistoryButton).toBeEnabled();
 expect(historyReads).toBe(4);
 const auditPanel=page.locator('.audit-task');
 await expect(auditPanel).toContainText('完整性审计 · 处理中');
 const refreshTaskButton=auditPanel.getByRole('button',{name:'刷新状态',exact:true});
 const beforeTaskLoading=await refreshTaskButton.boundingBox();
 holdTask=true;
 await refreshTaskButton.click();
 await expect(refreshTaskButton).toHaveClass(/is-loading/);
 await expect(refreshTaskButton).toBeDisabled();
 const duringTaskLoading=await refreshTaskButton.boundingBox();
 expect(beforeTaskLoading&&duringTaskLoading&&Math.abs(duringTaskLoading.width-beforeTaskLoading.width)).toBeLessThanOrEqual(1);
 await expect.poll(()=>taskHeld).toBe(true);
 releaseTask();
 await expect(refreshTaskButton).not.toHaveClass(/is-loading/);
 await expect(refreshTaskButton).toBeEnabled();
 await expect(auditPanel).toContainText('完整性审计 · 处理中');
 expect(taskReads).toBe(1);
});

test('label audit sample loading is reflected in panel aria-busy',async({page})=>{
 await assets(page);
 let sampleHeld=false,samplesReads=0;
 let releaseSample=()=>{};
 const auditTask={task_id:'audit-task',id:'audit-task',project_id:'p',operation:'AUDIT_LABEL_INTEGRITY',status:'SUCCEEDED',processed:1,total:1,succeeded:1,failed:0};
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'operator'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'工程项目'}]});
  if(path.endsWith('/label-schema')||path.endsWith('/labels'))return route.fulfill({json:{ok:true,items:initial(),governance:initial()}});
  if(path==='/api/v62/projects/p/material-batches')return route.fulfill({json:{items:[auditTask],next_cursor:null}});
  if(path==='/api/v54/projects/p/labels/integrity/audits/audit-task/issues')return route.fulfill({json:{summary:{scanned_images:2,affected_images:1,issue_count:1},groups:[{label_code:'old-label',issue_type:'ORPHAN_LABEL',image_count:1,box_count:2}],repair_defaults:{}}});
  if(path==='/api/v54/projects/p/labels/integrity/audits/audit-task/samples'){
   samplesReads++;
   sampleHeld=true;
   await new Promise<void>(resolve=>{releaseSample=resolve});
   return route.fulfill({json:{items:[],next_cursor:null,candidate_count:1}});
  }
  return route.fulfill({status:404,json:{detail:'unhandled '+path}});
 });
 await page.goto('/app/#/projects/p/labels?tab=audit');
 const panel=page.getByRole('region',{name:'标签审计与修复',exact:true});
 await expect(panel).toContainText('完整性审计');
 await expect(panel).toContainText('old-label');
 await expect(panel).toHaveAttribute('aria-busy','false');
 await panel.getByRole('button',{name:'查看样例',exact:true}).click();
 await expect.poll(()=>sampleHeld).toBe(true);
 await expect(panel).toHaveAttribute('aria-busy','true');
 releaseSample();
 await expect(panel).toHaveAttribute('aria-busy','false');
 await expect(page.getByRole('dialog',{name:'历史样例 · old-label',exact:true})).toBeVisible();
 expect(samplesReads).toBe(1);
});

test('label unify primary action is single-flight on slow submit and recovers an unknown receipt by reading original',async({page},info)=>{
 await assets(page);
 const rows=initial();
 let posts=0,createHeld=false,releaseCreate=()=>{},holdRecovery=false,recoveryHeld=false,releaseRecovery=()=>{};
 const original={task_id:'original',id:'original',project_id:'p',operation:'REMAP_ANNOTATION_LABELS',status:'RUNNING',processed:2,total:7,succeeded:2,failed:0,source_labels:['person','worker'],target_label:'human',retire_sources_on_success:true,log_available:false};
 await page.route('**/api/**',async route=>{
  const url=new URL(route.request().url()),path=url.pathname,method=route.request().method();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'operator'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'工程项目'}]});
  if(path.endsWith('/label-schema')||path.endsWith('/labels')&&method==='GET')return route.fulfill({json:{ok:true,items:rows,governance:rows}});
  if(path.endsWith('/unify/preview'))return route.fulfill({json:{ok:true,source_labels:['person','worker'],positive_images:4,scope_images:2,boxes:9,affected_images:7}});
  if(path.endsWith('/labels/unify')&&method==='POST'){
   posts++;
   createHeld=true;
   await new Promise<void>(resolve=>{releaseCreate=resolve});
   return route.fulfill({status:503,json:{detail:'创建结果待确认'}});
  }
  if(path.endsWith('/material-batches/original')&&method==='GET'){
   if(holdRecovery){holdRecovery=false;recoveryHeld=true;await new Promise<void>(resolve=>{releaseRecovery=resolve})}
   return route.fulfill({json:original});
  }
  return route.fulfill({status:404,json:{detail:'unhandled '+method+' '+path}});
 });
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/labels?tab=unify');
 const query=()=>new URLSearchParams(new URL(page.url()).hash.split('?')[1]||'');
 const primary=page.getByRole('button',{name:'开始后台统一',exact:true});
 const reason=page.locator('.unify-block-reason');
 await expect(primary).toBeDisabled();
 await expect(reason).toHaveText('请至少选择一个来源标签。');
 const sources=page.locator('.unify-sources');
 await sources.getByText('人员',{exact:true}).click();
 await sources.getByText('作业人员',{exact:true}).click();
 await page.getByRole('combobox',{name:'统一目标标签'}).click();
 await page.getByRole('option',{name:'人员统一 · human',exact:true}).click();
 await expect(primary).toBeEnabled();
 await expect(reason).toHaveCount(0);
 await primary.dblclick();
 await expect.poll(()=>createHeld).toBe(true);
 await expect(primary).toHaveClass(/is-loading/);
 await expect(primary).toBeDisabled();
 await expect(reason).toHaveText('正在提交统一任务，等待服务端回执，请勿重复提交。');
 await expect(page.locator('.label-recovery')).toHaveCount(0);
 await expect(page.getByRole('button',{name:'读取已有任务',exact:true})).toHaveCount(0);
 expect(query().get('unify_pending')).toBe('1');
 await page.waitForTimeout(100);
 expect(posts).toBe(1);
 await page.screenshot({path:info.outputPath('unify-slow-post-loading-1440x900.png'),animations:'disabled'});
 releaseCreate();
 const error=page.locator('.label-unify').getByRole('alert').filter({hasText:'创建结果待确认'});
 await expect(error).toBeVisible();
 await expect(primary).not.toHaveClass(/is-loading/);
 await expect(primary).toBeDisabled();
 await expect(page.locator('.label-recovery')).toContainText('创建结果待核对，请勿重复提交。请在原任务记录核对任务 ID 后读取。');
 const recovery=page.getByRole('button',{name:'读取已有任务',exact:true});
 await expect(recovery).toBeVisible();
 await expect(recovery).not.toHaveClass(/is-loading/);
 await expect(recovery).toBeDisabled();
 await expect(primary).toBeDisabled();
 await expect(reason).toHaveText('创建结果待核对，请先在原任务记录核对任务 ID 后读取。');
 expect(query().get('unify_pending')).toBe('1');
 expect(query().get('unify_sources')).toBe('["person","worker"]');
 expect(query().get('unify_target')).toBe('human');
 await page.screenshot({path:info.outputPath('unify-unknown-receipt-1440x900.png'),animations:'disabled'});
 holdRecovery=true;
 await page.getByRole('textbox',{name:'标签统一任务 ID'}).fill('original');
 await recovery.click();
 await expect.poll(()=>recoveryHeld).toBe(true);
 await expect(recovery).toHaveClass(/is-loading/);
 await expect(recovery).toBeDisabled();
 await expect(primary).not.toHaveClass(/is-loading/);
 await expect(primary).toBeDisabled();
 await expect(reason).toHaveText('正在读取原任务回执，请稍候。');
 await expect(page.locator('.label-recovery')).toContainText('正在读取原统一任务，等待服务端回执。');
 await expect(page.locator('.label-recovery')).not.toContainText('创建结果待核对');
 await expect(page.getByRole('textbox',{name:'标签统一任务 ID'})).toBeDisabled();
 await page.screenshot({path:info.outputPath('unify-recovering-original-1440x900.png'),animations:'disabled'});
 releaseRecovery();
 await expect(page.locator('.unify-task')).toContainText('original');
 await expect(page.locator('.unify-task')).toContainText('处理中');
 expect(query().get('unify_pending')).toBeNull();
 expect(query().get('unify_task')).toBe('original');
 await expect(primary).toBeDisabled();
 await expect(reason).toHaveText('当前统一任务尚未结束，请先等待或取消。');
 await expect(recovery).toHaveCount(0);
 expect(posts).toBe(1);
 writeFileSync(info.outputPath('label-unify-primary-observations.json'),JSON.stringify({slowSubmitInteraction:'real mouse dblclick',createPosts:posts,unknownReceiptTask:'original',recoveryClicks:1,query:query().toString()},null,2));
});

test('label unify definitive rejection re-enables retry and only the accepted retry is counted once',async({page})=>{
 await assets(page);
 const rows=initial();
 let posts=0,accepted=0,rejected=0;
 let mode:'reject'|'accept'='reject';
 const task={task_id:'merge-1',id:'merge-1',project_id:'p',operation:'REMAP_ANNOTATION_LABELS',status:'RUNNING',processed:0,total:7,succeeded:0,failed:0,source_labels:['person','worker'],target_label:'human',retire_sources_on_success:true,log_available:false};
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname,method=route.request().method();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'operator'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'工程项目'}]});
  if(path.endsWith('/label-schema')||path.endsWith('/labels')&&method==='GET')return route.fulfill({json:{ok:true,items:rows,governance:rows}});
  if(path.endsWith('/unify/preview'))return route.fulfill({json:{ok:true,source_labels:['person','worker'],positive_images:4,scope_images:2,boxes:9,affected_images:7}});
  if(path.endsWith('/labels/unify')&&method==='POST'){
   posts++;
   if(mode==='reject'){rejected++;return route.fulfill({status:409,json:{detail:'标签映射冲突，请核对'}})}
   accepted++;return route.fulfill({json:task});
  }
  if(path.endsWith('/merge-1')&&method==='GET')return route.fulfill({json:task});
  return route.fulfill({status:404,json:{detail:'unhandled '+method+' '+path}});
 });
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/labels?tab=unify');
 const query=()=>new URLSearchParams(new URL(page.url()).hash.split('?')[1]||'');
 const sources=page.locator('.unify-sources');
 await sources.getByText('人员',{exact:true}).click();
 await sources.getByText('作业人员',{exact:true}).click();
 await page.getByRole('combobox',{name:'统一目标标签'}).click();
 await page.getByRole('option',{name:'人员统一 · human',exact:true}).click();
 const primary=page.getByRole('button',{name:'开始后台统一',exact:true});
 await expect(primary).toBeEnabled();
 await primary.click();
 await expect(page.locator('.label-unify').getByRole('alert').filter({hasText:'标签映射冲突，请核对'})).toBeVisible();
 await expect.poll(()=>posts).toBe(1);
 await expect(primary).toBeEnabled();
 await expect(page.locator('.unify-block-reason')).toHaveCount(0);
 expect(query().get('unify_pending')).toBeNull();
 mode='accept';
 await primary.focus();
 await page.keyboard.press('Enter');
 await expect(page.locator('.unify-task')).toContainText('merge-1');
 await expect.poll(()=>accepted).toBe(1);
 expect(posts).toBe(2);
 expect(rejected).toBe(1);
 expect(query().get('unify_task')).toBe('merge-1');
 expect(query().get('unify_pending')).toBeNull();
 await expect(primary).toBeDisabled();
 await expect(page.locator('.unify-block-reason')).toHaveText('当前统一任务尚未结束，请先等待或取消。');
});

test('label unify network failure keeps the pending receipt across refresh without replay and recovers by reading original',async({page},info)=>{
 await assets(page);
 const rows=initial();
 let posts=0,originalReads=0;
 const original={task_id:'original',id:'original',project_id:'p',operation:'REMAP_ANNOTATION_LABELS',status:'RUNNING',processed:1,total:7,succeeded:1,failed:0,source_labels:['person','worker'],target_label:'human',retire_sources_on_success:true,log_available:false};
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname,method=route.request().method();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'operator'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'工程项目'}]});
  if(path.endsWith('/label-schema')||path.endsWith('/labels')&&method==='GET')return route.fulfill({json:{ok:true,items:rows,governance:rows}});
  if(path.endsWith('/unify/preview'))return route.fulfill({json:{ok:true,source_labels:['person','worker'],positive_images:4,scope_images:2,boxes:9,affected_images:7}});
  if(path.endsWith('/labels/unify')&&method==='POST'){posts++;return route.abort('failed')}
  if(path.endsWith('/material-batches/original')&&method==='GET'){originalReads++;return route.fulfill({json:original})}
  return route.fulfill({status:404,json:{detail:'unhandled '+method+' '+path}});
 });
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/labels?tab=unify');
 const query=()=>new URLSearchParams(new URL(page.url()).hash.split('?')[1]||'');
 const sources=page.locator('.unify-sources');
 await sources.getByText('人员',{exact:true}).click();
 await sources.getByText('作业人员',{exact:true}).click();
 await page.getByRole('combobox',{name:'统一目标标签'}).click();
 await page.getByRole('option',{name:'人员统一 · human',exact:true}).click();
 const primary=page.getByRole('button',{name:'开始后台统一',exact:true});
 await primary.click();
 await expect.poll(()=>posts).toBe(1);
 await expect(page.locator('.label-unify .el-alert--error')).toBeVisible();
 await expect(primary).not.toHaveClass(/is-loading/);
 await expect(primary).toBeDisabled();
 await expect(page.locator('.label-recovery')).toContainText('创建结果待核对，请勿重复提交');
 expect(query().get('unify_pending')).toBe('1');
 expect(query().get('unify_sources')).toBe('["person","worker"]');
 const recovery=page.getByRole('button',{name:'读取已有任务',exact:true});
 await expect(recovery).toBeVisible();
 await expect(recovery).not.toHaveClass(/is-loading/);
 await page.screenshot({path:info.outputPath('unify-network-failure-pending-1440x900.png'),animations:'disabled'});
 await page.reload();
 await expect(page.getByText('创建结果待核对，请勿重复提交。请在原任务记录核对任务 ID 后读取。',{exact:true})).toBeVisible();
 await expect(page.getByRole('button',{name:'读取已有任务',exact:true})).not.toHaveClass(/is-loading/);
 await expect(page.getByRole('button',{name:'开始后台统一',exact:true})).toBeDisabled();
 expect(posts).toBe(1);
 expect(originalReads).toBe(0);
 await page.screenshot({path:info.outputPath('unify-pending-after-refresh-1440x900.png'),animations:'disabled'});
 await page.getByRole('textbox',{name:'标签统一任务 ID'}).fill('original');
 await page.getByRole('button',{name:'读取已有任务',exact:true}).click();
 await expect(page.locator('.unify-task')).toContainText('original');
 await expect(page.locator('.unify-task')).toContainText('处理中');
 expect(query().get('unify_pending')).toBeNull();
 expect(query().get('unify_task')).toBe('original');
 await expect.poll(()=>originalReads).toBeGreaterThanOrEqual(1);
 expect(posts).toBe(1);
 writeFileSync(info.outputPath('unify-network-receipt-observations.json'),JSON.stringify({mouseClickPosts:posts,networkFailures:1,postsAfterReload:posts,recoveryReads:originalReads,query:query().toString()},null,2));
});

test('label editor shows unknown receipt only after a real uncertain write and recovers by reading original labels',async({page})=>{
 await assets(page);
 let rows=initial(),posts=0,getLabels=0,holdWrite=false,writeHeld=false,releaseWrite:()=>void=()=>{},mode:'success'|'abort'='success';
 await page.route('**/api/**',async route=>{
  const request=route.request(),path=new URL(request.url()).pathname,method=request.method();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'operator'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'工程项目'}]});
  if(path.endsWith('/labels')&&method==='GET'){
   getLabels++;return route.fulfill({json:{ok:true,items:rows.map(({affected_images,usage_images,scope_images,usage_boxes,...row})=>row)}});
  }
  if(path.endsWith('/labels')&&method==='POST'){
   posts++;const body=request.postDataJSON();
   if(holdWrite){holdWrite=false;writeHeld=true;await new Promise<void>(resolve=>{releaseWrite=resolve});}
   rows.push({class_id:rows.length,code:body.label,display_name:body.display_name,color:body.color||'#111111',hotkey:'4',aliases:body.aliases||[]});
   if(mode==='abort')return route.abort('failed');
   return route.fulfill({json:{ok:true}});
  }
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/labels');
 const dialog=page.getByRole('dialog');
 await page.getByRole('button',{name:'新增标签',exact:true}).click();
 await dialog.getByRole('textbox',{name:'标签编码',exact:true}).fill('helmet');
 await dialog.getByRole('textbox',{name:'标签显示名称',exact:true}).fill('安全帽');
 holdWrite=true;
 const save=dialog.getByRole('button',{name:'保存',exact:true});
 await save.click();
 await expect.poll(()=>writeHeld).toBe(true);
 await expect(save).toHaveClass(/is-loading/);
 await expect(dialog.getByText('保存结果待核对，请勿重复提交。',{exact:true})).toHaveCount(0);
 await expect(dialog.getByRole('button',{name:'核对保存结果',exact:true})).toHaveCount(0);
 releaseWrite();
 await expect(dialog).toHaveCount(0);
 await expect(page.getByRole('row').filter({hasText:'安全帽'})).toBeVisible();
 expect(posts).toBe(1);
 const readsAfterSuccess=getLabels;
 expect(readsAfterSuccess).toBeGreaterThanOrEqual(1);

 await page.getByRole('button',{name:'新增标签',exact:true}).click();
 await dialog.getByRole('textbox',{name:'标签编码',exact:true}).fill('lostcoat');
 await dialog.getByRole('textbox',{name:'标签显示名称',exact:true}).fill('丢响应标签');
 mode='abort';
 await dialog.getByRole('button',{name:'保存',exact:true}).click();
 await expect(dialog.getByText('保存结果待核对，请勿重复提交。',{exact:true})).toBeVisible();
 await expect(dialog.getByRole('button',{name:'核对保存结果',exact:true})).toBeVisible();
 await expect(dialog.getByRole('button',{name:'保存',exact:true})).toHaveCount(0);
 expect(posts).toBe(2);
 expect(getLabels).toBe(readsAfterSuccess);
 await dialog.getByRole('button',{name:'核对保存结果',exact:true}).click();
 await expect(dialog).toHaveCount(0);
 await expect(page.getByRole('row').filter({hasText:'丢响应标签'})).toBeVisible();
 expect(getLabels).toBeGreaterThanOrEqual(readsAfterSuccess+1);
 expect(posts).toBe(2);
});
