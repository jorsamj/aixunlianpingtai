import {expect,test} from '@playwright/test';
import {createHash} from 'node:crypto';
import {readFile} from 'node:fs/promises';
import {resolve} from 'node:path';

test('native mother-model evaluation submits a frozen batch and compares the same image across pages',async({page},info)=>{
  const base='/api/v62/projects/p/mother-model-evaluations';
  // NASA photo of Eileen Collins, public domain. JPEG encoding of scikit-image's
  // test photograph: https://scikit-image.org/docs/stable/api/skimage.data.html#skimage.data.astronaut
  // The captures, model records and boxes below are isolated browser fixtures.
  const photo=await readFile(new URL('./fixtures/mother-model-evaluation-nasa-astronaut.jpg',import.meta.url));
  const variants=await page.evaluate(async jpeg=>{
    const source=new Image();
    source.src=`data:image/jpeg;base64,${jpeg}`;
    await source.decode();
    const canvas=document.createElement('canvas');
    canvas.width=canvas.height=512;
    const context=canvas.getContext('2d')!;
    return [[35,12,425],[60,38,410],[5,70,410]].map(([x,y,size])=>{
      context.drawImage(source,x,y,size,size,0,0,512,512);
      return canvas.toDataURL('image/jpeg',.82).split(',')[1];
    });
  },photo.toString('base64'));
  const specimens=[photo,...variants.map(value=>Buffer.from(value,'base64'))];
  const modelSha='b'.repeat(64);
  const specimenFor=(index:number)=>specimens[index%specimens.length];
  const samples=Array.from({length:25},(_,i)=>{
    const specimen=specimenFor(i);
    return {
      dataset_id:'fixture-dataset',sample_id:`sample-${i+1}`,filename:`巡检样本-${String(i+1).padStart(2,'0')}.jpg`,
      sha256:createHash('sha256').update(specimen).digest('hex'),size_bytes:specimen.length,width:512,height:512,content_type:'image/jpeg',
    };
  });
  const params={imgsz:640,confidence:.25,iou:.7};
  const runs=['Alpha','Beta'].map((label,i)=>({run_id:`run-${i}`,task_id:`run-${i}`,asset_id:`asset-${i}`,label,
    attempt:1,model_sha256:modelSha,status:'succeeded',params,plan_digest:'c'.repeat(64),
    summary:{evidence:{published:true,valid:true,legacy:false,result_digest:'d'.repeat(64)}}}));
  const receipt=()=>({project_id:'p',batch_id:'batch-a',name:'巡检照片 · 测试夹具',mode:'review',state:'accepted',status:'succeeded',
    dataset_id:createBody?.dataset_id,idempotency_key:createBody?.idempotency_key,
    sample_count:samples.length,samples:createBody?.samples,runs,created_at:'2026-12-10T08:00:00Z'});
  const reads:string[]=[];
  const imageReads:string[]=[];
  let activeImages=0,peakImages=0;
  let createBody:Record<string,unknown>|undefined,writes=0;
  await page.route('**/app/**',route=>{
    const name=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',async route=>{
    const request=route.request(),url=new URL(request.url()),path=url.pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'fixture'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
    if(path===base+'/models')return route.fulfill({json:{ok:true,items:runs.map(run=>({asset_id:run.asset_id,label:run.label,sha256:modelSha,nc:2})),
      limits:{img_sizes:[320,640],max_runs:8,defaults:params}}});
    if(path===base&&request.method()==='POST'){
      writes++;
      createBody=request.postDataJSON();
      return route.fulfill({json:{ok:true,batch:receipt(),tasks:runs.map(run=>({task_id:run.task_id,plan_digest:run.plan_digest}))}});
    }
    if(path===base)return route.fulfill({json:{ok:true,items:writes?[receipt()]:[],total:writes,next_cursor:''}});
    if(path===base+'/batch-a')return route.fulfill({json:{ok:true,batch:receipt()}});
    if(path.endsWith('/metric-reports'))return route.fulfill({json:{ok:true,total:1,items:[{report_id:'historical-report'}]}});
    if(path.endsWith('/metric-reports/historical-report'))return route.fulfill({json:{ok:true,report:{
      report_id:'historical-report',evidence_status:'legacy_unverified',gt_sample_count:3,individual_metrics:[],
    }}});
    if(path.includes('/datasets/')&&path.endsWith('/samples')){
      const dataset=url.pathname.split('/').at(-2)!;
      return route.fulfill({json:{ok:true,dataset_id:dataset,accepted:samples.map(row=>({...row,dataset_id:dataset})),rejected:[]}});
    }
    if(path.endsWith('/image')){
      const id=path.split('/').at(-2)!;
      imageReads.push(id);
      peakImages=Math.max(peakImages,++activeImages);
      await new Promise(resolve=>setTimeout(resolve,30));
      try{return await route.fulfill({contentType:'image/jpeg',body:specimenFor(Number(id.split('-')[1])-1)})}
      finally{activeImages--}
    }
    if(path.endsWith('/samples')){
      const run=runs.find(item=>path.includes(item.run_id))!;
      const current=Number(url.searchParams.get('page')),pageSize=Number(url.searchParams.get('page_size'));
      const offset=(current-1)*pageSize;
      reads.push(`${run.run_id}:${current}`);
      return route.fulfill({json:{ok:true,run_id:run.run_id,page:current,page_size:pageSize,total:samples.length,offset,
        has_next:offset+pageSize<samples.length,has_previous:current>1,evidence:{published:true,legacy:false},
        items:samples.slice(offset,offset+pageSize).map(row=>({sample_id:row.sample_id,image_sha256:row.sha256,width:row.width,height:row.height,
          asset_id:run.asset_id,model_sha256:modelSha,params,execution_attempt:1,plan_digest:run.plan_digest,status:'succeeded',
          detection_count:run.run_id==='run-0'?2:0,
          detections:run.run_id==='run-0'?
            [{class_id:0,class_name:'人员',confidence:.95,xyxy:[75,22,420,503]},
             {class_id:1,class_name:'头盔',confidence:.83,xyxy:[310,326,500,499]}]:[]}))}});
    }
    return route.fulfill({status:404,json:{detail:'Unexpected '+path}});
  });
  await page.setViewportSize({width:1440,height:900});
  await page.goto('/app/#/projects/p/quality/mother-model-evaluations');
  await expect(page.locator('#workspace-page-actions .el-button')).toHaveCount(0);
  await expect(page.locator('.mme-bar').getByRole('button',{name:'新建评测',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'新建评测'}).click();
  const dialog=page.getByRole('dialog',{name:'新建母模型评测'});
  await dialog.getByRole('textbox',{name:'批次名称'}).fill('巡检照片 · 测试夹具');
  await dialog.getByLabel('选择诊断图片').setInputFiles(samples.map((row,index)=>({name:row.filename,mimeType:'image/jpeg',buffer:specimenFor(index)})));
  const selectModel=async(index:number,label:string)=>{
    const field=dialog.getByRole('combobox',{name:`母模型 ${index}`});
    await field.press('ArrowDown');
    const choices=await field.getAttribute('aria-controls');
    expect(choices).toBeTruthy();
    await page.locator(`[id="${choices}"]`).getByRole('option',{name:label}).click();
  };
  await selectModel(1,'Alpha');
  await dialog.getByRole('button',{name:'添加运行'}).click();
  await selectModel(2,'Beta');
  await dialog.getByRole('button',{name:'上传并预检'}).click();
  await expect(dialog.getByText('25 张图片已取得上传回执')).toBeVisible();
  await dialog.getByRole('button',{name:'确认创建评测'}).click();
  await expect(page).toHaveURL(/batch=batch-a/);
  await expect(page.getByRole('button',{name:'新建评测',exact:true})).toHaveCount(0);
  expect(createBody?.runs).toMatchObject([{asset_id:'asset-0'},{asset_id:'asset-1'}]);
  expect(createBody?.samples).toHaveLength(25);
  expect(writes).toBe(1);
  const queue=page.getByRole('complementary',{name:'冻结图片队列'});
  await expect(queue.locator('img[src^="blob:"]').nth(2)).toBeVisible();
  await expect(page.getByLabel('标注框预览').getByText('人员 95%',{exact:true})).toBeVisible();
  expect(imageReads).not.toContain('sample-24');
  expect(imageReads.filter(id=>id==='sample-1')).toHaveLength(1);
  expect(peakImages).toBeLessThanOrEqual(2);
  const canvas=page.getByLabel('图片画布');
  const image=page.getByRole('img',{name:samples[0].filename,exact:true});
  const frameSize=await canvas.boundingBox();
  const fitSize=await image.boundingBox();
  expect(fitSize!.height).toBeLessThanOrEqual(frameSize!.height+1);
  expect(fitSize!.width).toBeLessThanOrEqual(frameSize!.width+1);
  for(const [width,height] of [[1440,900],[1366,768],[1920,1080]]){
    await page.setViewportSize({width,height});
    await page.screenshot({path:info.outputPath(`mother-evaluation-result-${width}x${height}.png`),animations:'disabled'});
  }
  await page.setViewportSize({width:1440,height:900});
  await page.getByRole('button',{name:'放大图片'}).click();
  await expect.poll(async()=>(await image.boundingBox())!.width).toBeGreaterThan(fitSize!.width);
  await page.getByRole('button',{name:'适应'}).click();
  await expect.poll(async()=>(await image.boundingBox())!.width).toBeCloseTo(fitSize!.width,0);
  await page.getByRole('button',{name:'下一页图片'}).click();
  await expect(page.getByRole('heading',{name:samples[24].filename})).toBeVisible();
  await expect(page.getByText('2 个检测结果')).toBeVisible();
  await expect(page.getByLabel('标注框预览').getByText('人员 95%',{exact:true})).toBeVisible();
  await page.screenshot({path:info.outputPath('mother-evaluation-result-page2-1440x900.png'),animations:'disabled'});
  await page.getByRole('button',{name:/Beta.*640/}).click();
  await expect(page.getByRole('heading',{name:samples[24].filename})).toBeVisible();
  await expect(page.getByText('无检测结果',{exact:true})).toBeVisible();
  expect(reads).toContain('run-0:2');
  expect(reads).toContain('run-1:2');
  await expect(page.getByRole('img',{name:samples[24].filename,exact:true})).toBeVisible();
  await page.locator('summary').filter({hasText:'历史指标报告'}).click();
  await page.getByRole('button',{name:'historical-report'}).click();
  await expect(page.getByText('历史报告，证据待核验',{exact:false})).toBeVisible();
  await page.setViewportSize({width:390,height:844});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.screenshot({path:info.outputPath('mother-evaluation-result-390x844.png'),animations:'disabled'});
});
