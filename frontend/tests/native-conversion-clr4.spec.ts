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

async function simpleConversionRoutes(page:Page,options:{holdSession?:()=>Promise<void>;holdRegister?:()=>Promise<void>;holdCreate?:()=>Promise<void>;holdClose?:()=>Promise<void>;lookupJob?:(requestId:string)=>any;createdJobs?:Record<string,any>;provider?:()=>string;createErrorCode?:()=>string}={}){
 const root='/api/v39/projects/p/deploy',sourceId='version::a::v1';
 const counts={register:0,create:0,close:0,lookup:0},requests:any[]=[];
 await page.route('**/api/**',async route=>{
  const request=route.request(),path=new URL(request.url()).pathname,method=request.method();
  if(path==='/api/auth/session'){
   if(options.holdSession)await options.holdSession();
   return route.fulfill({json:{authenticated:true,provider:options.provider?.()??'local',user:{username:'operator'}}});
  }
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v39/deploy/catalog')return route.fulfill({json:{templates:[],vendors:[],chips:[],chip_capabilities:{}}});
  if(path==='/api/v39/deploy/resources')return route.fulfill({json:{ok:true,items:[{id:'onnx',name:'ONNX CPU 导出',kind:'onnx',status:'ready'}]}});
  if(path===root+'/source-models')return route.fulfill({json:{ok:true,items:[{id:sourceId,kind:'algorithm_version',label:'源模型',algorithm_name:'算法A',version_id:'v1',version_name:'版本 V1',framework:'Ultralytics'}]}});
  if(path===root+'/resolve')return route.fulfill({json:{ready:true,status:'convertible',allowed_precisions:['fp16','fp32'],params:{precision:'fp16',input_width:640,input_height:640}}});
  if(path===root+'/job-requests'&&method==='POST'){
   counts.register++;requests.push(request.postDataJSON());
   if(options.holdRegister)await options.holdRegister();
   const body=request.postDataJSON();
   return route.fulfill({json:{ok:true,state:'registered',project_id:'p',request_id:body.request_id,request_identity:'a'.repeat(64)}});
  }
  if(path===root+'/jobs'&&method==='POST'){
   counts.create++;requests.push(request.postDataJSON());
   const rejection=options.createErrorCode?.();
   if(rejection)return route.fulfill({status:409,json:{detail:{code:rejection,message:'证据状态冲突'}}});
   if(options.holdCreate)await options.holdCreate();
   const body=request.postDataJSON();
   const job={id:'job-'+body.request_id.slice(-6),project_id:'p',source_id:sourceId,request_id:body.request_id,target:'onnx',resource_id:'onnx',requested_params:body.params||{},status:'queued',stage:'等待启动',progress:0,source_trace:{algorithm_id:'a',version_id:'v1'}};
   options.createdJobs=options.createdJobs||{};
   options.createdJobs[body.request_id]=job;
   return route.fulfill({json:{ok:true,job}});
  }
  if(path.includes('/jobs/by-request/')&&path.endsWith('/close')&&method==='POST'){
   counts.close++;requests.push(request.postDataJSON());
   if(options.holdClose)await options.holdClose();
   return route.fulfill({json:{ok:true,state:'closed',closed:true,idempotent:false}});
  }
  if(path.startsWith(root+'/jobs/by-request/')){
   counts.lookup++;
   const requestId=decodeURIComponent(path.split('/').slice(-1)[0]);
   const job=options.lookupJob?.(requestId);
   if(job)return route.fulfill({json:{ok:true,found:true,pending:false,job}});
   return route.fulfill({json:{ok:true,found:false,pending:false}});
  }
  if(path===root+'/jobs/'+path.split('/').at(-1))return route.fulfill({json:{id:path.split('/').at(-1),project_id:'p',source_id:sourceId,target:'onnx',resource_id:'onnx',status:'queued',stage:'等待启动',progress:0}});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 return {counts,requests};
}
const storageKey=JSON.stringify([JSON.stringify(['local','operator']),'p']);
const readPendingRaw=(page:Page)=>page.evaluate(key=>sessionStorage.getItem('native-conversion-pending:'+key),storageKey);
const writePendingRaw=(page:Page,value:unknown)=>page.evaluate(([key,raw])=>sessionStorage.setItem('native-conversion-pending:'+key,raw as string),[storageKey,JSON.stringify(value)]);

test('CL-R4-CONV legacy receipt without phase stays read-only and never registers, retries or closes',async({page})=>{
 await assets(page);
 const routes=await simpleConversionRoutes(page);
 const legacyPayload={source_id:'version::a::v1',target:'onnx',resource_id:'onnx',params:{},dataset_id:'default',calibration_split:'train',calibration_count:100,request_id:'conv_legacy_receipt_001'};
 const legacyRaw=JSON.stringify({requestId:legacyPayload.request_id,payload:legacyPayload,createdAt:Date.now()});
 const otherKey='native-conversion-pending:'+JSON.stringify([JSON.stringify(['changlian','other']),'p']);
 const otherValue=JSON.stringify({requestId:'other-b',payload:{...legacyPayload,request_id:'other-b'},createdAt:1,phase:'registered'});
 await page.addInitScript(([key,raw,other,otherRaw])=>{
  sessionStorage.setItem('native-conversion-pending:'+key,raw as string);
  sessionStorage.setItem(other as string,otherRaw as string);
 },[storageKey,legacyRaw,otherKey,otherValue]);
 await page.goto('/app/#/projects/p/conversions/new?algorithm=a&version=v1');
 await expect(readPendingRaw(page)).resolves.toBe(legacyRaw);
 await expect(page.evaluate(key=>sessionStorage.getItem(key),otherKey)).resolves.toBe(otherValue);
 await expect(page.getByText('按原请求安全重试',{exact:true})).toHaveCount(0);
 await expect(page.getByRole('button',{name:'解除原申请',exact:true})).toHaveCount(0);
 await expect(page.getByRole('button',{name:'核验原请求',exact:true})).toBeVisible();
 await page.getByRole('button',{name:'核验原请求',exact:true}).click();
 await expect.poll(()=>routes.counts.lookup).toBe(1);
 expect(routes.counts.register).toBe(0);
 expect(routes.counts.create).toBe(0);
 expect(routes.counts.close).toBe(0);
 await expect(readPendingRaw(page)).resolves.toBe(legacyRaw);
});

test('CL-R4-CONV A/B replacement during register, session wait, create and close preserves B',async({page})=>{
 await assets(page);
 let releaseRegister!:()=>void,registerHeld=new Promise<void>(resolve=>{releaseRegister=resolve});
 let holdRegister=true;
 const routes=await simpleConversionRoutes(page,{holdRegister:async()=>{if(holdRegister)await registerHeld}});
 const payload={source_id:'version::a::v1',target:'onnx',resource_id:'onnx',params:{},dataset_id:'default',calibration_split:'train',calibration_count:100,request_id:'conv_A_register_0001'};
 const receiptB={requestId:'conv_B_registered_001',payload:{...payload,request_id:'conv_B_registered_001'},createdAt:Date.now()+1,phase:'registered'};
 await page.goto('/app/#/projects/p/conversions/new?algorithm=a&version=v1');
 await page.getByRole('combobox',{name:'转换资源',exact:true}).click();
 await page.getByRole('option',{name:/ONNX CPU 导出/}).click();
 await expect(page.getByText('配置通过',{exact:true})).toBeVisible();
 await page.locator('label.el-checkbox').filter({hasText:'我已核对源模型'}).click();
 await page.getByRole('button',{name:'创建转换任务',exact:true}).click();
 await expect.poll(()=>routes.counts.register).toBe(1);
 await writePendingRaw(page,receiptB);
 holdRegister=false;releaseRegister();
 await expect(page.getByText(/当前申请已变化/)).toBeVisible();
 expect(routes.counts.create).toBe(0);
 await expect(readPendingRaw(page)).resolves.toBe(JSON.stringify(receiptB));
 expect(page.url()).not.toContain('/conversions/job-');
});

test('CL-R4-CONV A/B replacement during create and close responses preserves B',async({page})=>{
 await assets(page);
 // Create in flight replaced by B.
 let releaseCreate!:()=>void;const createHeld=new Promise<void>(resolve=>{releaseCreate=resolve});
 let holdCreate=true;
 const routes=await simpleConversionRoutes(page,{holdCreate:async()=>{if(holdCreate)await createHeld}});
 const payload={source_id:'version::a::v1',target:'onnx',resource_id:'onnx',params:{},dataset_id:'default',calibration_split:'train',calibration_count:100,request_id:'conv_A_create_0001'};
 const receiptB={requestId:'conv_B_create_0002',payload:{...payload,request_id:'conv_B_create_0002'},createdAt:Date.now()+1,phase:'registered'};
 await page.goto('/app/#/projects/p/conversions/new?algorithm=a&version=v1');
 await page.getByRole('combobox',{name:'转换资源',exact:true}).click();
 await page.getByRole('option',{name:/ONNX CPU 导出/}).click();
 await expect(page.getByText('配置通过',{exact:true})).toBeVisible();
 await page.locator('label.el-checkbox').filter({hasText:'我已核对源模型'}).click();
 await page.getByRole('button',{name:'创建转换任务',exact:true}).click();
 await expect.poll(()=>routes.counts.create).toBe(1);
 await writePendingRaw(page,receiptB);
 holdCreate=false;releaseCreate();
 await expect(page.getByText(/当前申请已变化/)).toBeVisible();
 await expect(readPendingRaw(page)).resolves.toBe(JSON.stringify(receiptB));
 expect(page.url()).not.toContain('/conversions/job-');
 // Close in flight replaced by B: navigate fresh with A registered receipt showing close.
 let releaseClose!:()=>void;const closeHeld=new Promise<void>(resolve=>{releaseClose=resolve});
 let holdClose=true;
 routes.counts.close=0;
 await page.unroute('**/api/**');
 const routes2=await simpleConversionRoutes(page,{holdClose:async()=>{if(holdClose)await closeHeld}});
 const receiptA={requestId:'conv_A_close_0001',payload:{...payload,request_id:'conv_A_close_0001'},createdAt:Date.now(),phase:'registered'};
 await writePendingRaw(page,receiptA);
 await page.goto('/app/#/projects/p/conversions/new?algorithm=a&version=v1');
 await page.reload();
 await expect(page.getByRole('button',{name:'解除原申请',exact:true})).toBeVisible();
 await page.getByRole('button',{name:'解除原申请',exact:true}).click();
 await expect.poll(()=>routes2.counts.close).toBe(1);
 await writePendingRaw(page,receiptB);
 holdClose=false;releaseClose();
 await expect(page.getByText(/当前申请已变化/)).toBeVisible();
 await expect(readPendingRaw(page)).resolves.toBe(JSON.stringify(receiptB));
 expect(routes2.counts.create).toBe(0);
});

test('CL-R4-CONV retry re-registration re-verifies session and context before any create POST',async({page})=>{
 await assets(page);
 let provider='local',holdRegister=false,releaseRegister!:()=>void,gate:Promise<void>|null=null,enteredResolve:null|(()=>void)=null;
 const routes=await simpleConversionRoutes(page,{provider:()=>provider,
  holdRegister:async()=>{if(holdRegister){enteredResolve?.();await gate}}});
 const payload={source_id:'version::a::v1',target:'onnx',resource_id:'onnx',params:{},dataset_id:'default',calibration_split:'train',calibration_count:100,request_id:'conv_A_reregister_01'};
 const receiptA={requestId:payload.request_id,payload,createdAt:Date.now(),phase:'registering'};
 const receiptB={requestId:'conv_B_registered_9',payload:{...payload,request_id:'conv_B_registered_9'},createdAt:Date.now()+1,phase:'registered'};
 const armGate=()=>{holdRegister=true;gate=new Promise<void>(resolve=>{releaseRegister=resolve});const entered=new Promise<void>(resolve=>{enteredResolve=resolve});return entered};
 const disarm=()=>{holdRegister=false;enteredResolve=null};
 await page.goto('/app/#/projects/p/conversions/new?algorithm=a&version=v1');
 await writePendingRaw(page,receiptA);
 // Account changes while re-registration network request is in flight.
 await page.reload();
 await expect(page.getByRole('button',{name:'按原请求安全重试',exact:true})).toBeVisible();
 let entered=armGate();
 await page.getByRole('button',{name:'按原请求安全重试',exact:true}).click();
 await entered;
 provider='changlian';releaseRegister();
 await expect(page.getByText(/登录账号已变化/)).toBeVisible();
 expect(routes.counts.register).toBe(1);expect(routes.counts.create).toBe(0);
 await expect(readPendingRaw(page)).resolves.toBe(JSON.stringify(receiptA));
 expect(page.url()).not.toContain('/conversions/job-');
 // Project/component context changes (navigation unmounts) while re-registration is in flight.
 provider='local';await page.reload();
 await expect(page.getByRole('button',{name:'按原请求安全重试',exact:true})).toBeVisible();
 entered=armGate();
 await page.getByRole('button',{name:'按原请求安全重试',exact:true}).click();
 await entered;
 await page.goto('/app/#/projects/p/algorithms');
 releaseRegister();
 await page.evaluate(()=>new Promise<void>(resolve=>setTimeout(resolve,80)));
 expect(routes.counts.create).toBe(0);
 await page.goto('/app/#/projects/p/conversions/new?algorithm=a&version=v1');
 await expect(readPendingRaw(page)).resolves.toBe(JSON.stringify(receiptA));
 // Receipt replaced by B while re-registration is in flight.
 await page.reload();
 await expect(page.getByRole('button',{name:'按原请求安全重试',exact:true})).toBeVisible();
 entered=armGate();
 await page.getByRole('button',{name:'按原请求安全重试',exact:true}).click();
 await entered;
 await writePendingRaw(page,receiptB);
 releaseRegister();
 await expect(page.getByText(/当前申请已变化/)).toBeVisible();
 expect(routes.counts.create).toBe(0);
 await expect(readPendingRaw(page)).resolves.toBe(JSON.stringify(receiptB));
 // Normal re-registration and create success.
 disarm();
 await writePendingRaw(page,receiptA);
 await page.reload();
 await expect(page.getByRole('button',{name:'按原请求安全重试',exact:true})).toBeVisible();
 const beforeCreate=routes.counts.create;
 await page.getByRole('button',{name:'按原请求安全重试',exact:true}).click();
 await expect.poll(()=>routes.counts.create).toBe(beforeCreate+1);
 await expect(page).toHaveURL(/\/conversions\/job-/);
 await expect(readPendingRaw(page)).resolves.toBeNull();
});

test('CL-R4-CONV-07 conversion detail shows real timing boundaries and numeric evidence states',async({page})=>{
 await assets(page);
 const endpoint='/api/v39/projects/p/deploy/jobs/job-1';
 let job:any={};
 const numericId='nv_'+'a'.repeat(24);
 const numericEntry={id:numericId,conversion_job_id:'job-1',created_at:'2027-01-02T00:00:00',
  task:{task_id:numericId,project_id:'p',kind:'MODEL_CONVERSION',status:'SUCCEEDED',phase:'finished'},
  result:{verdict:'difference_detected',raw_verdict:'difference_detected',detection_status:'unavailable',protocol:'numeric-v1',
   ground_truth_used:false,hardware_verified:false,binding_status:'stale',stale_reason:'Source changed',sample_count:2,
   summary:{passed:1,failed:1},sample_set:{name:'fixed'},error:''}};
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'operator'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path===endpoint)return route.fulfill({json:{project_id:'p',source_id:'version::a::v1',source_name:'源模型',target:'onnx',resource_id:'onnx',...job}});
  if(path===endpoint+'/log')return route.fulfill({contentType:'text/plain',body:'log'});
  if(path===endpoint+'/numeric-validations')return route.fulfill({json:{ok:true,items:[numericEntry]}});
  if(path===endpoint+'/numeric-validations/'+numericId)return route.fulfill({json:{ok:true,...numericEntry}});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 const progress=()=>page.getByRole('region',{name:'转换任务进度'});
 const fact=(label:string)=>progress().locator('.overview-fact').filter({hasText:label});
 const now=Date.now();
 const setJob=async(value:any)=>{job=value;await page.goto('/app/#/projects/p/conversions/job-1');await page.reload();await expect(progress()).toBeVisible()};
 // queued natural elapsed with missing start and no reliable ETA
 await setJob({id:'job-1',status:'queued',stage:'等待启动',progress:0,created_at:new Date(now-5000).toISOString()});
 await expect(fact('耗时')).toContainText('自然经过时间');
 await expect(fact('创建后等待（按时间戳）')).toContainText('未提供');
 await expect(fact('剩余时间')).toContainText('暂无法估算');
 // running elapsed from real start, not labelled as effective execution
 await setJob({id:'job-1',status:'running',stage:'转换中',progress:30,created_at:new Date(now-120000).toISOString(),started_at:new Date(now-60000).toISOString()});
 await expect(fact('耗时')).toContainText('自开始时间起');
 await expect(fact('耗时')).toContainText(/含等待\/重试/);
 await expect(fact('创建后等待（按时间戳）')).toContainText('1 分');
 await expect(fact('剩余时间')).toContainText('暂无法估算');
 // finished keeps exact start-to-finish duration and stops natural timer
 await setJob({id:'job-1',status:'done',stage:'finished',progress:100,created_at:'2027-01-02T00:00:00Z',started_at:'2027-01-02T00:01:00Z',finished_at:'2027-01-02T00:02:30Z'});
 await expect(fact('耗时')).toContainText('1 分 30 秒');
 // missing timestamps and inverted timestamps are reported safely
 await setJob({id:'job-1',status:'done',stage:'finished',progress:100});
 await expect(fact('耗时')).toContainText('未提供');
 await setJob({id:'job-1',status:'done',stage:'finished',progress:100,started_at:'2027-01-02T00:03:00Z',finished_at:'2027-01-02T00:01:00Z'});
 await expect(fact('耗时')).toContainText('时间戳异常');
 // Missing numeric evidence is explicitly unverified, not passed.
 await setJob({id:'job-1',status:'done',stage:'finished',progress:100});
 await page.getByRole('tab',{name:'质量验证',exact:true}).click();
 await expect(page.locator('[aria-label="质量验证状态"]')).toContainText('未验证');
 // Real difference report fields are shown separately; hardware remains unverified.
 await setJob({id:'job-1',status:'done',stage:'finished',progress:100,numeric_validation:{verdict:'difference_detected',detection_status:'unavailable',sample_count:2,binding_status:'stale',hardware_verified:false}});
 await page.getByRole('tab',{name:'质量验证',exact:true}).click();
 await expect(page.locator('[aria-label="质量验证状态"]')).toContainText('检测到差异');
 await page.getByRole('button',{name:'读取数值验证历史',exact:true}).click();
 await page.getByRole('button',{name:'查看报告',exact:true}).click();
 const reportFacts=page.locator('dl.readonly-facts').filter({hasText:'报告结论'});
 await expect(reportFacts).toContainText('绑定状态');
 await expect(reportFacts).toContainText('stale');
 await expect(reportFacts).toContainText('硬件验证');
 await expect(reportFacts).toContainText('未验证');
 await expect(reportFacts).toContainText('汇总 · failed');
 await expect(reportFacts).toContainText('样本集 · name');
 await expect(reportFacts).toContainText('fixed');
 await expect(page.getByText(/检测框比较未执行/)).toBeVisible();
});

test('CL-R4-CONV A receipt appearing during session verification is never overwritten by A',async({page})=>{
 await assets(page);
 let hold=false,entered!:()=>void;const enteredPromise=new Promise<void>(resolve=>{entered=resolve});
 let release!:()=>void;const held=new Promise<void>(resolve=>{release=resolve});
 const routes=await simpleConversionRoutes(page,{holdSession:async()=>{if(hold){entered();await held}}});
 const payload={source_id:'version::a::v1',target:'onnx',resource_id:'onnx',params:{},dataset_id:'default',calibration_split:'train',calibration_count:100,request_id:'conv_A_session_001'};
 const receiptB={requestId:'conv_B_session_002',payload:{...payload,request_id:'conv_B_session_002'},createdAt:Date.now(),phase:'registered'};
 await page.goto('/app/#/projects/p/conversions/new?algorithm=a&version=v1');
 await page.getByRole('combobox',{name:'转换资源',exact:true}).click();
 await page.getByRole('option',{name:/ONNX CPU 导出/}).click();
 await expect(page.getByText('配置通过',{exact:true})).toBeVisible();
 await page.locator('label.el-checkbox').filter({hasText:'我已核对源模型'}).click();
 hold=true;
 const clickPromise=page.getByRole('button',{name:'创建转换任务',exact:true}).click();
 await enteredPromise;
 await writePendingRaw(page,receiptB);
 release();
 await clickPromise;
 await expect(page.getByText(/已存在待处理转换回执，不能覆盖/)).toBeVisible();
 expect(routes.counts.register).toBe(0);expect(routes.counts.create).toBe(0);
 await expect(readPendingRaw(page)).resolves.toBe(JSON.stringify(receiptB));
});

test('CL-R4-CONV-03 Cambricon size mismatch blocks confirmation and creation while matching and inherited sizes proceed',async({page})=>{
 await assets(page);
 const root='/api/v39/projects/p/deploy',sourceId='version::a::v1';
 const resolved:any[]=[],created:any[]=[],registers:any[]=[];
 let serverMode:'echo'|'force640'|'force800'|'inherit800'='echo';
 await page.route('**/api/**',route=>{
  const request=route.request(),path=new URL(request.url()).pathname,method=request.method();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'operator'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v39/deploy/catalog')return route.fulfill({json:{
   templates:[{id:'cambricon',name:'寒武纪 MagicMind',adapter:'cambricon',implemented:true,advanced_fields:[]}],
   vendors:[{id:'cam',name:'寒武纪',template_id:'cambricon',enabled:true}],
   chips:[{id:'s4',vendor_id:'cam',name:'MLU370-S4',code:'MLU370-S4',sdk_code:'mlu370-s4',enabled:true}],
   chip_capabilities:{s4:{status_label:'可转换',allowed_precisions:['fp16'],resources:[{resource_id:'res-s4',ready:true,allowed_precisions:['fp16']}]}},
  }});
  if(path==='/api/v39/deploy/resources')return route.fulfill({json:{ok:true,items:[{id:'res-s4',name:'S4 环境',kind:'cambricon',mode:'local',version:'1.14.2',targets:['cambricon'],supported_chips:['mlu370-s4'],supported_precisions:['fp16'],status:'ready',detection:{state:'available'}}]}});
  if(path===root+'/source-models')return route.fulfill({json:{ok:true,items:[{id:sourceId,kind:'algorithm_version',label:'源模型',algorithm_name:'算法A',version_id:'v1',version_name:'版本 V1',framework:'Ultralytics'}]}});
  if(path===root+'/resolve'){
   const body=request.postDataJSON();resolved.push(body);
   const requested=Number(body.params?.input_size||640);
   const size=serverMode==='force640'?640:serverMode==='force800'?800:serverMode==='inherit800'?800:requested;
   return route.fulfill({json:{ready:true,status:'convertible',allowed_precisions:['fp16'],
    params:{precision:'fp16',input_size:size,input_width:size,input_height:size,chip:'mlu370',sdk_chip_code:'mlu370',mlu_arch:'mtp_372',local_vendor_id:'cam',local_chip_id:'s4'}}});
  }
  if(path===root+'/job-requests'&&method==='POST'){
   const body=request.postDataJSON();registers.push(body);
   return route.fulfill({json:{ok:true,state:'registered',project_id:'p',request_id:body.request_id,request_identity:'a'.repeat(64)}});
  }
  if(path===root+'/jobs'&&method==='POST'){
   const body=request.postDataJSON();created.push(body);
   return route.fulfill({json:{ok:true,job:{id:'cam-job',project_id:'p',source_id:sourceId,request_id:body.request_id,target:'cambricon',resource_id:body.resource_id,status:'queued',stage:'等待启动',progress:0,source_trace:{algorithm_id:'a',version_id:'v1'}}}});
  }
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/conversions/new?algorithm=a&version=v1');
 const combo=(name:string)=>page.getByRole('combobox',{name,exact:true});
 const trigger=(name:string)=>page.locator('.el-select__wrapper').filter({has:combo(name)});
 await trigger('目标格式').click();
 await page.getByRole('listbox',{name:'目标格式',exact:true}).getByRole('option',{name:/寒武纪 MagicMind/}).click();
 // Only one usable chip/resource combination may be auto-selected.
 await expect(trigger('目标厂商')).toContainText('寒武纪');
 await expect(trigger('目标芯片')).toContainText('MLU370-S4');
 await expect(trigger('转换资源')).toContainText('S4 环境');
 await expect(page.getByText('配置通过',{exact:true})).toBeVisible();
 const checkbox=page.locator('label.el-checkbox').filter({hasText:'我已核对源模型'});
 const create=page.getByRole('button',{name:'创建转换任务',exact:true});
 // A: user chooses 800, server returns effective 640 -> block.
 serverMode='force640';
 await trigger('输入尺寸').click();
 await page.getByRole('listbox',{name:'输入尺寸',exact:true}).getByRole('option',{name:/800/}).click();
 await expect(page.getByText(/服务端实际生效尺寸为 640 × 640/)).toBeVisible();
 await expect(page.getByText('配置通过',{exact:true})).toHaveCount(0);
 await expect(checkbox.locator('input')).toBeDisabled();
 await expect(create).toBeDisabled();
 expect(registers).toHaveLength(0);expect(created).toHaveLength(0);
 // B: user chooses 640, server returns effective 800 -> block.
 serverMode='force800';
 await trigger('输入尺寸').click();
 await page.getByRole('listbox',{name:'输入尺寸',exact:true}).getByRole('option',{name:/640/}).click();
 await expect(page.getByText(/服务端实际生效尺寸为 800 × 800/)).toBeVisible();
 await expect(checkbox.locator('input')).toBeDisabled();
 await expect(create).toBeDisabled();
 expect(registers).toHaveLength(0);expect(created).toHaveLength(0);
 // C: matching 800 passes and sends the exact selected size.
 serverMode='echo';
 await trigger('输入尺寸').click();
 await page.getByRole('listbox',{name:'输入尺寸',exact:true}).getByRole('option',{name:/800/}).click();
 await expect(page.getByText('配置通过',{exact:true})).toBeVisible();
 await checkbox.click();
 await expect(checkbox.locator('input')).toBeChecked();
 await create.click();
 await expect.poll(()=>created.length).toBe(1);
 expect(resolved.at(-1)).toMatchObject({target:'cambricon',params:{input_size:800,local_chip_id:'s4'}});
 expect(created[0]).toMatchObject({target:'cambricon',resource_id:'res-s4',params:{input_size:800,local_chip_id:'s4'}});
 await expect(page).toHaveURL(/\/conversions\/cam-job/);
});

