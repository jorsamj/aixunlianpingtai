import {test,expect,type Page} from '@playwright/test';
import {resolve} from 'node:path';
import {uxSample} from './ux-sample-evidence';

test('linked training creation uses the shared dialog and returns to its filtered algorithm page',async({page},info)=>{
 const algorithm={id:'a',name:'高空安全带检测',algorithm_type:'yolo_ultralytics',versions:[]};
 await page.route('**/app/**',route=>{
  const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',path),
   contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'operator'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/v12/projects/p/algorithms/a')return route.fulfill({json:{algorithm}});
  if(path==='/api/v12/projects/p/algorithms')return route.fulfill({json:{ok:true,project_id:'p',items:[],total:0,page:1,page_size:12}});
  if(path.endsWith('/base-resolution'))return route.fulfill({json:{creation_base:{allowed:true,version_id:''}}});
  if(path.endsWith('/pretrained-bases'))return route.fulfill({json:{items:[]}});
  if(path==='/api/training_options')return route.fulfill({json:{targets:[]}});
  if(path==='/api/v62/training-devices')return route.fulfill({json:{ok:true,options:[]}});
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 const back='/projects/p/algorithms?query=fixture';
 const query=new URLSearchParams({algorithm:'a',dialog:'1',back});
 await page.goto('/app/#/projects/p/training/create?'+query);
 const dialog=page.getByRole('dialog',{name:'创建训练任务',exact:true});
 await expect(dialog.getByRole('region',{name:'模型与训练资源'})).toBeVisible();
 for(const [width,height] of [[1366,768],[1440,900],[1920,1080]]){
  await page.setViewportSize({width,height});
  const body=dialog.locator('.el-dialog').boundingBox();
  const bounds=await body;
  expect(bounds).not.toBeNull();
  expect(Math.abs(bounds!.x-(width-bounds!.width)/2)).toBeLessThan(2);
  await expect(dialog.getByRole('button',{name:'下一步',exact:true})).toBeInViewport();
  await page.screenshot({path:info.outputPath(`training-linked-${width}x${height}.png`),animations:'disabled'});
 }
 await dialog.getByRole('button',{name:'2 训练方案',exact:true}).click();
 await expect(dialog.getByRole('button',{name:'2 训练方案',exact:true})).toHaveAttribute('aria-pressed','true');
 await dialog.getByRole('button',{name:'1 数据与模型',exact:true}).click();
 await expect(dialog.getByRole('region',{name:'模型与训练资源'})).toBeVisible();
 await dialog.getByRole('button',{name:'取消',exact:true}).click();
 await expect(page).toHaveURL(/algorithms\?query=fixture$/);
});

for (const variant of ['ordinary','overlay','frozen','mixed','negative-first','union-retry','picker-cancel-race','test-picker-explicit-train','test-picker-frozen-train','fixed-zip','sel01b','transfer-preview-race','provider-scope','advanced-output-labels','device-gated','device-retry','device-unavailable','device-draft','device-stale-algorithm','device-stale-project','device-scheduler','creation-receipt-unknown','creation-rejected']) test('native training: '+variant,async({page},info)=>{
 const overlay=variant==='overlay';
 const unknownCreation=variant==='creation-receipt-unknown';
 const rejectedCreation=variant==='creation-rejected';
 const receiptReads:string[]=[];
 let releaseCreation!:()=>void;
 const creationGate=new Promise<void>(resolve=>{releaseCreation=resolve});
 const previewRace=variant==='transfer-preview-race';
 const pickerCancelRace=variant==='picker-cancel-race';
 const testPickerWithFrozenTrain=variant==='test-picker-frozen-train';
 const testPicker=testPickerWithFrozenTrain||variant==='test-picker-explicit-train';
 const testMembershipChecks:string[][]=[];
 const testSummaryIds:string[][]=[];
 const testUnionCalls:any[]=[];
 const revisedTrainChecks:any[]=[];
 let releasePickerMerge=()=>{};
 const pickerMergeGate=new Promise<void>(resolve=>{releasePickerMerge=resolve});
 const providerScope=variant==='provider-scope';
 const advancedOutputs=variant==='advanced-output-labels';
 const gatedDevice=variant==='device-gated';
 const retryDevice=variant==='device-retry';
 const unavailableDevice=variant==='device-unavailable';
 const draftDevice=variant==='device-draft';
 const staleAlgorithmDevice=variant==='device-stale-algorithm';
 const staleProjectDevice=variant==='device-stale-project';
 const schedulerDevice=variant==='device-scheduler';
 const holdFirstDevice=gatedDevice||draftDevice||staleAlgorithmDevice||staleProjectDevice||schedulerDevice;
 let deviceRequestCount=0;
 let releaseDevice:()=>void=()=>{};
 const deviceGate=new Promise<void>(resolve=>{releaseDevice=resolve});
 const expectedOutputLabels=[{code:'smoke',class_id:0,output_name:'Smoke_Detector'}];
 const compatibilityOutputLabels:unknown[]=[];
 let provider='local';
 const heldPreviews=new Map<string,()=>void>();
 let trainingOptionsReads=0;
 const fixedZip=variant==='fixed-zip',derived=variant==='sel01b';
 const selectionMembers=new Map<string,string[]>(),expiredParents=new Set<string>();
 const deriveRequests:any[]=[];let loseResponse=derived;
 const fixtureIds=(role:string)=>Array.from({length:8},(_,i)=>role+'-'+(i+1));
 const union=variant==='union-retry',frozen=variant==='frozen'||union,mixed=variant==='mixed'||variant==='negative-first';
 const unions=new Map<string,string>();
 const unionIds:string[]=[];
 const freezeIds:string[]=[];let summaries=0;const poolScopes:string[]=[];
 let createdId='',submittedPriority:number|undefined;
 const priorTasks=[
  {project_id:'p',task_id:'failed-before-creation',kind:'TRAINING',status:'FAILED',error:'原列表标注资格不满足',algorithm_name:'历史失败任务'},
  {project_id:'p',task_id:'running-before-creation',kind:'TRAINING',status:'RUNNING',algorithm_name:'已有训练任务'},
 ];
 const reportReads:string[]=[];
 let posts=0,resolutionCalls=0;const paths:string[]=[];const revision={repository_revision:1,annotation_revision:1,usage_revision:1,negative_pool_revision:1,negative_confirmation_revision:1};
 await page.route('**/app/**',route=>{const name=new URL(route.request().url()).pathname.slice(5)||'index.html';return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'})});
 page.on('request',r=>paths.push(new URL(r.url()).pathname));
 await page.route('**/api/**',async route=>{
  const r=route.request(),url=new URL(r.url()),path=url.pathname,data=r.postDataJSON?.();
  const asset={id:'a',name:'原生训练算法',algorithm_type:'yolo_ultralytics',source_type:'local',versions:[]};
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider,user:{username:'测试'}}});
  if(path==='/api/projects/p/jobs')return route.fulfill({json:[]});
  if(path.endsWith('/log'))return route.fulfill({body:'',contentType:'text/plain'});
  if(overlay&&createdId&&path===`/api/v44/projects/p/jobs/${createdId}/report`){
   reportReads.push(createdId);
   return route.fulfill({json:{ok:true,project_id:'p',job_id:createdId,state:'NOT_GENERATED',history:[]}});
  }
  if(overlay&&createdId&&path===`/api/projects/p/jobs/${createdId}`){
   return route.fulfill({json:{id:createdId,project_id:'p',runtime_metrics:{epochs:[]}}});
  }
  if(path.endsWith('/recovery')||path.endsWith('/model-initialization')||path.endsWith('/report')||path.includes('/api/projects/p/jobs/'))return route.fulfill({status:404,json:{detail:'无历史记录'}});
  if(unknownCreation&&createdId&&path===`/api/v62/projects/p/training-create-recovery/${createdId}`){
   receiptReads.push(createdId);
   if(receiptReads.length===1)return route.fulfill({status:503,json:{detail:'暂时无法查询创建回执'}});
   return route.fulfill({json:{ok:true,project_id:'p',algorithm_id:'a',task_id:createdId,state:'created',can_clear_pending:true,reuse_task_id:true,message:'训练任务已创建',
    task:{task_id:createdId,project_id:'p',algorithm_id:'a',kind:'TRAINING',task_type:'TRAINING',status:'QUEUED'}}});
  }
  if(unknownCreation&&createdId&&path===`/api/v62/projects/p/tasks/${createdId}`){
   receiptReads.push(createdId);
   expect(url.searchParams.get('reader_view')).toBe('true');
   if(receiptReads.length===1)return route.fulfill({status:503,json:{detail:'暂时无法查询创建回执'}});
   return route.fulfill({json:{task:{task_id:createdId,project_id:'p',algorithm_asset_id:'a',kind:'TRAINING',task_type:'TRAINING',status:'QUEUED'}}});
  }
  if(createdId&&path==='/api/v62/projects/p/tasks/'+createdId)return route.fulfill({json:{ok:true,project_id:'p',task:{
    project_id:'p',task_id:createdId,kind:'TRAINING',status:'QUEUED',queue_priority:submittedPriority,algorithm_name:'原生训练算法'}}});
  if(path==='/api/v62/projects/p/tasks')return route.fulfill({json:{ok:true,project_id:'p',items:overlay?priorTasks:[],next_cursor:null,filter_options:{}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'},...(staleProjectDevice?[{id:'q',name:'第二隔离项目'}]:[])]});
  if(path.endsWith('/algorithms')){
   expect(url.searchParams.get('page_size')).toBe('20');
   const query=url.searchParams.get('query');
   const items=query==='无匹配'?[]:query?[asset]:[asset,{...asset,id:'b',name:asset.name}];
   return route.fulfill({json:{ok:true,project_id:'p',items,total:items.length,page:1,page_size:20}});
  }
  if(path.endsWith('/algorithms/b')&&staleAlgorithmDevice)return route.fulfill({json:{ok:true,algorithm:{...asset,id:'b',name:'切换后算法'}}});
  if(path.endsWith('/algorithms/a'))return route.fulfill({json:{ok:true,algorithm:asset}});
  if(path.endsWith('/benchmark-reuse'))return route.fulfill({json:{available:false,reason:'首次训练无历史基准'}});
  if(path==='/api/training_options'){
   trainingOptionsReads++;
   return route.fulfill({json:{targets:[{...(schedulerDevice?{id:'cluster_scheduler',name:'GPU集群自动调度',type:'server',scheduler_owned:true}:{id:'cpu',name:'隔离CPU',type:'local'}),status:'ready',framework:'ultralytics',algorithms:[{key:'yolo_detect',base_model:'yolo11n.pt',default_imgsz:640}],base_models:[{value:'yolo11n.pt',model_status:'FOUND',trainable:true,public_mother_eligible:true,source:'upload'},{value:'long-model-a.pt',name:'工业视觉检测母模型长名称版本甲',model_status:'FOUND',trainable:true,public_mother_eligible:true,source:'upload'},{value:'long-model-b.pt',name:'工业视觉检测母模型长名称版本乙',model_status:'FOUND',trainable:true,public_mother_eligible:true,source:'upload'},{value:'unavailable.pt',name:'不可用母模型',model_status:'MISSING',trainable:false,public_mother_eligible:true,source:'upload',local_usage:{message:'本机缺少模型权重'}}]}]}});
  }
  if(path==='/api/v62/training-devices'){
   deviceRequestCount++;
   if(holdFirstDevice&&deviceRequestCount===1)await deviceGate;
   if(retryDevice&&deviceRequestCount===1)return route.fulfill({status:503,json:{detail:'训练设备探测暂不可用'}});
   if(unavailableDevice&&deviceRequestCount===1)return route.fulfill({json:{ok:false,error:'TORCH_RUNTIME_UNAVAILABLE',options:[]}});
   const oldOrNew=staleAlgorithmDevice||staleProjectDevice?deviceRequestCount===1
     ?[{id:'auto',label:'自动',available:true},{id:'cpu',label:'旧设备',available:true}]
     :[{id:'auto',label:'自动',available:true},{id:'cuda:1',label:'新设备',available:true}]
     :[{id:'auto',label:'自动',available:true},...(gatedDevice||retryDevice||unavailableDevice||draftDevice?[{id:'cpu',label:'隔离CPU',available:true}]:[])];
   try{return await route.fulfill({json:{ok:true,recommended:'auto',options:oldOrNew}})}catch(error){if(staleAlgorithmDevice||staleProjectDevice)return;throw error}
  }
  if(path==='/api/system/recommendation')return route.fulfill({json:{device:'cpu',batch:1,workers:0}});
  if(path.endsWith('/zip-fixed-sources'))return route.fulfill({json:{items:[{job_id:'zip-one',image_count:4}],next_offset:null}});
  if(path.endsWith('/labels'))return route.fulfill({json:{items:[{code:'smoke'}]}});
  if(path.endsWith('/zip-fixed-split-preview')){
   expect(data.zip_source_job_ids).toEqual(['zip-one']);expect(data.train_labels).toEqual(['smoke']);
   return route.fulfill({json:{roles:{train:{total:2,positive:1,confirmed_negative:1},validation:{total:1,positive:1},test:{total:1,positive:1}},unassigned:0,issue_count:0,conflict_count:0,problems:[],preview_digest:'preview'}});
  }
  if(path.endsWith('/zip-fixed-split-freeze')){
   expect(data.preview_digest).toBe('preview');expect(data.request_id).toMatch(/[a-f0-9-]{36}/);
   return route.fulfill({json:{zip_source_job_ids:['zip-one'],zip_selection_digest:'source',train_selection_ref:'train-ref',validation_selection_ref:'val-ref',test_selection_ref:'test-ref'}});
  }
  if(path.endsWith('/train/start')&&fixedZip){
   posts++; expect(data).toMatchObject({split_mode:'fixed_zip_train_val_test',train_selection_ref:'train-ref',validation_selection_ref:'val-ref',test_selection_ref:'test-ref',validation_percent:null,experiment_percent:null});
   expect(data.train_image_ids).toBeUndefined();expect(data.validation_image_ids).toBeUndefined();expect(data.test_image_ids).toBeUndefined();
   expect(data.review_all_training_backgrounds).toBe(true);
   return route.fulfill({json:{ok:true,task:{task_id:data.task_id,kind:'TRAINING',status:'QUEUED',project_id:'p'}}});
  }
  if(path.endsWith('/revision'))return route.fulfill({json:revision});
  if(path.endsWith('/negative-pool/categories'))return route.fulfill({json:{items:[{id:'reflection',name:'反光',enabled:true}]}});
  if((path.endsWith('/role-page')||path.endsWith('/page'))&&data.negative_pool_only){
   expect(data.algorithm_asset_id).toBe('a');
   if(data.negative_pool_scope)poolScopes.push(String(data.negative_pool_scope));
   const items=['background',...(union?['other-background']:[])].map(id=>({id,filename:id+'.jpg',annotation_state:'confirmed_empty',sample_role:'confirmed_negative'}));
   return route.fulfill({json:{...revision,items,page:1,page_size:40,has_next:union,total:union?42:items.length}});
  }
  if(path.endsWith('/negative-preview'))return route.fulfill({json:{counts:{positive:0,confirmed_negative:1,pending_review:0},pending_count:0,proof_digest:'proof'}});
  if(derived&&path.endsWith('/page')){
   const ids=fixtureIds(data.role).slice((data.page-1)*4,data.page*4);
   return route.fulfill({json:{...revision,items:ids.map(id=>({id,filename:id+'.jpg',annotation_state:'annotated',box_count:1,selectable:true})),page:data.page,page_size:40,has_next:data.page===1}});
  }
  if(derived&&path.endsWith('/selection-reference')){
   const ref='parent-'+data.role;
   selectionMembers.set(ref,fixtureIds(data.role));
   return route.fulfill({json:{selection_ref:ref,count:8,role:data.role}});
  }
  if(derived&&path.endsWith('/selection-derive')){
   expect(data.expected_revisions).toEqual(revision);
   expect(data.parent_ref).toBe('parent-'+data.role);
   expect(data.confirm).toBe(true);
   deriveRequests.push(data);
   const ref='child-'+data.request_id;
   const ids=selectionMembers.get(data.parent_ref)!.filter(id=>!data.excluded_image_ids.includes(id));
   selectionMembers.set(ref,ids);
   if(loseResponse){loseResponse=false;return route.abort('connectionreset');}
   return route.fulfill({json:{selection_ref:ref,parent_ref:data.parent_ref,role:data.role,count:ids.length}});
  }
  if(derived&&path.endsWith('/selection-membership')){
   if(expiredParents.has(data.selection_ref))return route.fulfill({status:422,json:{detail:'冻结素材选择已过期，请重新选择'}});
   return route.fulfill({json:{items:data.image_ids.filter((id:string)=>selectionMembers.get(data.selection_ref)?.includes(id))}});
  }
  if(derived&&path.endsWith('/selection-summary')){
   const ref=data.train_selection_ref||data.test_selection_ref;
   expect(ref).toMatch(/^child-/);
   const count=selectionMembers.get(ref)!.length;
   return route.fulfill({json:{...revision,requested_count:count,matched_count:count,selection_reference:true,positive_label_codes:['smoke']}});
  }
  if(derived&&path.endsWith('/train/start')){
   posts++;
   expect(data.train_image_ids).toEqual([]);expect(data.test_image_ids).toEqual([]);
   expect(data.split_mode).toBe('independent_test_set');
   expect(data.review_all_training_backgrounds).toBe(true);
   expect(selectionMembers.get(data.train_selection_ref)).toEqual(fixtureIds('train'));
   expect(selectionMembers.get(data.test_selection_ref)).toEqual(fixtureIds('test').filter(id=>id!=='test-5'));
   return route.fulfill({json:{ok:true,task:{task_id:data.task_id,kind:'TRAINING',task_type:'TRAINING',status:'QUEUED',project_id:'p'}}});
  }
  if(testPicker&&path.endsWith('/page')&&data.role==='test'){
   const items=[
    {id:'one',annotation_state:'annotated',training_usage:{state:'unused'}},
    {id:'used',annotation_state:'annotated',training_usage:{state:'used',excluded:true}},
    {id:'unknown',annotation_state:'annotated',training_usage:{state:'unknown'}},
    {id:'unannotated',annotation_state:'unannotated',training_usage:{state:'unused'}},
    {id:'eligible',annotation_state:'confirmed_empty',training_usage:{state:'unused'}},
   ].map(row=>({...row,filename:row.id+'.jpg'}));
   return route.fulfill({json:{...revision,items,page:1,page_size:40,has_next:false,total:items.length}});
  }
  if(testPicker&&path.endsWith('/page')&&testSummaryIds.length){
   const items=['one','eligible','safe-train'].map(id=>({id,filename:id+'.jpg',annotation_state:'annotated',box_count:1}));
   return route.fulfill({json:{...revision,items,page:1,page_size:40,has_next:false,total:items.length}});
  }
  if(path.endsWith('/page')){expect(r.method()).toBe('POST');expect(data.page_size).toBeLessThanOrEqual(50);const id=data.page===1?'one':'two';return route.fulfill({json:{...revision,items:[{id,filename:id+'.jpg',annotation_state:'annotated',box_count:1,selectable:true}],page:data.page,page_size:40,has_next:data.page===1,total:null,total_pages:null}})}
  if(testPicker&&path.endsWith('/selection-reference')&&data.role==='test'){
   return route.fulfill({json:{selection_ref:'overlapping-test-ref',count:2,role:'test'}});
  }
  if(testPicker&&path.endsWith('/selection-derive')&&data.role==='test'){
   expect(data.parent_ref).toBe('overlapping-test-ref');
   const separated=data.excluded_image_ids.includes('one');
   return route.fulfill({json:{selection_ref:separated?'separated-test-ref':'overlapping-test-derived',
    parent_ref:data.parent_ref,count:separated?1:2,role:'test'}});
  }
  if(testPicker&&path.endsWith('/selection-reference')&&data.role==='train'){
   return route.fulfill({json:{selection_ref:'revised-train-parent',count:2,role:'train'}});
  }
  if(testPicker&&path.endsWith('/selection-derive')&&data.role==='train'){
   expect(data.parent_ref).toBe('revised-train-parent');
   const separated=data.excluded_image_ids.includes('eligible');
   return route.fulfill({json:{selection_ref:separated?'revised-train-separated':'revised-train-overlap',
    parent_ref:data.parent_ref,count:separated?1:2,role:'train'}});
  }
  if(path.endsWith('/selection-reference')){
   expect(data.request_id).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
   freezeIds.push(data.request_id);
   if(freezeIds.length===1)return route.fulfill({status:503,json:{detail:'暂时无法冻结'}});
   return route.fulfill({json:{selection_ref:'isolated-ref',count:22015}});
  }
  if(testPickerWithFrozenTrain&&path.endsWith('/selection-union')&&data.role==='test'){
   if(String(data.train_selection_ref).startsWith('revised-train-')){
    revisedTrainChecks.push(data);
    expect(data.source_refs).toEqual([{kind:'ordinary',selection_ref:'rechecked-test-ref'}]);
    expect(data.train_image_ids).toBeUndefined();
    if(['revised-train-parent','revised-train-overlap'].includes(data.train_selection_ref)){
     return route.fulfill({status:422,json:{detail:'独立 Test 与训练素材不能重叠'}});
    }
    expect(data.train_selection_ref).toBe('revised-train-separated');
    return route.fulfill({json:{selection_ref:'rechecked-train-test-pair',count:1}});
   }
   testUnionCalls.push(data);
   expect(data.train_selection_ref).toBe('test-train-ref');
   expect(data.train_image_ids).toBeUndefined();
   const source=data.source_refs[0];
   expect(data.source_refs).toHaveLength(1);
   expect(source.kind).toBe('ordinary');
   expect(source.image_ids).toBeUndefined();
   if(source.selection_ref==='overlapping-test-derived'){
    return route.fulfill({status:422,json:{detail:'独立 Test 与训练素材不能重叠'}});
   }
   expect(['separated-test-ref','verified-test-ref']).toContain(source.selection_ref);
   const accepted=source.selection_ref==='verified-test-ref'?'rechecked-test-ref':'verified-test-ref';
   return route.fulfill({json:{selection_ref:accepted,count:1,sources:[source],requested_count:1,deduplicated_count:0}});
  }
  if(derived&&path.endsWith('/selection-union')&&data.role==='test'){
   expect(selectionMembers.get(data.train_selection_ref)).toEqual(fixtureIds('train'));
   expect(data.source_refs).toHaveLength(1);
   const source=data.source_refs[0],ref='child-'+data.request_id;
   const ids=selectionMembers.get(source.selection_ref)!;
   selectionMembers.set(ref,ids);
   return route.fulfill({json:{selection_ref:ref,count:ids.length,sources:[source],requested_count:ids.length,deduplicated_count:0}});
  }
  if(path.endsWith('/selection-union')){
   expect(data.request_id).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
   expect(data.expected_revisions).toEqual(revision);
   expect(data.positive_ref).toBe('isolated-ref');
   expect(data.positive_ids).toEqual([]);
   unionIds.push(data.request_id);
   const prior=unions.get(data.request_id),ref=prior||'union-'+data.request_id;
   unions.set(data.request_id,ref);
   if(unionIds.length===1||unionIds.length===3)return route.abort('connectionreset');
   return route.fulfill({json:{selection_ref:ref,count:22015+data.negative_ids.length}});
  }
  if(testPicker&&path.endsWith('/selection-membership')){
   if(data.role==='test'){
    expect(['overlapping-test-ref','overlapping-test-derived','separated-test-ref','verified-test-ref','rechecked-test-ref']).toContain(data.selection_ref);
    const ids=data.selection_ref.startsWith('overlapping-')?['one','eligible']:['eligible'];
    return route.fulfill({json:{items:data.image_ids.filter((id:string)=>ids.includes(id))}});
   }
   expect(data.role).toBe('train');
   if(String(data.selection_ref).startsWith('revised-train-')){
    const ids=data.selection_ref==='revised-train-separated'?['safe-train']:['eligible','safe-train'];
    return route.fulfill({json:{items:data.image_ids.filter((id:string)=>ids.includes(id))}});
   }
   expect(data.selection_ref).toBe('test-train-ref');
   testMembershipChecks.push(data.image_ids);
   return route.fulfill({json:{items:data.image_ids.filter((id:string)=>id==='one')}});
  }
  if(path.endsWith('/selection-membership'))return route.fulfill({json:{items:['one']}});
  if(path.endsWith('/selection-summary')&&frozen){
   summaries++;
   if(union&&data.train_selection_ref!=='isolated-ref'){
    expect(data.train_selection_ref).toBe(unions.get(unionIds.at(-1)!));
    const count=unionIds.length===2?22016:22017;
    return route.fulfill({json:{...revision,requested_count:count,matched_count:count,selection_reference:true,positive_label_codes:['smoke']}});
   }
   expect(data.train_selection_ref).toBe('isolated-ref');
   expect(data.image_ids||[]).toEqual([]);
   return route.fulfill({json:{...revision,requested_count:22015,matched_count:22015,selection_reference:true,positive_label_codes:['smoke']}});
  }
  if(testPickerWithFrozenTrain&&path.endsWith('/selection-summary')&&data.test_selection_ref){
   const count=data.test_selection_ref==='overlapping-test-derived'?2:1;
   return route.fulfill({json:{...revision,requested_count:count,matched_count:count,selection_reference:true}});
  }
  if(testPicker&&path.endsWith('/selection-summary')&&String(data.train_selection_ref).startsWith('revised-train-')){
   const count=data.train_selection_ref==='revised-train-separated'?1:2;
   return route.fulfill({json:{...revision,requested_count:count,matched_count:count,selection_reference:true,positive_label_codes:['smoke']}});
  }
  if(path.endsWith('/selection-summary')){
   const count=data.image_ids.length;
   if(testPicker&&data.role==='test')testSummaryIds.push(data.image_ids);
   if(pickerCancelRace&&data.summary_only&&data.image_ids.includes('background')){
    await pickerMergeGate;
    return route.fulfill({json:{...revision,requested_count:count,matched_count:count,positive_label_codes:[]}}).catch(()=>{});
   }
   return route.fulfill({json:{...revision,requested_count:count,matched_count:count,eligible_count:count,positive_label_codes:count===1&&data.image_ids[0]==='background'?[]:['smoke'],label_counts:{smoke:2},selection_validation:{...revision,requested_count:count,eligible_count:count,excluded_count:0,unknown_count:0}}});
  }
  if(path.endsWith('/base-resolution')){
   // The page must consume the server's authoritative resolution. This algorithm has
   // no versions at all, so the resolver returns NO_HISTORY and the mother model stays.
   resolutionCalls++;
   return route.fulfill({json:{ok:true,project_id:'p',algorithm_id:'a',
    latest_version:null,latest_trainable_version:null,effective_base_version:null,
    blocked_reason:'NO_HISTORY',latest_block_detail:'',unorderable_version_ids:[],version_count:0,creation_base:{allowed:true,version_id:'',code:'',message:'',solution:''}}});
  }
    if(path.endsWith('/pretrained-bases'))return route.fulfill({json:{ok:true,items:[{version_id:'pt-old',version_name:'历史 PT 甲',ready:false,security_status:'INVALID',class_count:3}]}});
  if(path.endsWith('/compatibility')){
   compatibilityOutputLabels.push(data?.advanced_label_config);
   return route.fulfill({json:{compatible:true,issue_count:0,issue_counts:{},material_revision:1,annotation_revision:1}});
  }
  if(path.endsWith('/train/start')){
   posts++;
   expect(data.advanced_label_config).toEqual(advancedOutputs?expectedOutputLabels:undefined);
   if(mixed||frozen||advancedOutputs)expect(data.review_all_training_backgrounds).toBe(true);
   if(variant==='mixed')expect(data.queue_priority).toBe(51);
   if(overlay){
    expect(data.queue_priority).toBe(37);
    createdId=data.task_id;
    submittedPriority=data.queue_priority;
   }
   if(gatedDevice){expect(data.queue_priority).toBe(37);expect(data.device).toBe('cpu');}
   if(retryDevice)expect(data.queue_priority).toBe(43);
   if(unavailableDevice)expect(data.queue_priority).toBe(44);
   if(schedulerDevice){expect(data.target).toBe('remote');expect(data.device).toBe('auto');}
   expect(data.epochs).toBe(250);expect(data.training_mode).toBe('full');expect(data.train_image_ids).toEqual(frozen?[]:mixed?['one','two','background']:['one','two']);if(frozen)expect(data.train_selection_ref).toBe('isolated-ref');expect(data.train_labels).toEqual(['smoke']);expect(data.validation_percent).toBe(20);expect(data.experiment_percent).toBe(20);expect(data.gpu_policy).toBe('exclusive');expect(data.expected_material_revision).toBe(1);
   if(unknownCreation){
    createdId=data.task_id;
    await creationGate;
    return route.fulfill({status:503,json:{detail:'创建回执传输中断'}});
   }
   if(rejectedCreation)return route.fulfill({status:422,json:{detail:'素材资格已变更，请重新检查草稿'}});
   return route.fulfill({json:{ok:true,task:{task_id:data.task_id,kind:'TRAINING',task_type:'TRAINING',status:'QUEUED',project_id:'p'}}});
  }
  if(path.endsWith('/transfer-plan')){
   if(previewRace&&data.model==='long-model-a.pt'){
    await new Promise<void>(resolve=>{heldPreviews.set(data.model,resolve)});
    return route.fulfill({status:503,json:{detail:'旧母模型请求失败'}}).catch(()=>{});
   }
   if(advancedOutputs){
    if(!data.train_labels.includes('smoke'))return route.fulfill({json:{ok:true,preview:null}});
    expect(data.framework).toBe('ultralytics');
    const custom=data.advanced_label_config.length>0;
    if(custom)expect(data.advanced_label_config).toEqual(expectedOutputLabels);
    return route.fulfill({json:{ok:true,preview:{
     resolved_strategy:'full_inherit',mapped_class_count:1,new_class_count:0,
     plan_digest:custom?'isolated-custom-plan':'isolated-default-plan',
     source:{label:'母模型',asset_id:'pt-fixture',nc:1},target:{nc:1},
     classes:[{target_class_id:0,target_code:'smoke',target_output_name:custom?'Smoke_Detector':'smoke',
      source_class_id:0,source_name:'Smoke',status:'mapped',decision:'automatic'}],
     source_classes:[{class_id:0,name:'Smoke'}],
    }}});
   }
   return route.fulfill({json:{ok:true,preview:{resolved_strategy:'mapped_transfer',requested_strategy:'auto',explanation:'',mapped_class_count:0,new_class_count:1,plan_digest:'vue-fixture-plan',source:{label:previewRace?'当前母模型版本乙':'母模型',asset_id:'pt-fixture',nc:2},target:{nc:1},classes:[{target_class_id:0,target_code:'smoke',target_output_name:'smoke',source_class_id:null,source_name:null,status:'newly_initialized',decision:'unmatched'}],source_classes:[{class_id:0,name:'smoke'}]}}});
  }
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.592'}});
  throw new Error('Unexpected API '+path);
 });
 if(draftDevice){
  const actorKey=JSON.stringify(['local','测试']);
  const receiptScope=JSON.stringify(['training-v2',actorKey,'p','a','','','','']);
  const draftKey='native-training:'+JSON.stringify([receiptScope,'']);
  await page.addInitScript(([key,value])=>sessionStorage.setItem(key,value),[draftKey,
   JSON.stringify({draft:{algorithmId:'a',baseVersionId:'',trainingMode:'full',priority:41,resource:{device:'cpu'}},train:{ids:[],count:0}}),
  ]);
 }
 if(testPickerWithFrozenTrain){
  const scope=JSON.stringify(['training-v2',JSON.stringify(['local','测试']),'p','a','','','','']);
  const selection={ids:[],reference:'test-train-ref',count:22015};
  await page.addInitScript(([key,value])=>{if(!sessionStorage.getItem(key))sessionStorage.setItem(key,value)},[
   'native-training:'+JSON.stringify([scope,'']),
   JSON.stringify({draft:{algorithmId:'a',baseVersionId:'',trainingMode:'full',trainSelectionRef:selection.reference,
    trainSelectionCount:selection.count,splitMode:'independent_test_set'},train:selection,positive:selection}),
  ]);
 }
 const listURL='/app/#/projects/p/training/tasks?query=原列表';
 const creation=page.getByRole('dialog',{name:'创建训练任务',exact:true});
 if(overlay){
  await page.setViewportSize({width:1440,height:900});
  await page.goto(listURL);
  await expect(page.getByRole('row').filter({hasText:'历史失败任务'})).toContainText('失败');
  await expect(page.getByRole('row').filter({hasText:'已有训练任务'})).toBeVisible();
  await page.getByRole('button',{name:'新建训练'}).click();
  await expect(creation).toBeVisible();
  const bounds=await creation.locator('.el-dialog').boundingBox();
  expect(bounds).not.toBeNull();
  expect(Math.abs(bounds!.x-(1440-bounds!.width)/2)).toBeLessThan(2);
  await expect(page).toHaveURL(/training\/tasks\?query=/);
  await creation.getByRole('button',{name:/原生训练算法 a/}).click();
  await expect(creation.locator('[aria-current=step]')).toHaveText('1 数据与模型');
  await creation.getByRole('region',{name:'模型与训练资源'}).waitFor();
  await page.screenshot({path:info.outputPath('vue-creation-data-1440x900.png'),animations:'disabled'});
 }else await page.goto('/app/#/projects/p/training/create?algorithm=a');
 if(gatedDevice){
  const deviceField=page.locator('[data-device-state]');
  const deviceSelect=deviceField.getByRole('combobox',{name:'训练设备'});
  await expect(page.getByRole('region',{name:'模型与训练资源'})).toBeVisible();
  await expect(page.getByRole('button',{name:'核验并创建训练',exact:true})).toBeVisible();
  await expect(deviceSelect).toBeDisabled();
  await expect(page.locator('[data-device-state="loading"]')).toBeVisible();
  await expect(page.getByText('正在读取训练设备，完成后选择…')).toBeVisible();
  const priority=page.locator('.el-form-item').filter({hasText:'队列优先级'}).getByRole('spinbutton');
  await priority.fill('37');
  await priority.press('Tab');
  await expect(priority).toHaveValue('37');
  await page.getByRole('button',{name:'核验并创建训练',exact:true}).click();
  await expect(page.locator('.el-alert--error')).toContainText('训练设备仍在读取');
  await expect(page.getByRole('button',{name:'确认核验并创建',exact:true})).toHaveCount(0);
  expect(posts).toBe(0);
  await priority.press('Enter');
  await page.waitForTimeout(120);
  await expect(page.locator('.el-alert--error')).toContainText('训练设备仍在读取');
  await expect(page.getByRole('button',{name:'确认核验并创建',exact:true})).toHaveCount(0);
  expect(posts).toBe(0);
  expect(deviceRequestCount).toBe(1);
  releaseDevice();
  await expect(page.locator('[data-device-state="ready"]')).toBeVisible();
  await expect(deviceSelect).toBeEnabled();
  await expect(priority).toHaveValue('37');
  await deviceSelect.press('ArrowDown');
  await expect(page.getByRole('option',{name:'隔离CPU',exact:true})).toBeEnabled();
  await page.getByRole('option',{name:'隔离CPU',exact:true}).click();
  await expect(deviceField).toContainText('隔离CPU');
  expect(deviceRequestCount).toBe(1);
 }
 if(schedulerDevice){
  const deviceField=page.locator('[data-device-state]');
  await expect(page.locator('[data-device-state="loading"]')).toBeVisible();
  await expect(page.getByRole('button',{name:'核验并创建训练',exact:true})).toBeVisible();
  const priority=page.locator('.el-form-item').filter({hasText:'队列优先级'}).getByRole('spinbutton');
  await priority.fill('55');
  await priority.press('Tab');
  await expect(priority).toHaveValue('55');
  expect(posts).toBe(0);
 }
 if(retryDevice||unavailableDevice){
  const deviceField=page.locator('[data-device-state]');
  const deviceSelect=deviceField.getByRole('combobox',{name:'训练设备'});
  const expectedState=retryDevice?'failed':'unavailable';
  const expectedPriority=retryDevice?'43':'44';
  await expect(page.locator(`[data-device-state="${expectedState}"]`)).toBeVisible();
  await expect(deviceField.getByRole('alert')).toContainText(retryDevice?'训练设备读取失败':'训练设备暂不可用');
  await expect(deviceSelect).toBeDisabled();
  await expect(page.getByRole('button',{name:'核验并创建训练',exact:true})).toBeVisible();
  await expect(page.locator('.el-alert--error')).toHaveCount(0);
  const priority=page.locator('.el-form-item').filter({hasText:'队列优先级'}).getByRole('spinbutton');
  await priority.fill(expectedPriority);
  await priority.press('Tab');
  await expect(priority).toHaveValue(expectedPriority);
  const optionReads=trainingOptionsReads,resolutionReads=resolutionCalls;
  await deviceField.getByRole('button',{name:'重试读取',exact:true}).click();
  await expect(page.locator('[data-device-state="ready"]')).toBeVisible();
  await expect(deviceSelect).toBeEnabled();
  await expect(priority).toHaveValue(expectedPriority);
  expect(deviceRequestCount).toBe(2);
  expect(trainingOptionsReads).toBe(optionReads);
  expect(resolutionCalls).toBe(resolutionReads);
  expect(posts).toBe(0);
 }
 if(draftDevice){
  const deviceField=page.locator('[data-device-state]');
  const deviceSelect=deviceField.getByRole('combobox',{name:'训练设备'});
  const priority=page.locator('.el-form-item').filter({hasText:'队列优先级'}).getByRole('spinbutton');
  await expect(page.locator('[data-device-state="loading"]')).toBeVisible();
  await expect(priority).toHaveValue('41');
  releaseDevice();
  await expect(page.locator('[data-device-state="ready"]')).toBeVisible();
  await expect(deviceSelect).toBeEnabled();
  await expect(priority).toHaveValue('41');
  await expect(deviceField).toContainText('隔离CPU');
  expect(deviceRequestCount).toBe(1);
  expect(trainingOptionsReads).toBe(1);
  return;
 }
 if(staleAlgorithmDevice||staleProjectDevice){
  const deviceField=page.locator('[data-device-state]');
  await expect(page.locator('[data-device-state="loading"]')).toBeVisible();
  expect(deviceRequestCount).toBe(1);
  if(staleAlgorithmDevice)await page.goto('/app/#/projects/p/training/create?algorithm=b');
  else await page.goto('/app/#/projects/q/training/create?algorithm=a');
  await expect(page.locator('[data-device-state="ready"]')).toBeVisible({timeout:10000});
  expect(deviceRequestCount).toBe(2);
  const select=page.locator('[data-device-state]').getByRole('combobox',{name:'训练设备'});
  await expect(select).toBeEnabled();
  await select.press('ArrowDown');
  await expect(page.getByRole('option',{name:'新设备',exact:true})).toBeVisible();
  await expect(page.getByRole('option',{name:'旧设备',exact:true})).toHaveCount(0);
  await page.keyboard.press('Escape');
  releaseDevice();
  await page.waitForTimeout(250);
  await expect(page.locator('[data-device-state="ready"]')).toBeVisible();
  await expect(deviceField).toContainText('自动');
  await select.press('ArrowDown');
  await expect(page.getByRole('option',{name:'新设备',exact:true})).toBeVisible();
  await expect(page.getByRole('option',{name:'旧设备',exact:true})).toHaveCount(0);
  expect(posts).toBe(0);
  return;
 }
 // Every variant must consult the authoritative resolution exactly as the page loads,
 // and a NO_HISTORY answer must not block the form with a warning.
 await expect.poll(()=>resolutionCalls).toBeGreaterThan(0);
 await expect(page.locator('.el-alert--warning')).toHaveCount(0);
 if(providerScope){
  const model=page.locator('.el-form-item').filter({has:page.getByText('母模型',{exact:true})}).getByRole('combobox');
  const selectedModel=page.getByRole('complementary',{name:'训练摘要'});
  await model.press('ArrowDown');
  await page.getByRole('option',{name:/工业视觉检测母模型长名称版本甲/}).click();
  await expect(selectedModel).toContainText('long-model-a.pt');
  await page.reload();
  await expect(selectedModel).toContainText('long-model-a.pt');
  provider='changlian';
  await page.reload();
  await expect(selectedModel).toContainText('yolo11n.pt');
  const legacyKey='training-create-pending:'+JSON.stringify(['测试','p','a']);
  const legacyRaw='{"taskId":"legacy-owner-unverified"}';
  await page.evaluate(([key,raw])=>sessionStorage.setItem(key,raw as string),[legacyKey,legacyRaw]);
  await page.reload();
  const legacyRegion=page.getByRole('region',{name:'历史训练回执核对'});
  await expect(legacyRegion).toBeVisible();
  await expect(legacyRegion).toContainText('历史训练回执已损坏或身份不完整，已保留原记录；不会覆盖或删除。');
  await expect(page.getByRole('button',{name:'核验并创建训练',exact:true})).toBeDisabled();
  expect(await page.evaluate(key=>sessionStorage.getItem(key),legacyKey)).toBe(legacyRaw);
  expect(posts).toBe(0);
  const legacyKeys=await page.evaluate(()=>Object.keys(sessionStorage).filter(key=>key.startsWith('training-create-pending:')));
  expect(legacyKeys).toEqual([legacyKey]);
  expect(paths.filter(path=>path.includes('/training-create-recovery/'))).toEqual([]);
  expect(paths.filter(path=>/\/release|pending/.test(path))).toEqual([]);
  await page.setViewportSize({width:1440,height:900});
  await page.screenshot({path:'../test-results/vue-catalog/training-legacy-receipt-1440x900.png',animations:'disabled'});
  return;
 }
 if(previewRace){
  const model=page.locator('.el-form-item').filter({has:page.getByText('母模型',{exact:true})}).getByRole('combobox');
  await model.press('ArrowDown');
  const oldRequest=page.waitForRequest(request=>request.url().endsWith('/transfer-plan')&&request.postDataJSON()?.model==='long-model-a.pt');
  await page.getByRole('option',{name:/工业视觉检测母模型长名称版本甲/}).click();
  const old=await oldRequest;
  const cancelled=page.waitForEvent('requestfailed',{predicate:request=>request===old,timeout:2500});
  await model.press('ArrowDown');
  await page.getByRole('option',{name:/工业视觉检测母模型长名称版本乙/}).click();
  try{await cancelled}finally{heldPreviews.get('long-model-a.pt')?.()}
  const plan=page.locator('[data-vue-model-transfer-plan]');
  await expect(plan).toContainText('当前母模型版本乙');
  await expect(plan).not.toContainText('旧母模型请求失败');
  await expect(plan.getByRole('combobox',{name:'来源母模型'})).toHaveCount(0);
  expect(trainingOptionsReads).toBe(1);
  await page.setViewportSize({width:1440,height:900});
  await plan.screenshot({path:'../test-results/vue-catalog/training-transfer-preview-1440x900.png',animations:'disabled'});
  expect(posts).toBe(0);
  return;
 }
 if(variant==='ordinary'){
  await expect(page.getByRole('button',{name:'核验并创建训练',exact:true})).toBeVisible();
  await expect(page.getByRole('region',{name:'模型与训练资源'})).toBeVisible();
 await page.setViewportSize({width:1440,height:900});
 await page.screenshot({path:'../test-results/vue-catalog/training-create-base-resources-1440x900.png',fullPage:true,animations:'disabled'});
  await page.screenshot({path:'../test-results/vue-catalog/native-training-form.png',animations:'disabled'});
  await expect(page.getByRole('complementary',{name:'训练摘要'})).toContainText('隔离CPU');
  const switcher=page.getByRole('button',{name:'切换算法'});
  await switcher.click();
  const chooser=page.getByRole('dialog',{name:'选择训练算法'});
  await expect(chooser.getByRole('button',{name:/原生训练算法 a 当前算法/})).toBeDisabled();
  await expect(chooser.getByRole('button',{name:/原生训练算法 b/})).toBeEnabled();
  await uxSample(page,'training-create-algorithm-picker');
  const search=chooser.getByRole('textbox',{name:'搜索算法'});
  await search.fill('无匹配');
  await search.press('Enter');
  await expect(chooser.getByText('没有匹配的算法')).toBeVisible();
  await search.fill('原生训练');
  await search.press('Enter');
  await expect(chooser.getByRole('button',{name:/原生训练算法 a 当前算法/})).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(chooser).toBeHidden();
  const motherCheck=page.locator('.el-form-item').filter({has:page.getByText('母模型',{exact:true})}).getByRole('combobox');
  await motherCheck.press('ArrowDown');
  const modelOptions=page.getByRole('listbox').filter({has:page.getByRole('option',{name:/工业视觉检测母模型长名称版本甲/})});
  await expect(modelOptions.getByRole('option',{name:/工业视觉检测母模型长名称版本甲/})).toBeEnabled();
  await expect(modelOptions.getByRole('option',{name:/工业视觉检测母模型长名称版本乙/})).toBeEnabled();
  await expect(page.getByRole('option',{name:/不可用母模型/})).toHaveCount(0);
  await uxSample(page,'training-mother-model-options');
  await page.keyboard.press('Escape');
  if(process.env.MC_UI3A_EVIDENCE){
   const mother=page.locator('.el-form-item').filter({has:page.getByText('母模型',{exact:true})}).getByRole('combobox');
   for(const [width,height] of [[1280,720],[1440,900],[1920,1080]]){
    await page.setViewportSize({width,height});
    await page.screenshot({path:`${process.env.MC_UI3A_EVIDENCE}/training-create-${width}x${height}.png`,animations:'disabled'});
    await mother.press('ArrowDown');
    const options=page.getByRole('listbox').filter({has:page.getByRole('option',{name:/yolo11n\.pt/i})});
    await expect(options).toBeVisible();
    await page.screenshot({path:`${process.env.MC_UI3A_EVIDENCE}/mother-model-open-${width}x${height}.png`,animations:'disabled'});
    await page.keyboard.press('Escape');
    await expect(options).toBeHidden();
   }
  }
 }
 if(fixedZip){
  await page.locator('.el-form-item').filter({hasText:'划分模式'}).locator('.el-select__wrapper').click();
  await page.getByRole('option',{name:'按 ZIP 来源固定划分'}).click();
  await page.getByText('zip-one · 4 张',{exact:true}).click();
  await page.locator('label.el-checkbox').filter({has:page.getByRole('checkbox',{name:'smoke',exact:true})}).click();
  await page.getByRole('button',{name:'预览固定划分'}).click();
  await expect(page.getByRole('row',{name:/Train/})).toBeVisible();
  const fixedBackground=page.locator('label.el-checkbox').filter({hasText:'我确认审核本次训练范围内全部背景素材'});
  await fixedBackground.click();
  await expect(fixedBackground.locator('input')).toBeChecked();
  await expect(page.getByRole('row',{name:/Train/})).toBeVisible();
  await page.getByRole('button',{name:'核验并创建训练',exact:true}).click();
  await page.getByRole('button',{name:'确认核验并创建',exact:true}).click();
  await expect.poll(()=>posts).toBe(1);
  return;
 }
 const picker=page.locator('.training-materials');
 if(testPicker){
  const testButton=page.getByRole('button',{name:/选择独立 Test/});
  if(!testPickerWithFrozenTrain){
   await page.locator('.el-form-item').filter({hasText:'划分模式'}).locator('.el-select__wrapper').click();
   await page.getByRole('option',{name:'独立 Test',exact:true}).click();
   await testButton.click();
   const draftedTest=picker.getByRole('checkbox',{name:'选择 one.jpg',exact:true});
   await expect(draftedTest).toBeEnabled();
   await draftedTest.press('Space');
   await expect(draftedTest).toBeChecked();
   await picker.getByRole('button',{name:'取消',exact:true}).click();
   await expect(picker).toBeHidden();
   await page.getByRole('button',{name:/选择训练素材.*正样本组/}).click();
   await picker.getByRole('button',{name:'选择本页',exact:true}).click();
   await picker.getByRole('button',{name:'确认选择',exact:true}).click();
   await expect(picker).toBeHidden();
  }
  await testButton.click();
  await expect(picker.getByRole('checkbox',{name:'选择 eligible.jpg',exact:true})).toBeEnabled();
  for(const [filename,reason] of [['one','已在本次 Train 范围'],['used','当前范围受训练历史限制'],
   ['unknown','独立 Test 需要可核验的训练历史'],['unannotated','独立 Test 需要正式标注']]){
   await expect(picker.getByRole('checkbox',{name:`选择 ${filename}.jpg`,exact:true})).toBeDisabled();
   await expect(picker.getByRole('row').filter({hasText:`${filename}.jpg`})).toContainText(reason);
  }
  if(!testPickerWithFrozenTrain){
   await expect(picker.getByRole('checkbox',{name:'选择 one.jpg',exact:true})).toBeChecked();
   await picker.getByRole('button',{name:'确认选择',exact:true}).click();
   await expect(picker.getByRole('alert')).toContainText('独立 Test 与训练素材不能重叠');
   expect(testSummaryIds).toEqual([]);
   await picker.getByRole('button',{name:'清除选择',exact:true}).click();
  }
  await picker.getByRole('button',{name:'选择本页',exact:true}).click();
  await picker.getByRole('button',{name:'确认选择',exact:true}).click();
  await expect(picker).toBeHidden();
  await expect(testButton).toContainText('1 张');
  expect(testSummaryIds).toEqual([['eligible']]);
  expect(testMembershipChecks).toEqual(testPickerWithFrozenTrain?[['one','used','unknown','unannotated','eligible'],['eligible']]:[]);
  if(!testPickerWithFrozenTrain){
   await testButton.click();
   await picker.getByRole('button',{name:'清除选择',exact:true}).click();
   await picker.getByRole('button',{name:'冻结全部筛选结果',exact:true}).click();
   await expect(picker.locator('.frozen-range')).toContainText('已冻结 2 张');
   await picker.getByRole('button',{name:'确认选择',exact:true}).click();
   await expect(picker.getByRole('alert')).toContainText('独立 Test 与训练素材不能重叠');
   await expect(testButton).toContainText('1 张');
   expect(testSummaryIds).toEqual([['eligible']]);
   await picker.getByRole('button',{name:'取消',exact:true}).click();
   const trainButton=page.getByRole('button',{name:/选择训练素材.*正样本组/});
   await trainButton.click();
   const testMember=picker.getByRole('checkbox',{name:'选择 eligible.jpg',exact:true});
   await expect(testMember).toBeEnabled();
   await testMember.press('Space');
   await picker.getByRole('button',{name:'确认选择',exact:true}).click();
   await expect(picker.getByRole('alert')).toContainText('独立 Test 与训练素材不能重叠');
   await expect(trainButton).toContainText('1 张');
   await expect(testButton).toContainText('1 张');
   await testMember.press('Space');
   await picker.getByRole('checkbox',{name:'选择 safe-train.jpg',exact:true}).press('Space');
   await picker.getByRole('button',{name:'确认选择',exact:true}).click();
   await expect(picker).toBeHidden();
   await expect(trainButton).toContainText('2 张');
   await expect(testButton).toContainText('1 张');
   await trainButton.click();
   await picker.getByRole('button',{name:'清除选择',exact:true}).click();
   await picker.getByRole('button',{name:'冻结全部筛选结果',exact:true}).click();
   await expect(picker.locator('.frozen-range')).toContainText('已冻结 2 张');
   await picker.getByRole('button',{name:'确认选择',exact:true}).click();
   await expect(picker.getByRole('alert')).toContainText('独立 Test 与训练素材不能重叠');
   await expect(trainButton).toContainText('2 张');
  }else{
   await testButton.click();
   await picker.getByRole('button',{name:'清除选择',exact:true}).click();
   await picker.getByRole('button',{name:'冻结全部筛选结果',exact:true}).click();
   await expect(picker.locator('.frozen-range')).toContainText('已冻结 2 张');
   await picker.getByRole('button',{name:'确认选择',exact:true}).click();
   await expect(picker.getByRole('alert')).toContainText('独立 Test 与训练素材不能重叠');
   await expect(testButton).toContainText('1 张');
   const overlap=picker.getByRole('checkbox',{name:'选择 one.jpg',exact:true});
   await overlap.press('Space');
   await expect(picker.locator('.frozen-range')).toContainText('已排除 1 张');
   await picker.getByRole('button',{name:'确认选择',exact:true}).click();
   await expect(picker).toBeHidden();
   await expect(testButton).toContainText('1 张');
   expect(testUnionCalls).toHaveLength(2);
   expect(testUnionCalls[1].request_id).not.toBe(testUnionCalls[0].request_id);
   await testButton.click();
   await picker.getByRole('button',{name:'确认选择',exact:true}).click();
   await expect(picker).toBeHidden();
   expect(testUnionCalls).toHaveLength(2);
   // A previously accepted Test reference stays verifiable without its browser edit journal.
   await page.evaluate(()=>{
    for(const key of Object.keys(sessionStorage)){
     if(key.startsWith('training-frozen-edit:')&&JSON.parse(key.slice('training-frozen-edit:'.length))[6]==='test')sessionStorage.removeItem(key);
     if(key.startsWith('training-union:')&&JSON.parse(key.slice('training-union:'.length))[2]==='test')sessionStorage.removeItem(key);
    }
   });
   await page.reload();
   await testButton.click();
   await picker.getByRole('button',{name:'确认选择',exact:true}).click();
   await expect(picker).toBeHidden();
   expect(testUnionCalls).toHaveLength(3);
   expect(testUnionCalls[2].source_refs).toEqual([{kind:'ordinary',selection_ref:'verified-test-ref'}]);
   await testButton.click();
   await picker.getByRole('button',{name:'确认选择',exact:true}).click();
   await expect(picker).toBeHidden();
   expect(testUnionCalls).toHaveLength(3);
   const trainButton=page.getByRole('button',{name:/选择训练素材.*正样本组/});
   await trainButton.click();
   await picker.getByRole('button',{name:'清除选择',exact:true}).click();
   await picker.getByRole('button',{name:'冻结全部筛选结果',exact:true}).click();
   await expect(picker.locator('.frozen-range')).toContainText('已冻结 2 张');
   await picker.getByRole('button',{name:'确认选择',exact:true}).click();
   await expect(picker.getByRole('alert')).toContainText('独立 Test 与训练素材不能重叠');
   await expect(trainButton).toContainText('22015 张');
   const overlapTrain=picker.getByRole('checkbox',{name:'选择 eligible.jpg',exact:true});
   await expect(overlapTrain).toBeChecked();
   await overlapTrain.press('Space');
   await picker.getByRole('button',{name:'确认选择',exact:true}).click();
   await expect(picker).toBeHidden();
   await expect(trainButton).toContainText('1 张');
   await expect(testButton).toContainText('1 张');
   expect(revisedTrainChecks).toHaveLength(2);
   expect(revisedTrainChecks[1].request_id).not.toBe(revisedTrainChecks[0].request_id);
   await trainButton.click();
   await picker.getByRole('button',{name:'清除选择',exact:true}).click();
   const selectedTestImage=picker.getByRole('checkbox',{name:'选择 eligible.jpg',exact:true});
   await selectedTestImage.press('Space');
   await picker.getByRole('button',{name:'确认选择',exact:true}).click();
   await expect(picker.getByRole('alert')).toContainText('独立 Test 与训练素材不能重叠');
   await expect(trainButton).toContainText('1 张');
   await expect(testButton).toContainText('1 张');
  }
  expect(posts).toBe(0);
  return;
 }
 if(pickerCancelRace){
  const openNegatives=page.getByRole('button',{name:/从公共池添加负样本/});
  await openNegatives.click();
  await expect(picker).toContainText('background.jpg');
  await picker.getByRole('button',{name:'选择本页',exact:true}).click();
  const pending=page.waitForRequest(request=>request.url().endsWith('/selection-summary')&&request.postDataJSON().summary_only);
  await picker.getByRole('button',{name:'应用负样本选择'}).click();
  const original=await pending;
  const stopped=page.waitForEvent('requestfailed',{predicate:request=>request===original,timeout:3000}).then(()=>true,()=>false);
  try{
   await page.keyboard.press('Escape');
   await expect(picker).toBeHidden();
   const openPositives=page.getByRole('button',{name:/选择训练素材.*正样本组/});
   await expect(openPositives).toBeEnabled({timeout:2000});
   await openPositives.click();
   await expect(picker).toContainText('one.jpg');
  } finally{releasePickerMerge()}
  expect(await stopped).toBe(true);
  await expect(picker).toBeVisible();
  await expect(openNegatives).toContainText('0 张');
  await picker.getByRole('button',{name:'选择本页',exact:true}).click();
  await picker.getByRole('button',{name:'确认选择',exact:true}).click();
  await expect(picker).toBeHidden();
  await expect(page.getByText(/合并后 1 张/)).toBeVisible();
  expect(posts).toBe(0);
  return;
 }
 const backgroundLabel=page.locator('label.el-checkbox').filter({hasText:'我确认审核本次训练范围内全部背景素材'});
 if(derived){
  const freeze=picker.getByRole('button',{name:'冻结全部筛选结果',exact:true});
  const confirm=picker.getByRole('button',{name:'确认选择',exact:true});
  const showTrain=()=>page.getByRole('button',{name:/选择训练素材/}).click();
  const byFile=(name:string)=>picker.locator('.el-checkbox').filter({has:page.getByRole('checkbox',{name:new RegExp('^选择 '+name)})});
  await showTrain();
  const sourceSelect=picker.locator('.el-select__wrapper').filter({has:page.getByRole('combobox',{name:'素材来源'})});
  await sourceSelect.click();
  await page.getByRole('option',{name:'公共池'}).click();
  await expect(sourceSelect).toContainText('公共池');
  await byFile('background').click();
  await expect(picker.locator('.scope-summary')).toContainText('项目公共负样本池 1 张');
  await expect(picker.locator('.scope-summary')).toContainText('去重后 1 张');
  await uxSample(page,'native-training-source-pool');
  await sourceSelect.click();
  await page.getByRole('option',{name:'普通素材'}).click();
  await expect(sourceSelect).toContainText('普通素材');
  await expect(picker.locator('.scope-summary')).toContainText('项目公共负样本池 1 张');
  await uxSample(page,'native-training-source-combined');
  await picker.getByRole('button',{name:'清除选择'}).click();
  await expect(picker.locator('.scope-summary')).toContainText('去重后 0 张');
  await freeze.click();
  await expect(picker.locator('.frozen-range')).toContainText('已冻结 8 张');
  await picker.getByRole('button',{name:'下一页',exact:true}).click();
  await byFile('train-5').click();
  await expect(picker.locator('.frozen-range')).toContainText('已选 7 张 · 已排除 1 张');
  await uxSample(page,'native-train-excluded');
  expect(deriveRequests).toHaveLength(0);
  await confirm.click();
  await expect(picker.getByRole('alert')).toBeVisible();
  await page.reload();
  await showTrain();
  await expect(picker.locator('.frozen-range')).toContainText('已选 7 张');
  await confirm.click();
  await expect(picker).toBeHidden();
  expect(deriveRequests).toHaveLength(2);
  expect(deriveRequests[0].request_id).toBe(deriveRequests[1].request_id);
  await showTrain();
  await picker.getByRole('button',{name:'下一页',exact:true}).click();
  await byFile('train-5').click();
  await expect(picker.locator('.frozen-range')).toContainText('已选 8 张 · 已排除 0 张');
  await confirm.click();
  await expect(picker).toBeHidden();
  expect(deriveRequests[2].excluded_image_ids).toEqual([]);
  expect(deriveRequests[2].request_id).not.toBe(deriveRequests[1].request_id);
  // A newer seven-member edit must not be answered with the confirmed eight-member receipt.
  await showTrain();
  await picker.getByRole('button',{name:'下一页',exact:true}).click();
  await byFile('train-5').click();
  await expect(picker.locator('.frozen-range')).toContainText('已选 7 张 · 已排除 1 张');
  expiredParents.add('parent-train');
  await page.reload();
  await showTrain();
  await expect(picker.locator('.frozen-range')).toContainText('原冻结范围已过期');
  await expect(picker.locator('.frozen-range')).toContainText('已确认 8 张');
  await expect(picker.locator('.frozen-range')).toContainText('尚未确认');
  await expect(picker.getByRole('checkbox',{name:'选择 train-1.jpg',exact:true})).toBeDisabled();
  await uxSample(page,'native-expired-parent-live-child');
  await confirm.click();
  await expect(picker.getByRole('alert')).toContainText('尚未确认的排除修改无法提交');
  expect(deriveRequests).toHaveLength(3);
  await picker.getByRole('button',{name:'改用已确认的 8 张',exact:true}).click();
  await expect(picker.locator('.frozen-range')).toContainText('已确认 8 张，可继续使用');
  await confirm.click();
  await expect(picker).toBeHidden();
  expect(deriveRequests).toHaveLength(3);

  await page.locator('.el-form-item').filter({hasText:'划分模式'}).locator('.el-select__wrapper').click();
  await page.getByRole('option',{name:/独立.*Test/}).click();
  await page.getByRole('button',{name:/选择独立.*Test/}).click();
  await freeze.click();
  await expect(picker.locator('.frozen-range')).toContainText('已冻结 8 张');
  await picker.getByRole('button',{name:'下一页',exact:true}).click();
  await byFile('test-5').click();
  await uxSample(page,'native-independent-test-excluded');
  await confirm.click();
  await expect(picker).toBeHidden();
  expect(deriveRequests.at(-1).role).toBe('test');
  await page.getByText('smoke',{exact:true}).first().click();
  await backgroundLabel.click();
  await expect(backgroundLabel.locator('input')).toBeChecked();
  await page.getByRole('button',{name:'核验并创建训练',exact:true}).click();
  await page.getByRole('button',{name:'确认核验并创建',exact:true}).click();
  await expect.poll(()=>posts).toBe(1);
  return;
 }
 async function selectBackground(){
  await page.getByRole('button',{name:/从公共池添加负样本/}).click();
  await expect(picker).toContainText('background.jpg');
  await picker.getByRole('button',{name:'选择本页',exact:true}).click();
  await picker.getByRole('button',{name:'应用负样本选择'}).click();
  await expect(picker).toBeHidden();
 }
 if(variant==='negative-first')await selectBackground();
 if(variant==='mixed'){
  await backgroundLabel.click();
  await expect(backgroundLabel.locator('input')).toBeChecked();
 }
 await page.getByRole('button',{name:/选择训练素材/}).click();
 if(variant==='ordinary'){
  await picker.getByText('范围详情',{exact:true}).click();
  await expect(picker.getByRole('link',{name:'完整训练选材工作台'})).toHaveCount(0);
  await picker.getByText('范围详情',{exact:true}).click();
  if(process.env.MC_UI3B_EVIDENCE){
   const status=picker.getByRole('combobox',{name:'标注状态'});
   for(const [width,height] of [[1280,720],[1440,900],[1920,1080]]){
    await page.setViewportSize({width,height});
    await status.press('ArrowDown');
    await expect(page.getByRole('option',{name:'正式确认零框'})).toBeVisible();
    await page.screenshot({path:`${process.env.MC_UI3B_EVIDENCE}/training-picker-open-${width}x${height}.png`,animations:'disabled'});
    await page.keyboard.press('Escape');
   }
  }
 }
 if(frozen){
  const freeze=picker.getByRole('button',{name:'冻结全部筛选结果',exact:true});
  await freeze.click();await expect(picker).toContainText('暂时无法冻结');await freeze.click();
  await expect(picker).toContainText('已冻结 22015 张');expect(freezeIds).toHaveLength(2);expect(freezeIds[0]).toBe(freezeIds[1]);
  await picker.getByRole('button',{name:'确认选择',exact:true}).click();
  await expect(page.getByRole('button',{name:/选择训练素材.*22015/})).toBeVisible();
  if(union){
   // No synced version: the page stays on the public mother model and a
   // historical PT is never rendered as a selectable base.
   await expect(page.getByText(/历史 PT 甲/)).toHaveCount(0);
   await expect(page.locator('.base-card[aria-label="自动继承训练基座"]')).toHaveCount(0);
   await expect(page.locator('.el-form-item').filter({hasText:'训练基座'})).toHaveCount(0);
   await expect(page.locator('.el-form-item').filter({hasText:'母模型'})).toHaveCount(1);
   async function openPool(){
    await page.getByRole('button',{name:/从公共池添加负样本/}).click();
    await expect(picker).toContainText('background.jpg');
    // The same draft-level history policy applies to pool negatives and is visible.
    await expect(picker).toContainText('训练历史筛选：仅本算法未训练素材');
    await expect(picker).toContainText('负样本与普通素材使用同一策略');
    // Negative materials are Train-only; normal entry offers only the project public pool.
    await expect(picker.getByText('仅供 Train',{exact:true})).toBeVisible();
    // The server total is shown as-is; the page never derives it from page length.
    await expect(picker.getByText('匹配 42 张',{exact:true})).toBeVisible();
    await expect(picker.getByRole('button',{name:'下一页',exact:true})).toBeEnabled();
    const sourceSelect=()=>picker.locator('.el-select__wrapper').filter({has:page.getByRole('combobox',{name:'素材来源'})});
    const chooseSource=async(label:string)=>{const option=page.getByRole('option',{name:label,exact:true});await option.scrollIntoViewIfNeeded();await option.click();};
    await expect(sourceSelect()).toContainText('公共池');
    await expect.poll(()=>poolScopes).toContain('project');
    await sourceSelect().click();
    await expect(page.getByRole('option',{name:'算法池',exact:true})).toHaveCount(0);
    await page.keyboard.press('Escape');
   }
   const apply=picker.getByRole('button',{name:'应用负样本选择'});
   await openPool();
   await picker.locator('.el-checkbox').filter({has:page.getByRole('checkbox',{name:'选择 background.jpg',exact:true})}).click();
   // The explicit selection can be reviewed by name before applying it.
   await picker.getByRole('button',{name:/查看已选 1/}).click();
   const selectedDialog=page.getByRole('dialog',{name:'已选素材'});
   await expect(selectedDialog).toBeVisible();
   await expect(selectedDialog).toContainText('background.jpg');
   await expect(selectedDialog).toContainText('项目公共负样本池');
   await selectedDialog.getByRole('button',{name:'关闭',exact:true}).click();
   await expect(selectedDialog).toBeHidden();
   await page.setViewportSize({width:1440,height:900});
   await page.screenshot({path:'../test-results/vue-catalog/training-picker-selected-review-1440x900.png',fullPage:true,animations:'disabled'});
   await apply.click();
   await expect.poll(()=>unionIds.length).toBe(1);
   await expect(picker.getByRole('alert')).toBeVisible();
   await page.reload();
   await openPool();
   const background=picker.getByRole('checkbox',{name:'选择 background.jpg',exact:true});
   const otherBackground=picker.getByRole('checkbox',{name:'选择 other-background.jpg',exact:true});
   await expect(background).toBeChecked();
   expect(unionIds).toHaveLength(1);
   await apply.click();
   await expect(picker).toBeHidden();
   await expect(page.getByText(/合并后 22016 张/)).toBeVisible();
   expect(unionIds[1]).toBe(unionIds[0]);
   expect(unions.size).toBe(1);
   await openPool();
   await picker.getByRole('button',{name:'选择本页',exact:true}).click();
   await apply.click();
   await expect(picker.getByRole('alert')).toBeVisible();
   expect(unionIds[2]).not.toBe(unionIds[1]);
   await expect(page.getByText(/合并后 22016 张/)).toBeVisible();
   await page.reload();
   await openPool();
   await expect(background).toBeChecked();
   await expect(otherBackground).toBeChecked();
   expect(unionIds).toHaveLength(3);
   await apply.click();
   await expect(picker).toBeHidden();
   await expect(page.getByText(/合并后 22017 张/)).toBeVisible();
   expect(unionIds[3]).toBe(unionIds[2]);
   expect(unions.size).toBe(2);
   await openPool();
   await expect(background).toBeChecked();
   await expect(otherBackground).toBeChecked();
   await picker.getByRole('button',{name:'清除选择',exact:true}).click();
   await page.reload();
   await openPool();
   await expect(background).not.toBeChecked();
   await expect(otherBackground).not.toBeChecked();
   await expect(page.getByText(/合并后 22017 张/)).toBeVisible();
   expect(unionIds).toHaveLength(4);
   // A staged clear for a different accepted pool scope cannot replace the current scope.
   const staleDraftWritten=await page.evaluate(()=>{
    const key=Object.keys(sessionStorage).find(value=>value.startsWith('training-explicit:')&&value.endsWith('"negative"]'));
    if(!key)return false;
    const journal=JSON.parse(sessionStorage.getItem(key)!);
    journal.poolBase=JSON.stringify(['different-accepted-scope',0,[]]);
    sessionStorage.setItem(key,JSON.stringify(journal));
    return true;
   });
   expect(staleDraftWritten).toBe(true);
   await page.reload();
   await openPool();
   await expect(background).toBeChecked();
   await expect(otherBackground).toBeChecked();
   expect(unionIds).toHaveLength(4);
   expect(posts).toBe(0);
   return;
  }
  await page.reload();await page.getByRole('button',{name:/选择训练素材.*22015/}).click();
  await picker.getByRole('button',{name:'确认选择',exact:true}).click();
  await expect.poll(()=>summaries).toBe(2);
  await page.locator('label.el-checkbox').filter({hasText:'允许后台正式资格核验'}).click();
 }else{
  await picker.getByRole('button',{name:'选择本页',exact:true}).click();
  await picker.getByRole('button',{name:'下一页',exact:true}).click();
  await expect(picker).toContainText('two.jpg');
  await picker.getByRole('button',{name:'选择本页',exact:true}).click();
  await expect(picker).toContainText('已选 2 张');
  if(overlay){
   await expect(page.getByRole('dialog',{name:'选择训练素材',exact:true})).toBeVisible();
   await page.screenshot({path:info.outputPath('vue-material-picker-1440x900.png'),animations:'disabled'});
  }
  await picker.getByRole('button',{name:'确认选择',exact:true}).click();
 }
 if(mixed){
  if(variant==='mixed')await selectBackground();
  await expect(page.getByText(/合并后 3 张/)).toBeVisible();
  await expect(page.getByRole('button',{name:/正样本组 2 张/})).toBeVisible();
  if(variant==='mixed'){
   await expect(backgroundLabel.locator('input')).not.toBeChecked();
   await backgroundLabel.click();
   await expect(backgroundLabel.locator('input')).toBeChecked();
  }
 }
 await page.locator('label.el-checkbox').filter({has:page.getByRole('checkbox',{name:'smoke',exact:true})}).click();
 await expect(page.getByRole('checkbox',{name:'smoke',exact:true})).toBeChecked();
 if(mixed||frozen){
  await expect(backgroundLabel.locator('input')).not.toBeChecked();
  await page.screenshot({path:info.outputPath(`training-background-cleared-${variant}.png`),animations:'disabled'});
  await backgroundLabel.click();
  await expect(backgroundLabel.locator('input')).toBeChecked();
  await page.screenshot({path:info.outputPath(`training-background-reconfirmed-${variant}.png`),animations:'disabled'});
 }
 if(advancedOutputs){
  await backgroundLabel.click();
  await expect(backgroundLabel.locator('input')).toBeChecked();
 }
 if(advancedOutputs){
  await page.getByRole('button',{name:'高级输出标签',exact:true}).click();
  const editor=page.getByRole('dialog',{name:'高级输出标签'});
  await expect(editor.getByRole('row',{name:/0 \/ Smoke.*自动匹配.*smoke.*已锁定/})).toBeVisible();
  const outputName=editor.getByRole('textbox',{name:'smoke 模型输出名称',exact:true});
  await outputName.fill(' ');
  await expect(editor.getByRole('alert')).toContainText('模型输出名称不能为空');
  await expect(editor.getByRole('button',{name:'应用输出标签'})).toBeDisabled();
  await outputName.fill('Smoke_Detector');
  for(const [width,height] of [[390,844],[1280,720],[1440,900]]){
   await page.setViewportSize({width,height});
   await expect(outputName).toBeInViewport({ratio:0.9});
   if(process.env.MC_UI3B_EVIDENCE){
    await page.screenshot({path:`${process.env.MC_UI3B_EVIDENCE}/training-output-labels-${width}x${height}.png`,animations:'disabled'});
   }
  }
  const confirmedPlan=page.waitForResponse(response=>response.url().endsWith('/transfer-plan')&&
    response.request().postDataJSON().advanced_label_config?.length===1);
  await editor.getByRole('button',{name:'应用输出标签'}).click();
  await confirmedPlan;
  await expect(editor).toBeHidden();
  await expect(page.getByRole('checkbox',{name:'smoke',exact:true})).toBeChecked();
  await expect(backgroundLabel.locator('input')).not.toBeChecked();
  await backgroundLabel.click();
  await expect(backgroundLabel.locator('input')).toBeChecked();
 }
 if(variant==='mixed'){
  const priority=page.locator('.el-form-item').filter({hasText:'队列优先级'}).getByRole('spinbutton');
  await priority.fill('51');
  await priority.press('Tab');
  await expect(priority).toHaveValue('51');
  await expect(backgroundLabel.locator('input')).toBeChecked();
 }
 if(overlay){
  await creation.getByRole('button',{name:'下一步'}).click();
  await expect(creation.locator('[aria-current=step]')).toHaveText('2 训练方案');
  await expect(creation.getByRole('button',{name:/选择训练素材/})).toBeHidden();
  const priority=creation.getByRole('spinbutton',{name:'队列优先级'});
  await expect(priority).toHaveValue('50');
  await priority.fill('37');
  await priority.press('Tab');
  await expect(priority).toHaveValue('37');
  await page.screenshot({path:info.outputPath('vue-training-priority-1440x900.png'),animations:'disabled'});
  await page.screenshot({path:info.outputPath('vue-creation-plan-1440x900.png'),animations:'disabled'});
  await creation.getByRole('button',{name:'上一步'}).click();
  await expect(creation.getByText(/合并后 2 张/)).toBeVisible();
  await creation.getByRole('button',{name:'下一步'}).click();
  await creation.getByRole('button',{name:'下一步'}).click();
  await expect(creation.locator('[aria-current=step]')).toHaveText('3 确认创建');
  const summary=creation.getByRole('complementary',{name:'训练摘要'});
  await expect(summary).toContainText('2 张');
  await expect(summary).toContainText(/队列优先级\s*37/);
  await page.setViewportSize({width:390,height:844});
  const footer=creation.locator('.creation-footer');
  const submit=footer.getByRole('button',{name:'核验并创建训练',exact:true});
  await expect(submit).toBeInViewport({ratio:1});
  const scroller=creation.locator('.creation-scroll');
  const geometry=await scroller.evaluate(node=>{
   node.scrollTop=node.scrollHeight;
   const body=node.closest('.el-dialog__body')!;
   const footer=body.querySelector('.creation-footer')!;
   const summary=node.querySelector('.summary-status')!;
   return {needsScroll:node.scrollHeight>node.clientHeight,
    contentWidth:node.scrollWidth,visibleWidth:node.clientWidth,
    scrollerBottom:node.getBoundingClientRect().bottom,
    summaryBottom:summary.getBoundingClientRect().bottom,
    footerTop:footer.getBoundingClientRect().top,footerBottom:footer.getBoundingClientRect().bottom,
    bodyBottom:body.getBoundingClientRect().bottom};
  });
  expect(geometry.needsScroll).toBe(true);
  expect(geometry.contentWidth).toBeLessThanOrEqual(geometry.visibleWidth);
  expect(geometry.summaryBottom).toBeLessThanOrEqual(geometry.footerTop);
  expect(geometry.scrollerBottom).toBeLessThanOrEqual(geometry.footerTop);
  expect(Math.abs(geometry.footerBottom-geometry.bodyBottom)).toBeLessThan(2);
  await page.screenshot({path:info.outputPath('vue-creation-confirm-390x844.png'),animations:'disabled'});
 }
 if(rejectedCreation)await page.setViewportSize({width:390,height:844});
 await page.getByRole('button',{name:'核验并创建训练',exact:true}).click();
 expect(posts).toBe(0);
 const confirmation=page.getByRole('dialog',{name:'确认本次训练',exact:true});
 if(rejectedCreation)await expect(confirmation.getByRole('button',{name:'复制素材冻结引用',exact:true})).toHaveCount(0);
 if(frozen)await expect(confirmation.getByRole('button',{name:'复制素材冻结引用',exact:true})).toBeVisible();
 await confirmation.getByRole('button',{name:'确认核验并创建',exact:true}).click();
 await expect.poll(()=>posts).toBe(1);
 if(unknownCreation||rejectedCreation){
  if(unknownCreation){
   try{
    await expect(confirmation.getByRole('button',{name:'确认核验并创建',exact:true})).toBeDisabled();
    await expect(confirmation.getByRole('button',{name:'返回修改',exact:true})).toBeDisabled();
    await expect(confirmation.locator('.el-dialog__headerbtn')).toHaveCount(0);
    await page.keyboard.press('Escape');
    await expect(confirmation).toBeVisible();
   }finally{releaseCreation();}
   await expect.poll(()=>receiptReads).toEqual([createdId]);
   await expect(confirmation).toBeHidden();
   await expect(page.getByRole('button',{name:'核验并创建训练',exact:true})).toBeDisabled();
   const recovery=page.getByRole('button',{name:'核验原任务结果',exact:true});
   await expect(recovery).toBeFocused();
   await recovery.press('Enter');
   await expect(page.getByRole('link',{name:'查看训练任务',exact:true})).toHaveAttribute('href',new RegExp(`task=${createdId}$`));
   await expect(page.getByText('训练创建结果待核验，请查询任务 '+createdId,{exact:true})).toHaveCount(0);
   expect(receiptReads).toEqual([createdId,createdId]);
  }else{
   await expect(confirmation.getByRole('alert')).toContainText('素材资格已变更，请重新检查草稿');
   await expect(confirmation.getByRole('button',{name:'返回修改',exact:true})).toBeInViewport();
   await page.screenshot({path:info.outputPath('training-creation-rejected-390x844.png'),animations:'disabled'});
   await expect(page.getByRole('button',{name:'核验原任务结果',exact:true})).toHaveCount(0);
   await confirmation.getByRole('button',{name:'返回修改',exact:true}).click();
   await expect(confirmation).toBeHidden();
   await expect(page.getByRole('button',{name:'核验并创建训练',exact:true})).toBeEnabled();
  }
  expect(posts).toBe(1);
  return;
 }
 if(schedulerDevice){
  expect(deviceRequestCount).toBe(1);
  await expect(page.locator('[data-device-state="loading"]')).toBeVisible();
  const priorityAfterSubmit=page.locator('.el-form-item').filter({hasText:'队列优先级'}).getByRole('spinbutton');
  await expect(priorityAfterSubmit).toHaveValue('55');
  releaseDevice();
  await expect(page.locator('[data-device-state="ready"]')).toBeVisible();
  await expect(priorityAfterSubmit).toHaveValue('55');
 }
 if(overlay){
  await expect(creation.getByRole('button',{name:'查看训练任务'})).toBeVisible();
  await creation.getByRole('button',{name:'查看训练任务'}).click();
  const detail=page.getByRole('dialog',{name:'任务详情'});
  await expect(detail.locator('.task-identity code')).toHaveText(createdId);
  await expect(detail.locator('.task-identity')).toContainText('队列优先级 37');
  expect(posts).toBe(1);
  await detail.getByRole('button',{name:'训练报告',exact:true}).click();
  const report=page.getByRole('dialog',{name:'训练报告与评测',exact:true});
  await expect(report.getByRole('heading',{name:'报告尚未生成',exact:true})).toBeVisible();
  expect(reportReads).toEqual([createdId]);
  await page.keyboard.press('Escape');
  await expect(report).toBeHidden();
  await expect(detail.locator('.task-identity code')).toHaveText(createdId);
  await page.keyboard.press('Escape');
  await expect(detail).toBeHidden();
  await expect(creation).toBeHidden();
  await expect(page).toHaveURL(/training\/tasks\?query=/);
  expect(new URLSearchParams(page.url().split('#')[1].split('?')[1]).get('query')).toBe('原列表');
  await expect(page.getByRole('row').filter({hasText:'历史失败任务'})).toBeVisible();
  await page.reload();
  await expect(creation).toBeHidden();
 }else await expect(page.getByRole('button',{name:'核验并创建训练',exact:true})).toBeDisabled();
 expect(paths).not.toContain('/static/app.js');expect(paths).not.toContain('/static/main.mjs');
 if(advancedOutputs)expect(compatibilityOutputLabels).toContainEqual(expectedOutputLabels);
});

test('native training: algorithm pagination uses the submitted query', async ({page}, info) => {
 const reads: Array<[string, string]> = [];
 let failSearch = true;
 await page.route('**/app/**', route => {
  const name = new URL(route.request().url()).pathname.slice(5) || 'index.html';
  return route.fulfill({path:resolve('../static/vue-app', name), contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**', route => {
  const url = new URL(route.request().url());
  if (url.pathname === '/api/auth/session') return route.fulfill({json:{authenticated:true, provider:'local', user:{username:'测试'}}});
  if (url.pathname === '/api/projects') return route.fulfill({json:[{id:'p', name:'隔离项目'}]});
  if (url.pathname === '/api/v12/projects/p/algorithms') {
   expect(route.request().method()).toBe('GET');
   expect(url.searchParams.get('page_size')).toBe('20');
   expect(url.searchParams.get('summary_only')).toBe('true');
   expect(url.searchParams.get('asset_view')).toBe('true');
   const query = url.searchParams.get('query') ?? '';
   const pageNumber = url.searchParams.get('page') ?? '';
   reads.push([query, pageNumber]);
   if (query && failSearch) {
    failSearch = false;
    return route.fulfill({status:503, json:{detail:'算法搜索暂不可用'}});
   }
   return route.fulfill({json:{items:[{id:`asset-${pageNumber}`, name:query || `算法第 ${pageNumber} 页`}], total:query ? 1 : 21}});
  }
  return route.fulfill({json:{ok:true}});
 });
 await page.goto('/app/#/projects/p/training/create');
 const picker = page.getByRole('region', {name:'选择训练算法'});
 const search = picker.getByRole('textbox', {name:'搜索算法'});
 await expect(picker.getByRole('button', {name:/算法第 1 页/})).toBeEnabled();
 await search.fill('检查焊缝');
 await picker.locator('.btn-next').click();
 await expect.poll(() => reads.slice(-1)).toEqual([['', '2']]);
 await expect(picker.getByRole('button', {name:/算法第 2 页/})).toBeEnabled();
 await expect(picker.getByText('共 21 项')).toBeVisible();
 await expect(search).toHaveValue('检查焊缝');
 await page.setViewportSize({width:390, height:844});
 await picker.screenshot({path:info.outputPath('algorithm-picker-pagination-390x844.png'), animations:'disabled'});

 await search.press('Enter');
 await expect(picker.getByRole('alert')).toContainText('算法搜索暂不可用');
 await expect(picker.getByRole('button', {name:/算法第 2 页/})).toBeDisabled();
 await search.press('Enter');
 await expect(picker.getByRole('button', {name:/检查焊缝/})).toBeEnabled();
 await expect(picker.locator('.algorithm-pages')).toBeHidden();
 expect(reads).toEqual([['', '1'], ['', '2'], ['检查焊缝', '1'], ['检查焊缝', '1']]);
});

async function setupExternalPtTraining(page: Page) {
 const state = {
  posts: 0,
  payloads: [] as any[],
  digest: 'c'.repeat(64),
  weightId: 'weight-v1',
  versionId: 'v1',
  sourceType: 'EXTERNAL_IMPORT',
  blocked: false,
  resolutionVersion: 'v1',
  resolutionAllowed: true,
  displayName: 'V1 正式PT',
  omitDigestOnPreflight: false,
  omitWeightOnPreflight: false,
  omitDigestOnAsset: false,
  omitWeightOnAsset: false,
 };
 const revision = {repository_revision:1,annotation_revision:1,usage_revision:1,negative_pool_revision:1,negative_confirmation_revision:1};
 const version = () => ({
  id:'v1',version_name:state.displayName,version_no:'1',source_type:'EXTERNAL_IMPORT',
  training_status:'IMPORTED',artifact_verified:false,trainable:false,
  pretrained_ready:true,pretrained_security_status:'VERIFIED',
  pretrained_sha256:state.digest,pretrained_source_weight_id:state.weightId,
  pretrained_model_path:'/opt/models/best-v1.pt',pretrained_framework:'ultralytics',
  model_name:'best-v1.pt',label_schema:[{code:'smoke',class_id:0}],
 });
 const asset = () => ({
  id:'a',name:'新畅联外部算法',algorithm_type:'yolo_ultralytics',
  source_type:state.sourceType,provider_type:'CHANG_LIAN',
  current_version_id:'v1',versions:[version()],
 });
 const resolution = () => state.resolutionAllowed
  ? {ok:true,project_id:'p',algorithm_id:'a',external:true,version_count:1,
     latest_version:{version_id:state.resolutionVersion,version_name:'V1 正式PT'},
     latest_trainable_version:{version_id:state.resolutionVersion},
     effective_base_version:{version_id:state.resolutionVersion},
     blocked_reason:'',latest_block_detail:'',unorderable_version_ids:[],
     creation_base:{allowed:true,version_id:state.resolutionVersion,code:'',message:'',solution:'',
      pretrained_ready:true,security_status:'VERIFIED',training_status:'IMPORTED',artifact_verified:false,
      file_name:'best-v1.pt',model_name:'best-v1.pt',size_bytes:1024}}
  : {ok:true,project_id:'p',algorithm_id:'a',external:true,version_count:1,
     latest_version:{version_id:state.resolutionVersion,version_name:'V1 正式PT'},
     latest_trainable_version:null,effective_base_version:null,
     blocked_reason:'LATEST_NOT_TRAINABLE',latest_block_detail:'PT_NOT_READY',unorderable_version_ids:[],
     creation_base:{allowed:false,version_id:'',code:'TRAINING_EXTERNAL_BASE_UNAVAILABLE',
      message:'新畅联算法最新正式 PT 不可用，不能自动降级到其他版本',solution:'请重新同步并核验最新 PT 后再创建训练。'}};
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice(5)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',async route=>{
  const request=route.request(),url=new URL(request.url()),path=url.pathname,data=request.postDataJSON?.();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path==='/api/projects/p/jobs')return route.fulfill({json:[]});
  if(path.endsWith('/algorithms/a')){
   const assetSnapshot:any=asset();
   if(state.omitDigestOnAsset||state.omitWeightOnAsset){
    assetSnapshot.versions=assetSnapshot.versions.map((row:any)=>({...row,
     ...(state.omitDigestOnAsset?{pretrained_sha256:undefined}:{}),
     ...(state.omitWeightOnAsset?{pretrained_source_weight_id:undefined}:{})}));
   }
   return route.fulfill({json:{ok:true,algorithm:assetSnapshot}});
  }
  if(path.endsWith('/base-resolution'))return route.fulfill({json:resolution()});
  if(path.endsWith('/training-preflight')){
   const preflightAsset:any=asset();
   if(state.omitDigestOnPreflight||state.omitWeightOnPreflight){
    preflightAsset.versions=preflightAsset.versions.map((row:any)=>({...row,
     ...(state.omitDigestOnPreflight?{pretrained_sha256:undefined}:{}),
     ...(state.omitWeightOnPreflight?{pretrained_source_weight_id:undefined}:{})}));
   }
   return route.fulfill({json:{ok:true,ready:true,source:'changlian',checked_at:'2026-12-31T00:00:00Z',algorithm:preflightAsset,refreshed:false,drift_detected:false,drift_fields:[]}});
  }
  if(path.endsWith('/pretrained-bases'))return route.fulfill({json:{ok:true,items:[{version_id:'v1',version_name:'V1 正式PT',ready:true,security_status:'VERIFIED',sha256:state.digest,source_weight_id:state.weightId,task:'detect',class_count:1}]}});
  if(path.endsWith('/benchmark-reuse'))return route.fulfill({json:{available:false,reason:'首次训练无历史基准'}});
  if(path==='/api/training_options')return route.fulfill({json:{targets:[{id:'cpu',name:'隔离CPU',type:'local',status:'ready',framework:'ultralytics',algorithms:[{key:'yolo_detect',name:'Detect',base_model:'yolo11n.pt',default_imgsz:640}],base_models:[]}]}});
  if(path==='/api/v62/training-devices')return route.fulfill({json:{ok:true,recommended:'auto',options:[{id:'auto',label:'自动',available:true}]}});
  if(path==='/api/system/recommendation')return route.fulfill({json:{device:'cpu',batch:1,workers:0}});
  if(path.endsWith('/labels'))return route.fulfill({json:{items:[{code:'smoke'}]}});
  if(path.endsWith('/training-materials/revision'))return route.fulfill({json:revision});
  if(path.endsWith('/training-materials/page')){
   const pageNumber=Number(data?.page||1);
   const id=pageNumber===1?'one':'two';
   return route.fulfill({json:{...revision,items:[{id,filename:id+'.jpg',annotation_state:'annotated',box_count:1,selectable:true}],page:pageNumber,page_size:40,has_next:pageNumber===1,total:2,total_pages:2}});
  }
  if(path.endsWith('/selection-summary'))return route.fulfill({json:{...revision,requested_count:2,matched_count:2,eligible_count:2,pending_annotation_count:0,selection_reference:false,positive_label_codes:['smoke'],label_counts:{smoke:2},selection_validation:{...revision,requested_count:2,eligible_count:2,excluded_count:0,unknown_count:0}}});
  if(path.endsWith('/compatibility'))return route.fulfill({json:{compatible:true,issue_count:0,issue_counts:{},material_revision:1,annotation_revision:1}});
  if(path.endsWith('/transfer-plan'))return route.fulfill({json:{ok:true,preview:null}});
  if(path.endsWith('/train/start')){
   state.posts++;state.payloads.push(data);
   return route.fulfill({json:{ok:true,task:{task_id:data.task_id,kind:'TRAINING',task_type:'TRAINING',status:'QUEUED',project_id:'p'}}});
  }
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.592'}});
  throw new Error('Unexpected API '+path);
 });
 return state;
}

async function pickExternalTrainingMaterials(page: Page){
 const picker=page.locator('.training-materials');
 await page.getByRole('button',{name:/选择训练素材/}).click();
 await picker.getByRole('button',{name:'选择本页',exact:true}).click();
 await picker.getByRole('button',{name:'下一页',exact:true}).click();
 await expect(picker).toContainText('two.jpg');
 await picker.getByRole('button',{name:'选择本页',exact:true}).click();
 await expect(picker).toContainText('已选 2 张');
 await picker.getByRole('button',{name:'确认选择',exact:true}).click();
 await expect(picker).toBeHidden();
 await page.locator('label.el-checkbox').filter({has:page.getByRole('checkbox',{name:'smoke',exact:true})}).click();
 await expect(page.getByRole('checkbox',{name:'smoke',exact:true})).toBeChecked();
}

test('native training: imported verified PT submits through the formal base and blocks real version or weight changes', async ({page},info)=>{
 const state=await setupExternalPtTraining(page);
 await page.goto('/app/#/projects/p/training/create?algorithm=a');
 const card=page.locator('.base-card[aria-label="自动继承训练基座"]');
 await expect(card).toBeVisible();
 await expect(card).toContainText('V1 正式PT');
 await expect(card).toContainText('best-v1.pt');
 await expect(page.locator('.el-form-item').filter({hasText:'母模型'})).toHaveCount(0);
 await expect(page.getByText(/当前可训练版本已变化/)).toHaveCount(0);
 await pickExternalTrainingMaterials(page);
 await page.screenshot({path:resolve('../artifacts/test-runs/cl-r4-external-pt-ready.png'),animations:'disabled'});
 state.displayName='V1 仅显示名称更新';
 await page.getByRole('button',{name:'核验并创建训练',exact:true}).click();
 await page.getByRole('button',{name:'确认核验并创建',exact:true}).click();
 await expect.poll(()=>state.posts).toBe(1);
 expect(state.payloads[0]).toMatchObject({base_version_id:'v1',algorithm_asset_id:'a'});

 // The real current version changes before confirmation: blocked with draft retained.
 const page2=await page.context().newPage();
 const state2=await setupExternalPtTraining(page2);
 await page2.goto('/app/#/projects/p/training/create?algorithm=a');
 await expect(page2.locator('.base-card[aria-label="自动继承训练基座"]')).toContainText('V1 正式PT');
 await pickExternalTrainingMaterials(page2);
 state2.resolutionVersion='v2';
 await page2.getByRole('button',{name:'核验并创建训练',exact:true}).click();
 await page2.getByRole('button',{name:'确认核验并创建',exact:true}).click();
 const confirmation2=page2.getByRole('dialog',{name:'确认本次训练',exact:true});
 await expect(confirmation2.getByRole('alert')).toContainText('当前可训练版本已变化');
 expect(state2.posts).toBe(0);
 await confirmation2.getByRole('button',{name:'返回修改',exact:true}).click();
 await expect(page2.getByRole('button',{name:/选择训练素材.*正样本组 2 张/})).toBeVisible();
 await page2.screenshot({path:resolve('../artifacts/test-runs/cl-r4-external-pt-version-changed.png'),animations:'disabled'});
 await page2.close();

 // Same version but trusted weight identity changes: blocked; display-only changes do not block.
 const page3=await page.context().newPage();
 const state3=await setupExternalPtTraining(page3);
 await page3.goto('/app/#/projects/p/training/create?algorithm=a');
 await expect(page3.locator('.base-card[aria-label="自动继承训练基座"]')).toContainText('V1 正式PT');
 await pickExternalTrainingMaterials(page3);
 state3.digest='d'.repeat(64);
 await page3.getByRole('button',{name:'核验并创建训练',exact:true}).click();
 await page3.getByRole('button',{name:'确认核验并创建',exact:true}).click();
 const confirmation3=page3.getByRole('dialog',{name:'确认本次训练',exact:true});
 await expect(confirmation3.getByRole('alert')).toContainText('训练基座权重身份已变化');
 expect(state3.posts).toBe(0);
 await page3.close();

 // Same version with external weight id changed: blocked as real identity change.
 const page3b=await page.context().newPage();
 const state3b=await setupExternalPtTraining(page3b);
 await page3b.goto('/app/#/projects/p/training/create?algorithm=a');
 await expect(page3b.locator('.base-card[aria-label="自动继承训练基座"]')).toContainText('V1 正式PT');
 await pickExternalTrainingMaterials(page3b);
 state3b.weightId='weight-v2';
 await page3b.getByRole('button',{name:'核验并创建训练',exact:true}).click();
 await page3b.getByRole('button',{name:'确认核验并创建',exact:true}).click();
 const confirmation3b=page3b.getByRole('dialog',{name:'确认本次训练',exact:true});
 await expect(confirmation3b.getByRole('alert')).toContainText('训练基座权重身份已变化');
 expect(state3b.posts).toBe(0);
 await page3b.close();

 // One-sided missing identity fields from a different interface snapshot are not treated as mismatch;
 // formal version/qualification stay authoritative and the server freeze/prepare still owns identity checks.
 const page3c=await page.context().newPage();
 const state3c=await setupExternalPtTraining(page3c);
 await page3c.goto('/app/#/projects/p/training/create?algorithm=a');
 await expect(page3c.locator('.base-card[aria-label="自动继承训练基座"]')).toContainText('V1 正式PT');
 await pickExternalTrainingMaterials(page3c);
 state3c.omitDigestOnPreflight=true;
 state3c.omitWeightOnPreflight=true;
 await page3c.getByRole('button',{name:'核验并创建训练',exact:true}).click();
 await page3c.getByRole('button',{name:'确认核验并创建',exact:true}).click();
 await expect.poll(()=>state3c.posts).toBe(1);
 expect(state3c.payloads[0]).toMatchObject({base_version_id:'v1',algorithm_asset_id:'a'});
 await page3c.close();

 // Revoked qualification blocks instead of treating the imported version as trainable.
 const page4=await page.context().newPage();
 const state4=await setupExternalPtTraining(page4);
 await page4.goto('/app/#/projects/p/training/create?algorithm=a');
 await expect(page4.locator('.base-card[aria-label="自动继承训练基座"]')).toContainText('V1 正式PT');
 await pickExternalTrainingMaterials(page4);
 state4.resolutionAllowed=false;
 await page4.getByRole('button',{name:'核验并创建训练',exact:true}).click();
 await page4.getByRole('button',{name:'确认核验并创建',exact:true}).click();
 const confirmation4=page4.getByRole('dialog',{name:'确认本次训练',exact:true});
 await expect(confirmation4.getByRole('alert')).toContainText('最新正式 PT 不可用');
 expect(state4.posts).toBe(0);
 await page4.screenshot({path:resolve('../artifacts/test-runs/cl-r4-external-pt-blocked.png'),animations:'disabled'});
 await page4.close();
});

test('native training: incomplete preflight cannot overwrite a trusted base identity change observed by the asset reload', async ({page}) => {
 // Scenario A: page confirmed V1/A/W1; asset reload sees V1/B/W2; preflight omits both identity fields.
 const pageA=await page.context().newPage();
 const stateA=await setupExternalPtTraining(pageA);
 stateA.sourceType='EXTERNAL';
 await pageA.goto('/app/#/projects/p/training/create?algorithm=a');
 await expect(pageA.locator('.base-card[aria-label="自动继承训练基座"]')).toContainText('V1 正式PT');
 await pickExternalTrainingMaterials(pageA);
 stateA.digest='b'.repeat(64);
 stateA.weightId='weight-v2';
 stateA.omitDigestOnPreflight=true;
 stateA.omitWeightOnPreflight=true;
 await pageA.getByRole('button',{name:'核验并创建训练',exact:true}).click();
 await pageA.getByRole('button',{name:'确认核验并创建',exact:true}).click();
 const confirmationA=pageA.getByRole('dialog',{name:'确认本次训练',exact:true});
 await expect(confirmationA.getByRole('alert')).toContainText('训练基座权重身份已变化');
 expect(stateA.posts).toBe(0);
 await pageA.close();

 // Scenario B: asset reload still matches the confirmed digest; missing preflight fields stay compatible.
 const pageB=await page.context().newPage();
 const stateB=await setupExternalPtTraining(pageB);
 stateB.sourceType='EXTERNAL';
 await pageB.goto('/app/#/projects/p/training/create?algorithm=a');
 await expect(pageB.locator('.base-card[aria-label="自动继承训练基座"]')).toContainText('V1 正式PT');
 await pickExternalTrainingMaterials(pageB);
 stateB.omitDigestOnPreflight=true;
 stateB.omitWeightOnPreflight=true;
 await pageB.getByRole('button',{name:'核验并创建训练',exact:true}).click();
 await pageB.getByRole('button',{name:'确认核验并创建',exact:true}).click();
 await expect.poll(()=>stateB.posts).toBe(1);
 expect(stateB.payloads[0]).toMatchObject({base_version_id:'v1',algorithm_asset_id:'a'});
 await pageB.close();

 // Scenario C: asset reload lacks identity fields but preflight explicitly returns the changed SHA.
 const pageC=await page.context().newPage();
 const stateC=await setupExternalPtTraining(pageC);
 stateC.sourceType='EXTERNAL';
 await pageC.goto('/app/#/projects/p/training/create?algorithm=a');
 await expect(pageC.locator('.base-card[aria-label="自动继承训练基座"]')).toContainText('V1 正式PT');
 await pickExternalTrainingMaterials(pageC);
 stateC.omitDigestOnAsset=true;
 stateC.omitWeightOnAsset=true;
 stateC.digest='d'.repeat(64);
 stateC.weightId='weight-v2';
 await pageC.getByRole('button',{name:'核验并创建训练',exact:true}).click();
 await pageC.getByRole('button',{name:'确认核验并创建',exact:true}).click();
 const confirmationC=pageC.getByRole('dialog',{name:'确认本次训练',exact:true});
 await expect(confirmationC.getByRole('alert')).toContainText('训练基座权重身份已变化');
 expect(stateC.posts).toBe(0);
 await pageC.close();

 // Scenario D: every endpoint lacks trusted identity fields; the server formal base/freeze stays authoritative.
 const pageD=await page.context().newPage();
 const stateD=await setupExternalPtTraining(pageD);
 stateD.sourceType='EXTERNAL';
 stateD.digest='';
 stateD.weightId='';
 await pageD.goto('/app/#/projects/p/training/create?algorithm=a');
 await expect(pageD.locator('.base-card[aria-label="自动继承训练基座"]')).toContainText('V1 正式PT');
 await pickExternalTrainingMaterials(pageD);
 await pageD.getByRole('button',{name:'核验并创建训练',exact:true}).click();
 await pageD.getByRole('button',{name:'确认核验并创建',exact:true}).click();
 await expect.poll(()=>stateD.posts).toBe(1);
 expect(stateD.payloads[0]).toMatchObject({base_version_id:'v1',algorithm_asset_id:'a'});
 await pageD.close();
});

test('native training: exact historical Train is rechecked and submitted by frozen reference', async ({page}) => {
 const snapshotId='c'.repeat(64), taskId='past-train', selectionRef='trainselection_'+'d'.repeat(32);
 const asset={id:'a',name:'继承历史训练',source_type:'local',current_version_id:'v3',versions:[
  {id:'v3',version_name:'正式版本丙',training_status:'SUCCEEDED',artifact_verified:true,trainable:true,
   label_schema:[{code:'smoke',class_id:0}],snapshot_id:snapshotId}
 ]};
 const revision={repository_revision:1,annotation_revision:1,usage_revision:1,negative_pool_revision:1,negative_confirmation_revision:1};
 const reads:number[]=[];
 const member=(id:string,reusable=true)=>({
  id,filename:id+'.jpg',content_sha256:'1'.repeat(64),snapshot_content_sha256:'1'.repeat(64),
  annotation_state:'annotated',box_count:1,labels:['smoke'],reusable,reasons:reusable?[]:['已保留为独立 Test'],
 });
 let freezeCalls=0, posts=0;
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice(5)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',async route=>{
  const req=route.request(),url=new URL(req.url()),path=url.pathname,data=req.postDataJSON?.();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path.endsWith('/algorithms/a'))return route.fulfill({json:{ok:true,algorithm:asset}});
  if(path.endsWith('/base-resolution'))return route.fulfill({json:{creation_base:{allowed:true,version_id:'v3'}}});
  if(path.endsWith('/pretrained-bases'))return route.fulfill({json:{items:[]}});
  if(path.endsWith('/benchmark-reuse'))return route.fulfill({json:{available:false}});
  if(path==='/api/training_options')return route.fulfill({json:{targets:[{id:'cpu',name:'隔离CPU',type:'local',
   status:'ready',framework:'ultralytics',algorithms:[{key:'yolo_detect',base_model:'yolo11n.pt',default_imgsz:640}],base_models:[]}]}});
  if(path==='/api/v62/training-devices')return route.fulfill({json:{options:[{id:'auto',label:'自动',available:true}]}});
  if(path==='/api/system/recommendation')return route.fulfill({json:{device:'cpu',batch:1,workers:0}});
  if(path.endsWith('/transfer-plan'))return route.fulfill({json:{ok:true,preview:null}});
  if(path.endsWith('/training-labels/inherited')){
   expect(url.searchParams.get('base_version_id')).toBe('v3');
   return route.fulfill({json:{base_version_id:'v3',labels:[{code:'smoke',class_id:0}]}});
  }
  if(path.endsWith('/historical-train')){
   expect(url.searchParams.get('algorithm_asset_id')).toBe('a');
   expect(url.searchParams.get('version_id')).toBe('v3');
   expect(url.searchParams.getAll('train_labels')).toEqual(['smoke']);
   const number=Number(url.searchParams.get('page'));
   reads.push(number);
   const items=number===1?[member('first'),member('reserved',false)]:[member('second')];
   return route.fulfill({json:{status:'ok',version_id:'v3',version_name:'正式版本丙',snapshot_id:snapshotId,
    task_id:taskId,total:25,eligible_on_page:1,items}});
  }
  if(path.endsWith('/revision'))return route.fulfill({json:revision});
  if(path.endsWith('/selection-union')){
   freezeCalls++;
   expect(reads).toEqual([1,2,1,2]);
   expect(data).toMatchObject({base_version_id:'v3',history_policy:'include_history',positive_ids:['first','second'],
    expected_revisions:revision});
   return route.fulfill({json:{selection_ref:selectionRef,count:2}});
  }
  if(path.endsWith('/selection-summary')){
   expect(data).toMatchObject({role:'train',train_selection_ref:selectionRef,history_policy:'include_history'});
   return route.fulfill({json:{...revision,selection_reference:true,requested_count:2,matched_count:2,positive_label_codes:['smoke']}});
  }
  if(path.endsWith('/train/start')){
   posts++;
   expect(data).toMatchObject({base_version_id:'v3',train_selection_ref:selectionRef,train_image_ids:[],
    history_policy:'include_history',expected_material_revision:1,expected_annotation_revision:1});
   return route.fulfill({json:{ok:true,task:{task_id:data.task_id,kind:'TRAINING',status:'QUEUED',project_id:'p'}}});
  }
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.592'}});
  throw new Error('Unexpected API '+path);
 });
 await page.goto('/app/#/projects/p/training/create?algorithm=a');
 await page.getByRole('button',{name:'上一版本训练素材'}).click();
 const dialog=page.getByRole('dialog',{name:'上一版本训练素材'});
 await expect(dialog.getByText(snapshotId,{exact:true})).toBeVisible();
 await expect(dialog.getByRole('checkbox',{name:'选择 reserved.jpg'})).toBeDisabled();
 await expect(dialog.getByText('已保留为独立 Test')).toBeVisible();
 const first=dialog.getByRole('checkbox',{name:'选择 first.jpg'});
 const firstLabel=dialog.locator('label.el-checkbox').filter({has:page.getByRole('checkbox',{name:'选择 first.jpg'})});
 await firstLabel.click();
 await expect(first).toBeChecked();
 await firstLabel.click();
 await expect(first).not.toBeChecked();
 await firstLabel.click();
 await dialog.getByRole('button',{name:'下一页'}).click();
 await dialog.locator('label.el-checkbox').filter({has:page.getByRole('checkbox',{name:'选择 second.jpg'})}).click();
 if(process.env.MC_UI3B_EVIDENCE){
  for(const [width,height] of [[390,844],[1280,720]]){
   await page.setViewportSize({width,height});
   await page.screenshot({path:`${process.env.MC_UI3B_EVIDENCE}/training-historical-train-${width}x${height}.png`,animations:'disabled'});
  }
 }
 await dialog.getByRole('button',{name:'冻结并加入本次选择（2 张）'}).click();
 await expect(dialog).toBeHidden();
 expect(freezeCalls).toBe(1);
 await expect(page.getByText(/本次确认复用历史 Train 2 张/)).toBeVisible();
 await page.locator('label.el-checkbox').filter({hasText:'允许后台正式资格核验'}).click();
 await page.getByRole('button',{name:'核验并创建训练',exact:true}).click();
 expect(posts).toBe(0);
 await page.getByRole('button',{name:'确认核验并创建',exact:true}).click();
 await expect.poll(()=>posts).toBe(1);
});


