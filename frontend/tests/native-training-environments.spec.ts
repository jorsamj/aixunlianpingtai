import {expect,test,type Page} from '@playwright/test';
import {resolve} from 'node:path';

async function serveSpa(page:Page){
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
}

const asset={asset_id:'pt_'+'a'.repeat(24),file_name:'yolo11n-verified.pt',name:'已校验母模型甲',sha256:'b'.repeat(64),
 size_bytes:5600000,validation_status:'VERIFIED',validation_error:'',trainable:true,public_mother_eligible:true};
const historical={project_id:'p',algorithm_id:'a',algorithm_name:'包装检测',version_id:'v1',version_name:'首次训练',model_name:'best.pt',reason:'缺少原始摘要'};
const pendingAsset={...asset,asset_id:'pt_'+'c'.repeat(24),file_name:'inspection.pt',name:'工业检测母模型',
 framework:'ultralytics',task:'detect',architecture:'DetectionModel',nc:3,names:['Smoke','Fire','Defect'],
 public_mother_eligible:false,public_mother_code:'PUBLIC_ELIGIBILITY_UNPROVEN',
 public_mother_detail:'历史权重摘要不足',public_unproven_versions:[historical],
 local_usage:{status:'AVAILABLE',message:'本机可用，可直接选择训练'}};
const additionalAssets=[
 {...asset,asset_id:'pt_'+'d'.repeat(24),name:'车间入口与高位巡检联合检测母模型',file_name:'plant-entry-inspection.pt',source:'upload',
  validation_status:'UNVERIFIED',trainable:false,public_mother_eligible:false},
 {...asset,asset_id:'pt_'+'e'.repeat(24),name:'包装线专属权重',file_name:'packing.pt',
  algorithm_scope:{project_id:'p',algorithm_id:'packing'},public_mother_eligible:false},
 {...asset,asset_id:'pt_'+'f'.repeat(24),name:'本机登记的轮廓检测权重',file_name:'contours.pt',
  source:'controller_discovery',validation_status:'FAILED',trainable:false,public_mother_eligible:false},
];
const inventory={node_id:'node-a',display_name:'训练节点A',online:true,install_available:true,items:[]};
const installation={task_id:'minstall_1',asset_id:asset.asset_id,node_id:'node-a',status:'QUEUED',stage:'排队中',
 progress:0,created_at:'2026-12-06T00:00:00Z',installed:false};

test('an uncertain installation stays blocked across refresh without another POST',async({page})=>{
 await serveSpa(page);
 mock(page);
 let posts=0,operationId='';
 let receiptReady=false;
 await page.route('**/base-models/install-operations/*',route=>{
  expect(new URL(route.request().url()).pathname.split('/').at(-1)).toBe(operationId);
  if(!receiptReady)return route.fulfill({status:404,json:{detail:'没有回执'}});
  return route.fulfill({json:{ok:true,operation_id:operationId,asset_id:asset.asset_id,node_id:'node-a',
   sha256:asset.sha256,task_id:'minstall_2',status:'QUEUED'}});
 });
 await page.route('**/base-models/assets/*/install',route=>{
  posts++;
  const payload=route.request().postDataJSON();
  expect(payload).toMatchObject({node_id:'node-a',expected_sha256:asset.sha256,operation_id:expect.stringMatching(/^[a-f0-9]{32}$/)});
  operationId=payload.operation_id;
  return route.fulfill({status:429,json:{detail:'原请求正在核验'}});
 });
 await page.goto('/app/#/projects/p/nodes/environments?section=assets');
 await page.getByRole('button',{name:'已校验母模型甲',exact:true}).click();
 await page.getByRole('dialog',{name:'母模型详情'}).getByRole('button',{name:'安装到节点'}).click();
 const install=page.getByRole('dialog',{name:'安装母模型到节点'});
 await install.locator('.el-select').click();
 await page.getByRole('option',{name:'训练节点A',exact:true}).click();
 await install.getByRole('button',{name:'确认安装'}).click();
 await expect(install.getByText(/安装结果待核验/)).toBeVisible();
 await page.reload();
 await page.getByRole('tab',{name:'节点与安装',exact:true}).click();
 await expect(page.getByText('原安装请求结果待核验，请查阅安装任务记录。')).toBeVisible();
 await expect(page.getByRole('button',{name:'安装到节点',exact:true})).toBeDisabled();
 await page.getByRole('button',{name:'查原安装回执',exact:true}).click();
 await expect(page.getByText('尚未查到原安装回执，写入仍待核验。')).toBeVisible();
 receiptReady=true;
 await page.getByRole('button',{name:'查原安装回执',exact:true}).click();
 await expect(page.getByText(/安装任务已提交：minstall_2/)).toBeVisible();
 await page.getByRole('combobox',{name:'选择母模型资产'}).click();
 await page.getByRole('option',{name:/已校验母模型甲/}).click();
 await page.getByRole('combobox',{name:'选择安装节点'}).click();
 await page.getByRole('option',{name:'训练节点A',exact:true}).click();
 await expect(page.getByRole('button',{name:'安装到节点',exact:true})).toBeEnabled();
 expect(posts).toBe(1);
});

