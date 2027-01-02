import {uxSample} from './ux-sample-evidence';
import {expect,test} from '@playwright/test';
import {createHash} from 'node:crypto';
import {resolve} from 'node:path';

test('native report preserves task origin, pages history, and reads frozen evaluation',async({page},info)=>{
  // The full report and review journey can reach the default deadline before the final return assertions.
  test.setTimeout(45_000);
  const version='/api/v12/projects/p/algorithms/a/versions/v/evaluation';
  const digest='a'.repeat(64);
  const evaluationId='e'.repeat(64);
  type ReviewFixture={id:string;filename:string;background:string;shapes:string;gtBox:number[];predBox:number[];confidence:number;width:number;height:number;svg:string;sha256:string};
  const reviewFixtureSpecs=[
    {id:'i',filename:'frame.png',background:'#e6f0ff',confidence:.23,
      shapes:'<rect x="72" y="58" width="186" height="210" rx="18" fill="#2f6fed"/><circle cx="470" cy="155" r="72" fill="#e8892b"/>',
      gtBox:[64,50,266,276],predBox:[392,77,548,233]},
    {id:'i2',filename:'frame-b.png',background:'#fff3e4',confidence:.31,
      shapes:'<rect x="355" y="173" width="236" height="115" rx="30" fill="#238b68"/><polygon points="112,92 56,224 168,224" fill="#c84c4c"/>',
      gtBox:[347,165,599,296],predBox:[48,84,176,232]},
    {id:'i3',filename:'frame-c.png',background:'#f4ecff',confidence:.27,
      shapes:'<polygon points="440,56 580,164 440,272 300,164" fill="#6b4fb3"/><rect x="70" y="206" width="154" height="94" rx="16" fill="#f0a202"/>',
      gtBox:[292,48,588,280],predBox:[62,198,232,308]},
  ];
  const reviewById:Record<string,ReviewFixture>={},reviewByName:Record<string,ReviewFixture>={};
  for(const spec of reviewFixtureSpecs){
    const svg=`<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360" viewBox="0 0 640 360"><rect width="640" height="360" fill="${spec.background}"/>${spec.shapes}</svg>`;
    const fixture:ReviewFixture={...spec,width:640,height:360,svg,sha256:createHash('sha256').update(svg,'utf8').digest('hex')};
    reviewById[spec.id]=fixture;reviewByName[spec.filename]=fixture;
  }
  expect(new Set(Object.values(reviewById).map(row=>row.sha256)).size).toBe(3);
  const reviewPreviewUrl=(sample:ReviewFixture)=>`${version}/images/${sample.filename}?expected_evaluation_id=${evaluationId}&expected_image_id=${sample.id}&expected_sha256=${sample.sha256}`;
  const reviewRow=(sample:ReviewFixture)=>({image_id:sample.id,filename:sample.filename,image_content_sha256:sample.sha256,
    preview_url:reviewPreviewUrl(sample),image_width:sample.width,image_height:sample.height,
    gt_boxes:[{label:'烟雾',box:sample.gtBox,matched:false}],
    pred_boxes:[{label:'烟雾',box:sample.predBox,matched:false,confidence:sample.confidence}]});
  const image=reviewPreviewUrl(reviewById['i']);
  const iterationTask='hm0123456789abcd';
  const adoptPath=`/api/v12/projects/p/algorithms/a/versions/v/hard-sample-mining/${iterationTask}/adopt`;
  let adoptedRequest:Record<string,unknown>|null=null;
  let adopted=false;
  const paths:string[]=[];
  const sampleQueries:string[]=[];
  const reviewImageRequests:string[]=[];
  let failNextReviewPage=false, failReviewImageId='',failNextReviewRead=false;
  let existingReviewFeedback:{imageId:string;status:string;observation:string;note:string}|null=null;
  let reviewPosts=0;
  const reportBase={ok:true,project_id:'p',job_id:'t',algorithm_id:'a',version_id:'v',state:'AVAILABLE',
    val_metrics:{map50:0,map50_95:.4},test_metrics:{},best_metrics:{map50:.5},test_status:'not_generated',
    final_metrics:{map50:.45,precision:.61,recall:0},metric_source:'history',history_source:'telemetry',
    evaluation_summary:{status:'succeeded',image_count:2,ground_truth_box_count:3,prediction_box_count:1,error_sample_count:1},
    configuration:{workers:4},actual_parameters:{workers:0},historical_parameters:{batch:16},
    result:{status:'FAILED',best_epoch:1,completed_epochs:2,final_epoch:2,completion_reason:'recorded_failure'},
    model_binding:{basis:'recorded_history',identity:'recorded_save',current_attempt:1,archived_phase:'training',
      best:{file_name:'best.pt',size_bytes:123,checkpoint_epoch:1,phase:'training',checkpoint_fitness:.5},
      last:{file_name:'last.pt',identity:'post_save_rewrite',checkpoint_epoch:1,phase:'training',checkpoint_fitness:.5,rewritten_by_final_eval:true}}};
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',route=>{
    const url=new URL(route.request().url()),path=url.pathname;
    paths.push(path);
    const method=route.request().method();
    if(path===version+'/review'&&method==='POST'){
      reviewPosts++;
      return route.fulfill({status:409,json:{ok:false,detail:'本用例不允许写入复核'}});
    }
    if(method!=='GET'&&!(method==='POST'&&path===adoptPath))expect(method).toBe('GET');
    if(method==='POST'&&path===adoptPath){
      adoptedRequest=route.request().postDataJSON();
      adopted=true;
      return route.fulfill({json:{ok:true}});
    }
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'隔离审核员'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v12/projects/p/algorithms')return route.fulfill({json:{ok:true,project_id:'p',items:[{id:'a',name:'A'}],total:1,page:1,page_size:10}});
    if(path==='/api/v12/projects/p/algorithms/a')return route.fulfill({json:{ok:true,project_id:'p',algorithm_id:'a',
      algorithm:{id:'a',name:'A'},version:{id:'v',algorithm_id:'a',training_job_id:'t',has_evaluation:true,metrics:{map50:.27},
        training_lineage:{schema_version:1,task_id:'t',snapshot_id:'snap-1',dataset_revision_id:'a'.repeat(64),
          base:{version_id:'v0',version_name:'首版',model:'best.pt',selection_reason:'current_verified_version'},
          parameters:{requested:{epochs:10},actual:{epochs:8,imgsz:640,precision:'fp32'}},
          artifacts:[{file_name:'best.pt',sha256:'b'.repeat(64),size_bytes:123}]}},
      artifacts:{items:[{artifact_id:'art',artifact_kind:'MODEL',file_name:'best.pt',storage_status:'AVAILABLE'}],total:1,truncated:false},
      items:[{id:'previous',algorithm_id:'a',version_name:'历史版本'}],total:21,page:Number(url.searchParams.get('page')||1),page_size:20}});
    if(path==='/api/v62/projects/p/tasks')return route.fulfill({json:{ok:true,project_id:'p',items:[{task_id:'t',project_id:'p',report_job_id:'t',kind:'TRAINING',status:'FAILED'}],filter_options:{status:['FAILED']}}});
    if(path.endsWith('/training-tasks/t/recovery'))return route.fulfill({json:{ok:true,recovery:{
      task_id:'t',project_id:'p',task_status:'FAILED',available:true,checkpoint_available:true,recoverable:false}}});
    if(path.includes('/jobs/')&&path.endsWith('/report')){
      const offset=Number(url.searchParams.get('history_offset'));
      expect(url.searchParams.get('reader_view')).toBe('true');
      expect(url.searchParams.get('history_limit')).toBe('100');
      if(url.searchParams.has('version_id'))expect([url.searchParams.get('algorithm_id'),url.searchParams.get('version_id')]).toEqual(['a','v']);
      const history=offset?[{epoch:offset+1,map50:.5,box_loss:.2,val_box_loss:.3}]:[
        {epoch:1,map50:0,precision:.12,box_loss:.41,val_box_loss:.38},
        {epoch:2,precision:.29,box_loss:.2,val_box_loss:.3},
        {epoch:3,map50:.45,precision:.61,box_loss:.162,val_box_loss:.25},
        {epoch:4,map50:.5,precision:.67,box_loss:.15,val_box_loss:.22},
      ];
      return route.fulfill({json:{...reportBase,job_id:path.includes('/wrong/')?'another':'t',history_offset:offset,history_total:101,history_has_next:offset===0,history}});
    }
    const identity={ok:true,project_id:'p',algorithm_id:'a',version_id:'v',evaluation_id:evaluationId,state:'AVAILABLE'};
    if(path===version+'/report'){
      if(url.searchParams.get('section')==='iteration')return route.fulfill({json:{...identity,current_version_id:'v',
        model_sha256:'f'.repeat(64),decision:{decision_id:'d'.repeat(64),decision:'needs_data',weak_labels:['烟雾']},
        action:{action_id:'act-supplement',action:'supplement_data',status:'confirmed',automatic_execution:false,
        source:{decision_id:'d'.repeat(64),evaluation_id:evaluationId,algorithm_id:'a',version_id:'v',
            dataset_revision_id:'r'.repeat(64),snapshot_id:'snap-1'}},
        candidate_set:adopted?{candidate_set_id:'cs1',material_ids:['train-a']}:null}});
      return route.fulfill({json:{...identity,evaluation:{evaluation_id:evaluationId,status:'succeeded',metrics:{map50:.62},benchmark_scope:{scope_id:'scope-frozen'},per_class:[{class_id:0,label:'烟雾',false_negative:1}]}}});
    }
    if(path===`/api/v60/projects/p/annotation-tasks/${iterationTask}`&&method==='GET')
      return route.fulfill({json:{project_id:'p',task:{id:iterationTask,project_id:'p',name:'隔离困难样本任务',status:'SUCCEEDED'}}});
    if(path===`/api/v64/projects/p/algorithms/a/versions/v/hard-sample-mining/eligible`&&method==='GET'){
      const cursor=url.searchParams.get('cursor')||'';
      if(cursor==='mine-next')return route.fulfill({json:{returned:1,has_more:false,next_cursor:null,scanned:3,
        items:['mine-c'],display_items:[{image_id:'mine-c',filename:'待挖掘素材-c.jpg',content_sha256:'7'.repeat(64)}]}});
      return route.fulfill({json:{returned:2,has_more:true,next_cursor:'mine-next',scanned:2,
        items:['mine-a','mine-b'],display_items:[
          {image_id:'mine-a',filename:'待挖掘素材-a.jpg',content_sha256:'9'.repeat(64)},
          {image_id:'mine-b',filename:'待挖掘素材-b.jpg',content_sha256:'8'.repeat(64)}]}});
    }
    if(path===`/api/v12/projects/p/algorithms/a/versions/v/hard-sample-mining/${iterationTask}/reviewed`&&method==='GET'){
      if(Number(url.searchParams.get('offset')||0)===24)return route.fulfill({json:{ok:true,has_more:false,items:[
        {image_id:'train-d',eligible:true,candidate_digest:'d'.repeat(64),
          evidence:{original_filename:'已审核候选-d.jpg',width:96,height:80,input_sha256:'d'.repeat(64)}}]}});
      return route.fulfill({json:{ok:true,has_more:true,items:[
        {image_id:'train-a',eligible:true,candidate_digest:'b'.repeat(64),
          evidence:{original_filename:'已审核候选-a.jpg',width:96,height:80,input_sha256:'a'.repeat(64)}},
        {image_id:'train-b',eligible:false,reason:'尚未人工审核'},
        {image_id:'train-c',eligible:true,candidate_digest:'c'.repeat(64)}]}});
    }
    if(path.startsWith('/api/v61/projects/p/materials/')&&(path.endsWith('/content/thumbnail')||path.endsWith('/content')))
      return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 80"><rect width="120" height="80" fill="#dbe7f3"/><rect x="18" y="14" width="38" height="50" rx="8" fill="#486b8a"/><circle cx="82" cy="38" r="18" fill="#8aa9c4"/></svg>'});
    if(path===version+'/compare/previous')return route.fulfill({json:{...identity,comparison:{current_version_id:'v',source_version_id:'previous',
      comparable:false,reason_codes:['benchmark_scope_mismatch'],metrics:{map50:{delta:0.99}}}}});
    if(path===version+'/samples'){
      expect(url.searchParams.get('limit')).toBe('20');
      const issue=url.searchParams.get('issue')||'fp',offset=Number(url.searchParams.get('offset')||0);
      sampleQueries.push(url.search);
      if(issue==='low_confidence'&&offset===20&&failNextReviewPage){
        failNextReviewPage=false;
        return route.fulfill({status:503,json:{detail:'合成跨页读取失败'}});
      }
      const rows=[reviewRow(reviewById['i'])];
      if(issue==='low_confidence'){
        if(offset===0){
          rows.push(reviewRow(reviewById['i2']));
          return route.fulfill({json:{...identity,filter_evidence_complete:false,diagnostic_low_confidence_threshold:.5,items:rows,total:3,has_next:true}});
        }
        if(offset===20){
          return route.fulfill({json:{...identity,filter_evidence_complete:false,diagnostic_low_confidence_threshold:.5,total:3,has_next:false,items:[
            reviewRow(reviewById['i3']),
          ]}});
        }
        return route.fulfill({json:{...identity,filter_evidence_complete:false,diagnostic_low_confidence_threshold:.5,total:3,has_next:false,items:[]}});
      }
      rows.push({image_id:'bad',filename:'unsafe.png',image_content_sha256:digest,preview_url:'/api/materials/unsafe.png'});
      rows.push(reviewRow(reviewById['i2']));
      return route.fulfill({json:{...identity,filter_evidence_complete:true,diagnostic_low_confidence_threshold:.5,items:rows}});
    }
    if(path===version+'/review'&&method==='GET'){
      if(failNextReviewRead){
        failNextReviewRead=false;
        return route.fulfill({status:503,json:{detail:'合成复核回执读取失败'}});
      }
      const existing=existingReviewFeedback&&existingReviewFeedback.imageId===url.searchParams.get('image_id')?existingReviewFeedback:null;
      return route.fulfill({json:{ok:true,feedback:existing?{
        id:'review-'+existing.imageId,project_id:'p',algorithm_id:'a',version_id:'v',input_sha256:reviewById[existing.imageId].sha256,status:existing.status,note:existing.note,
        source:{source_channel:'evaluation',external_source:evaluationId,external_sample_id:existing.imageId},
        result:{review_observation:existing.observation,frozen_test_protected:true,formal_gt_changed:false},
      }:null}});
    }
    if(path.startsWith(version+'/images/')){
      const name=decodeURIComponent(path.slice((version+'/images/').length)),known=reviewByName[name];
      if(!known)return route.fulfill({status:404,json:{detail:'unknown review image'}});
      expect(url.searchParams.get('expected_evaluation_id')).toBe(evaluationId);
      expect(url.searchParams.get('expected_image_id')).toBe(known.id);
      expect(url.searchParams.get('expected_sha256')).toBe(known.sha256);
      reviewImageRequests.push(name+url.search);
      if(failReviewImageId===known.id){
        failReviewImageId='';
        return route.fulfill({status:503,headers:{'Cache-Control':'no-store'},body:''});
      }
      return route.fulfill({contentType:'image/svg+xml',headers:{'Cache-Control':'no-store'},body:known.svg});
    }
    return route.fulfill({status:404,json:{detail:'unexpected fixture route'}});
  });

  const browserSession=await page.context().newCDPSession(page);
  await browserSession.send('Network.enable');
  await browserSession.send('Network.setCacheDisabled',{cacheDisabled:true});
  await page.goto('/app/#/projects/p/training/tasks?query=needle&status=FAILED');
  await page.getByRole('button',{name:'更多任务操作：t',exact:true}).click();
  await page.getByRole('menuitem',{name:'训练报告',exact:true}).click();
  await expect(page.getByRole('heading',{name:'报告已记录'})).toBeVisible();
  await page.setViewportSize({width:1440,height:900});
  const reportDialog=page.getByRole('dialog',{name:'训练报告与评测',exact:true});
  const reportTabs=reportDialog.locator('.report-tabs');
  await expect(reportTabs).toBeVisible();
  await expect(reportDialog.getByRole('button',{name:'关闭报告',exact:true})).toHaveCount(0);
  await expect(reportTabs).toBeInViewport();
  const headerBox=await reportDialog.locator('.el-dialog__header').boundingBox();
  const tabsBox=await reportTabs.boundingBox();
  expect(headerBox&&tabsBox&&tabsBox.y>=headerBox.y+headerBox.height-1).toBe(true);
  await page.screenshot({path:info.outputPath('vue-report-overview-1440x900.png'),animations:'disabled'});
  await page.getByText('冻结样本分布与完整技术证据',{exact:true}).click();
  const bindingPanel=page.getByRole('region',{name:'归档模型绑定证据'});
  await expect(bindingPanel).toContainText('最近权重保存轮次');
  await expect(bindingPanel).toContainText('保存后最终校验副本（权重未变）');
  await expect(bindingPanel).toContainText('最近权重是 final_eval 对 last.pt 做优化器剥离后的副本');
  const artifacts=page.getByRole('region',{name:'模型产物和 Checkpoint'});
  await expect(artifacts.getByText('best.pt')).toBeVisible();
  await expect(artifacts.getByText('尚未核验')).toBeVisible();
  await artifacts.getByRole('button',{name:'核验 Checkpoint'}).click();
  await expect(artifacts.getByText('服务端已记录可用 Checkpoint')).toBeVisible();
  await page.setViewportSize({width:1440,height:900});
  await page.screenshot({path:info.outputPath('vue-report-receipt-1440x900.png'),animations:'disabled'});
  await expect(page.getByRole('region',{name:'版本保存指标'})).toContainText('0.27');
  await page.getByRole('button',{name:'训练溯源',exact:true}).click();
  await expect(page.getByRole('heading',{name:'身份与来源'})).toBeVisible();
  await expect(page.getByRole('link',{name:'查看模型初始化回执'})).toHaveAttribute('href',/#\/projects\/p\/training\/tasks\?task=t&detail=data$/);
  // Schema v1 lineage is nested: the trace pane must read base.version_id and the
  // archived weight facts instead of rendering a generic object placeholder.
  await expect(page.getByText('v0',{exact:true})).toBeVisible();
  await expect(page.getByText('current_verified_version',{exact:true})).toBeVisible();
  await expect(page.getByText('b'.repeat(64),{exact:true})).toBeVisible();
  await expect(page.locator('.native-report')).not.toContainText('[object Object]');
  await page.setViewportSize({width:1280,height:720});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  // Report content may wrap, but no panel or non-truncated fact may push its own
  // text box horizontally; only explicitly ellipsized SHA/ID values may clip.
  const reportOverflow=await page.evaluate(()=>{
    const root=document.querySelector('.native-report');
    if(!root)return ['missing report'];
    return [...root.querySelectorAll('.report-panel, .readonly-facts dt, .readonly-facts dd:not(.ellipsis)')]
      .filter(element=>element.scrollWidth>element.clientWidth+1)
      .map(element=>`${element.tagName}:${(element.textContent||'').slice(0,50)}`);
  });
  expect(reportOverflow).toEqual([]);
  await page.screenshot({path:info.outputPath('vue-report-trace-1280x720.png'),animations:'disabled'});
  expect(paths.filter(path=>path==='/api/v12/projects/p/algorithms/a')).toHaveLength(1);
  await page.getByRole('button',{name:'训练概况',exact:true}).click();
  const coreMetrics=page.getByRole('region',{name:'核心训练指标'});
  await expect(coreMetrics.locator('.report-result-state')).toHaveText('失败');
  await expect(coreMetrics).not.toContainText('记录为失败 · 失败');
  await expect(coreMetrics.getByRole('region',{name:'失败摘要与下一步'})).toContainText('未记录失败原因');
  await page.getByText('冻结样本分布与完整技术证据',{exact:true}).click();
  await expect(page.getByText('（Epoch 1）')).toBeVisible();
  await expect(page.getByRole('heading',{name:'独立 Test 指标'}).locator('..')).toContainText('未提供');
  // best (Epoch 1) and final (Epoch 2) are separate recorded rows, and the page says so.
  const finalPanel=page.getByRole('heading',{name:/最终 Epoch 记录/}).locator('..');
  await expect(finalPanel).toContainText('Epoch 2');
  await expect(finalPanel).toContainText('最佳 Epoch 与最终 Epoch 不同');
  await expect(page.getByRole('heading',{name:'历史最佳指标'}).locator('..')).toContainText('Epoch 1');
  // The samples pane shows the recorded evaluation counts, including a real zero.
  await page.getByRole('button',{name:'样本诊断',exact:true}).click();
  const samplesPanel=page.getByRole('region',{name:'样本诊断'});
  await expect(samplesPanel).toContainText('评测图片数');
  await expect(samplesPanel).toContainText('已记录误差样本');
  await page.screenshot({path:info.outputPath('vue-report-samples-1280x720.png'),animations:'disabled'});
  await samplesPanel.getByRole('button',{name:'查看 FP 误检样本',exact:true}).click();
  await expect(page.locator('.evaluation-filters .el-select').first()).toContainText('FP 误检');
  const entryReview=page.getByRole('button',{name:'复核样本',exact:true}).first();
  await expect(entryReview).toBeVisible();
  await expect(page).toHaveURL(/report_tab=evaluation.*view=samples.*issue=fp/);
  await entryReview.scrollIntoViewIfNeeded();
  const fpScroll=await page.locator('.report-scroll').evaluate(node=>node.scrollTop);
  expect(fpScroll).toBeGreaterThan(0);
  await entryReview.click();
  const entryDialog=page.getByRole('dialog',{name:'独立 Test 样本复核',exact:true});
  await expect(entryDialog).toBeVisible();
  await expect(entryDialog.locator('.evaluation-review-preview img')).toBeVisible();
  await expect(entryDialog.locator('.evaluation-review-sample-head strong')).toHaveText('frame.png');
  await expect(entryDialog.locator('.evaluation-review-preview .image-frame.expanded')).toBeVisible();
  await expect(entryDialog.getByRole('button',{name:'下一张',exact:true})).toBeEnabled();
  await entryDialog.getByRole('button',{name:'下一张',exact:true}).click();
  await expect(entryDialog.locator('.evaluation-review-sample-head strong')).toHaveText('frame-b.png');
  await expect(entryDialog.locator('.evaluation-review-preview .image-frame.expanded')).toBeVisible();
  await expect(entryDialog.getByRole('img',{name:'frame-b.png',exact:true})).toBeVisible();
  // 换样按样本身份 key 重建复核对话框，新实例先核对原复核回执；等该实例就绪（表单可编辑）并持有焦点后再发 Escape。
  await expect(entryDialog.getByRole('textbox',{name:'复核说明',exact:true})).toBeEditable();
  await expect.poll(()=>page.evaluate(()=>{
    const dialog=document.querySelector('.evaluation-review-dialog');
    const active=document.activeElement;
    return !!dialog&&!!active&&(active===dialog||dialog.contains(active));
  })).toBe(true);
  await page.keyboard.press('Escape');
  await expect(entryDialog).toBeHidden();
  await expect(page.locator('[data-review-sample="i2"]')).toBeFocused();
  await expect(page.getByRole('button',{name:'复核样本',exact:true})).toHaveCount(2);
  await expect(page.locator('.evaluation-filters .el-select').first()).toContainText('FP 误检');
  await expect(page).toHaveURL(/report_tab=evaluation.*view=samples.*issue=fp/);
  await expect(page.locator('.report-scroll')).toHaveJSProperty('scrollTop',fpScroll);
  await page.getByRole('button',{name:'训练概况',exact:true}).click();
  await page.getByText('冻结样本分布与完整技术证据',{exact:true}).click();
  for(const [label,value] of [['请求配置','4'],['实际执行参数','0'],['历史参数（来源未标注）','16']]){
    await expect(page.getByRole('heading',{name:label,exact:true}).locator('xpath=following-sibling::dl[1]').locator('dd')).toHaveText(value);
  }
  await page.getByRole('button',{name:'训练过程',exact:true}).click();
  const chart=page.getByRole('img',{name:'Val 指标（原记录数值）'});
  await expect(chart.locator('canvas')).toBeVisible();
  const epochTwo=page.getByRole('row').filter({has:page.getByRole('cell',{name:'2',exact:true})});
  await expect(epochTwo).toContainText('未提供');
  await page.screenshot({path:info.outputPath('vue-report-history-1280x720.png'),animations:'disabled'});
  if(process.env.MC_UI3D_EVIDENCE){
    for(const [width,height] of [[1280,720],[1440,900],[1920,1080]]){
      await page.setViewportSize({width,height});
      await chart.scrollIntoViewIfNeeded();
      const box=await chart.boundingBox();
      if(!box)throw new Error('Val 曲线未显示');
      await page.mouse.move(box.x+box.width*.64,box.y+130);
      await expect(chart.getByText('mAP50',{exact:true})).toBeVisible();
      await page.screenshot({path:`${process.env.MC_UI3D_EVIDENCE}/training-chart-tooltip-${width}x${height}.png`,animations:'disabled'});
    }
  }
  await page.getByRole('button',{name:'下一页 Epoch'}).click();
  await expect(page.getByText('偏移 100 / 101')).toBeVisible();
  await page.getByRole('button',{name:'独立评测',exact:true}).click();
  await expect(page.locator('.native-report-charts canvas')).toHaveCount(0);
  await expect(page.getByText('评测完成',{exact:true})).toBeVisible();
  await page.screenshot({path:info.outputPath('vue-report-evaluation-1280x720.png'),animations:'disabled'});
  await page.getByText('冻结范围与评测协议',{exact:true}).click();
  await expect(page.getByText('scope-frozen',{exact:true})).toBeVisible();
  await uxSample(page,'evaluation-frozen-scope');
  await page.getByText('冻结范围与评测协议',{exact:true}).click();
  await page.getByRole('button',{name:'TP / FP / FN 样本'}).click();
  await expect(page.getByRole('img',{name:'frame.png'})).toHaveAttribute('src',image);
  await expect(page.getByText('冻结图片未提供或读取失败',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'查看框级诊断'}).first().click();
  const diagnosis=page.getByRole('list',{name:'框级诊断'});
  await expect(diagnosis).toContainText('GT · 烟雾 · 漏检');
  await expect(diagnosis).toContainText('预测 · 烟雾 · 误检 · 23.0%');
  await page.getByRole('checkbox',{name:'正式 GT（实线）'}).uncheck();
  await expect(diagnosis).not.toContainText('GT · 烟雾 · 漏检');
  const diagnostics=page.waitForRequest(request=>request.url().includes('/samples?')&&new URL(request.url()).searchParams.get('issue')==='low_confidence');
  await page.getByRole('combobox',{name:'样本类型',exact:true}).press('ArrowDown');
  await page.getByRole('option',{name:'低置信度',exact:true}).click();
  await diagnostics;
  await expect(page.getByText('置信度阈值 0.5')).toBeVisible();
  const evaluationOverview=page.locator('.evaluation-overview');
  await evaluationOverview.evaluate(node=>node.setAttribute('data-v4-eval-cache-probe','kept'));
  const reportScroll=page.locator('.report-scroll');
  const evaluatedScroll=await reportScroll.evaluate(node=>{node.scrollTop=Math.min(120,Math.max(0,node.scrollHeight-node.clientHeight));return node.scrollTop});
  expect(evaluatedScroll).toBeGreaterThan(0);
  let evaluationRequests=0;
  const countEvaluationRequest=(request:any)=>{
    const url=new URL(request.url());
    if(request.method()==='GET'&&url.pathname.startsWith(version+'/')&&!url.pathname.endsWith('/review'))evaluationRequests++;
  };
  page.on('request',countEvaluationRequest);
  for(let index=0;index<3;index++){
    await page.getByRole('button',{name:'训练概况',exact:true}).click();
    await expect(evaluationOverview).toBeHidden();
    await page.getByRole('button',{name:'独立评测',exact:true}).click();
    await expect(evaluationOverview).toBeVisible();
    await expect(page.getByText('置信度阈值 0.5')).toBeVisible();
    await expect.poll(()=>reportScroll.evaluate(node=>node.scrollTop)).toBe(evaluatedScroll);
  }
  page.off('request',countEvaluationRequest);
  expect(evaluationRequests).toBe(0);
  await expect(evaluationOverview).toHaveAttribute('data-v4-eval-cache-probe','kept');
  expect(paths).not.toContain('/api/materials/unsafe.png');
  const reviewButtons=page.getByRole('button',{name:'复核样本',exact:true});
  await expect(reviewButtons).toHaveCount(2);
  await expect(page.getByRole('img',{name:'frame.png',exact:true})).toBeVisible();
  await expect(page.getByRole('img',{name:'frame-b.png',exact:true})).toBeVisible();
  await reviewButtons.first().click();
  const reviewDialog=page.getByRole('dialog',{name:'独立 Test 样本复核',exact:true});
  await expect(reviewDialog).toBeVisible();
  const reviewImage=async(name:string,id:string)=>{
    const fixture=reviewById[id];
    expect(fixture.filename).toBe(name);
    await expect(reviewDialog).toContainText(name);
    await expect(reviewDialog.locator('.evaluation-review-sample-head strong')).toHaveText(name);
    const imageNode=reviewDialog.getByRole('img',{name,exact:true});
    await expect(imageNode).toBeVisible();
    await expect.poll(()=>imageNode.evaluate(node=>{
      const image=node as HTMLImageElement;return image.complete?`${image.naturalWidth}x${image.naturalHeight}`:'';
    })).toBe(`${fixture.width}x${fixture.height}`);
    const imageBounds=await imageNode.boundingBox(),previewBounds=await reviewDialog.locator('.evaluation-review-preview').boundingBox();
    const viewport=page.viewportSize();
    expect(imageBounds&&imageBounds.width>=240&&imageBounds.height>=135).toBe(true);
    expect(imageBounds&&imageBounds.width/imageBounds.height).toBeCloseTo(fixture.width/fixture.height,2);
    expect(previewBounds&&imageBounds&&imageBounds.x>=previewBounds.x-1&&imageBounds.y>=previewBounds.y-1
      &&imageBounds.x+imageBounds.width<=previewBounds.x+previewBounds.width+1
      &&imageBounds.y+imageBounds.height<=previewBounds.y+previewBounds.height+1).toBe(true);
    expect(viewport&&imageBounds&&imageBounds.y>=0&&imageBounds.y+imageBounds.height<=viewport.height+1).toBe(true);
    const requested=reviewImageRequests.find(value=>value.startsWith(name+'?'));
    expect(requested,`${name} 应重新加载已校验预览`).toBeTruthy();
    const requestedURL=new URL(requested as string,'http://fixture.invalid');
    expect(requestedURL.searchParams.get('expected_evaluation_id')).toBe(evaluationId);
    expect(requestedURL.searchParams.get('expected_image_id')).toBe(id);
    expect(requestedURL.searchParams.get('expected_sha256')).toBe(fixture.sha256);
    const shownSource=await imageNode.getAttribute('src');
    const shownURL=new URL(shownSource as string,'http://fixture.invalid');
    expect(shownURL.pathname.endsWith('/evaluation/images/'+name)).toBe(true);
    expect(shownURL.searchParams.get('expected_evaluation_id')).toBe(evaluationId);
    expect(shownURL.searchParams.get('expected_image_id')).toBe(id);
    expect(shownURL.searchParams.get('expected_sha256')).toBe(fixture.sha256);
    const boxes=reviewDialog.locator('.evaluation-review-preview .box:visible');
    await expect(boxes).toHaveCount(2);
    const geometry=await boxes.evaluateAll(nodes=>nodes.map(node=>{
      const style=(node as HTMLElement).style;
      return {left:parseFloat(style.left),top:parseFloat(style.top),width:parseFloat(style.width),height:parseFloat(style.height)};
    }));
    const expectedBox=(box:number[])=>({left:box[0]/fixture.width*100,top:box[1]/fixture.height*100,
      width:(box[2]-box[0])/fixture.width*100,height:(box[3]-box[1])/fixture.height*100});
    const gtBox=expectedBox(fixture.gtBox),predBox=expectedBox(fixture.predBox);
    for(const key of ['left','top','width','height'] as const){
      expect(geometry[0][key]).toBeCloseTo(gtBox[key],3);
      expect(geometry[1][key]).toBeCloseTo(predBox[key],3);
    }
    const gtToggle=reviewDialog.getByRole('checkbox',{name:'正式 GT（实线）',exact:true});
    const predToggle=reviewDialog.getByRole('checkbox',{name:'模型预测（虚线）',exact:true});
    await expect(gtToggle).toBeEnabled();
    await expect(predToggle).toBeEnabled();
    if(id==='i'){
      await gtToggle.uncheck();await expect(boxes).toHaveCount(1);
      await predToggle.uncheck();await expect(boxes).toHaveCount(0);
      await gtToggle.check();await expect(boxes).toHaveCount(1);
      await predToggle.check();await expect(boxes).toHaveCount(2);
      await reviewDialog.getByText('复核意见单独保存。冻结 Test、正式标注和训练数据保持原样。',{exact:true}).click();
    }
    await expect(reviewDialog.getByRole('list',{name:'框级诊断',exact:true})).toBeVisible();
  };
  await expect(reviewDialog.locator('.evaluation-review-sample-head strong')).toHaveText('frame.png');
  await reviewImage('frame.png','i');
  await expect(reviewDialog.getByRole('button',{name:'上一张',exact:true})).toBeDisabled();
  await expect(reviewDialog.getByRole('button',{name:'下一张',exact:true})).toBeEnabled();
  await expect(reviewDialog.getByRole('textbox',{name:'复核说明',exact:true})).toBeEditable();
  await expect(reviewDialog.getByText('GT · 烟雾 · 漏检',{exact:true})).toBeVisible();
  await page.screenshot({path:info.outputPath('experience-r2-readable-review-initial-1280x720.png'),animations:'disabled'});
  await page.setViewportSize({width:700,height:720});
  expect(await reviewDialog.evaluate(element=>{
    const preview=element.querySelector('.evaluation-review-preview')?.getBoundingClientRect();
    const form=element.querySelector('.evaluation-review-form')?.getBoundingClientRect();
    return !!preview&&!!form&&preview.bottom<=form.top+1;
  })).toBe(true);
  await expect(reviewDialog.getByRole('button',{name:'下一张',exact:true})).toBeInViewport();
  await page.setViewportSize({width:1280,height:720});
  await expect(reviewDialog.getByRole('button',{name:'下一张',exact:true})).toBeInViewport();
  await page.keyboard.press('ArrowRight');
  await reviewImage('frame-b.png','i2');
  await expect(reviewDialog.getByRole('button',{name:'上一张',exact:true})).toBeEnabled();
  await expect(reviewDialog.getByRole('button',{name:'下一张',exact:true})).toBeEnabled();
  await expect(reviewDialog.getByRole('textbox',{name:'复核说明',exact:true})).toBeEditable();
  await page.screenshot({path:info.outputPath('experience-r2-readable-review-next-1280x720.png'),animations:'disabled'});
  const failedPageRead=page.waitForResponse(response=>{
    const url=new URL(response.url());return response.status()===503&&url.pathname===version+'/samples'&&url.searchParams.get('offset')==='20';
  });
  failNextReviewPage=true;
  await page.keyboard.press('ArrowRight');
  await failedPageRead;
  await expect(reviewDialog).toContainText('frame-b.png');
  await expect(reviewDialog.getByRole('alert').filter({hasText:'已保留当前样本'})).toBeVisible();
  await expect(reviewDialog.getByRole('img',{name:'frame-b.png',exact:true})).toBeVisible();
  await page.screenshot({path:info.outputPath('experience-r2-final-review-read-failure-1280x720.png'),animations:'disabled'});
  await page.keyboard.press('ArrowRight');
  await reviewImage('frame-c.png','i3');
  await expect(reviewDialog.getByRole('button',{name:'下一张',exact:true})).toBeDisabled();
  await expect(reviewDialog.getByRole('button',{name:'上一张',exact:true})).toBeEnabled();
  await expect(reviewDialog.getByRole('textbox',{name:'复核说明',exact:true})).toBeEditable();
  expect(sampleQueries.some(query=>query.includes('issue=low_confidence')&&query.includes('sort=severity')&&query.includes('offset=20'))).toBe(true);
  await page.screenshot({path:info.outputPath('experience-r2-readable-review-cross-page-1280x720.png'),animations:'disabled'});
  await browserSession.send('Network.clearBrowserCache');
  failReviewImageId='i2';
  await page.keyboard.press('ArrowLeft');
  await expect(reviewDialog).toContainText('frame-b.png');
  await expect(reviewDialog.getByText('冻结图片未提供或读取失败',{exact:true})).toBeVisible();
  await expect(reviewDialog.getByRole('textbox',{name:'复核说明',exact:true})).toBeEditable();
  await page.screenshot({path:info.outputPath('experience-r2-final-review-image-failure-1280x720.png'),animations:'disabled'});
  await page.keyboard.press('ArrowLeft');
  await reviewImage('frame.png','i');
  await expect(reviewDialog.getByRole('button',{name:'上一张',exact:true})).toBeDisabled();
  const note=reviewDialog.getByRole('textbox',{name:'复核说明',exact:true});
  await reviewDialog.getByRole('combobox',{name:'复核结论',exact:true}).press('ArrowDown');
  await page.getByRole('option',{name:'模型错误',exact:true}).click();
  await expect(reviewDialog.locator('.evaluation-review-form .el-select')).toContainText('模型错误');
  await note.fill('尚未提交的复核说明');
  failNextReviewRead=true;
  const failedRecheck=page.waitForResponse(response=>{
    const url=new URL(response.url());return response.request().method()==='GET'&&url.pathname===version+'/review'&&url.searchParams.get('image_id')==='i'&&response.status()===503;
  });
  await reviewDialog.getByRole('button',{name:'核对原回执',exact:true}).click();
  await failedRecheck;
  await expect(reviewDialog.getByRole('alert')).not.toHaveCount(0);
  await expect(reviewDialog.locator('.evaluation-review-form .el-select')).toContainText('模型错误');
  await expect(note).toHaveValue('尚未提交的复核说明');
  await reviewDialog.getByText('复核意见单独保存。冻结 Test、正式标注和训练数据保持原样。',{exact:true}).click();
  let failedReadAsked=false;
  page.once('dialog',async dialog=>{failedReadAsked=true;await dialog.dismiss()});
  await page.keyboard.press('ArrowRight');
  await expect(reviewDialog).toContainText('frame.png');
  expect(failedReadAsked).toBe(true);
  const emptyRecheck=page.waitForResponse(response=>{
    const url=new URL(response.url());return response.request().method()==='GET'&&url.pathname===version+'/review'&&url.searchParams.get('image_id')==='i';
  });
  await reviewDialog.getByRole('button',{name:'核对原回执',exact:true}).click();
  await emptyRecheck;
  await expect(reviewDialog.locator('.evaluation-review-form .el-select')).toContainText('模型错误');
  await expect(note).toHaveValue('尚未提交的复核说明');
  await reviewDialog.getByText('复核意见单独保存。冻结 Test、正式标注和训练数据保持原样。',{exact:true}).click();
  let asked=false;
  page.once('dialog',async dialog=>{asked=true;await dialog.dismiss()});
  await page.keyboard.press('ArrowRight');
  await expect(reviewDialog).toContainText('frame.png');
  expect(asked).toBe(true);
  await expect(reviewDialog.locator('.evaluation-review-form .el-select')).toContainText('模型错误');
  await expect(reviewDialog.getByRole('textbox',{name:'复核说明',exact:true})).toHaveValue('尚未提交的复核说明');
  await page.screenshot({path:info.outputPath('experience-r2-final-review-draft-retained-1280x720.png'),animations:'disabled'});
  page.once('dialog',dialog=>dialog.accept());
  await page.keyboard.press('ArrowRight');
  await reviewImage('frame-b.png','i2');
  await expect(reviewDialog.getByRole('textbox',{name:'复核说明',exact:true})).toBeEditable();
  const localNote=reviewDialog.getByRole('textbox',{name:'复核说明',exact:true});
  await reviewDialog.getByRole('combobox',{name:'复核结论',exact:true}).press('ArrowDown');
  await page.getByRole('option',{name:'模型结果正确',exact:true}).click();
  await localNote.fill('保留的未保存输入');
  existingReviewFeedback={imageId:'i2',status:'recorded',observation:'gt_error',note:'服务端既存说明'};
  const persistedRecheck=page.waitForResponse(response=>{
    const url=new URL(response.url());return response.request().method()==='GET'&&url.pathname===version+'/review'&&url.searchParams.get('image_id')==='i2';
  });
  await reviewDialog.getByRole('button',{name:'核对原回执',exact:true}).click();
  await persistedRecheck;
  await expect(reviewDialog).toContainText('回执 review-i2 · 意见已记录，待复核');
  await expect(reviewDialog.locator('.evaluation-review-form .el-select')).toContainText('模型结果正确');
  await expect(localNote).toHaveValue('保留的未保存输入');
  await page.screenshot({path:info.outputPath('experience-r2-final-review-persisted-recheck-1280x720.png'),animations:'disabled'});
  existingReviewFeedback={imageId:'i3',status:'confirmed',observation:'hard_sample',note:'已确认说明'};
  await reviewDialog.getByText('复核意见单独保存。冻结 Test、正式标注和训练数据保持原样。',{exact:true}).click();
  let persistedAsked=false;
  page.once('dialog',async dialog=>{persistedAsked=true;await dialog.accept()});
  await page.keyboard.press('ArrowRight');
  await reviewImage('frame-c.png','i3');
  expect(persistedAsked).toBe(true);
  await expect(reviewDialog).toContainText('回执 review-i3 · 困难样本');
  await expect(reviewDialog).toContainText('已确认说明');
  await expect(reviewDialog.getByRole('textbox',{name:'复核说明',exact:true})).toHaveCount(0);
  await expect(reviewDialog.getByRole('combobox',{name:'复核结论',exact:true})).toHaveCount(0);
  await page.screenshot({path:info.outputPath('experience-r2-final-review-confirmed-1280x720.png'),animations:'disabled'});
  // Native Test review close paths must share the existing dirty discard guard.
  await page.keyboard.press('ArrowLeft');
  await expect(reviewDialog.locator('.evaluation-review-sample-head strong')).toHaveText('frame-b.png');
  const closeNote=reviewDialog.getByRole('textbox',{name:'复核说明',exact:true});
  await expect(closeNote).toBeEditable();
  await closeNote.fill('尚未提交的关闭测试说明');
  expect(await page.evaluate(()=>document.body.classList.contains('el-popup-parent--hidden'))).toBe(true);
  let escapeDismissed=false;
  page.once('dialog',async dialog=>{escapeDismissed=true;await dialog.dismiss();});
  await page.keyboard.press('Escape');
  await expect.poll(()=>escapeDismissed).toBe(true);
  await expect(reviewDialog).toBeVisible();
  await expect(closeNote).toHaveValue('尚未提交的关闭测试说明');
  expect(await page.evaluate(()=>document.body.classList.contains('el-popup-parent--hidden'))).toBe(true);
  const reviewCloseButton=reviewDialog.locator('.el-dialog__headerbtn');
  await expect(reviewCloseButton).toBeVisible();
  let headerDismissed=false;
  page.once('dialog',async dialog=>{headerDismissed=true;await dialog.dismiss();});
  await reviewCloseButton.click();
  await expect.poll(()=>headerDismissed).toBe(true);
  await expect(reviewDialog).toBeVisible();
  await expect(closeNote).toHaveValue('尚未提交的关闭测试说明');
  const postsBeforeHeaderAccept=reviewPosts;
  page.once('dialog',async dialog=>{await dialog.accept();});
  await reviewCloseButton.click();
  await expect(reviewDialog).toBeHidden();
  await expect(reportDialog).toBeVisible();
  await expect(page.locator('[data-review-sample="i2"]')).toBeFocused();
  expect(reviewPosts).toBe(postsBeforeHeaderAccept);
  await page.locator('[data-review-sample="i2"]').click();
  await expect(reviewDialog).toBeVisible();
  const reopenedNote=reviewDialog.getByRole('textbox',{name:'复核说明',exact:true});
  await expect(reopenedNote).toBeEditable();
  await expect(reopenedNote).toHaveValue('');
  await reopenedNote.fill('再次修改后按 Esc');
  page.once('dialog',async dialog=>{await dialog.accept();});
  await page.keyboard.press('Escape');
  await expect(reviewDialog).toBeHidden();
  await expect(reportDialog).toBeVisible();
  await expect(page.locator('[data-review-sample="i2"]')).toBeFocused();
  await page.locator('[data-review-sample="i2"]').click();
  await expect(reviewDialog).toBeVisible();
  await expect(reviewDialog.getByRole('textbox',{name:'复核说明',exact:true})).toHaveValue('');
  await page.keyboard.press('ArrowRight');
  await expect(reviewDialog).toContainText('frame-c.png');
  await expect(reviewDialog).toContainText('回执 review-i3 · 困难样本');
  await page.keyboard.press('Escape');
  await expect(reviewDialog).toBeHidden();
  await expect(page.locator('[data-review-sample="i3"]')).toBeFocused();
  await expect(reportDialog).toBeVisible();
  await page.screenshot({path:info.outputPath('native-report-independent-test-return-1280x720.png'),animations:'disabled'});
  expect(reviewPosts).toBe(0);
  expect(reviewImageRequests.some(value=>value.startsWith('frame-c.png?'))).toBe(true);
  await expect(page.getByRole('button',{name:'困难样本与继续训练',exact:true})).toBeVisible();
  await expect(page.getByRole('link',{name:'原高级评测',exact:true})).toHaveCount(0);
  await page.getByRole('button',{name:'困难样本与继续训练',exact:true}).click();
  const iteration=page.locator('section.iteration');
  await expect(iteration).toBeVisible();
  await iteration.getByRole('tab',{name:'任务历史与核验',exact:true}).click();
  await iteration.getByRole('textbox',{name:'困难样本任务 ID',exact:true}).fill(iterationTask);
  await iteration.getByRole('tab',{name:'挖掘可补充素材',exact:true}).click();
  await iteration.getByRole('button',{name:'读取可挖掘素材',exact:true}).click();
  await expect(iteration.getByText('待挖掘素材-a.jpg',{exact:true})).toBeVisible();
  const eligibleCheckbox=iteration.locator('.el-checkbox').filter({hasText:'待挖掘素材-a.jpg'}).first();
  await eligibleCheckbox.click();
  await expect(eligibleCheckbox.locator('input')).toBeChecked();
  const viewerDialog=page.getByRole('dialog',{name:'困难样本图片连续查看',exact:true});
  const viewA=iteration.getByRole('button',{name:'查看图片 待挖掘素材-a.jpg',exact:true});
  await viewA.click();
  await expect(viewerDialog).toBeVisible();
  await expect(viewerDialog).toContainText('待挖掘素材-a.jpg');
  await expect(viewerDialog.getByRole('button',{name:'上一张',exact:true})).toBeDisabled();
  await expect(viewerDialog.getByRole('button',{name:'下一张',exact:true})).toBeEnabled();
  await expect(viewerDialog.getByRole('img',{name:'待挖掘素材-a.jpg',exact:true})).toBeVisible();
  await page.screenshot({path:info.outputPath('experience-r2-e-hard-sample-eligible-initial-1280x720.png'),animations:'disabled'});
  await page.keyboard.press('ArrowRight');
  await expect(viewerDialog).toContainText('待挖掘素材-b.jpg');
  await expect(viewerDialog.getByRole('button',{name:'下一张',exact:true})).toBeEnabled();
  await expect(viewerDialog.getByRole('img',{name:'待挖掘素材-b.jpg',exact:true})).toBeVisible();
  await page.screenshot({path:info.outputPath('experience-r2-e-hard-sample-eligible-next-1280x720.png'),animations:'disabled'});
  await page.keyboard.press('ArrowRight');
  await expect(viewerDialog).toContainText('待挖掘素材-c.jpg');
  await expect(viewerDialog.getByRole('img',{name:'待挖掘素材-c.jpg',exact:true})).toBeVisible();
  await expect(viewerDialog.getByRole('button',{name:'下一张',exact:true})).toBeDisabled();
  await page.screenshot({path:info.outputPath('experience-r2-e-hard-sample-eligible-cross-page-1280x720.png'),animations:'disabled'});
  await page.keyboard.press('ArrowLeft');
  await expect(viewerDialog).toContainText('待挖掘素材-b.jpg');
  await expect(viewerDialog.getByRole('img',{name:'待挖掘素材-b.jpg',exact:true})).toBeVisible();
  await page.keyboard.press('ArrowLeft');
  await expect(viewerDialog).toContainText('待挖掘素材-a.jpg');
  await expect(viewerDialog.getByRole('button',{name:'上一张',exact:true})).toBeDisabled();
  await viewerDialog.getByRole('button',{name:'关闭',exact:true}).click();
  await expect(viewerDialog).toBeHidden();
  await expect(viewA).toBeFocused();
  await expect(eligibleCheckbox.locator('input')).toBeChecked();
  await iteration.getByRole('tab',{name:'任务历史与核验',exact:true}).click();
  await iteration.getByRole('button',{name:'核验任务',exact:true}).click();
  await iteration.getByRole('button',{name:'读取已审核候选',exact:true}).click();
  const reviewed=iteration.locator('.iteration-list .el-checkbox');
  await expect(reviewed.filter({hasText:'train-a'})).toBeVisible();
  await expect(reviewed.filter({hasText:'train-b'})).toHaveClass(/is-disabled/);
  const reviewedView=iteration.getByRole('button',{name:'查看图片 已审核候选-a.jpg',exact:true});
  await reviewedView.click();
  await expect(viewerDialog).toBeVisible();
  await expect(viewerDialog).toContainText('已审核候选-a.jpg');
  await expect(viewerDialog.getByRole('img',{name:'已审核候选-a.jpg',exact:true})).toBeVisible();
  await page.screenshot({path:info.outputPath('experience-r2-e-hard-sample-reviewed-initial-1280x720.png'),animations:'disabled'});
  await page.keyboard.press('ArrowRight');
  await expect(viewerDialog).toContainText('train-b');
  await expect(viewerDialog.getByRole('img',{name:'train-b',exact:true})).toBeVisible();
  await page.screenshot({path:info.outputPath('experience-r2-e-hard-sample-reviewed-next-1280x720.png'),animations:'disabled'});
  await expect(iteration.getByRole('checkbox',{name:'选择 已审核候选-a.jpg'})).not.toBeChecked();
  await page.keyboard.press('ArrowRight');
  await expect(viewerDialog).toContainText('train-c');
  await page.keyboard.press('ArrowRight');
  await expect(viewerDialog).toContainText('已审核候选-d.jpg');
  await expect(viewerDialog.getByRole('img',{name:'已审核候选-d.jpg',exact:true})).toBeVisible();
  await expect(viewerDialog.getByRole('button',{name:'下一张',exact:true})).toBeDisabled();
  await page.screenshot({path:info.outputPath('experience-r2-e-hard-sample-reviewed-cross-page-1280x720.png'),animations:'disabled'});
  await page.keyboard.press('ArrowLeft');
  await expect(viewerDialog).toContainText('train-c');
  await page.keyboard.press('ArrowLeft');
  await expect(viewerDialog).toContainText('train-b');
  await page.keyboard.press('ArrowLeft');
  await expect(viewerDialog).toContainText('已审核候选-a.jpg');
  await viewerDialog.getByRole('button',{name:'关闭',exact:true}).click();
  await expect(viewerDialog).toBeHidden();
  await expect(reviewedView).toBeFocused();
  await reviewed.filter({hasText:'train-a'}).click();
  await iteration.locator('.el-checkbox').filter({hasText:'已核对范围，确认冻结所选补数候选'}).click();
  const adoptButton=iteration.getByRole('button',{name:'采纳已审核挖掘样本（1/50）',exact:true});
  await expect(adoptButton).toBeEnabled();
  await iteration.scrollIntoViewIfNeeded();
  await page.setViewportSize({width:1440,height:900});
  await page.screenshot({path:info.outputPath('vue-report-hard-sample-review-1440x900.png'),animations:'disabled'});
  const adopt=page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname.endsWith('/adopt'));
  await adoptButton.click();
  expect((await adopt).ok()).toBe(true);
  expect(adoptedRequest).toEqual({candidates:[{image_id:'train-a',candidate_digest:'b'.repeat(64)}],confirmed:true});
  await expect(iteration.getByText('原补数回执 cs1 · 1 张',{exact:true})).toBeVisible();
  await expect(iteration.getByRole('button',{name:'使用已冻结补数进入训练',exact:true})).toBeVisible();
  await expect(iteration.getByRole('button',{name:/采纳已审核挖掘样本/})).toHaveCount(0);
  await page.setViewportSize({width:1440,height:900});
  await page.screenshot({path:info.outputPath('vue-report-hard-sample-partial-1440x900.png'),animations:'disabled'});
  await page.getByRole('dialog',{name:'困难样本与继续训练',exact:true}).getByRole('button',{name:'关闭',exact:true}).click();
  await page.setViewportSize({width:1280,height:720});
  await page.getByRole('button',{name:'版本对比',exact:true}).click();
  await page.getByRole('combobox',{name:'对照版本'}).press('ArrowDown');
  const other=page.getByRole('option',{name:/previous/});
  await expect(other).toBeVisible();
  await uxSample(page,'evaluation-version-options');
  await other.click();
  await page.getByRole('button',{name:'读取对比',exact:true}).click();
  await expect(page.getByText('原评测合同判定不可比',{exact:true})).toBeVisible();
  await expect(page.getByText('benchmark_scope_mismatch')).toBeVisible();
  await expect(page.getByText('0.99',{exact:true})).toHaveCount(0);
  await page.reload();
  await page.getByText('冻结范围与评测协议',{exact:true}).click();
  await expect(page.getByText('scope-frozen',{exact:true})).toBeVisible();
  await reportDialog.getByRole('button',{name:'关闭此对话框',exact:true}).click();
  await expect(page).toHaveURL(/training\/tasks\?query=needle&status=FAILED$/);
  await page.goto('/app/#/projects/p/training/reports/wrong');
  await expect(page.getByText('报告身份不一致',{exact:true})).toBeVisible();
  const source='/projects/p/algorithms?algorithm=a&version=v&version_page=2&query=smoke';
  await page.goto('/app/#/projects/p/algorithms/a/versions/v/report?back='+encodeURIComponent(source));
  await expect(page.getByRole('heading',{name:'报告已记录'})).toBeVisible();
  await page.getByText('冻结样本分布与完整技术证据',{exact:true}).click();
  await expect(page.getByRole('heading',{name:'版本保存指标'}).locator('..')).toContainText('0.27');
  await page.getByRole('button',{name:'独立评测',exact:true}).click();
  await page.getByText('冻结范围与评测协议',{exact:true}).click();
  await expect(page.getByText('scope-frozen',{exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'困难样本与继续训练',exact:true})).toBeVisible();
  await expect(page.getByRole('link',{name:'原高级评测',exact:true})).toHaveCount(0);
  await reportDialog.getByRole('button',{name:'关闭此对话框',exact:true}).click();
  await expect(reportDialog).toBeHidden();
  await expect(page).toHaveURL('/app/#'+source);
  await expect(page.getByRole('dialog',{name:'模型版本详情'})).toBeVisible();
});

