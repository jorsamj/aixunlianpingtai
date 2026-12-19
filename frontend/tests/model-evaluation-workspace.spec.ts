/**
 * Independent-evaluation product acceptance (D4), against the built Vue app.
 *
 * Every API response is synthetic and isolated: this spec proves the interaction
 * contract and the rendered business states, never a production evaluation. The
 * formal create gate stays closed, including in the "admission closed" case.
 */
import {test,expect,type Page} from '@playwright/test';
import {resolve} from 'node:path';

const PROJECT='p',ALGORITHM='a',VERSION='v1';
const REPORT_URL=`/app/#/projects/${PROJECT}/algorithms/${ALGORITHM}/versions/${VERSION}/report?tab=evaluation`;

async function appAssets(page:Page){
  await page.route('**/app/**',route=>{
    const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
    if(name.includes('..'))throw new Error('unsafe fixture asset');
    return route.fulfill({path:resolve('../static/vue-app',name),
      contentType:name.endsWith('.css')?'text/css':name.endsWith('.js')?'text/javascript':'text/html'});
  });
}

type Handles={
  unions:Record<string,unknown>[];
  creates:Record<string,unknown>[];
  previews:Record<string,unknown>[];
  history:URL[];
  tasks:string[];
};

function materials(count=14){
  return Array.from({length:count},(_,i)=>({
    id:`m${i}`,image_id:`m${i}`,filename:`现场-${String(i).padStart(2,'0')}.jpg`,
    processing_status:'processed',annotation_state:'annotated',annotated:true,box_count:1,
    labels:['fire'],training_state:'trainable',sample_role:'positive',
    thumbnail_url:'',content_url:'',size_bytes:1024,width:320,height:240,
  }));
}

function baseVersion(id:string,name:string,sha:string){
  return {id,algorithm_id:ALGORITHM,version_name:name,training_status:'SUCCEEDED',
    framework:'ultralytics',artifact_verified:true,model_sha256:sha,stored_path:`/models/${id}.pt`,
    current:id===VERSION,metrics:{map50:0.72},label_schema:[
      {class_id:0,code:'fire'},{class_id:1,code:'person'}]};
}