function mock(page:Page,{installable=true,installations=[installation] as any[],assetItems=[asset]}={}){
 const calls:{path:string;body:any;search:string}[]=[];
 let backfilled=false;
 return {calls,mock:page.route('**/api/**',async route=>{
  const request=route.request(),{pathname:path,search}=new URL(request.url());
  if(request.method()!=='GET')calls.push({path,body:path.endsWith('/upload')?null:request.postDataJSON?.(),search});
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v63/base-models/assets')return route.fulfill({json:{items:assetItems.map(row=>row.asset_id===pendingAsset.asset_id&&backfilled
   ?{...row,public_mother_eligible:true,public_mother_code:'',public_mother_detail:'原始摘要已补齐',public_unproven_versions:[]}:row),
   verification_environment:{status:'CONFIGURED'}}});
  if(path.endsWith('/public-eligibility')){
   backfilled=search==='?backfill=true';
   return route.fulfill({json:{ok:true,asset_id:pendingAsset.asset_id,public_mother_eligible:backfilled,
    code:backfilled?'':'PUBLIC_ELIGIBILITY_UNPROVEN',detail:backfilled?'原始摘要已补齐':'历史权重摘要不足',
    unproven_versions:backfilled?[]:[historical],backfilled:backfilled?[historical]:[],backfill_failures:[]}});
  }
  if(path==='/api/v62/training-devices')return route.fulfill({json:{ok:true,python_executable:'/usr/bin/python3',
   torch_version:'2.12.1',ultralytics_version:'8.4.127',cuda_version:null,cuda_available:false,gpus:[],
   cpu_name:'隔离 CPU',recommended:'auto',work_dir:'/srv/train',conda_env:'/opt/conda/envs/train',
   weights_dir:'/srv/weights',datasets_dir:'/srv/datasets',runs_dir:'/srv/runs',probed_at:'2026-12-06T09:00:00Z'}});
  if(path==='/api/v63/base-models/node-inventory')return route.fulfill({json:{items:[{...inventory,install_available:installable}]}});
  if(path==='/api/v63/base-models/installations')return route.fulfill({json:{items:installations,next_cursor:null}});
  if(path.endsWith('/install')){
   const body=request.postDataJSON();
   return route.fulfill({status:202,json:{ok:true,deduplicated:false,task_id:'minstall_2',status:'QUEUED',
    asset_id:path.split('/').at(-2),node_id:body.node_id,sha256:body.expected_sha256,operation_id:body.operation_id}});
  }
  if(path.endsWith('/upload'))return route.fulfill({json:{ok:true,asset_id:asset.asset_id,sha256:asset.sha256,reused:true,
   validation_status:'VERIFIED',public_mother_eligible:true}});
  if(path.endsWith('/verify'))return route.fulfill({status:202,json:{accepted:true,asset_id:path.split('/').at(-2),
   validation_status:'CHECKING',deduplicated:false}});
  if(path.endsWith('/cancel'))return route.fulfill({json:{ok:true,task_id:'minstall_1'}});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 })};
}

