import {test,expect,type Page} from '@playwright/test';
import {mkdir} from 'node:fs/promises';
import {resolve} from 'node:path';

const evidenceDir=resolve('../artifacts/test-runs/clr4-train');
const actorKey=JSON.stringify(['local','测试']);
const receiptScope=JSON.stringify(['training-v2',actorKey,'p','a','','','','']);
const draftKey='native-training:'+JSON.stringify([receiptScope,'']);
const revision={repository_revision:1,annotation_revision:1,usage_revision:1,negative_pool_revision:1,negative_confirmation_revision:1};
const svg=(width:number,height:number,label:string)=>`<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}"><rect width="100%" height="100%" fill="#e5e7eb"/><text x="12" y="34" font-size="18" fill="#334155">${label}</text></svg>`;

const summary={...revision,requested_count:2,matched_count:2,eligible_count:2,pending_annotation_count:0,positive_label_codes:['smoke'],selection_validation:{...revision,requested_count:2,eligible_count:2,excluded_count:0,unknown_count:0}};
const seededTrain={ids:['img1','img2'],count:2,summary,revision};
type Fixture={optionsGate?:Promise<void>;assetGate?:Promise<void>;baseGate?:Promise<void>;benchmarkGate?:Promise<void>;benchmarkFailure?:boolean;benchmarkSuccess?:boolean;startFailure?:boolean;replaceOnRecovery?:string;replaceOnRelease?:string;recovery?:{get?:(n:number,taskId?:string)=>any;release?:(n:number)=>any};seedPending?:string;seedDraft?:any;rows?:any[];pagedRows?:Record<number,any[]>;realImages?:Record<string,string>;baseVersion?:string;inherited?:{imgsz?:number;precision?:string};asset?:Record<string,any>};

