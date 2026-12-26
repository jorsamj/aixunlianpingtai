import {uxSample} from './ux-sample-evidence';
import {test,expect} from '@playwright/test';import {fixture} from './fixture';
test('Vue picker keeps original Draft owner across pages, bounded reference and legacy fallback',async({page})=>{
 const deriveIds:string[]=[];const refs=new Map<string,string[]>([['trainselection_fixture',Array.from({length:8},(_,i)=>'i'+(i+1))]]);const expiredParents=new Set<string>();
 let holdMaterials=false,materialsHeld=false,releaseMaterials=()=>{};
 const calls:{path:string;body:any}[]=[],rev={repository_revision:1,annotation_revision:2,usage_revision:'unknown',negative_pool_revision:'0',negative_confirmation_revision:0};
 await page.route('**/picker-fixture*',r=>r.fulfill({contentType:'text/html',body:fixture}));
 await page.route('**/api/**',async r=>{const u=new URL(r.request().url()),path=u.pathname,body=r.request().method()==='POST'?r.request().postDataJSON():{};calls.push({path,body});
 if(path==='/api/auth/session')return r.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
 if(path.endsWith('/thumbnail'))return r.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="480"><rect width="640" height="480" fill="#dbe4ef"/></svg>'});
 if(path.endsWith('/revision'))return r.fulfill({json:rev});
 if(path.endsWith('/selection-reference'))return r.fulfill({json:{selection_ref:'trainselection_fixture',count:8,role:'train',history_policy:'new_for_algorithm'}});
 if(path.endsWith('/selection-derive')){
  expect(body.expected_revisions).toEqual(rev);expect(body.parent_ref).toBe('trainselection_fixture');
  deriveIds.push(body.request_id);
  const ref='child-'+body.request_id;
  const members=refs.get(body.parent_ref)!.filter(id=>!body.excluded_image_ids.includes(id));
  refs.set(ref,members);
  if(deriveIds.length===1)return r.abort('connectionreset');
  return r.fulfill({json:{selection_ref:ref,parent_ref:body.parent_ref,role:body.role,count:members.length}});
 }
 if(path.endsWith('/selection-membership')){
  if(expiredParents.has(body.selection_ref))return r.fulfill({status:422,json:{detail:'冻结素材选择已过期，请重新选择'}});
  return r.fulfill({json:{items:body.image_ids.filter((id:string)=>refs.get(body.selection_ref)?.includes(id))}});
 }
 if(path.endsWith('/selection-summary')){const count=body.train_selection_ref?refs.get(body.train_selection_ref)!.length:body.image_ids.length;return r.fulfill({json:{...rev,requested_count:count,matched_count:count,eligible_count:count,positive_label_codes:['smoke'],selection_reference:!!body.train_selection_ref,selection_validation:{...rev,requested_count:count,eligible_count:count,excluded_count:0,unknown_count:0}}})}
 if(path.endsWith('/training-materials')){
  if(holdMaterials){holdMaterials=false;materialsHeld=true;await new Promise<void>(resolve=>{releaseMaterials=resolve})}
  const number=Number(u.searchParams.get('page')||1);return r.fulfill({json:{...rev,items:[{id:'i'+number,filename:'隔离素材 '+number,width:640,height:480,annotation_state:'annotated',box_count:1,boxes:[{label:'smoke',x1:64,y1:48,x2:320,y2:240}],thumbnail_url:`/api/v62/projects/p/training-materials/i${number}/thumbnail?size=256`,training_usage:{state:'unknown',excluded:false}}],page:number,page_size:60,total:null,has_next:true}})
 }
 return r.fulfill({json:{items:[],ok:true,total:0,page:1,page_size:10,templates:[],revision:1}})});
 await page.goto('/picker-fixture');await page.waitForFunction(()=>window.fixtureReady);
 await page.evaluate(async()=>{const draftModule=await import('/static/modules/training-draft.js'),{installTrainingDraftRuntime}=await import('/static/modules/training-draft-runtime.js'),{installTrainingMaterialPickerRuntime}=await import('/static/modules/training-material-picker-runtime.js');(window as any).PlatformCore={...(window as any).PlatformCore,pagination:await import('/static/modules/pagination.js')};(window as any).__changLianAuthSession={authenticated:true,user:{username:'隔离用户'}};const s=(window as any).state;s.algorithms=[{id:'a',versions:[]}];const draft=installTrainingDraftRuntime({getState:()=>s,...draftModule});draft.update({algorithmId:'a'});let layer:HTMLElement;(window as any).modal=(_title:string,html:string)=>{layer=document.createElement('div');layer.innerHTML=html;document.body.append(layer);return layer};(window as any).closeModal=()=>{(window as any).TrainingMaterialPickerRuntime.beforeModalClose(layer);layer?.remove()};const runtime=installTrainingMaterialPickerRuntime({getState:()=>s,projectId:()=>s.project.id,trainingDraftRuntime:draft});runtime.setVuePresenter((host:HTMLElement,context:unknown)=>(window as any).preview.mountTrainingPicker(host,context));await runtime.open('train')});
 await expect(page.locator('.picker-material')).toHaveCount(1);await page.getByRole('checkbox',{name:'选择训练素材 隔离素材 1',exact:true}).check();await page.getByRole('button',{name:'下一页素材',exact:true}).click();await expect(page.locator('.picker-pagination')).toContainText('第 2 页');await page.getByRole('checkbox',{name:'选择训练素材 隔离素材 2',exact:true}).check();await page.getByRole('button',{name:'核验并确认选择',exact:true}).click();await expect(page.locator('.vue-training-picker')).toHaveCount(0);expect(await page.evaluate(()=>(window as any).TrainingDraftRuntime.current().materialIds)).toEqual(['i1','i2']);
 const reopen=()=>page.evaluate(()=>(window as any).openTrainMaterialPickerV3('train'));
 await reopen();
 await expect(page.locator('.picker-material')).toHaveCount(1);
 const picker=page.locator('.vue-training-picker');
 const refreshPicker=picker.getByRole('button',{name:'刷新',exact:true});
 const beforeLoading=await refreshPicker.boundingBox();
 holdMaterials=true;
 await refreshPicker.click();
 await expect(refreshPicker).toHaveClass(/is-loading/);
 await expect(refreshPicker).toBeDisabled();
 const duringLoading=await refreshPicker.boundingBox();
 expect(beforeLoading&&duringLoading&&Math.abs(duringLoading.width-beforeLoading.width)).toBeLessThanOrEqual(1);
 await expect.poll(()=>materialsHeld).toBe(true);
 releaseMaterials();
 await expect(refreshPicker).not.toHaveClass(/is-loading/);
 await expect(refreshPicker).toBeEnabled();
 await expect(page.locator('.picker-material')).toHaveCount(1);
 await page.getByRole('button',{name:'清除选择',exact:true}).click();
 await page.getByRole('button',{name:'冻结当前筛选',exact:true}).click();
 await expect(page.locator('.frozen-selection')).toContainText('已选 8 张');
 expect(calls.filter(c=>c.path.endsWith('/bulk-selection'))).toHaveLength(0);
 await page.getByRole('button',{name:'下一页素材',exact:true}).click();
 await page.getByRole('checkbox',{name:'选择训练素材 隔离素材 2',exact:true}).uncheck();
 await expect(page.locator('.frozen-selection')).toContainText('已选 7 张 · 已排除 1 张');
 await uxSample(page,'legacy-vue-picker-excluded');
 expect(deriveIds).toHaveLength(0);
 const confirm=page.getByRole('button',{name:'核验并确认选择',exact:true});
 await confirm.click();
 await expect(page.locator('.vue-training-picker').getByRole('alert')).toBeVisible();
 await confirm.click();
 await expect(page.locator('.vue-training-picker')).toHaveCount(0);
 expect(deriveIds).toHaveLength(2);expect(deriveIds[1]).toBe(deriveIds[0]);
 const frozen=await page.evaluate(()=>(window as any).TrainingDraftRuntime.current());
 expect(frozen.materialIds).toEqual([]);
 expect(frozen.trainSelectionRef).toBe('child-'+deriveIds[0]);
 expect(frozen.trainSelectionCount).toBe(7);
 await reopen();
 await expect(page.locator('.frozen-selection')).toContainText('已选 7 张');
 await page.getByRole('button',{name:'使用原选择器',exact:true}).click();
 await expect(page.locator('#trV3Grid')).toBeVisible();
 expect(await page.evaluate(()=>(window as any).TrainingDraftRuntime.current().trainSelectionRef)).toBe(frozen.trainSelectionRef);
 await page.locator('#trV3Pager').getByRole('button',{name:'下一页'}).click();
 const excluded=page.locator('[data-material-id=i2] input');
 await expect(excluded).not.toBeChecked();
 await excluded.check();
 await expect(page.locator('#trV3PickerCount')).toContainText('已选 8 张 · 已排除 0 张');
 await uxSample(page,'legacy-dom-picker-restored');
 await page.getByRole('button',{name:'确认选择',exact:true}).click();
 await expect(page.locator('#trV3Grid')).toHaveCount(0);
 expect(deriveIds).toHaveLength(3);expect(deriveIds[2]).not.toBe(deriveIds[0]);
 expect(await page.evaluate(()=>(window as any).TrainingDraftRuntime.current().trainSelectionCount)).toBe(8);
 // A later edit must not be answered with the older eight-member receipt once the parent expires.
 await reopen();
 await page.getByRole('button',{name:'使用原选择器',exact:true}).click();
 await expect(page.locator('#trV3Grid')).toBeVisible();
 await page.locator('#trV3Pager').getByRole('button',{name:'下一页'}).click();
 await page.locator('[data-material-id=i2] input').uncheck();
 await expect(page.locator('#trV3PickerCount')).toContainText('已选 7 张 · 已排除 1 张');
 expiredParents.add('trainselection_fixture');
 await page.evaluate(()=>(window as any).closeModal());
 await reopen();
 await page.getByRole('button',{name:'使用原选择器',exact:true}).click();
 await expect(page.locator('#trV3PickerCount')).toContainText('原冻结范围已过期');
 await expect(page.locator('#trV3PickerCount')).toContainText('已确认 8 张');
 await expect(page.locator('#trV3PickerCount')).toContainText('尚未确认');
 await page.getByRole('button',{name:'确认选择',exact:true}).click();
 await expect(page.locator('#trV3Grid')).toBeVisible();
 expect(deriveIds).toHaveLength(3);
 await expect(page.locator('#trV3RestoreConfirmed')).toBeVisible();
 await page.getByRole('button',{name:'改用已确认范围',exact:true}).click();
 await expect(page.locator('#trV3PickerCount')).toContainText('可继续使用');
 await page.getByRole('button',{name:'确认选择',exact:true}).click();
 await expect(page.locator('#trV3Grid')).toHaveCount(0);
 expect(deriveIds).toHaveLength(3);
 expect(await page.evaluate(()=>(window as any).TrainingDraftRuntime.current().trainSelectionCount)).toBe(8);
 expect(calls.every(c=>!c.path.endsWith('/train/start')&&!c.path.includes('review-negative'))).toBe(true);
});

