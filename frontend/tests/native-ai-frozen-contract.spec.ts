import {test,expect} from '@playwright/test';
import {resolve} from 'node:path';

const actorKey='["local","operator"]';
const legacyFrozen={selection_ref:'legacy-ref',count:2,repository_revision:7};
const baseState={projectId:'p',actorKey,imageIds:[],exclusions:['b']};

async function installStaticApp(page:any){
  await page.route('**/app/**',route=>{
    const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',name),
      contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
  });
}

async function setFrozenHistory(page:any,frozen:unknown,state=baseState){
  await page.goto('/app/#/projects/p/materials?create=1&material_scope=frozen');
  await page.evaluate(({frozen,state})=>{
    history.replaceState({...history.state,aiCreateSelection:{...state,frozen}},
      '');
  },{frozen,state});
  await page.reload();
}

test('trusted legacy v60 frozen scope restores with exclusions and submits the original v60 contract',async({page})=>{
  await installStaticApp(page);
  let summaries=[],memberships=[],tasks=[],v61Calls=0;
  const rows=[{id:'a',filename:'a.jpg',width:32,height:32,annotation_state:'annotated'},
    {id:'b',filename:'b.jpg',width:32,height:32,annotation_state:'annotated'}];
  await page.route('**/api/**',route=>{
    const url=new URL(route.request().url()),path=url.pathname,method=route.request().method();
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'operator'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'Legacy project'}]});
    if(path.endsWith('/model-configs'))return route.fulfill({json:{items:[{id:'legacy-model',name:'旧版视觉模型',default_for_annotation:true,provider_type:'local_openai',provider_adapter:'local_openai'}]}});
    if(path.endsWith('/prompt-templates'))return route.fulfill({json:{items:[]}});
    if(path.endsWith('/labels'))return route.fulfill({json:{items:[{code:'fire',class_id:0,display_name:'明火'}]}});
    if(path.endsWith('/materials'))return route.fulfill({json:{ok:true,project_id:'p',page:1,page_size:48,total:2,total_pages:1,has_next:false,repository_revision:7,items:rows}});
    if(path.includes('/materials/')&&/\/(content|thumbnail)$/.test(path))return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"/>'});
    if(path.endsWith('/annotation-selections/summary')){
      const body=route.request().postDataJSON();summaries.push(body);
      expect(body).toEqual({image_ids:[],previous_ref:'legacy-ref',excluded_image_ids:['b']});
      return route.fulfill({json:{count:1,repository_revision:7,state_counts:{annotated:1}}});
    }
    if(path.endsWith('/annotation-selections/membership')){
      const body=route.request().postDataJSON();memberships.push(body);
      expect(body.selection_ref).toBe('legacy-ref');
      expect(body.image_ids.every((id:string)=>id==='a'||id==='b')).toBe(true);
      return route.fulfill({json:{items:body.image_ids}});
    }
    if(path.startsWith('/api/v61/')&&path.includes('/annotation-selections')){v61Calls++;return route.fulfill({status:404,json:{detail:'v60 only'}})}
    if(path.endsWith('/annotation-tasks')&&method==='POST'){
      const body=route.request().postDataJSON();tasks.push(body);
      return route.fulfill({status:202,json:{id:'legacy-task',project_id:'p'}});
    }
    return route.fulfill({json:{ok:true,items:[]}});
  });
  await setFrozenHistory(page,legacyFrozen);
  const dialog=page.getByRole('dialog',{name:'创建 AI 自动标注任务',exact:true});
  await expect(dialog).toBeVisible();
  await expect(dialog.getByText('已继承素材库冻结范围及排除项。查询只改变浏览范围。',{exact:true})).toBeVisible();
  await expect(dialog.locator('.create-scope-summary')).toContainText('已选 1 张');
  await expect(dialog.locator('.create-scope-summary')).toContainText('已排除 1 张');
  await expect(dialog.locator('.create-scope-summary')).toContainText('已冻结基线 2 张');
  await expect(dialog.locator('article').filter({hasText:'a.jpg'}).getByRole('checkbox')).toBeChecked();
  await expect(dialog.locator('article').filter({hasText:'b.jpg'}).getByRole('checkbox')).not.toBeChecked();
  expect(memberships.length).toBeGreaterThan(0);
  await page.getByText('模型与配置',{exact:true}).click();
  await page.getByRole('radio',{name:'旧版视觉模型',exact:true}).click();
  await page.getByRole('button',{name:'明火 fire',exact:true}).click();
  await dialog.getByRole('button',{name:'下一步',exact:true}).click();
  await expect(dialog.getByRole('button',{name:'确认创建任务',exact:true})).toBeVisible();
  await expect(dialog.locator('.confirmation-counts')).toContainText('已标注 1 张');
  expect(summaries).toHaveLength(1);
  const created=page.waitForRequest(request=>request.method()==='POST'
    &&new URL(request.url()).pathname==='/api/v60/projects/p/annotation-tasks');
  await dialog.getByRole('button',{name:'确认创建任务',exact:true}).click();
  const packet=(await created).postDataJSON();
  expect(packet.selection_ref).toBe('legacy-ref');
  expect(packet.excluded_image_ids).toEqual(['b']);
  expect(packet.image_ids).toEqual([]);
  expect(packet.model_config_id).toBe('legacy-model');
  await expect.poll(()=>tasks.length).toBe(1);
  expect(v61Calls).toBe(0);
  await expect(page).toHaveURL(/\/ai\/tasks\?created=legacy-task/);
});

test('legacy frozen scope with wrong actor or project history state stays fail-closed',async({page})=>{
  await installStaticApp(page);
  let summaries=0,v61Posts=0;
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'operator'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'Legacy project'}]});
    if(path.endsWith('/model-configs'))return route.fulfill({json:{items:[]}});
    if(path.endsWith('/prompt-templates')||path.endsWith('/labels'))return route.fulfill({json:{items:[]}});
    if(path.endsWith('/materials'))return route.fulfill({json:{ok:true,project_id:'p',page:1,page_size:48,total:2,total_pages:1,has_next:false,repository_revision:7,items:[]}});
    if(path.endsWith('/annotation-selections/summary')){summaries++;return route.fulfill({json:{count:1,repository_revision:7,state_counts:{annotated:1}}})}
    if(path.includes('/annotation-selections')&&route.request().method()==='POST'){v61Posts++;return route.fulfill({status:409,json:{detail:'unexpected'}})}
    return route.fulfill({json:{ok:true,items:[]}});
  });
  await setFrozenHistory(page,legacyFrozen,{...baseState,actorKey:'["local","another-user"]'});
  await expect(page.getByRole('alert').filter({hasText:'无法读取原已选范围'})).toBeVisible();
  await expect(page.locator('.create-scope-summary')).toHaveCount(0);
  expect(summaries).toBe(0);
  expect(v61Posts).toBe(0);

  await page.goto('/app/#/projects/p/materials?create=1&material_scope=frozen');
  await page.evaluate(({frozen,actorKey})=>{
    history.replaceState({...history.state,aiCreateSelection:{projectId:'other-project',actorKey,imageIds:[],exclusions:['b'],frozen}},
      '');
  },{frozen:legacyFrozen,actorKey});
  await page.reload();
  await expect(page.getByRole('alert').filter({hasText:'无法读取原已选范围'})).toBeVisible();
  await expect(page.locator('.create-scope-summary')).toHaveCount(0);
  expect(summaries).toBe(0);
  expect(v61Posts).toBe(0);
});