async function mountVue(page:Page,fixture:Fixture={}){
 let optionsCalls=0,posts=0,startBodies:any[]=[],recoveryGets=0,recoveryReleases=0,pageBodies:any[]=[],freezes=0,benchmarkCalls=0;
 const rows=fixture.rows||[
  {id:'img1',filename:'img1.jpg',width:320,height:200,thumbnail_url:'/api/v62/projects/p/training-materials/img1/thumbnail',annotation_state:'annotated',box_count:2,selectable:true,labels:['smoke']},
  {id:'img2',filename:'long-file-name-for-material-card-layout-check.jpg',width:200,height:320,thumbnail_url:'/api/v62/projects/p/training-materials/img2/thumbnail',annotation_state:'confirmed_empty',box_count:0,selectable:true,labels:['fire']},
 ];
 const inheritedVersion=fixture.baseVersion?{id:fixture.baseVersion,version_name:'隔离历史版本',training_status:'succeeded',artifact_verified:true,trainable:true,training_lineage:{parameters:{actual:{effective_precision:fixture.inherited?.precision||'fp32',imgsz:fixture.inherited?.imgsz||800}}}}:null;
 const asset={id:'a',name:'CL-R4 专用训练算法名称布局验证',algorithm_type:'yolo_ultralytics',source_type:'local',versions:inheritedVersion?[inheritedVersion]:[],current_version_id:fixture.baseVersion||'',...(fixture.asset||{})};
 await page.route('**/app/**',route=>{
  const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',async route=>{
  const req=route.request(),url=new URL(req.url()),path=url.pathname,data=req.postDataJSON?.();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'测试'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'CL-R4 隔离项目'}]});
  if(path==='/api/v12/projects/p/algorithms/a'){
   if(fixture.assetGate)await fixture.assetGate;
   return route.fulfill({json:{ok:true,algorithm:asset}});
  }
  if(path.endsWith('/base-resolution')){
   if(fixture.baseGate)await fixture.baseGate;
   const versionId=fixture.baseVersion||'';
   return route.fulfill({json:{ok:true,project_id:'p',algorithm_id:'a',latest_version:versionId?{id:versionId,version_name:'隔离历史版本'}:null,latest_trainable_version:versionId?{id:versionId,version_name:'隔离历史版本'}:null,effective_base_version:versionId?{id:versionId}:null,blocked_reason:versionId?'':'NO_HISTORY',latest_block_detail:'',unorderable_version_ids:[],version_count:versionId?1:0,creation_base:{allowed:true,version_id:versionId,code:'',message:'',solution:''}}});
  }
  if(path.endsWith('/pretrained-bases'))return route.fulfill({json:{ok:true,items:[]}});
  if(path.endsWith('/benchmark-reuse')){
   benchmarkCalls++;
   if(fixture.benchmarkGate)await fixture.benchmarkGate;
   if(fixture.benchmarkFailure&&benchmarkCalls===1)return route.fulfill({status:503,json:{detail:'隔离基准服务暂不可用'}});
   return route.fulfill({json:fixture.benchmarkSuccess?{available:true,reason:'可复用当前固定 Test 基准',source_version_id:'ver-1',test_image_count:12}:{available:false,reason:'首次训练无历史基准'}});
  }
  if(path==='/api/training_options'){
   optionsCalls++;
   if(fixture.optionsGate)await fixture.optionsGate;
   return route.fulfill({json:{targets:[{id:'cpu',name:'隔离CPU',type:'local',framework:'ultralytics',status:'ready',algorithms:[{key:'yolo_detect',name:'Ultralytics Detect',base_model:'yolo11n.pt',default_epochs:150,default_imgsz:640,default_batch:8}],base_models:[{value:'yolo11n.pt',model_status:'FOUND',trainable:true,public_mother_eligible:true,source:'upload'}]}],
    training_presets:{revision:'clr4-preset-1',modes:{quick:{first:{epochs:12,imgsz:544},iteration:{epochs:7,imgsz:576}}}}}});
  }
  if(path==='/api/v62/training-devices')return route.fulfill({json:{ok:true,recommended:'cpu',options:[{id:'auto',label:'自动',available:true},{id:'cpu',label:'隔离CPU',available:true}]}});
  if(path==='/api/system/recommendation')return route.fulfill({json:{device:'cpu',batch:1,workers:0}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.615'}});
  if(path==='/api/v12/projects/p/labels')return route.fulfill({json:{items:[{code:'smoke',display_name:'烟雾'},{code:'fire',display_name:'火焰'},{code:'defect',display_name:'缺陷'}]}});
  if(path.endsWith('/thumbnail')||path.endsWith('/content')){
   if(fixture.realImages){
    const parts=path.split('/').filter(Boolean);
    const id=decodeURIComponent(parts[parts.length-2]||'');
    const file=fixture.realImages[id];
    if(file==='broken')return route.fulfill({status:404,json:{detail:'thumbnail not found'}});
    if(file)return route.fulfill({path:resolve('tests/fixtures',file),contentType:'image/jpeg'});
   }
   if(path.endsWith('/thumbnail'))return route.fulfill({body:svg(320,200,'thumb'),contentType:'image/svg+xml'});
   return route.fulfill({status:404,json:{detail:'content not found'}});
  }
  if(path.endsWith('/transfer-plan'))return route.fulfill({json:{ok:true,preview:{resolved_strategy:'mapped_transfer',requested_strategy:'auto',explanation:'',mapped_class_count:0,new_class_count:1,plan_digest:'clr4-plan',source:{label:'母模型',asset_id:'pt-fixture',nc:2},target:{nc:1},classes:[{target_class_id:0,target_code:'smoke',target_output_name:'smoke',source_class_id:null,source_name:null,status:'newly_initialized',decision:'unmatched'}],source_classes:[{class_id:0,name:'smoke'}]}}});
  if(path.endsWith('/revision'))return route.fulfill({json:revision});
  if(path.endsWith('/page')||path.endsWith('/role-page')){
   pageBodies.push(data||{});
   if(data?.query==='failed read')return route.fulfill({status:503,json:{detail:'隔离素材读取失败'}});
   if(fixture.pagedRows){
    const pageNo=Number(data?.page||1);
    const pageRows=fixture.pagedRows[pageNo]||[];
    const total=Object.values(fixture.pagedRows).reduce((sum,list)=>sum+list.length,0);
    return route.fulfill({json:{...revision,items:pageRows,page:pageNo,page_size:40,has_next:Boolean(fixture.pagedRows[pageNo+1]?.length),total}});
   }
   return route.fulfill({json:{...revision,items:rows,page:1,page_size:40,has_next:false,total:rows.length}});
  }
  if(path.endsWith('/selection-reference')){
   freezes++;
   return route.fulfill({json:{selection_ref:'clr4-ref-'+freezes,count:data?.labels?.length?2:rows.length,role:'train'}});
  }
  if(path.endsWith('/selection-summary')){
   const count=data?.image_ids?.length||Number(data?.train_selection_ref?2:0)||2;
   return route.fulfill({json:{...revision,requested_count:count,matched_count:count,eligible_count:count,pending_annotation_count:0,positive_label_codes:['smoke'],selection_reference:Boolean(data?.train_selection_ref||data?.test_selection_ref),selection_validation:{...revision,requested_count:count,eligible_count:count,excluded_count:0,unknown_count:0}}});
  }
  if(path.endsWith('/selection-membership'))return route.fulfill({json:{items:data?.image_ids||[]}});
  if(path.endsWith('/compatibility'))return route.fulfill({json:{compatible:true,issue_count:0,issue_counts:{},material_revision:1,annotation_revision:1}});
  if(path.endsWith('/train/start')){
   posts++;startBodies.push(data);
   if(fixture.startFailure)return route.fulfill({status:503,json:{detail:'训练创建网关响应丢失'}});
   return route.fulfill({status:202,json:{ok:true,task:{task_id:data.task_id,project_id:'p',kind:'TRAINING',task_type:'TRAINING',status:'QUEUED',algorithm_id:'a'}}});
  }
  if(path.includes('/training-create-recovery/')){
   const taskId=path.split('/').pop()||'';
   if(path.endsWith('/release')){
    recoveryReleases++;
    const value=fixture.recovery?.release?.(recoveryReleases)??{ok:true,project_id:'p',algorithm_id:'a',task_id:taskId,state:'released',can_clear_pending:true,reuse_task_id:false,message:'原创建身份已退役，可以重新创建训练任务'};
    if(fixture.replaceOnRelease){
     await page.evaluate(([key,taskId])=>sessionStorage.setItem(key,JSON.stringify({projectId:'p',algorithmId:'a',taskId})),['training-create-pending:'+receiptScope,fixture.replaceOnRelease]);
    }
    if(value instanceof Error)throw value;
    if(value?.abort)return route.abort('connectionreset');
    return route.fulfill({json:value});
   }
   recoveryGets++;
   if(fixture.replaceOnRecovery){
    await page.evaluate(([key,taskId])=>sessionStorage.setItem(key,JSON.stringify({projectId:'p',algorithmId:'a',taskId})),['training-create-pending:'+receiptScope,fixture.replaceOnRecovery]);
   }
   const value=await Promise.resolve(fixture.recovery?.get?.(recoveryGets,taskId)??{ok:true,project_id:'p',algorithm_id:'a',task_id:taskId,state:'not_created',can_clear_pending:false,release_required:true,reuse_task_id:false,message:'后端未发现原任务，但必须先完成未创建身份解除'});
   if(value instanceof Error)throw value;
   return route.fulfill({status:value?.status||200,json:value?.body??value});
  }
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 if(fixture.seedPending){
  await page.addInitScript(([key,value])=>sessionStorage.setItem(key,value),['training-create-pending:'+receiptScope,JSON.stringify({projectId:'p',algorithmId:'a',taskId:fixture.seedPending})]);
 }
 if(fixture.seedDraft){
  const key='native-training:'+JSON.stringify([receiptScope,fixture.baseVersion||'']);
  await page.addInitScript(([key,value])=>{if(!sessionStorage.getItem(key))sessionStorage.setItem(key,value)},[key,JSON.stringify(fixture.seedDraft)]);
 }
 return {
  get optionsCalls(){return optionsCalls},get posts(){return posts},get startBodies(){return startBodies},get pageBodies(){return pageBodies},
  get recoveryGets(){return recoveryGets},get recoveryReleases(){return recoveryReleases},
 };
}

test.beforeAll(async()=>{await mkdir(evidenceDir,{recursive:true});});

test('CL-R4 TRAIN-T01/T02/T03/T06/T09/T10/T76 dialog opens before slow regions and protects pending receipt',async({page},info)=>{
 let releaseOptions!:()=>void;const optionsGate=new Promise<void>(resolve=>{releaseOptions=resolve});
 let releaseAsset!:()=>void;const assetGate=new Promise<void>(resolve=>{releaseAsset=resolve});
 const f=await mountVue(page,{optionsGate,assetGate});
 await page.goto('/app/#/projects/p/training/create?algorithm=a&dialog=1');
 const dialog=page.getByRole('dialog',{name:'创建训练任务',exact:true});
 await expect(dialog).toBeVisible();
 await expect(dialog.getByRole('region',{name:'模型与训练资源'})).toBeVisible();
 await expect(dialog.locator('[data-region="resources"]')).toContainText('正在读取训练资源');
 await expect(dialog.locator('[data-region="asset"]')).toContainText('正在读取算法身份');
 await expect(dialog.getByText('暂无可用母模型，请先登记并完成安全校验与来源核对。')).toHaveCount(0);
 await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('待确认');
 await expect(dialog.locator('[data-mode="full"]')).toContainText('读取中');
 await expect(dialog.getByRole('complementary',{name:'训练摘要'})).toContainText('正在读取训练配置');
 await expect(dialog.getByRole('complementary',{name:'训练摘要'})).not.toContainText('队列优先级');
 await expect(dialog.getByRole('button',{name:'下一步',exact:true})).toBeVisible();
 await expect(dialog.getByRole('button',{name:'下一步',exact:true})).toBeDisabled();
 await page.screenshot({path:resolve('../artifacts/test-runs/clr4-train/vue-clr4-01-loading-partial.png'),animations:'disabled'});
 await expect(dialog.getByRole('button',{name:'取消',exact:true})).toBeEnabled();
 expect(f.posts).toBe(0);
 releaseAsset();releaseOptions();
 await expect(dialog.getByRole('region',{name:'模型与训练资源'})).toContainText('隔离CPU');
 await expect(dialog.locator('.training-identity')).toContainText('CL-R4 专用训练算法名称布局验证');
 expect(f.optionsCalls).toBe(1);
 await page.screenshot({path:resolve('../artifacts/test-runs/clr4-train/vue-clr4-02-loaded.png'),animations:'disabled'});
});

test('CL-R4 TRAIN-T05/T08 optional benchmark failure stays local, retries, and keeps user edits',async({page})=>{
 let releaseBenchmark!:()=>void;const benchmarkGate=new Promise<void>(resolve=>{releaseBenchmark=resolve});
 const f=await mountVue(page,{benchmarkGate,benchmarkFailure:true,benchmarkSuccess:true});
 await page.goto('/app/#/projects/p/training/create?algorithm=a&dialog=1');
 const dialog=page.getByRole('dialog',{name:'创建训练任务',exact:true});
 await expect(dialog.getByRole('region',{name:'模型与训练资源'})).toContainText('隔离CPU');
 await dialog.getByRole('button',{name:'2 训练方案',exact:true}).click();
 await expect(dialog.locator('[data-region="benchmark"]')).toContainText('正在读取固定 Test 基准');
 const priority=dialog.locator('.el-form-item').filter({hasText:'队列优先级'}).getByRole('spinbutton');
 await priority.fill('51');
 await priority.press('Tab');
 await expect(dialog.locator('[data-mode="quick"]')).toBeEnabled();
 releaseBenchmark();
 await expect(dialog.locator('[data-region="benchmark"]')).toContainText('隔离基准服务暂不可用');
 await expect(priority).toHaveValue('51');
 await expect(dialog.getByRole('button',{name:'下一步',exact:true})).toBeEnabled();
 await dialog.locator('[data-region="benchmark"]').getByRole('button').click();
 await expect(dialog.locator('[data-region="benchmark"]')).toHaveCount(0);
 await expect(dialog.getByRole('checkbox',{name:/复用当前版本基准 Test/})).toBeEnabled();
 await expect(priority).toHaveValue('51');
 await dialog.locator('[data-mode="quick"]').click();
 await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('544 px');
 await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('训练方案');
 await dialog.getByRole('button',{name:'3 确认创建',exact:true}).click();
 await expect(dialog.getByRole('button',{name:'核验并创建训练',exact:true})).toBeEnabled();
 expect(f.posts).toBe(0);
});

test('CL-R4 TRAIN-T01/T06 closing an initializing dialog aborts late reads and stays closed',async({page})=>{
 let releaseOptions!:()=>void;const optionsGate=new Promise<void>(resolve=>{releaseOptions=resolve});
 await mountVue(page,{optionsGate});
 await page.goto('/app/#/projects/p/training/create?algorithm=a&dialog=1');
 const dialog=page.getByRole('dialog',{name:'创建训练任务',exact:true});
 await expect(dialog).toBeVisible();
 await expect(dialog.locator('[data-region="resources"]')).toContainText('正在读取训练资源');
 await dialog.getByRole('button',{name:'取消',exact:true}).click();
 await expect(dialog).toBeHidden();
 releaseOptions();
 await page.waitForTimeout(150);
 await expect(dialog).toHaveCount(0);
});

test('CL-R4 TRAIN-T11/T12/T13/T14/T15/T16/T17/T18/T19/T21 material actions, cards and flat multi-label filtering',async({page},info)=>{
 const f=await mountVue(page);
 await page.goto('/app/#/projects/p/training/create?algorithm=a&dialog=1');
 const dialog=page.getByRole('dialog',{name:'创建训练任务',exact:true});
 const trainButton=dialog.getByRole('button',{name:/选择训练素材.*正样本组/});
 await expect(trainButton).toBeVisible();
 await expect(dialog.getByRole('button',{name:/上一版本训练素材/})).toHaveCount(0);
 await expect(dialog.getByRole('button',{name:/从公共池添加负样本/})).toBeVisible();
 const picker=page.locator('.training-materials');
 await dialog.getByRole('button',{name:/从公共池添加负样本/}).click();
 await expect(picker).toBeVisible();
 await expect(picker.getByRole('button',{name:'取消',exact:true})).toBeVisible();
 await page.screenshot({path:resolve('../artifacts/test-runs/clr4-train/vue-clr4-03-public-negative-action-picker.png'),animations:'disabled'});
 await picker.getByRole('button',{name:'取消',exact:true}).click();
 await expect(picker).toBeHidden();
 await trainButton.click();
 await expect(picker).toBeVisible();
 const labels=picker.locator('.training-label-filter');
 await expect(labels).toBeVisible();
 await labels.locator('[data-label="smoke"]').click();
 await expect.poll(()=>f.pageBodies.at(-1)?.labels).toEqual(['smoke']);
 await labels.locator('[data-label="fire"]').click();
 await labels.locator('[data-label="defect"]').click();
 await expect.poll(()=>f.pageBodies.at(-1)?.labels).toEqual(['smoke','fire','defect']);
 await expect(labels).toBeVisible();
 await expect(labels.locator('[data-label="smoke"]')).toHaveAttribute('aria-pressed','true');
 await expect(labels.locator('[data-label="fire"]')).toHaveAttribute('aria-pressed','true');
 await expect(labels.locator('[data-label="defect"]')).toHaveAttribute('aria-pressed','true');
 const cards=picker.locator('.training-material-gallery article');
 await expect(cards).toHaveCount(2);
 await expect(cards.first().getByRole('img')).toHaveJSProperty('naturalWidth',320);
 await expect(cards.first()).toContainText('烟雾');
 const firstCheckbox=picker.getByRole('checkbox',{name:'选择 img1.jpg',exact:true});
 await cards.first().locator('label.el-checkbox').click();
 await expect(cards.first()).toHaveClass(/chosen/);
 await expect(firstCheckbox).toBeChecked();
 await cards.first().getByRole('button',{name:'预览 img1.jpg'}).click();
 const preview=page.getByRole('dialog',{name:'查看素材',exact:true});
 await expect(preview).toBeVisible();
 await expect(firstCheckbox).toBeChecked();
 await page.keyboard.press('Escape');
 await expect(preview).toBeHidden();
 await expect(firstCheckbox).toBeChecked();
 await page.screenshot({path:resolve('../artifacts/test-runs/clr4-train/vue-clr4-04-material-cards-labels.png'),animations:'disabled'});
 await labels.getByRole('button',{name:'清空标签'}).click();
 await expect.poll(()=>f.pageBodies.at(-1)?.labels).toEqual([]);
 await expect(firstCheckbox).toBeChecked();
 await picker.getByRole('button',{name:'确认选择',exact:true}).click();
 await expect(picker).toBeHidden();
 await expect(trainButton).toContainText('1 张');
 await expect(dialog.getByLabel('训练素材数量汇总')).toContainText('正样本 1 张');
});

test('CL-R4 TRAIN-T78 real local images show cards, labels, preview, failure and pagination',async({page})=>{
 const page1=[
  {id:'landscape',filename:'landscape-field.jpg',width:512,height:320,thumbnail_url:'/api/v62/projects/p/training-materials/landscape/thumbnail',content_url:'/api/v61/projects/p/materials/landscape/content',annotation_state:'annotated',box_count:2,selectable:true,labels:['smoke','fire']},
  {id:'portrait',filename:'portrait-person.jpg',width:320,height:512,thumbnail_url:'/api/v62/projects/p/training-materials/portrait/thumbnail',content_url:'/api/v61/projects/p/materials/portrait/content',annotation_state:'confirmed_empty',box_count:0,selectable:true,labels:['fire']},
  {id:'square',filename:'square-detail.jpg',width:320,height:320,thumbnail_url:'/api/v62/projects/p/training-materials/square/thumbnail',content_url:'/api/v61/projects/p/materials/square/content',annotation_state:'annotated',box_count:1,selectable:true,labels:['smoke','defect']},
  {id:'longname',filename:'very-long-material-filename-for-card-layout-check-and-tooltip-without-any-production-data.jpg',width:512,height:320,thumbnail_url:'/api/v62/projects/p/training-materials/longname/thumbnail',content_url:'/api/v61/projects/p/materials/longname/content',annotation_state:'unannotated',box_count:0,selectable:true,labels:['smoke']},
  {id:'broken',filename:'broken-thumbnail.jpg',width:512,height:320,thumbnail_url:'/api/v62/projects/p/training-materials/broken/thumbnail',content_url:'/api/v61/projects/p/materials/broken/content',annotation_state:'annotated',box_count:1,selectable:true,labels:['smoke','fire']},
  {id:'landscape2',filename:'landscape-second-row.jpg',width:512,height:320,thumbnail_url:'/api/v62/projects/p/training-materials/landscape2/thumbnail',content_url:'/api/v61/projects/p/materials/landscape2/content',annotation_state:'annotated',box_count:1,selectable:true,labels:['smoke']},
  {id:'portrait2',filename:'portrait-second-row.jpg',width:320,height:512,thumbnail_url:'/api/v62/projects/p/training-materials/portrait2/thumbnail',content_url:'/api/v61/projects/p/materials/portrait2/content',annotation_state:'annotated',box_count:1,selectable:true,labels:['fire']},
  {id:'square2',filename:'square-second-row.jpg',width:320,height:320,thumbnail_url:'/api/v62/projects/p/training-materials/square2/thumbnail',content_url:'/api/v61/projects/p/materials/square2/content',annotation_state:'confirmed_empty',box_count:0,selectable:true,labels:['defect']},
 ];
 const page2=[
  {id:'page2a',filename:'portrait-page-two.jpg',width:320,height:512,thumbnail_url:'/api/v62/projects/p/training-materials/page2a/thumbnail',content_url:'/api/v61/projects/p/materials/page2a/content',annotation_state:'annotated',box_count:1,selectable:true,labels:['smoke']},
  {id:'page2b',filename:'square-page-two.jpg',width:320,height:320,thumbnail_url:'/api/v62/projects/p/training-materials/page2b/thumbnail',content_url:'/api/v61/projects/p/materials/page2b/content',annotation_state:'annotated',box_count:1,selectable:true,labels:['fire']},
 ];
 const realImages:Record<string,string>={
  landscape:'clr4-material-landscape.jpg',landscape2:'clr4-material-landscape.jpg',longname:'clr4-material-landscape.jpg',
  portrait:'clr4-material-portrait.jpg',portrait2:'clr4-material-portrait.jpg',page2a:'clr4-material-portrait.jpg',
  square:'clr4-material-square.jpg',square2:'clr4-material-square.jpg',page2b:'clr4-material-square.jpg',broken:'broken',
 };
 const f=await mountVue(page,{pagedRows:{1:page1,2:page2},realImages});
 await page.goto('/app/#/projects/p/training/create?algorithm=a&dialog=1');
 const dialog=page.getByRole('dialog',{name:'创建训练任务',exact:true});
 await dialog.getByRole('button',{name:/选择训练素材.*正样本组/}).click();
 const picker=page.locator('.training-materials');
 await expect(picker).toBeVisible();
 const cards=picker.locator('.training-material-gallery article');
 await expect(cards).toHaveCount(8);
 await expect(cards.nth(0).getByRole('img')).toHaveJSProperty('naturalWidth',512);
 await expect(cards.nth(0).getByRole('img')).toHaveJSProperty('naturalHeight',320);
 await expect(cards.nth(1).getByRole('img')).toHaveJSProperty('naturalWidth',320);
 await expect(cards.nth(1).getByRole('img')).toHaveJSProperty('naturalHeight',512);
 await expect(cards.nth(2).getByRole('img')).toHaveJSProperty('naturalWidth',320);
 await expect(cards.nth(2).getByRole('img')).toHaveJSProperty('naturalHeight',320);
 await expect(cards.nth(3).locator('strong')).toHaveAttribute('title','very-long-material-filename-for-card-layout-check-and-tooltip-without-any-production-data.jpg');
 await expect(cards.nth(4)).toContainText('图片读取失败');
 await expect(cards.nth(4).getByRole('button',{name:'重试图片',exact:true})).toBeVisible();
 const labels=picker.locator('.training-label-filter');
 for(const code of ['smoke','fire','defect'])await labels.locator(`[data-label="${code}"]`).click();
 await expect.poll(()=>f.pageBodies.at(-1)?.labels).toEqual(['smoke','fire','defect']);
 await expect(labels).toBeVisible();
 const landscapeCheckbox=picker.getByRole('checkbox',{name:'选择 landscape-field.jpg',exact:true});
 await cards.first().locator('label.el-checkbox').click();
 await expect(cards.first()).toHaveClass(/chosen/);
 await expect(landscapeCheckbox).toBeChecked();
 await cards.first().getByRole('button',{name:'预览 landscape-field.jpg',exact:true}).click();
 const preview=page.getByRole('dialog',{name:'查看素材',exact:true});
 await expect(preview).toBeVisible();
 await expect(preview.locator('img')).toHaveJSProperty('naturalWidth',512);
 await page.keyboard.press('Escape');
 await expect(preview).toBeHidden();
 await expect(landscapeCheckbox).toBeChecked();
 const confirm=picker.getByRole('button',{name:'确认选择',exact:true});
 await expect(confirm).toBeInViewport();
 await page.screenshot({path:resolve('../artifacts/test-runs/clr4-train/vue-clr4-13-real-material-cards.png'),animations:'disabled'});
 await cards.nth(7).scrollIntoViewIfNeeded();
 await expect(cards.nth(7)).toBeVisible();
 await expect(cards.nth(7).getByRole('img')).toHaveJSProperty('naturalWidth',320);
 await page.screenshot({path:resolve('../artifacts/test-runs/clr4-train/vue-clr4-13b-real-material-cards-second-row.png'),animations:'disabled'});
 await picker.getByRole('button',{name:'下一页',exact:true}).click();
 await expect(picker.getByText('portrait-page-two.jpg',{exact:true})).toBeVisible();
 await expect(picker.locator('.training-material-gallery article')).toHaveCount(2);
 await picker.getByRole('button',{name:'上一页',exact:true}).click();
 await expect(picker.getByText('landscape-field.jpg',{exact:true})).toBeVisible();
 await expect(landscapeCheckbox).toBeChecked();
});

test('CL-R4 TRAIN-T89 ordinary train material cards locate train-gate-0.png and freeze filtered selection',async({page})=>{
 const rows=[
  {id:'gate0',filename:'train-gate-0.png',width:320,height:200,thumbnail_url:'/api/v62/projects/p/training-materials/gate0/thumbnail',annotation_state:'annotated',box_count:1,selectable:true,labels:['smoke']},
  {id:'gate1',filename:'train-gate-1.png',width:200,height:320,thumbnail_url:'/api/v62/projects/p/training-materials/gate1/thumbnail',annotation_state:'annotated',box_count:1,selectable:true,labels:['smoke']},
 ];
 const f=await mountVue(page,{rows});
 await page.goto('/app/#/projects/p/training/create?algorithm=a&dialog=1');
 const dialog=page.getByRole('dialog',{name:'创建训练任务',exact:true});
 await dialog.getByRole('button',{name:/选择训练素材.*正样本组/}).click();
 const picker=page.locator('.training-materials');
 await expect(picker).toBeVisible();
 await picker.getByRole('textbox',{name:'图片名称',exact:true}).fill('train-gate');
 await picker.getByRole('button',{name:'搜索',exact:true}).click();
 await expect.poll(()=>f.pageBodies.at(-1)?.query).toBe('train-gate');
 const targetCheckbox=picker.getByRole('checkbox',{name:'选择 train-gate-0.png',exact:true});
 await expect(targetCheckbox).toBeEnabled();
 const targetCard=picker.locator('.training-material-gallery article').filter({
  has: page.getByRole('checkbox',{name:'选择 train-gate-0.png',exact:true}),
 });
 await expect(targetCard).toBeVisible();
 await expect(targetCard).toContainText('train-gate-0.png');
 await picker.getByRole('button',{name:'冻结全部筛选结果',exact:true}).click();
 await expect(picker.locator('.frozen-range')).toContainText('已冻结 2 张');
 await picker.getByRole('button',{name:'确认选择',exact:true}).click();
 await expect(picker).toBeHidden();
 await expect(dialog.getByRole('button',{name:/正样本组 2 张/})).toBeVisible();
});

test('CL-R4 FINAL-02 advanced parameter outer summary is unique and nested parameter source stays independent',async({page})=>{
 const seed={
  draft:{algorithmId:'a',trainingMode:'custom',history_policy:'new_for_algorithm',materialIds:['img1','img2'],newLabelCodes:['smoke'],config:{model:'yolo11n.pt'},resource:{strategy:'manual',batch:8,workers:2,cache:false,device:'cpu'}},
  train:seededTrain,positive:{ids:['img1','img2'],count:2},negative:{ids:[],count:0},test:{ids:[],count:0},
 };
 const f=await mountVue(page,{seedDraft:seed});
 await page.goto('/app/#/projects/p/training/create?algorithm=a&dialog=1');
 let dialog=page.getByRole('dialog',{name:'创建训练任务',exact:true});
 await dialog.getByRole('button',{name:'2 训练方案',exact:true}).click();
 const outerSummary=dialog.locator('details.training-advanced > summary').filter({hasText:'高级参数'});
 await expect(outerSummary).toHaveCount(1);
 const outer=outerSummary.locator('..');
 await expect(outer).not.toHaveAttribute('open','');
 await outerSummary.click();
 await expect(outer).toHaveAttribute('open','');
 const source=dialog.locator('details.parameter-source-details');
 await expect(source).toHaveCount(1);
 const sourceSummary=source.locator(':scope > summary');
 await expect(sourceSummary).toContainText('参数来源');
 await expect(source).not.toHaveAttribute('open','');
 await sourceSummary.click();
 await expect(source).toHaveAttribute('open','');
 await expect(source.locator('.parameter-sources')).toContainText('图像尺寸');
 await sourceSummary.click();
 await expect(source).not.toHaveAttribute('open','');
 await expect(outer).toHaveAttribute('open','');
 const batch=outer.locator('.el-form-item').filter({has:page.getByText('Batch',{exact:true})}).getByRole('spinbutton');
 await batch.fill('1');
 await batch.press('Tab');
 await expect(batch).toHaveValue('1');
 await expect.poll(()=>page.evaluate(key=>sessionStorage.getItem(key),draftKey)).toContain('"batch":1');
 await page.reload();
 dialog=page.getByRole('dialog',{name:'创建训练任务',exact:true});
 await expect(dialog).toBeVisible();
 await dialog.getByRole('button',{name:'2 训练方案',exact:true}).click();
 const restoredSummary=dialog.locator('details.training-advanced > summary').filter({hasText:'高级参数'});
 await expect(restoredSummary).toHaveCount(1);
 const restored=restoredSummary.locator('..');
 if(!(await restored.evaluate(node=>node.open)))await restoredSummary.click();
 await expect(restored).toHaveAttribute('open','');
 const restoredBatch=restored.locator('.el-form-item').filter({has:page.getByText('Batch',{exact:true})}).getByRole('spinbutton');
 await expect(restoredBatch).toHaveValue('1');
});

test('CL-R4 TRAIN-T26/T29/T30/T33/T39/T41/T42/T44/T45/T46/T79 modes, manual 640 consistency and final confirmation',async({page},info)=>{
 const f=await mountVue(page,{seedDraft:{
  draft:{algorithmId:'a',trainingMode:'full',history_policy:'new_for_algorithm',materialIds:['img1','img2'],newLabelCodes:['smoke'],config:{model:'yolo11n.pt',imgsz:640},imgszSource:'user',resource:{device:'cpu'}},
  train:seededTrain,positive:{ids:['img1','img2'],count:2},negative:{ids:[],count:0},test:{ids:[],count:0},
 }});
 await page.goto('/app/#/projects/p/training/create?algorithm=a&dialog=1');
 const dialog=page.getByRole('dialog',{name:'创建训练任务',exact:true});
 await dialog.getByRole('button',{name:'2 训练方案',exact:true}).click();
 await expect(dialog.locator('[data-mode="full"]')).toBeVisible();
 for(const mode of ['quick','full','complex','custom'])await expect(dialog.locator(`[data-mode="${mode}"]`)).toBeVisible();
 await expect(dialog.locator('[data-mode="quick"]')).toContainText('Epochs 12');
 await expect(dialog.locator('[data-mode="quick"]')).toContainText('图像尺寸 544');
 await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('640 px');
 await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('用户设置');
 await page.screenshot({path:resolve('../artifacts/test-runs/clr4-train/vue-clr4-05-mode-cards-params.png'),animations:'disabled'});
 await dialog.locator('.training-key-params').scrollIntoViewIfNeeded();
 await page.screenshot({path:resolve('../artifacts/test-runs/clr4-train/vue-clr4-05b-key-params.png'),animations:'disabled'});
 // manual 640 survives switching to quick/full; reset follows the active preset
 await dialog.locator('[data-mode="quick"]').click();
 await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('640 px');
 await expect(dialog.locator('[data-param="Epochs"]')).toContainText('12');
 await dialog.locator('[data-param="图像尺寸"]').getByRole('button',{name:'恢复默认'}).click();
 await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('544 px');
 await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('训练方案');
 await dialog.locator('[data-mode="custom"]').click();
 const sizeInput=dialog.locator('.imgsz-field input').first();
 await sizeInput.fill('640');
 await sizeInput.blur();
 await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('640 px');
 await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('用户设置');
 await dialog.locator('[data-mode="full"]').click();
 await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('640 px');
 await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('用户设置');
 await expect(dialog.locator('[data-mode="full"]')).toContainText('默认 800 · 本次 640（手动）');
 await expect(dialog.locator('[data-mode="custom"]')).toContainText('自行调整训练参数');
 await expect(dialog.locator('[data-mode="custom"]')).not.toContainText('按现行合同');
 // step 3 final confirmation: no POST before explicit confirm, cancel keeps draft
 await dialog.getByRole('button',{name:'3 确认创建',exact:true}).click();
 const submit=dialog.getByRole('button',{name:'核验并创建训练',exact:true});
 await submit.click();
 const confirmation=page.getByRole('dialog',{name:'确认本次训练',exact:true});
 await expect(confirmation).toBeVisible();
 await expect(confirmation).toContainText('640 px（用户设置）');
 await expect(confirmation).toContainText('CL-R4 隔离项目');
 for(const group of ['算法与训练基座','素材与划分','训练参数','算力与自动转换'])await expect(confirmation.getByRole('heading',{name:group,exact:true})).toBeVisible();
 await expect(confirmation).toContainText('Epochs');
 await expect(confirmation).toContainText('素材冻结引用');
 await expect(confirmation).toContainText('实际运行设备、Worker 分配及数据划分以任务核验结果为准。');
 await expect(confirmation).not.toContainText('此处不会提前宣称训练成功');
 expect(f.posts).toBe(0);
 await page.screenshot({path:resolve('../artifacts/test-runs/clr4-train/vue-clr4-06-final-confirmation.png'),animations:'disabled'});
 await confirmation.locator('.training-confirm-content').evaluate(el=>{el.scrollTop=el.scrollHeight});
 await page.screenshot({path:resolve('../artifacts/test-runs/clr4-train/vue-clr4-06b-final-confirmation-compute.png'),animations:'disabled'});
 await confirmation.getByRole('button',{name:'返回修改',exact:true}).click();
 await expect(confirmation).toBeHidden();
 expect(f.posts).toBe(0);
 // T45: changing the draft after the first confirmation requires a fresh confirmation.
 await dialog.getByRole('button',{name:'2 训练方案',exact:true}).click();
 const priority=dialog.locator('.el-form-item').filter({hasText:'队列优先级'}).getByRole('spinbutton');
 await priority.fill('51');
 await priority.press('Tab');
 await dialog.getByRole('button',{name:'3 确认创建',exact:true}).click();
 // Re-open, verify changed priority, then double click confirm: only one POST with explicit 640
 await submit.click();
 await expect(confirmation).toBeVisible();
 await expect(confirmation.locator('dt').filter({hasText:'队列优先级'}).locator('xpath=following-sibling::dd[1]')).toContainText('51');
 expect(f.posts).toBe(0);
 const confirm=confirmation.getByRole('button',{name:'确认核验并创建',exact:true});
 await confirm.click();
 await confirm.click({force:true}).catch(()=>undefined);
 await expect.poll(()=>f.posts).toBe(1);
 expect(f.startBodies).toHaveLength(1);
 expect(f.startBodies[0].imgsz).toBe(640);
 expect(f.startBodies[0].training_mode).toBe('full');
 expect(f.startBodies[0].queue_priority).toBe(51);
});

test('CL-R4 TRAIN-T62/T77 inherited 800 stays consistent across modes, confirmation and payload',async({page},info)=>{
 const inheritedSeed={
  draft:{algorithmId:'a',baseVersionId:'prior',trainingMode:'quick',history_policy:'new_for_algorithm',materialIds:['img1','img2'],newLabelCodes:['smoke'],config:{model:'yolo11n.pt'},resource:{device:'cpu'}},
  train:seededTrain,positive:{ids:['img1','img2'],count:2},negative:{ids:[],count:0},test:{ids:[],count:0},
 };
 const f=await mountVue(page,{baseVersion:'prior',inherited:{imgsz:800,precision:'fp32'},seedDraft:inheritedSeed});
 await page.goto('/app/#/projects/p/training/create?algorithm=a&dialog=1');
 const dialog=page.getByRole('dialog',{name:'创建训练任务',exact:true});
 const historicalButton=dialog.getByRole('button',{name:/上一版本训练素材/});
 await expect(historicalButton).toBeVisible();
 await historicalButton.evaluate(el=>el.scrollIntoView({block:'center'}));
 await expect(historicalButton).toBeVisible();
 await page.screenshot({path:resolve('../artifacts/test-runs/clr4-train/vue-clr4-09-inherited-material-actions.png'),animations:'disabled'});
 await dialog.getByRole('button',{name:'2 训练方案',exact:true}).click();
 for(const mode of ['quick','complex','custom','full']){
  await dialog.locator(`[data-mode="${mode}"]`).click();
  await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('800 px');
  await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('继承基座');
 }
 await dialog.locator('[data-mode="quick"]').click();
 await expect(dialog.locator('[data-mode="quick"]')).toContainText('默认 576 · 本次 800（继承）');
 await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('800 px');
 await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('继承基座');
 await dialog.getByRole('button',{name:'3 确认创建',exact:true}).click();
 await dialog.getByRole('button',{name:'核验并创建训练',exact:true}).click();
 const confirmation=page.getByRole('dialog',{name:'确认本次训练',exact:true});
 await expect(confirmation).toBeVisible();
 await expect(confirmation).toContainText('800 px（继承基座）');
 expect(f.posts).toBe(0);
 await confirmation.getByRole('button',{name:'返回修改',exact:true}).click();
 await expect(confirmation).toBeHidden();
});

test('CL-R4 TRAIN-T63/T64/T66/T77 explicit 640 overrides inherited/full preset and custom reset restores inherited 800',async({page},info)=>{
 const inheritedSeed={
  draft:{algorithmId:'a',baseVersionId:'prior',trainingMode:'quick',history_policy:'new_for_algorithm',materialIds:['img1','img2'],newLabelCodes:['smoke'],config:{model:'yolo11n.pt'},resource:{device:'cpu'}},
  train:seededTrain,positive:{ids:['img1','img2'],count:2},negative:{ids:[],count:0},test:{ids:[],count:0},
 };
 const f=await mountVue(page,{baseVersion:'prior',inherited:{imgsz:800,precision:'fp32'},seedDraft:inheritedSeed});
 await page.goto('/app/#/projects/p/training/create?algorithm=a&dialog=1');
 const dialog=page.getByRole('dialog',{name:'创建训练任务',exact:true});
 await dialog.getByRole('button',{name:'2 训练方案',exact:true}).click();
 await dialog.locator('[data-mode="custom"]').click();
 const sizeInput=dialog.locator('.imgsz-field input').first();
 await sizeInput.fill('960');
 await sizeInput.blur();
 await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('960 px');
 await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('用户设置');
 await page.screenshot({path:resolve('../artifacts/test-runs/clr4-train/vue-clr4-10-custom-manual-960.png'),animations:'disabled'});
 await dialog.locator('[data-param="图像尺寸"]').getByRole('button',{name:'恢复默认'}).click();
 await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('800 px');
 await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('继承基座');
 await expect(dialog.locator('[data-param="图像尺寸"]').getByRole('button',{name:'恢复默认'})).toHaveCount(0);
 await page.screenshot({path:resolve('../artifacts/test-runs/clr4-train/vue-clr4-11-reset-default-800.png'),animations:'disabled'});
 await sizeInput.fill('960');
 await sizeInput.blur();
 await sizeInput.fill('640');
 await sizeInput.blur();
 await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('640 px');
 await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('用户设置');
 await dialog.locator('[data-mode="full"]').click();
 await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('640 px');
 await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('用户设置');
 await expect(dialog.locator('[data-mode="full"]')).toContainText('默认 800 · 本次 640（手动）');
 await dialog.getByRole('button',{name:'3 确认创建',exact:true}).click();
 await dialog.getByRole('button',{name:'核验并创建训练',exact:true}).click();
 const confirmation=page.getByRole('dialog',{name:'确认本次训练',exact:true});
 await expect(confirmation).toBeVisible();
 await expect(confirmation).toContainText('640 px（用户设置）');
 await confirmation.getByRole('button',{name:'确认核验并创建',exact:true}).click();
 await expect.poll(()=>f.posts).toBe(1);
 expect(f.startBodies[0].imgsz).toBe(640);
 expect(f.startBodies[0].training_mode).toBe('full');
 expect(f.startBodies[0].base_version_id).toBe('prior');
});

test('CL-R4 TRAIN-T66 reset default from custom 960 restores inherited 800 through confirmation and payload',async({page})=>{
 const inheritedSeed={
  draft:{algorithmId:'a',baseVersionId:'prior',trainingMode:'quick',history_policy:'new_for_algorithm',materialIds:['img1','img2'],newLabelCodes:['smoke'],config:{model:'yolo11n.pt'},resource:{device:'cpu'}},
  train:seededTrain,positive:{ids:['img1','img2'],count:2},negative:{ids:[],count:0},test:{ids:[],count:0},
 };
 const f=await mountVue(page,{baseVersion:'prior',inherited:{imgsz:800,precision:'fp32'},seedDraft:inheritedSeed});
 await page.goto('/app/#/projects/p/training/create?algorithm=a&dialog=1');
 const dialog=page.getByRole('dialog',{name:'创建训练任务',exact:true});
 await dialog.getByRole('button',{name:'2 训练方案',exact:true}).click();
 await dialog.locator('[data-mode="custom"]').click();
 const sizeInput=dialog.locator('.imgsz-field input').first();
 await sizeInput.fill('960');
 await sizeInput.blur();
 await dialog.locator('[data-param="图像尺寸"]').getByRole('button',{name:'恢复默认'}).click();
 await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('800 px');
 await expect(dialog.locator('[data-param="图像尺寸"]')).toContainText('继承基座');
 await dialog.getByRole('button',{name:'3 确认创建',exact:true}).click();
 await dialog.getByRole('button',{name:'核验并创建训练',exact:true}).click();
 const confirmation=page.getByRole('dialog',{name:'确认本次训练',exact:true});
 await expect(confirmation).toBeVisible();
 await expect(confirmation).toContainText('800 px（继承基座）');
 await confirmation.getByRole('button',{name:'确认核验并创建',exact:true}).click();
 await expect.poll(()=>f.posts).toBe(1);
 expect(f.startBodies[0].imgsz).toBe(800);
 expect(f.startBodies[0].training_mode).toBe('custom');
 expect(f.startBodies[0].base_version_id).toBe('prior');
});

test('CL-R4 TRAIN-T67 illegal draft and empty manual size block confirmation with zero POST',async({page})=>{
 const f=await mountVue(page,{baseVersion:'prior',inherited:{imgsz:800,precision:'fp32'},seedDraft:{
  draft:{algorithmId:'a',trainingMode:'custom',history_policy:'new_for_algorithm',materialIds:['img1','img2'],newLabelCodes:['smoke'],config:{model:'yolo11n.pt',imgsz:0},resource:{strategy:'manual',batch:8,workers:0,cache:false,device:'cpu'}},
  train:seededTrain,positive:{ids:['img1','img2'],count:2},negative:{ids:[],count:0},test:{ids:[],count:0},
 }});
 await page.goto('/app/#/projects/p/training/create?algorithm=a&dialog=1');
 const dialog=page.getByRole('dialog',{name:'创建训练任务',exact:true});
 await dialog.getByRole('button',{name:'3 确认创建',exact:true}).click();
 await dialog.getByRole('button',{name:'核验并创建训练',exact:true}).click();
 await expect(dialog.locator('.el-alert--error')).toContainText('图像尺寸');
 await expect(page.getByRole('dialog',{name:'确认本次训练',exact:true})).toHaveCount(0);
 expect(f.posts).toBe(0);
 await dialog.getByRole('button',{name:'2 训练方案',exact:true}).click();
 const sizeInput=dialog.locator('.imgsz-field input').first();
 await sizeInput.fill('');
 await sizeInput.blur();
 await dialog.getByRole('button',{name:'3 确认创建',exact:true}).click();
 await dialog.getByRole('button',{name:'核验并创建训练',exact:true}).click();
 await expect(dialog.locator('.el-alert--error')).toContainText('图像尺寸');
 await expect(page.getByRole('dialog',{name:'确认本次训练',exact:true})).toHaveCount(0);
 expect(f.posts).toBe(0);
});

test('CL-R4 TRAIN-T42/T44 independent page shows confirmation and cancel sends zero POST',async({page})=>{
 const f=await mountVue(page,{seedDraft:{
  draft:{algorithmId:'a',trainingMode:'quick',history_policy:'new_for_algorithm',materialIds:['img1','img2'],newLabelCodes:['smoke'],config:{model:'yolo11n.pt'},resource:{device:'cpu'}},
  train:seededTrain,positive:{ids:['img1','img2'],count:2},negative:{ids:[],count:0},test:{ids:[],count:0},
 }});
 await page.goto('/app/#/projects/p/training/create?algorithm=a');
 const submit=page.getByRole('button',{name:'核验并创建训练',exact:true});
 await expect(submit).toBeVisible();
 await submit.click();
 const confirmation=page.getByRole('dialog',{name:'确认本次训练',exact:true});
 await expect(confirmation).toBeVisible();
 expect(f.posts).toBe(0);
 await confirmation.getByRole('button',{name:'返回修改',exact:true}).click();
 await expect(confirmation).toBeHidden();
 expect(f.posts).toBe(0);
 await page.screenshot({path:resolve('../artifacts/test-runs/clr4-train/vue-clr4-14-independent-page.png'),animations:'disabled'});
});

test('CL-R4 TRAIN-T51/T53/T54/T55/T57 not_created recovery shows explicit release then allows a new planned id without auto POST',async({page},info)=>{
 const oldTask='train_'+'a'.repeat(32);
 const f=await mountVue(page,{seedPending:oldTask,seedDraft:{
  draft:{algorithmId:'a',trainingMode:'quick',history_policy:'new_for_algorithm',materialIds:['img1','img2'],newLabelCodes:['smoke'],config:{model:'yolo11n.pt'},resource:{device:'cpu'}},
  train:seededTrain,positive:{ids:['img1','img2'],count:2},negative:{ids:[],count:0},test:{ids:[],count:0},
 },recovery:{
  get:()=>({ok:true,project_id:'p',algorithm_id:'a',task_id:oldTask,state:'not_created',can_clear_pending:false,release_required:true,reuse_task_id:false,message:'后端未发现原任务，但必须先完成未创建身份解除'}),
  release:()=>({ok:true,project_id:'p',algorithm_id:'a',task_id:oldTask,state:'released',can_clear_pending:true,reuse_task_id:false,message:'原创建身份已退役，可以重新创建训练任务'}),
 }});
 await page.goto('/app/#/projects/p/training/create?algorithm=a&dialog=1');
 const dialog=page.getByRole('dialog',{name:'创建训练任务',exact:true});
 await expect(dialog.getByRole('button',{name:'核验原任务结果',exact:true})).toBeVisible();
 await expect(dialog.getByRole('button',{name:'核验并创建训练',exact:true})).toHaveCount(0);
 await dialog.getByRole('button',{name:'核验原任务结果',exact:true}).click();
 await expect(dialog.locator('[data-training-recovery]')).toContainText('未创建（需解除）');
 const release=dialog.getByRole('button',{name:'解除未创建记录',exact:true});
 await expect(release).toBeVisible();
 expect(f.recoveryGets).toBe(1);
 expect(f.recoveryReleases).toBe(0);
 expect(f.posts).toBe(0);
 await page.screenshot({path:resolve('../artifacts/test-runs/clr4-train/vue-clr4-07-unknown-not-created.png'),animations:'disabled'});
 await release.click();
 await expect(dialog.locator('[data-training-recovery]')).toHaveCount(0);
 await expect(dialog.locator('.el-alert--success')).toContainText('原创建身份已退役');
 expect(f.recoveryReleases).toBe(1);
 expect(f.posts).toBe(0);
 await dialog.getByRole('button',{name:'2 训练方案',exact:true}).click();
 await dialog.getByRole('button',{name:'3 确认创建',exact:true}).click();
 await dialog.getByRole('button',{name:'核验并创建训练',exact:true}).click();
 const confirmation=page.getByRole('dialog',{name:'确认本次训练',exact:true});
 await confirmation.getByRole('button',{name:'确认核验并创建',exact:true}).click();
 await expect.poll(()=>f.posts).toBe(1);
 expect(f.startBodies[0].task_id).not.toBe(oldTask);
 await page.screenshot({path:resolve('../artifacts/test-runs/clr4-train/vue-clr4-08-recovered-created.png'),animations:'disabled'});
});

test('CL-R4 TRAIN-T52/T56/T58/T59 in_progress keeps receipt; release response loss re-queries without resending release or training',async({page})=>{
 const taskId='train_'+'b'.repeat(32);
 const f=await mountVue(page,{seedPending:taskId,recovery:{
  get:(n)=>n===1
   ?{ok:true,project_id:'p',algorithm_id:'a',task_id:taskId,state:'in_progress',can_clear_pending:false,reuse_task_id:false,message:'训练创建仍在正式受理中，请稍后再次核验'}
   :{ok:true,project_id:'p',algorithm_id:'a',task_id:taskId,state:'not_created',can_clear_pending:false,release_required:true,reuse_task_id:false,message:'后端未发现原任务，但必须先完成未创建身份解除'},
  release:()=>({abort:true}),
 }});
 await page.goto('/app/#/projects/p/training/create?algorithm=a&dialog=1');
 const dialog=page.getByRole('dialog',{name:'创建训练任务',exact:true});
 await dialog.getByRole('button',{name:'核验原任务结果',exact:true}).click();
 await expect(dialog.locator('[data-training-recovery]')).toContainText('仍在处理');
 await expect(dialog.getByRole('button',{name:'解除未创建记录',exact:true})).toHaveCount(0);
 await expect(dialog.getByRole('button',{name:'核验并创建训练',exact:true})).toHaveCount(0);
 await dialog.getByRole('button',{name:'核验原任务结果',exact:true}).click();
 await expect.poll(()=>f.recoveryGets).toBe(2);
 const release=dialog.getByRole('button',{name:'解除未创建记录',exact:true});
 await expect(release).toBeVisible();
 await release.click();
 await expect.poll(()=>f.recoveryReleases).toBe(1);
 // release response lost: only re-query original identity, never resend release or train/start
 await expect.poll(()=>f.recoveryGets).toBe(3);
 await expect(dialog.locator('[data-training-recovery]')).toContainText('未创建（需解除）');
 expect(f.recoveryReleases).toBe(1);
 expect(f.posts).toBe(0);
 await expect(dialog.getByRole('button',{name:'核验并创建训练',exact:true})).toHaveCount(0);
});

test('CL-R4 TRAIN-T68/T69 submit 503 auto recovery deleted or released never enters created and returns to editable',async({page,context})=>{
 for(const [index,[state,message]] of [['deleted','原训练任务已删除，可重新确认创建'],['released','原创建身份已解除，可重新确认创建']].entries()){
  const target=index===0?page:await context.newPage();
  const f=await mountVue(target,{startFailure:true,seedDraft:{
   draft:{algorithmId:'a',baseVersionId:'',trainingMode:'quick',history_policy:'new_for_algorithm',materialIds:['img1','img2'],newLabelCodes:['smoke'],config:{model:'yolo11n.pt'},resource:{device:'cpu'}},
   train:seededTrain,positive:{ids:['img1','img2'],count:2},negative:{ids:[],count:0},test:{ids:[],count:0},
  },recovery:{get:(_n,taskId)=>({ok:true,project_id:'p',algorithm_id:'a',task_id:taskId,state,can_clear_pending:true,reuse_task_id:false,message})}});
  await target.goto('/app/#/projects/p/training/create?algorithm=a&dialog=1');
  const dialog=target.getByRole('dialog',{name:'创建训练任务',exact:true});
  await dialog.getByRole('button',{name:'3 确认创建',exact:true}).click();
  await dialog.getByRole('button',{name:'核验并创建训练',exact:true}).click();
  const confirmation=target.getByRole('dialog',{name:'确认本次训练',exact:true});
  await confirmation.getByRole('button',{name:'确认核验并创建',exact:true}).click();
  await expect.poll(()=>f.posts).toBe(1);
  await expect(confirmation).toBeHidden();
  await expect(dialog.locator('.el-alert--error')).toContainText(message);
  await expect(dialog.getByRole('button',{name:'查看训练任务',exact:true})).toHaveCount(0);
  await expect(dialog.getByRole('button',{name:'核验并创建训练',exact:true})).toBeEnabled();
  await expect(dialog.locator('[data-training-recovery]')).toHaveCount(0);
  expect(f.recoveryGets).toBe(1);
  expect(f.recoveryReleases).toBe(0);
  expect(await target.evaluate(key=>sessionStorage.getItem(key),'training-create-pending:'+receiptScope)).toBeNull();
 }
});

test('CL-R4 TRAIN-T71/T72/T73 lost release response re-queries original identity and cleans receipt only when allowed',async({page,context})=>{
 const scenarios=[
  ['deleted','原任务已删除，可重新确认创建',null],
  ['created','训练任务已创建','vue-clr4-12b-release-lost-recovered-created.png'],
  ['in_progress','仍在处理',null],
 ];
 for(let index=0;index<scenarios.length;index++){
  const [state,message,screenshot]=scenarios[index];
  const target=index===0?page:await context.newPage();
  const taskId='train_'+String(index+3).repeat(32);
  const f=await mountVue(target,{seedPending:taskId,seedDraft:{
   draft:{algorithmId:'a',baseVersionId:'',trainingMode:'quick',history_policy:'new_for_algorithm',materialIds:['img1','img2'],newLabelCodes:['smoke'],config:{model:'yolo11n.pt'},resource:{device:'cpu'}},
   train:seededTrain,positive:{ids:['img1','img2'],count:2},negative:{ids:[],count:0},test:{ids:[],count:0},
  },recovery:{
   get:(n)=>n===1
    ?{ok:true,project_id:'p',algorithm_id:'a',task_id:taskId,state:'not_created',can_clear_pending:false,release_required:true,reuse_task_id:false,message:'后端未发现原任务，必须先完成未创建身份解除'}
    :state==='created'
     ?{ok:true,project_id:'p',algorithm_id:'a',task_id:taskId,state:'created',can_clear_pending:true,reuse_task_id:true,message,prepare_status:'QUEUED',task:{task_id:taskId,kind:'TRAINING',task_type:'TRAINING',status:'QUEUED',project_id:'p',algorithm_id:'a'}}
     :{ok:true,project_id:'p',algorithm_id:'a',task_id:taskId,state,can_clear_pending:state==='deleted',reuse_task_id:false,message},
   release:()=>({abort:true}),
  }});
  await target.goto('/app/#/projects/p/training/create?algorithm=a&dialog=1');
  const dialog=target.getByRole('dialog',{name:'创建训练任务',exact:true});
  await dialog.getByRole('button',{name:'核验原任务结果',exact:true}).click();
  const release=dialog.getByRole('button',{name:'解除未创建记录',exact:true});
  await expect(release).toBeVisible();
  await release.click();
  await expect.poll(()=>f.recoveryGets).toBe(2);
  expect(f.recoveryReleases).toBe(1);
  expect(f.posts).toBe(0);
  const pending=await target.evaluate(key=>sessionStorage.getItem(key),'training-create-pending:'+receiptScope);
  if(state==='created'){
   await expect(dialog.locator('[data-training-recovery]')).toHaveCount(0);
   await expect(dialog.getByRole('button',{name:'查看训练任务',exact:true})).toBeVisible();
   expect(pending).toBeNull();
  }else if(state==='deleted'){
   await expect(dialog.locator('[data-training-recovery]')).toHaveCount(0);
   await expect(dialog.locator('.el-alert--success')).toContainText('原任务已删除');
   await expect(dialog.getByRole('button',{name:'核验并创建训练',exact:true})).toBeEnabled();
   expect(pending).toBeNull();
  }else{
   await expect(dialog.locator('[data-training-recovery]')).toContainText('仍在处理');
   await expect(dialog.getByRole('button',{name:'核验并创建训练',exact:true})).toHaveCount(0);
   expect(pending).not.toBeNull();
  }
  if(index===0)await target.screenshot({path:resolve('../artifacts/test-runs/clr4-train/vue-clr4-12-release-lost-requeried.png'),animations:'disabled'});
  if(screenshot)await target.screenshot({path:resolve('../artifacts/test-runs/clr4-train/'+screenshot),animations:'disabled'});
 }
});

test('CL-R4 TRAIN-T81/T82/T83 stale recovery response cannot clear or switch page to old task after persisted receipt changes',async({page,context})=>{
 const replacement='train_'+'c'.repeat(32);
 for(const [index,state] of ['deleted','released','created'].entries()){
  const target=index===0?page:await context.newPage();
  const f=await mountVue(target,{startFailure:true,replaceOnRecovery:replacement,seedDraft:{
   draft:{algorithmId:'a',baseVersionId:'',trainingMode:'quick',history_policy:'new_for_algorithm',materialIds:['img1','img2'],newLabelCodes:['smoke'],config:{model:'yolo11n.pt'},resource:{device:'cpu'}},
   train:seededTrain,positive:{ids:['img1','img2'],count:2},negative:{ids:[],count:0},test:{ids:[],count:0},
  },recovery:{get:(_n,taskId)=>({ok:true,project_id:'p',algorithm_id:'a',task_id:taskId,state,can_clear_pending:state!=='unknown',reuse_task_id:state==='created',message:state==='deleted'?'原训练任务已删除':state==='released'?'原创建身份已解除':'训练任务已创建',
   ...(state==='created'?{task:{task_id:taskId,kind:'TRAINING',task_type:'TRAINING',status:'QUEUED',project_id:'p',algorithm_id:'a'}}:{})})}});
  await target.goto('/app/#/projects/p/training/create?algorithm=a&dialog=1');
  const dialog=target.getByRole('dialog',{name:'创建训练任务',exact:true});
  await dialog.getByRole('button',{name:'3 确认创建',exact:true}).click();
  await dialog.getByRole('button',{name:'核验并创建训练',exact:true}).click();
  const confirmation=target.getByRole('dialog',{name:'确认本次训练',exact:true});
  await confirmation.getByRole('button',{name:'确认核验并创建',exact:true}).click();
  await expect.poll(()=>f.posts).toBe(1);
  await expect(confirmation).toBeHidden();
  await expect(dialog.locator('[data-training-recovery]')).toBeVisible();
  await expect(dialog.locator('.el-alert--error')).toContainText('训练创建回执已变化');
  await expect(dialog.getByRole('button',{name:'查看训练任务',exact:true})).toHaveCount(0);
  await expect(dialog.locator('.el-alert--success')).toHaveCount(0);
  expect(f.recoveryGets).toBe(1);
  expect(f.recoveryReleases).toBe(0);
  const stored=JSON.parse(await target.evaluate(key=>sessionStorage.getItem(key),'training-create-pending:'+receiptScope));
  expect(stored.taskId).toBe(replacement);
 }
});

test('CL-R4 FINAL-01 release response lost after persisted receipt changes does not query or clear the new receipt',async({page})=>{
 const oldTask='train_'+'a'.repeat(32);
 const replacement='train_'+'e'.repeat(32);
 const f=await mountVue(page,{seedPending:oldTask,replaceOnRelease:replacement,recovery:{
  get:(n)=>n===1
   ?{ok:true,project_id:'p',algorithm_id:'a',task_id:oldTask,state:'not_created',can_clear_pending:false,release_required:true,reuse_task_id:false,message:'后端未发现原任务，必须先完成未创建身份解除'}
   :{ok:true,project_id:'p',algorithm_id:'a',task_id:replacement,state:'deleted',can_clear_pending:true,reuse_task_id:false,message:'原训练任务已删除，可重新确认创建'},
  release:()=>({abort:true}),
 }});
 await page.goto('/app/#/projects/p/training/create?algorithm=a&dialog=1');
 const dialog=page.getByRole('dialog',{name:'创建训练任务',exact:true});
 await dialog.getByRole('button',{name:'核验原任务结果',exact:true}).click();
 const release=dialog.getByRole('button',{name:'解除未创建记录',exact:true});
 await expect(release).toBeVisible();
 await release.click();
 await expect.poll(()=>f.recoveryReleases).toBe(1);
 await expect(dialog.locator('.el-alert--error')).toContainText(/解除结果待核验|训练创建回执已变化/);
 expect(f.recoveryGets).toBe(1);
 expect(f.posts).toBe(0);
 await expect(dialog.locator('.el-alert--success')).toHaveCount(0);
 await expect(dialog.getByRole('button',{name:'查看训练任务',exact:true})).toHaveCount(0);
 const stored=JSON.parse(await page.evaluate(key=>sessionStorage.getItem(key),'training-create-pending:'+receiptScope));
 expect(stored.taskId).toBe(replacement);
});

test('CL-R4-M02 legacy username receipt states stay read-only and exact clear never removes current receipt',async({page})=>{
 const legacyTask='train_'+'c'.repeat(32), currentTask='train_'+'d'.repeat(32);
 let state='created', gateTrip=false;
 const f=await mountVue(page,{recovery:{get:(_n,taskId)=>gateTrip?new Promise(()=>{}):({ok:true,project_id:'p',algorithm_id:'a',task_id:taskId,state,can_clear_pending:['created','deleted','released'].includes(state),reuse_task_id:false,message:state==='created'?'训练任务已创建':state==='deleted'?'原训练任务已删除':state==='released'?'原创建身份已退役':'仍未创建',
  ...(state==='created'?{task:{task_id:taskId,project_id:'p',algorithm_id:'a',kind:'TRAINING',status:'SUCCEEDED'}}:{}),message:state==='created'?'训练任务已创建':state==='deleted'?'原训练任务已删除':state==='released'?'原创建身份已退役':state==='not_created'?'原训练任务尚未创建，必须先在创建锁内退役':'原申请仍在处理或结果未知'})}});
 const legacyKey='training-create-pending:'+JSON.stringify(['测试','p','a']);
 const legacyRaw=JSON.stringify({projectId:'p',algorithmId:'a',taskId:legacyTask});
 const currentKey='training-create-pending:'+receiptScope;
 const currentRaw=JSON.stringify({projectId:'p',algorithmId:'a',taskId:currentTask,scope:receiptScope});
 await page.goto('/app/#/projects/p/training/create?algorithm=a&dialog=1');
 await page.evaluate(([lk,lv,ck,cv])=>{sessionStorage.setItem(lk as string,lv as string);sessionStorage.setItem(ck as string,cv as string)},[legacyKey,legacyRaw,currentKey,currentRaw]);
 await page.reload();
 const legacyPanel=page.getByRole('region',{name:'历史训练回执核对'});
 await expect(legacyPanel).toBeVisible();
 await page.getByRole('button',{name:'核对历史回执',exact:true}).click();
 await expect(page.getByRole('link',{name:'查看原训练任务'})).toBeVisible();
 await expect(page.getByRole('button',{name:'清除已确认原任务的本地旧回执',exact:true})).toBeVisible();
 expect(f.recoveryReleases).toBe(0);expect(f.posts).toBe(0);
 await page.getByRole('button',{name:'清除已确认原任务的本地旧回执',exact:true}).click();
 await expect.poll(()=>page.evaluate(k=>sessionStorage.getItem(k),legacyKey)).toBeNull();
 expect(await page.evaluate(k=>sessionStorage.getItem(k),currentKey)).toBe(currentRaw);
 expect(f.recoveryReleases).toBe(0);
 // Deleted and released states may clear only after formal server confirmation.
 for(const next of ['deleted','released']){
  state=next;
  await page.evaluate(([key,raw])=>sessionStorage.setItem(key as string,raw as string),[legacyKey,legacyRaw]);
  await page.reload();
  await page.getByRole('button',{name:'核对历史回执',exact:true}).click();
  await expect(page.getByRole('button',{name:'清除已确认原任务的本地旧回执',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'清除已确认原任务的本地旧回执',exact:true}).click();
  await expect.poll(()=>page.evaluate(k=>sessionStorage.getItem(k),legacyKey)).toBeNull();
  expect(await page.evaluate(k=>sessionStorage.getItem(k),currentKey)).toBe(currentRaw);
 }
 // not_created and in_progress keep the key, show no clear/release action.
 for(const next of ['not_created','in_progress','unknown']){
  state=next;
  await page.evaluate(([key,raw])=>sessionStorage.setItem(key as string,raw as string),[legacyKey,legacyRaw]);
  await page.reload();
  await page.getByRole('button',{name:'核对历史回执',exact:true}).click();
  if(next==='not_created')await expect(legacyPanel).toContainText('尚未创建');
  else await expect(legacyPanel).toContainText(/仍在处理|结果未知/);
  await expect(page.getByRole('button',{name:'清除已确认原任务的本地旧回执',exact:true})).toHaveCount(0);
  expect(await page.evaluate(k=>sessionStorage.getItem(k),legacyKey)).toBe(legacyRaw);
  expect(f.recoveryReleases).toBe(0);expect(f.posts).toBe(0);
 }
 // Corrupt JSON is preserved and safe.
 await page.evaluate(k=>sessionStorage.setItem(k,'{broken'),legacyKey);
 await page.reload();
 await expect(page.getByRole('region',{name:'历史训练回执核对'})).toContainText('损坏或身份不完整');
 expect(await page.evaluate(k=>sessionStorage.getItem(k),legacyKey)).toBe('{broken');
 expect(await page.evaluate(k=>sessionStorage.getItem(k),currentKey)).toBe(currentRaw);
});

test('CL-R4-M02 legacy username receipt replaced during verification stays unchanged and is not cleared',async({page})=>{
 let release!:()=>void;const held=new Promise<void>(resolve=>{release=resolve});
 let first=true;
 const f=await mountVue(page,{recovery:{get:async(_n,taskId)=>{
  if(first){first=false;await held;}
  return {ok:true,project_id:'p',algorithm_id:'a',task_id:taskId,state:'created',can_clear_pending:true,reuse_task_id:true,message:'训练任务已创建',task:{task_id:taskId,project_id:'p',algorithm_id:'a',kind:'TRAINING',status:'SUCCEEDED'}};
 }}});
 const legacyKey='training-create-pending:'+JSON.stringify(['测试','p','a']);
 const taskA='train_'+'c'.repeat(32),taskB='train_'+'e'.repeat(32);
 const rawA=JSON.stringify({projectId:'p',algorithmId:'a',taskId:taskA});
 const rawB=JSON.stringify({projectId:'p',algorithmId:'a',taskId:taskB});
 await page.addInitScript(([key,raw])=>sessionStorage.setItem(key as string,raw as string),[legacyKey,rawA]);
 await page.goto('/app/#/projects/p/training/create?algorithm=a&dialog=1');
 await page.getByRole('button',{name:'核对历史回执',exact:true}).click();
 await expect.poll(async()=>await page.evaluate(k=>sessionStorage.getItem(k),legacyKey)).toBe(rawA);
 await page.evaluate(([key,raw])=>sessionStorage.setItem(key as string,raw as string),[legacyKey,rawB]);
 release();
 await expect.poll(()=>f.recoveryGets).toBeGreaterThanOrEqual(1);
 await expect(page.getByRole('region',{name:'历史训练回执核对'})).toContainText('历史回执已变化，请重新核对');
 expect(await page.evaluate(k=>sessionStorage.getItem(k),legacyKey)).toBe(rawB);
 expect(f.recoveryReleases).toBe(0);expect(f.posts).toBe(0);
});
