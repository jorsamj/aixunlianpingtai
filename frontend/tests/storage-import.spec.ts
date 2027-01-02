import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

test('storage import wizard scans, maps and confirms through the real API contract',async({page},info)=>{
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 const writes:string[]=[];
 page.on('request',request=>{if(!['GET','HEAD'].includes(request.method()))writes.push(request.method()+' '+new URL(request.url()).pathname)});
 const scans:{url:string;body:any;taskId:string}[]=[];
 const confirms:{url:string;body:any}[]=[];
 const taskReads:string[]=[];
 let sequence=0,activeTaskId='',activeStage='scanning',taskState='AWAITING_CONFIRMATION',scanStatus='AWAITING_CONFIRMATION';
  const task=(id:string,status:string,extra:Record<string,unknown>={})=>({
   task_id:id,project_id:'p',kind:'MATERIAL_IMPORT',status,
   mode:'directory_scan',execution_mode:'local',storage_source_id:'local-1',prefix:'',recursive:true,import_format:'auto',
  stage:status==='AWAITING_CONFIRMATION'?'awaiting_confirmation':status==='SUCCEEDED'?'done':'importing',
  progress:status==='SUCCEEDED'?1:status==='AWAITING_CONFIRMATION'?0:0.45,error:null,metrics:{scanned_files:12,importable_images:10,duplicates:2},
  result:status==='AWAITING_CONFIRMATION'?{
   scanned_files:12,importable_images:10,duplicates:2,
   quality:{boxes:37,annotation_status:{annotated:11,confirmed_empty:1}},
   external_classes:[{class_id:0,name:'fire',count:9}],
  }:status==='SUCCEEDED'?{imported:5}:{},
  ...extra,
 });
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname,method=route.request().method();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/v61/storage-sources')return route.fulfill({json:{items:[
   {id:'local-1',name:'本地素材盘',type:'local',enabled:true,config:{},health_status:'HEALTHY',is_default:true,secret_configured:false},
   {id:'local-2',name:'备用本地盘',type:'local',enabled:true,config:{},health_status:'HEALTHY',is_default:false,secret_configured:false},
  ]}});
  if(path==='/api/v12/projects/p/labels')return route.fulfill({json:{items:[{code:'fire'},{code:'person'}]}});
   if(path==='/api/v61/projects/p/storage-imports/scan'&&method==='POST'){
    sequence+=1;activeTaskId=`task-${sequence}`;taskState=scanStatus;activeStage='scanning';
    scans.push({url:path,body:route.request().postDataJSON(),taskId:activeTaskId});
    return route.fulfill({status:202,json:task(activeTaskId,scanStatus,scanStatus==='RUNNING'?{stage:'scanning'}:{})});
   }
   const confirmPath=new RegExp('^/api/v61/projects/p/storage-imports/([^/]+)/confirm$');
   const confirm=confirmPath.exec(path);
   if(confirm&&method==='POST'){
    confirms.push({url:path,body:route.request().postDataJSON()});
    activeTaskId=confirm[1];taskState='RUNNING';activeStage='importing';
    return route.fulfill({status:202,json:task(activeTaskId,'RUNNING')});
   }
   const taskPath=new RegExp('^/api/v61/projects/p/storage-imports/([^/]+)$');
   const currentTask=taskPath.exec(path);
   if(currentTask&&method==='GET'){
    taskReads.push(currentTask[1]);
    return route.fulfill({json:task(currentTask[1],currentTask[1]===activeTaskId?taskState:'SUCCEEDED',currentTask[1]===activeTaskId&&taskState==='RUNNING'?{stage:activeStage}:{})});
   }
   return route.fulfill({json:{ok:true,items:[],config:{},metrics:{}}});
 });
 await page.goto('/app/#/projects/p/storage');
 await expect(page).toHaveURL(/\/projects\/p\/storage$/);
 await expect(page.locator('.project-identity')).toContainText('隔离项目');
 await expect(page.getByRole('button',{name:'从存储导入素材',exact:true})).toBeVisible();
 await expect(page.getByRole('link',{name:'旧版导入入口',exact:true})).toHaveCount(0);
 await page.setViewportSize({width:1440,height:900});
 await page.screenshot({path:'../test-results/vue-catalog/storage-management-1440x900.png',animations:'disabled'});
 const navigation=page.getByRole('navigation',{name:'存储管理分区'});
  await expect(page.locator('.el-tag[title="HEALTHY"]').first()).toHaveText('连接正常');
 await page.getByRole('row').filter({hasText:'本地素材盘'}).getByRole('button',{name:'更多操作 本地素材盘',exact:true}).click();
  await expect(page.getByText('查看引用',{exact:true}).first()).toBeVisible();
 await page.keyboard.press('Escape');
 await navigation.getByRole('button',{name:'产物归档',exact:true}).click();
 await expect(page.getByRole('heading',{name:'算法产物归档',exact:true})).toBeVisible();
 await page.screenshot({path:'../test-results/vue-catalog/storage-archive-1440x900.png',animations:'disabled'});
 await navigation.getByRole('button',{name:'容量与生命周期',exact:true}).click();
 await expect(page.getByText(/逻辑量来自服务端采样/)).toBeVisible();
 await page.screenshot({path:'../test-results/vue-catalog/storage-lifecycle-1440x900.png',animations:'disabled'});
 await navigation.getByRole('button',{name:'导入任务',exact:true}).click();
 await expect(page).toHaveURL(/section=imports/);
 await page.getByRole('button',{name:'开始导入',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'从存储导入素材'});
 await expect(dialog).toBeVisible();
 await dialog.locator('.el-select').first().click();
 await page.getByRole('option',{name:/本地素材盘/}).click();
 await expect(dialog.locator('.el-select').first()).toContainText('本地素材盘');
 await page.getByRole('button',{name:'开始扫描',exact:true}).click();
 expect(scans).toHaveLength(1);
 expect(scans[0]).toMatchObject({
  url:'/api/v61/projects/p/storage-imports/scan',taskId:'task-1',
  body:{mode:'directory_scan',execution_mode:'local',storage_source_id:'local-1',prefix:'',recursive:true,import_format:'auto'},
 });
 await expect(dialog.getByText('待确认',{exact:true})).toBeVisible();
 await expect(dialog.getByText('核对映射',{exact:true})).toHaveAttribute('title','awaiting_confirmation');
 await expect(dialog).toContainText('已扫描');
 await expect(dialog.locator('.si-facts > div').filter({hasText:'已扫描'}).locator('dd')).toHaveText('12');
 await expect(dialog).toContainText('可导入');
  await expect(dialog.locator('.si-facts > div').filter({hasText:'可导入'}).locator('dd')).toHaveText('10');
  const scopeConfirm=dialog.getByRole('button',{name:'确认建立索引',exact:true});
  const prefixInput=dialog.getByLabel('目录前缀',{exact:true});
  await expect(scopeConfirm).toBeVisible();
  await prefixInput.fill('area-B');
  await expect(scopeConfirm).toHaveCount(0);
  await expect(dialog.getByText('当前来源、目录、递归或格式已不同于本次扫描任务；旧确认已禁用。请恢复原范围或重新扫描。',{exact:true})).toBeVisible();
  expect(confirms).toHaveLength(0);
  await prefixInput.fill('');
  await expect(scopeConfirm).toBeVisible();
  const sourceSelect=dialog.locator('.el-select').first();
  await sourceSelect.click();
  await page.getByRole('option',{name:/备用本地盘/}).click();
  await expect(scopeConfirm).toHaveCount(0);
  await expect(dialog.getByText('当前来源、目录、递归或格式已不同于本次扫描任务；旧确认已禁用。请恢复原范围或重新扫描。',{exact:true})).toBeVisible();
  await sourceSelect.click();
  await page.getByRole('option',{name:/本地素材盘（local）/}).click();
  await expect(scopeConfirm).toBeVisible();
  expect(confirms).toHaveLength(0);
  const recursiveSwitch=dialog.getByRole('switch',{name:'递归扫描'});
  await expect(recursiveSwitch).toBeChecked();
  const recursiveLabel=dialog.locator('label.si-inline').filter({hasText:'递归扫描'});
  await recursiveLabel.click();
  await expect(scopeConfirm).toHaveCount(0);
  await expect(dialog.getByText('当前来源、目录、递归或格式已不同于本次扫描任务；旧确认已禁用。请恢复原范围或重新扫描。',{exact:true})).toBeVisible();
  await recursiveLabel.click();
  await expect(scopeConfirm).toBeVisible();
  const formatSelect=dialog.locator('label').filter({hasText:'素材格式'}).locator('.el-select');
  await formatSelect.click();
  await page.getByRole('option',{name:'仅图片',exact:true}).click();
  await expect(scopeConfirm).toHaveCount(0);
  await formatSelect.click();
  await page.getByRole('option',{name:'自动识别',exact:true}).click();
  await expect(scopeConfirm).toBeVisible();
  expect(confirms).toHaveLength(0);
  await expect(dialog.getByText('外部类别映射',{exact:true})).toBeVisible();
  await expect(dialog).toContainText('fire');
  await dialog.locator('.si-mapping-row .el-select').click();
  await page.getByRole('option',{name:'fire',exact:true}).click();
  await expect(dialog.locator('.si-mapping-row .el-select')).toContainText('fire');
 await page.setViewportSize({width:1440,height:900});
 await page.screenshot({path:'../test-results/vue-catalog/storage-import-1440x900.png',animations:'disabled'});
 await page.screenshot({path:info.outputPath('storage-import-awaiting-confirmation.png'),animations:'disabled'});
 const confirmButton=dialog.getByRole('button',{name:'确认建立索引',exact:true});
 await expect(confirmButton).toBeDisabled();
 const qualityBox=dialog.locator('.si-quality .el-checkbox');
 await qualityBox.scrollIntoViewIfNeeded();
 await qualityBox.click();
 await expect(dialog.locator('.si-quality .el-checkbox')).toHaveClass(/is-checked/);
 await expect(confirmButton).toBeEnabled();
 await confirmButton.click();
  await expect(dialog.locator('.si-facts > div').filter({hasText:'状态'}).locator('dd')).toHaveText('建立索引中');
 await expect(dialog.getByText('正在处理，请稍候…')).toBeVisible();
 await expect(dialog.getByText(/素材索引已建立/)).toHaveCount(0);
 expect(confirms).toHaveLength(1);
 expect(confirms[0].url).toBe('/api/v61/projects/p/storage-imports/task-1/confirm');
 expect(confirms[0].body).toEqual({accept_quality_report:true,label_mapping:{'0':'fire'}});
 expect(writes).toEqual([
  'POST /api/v61/projects/p/storage-imports/scan',
  'POST /api/v61/projects/p/storage-imports/task-1/confirm',
 ]);
 await page.screenshot({path:info.outputPath('storage-import-running.png'),animations:'disabled'});
 taskState='SUCCEEDED';
 const polled=await page.waitForResponse(response=>response.request().method()==='GET'&&new URL(response.url()).pathname==='/api/v61/projects/p/storage-imports/task-1');
 expect(polled.ok()).toBeTruthy();
 expect((await polled.json()).task_id).toBe('task-1');
 await expect(dialog.getByText('已完成',{exact:true})).toBeVisible();
 await expect(dialog.getByText(/素材索引已建立：5 条/)).toBeVisible();
 await expect(dialog.locator('.si-facts > div').filter({hasText:'状态'}).locator('dd')).toHaveText('已完成');
 await expect(dialog.getByRole('button',{name:'确认建立索引',exact:true})).toHaveCount(0);
 expect(taskReads).toEqual(['task-1']);
 await page.screenshot({path:info.outputPath('storage-import-succeeded.png'),animations:'disabled'});

 // A second accepted import stays RUNNING across a real browser reload. Its
 // identity is persisted by actor/project; the reload only offers a recovery
 // entry and never creates another scan or confirmation by itself.
  scanStatus='RUNNING';
  await dialog.getByRole('button',{name:'开始扫描',exact:true}).click();
  await expect(dialog.getByText('扫描中',{exact:true})).toBeVisible();
 expect(scans).toHaveLength(2);
 expect(scans[1].taskId).toBe('task-2');
 await expect(dialog.getByRole('button',{name:'确认建立索引',exact:true})).toHaveCount(0);
 await expect(dialog.getByRole('button',{name:'开始扫描',exact:true})).toBeDisabled();
 const saved=await page.evaluate(()=>{
  const out:Record<string,string>={};
  for(let i=0;i<sessionStorage.length;i+=1){
   const key=sessionStorage.key(i);
   if(key)out[key]=sessionStorage.getItem(key)||'';
  }
  return out;
 });
 const recoveryEntries=Object.entries(saved).filter(([key])=>key.startsWith('storage-import-recovery:v1:'));
 expect(recoveryEntries).toHaveLength(1);
 expect(JSON.parse(recoveryEntries[0][0].slice('storage-import-recovery:v1:'.length))).toEqual([JSON.stringify(['','隔离用户']),'p']);
  expect(JSON.parse(recoveryEntries[0][1])).toEqual({
   version:1,task_id:'task-2',scope:{taskId:'task-2',sourceId:'local-1',prefix:'',recursive:true,format:'auto',datasetYaml:''},
  });
 const writesBeforeReload=writes.length, readsBeforeReload=taskReads.length;
 expect(writes).toEqual([
  'POST /api/v61/projects/p/storage-imports/scan',
  'POST /api/v61/projects/p/storage-imports/task-1/confirm',
  'POST /api/v61/projects/p/storage-imports/scan',
 ]);
 expect(writesBeforeReload).toBe(3);
 await page.reload();
 await expect(page.getByRole('navigation',{name:'存储管理分区'})).toBeVisible();
 await expect(page.getByRole('region',{name:'存储导入任务'})).toBeVisible();
 await expect(page.getByRole('button',{name:'查看原导入任务',exact:true})).toBeVisible();
 await expect(page.getByRole('button',{name:'开始导入',exact:true})).toBeVisible();
 await expect(page.getByRole('dialog',{name:'从存储导入素材'})).toHaveCount(0);
 expect(writes).toHaveLength(writesBeforeReload);
 expect(confirms).toHaveLength(1);
 await page.screenshot({path:info.outputPath('storage-import-recovery-entry.png'),animations:'disabled'});
 await page.getByRole('button',{name:'查看原导入任务',exact:true}).click();
 const restoredDialog=page.getByRole('dialog',{name:'从存储导入素材'});
 await expect(restoredDialog).toBeVisible();
 await expect(restoredDialog.locator('.si-recovery-identity')).toContainText('task-2');
 await expect(restoredDialog.getByText('扫描中',{exact:true})).toBeVisible();
 await expect(restoredDialog.getByRole('button',{name:'开始扫描',exact:true})).toBeDisabled();
 expect(writes).toHaveLength(writesBeforeReload);
 await page.screenshot({path:info.outputPath('storage-import-recovered-original-task.png'),animations:'disabled'});
 taskState='AWAITING_CONFIRMATION';
 await expect(restoredDialog.getByText('待确认',{exact:true})).toBeVisible({timeout:5000});
  expect(writes).toHaveLength(writesBeforeReload);
  await expect(restoredDialog.getByText('外部类别映射',{exact:true})).toBeVisible();
  await restoredDialog.locator('.si-mapping-row .el-select').click();
  await page.getByRole('option',{name:'fire',exact:true}).click();
  await expect(restoredDialog.locator('.si-mapping-row .el-select')).toContainText('fire');
 const restoredConfirm=restoredDialog.getByRole('button',{name:'确认建立索引',exact:true});
 await expect(restoredConfirm).toBeDisabled();
 await restoredDialog.locator('.si-quality .el-checkbox').click();
 await expect(restoredConfirm).toBeEnabled();
 await restoredConfirm.click();
 await expect(restoredDialog.locator('.si-facts > div').filter({hasText:'状态'}).locator('dd')).toHaveText('建立索引中');
 expect(confirms).toHaveLength(2);
 expect(confirms[1]).toEqual({url:'/api/v61/projects/p/storage-imports/task-2/confirm',body:{label_mapping:{'0':'fire'},accept_quality_report:true}});
 expect(writes).toEqual([
  'POST /api/v61/projects/p/storage-imports/scan',
  'POST /api/v61/projects/p/storage-imports/task-1/confirm',
  'POST /api/v61/projects/p/storage-imports/scan',
  'POST /api/v61/projects/p/storage-imports/task-2/confirm',
 ]);
 expect(scans.map(row=>row.taskId)).toEqual(['task-1','task-2']);
 taskState='SUCCEEDED';
 const restoredCompleted=page.waitForResponse(response=>response.request().method()==='GET'&&new URL(response.url()).pathname==='/api/v61/projects/p/storage-imports/task-2');
 expect((await (await restoredCompleted).json()).task_id).toBe('task-2');
 await expect(restoredDialog.getByText('已完成',{exact:true})).toBeVisible();
 await expect(restoredDialog.getByText(/素材索引已建立：5 条/)).toBeVisible();
 expect(taskReads.slice(readsBeforeReload).length).toBeGreaterThan(0);
 expect(taskReads.slice(readsBeforeReload).every(id=>id==='task-2')).toBe(true);
 expect(writes).toHaveLength(4);
 // The verified terminal is not a permanent block: the original entry can
 // still start a new independent import for this actor and project.
 await restoredDialog.locator('.el-select').first().click();
 await page.getByRole('option',{name:/本地素材盘/}).click();
 await expect(restoredDialog.locator('.el-select').first()).toContainText('本地素材盘');
 const nextScan=restoredDialog.getByRole('button',{name:'开始扫描',exact:true});
 await expect(nextScan).toBeEnabled();
 await nextScan.click();
 await expect(restoredDialog.getByText('扫描中',{exact:true})).toBeVisible();
 expect(scans).toHaveLength(3);
 expect(scans[2].taskId).toBe('task-3');
 expect(writes.at(-1)).toBe('POST /api/v61/projects/p/storage-imports/scan');
 info.annotations.push({type:'runtime-evidence',description:'real Chrome (channel chrome, single worker); storage import API responses are isolated page.route fixtures'});
});