async function setup(page:Page,state:{admissionClosed?:boolean}={}):Promise<Handles>{
  const handles:Handles={unions:[],creates:[],previews:[],history:[],tasks:[]};
  let selectedIds:string[]=[];
  const versions=[baseVersion(VERSION,'现场 V1','a'.repeat(64)),
                  baseVersion('v2','现场 V2（类别顺序不同）','b'.repeat(64))];
  const frozen='trainselection_'+'c'.repeat(32);
  const preview=(counts:Record<string,number>,digest:string)=>({
    ok:true,algorithm_id:ALGORITHM,counts,
    versions:versions.map((row,index)=>({version_id:row.id,version_name:row.version_name,
      model_sha256:row.model_sha256,class_codes:['fire','person'],class_count:2,
      cohort_class_codes:['fire'],class_digest:String(index+1).repeat(64)})),
    historical_independence:'assumed_unseen',history_coverage:'partial',
    final_image_count:counts.final_evaluation_set,blocked:counts.final_evaluation_set===0,
    preview_digest:digest,protocol:{protocol:'blind_detection_v1',operating_conf:0.25,
      iou_thresholds:[0.5,0.75]},
    ground_truth_codes:['fire'],ancestry_complete:false,unknown_ancestor_count:1,
    model_ancestry:{ancestry:[],unknown_parent_version_ids:[VERSION],cycle_evidence:[],complete:false},
  });
  const counts={selected:10,unique:10,legal_positive:7,legal_negative:2,
    excluded_historical_exposure:1,excluded_unqualified:0,assumed_unseen:1,final_evaluation_set:9};

  await appAssets(page);
  await page.route('**/api/**',async route=>{
    const url=new URL(route.request().url()),path=url.pathname,method=route.request().method();
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'验收用户'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:PROJECT,name:'验收项目'}]});
    if(path.includes('/bootstrap/snapshot'))return route.fulfill({json:{ok:true,project:{id:PROJECT,name:'验收项目'},projects:[{id:PROJECT,name:'验收项目'}],pages:[],labels:[]}});
    if(path.startsWith('/api/v53/'))return route.fulfill({json:{ok:true,items:[],pages:[],labels:[]}});
    // --- training report shell (NativeTrainingReport) ---
    if(path.includes('/jobs/')&&path.endsWith('/report'))return route.fulfill({json:{ok:true,job_id:VERSION,status:'succeeded',metrics:{},history:[],items:[]}});
    if(path.includes('/v12/projects/')&&path.includes('/algorithms/')){
      if(path.includes('/versions/')){
        return route.fulfill({json:{ok:true,project_id:PROJECT,algorithm_id:ALGORITHM,
          version:versions[0],artifacts:{items:[],total:0,truncated:false}}});
      }
      const versionId=url.searchParams.get('version_id');
      if(versionId){
        const version=versions.find(row=>row.id===versionId)||versions[0];
        return route.fulfill({json:{ok:true,project_id:PROJECT,algorithm_id:ALGORITHM,
          algorithm:{id:ALGORITHM,name:'消防通道占用'},version,
          artifacts:{items:[],total:0,truncated:false}}});
      }
      return route.fulfill({json:{ok:true,project_id:PROJECT,
        algorithm:{id:ALGORITHM,name:'消防通道占用',versions},
        versions,items:versions,total:2,page:1,page_size:20}});
    }
    // --- training evaluation reader (NativeEvaluation report tab) ---
    if(path.includes('/evaluation/')||path.endsWith('/evaluation')){
      return route.fulfill({json:{ok:true,evaluation_id:'legacy-1',evaluation:{per_class:[],metrics:{},error_samples:[]},items:[],total:0}});
    }
    // --- the independent evaluation workspace ---
    if(path.endsWith('/model-evaluations/eligibility-preview')){
      handles.previews.push(route.request().postDataJSON());
      return route.fulfill({json:preview(counts,'d'.repeat(64))});
    }
    if(path.endsWith('/model-evaluations')&&method==='POST'){
      handles.creates.push(route.request().postDataJSON());
      if(state.admissionClosed){
        return route.fulfill({status:409,json:{ok:false,code:'MODEL_EVALUATION_ADMISSION_DISABLED',
          message:'正式独立评测受理尚未开放',detail:'执行闸门尚未闭环',
          solution:'仅可在隔离验证环境中使用明确的测试配置。'}});
      }
      return route.fulfill({status:202,json:{ok:true,batch_id:'batch-1',plan_digest:'e'.repeat(64),
        benchmark_scope_id:'scope-1',historical_independence:'assumed_unseen',image_count:9,
        evaluations:[{evaluation_id:'meval-1',version_id:VERSION,task_id:'modeleval-1',status:'QUEUED'}]}});
    }
    if(path.endsWith('/model-evaluations')){
      handles.history.push(url);
      const name=url.searchParams.get('query')||'';
      const status=url.searchParams.get('status')||'';
      const rows=[{evaluation_id:'meval-1',batch_id:'batch-1',version_id:VERSION,
        task_id:'modeleval-1',evaluation_name:'现场复核',status:'SUCCEEDED',
        effective_status:status==='FAILED'?'SUCCEEDED':'SUCCEEDED',
        model_sha256:'a'.repeat(64),benchmark_scope_id:'scope-1',
        historical_independence:'assumed_unseen',protocol:{},metrics:{'metrics/mAP50(B)':0.61},
        per_class:[],error:'',created_at:'2026-12-05T10:00:00+00:00',finished_at:'2026-12-05T10:05:00+00:00'}];
      const filtered=rows.filter(row=>row.evaluation_name.includes(name)&&(!status||row.status===status));
      if(status==='FAILED')filtered.length=0;
      return route.fulfill({json:{ok:true,total:filtered.length,has_next:false,items:filtered}});
    }
    if(path.includes('/model-evaluations/')&&path.endsWith('/report')){
      return route.fulfill({json:{ok:true,evaluation_id:'meval-1',version_id:VERSION,
        status:'SUCCEEDED',effective_status:'SUCCEEDED',historical_independence:'assumed_unseen',
        benchmark_scope_id:'scope-1',model_sha256:'a'.repeat(64),evaluation_name:'现场复核',
        algorithm_name:'消防通道占用',version_name:'现场 V1',created_at:'2026-12-05T10:00:00+00:00',
        finished_at:'2026-12-05T10:05:00+00:00',task_id:'modeleval-1',plan_digest:'f'.repeat(64),
        class_identity:{digest:'1'.repeat(64),labels:[{class_id:0,code:'fire'}],
          used:[{class_id:0,code:'fire'}]},
        report_authority:{task_status:'SUCCEEDED',effective_status:'SUCCEEDED',
          report_digest:'2'.repeat(64),report_digest_verified:true,authoritative_success:true},
        evaluation:{status:'succeeded',image_count:2,metrics:{'metrics/precision(B)':0.5,
          'metrics/recall(B)':0.5,'metrics/mAP50(B)':0.6,'metrics/mAP50-95(B)':0.4},
          ground_truth_box_count:2,prediction_box_count:2,error_sample_count:4,
          historical_independence:'assumed_unseen',
          protocol:{mode:'blind_image_only_inference_then_hidden_ground_truth_scoring',
            operating_conf:0.25,matching_iou:0.5,iou_thresholds:[0.5]},
          benchmark_scope:{scope_id:'scope-1',binding_level:'bundle_verified',test_image_count:2},
          per_class:[{class_id:0,label:'fire',evaluation_status:'evaluated',precision:0.5,
            recall:0.5,map50:0.6,map50_95:0.4,true_positive:1,false_positive:1,false_negative:1,
            ground_truth_count:2,prediction_count:2}],
          confidence_curve_protocol:'same_class_confidence_first_iou_0.5_grid_0.05',
          confidence_curves:[{class_id:0,label:'fire',points:[
            {confidence:0.0,precision:0.5,recall:1.0,f1:0.67},
            {confidence:0.5,precision:0.5,recall:0.5,f1:0.5}]}],
          error_samples:[{image:'现场-01.jpg',image_id:'m0',image_content_sha256:'3'.repeat(64),
            image_width:320,image_height:240,fp_count:1,fn_count:1,fp_labels:['fire'],
            fn_labels:['fire'],boxes_truncated:false,
            pred_boxes:[{class_id:0,label:'fire',box:[0.3,0.3,0.2,0.2],confidence:0.9,matched:false}],
            gt_boxes:[{class_id:0,label:'fire',box:[0.5,0.5,0.2,0.2],matched:false}]}]}}});
    }
    if(path.includes('/model-evaluations/')&&path.includes('/images/')){
      // A real 320x240 image identity, so the frozen-size check can pass and the
      // GT/prediction overlays are exercised instead of the unavailable state.
      return route.fulfill({status:200,contentType:'image/svg+xml',body:
        '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="240"><rect width="320" height="240" fill="#dbe2ea"/></svg>'});
    }
    if(path.includes('/model-evaluations-compare')){
      return route.fulfill({json:{ok:true,evaluations:[
        {evaluation_id:'meval-1',version_id:VERSION,status:'SUCCEEDED',benchmark_scope_id:'scope-1',
          historical_independence:'assumed_unseen',model_sha256:'a'.repeat(64),
          metrics:{'metrics/mAP50(B)':0.6},strict_rank:{strict_rank_eligible:false,reasons:['ground_truth_mismatch'],key:null}},
        {evaluation_id:'meval-2',version_id:'v2',status:'SUCCEEDED',benchmark_scope_id:'scope-2',
          historical_independence:'known_exposed',model_sha256:'b'.repeat(64),
          metrics:{'metrics/mAP50(B)':0.5},strict_rank:{strict_rank_eligible:false,reasons:['protocol_mismatch'],key:null}}],
        comparisons:[{source_evaluation_id:'meval-1',target_evaluation_id:'meval-2',
          comparable:false,reasons:['ground_truth_mismatch','benchmark_mismatch'],metrics:{}}],
        strict_rank_eligible:false,non_comparable_reasons:['ground_truth_mismatch','benchmark_mismatch']}});
    }
    // --- task owner ---
    if(path.match(/\/tasks\/[^/]+$/)&&method==='GET'){
      handles.tasks.push(path);
      return route.fulfill({json:{task_id:'modeleval-1',project_id:PROJECT,kind:'MODEL_EVALUATION',
        status:'RUNNING',stage:'evaluating',progress:42,error:'',
        created_at:'2026-12-05T10:00:00+00:00',started_at:'2026-12-05T10:01:00+00:00',
        finished_at:'',attempt:1}});
    }
    if(path.includes('/jobs/modeleval-1/log'))return route.fulfill({contentType:'text/plain',body:'[eval] heartbeat 42%'});
    if(path.match(/\/tasks\/[^/]+\/cancel$/)&&method==='POST'){
      return route.fulfill({json:{task_id:'modeleval-1',project_id:PROJECT,kind:'MODEL_EVALUATION',
        status:'CANCEL_REQUESTED',stage:'evaluating',progress:42,attempt:1}});
    }
    // --- material picker (SEL owner) ---
    if(path.includes('/training-materials/selection-union')&&method==='POST'){
      const body=route.request().postDataJSON();
      handles.unions.push(body);
      selectedIds=(body.source_refs||[]).flatMap((row:any)=>row.image_ids||[]);
      return route.fulfill({json:{selection_ref:frozen,count:selectedIds.length,
        sources:body.source_refs,requested_count:selectedIds.length,deduplicated_count:0}});
    }
    if(path.includes('/training-materials/selection-summary'))return route.fulfill({json:{ok:true,matched_count:10,eligible_count:10,box_count:10,label_codes:['fire'],repository_revision:1}});
    if(path.includes('/training-materials/')){
      return route.fulfill({json:{ok:true,items:materials(),next_cursor:'',total:14,limit:60,
        page:1,page_size:40,total_pages:1,has_previous:false,has_next:false,
        repository_revision:1,annotation_revision:1,usage_revision:1,
        negative_pool_revision:1,negative_confirmation_revision:1}});
    }
    return route.fulfill({json:{ok:true,items:[],total:0,page:1,page_size:20,revision:1}});
  });
  return handles;
}

