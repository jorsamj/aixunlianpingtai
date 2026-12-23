import {uxSample} from './ux-sample-evidence.ts';
import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

test('清洗跨页全选在预检和创建使用相同手动排除范围', async ({page}) => {
  const project = 'clean-selection';
  const root = '/api/v47/projects/' + project;
  let preview, creation, failNextPreflight=false;
  await page.route('**/app/**', route => {
    const name = new URL(route.request().url()).pathname.slice('/app/'.length) || 'index.html';
    return route.fulfill({path:resolve('../static/vue-app',name),
      contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**', route => {
    const request = route.request();
    const {pathname, searchParams} = new URL(request.url());
    if(pathname==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'reviewer'}}});
    if(pathname==='/api/projects')return route.fulfill({json:[{id:project,name:'测试项目'}]});
    if(pathname===`/api/projects/${project}/datasets`)return route.fulfill({json:{project_id:project,items:[{id:'survey',name:'采集数据集'}]}});
    if(pathname===`/api/v61/projects/${project}/materials`){
      const number=Number(searchParams.get('page'));
      return route.fulfill({json:{ok:true,project_id:project,page:number,total_pages:2,
        items:[{id:'frame-'+number,filename:'第 '+number+' 页照片.jpg'}]}});
    }
    if(pathname===root+'/clean-runtime/preflight'){
      preview=request.postDataJSON();
      if(failNextPreflight){
        failNextPreflight=false;
        return route.fulfill({status:503,json:{detail:'范围暂时无法核对'}});
      }
      return route.fulfill({json:{selected_count:49-(preview.selection_spec?.excluded_image_ids?.length||0),
        repository_revision:12,agent_available:false}});
    }
    if(pathname===root+'/clean-tasks'&&request.method()==='POST'){
      creation=request.postDataJSON();
      return route.fulfill({json:{id:'clean-created',name:'隔离清洗',status:'queued'}});
    }
    if(pathname===root+'/clean-tasks')return route.fulfill({json:{items:[]}});
    return route.fulfill({status:404,json:{detail:'unexpected '+pathname}});
  });
  await page.goto(`/app/#/projects/${project}/ai/cleaning`);
  await page.getByRole('button',{name:'创建自动清洗任务',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'创建自动清洗任务'});
  await dialog.locator('label').filter({hasText:'选定图片'}).click();
  await dialog.getByRole('combobox',{name:'清洗数据集'}).press('ArrowDown');
  await page.getByRole('option',{name:'采集数据集'}).click();
  await dialog.getByRole('button',{name:'全选当前筛选结果'}).click();
  const first=dialog.getByText('第 1 页照片.jpg',{exact:true});
  await first.click();
  await expect(dialog).toContainText('最终匹配 48 张');
  await dialog.locator('.el-pager').getByText('2',{exact:true}).click();
  const second=dialog.getByText('第 2 页照片.jpg',{exact:true});
  failNextPreflight=true;
  await second.click();
  await expect(dialog.getByRole('alert')).toContainText('范围暂时无法核对');
  await expect(dialog.getByRole('button',{name:'开始清洗',exact:true})).toBeDisabled();
  await second.click();
  await expect(dialog).toContainText('最终匹配 48 张');
  await expect(dialog.getByRole('alert')).toHaveCount(0);
  await second.click();
  await expect(dialog).toContainText('最终匹配 47 张');
  await uxSample(page,'cleaning-scope-confirmation');
  expect(preview.selection_spec).toEqual({scope:'FILTERED',filters:{dataset_id:'survey'},excluded_image_ids:['frame-1','frame-2']});
  await dialog.getByRole('button',{name:'开始清洗',exact:true}).click();
  await expect(dialog).toBeHidden();
  expect(creation.selection_spec).toEqual({...preview.selection_spec,repository_revision:12});
});