test('CL-R4-CONV-06 Cambricon exposes distinct MLU370 models and keeps each model resource identity',async({page})=>{
 await assets(page);
 const root='/api/v39/projects/p/deploy',sourceId='version::a::v1';
 const resolved:any[]=[],created:any[]=[];
 const baseResource={kind:'cambricon',mode:'local',version:'1.14.2',targets:['cambricon'],
  supported_precisions:['fp16'],status:'ready',detection:{state:'available'}};
 const resources=[
  {...baseResource,id:'res-s4',name:'S4 专用环境',supported_chips:['mlu370-s4']},
  {...baseResource,id:'res-x4',name:'X4 专用环境',supported_chips:['mlu370-x4']},
 ];
 await page.route('**/api/**',route=>{
  const request=route.request(),path=new URL(request.url()).pathname,method=request.method();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'operator'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v39/deploy/catalog')return route.fulfill({json:{
   templates:[{id:'cambricon',name:'寒武纪 MagicMind',adapter:'cambricon',implemented:true,advanced_fields:[]}],
   vendors:[{id:'cam',name:'寒武纪',template_id:'cambricon',enabled:true}],
   chips:[
    {id:'s4',vendor_id:'cam',name:'MLU370-S4',code:'MLU370-S4',sdk_code:'mlu370-s4',enabled:true},
    {id:'x4',vendor_id:'cam',name:'MLU370-X4',code:'MLU370-X4',sdk_code:'mlu370-x4',enabled:true},
    {id:'x8',vendor_id:'cam',name:'MLU370-X8',code:'MLU370-X8',sdk_code:'mlu370-x8',enabled:true},
   ],
   chip_capabilities:{
    s4:{status_label:'可转换',allowed_precisions:['fp16'],resources:[{resource_id:'res-s4',ready:true,allowed_precisions:['fp16']}]},
    x4:{status_label:'可转换',allowed_precisions:['fp16'],resources:[{resource_id:'res-x4',ready:true,allowed_precisions:['fp16']}]},
    x8:{status_label:'待配置',allowed_precisions:['fp16'],resources:[]},
   },
  }});
  if(path==='/api/v39/deploy/resources')return route.fulfill({json:{ok:true,items:resources}});
  if(path===root+'/source-models')return route.fulfill({json:{ok:true,items:[{id:sourceId,kind:'algorithm_version',label:'源模型',algorithm_name:'算法A',version_id:'v1',version_name:'版本 V1',framework:'Ultralytics'}]}});
  if(path===root+'/resolve'){
   const body=request.postDataJSON();resolved.push(body);
   return route.fulfill({json:{ready:true,status:'convertible',allowed_precisions:['fp16'],
    params:{precision:'fp16',input_size:640,input_width:640,input_height:640,chip:'mlu370',sdk_chip_code:'mlu370',mlu_arch:'mtp_372',
     local_vendor_id:body.params.local_vendor_id,local_chip_id:body.params.local_chip_id}}});
  }
  if(path===root+'/job-requests'&&method==='POST'){
   const body=request.postDataJSON();return route.fulfill({json:{ok:true,state:'registered',project_id:'p',request_id:body.request_id,request_identity:'a'.repeat(64)}});
  }
  if(path===root+'/jobs'&&method==='POST'){
   const body=request.postDataJSON();created.push(body);
   return route.fulfill({json:{ok:true,job:{id:'cam-job',project_id:'p',source_id:sourceId,request_id:body.request_id,target:'cambricon',resource_id:body.resource_id,status:'queued',stage:'等待启动',progress:0,source_trace:{algorithm_id:'a',version_id:'v1'}}}});
  }
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 await page.goto('/app/#/projects/p/conversions/new?algorithm=a&version=v1');
 const combo=(name:string)=>page.getByRole('combobox',{name,exact:true});
 const trigger=(name:string)=>page.locator('.el-select__wrapper').filter({has:combo(name)});
 await trigger('目标格式').click();
 await page.getByRole('listbox',{name:'目标格式',exact:true}).getByRole('option',{name:/寒武纪 MagicMind/}).click();
 await trigger('目标厂商').click();
 await page.getByRole('listbox',{name:'目标厂商',exact:true}).getByRole('option',{name:'寒武纪'}).click();
 await trigger('目标芯片').click();
 const chipOptions=page.getByRole('listbox',{name:'目标芯片',exact:true}).getByRole('option');
 await expect(chipOptions).toHaveCount(3);
 await expect(chipOptions.filter({hasText:'MLU370-S4'})).toHaveCount(1);
 await expect(chipOptions.filter({hasText:'MLU370-X4'})).toHaveCount(1);
 await expect(chipOptions.filter({hasText:'MLU370-X8'})).toHaveCount(1);
 await page.getByRole('listbox',{name:'目标芯片',exact:true}).getByRole('option',{name:/MLU370-S4/}).click();
 // Selecting S4 must not auto-bind X4's independent resource.
 await expect(combo('转换资源')).toHaveValue('');
 await trigger('转换资源').click();
 await expect(page.getByRole('listbox',{name:'转换资源',exact:true}).getByRole('option',{name:/S4 专用环境/})).toBeEnabled();
 await expect(page.getByRole('listbox',{name:'转换资源',exact:true}).getByRole('option',{name:/X4 专用环境/})).toBeDisabled();
 await page.getByRole('listbox',{name:'转换资源',exact:true}).getByRole('option',{name:/S4 专用环境/}).click();
 await expect.poll(()=>resolved.at(-1)).toMatchObject({target:'cambricon',params:{local_vendor_id:'cam',local_chip_id:'s4'}});
 // Switch to X4: the older S4-only resource is revoked and X4 resolves with its own identity.
 await trigger('目标芯片').click();
 await page.getByRole('listbox',{name:'目标芯片',exact:true}).getByRole('option',{name:/MLU370-X4/}).click();
 await expect(combo('转换资源')).toHaveValue('');
 await trigger('转换资源').click();
 await expect(page.getByRole('listbox',{name:'转换资源',exact:true}).getByRole('option',{name:/S4 专用环境/})).toBeDisabled();
 await expect(page.getByRole('listbox',{name:'转换资源',exact:true}).getByRole('option',{name:/X4 专用环境/})).toBeEnabled();
 await page.getByRole('listbox',{name:'转换资源',exact:true}).getByRole('option',{name:/X4 专用环境/}).click();
 await expect.poll(()=>resolved.at(-1)).toMatchObject({target:'cambricon',params:{local_chip_id:'x4'}});
 await page.locator('label.el-checkbox').filter({hasText:'我已核对源模型'}).click();
 await page.getByRole('button',{name:'创建转换任务',exact:true}).click();
 await expect.poll(()=>created.length).toBe(1);
 expect(created[0]).toMatchObject({target:'cambricon',resource_id:'res-x4',params:{local_vendor_id:'cam',local_chip_id:'x4'}});
});