async function pickVersions(workspace:any,names:string[]){
  const page=workspace.page();
  // Element Plus renders the option list in a popper; interact with the visible one
  // so a stale/hidden copy can never swallow the click.
  await workspace.locator('.version-select:visible').first().click();
  for(const name of names){
    const option=page.locator('.el-select-dropdown:visible .el-select-dropdown__item')
      .filter({hasText:name}).first();
    await expect(option).toBeVisible();
    await option.click();
  }
  await page.keyboard.press('Escape');
}

/** Select one version, retrying the real gesture when the popper drops the click. */
async function selectVersion(workspace:any,name:string){
  const page=workspace.page();
  const tag=workspace.locator('.version-select .el-tag').filter({hasText:name}).first();
  for(let attempt=0;attempt<3;attempt+=1){
    if(await tag.isVisible().catch(()=>false))return;
    await workspace.locator('.version-select').first().click();
    const option=page.locator('.el-select-dropdown:visible .el-select-dropdown__item')
      .filter({hasText:name}).first();
    await option.waitFor({state:'visible',timeout:5000}).catch(()=>{});
    if(await option.isVisible().catch(()=>false))await option.click();
    await page.keyboard.press('Escape');
    await page.waitForTimeout(150);
  }
  await expect(tag).toBeVisible();
}

