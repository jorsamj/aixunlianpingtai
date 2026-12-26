import {test,expect} from '@playwright/test';
import {chromium} from 'playwright';
import {mkdtempSync,writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';

test('vision API protocol and output capability persist across save refresh and re-edit',async({page,request})=>{
 const errors=[];page.on('pageerror',error=>errors.push(error.message));
 const r=await request.post('/api/projects',{data:{name:'协议隔离-'+Date.now(),labels:[]}});expect(r.ok()).toBeTruthy();const project=await r.json();
 await page.route('**/api/v53/bootstrap/snapshot**',route=>{const url=new URL(route.request().url());url.searchParams.set('preferred_project_id',project.id);return route.continue({url:url.toString()});});
 await page.route('https://ark.cn-beijing.volces.com/**',route=>route.abort());
 await page.goto('/');await expect.poll(()=>page.evaluate(()=>Boolean(state.uiReady))).toBe(true);
 await page.evaluate(()=>window.setPage('模型配置'));
 const modelPanel=page.locator('[data-model-config-panel]');
 await expect(modelPanel).toBeVisible();
 await modelPanel.getByRole('button',{name:'新增视觉模型',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'新增视觉模型配置'});
 await dialog.locator('#mcName').fill('Responses隔离配置');await dialog.locator('#mcProviderAdapter').selectOption('volcengine_ark');
 await dialog.locator('#mcModel').fill('glm-5-3-flash-260828');
 const endpoint='https://ark.cn-beijing.volces.com/api/v3/responses';await dialog.locator('#mcUrl').fill(endpoint);
 await dialog.locator('summary').filter({hasText:'高级设置'}).click();
 await expect(dialog.locator('#mcApiProtocol')).toHaveValue('auto');
 await dialog.locator('#mcApiProtocol').selectOption('responses');await dialog.locator('#mcStructuredOutput').selectOption('prompt');
 const [savedResponse]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/v35/model-configs')&&r.request().method()==='POST'),dialog.getByRole('button',{name:'保存配置'}).click()]);
 expect(savedResponse.ok()).toBeTruthy();const saved=await savedResponse.json();
 expect(savedResponse.request().postDataJSON().api_protocol).toBe('responses');expect(saved.api_protocol).toBe('responses');expect(saved.base_url).toBe(endpoint);
 await page.reload();await expect.poll(()=>page.evaluate(()=>Boolean(state.uiReady))).toBe(true);
 await expect(modelPanel).toBeVisible();
 const persistedBeforeEdit=await (await request.get('/api/v35/model-configs')).json();
 expect(persistedBeforeEdit.items.find(item=>item.id===saved.id)?.base_url).toBe(endpoint);
 const editConfig=modelPanel.locator('tbody tr').filter({hasText:'Responses隔离配置'}).getByRole('button',{name:'配置',exact:true});
 // Simulate a cleared cache only after the catalogue has rendered the durable row.
 await expect(editConfig).toBeVisible();
 await page.evaluate(()=>{state.modelConfigs=[]});
 await editConfig.click();
 const edit=page.getByRole('dialog',{name:'编辑视觉模型配置'});await edit.locator('summary').filter({hasText:'高级设置'}).click();
 await expect(edit.locator('#mcUrl')).toHaveValue(endpoint);await expect(edit.locator('#mcApiProtocol')).toHaveValue('responses');await expect(edit.locator('#mcStructuredOutput')).toHaveValue('prompt');await expect(edit.locator('#mcApiKey')).toHaveValue('');
 await edit.locator('#mcApiProtocol').selectOption('auto');
 const [updatedResponse]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/v35/model-configs/'+saved.id)&&r.request().method()==='PUT'),edit.getByRole('button',{name:'保存配置'}).click()]);expect(updatedResponse.ok()).toBeTruthy();
 const listed=await(await request.get('/api/v35/model-configs')).json();const found=listed.items.find(x=>x.id===saved.id);expect(found.api_protocol).toBe('auto');expect(found.structured_output).toBe('prompt');expect(found.base_url).toBe(endpoint);
 expect(errors).toEqual([]);expect((await request.delete('/api/v35/model-configs/'+saved.id)).ok()).toBeTruthy();
});

test('Vue AI configuration saves a loopback model and hides its credential on real readback',async({page,request},info)=>{
 const created=await request.post('/api/projects',{data:{name:'AI 配置 PC 隔离',labels:[{code:'person'}]}});
 expect(created.ok()).toBe(true);
 const project=await created.json();
 const name='厂区作业与输送线检测模型隔离配置',key='isolated-browser-fixture-credential';
 const url=`/app/#/projects/${project.id}/ai-configuration`;
 await page.setViewportSize({width:1280,height:720});
 await page.goto(url);
 await page.getByRole('button',{name:'新增视觉模型',exact:true}).click();
 const editor=page.getByRole('dialog',{name:'新增视觉模型配置'});
 const field=label=>editor.locator('.el-form-item').filter({hasText:label}).getByRole('textbox');
 await field('配置名称').fill(name);
 await editor.locator('.el-form-item').filter({hasText:'模型提供商'}).getByRole('combobox').press('Enter');
 await page.getByRole('option',{name:'通用 · OpenAI 兼容',exact:true}).click();
 await field('模型名称 / Endpoint ID').fill('isolated-model');
 await field('Base URL').fill('http://127.0.0.1:19991/v1');
 await editor.getByText('设置',{exact:true}).click();
 await editor.getByRole('textbox',{name:'新 API Key',exact:true}).fill(key);
 const write=page.waitForResponse(response=>response.url().endsWith('/api/v35/model-configs')&&response.request().method()==='POST');
 await editor.getByRole('button',{name:'保存配置',exact:true}).click();
 const receipt=await write;
 expect(receipt.ok()).toBe(true);
 const saved=await receipt.json();
 expect(saved.has_api_key).toBe(true);
 expect(saved.api_key).toBeUndefined();
 expect(saved.secret_ref).toBeUndefined();
 expect(JSON.stringify(saved)).not.toContain(key);
 await page.reload();
 const row=page.getByRole('row').filter({hasText:name});
 await expect(row).toBeVisible();
 await expect(row.getByText('isolated-model')).toBeVisible();
 await page.screenshot({path:info.outputPath('ai-configuration-1280x720.png'),animations:'disabled'});
 await row.getByRole('button',{name:'配置',exact:true}).click();
 const edit=page.getByRole('dialog',{name:'编辑视觉模型配置'});
 await expect(edit.getByText('原凭据保留给已冻结任务。',{exact:false})).toBeVisible();
 await expect(edit.getByRole('textbox',{name:'新 API Key'})).toHaveCount(0);
 const list=await (await request.get('/api/v35/model-configs')).json();
 expect(list.items.find(item=>item.id===saved.id)).toMatchObject({name,has_api_key:true});
 expect(JSON.stringify(list)).not.toContain(key);
 const protectedDelete=await request.delete('/api/v35/model-configs/'+saved.id);
 expect(protectedDelete.status()).toBe(409);
 expect(await protectedDelete.text()).toContain('AI_MODEL_CREDENTIAL_REFERENCES_UNVERIFIED');
 await edit.getByRole('button',{name:'取消',exact:true}).click();
 await row.getByRole('button',{name:'停用',exact:true}).click();
 await expect(row.getByText('已停用',{exact:true})).toBeVisible();
 const after=await (await request.get('/api/v35/model-configs')).json();
 expect(after.items.find(item=>item.id===saved.id)?.enabled).toBe(false);
 expect(JSON.stringify(after)).not.toContain(key);
});

const longAiModel={id:'model-long-overflow',name:'华东作业区超长视觉模型配置名称用于验证列表行与操作按钮完整显示',model_name:'vision-model-endpoint-identifier-very-long-for-layout-check',provider_adapter:'local_openai',provider_type:'local_openai',enabled:true,default_for_annotation:true,base_url:'https://very-long-endpoint-name-for-ai-model-configuration-layout.example.invalid/v1/chat/completions/with/extra/path',last_test:{status:'protocol_passed',checked_at:'2026-12-20T01:02:03Z'},has_api_key:true,coordinate_validation:{status:'verified',reason:'isolated'}};
const longAiPrompt={id:'prompt-long-overflow',name:'华东作业区超长通用提示词模板名称用于验证表格列压缩',version:12,version_id:'prompt-version-0123456789abcdef-long',framework:'ultralytics',labels:['person','vehicle','helmet'],save_format:'yolo',model_config_id:'model-long-overflow',updated_at:'2026-12-20T01:02:03Z',threshold:0.5,prompt:'原始提示词正文保留',task_type:'目标检测',output_schema:'bbox_json',remark:'',overwrite:false,enabled:false};

async function aiConfigMeasure(page) {
 return page.evaluate(()=>{
  const rect=element=>{const value=element.getBoundingClientRect();return {left:value.left,right:value.right,width:value.width}};
  const tables=[...document.querySelectorAll('.ai-configuration .el-table')].map(table=>({rect:rect(table),scrollWidth:table.scrollWidth,clientWidth:table.clientWidth,
   scroller:[...table.querySelectorAll('.el-table__body-wrapper .el-scrollbar__wrap')].map(element=>({tabIndex:element.tabIndex,ariaLabel:element.getAttribute('aria-label'),clientWidth:element.clientWidth,scrollWidth:element.scrollWidth,overflowX:getComputedStyle(element).overflowX,rect:rect(element)}))}));
  const root=document.querySelector('.ai-configuration');
  return {innerWidth,innerHeight,dpr:devicePixelRatio,documentScrollWidth:document.documentElement.scrollWidth,root:{rect:rect(root),clientWidth:root.clientWidth,scrollWidth:root.scrollWidth},tables};
 });
}

test('C AI configuration contains both tables inside the root at 1440 and preserves model/template flows',async({page,request},info)=>{
 test.setTimeout(120_000);
 expect(longAiModel.base_url.length).toBeGreaterThan(80);expect(longAiPrompt.name.length).toBeGreaterThan(20);
 const created=await request.post('/api/projects',{data:{name:'AI配置1440布局验收',labels:[]}});expect(created.ok()).toBe(true);
 const projectId=(await created.json()).id;
 let modelRows=[],promptRows=[],createBody=null,promptBody=null,previewInput=null;
 const savedPrompt=`${longAiPrompt.prompt} · 复核预览`;
 await page.route('**/api/v53/bootstrap/snapshot**',async route=>{const url=new URL(route.request().url());url.searchParams.set('preferred_project_id',projectId);await route.fallback({url:url.toString()});});
 await page.route('**/api/v35/model-configs',route=>{
   if(route.request().method()==='GET')return route.fulfill({json:{items:modelRows}});
   if(route.request().method()==='POST'){createBody=route.request().postDataJSON();const saved={...longAiModel,...createBody,id:longAiModel.id,name:createBody.name,model_name:createBody.model_name,base_url:createBody.base_url};modelRows=[saved];return route.fulfill({json:saved});}
   return route.fallback();
 });
 await page.route('**/api/v35/prompt-templates',route=>{
   if(route.request().method()==='GET')return route.fulfill({json:{items:promptRows}});
   if(route.request().method()==='PUT'){promptBody=route.request().postDataJSON();promptRows=[{...longAiPrompt,...promptBody,id:longAiPrompt.id}];return route.fulfill({json:promptRows[0]});}
   return route.fallback();
 });
 await page.route('**/api/v35/prompt-templates/'+longAiPrompt.id,route=>{
   if(route.request().method()!=='PUT')return route.fallback();
   promptBody=route.request().postDataJSON();promptRows=[{...longAiPrompt,...promptBody,id:longAiPrompt.id}];
   return route.fulfill({json:promptRows[0]});
 });
 await page.route('**/api/v35/prompt-templates/preview',route=>{previewInput=route.request().postDataJSON();return route.fulfill({json:{rendered_prompt:'渲染预览测试：已替换变量'}});});
 await page.setViewportSize({width:1440,height:900});
 await page.goto(`/app/#/projects/${projectId}/ai-configuration`);
 await expect(page.getByRole('heading',{name:'视觉模型管理',exact:true})).toBeVisible();
 await expect(page.getByRole('heading',{name:'通用提示词模板',exact:true})).toBeVisible();
 await expect(page.locator('.ai-configuration')).toContainText('暂无视觉模型');
 const emptyBefore=await aiConfigMeasure(page);
 expect(emptyBefore.documentScrollWidth).toBeLessThanOrEqual(emptyBefore.innerWidth+1);

 await page.getByRole('button',{name:'新增视觉模型',exact:true}).click();
 let dialog=page.getByRole('dialog',{name:'新增视觉模型配置',exact:true});
 await expect(dialog).toBeVisible();
 const emptyAfter=await aiConfigMeasure(page);
 expect(emptyAfter.documentScrollWidth).toBeLessThanOrEqual(emptyAfter.innerWidth+1);
 expect(await dialog.locator('details.advanced').evaluate(element=>element.open)).toBe(false);
 await expect(dialog.locator('.advanced textarea')).toBeHidden();
 for(const label of ['配置名称','模型提供商','模型名称 / Endpoint ID','Base URL','API Key']){
  await expect(dialog.locator('.el-form-item__label').filter({hasText:label}).first()).toBeVisible();
 }
 const defaultPrompt=await dialog.locator('.advanced textarea').inputValue();
 expect(defaultPrompt).toContain('{{labels_json}}');
 expect(defaultPrompt).toContain('{{image_width}}');
 await dialog.locator('summary').filter({hasText:'高级设置'}).click();
 await expect(dialog.locator('.advanced textarea')).toBeVisible();
 await expect(dialog.locator('.advanced')).toContainText('允许变量 labels_json、image_width、image_height、business_instruction、output_schema');
 await expect(dialog.locator('.advanced .provider-help')).toContainText('支持 Chat Completions 或 Responses 兼容服务');
 const field=label=>dialog.locator('.el-form-item').filter({hasText:label}).getByRole('textbox');
 await field('配置名称').fill(longAiModel.name);
 await field('模型名称 / Endpoint ID').fill(longAiModel.model_name);
 await field('Base URL').fill(longAiModel.base_url);
 const savedResponse=page.waitForResponse(response=>response.request().method()==='POST'&&response.url().endsWith('/api/v35/model-configs'));
 await dialog.getByRole('button',{name:'保存配置',exact:true}).click();
 await savedResponse;
 expect(createBody).toMatchObject({name:longAiModel.name,model_name:longAiModel.model_name,base_url:longAiModel.base_url,provider_adapter:'local_openai',coordinate_space:'pixel',coordinate_order:'xyxy',coordinate_origin:'top_left',coordinate_image_space:'original_input',api_protocol:'auto',structured_output:'auto',output_protocol:'json_boxes',request_mode:'openai_vision',annotation_prompt_template:defaultPrompt,enabled:true,default_for_annotation:false});
 await expect(dialog).toBeHidden();
 const modelRow=page.locator('.settings-panel .el-table__row').filter({hasText:longAiModel.name}).first();
 await expect(modelRow).toBeVisible();
 const longBefore=await aiConfigMeasure(page);
 expect(longBefore.documentScrollWidth).toBeLessThanOrEqual(longBefore.innerWidth+1);
 expect(longBefore.tables.length).toBe(2);
 for(const table of longBefore.tables){
  expect(table.scroller.length).toBeGreaterThan(0);
  for(const scroller of table.scroller){expect(scroller.tabIndex).toBe(0);expect(scroller.ariaLabel).toContain('可横向滚动');expect(['auto','scroll']).toContain(scroller.overflowX);}
 }
 await modelRow.getByRole('button',{name:'配置',exact:true}).click();
 dialog=page.getByRole('dialog',{name:'编辑视觉模型配置',exact:true});
 await expect(dialog).toBeVisible();
 await expect(field('配置名称')).toHaveValue(longAiModel.name);
 await expect(field('Base URL')).toHaveValue(longAiModel.base_url);
 expect(await dialog.locator('details.advanced').evaluate(element=>element.open)).toBe(false);
 expect(await dialog.locator('.advanced textarea').inputValue()).toBe(defaultPrompt);
 await dialog.getByRole('button',{name:'取消',exact:true}).click();
 await expect(dialog).toBeHidden();
 await page.screenshot({path:info.outputPath('ai-configuration-long-models-1440x900.png'),animations:'disabled'});

 promptRows=[longAiPrompt];await page.reload();
 await expect(page.getByRole('heading',{name:'通用提示词模板',exact:true})).toBeVisible();
 const promptRow=page.locator('.ai-prompt .el-table__row').filter({hasText:longAiPrompt.name}).first();
 await expect(promptRow).toBeVisible();
 await promptRow.getByRole('button',{name:'编辑',exact:true}).click();
 dialog=page.getByRole('dialog',{name:'编辑模型标注模板',exact:true});
 await expect(dialog).toBeVisible();
 await expect(dialog.locator('textarea')).toHaveValue(longAiPrompt.prompt);
 await dialog.locator('textarea').fill(savedPrompt);
 const preview=page.waitForResponse(response=>response.url().endsWith('/api/v35/prompt-templates/preview')&&response.ok());
 await dialog.getByRole('button',{name:'预览提示词',exact:true}).click();
 await preview;
 await expect(dialog.getByRole('region',{name:'提示词渲染预览'})).toContainText('渲染预览测试：已替换变量');
 expect(previewInput.prompt).toContain(savedPrompt);
 const savedPromptResponse=page.waitForResponse(response=>response.request().method()==='PUT'&&response.url().endsWith('/api/v35/prompt-templates/'+longAiPrompt.id));
 await dialog.getByRole('button',{name:'保存模板',exact:true}).click();
 await savedPromptResponse;
 expect(promptBody.prompt).toContain(savedPrompt);expect(promptBody.labels).toEqual(['person','vehicle','helmet']);
 await expect(dialog).toBeHidden();
 await expect(page.locator('.ai-prompt')).toContainText('已保存模型标注模板');
 const finalMeasure=await aiConfigMeasure(page);
 expect(finalMeasure.documentScrollWidth).toBeLessThanOrEqual(finalMeasure.innerWidth+1);
 await page.screenshot({path:info.outputPath('ai-configuration-long-1440x900.png'),animations:'disabled'});
 writeFileSync(info.outputPath('ai-configuration-1440-layout.json'),JSON.stringify({emptyBefore,emptyAfter,longBefore,finalMeasure,defaultPrompt,createBody,promptBody},null,2));
});

async function checkAiConfigZoom(request,info,zoom){
 test.setTimeout(180_000);
 const created=await request.post('/api/projects',{data:{name:`AI配置真实缩放 ${zoom}`,labels:[]}});expect(created.ok()).toBe(true);
 const projectId=(await created.json()).id,origin=new URL((await request.get('/api/health')).url()).origin;
 const directory=mkdtempSync(join(tmpdir(),'ai-config-real-chrome-zoom-'));let context;
 try{
  context=await chromium.launchPersistentContext(join(directory,'profile'),{channel:'chrome',viewport:{width:1280,height:720}});
  const page=context.pages()[0];const settings=await context.newPage();
  await settings.goto('chrome://settings/appearance',{waitUntil:'domcontentloaded'});
  await settings.evaluate(value=>chrome.settingsPrivate.setDefaultZoom(value),zoom);
  await expect.poll(()=>page.evaluate(()=>devicePixelRatio)).toBe(zoom);
  await expect.poll(async()=>Math.abs(await page.evaluate(()=>innerWidth)-1280/zoom)).toBeLessThan(1);
  await page.route('**/api/v53/bootstrap/snapshot**',async route=>{const url=new URL(route.request().url());url.searchParams.set('preferred_project_id',projectId);await route.fallback({url:url.toString()});});
  let modelRows=[],promptRows=[];
  await page.route('**/api/v35/model-configs',route=>route.request().method()==='GET'?route.fulfill({json:{items:modelRows}}):route.fallback());
  await page.route('**/api/v35/prompt-templates',route=>route.request().method()==='GET'?route.fulfill({json:{items:promptRows}}):route.fallback());
  await page.route('**/api/v35/prompt-templates/preview',route=>route.fulfill({json:{rendered_prompt:'渲染预览测试：已替换变量'}}));
  await page.goto(`${origin}/app/#/projects/${projectId}/ai-configuration`);
  await expect(page.getByRole('heading',{name:'视觉模型管理',exact:true})).toBeVisible({timeout:30000});
  const emptyBefore=await aiConfigMeasure(page);expect(emptyBefore.documentScrollWidth).toBeLessThanOrEqual(emptyBefore.innerWidth+1);
  await page.getByRole('button',{name:'新增视觉模型',exact:true}).click();
  let dialog=page.getByRole('dialog',{name:'新增视觉模型配置',exact:true});await expect(dialog).toBeVisible();
  const emptyAfter=await aiConfigMeasure(page);expect(emptyAfter.documentScrollWidth).toBeLessThanOrEqual(emptyAfter.innerWidth+1);
  await expect(dialog.locator('.advanced textarea')).toBeHidden();
  await dialog.getByRole('button',{name:'取消',exact:true}).click();await expect(dialog).toBeHidden();
  modelRows=[longAiModel];promptRows=[longAiPrompt];await page.reload();
  await expect(page.getByRole('heading',{name:'视觉模型管理',exact:true})).toBeVisible();
  const modelRow=page.locator('.settings-panel .el-table__row').filter({hasText:longAiModel.name}).first();await expect(modelRow).toBeVisible();
  const longBefore=await aiConfigMeasure(page);expect(longBefore.documentScrollWidth).toBeLessThanOrEqual(longBefore.innerWidth+1);expect(longBefore.tables.length).toBe(2);
  for(const table of longBefore.tables)for(const scroller of table.scroller){expect(scroller.tabIndex).toBe(0);expect(scroller.ariaLabel).toContain('可横向滚动');}
  const modelScroller=page.locator('.settings-panel .el-table .el-scrollbar__wrap').first();
  await modelScroller.focus();
  for(let index=0;index<6;index++)await page.keyboard.press('ArrowRight');
  await expect.poll(()=>modelScroller.evaluate(element=>element.scrollLeft)).toBeGreaterThan(0);
  await modelRow.getByRole('button',{name:'配置',exact:true}).click();
  dialog=page.getByRole('dialog',{name:'编辑视觉模型配置',exact:true});await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('button',{name:'取消',exact:true})).toBeInViewport();
  await expect(dialog.getByRole('button',{name:'保存配置',exact:true})).toBeInViewport();
  expect(await dialog.locator('details.advanced').evaluate(element=>element.open)).toBe(false);
  await dialog.locator('summary').filter({hasText:'高级设置'}).click();
  await expect(dialog.locator('.advanced textarea')).toBeVisible();
  await dialog.getByRole('button',{name:'取消',exact:true}).click();await expect(dialog).toBeHidden();
  await page.getByRole('button',{name:'新增视觉模型',exact:true}).click();
  dialog=page.getByRole('dialog',{name:'新增视觉模型配置',exact:true});await expect(dialog).toBeVisible();
  await dialog.locator('summary').filter({hasText:'高级设置'}).click();
  await expect(dialog.locator('.advanced textarea')).toBeVisible();
  const longAfter=await aiConfigMeasure(page);expect(longAfter.documentScrollWidth).toBeLessThanOrEqual(longAfter.innerWidth+1);
  await expect(dialog.getByRole('button',{name:'保存配置',exact:true})).toBeInViewport();
  await page.screenshot({path:info.outputPath(`ai-configuration-long-advanced-${Math.round(zoom*100)}pct-1280x720.png`),animations:'disabled'});
  await dialog.getByRole('button',{name:'取消',exact:true}).click();await expect(dialog).toBeHidden();
  const promptRow=page.locator('.ai-prompt .el-table__row').filter({hasText:longAiPrompt.name}).first();await expect(promptRow).toBeVisible();
  await promptRow.getByRole('button',{name:'编辑',exact:true}).click();
  dialog=page.getByRole('dialog',{name:'编辑模型标注模板',exact:true});await expect(dialog).toBeVisible();
  await dialog.locator('textarea').fill(`${longAiPrompt.prompt} 缩放预览`);
  await dialog.getByRole('button',{name:'预览提示词',exact:true}).click();
  await expect(dialog.getByRole('region',{name:'提示词渲染预览'})).toContainText('已替换变量');
  await expect(dialog.getByRole('button',{name:'保存模板',exact:true})).toBeInViewport();
  const final=await aiConfigMeasure(page);expect(final.documentScrollWidth).toBeLessThanOrEqual(final.innerWidth+1);
  writeFileSync(info.outputPath(`ai-configuration-${Math.round(zoom*100)}pct-geometry.json`),JSON.stringify({zoom,emptyBefore,emptyAfter,longBefore,longAfter,final,dpr:await page.evaluate(()=>devicePixelRatio)},null,2));
  await page.screenshot({path:info.outputPath(`ai-configuration-prompt-preview-${Math.round(zoom*100)}pct-1280x720.png`),animations:'disabled'});
 }finally{await context?.close()}
}

for(const zoom of [1.25,1.5]){
 test(`C AI configuration keeps both tables and dialogs inside the root at real Chrome ${zoom*100} percent zoom`,async({request},info)=>{await checkAiConfigZoom(request,info,zoom)});
}
