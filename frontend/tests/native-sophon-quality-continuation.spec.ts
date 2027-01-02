import {expect,test,type Page} from '@playwright/test';
import {resolve} from 'node:path';

const jobId='qjob1234567890';
const job={
 id:jobId,project_id:'p',target:'sophon',target_name:'算能 TPU-MLIR',status:'failed',stage:'转换失败',
 error_code:'SOPHON_TRANSFORM_NUMERIC_FAILED',error:'算能 TOP 质量对照未通过',message:'算能 TOP 质量对照未通过',
 source_id:'version::a::v',resource_id:'sophon-local',source_name:'fixture.onnx',
 source_trace:{algorithm_id:'a',version_id:'v',sha256:'f'.repeat(64)},
 requested_params:{chip:'bm1688',precision:'fp16'},params:{chip:'bm1688',precision:'fp16'},
 outputs:[],progress:100,created_at:'2026-12-30T00:00:00Z',
 sophon_quality_continuation:{
  schema:'sophon-quality-continuation-v1',available:true,action:'continue_compile',original_job_id:jobId,
  decision_id:'d'.repeat(64),decision_status:null,existing_job_id:null,scope:'continue_compile_candidate_only',
  hardware_verified:false,formal_activation_eligible:false,
  exception:{
   schema:'sophon-quality-exception-v1',category:'numeric_tolerance',action_scope:'continue_compile',
   stage:'TOP_MLIR_SUPPLEMENTAL_SAMPLE',sample_id:'bright',output_name:'output_Concat',
   metric:'coordinate_max_abs_error',details:{max_abs_error:0.00381469726562,budget:0.00244140625,
    input_extent:640,p99_abs_error:0.001,thresholds_checked:false,nms_checked:false},
   failed_tensor:'score_Sigmoid',official_transform_status:'FAILED',official_tolerance:'0.99,0.99',
   sdk_version:'1.30.2',original_error_code:'SOPHON_TRANSFORM_NUMERIC_FAILED',
   original_message:'TOP 坐标绝对误差超过输入像素尺度预算',failure_digest:'e'.repeat(64),
   preserved_failure:true,hardware_verified:false,formal_activation_eligible:false,identity:{},
  },
  checkpoint:{kind:'onnx',sha256:'b'.repeat(64),size_bytes:10,attempt:2,identity_sha256:'c'.repeat(64),onnx:'fixture.onnx'},
  risk_notice:'人工确认仅授权继续编译候选；原失败证据、阈值、指标和终态保留，不代表验证通过，不改变正式启用、硬件验收或外发资格。',
 },
 delivery_quality:{schema:'conversion-delivery-quality-v1',formal_activation_eligible:false,reasons:['MODEL_ARTIFACT_NOT_REGISTERED'],artifacts:[],unregistered_outputs:[],hardware_acceptance:'NOT_VERIFIED',delivery_presentation:'UNVERIFIED_ATTACHMENT'},
};

async function serve(page:Page,jobOverride:Record<string,unknown>=job){
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname,method=route.request().method();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path===`/api/v39/projects/p/deploy/jobs/${jobId}`)return route.fulfill({json:jobOverride});
  if(path===`/api/v39/projects/p/deploy/jobs/${jobId}/log`)return route.fulfill({contentType:'text/plain',body:'TOP 数值对照失败'});
  return route.fulfill({status:404,json:{detail:`unexpected ${method} ${path}`}});
 });
}

test('quality continuation risk dialog shows bounded evidence and acknowledges before submit',async({page},info)=>{
 await serve(page);
 await page.goto(`/app/#/projects/p/conversions/${jobId}`);
 await page.getByRole('tab',{name:'执行日志',exact:true}).click();
 const section=page.getByRole('region',{name:'算能质量异常人工续转'});
 await expect(section).toBeVisible();
 const open=section.getByRole('button',{name:'确认风险并继续',exact:true});
 await expect(open).toBeVisible();
 await open.click();
 const dialog=page.getByRole('dialog',{name:'确认质量异常并继续编译'});
 await expect(dialog).toBeVisible();
 for(const text of ['TOP_MLIR_SUPPLEMENTAL_SAMPLE','0.00381469726562','0.00244140625','640','TOP 坐标绝对误差超过输入像素尺度预算','bbbbbbbbbbbb','cccccccccccc']){
  await expect(dialog).toContainText(text,{useInnerText:true});
 }
 const ack=dialog.getByRole('checkbox');
 const submit=dialog.getByRole('button',{name:'确认风险并继续',exact:true});
 await expect(ack).not.toBeChecked();
 await expect(submit).toBeDisabled();
 await page.setViewportSize({width:1440,height:1000});
 await dialog.locator('.el-checkbox').click();
 await expect(ack).toBeChecked();
 await expect(submit).toBeEnabled();
 await page.screenshot({path:info.outputPath('quality-continuation-dialog.png'),animations:'disabled'});
 await dialog.getByRole('button',{name:'取消',exact:true}).click();
 await expect(dialog).toHaveCount(0);
 await expect(open).toBeFocused();
});