test('training environment page cancels a queued mother-model installation explicitly',async({page})=>{
 await serveSpa(page);
 const {calls}=mock(page);
 await page.goto('/app/#/projects/p/nodes/environments');
 await page.getByRole('tab',{name:'节点与安装',exact:true}).click();
 await expect(page.getByRole('heading',{name:'母模型安装任务',exact:true})).toBeVisible();
 await expect(page.getByLabel('选择母模型资产').first()).toBeVisible();
 await page.locator('.install-controls .el-select').nth(0).click();
 await page.getByRole('option',{name:/已校验母模型甲/}).click();
 await page.locator('.install-controls .el-select').nth(1).click();
 await page.getByRole('option',{name:/训练节点A/}).click();
 await page.getByRole('button',{name:'安装到节点',exact:true}).click();
 await expect.poll(()=>calls.filter(call=>call.path.endsWith('/install'))).toHaveLength(1);
 expect(calls.find(call=>call.path.endsWith('/install'))?.body).toEqual({node_id:'node-a',expected_sha256:asset.sha256,operation_id:expect.any(String)});
 await expect(page.getByText(/安装任务已提交/).first()).toBeVisible();
 await page.getByRole('button',{name:'取消',exact:true}).first().click();
 await page.getByRole('button',{name:'取消任务',exact:true}).click();
 await expect.poll(()=>calls.filter(call=>call.path.endsWith('/cancel'))).toHaveLength(1);
 expect(calls.find(call=>call.path.endsWith('/cancel'))?.path).toBe('/api/v63/base-models/installations/minstall_1/cancel');
 await expect(page.getByText(/已请求取消安装任务 minstall_1/).first()).toBeVisible();
});

test('training environment shows the real probed directories and timestamp',async({page})=>{
 await serveSpa(page);
  mock(page);
  await page.goto('/app/#/projects/p/nodes/environments');
  await expect(page.locator('#workspace-page-actions .el-button')).toHaveCount(0);
  await expect(page.getByRole('button',{name:'上传 .pt 母模型',exact:true})).toHaveCount(0);
 await page.getByRole('button',{name:'读取训练环境',exact:true}).click();
 await expect(page.getByText('/srv/weights')).toBeVisible();
 await expect(page.getByText('/srv/datasets')).toBeVisible();
 await expect(page.getByText('/srv/train')).toBeVisible();
 await expect(page.getByText('/opt/conda/envs/train')).toBeVisible();
 await expect(page.getByText('8.4.127')).toBeVisible();
 await expect(page.getByText('最近探测')).toBeVisible();
 await page.setViewportSize({width:1440,height:900});
 await page.screenshot({path:'../test-results/vue-catalog/training-environment-probe-1440x900.png',fullPage:true,animations:'disabled'});
 let failDevice=false;
 await page.route('**/api/v62/training-devices',route=>failDevice
  ?route.fulfill({status:503,json:{detail:'训练环境暂不可用'}})
  :route.fallback());
 failDevice=true;
 const failed=page.waitForResponse(response=>response.status()===503&&new URL(response.url()).pathname==='/api/v62/training-devices');
 await page.getByRole('button',{name:'读取训练环境',exact:true}).click();
 await failed;
 const stale=page.locator('.env-stale');
 await expect(stale).toContainText('当前显示上次成功读取的训练环境探测结果');
 await expect(stale).toContainText('本次刷新失败，环境结果可能不是最新');
 await expect(page.getByText('/srv/weights')).toBeVisible();
 await expect(page.getByText('8.4.127')).toBeVisible();
 failDevice=false;
 const recovered=page.waitForResponse(response=>response.status()===200&&new URL(response.url()).pathname==='/api/v62/training-devices');
 await page.getByRole('button',{name:'读取训练环境',exact:true}).click();
 await recovered;
 await expect(stale).toHaveCount(0);
 await expect(page.getByText('/srv/weights')).toBeVisible();
 await expect(page.getByText('8.4.127')).toBeVisible();
});

test('a node without install capability disables installation with the real reason',async({page})=>{
 await serveSpa(page);
 mock(page,{installable:false,installations:[]});
 await page.goto('/app/#/projects/p/nodes/environments');
 await page.getByRole('tab',{name:'节点与安装',exact:true}).click();
 await expect(page.getByText(/安装不可用：在线 Agent 未启用模型安装能力/)).toBeVisible();
 await expect(page.getByRole('button',{name:'安装到节点',exact:true})).toBeDisabled();
 await expect(page.getByRole('button',{name:'取消',exact:true})).toHaveCount(0);
});

