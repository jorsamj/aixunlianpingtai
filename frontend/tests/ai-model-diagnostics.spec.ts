import {test,expect,type Page} from '@playwright/test';
import {resolve} from 'node:path';
import {createHash} from 'node:crypto';

const png='iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl2nS2AAAAASUVORK5CYII=';
const bytes={
 A:Buffer.from('isolated-A-image-sentinel'),
 B:Buffer.from('isolated-B-image-sentinel'),
};
function sha(buffer:Buffer){return createHash('sha256').update(buffer).digest('hex')}
function initialModel(){
 return {id:'cfg-1',name:'视觉诊断配置',model_name:'vision-isolated',provider_type:'wevisone_vl',provider_adapter:'wevisone_vl',enabled:true,
  base_url:'http://127.0.0.1:18000',detect_url:'http://127.0.0.1:18000/detect',api_protocol:'auto',structured_output:'auto',coordinate_contract_version:1,
  coordinate_config_revision:'rev-1',updated_at:'2026-12-23T10:00:00+08:00',capabilities:['detect','segment','matting'],default_for_annotation:true,
  last_test:{status:'protocol_passed',checked_at:'2026-12-23T10:00:00+08:00'},coordinate_validation:{status:'unverified',reason:'保存后请用真实样本核验。'}};
}
async function openFixture(page:Page,info:any){
 const state={
  model:initialModel() as Record<string,any>,verifyPosts:[] as any[],confirmPosts:[] as any[],verifyResults:[] as any[],modelsReads:0,
  holdNextVerify:false,verifyHeld:false,releaseVerify:()=>{},holdNextModelsRead:false,modelsHeld:false,releaseModels:()=>{},
  nextModelRevision:null as string|null,holdConfirm:false,confirmHeld:false,releaseConfirm:()=>{},failNextConfirm:false,
 };
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.css')?'text/css':name.endsWith('.js')?'text/javascript':'text/html'});
 });
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname,method=route.request().method();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.614'}});
  if(path==='/api/v35/model-configs'&&method==='GET'){
   state.modelsReads++;
   if(state.holdNextModelsRead){state.holdNextModelsRead=false;state.modelsHeld=true;await new Promise<void>(resolve=>{state.releaseModels=resolve})}
   if(state.nextModelRevision){state.model={...state.model,coordinate_config_revision:state.nextModelRevision,updated_at:'2026-12-23T11:00:00+08:00'};state.nextModelRevision=null}
   return route.fulfill({json:{items:[state.model]}});
  }
  if(path==='/api/v35/prompt-templates')return route.fulfill({json:{items:[]}});
  if(path==='/api/v35/model-configs/cfg-1/verify-coordinates'&&method==='POST'){
   const body=route.request().postDataJSON();state.verifyPosts.push(body);
   const revision=String(state.model.coordinate_config_revision);
   if(state.holdNextVerify){state.holdNextVerify=false;state.verifyHeld=true;await new Promise<void>(resolve=>{state.releaseVerify=resolve})}
   const raw=Buffer.from(String(body.image_base64),'base64'),sampleSha=sha(raw),label=Array.isArray(body.labels)?body.labels[0]:'person';
   const receipt=`receipt-${state.verifyPosts.length}-${label}-${body.operation}-${revision}`;
   const result={model:state.model.model_name,latency_ms:12,parsed_boxes:body.operation==='detect'?[{label,confidence:.9,x1:8,y1:6,x2:40,y2:30}]:[],
    coordinate_validation:{status:'unverified',reason:'样本解析通过，需人工检查原始输出与最终框；不代表识别准确率通过',config_revision:revision,sample_sha256:sampleSha,receipt,box_count:body.operation==='detect'?1:0},
    image_width:64,image_height:48,input_image_url:`data:image/png;base64,${png}`,geometry:'EXIF 已校正；发送 JPEG 与展示尺寸一致；隔离夹具不裁剪',raw_preview:'{"boxes":[{"label":"'+label+'"}]}'};
   state.verifyResults.push({body,result});return route.fulfill({json:result});
  }
  if(path==='/api/v35/model-configs/cfg-1/confirm-coordinates'&&method==='POST'){
   const body=route.request().postDataJSON();state.confirmPosts.push(body);
   if(state.holdConfirm){state.holdConfirm=false;state.confirmHeld=true;await new Promise<void>(resolve=>{state.releaseConfirm=resolve})}
   if(state.failNextConfirm){state.failNextConfirm=false;return route.abort('failed')}
   state.model={...state.model,coordinate_validation:{status:'verified',reason:'已人工确认此真实样本的框位置；仅验证当前配置和样本，不代表模型整体准确率'}};
   return route.fulfill({json:state.model});
  }
  return route.fulfill({status:404,json:{detail:'unhandled '+method+' '+path}});
 });
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/ai-configuration');
 await expect(page.getByRole('button',{name:'测试与诊断',exact:true})).toBeVisible();
 await page.getByRole('button',{name:'测试与诊断',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:/模型测试与诊断/});
 await expect(dialog).toBeVisible();
 const image=dialog.locator('input[type=file]');
 const labels=dialog.getByLabel(/目标标签/);
 const operation=dialog.getByLabel(/本次验证能力/);
 const verify=dialog.getByRole('button',{name:'验证真实样本',exact:true});
 const confirmButton=dialog.getByRole('button',{name:'框位置正确，确认此配置',exact:true});
 const invalidation='样本、目标标签、验证能力或模型配置已改变；旧验证结果和确认资格已失效，请重新验证当前输入。';
 async function upload(name:'A'|'B'){
  await image.setInputFiles({name:`${name}.png`,mimeType:'image/png',buffer:bytes[name]});
 }
 return {state,info,dialog,image,labels,operation,verify,confirmButton,invalidation,upload};
}