test('legacy pool source keeps the explicit selection across ordinary and project pools',async({page})=>{
 const calls:{path:string;search:string}[]=[];
 await page.route('**/picker-fixture*',r=>r.fulfill({contentType:'text/html',body:fixture}));
 await page.route('**/api/**',r=>{
  const u=new URL(r.request().url()),path=u.pathname;calls.push({path,search:u.search});
  if(path==='/api/auth/session')return r.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path.endsWith('/thumbnail'))return r.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="480"><rect width="640" height="480" fill="#dbe4ef"/></svg>'});
  if(path.endsWith('/revision'))return r.fulfill({json:{repository_revision:1,annotation_revision:2,usage_revision:'u',negative_pool_revision:'0',negative_confirmation_revision:0}});
  if(path.endsWith('/negative-pool/categories'))return r.fulfill({json:{items:[{id:'c1',name:'背景',enabled:true}]}});
  return r.fulfill({json:{items:[{id:'i1',filename:'隔离素材 1.jpg',annotation_state:'annotated',sample_role:'confirmed_negative',box_count:1,selectable:true,training_usage:{state:'unknown'}}],page:1,page_size:60,total:1,has_next:false,repository_revision:1,annotation_revision:2,usage_revision:'u'}});
 });
 await page.goto('/picker-fixture');await page.waitForFunction(()=>window.fixtureReady);
 await page.evaluate(async()=>{const draftModule=await import('/static/modules/training-draft.js'),{installTrainingDraftRuntime}=await import('/static/modules/training-draft-runtime.js'),{installTrainingMaterialPickerRuntime}=await import('/static/modules/training-material-picker-runtime.js');(window as any).PlatformCore={...(window as any).PlatformCore,pagination:await import('/static/modules/pagination.js')};(window as any).__changLianAuthSession={authenticated:true,user:{username:'隔离用户'}};const s=(window as any).state;s.algorithms=[{id:'a',versions:[]}];const draft=installTrainingDraftRuntime({getState:()=>s,...draftModule});draft.update({algorithmId:'a'});let layer:HTMLElement;(window as any).modal=(_title:string,html:string)=>{layer=document.createElement('div');layer.innerHTML=html;document.body.append(layer);return layer};(window as any).closeModal=()=>{(window as any).TrainingMaterialPickerRuntime.beforeModalClose(layer);layer?.remove()};const runtime=installTrainingMaterialPickerRuntime({getState:()=>s,projectId:()=>s.project.id,trainingDraftRuntime:draft});await runtime.open('train')});
 await expect(page.locator('.train-v3-card')).toHaveCount(1);
 const source=page.locator('[data-filter-key="negativePoolOnly"]');
 await expect(source.locator('option')).toHaveCount(2);
 await page.locator('.train-v3-card input').first().check();
 await expect(page.locator('#trV3SelectedTotal')).toHaveText('1');
 await source.selectOption('project');
 await expect(page.locator('#trV3PickerCount')).toContainText('公共负样本池');
 await expect(page.locator('#trV3SelectedTotal')).toHaveText('1');
 expect(calls.some(c=>c.search.includes('negative_pool_scope=project'))).toBe(true);
 await uxSample(page,'legacy-negative-pool-project');
 await source.selectOption('');
 await expect(page.locator('#trV3PickerCount')).not.toContainText('负样本池');
 await expect(page.locator('#trV3SelectedTotal')).toHaveText('1');
});