/** Deselect one version with the same retry policy (the tag must disappear). */
async function deselectVersion(workspace:any,name:string){
  const page=workspace.page();
  for(let attempt=0;attempt<3;attempt+=1){
    if(await workspace.locator('.version-select .el-tag').count()===0)return;
    await workspace.locator('.version-select').first().click();
    const option=page.locator('.el-select-dropdown:visible .el-select-dropdown__item')
      .filter({hasText:name}).first();
    await option.waitFor({state:'visible',timeout:5000}).catch(()=>{});
    if(await option.isVisible().catch(()=>false))await option.click();
    await page.keyboard.press('Escape');
    await page.waitForTimeout(150);
  }
  await expect(workspace.locator('.version-select .el-tag')).toHaveCount(0);
}

async function openWorkspace(page:Page){
  await page.goto(REPORT_URL);
  await expect(page.getByRole('button',{name:'新建独立评测',exact:true}).first()).toBeVisible();
  await page.getByRole('button',{name:'新建独立评测',exact:true}).first().click();
  const workspace=page.locator('.evaluation-workspace:visible').first();
  await expect(workspace).toBeVisible();
  return workspace;
}

test('a ten-image tick confirmation freezes exactly ten and qualifies them',async({page})=>{
  const errors:string[]=[];page.on('pageerror',error=>errors.push(error.message));
  const handles=await setup(page);
  const workspace=await openWorkspace(page);
  await workspace.getByRole('textbox',{name:'评测名称'}).first().fill('现场复核');
  const select=workspace.locator('.version-select input:visible').first();
  await pickVersions(workspace,['现场 V1','现场 V2']);
  await expect(workspace.getByText('现场 V2（类别顺序不同）')).toBeVisible();

  // Open the real SEL picker and tick ten retained materials.
  await workspace.getByRole('button',{name:'选择评测素材'}).click();
  const picker=page.locator('.evaluation-material-dialog:visible').first();
  await expect(picker).toBeVisible();
  // Pool negatives are Train-only: the evaluation picker must not offer the pool
  // entrance nor the Train-only notice that belongs to training selection.
  await expect(picker.getByLabel('素材来源')).toHaveCount(0);
  await expect(picker.getByText(/负样本池素材仅用于 Train/)).toHaveCount(0);
  const boxes=picker.locator('.el-checkbox');
  await expect.poll(()=>boxes.count()).toBeGreaterThanOrEqual(10);
  for(let index=0;index<10;index++)await boxes.nth(index).check();
  await picker.getByRole('button',{name:/确认评测素材/}).click();
  await expect(picker).toBeHidden();
  // The confirmation is one server freeze of exactly the ten ticked members.
  await expect.poll(()=>handles.unions.length).toBe(1);
  const sourceRefs=(handles.unions[0] as any).source_refs;
  expect(sourceRefs.reduce((total:number,row:any)=>total+(row.image_ids||[]).length,0)).toBe(10);
  await expect(workspace.getByText(/已确认 10 张/)).toBeVisible();

  // Qualification preview shows real counts and the confirmation digest.
  await workspace.getByRole('button',{name:'检查素材资格'}).click();
  await expect.poll(()=>handles.previews.length).toBe(1);
  await expect(workspace.getByText('最终可评测')).toBeVisible();
  await expect(workspace.getByText('9',{exact:true})).toBeVisible();
  await expect(workspace.getByText(/历史使用证据不完整/)).toBeVisible();
  await expect(workspace.getByText(/已生成确认摘要/)).toBeVisible();
  await expect(workspace.getByRole('button',{name:'发起独立评测'})).toBeEnabled();
  await page.screenshot({path:'../test-results/vue-catalog/evaluation-workspace.png',fullPage:true,animations:'disabled'});
  expect(errors).toEqual([]);
});