test('storage import recovery loads project labels for worker to person mapping and can re-query after label read failure',async({page})=>{
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 const actorKey=String(JSON.stringify(['','隔离用户']));
 await page.addInitScript(({key})=>sessionStorage.setItem(key,JSON.stringify({version:1,task_id:'task-worker'})),{
  key:'storage-import-recovery:v1:'+JSON.stringify([actorKey,'p']),
 });
 const taskReads:string[]=[],writes:string[]=[],confirmRequests:{url:string;body:any}[]=[];
 let taskState='RUNNING',labelReads=0,confirms=0,scans=0;
 let labelStartedResolve!:()=>void,labelRelease!:()=>void;
 const labelStarted=new Promise<void>(resolve=>{labelStartedResolve=resolve});
 const labelGate=new Promise<void>(resolve=>{labelRelease=resolve});
 const task=(state:string)=>({
  task_id:'task-worker',project_id:'p',kind:'MATERIAL_IMPORT',status:state,
  mode:'directory_scan',execution_mode:'local',storage_source_id:'local-1',prefix:'',recursive:true,import_format:'auto',
  stage:state==='AWAITING_CONFIRMATION'?'awaiting_confirmation':state==='SUCCEEDED'?'done':'scanning',progress:state==='AWAITING_CONFIRMATION'?0.45:state==='SUCCEEDED'?1:0.4,error:null,
  metrics:{scanned_files:12,importable_images:10,duplicates:2},
  result:state==='AWAITING_CONFIRMATION'
   ?{quality:{boxes:37,annotation_status:{annotated:11,confirmed_empty:1}},external_classes:[{class_id:0,name:'worker',count:9}]}
   :state==='SUCCEEDED'?{imported:5}:{},
 });
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname,method=route.request().method();
  if(!['GET','HEAD'].includes(method))writes.push(method+' '+path);
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/v61/storage-sources')return route.fulfill({json:{items:[{id:'local-1',name:'本地素材盘',type:'local',enabled:true,config:{},health_status:'HEALTHY',is_default:true,secret_configured:false}]}});
  if(path==='/api/v12/projects/p/labels'){
   labelReads+=1;
   if(labelReads===1){
    labelStartedResolve();
    await labelGate;
    return route.fulfill({status:503,json:{detail:'隔离模拟：平台标签暂不可读'}});
   }
   return route.fulfill({json:{items:[{code:'person',status:'active'},{code:'worker',status:'inactive'}]}});
  }
  if(path==='/api/v61/projects/p/storage-imports/scan'&&method==='POST'){scans+=1;return route.fulfill({status:500,json:{detail:'不应发起新扫描'}});}
  if(path==='/api/v61/projects/p/storage-imports/task-worker/confirm'&&method==='POST'){
   confirms+=1;confirmRequests.push({url:path,body:route.request().postDataJSON()});taskState='RUNNING';
   return route.fulfill({status:202,json:task('RUNNING')});
  }
  if(path==='/api/v61/projects/p/storage-imports/task-worker'&&method==='GET'){
   taskReads.push('p/task-worker');
   return route.fulfill({json:task(taskState)});
  }
  return route.fulfill({json:{ok:true,items:[]}});
 });
 await page.goto('/app/#/projects/p/storage?section=imports');
 const view=page.getByRole('button',{name:'查看原导入任务',exact:true});
 const dialog=page.getByRole('dialog',{name:'从存储导入素材'});
 await expect(view).toBeVisible();
 await view.click();
 await expect(dialog.locator('.si-recovery-identity')).toContainText('task-worker');
 await expect(dialog.getByText('扫描中',{exact:true})).toBeVisible();
 expect(labelReads).toBe(0);
 taskState='AWAITING_CONFIRMATION';
 await labelStarted;
 await expect(dialog.getByText('正在读取当前项目的平台标签…',{exact:true})).toBeVisible();
 const confirmButton=dialog.getByRole('button',{name:'确认建立索引',exact:true});
 await expect(confirmButton).toBeDisabled();
 labelRelease();
 await expect(dialog.getByText('平台标签读取失败：隔离模拟：平台标签暂不可读；请重新查询原任务后重试。',{exact:true})).toBeVisible();
 expect(labelReads).toBe(1);
 expect(confirms).toBe(0);
 await expect(confirmButton).toBeDisabled();
 const retry=dialog.getByRole('button',{name:'再次查询原任务',exact:true});
 await expect(retry).toBeEnabled();
 await retry.click();
 await expect.poll(()=>labelReads).toBe(2);
 await expect(dialog.getByText('平台标签读取失败',{exact:false})).toHaveCount(0);
 const mappingSelect=dialog.locator('.si-mapping-row .el-select');
 await expect(mappingSelect).toBeVisible();
 await expect(mappingSelect).not.toContainText('worker');
 await expect(mappingSelect).toContainText('选择平台标签');
 await expect(confirmButton).toBeDisabled();
 await mappingSelect.click();
 await expect(page.getByRole('option',{name:'worker',exact:true})).toHaveCount(0);
 await page.getByRole('option',{name:'person',exact:true}).click();
 await expect(mappingSelect).toContainText('person');
 await expect(confirmButton).toBeDisabled();
 await dialog.locator('.si-quality .el-checkbox').click();
 await expect(dialog.locator('.si-quality .el-checkbox')).toHaveClass(/is-checked/);
 await expect(confirmButton).toBeEnabled();
 expect(confirms).toBe(0);
 await confirmButton.click();
 await expect.poll(()=>confirms).toBe(1);
 expect(confirms).toBe(1);
 expect(confirmRequests).toEqual([{url:'/api/v61/projects/p/storage-imports/task-worker/confirm',body:{label_mapping:{'0':'person'},accept_quality_report:true}}]);
 expect(writes).toEqual(['POST /api/v61/projects/p/storage-imports/task-worker/confirm']);
 expect(scans).toBe(0);
 expect(labelReads).toBe(2);
 expect(taskReads.length).toBeGreaterThanOrEqual(3);
 expect(taskReads.every(row=>row==='p/task-worker')).toBe(true);
 taskState='SUCCEEDED';
 await expect(dialog.getByText('已完成',{exact:true})).toBeVisible({timeout:5000});
 await expect(dialog.getByText(/素材索引已建立：5 条/)).toBeVisible();
});