test('native training: a saved draft cannot keep an invalid base under NO_HISTORY',async({page})=>{
 const latest={repository_revision:1,annotation_revision:1,usage_revision:1,negative_pool_revision:1,negative_confirmation_revision:1};
 const asset={id:'a',name:'旧算法',algorithm_type:'yolo_ultralytics',source_type:'local',versions:[]};
 await page.route('**/app/**',route=>{const name=new URL(route.request().url()).pathname.slice(5)||'index.html';return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'})});
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目'}]});
  if(path.endsWith('/algorithms'))return route.fulfill({json:{ok:true,project_id:'p',items:[asset],total:1,page:1,page_size:20}});
  if(path.endsWith('/algorithms/a'))return route.fulfill({json:{ok:true,algorithm:asset}});
  if(path.endsWith('/base-resolution'))return route.fulfill({json:{ok:true,project_id:'p',algorithm_id:'a',
    latest_version:null,latest_trainable_version:null,effective_base_version:null,
    blocked_reason:'NO_HISTORY',latest_block_detail:'',unorderable_version_ids:[],version_count:0,creation_base:{allowed:true,version_id:'',code:'',message:'',solution:''}}});
  if(path.endsWith('/pretrained-bases'))return route.fulfill({json:{ok:true,items:[{version_id:'pt-old',version_name:'历史 PT 甲',ready:false,security_status:'INVALID',class_count:3}]}});
  if(path.endsWith('/benchmark-reuse'))return route.fulfill({json:{available:false,reason:'首次训练无历史基准'}});
  if(path==='/api/training_options')return route.fulfill({json:{targets:[{id:'cpu',name:'本地CPU',type:'local',status:'ready',framework:'ultralytics',algorithms:[{key:'yolo_detect',name:'Detect',base_model:'yolo11n.pt',default_epochs:150,default_imgsz:640,default_batch:1}],base_models:[{value:'yolo11n.pt',label:'YOLO11n',model_status:'FOUND',trainable:true,public_mother_eligible:true,source:'upload'}]}]}});
  if(path==='/api/v62/training-devices')return route.fulfill({json:{recommended:'auto',options:[{id:'auto',label:'自动',available:true}]}});
  if(path==='/api/system/recommendation')return route.fulfill({json:{device:'cpu',batch:1,workers:0}});
  if(path.endsWith('/labels'))return route.fulfill({json:{items:[{code:'smoke'}]}});
  if(path.endsWith('/compatibility'))return route.fulfill({json:{compatible:true,issue_count:0,issue_counts:{},material_revision:1,annotation_revision:1}});
  if(path.endsWith('/revision'))return route.fulfill({json:latest});
  return route.fulfill({json:{...latest,items:[],total:0,page:1,page_size:40,has_next:false}});
 });
 // A stale draft from an older session still names v4, which no longer exists.
 await page.addInitScript(([key,value])=>sessionStorage.setItem(key,value),[
   'native-training:'+JSON.stringify([JSON.stringify(['training-v2',JSON.stringify(['','tester']),'p','a','','','','']), '']),
   JSON.stringify({draft:{algorithmId:'a',baseVersionId:'v4',materialIds:[],config:{},trainingMode:'full',history_policy:'new_for_algorithm'},train:{ids:[],count:0}}),
 ]);
 await page.goto('/app/#/projects/p/training/create?algorithm=a');
 await expect(page.getByRole('button',{name:'核验并创建训练',exact:true})).toBeVisible();
 // The authoritative NO_HISTORY answer wins: the stale v4 must not survive.
 await expect(page.locator('.el-form-item').filter({hasText:'训练基座'})).toHaveCount(0);
 const summary=page.getByRole('complementary',{name:'训练摘要'});
 await expect(summary).toContainText('尚未选择');
 await expect(summary).not.toContainText('v4');
 const mother=page.locator('.el-form-item').filter({hasText:'母模型'}).getByRole('combobox');
 await mother.press('ArrowDown');
 await page.getByRole('option',{name:/yolo11n\.pt/i}).click();
 await expect(summary).toContainText('yolo11n.pt');
 await expect(page.locator('.el-alert--warning')).toHaveCount(0);
});