test('CL-R4-CONV cleanup failure keeps created task identity, does not navigate or repeat POST, and recovers by verification',async({page})=>{
 await assets(page);
 const createdJobs:Record<string,any>={};
 const routes=await simpleConversionRoutes(page,{createdJobs,lookupJob:id=>createdJobs[id]});
 await page.goto('/app/#/projects/p/conversions/new?algorithm=a&version=v1');
 await page.getByRole('combobox',{name:'转换资源',exact:true}).click();
 await page.getByRole('option',{name:/ONNX CPU 导出/}).click();
 await expect(page.getByText('配置通过',{exact:true})).toBeVisible();
 await page.locator('label.el-checkbox').filter({hasText:'我已核对源模型'}).click();
 const key=await page.evaluate(()=>{const original=Storage.prototype.removeItem;Storage.prototype.removeItem=function(){throw new Error('storage blocked')};window.__clr4OriginalRemove=original;return null});
 await page.getByRole('button',{name:'创建转换任务',exact:true}).click();
 await expect(page.getByText(/服务器已创建原转换任务/)).toBeVisible();
 await expect(page.getByText(/本地回执清理失败/)).toBeVisible();
 await expect(page.getByRole('button',{name:'查看已创建任务',exact:true})).toBeVisible();
 expect(routes.counts.create).toBe(1);
 expect(page.url()).not.toContain('/conversions/job-');
 expect(await readPendingRaw(page)).not.toBeNull();
 // Restore storage and perform a read-only verification: existing task identity is reused and clears locally.
 await page.evaluate(()=>{Storage.prototype.removeItem=window.__clr4OriginalRemove});
 await page.getByRole('button',{name:'核验原请求',exact:true}).click();
 await expect(page).toHaveURL(/\/conversions\/job-/);
 expect(routes.counts.create).toBe(1);
 await expect(readPendingRaw(page)).resolves.toBeNull();
});

