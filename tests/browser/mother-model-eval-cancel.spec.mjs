import {test,expect} from '@playwright/test';
import {execFileSync} from 'node:child_process';
import {readdirSync} from 'node:fs';
import {join} from 'node:path';
import {tmpdir} from 'node:os';

const seedModel=String.raw`
import hashlib, json, sys
import app
from platform_core import mother_model_assets
data_dir = app.DATA_DIR
source = data_dir / 'models' / 'mmeval-cancel.pt'
source.parent.mkdir(parents=True, exist_ok=True)
source.write_bytes(b'cancel-evaluation-weights' * 256)
digest = hashlib.sha256(source.read_bytes()).hexdigest()
asset = mother_model_assets.initial_asset(data_dir, source, digest, source='upload')
row = mother_model_assets.put_asset(data_dir, {
    'asset_id': asset['asset_id'], 'name': source.name, 'path': str(source.resolve()),
    'size_bytes': source.stat().st_size, 'sha256': digest,
    'validation_status': 'VERIFIED', 'trainable': True,
    'public_mother_eligible': True, 'public_mother_code': '', 'public_mother_detail': '',
    'names': [{'class_id': 0, 'name': 'person'}], 'nc': 1, 'task': 'detect',
    'framework': 'ultralytics', 'architecture': 'yolo11n',
    'verification_method': 'official_release_sha256',
})
print(json.dumps({'asset_id': row['asset_id'], 'sha256': digest}))
`;

test('cancel a pending mother-model evaluation batch through the real UI and keep the original status',async({page,request},info)=>{
  await page.setViewportSize({width:1280,height:720});
  const setup=await request.post('/api/projects',{data:{name:'评测取消隔离',labels:[{code:'person',display_name:'行人'}]}});
  expect(setup.ok()).toBe(true);
  const project=(await setup.json()).id;
  const roots=readdirSync(tmpdir()).filter(name=>name.startsWith('xjalgo-browser-'))
    .map(name=>join(tmpdir(),name)).filter(path=>{
      try{return readdirSync(join(path,'projects')).includes(project)}catch{return false}
    });
  expect(roots.length).toBe(1);
  const seeded=JSON.parse(execFileSync('python',['-c',seedModel],{encoding:'utf8',
    env:{...process.env,MC_TRAIN_DATA_DIR:roots[0],MC_PLATFORM_VERSION:'browser-test',YOLO_CONFIG_DIR:join(roots[0],'ultralytics')}}));
  const buffer=execFileSync('python',['-c',
    "from PIL import Image,ImageDraw; import sys; im=Image.new('RGB',(320,240),'#d8e4ed'); ImageDraw.Draw(im).rectangle((20,30,200,210),fill='#3f6580'); im.save(sys.stdout.buffer,'PNG')"]);
  const upload=await request.post(`/api/v62/projects/${project}/mother-model-evaluations/datasets/ds_cancel/samples`,{multipart:{
    files:{name:'cancel-sample.png',mimeType:'image/png',buffer},
  }});
  expect(upload.ok(),await upload.text()).toBe(true);
  const accepted=(await upload.json()).accepted;
  expect(accepted).toHaveLength(1);
  const created=await request.post(`/api/v62/projects/${project}/mother-model-evaluations`,{data:{
    name:'隔离取消评测',dataset_id:'ds_cancel',categories:['person'],samples:[accepted[0]],
    runs:[{asset_id:seeded.asset_id,imgsz:320}],
  }});
  expect(created.ok(),await created.text()).toBe(true);
  const batch=(await created.json()).batch;
  const run=batch.runs[0];
  expect(run.status).toBe('pending');
  console.log('BATCH',batch.batch_id,'RUN',run.run_id,'TASK',run.task_id);
  await page.goto(`/app/#/projects/${project}/quality/mother-model-evaluations?batch=${batch.batch_id}`);
  const cancelBatch=page.getByRole('button',{name:'取消批次',exact:true});
  await expect(cancelBatch).toBeVisible({timeout:30000});
  const cancelRequest=page.waitForResponse(response=>response.request().method()==='POST'
    &&new URL(response.url()).pathname.endsWith(`/mother-model-evaluations/${batch.batch_id}/cancel`));
  await cancelBatch.click();
  const dialog=page.getByRole('dialog',{name:'确认取消评测',exact:true});
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button',{name:'确认取消',exact:true}).click();
  const cancelled=await cancelRequest;
  expect(cancelled.ok(),await cancelled.text()).toBe(true);
  const receipt=await cancelled.json();
  expect(receipt.ok).toBe(true);
  expect(receipt.cancelled).toBe(1);
  await expect(page.getByText('取消请求已确认，实际状态以运行记录为准。',{exact:true})).toBeVisible();
  const reread=await request.get(`/api/v62/projects/${project}/mother-model-evaluations/${batch.batch_id}`);
  expect(reread.ok(),await reread.text()).toBe(true);
  const after=(await reread.json()).batch;
  expect(['cancelled','cancelling']).toContain(after.runs[0].status);
  // The durable TaskRepository is the original cancellation receipt: the run's
  // task must be CANCELLED, not merely missing from the batch projection.
  const taskState=JSON.parse(execFileSync('python',['-c',[
    'import app, json, sys',
    'task = app.shared_task_repository().get(sys.argv[1])',
    'print(json.dumps({"status": task.status.value if task else None, "attempt": task.attempt if task else None}))',
  ].join('\n'),run.task_id],{encoding:'utf8',env:{...process.env,MC_TRAIN_DATA_DIR:roots[0],MC_PLATFORM_VERSION:'browser-test'}}));
  expect(taskState.status).toBe('CANCELLED');
  // Reload: the server's original status is shown and no second cancel is offered.
  await page.reload();
  await expect(page.getByRole('button',{name:'取消批次',exact:true})).toHaveCount(0);
  await expect(page.getByText(/已取消|取消中/).first()).toBeVisible({timeout:30000});
  await page.screenshot({path:info.outputPath('mother-model-eval-cancelled-1280x720.png'),animations:'disabled'});
});