test('AI diagnostics invalidates stale samples across file, labels, capabilities, local failure and confirms only revalidated B once',async({page},info)=>{
 const f=await openFixture(page,info);
 const {state,dialog,image,labels,operation,verify,confirmButton,invalidation}=f;
 await f.upload('A');await labels.fill('person');
 await verify.click();await expect.poll(()=>state.verifyPosts.length).toBe(1);
 await expect(confirmButton).toBeVisible();
 await expect(dialog.locator('img[alt="EXIF 校正后的真实样本"]')).toBeVisible();
 await expect(dialog.locator('.sample-box')).toHaveCount(1);
 const receiptA=state.verifyResults[0].result.coordinate_validation.receipt;
 await page.screenshot({path:info.outputPath('ai-diagnostics-A-verified-1440x900.png'),animations:'disabled'});
 await f.upload('B');
 await expect(confirmButton).toHaveCount(0);
 await expect(dialog.locator('.sample-stage')).toHaveCount(0);
 await expect(dialog.getByText(invalidation,{exact:true})).toBeVisible();
 expect(state.confirmPosts).toHaveLength(0);
 await f.upload('A');await labels.fill('person');await verify.click();
 await expect.poll(()=>state.verifyPosts.length).toBe(2);
 await expect(confirmButton).toBeVisible();
 await labels.fill('vehicle');
 await expect(confirmButton).toHaveCount(0);
 await expect(dialog.locator('.sample-stage')).toHaveCount(0);
 await expect(dialog.getByText(invalidation,{exact:true})).toBeVisible();
 expect(state.confirmPosts).toHaveLength(0);
 await verify.click();await expect.poll(()=>state.verifyPosts.length).toBe(3);
 await expect(confirmButton).toBeVisible();
 await labels.fill('');
 await expect(confirmButton).toHaveCount(0);
 await verify.click();
 await expect(dialog.getByRole('alert')).toContainText('请选择 10 MB 以内的真实样本图片并填写 1 至 100 个目标标签。');
 await expect(confirmButton).toHaveCount(0);
 await expect(dialog.locator('.sample-stage')).toHaveCount(0);
 expect(state.verifyPosts).toHaveLength(3);expect(state.confirmPosts).toHaveLength(0);
 await labels.fill('vehicle');await verify.click();
 await expect.poll(()=>state.verifyPosts.length).toBe(4);
 await expect(confirmButton).toBeVisible();
 await operation.selectOption('segment');
 await expect(confirmButton).toHaveCount(0);
 await expect(dialog.locator('.sample-stage')).toHaveCount(0);
 await expect(dialog.getByText(invalidation,{exact:true})).toBeVisible();
 await verify.click();await expect.poll(()=>state.verifyPosts.length).toBe(5);
 expect(state.verifyPosts.at(-1).operation).toBe('segment');
 await expect(confirmButton).toHaveCount(0);
 await expect(dialog.locator('.sample-stage')).toBeVisible();
 await operation.selectOption('matting');
 await expect(dialog.locator('.sample-stage')).toHaveCount(0);
 await expect(confirmButton).toHaveCount(0);
 expect(state.confirmPosts).toHaveLength(0);
 await operation.selectOption('detect');await labels.fill('vehicle');await f.upload('B');
 await verify.click();await expect.poll(()=>state.verifyPosts.length).toBe(6);
 await expect(confirmButton).toBeEnabled();
 const finalResult=state.verifyResults.at(-1);
 const expectedBody={receipt:finalResult.result.coordinate_validation.receipt,config_revision:'rev-1',sample_sha256:sha(bytes.B),positions_confirmed:true};
 expect(expectedBody.receipt).not.toBe(receiptA);
 await confirmButton.dblclick();
 await expect.poll(()=>state.confirmPosts.length).toBe(1);
 expect(state.confirmPosts[0]).toEqual(expectedBody);
 await expect(dialog.getByRole('button',{name:'已确认当前样本',exact:true})).toBeDisabled();
 await expect(dialog.getByRole('status').filter({hasText:'已收到当前样本与配置的坐标确认回执。'})).toBeVisible();
 await page.screenshot({path:info.outputPath('ai-diagnostics-B-confirmed-1440x900.png'),animations:'disabled'});
 await page.waitForTimeout(150);
 expect(state.confirmPosts).toHaveLength(1);
});