test('storage import recovery retries the same original task after a failed GET and discards a mismatched response',async({page})=>{
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 const actorKey=String(JSON.stringify(['','隔离用户']));
 await page.addInitScript(({actorKey})=>{
  sessionStorage.setItem('storage-import-recovery:v1:'+JSON.stringify([actorKey,'p']),JSON.stringify({version:1,task_id:'task-retry'}));
 },{actorKey});
 const taskReads:string[]=[],writes:string[]=[];
 let failFirst=true,mismatchNext=false,scanPosts=0,confirmPosts=0;
 const task=(id:string,status:string,extra:Record<string,unknown>={})=>({
  task_id:id,project_id:'p',kind:'MATERIAL_IMPORT',status,stage:'awaiting_confirmation',progress:0.45,error:null,
  mode:'directory_scan',execution_mode:'local',storage_source_id:'local-1',prefix:'',recursive:true,import_format:'auto',
  metrics:{scanned_files:12,importable_images:10,duplicates:2},
  result:{quality:{boxes:37,annotation_status:{annotated:11,confirmed_empty:1}},external_classes:[{class_id:0,name:'fire',count:9}]},
  ...extra,
 });
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname,method=route.request().method();
  if(!['GET','HEAD'].includes(method))writes.push(method+' '+path);
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/v61/storage-sources')return route.fulfill({json:{items:[{id:'local-1',name:'本地素材盘',type:'local',enabled:true,config:{},health_status:'HEALTHY',is_default:true,secret_configured:false}]}});
  if(path==='/api/v12/projects/p/labels')return route.fulfill({json:{items:[{code:'fire'}]}});
  if(path.endsWith('/storage-imports/scan')&&method==='POST'){scanPosts+=1;return route.fulfill({status:500,json:{detail:'不应发起新扫描'}});}
  if(path.endsWith('/confirm')&&method==='POST'){confirmPosts+=1;return route.fulfill({status:500,json:{detail:'不应自动确认'}});}
  const match=/^\/api\/v61\/projects\/p\/storage-imports\/([^/]+)$/.exec(path);
  if(match&&method==='GET'){
   taskReads.push(match[1]);
   if(failFirst){failFirst=false;return route.fulfill({status:503,json:{detail:'隔离模拟：原任务暂不可读'}});}
   if(mismatchNext){mismatchNext=false;return route.fulfill({json:task('task-other','SUCCEEDED',{project_id:'q',result:{imported:99}})});}
   return route.fulfill({json:task('task-retry','AWAITING_CONFIRMATION')});
  }
  return route.fulfill({json:{ok:true,items:[]}});
 });
 await page.goto('/app/#/projects/p/storage?section=imports');
 const view=page.getByRole('button',{name:'查看原导入任务',exact:true});
 await expect(view).toBeVisible();
 await view.click();
 const dialog=page.getByRole('dialog',{name:'从存储导入素材'});
 await expect(dialog).toBeVisible();
 await expect(dialog.getByText('无法核验原导入任务：隔离模拟：原任务暂不可读',{exact:true})).toBeVisible();
 await expect(dialog.locator('.si-recovery-identity')).toContainText('task-retry');
 await expect(dialog.getByRole('button',{name:'再次查询原任务',exact:true})).toBeVisible();
 const stored=await page.evaluate(()=>{
  const out:Record<string,string>={};
  for(let i=0;i<sessionStorage.length;i+=1){const key=sessionStorage.key(i);if(key)out[key]=sessionStorage.getItem(key)||'';}
  return out;
 });
 const savedRecord=Object.entries(stored).find(([key])=>key.startsWith('storage-import-recovery:v1:'));
 expect(savedRecord).toBeTruthy();
 expect(JSON.parse(savedRecord![1])).toEqual({version:1,task_id:'task-retry'});
 await dialog.locator('.el-select').first().click();
 await page.getByRole('option',{name:/本地素材盘/}).click();
 await expect(dialog.getByRole('button',{name:'开始扫描',exact:true})).toBeDisabled();
 await dialog.getByRole('button',{name:'再次查询原任务',exact:true}).click();
 await expect(dialog.getByText('待确认',{exact:true})).toBeVisible();
 await expect(dialog.getByText('无法核验原导入任务',{exact:false})).toHaveCount(0);
 expect(taskReads).toEqual(['task-retry','task-retry']);
 await expect(dialog.getByRole('button',{name:'开始扫描',exact:true})).toBeDisabled();
 mismatchNext=true;
 await dialog.getByRole('button',{name:'再次查询原任务',exact:true}).click();
 await expect.poll(()=>taskReads.length).toBe(3);
 await expect(dialog.getByText('无法核验原导入任务：导入任务响应身份不一致，已丢弃本次响应',{exact:true})).toBeVisible();
 await expect(dialog.getByText('待确认',{exact:true})).toBeVisible();
 await expect(dialog.getByText('task-other',{exact:false})).toHaveCount(0);
 await expect(dialog.getByText('已完成',{exact:true})).toHaveCount(0);
 await dialog.getByRole('button',{name:'再次查询原任务',exact:true}).click();
 await expect(dialog.getByText('无法核验原导入任务',{exact:false})).toHaveCount(0);
 await expect(dialog.getByText('待确认',{exact:true})).toBeVisible();
 expect(taskReads).toEqual(['task-retry','task-retry','task-retry','task-retry']);
 expect(scanPosts).toBe(0);
 expect(confirmPosts).toBe(0);
 expect(writes).toEqual([]);
 await expect(dialog.getByRole('button',{name:'开始扫描',exact:true})).toBeDisabled();
});