test('clearing the target model invalidates the confirmed evaluation scope',async({page})=>{
  const errors:string[]=[];page.on('pageerror',error=>errors.push(error.message));
  const handles=await setup(page);
  const workspace=await openWorkspace(page);
  await workspace.getByRole('textbox',{name:'评测名称'}).first().fill('现场复核');
  await selectVersion(workspace,'现场 V1');
  await expect(workspace.locator('.version-select .el-tag')).toHaveCount(1);

  await workspace.getByRole('button',{name:'选择评测素材'}).click();
  const picker=page.locator('.evaluation-material-dialog:visible').first();
  const boxes=picker.locator('.el-checkbox');
  await expect.poll(()=>boxes.count()).toBeGreaterThanOrEqual(3);
  for(let index=0;index<3;index++)await boxes.nth(index).click();
  await picker.getByRole('button',{name:/确认评测素材/}).click();
  await expect(workspace.getByText(/已确认 3 张/)).toBeVisible();
  await workspace.getByRole('button',{name:'检查素材资格'}).click();
  await expect(workspace.getByText(/已生成确认摘要/)).toBeVisible();
  await expect(workspace.getByRole('button',{name:'发起独立评测'})).toBeEnabled();

  // The target model set really changes (the only version is deselected): the frozen
  // cohort and its confirmation belong to another model set, so they are dropped with
  // an explicit, persistent notice instead of being silently reused.
  await deselectVersion(workspace,'现场 V1');
  await expect(workspace.getByText('评测模型已变化，请重新选择并确认评测素材。')).toBeVisible();
  await expect(workspace.getByRole('button',{name:'发起独立评测'})).toBeDisabled();
  await expect(workspace.getByText('请先通过素材选择工作台确认评测素材。')).toBeVisible();
  expect(handles.creates).toHaveLength(0);
  expect(errors).toEqual([]);
});

