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
const inventory={node_id:'node-a',display_name:'训练节点A',online:true,install_available:true,items:[]};
const installation={task_id:'minstall_1',asset_id:asset.asset_id,node_id:'node-a',status:'QUEUED',stage:'排队中',
 progress:0,created_at:'2026-12-06T00:00:00Z',installed:false};

function mock(page:Page,{installable=true,installations=[installation] as any[],assetItems=[asset]}={}){
 const calls:{path:string;body:any;search:string}[]=[];
 let backfilled=false;
 return {calls,mock:page.route('**/api/**',async route=>{
  const request=route.request(),{pathname:path,search}=new URL(request.url());
  if(request.method()!=='GET')calls.push({path,body:request.postDataJSON?.(),search});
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
  if(path.endsWith('/install'))return route.fulfill({status:202,json:{ok:true,deduplicated:false,task_id:'minstall_2',status:'QUEUED'}});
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
 expect(calls.find(call=>call.path.endsWith('/install'))?.body).toEqual({node_id:'node-a'});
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
 await page.getByRole('button',{name:'读取训练环境',exact:true}).click();
 await expect(page.getByText('/srv/weights')).toBeVisible();
 await expect(page.getByText('/srv/datasets')).toBeVisible();
 await expect(page.getByText('/srv/train')).toBeVisible();
 await expect(page.getByText('/opt/conda/envs/train')).toBeVisible();
 await expect(page.getByText('8.4.127')).toBeVisible();
 await expect(page.getByText('最近探测')).toBeVisible();
 await page.setViewportSize({width:1440,height:900});
 await page.screenshot({path:'../test-results/vue-catalog/training-environment-probe-1440x900.png',fullPage:true,animations:'disabled'});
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
 const {calls}=mock(page,{assetItems:[asset,pendingAsset]});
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
 await page.screenshot({path:info.outputPath('mother-assets-1440x900.png'),animations:'disabled'});
 await row.getByRole('button',{name:'工业检测母模型',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'母模型详情'});
 await expect(dialog).toBeVisible();
 await expect(dialog.getByText('历史权重摘要不足')).toBeVisible();
 await expect(dialog.getByText(/首次训练/)).toBeVisible();
 await expect(dialog.getByText(pendingAsset.sha256,{exact:true})).toBeVisible();
 const classSearch=dialog.getByRole('textbox',{name:'搜索原始类别'});
 await classSearch.fill('1');
 const classes=dialog.getByRole('region',{name:'原始类别'});
 await expect(classes.getByRole('status')).toHaveText('匹配 1 / 3 个已读取类别');
 await expect(classes.getByRole('row',{name:'1 Fire'})).toBeVisible();
 await expect(classes.getByRole('row',{name:/Smoke/})).toHaveCount(0);
 await classSearch.clear();
 await page.screenshot({path:info.outputPath('mother-eligibility-pending-1440x900.png'),animations:'disabled'});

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