test('AI diagnostics rejects a previous revision late verify response and blocks blind confirmation after unknown network result',async({page},info)=>{
 const f=await openFixture(page,info);
 const {state,dialog,labels,verify,confirmButton}=f;
 state.holdNextModelsRead=true;
 await f.upload('A');await labels.fill('person');
 await verify.click();await expect.poll(()=>state.verifyPosts.length).toBe(1);
 await expect(confirmButton).toBeVisible();
 await expect.poll(()=>state.modelsHeld).toBe(true);
 state.holdNextVerify=true;
 await verify.click();
 await expect.poll(()=>state.verifyPosts.length).toBe(2);
 await expect.poll(()=>state.verifyHeld).toBe(true);
 await expect(confirmButton).toHaveCount(0);
 state.nextModelRevision='rev-2';
 state.releaseModels();
 await expect.poll(()=>state.model.coordinate_config_revision).toBe('rev-2');
 await expect(dialog.getByText(f.invalidation,{exact:true})).toBeVisible();
 state.releaseVerify();
 await page.waitForTimeout(200);
 await expect(dialog.locator('.sample-stage')).toHaveCount(0);
 await expect(confirmButton).toHaveCount(0);
 expect(state.confirmPosts).toHaveLength(0);
 expect(state.verifyResults.at(-1).result.coordinate_validation.config_revision).toBe('rev-1');
 await verify.click();await expect.poll(()=>state.verifyPosts.length).toBe(3);
 await expect(confirmButton).toBeEnabled();
 state.failNextConfirm=true;
 await confirmButton.click();
 await expect.poll(()=>state.confirmPosts.length).toBe(1);
 await expect(dialog.getByRole('alert')).toContainText('确认结果未取得。请刷新模型状态，必要时重新验证真实样本。');
 const blocked=dialog.getByRole('button',{name:'确认结果待核对，请重新验证',exact:true});
 await expect(blocked).toBeVisible();await expect(blocked).toBeDisabled();
 await page.waitForTimeout(300);
 expect(state.confirmPosts).toHaveLength(1);
 await page.screenshot({path:info.outputPath('ai-diagnostics-unknown-confirm-blocked-1440x900.png'),animations:'disabled'});
 await verify.click();await expect.poll(()=>state.verifyPosts.length).toBe(4);
 await expect(confirmButton).toBeEnabled();
 await confirmButton.click();await expect.poll(()=>state.confirmPosts.length).toBe(2);
 await expect(dialog.getByRole('button',{name:'已确认当前样本',exact:true})).toBeDisabled();
 for(const index of [0,1]){
  const receipt=state.verifyResults.at(index===0?-2:-1).result.coordinate_validation.receipt;
  expect(state.confirmPosts[index]).toEqual({receipt,config_revision:'rev-2',sample_sha256:sha(bytes.A),positions_confirmed:true});
 }
 expect(state.confirmPosts[1].receipt).not.toBe(state.confirmPosts[0].receipt);
});
