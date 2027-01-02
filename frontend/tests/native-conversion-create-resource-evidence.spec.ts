import {expect,test,type Page} from '@playwright/test';
import {resolve} from 'node:path';

async function assets(page:Page){
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
}

test('conversion create disables resources with stale/conflicting/chip/precision evidence and revokes invalid selection',async({page},info)=>{
 await assets(page);
 const sourceId='version::a::v',root='/api/v39/projects/p/deploy';
 const algorithm={id:'a',name:'设备巡检',algorithm_type:'yolo_ultralytics',source_type:'local',trainable:true,version_count:1,current_version_id:'v',current_version:{id:'v',version_name:'版本 V1'},editable:true};
 const version={id:'v',algorithm_id:'a',version_name:'版本 V1',training_status:'SUCCEEDED',framework:'ultralytics',has_model:true};
 const base={kind:'rockchip',mode:'local',version:'v1',targets:['rockchip'],supported_chips:['rk'],supported_precisions:['fp16','int8'],status:'ready'};
 const resource=(id:string,name:string,extra:Record<string,unknown>)=>(
  {id,name,...base,...extra,detection:extra.detection===undefined?{state:'available'}:extra.detection});
 const resources=[
  resource('normal','正常证据',{}),
  resource('expired','过期证据',{detection:{state:'expired',reason:'review_due'}}),
  resource('checking','检测中资源',{detection:{state:'checking'}}),
  resource('failed','失败证据',{detection:{state:'failed',error:'探测请求超时'}}),
  resource('no-target','未声明目标',{targets:[]}),
  resource('wrong-chip','芯片不匹配',{supported_chips:['other-chip']}),
  resource('no-chip','未声明芯片',{supported_chips:[]}),
  resource('fp16-only','仅FP16',{supported_precisions:['fp16']}),
  resource('multi-global','多芯片全局精度',{supported_chips:['rk','other-chip']}),
  resource('multi-explicit','多芯片显式精度',{supported_chips:['rk','other-chip'],
   chip_capabilities:{rk:{precisions:['fp16']},'other-chip':{precisions:['int8']}}}),
  resource('sdk-matrix','SDK 编码矩阵',{supported_chips:['rk3588','rk3576'],
   chip_capabilities:{rk3588:{precisions:['fp16']},rk3576:{precisions:['int8']}}}),
  resource('sdk-conflict','SDK 证据冲突',{supported_chips:['rk3588'],chip_capabilities:{rk3588:{precisions:[]}}}),
  {id:'agent-pool',name:'Agent候选池',kind:'rockchip',mode:'agent',version:'v1',targets:['rockchip'],
   supported_chips:['rk3588','rk3576'],supported_precisions:['fp16','int8'],status:'ready',detection:{state:'available'},
   agent_nodes:[{node_id:'node-a',display_name:'仅RK3588节点',supported_chips:['rk3588'],supported_precisions:['fp16']},
    {node_id:'node-b',display_name:'仅RK3576节点',supported_chips:['rk3576'],supported_precisions:['int8']}]},
  {id:'agent-matrix',name:'Agent逐芯片矩阵',kind:'rockchip',mode:'agent',version:'v1',targets:['rockchip'],
   supported_chips:['rk3588','rk3576'],supported_precisions:['fp16','int8'],status:'ready',detection:{state:'available'},
   agent_nodes:[{node_id:'node-matrix',display_name:'矩阵节点',supported_chips:['rk3588','rk3576'],
    supported_precisions:['fp16','int8'],
    chip_capabilities:{rk3588:{precisions:['fp16']},rk3576:{precisions:['int8']}}}]},
  {id:'agent-conflict',name:'节点与汇总冲突',kind:'rockchip',mode:'agent',version:'v1',targets:['rockchip'],
   supported_chips:['rk3588'],supported_precisions:['fp16'],status:'ready',detection:{state:'available'},
   agent_nodes:[{node_id:'node-b',display_name:'不支持RK3588节点',supported_chips:['rk3576'],supported_precisions:['fp16']}]},
  {id:'legacy',name:'旧版无证据',kind:'rockchip',version:'v0',status:'ready'},
  {id:'ascend-detected',name:'昇腾仅SoC证据',kind:'ascend',mode:'local',version:'7.0',targets:['ascend'],
   supported_chips:[],supported_precisions:[],detected_soc_versions:['Ascend310P3'],status:'ready',detection:{state:'available'}},
  {id:'ascend-fp16',name:'昇腾显式仅FP16',kind:'ascend',mode:'local',version:'7.0',targets:['ascend'],
   supported_chips:[],supported_precisions:['fp16'],detected_soc_versions:['Ascend310P3'],status:'ready',detection:{state:'available'}},
  {id:'mlu-sdk',name:'本机 MagicMind',kind:'cambricon',mode:'local',version:'1.14.2',targets:['cambricon'],
   supported_chips:['mlu370-s4'],supported_precisions:['fp16'],status:'ready',detection:{state:'available'}},
 ];
 const resolved:Record<string,unknown>[]=[];
 const creates:Record<string,unknown>[]=[];
 const offlineJob={id:'isolated-magicmind',project_id:'p',source_id:sourceId,target:'cambricon',
  source_name:'best.pt',progress:100,status:'blocked_by_hardware',stage:'等待目标硬件验证',
  outputs:[{name:'mlu370-s4-fp16.magicmind',rel:'artifacts/mlu370-s4-fp16.magicmind'}],
  execution_evidence:{magicmind:{deserialized:true,hardware_verified:false}}};
 await page.route('**/api/**',route=>{
  const request=route.request(),url=new URL(request.url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'changlian',user:{username:'operator'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v12/projects/p/algorithms')return route.fulfill({json:{ok:true,project_id:'p',items:[algorithm],total:1,page:1,page_size:10}});
  if(path==='/api/v12/projects/p/algorithms/a')return route.fulfill({json:{ok:true,project_id:'p',algorithm,items:[version],total:1,page:1,page_size:20,versions_deferred:false}});
  if(path==='/api/v39/deploy/catalog')return route.fulfill({json:{
   templates:[{id:'tpl',name:'RKNN',adapter:'rockchip',implemented:true,advanced_fields:[]},
    {id:'tpl-ascend',name:'华为 Atlas ATC',adapter:'ascend',implemented:true,advanced_fields:[]},
    {id:'cambricon',name:'寒武纪 MagicMind',adapter:'cambricon',implemented:true,advanced_fields:[]}],
   vendors:[{id:'rv',name:'瑞芯微',template_id:'tpl',enabled:true},
    {id:'atlas',name:'华为 Atlas ATC',template_id:'tpl-ascend',enabled:true},
    {id:'cam',name:'寒武纪',template_id:'cambricon',enabled:true}],
   chips:[{id:'rk',name:'RK3588',vendor_id:'rv',sdk_code:'rk3588',enabled:true},
    {id:'local-310',name:'Ascend310P3',vendor_id:'atlas',sdk_code:'Ascend310P3',enabled:true},
    {id:'s4',name:'MLU370-S4',vendor_id:'cam',sdk_code:'mlu370-s4',enabled:true}],
   chip_capabilities:{rk:{status_label:'兼容',allowed_precisions:['fp16','int8'],resources:[
    {resource_id:'sdk-matrix',ready:true,allowed_precisions:['fp16']},
    {resource_id:'sdk-conflict',ready:false,allowed_precisions:[],errors:['所选芯片未确认合法精度']},
   ]},
    'local-310':{status_label:'兼容',allowed_precisions:['fp16','fp32']},
    s4:{status_label:'可转换',allowed_precisions:['fp16'],resources:[{resource_id:'mlu-sdk',ready:true,allowed_precisions:['fp16']}]}},
  }});
  if(path==='/api/v39/deploy/resources'){
   expect(url.searchParams.get('detect_missing')).toBe('false');
   return route.fulfill({json:{ok:true,items:resources}});
  }
  if(path===root+'/source-models'){
   expect(url.searchParams.get('source_id')).toBe(sourceId);
   expect(url.searchParams.has('limit')).toBe(false);
   return route.fulfill({json:{ok:true,items:[
    {id:sourceId,kind:'algorithm_version',label:'巡检检测模型',algorithm_name:'设备巡检',version_name:'版本 V1',framework:'Ultralytics'},
   ]}});
  }
  if(path===root+'/resolve'){
   const body=request.postDataJSON();resolved.push(body);
   if(body.target==='cambricon'){
    const size=Number(body.params?.input_size||640);
    return route.fulfill({json:{ready:true,status:'convertible',allowed_precisions:['fp16'],
     params:{precision:'fp16',input_size:size,input_width:size,input_height:size,chip:'mlu370',sdk_chip_code:'mlu370',mlu_arch:'mtp_372'}}});
   }
   return route.fulfill({json:{ready:true,status:'convertible',allowed_precisions:['fp16','int8'],params:{}}});
  }
  if(path===root+'/job-requests'&&request.method()==='POST'){
   const body=request.postDataJSON();
   return route.fulfill({json:{ok:true,state:'registered',project_id:'p',request_id:body.request_id,request_identity:'a'.repeat(64)}});
  }
  if(path===root+'/jobs'&&request.method()==='POST'){
   const body=request.postDataJSON();creates.push(body);
   return route.fulfill({json:{ok:true,job:{...offlineJob,request_id:body.request_id}}});
  }
  if(path===root+'/jobs/'+offlineJob.id)return route.fulfill({json:offlineJob});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/algorithms');
 await page.getByRole('link',{name:'设备巡检',exact:true}).click();
 await page.getByRole('row',{name:/版本 V1/}).getByRole('button',{name:'转换',exact:true}).click();
 const records=page.getByRole('dialog',{name:'转换记录',exact:true});
 await records.getByRole('button',{name:'新建转换',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'创建模型转换'});
 await expect(dialog).toBeVisible();
 const trigger=(name:string)=>dialog.locator('.el-select__wrapper').filter({has:page.getByRole('combobox',{name,exact:true})});
 const options=(name:string)=>page.getByRole('listbox',{name,exact:true});
 const choose=async(name:string,option:string|RegExp)=>{
  await trigger(name).click();await options(name).getByRole('option',{name:option}).click();
  await expect(dialog.getByRole('combobox',{name,exact:true})).toHaveAttribute('aria-expanded','false');
 };
 await choose('目标格式',/RKNN/);
 await trigger('转换资源').click();
 for(const name of ['过期证据','检测中资源','失败证据','未声明目标'])await expect(options('转换资源').getByRole('option',{name:new RegExp(name)})).toBeDisabled();
 await expect(options('转换资源').getByRole('option',{name:/正常证据/})).toBeEnabled();
 await expect(options('转换资源').getByRole('option',{name:/旧版无证据/})).toBeEnabled();
 await expect(options('转换资源').getByRole('option',{name:/过期证据.*检测证据已过期/})).toBeVisible();
 await page.getByRole('combobox',{name:'转换资源',exact:true}).press('Escape');
 await choose('目标厂商','瑞芯微');
 await choose('目标芯片','RK3588');
 await trigger('转换资源').click();
 await expect(options('转换资源').getByRole('option',{name:/芯片不匹配.*未声明支持目标芯片/})).toBeDisabled();
 await expect(options('转换资源').getByRole('option',{name:/未声明芯片.*工具链未声明目标芯片/})).toBeDisabled();
 await expect(options('转换资源').getByRole('option',{name:/多芯片全局精度.*多芯片资源仅上报工具级精度/})).toBeDisabled();
 await expect(options('转换资源').getByRole('option',{name:/多芯片显式精度/})).toBeEnabled();
 await expect(options('转换资源').getByRole('option',{name:/SDK 编码矩阵/})).toBeEnabled();
 await expect(options('转换资源').getByRole('option',{name:/SDK 证据冲突.*所选芯片未确认合法精度/})).toBeDisabled();
 await expect(options('转换资源').getByRole('option',{name:/Agent候选池.*候选节点：仅RK3588节点（由平台调度，不锁定单机）/})).toBeEnabled();
 await expect(options('转换资源').getByRole('option',{name:/Agent逐芯片矩阵/})).toBeEnabled();
 await expect(options('转换资源').getByRole('option',{name:/Agent候选池/})).not.toContainText('仅RK3576节点');
 await expect(options('转换资源').getByRole('option',{name:/节点与汇总冲突.*没有已授权在线节点声明支持目标芯片/})).toBeDisabled();
 await expect(options('转换资源').getByRole('option',{name:/仅FP16/})).toBeEnabled();
 await expect(options('转换资源').getByRole('option',{name:/正常证据/})).toBeEnabled();
 await options('转换资源').getByRole('option',{name:/仅FP16/}).click();
 await expect.poll(()=>resolved.at(-1)).toMatchObject({source_id:sourceId,target:'rockchip',resource_id:'fp16-only',params:{local_vendor_id:'rv',local_chip_id:'rk'}});
 await choose('转换精度','INT8');
 await expect(dialog.getByRole('combobox',{name:'转换资源',exact:true})).toHaveValue('');
 await expect(dialog.getByText('配置通过',{exact:true})).toHaveCount(0);
 await trigger('转换资源').click();
 await expect(options('转换资源').getByRole('option',{name:/仅FP16.*工具链未声明支持目标精度/})).toBeDisabled();
 await expect(options('转换资源').getByRole('option',{name:/Agent候选池.*没有已授权在线节点同时声明支持目标芯片与精度/})).toBeDisabled();
 await expect(options('转换资源').getByRole('option',{name:/Agent逐芯片矩阵.*没有已授权在线节点同时声明支持目标芯片与精度/})).toBeDisabled();
 await expect(options('转换资源').getByRole('option',{name:/多芯片显式精度.*工具链未声明支持目标精度/})).toBeDisabled();
 await expect(options('转换资源').getByRole('option',{name:/SDK 编码矩阵.*工具链未声明支持目标精度/})).toBeDisabled();
 await expect(options('转换资源').getByRole('option',{name:/正常证据/})).toBeEnabled();
 await page.keyboard.press('Escape');
 await choose('目标格式',/华为 Atlas ATC/);
 await choose('目标厂商',/华为 Atlas ATC/);
 await choose('目标芯片','Ascend310P3');
 await trigger('转换资源').click();
 await expect(options('转换资源').getByRole('option',{name:/昇腾仅SoC证据/})).toBeEnabled();
 await page.keyboard.press('Escape');
 await choose('转换精度','FP32');
 await trigger('转换资源').click();
 await expect(options('转换资源').getByRole('option',{name:/昇腾仅SoC证据/})).toBeEnabled();
 await expect(options('转换资源').getByRole('option',{name:/昇腾显式仅FP16.*工具链未声明支持目标精度/})).toBeDisabled();
 await page.keyboard.press('Escape');
 await choose('目标格式','寒武纪 MagicMind');
 await expect.poll(()=>resolved.at(-1)).toMatchObject({source_id:sourceId,target:'cambricon',resource_id:'mlu-sdk',
  params:{local_vendor_id:'cam',local_chip_id:'s4'}});
 await trigger('目标芯片').click();
 await expect(options('目标芯片').getByRole('option')).toHaveCount(1);
 await expect(options('目标芯片').getByRole('option')).toContainText('MLU370');
 await page.keyboard.press('Escape');
 await expect(dialog.getByRole('combobox',{name:'转换精度'})).toBeDisabled();
 await expect(dialog.getByText('FP16 编译 · FP16 输入与输出 · 生成 .magicmind')).toBeVisible();
 await expect(dialog.getByRole('textbox',{name:'输入尺寸'})).toHaveCount(0);
 await trigger('输入尺寸').click();
 await expect(options('输入尺寸').getByRole('option')).toHaveCount(2);
 await expect(options('输入尺寸').getByRole('option').nth(0)).toContainText('640');
 await expect(options('输入尺寸').getByRole('option').nth(1)).toContainText('800');
 await options('输入尺寸').getByRole('option',{name:/800/}).click();
 await expect.poll(()=>resolved.at(-1)).toMatchObject({target:'cambricon',params:{local_chip_id:'s4',input_size:800}});
 await expect(dialog.getByRole('combobox',{name:'转换精度'})).toBeDisabled();
 await page.setViewportSize({width:390,height:844});
 await expect(dialog.getByText('MLU370 离线编译')).toBeInViewport();
 expect(creates).toHaveLength(0);
 await page.screenshot({path:info.outputPath('magicmind-create-390x844.png'),animations:'disabled'});
 await dialog.getByText('我已核对源模型、转换资源和解析参数。',{exact:true}).click();
 await expect(dialog.getByRole('checkbox',{name:/我已核对/})).toBeChecked();
 await dialog.getByRole('button',{name:'创建转换任务',exact:true}).click();
 await expect(page.getByText('MagicMind 模型已编译并完成独立加载')).toBeVisible();
 await expect(page.getByRole('heading',{name:'离线编译进度'})).toBeVisible();
 const hardwareStatus=page.locator('.detail-title .el-tag');
 await expect(hardwareStatus).toHaveText('硬件待验证');
 await expect(hardwareStatus).toHaveClass(/el-tag--warning/);
 await expect(page.getByRole('link',{name:'下载离线产物'})).toHaveAttribute('href',root+'/jobs/'+offlineJob.id+'/package');
 expect(creates).toHaveLength(1);
 expect(creates[0]).toMatchObject({target:'cambricon',resource_id:'mlu-sdk',params:{local_chip_id:'s4',input_size:800}});
 expect(creates[0]).not.toHaveProperty('params.precision');
 await page.screenshot({path:info.outputPath('magicmind-result-390x844.png'),animations:'disabled'});
});
