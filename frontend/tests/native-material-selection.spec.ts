import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

test('material selection supports invert page and exclude page selected',async({page})=>{
  let freezeRevision=8,listRevision=7,summaryRevision=7;
  const receipts=new Map<string,unknown>();
  const row=(id:string)=>({id,filename:id+'.png',width:32,height:32,annotation_state:'annotated',box_count:1,content_sha256:'a'.repeat(64),quality_status:'processed',storage_source_id:'local',content_url:'/api/v61/projects/p/materials/'+id+'/content',thumbnail_url:'/api/v61/projects/p/materials/'+id+'/content/thumbnail',annotation_preview:[],dataset_id:'ds-fire',source_batch_id:'batch-7'});
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
    if(path==='/api/system/version')return route.fulfill({json:{version:'fixture'}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path.endsWith('/materials/ids')){
      expect(new URL(route.request().url()).searchParams.get('limit')).toBe('1');
      return route.fulfill({json:{items:['m1'],total:2,repository_revision:7}});
    }
    if(path.endsWith('/materials'))return route.fulfill({json:{ok:true,project_id:'p',page:1,page_size:48,total:2,total_pages:1,has_next:false,repository_revision:listRevision,items:[row('m1'),row('m2')]}});
    if(path.endsWith('/annotation-selections')){
      const body=route.request().postDataJSON();
      if(body.mode==='filtered'){
        expect(body).toMatchObject({mode:'filtered',expected_repository_revision:7,filters:{},excluded_image_ids:['m1']});
        if(freezeRevision!==7)return route.fulfill({status:409,json:{detail:'筛选范围版本已变化，请刷新并重新全选筛选结果。'}});
        const receipt={version:1,request_type:'ai_annotation_material_selection_v61',
          request_id:body.request_id,project_id:'p',selection_ref:'materials-frozen',count:2,repository_revision:freezeRevision,
          state_counts:{annotated:2},sha256:'a'.repeat(64),mode:'filtered',
          filters:{query:'',labels:[],annotation_state:null,sample_kind:null,storage_source_id:[],processing_status:null,
            annotated:null,source_batch_id:null,quality_status:null,created_from:null,created_to:null,dataset_id:null},
          excluded_count:1,effective_count:1,candidate_count:2};
        receipts.set(body.request_id,receipt);
        return route.fulfill({json:receipt});
      }
      expect(body).toMatchObject({mode:'edited',expected_repository_revision:7,previous_ref:'materials-frozen',
        added_image_ids:[],excluded_image_ids:['m1']});
      if(summaryRevision!==7)return route.fulfill({status:409,json:{detail:'素材库已更新，请刷新并重新核对当前选择'}});
      const receipt={version:1,request_type:'ai_annotation_material_selection_v61',
        request_id:body.request_id,project_id:'p',selection_ref:'materials-final',count:1,repository_revision:7,
        state_counts:{annotated:1},sha256:'b'.repeat(64),mode:'edited',
        filters:{query:'',labels:[],annotation_state:null,sample_kind:null,storage_source_id:[],processing_status:null,
          annotated:null,source_batch_id:null,quality_status:null,created_from:null,created_to:null,dataset_id:null},
        previous_ref:'materials-frozen',baseline_revision:7,baseline_sha256:'a'.repeat(64),added_count:0,
        excluded_count:1,added_sha256:'c'.repeat(64),excluded_sha256:'d'.repeat(64)};
      receipts.set(body.request_id,receipt);
      return route.fulfill({json:receipt});
    }
    if(path.includes('/annotation-selections/by-request/')){
      const id=path.split('/').at(-1)!;
      if(!receipts.has(id))return route.fulfill({status:404,json:{detail:'not found'}});
      return route.fulfill({json:receipts.get(id)});
    }
    if(path.endsWith('/annotation-selections/summary')){
      return route.fulfill({json:{count:1,repository_revision:7,state_counts:{annotated:1}}});
    }
    if(path.endsWith('/annotation-selections/membership')){
      expect(route.request().postDataJSON().selection_ref).toBe('materials-frozen');
      return route.fulfill({json:{items:['m1','m2']}});
    }
    if(path.endsWith('/clean-runtime/preflight')||path.endsWith('/material-batches/estimate')){
      const selection=route.request().postDataJSON().selection_spec;
      expect(selection).toMatchObject({scope:'FILTERED',excluded_image_ids:['m1'],repository_revision:7});
      return route.fulfill({json:path.endsWith('/estimate')
        ?{supported:true,operation:'MARK_CLEAN_SKIPPED',count:1,selection_spec:{...selection,repository_revision:8}}
        :{selected_count:1,repository_revision:8}});
    }
    if(path.endsWith('/model-configs'))return route.fulfill({json:{items:[{id:'vision',default_for_annotation:true,name:'视觉模型'}]}});
    if(/^\/api\/projects\/p\/annotations\/m[12]$/.test(path)){
      return route.fulfill({json:{ok:true,project_id:'p',image:row(path.split('/').at(-1)!),annotation:{boxes:[],annotation_state:'annotated'},boxes_total:0,boxes_truncated:false}});
    }
    if(/^\/api\/v61\/projects\/p\/materials\/m[12]\/content(?:\/thumbnail)?$/.test(path)){
      return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"/>'});
    }
    if(path.endsWith('/status-counts'))return route.fulfill({json:{total:2,annotated:2,boxes:2,unprocessed:0,processed:2,revision:1}});
    if(path.endsWith('/annotation-counts'))return route.fulfill({json:{total:2,annotated:2,unannotated:0,confirmed_empty:0,unknown:0}});
    if(path.endsWith('/labels'))return route.fulfill({json:{items:[{code:'fire',class_id:0}]}});
    return route.fulfill({json:{ok:true,items:[]}});
  });
  await page.goto('/app/#/projects/p/materials');
  await expect(page.getByText('m1.png')).toBeVisible();
  await page.getByRole('button',{name:'标注统计',exact:true}).click();
  const counts=page.getByRole('status').filter({hasText:'当前范围 共 2 张'});
  await expect(counts).toContainText('已标注 2');
  await page.keyboard.press('Escape');
  const firstCard=page.locator('.material-card').filter({hasText:'m1.png'});
  await page.getByLabel('素材名称').fill('m1');
  await page.getByRole('button',{name:'筛选',exact:true}).click();
  await page.getByRole('button',{name:'重置',exact:true}).click();
  await expect(page.getByLabel('素材名称')).toHaveValue('');
  await firstCard.getByRole('button',{name:'预览 m1.png'}).press('Enter');
  const drawer=page.locator('.el-dialog').filter({has:page.locator('.detail-overview')});
  await drawer.getByRole('tab',{name:'素材信息',exact:true}).click();
  await expect(drawer).toContainText('质量状态');
  await expect(drawer).toContainText('数据集ds-fire');
  await expect(drawer.getByRole('button',{name:'上一张'})).toBeDisabled();
  await drawer.getByRole('button',{name:'原始尺寸'}).click();
  await expect(drawer.getByRole('button',{name:'原始尺寸'})).toHaveAttribute('aria-pressed','true');
  await expect(drawer.getByRole('img',{name:'m1.png'})).toHaveCSS('width','32px');
  await drawer.getByRole('button',{name:'下一张'}).click();
  await expect(drawer.getByRole('heading',{name:'m2.png'})).toBeVisible();
  await expect(drawer.getByRole('button',{name:'下一张'})).toBeDisabled();
  await drawer.getByRole('button',{name:'上一张'}).click();
  await expect(drawer.getByRole('heading',{name:'m1.png'})).toBeVisible();
  await drawer.getByRole('button',{name:'关闭',exact:true}).click();
  await page.getByRole('button',{name:'选择本页'}).click();
  await expect(page.locator('.selection-count')).toContainText('已选 2 张');
  await page.locator('.selection-count').click();
  const selectionSummary=page.getByRole('dialog',{name:'已选素材摘要',exact:true});
  await expect(selectionSummary).toContainText('已选 2 张');
  await selectionSummary.getByRole('button',{name:'关闭',exact:true}).click();
  await page.getByRole('button',{name:'反选本页'}).click();
  await expect(page.locator('.selection-count')).toHaveCount(0);
  await page.getByRole('button',{name:'选择本页'}).click();
  await page.getByRole('button',{name:'更多选择',exact:true}).click();
  await page.getByRole('menuitem',{name:'排除当前页已选',exact:true}).click();
  await expect(page.locator('.selection-count')).toHaveCount(0);
  await page.getByRole('button',{name:'更多选择',exact:true}).click();
  await page.getByRole('menuitem',{name:'全选筛选结果',exact:true}).click();
  await expect(page.locator('.selection-count')).toContainText('已选 2 张');
  await page.getByRole('button',{name:'反选本页'}).click();
  await expect(page.locator('.selection-count')).toContainText('已选 0 张');
  await page.getByRole('button',{name:'反选本页'}).click();
  await expect(page.locator('.selection-count')).toContainText('已选 2 张');
  await page.locator('.material-card').filter({hasText:'m1.png'}).locator('label.el-checkbox').click();
  await expect(page.locator('.selection-count')).toContainText('已排除 1 张');
  await page.reload();
  await expect(page.locator('.selection-count')).toContainText('已排除 1 张');
  await expect(page.locator('.material-card').filter({hasText:'m1.png'}).getByRole('checkbox')).not.toBeChecked();
  await page.locator('.material-action-group').getByRole('button',{name:'更多操作',exact:true}).click();
  await page.getByRole('menuitem',{name:'素材治理',exact:true}).click();
  const governance=page.getByRole('dialog',{name:'素材批量治理'});
  await governance.getByText('确认无需清洗',{exact:true}).click();
  await governance.getByRole('button',{name:'预检范围'}).click();
  await expect(governance.getByRole('alert')).toContainText('继承范围版本已变化');
  await expect(governance.getByRole('button',{name:'确认执行'})).toBeDisabled();
  await governance.getByRole('button',{name:'关闭此对话框'}).click();
  await page.getByRole('button',{name:'质量检查',exact:true}).click();
  await expect(page.getByRole('dialog',{name:'创建自动清洗任务'}).getByRole('alert')).toContainText('继承范围或版本已变化');
  await expect(page.getByRole('button',{name:'开始清洗'})).toBeDisabled();
  await page.goBack();
  await expect(page.locator('.selection-count')).toContainText('已排除 1 张');
  await page.getByRole('button',{name:'AI 预标注',exact:true}).click();
  await expect(page.getByRole('alert').filter({hasText:'筛选范围版本已变化'})).toBeVisible();
  freezeRevision=7;
  await page.getByRole('button',{name:'AI 预标注',exact:true}).click();
  await expect(page).toHaveURL(/material_scope=frozen/);
  const frozenSummary=page.locator('.create-scope-summary');
  await expect(frozenSummary).toContainText('已选 1 张');
  await expect(frozenSummary).toContainText('已排除 1 张');
  await expect(frozenSummary).toContainText('已冻结基线 2 张');
  await page.reload();
  await expect(frozenSummary).toContainText('已选 1 张');
  await expect(frozenSummary).toContainText('已排除 1 张');
  await expect(frozenSummary).toContainText('已冻结基线 2 张');
  await expect(page.locator('.material-choice article').filter({hasText:'m1.png'}).getByRole('checkbox')).not.toBeChecked();
  summaryRevision=8;
  await page.getByText('模型与配置',{exact:true}).click();
  await page.getByRole('button',{name:'fire fire',exact:true}).click();
  await expect(page.getByRole('button',{name:'fire fire',exact:true})).toHaveAttribute('aria-pressed','true');
  await page.getByRole('button',{name:'下一步',exact:true}).click();
  await expect(page.getByRole('alert').filter({hasText:'素材库已更新，请刷新并重新核对当前选择'})).toBeVisible();
  await page.goto('/app/#/projects/p/materials');
  await page.getByRole('textbox',{name:'素材名称'}).fill('m2');
  await page.getByRole('textbox',{name:'素材名称'}).press('Enter');
  // Changing the query drops the explicit selection; no empty selection surface may stay.
  await expect(page.locator('.selection-count')).toHaveCount(0);
  await expect(page.getByRole('button',{name:/^删除所选 \d+ 张$/})).toHaveCount(0);
});

