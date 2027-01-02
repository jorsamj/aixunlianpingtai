import {uxSample} from './ux-sample-evidence';
import {test,expect} from '@playwright/test';
import {resolve} from 'node:path';

test('AI create freezes a large selection, excludes one image and recovers the original request',async({page})=>{
  let creates=0,previews=0,reads=0,filters=0,edits=0,savedRequest='',editedRequestId='';
  let holdEdited=false,editedStartedResolve:()=>void=()=>{},releaseEdited:()=>void=()=>{},editedGate:Promise<void>=Promise.resolve();
  let editedStarted:Promise<void>=Promise.resolve();
  const armEditedGate=()=>{holdEdited=true;editedStarted=new Promise<void>(resolve=>{editedStartedResolve=resolve});editedGate=new Promise<void>(resolve=>{releaseEdited=resolve})};
  const ids=['visible-a','visible-b'];
  const rows=ids.map((id,index)=>({id,filename:id+'.jpg',width:32,height:32,annotation_state:index?'unannotated':'annotated'}));
  await page.addInitScript(()=>{
    const seeded='materials.selection:'+JSON.stringify([JSON.stringify(['local','operator']),'p']);
    if(sessionStorage.getItem(seeded)===null)
      sessionStorage.setItem(seeded,JSON.stringify({revision:3,ids:['visible-b',...Array.from({length:19999},(_,i)=>'off-page-'+i)]}));
  });
  await page.route('**/app/**',route=>{
    const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',async route=>{
    const url=new URL(route.request().url()),path=url.pathname,method=route.request().method();
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'operator'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目'}]});
    if(path.endsWith('/model-configs'))return route.fulfill({json:{items:[{id:'vision',default_for_annotation:true,name:'视觉模型'},{id:'vision-alt',name:'备用视觉模型',model_name:'vision-alt-v2'}]}});
    if(path.endsWith('/prompt-templates'))return route.fulfill({json:{items:[]}});
    if(path.endsWith('/labels'))return route.fulfill({json:{items:[{code:'smoke',class_id:0,display_name:'烟雾'}]}});
    if(path.endsWith('/materials'))return route.fulfill({json:{ok:true,project_id:'p',items:rows,page:1,page_size:48,total:20001,total_pages:417,has_next:true,repository_revision:3}});
    if(path.endsWith('/annotation-selections')){
      const body=route.request().postDataJSON();
      if(body.mode==='edited'&&holdEdited){holdEdited=false;editedStartedResolve();await editedGate;}
      if(body.mode==='filtered'){
        filters++;
        expect(body).toMatchObject({mode:'filtered',expected_repository_revision:3,filters:{},excluded_image_ids:[]});
        expect(body.request_id).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
        return route.fulfill({json:{version:1,request_type:'ai_annotation_material_selection_v61',
          request_id:body.request_id,project_id:'p',selection_ref:'ref-large',count:20001,repository_revision:3,
          state_counts:{unannotated:20001},sha256:'1'.repeat(64),mode:'filtered',filters:{},
          excluded_count:0,effective_count:20001,candidate_count:20001}});
      }
      edits++;
      editedRequestId=body.request_id;
      expect(body).toMatchObject({mode:'edited',expected_repository_revision:3,previous_ref:'ref-large',
        added_image_ids:[],excluded_image_ids:['visible-a']});
      expect(body.request_id).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
      return route.fulfill({json:{version:1,request_type:'ai_annotation_material_selection_v61',
        request_id:body.request_id,project_id:'p',selection_ref:'ref-final',count:20000,repository_revision:3,
        state_counts:{unannotated:20000},sha256:'2'.repeat(64),mode:'edited',
        filters:{query:'',labels:[],annotation_state:null,sample_kind:null,storage_source_id:[],processing_status:null,
          annotated:null,source_batch_id:null,quality_status:null,created_from:null,created_to:null,dataset_id:null},
        previous_ref:'ref-large',baseline_revision:3,baseline_sha256:'1'.repeat(64),added_count:0,
        excluded_count:1,added_sha256:'3'.repeat(64),excluded_sha256:'4'.repeat(64)}});
    }
    if(path.endsWith('/annotation-selections/membership')){
      const request=route.request().postDataJSON();
      expect(request).toMatchObject({selection_ref:'ref-large'});
      expect([ids,['visible-b']]).toContainEqual(request.image_ids);
      return route.fulfill({json:{items:request.image_ids}});
    }
    if(path.endsWith('/annotation-selections/summary')){
      const scope=route.request().postDataJSON();
      if (!scope.previous_ref) {
        expect(scope.image_ids).toEqual(['visible-b',...Array.from({length:19999},(_,i)=>'off-page-'+i)]);
        expect(scope.excluded_image_ids).toEqual([]);
      } else expect(scope).toEqual({image_ids:[],previous_ref:'ref-large',excluded_image_ids:['visible-a']});
      return route.fulfill({json:{count:20000,state_counts:{unannotated:20000},repository_revision:3}});
    }
    if(path.endsWith('/annotation-preview')){
      previews++;
      expect(route.request().postDataJSON()).toMatchObject({image_ids:['visible-b'],labels_text:'smoke',model_config_id:'vision',
        reference_image_ids:['visible-a'],overwrite:true});
      return route.fulfill({json:{image:rows[1],preview_only:true,boxes:[],latency_ms:25}});
    }
    if(path.endsWith('/annotation-tasks')&&method==='POST'){
      creates++;
      const body=route.request().postDataJSON();
      expect(body).toMatchObject({selection_ref:'ref-final',image_ids:[],model_config_id:'vision',
        threshold:0.45,reference_image_ids:['visible-a'],overwrite:true});
      expect(body).not.toHaveProperty('excluded_image_ids');
      savedRequest=body.request_id;
      expect(savedRequest).toMatch(/^ai-[a-f0-9]{32}$/);
      return route.abort('failed');
    }
    if(path.endsWith('/annotation-selections/by-request/'+editedRequestId)){
      return route.fulfill({json:{version:1,request_type:'ai_annotation_material_selection_v61',
        request_id:editedRequestId,project_id:'p',selection_ref:'ref-final',count:20000,repository_revision:3,
        state_counts:{unannotated:20000},sha256:'2'.repeat(64),mode:'edited',
        filters:{query:'',labels:[],annotation_state:null,sample_kind:null,storage_source_id:[],processing_status:null,
          annotated:null,source_batch_id:null,quality_status:null,created_from:null,created_to:null,dataset_id:null},
        previous_ref:'ref-large',baseline_revision:3,baseline_sha256:'1'.repeat(64),added_count:0,
        excluded_count:1,added_sha256:'3'.repeat(64),excluded_sha256:'4'.repeat(64)}});
    }
    if(path.includes('/by-request/')){
      reads++;expect(path.split('/').at(-1)).toBe(savedRequest);
      return route.fulfill({json:{id:'task-created',project_id:'p'}});
    }
    if(path.endsWith('/annotation-tasks'))return route.fulfill({json:{ok:true,project_id:'p',items:[],next_cursor:null}});
    if(method==='GET'&&path.includes('/materials/')&&(path.endsWith('/content')||path.endsWith('/thumbnail')))
      return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32"><rect width="32" height="32" fill="#d9e2ec"/><rect x="8" y="8" width="16" height="16" fill="#5b6675"/></svg>'});
    return route.fulfill({status:404,json:{detail:'unexpected route'}});
  });
  await page.goto('/app/#/projects/p/materials');
  await expect(page.locator('.selection-count')).toHaveText('已选 20000 张');
  await page.getByRole('button',{name:'AI 预标注',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'创建 AI 自动标注任务',exact:true});
 await expect(dialog).toBeVisible();
 await expect(dialog.getByText('已从素材库带入 20000 张已选素材。筛选只改变浏览范围。')).toBeVisible();
  expect(page.url()).not.toContain('visible-b');
  await expect(dialog.locator('article').filter({hasText:'visible-b.jpg'}).getByRole('checkbox')).toBeChecked();
  await dialog.getByRole('button',{name:'清除选择'}).click();
  await dialog.getByRole('button',{name:'冻结全部筛选结果'}).click();
  const first=dialog.locator('article').filter({hasText:'visible-a.jpg'});
  await expect(first.getByRole('checkbox')).toBeChecked();
 await first.locator('.el-checkbox').click();
 await expect(first.getByRole('checkbox')).not.toBeChecked();
 await first.getByRole('button',{name:'设为参考'}).click();
 await dialog.locator('article').filter({hasText:'visible-b.jpg'}).getByRole('button',{name:'试跑此图'}).click();
 const primaryModel=dialog.getByRole('radio',{name:'视觉模型',exact:true});
 const alternativeModel=dialog.getByRole('radio',{name:'备用视觉模型',exact:true});
 await expect(primaryModel).toHaveAttribute('aria-checked','true');
 await expect(primaryModel).toHaveAttribute('tabindex','0');
 await expect(alternativeModel).toHaveAttribute('tabindex','-1');
 await primaryModel.focus();
 for(const [key,checked,focused] of [
  ['ArrowRight',alternativeModel,alternativeModel],
  ['ArrowDown',primaryModel,primaryModel],
  ['ArrowLeft',alternativeModel,alternativeModel],
  ['ArrowUp',primaryModel,primaryModel],
 ] as const){
  await page.keyboard.press(key);
  await expect(checked).toHaveAttribute('aria-checked','true');
  await expect(focused).toBeFocused();
  await expect(checked).toHaveAttribute('tabindex','0');
 }
 const modelSearch=dialog.getByRole('textbox',{name:'搜索模型',exact:true});
 await modelSearch.fill('备用');
 await expect(primaryModel).toHaveCount(0);
 await expect(alternativeModel).toBeVisible();
 await expect(alternativeModel).toHaveAttribute('tabindex','0');
 await modelSearch.fill('');
 await expect(primaryModel).toHaveAttribute('aria-checked','true');
 await expect(primaryModel).toHaveAttribute('tabindex','0');
 await expect(alternativeModel).toHaveAttribute('tabindex','-1');
 await dialog.getByRole('button',{name:'烟雾 smoke',exact:true}).click();
  await expect(dialog.getByRole('button',{name:'烟雾 smoke',exact:true})).toHaveAttribute('aria-pressed','true');
  await uxSample(page,'ai-create-label-cards');
  await dialog.getByText('允许为已有标注素材生成候选',{exact:true}).click();
  expect(previews).toBe(0);
  await dialog.getByRole('button',{name:'运行单图试跑'}).click();
  await expect(dialog.getByText('0 个候选框 · 25 ms')).toBeVisible();
  expect(previews).toBe(1);
  await page.setViewportSize({width:1440,height:900});
  await expect.poll(()=>page.locator('.reference-item img').first().evaluate(img=>img.complete&&img.naturalWidth)).toBe(32);
  await expect.poll(()=>page.getByRole('region',{name:'单图试跑结果'}).locator('img').evaluate(img=>img.complete&&img.naturalWidth)).toBe(32);
  await page.screenshot({path:'../test-results/vue-catalog/ai-create-modal-1440x900.png',animations:'disabled'});
  armEditedGate();
  await dialog.getByRole('button',{name:'下一步',exact:true}).click();
  await editedStarted;
  const back=dialog.getByRole('button',{name:'上一步',exact:true});
  await expect(back).toBeEnabled();
  await back.click();
  await expect(dialog.getByRole('button',{name:'核对原冻结',exact:true})).toBeVisible();
  await expect(dialog.getByRole('button',{name:'下一步',exact:true})).toHaveCount(0);
  await expect(dialog.getByRole('button',{name:'确认创建任务'})).toHaveCount(0);
  releaseEdited();
  await page.waitForTimeout(220);
  await expect(dialog.getByRole('button',{name:'核对原冻结',exact:true})).toBeVisible();
  await expect(dialog.getByRole('button',{name:'确认创建任务'})).toHaveCount(0);
  await expect(dialog.getByText('未标注 20000 张',{exact:true})).toHaveCount(0);
  await dialog.getByRole('button',{name:'核对原冻结',exact:true}).click();
  await expect(dialog.getByText('未标注 20000 张',{exact:true})).toBeVisible();
  await dialog.getByRole('button',{name:'确认创建任务'}).click();
  await expect(dialog.getByRole('button',{name:'核对原请求'})).toBeVisible();
  expect(creates).toBe(1);
  await page.reload();
  await page.getByRole('button',{name:'核对原请求'}).click();
  await expect(page).toHaveURL(/\/ai\/tasks\?created=task-created/);
  expect(creates).toBe(1);
  expect(reads).toBe(1);
  expect(previews).toBe(1);
  expect(filters).toBe(1);
  expect(edits).toBe(1);
});
