import {test,expect} from '@playwright/test';
import {execFileSync} from 'node:child_process';
import {existsSync,readdirSync} from 'node:fs';
import {join} from 'node:path';
import {tmpdir} from 'node:os';

const worker=String.raw`
import app, sys
from platform_core.task_runtime import ArtifactStore, FencedTaskRepository, Scheduler
from platform_core.worker_registry import build_worker_registration
runtime = app.DATA_DIR / 'task_runtime'
repo = FencedTaskRepository(runtime / 'tasks.sqlite3')
artifacts = ArtifactStore(runtime / 'artifacts')
handlers, capabilities = build_worker_registration(app.DATA_DIR, {'materials'})
scheduler = Scheduler(repo, artifacts, 'isolated-browser-cleaning', handlers, capabilities)
assert scheduler.run_once()
task = repo.get(sys.argv[1])
assert task.status.value == 'SUCCEEDED', (task.status.value, task.error)
`;

test('cleaning preflight, worker and keep receipt preserve the browser’s exact selected materials',async({page,request},info)=>{
  await page.setViewportSize({width:1280,height:720});
  const setup=await request.post('/api/projects',{data:{name:'正式清洗隔离范围',labels:[{code:'person'}]}});
  expect(setup.ok()).toBe(true);
  const project=(await setup.json()).id;
  const names=['clean-selected.png','clean-outside.png'];
  const images=[];
  for(const [i,name] of names.entries()){
    const buffer=execFileSync('python',['-c',
      "from PIL import Image,ImageDraw; import sys; i=int(sys.argv[1]); im=Image.new('RGB',(160,120),'#aec4d0'); ImageDraw.Draw(im).rectangle((12+i*20,14,94,98),fill='#bc7c42'); im.save(sys.stdout.buffer,format='PNG')",
      String(i)]);
    const upload=await request.post(`/api/projects/${project}/images`,{multipart:{
      dataset_id:'default',files:{name,mimeType:'image/png',buffer},
    }});
    expect(upload.ok()).toBe(true);
    images.push((await upload.json()).uploaded[0]);
  }
  const roots=readdirSync(tmpdir()).filter(name=>name.startsWith('xjalgo-browser-'))
    .map(name=>join(tmpdir(),name)).filter(path=>existsSync(join(path,'projects',project,'meta.json')));
  expect(roots).toHaveLength(1);
  const base=`/api/v47/projects/${project}/clean-tasks`;
  await page.goto(`/app/#/projects/${project}/ai/cleaning`);
  await page.getByRole('button',{name:'创建自动清洗任务',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'创建自动清洗任务',exact:true});
  await dialog.getByText('选定图片',{exact:true}).click();
  await dialog.getByText(names[0],{exact:true}).click();
  await expect(dialog.getByText('最终匹配 1 张',{exact:true})).toBeVisible();
  const create=page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname===base);
  await dialog.getByRole('button',{name:'开始清洗',exact:true}).click();
  const receipt=await create;
  expect(receipt.ok(),await receipt.text()).toBe(true);
  const task=(await receipt.json()).id;
  expect(receipt.request().postDataJSON().selection_spec.image_ids).toEqual([images[0].id]);
  execFileSync('python',['-c',worker,task],{encoding:'utf8',timeout:30000,
    env:{...process.env,MC_TRAIN_DATA_DIR:roots[0],MC_PLATFORM_VERSION:'browser-test',YOLO_CONFIG_DIR:join(roots[0],'ultralytics')}});
  const result=await request.get(`${base}/${task}/result`);
  expect(result.ok()).toBe(true);
  const scanned=await result.json();
  expect(scanned.task.status).toBe('awaiting_confirmation');
  expect(scanned.result.items.map(row=>row.image_id)).toEqual([images[0].id]);
  await page.getByRole('button',{name:'刷新任务',exact:true}).click();
  const keep=page.getByRole('button',{name:'保留全部并确认',exact:true});
  await expect(keep).toBeVisible();
  const createdTime=page.locator('time').first();
  await expect(createdTime).toHaveText(/^\d{4}\/\d{2}\/\d{2} \d{2}:\d{2}$/);
  await page.screenshot({path:info.outputPath('cleaning-real-worker-review-1280x720.png'),animations:'disabled'});
  const consent=page.waitForEvent('dialog',{predicate:item=>item.type()==='confirm'&&item.message().startsWith('确认保留本次全部素材')});
  const confirmation=page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname===`${base}/${task}/confirm`);
  await Promise.all([keep.click(),consent.then(item=>item.accept())]);
  expect(await (await confirmation).json()).toMatchObject({ok:true,processed_ids:[images[0].id]});
  await expect(page.getByText('已确认清洗，1 张素材进入已处理。',{exact:true})).toBeVisible();
  const materials=await request.get(`/api/v61/projects/${project}/materials`);
  expect(materials.ok()).toBe(true);
  const rows=(await materials.json()).items;
  expect(rows.find(row=>row.id===images[0].id)).toMatchObject({processing_status:'processed',content_sha256:images[0].content_sha256});
  expect(rows.find(row=>row.id===images[1].id)).toMatchObject({processing_status:images[1].processing_status,content_sha256:images[1].content_sha256});
});
