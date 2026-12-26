import {test,expect} from '@playwright/test';
import {execFileSync} from 'node:child_process';
import {readdirSync} from 'node:fs';
import {join} from 'node:path';
import {tmpdir} from 'node:os';

// G12.2: a task-level partial success must surface the failed member with its
// real reason while the succeeded candidate remains reviewable and can be
// committed independently.
test('AI review shows a partial-success task and commits only the succeeded candidate',async({page,request},info)=>{
  await page.setViewportSize({width:1280,height:720});
  // The shared isolated server may have another active project than the
  // bootstrap default after earlier tests; bind the seed to the project the
  // Legacy review page actually resolves from its own state.
  await page.goto('/');
  const activeProject=()=>page.evaluate(()=>typeof state==='undefined'?null:state.project?.id||null);
  await expect.poll(activeProject,{timeout:30000}).not.toBeNull();
  const project=await activeProject();
  await request.post(`/api/projects/${project}/labels`,{data:{label:'fire',display_name:'明火'}});
  const buffer=execFileSync('python',['-c',
    "from PIL import Image,ImageDraw; import sys; im=Image.new('RGB',(640,480),'#dde5ed'); ImageDraw.Draw(im).rectangle((40,50,400,430),fill='#c05030'); im.save(sys.stdout.buffer,'JPEG')"]);
  const upload=await request.post(`/api/projects/${project}/images`,{multipart:{
    dataset_id:'default',files:{name:'partial-mixed.jpg',mimeType:'image/jpeg',buffer},
  }});
  expect(upload.ok(),await upload.text()).toBe(true);
  const image=(await upload.json()).uploaded[0];
  const roots=readdirSync(tmpdir()).filter(name=>name.startsWith('xjalgo-browser-'))
    .map(name=>join(tmpdir(),name)).filter(path=>{
      try{return readdirSync(join(path,'projects')).includes(project)}catch{return false}
    });
  expect(roots.length).toBe(1);
  const task='browser-review-partial';
  const seed=String.raw`
import app, sys
from platform_core.task_runtime import TaskRecord, TaskKind, TaskStatus
from platform_core.annotation_candidates import CandidateStore
project, task, image, sha = sys.argv[1:]
r=app.shared_task_repository();art=app.shared_task_artifacts()
art.atomic_write_json(task,'request.json',{'image_ids':[image],'labels':['fire']})
r.create(TaskRecord.new(task,project,TaskKind.AI_ANNOTATION,'request.json','isolated-partial'))
s=CandidateStore(art,task_id=task);s.initialize(labels=['fire'],total_images=2)
s.append_items([
 {'image_id':image,'status':'success','boxes':[{'id':'box-a','label':'fire','x1':40,'y1':50,'x2':400,'y2':430}],'width':640,'height':480,'source_content_sha256':sha},
 {'image_id':'missing-image','status':'failed','boxes':[],'error':'隔离部分失败原因','error_code':'MODEL_REQUEST_CONTRACT_INVALID','error_stage':'model_request','http_status':422,'request_id':'isolated-partial','attempt_count':1,'retry_suggestion':'检查query字段'},
])
l=r.claim_next('fixture',{TaskKind.AI_ANNOTATION},set());r.finish(l.task.task_id,l.lease_token,TaskStatus.AWAITING_CONFIRMATION,'candidates/manifest.json')
print('SEEDED')
`;
  const seeded=execFileSync('python',['-c',seed,project,task,image.id,image.content_sha256],{encoding:'utf8',
    env:{...process.env,MC_TRAIN_DATA_DIR:roots[0],MC_PLATFORM_VERSION:'browser-test'}});
  expect(seeded.trim()).toBe('SEEDED');
  const taskCheck=await request.get(`/api/v60/projects/${project}/annotation-tasks/${task}`);
  expect(taskCheck.ok(),await taskCheck.text()).toBe(true);
  await page.goto(`/#ai-review/${task}`);
  await expect(page.getByText('待处理 1 张',{exact:false})).toBeVisible({timeout:30000});
  await expect(page.getByText('处理失败',{exact:true})).toBeVisible();
  await expect(page.getByText('隔离部分失败原因',{exact:true})).toBeVisible();
  await expect(page.locator('.ai66-candidate-card')).toHaveCount(2);
  await page.screenshot({path:info.outputPath('ai-review-partial-1280x720.png'),animations:'disabled'});
  page.on('dialog',dialog=>dialog.accept());
  await page.locator('.ai66-candidate-card').filter({hasText:'partial-mixed.jpg'}).locator('.ai-review-select').check();
  await expect(page.locator('#ai60ApproveSelected')).toContainText('确认入库已选 1 张');
  await page.locator('#ai60ApproveSelected').click();
  await expect(page.locator('#ai60ReviewSummary')).toContainText('已正式入库 1 张',{timeout:30000});
  const base=`/api/v60/projects/${project}/annotation-tasks/${task}`;
  const candidates=await (await request.get(base+'/candidates')).json();
  const committed=candidates.items.filter(item=>item.gt_committed);
  expect(committed).toHaveLength(1);
  expect(committed[0].image_id).toBe(image.id);
  const failed=candidates.items.find(item=>item.image_id==='missing-image');
  expect(failed.status).toBe('failed');
  // The failed member is not a reviewable candidate; finish the batch so the
  // durable task status records the partial outcome.
  await page.locator('details.ai-review-more > summary').click();
  const completion=page.waitForResponse(response=>response.request().method()==='POST'
    &&response.url().includes(`/annotation-tasks/${task}`)&&!response.url().includes('/candidates'));
  await page.getByRole('button',{name:'结束整批并拒绝其余未决候选',exact:true}).click();
  const completed=await completion;
  expect(completed.ok(),await completed.text()).toBe(true);
  // Finishing the batch queues the durable review commit; run the real
  // annotation worker so the task reaches its authoritative final status.
  execFileSync('python',['task_worker.py','--data-dir',roots[0],'--roles','annotation','--once'],{encoding:'utf8',timeout:60000,
    env:{...process.env,MC_TRAIN_DATA_DIR:roots[0],MC_PLATFORM_VERSION:'browser-test'}});
  const baseDetail=()=>request.get(base).then(response=>response.json());
  await expect.poll(async()=>(await baseDetail()).status,{timeout:30000}).toBe('PARTIAL_SUCCESS');
  const detail=await baseDetail();
  expect(detail.summary.gt_committed).toBe(1);
  expect(detail.summary.failed).toBe(1);
  await page.screenshot({path:info.outputPath('ai-review-partial-committed-1280x720.png'),animations:'disabled'});
});