test('dataset deep links bind restored filtered selections and hand off the complete supported AI range',async({page},info)=>{
  const base='/app/#/projects/p/materials';
  const calls:{path:string;dataset:string|null}[]=[];
  let filteredBody:Record<string,unknown>|undefined;
  const receipts=new Map<string,unknown>();
  const row=(id:string,dataset:string|null)=>({id,filename:id+'.png',width:640,height:480,annotation_state:'annotated',dataset_id:dataset,
    content_sha256:'a'.repeat(64),content_url:`/api/v61/projects/p/materials/${id}/content`,
    thumbnail_url:`/api/v61/projects/p/materials/${id}/content/thumbnail`});
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',route=>{
    const url=new URL(route.request().url()),path=url.pathname,dataset=url.searchParams.get('dataset_id');
    calls.push({path,dataset});
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path.endsWith('/materials')){
      const ids=dataset==='ds-fire'?['fire-1','fire-2']:dataset==='ds-smoke'?['smoke-1','smoke-2']:['fire-1','smoke-1'];
      return route.fulfill({json:{ok:true,project_id:'p',page:1,page_size:48,total:2,total_pages:1,has_next:false,
        repository_revision:7,items:ids.map(id=>row(id,dataset))}});
    }
    if(path.endsWith('/labels'))return route.fulfill({json:{items:[{code:'smoke',class_id:0}]}});
    if(path.includes('/annotations/')){
      const id=path.split('/').at(-1)!;
      return route.fulfill({json:{ok:true,image:row(id,'ds-smoke'),annotation:{
        version:2,annotation_state:'annotated',annotation_scope:['smoke'],
        boxes:[{id:'fixture-box',class_id:0,label:'smoke',x1:250,y1:180,x2:550,y2:380}],
      }}});
    }
    if(path.includes('/content'))return route.fulfill({contentType:'image/svg+xml',
      body:'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="480"><path fill="#dbe4e6" d="M0 0h640v480H0z"/><path fill="#73828c" d="M0 320h640v160H0z"/><path fill="#a0a6a6" d="M255 320c-33-150 136-86 120-140 147-25 165 54 150 140Z"/></svg>'});
    if(path.endsWith('/materials/ids'))return route.fulfill({json:{items:['fire-1'],total:2,repository_revision:7}});
    if(path.endsWith('/annotation-selections')){
      const body=route.request().postDataJSON();
      filteredBody=body;
      const receipt={version:1,request_type:'ai_annotation_material_selection_v61',
        request_id:body.request_id,project_id:'p',selection_ref:'dataset-frozen',count:2,repository_revision:7,
        state_counts:{annotated:2},sha256:'e'.repeat(64),mode:'filtered',filters:{dataset_id:'ds-fire'},
        excluded_count:1,effective_count:1,candidate_count:2};
      receipts.set(body.request_id,receipt);
      return route.fulfill({json:receipt});
    }
    if(path.includes('/annotation-selections/by-request/')){
      const id=path.split('/').at(-1)!;
      if(!receipts.has(id))return route.fulfill({status:404,json:{detail:'not found'}});
      return route.fulfill({json:receipts.get(id)});
    }
    if(path.endsWith('/annotation-selections/membership')){
      const body=route.request().postDataJSON();
      expect(body.selection_ref).toBe('dataset-frozen');
      return route.fulfill({json:{items:body.image_ids}});
    }
    if(path.endsWith('/annotation-counts'))return route.fulfill({json:{total:2,annotated:2,unannotated:0,confirmed_empty:0,unknown:0}});
    if(path.endsWith('/status-counts'))return route.fulfill({json:{total:2,annotated:2,boxes:2,unprocessed:0,processed:2}});
    if(path.endsWith('/material-batches/estimate')){
      const selection=route.request().postDataJSON().selection_spec;
      expect(selection).toEqual({scope:'FILTERED',filters:{dataset_id:'ds-fire'},excluded_image_ids:['fire-1'],repository_revision:7});
      return route.fulfill({json:{supported:true,operation:'MARK_CLEAN_SKIPPED',count:1,selection_spec:{...selection,repository_revision:7}}});
    }
    return route.fulfill({json:{ok:true,items:[]}});
  });
  await page.setViewportSize({width:1440,height:900});
  await page.goto(base+'?dataset_id=ds-fire');
  await expect(page.getByText('fire-2.png',{exact:true})).toBeVisible();
  await expect(page.getByText('smoke-1.png',{exact:true})).toHaveCount(0);
  await page.getByRole('button',{name:'更多选择',exact:true}).click();
  await page.getByRole('menuitem',{name:'全选筛选结果',exact:true}).click();
  await expect(page.locator('.selection-count')).toContainText('已选 2 张');
  expect(calls.filter(call=>call.path.endsWith('/materials/ids')).map(call=>call.dataset)).toEqual(['ds-fire']);
  await page.locator('.material-card').filter({hasText:'fire-1.png'}).locator('label.el-checkbox').click();
  await expect(page.locator('.selection-count')).toContainText('已排除 1 张');
  await page.reload();
  await expect(page).toHaveURL(/dataset_id=ds-fire/);
  await expect(page.locator('.selection-count')).toContainText('已排除 1 张');
  await expect(page.getByRole('checkbox',{name:'选择 fire-1.png',exact:true})).not.toBeChecked();
  await page.getByRole('button',{name:'AI 预标注',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'创建 AI 自动标注任务',exact:true});
  await expect(dialog).toBeVisible();
  await expect(page).toHaveURL(/material_scope=frozen/);
  expect(filteredBody).toMatchObject({mode:'filtered',expected_repository_revision:7,
    filters:{dataset_id:'ds-fire'},excluded_image_ids:['fire-1']});
  const summary=dialog.locator('.create-scope-summary');
  await expect(summary).toContainText('已选 1 张');
  await expect(summary).toContainText('已排除 1 张');
  await expect(summary).toContainText('已冻结基线 2 张');
  await expect(dialog.locator('.material-choice article').filter({hasText:'fire-1.png'}).getByRole('checkbox')).not.toBeChecked();
  await dialog.getByRole('button',{name:'取消',exact:true}).click();
  await expect(dialog).toBeHidden();
  await page.locator('.material-action-group').getByRole('button',{name:'更多操作',exact:true}).click();
  await page.getByRole('menuitem',{name:'素材治理',exact:true}).click();
  const governance=page.getByRole('dialog',{name:'素材批量治理'});
  await governance.getByText('确认无需清洗',{exact:true}).click();
  await governance.getByRole('button',{name:'预检范围',exact:true}).click();
  await expect(governance.getByRole('button',{name:'确认执行'})).toBeEnabled();
  await governance.getByRole('button',{name:'关闭此对话框'}).click();
  await expect(governance).toBeHidden();
  await expect(page.locator('.el-overlay:visible')).toHaveCount(0);
  await page.screenshot({path:info.outputPath('materials-dataset-restored-1440x900.png'),animations:'disabled'});

  await page.goto(base+'?dataset_id=ds-smoke');
  await page.reload();
  await expect(page.getByText('smoke-2.png',{exact:true})).toBeVisible();
  await expect(page.locator('.selection-count')).toHaveCount(0);
  await expect(page.getByRole('button',{name:/^删除所选 \d+ 张$/})).toHaveCount(0);
  await page.goto(base+'/annotate?dataset_id=ds-smoke&image=smoke-1');
  const queue=page.getByRole('complementary').filter({has:page.getByRole('heading',{name:'素材队列'})});
  await expect(queue.getByRole('button',{name:'smoke-2.png',exact:true})).toBeVisible();
  await expect(queue.getByRole('button',{name:'fire-1.png',exact:true})).toHaveCount(0);
  await queue.getByRole('button',{name:'下一张',exact:true}).click();
  await expect(page).toHaveURL(/image=smoke-2/);
  await expect(page.getByRole('region',{name:'正式人工标注编辑'})).toBeVisible();
  await page.screenshot({path:info.outputPath('formal-annotation-dataset-queue-1440x900.png'),animations:'disabled'});
  await page.goto(base+'?dataset_id=ds-smoke');
  const datasetFilter=page.getByRole('button',{name:'移除筛选 数据集：ds-smoke',exact:true});
  await expect(datasetFilter).toBeVisible();
  await page.screenshot({path:info.outputPath('materials-applied-filter-1440x900.png'),animations:'disabled'});
  await datasetFilter.press('Enter');
  await expect(page).toHaveURL(/\/materials$/);
  await expect(page.getByRole('textbox',{name:'素材名称',exact:true})).toBeFocused();
  await expect(page.getByText('fire-1.png',{exact:true})).toBeVisible();
  await page.goto(base+'?dataset_id=ds-smoke');
  await page.getByRole('button',{name:'筛选',exact:true}).click();
  await page.getByRole('button',{name:'重置',exact:true}).click();
  await expect(page).toHaveURL(/\/materials$/);
  await expect(page.getByText('fire-1.png',{exact:true})).toBeVisible();
});