test('storage import recovery stays within actor and project scope and ignores late responses after close or switch',async({page})=>{
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 let currentActor='隔离用户';
 const actorA=String(JSON.stringify(['','隔离用户'])),actorB=String(JSON.stringify(['','另一个用户']));
 const keyFor=(actor:string,projectId:string)=>'storage-import-recovery:v1:'+JSON.stringify([actor,projectId]);
 await page.addInitScript(({keys})=>{
  for(const [key,value] of Object.entries(keys))sessionStorage.setItem(key,value);
 },{keys:{
  [keyFor(actorA,'p')]:JSON.stringify({version:1,task_id:'task-p'}),
  [keyFor(actorA,'q')]:JSON.stringify({version:1,task_id:'task-q'}),
 }});
 const taskReads:string[]=[],writes:string[]=[];
 let sourceReads=0;
 const task=(projectId:string,id:string,status:string,extra:Record<string,unknown>={})=>({
  task_id:id,project_id:projectId,kind:'MATERIAL_IMPORT',status,stage:'awaiting_confirmation',progress:0.45,error:null,
  mode:'directory_scan',execution_mode:'local',storage_source_id:'local-1',prefix:'',recursive:true,import_format:'auto',
  metrics:{scanned_files:2,importable_images:2,duplicates:0},
  result:{quality:{boxes:3,annotation_status:{annotated:2,confirmed_empty:0}},external_classes:[{class_id:0,name:'fire',count:2}],imported:status==='SUCCEEDED'?99:undefined},
  ...extra,
 });
 let holdNextTaskGet=false;
 const gates:{started:Promise<void>;markStarted:()=>void;release:Promise<void>;markReleased:()=>void}[]=[];
 function holdNext(){
  let markStarted!:()=>void,markReleased!:()=>void;
  const gate={started:new Promise<void>(resolve=>{markStarted=resolve}),markStarted:()=>markStarted(),
   release:new Promise<void>(resolve=>{markReleased=resolve}),markReleased:()=>markReleased()};
  holdNextTaskGet=true;gates.push(gate);return gate;
 }
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname,method=route.request().method();
  if(!['GET','HEAD'].includes(method))writes.push(method+' '+path);
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:currentActor}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目 P'},{id:'q',name:'隔离项目 Q'}]});
  if(path==='/api/v61/storage-sources'){sourceReads+=1;return route.fulfill({json:{items:[{id:'local-1',name:'本地素材盘',type:'local',enabled:true,config:{},health_status:'HEALTHY',is_default:true,secret_configured:false}]}});}
  if(/^\/api\/v12\/projects\/[pq]\/labels$/.test(path))return route.fulfill({json:{items:[{code:'fire'}]}});
  const match=/^\/api\/v61\/projects\/([pq])\/storage-imports\/([^/]+)$/.exec(path);
  if(match&&method==='GET'){
   taskReads.push(`${match[1]}/${match[2]}`);
    if(holdNextTaskGet){
     holdNextTaskGet=false;
     // The route handler waits on the oldest armed gate; the test marks it
     // started and releases it after closing or changing scope.
     const pending=gates.shift()!;pending.markStarted();
    try{await pending.release}catch{return}
    try{return await route.fulfill({json:task(match[1],match[2],'SUCCEEDED')})}catch{return}
   }
   return route.fulfill({json:task(match[1],match[2],'AWAITING_CONFIRMATION')});
  }
  return route.fulfill({json:{ok:true,items:[]}});
 });
 await page.goto('/app/#/projects/p/storage?section=imports');
 const view=page.getByRole('button',{name:'查看原导入任务',exact:true});
 const dialog=page.getByRole('dialog',{name:'从存储导入素材'});
 await expect(view).toBeVisible();
 const first=holdNext();
 await view.click();
 await first.started;
 await expect(dialog.locator('.si-recovery-identity')).toContainText('task-p');
 const sourcesBeforeClose=sourceReads;
 await dialog.getByRole('button',{name:'关闭',exact:true}).click();
 await expect(dialog).toBeHidden();
 first.markReleased();
 await page.waitForTimeout(250);
 await expect(dialog).toHaveCount(0);
 await expect(page.getByText(/素材索引已建立：99 条/)).toHaveCount(0);
 expect(sourceReads).toBe(sourcesBeforeClose);
 expect(taskReads).toEqual(['p/task-p']);
 await view.click();
 await expect(dialog.getByText('待确认',{exact:true})).toBeVisible();
 expect(taskReads).toEqual(['p/task-p','p/task-p']);
 await dialog.getByRole('button',{name:'关闭',exact:true}).click();
 await expect(dialog).toBeHidden();
 const second=holdNext();
 await view.click();
 await second.started;
 await page.evaluate(()=>{location.hash='#/projects/q/storage?section=imports'});
 await expect(page).toHaveURL(/\/projects\/q\/storage\?section=imports$/);
 await expect(page.getByRole('dialog',{name:'从存储导入素材'})).toHaveCount(0);
 await expect(view).toBeVisible();
 await view.click();
 await expect(dialog.getByText('待确认',{exact:true})).toBeVisible();
 await expect(dialog.locator('.si-recovery-identity')).toContainText('task-q');
 await expect(dialog.getByText('task-p',{exact:false})).toHaveCount(0);
 const sourcesBeforeLate=sourceReads;
 second.markReleased();
 await page.waitForTimeout(250);
 await expect(dialog).toBeVisible();
 await expect(dialog.getByText('待确认',{exact:true})).toBeVisible();
 await expect(dialog.getByText(/素材索引已建立：99 条/)).toHaveCount(0);
 await expect(dialog.locator('.si-recovery-identity')).toContainText('task-q');
 expect(sourceReads).toBe(sourcesBeforeLate);
 expect(taskReads).toEqual(['p/task-p','p/task-p','p/task-p','q/task-q']);
 currentActor='另一个用户';
 await page.reload();
 await expect(page.getByRole('region',{name:'存储导入任务'})).toBeVisible();
 await expect(page.getByRole('button',{name:'查看原导入任务',exact:true})).toHaveCount(0);
 await expect(page.getByRole('dialog',{name:'从存储导入素材'})).toHaveCount(0);
 const keysAfterActor=await page.evaluate(()=>{
  const out:string[]=[];
  for(let i=0;i<sessionStorage.length;i+=1){const key=sessionStorage.key(i);if(key)out.push(key);}
  return out;
 });
 expect(keysAfterActor).toContain(keyFor(actorA,'p'));
 expect(keysAfterActor).toContain(keyFor(actorA,'q'));
 expect(keysAfterActor).not.toContain(keyFor(actorB,'p'));
 expect(keysAfterActor).not.toContain(keyFor(actorB,'q'));
 expect(writes).toEqual([]);
});