test('legacy independently frozen sources are combined through one bounded union',async({page})=>{
 const revision={repository_revision:1,annotation_revision:2,usage_revision:'u',negative_pool_revision:'0',negative_confirmation_revision:0};
 const counts=new Map<string,number>([['ref-ordinary',4],['ref-project',3]]);
 let unionBody:any=null,summaryBody:any=null;
 await page.route('**/picker-fixture*',r=>r.fulfill({contentType:'text/html',body:fixture}));
 await page.route('**/api/**',r=>{
  const u=new URL(r.request().url()),path=u.pathname,body=r.request().method()==='POST'?r.request().postDataJSON():{};
  if(path==='/api/auth/session')return r.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path.endsWith('/thumbnail'))return r.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="480"><rect width="640" height="480" fill="#dbe4ef"/></svg>'});
  if(path.endsWith('/revision'))return r.fulfill({json:revision});
  if(path.endsWith('/negative-pool/categories'))return r.fulfill({json:{items:[{id:'c1',name:'背景',enabled:true}]}});
  if(path.endsWith('/selection-reference')){
   const scope=body?.negative_pool_scope||'ordinary',ref='ref-'+scope;
   return r.fulfill({json:{selection_ref:ref,count:counts.get(ref),role:body?.role||'train'}});
  }
  if(path.endsWith('/selection-derive')){
   const count=(counts.get(body.parent_ref)||0)-body.excluded_image_ids.length;
   return r.fulfill({json:{selection_ref:'child-'+body.request_id,parent_ref:body.parent_ref,role:body.role,count}});
  }
  if(path.endsWith('/selection-membership'))return r.fulfill({json:{items:body.image_ids||[]}});
  if(path.endsWith('/selection-union')){
   unionBody=body;
   const requested=[...counts.values()].reduce((total,value)=>total+value,0);
   return r.fulfill({json:{selection_ref:'multi-combined',count:7,sources:body.source_refs,requested_count:requested,deduplicated_count:requested-7}});
  }
  if(path.endsWith('/selection-summary')){
   summaryBody=body;
   const count=(body.train_selection_ref||body.test_selection_ref)?7:(body.image_ids?.length||0);
   return r.fulfill({json:{...revision,requested_count:count,matched_count:count,selection_reference:!!(body.train_selection_ref||body.test_selection_ref),positive_label_codes:['smoke']}});
  }
  if(path.endsWith('/training-materials')||path.endsWith('/page')||path.endsWith('/role-page')){
   const pool=body?.negative_pool_only||u.searchParams.get('negative_pool_only')==='true';
   const scope=body?.negative_pool_scope||u.searchParams.get('negative_pool_scope')||'';
   const ids=scope==='algorithm'?['alg1','alg2']:pool?['bg1','bg2','bg3']:['m1','m2','m3','m4'];
   return r.fulfill({json:{...revision,items:ids.map(id=>({id,filename:id+'.jpg',annotation_state:pool?'confirmed_empty':'annotated',sample_role:pool?'confirmed_negative':undefined,box_count:1,selectable:true})),page:1,page_size:60,total:ids.length,has_next:false}});
  }
  return r.fulfill({json:{items:[],ok:true,total:0,page:1,page_size:10,templates:[],revision:1}});
 });
 await page.goto('/picker-fixture');await page.waitForFunction(()=>window.fixtureReady);
 await page.evaluate(()=>sessionStorage.clear());
 await page.evaluate(async()=>{const draftModule=await import('/static/modules/training-draft.js'),{installTrainingDraftRuntime}=await import('/static/modules/training-draft-runtime.js'),{installTrainingMaterialPickerRuntime}=await import('/static/modules/training-material-picker-runtime.js');(window as any).PlatformCore={...(window as any).PlatformCore,pagination:await import('/static/modules/pagination.js')};(window as any).__changLianAuthSession={authenticated:true,user:{username:'隔离用户'}};const s=(window as any).state;s.algorithms=[{id:'a',versions:[]}];const draft=installTrainingDraftRuntime({getState:()=>s,...draftModule});draft.update({algorithmId:'a',newLabelCodes:['smoke']});let layer:HTMLElement;(window as any).modal=(_title:string,html:string)=>{layer=document.createElement('div');layer.innerHTML=html;document.body.append(layer);return layer};(window as any).closeModal=()=>{(window as any).TrainingMaterialPickerRuntime.beforeModalClose(layer);layer?.remove()};const runtime=installTrainingMaterialPickerRuntime({getState:()=>s,projectId:()=>s.project.id,trainingDraftRuntime:draft});await runtime.open('train')});
 const source=page.locator('[data-filter-key="negativePoolOnly"]');
 const freeze=()=>page.getByRole('button',{name:'冻结当前筛选',exact:true}).click();
 await freeze();
 await expect(page.locator('#trV3PickerCount')).toContainText('已冻结 4 张');
 await source.selectOption('project');
 await expect(page.locator('#trV3Grid')).toContainText('bg1.jpg',{timeout:15000});
 await freeze();
 await expect(page.locator('#trV3PickerCount')).toContainText('已冻结 2 个来源');
 await expect(page.locator('#trV3PickerCount')).toContainText('合计 7 张');
 await uxSample(page,'legacy-multi-source-sources');
 await source.selectOption('');
 await expect(page.locator('#trV3PickerCount')).toContainText('已冻结 2 个来源');
 await page.getByRole('button',{name:'确认选择',exact:true}).click();
 await expect(page.locator('#trV3Grid')).toHaveCount(0);
 expect(await page.evaluate(()=>(window as any).TrainingDraftRuntime.current().trainSelectionRef)).toBe('multi-combined');
 expect(await page.evaluate(()=>(window as any).TrainingDraftRuntime.current().trainSelectionCount)).toBe(7);
 expect(unionBody.source_refs.map((row:any)=>row.kind).sort()).toEqual(['ordinary','project']);
 expect(unionBody.train_image_ids).toBeUndefined();
 expect(JSON.stringify(unionBody).length).toBeLessThan(4000);
 expect(summaryBody.train_selection_ref).toBe('multi-combined');
});

