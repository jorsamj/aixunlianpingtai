import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

test('storage import wizard scans, maps and confirms through the real API contract',async({page})=>{
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 let confirmed=false,confirmBody:any=null;
 const task=(status:string,extra:Record<string,unknown>={})=>({
  task_id:'task-1',project_id:'p',kind:'MATERIAL_IMPORT',status,stage:status==='AWAITING_CONFIRMATION'?'awaiting_confirmation':'importing',
  progress:status==='SUCCEEDED'?1:0.5,error:null,metrics:{scanned_files:12,importable_images:10,duplicates:2},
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
  ]}});
  if(path==='/api/v12/projects/p/labels')return route.fulfill({json:{items:[{code:'fire'},{code:'person'}]}});
  if(path==='/api/v61/projects/p/storage-imports/scan'&&method==='POST')return route.fulfill({status:202,json:task('AWAITING_CONFIRMATION')});
  if(path==='/api/v61/projects/p/storage-imports/task-1/confirm'&&method==='POST'){
   confirmBody=route.request().postDataJSON();confirmed=true;
   return route.fulfill({status:202,json:{...task('RUNNING'),result:{}}});
  }
  if(path==='/api/v61/projects/p/storage-imports/task-1'&&method==='GET')
   return route.fulfill({json:confirmed?task('SUCCEEDED'):task('AWAITING_CONFIRMATION')});
  return route.fulfill({json:{ok:true,items:[],config:{},metrics:{}}});
 });
 await page.goto('/app/#/projects/p/storage');
 await expect(page.getByRole('button',{name:'从存储导入素材',exact:true})).toBeVisible();
 await expect(page.getByRole('link',{name:'旧版导入入口',exact:true})).toHaveCount(0);
 await page.setViewportSize({width:1440,height:900});
 await page.screenshot({path:'../test-results/vue-catalog/storage-management-1440x900.png',animations:'disabled'});
 const navigation=page.getByRole('navigation',{name:'存储管理分区'});
 await expect(page.locator('.el-tag[title="HEALTHY"]')).toHaveText('连接正常');
 await page.getByRole('row').filter({hasText:'本地素材盘'}).getByRole('button',{name:'更多操作 本地素材盘',exact:true}).click();
 await expect(page.getByText('查看引用',{exact:true})).toBeVisible();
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
 await page.getByRole('button',{name:'开始扫描',exact:true}).click();
 await expect(dialog.getByText('待确认',{exact:true})).toBeVisible();
 await expect(dialog.getByText('核对映射',{exact:true})).toHaveAttribute('title','awaiting_confirmation');
 await expect(dialog).toContainText('已扫描');
 await expect(dialog).toContainText('12');
 await expect(dialog).toContainText('可导入');
 await expect(dialog).toContainText('10');
 await expect(dialog.getByText('外部类别映射',{exact:true})).toBeVisible();
 await expect(dialog).toContainText('fire');
 await page.setViewportSize({width:1440,height:900});
 await page.screenshot({path:'../test-results/vue-catalog/storage-import-1440x900.png',animations:'disabled'});
 const confirmButton=dialog.getByRole('button',{name:'确认建立索引',exact:true});
 await expect(confirmButton).toBeDisabled();
 const qualityBox=dialog.locator('.si-quality .el-checkbox');
 await qualityBox.scrollIntoViewIfNeeded();
 await qualityBox.click();
 await expect(dialog.locator('.si-quality .el-checkbox')).toHaveClass(/is-checked/);
 await expect(confirmButton).toBeEnabled();
 await confirmButton.click();
 await expect(dialog.getByText(/素材索引已建立：5 条/)).toBeVisible();
 expect(confirmBody.accept_quality_report).toBe(true);
 expect(confirmBody.label_mapping).toEqual({'0':'fire'});
});

test('storage rescan separates configuration, differences, mapping and application while destructive policies stay off',async({page},info)=>{
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.addInitScript(()=>localStorage.setItem('mc_storage_rescan_p_local-1','abcdef123456'));
 let confirmWrites=0;
 const task={task_id:'abcdef123456',project_id:'p',status:'AWAITING_CONFIRMATION',accepted:null,execution_mode:'local',import_format:'yolo',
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