test('storage import keeps an in-dialog task visible when recovery storage fails and never guesses a lost scan response',async({page})=>{
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.addInitScript(()=>{
  const original=Storage.prototype.setItem;
  Storage.prototype.setItem=function(key,value){
   if(String(key).startsWith('storage-import-recovery:'))throw new DOMException('quota','QuotaExceededError');
   return original.call(this,key,value);
  };
 });
 const writes:string[]=[];
 const scans:string[]=[];
 let scanMode:'valid'|'lost'='valid',confirms=0;
 const task=(id:string)=>({
  task_id:id,project_id:'p',kind:'MATERIAL_IMPORT',status:'AWAITING_CONFIRMATION',stage:'awaiting_confirmation',progress:0.45,error:null,
  mode:'directory_scan',execution_mode:'local',storage_source_id:'local-1',prefix:'',recursive:true,import_format:'auto',
  metrics:{scanned_files:12,importable_images:10,duplicates:2},
  result:{quality:{boxes:37,annotation_status:{annotated:11,confirmed_empty:1}},external_classes:[{class_id:0,name:'fire',count:9}]},
 });
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname,method=route.request().method();
  if(!['GET','HEAD'].includes(method))writes.push(method+' '+path);
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/v61/storage-sources')return route.fulfill({json:{items:[{id:'local-1',name:'本地素材盘',type:'local',enabled:true,config:{},health_status:'HEALTHY',is_default:true,secret_configured:false}]}});
  if(path==='/api/v12/projects/p/labels')return route.fulfill({json:{items:[{code:'fire'}]}});
  if(path==='/api/v61/projects/p/storage-imports/scan'&&method==='POST'){
   scans.push('scan');
   if(scanMode==='lost')return route.abort('failed');
   return route.fulfill({status:202,json:task('task-norecord')});
  }
  if(path.endsWith('/confirm')&&method==='POST'){confirms+=1;return route.fulfill({status:500,json:{detail:'本用例不应提交确认'}});}
  return route.fulfill({json:{ok:true,items:[]}});
 });
 const dialog=page.getByRole('dialog',{name:'从存储导入素材'});
 await page.goto('/app/#/projects/p/storage?section=imports');
 await expect(page.getByRole('button',{name:'查看原导入任务',exact:true})).toHaveCount(0);
 await page.getByRole('button',{name:'开始导入',exact:true}).click();
 await expect(dialog).toBeVisible();
 await dialog.locator('.el-select').first().click();
 await page.getByRole('option',{name:/本地素材盘/}).click();
 await dialog.getByRole('button',{name:'开始扫描',exact:true}).click();
 await expect(dialog.getByText('待确认',{exact:true})).toBeVisible();
 await expect(dialog.getByText('浏览器未能保存原导入任务记录，刷新恢复不可用；当前弹窗内任务仍可继续核对。',{exact:true})).toBeVisible();
 await expect(dialog.locator('.si-recovery-identity')).toContainText('task-norecord');
 await expect(dialog.getByRole('button',{name:'确认建立索引',exact:true})).toBeVisible();
 await expect(page.getByRole('button',{name:'查看原导入任务',exact:true})).toHaveCount(0);
 const keys=await page.evaluate(()=>{
  const out:string[]=[];
  for(let i=0;i<sessionStorage.length;i+=1){const key=sessionStorage.key(i);if(key)out.push(key);}
  return out;
 });
 expect(keys.filter(key=>key.startsWith('storage-import-recovery:'))).toEqual([]);
 expect(scans).toEqual(['scan']);
 await page.reload();
 await expect(page.getByRole('region',{name:'存储导入任务'})).toBeVisible();
 await expect(page.getByRole('button',{name:'查看原导入任务',exact:true})).toHaveCount(0);
 await page.getByRole('button',{name:'开始导入',exact:true}).click();
 await expect(dialog).toBeVisible();
 await dialog.locator('.el-select').first().click();
 await page.getByRole('option',{name:/本地素材盘/}).click();
 scanMode='lost';
 await dialog.getByRole('button',{name:'开始扫描',exact:true}).click();
 await expect(dialog.locator('.el-alert--error')).toBeVisible();
 await page.waitForTimeout(2600);
 expect(scans).toEqual(['scan','scan']);
 expect(confirms).toBe(0);
 expect(writes).toEqual(['POST /api/v61/projects/p/storage-imports/scan','POST /api/v61/projects/p/storage-imports/scan']);
 await expect(page.getByRole('button',{name:'查看原导入任务',exact:true})).toHaveCount(0);
 await expect(dialog.getByText('原导入任务',{exact:false})).toHaveCount(0);
 await expect(dialog.getByText('待确认',{exact:true})).toHaveCount(0);
});

