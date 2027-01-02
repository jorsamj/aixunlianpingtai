import {expect,test,type Page} from '@playwright/test';
import {resolve} from 'node:path';

async function assets(page:Page){
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
}

test('CL-R4-CONV registration failure never creates, identity verification and formal close unlock editing',async({page})=>{
 await assets(page);
 const root='/api/v39/projects/p/deploy',sourceId='version::a::v1';
 const creates:any[]=[],registers:any[]=[],closes:any[]=[];
 let registerOk=false;
 await page.route('**/api/**',route=>{
  const request=route.request(),url=new URL(request.url()),path=url.pathname,method=request.method();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'operator'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v39/deploy/catalog')return route.fulfill({json:{templates:[],vendors:[],chips:[],chip_capabilities:{}}});
  if(path==='/api/v39/deploy/resources')return route.fulfill({json:{ok:true,items:[{id:'onnx',name:'ONNX CPU 导出',kind:'onnx',status:'ready'}]}});
  if(path===root+'/source-models')return route.fulfill({json:{ok:true,items:[{id:sourceId,kind:'algorithm_version',label:'A 源模型',algorithm_name:'算法A',version_id:'v1',version_name:'版本 V1',framework:'Ultralytics'}]}});
  if(path===root+'/resolve')return route.fulfill({json:{ready:true,status:'convertible',allowed_precisions:['fp16','fp32'],params:{precision:'fp16',input_width:640,input_height:640,chip:'rk3588',local_vendor_id:'rv',local_chip_id:'rk'}}});
  if(path===root+'/job-requests'&&method==='POST'){
   const body=request.postDataJSON();registers.push(body);
   if(!registerOk)return route.fulfill({status:503,json:{detail:{code:'UNAVAILABLE',message:'登记服务暂时不可用'}}});
   return route.fulfill({json:{ok:true,state:'registered',project_id:'p',request_id:body.request_id,request_identity:'a'.repeat(64)}});
  }
  if(path===root+'/jobs'&&method==='POST'){
   creates.push(request.postDataJSON());
   return route.fulfill({status:422,json:{detail:{code:'MODEL_UNQUALIFIED',message:'模型资格已变化'}}});
  }
  if(path.startsWith(root+'/jobs/by-request/')&&path.endsWith('/close')&&method==='POST'){
   const body=request.postDataJSON();closes.push(body);
   return route.fulfill({json:{ok:true,state:'closed',closed:true,idempotent:false}});
  }
  if(path.startsWith(root+'/jobs/by-request/'))return route.fulfill({json:{ok:true,found:false,pending:false}});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/conversions/new?algorithm=a&version=v1');
 const resource=page.getByRole('combobox',{name:'转换资源',exact:true});
 await resource.click();await page.getByRole('option',{name:/ONNX CPU 导出/}).click();
 await expect(page.getByText('配置通过',{exact:true})).toBeVisible();
 await page.locator('label.el-checkbox').filter({hasText:'我已核对源模型'}).click();
 await page.getByRole('button',{name:'创建转换任务',exact:true}).click();
 await expect(page.getByText(/转换申请登记未确认/)).toBeVisible();
 expect(creates).toHaveLength(0);
 expect(registers).toHaveLength(1);
 expect(closes).toHaveLength(0);
 const stored=await page.evaluate(()=>JSON.parse(sessionStorage.getItem('native-conversion-pending:'+JSON.stringify([JSON.stringify(['local','operator']),'p']))||'null'));
 expect(stored?.phase).toBe('registering');
 expect(stored?.requestId).toBe(registers[0].request_id);
 // Registration state is verified before any create POST is allowed.
 registerOk=true;
 await page.getByRole('button',{name:'核验申请身份',exact:true}).click();
 await expect(page.getByText(/转换申请身份已登记/)).toBeVisible();
 expect(creates).toHaveLength(0);
 await page.getByRole('button',{name:'按原请求安全重试',exact:true}).click();
 await expect.poll(()=>creates.length).toBe(1);
 expect(creates[0].request_id).toBe(registers[0].request_id);
 // The create rejection is released through the formal close contract, keeping parameters editable.
 await page.getByRole('button',{name:'解除原申请',exact:true}).click();
 await expect(page.getByText(/原申请已解除/)).toBeVisible();
 await expect.poll(()=>closes.length).toBe(1);
 expect(closes[0]).toEqual(registers[0]);
 const after=await page.evaluate(()=>sessionStorage.getItem('native-conversion-pending:'+JSON.stringify([JSON.stringify(['local','operator']),'p'])));
 expect(after).toBeNull();
});

test('CL-R4-CONV params full count long redacted values and seven blocked sources in real Chrome',async({page})=>{
 await assets(page);
 const root='/api/v39/projects/p/deploy',algorithmId='a',wanted='version::a::v7';
 const params:Record<string,unknown>={};
 for(let index=0;index<82;index+=1)params[`param_${String(index).padStart(3,'0')}`]=index===0?0:index===1?false:index===2?null:index;
 params.long_object={nested:{description:'x'.repeat(450)},token:'super-secret-token',signed:'https://example.invalid/file?X-Amz-Signature=raw-signature&Expires=1'};
 const blocked=Array.from({length:7},(_,index)=>({
  id:`version::a::v${index+1}`,kind:'algorithm_version',algorithm_id:algorithmId,algorithm_name:'算法A',
  version_id:`v${index+1}`,version_name:`版本 V${index+1}`,
  blocked_code:`BLOCK_${index+1}`,blocked_message:`原因 ${index+1}`,blocked_action:`处理 ${index+1}`,
 }));
 await page.route('**/api/**',route=>{
  const request=route.request(),url=new URL(request.url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'operator'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v39/deploy/catalog')return route.fulfill({json:{templates:[],vendors:[],chips:[],chip_capabilities:{}}});
  if(path==='/api/v39/deploy/resources')return route.fulfill({json:{ok:true,items:[{id:'onnx',name:'ONNX CPU 导出',kind:'onnx',status:'ready'}]}});
  if(path===root+'/source-models'){
   if(url.searchParams.get('source_id')===wanted)return route.fulfill({json:{ok:true,items:[],blocked:[blocked[6]]}});
   return route.fulfill({json:{ok:true,items:[{id:'version::a::v8',kind:'algorithm_version',label:'可用源模型',algorithm_id:algorithmId,algorithm_name:'算法A',version_id:'v8',version_name:'版本 V8',framework:'Ultralytics'}],blocked,next_offset:null}});
  }
  if(path===root+'/resolve')return route.fulfill({json:{ready:true,status:'convertible',allowed_precisions:['fp16','fp32'],params}});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/conversions/new?algorithm=a&version=v7');
 await expect(page.getByRole('button',{name:'选择其他源模型',exact:true})).toBeVisible();
 await page.getByRole('button',{name:'选择其他源模型',exact:true}).click();
 await expect(page.getByText('部分版本暂不可转换')).toBeVisible();
 await expect(page.locator('[data-blocked-source]')).toHaveCount(5);
 await expect(page.locator('[data-blocked-source][data-requested="true"]')).toContainText('原因 7');
 await page.getByRole('button',{name:'展开其余 2 项',exact:true}).click();
 await expect(page.locator('[data-blocked-source]')).toHaveCount(7);
 await page.getByRole('button',{name:'收起',exact:true}).click();
 await expect(page.locator('[data-blocked-source]')).toHaveCount(5);
 await page.getByRole('combobox',{name:'源模型',exact:true}).click();
 await page.getByRole('option',{name:/可用源模型/}).click();
 const resource=page.getByRole('combobox',{name:'转换资源',exact:true});
 await resource.click();await page.getByRole('option',{name:/ONNX CPU 导出/}).click();
 await expect(page.getByText('配置通过',{exact:true})).toBeVisible();
 await page.getByText('实际参数与技术详情',{exact:true}).click();
 await expect(page.getByText('已显示 80 项，共 83 项')).toBeVisible();
 await page.getByRole('button',{name:'展开其余 3 项',exact:true}).click();
 await expect(page.getByText('已显示 83 项，共 83 项')).toBeVisible();
 const zero=page.locator('[data-parameter="param_000"]');
 await expect(zero).toContainText('0');
 const falseRow=page.locator('[data-parameter="param_001"]');
 await expect(falseRow).toContainText('false');
 const nullRow=page.locator('[data-parameter="param_002"]');
 await expect(nullRow).toContainText('null');
 const long=page.locator('[data-parameter="long_object"]');
 await expect(long).toContainText('已截断');
 await expect(long).not.toContainText('super-secret-token');
 await expect(long).not.toContainText('raw-signature');
 await long.getByRole('button',{name:'查看完整值',exact:true}).click();
 await expect(long.getByText('[已隐藏]',{exact:false}).first()).toBeVisible();
 await expect(long).not.toContainText('super-secret-token');
 await expect(long).not.toContainText('raw-signature');
 await expect(long.locator('.conversion-parameter-full')).toContainText('x'.repeat(450));
});