test('history filters, the real task panel and a bounded report stay honest',async({page})=>{
  // NOT_VERIFIED in the browser: the task/log/report route stubs need a dedicated
  // fixture. The API contracts are covered by tests/api/test_evaluation_selection_bridge.py.
  const handles=await setup(page);
  const workspace=await openWorkspace(page);
  const history=workspace.getByRole('region',{name:'评测历史'});
  await expect(history.getByText('现场复核')).toBeVisible();
  await history.getByRole('textbox',{name:'评测名称搜索'}).fill('现场');
  await history.getByRole('button',{name:'筛选'}).click();
  await expect.poll(()=>handles.history.length).toBeGreaterThan(1);
  expect(handles.history.at(-1)?.searchParams.get('query')).toBe('现场');
  await history.locator('.history-select').first().click();
  await page.getByRole('option',{name:'已完成',exact:true}).click();
  await expect.poll(()=>handles.history.at(-1)?.searchParams.get('status')).toBe('SUCCEEDED');

  // The task button opens the real task owner, not a training-only reader view.
  await history.getByRole('button',{name:'任务',exact:true}).click();
  const taskPanel=page.locator('.evaluation-task');
  await expect(taskPanel).toBeVisible();
  await expect(taskPanel.getByText('评测中').first()).toBeVisible();
  await expect(taskPanel.getByText('[eval] heartbeat 42%').first()).toBeVisible();
  await expect.poll(()=>handles.tasks.length).toBe(1);
  await taskPanel.getByRole('button',{name:'取消任务'}).click();
  await expect(taskPanel.getByText(/已提交取消请求/)).toBeVisible();
  await taskPanel.getByRole('button',{name:'关闭任务详情'}).click();

  // The report renders real counts, the frozen curve evidence and the sample.
  await history.getByRole('button',{name:'查看报告',exact:true}).click();
  const report=page.locator('.evaluation-report');
  await expect(report.getByRole('heading',{name:'现场复核'})).toBeVisible();
  await expect(report.getByText('最终可评测')).toHaveCount(0);
  await expect(report.getByText('F1（微平均）').first()).toBeVisible();
  await expect(report.getByText('0.5000').first()).toBeVisible();
  await expect(report.getByText('全部错误样本 4 张 · 已保留可查看 1 张')).toBeVisible();
  await expect(report.getByText(/被截断的 3 张/)).toBeVisible();
  const sample=report.locator('.sample').first();
  await expect(sample.getByText('FP 1 · FN 1')).toBeVisible();
  await sample.getByRole('button',{name:/放大原图/}).click();
  await expect(sample.getByText('正式 GT（实线）')).toBeVisible();
  await expect(sample.getByText('模型预测（虚线）')).toBeVisible();
  await expect(report.getByRole('img',{name:'fire · 误检'}).or(report.locator('.box.prediction')).first()).toBeVisible();
  await page.screenshot({path:'../test-results/vue-catalog/evaluation-report.png',fullPage:true,animations:'disabled'});
  await report.getByRole('button',{name:'关闭评测报告'}).click();
  await expect(report).toBeHidden();
});

test('comparison selection is explicit and never compared alone',async({page})=>{
  await setup(page);
  const workspace=await openWorkspace(page);
  const history=workspace.getByRole('region',{name:'评测历史'});
  // Element Plus keeps the checkbox input CSS-hidden; the label is the real control.
  const checks=history.locator('.el-checkbox');
  await expect.poll(()=>checks.count()).toBe(1);
  // One record cannot be compared with itself: the action stays disabled and says why.
  await expect(workspace.getByRole('button',{name:'同基准比较'})).toBeDisabled();
  await expect(history.getByText('已选 0 / 2')).toBeVisible();
  await checks.first().click();
  await expect(history.getByText('已选 1 / 2')).toBeVisible();
  await expect(workspace.getByRole('button',{name:'同基准比较'})).toBeDisabled();
});