test('storage rescan separates configuration, differences, mapping and application while destructive policies stay off',async({page},info)=>{
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.addInitScript(()=>localStorage.setItem('mc_storage_rescan_p_local-1','abcdef123456'));
 let confirmWrites=0;
 const task={task_id:'abcdef123456',project_id:'p',kind:'MATERIAL_IMPORT',status:'AWAITING_CONFIRMATION',accepted:null,execution_mode:'local',import_format:'yolo',
  counts:{NEW:4,CHANGED:2,MISSING:1},annotation_counts:{ANNOTATION_NEW:3,ANNOTATION_CHANGED:1,ANNOTATION_REMOVED:2,ANNOTATION_CONFLICT:1},
  examples:{NEW:['new-a.jpg','new-b.jpg']},quality:{boxes:37,issues:{low_confidence:2}},
  external_classes:[{class_id:'fire',name:'fire',image_count:3,box_count:7},{class_id:'smoke',name:'smoke',image_count:2,box_count:5}]};
 const preflight={local_available:true,agent_available:false,local_supported_formats:['images','yolo','coco','voc'],agent_supported_formats:[],eligible_nodes:[]};
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname,method=route.request().method();
  if(method!=='GET'&&path.endsWith('/confirm'))confirmWrites+=1;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/v61/storage-sources')return route.fulfill({json:{items:[{id:'local-1',name:'测试存储源',type:'local',enabled:true,is_default:false,config:{root:'/data/test'},health_status:'HEALTHY',last_checked_at:'2026-12-17T10:00:00Z',secret_configured:false}]}});
  if(path==='/api/v12/projects/p/labels')return route.fulfill({json:{ok:true,items:[{class_id:1,code:'fire',display_name:'明火',status:'active'}]}});
  if(path==='/api/v61/projects/p/storage-sources/local-1/rescans/preflight')return route.fulfill({json:preflight});
  if(path==='/api/v61/projects/p/storage-rescans/abcdef123456')return route.fulfill({json:task});
  return route.fulfill({json:{ok:true,items:[],config:{},metrics:{}}});
 });
 await page.goto('/app/#/projects/p/storage');
 await page.getByRole('row').filter({hasText:'测试存储源'}).getByRole('button',{name:'更多操作 测试存储源',exact:true}).click();
 await page.getByRole('menuitem',{name:'重新扫描 / 恢复',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'存储源重新扫描 / 恢复 · 测试存储源',exact:true});
 await expect(dialog).toBeVisible();
 await expect(dialog.getByRole('heading',{name:'差异确认',exact:true})).toBeVisible();
 for(const name of ['扫描配置','类别映射','应用结果'])await expect(dialog.getByRole('region',{name,exact:true}).getByRole('heading',{name,exact:true})).toBeHidden();
 const removed=dialog.getByRole('checkbox',{name:'外部标注删除时清空平台标注',exact:true});
 const conflicts=dialog.getByRole('checkbox',{name:'覆盖与平台人工修改冲突的标注',exact:true});
 const quality=dialog.getByRole('checkbox',{name:'已确认标注质量报告（异常项不会被自动视为通过）',exact:true});
 await expect(removed).not.toBeChecked();
 await expect(conflicts).not.toBeChecked();
 await expect(quality).not.toBeChecked();
 await expect(dialog.getByText('1 个外部类别尚未映射，不能提交同步确认。',{exact:true})).toBeHidden();
 expect(confirmWrites).toBe(0);
 await page.setViewportSize({width:1440,height:900});
 await page.screenshot({path:info.outputPath('storage-rescan-config-difference-1440x900.png'),animations:'disabled'});
 await dialog.locator('.rescan-safety-note').scrollIntoViewIfNeeded();
 await page.screenshot({path:info.outputPath('storage-rescan-policies-1440x900.png'),animations:'disabled'});
 await dialog.getByRole('button',{name:'下一步',exact:true}).click();
 await expect(dialog.getByRole('heading',{name:'类别映射',exact:true})).toBeVisible();
 await expect(dialog.getByText('1 个外部类别尚未映射，不能提交同步确认。',{exact:true})).toBeVisible();
 await expect(dialog.getByRole('button',{name:'确认应用',exact:true})).toBeDisabled();
 await dialog.getByRole('region',{name:'类别映射',exact:true}).scrollIntoViewIfNeeded();
 await page.screenshot({path:info.outputPath('storage-rescan-mapping-application-1440x900.png'),animations:'disabled'});
});