test('mother model details separate verified weights from pending public eligibility',async({page},info)=>{
 await serveSpa(page);
 const {calls}=mock(page,{assetItems:[asset,pendingAsset,...additionalAssets]});
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/nodes/environments');
 await expect(page.getByRole('tab',{name:'训练环境',selected:true})).toBeVisible();
 const assetsTab=page.getByRole('tab',{name:'母模型资产'});
 await assetsTab.click();
 await expect(assetsTab).toHaveAttribute('aria-selected','true');
 await expect(page).toHaveURL(/\/nodes\/environments$/);
 const row=page.getByRole('row',{name:/工业检测母模型/});
 await expect(row).toContainText('校验通过');
 await expect(row).toContainText('公共资格待核验');
 await expect(row).toContainText('本机文件与环境可用，公共资格尚未确认');
 await page.setViewportSize({width:1280,height:720});
 await expect(row.getByRole('button',{name:'工业检测母模型',exact:true})).toBeVisible();
 await page.screenshot({path:info.outputPath('mother-assets-1280x720.png'),animations:'disabled'});
 await page.setViewportSize({width:1440,height:900});
 await page.screenshot({path:info.outputPath('mother-assets-1440x900.png'),animations:'disabled'});
 await row.getByRole('button',{name:'工业检测母模型',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'母模型详情'});
 await expect(dialog).toBeVisible();
 await expect(dialog.getByText('历史权重摘要不足')).toBeVisible();
 await expect(dialog.getByText('未核验',{exact:true})).toBeVisible();
 await page.screenshot({path:info.outputPath('mother-overview-1440x900.png'),animations:'disabled'});
 await dialog.getByRole('tab',{name:'资格证据'}).click();
 await expect(dialog.getByText(/首次训练/)).toBeVisible();
 await expect(dialog.getByText(pendingAsset.sha256,{exact:true})).toBeVisible();
 await page.screenshot({path:info.outputPath('mother-eligibility-pending-1440x900.png'),animations:'disabled'});
 await dialog.getByRole('tab',{name:/原始类别/}).click();
 const classSearch=dialog.getByRole('textbox',{name:'搜索原始类别'});
 await classSearch.fill('1');
 const classes=dialog.getByRole('region',{name:'原始类别'});
 await expect(classes.getByRole('status')).toHaveText('匹配 1 / 3 个已读取类别');
 await expect(classes.getByRole('row',{name:'1 Fire'})).toBeVisible();
 await expect(classes.getByRole('row',{name:/Smoke/})).toHaveCount(0);
 await classSearch.clear();
 await page.screenshot({path:info.outputPath('mother-classes-1440x900.png'),animations:'disabled'});
 await dialog.getByRole('tab',{name:'安装记录'}).click();
 await expect(dialog.getByText('当前任务页没有此资产的安装记录。')).toBeVisible();
 await page.screenshot({path:info.outputPath('mother-installations-1440x900.png'),animations:'disabled'});

 await dialog.getByRole('button',{name:'安装到节点',exact:true}).click();
 const install=page.getByRole('dialog',{name:'安装母模型到节点'});
 await expect(install).toContainText(pendingAsset.sha256);
 await install.locator('.el-select').click();
 await page.getByRole('option',{name:'训练节点A',exact:true}).click();
 await page.screenshot({path:info.outputPath('mother-install-confirm-1440x900.png'),animations:'disabled'});
 await install.getByRole('button',{name:'确认安装',exact:true}).click();
 await expect(install).toContainText('minstall_2');
 expect(calls.find(call=>call.path.endsWith('/install'))).toMatchObject({
  path:`/api/v63/base-models/assets/${pendingAsset.asset_id}/install`,
  body:{node_id:'node-a',expected_sha256:pendingAsset.sha256,operation_id:expect.any(String)},
 });
 await install.getByRole('button',{name:'返回资产详情'}).click();

 await dialog.getByRole('button',{name:'重新核对资格',exact:true}).click();
 await expect(dialog.getByRole('status').filter({hasText:'已完成资格核对，公共资格尚未确认。'})).toBeVisible();
 await dialog.getByRole('button',{name:'补齐历史摘要',exact:true}).click();
 const confirmation=page.getByRole('dialog',{name:'补齐历史摘要'});
 await expect(confirmation).toBeVisible();
 expect(calls.filter(call=>call.path.endsWith('/public-eligibility')).map(call=>call.search)).toEqual(['']);
 await confirmation.getByRole('button',{name:'补齐并核对',exact:true}).click();
 await expect(dialog.getByRole('status').filter({hasText:'公共资格已核对并确认。'})).toBeVisible();
 await expect(dialog.getByText('公共资格已确认',{exact:true})).toBeVisible();
 expect(calls.filter(call=>call.path.endsWith('/public-eligibility')).map(call=>call.search)).toEqual(['','?backfill=true']);

 await dialog.getByRole('button',{name:'关闭详情',exact:true}).click();
 await expect(dialog).toBeHidden();
 await expect(assetsTab).toHaveAttribute('aria-selected','true');
 await page.getByRole('tab',{name:'本机扫描',exact:true}).click();
 await expect(page.getByRole('region',{name:'本机母模型扫描'})).toBeVisible();
 await assetsTab.click();
 await expect(row).toContainText('公共资格已确认');
 await page.getByRole('button',{name:'上传 .pt 母模型',exact:true}).click();
 const upload=page.getByRole('dialog',{name:'上传母模型'});
 await upload.locator('input[type=file]').setInputFiles({name:'weights.pt',mimeType:'application/octet-stream',buffer:Buffer.alloc(1024,1)});
 await expect(upload).toContainText('weights.pt');
 expect(calls.filter(call=>call.path.endsWith('/upload'))).toHaveLength(0);
 await page.screenshot({path:info.outputPath('mother-upload-confirm-1440x900.png'),animations:'disabled'});
 await upload.getByRole('button',{name:'确认上传'}).click();
 await expect(upload).toContainText('同内容已复用原资产');
 await upload.getByRole('button',{name:'返回资产目录'}).click();
 if(process.env.MC_PC_LAYOUT_ONLY)return;
 await page.setViewportSize({width:390,height:844});
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(391);
});