test('isolated successful report fixture shows best, last and independent Test evidence',async({page},info)=>{
  // Isolated HTTP fixture with synthetic values; this is a UI contract screenshot,
  // not a real hosted training result. Real training evidence stays in FRS artifacts.
  const digest='a'.repeat(64);
  const versionDetail={ok:true,project_id:'p',algorithm_id:'a',
    algorithm:{id:'a',name:'隔离成功训练算法'},
    version:{id:'v',algorithm_id:'a',training_job_id:'t',version_name:'v3',has_evaluation:true,metrics:{map50:.93},
      training_lineage:{schema_version:1,task_id:'t',snapshot_id:'snap-success',dataset_revision_id:digest,framework:'ultralytics',
        base:{version_id:'v2',version_name:'上一版本',model:'best.pt',selection_reason:'current_verified_version'},
        execution:{mode:'local',requested_device:'cpu',actual_device:'cpu'},
        parameters:{requested:{epochs:8},actual:{epochs:6,imgsz:640,precision:'fp32'}},
        artifacts:[{file_name:'best.pt',sha256:'b'.repeat(64),size_bytes:6144000}]}},
    artifacts:{items:[{artifact_id:'art-best',artifact_kind:'MODEL',file_name:'best.pt',storage_status:'AVAILABLE'}],total:1,truncated:false},
    items:[],total:0,page:1,page_size:20};
  const report={
    ok:true,project_id:'p',job_id:'t',algorithm_id:'a',version_id:'v',state:'AVAILABLE',source:'DURABLE_FINALIZED',
    val_metrics:{precision:.91,recall:.88,map50:.93,map50_95:.71},
    test_metrics:{precision:.87,recall:.85,map50:.89,map50_95:.66},test_status:'succeeded',
    best_metrics:{precision:.92,recall:.9,map50:.95,map50_95:.73},best_checkpoint_epoch:3,
    final_metrics:{precision:.91,recall:.88,map50:.93,map50_95:.71},metric_source:'report',history_source:'telemetry',
    timing:{wall_elapsed_seconds:2551,active_training_seconds:2480,attempt_elapsed_seconds:2551,
      first_started_at:'2026-12-15T10:00:00Z',timing_status:'verified'},
    evaluation_summary:{status:'succeeded',image_count:120,ground_truth_box_count:360,
      prediction_box_count:348,error_sample_count:12},
    configuration:{epochs:8,imgsz:640,batch:16,workers:4},
    actual_parameters:{epochs:6,imgsz:640,batch:16,workers:0},historical_parameters:{},
    result:{status:'SUCCEEDED',attempt:1,best_epoch:3,final_epoch:6,completed_epochs:6,requested_epochs:8,
      training_outcome:'target_reached',completion_reason:'quality_target_reached',
      started_at:'2026-12-15T10:00:00Z',finished_at:'2026-12-15T10:42:31Z',elapsed_seconds:2551,
      snapshot_id:'snap-success',dataset_revision_id:digest},
    model_binding:{basis:'archived_checkpoint',identity:'recorded_save',current_attempt:1,archived_phase:'training',
      best:{file_name:'best.pt',size_bytes:6144000,checkpoint_epoch:3,phase:'training',checkpoint_fitness:.95},
      last:{file_name:'last.pt',identity:'post_save_rewrite',checkpoint_epoch:6,phase:'training',
        checkpoint_fitness:.93,rewritten_by_final_eval:true}}};
  const missingReport={...report,
    best_checkpoint_epoch:null,
    result:{...report.result,status:'RUNNING',final_epoch:null,completed_epochs:6,current_epoch:6},
    model_binding:{...report.model_binding,best:{...report.model_binding.best,checkpoint_epoch:null}}};
  let missingView=false;
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',route=>{
    const url=new URL(route.request().url()),path=url.pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'隔离审核员'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path==='/api/v12/projects/p/algorithms')return route.fulfill({json:{ok:true,project_id:'p',items:[{id:'a',name:'隔离成功训练算法'}],total:1,page:1,page_size:10}});
    if(path==='/api/v12/projects/p/algorithms/a')return route.fulfill({json:versionDetail});
    if(path==='/api/v62/projects/p/tasks')return route.fulfill({json:{ok:true,project_id:'p',items:[{task_id:'t',project_id:'p',
      report_job_id:'t',kind:'TRAINING',status:'SUCCEEDED',algorithm_id:'a',version_id:'v',algorithm_name:'隔离成功训练算法'}],
      filter_options:{status:['SUCCEEDED']}}});
    if(path.includes('/jobs/')&&path.endsWith('/report')){
      expect(url.searchParams.get('reader_view')).toBe('true');
      expect(url.searchParams.get('history_limit')).toBe('100');
      return route.fulfill({json:missingView?missingReport:report});
    }
    return route.fulfill({status:404,json:{detail:'unexpected success fixture route'}});
  });
  await page.goto('/app/#/projects/p/training/tasks?query=needle&status=SUCCEEDED');
  await page.getByRole('button',{name:'更多任务操作：t',exact:true}).click();
  await page.getByRole('menuitem',{name:'训练报告',exact:true}).click();
  await page.getByText('冻结样本分布与完整技术证据',{exact:true}).click();
  const summary=page.getByRole('region',{name:'训练结果摘要'});
  await expect(summary).toBeVisible();
  await expect(summary.locator('[data-metric="test"]')).toContainText('已完成');
  await expect(summary.locator('[data-metric="test"]')).toContainText('0.89');
  await expect(summary.locator('[data-metric="best"]')).toContainText('归档 best.pt 指标');
  await expect(summary.locator('[data-metric="best"]')).toContainText('归档 Epoch 3');
  await expect(summary.locator('[data-metric="best"]')).toContainText('0.95');
  await expect(summary.locator('[data-metric="final"]')).toContainText('Epoch 6');
  await expect(summary.locator('[data-metric="final"]')).toContainText('0.93');
  await expect(summary.locator('.weight-summary-card').filter({hasText:'归档 best.pt'})).toContainText('Epoch 3');
  await expect(summary.locator('.weight-summary-card').filter({hasText:'最近 last.pt'})).toContainText('Epoch 6');
  await expect(summary).toContainText('已记录的真实保存');
  await expect(summary).toContainText('保存后最终校验副本（权重未变）');
  await page.setViewportSize({width:1440,height:900});
  await page.screenshot({path:info.outputPath('vue-report-success-1440x900.png'),animations:'disabled'});
  await page.getByRole('button',{name:'训练溯源',exact:true}).click();
  await expect(page.getByRole('heading',{name:'身份与来源'})).toBeVisible();
  await expect(page.locator('.native-report')).not.toContainText('[object Object]');
  await expect(page.getByRole('button',{name:'复制主产物 SHA256',exact:true})).toHaveCount(1);
  await page.setViewportSize({width:1280,height:720});
  await page.screenshot({path:info.outputPath('vue-report-trace-success-1280x720.png'),animations:'disabled'});
 const reportDialog=page.getByRole('dialog',{name:'训练报告与评测',exact:true});
  await reportDialog.getByRole('button',{name:'关闭此对话框',exact:true}).click();
  await expect(reportDialog).toBeHidden();
  missingView=true;
  await page.getByRole('button',{name:'更多任务操作：t',exact:true}).click();
  await page.getByRole('menuitem',{name:'训练报告',exact:true}).click();
  await page.getByText('冻结样本分布与完整技术证据',{exact:true}).click();
  const missingSummary=page.getByRole('region',{name:'训练结果摘要'});
  await expect(missingSummary.locator('[data-metric="best"]')).toContainText('归档 best.pt 指标');
  await expect(missingSummary.locator('[data-metric="best"]')).toContainText('归档 Epoch 未提供');
  await expect(missingSummary.locator('[data-metric="best"]')).not.toContainText('Epoch 3');
  await expect(missingSummary.locator('[data-metric="final"]')).toContainText('未提供');
  await expect(missingSummary.locator('[data-metric="final"]')).not.toContainText('Epoch 6');
});