for(const readback of ['RUNNING','AWAITING_CONFIRMATION','REJECTED','SUCCEEDED_NO_COUNT','PARTIAL_SUCCESS_NO_COUNT'] as const){
test(`storage import lost confirm response keeps original task pending verification and readback ${readback} decides resubmission`,async({page})=>{
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 let taskState='AWAITING_CONFIRMATION',confirms=0,scans=0,taskGets=0;
 const task=(id:string,status:string)=>({
  task_id:id,project_id:'p',kind:'MATERIAL_IMPORT',status,stage:status==='AWAITING_CONFIRMATION'?'awaiting_confirmation':status==='RUNNING'?'importing':'done',
  progress:status==='AWAITING_CONFIRMATION'?0.45:0.8,error:null,
  mode:'directory_scan',execution_mode:'local',storage_source_id:'local-1',prefix:'',recursive:true,import_format:'auto',
  metrics:{scanned_files:12,importable_images:10,duplicates:2},
  result:{quality:{boxes:37,annotation_status:{annotated:11,confirmed_empty:1}},external_classes:[{class_id:0,name:'fire',count:9}]},
 });
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname,method=route.request().method();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/v61/storage-sources')return route.fulfill({json:{items:[{id:'local-1',name:'本地素材盘',type:'local',enabled:true,config:{},health_status:'HEALTHY',is_default:true,secret_configured:false}]}});
  if(path==='/api/v12/projects/p/labels')return route.fulfill({json:{items:[{code:'fire'}]}});
  if(path==='/api/v61/projects/p/storage-imports/scan'&&method==='POST'){scans++;return route.fulfill({status:202,json:task('task-lost-1','AWAITING_CONFIRMATION')})}
  if(path==='/api/v61/projects/p/storage-imports/task-lost-1/confirm'&&method==='POST'){
   confirms++;
   if(readback==='REJECTED'&&confirms===1)return route.fulfill({status:409,json:{detail:'外部类别映射已过期，请重新映射后再确认'}});
   if(readback==='SUCCEEDED_NO_COUNT'){taskState='SUCCEEDED';return route.fulfill({status:202,json:task('task-lost-1',taskState)})}
   if(readback==='PARTIAL_SUCCESS_NO_COUNT'){taskState='PARTIAL_SUCCESS';return route.fulfill({status:202,json:task('task-lost-1',taskState)})}
   taskState=readback==='REJECTED'?'RUNNING':readback;
   if(readback==='REJECTED')return route.fulfill({status:202,json:task('task-lost-1',taskState)});
   return route.abort('failed');
  }
  if(path==='/api/v61/projects/p/storage-imports/task-lost-1'&&method==='GET'){taskGets++;return route.fulfill({json:task('task-lost-1',taskState)})}
  return route.fulfill({json:{ok:true,items:[],config:{},metrics:{},can_edit:false}});
 });
 await page.goto('/app/#/projects/p/storage');
 await page.getByRole('navigation',{name:'存储管理分区'}).getByRole('button',{name:'导入任务',exact:true}).click();
 await page.getByRole('button',{name:'开始导入',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'从存储导入素材'});
 await dialog.locator('.el-select').first().click();
 await page.getByRole('option',{name:/本地素材盘/}).click();
 await dialog.getByRole('button',{name:'开始扫描',exact:true}).click();
 await expect(dialog.getByText('待确认',{exact:true})).toBeVisible();
 await expect(dialog.getByText('外部类别映射',{exact:true})).toBeVisible();
 await dialog.locator('.si-mapping-row .el-select').click();
 await page.getByRole('option',{name:'fire',exact:true}).click();
 await dialog.locator('.si-quality .el-checkbox').click();
 const confirmButton=dialog.getByRole('button',{name:'确认建立索引',exact:true});
 await expect(confirmButton).toBeEnabled();
 await confirmButton.click();
 if(readback==='SUCCEEDED_NO_COUNT'||readback==='PARTIAL_SUCCESS_NO_COUNT'){
  await expect(dialog.getByText(readback==='SUCCEEDED_NO_COUNT'?'已完成':'部分完成',{exact:true})).toBeVisible();
  await expect(dialog.getByText('导入任务已结束；服务端未提供导入数量，请从素材列表核对实际结果。',{exact:true})).toBeVisible();
  await expect(dialog.getByText(/素材索引已建立：0 条/)).toHaveCount(0);
  await expect(dialog.getByRole('button',{name:'确认建立索引',exact:true})).toHaveCount(0);
  expect(confirms).toBe(1);expect(scans).toBe(1);expect(taskGets).toBe(0);
  return;
 }
 if(readback==='REJECTED'){
  await expect(dialog.getByText(/外部类别映射已过期/)).toBeVisible();
  await expect(dialog.getByText('确认结果尚未确认；请只读核验原导入任务，不能重复提交确认。',{exact:true})).toHaveCount(0);
  await expect(dialog.getByRole('button',{name:'确认建立索引',exact:true})).toBeEnabled();
  expect(confirms).toBe(1);expect(scans).toBe(1);expect(taskGets).toBe(0);
 await confirmButton.click();
 await expect(dialog.getByText('建立索引中',{exact:true})).toBeVisible();
 await expect(dialog.getByText('确认结果尚未确认；请只读核验原导入任务，不能重复提交确认。',{exact:true})).toHaveCount(0);
  await expect(dialog.getByRole('button',{name:'确认建立索引',exact:true})).toHaveCount(0);
  expect(confirms).toBe(2);expect(scans).toBe(1);
  return;
 }
 await expect(dialog.getByText('确认结果尚未确认；请只读核验原导入任务，不能重复提交确认。',{exact:true})).toBeVisible();
 await expect(dialog.getByText(/确认结果待核验：/)).toBeVisible();
 await expect(dialog.getByRole('button',{name:'确认建立索引',exact:true})).toHaveCount(0);
 expect(confirms).toBe(1);expect(scans).toBe(1);expect(taskGets).toBe(0);
 const verify=dialog.getByRole('button',{name:'核验原确认任务',exact:true});
 await verify.click();
 await expect.poll(()=>taskGets).toBeGreaterThanOrEqual(1);
 await expect(dialog.getByText(readback==='RUNNING'?'建立索引中':'待确认',{exact:true})).toBeVisible();
 await expect(dialog.getByText('确认结果尚未确认；请只读核验原导入任务，不能重复提交确认。',{exact:true})).toHaveCount(0);
 await expect(dialog.getByRole('button',{name:'确认建立索引',exact:true})).toHaveCount(readback==='RUNNING'?0:1);
 expect(confirms).toBe(1);expect(scans).toBe(1);
});
}

test('storage import YOLO confirmation is bound to resolved dataset_yaml and restores only recorded or proven scope',async({page},info)=>{
 test.setTimeout(60000);
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 const scans:any[]=[],confirms:any[]=[];
 let taskGets=0,activeTaskId='',yamlEvidence:string|null|undefined='a.yaml',qualityBoxes=3,externalClass='fire';
 const task=(id:string,status='AWAITING_CONFIRMATION')=>{
  const result:Record<string,unknown>=status==='AWAITING_CONFIRMATION'?{
   quality:{boxes:qualityBoxes,annotation_status:{annotated:2,confirmed_empty:1}},
   external_classes:[{class_id:0,name:externalClass,count:3}],
  }:{imported:2};
  if(status==='AWAITING_CONFIRMATION'&&yamlEvidence!==undefined)result.dataset_yaml=yamlEvidence;
  return {
   task_id:id,project_id:'p',kind:'MATERIAL_IMPORT',status,
   mode:'directory_scan',execution_mode:'local',storage_source_id:'local-1',prefix:'',recursive:true,import_format:'yolo',
   stage:status==='AWAITING_CONFIRMATION'?'awaiting_confirmation':'importing',progress:status==='AWAITING_CONFIRMATION'?0.4:0.8,error:null,
   metrics:{scanned_files:3,importable_images:3,duplicates:0},result,
  };
 };
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname,method=route.request().method();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/v61/storage-sources')return route.fulfill({json:{items:[{id:'local-1',name:'本地素材盘',type:'local',enabled:true,config:{},health_status:'HEALTHY',is_default:true,secret_configured:false}]}});
  if(path==='/api/v12/projects/p/labels')return route.fulfill({json:{items:[{code:'fire'}]}});
  if(path==='/api/v61/projects/p/storage-imports/scan'&&method==='POST'){
   scans.push(route.request().postDataJSON());activeTaskId=`yolo-task-${scans.length}`;
   return route.fulfill({status:202,json:task(activeTaskId)});
  }
  if(/^\/api\/v61\/projects\/p\/storage-imports\/[^/]+\/confirm$/.test(path)&&method==='POST'){
   confirms.push(route.request().postDataJSON());return route.fulfill({status:202,json:task(activeTaskId,'RUNNING')});
  }
  const match=/^\/api\/v61\/projects\/p\/storage-imports\/([^/]+)$/.exec(path);
  if(match&&method==='GET'){taskGets++;return route.fulfill({json:task(match[1])});}
  return route.fulfill({json:{ok:true,items:[],config:{},metrics:{}}});
 });
 await page.goto('/app/#/projects/p/storage?section=imports');
 await page.getByRole('button',{name:'开始导入',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'从存储导入素材'});
 await dialog.locator('.el-select').first().click();
 await page.getByRole('option',{name:/本地素材盘/}).click();
 const formatSelect=dialog.locator('label').filter({hasText:'素材格式'}).locator('.el-select');
 await formatSelect.click();
 await page.getByRole('option',{name:'YOLO 标注',exact:true}).click();
 const yamlInput=dialog.locator('label').filter({hasText:'dataset.yaml'}).locator('input');
 await yamlInput.fill('a.yaml');
 await dialog.getByRole('button',{name:'开始扫描',exact:true}).click();
 await expect(dialog.getByText('待确认',{exact:true})).toBeVisible();
 expect(scans).toHaveLength(1);
 expect(scans[0]).toMatchObject({import_format:'yolo',dataset_yaml:'a.yaml',storage_source_id:'local-1'});
 await expect(dialog.locator('.si-dataset-resolved')).toContainText('a.yaml');
 const confirmButton=dialog.getByRole('button',{name:'确认建立索引',exact:true});
 await expect(confirmButton).toBeVisible();
 await dialog.locator('.si-mapping-row .el-select').click();
 await page.getByRole('option',{name:'fire',exact:true}).click();
 await dialog.locator('.si-quality .el-checkbox').click();
 await expect(confirmButton).toBeEnabled();
 qualityBoxes=4;
 await dialog.getByRole('button',{name:'再次查询原任务',exact:true}).click();
 await expect(dialog.locator('.si-quality')).toContainText('有效框 4');
 await expect(confirmButton).toBeDisabled();
 await expect(confirmButton).toBeVisible();
 await dialog.locator('.si-quality .el-checkbox').click();
 await expect(confirmButton).toBeEnabled();
 expect(confirms).toHaveLength(0);
 externalClass='smoke';
 await dialog.getByRole('button',{name:'再次查询原任务',exact:true}).click();
 await expect(dialog.locator('.si-mapping-row')).toContainText('smoke');
 await expect(dialog.locator('.si-mapping-row .el-select')).not.toContainText('fire');
 await expect(confirmButton).toBeDisabled();
 await dialog.locator('.si-mapping-row .el-select').click();
 await page.getByRole('option',{name:'fire',exact:true}).click();
 await dialog.locator('.si-quality .el-checkbox').click();
 await expect(confirmButton).toBeEnabled();
 expect(confirms).toHaveLength(0);
 await yamlInput.fill('b.yaml');
 await expect(confirmButton).toHaveCount(0);
 await expect(dialog.locator('.si-scope-changed')).toContainText('dataset.yaml');
 expect(confirms).toHaveLength(0);
 await yamlInput.fill('a.yaml');
 await expect(confirmButton).toBeVisible();
 await page.screenshot({path:info.outputPath('storage-import-yolo-scope.png'),animations:'disabled'});
 await page.reload();
 await page.getByRole('button',{name:'查看原导入任务',exact:true}).click();
 const restored=page.getByRole('dialog',{name:'从存储导入素材'});
 await expect(restored.getByText('待确认',{exact:true})).toBeVisible();
 await expect(restored.locator('label').filter({hasText:'dataset.yaml'}).locator('input')).toHaveValue('a.yaml');
 await expect(restored.getByRole('button',{name:'确认建立索引',exact:true})).toBeVisible();
 await page.evaluate(()=>{
  for(let i=0;i<sessionStorage.length;i+=1){
   const key=sessionStorage.key(i);
   if(key?.startsWith('storage-import-recovery:v1:')){
    const value=JSON.parse(sessionStorage.getItem(key)||'{}');delete value.scope;sessionStorage.setItem(key,JSON.stringify(value));
   }
  }
 });
 yamlEvidence=null;
 await page.reload();
 await page.getByRole('button',{name:'查看原导入任务',exact:true}).click();
 await expect(restored.getByText('待确认',{exact:true})).toBeVisible();
 await expect(restored.locator('label').filter({hasText:'dataset.yaml'}).locator('input')).toHaveValue('');
 await expect(restored.getByRole('button',{name:'确认建立索引',exact:true})).toHaveCount(0);
 await expect(restored.locator('.si-yaml-unverified')).toBeVisible();
 expect(confirms).toHaveLength(0);
 yamlEvidence=undefined;
 const retryRecovery=restored.getByRole('button',{name:'再次查询原任务',exact:true});
 await expect(retryRecovery).toBeEnabled();
 await retryRecovery.click();
 await expect.poll(()=>taskGets).toBeGreaterThanOrEqual(3);
 await expect(restored.locator('.si-yaml-unverified')).toBeVisible();
 await expect(restored.getByRole('button',{name:'确认建立索引',exact:true})).toHaveCount(0);
 yamlEvidence='a.yaml';
 await expect(retryRecovery).toBeEnabled();
 await retryRecovery.click();
 await expect(restored.locator('label').filter({hasText:'dataset.yaml'}).locator('input')).toHaveValue('a.yaml');
 await expect(restored.getByRole('button',{name:'确认建立索引',exact:true})).toBeVisible();
 expect(confirms).toHaveLength(0);
 expect(scans).toHaveLength(1);
 });