test('mother model asset deep link filters independent evidence and fits a compact viewport',async({page},info)=>{
 await serveSpa(page);
 const {calls}=mock(page,{assetItems:[asset,pendingAsset]});
 await page.setViewportSize({width:390,height:844});
 await page.goto('/app/#/projects/p/nodes/environments?section=assets');
 await expect(page.getByRole('tab',{name:'母模型资产',selected:true})).toBeVisible();
 const summary=page.locator('.asset-summary');
 await expect(summary).toContainText('已读取资产2');
 await expect(summary).toContainText('安全校验通过2');
 await expect(summary).toContainText('公共资格待核验1');
 const list=page.getByRole('list',{name:'母模型清单'});
 await expect(list.getByRole('listitem')).toHaveCount(2);
 await page.screenshot({path:info.outputPath('mother-assets-390x844.png'),animations:'disabled'});
 await page.locator('.asset-filters summary').click();
 await page.locator('.asset-filter-fields label').filter({hasText:'公共资格'}).locator('.el-select').click();
 await page.getByRole('option',{name:'公共资格待核验',exact:true}).click();
 await expect(list.getByRole('listitem')).toHaveCount(1);
 const open=list.getByRole('button',{name:'工业检测母模型',exact:true});
 await open.click();
 const dialog=page.getByRole('dialog',{name:'母模型详情'});
 await expect(dialog.getByRole('button',{name:'关闭详情'})).toBeInViewport();
 await page.screenshot({path:info.outputPath('mother-detail-390x844.png'),animations:'disabled'});
 await dialog.getByRole('button',{name:'关闭详情'}).click();
 await expect(list.getByRole('listitem')).toHaveCount(1);
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(391);
 await page.getByRole('button',{name:'重置筛选'}).click();
 await expect(list.getByRole('listitem')).toHaveCount(2);
 expect(calls).toEqual([]);
});