test('conversion record row opens the same detail quality flow while ordinary ONNX resume stays separate',async({page})=>{
 await serve(page);
 const historyRow={
  ...job, task_id:'qtask1234567890', source_identity:{source_id:'version::a::v',sha256:'f'.repeat(64),algorithm_id:'a',version_id:'v'},
  resource_name:'sophon-local',
 };
 await page.route('**/api/v42/projects/p/algorithms/a/versions/v/deployments**',route=>route.fulfill({json:{
  ok:true,project_id:'p',algorithm_id:'a',version_id:'v',version:{id:'v',version_name:'V1'},
  total:1,page:1,page_size:20,complete:true,filter_options:{},diagnostics:[],items:[historyRow],
 }}));
 await page.route(`**/api/v39/projects/p/deploy/jobs/${jobId}`,route=>route.fulfill({json:{
  ...job,task_id:'qtask1234567890',sophon_resume:['onnx'],
 }}));
 await page.goto('/app/#/projects/p/algorithms/a/versions/v/conversions');
 const rowButton=page.locator(`[data-quality-trigger="${jobId}"]`);
 await expect(rowButton).toBeVisible();
 await expect(rowButton).toHaveText('确认风险并继续');
 await rowButton.click();
 await expect(page).toHaveURL(new RegExp(`/projects/p/conversions/${jobId}(\\?|$)`));
 const dialog=page.getByRole('dialog',{name:'确认质量异常并继续编译'});
 await expect(dialog).toBeVisible();
 await dialog.getByRole('button',{name:'取消',exact:true}).click();
 await expect(dialog).toHaveCount(0);
 await page.getByRole('tab',{name:'执行日志',exact:true}).click();
 const section=page.getByRole('region',{name:'算能质量异常人工续转'});
 await expect(section.getByRole('button',{name:'确认风险并继续',exact:true})).toBeVisible();
 const ordinary=page.getByRole('button',{name:'从 ONNX 续跑',exact:true});
 await expect(ordinary).toBeVisible();
 await ordinary.click();
 await expect(page.getByRole('dialog',{name:'确认 Sophon 转换请求'})).toBeVisible();
 await expect(page.getByRole('dialog',{name:'确认质量异常并继续编译'})).toHaveCount(0);
});

test('numeric quality warning is shown without routine confirmation popup and keeps independent status',async({page},info)=>{
 const warningJob={
  ...job,status:'failed',error_code:'SOPHON_SUPPLEMENTAL_CANDIDATE',
  error:'BMODEL 候选已通过源 ONNX 合成输入对照，尚未正式登记',message:'BMODEL 候选已通过源 ONNX 合成输入对照，尚未正式登记',
  sophon_quality_continuation:undefined,
  sophon_quality_warning:{
   schema:'sophon-numeric-quality-warning-v1',status:'failed',summary:'数值对照有差异，转换继续',
   conversion_continues:true,numeric_verification:'failed',hardware_verified:false,formal_activation_eligible:false,
   official:{transform_status:'FAILED',exit_code:1,tolerance:'0.99,0.99',failed_tensors:['score_Sigmoid'],original_compared:2},
   sdk_version:'1.30.2',attempt:3,
   differences:[{
    schema:'sophon-numeric-difference-v1',category:'numeric_tolerance',status:'failed',
    metric:'coordinate_max_abs_error',message:'TOP 坐标绝对误差超过输入像素尺度预算：max_abs_error=0.00381469726562, budget=0.00244140625, input_extent=640',
    stage:'TOP_MLIR_SUPPLEMENTAL_SAMPLE',sample_id:'bright',output_name:'output_Concat',
    actual:0.00381469726562,reference_threshold:0.00244140625,
    details:{max_abs_error:0.00381469726562,budget:0.00244140625,input_extent:640,thresholds_checked:true,nms_checked:true},
    checks:{coordinates:'failed',scores:'passed',thresholds:'passed',nms:'passed'},
   }],
   unexecuted_checks:[],samples:[{id:'bright',status:'failed'}],
  },
 };
 await serve(page,warningJob);
 await page.goto(`/app/#/projects/p/conversions/${jobId}`);
 const warning=page.getByRole('region',{name:'数值对照质量告警'});
 await expect(warning).toBeVisible();
 await expect(warning).toContainText('数值对照有差异，转换继续');
 await expect(warning).toContainText('TOP_MLIR_SUPPLEMENTAL_SAMPLE');
 await expect(warning).toContainText('0.00381469726562');
 await expect(warning).toContainText('0.00244140625');
 await expect(warning).toContainText('未执行验证');
 await expect(warning).toContainText('未通过（有差异）');
 await expect(warning).not.toContainText('确认风险并继续');
 await expect(page.getByRole('dialog',{name:'确认质量异常并继续编译'})).toHaveCount(0);
 await page.setViewportSize({width:1440,height:1000});
 await page.screenshot({path:info.outputPath('numeric-quality-warning.png'),animations:'disabled'});
});