function overviewReport(overrides:Record<string,unknown>={}){
 return {ok:true,project_id:'p',job_id:'t',algorithm_id:'a',version_id:'v',state:'AVAILABLE',
  val_metrics:{map50:0,map50_95:.4},test_metrics:{},best_metrics:{map50:.5},test_status:'not_generated',
  final_metrics:{map50:.45,precision:.61,recall:0},metric_source:'history',history_source:'telemetry',
  evaluation_summary:{status:'succeeded',image_count:2,ground_truth_box_count:3,prediction_box_count:1,error_sample_count:1},
  configuration:{workers:4},actual_parameters:{workers:0},historical_parameters:{batch:16},
  result:{status:'FAILED',best_epoch:1,completed_epochs:2,final_epoch:2,completion_reason:'recorded_failure'},
  model_binding:{basis:'recorded_history',identity:'recorded_save',current_attempt:1,archived_phase:'training',
   best:{file_name:'best.pt',size_bytes:123,checkpoint_epoch:1,phase:'training',checkpoint_fitness:.5},
   last:{file_name:'last.pt',identity:'post_save_rewrite',checkpoint_epoch:1,phase:'training',checkpoint_fitness:.5,rewritten_by_final_eval:true}},
  history:[{epoch:1,map50:0,precision:.12,box_loss:.41,val_box_loss:.38},{epoch:2,precision:.29,box_loss:.2,val_box_loss:.3},{epoch:3,map50:.45,precision:.61,box_loss:.162,val_box_loss:.25},{epoch:4,map50:.5,precision:.67,box_loss:.15,val_box_loss:.22}],
  history_total:4,history_has_next:false,history_offset:0,...overrides};
}

