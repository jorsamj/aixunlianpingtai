import {test,expect,type Page} from '@playwright/test';
import {resolve} from 'node:path';

async function assets(page:Page){
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  if(name.includes('..'))throw new Error('unsafe fixture asset');
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.css')?'text/css':name.endsWith('.js')?'text/javascript':'text/html'});
 });
}

const VERSION_ID='a1b2c3d4e5f6'.padEnd(64,'0');
const UPDATED_AT='2026-12-14T03:00:00+00:00';

async function promptLibrary(page:Page){
 await assets(page);
 await page.route('**/api/auth/session',route=>route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}}));
 await page.route('**/api/projects',route=>route.fulfill({json:[{id:'p',name:'隔离项目'}]}));
 await page.route('**/api/v35/model-configs',route=>route.fulfill({json:{items:[
  {id:'vision',name:'视觉模型',enabled:true,model_name:'vision-v1',provider_adapter:'local_openai'},
 ]}}));
 await page.route(/\/api\/v35\/prompt-templates(?:\/.*)?$/,route=>{
  if(route.request().method()==='DELETE'){
   return route.fulfill({status:409,json:{detail:{
    code:'AI_PROMPT_TEMPLATE_REFERENCES_ACTIVE',
    message:'该提示词模板仍被活动中的 AI 标注任务引用',
    solution:'本次未删除模板。请等待相关任务结束。',
   }}});
  }
  return route.fulfill({json:{items:[
   {id:'tpl-1',name:'门岗提示词',version:3,version_id:VERSION_ID,updated_at:UPDATED_AT,
    labels:['person'],framework:'ultralytics',save_format:'yolo',
    prompt:'检测 {{labels_json}} {{output_schema}}'},
  ]}});
 });
}

test('prompt library reads back the real template version and keeps a refused delete visible',async({page})=>{
 await promptLibrary(page);
 await page.goto('/app/#/projects/p/ai-configuration');
 await expect(page.getByRole('heading',{name:'通用提示词模板',exact:true})).toBeVisible();
 const row=page.getByRole('row').filter({hasText:'门岗提示词'});
 await expect(row).toBeVisible();
 // Version readback: number, content-addressed id prefix and last update.
 await expect(row.getByText('v3',{exact:true})).toBeVisible();
 await expect(row.getByText(VERSION_ID.slice(0,10),{exact:true})).toBeVisible();
 await expect(row.getByText(UPDATED_AT,{exact:true})).toBeVisible();
 await expect(row.getByRole('button',{name:'编辑',exact:true})).toBeVisible();
 await expect(row.getByRole('button',{name:'删除',exact:true})).toBeVisible();

 // A template still referenced by an active task is refused by the service;
 // the operator sees the real business message, not a silent success.
 page.once('dialog',dialog=>void dialog.accept());
 const refused=page.waitForResponse(response=>
  response.request().method()==='DELETE'&&new URL(response.url()).pathname==='/api/v35/prompt-templates/tpl-1');
 await row.getByRole('button',{name:'删除',exact:true}).click();
 expect((await refused).status()).toBe(409);
 await expect(page.getByRole('alert').filter({hasText:'该提示词模板仍被活动中的 AI 标注任务引用'})).toBeVisible();
  await expect(row).toBeVisible();
});