test('legacy frozen range plus hand-picked pool supplement survives a lost union and refresh',async({page})=>{
 const revision={repository_revision:1,annotation_revision:1,usage_revision:'u',negative_pool_revision:'0',negative_confirmation_revision:0};
 let unionBody:any=null,firstUnionId='',unionCalls=0;
 await page.route('**/picker-fixture*',r=>r.fulfill({contentType:'text/html',body:fixture}));
 await page.route('**/api/**',r=>{
  const u=new URL(r.request().url()),path=u.pathname,body=r.request().method()==='POST'?r.request().postDataJSON():{};
  if(path==='/api/auth/session')return r.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path.endsWith('/thumbnail'))return r.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="480"><rect width="640" height="480" fill="#dbe4ef"/></svg>'});
  if(path.endsWith('/revision'))return r.fulfill({json:revision});
  if(path.endsWith('/negative-pool/categories'))return r.fulfill({json:{items:[{id:'c1',name:'背景',enabled:true}]}});
  if(path.endsWith('/selection-reference'))return r.fulfill({json:{selection_ref:'ref-ordinary',count:4,role:'train'}});
  if(path.endsWith('/selection-membership'))return r.fulfill({json:{items:body.image_ids||[]}});
  if(path.endsWith('/selection-derive'))return r.fulfill({json:{selection_ref:'child-'+body.request_id,parent_ref:body.parent_ref,role:body.role,count:4}});
  if(path.endsWith('/selection-union')){
   unionCalls++;
   if(unionCalls===1){firstUnionId=body.request_id;return r.abort('connectionreset');}
   unionBody=body;
   return r.fulfill({json:{selection_ref:'multi-combined',count:4,sources:body.source_refs,requested_count:4,deduplicated_count:0}});
  }
  if(path.endsWith('/selection-summary'))return r.fulfill({json:{...revision,requested_count:4,matched_count:4,selection_reference:true,positive_label_codes:['smoke']}});
  if(path.endsWith('/training-materials')||path.endsWith('/page')||path.endsWith('/role-page')){
   const pool=body?.negative_pool_only||u.searchParams.get('negative_pool_only')==='true';
   const ids=pool?['bg1','bg2']:['m1','m2','m3','m4'];
   return r.fulfill({json:{...revision,items:ids.map(id=>({id,filename:id+'.jpg',annotation_state:pool?'confirmed_empty':'annotated',sample_role:pool?'confirmed_negative':undefined,box_count:1,selectable:true})),page:1,page_size:60,total:ids.length,has_next:false}});
  }
  return r.fulfill({json:{items:[],ok:true,total:0,page:1,page_size:10,templates:[],revision:1}});
 });
 const mount=()=>page.evaluate(async()=>{const draftModule=await import('/static/modules/training-draft.js'),{installTrainingDraftRuntime}=await import('/static/modules/training-draft-runtime.js'),{installTrainingMaterialPickerRuntime}=await import('/static/modules/training-material-picker-runtime.js');(window as any).PlatformCore={...(window as any).PlatformCore,pagination:await import('/static/modules/pagination.js')};(window as any).__changLianAuthSession={authenticated:true,user:{username:'隔离用户'}};const s=(window as any).state;s.algorithms=[{id:'a',versions:[]}];const draft=installTrainingDraftRuntime({getState:()=>s,...draftModule});draft.update({algorithmId:'a',newLabelCodes:['smoke']});let layer:HTMLElement;(window as any).modal=(_title:string,html:string)=>{layer=document.createElement('div');layer.innerHTML=html;document.body.append(layer);return layer};(window as any).closeModal=()=>{(window as any).TrainingMaterialPickerRuntime.beforeModalClose(layer);layer?.remove()};const runtime=installTrainingMaterialPickerRuntime({getState:()=>s,projectId:()=>s.project.id,trainingDraftRuntime:draft});await runtime.open('train')});
 await page.goto('/picker-fixture');await page.waitForFunction(()=>window.fixtureReady);
 await page.evaluate(()=>sessionStorage.clear());
 await mount();
 const source=page.locator('[data-filter-key="negativePoolOnly"]');
 await page.getByRole('button',{name:'冻结当前筛选',exact:true}).click();
 await expect(page.locator('#trV3PickerCount')).toContainText('已冻结 4 张');
 await source.selectOption('project');
 await expect(page.locator('#trV3Grid')).toContainText('bg1.jpg',{timeout:15000});
 await page.locator('#trV3Grid [data-material-id="bg1"] input[type="checkbox"]').check();
 await page.getByRole('button',{name:'确认选择',exact:true}).click();
 await expect.poll(()=>unionCalls).toBe(1);
 await page.reload();
 await page.waitForFunction(()=>window.fixtureReady);
 await mount();
 await page.getByRole('button',{name:'确认选择',exact:true}).click();
 await expect(page.locator('#trV3Grid')).toHaveCount(0);
 expect(await page.evaluate(()=>(window as any).TrainingDraftRuntime.current().trainSelectionRef)).toBe('multi-combined');
 expect(unionCalls).toBe(2);
 expect(unionBody.request_id).toBe(firstUnionId);
 expect(unionBody.source_refs.map((row:any)=>row.kind).sort()).toEqual(['ordinary','project']);
 expect(unionBody.source_refs.find((row:any)=>row.kind==='ordinary').selection_ref).toBe('ref-ordinary');
 expect(unionBody.source_refs.find((row:any)=>row.kind==='project').image_ids).toEqual(['bg1']);
});