test('mother-model install confirmation keeps a single-line SHA value, exposes the full value and keeps its action contract',async({page},info)=>{
 await serveSpa(page);
 const {calls}=mock(page);
 await page.context().grantPermissions(['clipboard-read','clipboard-write']);
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/nodes/environments?section=assets');
 await page.getByRole('button',{name:'已校验母模型甲',exact:true}).click();
 await page.getByRole('dialog',{name:'母模型详情'}).getByRole('button',{name:'安装到节点'}).click();
 const install=page.getByRole('dialog',{name:'安装母模型到节点'});
 await expect(install).toBeVisible();
 const sha=install.locator('.install-sha-value');
 await expect(sha).toHaveText(asset.sha256);
 await expect(sha).toHaveAttribute('title',asset.sha256);
 await expect(install).toContainText('已校验母模型甲');
 await install.locator('.el-select').click();
 await page.getByRole('option',{name:'训练节点A',exact:true}).click();
 const size=await sha.evaluate(element=>{const style=getComputedStyle(element);return {whiteSpace:style.whiteSpace,height:element.getBoundingClientRect().height,lineHeight:parseFloat(style.lineHeight),clientWidth:element.clientWidth,scrollWidth:element.scrollWidth}});
 expect(size.whiteSpace).toBe('nowrap');
 expect(size.height).toBeLessThanOrEqual(size.lineHeight*1.5);
 await sha.evaluate(element=>{element.scrollLeft=element.scrollWidth});
 expect(await sha.evaluate(element=>element.scrollLeft)).toBeGreaterThan(0);
 await install.getByRole('button',{name:'复制 SHA256',exact:true}).click();
 await expect(install.getByText('已复制 SHA256',{exact:true})).toBeVisible();
 expect(await page.evaluate(()=>navigator.clipboard.readText())).toBe(asset.sha256);
 await page.screenshot({path:info.outputPath('mother-install-sha-1440x900.png'),animations:'disabled'});
 await page.setViewportSize({width:390,height:844});
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(391);
 const narrow=await sha.evaluate(element=>{const style=getComputedStyle(element);return {whiteSpace:style.whiteSpace,height:element.getBoundingClientRect().height,lineHeight:parseFloat(style.lineHeight),clientWidth:element.clientWidth,scrollWidth:element.scrollWidth}});
 expect(narrow.whiteSpace).toBe('nowrap');
 expect(narrow.height).toBeLessThanOrEqual(narrow.lineHeight*1.5);
 expect(narrow.scrollWidth).toBeGreaterThan(narrow.clientWidth);
 await expect(install.getByRole('button',{name:'复制 SHA256',exact:true})).toBeVisible();
 await expect(install.locator('.el-select')).toBeVisible();
 await install.getByRole('button',{name:'确认安装',exact:true}).click();
 await expect(install).toContainText('minstall_2');
 expect(calls.find(call=>call.path.endsWith('/install'))).toMatchObject({body:{node_id:'node-a',expected_sha256:asset.sha256}});
 await page.screenshot({path:info.outputPath('mother-install-sha-390x844.png'),animations:'disabled'});
});

test('mother-model safety confirmation names model/source/action/risk and cancels without a verification POST',async({page})=>{
 await serveSpa(page);
 const {calls}=mock(page,{assetItems:[asset,pendingAsset,...additionalAssets]});
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/nodes/environments?section=assets');
 await expect(page.locator('#workspace-page-actions .el-button')).toHaveCount(0);
 await expect(page.getByRole('region',{name:'母模型资产',exact:true}).getByRole('button',{name:'上传 .pt 母模型',exact:true})).toBeVisible();
 const row=page.getByRole('row').filter({hasText:'车间入口与高位巡检联合检测母模型'});
 const verify=row.getByRole('button',{name:'安全校验',exact:true});
 await expect(verify).toBeEnabled();
 await verify.click();
 const confirm=page.getByRole('dialog',{name:'确认母模型安全校验',exact:true});
 await expect(confirm).toBeVisible();
 await expect(confirm).toContainText('模型：车间入口与高位巡检联合检测母模型');
 await expect(confirm).toContainText('来源：用户上传');
 await expect(confirm).toContainText('动作：执行隔离环境内的模型安全校验');
 await expect(confirm).toContainText('受理不等于通过，也不自动取得训练资格');
 await expect(confirm.getByRole('button',{name:'开始安全校验',exact:true})).toBeVisible();
 await confirm.getByRole('button',{name:'取消',exact:true}).click();
 await expect(confirm).toBeHidden();
 expect(calls.some(call=>call.path.endsWith('/verify'))).toBe(false);
 await expect(verify).toBeEnabled();
 await verify.click();
 await expect(confirm).toBeVisible();
 await page.keyboard.press('Escape');
 await expect(confirm).toBeHidden();
 expect(calls.some(call=>call.path.endsWith('/verify'))).toBe(false);
 await expect(verify).toBeEnabled();
 await verify.click();
 await expect(confirm).toBeVisible();
 await confirm.getByRole('button',{name:'开始安全校验',exact:true}).click();
 await expect.poll(()=>calls.filter(call=>call.path.endsWith('/verify')).length).toBe(1);
 await expect(page.getByText(/已受理母模型安全校验|校验受理回执不完整/)).toBeVisible();
});