async function mountOverviewReport(page:any,report:Record<string,unknown>,responseStatus=200){
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',route=>{
  const url=new URL(route.request().url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'隔离审核员'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v62/projects/p/tasks')return route.fulfill({json:{ok:true,project_id:'p',items:[{task_id:'t',project_id:'p',report_job_id:'t',kind:'TRAINING',status:'FAILED',algorithm_id:'a',version_id:'v',algorithm_name:'隔离报告'}],next_cursor:null,filter_options:{status:['FAILED']}}});
  if(path.includes('/jobs/')&&path.endsWith('/report')){
   if(responseStatus!==200)return route.fulfill({status:responseStatus,json:{detail:'报告读取失败'}});
   return route.fulfill({json:report});
  }
  if(path==='/api/v12/projects/p/algorithms/a')return route.fulfill({json:{ok:true,project_id:'p',algorithm_id:'a',algorithm:{id:'a',name:'隔离'},version:{id:'v',algorithm_id:'a',training_job_id:'t',metrics:{map50:.27},training_lineage:{},artifacts:[]},artifacts:{items:[],total:0,truncated:false},items:[],total:0,page:1,page_size:20}});
  return route.fulfill({status:404,json:{detail:'fixture '+path}});
 });
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/training/tasks?report=t');
 await expect(page.getByRole('dialog',{name:'训练报告与评测',exact:true})).toBeVisible();
}

