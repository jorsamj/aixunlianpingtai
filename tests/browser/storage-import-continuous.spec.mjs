import {chromium, test, expect} from '@playwright/test';
import {execFileSync, spawn} from 'node:child_process';
import {mkdtempSync} from 'node:fs';
import {createServer} from 'node:net';
import {tmpdir} from 'node:os';
import {join} from 'node:path';

const workerCode = `from pathlib import Path
import sys
from platform_core.task_runtime import ArtifactStore, Scheduler, TaskKind, TaskRepository
from platform_core.storage.import_tasks import StorageImportHandler
data=Path(sys.argv[1])
root=data/'task_runtime'
scheduler=Scheduler(TaskRepository(root/'tasks.sqlite3'),ArtifactStore(root/'artifacts'),'v4-a39-isolated-worker',
                    {TaskKind.MATERIAL_IMPORT:StorageImportHandler(data)},{'storage.import'})
assert scheduler.run_once()`;

test('isolated storage import preserves recovery, mapped labels and material readback', async ({request}, info) => {
 test.setTimeout(150_000);
 const data=mkdtempSync(join(tmpdir(),'v4-a39-'));
 const socket=createServer();
 await new Promise(resolve=>socket.listen(0,'127.0.0.1',resolve));
 const {port}=socket.address();
 await new Promise(resolve=>socket.close(resolve));
 const origin=`http://127.0.0.1:${port}`;
 const env={...process.env,MC_TRAIN_DATA_DIR:data,MC_PLATFORM_VERSION:'browser-test',MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS:'1'};
 const server=spawn('python',['-m','uvicorn','app:app','--host','127.0.0.1','--port',String(port)],{env,windowsHide:true,stdio:'ignore'});
 let context;
 try{
  await expect.poll(async()=>{try{return (await request.get(origin+'/api/health')).status();}catch{return 0;}},{timeout:30000}).toBe(200);
  const sourceRoot=join(data,'a39-isolated-source');
  execFileSync('python',['-c',`import sys
from pathlib import Path
from PIL import Image
root=Path(sys.argv[1]);(root/'images/train').mkdir(parents=True);(root/'labels/train').mkdir(parents=True)
Image.new('RGB',(96,64),'red').save(root/'images/train/positive.jpg',format='JPEG')
(root/'labels/train/positive.txt').write_text('0 0.5 0.5 0.5 0.5\\n',encoding='utf-8')
(root/'data.yaml').write_text('path: .\\ntrain: images/train\\nnames:\\n  0: flame\\n',encoding='utf-8')`,sourceRoot],{timeout:20000});
  const projectResponse=await request.post(origin+'/api/projects',{data:{name:`V4 A39 隔离连续导入 ${Date.now()}`,labels:[{code:'fire',display_name:'烟火'},{code:'smoke',display_name:'烟雾'}]}});
  expect(projectResponse.ok()).toBe(true);
  const projectId=(await projectResponse.json()).id;
  const sourceId=`a39_${Date.now().toString(36)}`;
  const sourceResponse=await request.post(origin+'/api/v61/storage-sources',{data:{id:sourceId,name:'A39 隔离目录',type:'local',config:{root:sourceRoot},enabled:true}});
  expect(sourceResponse.ok(),await sourceResponse.text()).toBe(true);
  context=await chromium.launchPersistentContext(join(data,'chrome-v4-a39'),{channel:'chrome',viewport:{width:1440,height:900}});
  const page=context.pages()[0]||await context.newPage();
  await page.route('**/api/v53/bootstrap/snapshot**',route=>{
   const url=new URL(route.request().url());url.searchParams.set('preferred_project_id',projectId);return route.continue({url:url.toString()});
  });
  const scanWrites=[],confirmWrites=[],taskReads=[];
  page.on('request',request=>{
   const path=new URL(request.url()).pathname;
   if(request.method()==='POST'&&path.endsWith('/storage-imports/scan'))scanWrites.push(path);
   if(request.method()==='POST'&&/\/storage-imports\/[^/]+\/confirm$/.test(path))confirmWrites.push(path);
   if(request.method()==='GET'&&/\/storage-imports\/[^/]+$/.test(path))taskReads.push(path.split('/').at(-1));
  });
  await page.goto(`${origin}/app/#/projects/${projectId}/storage?section=imports`);
  await expect(page.getByRole('region',{name:'存储导入任务'})).toBeVisible();
  await page.getByRole('button',{name:'开始导入',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'从存储导入素材'});
  await expect(dialog).toBeVisible();
  await dialog.locator('.si-form label').filter({hasText:'存储源'}).locator('.el-select__wrapper').click();
  await page.getByRole('option',{name:/A39 隔离目录/}).click();
  await dialog.locator('.si-form label').filter({hasText:'素材格式'}).locator('.el-select__wrapper').click();
  await page.getByRole('option',{name:'YOLO 标注',exact:true}).click();
  await dialog.locator('label').filter({hasText:'dataset.yaml'}).locator('input').fill('data.yaml');
  const scanned=page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname.endsWith('/storage-imports/scan'));
  await dialog.getByRole('button',{name:'开始扫描',exact:true}).click();
  const scanResponse=await scanned;
  expect(scanResponse.status(),await scanResponse.text()).toBe(202);
  const taskId=(await scanResponse.json()).task_id;
  execFileSync('python',['-c',workerCode,data],{env,timeout:30000,stdio:'pipe'});
  await expect(dialog.locator('.si-facts > div').filter({hasText:'状态'}).locator('dd')).toHaveText('待确认',{timeout:15000});
  const persisted=await page.evaluate(()=>Object.entries(sessionStorage).find(([key])=>key.startsWith('storage-import-recovery:v1:'))?.[1]||'');
  expect(JSON.parse(persisted)).toEqual({version:1,task_id:taskId,scope:{
    taskId,sourceId,prefix:'',recursive:true,format:'yolo',datasetYaml:'data.yaml',
  }});
  expect(scanWrites).toHaveLength(1);expect(confirmWrites).toHaveLength(0);
  await page.screenshot({path:info.outputPath('a39-awaiting-confirmation-1440x900.png'),animations:'disabled'});
  await page.reload();
  await expect(page.getByRole('region',{name:'存储导入任务'})).toBeVisible();
  await expect(page.getByText(`已记录原导入任务 ${taskId}`,{exact:false})).toBeVisible();
  await expect(page.getByRole('button',{name:'查看原导入任务',exact:true})).toBeVisible();
  expect(scanWrites).toHaveLength(1);expect(confirmWrites).toHaveLength(0);
  await page.getByRole('button',{name:'查看原导入任务',exact:true}).click();
  const restored=page.getByRole('dialog',{name:'从存储导入素材'});
  await expect(restored).toBeVisible();
  await expect(restored.locator('.si-recovery-identity')).toContainText(taskId);
  await expect(restored.locator('.si-facts > div').filter({hasText:'状态'}).locator('dd')).toHaveText('待确认',{timeout:10000});
  await expect(restored.locator('label').filter({hasText:'dataset.yaml'}).locator('input')).toHaveValue('data.yaml');
  expect(scanWrites).toHaveLength(1);
  await expect(restored.getByText('外部类别映射',{exact:true})).toBeVisible();
  await expect(restored).toContainText('flame');
  await restored.locator('.si-mapping-row .el-select').click();
  await page.getByRole('option',{name:'fire',exact:true}).click();
  await expect(restored.locator('.si-mapping-row .el-select')).toContainText('fire');
  await restored.locator('.si-quality .el-checkbox').click();
  const confirmResponse=page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname.endsWith(`/storage-imports/${taskId}/confirm`));
  await restored.getByRole('button',{name:'确认建立索引',exact:true}).click();
  expect((await confirmResponse).status()).toBe(202);
  expect(confirmWrites).toHaveLength(1);
  execFileSync('python',['-c',workerCode,data],{env,timeout:30000,stdio:'pipe'});
  await expect(restored.locator('.si-facts > div').filter({hasText:'状态'}).locator('dd')).toHaveText('已完成',{timeout:15000});
  await expect(restored.getByText('素材索引已建立：1 条',{exact:true})).toBeVisible();
  await page.screenshot({path:info.outputPath('a39-import-succeeded-1440x900.png'),animations:'disabled'});
  const materialsLink=restored.getByRole('link',{name:'查看本存储源素材',exact:true});
  await expect(materialsLink).toBeVisible();
  await materialsLink.click();
  await expect(page).toHaveURL(new RegExp(`/materials\\?.*storage_source_id=${sourceId}`));
  const materialCard=page.locator('.material-card').filter({hasText:'positive.jpg'});
  await expect(materialCard).toBeVisible({timeout:15000});
  await expect(materialCard).toContainText('已标注');
  await expect(materialCard).toContainText('1 框');
  const materialPage=await request.get(`${origin}/api/v61/projects/${projectId}/materials`,{params:{reader_view:'true',page:1,page_size:24,storage_source_id:sourceId}});
  expect(materialPage.ok()).toBe(true);
  const materialBody=await materialPage.json();
  expect(materialBody.total).toBe(1);
  const material=materialBody.items[0];
  expect(material).toMatchObject({filename:'positive.jpg',storage_source_id:sourceId,annotation_state:'annotated',box_count:1,labels:['fire']});
  const annotation=await (await request.get(`${origin}/api/projects/${projectId}/annotations/${material.id}`)).json();
  expect(annotation.annotation).toMatchObject({annotation_state:'annotated',annotation_scope:['fire']});
  expect(annotation.boxes).toHaveLength(1);
  expect(annotation.boxes[0].label).toBe('fire');
  await page.screenshot({path:info.outputPath('a39-material-readback-1440x900.png'),animations:'disabled'});
  expect(scanWrites).toHaveLength(1);expect(confirmWrites).toHaveLength(1);
  expect(taskReads).toContain(taskId);
  info.annotations.push({type:'runtime-evidence',description:'real isolated uvicorn + real SQLite TaskRepository/MaterialRepository/AnnotationRepository + real storage import worker and real Chrome; no production storage or data touched'});
 }finally{
  await context?.close();
  server.kill();
 }
});
