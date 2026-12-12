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
 // The legacy entry stays as an explicit compatibility link.
 await expect(page.getByRole('link',{name:'旧版导入入口',exact:true})).toBeVisible();
 await page.setViewportSize({width:1440,height:900});
 await page.screenshot({path:'../test-results/vue-catalog/storage-management-1440x900.png',animations:'disabled'});
 const navigation=page.getByRole('navigation',{name:'存储管理分区'});
 await expect(page.locator('.el-tag[title="HEALTHY"]')).toHaveText('连接正常');
 await page.getByRole('button',{name:'更多',exact:true}).click();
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