test('native multi-source freeze combines ordinary and the project public pool compactly',async({page})=>{
 const revision={repository_revision:1,annotation_revision:1,usage_revision:1,negative_pool_revision:1,negative_confirmation_revision:1};
 const counts=new Map<string,number>([['ref-ordinary',4],['ref-project',3]]);
 const freezeBodies:any[]=[],pageBodies:any[]=[];
 let unionBody:any=null,summaryBody:any=null;
 await page.route('**/app/**',route=>{const name=new URL(route.request().url()).pathname.slice(5)||'index.html';return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'})});
 await page.route('**/api/**',async route=>{
  const r=route.request(),path=new URL(r.url()).pathname,data=r.postDataJSON?.();
  if(path.endsWith('/content/thumbnail')){
   const x=30+(Number(path.match(/(?:bg|warehouse-)(\d+)/)?.[1]||1)*7)%180;
   return route.fulfill({contentType:'image/svg+xml',body:`<svg xmlns="http://www.w3.org/2000/svg" width="300" height="180"><path fill="#51636b" d="M0 0h300v180H0z"/><path fill="#9b9480" d="M0 116h300v64H0z"/><path fill="#a78a66" d="M12 28h74v77H12zM111 28h74v77h-74zM210 28h74v77h-74z"/><rect x="${x}" y="91" width="60" height="33" rx="4" fill="#dba944"/><rect x="${x+8}" y="77" width="22" height="27" fill="#bbcbce"/><circle cx="${x+12}" cy="124" r="9" fill="#222b32"/><circle cx="${x+47}" cy="124" r="9" fill="#222b32"/></svg>`});
  }
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path.endsWith('/algorithms'))return route.fulfill({json:{ok:true,project_id:'p',items:[{id:'a',name:'多来源算法',algorithm_type:'yolo_ultralytics',source_type:'local',versions:[]}],total:1,page:1,page_size:20}});
  if(path.endsWith('/algorithms/a'))return route.fulfill({json:{ok:true,algorithm:{id:'a',name:'多来源算法',algorithm_type:'yolo_ultralytics',source_type:'local',versions:[]}}});
  if(path.endsWith('/base-resolution'))return route.fulfill({json:{ok:true,project_id:'p',algorithm_id:'a',latest_version:null,latest_trainable_version:null,effective_base_version:null,blocked_reason:'NO_HISTORY',latest_block_detail:'',unorderable_version_ids:[],version_count:0,creation_base:{allowed:true,version_id:'',code:'',message:'',solution:''}}});
  if(path.endsWith('/pretrained-bases'))return route.fulfill({json:{ok:true,items:[{version_id:'pt-old',version_name:'历史 PT 甲',ready:false,security_status:'INVALID',class_count:3}]}});
  if(path.endsWith('/benchmark-reuse'))return route.fulfill({json:{available:false,reason:'首次训练无历史基准'}});
  if(path==='/api/training_options')return route.fulfill({json:{targets:[{id:'cpu',name:'隔离CPU',type:'local',status:'ready',framework:'ultralytics',algorithms:[{key:'yolo_detect',base_model:'yolo11n.pt',default_imgsz:640}],base_models:[{value:'yolo11n.pt',model_status:'FOUND',trainable:true,public_mother_eligible:true,source:'upload'}]}]}});
  if(path==='/api/v62/training-devices')return route.fulfill({json:{recommended:'auto',options:[{id:'auto',label:'自动',available:true}]}});
  if(path==='/api/system/recommendation')return route.fulfill({json:{device:'cpu',batch:1,workers:0}});
  if(path.endsWith('/labels'))return route.fulfill({json:{items:[{code:'smoke'}]}});
  if(path.endsWith('/compatibility'))return route.fulfill({json:{compatible:true,issue_count:0,issue_counts:{},material_revision:1,annotation_revision:1}});
  if(path.endsWith('/revision'))return route.fulfill({json:revision});
  if(path.endsWith('/negative-pool/categories'))return route.fulfill({json:{items:[{id:'c1',name:'背景',enabled:true},{id:'c2',name:'陈设',enabled:true}]}});
  if(path.endsWith('/selection-reference')){
   freezeBodies.push(data);
   const scope=data?.negative_pool_scope||'ordinary',ref='ref-'+scope;
   return route.fulfill({json:{selection_ref:ref,count:counts.get(ref),role:data?.role||'train'}});
  }
  if(path.endsWith('/selection-derive')){
   const count=(counts.get(data.parent_ref)||0)-data.excluded_image_ids.length;
   return route.fulfill({json:{selection_ref:'child-'+data.request_id,parent_ref:data.parent_ref,role:data.role,count}});
  }
  if(path.endsWith('/selection-membership'))return route.fulfill({json:{items:data.image_ids}});
  if(path.endsWith('/selection-union')){
   unionBody=data;
   const requested=[...counts.values()].reduce((total,value)=>total+value,0);
   return route.fulfill({json:{selection_ref:'multi-combined',count:7,sources:data.source_refs,requested_count:requested,deduplicated_count:requested-7}});
  }
  if(path.endsWith('/selection-summary')){
   summaryBody=data;
   const count=(data.train_selection_ref||data.test_selection_ref)?7:(data.image_ids?.length||0);
   return route.fulfill({json:{...revision,requested_count:count,matched_count:count,selection_reference:!!(data.train_selection_ref||data.test_selection_ref),positive_label_codes:['smoke']}});
  }
  if(path.endsWith('/train/start'))return route.fulfill({json:{ok:true,task:{task_id:data.task_id,kind:'TRAINING',status:'QUEUED',project_id:'p'}}});
  if(path.endsWith('/page')||path.endsWith('/role-page')){
   pageBodies.push(data);
   if(data.query==='failed read')return route.fulfill({status:503,json:{detail:'隔离素材读取失败'}});
   if(data?.negative_pool_only&&data.annotation_state==='annotated'){
    return route.fulfill({json:{...revision,items:[],page:1,page_size:40,has_next:false,total:0}});
   }
   if(data?.negative_pool_only&&data.query==='warehouse'){
    const number=Number(data.page)||1;
    const items=Array.from({length:12},(_,index)=>{
     const id=`warehouse-${(number-1)*12+index+1}`;
     return {id,filename:id+'.jpg',width:300,height:180,thumbnail_url:`/api/v61/projects/p/materials/${id}/content/thumbnail`,
      annotation_state:'confirmed_empty',sample_role:'confirmed_negative',box_count:0,selectable:true};
    });
    return route.fulfill({json:{...revision,items,page:number,page_size:12,has_next:number<4,total:48}});
   }
   const ids=data?.negative_pool_only?['bg1','bg2','bg3']:['m1','m2','m3','m4'];
   return route.fulfill({json:{...revision,items:ids.map(id=>({id,filename:id+'.jpg',width:300,height:180,thumbnail_url:`/api/v61/projects/p/materials/${id}/content/thumbnail`,annotation_state:data?.negative_pool_only?'confirmed_empty':'annotated',sample_role:data?.negative_pool_only?'confirmed_negative':undefined,box_count:data?.negative_pool_only?0:1,selectable:true})),page:1,page_size:40,has_next:false,total:ids.length}});
  }
  if(path.endsWith('/transfer-plan'))return route.fulfill({json:{ok:true,preview:{resolved_strategy:'mapped_transfer',requested_strategy:'auto',explanation:'',mapped_class_count:0,new_class_count:1,plan_digest:'vue-fixture-plan',source:{label:'母模型',asset_id:'pt-fixture',nc:2},target:{nc:1},classes:[{target_class_id:0,target_code:'smoke',target_output_name:'smoke',source_class_id:null,source_name:null,status:'newly_initialized',decision:'unmatched'}],source_classes:[{class_id:0,name:'smoke'}]}}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.592'}});
  throw new Error('Unexpected API '+path);
 });
 await page.addInitScript(([key,value])=>sessionStorage.setItem(key,value),[
  'native-training:'+JSON.stringify([JSON.stringify(['training-v2',JSON.stringify(['','tester']),'p','a','','','','']), '']),
  JSON.stringify({draft:{algorithmId:'a',materialIds:[],testMaterialIds:[],newLabelCodes:['smoke'],config:{},trainingMode:'full',history_policy:'new_for_algorithm'},train:{ids:[],count:0}}),
 ]);
 await page.goto('/app/#/projects/p/training/create?algorithm=a');
 await expect(page.getByRole('button',{name:'核验并创建训练',exact:true})).toBeVisible();
 await page.getByRole('button',{name:'选择训练素材'}).click();
 let picker=page.locator('.training-materials');
 const sourceSelect=picker.locator('.el-select__wrapper').filter({has:page.getByRole('combobox',{name:'素材来源'})});
 await picker.getByRole('button',{name:'更多筛选',exact:true}).click();
 await page.getByRole('textbox',{name:'标签编码'}).fill('smoke');
 await page.getByRole('button',{name:'应用标签筛选'}).click();
 await expect.poll(()=>pageBodies.at(-1)?.labels).toEqual(['smoke']);
 await sourceSelect.click();
 await page.getByRole('option',{name:'公共池',exact:true}).click();
 await picker.getByRole('textbox',{name:'图片名称'}).fill('warehouse');
 await picker.getByRole('button',{name:'搜索',exact:true}).click();
 const denseGallery=picker.locator('.training-pool-gallery');
 await expect(denseGallery.locator('article')).toHaveCount(12);
 expect(pageBodies.at(-1)?.labels).toEqual([]);
 await page.setViewportSize({width:1280,height:720});
 await expect(denseGallery.locator('article').first()).toBeInViewport({ratio:1});
 await expect(denseGallery.getByRole('img',{name:'warehouse-1.jpg'})).toHaveJSProperty('naturalWidth',300);
 await uxSample(page,'training-picker-48');
 await picker.getByRole('checkbox',{name:'选择 warehouse-1.jpg',exact:true}).press('Space');
 for(const number of [2,3,4]){
  await picker.getByRole('button',{name:'下一页',exact:true}).click();
  await expect(picker.getByRole('navigation',{name:'素材分页'})).toContainText(`第 ${number} 页`);
  await expect(denseGallery).toContainText(`warehouse-${(number-1)*12+1}.jpg`);
 }
 await picker.getByRole('button',{name:'查看已选 1',exact:true}).click();
 const earlier=page.getByRole('dialog',{name:'已选素材'});
 await expect(earlier.getByRole('row').filter({hasText:'warehouse-1'})).toContainText('项目公共负样本池');
 await earlier.getByRole('button',{name:'关闭',exact:true}).click();
 await expect(earlier).toBeHidden();
 await picker.getByRole('button',{name:'清除选择',exact:true}).click();
 await sourceSelect.click();
 await page.getByRole('option',{name:'普通素材',exact:true}).click();
 await expect.poll(()=>pageBodies.at(-1)?.annotation_state).toBe('annotated');
 expect(pageBodies.at(-1)?.labels).toEqual(['smoke']);
 expect(pageBodies.at(-1)?.browse_only).toBe(false);
 const ordinarySearch=picker.getByRole('textbox',{name:'图片名称'});
 await ordinarySearch.fill('not applied');
 await expect(picker.getByRole('button',{name:'冻结全部筛选结果',exact:true})).toBeDisabled();
 await ordinarySearch.fill('failed read');
 await picker.getByRole('button',{name:'搜索',exact:true}).click();
 await expect(picker.getByRole('alert')).toContainText('隔离素材读取失败');
 await expect(picker.getByRole('button',{name:'选择本页',exact:true})).toBeDisabled();
 await expect(picker.getByRole('button',{name:'冻结全部筛选结果',exact:true})).toBeDisabled();
 await ordinarySearch.clear();
 await picker.getByRole('button',{name:'搜索',exact:true}).click();
 await picker.getByRole('button',{name:'冻结全部筛选结果',exact:true}).click();
 await expect(picker.locator('.frozen-range')).toContainText('已冻结 4 张');
 await sourceSelect.click();
 await page.getByRole('option',{name:'公共池'}).click();
 await expect.poll(()=>pageBodies.at(-1)?.negative_pool_scope).toBe('project');
 expect(pageBodies.at(-1)?.annotation_state).toBe('');
 expect(pageBodies.at(-1)?.history_policy).toBe('new_for_algorithm');
 expect(pageBodies.at(-1)?.browse_only).toBe(false);
 await expect(picker.getByRole('textbox',{name:'图片名称'})).toHaveValue('warehouse');
 await picker.getByRole('textbox',{name:'图片名称'}).clear();
 const poolCategory=picker.getByRole('combobox',{name:'负样本分类'});
 await poolCategory.click();
 await poolCategory.fill('背景');
 await page.getByRole('option').filter({hasText:'背景'}).click();
 await poolCategory.fill('陈设');
 await page.getByRole('option').filter({hasText:'陈设'}).click();
 await page.keyboard.press('Escape');
 expect(pageBodies.at(-1)?.negative_category_ids).toEqual([]);
 await picker.getByRole('button',{name:'搜索',exact:true}).click();
 await expect.poll(()=>pageBodies.at(-1)?.negative_category_ids).toEqual(['c1','c2']);
 await picker.getByRole('button',{name:'冻结筛选中的正式负样本',exact:true}).click();
 await expect(picker.locator('.frozen-sources')).toContainText('项目公共负样本池 3 张');
 expect(freezeBodies.at(-1)?.negative_category_ids).toEqual(['c1','c2']);
 expect(freezeBodies.at(-1)?.annotation_state).toBe('');
 expect(freezeBodies.at(-1)?.history_policy).toBe('new_for_algorithm');
 await expect(picker.locator('.frozen-sources')).toContainText('合计 7 张');
 await page.setViewportSize({width:1280,height:720});
 await expect(picker.locator('.training-pool-gallery article')).toHaveCount(3);
 const firstCard=picker.locator('.training-pool-gallery article').first();
 await expect(firstCard).toBeInViewport({ratio:1});
 await picker.getByRole('button',{name:'查看本页冻结成员',exact:true}).click();
 const frozenReview=page.getByRole('dialog',{name:'本页冻结成员'});
 await expect(frozenReview.getByRole('row').filter({hasText:'bg1.jpg'})).toContainText('在冻结范围');
 await frozenReview.getByRole('button',{name:'关闭',exact:true}).click();
 await expect(frozenReview).toBeHidden();
 await expect(picker.getByRole('img',{name:'bg1.jpg',exact:true})).toHaveJSProperty('naturalWidth',300);
 const apply=picker.getByRole('button',{name:'确认选择',exact:true});
 await expect(apply).toBeInViewport({ratio:1});
 await uxSample(page,'native-multi-source-sources');
 await page.reload();
 await page.getByRole('button',{name:'选择训练素材'}).click();
 picker=page.locator('.training-materials');
 await expect(picker.locator('.frozen-sources')).toContainText('合计 7 张');
 await picker.locator('.el-select__wrapper').filter({has:page.getByRole('combobox',{name:'素材来源'})}).click();
 await page.getByRole('option',{name:'普通素材'}).click();
 await expect(picker.locator('.frozen-range')).toContainText('已冻结 4 张');
 await uxSample(page,'native-multi-source-restored');
 await picker.getByRole('button',{name:'确认选择',exact:true}).click();
 await expect(picker).toBeHidden();
 await expect.poll(()=>page.evaluate(key=>{const raw=sessionStorage.getItem(key);return raw?JSON.parse(raw).draft?.trainSelectionRef:''},'native-training:'+JSON.stringify([JSON.stringify(['training-v2',JSON.stringify(['','tester']),'p','a','','','','']), '']))).toBe('multi-combined');
 expect(unionBody.source_refs.map((row:any)=>row.kind).sort()).toEqual(['ordinary','project']);
 expect(unionBody.train_image_ids).toBeUndefined();
 expect(JSON.stringify(unionBody).length).toBeLessThan(4000);
 expect(summaryBody.train_selection_ref).toBe('multi-combined');
 expect(freezeBodies.map(body=>body.negative_pool_scope||'ordinary').sort()).toEqual(['ordinary','project']);

 const showNegative=()=>page.getByRole('button',{name:/从公共池添加负样本/}).click();
 const switchPool=async(name:string)=>{
  await picker.locator('.el-select__wrapper').filter({has:page.getByRole('combobox',{name:'素材来源'})}).click();
  await page.getByRole('option',{name,exact:true}).click();
 };
 await showNegative();
 await expect(picker.getByRole('combobox',{name:'素材来源'})).toBeVisible();
 await expect(picker.locator('.el-select__wrapper').filter({has:page.getByRole('combobox',{name:'素材来源'})})).toContainText('公共池');
 await picker.locator('.el-select__wrapper').filter({has:page.getByRole('combobox',{name:'素材来源'})}).click();
 await expect(page.getByRole('option',{name:'算法池',exact:true})).toHaveCount(0);
 await page.keyboard.press('Escape');
 await picker.getByRole('button',{name:'冻结筛选中的正式负样本',exact:true}).click();
 await expect(picker.locator('.frozen-range')).toContainText('已冻结 3 张');
 await page.reload();
 await showNegative();
 await expect(picker.locator('.frozen-range')).toContainText('已冻结 3 张');
 expect(freezeBodies.slice(-1).map(body=>[body.negative_pool_scope,body.sample_role,body.role]))
  .toEqual([['project','confirmed_negative','train']]);
});

test('native frozen range accepts a bounded pool supplement and recovers a lost union receipt',async({page})=>{
 const revision={repository_revision:1,annotation_revision:1,usage_revision:1,negative_pool_revision:1,negative_confirmation_revision:1};
 let unionBody:any=null,firstUnionId='',unionCalls=0,derivedRef='';
 await page.route('**/app/**',route=>{const name=new URL(route.request().url()).pathname.slice(5)||'index.html';return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'})});
 await page.route('**/api/**',async route=>{
  const r=route.request(),path=new URL(r.url()).pathname,data=r.postDataJSON?.();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path.endsWith('/algorithms'))return route.fulfill({json:{ok:true,project_id:'p',items:[{id:'a',name:'补选算法',algorithm_type:'yolo_ultralytics',source_type:'local',versions:[]}],total:1,page:1,page_size:20}});
  if(path.endsWith('/algorithms/a'))return route.fulfill({json:{ok:true,algorithm:{id:'a',name:'补选算法',algorithm_type:'yolo_ultralytics',source_type:'local',versions:[]}}});
  if(path.endsWith('/base-resolution'))return route.fulfill({json:{ok:true,project_id:'p',algorithm_id:'a',latest_version:null,latest_trainable_version:null,effective_base_version:null,blocked_reason:'NO_HISTORY',latest_block_detail:'',unorderable_version_ids:[],version_count:0,creation_base:{allowed:true,version_id:'',code:'',message:'',solution:''}}});
  if(path.endsWith('/pretrained-bases'))return route.fulfill({json:{ok:true,items:[{version_id:'pt-old',version_name:'历史 PT 甲',ready:false,security_status:'INVALID',class_count:3}]}});
  if(path.endsWith('/benchmark-reuse'))return route.fulfill({json:{available:false,reason:'首次训练无历史基准'}});
  if(path==='/api/training_options')return route.fulfill({json:{targets:[{id:'cpu',name:'隔离CPU',type:'local',status:'ready',framework:'ultralytics',algorithms:[{key:'yolo_detect',base_model:'yolo11n.pt',default_imgsz:640}],base_models:[{value:'yolo11n.pt',model_status:'FOUND',trainable:true,public_mother_eligible:true,source:'upload'}]}]}});
  if(path==='/api/v62/training-devices')return route.fulfill({json:{recommended:'auto',options:[{id:'auto',label:'自动',available:true}]}});
  if(path==='/api/system/recommendation')return route.fulfill({json:{device:'cpu',batch:1,workers:0}});
  if(path.endsWith('/labels'))return route.fulfill({json:{items:[{code:'smoke'}]}});
  if(path.endsWith('/compatibility'))return route.fulfill({json:{compatible:true,issue_count:0,issue_counts:{},material_revision:1,annotation_revision:1}});
  if(path.endsWith('/revision'))return route.fulfill({json:revision});
  if(path.endsWith('/negative-pool/categories'))return route.fulfill({json:{items:[{id:'c1',name:'背景',enabled:true}]}});
  if(path.endsWith('/selection-reference'))return route.fulfill({json:{selection_ref:'ref-ordinary',count:4,role:'train'}});
  if(path.endsWith('/selection-derive')){
   derivedRef='child-'+data.request_id;
   return route.fulfill({json:{selection_ref:derivedRef,parent_ref:data.parent_ref,role:data.role,count:3}});
  }
  if(path.endsWith('/selection-membership'))return route.fulfill({json:{items:data.image_ids}});
  if(path.endsWith('/selection-union')){
   unionCalls++;
   if(unionCalls===1){firstUnionId=data.request_id;return route.abort('connectionreset');}
   unionBody=data;
   return route.fulfill({json:{selection_ref:'multi-combined',count:4,sources:data.source_refs,requested_count:4,deduplicated_count:0}});
  }
  if(path.endsWith('/selection-summary')){
   const count=(data.train_selection_ref||data.test_selection_ref)?4:(data.image_ids?.length||0);
   return route.fulfill({json:{...revision,requested_count:count,matched_count:count,selection_reference:!!(data.train_selection_ref||data.test_selection_ref),positive_label_codes:['smoke']}});
  }
  if(path.endsWith('/train/start'))return route.fulfill({json:{ok:true,task:{task_id:data.task_id,kind:'TRAINING',status:'QUEUED',project_id:'p'}}});
  if(path.endsWith('/page')||path.endsWith('/role-page')){
   const pool=data?.negative_pool_only;
   const ids=pool?['bg1','bg2']:['m1','m2','m3','m4'];
   return route.fulfill({json:{...revision,items:ids.map(id=>({id,filename:id+'.jpg',annotation_state:pool?'confirmed_empty':'annotated',sample_role:pool?'confirmed_negative':undefined,box_count:1,selectable:true})),page:1,page_size:40,has_next:false,total:ids.length}});
  }
  if(path.endsWith('/transfer-plan'))return route.fulfill({json:{ok:true,preview:{resolved_strategy:'mapped_transfer',requested_strategy:'auto',explanation:'',mapped_class_count:0,new_class_count:1,plan_digest:'vue-fixture-plan',source:{label:'母模型',asset_id:'pt-fixture',nc:2},target:{nc:1},classes:[{target_class_id:0,target_code:'smoke',target_output_name:'smoke',source_class_id:null,source_name:null,status:'newly_initialized',decision:'unmatched'}],source_classes:[{class_id:0,name:'smoke'}]}}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.592'}});
  throw new Error('Unexpected API '+path);
 });
 await page.addInitScript(([key,value])=>sessionStorage.setItem(key,value),[
  'native-training:'+JSON.stringify([JSON.stringify(['training-v2',JSON.stringify(['','tester']),'p','a','','','','']), '']),
  JSON.stringify({draft:{algorithmId:'a',materialIds:[],testMaterialIds:[],newLabelCodes:['smoke'],config:{},trainingMode:'full',history_policy:'new_for_algorithm'},train:{ids:[],count:0}}),
 ]);
 await page.goto('/app/#/projects/p/training/create?algorithm=a');
 await expect(page.getByRole('button',{name:'核验并创建训练',exact:true})).toBeVisible();
 await page.getByRole('button',{name:'选择训练素材'}).click();
 let picker=page.locator('.training-materials');
 await picker.getByRole('button',{name:'冻结全部筛选结果',exact:true}).click();
 await expect(picker.locator('.frozen-range')).toContainText('已冻结 4 张');
 // Exclude one frozen member, then supplement a project-pool row by hand.
 const firstRow=picker.locator('.el-table__body-wrapper .el-checkbox').first();
 await expect(firstRow).toBeEnabled();
 await firstRow.click();
 await expect(picker.locator('.frozen-range')).toContainText('已排除 1 张');
 const sourceSelect=picker.locator('.el-select__wrapper').filter({has:page.getByRole('combobox',{name:'素材来源'})});
 await sourceSelect.click();
 await page.getByRole('option',{name:'公共池'}).click();
 const supplement=picker.locator('.training-pool-gallery .el-checkbox').first();
 await expect(supplement).toBeEnabled();
 await supplement.click();
 await expect(picker.locator('.scope-summary')).toContainText('另选 1 张待合并');
 await picker.getByRole('button',{name:'确认选择',exact:true}).click();
 await expect(picker.getByRole('alert')).toBeVisible();
 expect(unionCalls).toBe(1);
 await page.reload();
 await page.getByRole('button',{name:'选择训练素材'}).click();
 picker=page.locator('.training-materials');
 await expect(picker.locator('.frozen-range')).toContainText('已选 3 张');
 await expect(picker.locator('.scope-summary')).toContainText('另选 1 张待合并');
 await picker.getByRole('button',{name:'确认选择',exact:true}).click();
 await expect(picker).toBeHidden();
 expect(unionCalls).toBe(2);
 expect(unionBody.request_id).toBe(firstUnionId);
 expect(unionBody.source_refs.map((row:any)=>row.kind).sort()).toEqual(['ordinary','project']);
 expect(unionBody.source_refs.find((row:any)=>row.kind==='ordinary').selection_ref).toBe(derivedRef);
 expect(unionBody.source_refs.find((row:any)=>row.kind==='project').image_ids).toEqual(['bg1']);
 await page.getByRole('button',{name:'选择训练素材'}).click();
 picker=page.locator('.training-materials');
 await picker.getByRole('button',{name:'确认选择',exact:true}).click();
 await expect(picker).toBeHidden();
 expect(unionCalls).toBe(2);
});


test('native training: external histories inherit one read-only base',async({page})=>{
 const asset={id:'a',name:'新畅联外部算法',algorithm_type:'yolo_ultralytics',source_type:'EXTERNAL_IMPORT',versions:[
  {id:'v1',version_name:'历史版本甲',version_no:'1',pretrained_sha256:'a'.repeat(64),label_schema:[{code:'fire'},{code:'smoke'}]},
  {id:'v2',version_name:'历史版本乙',version_no:'2',pretrained_sha256:'b'.repeat(64),label_schema:[{code:'fire'},{code:'smoke'}]},
  {id:'v3',version_name:'最新正式版本丙',version_no:'3',pretrained_sha256:'c'.repeat(64),pretrained_model_path:'/srv/external/best-c.pt',pretrained_framework:'ultralytics',pretrained_source_weight_id:'weight-c',label_schema:[{code:'fire'},{code:'smoke'}]},
 ]};
 await page.route('**/app/**',route=>{const name=new URL(route.request().url()).pathname.slice(5)||'index.html';return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'})});
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目'}]});
  if(path.endsWith('/algorithms'))return route.fulfill({json:{ok:true,project_id:'p',items:[asset],total:1,page:1,page_size:20}});
  if(path.endsWith('/algorithms/a'))return route.fulfill({json:{ok:true,algorithm:asset}});
  if(path.endsWith('/base-resolution'))return route.fulfill({json:{ok:true,project_id:'p',algorithm_id:'a',external:true,
   latest_version:{version_id:'v3',version_name:'最新正式版本丙'},latest_trainable_version:{version_id:'v3'},effective_base_version:{version_id:'v3',version_name:'最新正式版本丙'},
   blocked_reason:'',latest_block_detail:'',unorderable_version_ids:[],version_count:3,
   creation_base:{allowed:true,version_id:'v3',code:'',message:'',solution:''}}});
  if(path.endsWith('/pretrained-bases'))return route.fulfill({json:{ok:true,items:[
   {version_id:'v1',version_name:'历史版本甲',ready:true,security_status:'VERIFIED',class_count:2},
   {version_id:'v2',version_name:'历史版本乙',ready:true,security_status:'VERIFIED',class_count:2},
   {version_id:'v3',version_name:'最新正式版本丙',ready:true,security_status:'VERIFIED',class_count:2,sha256:'c'.repeat(64),source_weight_id:'weight-c',task:'detect'},
  ]}});
  if(path.endsWith('/benchmark-reuse'))return route.fulfill({json:{available:false,reason:'首次训练无历史基准'}});
  if(path==='/api/training_options')return route.fulfill({json:{targets:[{id:'cpu',name:'隔离CPU',type:'local',status:'ready',framework:'ultralytics',algorithms:[{key:'yolo_detect',base_model:'yolo11n.pt',default_imgsz:640}],base_models:[]}]}});
  if(path==='/api/v62/training-devices')return route.fulfill({json:{recommended:'auto',options:[{id:'auto',label:'自动',available:true}]}});
  if(path==='/api/system/recommendation')return route.fulfill({json:{device:'cpu',batch:1,workers:0}});
  if(path.endsWith('/compatibility'))return route.fulfill({json:{compatible:true,issue_count:0,issue_counts:{},material_revision:1,annotation_revision:1}});
  return route.fulfill({json:{items:[],total:0,page:1,page_size:40,has_next:false}});
 });
 await page.goto('/app/#/projects/p/training/create?algorithm=a');
 const card=page.locator('.base-card[aria-label="自动继承训练基座"]');
 await expect(card).toBeVisible();
 await expect(card).toContainText('自动继承，无需选择模型文件');
 await expect(card).toContainText('最新正式版本丙');
 await expect(card).toContainText('best-c.pt');
 await expect(card).toContainText('新畅联');
 await expect(card).toContainText('2 类');
 await expect(page.locator('.el-form-item').filter({hasText:'训练基座'})).toHaveCount(0);
 await expect(page.locator('.el-form-item').filter({hasText:'母模型'})).toHaveCount(0);
 await expect(page.getByText(/历史版本甲|历史版本乙/)).toHaveCount(0);
 await card.getByText('技术详情',{exact:true}).click();
 await expect(card).toContainText('weight-c');
 await expect(card).toContainText('c'.repeat(64));
 await expect(card.getByRole('link',{name:'在算法库查看该版本'})).toHaveAttribute('href',/version=v3/);
 const resources=page.getByRole('region',{name:'模型与训练资源'});
 for(const [width,height] of [[1366,768],[1440,900],[1920,1080]]){
  await page.setViewportSize({width,height});
  const panel=await resources.boundingBox();
  const facts=await card.boundingBox();
  expect(facts!.width).toBeGreaterThan(panel!.width*0.9);
  await expect.poll(()=>page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width+1);
  await resources.scrollIntoViewIfNeeded();
  await page.screenshot({path:`../test-results/vue-catalog/training-base-inherited-${width}x${height}.png`,animations:'disabled'});
 }
});

test('native training: an unreadable base blocks instead of offering a mother model',async({page})=>{
 const asset={id:'a',name:'外部算法',algorithm_type:'yolo_ultralytics',source_type:'EXTERNAL_IMPORT',versions:[{id:'v3',version_name:'最新版'}]};
 await page.route('**/app/**',route=>{const name=new URL(route.request().url()).pathname.slice(5)||'index.html';return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'})});
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目'}]});
  if(path.endsWith('/algorithms'))return route.fulfill({json:{ok:true,project_id:'p',items:[asset],total:1,page:1,page_size:20}});
  if(path.endsWith('/algorithms/a'))return route.fulfill({json:{ok:true,algorithm:asset}});
  if(path.endsWith('/base-resolution'))return route.fulfill({status:503,json:{detail:'base resolution unavailable'}});
  if(path.endsWith('/training_options')||path==='/api/training_options')return route.fulfill({json:{targets:[{id:'cpu',name:'隔离CPU',type:'local',status:'ready',framework:'ultralytics',algorithms:[{key:'yolo_detect',base_model:'yolo11n.pt'}],base_models:[{value:'yolo11n.pt',name:'公共母模型',trainable:true,public_mother_eligible:true,source:'upload',model_status:'FOUND'}]}]}});
  if(path==='/api/v62/training-devices')return route.fulfill({json:{recommended:'auto',options:[{id:'auto',label:'自动',available:true}]}});
  if(path==='/api/system/recommendation')return route.fulfill({json:{device:'cpu',batch:1,workers:0}});
  return route.fulfill({json:{items:[],total:0,page:1,page_size:40,has_next:false}});
 });
 await page.goto('/app/#/projects/p/training/create?algorithm=a');
 const block=page.locator('.base-block');
 await expect(block).toBeVisible();
 await expect(block).toContainText('无法读取正式训练基座');
 await expect(block).toContainText('TRAINING_BASE_READ_FAILED');
 await expect(page.locator('.el-form-item').filter({hasText:'母模型'})).toHaveCount(0);
 await expect(page.locator('.base-card[aria-label="自动继承训练基座"]')).toHaveCount(0);
 await page.setViewportSize({width:1440,height:900});
 await page.screenshot({path:'../test-results/vue-catalog/training-base-blocked-1440x900.png',animations:'disabled'});
});

async function installTrainingPickerScopeFixture(page:any,options:any={}){
 const revision={repository_revision:1,annotation_revision:1,usage_revision:1,negative_pool_revision:1,negative_confirmation_revision:1};
 const rowsByPage:Record<number,string[]>=options.rowsByPage||{1:['m1','m2','m3','m4']};
 const allIds=[...new Set(Object.values(rowsByPage).flat())];
 const total=options.total??allIds.length;
 const extraRowsByQuery:Record<string,string[]>=options.extraRowsByQuery||{};
 const state:any={freezeBodies:[],deriveBodies:[],summaryBodies:[],membershipBodies:[],startBodies:[],unionBodies:[],
  freezeRefs:new Map<string,string>(),deriveRequests:new Map<string,any>(),
  selectionMembers:new Map<string,string[]>(),failNextFreeze:false,failNextPage:false};
 await page.route('**/app/**',(route:any)=>{const name=new URL(route.request().url()).pathname.slice(5)||'index.html';return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'})});
 await page.route('**/api/**',async(route:any)=>{
  const request=route.request(),path=new URL(request.url()).pathname,data=request.postDataJSON?.();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
  if(path.endsWith('/algorithms'))return route.fulfill({json:{ok:true,project_id:'p',items:[{id:'a',name:'选材范围算法',algorithm_type:'yolo_ultralytics',source_type:'local',versions:[]}],total:1,page:1,page_size:20}});
  if(path.endsWith('/algorithms/a'))return route.fulfill({json:{ok:true,algorithm:{id:'a',name:'选材范围算法',algorithm_type:'yolo_ultralytics',source_type:'local',versions:[]}}});
  if(path.endsWith('/base-resolution'))return route.fulfill({json:{ok:true,project_id:'p',algorithm_id:'a',latest_version:null,latest_trainable_version:null,effective_base_version:null,blocked_reason:'NO_HISTORY',latest_block_detail:'',unorderable_version_ids:[],version_count:0,creation_base:{allowed:true,version_id:'',code:'',message:'',solution:''}}});
  if(path.endsWith('/pretrained-bases'))return route.fulfill({json:{ok:true,items:[]}});
  if(path.endsWith('/benchmark-reuse'))return route.fulfill({json:{available:false,reason:'首次训练无历史基准'}});
  if(path==='/api/training_options')return route.fulfill({json:{targets:[{id:'cpu',name:'隔离CPU',type:'local',status:'ready',framework:'ultralytics',algorithms:[{key:'yolo_detect',base_model:'yolo11n.pt',default_imgsz:640}],base_models:[{value:'yolo11n.pt',model_status:'FOUND',trainable:true,public_mother_eligible:true,source:'upload'}]}]}});
  if(path==='/api/v62/training-devices')return route.fulfill({json:{recommended:'auto',options:[{id:'auto',label:'自动',available:true}]}});
  if(path==='/api/system/recommendation')return route.fulfill({json:{device:'cpu',batch:1,workers:0}});
  if(path.endsWith('/labels'))return route.fulfill({json:{items:[{code:'smoke'}]}});
  if(path.endsWith('/zip-fixed-sources'))return route.fulfill({json:{items:[{job_id:'zip-one',image_count:4}],next_offset:null}});
  if(path.endsWith('/compatibility'))return route.fulfill({json:{compatible:true,issue_count:0,issue_counts:{},material_revision:1,annotation_revision:1}});
  if(path.endsWith('/revision'))return route.fulfill({json:revision});
  if(path.endsWith('/negative-pool/categories'))return route.fulfill({json:{items:[]}});
  if(path.endsWith('/selection-reference')){
   state.freezeBodies.push(data);
   if(state.failNextFreeze){state.failNextFreeze=false;return route.fulfill({status:503,json:{detail:'暂时无法冻结'}});}
   if(!state.freezeRefs.has(data.request_id))state.freezeRefs.set(data.request_id,`frozen-ref-${state.freezeRefs.size+1}`);
   const ref=state.freezeRefs.get(data.request_id);
   if(!state.selectionMembers.has(ref))state.selectionMembers.set(ref,[...allIds]);
   return route.fulfill({json:{selection_ref:ref,count:state.selectionMembers.get(ref).length,role:data.role||'train',history_policy:data.history_policy||'new_for_algorithm'}});
  }
  if(path.endsWith('/selection-membership')){
   state.membershipBodies.push(data);
   const members=state.selectionMembers.get(data.selection_ref)||[];
   return route.fulfill({json:{items:(data.image_ids||[]).filter((id:string)=>members.includes(id))}});
  }
  if(path.endsWith('/selection-derive')){
   state.deriveBodies.push(data);
   if(state.deriveRequests.has(data.request_id))return route.fulfill({json:state.deriveRequests.get(data.request_id)});
   const parentMembers=state.selectionMembers.get(data.parent_ref)||[...allIds];
   const excluded=new Set(data.excluded_image_ids||[]);
   const members=parentMembers.filter((id:string)=>!excluded.has(id));
   const ref=`child-${data.request_id}`;
   state.selectionMembers.set(ref,members);
   const receipt={selection_ref:ref,parent_ref:data.parent_ref,role:data.role||'train',count:members.length};
   state.deriveRequests.set(data.request_id,receipt);
   return route.fulfill({json:receipt});
  }
  if(path.endsWith('/selection-summary')){
   state.summaryBodies.push(data);
   const ref=data.train_selection_ref||data.test_selection_ref;
   const frozen=Boolean(ref);
   const count=frozen?(state.selectionMembers.get(ref)?.length??0):(data.image_ids?.length||0);
   return route.fulfill({json:{...revision,requested_count:count,matched_count:count,eligible_count:count,pending_annotation_count:0,positive_label_codes:['smoke'],label_counts:{smoke:count},selection_reference:frozen,...(frozen?{}:{selection_validation:{...revision,requested_count:count,eligible_count:count,excluded_count:0,unknown_count:0}})}});
  }
  if(path.endsWith('/selection-union')){
   state.unionBodies.push(data);
   const source=data.source_refs||[];
   const ids=[...new Set(source.flatMap((row:any)=>row.image_ids||state.selectionMembers.get(row.selection_ref)||[]))];
   return route.fulfill({json:{selection_ref:`union-${data.request_id}`,count:ids.length,sources:source,requested_count:ids.length,deduplicated_count:0}});
  }
  if(path.endsWith('/page')||path.endsWith('/role-page')){
   if(data?.query&&String(data.query).includes('failed'))return route.fulfill({status:503,json:{detail:'隔离素材读取失败'}});
   if(state.failNextPage){state.failNextPage=false;return route.fulfill({status:503,json:{detail:'隔离目标页读取失败'}});}
   const extra=data?.query?extraRowsByQuery[String(data.query)]:undefined;
   const pageNumber=Number(data?.page)||1;
   const ids=extra||rowsByPage[pageNumber]||[];
   const pageTotal=extra?extra.length:total;
   return route.fulfill({json:{...revision,items:ids.map((id:string)=>({id,filename:id+'.jpg',annotation_state:'annotated',box_count:1,selectable:true})),page:pageNumber,page_size:40,has_next:!extra&&Boolean(rowsByPage[pageNumber+1]),total:pageTotal}});
  }
  if(path.endsWith('/transfer-plan'))return route.fulfill({json:{ok:true,preview:{resolved_strategy:'mapped_transfer',requested_strategy:'auto',explanation:'',mapped_class_count:0,new_class_count:1,plan_digest:'vue-fixture-plan',source:{label:'母模型',asset_id:'pt-fixture',nc:2},target:{nc:1},classes:[{target_class_id:0,target_code:'smoke',target_output_name:'smoke',source_class_id:null,source_name:null,status:'newly_initialized',decision:'unmatched'}],source_classes:[{class_id:0,name:'smoke'}]}}});
  if(path.endsWith('/train/start')){state.startBodies.push(data);return route.fulfill({json:{ok:true,task:{task_id:data.task_id,kind:'TRAINING',status:'QUEUED',project_id:'p'}}});}
  if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.592'}});
  throw new Error('Unexpected API '+path);
 });
 await page.addInitScript(([key,value]:[string,string])=>{if(!sessionStorage.getItem(key))sessionStorage.setItem(key,value)},[
  'native-training:'+JSON.stringify([JSON.stringify(['training-v2',JSON.stringify(['','tester']),'p','a','','','','']), '']),
  JSON.stringify({draft:{algorithmId:'a',materialIds:[],testMaterialIds:[],newLabelCodes:['smoke'],config:{model:'yolo11n.pt'},trainingMode:'full',history_policy:'new_for_algorithm'},train:{ids:[],count:0}}),
 ]);
 return state;
}

test('native training materials: filter edits keep old rows read-only and failed search preserves reviewed cross-page selection',async({page})=>{
 const state=await installTrainingPickerScopeFixture(page,{rowsByPage:{1:['one'],2:['two']},total:2});
 await page.goto('/app/#/projects/p/training/create?algorithm=a');
 await expect(page.getByRole('button',{name:'核验并创建训练',exact:true})).toBeVisible();
 await page.getByRole('button',{name:/选择训练素材/}).click();
 const picker=page.locator('.training-materials');
 await expect(picker.locator('[data-testid="effective-filter-line"]')).toContainText('当前已生效筛选');
 await expect(picker.locator('[data-testid="effective-filter-line"]')).toContainText('标注状态 已标注');
 await expect(picker.locator('[data-testid="effective-filter-line"]')).toContainText('训练历史策略 仅本算法未训练素材');
 const counts=picker.locator('.picker-count-facts');
 await expect(counts).toContainText('匹配总数 2 张');
 await expect(counts).toContainText('冻结总数 0 张');
 await expect(counts).toContainText('排除数 0 张');
 await expect(counts).toContainText('最终确认数 0 张');
 await expect(counts).toContainText('多来源去重后 0 张');
 const countRow=(name:string)=>page.locator('label.el-checkbox').filter({has:page.getByRole('checkbox',{name:`选择 ${name}.jpg`,exact:true})});
 const first=picker.getByRole('checkbox',{name:'选择 one.jpg',exact:true});
 await expect(first).toBeEnabled();
 await countRow('one').click();
 await picker.getByRole('button',{name:'下一页',exact:true}).click();
 await expect(picker.getByText('two.jpg',{exact:true})).toBeVisible();
 await countRow('two').click();
 await expect(picker.getByRole('button',{name:'查看已选 2',exact:true})).toBeVisible();
 const search=picker.getByRole('textbox',{name:'图片名称'});
 await search.fill('not applied');
 await expect(picker.locator('[data-testid="effective-filter-line"]')).toContainText('编辑中的筛选待应用');
 await expect(picker.locator('.read-only-rows')).toContainText('仅供只读参考');
 await expect(picker.getByRole('button',{name:'选择本页',exact:true})).toBeDisabled();
 await expect(picker.getByRole('button',{name:'冻结全部筛选结果',exact:true})).toBeDisabled();
 await expect(picker.getByRole('checkbox',{name:'选择 two.jpg',exact:true})).toBeDisabled();
 await expect(picker.getByRole('button',{name:'查看已选 2',exact:true})).toBeVisible();
 await search.fill('failed read');
 await picker.getByRole('button',{name:'搜索',exact:true}).click();
 await expect(picker.getByRole('alert').first()).toContainText('隔离素材读取失败');
 await expect(picker.getByText('two.jpg',{exact:true})).toBeVisible();
 await expect(picker.getByRole('checkbox',{name:'选择 two.jpg',exact:true})).toBeDisabled();
 await expect(picker.getByRole('button',{name:'选择本页',exact:true})).toBeDisabled();
 await expect(picker.getByRole('button',{name:'冻结全部筛选结果',exact:true})).toBeDisabled();
 await expect(picker.getByRole('button',{name:'查看已选 2',exact:true})).toBeVisible();
 const stale=picker.locator('.stale-selection-confirm');
 await expect(stale).toContainText('此前跨页逐张已选 2 张');
 const confirm=picker.getByRole('button',{name:'确认选择',exact:true});
 await expect(confirm).toBeDisabled();
 await stale.locator('label.el-checkbox').filter({hasText:'我确认沿用此前已有选择，不依赖当前筛选结果'}).click();
 await expect(confirm).toBeEnabled();
 await confirm.click();
 await expect(picker).toBeHidden();
 expect(state.summaryBodies.at(-1)?.image_ids).toEqual(['one','two']);
 await expect(page.getByText(/最终确认 2 张 · 合并后 2 张/)).toBeVisible();
 await expect(page.getByRole('button',{name:/选择训练素材.*正样本组 2 张/})).toBeVisible();
 await expect(page.getByRole('complementary',{name:'训练摘要'})).toContainText(/已选训练素材\s*2 张/);
});

test('native training materials: failed target page keeps last successful page and retries without skipping',async({page})=>{
 const state=await installTrainingPickerScopeFixture(page,{rowsByPage:{1:['p1'],2:['p2']},total:2});
 await page.goto('/app/#/projects/p/training/create?algorithm=a');
 await expect(page.getByRole('button',{name:'核验并创建训练',exact:true})).toBeVisible();
 await page.getByRole('button',{name:/选择训练素材/}).click();
 const picker=page.locator('.training-materials');
 const next=picker.getByRole('button',{name:'下一页',exact:true});
 await expect(picker.getByText('p1.jpg',{exact:true})).toBeVisible();
 await expect(picker.locator('.picker-pagination')).toContainText('第 1 页');
 state.failNextPage=true;
 await next.click();
 await expect(picker.getByRole('alert').first()).toContainText('隔离目标页读取失败');
 await expect(picker.getByText('p1.jpg',{exact:true})).toBeVisible();
 await expect(picker.locator('.picker-pagination')).toContainText('第 1 页（上次成功页）');
 await expect(next).toBeEnabled();
 await expect(picker.getByRole('button',{name:'上一页',exact:true})).toBeDisabled();
 await next.click();
 await expect(picker.getByText('p2.jpg',{exact:true})).toBeVisible();
 await expect(picker.locator('.picker-pagination')).toContainText('第 2 页');
 await expect(picker.getByRole('alert')).toHaveCount(0);
 await expect(picker.getByText('p1.jpg',{exact:true})).toHaveCount(0);
});

test('native training materials: duplicate freeze preserves one excluded member and replacement only swaps after a verified receipt',async({page})=>{
 const state=await installTrainingPickerScopeFixture(page,{rowsByPage:{1:['m1','m2','m3','m4']},total:4});
 await page.goto('/app/#/projects/p/training/create?algorithm=a');
 await expect(page.getByRole('button',{name:'核验并创建训练',exact:true})).toBeVisible();
 const openTrain=()=>page.getByRole('button',{name:/选择训练素材/}).click();
 const picker=page.locator('.training-materials');
 const counts=()=>picker.locator('.picker-count-facts');
 await openTrain();
 const freeze=picker.getByRole('button',{name:'冻结全部筛选结果',exact:true});
 await freeze.click();
 await expect(picker.locator('.frozen-range')).toContainText('已冻结 4 张');
 await expect(counts()).toContainText('冻结总数 4 张');
 await expect(counts()).toContainText('排除数 0 张');
 await expect(counts()).toContainText('最终确认数 4 张');
 const firstFreezeId=state.freezeBodies[0].request_id;
 await picker.getByRole('checkbox',{name:'选择 m2.jpg',exact:true}).press('Space');
 await expect(picker.locator('.frozen-range')).toContainText('已选 3 张 · 已排除 1 张');
 await expect(counts()).toContainText('冻结总数 4 张');
 await expect(counts()).toContainText('排除数 1 张');
 await expect(counts()).toContainText('最终确认数 3 张');
 await freeze.click();
 await expect.poll(()=>state.freezeBodies.length).toBe(2);
 expect(state.freezeBodies[1].request_id).toBe(firstFreezeId);
 await expect(picker.locator('.frozen-range')).toContainText('已选 3 张 · 已排除 1 张');
 await expect(counts()).toContainText('最终确认数 3 张');
 const confirm=picker.getByRole('button',{name:'确认选择',exact:true});
 await confirm.click();
 await expect(picker).toBeHidden();
 expect(state.deriveBodies).toHaveLength(1);
 expect(state.deriveBodies[0].excluded_image_ids).toEqual(['m2']);
 const childRef=state.deriveBodies.length?`child-${state.deriveBodies[0].request_id}`:'';
 expect(state.summaryBodies.at(-1)?.train_selection_ref).toBe(childRef);
 expect(state.summaryBodies.at(-1)?.image_ids||[]).toEqual([]);
 await expect(page.getByText(/最终确认 3 张 · 合并后 3 张/)).toBeVisible();
 await expect(page.getByRole('button',{name:/选择训练素材.*正样本组 3 张/})).toBeVisible();
 await expect(page.getByRole('complementary',{name:'训练摘要'})).toContainText(/已选训练素材\s*3 张/);

 // Reopening and repeating the same freeze must keep the exclusion and confirmed receipt.
 await openTrain();
 await expect(picker.locator('.frozen-range')).toContainText('已选 3 张 · 已排除 1 张');
 await freeze.click();
 await expect.poll(()=>state.freezeBodies.length).toBe(3);
 expect(state.freezeBodies[2].request_id).toBe(firstFreezeId);
 await expect(picker.locator('.frozen-range')).toContainText('已选 3 张 · 已排除 1 张');
 await confirm.click();
 await expect(picker).toBeHidden();
 expect(state.deriveBodies).toHaveLength(1);
 expect(state.summaryBodies.at(-1)?.train_selection_ref).toBe(childRef);
 await expect(page.getByText(/最终确认 3 张 · 合并后 3 张/)).toBeVisible();

 // A genuinely new filter requires explicit replacement confirmation; failure keeps the old range.
 const search=picker.getByRole('textbox',{name:'图片名称'});
 await page.getByRole('button',{name:/选择训练素材/}).click();
 await expect(picker.locator('.frozen-range')).toContainText('已选 3 张');
 await search.fill('replacement');
 await picker.getByRole('button',{name:'搜索',exact:true}).click();
 await expect(picker.locator('[data-testid="effective-filter-line"]')).toContainText('关键词 replacement');
 const replacementFreeze=picker.getByRole('button',{name:'冻结全部筛选结果',exact:true});
 await replacementFreeze.click();
 const replaceDialog=page.getByRole('dialog',{name:'替换已冻结的选材范围'});
 await expect(replaceDialog).toContainText('冻结总数 4 张');
 await expect(replaceDialog).toContainText('排除 1 张');
 await expect(replaceDialog).toContainText('已确认 3 张');
 await expect(replaceDialog).toContainText('失败或结果未知时保留原范围');
 await replaceDialog.getByRole('button',{name:'保留原范围',exact:true}).click();
 await expect(replaceDialog).toBeHidden();
 expect(state.freezeBodies).toHaveLength(3);
 await expect(picker.locator('.frozen-range')).toContainText('已选 3 张 · 已排除 1 张');
 state.failNextFreeze=true;
 await replacementFreeze.click();
 await replaceDialog.getByRole('button',{name:'确认替换并重新冻结',exact:true}).click();
 await expect(picker.getByRole('alert').first()).toContainText('暂时无法冻结');
 expect(state.freezeBodies).toHaveLength(4);
 await expect(picker.locator('.frozen-range')).toContainText('已选 3 张 · 已排除 1 张');
 await expect(counts()).toContainText('最终确认数 3 张');
 await replacementFreeze.click();
 await replaceDialog.getByRole('button',{name:'确认替换并重新冻结',exact:true}).click();
 await expect(picker.locator('.frozen-range')).toContainText('已冻结 4 张');
 await expect(counts()).toContainText('排除数 0 张');
 await expect(counts()).toContainText('最终确认数 4 张');
 await confirm.click();
 await expect(picker).toBeHidden();
 await expect(page.getByText(/最终确认 4 张 · 合并后 4 张/)).toBeVisible();
 await expect(page.getByRole('button',{name:/选择训练素材.*正样本组 4 张/})).toBeVisible();
});

test('native training: split percentages survive fixed ZIP and mode round-trips',async({page})=>{
 const state=await installTrainingPickerScopeFixture(page);
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/training/create?algorithm=a');
 await expect(page.getByRole('button',{name:'核验并创建训练',exact:true})).toBeVisible();
 const split=()=>page.locator('.el-form-item').filter({hasText:'划分模式'}).locator('.el-select__wrapper');
 const splitText=()=>page.locator('.el-form-item').filter({hasText:'划分模式'}).locator('.el-select__placeholder');
 const val=()=>page.locator('.el-form-item').filter({hasText:'Val 比例 %'}).getByRole('spinbutton');
 const testPercent=()=>page.locator('.el-form-item').filter({hasText:'Test 比例 %'}).getByRole('spinbutton');
 await expect(splitText()).toHaveText('训练池随机 Test');
 await expect(val()).toHaveValue('20');
 await expect(testPercent()).toHaveValue('20');
 const choose=async(name:string)=>{await split().click();await page.getByRole('option',{name,exact:true}).click()};
 await choose('按 ZIP 来源固定划分');
 await expect(val()).toHaveCount(0);
 await expect(testPercent()).toHaveCount(0);
 await choose('训练池随机 Test');
 await expect(val()).toHaveValue('20');
 await expect(testPercent()).toHaveValue('20');
 await page.screenshot({path:'../test-results/vue-catalog/training-val-roundtrip-default-1440x900.png',animations:'disabled'});
 await val().fill('35'); await val().press('Tab');
 await testPercent().fill('15'); await testPercent().press('Tab');
 await expect(val()).toHaveValue('35'); await expect(testPercent()).toHaveValue('15');
 await choose('按 ZIP 来源固定划分');
 await choose('训练池随机 Test');
 await expect(val()).toHaveValue('35'); await expect(testPercent()).toHaveValue('15');
 await choose('独立 Test');
 await expect(val()).toHaveValue('35');
 await expect(testPercent()).toHaveCount(0);
 await choose('按 ZIP 来源固定划分');
 await expect(splitText()).toHaveText('按 ZIP 来源固定划分');
 await page.reload();
 await expect(page.getByRole('button',{name:'核验并创建训练',exact:true})).toBeVisible();
 await expect(splitText()).toHaveText('按 ZIP 来源固定划分');
 await expect(val()).toHaveCount(0);
 await choose('训练池随机 Test');
 await expect(val()).toHaveValue('35');
 await expect(testPercent()).toHaveValue('15');
 await page.screenshot({path:'../test-results/vue-catalog/training-val-roundtrip-explicit-1440x900.png',animations:'disabled'});
 await page.getByRole('button',{name:/选择训练素材/}).click();
 const picker=page.locator('.training-materials');
 await expect(picker).toBeVisible();
 await picker.getByRole('button',{name:'选择本页',exact:true}).click();
 await picker.getByRole('button',{name:'确认选择',exact:true}).click();
 await expect(picker).toBeHidden();
 const smoke=page.getByRole('checkbox',{name:'smoke',exact:true});
 const smokeLabel=page.locator('label.el-checkbox').filter({has:smoke});
 if(!(await smoke.isChecked()))await smokeLabel.click();
 await expect(smoke).toBeChecked();
 const background=page.locator('label.el-checkbox').filter({hasText:'允许后台正式资格核验'});
 if(!(await background.locator('input').isChecked()))await background.click();
 await expect(background.locator('input')).toBeChecked();
 await page.getByRole('button',{name:'核验并创建训练',exact:true}).click();
 const confirmation=page.getByRole('dialog',{name:'确认本次训练',exact:true});
 await expect(confirmation).toContainText(/Val\s*35%/);
 await expect(confirmation).toContainText(/Test\s*15%/);
 await confirmation.getByRole('button',{name:'确认核验并创建',exact:true}).click();
 await expect.poll(()=>state.startBodies.length).toBe(1);
 expect(state.startBodies[0]).toMatchObject({split_mode:'random_test_from_training_pool',validation_percent:35,experiment_percent:15});
});

test('native training materials: picker dialog is viewport-centered with reachable controls and focus return',async({page})=>{
 const rows=Array.from({length:24},(_,index)=>`m${index+1}`);
 await installTrainingPickerScopeFixture(page,{rowsByPage:{1:rows},total:rows.length});
 await page.setViewportSize({width:1366,height:768});
 await page.goto('/app/#/projects/p/training/create?algorithm=a');
 await expect(page.getByRole('button',{name:'核验并创建训练',exact:true})).toBeVisible();
 const trigger=page.getByRole('button',{name:/选择训练素材/});
 await trigger.click();
 const dialog=page.getByRole('dialog',{name:'选择训练素材',exact:true});
 await expect(dialog).toBeVisible();
 for(const [width,height] of [[1366,768],[1440,900]] as const){
  await page.setViewportSize({width,height});
  await expect.poll(async()=>{
   const box=await dialog.locator('.el-dialog').boundingBox();
   if(!box)return Number.POSITIVE_INFINITY;
   return Math.abs(box.y-(height-(box.y+box.height)));
  }).toBeLessThan(2);
  await expect(dialog.getByRole('button',{name:'取消',exact:true})).toBeInViewport();
  await expect(dialog.getByRole('button',{name:'确认选择',exact:true})).toBeInViewport();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width+1);
  await page.screenshot({path:`../test-results/vue-catalog/training-picker-centered-${width}x${height}.png`,animations:'disabled'});
 }
 const body=await dialog.locator('.el-dialog__body').evaluate((node:Element)=>{
  const element=node as HTMLElement;
  return {overflowY:getComputedStyle(element).overflowY,clientHeight:element.clientHeight,scrollHeight:element.scrollHeight};
 });
 expect(body.overflowY).toBe('auto');
 await page.keyboard.press('Escape');
 await expect(dialog).toBeHidden();
 await expect(trigger).toBeFocused();
});

test('native training: robustness manual picker stays explicit inside the frozen main range',async({page})=>{
 const rows=Array.from({length:100},(_,index)=>`m${index+1}`);
 const state=await installTrainingPickerScopeFixture(page,{rowsByPage:{1:rows.slice(0,40),2:rows.slice(40,80),3:rows.slice(80,100)},total:100});
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/training/create?algorithm=a');
 await expect(page.getByRole('button',{name:'核验并创建训练',exact:true})).toBeVisible();
 await page.getByRole('button',{name:/选择训练素材/}).click();
 const mainPicker=page.locator('.training-materials');
 await expect(mainPicker).toBeVisible();
 await expect(mainPicker.locator('.el-table__row').first()).toBeVisible();
 await mainPicker.getByRole('button',{name:'冻结全部筛选结果',exact:true}).click();
 await expect(mainPicker.getByText(/已冻结/).first()).toBeVisible();
 await mainPicker.getByRole('button',{name:'确认选择',exact:true}).click();
 await expect(mainPicker).toBeHidden();
 await expect(page.getByRole('complementary',{name:'训练摘要'})).toContainText(/已选训练素材\s*100 张/);
 expect(state.unionBodies).toHaveLength(0);

 const robustness=page.locator('details.training-advanced').filter({hasText:'跨设备颜色鲁棒性'});
 await robustness.locator('summary').click();
 await robustness.locator('.el-select').first().locator('.el-select__wrapper').click();
 await page.getByRole('option',{name:'本任务启用',exact:true}).click();
 await robustness.locator('.el-select').nth(1).locator('.el-select__wrapper').click();
 await page.getByRole('option',{name:'手动选图',exact:true}).click();
 const choose=robustness.getByRole('button',{name:'选择训练范围内增强原图',exact:true});
 await expect(choose).toBeEnabled();
 await choose.click();
 const picker=page.locator('.training-materials');
 await expect(picker).toBeVisible();
 await expect(picker.getByRole('combobox',{name:'素材来源'})).toHaveCount(0);
 const pick=async(id:string)=>{
  await picker.locator('.el-table__row').filter({hasText:`${id}.jpg`}).locator('label.el-checkbox').click();
 };
 await expect(picker.locator('.el-table__row').first()).toBeVisible();
 await pick('m1'); await pick('m2');
 await expect(picker.locator('.picker-summary')).toContainText('已选 2 张');
 // Reopen keeps the explicit choices.
 await picker.getByRole('button',{name:'确认选择',exact:true}).click();
 await expect(picker).toBeHidden();
 await expect(robustness).toContainText('已选 2 张');
 expect(state.unionBodies).toHaveLength(0);
 await choose.click();
 await expect(picker).toBeVisible();
 await expect(picker.getByRole('checkbox',{name:'选择 m1.jpg',exact:true})).toBeChecked();
 await expect(picker.getByRole('checkbox',{name:'选择 m2.jpg',exact:true})).toBeChecked();
 // Clearing and confirming submits an explicit empty set, never the main range.
 await picker.getByRole('button',{name:'清除选择',exact:true}).click();
 await expect(picker.locator('.picker-summary')).toContainText('已选 0 张');
 await expect(picker.getByRole('button',{name:'确认选择',exact:true})).toBeEnabled();
 await picker.getByRole('button',{name:'确认选择',exact:true}).click();
 await expect(picker).toBeHidden();
 await expect(robustness).toContainText('已选 0 张');
 expect(state.startBodies).toHaveLength(0);
 // A member removed from the frozen main range cannot be confirmed as robustness input.
 await choose.click();
 await expect(picker).toBeVisible();
 await pick('m1'); await pick('m2');
 const mainRef=[...state.selectionMembers.keys()].at(-1)!;
 const members=state.selectionMembers.get(mainRef)!;
 state.selectionMembers.set(mainRef,members.filter((id:string)=>id!=='m2'));
 await picker.getByRole('button',{name:'确认选择',exact:true}).click();
 await expect(picker.getByRole('alert').first()).toContainText('增强原图已不在训练选择范围');
 await expect(picker).toBeVisible();
 state.selectionMembers.set(mainRef,members);
 await picker.getByRole('button',{name:'确认选择',exact:true}).click();
 await expect(picker).toBeHidden();
 await expect(robustness).toContainText('已选 2 张');
 expect(state.unionBodies).toHaveLength(0);

 const smoke=page.getByRole('checkbox',{name:'smoke',exact:true});
 const smokeLabel=page.locator('label.el-checkbox').filter({has:smoke});
 if(!(await smoke.isChecked()))await smokeLabel.click();
 const background=page.locator('label.el-checkbox').filter({hasText:'允许后台正式资格核验'});
 if(!(await background.locator('input').isChecked()))await background.click();
 await page.getByRole('button',{name:'核验并创建训练',exact:true}).click();
 const confirmation=page.getByRole('dialog',{name:'确认本次训练',exact:true});
 await confirmation.getByRole('button',{name:'确认核验并创建',exact:true}).click();
 await expect.poll(()=>state.startBodies.length).toBe(1);
 const body=state.startBodies[0];
 expect(body.train_selection_ref).toBe(mainRef);
 expect(body.train_image_ids).toEqual([]);
 expect(body.robustness_policy).toMatchObject({mode:'enabled',
  selection:{mode:'manual',image_ids:['m1','m2']}});
});

test('native training: split validation blocks forward navigation and independent Test choice survives mode switch',async({page})=>{
 const state=await installTrainingPickerScopeFixture(page);
 await page.goto('/app/#/projects/p/training/create?algorithm=a&dialog=1');
 const dialog=page.getByRole('dialog',{name:'创建训练任务',exact:true});
 await expect(dialog.getByRole('button',{name:'1 数据与模型',exact:true})).toBeVisible();
 await expect(dialog.getByRole('button',{name:'下一步',exact:true})).toBeEnabled();
 const split=()=>dialog.locator('.el-form-item').filter({hasText:'划分模式'}).locator('.el-select__wrapper');
 const val=()=>dialog.locator('.el-form-item').filter({hasText:'Val 比例 %'}).getByRole('spinbutton');
 const testPercent=()=>dialog.locator('.el-form-item').filter({hasText:'Test 比例 %'}).getByRole('spinbutton');
 await val().fill('80'); await testPercent().fill('30'); await testPercent().press('Tab');
 await expect(dialog.getByRole('alert').filter({hasText:'Train 比例必须大于 0'}).first()).toBeVisible();
 const step2=dialog.getByRole('button',{name:'2 训练方案',exact:true});
 await step2.click();
 await expect(dialog.getByRole('button',{name:'1 数据与模型',exact:true})).toHaveAttribute('aria-pressed','true');
 await expect(dialog.getByRole('button',{name:'2 训练方案',exact:true})).toHaveAttribute('aria-pressed','false');
 await dialog.getByRole('button',{name:'下一步',exact:true}).click();
 await expect(dialog.getByRole('button',{name:'1 数据与模型',exact:true})).toHaveAttribute('aria-pressed','true');
 await val().fill('80'); await testPercent().fill('20'); await testPercent().press('Tab');
 await expect(dialog.getByRole('alert').filter({hasText:'Train 比例必须大于 0'}).first()).toBeVisible();
 await val().press('Enter');
 await expect(dialog.getByRole('button',{name:'1 数据与模型',exact:true})).toHaveAttribute('aria-pressed','true');
 await val().fill('79'); await testPercent().fill('20'); await testPercent().press('Tab');
 await expect(dialog.getByRole('alert').filter({hasText:'Train 比例必须大于 0'})).toHaveCount(0);
 await dialog.getByRole('button',{name:'下一步',exact:true}).click();
 await expect(dialog.getByRole('button',{name:'2 训练方案',exact:true})).toHaveAttribute('aria-pressed','true');
 await dialog.getByRole('button',{name:'1 数据与模型',exact:true}).click();
 await expect(dialog.getByRole('region',{name:'模型与训练资源'})).toBeVisible();
 await split().click();
 await page.getByRole('option',{name:'独立 Test',exact:true}).click();
 await expect(val()).toHaveValue('79');
 await dialog.getByRole('button',{name:/选择独立 Test/}).click();
 const picker=page.locator('.training-materials');
 await expect(picker).toBeVisible();
 await picker.locator('.el-table__row').first().waitFor();
 await picker.getByRole('button',{name:'选择本页',exact:true}).click();
 await picker.getByRole('button',{name:'确认选择',exact:true}).click();
 await expect(picker).toBeHidden();
 await expect(dialog.getByRole('button',{name:/选择独立 Test · 4 张/})).toBeVisible();
 await split().click();
 await page.getByRole('option',{name:'训练池随机 Test',exact:true}).click();
 await expect(val()).toHaveValue('79');
 await expect(dialog.getByRole('button',{name:/选择独立 Test/})).toHaveCount(0);
 await split().click();
 await page.getByRole('option',{name:'独立 Test',exact:true}).click();
 await expect(dialog.getByRole('button',{name:/选择独立 Test · 4 张/})).toBeVisible();
 await expect.poll(()=>state.summaryBodies.filter((row:any)=>row.role==='test').length).toBeGreaterThanOrEqual(2);
 expect(state.startBodies).toHaveLength(0);
});

test('native training: external algorithm without versions offers only eligible public and own scoped weights',async({page})=>{
 const asset={id:'a',name:'无版本外部算法',algorithm_type:'yolo_ultralytics',source_type:'EXTERNAL_IMPORT',versions:[]};
 const scoped=(name:string,suffix:string,project_id:string,algorithm_id:string,trainable=true)=>({
  value:'asset:pt_'+suffix.repeat(24),name,source:'algorithm_upload',model_status:'FOUND',trainable,algorithm_scope:{project_id,algorithm_id},
 });
 await page.route('**/app/**',route=>{const name=new URL(route.request().url()).pathname.slice(5)||'index.html';return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'})});
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目'}]});
  if(path.endsWith('/algorithms'))return route.fulfill({json:{ok:true,project_id:'p',items:[asset],total:1,page:1,page_size:20}});
  if(path.endsWith('/algorithms/a'))return route.fulfill({json:{ok:true,algorithm:asset}});
  if(path.endsWith('/base-resolution'))return route.fulfill({json:{ok:true,project_id:'p',algorithm_id:'a',external:true,
   latest_version:null,latest_trainable_version:null,effective_base_version:null,
   blocked_reason:'NO_HISTORY',latest_block_detail:'',unorderable_version_ids:[],version_count:0,
   creation_base:{allowed:true,version_id:'',code:'',message:'',solution:''}}});
  if(path.endsWith('/pretrained-bases'))return route.fulfill({json:{ok:true,items:[]}});
  if(path==='/api/training_options')return route.fulfill({json:{targets:[{id:'cpu',name:'隔离CPU',type:'local',status:'ready',framework:'ultralytics',algorithms:[{key:'yolo_detect',base_model:'yolo11n.pt'}],base_models:[{value:'asset:pt_public',name:'公共母模型',trainable:true,public_mother_eligible:true,source:'upload',model_status:'FOUND'}],
   algorithm_base_models:[scoped('本算法核验模型','a','p','a'),scoped('其他算法模型','b','p','b'),scoped('其他项目模型','c','q','a'),scoped('本算法未核验模型','d','p','a',false)]}]}});
  if(path==='/api/v62/training-devices')return route.fulfill({json:{recommended:'auto',options:[{id:'auto',label:'自动',available:true}]}});
  if(path==='/api/system/recommendation')return route.fulfill({json:{device:'cpu',batch:1,workers:0}});
  return route.fulfill({json:{items:[],total:0,page:1,page_size:40,has_next:false}});
 });
 await page.goto('/app/#/projects/p/training/create?algorithm=a');
 const mother=page.locator('.el-form-item').filter({hasText:'母模型'});
 await expect(mother).toBeVisible();
 await expect(mother.locator('.el-select')).toBeVisible();
 await expect(mother.getByText(/公共母模型 · 用户上传/)).toBeVisible();
 await expect(page.getByRole('complementary',{name:'训练摘要'})).toContainText('asset:pt_public');
 await page.locator('summary').filter({hasText:'母模型资格说明'}).click();
 await expect(page.getByText(/首训可选具有公共资格的母模型/)).toBeVisible();
 await mother.getByRole('combobox').click();
 await expect(page.getByRole('option',{name:/公共母模型/})).toBeVisible();
 await expect(page.getByRole('option',{name:/其他算法模型|其他项目模型|本算法未核验模型/})).toHaveCount(0);
 await page.getByRole('option',{name:/本算法核验模型/}).click();
 await expect(page.getByRole('complementary',{name:'训练摘要'})).toContainText('asset:pt_'+'a'.repeat(24));
 await expect(page.locator('.base-card[aria-label="该算法专属 PT"]')).toHaveCount(0);
 await expect(page.getByText('只能使用本算法专属 PT')).toHaveCount(0);
 await expect(page.getByText('不会使用公共母模型池')).toHaveCount(0);
 await expect(page.locator('.base-card[aria-label="自动继承训练基座"]')).toHaveCount(0);
 await page.setViewportSize({width:1440,height:900});
 await page.screenshot({path:'../test-results/vue-catalog/training-base-external-first-1440x900.png',animations:'disabled'});
});