test('filtered delete sends selection revision, shows stale errors in the operation area and disables zero selection',async({page})=>{
 const estimates:any[]=[];
 let failEstimate=true, creates=0;
 const row=(id:string)=>({id,filename:id+'.png',width:32,height:32,annotation_state:'annotated',box_count:1,content_sha256:'a'.repeat(64),quality_status:'processed',storage_source_id:'local',content_url:'/api/v61/projects/p/materials/'+id+'/content',thumbnail_url:'/api/v61/projects/p/materials/'+id+'/content/thumbnail',annotation_preview:[]});
 await page.route('**/app/**',route=>{const path=new URL(route.request().url()).pathname.slice(5)||'index.html';return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'})});
 await page.route('**/api/**',route=>{
  const request=route.request(),path=new URL(request.url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'fixture'}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path.endsWith('/materials/ids'))return route.fulfill({json:{items:['m1'],total:2,repository_revision:7}});
  if(path.endsWith('/materials'))return route.fulfill({json:{ok:true,project_id:'p',page:1,page_size:48,total:2,total_pages:1,has_next:false,repository_revision:7,items:[row('m1'),row('m2')]}});
  if(path.endsWith('/material-batches/estimate')){
   const body=request.postDataJSON();estimates.push(body);
   if(failEstimate)return route.fulfill({status:409,json:{detail:{code:'BATCH_SELECTION_STALE',message:'素材范围已变化，请重新选择后再预览'}}});
   return route.fulfill({json:{supported:true,count:2,repository_revision:7,selection_spec:{...body.selection_spec,repository_revision:7},deletion_preview:{plan_id:'plan-1',confirmation_credential:'cred',selected_count:2,delete_count:2,selection_digest:'sha256:'+'a'.repeat(64)+':2',gt_count:0,current_test_count:0,historical_reference_count:0,active_reference_count:0,reference_diagnostics_state:'COMPLETED',physical_retained_count:2,reclaimed_bytes:0,reclamation_state:'DEFERRED'}}});
  }
  if(path.endsWith('/material-batches')&&request.method()==='POST'){creates++;return route.fulfill({status:202,json:{task_id:'t1',project_id:'p',operation:'DELETE_INDEX',status:'QUEUED'}})}
  if(path.endsWith('/status-counts'))return route.fulfill({json:{total:2,annotated:2,boxes:2,unprocessed:0,processed:2,revision:1}});
  if(path.endsWith('/annotation-counts'))return route.fulfill({json:{total:2,annotated:2,unannotated:0,confirmed_empty:0,unknown:0}});
  if(path.endsWith('/labels'))return route.fulfill({json:{items:[{code:'fire',class_id:0}]}});
  if(path.includes('/content'))return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"/>'});
  return route.fulfill({json:{ok:true,items:[]}});
 });
 await page.goto('/app/#/projects/p/materials');
 await expect(page.getByText('m1.png')).toBeVisible();
 await page.getByRole('button',{name:'更多选择',exact:true}).click();
 await page.getByRole('menuitem',{name:'全选筛选结果',exact:true}).click();
 await expect(page.locator('.selection-count')).toContainText('已选 2 张');
 await page.getByRole('button',{name:'反选本页'}).click();
 await expect(page.locator('.selection-count')).toContainText('已选 0 张');
 await expect(page.locator('.selection-count')).toContainText('已排除 2 张');
 const deleteButton=page.getByRole('button',{name:/^删除所选 0 张$/});
 await expect(deleteButton).toBeDisabled();
 await expect(page.locator('.bulk-hint')).toContainText('当前已选 0 张');
 await expect(page.getByRole('button',{name:'AI 预标注',exact:true})).toBeDisabled();
 await page.getByRole('button',{name:'反选本页'}).click();
 await expect(page.locator('.selection-count')).toContainText('已选 2 张');
 await expect(page.getByRole('button',{name:'删除所选 2 张',exact:true})).toBeEnabled();
 await page.getByRole('button',{name:'删除所选 2 张',exact:true}).click();
 await expect.poll(()=>estimates.length).toBe(1);
 expect(estimates[0].selection_spec).toMatchObject({scope:'FILTERED',repository_revision:7,excluded_image_ids:[]});
 await expect(page.locator('.material-delete-error')).toContainText('素材范围已变化，请重新选择后再预览');
 await expect(page.locator('.selection-count')).toContainText('已选 2 张');
 expect(creates).toBe(0);
 failEstimate=false;
 await page.getByRole('button',{name:'删除所选 2 张',exact:true}).click();
 await expect.poll(()=>estimates.length).toBe(2);
 expect(estimates[1].selection_spec).toMatchObject({scope:'FILTERED',repository_revision:7,excluded_image_ids:[]});
 const dialog=page.getByRole('dialog',{name:'删除素材',exact:true});
 await expect(dialog).toContainText('本次删除 2 张素材');
 expect(creates).toBe(0);
});

test('upload dialog stops on unavailable selected storage source and recovers after reselecting',async({page})=>{
 let imagePosts=0;
 page.on('request',request=>{if(request.method()==='POST'&&/\/images$/.test(new URL(request.url()).pathname))imagePosts++});
 await page.route('**/app/**',route=>{const path=new URL(route.request().url()).pathname.slice(5)||'index.html';return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'})});
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'fixture'}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v61/storage-sources')return route.fulfill({json:{items:[{id:'default_local',name:'平台本地存储',type:'local',enabled:true,is_default:true,config:{},health_status:'HEALTHY',secret_configured:false}]}});
  if(path.endsWith('/materials/ids'))return route.fulfill({json:{items:[],total:0,repository_revision:1}});
  if(path.endsWith('/materials'))return route.fulfill({json:{ok:true,project_id:'p',page:1,page_size:48,total:0,total_pages:0,has_next:false,repository_revision:1,items:[]}});
  if(path.endsWith('/status-counts'))return route.fulfill({json:{total:0,annotated:0,boxes:0,unprocessed:0,processed:0,revision:1}});
  if(path.endsWith('/annotation-counts'))return route.fulfill({json:{total:0,annotated:0,unannotated:0,confirmed_empty:0,unknown:0}});
  if(path.endsWith('/labels'))return route.fulfill({json:{items:[]}});
  return route.fulfill({json:{ok:true,items:[]}});
 });
 await page.goto('/app/#/projects/p/materials?upload=1&target_storage_source_id=missing-storage');
 const dialog=page.getByRole('dialog',{name:'上传素材',exact:true});
 await expect(dialog).toBeVisible();
 await expect(dialog.getByText('所选保存位置不可用或未启用，请重新选择保存位置。').first()).toBeVisible();
 await expect(dialog.getByText('所选保存位置不可用或未启用，请重新选择保存位置后再上传。')).toBeVisible();
 await expect(dialog.getByRole('button',{name:'重新选择保存位置',exact:true})).toBeVisible();
 await expect(dialog.locator('.uppy-host')).toHaveCount(0);
 expect(imagePosts).toBe(0);
 await dialog.locator('.upload-location .el-select__wrapper').click();
 await page.getByRole('option',{name:'平台本地存储',exact:true}).click();
 await expect(dialog.getByText('所选保存位置不可用或未启用，请重新选择保存位置。')).toHaveCount(0);
 await expect(dialog.locator('.uppy-Dashboard')).toBeVisible({timeout:30000});
 expect(imagePosts).toBe(0);
});