test('清洗剔除先登记原删除计划，其余清洗确认只传排除项',async({page})=>{
  const project='clean-project',cleanId='clean-task',plan='delete-plan',image='needs-review';
  const writes=[], reads=[];
  let deleted=false,confirmed=false,failSuggested=false,failAudit=false;
  const auditRequests=[];
  const clean=()=>({id:cleanId,name:'清洗隔离任务',status:confirmed?'done':'awaiting_confirmation',progress:100,
    processed_images:2,total_images:2,flagged_images:1});
  const deletion={id:plan,task_id:plan,project_id:project,operation:'DELETE_INDEX',status:'QUEUED',total:1};
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),
      contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/auth/session',route=>route.fulfill({json:{authenticated:true,provider:'local',user:{username:'reviewer'}}}));
  await page.route('**/api/projects',route=>route.fulfill({json:[{id:project,name:'测试项目'}]}));
  await page.route(`**/api/v47/projects/${project}/clean-tasks**`,route=>{
    const {pathname:path,searchParams}=new URL(route.request().url());
    if(path.endsWith('/result')){
      const pageNumber=Number(searchParams.get('page')), filter=searchParams.get('review_filter');
      if(filter==='suggested'&&failSuggested)return route.fulfill({status:503,json:{detail:'复核范围暂不可用'}});
      const initial=searchParams.get('include_suggested_ids')==='true';
      reads.push([pageNumber,filter,initial]);
      expect(searchParams.get('page_size')).toBe('20');
      const recommended={image_id:image,filename:'复核照片.jpg',status:'success',suggest_delete:true,
        issues:[{code:'quality',name:'质量异常'}]};
      const items=pageNumber===2||filter==='suggested'?[recommended]:Array.from({length:20},(_,index)=>({
        image_id:'failed-'+index,filename:'失败照片 '+index,status:'failed',issues:[],
      }));
      return route.fulfill({json:{task:clean(),result:{items,page:pageNumber,page_size:20,total:filter==='suggested'?1:21,
        scanned:22,suggested:1,failed:20,issue_options:[['quality','质量异常']],...(initial?{suggested_ids:[image]}:{})}}});
    }
    if(path.endsWith('/annotation-audit')){
      const auditPage=Number(searchParams.get('page')||1);
      auditRequests.push(auditPage);
      if(failAudit)return route.fulfill({status:503,json:{detail:'标注审计暂不可用'}});
      return route.fulfill({json:{enabled:true,audited_images:2,review_images:21,warning_count:3,
        issue_counts:{quality:2},provenance_counts:{manual:2},class_balance:[{label:'零件',count:2}],
        heatmap:{cells:[1,2,3]},items:[{image_id:'audit-image',issues:[{name:'质量问题'}]}]}});
    }
    if(path.endsWith('/confirm')){
      const body=route.request().postDataJSON();
      if(body.validate_only){
        expect(deleted).toBe(false);
        writes.push(['verify',body]);
        return route.fulfill({json:{ok:true,deletion_plan_id:plan,processed_ids:[]}});
      }
      expect(deleted).toBe(true);
      writes.push(['clean',body]);
      confirmed=true;
      return route.fulfill({json:{ok:true,deletion_plan_id:plan,processed_ids:['kept']}});
    }
    return route.fulfill({json:{items:[clean()]}});
  });
  await page.route(`**/api/v62/projects/${project}/material-batches**`,route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/estimate')){
      writes.push(['preview',route.request().postDataJSON()]);
      return route.fulfill({json:{supported:true,count:1,selection_spec:{scope:'SELECTED',image_ids:[image],repository_revision:3},
        deletion_preview:{plan_id:plan,confirmation_credential:'fixture',gt_count:0,current_test_count:0,
          historical_reference_count:0,active_reference_count:0}}});
    }
    if(route.request().method()==='POST'){
      writes.push(['delete',route.request().postDataJSON()]);deleted=true;
      return route.fulfill({status:202,json:deletion});
    }
    return route.fulfill({json:deletion});
  });
  await page.goto(`/app/#/projects/${project}/ai/cleaning?task_id=${cleanId}`);
  await expect(page.getByRole('button',{name:'预检删除已选 0 张'})).toBeDisabled();
  await expect(page.getByText('复核照片.jpg')).toHaveCount(0);
  const secondPage=page.locator('.el-pager').getByText('2',{exact:true});
  await secondPage.click();
  await expect(page.getByText('复核照片.jpg')).toBeVisible();
  const candidate=page.getByRole('checkbox',{name:'选择 复核照片.jpg'});
  await expect(candidate).not.toBeChecked();
  await page.getByRole('row',{name:/复核照片.jpg/}).locator('.el-checkbox').click();
  await expect(candidate).toBeChecked();
  expect(reads.slice(0,2)).toEqual([[1,'all',false],[2,'all',false]]);
  const reviewRange=page.getByRole('combobox',{name:'复核范围'});
  const reviewRangeControl=page.locator('.el-select__wrapper').filter({has:reviewRange});
  await reviewRangeControl.click();
  await page.getByRole('option',{name:'建议剔除',exact:true}).click();
  await expect(secondPage).toHaveCount(0);
  await expect(candidate).toBeChecked();
  expect(reads[2]).toEqual([1,'suggested',false]);
  await reviewRangeControl.click();
  await page.getByRole('option',{name:'全部复核项',exact:true}).click();
  await expect(page.getByText('失败照片 0',{exact:true})).toBeVisible();
  failSuggested=true;
  await reviewRangeControl.click();
  await page.getByRole('option',{name:'建议剔除',exact:true}).click();
  const staleResult=page.locator('.cleaning-result-note.error');
  await expect(staleResult).toContainText('当前显示上次成功读取的清洗复核结果；本次读取失败，结果可能不是最新');
  await expect(page.getByText('失败照片 0',{exact:true})).toBeVisible();
  await expect(page.getByText('复核照片.jpg',{exact:true})).toHaveCount(0);
  await expect(page.getByRole('button',{name:'预检删除已选 1 张',exact:true})).toBeDisabled();
  await expect(page.getByRole('checkbox',{name:/选择 失败照片 0/})).toBeDisabled();
  failSuggested=false;
  await page.getByRole('button',{name:'重试当前复核范围',exact:true}).click();
  await expect(staleResult).toHaveCount(0);
  await expect(page.getByText('复核照片.jpg',{exact:true})).toBeVisible();
  await expect(candidate).toBeChecked();
  await expect(candidate).toBeEnabled();
  await expect(page.getByRole('button',{name:'预检删除已选 1 张',exact:true})).toBeEnabled();
  await page.getByRole('button',{name:'预检删除已选 1 张'}).click();
  const dialog=page.getByRole('dialog',{name:'清洗素材删除'});
  await expect(dialog).toContainText('保留原图字节');
  expect(writes.map(([step])=>step)).toEqual(['preview']);
  await dialog.getByRole('button',{name:'确认删除',exact:true}).click();
  await expect(dialog).toContainText(plan);
  await dialog.getByRole('button',{name:'关闭',exact:true}).last().click();
  const receiptButton=page.getByRole('button',{name:'核验删除回执',exact:true});
  const receipt=page.getByRole('status').filter({hasText:'删除状态'});
  for(const [raw,label] of [['QUEUED','排队中'],['RUNNING','执行中'],['PARTIAL_SUCCESS','部分成功'],['FAILED','失败'],['CANCELLED','已取消'],['UNMAPPED_NEW','状态待核对']]){
    deletion.status=raw;
    await receiptButton.click();
    await expect(receipt).toContainText(`删除状态 ${label}`);
    await expect(receipt.locator('span')).toHaveAttribute('title',raw);
  }
  await page.getByRole('button',{name:'核对删除任务并确认其余素材'}).click();
  await expect(page.getByText(/已确认其余 1 张/)).toBeVisible();
  expect(writes).toEqual([
    ['preview',{operation:'DELETE_INDEX',selection_spec:{scope:'SELECTED',image_ids:[image]},options:{}}],
    ['verify',{delete_ids:[],skip_image_ids:[image],deletion_plan_id:plan,validate_only:true}],
    ['delete',{operation:'DELETE_INDEX',selection_spec:{scope:'SELECTED',image_ids:[image],repository_revision:3},
      options:{deletion_plan_id:plan,confirmation_credential:'fixture'}}],
    ['clean',{delete_ids:[],skip_image_ids:[image],deletion_plan_id:plan}],
  ]);
  failAudit=true;
  await page.getByRole('tab',{name:'标注质量',exact:true}).click();
  const auditAlert=page.getByRole('alert').filter({hasText:'标注质量审计读取失败'});
  await expect(auditAlert).toContainText('标注审计暂不可用');
  const retryInitial=page.getByRole('button',{name:'读取标注审计',exact:true});
  await expect(retryInitial).toBeVisible();
  failAudit=false;
  await retryInitial.click();
  await expect(page.getByText('正式已标注 2 张 · 需复核 21 张 · 警告 3 条',{exact:true})).toBeVisible();
  await expect(auditAlert).toHaveCount(0);
  const auditRow=page.getByText('audit-image',{exact:true});
  await expect(auditRow).toBeVisible();
  failAudit=true;
  await page.locator('.el-pager').getByText('2',{exact:true}).click();
  await expect(auditAlert).toBeVisible();
  const staleAudit=page.getByRole('status').filter({hasText:'当前显示上次成功读取的标注质量审计'});
  await expect(staleAudit).toContainText('第 1 页');
  await expect(staleAudit).toContainText('本次读取失败，审计结果可能不是最新');
  await expect(auditRow).toBeVisible();
  failAudit=false;
  await page.getByRole('button',{name:'重试读取标注审计',exact:true}).click();
  await expect(staleAudit).toHaveCount(0);
  await expect(auditAlert).toHaveCount(0);
  await expect(auditRow).toBeVisible();
  expect(auditRequests).toEqual([1,1,2,2]);
});