test('report overview deduplicates failure wording and surfaces safe failure summary with executable next steps',async({page},info)=>{
 const sensitive='CUDA out of memory at /isolated/private/training-cache/train.pt token=secret123 http://internal.local/api';
 const report=overviewReport({result:{status:'FAILED',best_epoch:1,completed_epochs:2,final_epoch:2,completion_reason:'recorded_failure',error:sensitive}});
 await mountOverviewReport(page,report);
 const dialog=page.getByRole('dialog',{name:'训练报告与评测',exact:true});
 await expect(dialog.getByRole('heading',{name:'报告已记录'})).toBeVisible();
 const core=dialog.getByRole('region',{name:'核心训练指标'});
 await expect(core.locator('.report-result-state')).toHaveText('失败');
 await expect(core).not.toContainText('记录为失败 · 失败');
 const failure=core.getByRole('region',{name:'失败摘要与下一步'});
 await expect(failure).toBeVisible();
 await expect(failure).toBeInViewport({ratio:1});
 await expect(failure).toContainText('失败摘要');
 await expect(failure).toContainText('CUDA out of memory');
 await expect(failure).not.toContainText('/isolated/private');
 await expect(failure).not.toContainText('secret123');
 await expect(failure).not.toContainText('http://internal.local');
 await expect(failure).toContainText('下一步');
 const processButton=failure.getByRole('button',{name:'查看训练过程',exact:true});
 await expect(processButton).toBeEnabled();
 await expect(failure.getByRole('button',{name:'查看训练溯源',exact:true})).toBeEnabled();
 await page.screenshot({path:info.outputPath('report-overview-failure-1440x900.png'),animations:'disabled'});
 await processButton.click();
 await expect(page.getByRole('button',{name:'训练过程',exact:true})).toHaveAttribute('aria-current','page');
 await expect(page.getByText('已记录训练过程',{exact:true})).toBeVisible();
});