test('material detail page boundary failure keeps current image and page then retries to next page',async({page})=>{
 let failPage2=true,page2Calls=0;
 const row=(id:string)=>({id,filename:id+'.png',width:640,height:480,annotation_state:'annotated',box_count:1,content_sha256:'a'.repeat(64),quality_status:'processed',storage_source_id:'local',content_url:'/api/v61/projects/p/materials/'+id+'/content',thumbnail_url:'/api/v61/projects/p/materials/'+id+'/content/thumbnail',annotation_preview:[],labels:[]});
 await page.route('**/app/**',route=>{const path=new URL(route.request().url()).pathname.slice(5)||'index.html';return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'})});
 await page.route('**/api/**',route=>{
  const request=route.request(),url=new URL(request.url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'fixture'}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path.endsWith('/materials')){
   const target=Number(url.searchParams.get('page')||1);
   if(target===2){page2Calls++;if(failPage2)return route.fulfill({status:503,json:{detail:'第二页暂时读取失败'}});}
   const items=target===1?[row('m1')]:[row('m2')];
   return route.fulfill({json:{ok:true,project_id:'p',page:target,page_size:48,total:2,total_pages:2,has_next:target===1,repository_revision:7,items}});
  }
  if(path.endsWith('/materials/ids'))return route.fulfill({json:{items:[],total:2,repository_revision:7}});
  if(path==='/api/projects/p/annotations/m1')return route.fulfill({json:{ok:true,project_id:'p',image:row('m1'),annotation:{boxes:[],annotation_state:'annotated',annotation_version:1},boxes_total:1,boxes_truncated:false}});
  if(path==='/api/projects/p/annotations/m2')return route.fulfill({json:{ok:true,project_id:'p',image:row('m2'),annotation:{boxes:[],annotation_state:'annotated',annotation_version:1},boxes_total:1,boxes_truncated:false}});
  if(path.endsWith('/status-counts'))return route.fulfill({json:{total:2,annotated:2,boxes:2,unprocessed:0,processed:2,revision:1}});
  if(path.endsWith('/annotation-counts'))return route.fulfill({json:{total:2,annotated:2,unannotated:0,confirmed_empty:0,unknown:0}});
  if(path.endsWith('/labels'))return route.fulfill({json:{items:[]}});
  if(path.includes('/content'))return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="480"><rect width="640" height="480" fill="#e4e9f2"/></svg>'});
  return route.fulfill({json:{ok:true,items:[]}});
 });
 await page.goto('/app/#/projects/p/materials');
 await expect(page.getByText('m1.png',{exact:true})).toBeVisible();
 await expect(page.locator('.preview-pagination')).toContainText('第 1 / 2 页');
 await page.getByRole('button',{name:'预览 m1.png',exact:true}).click();
 let detail=page.getByRole('dialog',{name:'m1.png',exact:true});
 await expect(detail).toBeVisible();
 await detail.getByRole('button',{name:'下一张',exact:true}).click();
 await expect.poll(()=>page2Calls).toBe(1);
 await expect(page.locator('.material-library .el-alert').filter({hasText:'第二页暂时读取失败'}).first()).toBeVisible();
 await expect(page.getByRole('dialog',{name:'m1.png',exact:true})).toBeVisible();
 await expect(page.locator('.preview-pagination')).toContainText('第 1 / 2 页');
 failPage2=false;
 await page.getByRole('dialog',{name:'m1.png',exact:true}).getByRole('button',{name:'下一张',exact:true}).click();
 detail=page.getByRole('dialog',{name:'m2.png',exact:true});
 await expect(detail).toBeVisible();
 await expect(page.locator('.preview-pagination')).toContainText('第 2 / 2 页');
 expect(page2Calls).toBe(2);
});

test('upload dialog distinguishes explicit server rejection from unknown outcome and keeps request identity',async({page})=>{
 await page.route('**/app/**',route=>{const path=new URL(route.request().url()).pathname.slice(5)||'index.html';return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'})});
 await page.route('**/api/**',route=>{
  const request=route.request(),path=new URL(request.url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'fixture'}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v61/storage-sources')return route.fulfill({json:{items:[{id:'default_local',name:'平台本地存储',type:'local',enabled:true,is_default:true,config:{},health_status:'HEALTHY',secret_configured:false}]}});
  if(path==='/api/projects/p/images'&&request.method()==='POST')return route.fulfill({status:400,json:{detail:'文件类型不支持'}});
  if(path.endsWith('/materials/ids'))return route.fulfill({json:{items:[],total:0,repository_revision:1}});
  if(path.endsWith('/materials'))return route.fulfill({json:{ok:true,project_id:'p',page:1,page_size:48,total:0,total_pages:0,has_next:false,repository_revision:1,items:[]}});
  if(path.endsWith('/status-counts'))return route.fulfill({json:{total:0,annotated:0,boxes:0,unprocessed:0,processed:0,revision:1}});
  if(path.endsWith('/annotation-counts'))return route.fulfill({json:{total:0,annotated:0,unannotated:0,confirmed_empty:0,unknown:0}});
  if(path.endsWith('/labels'))return route.fulfill({json:{items:[]}});
  return route.fulfill({json:{ok:true,items:[]}});
 });
 await page.goto('/app/#/projects/p/materials?upload=1');
 const dialog=page.getByRole('dialog',{name:'上传素材',exact:true});
 await expect(dialog.locator('.uppy-Dashboard')).toBeVisible({timeout:30000});
 await dialog.locator('.uppy-Dashboard input[type=file]').first().setInputFiles({name:'bad.jpg',mimeType:'image/jpeg',buffer:Buffer.from('not-an-image')});
 await dialog.locator('.uppy-StatusBar-actionBtn--upload').click();
 await expect(dialog.getByText(/上传失败：文件类型不支持。服务器已明确拒绝当前批次（HTTP 400）/)).toBeVisible({timeout:15000});
 await expect(dialog.getByText(/此前已确认处理 0\/1/)).toBeVisible();
 await expect(dialog.getByRole('button',{name:'核验原上传请求',exact:true})).toBeVisible();
 const sessions=await page.evaluate(()=>Object.entries(localStorage).filter(([key])=>key.startsWith('material-upload-session:v2:')).map(([,value])=>JSON.parse(value)));
 expect(sessions).toHaveLength(1);
 expect(sessions[0].status).toBe('INTERRUPTED');
 expect(sessions[0].requestIds).toHaveLength(1);
});

test('filtered delete binds list revision, handles 409 and confirms revision 8 selection after refresh',async({page})=>{
 let listRevision=7;
 const idsRevisions:string[]=[],estimates:any[]=[],creates:any[]=[];
 const rowsFor=(revision:number)=>revision===7?['m1','m2']:['m1','m3'];
 const row=(id:string)=>({id,filename:id+'.png',width:32,height:32,annotation_state:'annotated',box_count:1,content_sha256:'a'.repeat(64),quality_status:'processed',storage_source_id:'local',content_url:'/api/v61/projects/p/materials/'+id+'/content',thumbnail_url:'/api/v61/projects/p/materials/'+id+'/content/thumbnail',annotation_preview:[],labels:[]});
 await page.route('**/app/**',route=>{const path=new URL(route.request().url()).pathname.slice(5)||'index.html';return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'})});
 await page.route('**/api/**',route=>{
  const request=route.request(),url=new URL(request.url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'fixture'}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path.endsWith('/materials/ids')){
   const expected=url.searchParams.get('expected_revision')||'';idsRevisions.push(expected);
   if(expected!==String(listRevision))return route.fulfill({status:409,json:{detail:'素材库已更新，请重新加载当前筛选结果'}});
   const ids=rowsFor(listRevision);
   return route.fulfill({json:{items:ids,total:ids.length,repository_revision:listRevision}});
  }
  if(path.endsWith('/materials'))return route.fulfill({json:{ok:true,project_id:'p',page:1,page_size:48,total:2,total_pages:1,has_next:false,repository_revision:listRevision,items:rowsFor(listRevision).map(row)}});
  if(path.endsWith('/material-batches/estimate')){
   const body=request.postDataJSON();estimates.push(body);
   return route.fulfill({json:{supported:true,count:2,repository_revision:8,selection_spec:{...body.selection_spec,repository_revision:8},deletion_preview:{plan_id:'plan-8',confirmation_credential:'cred',selected_count:2,delete_count:2,selection_digest:'sha256:'+'a'.repeat(64)+':2',gt_count:0,current_test_count:0,historical_reference_count:0,active_reference_count:0,reference_diagnostics_state:'COMPLETED',physical_retained_count:2,reclaimed_bytes:0,reclamation_state:'DEFERRED'}}});
  }
  if(path.endsWith('/material-batches')&&request.method()==='POST'){const body=request.postDataJSON();creates.push(body);return route.fulfill({status:202,json:{task_id:'plan-8',project_id:'p',operation:'DELETE_INDEX',status:'QUEUED'}})}
  if(path.endsWith('/material-batches/plan-8'))return route.fulfill({json:{task_id:'plan-8',project_id:'p',operation:'DELETE_INDEX',status:'SUCCEEDED',progress:100,succeeded:2,failed:0,summary:{succeeded:2,failed:0}}});
  if(path.endsWith('/status-counts'))return route.fulfill({json:{total:2,annotated:2,boxes:2,unprocessed:0,processed:2,revision:1}});
  if(path.endsWith('/annotation-counts'))return route.fulfill({json:{total:2,annotated:2,unannotated:0,confirmed_empty:0,unknown:0}});
  if(path.endsWith('/labels'))return route.fulfill({json:{items:[{code:'fire',class_id:0}]}});
  if(path.includes('/content'))return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"/>'});
  return route.fulfill({json:{ok:true,items:[]}});
 });
 await page.goto('/app/#/projects/p/materials');
 await expect(page.getByText('m2.png')).toBeVisible();
 listRevision=8;
 await page.getByRole('button',{name:'更多选择',exact:true}).click();
 await page.getByRole('menuitem',{name:'全选筛选结果',exact:true}).click();
 await expect(page.getByRole('alert').filter({hasText:'素材库已更新，请重新加载当前筛选结果'})).toBeVisible();
 expect(idsRevisions).toEqual(['7']);
 expect(estimates).toHaveLength(0);
 await expect(page.locator('.selection-count')).toHaveCount(0);
 await page.locator('.material-action-group').getByRole('button',{name:'更多操作',exact:true}).click();
 await page.getByRole('menuitem',{name:'刷新素材',exact:true}).click();
 await expect(page.getByText('m3.png')).toBeVisible();
 await page.getByRole('button',{name:'更多选择',exact:true}).click();
 await page.getByRole('menuitem',{name:'全选筛选结果',exact:true}).click();
 await expect(page.locator('.selection-count')).toContainText('已选 2 张');
 expect(idsRevisions).toEqual(['7','8']);
 await page.getByRole('button',{name:'删除所选 2 张',exact:true}).click();
 await expect(page.getByRole('dialog',{name:'删除素材',exact:true})).toBeVisible();
 expect(estimates).toHaveLength(1);
 expect(estimates[0].selection_spec).toMatchObject({scope:'FILTERED',repository_revision:8,excluded_image_ids:[]});
 await page.getByRole('dialog',{name:'删除素材',exact:true}).getByRole('button',{name:'确认删除',exact:true}).click();
 await expect.poll(()=>creates.length).toBe(1);
 expect(creates[0].selection_spec).toMatchObject({scope:'FILTERED',repository_revision:8,excluded_image_ids:[]});
});

test('filtered select blocks missing list revision and mismatched ids revision before estimate',async({page})=>{
 let listRevision:number|undefined=undefined;
 const idsRevisions:string[]=[],estimates:any[]=[];
 const row=(id:string)=>({id,filename:id+'.png',width:32,height:32,annotation_state:'annotated',box_count:1,content_sha256:'a'.repeat(64),quality_status:'processed',storage_source_id:'local',content_url:'/api/v61/projects/p/materials/'+id+'/content',thumbnail_url:'/api/v61/projects/p/materials/'+id+'/content/thumbnail',annotation_preview:[],labels:[]});
 await page.route('**/app/**',route=>{const path=new URL(route.request().url()).pathname.slice(5)||'index.html';return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'})});
 await page.route('**/api/**',route=>{
  const request=route.request(),url=new URL(request.url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'fixture'}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path.endsWith('/materials/ids')){
   idsRevisions.push(url.searchParams.get('expected_revision')||'');
   return route.fulfill({json:{items:['m1','m2'],total:2,repository_revision:8}});
  }
  if(path.endsWith('/materials'))return route.fulfill({json:{ok:true,project_id:'p',page:1,page_size:48,total:2,total_pages:1,has_next:false,...(listRevision===undefined?{}:{repository_revision:listRevision}),items:[row('m1'),row('m2')]}});
  if(path.endsWith('/material-batches/estimate')){estimates.push(request.postDataJSON());return route.fulfill({status:409,json:{detail:'不应到达预检'}})}
  if(path.endsWith('/status-counts'))return route.fulfill({json:{total:2,annotated:2,boxes:2,unprocessed:0,processed:2,revision:1}});
  if(path.endsWith('/annotation-counts'))return route.fulfill({json:{total:2,annotated:2,unannotated:0,confirmed_empty:0,unknown:0}});
  if(path.endsWith('/labels'))return route.fulfill({json:{items:[{code:'fire',class_id:0}]}});
  if(path.includes('/content'))return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"/>'});
  return route.fulfill({json:{ok:true,items:[]}});
 });
 await page.goto('/app/#/projects/p/materials');
 await expect(page.getByText('m2.png')).toBeVisible();
 await page.getByRole('button',{name:'更多选择',exact:true}).click();
 await page.getByRole('menuitem',{name:'全选筛选结果',exact:true}).click();
 await expect(page.getByRole('alert').filter({hasText:'素材列表修订未确认，请刷新后重新全选'})).toBeVisible();
 expect(idsRevisions).toHaveLength(0);
 expect(estimates).toHaveLength(0);
 await expect(page.locator('.selection-count')).toHaveCount(0);
 listRevision=7;
 await page.locator('.material-action-group').getByRole('button',{name:'更多操作',exact:true}).click();
 const refreshed=page.waitForResponse(response=>response.url().includes('/materials?')&&response.status()===200);
 await page.getByRole('menuitem',{name:'刷新素材',exact:true}).click();
 await refreshed;
 await page.getByRole('button',{name:'更多选择',exact:true}).click();
 await page.getByRole('menuitem',{name:'全选筛选结果',exact:true}).click();
 await expect(page.getByRole('alert').filter({hasText:'素材列表修订已变化，请刷新后重新全选'})).toBeVisible();
 expect(idsRevisions).toEqual(['7']);
 expect(estimates).toHaveLength(0);
 await expect(page.locator('.selection-count')).toHaveCount(0);
});

test('upload dialog explicitly blocks when storage sources cannot be read',async({page})=>{
 let imagePosts=0;
 page.on('request',request=>{if(request.method()==='POST'&&/\/images$/.test(new URL(request.url()).pathname))imagePosts++});
 await page.route('**/app/**',route=>{const path=new URL(route.request().url()).pathname.slice(5)||'index.html';return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'})});
 await page.route('**/api/**',route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'fixture'}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v61/storage-sources')return route.fulfill({status:503,json:{detail:'存储服务暂不可用'}});
  if(path.endsWith('/materials/ids'))return route.fulfill({json:{items:[],total:0,repository_revision:1}});
  if(path.endsWith('/materials'))return route.fulfill({json:{ok:true,project_id:'p',page:1,page_size:48,total:0,total_pages:0,has_next:false,repository_revision:1,items:[]}});
  if(path.endsWith('/status-counts'))return route.fulfill({json:{total:0,annotated:0,boxes:0,unprocessed:0,processed:0,revision:1}});
  if(path.endsWith('/annotation-counts'))return route.fulfill({json:{total:0,annotated:0,unannotated:0,confirmed_empty:0,unknown:0}});
  if(path.endsWith('/labels'))return route.fulfill({json:{items:[]}});
  return route.fulfill({json:{ok:true,items:[]}});
 });
 await page.goto('/app/#/projects/p/materials?upload=1');
 const dialog=page.getByRole('dialog',{name:'上传素材',exact:true});
 await expect(dialog).toBeVisible();
 await expect(dialog.locator('.blocked')).toBeVisible();
 await expect(dialog.locator('.blocked')).toContainText('保存位置读取失败，请重新选择保存位置后再上传。');
 await expect(dialog.locator('.uppy-host')).toHaveCount(0);
 await expect(dialog.locator('.uppy-Dashboard')).toHaveCount(0);
 expect(imagePosts).toBe(0);
});

test('closing upload dialog discards delayed initialization and reopens cleanly',async({page})=>{
 let release:()=>void=()=>{};
 const gate=new Promise<void>(resolve=>{release=resolve});
 let storageCalls=0,imagePosts=0;
 page.on('request',request=>{if(request.method()==='POST'&&/\/images$/.test(new URL(request.url()).pathname))imagePosts++});
 await page.route('**/app/**',route=>{const path=new URL(route.request().url()).pathname.slice(5)||'index.html';return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'})});
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/system/version')return route.fulfill({json:{version:'fixture'}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v61/storage-sources'){
   storageCalls++;
   if(storageCalls>=2)await gate;
   try{return await route.fulfill({json:{items:[{id:'default_local',name:'平台本地存储',type:'local',enabled:true,is_default:true,config:{},health_status:'HEALTHY',secret_configured:false}]}})}
   catch{return}
  }
  if(path.endsWith('/materials/ids'))return route.fulfill({json:{items:[],total:0,repository_revision:1}});
  if(path.endsWith('/materials'))return route.fulfill({json:{ok:true,project_id:'p',page:1,page_size:48,total:0,total_pages:0,has_next:false,repository_revision:1,items:[]}});
  if(path.endsWith('/status-counts'))return route.fulfill({json:{total:0,annotated:0,boxes:0,unprocessed:0,processed:0,revision:1}});
  if(path.endsWith('/annotation-counts'))return route.fulfill({json:{total:0,annotated:0,unannotated:0,confirmed_empty:0,unknown:0}});
  if(path.endsWith('/labels'))return route.fulfill({json:{items:[]}});
  return route.fulfill({json:{ok:true,items:[]}});
 });
 await page.goto('/app/#/projects/p/materials?upload=1');
 const dialog=page.getByRole('dialog',{name:'上传素材',exact:true});
 await expect(dialog).toBeVisible();
 await expect.poll(()=>storageCalls).toBeGreaterThanOrEqual(2);
 await dialog.getByRole('button',{name:'关闭',exact:true}).click();
 await expect(dialog).toBeHidden();
 release();
 await page.waitForTimeout(800);
 await expect(page.locator('.uppy-Dashboard')).toHaveCount(0);
 await expect(page.locator('.uppy-host')).toHaveCount(0);
 expect(imagePosts).toBe(0);
 await page.getByRole('button',{name:'上传素材',exact:true}).click();
 const reopened=page.getByRole('dialog',{name:'上传素材',exact:true});
 await expect(reopened).toBeVisible();
 await expect(reopened.locator('.uppy-Dashboard')).toBeVisible({timeout:30000});
 expect(imagePosts).toBe(0);
});
