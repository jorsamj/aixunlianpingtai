import {expect,test,type Page} from '@playwright/test';
import {resolve} from 'node:path';

async function assets(page:Page){
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
}

test('CL-R4-CONV-05 delivery mapping toggles ONNX, follows real catalog, keeps drafts explicit and conflicts non-destructive',async({page})=>{
 await assets(page);
 const writes:any[]=[];
 let revision=5,catalogRevision=9;
 let conflictNext=false;
 const baseMappings=()=>({
  onnx:{enabled:true},
  'vendor:cam':{compute_platform_id:'100',chip_mappings:{s4:'101',ghost:'102'},enabled:true,local_vendor_id:'cam'},
  'vendor:oldv':{compute_platform_id:'200',chip_mappings:{},enabled:false,local_vendor_id:'oldv'},
 });
 const configBody=()=>({
  ok:true,
  config:{publish_original_model:true,mapping_revision:revision,mapping_history:[
   {revision:revision-1,saved_at:'2027-01-01T00:00:00',target_mappings:{
    onnx:{enabled:true},
    'vendor:cam':{compute_platform_id:'100',chip_mappings:{x4:'103'},enabled:true,local_vendor_id:'cam'},
    'vendor:oldv':{compute_platform_id:'200',chip_mappings:{},enabled:false,local_vendor_id:'oldv'},
   }},
  ],target_mappings:baseMappings(),version_list_by_product:'/v',weight_list_by_version:'/w',updated_at:'2027-01-02T00:00:00'},
  storage_sources:[],
  compute_platforms:[
   {computePlatformId:'100',computePlatformName:'新畅联厂商父级',parentId:'0',delFlag:'0'},
   {computePlatformId:'101',computePlatformName:'芯片A',parentId:'100',delFlag:'0'},
   {computePlatformId:'102',computePlatformName:'芯片B',parentId:'100',delFlag:'0'},
   {computePlatformId:'103',computePlatformName:'芯片C',parentId:'100',delFlag:'0'},
   {computePlatformId:'200',computePlatformName:'旧厂商父级',parentId:'0',delFlag:'0'},
   {computePlatformId:'201',computePlatformName:'旧芯片',parentId:'200',delFlag:'0'},
  ],
  chip_dictionary:{},
  local_catalog:{revision:catalogRevision,vendors:[
   {id:'cam',name:'寒武纪',template_id:'cambricon',enabled:true},
   {id:'newv',name:'新登记厂商',template_id:'cambricon',enabled:true},
   {id:'oldv',name:'停用厂商',template_id:'rknn',enabled:false},
  ],chips:[
   {id:'s4',vendor_id:'cam',name:'MLU370-S4',sdk_code:'mlu370-s4',enabled:true},
   {id:'x4',vendor_id:'cam',name:'MLU370-X4',sdk_code:'mlu370-x4',enabled:true},
   {id:'oldchip',vendor_id:'cam',name:'停用芯片',sdk_code:'old',enabled:false},
   {id:'newchip',vendor_id:'newv',name:'新厂商芯片',sdk_code:'new',enabled:true},
  ]},
  mapping_diagnostics:{
   vendors:{cam:{status:'BOUND',reason:'已绑定'},newv:{status:'UNBOUND',reason:'尚未绑定远端厂商'},oldv:{status:'DISABLED',reason:'已停用发布'}},
   legacy_proposals:[{legacy_target:'cambricon',local_vendor_id:'cam',status:'READY',reason:'旧绑定可核对',
    mapping:{compute_platform_id:'100',chip_code:'',chip_mappings:{s4:'101'},enabled:true,local_vendor_id:'cam'}}],
  },
 });
 await page.route('**/api/**',async route=>{
  const request=route.request(),path=new URL(request.url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'operator'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v63/external-algorithm-platform/config')return route.fulfill({json:{ok:true,config:{schema_version:'1',mode:'local',provider:'changlian',base_url:'',credentials:{configured:false},endpoints:{},cache:{}}}});
  if(path==='/api/v64/external-publish/config'&&request.method()==='GET')return route.fulfill({json:configBody()});
  if(path==='/api/v64/external-publish/config'&&request.method()==='PUT'){
   const body=request.postDataJSON();writes.push(body);
   if(conflictNext){conflictNext=false;revision++;return route.fulfill({status:409,json:{detail:{code:'EXTERNAL_MAPPING_REVISION_CONFLICT',message:'厂商映射已被其他操作更新'}}})}
   if(body.expected_revision!==revision)return route.fulfill({status:409,json:{detail:{code:'EXTERNAL_MAPPING_REVISION_CONFLICT',message:'厂商映射已被其他操作更新'}}});
   const updated=baseMappings() as Record<string,any>;
   for(const [key,value] of Object.entries(body.target_mappings as Record<string,any>))updated[key]={...updated[key],...value};
   revision++;
   // Keep the test server simple by returning updated config via closure variable.
   (configBody as any).__updated=updated;
   return route.fulfill({json:{ok:true,config:{...configBody().config,mapping_revision:revision,target_mappings:updated}}});
  }
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 // Patch GET to reflect accepted writes.
 let currentMappings=baseMappings() as Record<string,any>;
 await page.unroute('**/api/**');
 await page.route('**/api/**',async route=>{
  const request=route.request(),path=new URL(request.url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'operator'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v63/external-algorithm-platform/config')return route.fulfill({json:{ok:true,config:{schema_version:'1',mode:'local',provider:'changlian',base_url:'',credentials:{configured:false},endpoints:{},cache:{}}}});
  if(path==='/api/v64/external-publish/config'&&request.method()==='GET'){
   const body=configBody();body.config={...body.config,mapping_revision:revision,target_mappings:JSON.parse(JSON.stringify(currentMappings))};
   body.local_catalog={...body.local_catalog,revision:catalogRevision};
   return route.fulfill({json:body});
  }
  if(path==='/api/v64/external-publish/config'&&request.method()==='PUT'){
   const body=request.postDataJSON();writes.push(body);
   if(conflictNext){conflictNext=false;revision++;return route.fulfill({status:409,json:{detail:{code:'EXTERNAL_MAPPING_REVISION_CONFLICT',message:'厂商映射已被其他操作更新'}}})}
   if(body.expected_revision!==revision)return route.fulfill({status:409,json:{detail:{code:'EXTERNAL_MAPPING_REVISION_CONFLICT',message:'厂商映射已被其他操作更新'}}});
   for(const [key,value] of Object.entries(body.target_mappings as Record<string,any>))currentMappings[key]={...currentMappings[key],...value};
   revision++;
   return route.fulfill({json:{ok:true,config:{...configBody().config,mapping_revision:revision,target_mappings:JSON.parse(JSON.stringify(currentMappings))}}});
  }
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/platform-integration?section=publish');
 const region=page.getByRole('region',{name:'交付映射配置（只读）'});
 await expect(region).toBeVisible();
 const row=(text:string)=>region.getByRole('row').filter({hasText:text});
 // Newly registered but unmapped vendor is visible as pending configuration.
 const newVendor=row('新登记厂商');
 await expect(newVendor).toContainText('待配置');
 await expect(newVendor.getByRole('button',{name:'停用映射',exact:true})).toBeDisabled();
 // Disabled vendor keeps historical binding but cannot be edited or toggled.
 const oldVendor=row('停用厂商');
 await expect(oldVendor).toContainText('本地厂商已停用');
 await expect(oldVendor.getByRole('button',{name:'编辑目标',exact:true})).toBeDisabled();
 // Legacy fixed ONNX mapping keeps its legal enable/disable toggle and revision.
 const onnxRow=row('通用 ONNX');
 const toggle=onnxRow.getByRole('button',{name:'停用映射',exact:true});
 await expect(toggle).toBeEnabled();
 await toggle.click();
 await expect.poll(()=>writes.length).toBe(1);
 expect(writes[0]).toMatchObject({expected_revision:5,target_mappings:{onnx:{enabled:false}}});
 await expect(onnxRow.getByRole('button',{name:'启用映射',exact:true})).toBeVisible();
 await expect(region.getByRole('row').filter({hasText:'新登记厂商'})).toContainText('待配置');
 // Vendor edit: stable-ID chips, disabled chip read-only, historical unknown binding visible.
 const adopt=region.getByRole('button',{name:'采用旧绑定',exact:true});
 const cam=adopt.locator('xpath=ancestor::tr');
 await cam.getByRole('button',{name:'编辑目标',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'编辑交付映射'});
 await expect(dialog).toBeVisible();
 await expect(dialog).toContainText('MLU370-S4');
 await expect(dialog).toContainText('MLU370-X4');
 await expect(dialog).toContainText('已停用（历史绑定只读）');
 await expect(dialog).toContainText('历史芯片 ID ghost（本地记录缺失）');
 // Adopting legacy proposal only creates a draft, no write.
 await dialog.getByRole('button',{name:'取消',exact:true}).click();
 await adopt.click();
 await expect(dialog).toBeVisible();
 await expect(dialog).toContainText('已放入旧绑定草稿，尚未保存');
 expect(writes).toHaveLength(1);
 // Restore previous single mapping only creates a draft; a newer revision blocks silent overwrite.
 await dialog.getByRole('button',{name:'恢复上一版当前映射为草稿',exact:true}).click();
 await expect(dialog).toContainText(/已恢复上一版（revision \d+）当前映射为草稿/);
 expect(writes).toHaveLength(1);
 revision+=1; // another operator updates while dialog is open
 await dialog.getByRole('button',{name:'恢复上一版当前映射为草稿',exact:true}).click();
 await expect(dialog).toContainText('交付映射已被其他操作更新');
 await dialog.getByRole('button',{name:'重新加载最新配置',exact:true}).click();
 await expect(dialog).toContainText(/已重新加载(最新配置版本|当前字典与配置)/);
 // Save failure keeps edit content and does not overwrite the server config.
 conflictNext=true;
 await dialog.getByRole('button',{name:'保存映射',exact:true}).click();
 await expect(dialog).toContainText('映射保存失败');
 await expect(dialog).toBeVisible();
 await expect(dialog).toContainText('MLU370-S4');
 const beforeRevision=revision;
 await dialog.getByRole('button',{name:'取消',exact:true}).click();
 await expect(row('通用 ONNX').getByRole('button',{name:'启用映射',exact:true})).toBeVisible();
 expect(revision).toBe(beforeRevision);
});