test('prompt preview is invalidated by edits and a late old preview response cannot overwrite current inputs',async({page})=>{
 await promptLibrary(page);
 let release!:()=>void;
 const gate=new Promise<void>(resolve=>{release=resolve});
 let posts=0;
 await page.route('**/api/v35/prompt-templates/preview',async route=>{
  posts++;
  if(posts===1)await gate;
  return route.fulfill({json:{rendered_prompt:posts===1?'STALE PERSON PREVIEW':'FRESH VEHICLE PREVIEW'}});
 });
 await page.goto('/app/#/projects/p/ai-configuration');
 await page.getByRole('button',{name:'新增模板',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'新增模型标注模板'});
 const prompt=dialog.getByLabel('提示词',{exact:true});
 const labels=dialog.getByLabel('目标标签（逗号分隔）',{exact:true});
 await prompt.fill('detect person');
 await labels.fill('person');
 await dialog.getByRole('button',{name:'预览提示词',exact:true}).click();
 await expect.poll(()=>posts).toBe(1);
 await expect(dialog.getByRole('button',{name:'预览提示词',exact:true})).toBeDisabled();
 await expect(prompt).toBeDisabled();
 expect(posts).toBe(1);
 release();
 await expect(dialog.getByRole('region',{name:'提示词渲染预览'})).toContainText('STALE PERSON PREVIEW');
 await prompt.fill('detect vehicle');
 await labels.fill('vehicle');
 await expect(dialog.getByRole('region',{name:'提示词渲染预览'})).toHaveCount(0);
 await dialog.getByRole('button',{name:'预览提示词',exact:true}).click();
 await expect(dialog.getByRole('region',{name:'提示词渲染预览'})).toContainText('FRESH VEHICLE PREVIEW');
 await expect(dialog.getByRole('region',{name:'提示词渲染预览'})).not.toContainText('STALE PERSON PREVIEW');
 await prompt.fill('detect person again');
 await expect(dialog.getByRole('region',{name:'提示词渲染预览'})).toHaveCount(0);
 await prompt.fill('detect vehicle');
 await dialog.getByRole('button',{name:'预览提示词',exact:true}).click();
 await expect(dialog.getByRole('region',{name:'提示词渲染预览'})).toContainText('FRESH VEHICLE PREVIEW');
 await labels.fill('person');
 await expect(dialog.getByRole('region',{name:'提示词渲染预览'})).toHaveCount(0);
 expect(posts).toBe(3);
});

async function mutablePromptLibrary(page:Page,state:{items:any[]},mode:{value:'success'|'commit-abort'|'missing-id'|'update-commit-abort'|'delete-commit-abort'}){
 await assets(page);
 await page.route('**/api/auth/session',route=>route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}}));
 await page.route('**/api/projects',route=>route.fulfill({json:[{id:'p',name:'隔离项目'}]}));
 await page.route('**/api/v35/model-configs',route=>route.fulfill({json:{items:[
  {id:'vision',name:'视觉模型',enabled:true,model_name:'vision-v1',provider_adapter:'local_openai'},
 ]}}));
 const counts={gets:0,posts:0,puts:0,deletes:0};
 const base={framework:'common',task_type:'目标检测',labels:['person'],threshold:0.5,save_format:'internal',output_schema:'bbox_json',remark:'',overwrite:false};
 await page.route(/\/api\/v35\/prompt-templates(?:\/.*)?$/,async route=>{
  const request=route.request(),path=new URL(request.url()).pathname,method=request.method();
  if(path==='/api/v35/prompt-templates'&&method==='GET'){
   counts.gets++;return route.fulfill({json:{items:state.items}});
  }
  if(path==='/api/v35/prompt-templates'&&method==='POST'){
   counts.posts++;const body=request.postDataJSON();
   const item={...base,...body,id:'tpl-lost',name:body.name,version:1,version_id:VERSION_ID,updated_at:UPDATED_AT};
   if(mode.value==='commit-abort'){state.items.unshift(item);return route.abort('failed');}
   if(mode.value==='missing-id'){const {id:ignored,...withoutId}=item;return route.fulfill({json:withoutId});}
   delete item.id;item.id='tpl-new';state.items.unshift(item);return route.fulfill({json:item});
  }
  const one=/^\/api\/v35\/prompt-templates\/([^/]+)$/.exec(path);
  if(one&&method==='PUT'){
   counts.puts++;const body=request.postDataJSON(),id=decodeURIComponent(one[1]);
   const index=state.items.findIndex(row=>row.id===id),next={...state.items[index],...body,id,version:(state.items[index]?.version||1)+1,version_id:VERSION_ID,updated_at:UPDATED_AT};
   if(mode.value==='update-commit-abort'){if(index>=0)state.items[index]=next;return route.abort('failed');}
   if(mode.value==='wrong-id'){return route.fulfill({json:{...next,id:'tpl-other'}});}
   if(index>=0)state.items[index]=next;return route.fulfill({json:next});
  }
  if(one&&method==='DELETE'){
   counts.deletes++;const id=decodeURIComponent(one[1]);
   if(mode.value==='delete-commit-abort'){state.items=state.items.filter(row=>row.id!==id);return route.abort('failed');}
   return route.fulfill({status:409,json:{detail:{code:'AI_PROMPT_TEMPLATE_REFERENCES_ACTIVE',message:'该提示词模板仍被活动中的 AI 标注任务引用'}}});
  }
  return route.fulfill({status:404,json:{detail:'unexpected prompt route'}});
 });
 return counts;
}