test('report overview honestly marks missing failure reason and keeps zero metrics as zero',async({page})=>{
 const report=overviewReport({best_metrics:{precision:0,recall:0,map50:0,map50_95:0}});
 await mountOverviewReport(page,report);
 const core=page.getByRole('region',{name:'核心训练指标'});
 const failure=core.getByRole('region',{name:'失败摘要与下一步'});
 await expect(failure).toContainText('未记录失败原因');
 await expect(failure).not.toContainText('CUDA out of memory');
 await expect(core.locator('.report-core-metrics strong')).toHaveText(['0','0','0','0']);
 await expect(core.locator('.report-core-metrics .is-missing')).toHaveCount(0);
 await expect(core.locator('.report-core-metrics')).not.toContainText('未提供');
});

const overviewVariants=[
 {name:'distinct completion reason',report:overviewReport({result:{status:'FAILED',completion_reason:'quality_gate_below_continue_threshold'}}),
  state:'失败',reason:'完成原因：质量门禁低于继续阈值',failure:true},
 {name:'successful training',report:overviewReport({result:{status:'SUCCEEDED',completion_reason:'completed',best_epoch:1,final_epoch:2}}),
  state:'已完成',reason:null,failure:false},
 {name:'partial results',report:overviewReport({state:'PARTIAL',result:{status:'PARTIAL_SUCCESS',completion_reason:'early_stopping'}}),
  state:'部分成功',reason:'完成原因：触发早停',failure:false},
];
for(const variant of overviewVariants){
 test(`report overview preserves ${variant.name} without conflating report existence and training state`,async({page})=>{
  await mountOverviewReport(page,variant.report);
  const core=page.getByRole('region',{name:'核心训练指标'});
  await expect(core.locator('.report-result-state')).toHaveText(variant.state);
  if(variant.reason){
   await expect(core.locator('.report-result-line')).toContainText(variant.reason);
  }else{
   await expect(core.locator('.report-result-line')).not.toContainText('完成原因：');
  }
  await expect(core.getByRole('region',{name:'失败摘要与下一步'})).toHaveCount(variant.failure?1:0);
  if(variant.name==='partial results')await expect(page.getByRole('heading',{name:'仅有部分训练结果'})).toBeVisible();
 });
}