for(const status of ['SUCCEEDED','PARTIAL_SUCCESS'] as const){
 test(`storage import ${status} reports only a finite nonnegative integer imported count`,async({page})=>{
  test.setTimeout(120000);
  await page.route('**/app/**',route=>{
   const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
   return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
  });
  const cases=[
   {label:'missing',result:{},shows:false},{label:'null',result:{imported:null},shows:false},
   {label:'empty',result:{imported:''},shows:false},{label:'whitespace',result:{imported:'   '},shows:false},
   {label:'boolean',result:{imported:true},shows:false},{label:'negative',result:{imported:-1},shows:false},
   {label:'decimal',result:{imported:1.5},shows:false},{label:'decimal-string',result:{imported:'1.5'},shows:false},
   {label:'nonfinite',result:{imported:'__DSH_NONFINITE__'},raw:true,shows:false},
   {label:'zero',result:{imported:0},shows:true,count:'0'},{label:'positive',result:{imported:5},shows:true,count:'5'},
  ] as const;
  let sequence=0,expected:any=null;
  const task=(id:string,currentStatus:string,result:Record<string,unknown>)=>({
   task_id:id,project_id:'p',kind:'MATERIAL_IMPORT',status:currentStatus,
   mode:'directory_scan',execution_mode:'local',storage_source_id:'local-1',prefix:'',recursive:true,import_format:'images',
   stage:currentStatus==='AWAITING_CONFIRMATION'?'awaiting_confirmation':'done',progress:currentStatus==='AWAITING_CONFIRMATION'?0.4:1,error:null,
   metrics:{scanned_files:1,importable_images:1,duplicates:0},result,
  });
  await page.route('**/api/**',async route=>{
   const path=new URL(route.request().url()).pathname,method=route.request().method();
   if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
   if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
   if(path==='/api/v61/storage-sources')return route.fulfill({json:{items:[{id:'local-1',name:'本地素材盘',type:'local',enabled:true,config:{},health_status:'HEALTHY',is_default:true,secret_configured:false}]}});
   if(path==='/api/v12/projects/p/labels')return route.fulfill({json:{items:[]}});
   if(path==='/api/v61/projects/p/storage-imports/scan'&&method==='POST'){
    sequence+=1;expected=cases[sequence-1];
    return route.fulfill({status:202,json:task(`count-task-${sequence}`,'AWAITING_CONFIRMATION',{})});
   }
   if(/^\/api\/v61\/projects\/p\/storage-imports\/[^/]+\/confirm$/.test(path)&&method==='POST'){
    const value=task(`count-task-${sequence}`,status,expected.result);
    if(expected.raw)return route.fulfill({status:202,contentType:'application/json',body:JSON.stringify(value).replace('"__DSH_NONFINITE__"','1e999')});
    return route.fulfill({status:202,json:value});
   }
   return route.fulfill({json:{ok:true,items:[],config:{},metrics:{}}});
  });
  await page.goto('/app/#/projects/p/storage?section=imports');
  await page.getByRole('button',{name:'开始导入',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'从存储导入素材'});
  await dialog.locator('.el-select').first().click();
  await page.getByRole('option',{name:/本地素材盘/}).click();
  for(const item of cases){
   await dialog.getByRole('button',{name:'开始扫描',exact:true}).click();
   await expect(dialog.getByText('待确认',{exact:true})).toBeVisible();
   const confirm=dialog.getByRole('button',{name:'确认建立索引',exact:true});
   await expect(confirm).toBeEnabled();
   await confirm.click();
   await expect(dialog.getByText(status==='SUCCEEDED'?'已完成':'部分完成',{exact:true})).toBeVisible();
   if(item.shows){
    await expect(dialog.getByText(`素材索引已建立：${item.count} 条`,{exact:true})).toBeVisible();
    await expect(dialog.getByText('导入任务已结束；服务端未提供导入数量，请从素材列表核对实际结果。',{exact:true})).toHaveCount(0);
   }else{
    await expect(dialog.getByText('导入任务已结束；服务端未提供导入数量，请从素材列表核对实际结果。',{exact:true})).toBeVisible();
    await expect(dialog.getByText(/素材索引已建立：/)).toHaveCount(0);
   }
   await expect(dialog.getByRole('button',{name:'开始扫描',exact:true})).toBeEnabled();
  }
  expect(sequence).toBe(cases.length);
 });
}