test('prompt create unknown receipt preserves draft across reload, never auto-claims or resends, and allows an explicit new create',async({page})=>{
 const state={items:[{id:'tpl-1',name:'门岗提示词',version:3,version_id:VERSION_ID,updated_at:UPDATED_AT,labels:['person'],framework:'ultralytics',save_format:'yolo',prompt:'检测 {{labels_json}} {{output_schema}}'}]};
 const mode:{value:'success'|'commit-abort'|'missing-id'|'update-commit-abort'|'delete-commit-abort'}={value:'commit-abort'};
 const counts=await mutablePromptLibrary(page,state,mode);
 await page.goto('/app/#/projects/p/ai-configuration');
 await page.getByRole('button',{name:'新增模板',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'新增模型标注模板'});
 await dialog.getByLabel('模板名称',{exact:true}).fill('未知创建模板');
 await dialog.getByLabel('提示词',{exact:true}).fill('检测烟雾 {{labels_json}} {{output_schema}}');
 await dialog.getByLabel('目标标签（逗号分隔）',{exact:true}).fill('smoke');
 const save=dialog.getByRole('button',{name:'保存模板',exact:true});
 await save.click();
 await expect(page.getByRole('alert').filter({hasText:'保存结果待核验'})).toBeVisible();
 await expect(dialog.getByLabel('模板名称',{exact:true})).toHaveValue('未知创建模板');
 await expect(dialog.getByLabel('提示词',{exact:true})).toHaveValue('检测烟雾 {{labels_json}} {{output_schema}}');
 await expect(save).toBeDisabled();
 await expect(page.getByText('已保存模型标注模板。',{exact:true})).toHaveCount(0);
 expect(counts.posts).toBe(1);
 const pending=await page.evaluate(()=>Object.keys(sessionStorage).filter(key=>key.startsWith('ai-prompt-pending:v1:')).map(key=>JSON.parse(sessionStorage.getItem(key)||'{}')));
 expect(pending).toHaveLength(1);
 expect(pending[0]).toMatchObject({version:1,kind:'create',templateId:'',draft:{name:'未知创建模板',prompt:'检测烟雾 {{labels_json}} {{output_schema}}',labels:['smoke']}});
 await dialog.getByRole('button',{name:'读取最新列表复核',exact:true}).click();
 await expect(dialog.getByText(/提交前未知的新模板\s*1 条/)).toContainText('未知创建模板');
 await expect(save).toBeDisabled();
 await expect(page.getByText('已保存模型标注模板。',{exact:true})).toHaveCount(0);
 expect(counts.posts).toBe(1);
 await page.reload();
 await expect(page.getByRole('dialog',{name:'新增模型标注模板'})).toBeVisible();
 await expect(dialog.getByLabel('模板名称',{exact:true})).toHaveValue('未知创建模板');
 await expect(dialog.getByLabel('目标标签（逗号分隔）',{exact:true})).toHaveValue('smoke');
 await expect(save).toBeDisabled();
 await expect(dialog.getByText(/尚未核验本次创建结果/)).toBeVisible();
 expect(counts.posts).toBe(1);
 const finish=dialog.getByRole('button',{name:'结束待核验',exact:true});
 await expect(finish).toBeDisabled();
 await dialog.getByRole('button',{name:'读取最新列表复核',exact:true}).click();
 await expect(dialog.getByText(/提交前未知的新模板\s*1 条/)).toContainText('未知创建模板');
 await expect(finish).toBeEnabled();
 await expect(page.getByText('已保存模型标注模板。',{exact:true})).toHaveCount(0);
 await finish.click();
 await expect(save).toBeEnabled();
 await expect(dialog.getByText(/已结束待核验，未确认上次创建成功/)).toBeVisible();
 expect(counts.posts).toBe(1);
 expect(await page.evaluate(()=>Object.keys(sessionStorage).filter(key=>key.startsWith('ai-prompt-pending:v1:')))).toEqual([]);
 mode.value='success';
 await save.click();
 await expect(dialog).toBeHidden();
 await expect(page.getByText('已保存模型标注模板。',{exact:true})).toBeVisible();
 expect(counts.posts).toBe(2);
});