test('report overview keeps missing report and read failure distinct from training failure',async({page})=>{
 await mountOverviewReport(page,{ok:true,project_id:'p',job_id:'t',state:'NOT_FOUND',message:'报告或任务记录不存在'});
 await expect(page.getByRole('heading',{name:'报告或任务记录不存在'})).toBeVisible();
 await expect(page.getByRole('region',{name:'失败摘要与下一步'})).toHaveCount(0);
 const dialog=page.getByRole('dialog',{name:'训练报告与评测',exact:true});
 await dialog.getByRole('button',{name:'关闭此对话框',exact:true}).click();
 await expect(dialog).toBeHidden();
 await mountOverviewReport(page,{},503);
 await expect(dialog).toBeVisible();
 await expect(dialog.getByRole('alert').first()).toBeVisible();
 await expect(page.getByRole('region',{name:'核心训练指标'})).toHaveCount(0);
});

test('report overview clamps long failure summary but keeps the full execution evidence reachable',async({page},info)=>{
 const long='训练进程异常退出：'+'内存分配失败，训练进程退出。'.repeat(46);
 const report=overviewReport({result:{status:'FAILED',completion_reason:'recorded_failure',error:long}});
 await mountOverviewReport(page,report);
 const core=page.getByRole('region',{name:'核心训练指标'});
 const failure=core.getByRole('region',{name:'失败摘要与下一步'});
 const text=failure.locator('.report-failure-text');
 const box=await text.boundingBox();
 expect(box&&box.height).toBeLessThanOrEqual(50);
 expect(await text.evaluate(node=>node.scrollHeight>node.clientHeight)).toBe(true);
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 await expect(failure.getByRole('button',{name:'查看训练过程',exact:true})).toBeEnabled();
 await page.screenshot({path:info.outputPath('report-overview-long-failure-1440x900.png'),animations:'disabled'});
 await page.getByText('训练状态、计时与执行记录',{exact:true}).click();
 const deep=page.locator('.report-deep-evidence[open]');
 await expect(deep).toContainText('训练进程异常退出：');
 await expect(deep).toContainText(long);
});
