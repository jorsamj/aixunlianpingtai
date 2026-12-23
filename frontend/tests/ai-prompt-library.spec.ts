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