test('CL-R4-CONV closed cleanup failure reports partial result, and evidence conflict codes never auto-close',async({page})=>{
 await assets(page);
 const routes=await simpleConversionRoutes(page);
 const receiptRaw=JSON.stringify({requestId:'conv_A_close_fail',payload:{source_id:'version::a::v1',target:'onnx',resource_id:'onnx',params:{},dataset_id:'default',calibration_split:'train',calibration_count:100,request_id:'conv_A_close_fail'},createdAt:Date.now(),phase:'registered'});
 await page.goto('/app/#/projects/p/conversions/new?algorithm=a&version=v1');
 await page.evaluate(([key,raw])=>sessionStorage.setItem('native-conversion-pending:'+key,raw as string),[storageKey,receiptRaw]);
 await page.reload();
 await expect(page.getByRole('button',{name:'解除原申请',exact:true})).toBeVisible();
 // removeItem leaving old value in place -> clearPending fails closed.
 await page.evaluate(()=>{const original=Storage.prototype.removeItem;Storage.prototype.removeItem=function(){/* no-op */};window.__clr4OriginalRemove=original});
 await page.getByRole('button',{name:'解除原申请',exact:true}).click();
 await expect(page.getByText(/服务器已解除原申请，但本地回执清理失败/)).toBeVisible();
 await expect(page.getByRole('button',{name:'解除原申请',exact:true})).toBeVisible();
 expect(routes.counts.close).toBe(1);
 expect(await readPendingRaw(page)).toBe(receiptRaw);
 await page.evaluate(()=>{Storage.prototype.removeItem=window.__clr4OriginalRemove});
 await page.reload();
 await expect(page.getByRole('button',{name:'解除原申请',exact:true})).toBeVisible();
 // Rejecting create with evidence-conflict codes must not call close automatically.
 await page.unroute('**/api/**');
 const conflict=await simpleConversionRoutes(page,{createErrorCode:()=>'CONVERSION_REQUEST_REGISTRATION_CORRUPT'});
 await page.evaluate(key=>sessionStorage.removeItem('native-conversion-pending:'+key),storageKey);
 await page.reload();
 await page.getByRole('combobox',{name:'转换资源',exact:true}).click();
 await page.getByRole('option',{name:/ONNX CPU 导出/}).click();
 await expect(page.getByText('配置通过',{exact:true})).toBeVisible();
 await page.locator('label.el-checkbox').filter({hasText:'我已核对源模型'}).click();
 await page.getByRole('button',{name:'创建转换任务',exact:true}).click();
 await expect(page.getByText(/转换申请证据待核对/)).toBeVisible();
 expect(conflict.counts.create).toBe(1);
 expect(conflict.counts.close).toBe(0);
 expect(await readPendingRaw(page)).not.toBeNull();
 // Storage read failure is not treated as absent: close is not sent and evidence remains.
 await page.unroute('**/api/**');
 const unreadable=await simpleConversionRoutes(page);
 await page.evaluate(([key,raw])=>sessionStorage.setItem('native-conversion-pending:'+key,raw as string),[storageKey,receiptRaw]);
 await page.reload();
 await expect(page.getByRole('button',{name:'解除原申请',exact:true})).toBeVisible();
 await page.evaluate(()=>{const original=Storage.prototype.getItem;Storage.prototype.getItem=function(){throw new Error('read blocked')};window.__clr4OriginalGet=original});
 await page.getByRole('button',{name:'解除原申请',exact:true}).click();
 await expect(page.getByText(/当前申请已变化/)).toBeVisible();
 expect(unreadable.counts.close).toBe(0);
 await page.evaluate(()=>{Storage.prototype.getItem=window.__clr4OriginalGet});
 expect(await readPendingRaw(page)).toBe(receiptRaw);
 // Storage corrupt while close is in flight: response cannot clear/overwrite corrupted record or claim unlocked.
 await page.unroute('**/api/**');
 let releaseClose!:()=>void;const closeGate=new Promise<void>(resolve=>{releaseClose=resolve});
 let holdClose=true;
 const corrupt=await simpleConversionRoutes(page,{holdClose:async()=>{if(holdClose)await closeGate}});
 await page.reload();
 await expect(page.getByRole('button',{name:'解除原申请',exact:true})).toBeVisible();
 await page.getByRole('button',{name:'解除原申请',exact:true}).click();
 await expect.poll(()=>corrupt.counts.close).toBe(1);
 await page.evaluate(key=>sessionStorage.setItem('native-conversion-pending:'+key,'{broken'),storageKey);
 holdClose=false;releaseClose();
 await expect(page.getByText(/服务器已解除原申请，但本地回执清理失败/)).toBeVisible();
 expect(await readPendingRaw(page)).toBe('{broken');
 expect(page.getByText('原申请已解除，请重新选择资源并确认参数。',{exact:true})).toHaveCount(0);
});

test('CL-R4-CONV-03/04 params full count long redacted values and seven blocked sources in real Chrome',async({page})=>{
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