test('candidate_ready shows candidate summary, independent verification states and no routine confirmation',async({page},info)=>{
 const candidateJob={
  ...job,status:'candidate_ready',stage:'候选已生成',progress:100,
  message:'候选已生成 · 数值对照有差异',error_code:'',error:'',
  validation_status:'candidate_unverified',conversion_status:'candidate_ready',
  sophon_quality_continuation:undefined,
  sophon_quality_warning:{
   schema:'sophon-numeric-quality-warning-v1',status:'failed',summary:'数值对照有差异，转换继续',
   conversion_continues:true,numeric_verification:'failed',hardware_verified:false,formal_activation_eligible:false,
   official:{transform_status:'FAILED',exit_code:1,tolerance:'0.99,0.99',failed_tensors:['score_Sigmoid'],original_compared:2},
   differences:[{
    schema:'sophon-numeric-difference-v1',status:'failed',metric:'coordinate_max_abs_error',
    message:'TOP 坐标绝对误差超过输入像素尺度预算：max_abs_error=0.00381469726562, budget=0.00244140625, input_extent=640',
    stage:'TOP_MLIR_SUPPLEMENTAL_SAMPLE',sample_id:'bright',output_name:'output_Concat',
    actual:0.00381469726562,reference_threshold:0.00244140625,
    details:{max_abs_error:0.00381469726562,budget:0.00244140625,thresholds_checked:true,nms_checked:true},
    checks:{coordinates:'failed',thresholds:'passed',nms:'passed'},
   }],
   unexecuted_checks:[],unfinished_verifications:['真实图片诊断与目标板端推理未验证'],
  },
  sophon_candidate:{
   schema:'sophon-candidate-result-v1',status:'candidate_ready',terminal_status:'candidate_ready',
   compiler_status:'passed',artifact_integrity:'verified',structure_status:'passed',numeric_status:'failed',
   hardware_status:'not_verified',compiler_numeric_status:'NUMERIC_DIFFERENCES_RECORDED',
   official_transform_status:'FAILED',formal_activation_eligible:false,hardware_verified:false,
   unfinished_verifications:['真实图片诊断与目标板端推理未验证'],
  },
 };
 await serve(page,candidateJob);
 await page.goto(`/app/#/projects/p/conversions/${jobId}`);
 const warning=page.getByRole('region',{name:'数值对照质量告警'});
 await expect(warning).toBeVisible();
 await expect(warning).toContainText('候选已生成 · 数值对照有差异');
 await expect(warning).toContainText('编译/转换');
 await expect(warning).toContainText('产物完整性');
 await expect(warning).toContainText('结构与芯片');
 await expect(warning).toContainText('真实图片诊断与目标板端推理未验证');
 await expect(page.getByText('100% 仅表示本次转换执行结束',{exact:false})).toBeVisible();
 await expect(warning).not.toContainText('确认风险并继续');
 await expect(page.getByRole('dialog',{name:'确认质量异常并继续编译'})).toHaveCount(0);
 await page.setViewportSize({width:1440,height:1000});
 await page.screenshot({path:info.outputPath('candidate-ready.png'),animations:'disabled'});
});