test('prompt create success without id is unknown, not success, and edit/delete unknown receipts persist across reloads',async({page})=>{
 const item={id:'tpl-1',name:'门岗提示词',version:3,version_id:VERSION_ID,updated_at:UPDATED_AT,labels:['person'],framework:'ultralytics',save_format:'yolo',prompt:'检测 {{labels_json}} {{output_schema}}'};
 const state={items:[item]};
 const mode:{value:'success'|'commit-abort'|'missing-id'|'update-commit-abort'|'delete-commit-abort'}={value:'missing-id'};
 const counts=await mutablePromptLibrary(page,state,mode);
 await page.goto('/app/#/projects/p/ai-configuration');
 await page.getByRole('button',{name:'新增模板',exact:true}).click();
 let dialog=page.getByRole('dialog',{name:'新增模型标注模板'});
 await dialog.getByLabel('模板名称',{exact:true}).fill('缺ID模板');
 await dialog.getByLabel('提示词',{exact:true}).fill('缺ID响应');
 await dialog.getByRole('button',{name:'保存模板',exact:true}).click();
 await expect(page.getByRole('alert').filter({hasText:'保存结果待核验'})).toBeVisible();
 await expect(page.getByText('已保存模型标注模板。',{exact:true})).toHaveCount(0);
 await expect(dialog.getByRole('button',{name:'保存模板',exact:true})).toBeDisabled();
 expect(counts.posts).toBe(1);
 await page.reload();
 await expect(page.getByRole('dialog',{name:'新增模型标注模板'})).toBeVisible();
 await dialog.getByRole('button',{name:'读取最新列表复核',exact:true}).click();
 await expect(dialog.getByText(/未发现提交前未知的新模板/)).toBeVisible();
 await dialog.getByRole('button',{name:'结束待核验',exact:true}).click();
 await dialog.getByRole('button',{name:'取消',exact:true}).click();
 expect(counts.posts).toBe(1);

 mode.value='update-commit-abort';
 const row=page.getByRole('row').filter({hasText:'门岗提示词'});
 await row.getByRole('button',{name:'编辑',exact:true}).click();
 dialog=page.getByRole('dialog',{name:'编辑模型标注模板'});
 await dialog.getByLabel('提示词',{exact:true}).fill('更新后的门岗提示词 {{labels_json}}');
 await dialog.getByRole('button',{name:'保存模板',exact:true}).click();
 await expect(page.getByRole('alert').filter({hasText:'保存结果待核验'})).toBeVisible();
 await expect(dialog.getByLabel('提示词',{exact:true})).toHaveValue('更新后的门岗提示词 {{labels_json}}');
 await expect(dialog.getByRole('button',{name:'保存模板',exact:true})).toBeDisabled();
 expect(counts.puts).toBe(1);
 expect(state.items[0].prompt).toBe('更新后的门岗提示词 {{labels_json}}');
 await page.reload();
 await expect(page.getByRole('dialog',{name:'编辑模型标注模板'})).toBeVisible();
 await expect(dialog.getByLabel('提示词',{exact:true})).toHaveValue('更新后的门岗提示词 {{labels_json}}');
 await expect(dialog.getByRole('button',{name:'保存模板',exact:true})).toBeDisabled();
 await dialog.getByRole('button',{name:'读取最新列表复核',exact:true}).click();
 await expect(dialog.getByText(/模板 ID tpl-1 当前仍在列表/)).toBeVisible();
 await expect(page.getByText('已保存模型标注模板。',{exact:true})).toHaveCount(0);
 await dialog.getByRole('button',{name:'结束待核验',exact:true}).click();
 await dialog.getByRole('button',{name:'取消',exact:true}).click();
 expect(counts.puts).toBe(1);

 mode.value='delete-commit-abort';
 page.once('dialog',dialog=>void dialog.accept());
 await row.getByRole('button',{name:'删除',exact:true}).click();
 await expect(page.getByRole('alert').filter({hasText:'删除结果待核验'})).toBeVisible();
 await expect(page.getByRole('row').filter({hasText:'门岗提示词'})).toBeVisible();
 expect(counts.deletes).toBe(1);
 expect(state.items).toHaveLength(0);
 await page.reload();
 await expect(page.getByRole('alert').filter({hasText:'删除结果待核验'})).toBeVisible();
 await expect(page.getByRole('row').filter({hasText:'门岗提示词'})).toHaveCount(0);
 await page.getByRole('button',{name:'读取最新列表复核',exact:true}).click();
 await expect(page.getByText(/模板 ID tpl-1 当前不在列表/)).toBeVisible();
 await expect(page.getByRole('button',{name:'结束待核验',exact:true})).toBeEnabled();
 await page.getByRole('button',{name:'结束待核验',exact:true}).click();
 expect(counts.deletes).toBe(1);
 expect(await page.evaluate(()=>Object.keys(sessionStorage).filter(key=>key.startsWith('ai-prompt-pending:v1:')))).toEqual([]);
});