test('training environment marks retained asset, inventory and installation read snapshots stale after refresh failures',async({page})=>{
 await serveSpa(page);
 mock(page);
 let failAssets=false,failInventory=false,failInstallations=false;
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/v63/base-models/assets'&&failAssets)return route.fulfill({status:503,json:{detail:'母模型资产暂不可用'}});
  if(path==='/api/v63/base-models/node-inventory'&&failInventory)return route.fulfill({status:503,json:{detail:'节点清单暂不可用'}});
  if(path==='/api/v63/base-models/installations'&&failInstallations)return route.fulfill({status:503,json:{detail:'安装任务暂不可用'}});
  return route.fallback();
 });
 await page.goto('/app/#/projects/p/nodes/environments?section=assets');
 const oldAsset=page.getByText('已校验母模型甲',{exact:true}).first();
 await expect(oldAsset).toBeVisible();
 failAssets=true;
 const failedAssets=page.waitForResponse(response=>response.status()===503&&new URL(response.url()).pathname==='/api/v63/base-models/assets');
 await page.getByRole('button',{name:'刷新母模型资产',exact:true}).click();
 await failedAssets;
 const staleAssets=page.locator('.env-stale').filter({hasText:'母模型资产快照'});
 await expect(staleAssets).toContainText('当前显示上次成功读取的母模型资产快照');
 await expect(staleAssets).toContainText('本次刷新失败，资产列表可能不是最新');
 await expect(oldAsset).toBeVisible();
 failAssets=false;
 const recoveredAssets=page.waitForResponse(response=>response.status()===200&&new URL(response.url()).pathname==='/api/v63/base-models/assets');
 await page.getByRole('button',{name:'刷新母模型资产',exact:true}).click();
 await recoveredAssets;
 await expect(staleAssets).toHaveCount(0);
 await expect(oldAsset).toBeVisible();
 await page.getByRole('tab',{name:'节点与安装',exact:true}).click();
 const inventorySection=page.getByRole('region',{name:'节点母模型清单',exact:true});
 await expect(inventorySection).toContainText('训练节点A');
 failInventory=true;
 const failedInventory=page.waitForResponse(response=>response.status()===503&&new URL(response.url()).pathname==='/api/v63/base-models/node-inventory');
 await inventorySection.getByRole('button',{name:'刷新节点清单',exact:true}).click();
 await failedInventory;
 const staleInventory=inventorySection.locator('.env-stale');
 await expect(staleInventory).toContainText('当前显示上次成功读取的节点母模型清单');
 await expect(staleInventory).toContainText('本次刷新失败，清单可能不是最新');
 await expect(inventorySection).toContainText('训练节点A');
 failInventory=false;
 const recoveredInventory=page.waitForResponse(response=>response.status()===200&&new URL(response.url()).pathname==='/api/v63/base-models/node-inventory');
 await inventorySection.getByRole('button',{name:'刷新节点清单',exact:true}).click();
 await recoveredInventory;
 await expect(staleInventory).toHaveCount(0);
 await expect(inventorySection).toContainText('训练节点A');
 const installationSection=page.getByRole('region',{name:'母模型安装任务',exact:true});
 await expect(installationSection).toContainText('minstall_1');
 failInstallations=true;
 const failedInstallations=page.waitForResponse(response=>response.status()===503&&new URL(response.url()).pathname==='/api/v63/base-models/installations');
 await installationSection.getByRole('button',{name:'刷新安装任务',exact:true}).click();
 await failedInstallations;
 const staleInstallations=installationSection.locator('.env-stale');
 await expect(staleInstallations).toContainText('当前显示上次成功读取的安装任务快照');
 await expect(staleInstallations).toContainText('本次刷新失败，任务列表可能不是最新');
 await expect(installationSection).toContainText('minstall_1');
 failInstallations=false;
 const recoveredInstallations=page.waitForResponse(response=>response.status()===200&&new URL(response.url()).pathname==='/api/v63/base-models/installations');
 await installationSection.getByRole('button',{name:'刷新安装任务',exact:true}).click();
 await recoveredInstallations;
 await expect(staleInstallations).toHaveCount(0);
 await expect(installationSection).toContainText('minstall_1');
});
