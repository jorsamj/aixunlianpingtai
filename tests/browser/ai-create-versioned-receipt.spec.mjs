import {test,expect} from '@playwright/test';
import {execFileSync} from 'node:child_process';
import {existsSync,readdirSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';

const media=String.raw`
import io, sys
from PIL import Image, ImageDraw
image=Image.new('RGB',(128,96),'#b7cedc')
draw=ImageDraw.Draw(image)
start=int(sys.argv[1])
draw.rectangle((start,16,start+22,71),fill='#ecab58')
draw.line((3,81,124,81),fill='white',width=3)
data=io.BytesIO()
image.save(data,format='PNG')
sys.stdout.buffer.write(data.getvalue())
`;

test('AI creates one formal task from two frozen scopes and retains the template snapshot after a lost response',async({page,request},info)=>{
  await page.setViewportSize({width:1280,height:720});
  const marker=String(Date.now()).slice(-6);
  const modelName=`R18 隔离门岗视觉配置 ${marker}`;
  const templateName=`门岗反光衣正式审核模板 ${marker}`;
  const taskName=`跨来源首轮审核 ${marker}`;
  const setup=await request.post('/api/projects',{data:{name:taskName,labels:[{code:'person',display_name:'行人'}]}});
  expect(setup.ok()).toBe(true);
  const project=(await setup.json()).id;
  const base=`/api/v60/projects/${project}`;
  const createdModel=await request.post('/api/v35/model-configs',{data:{
    name:modelName,provider_type:'local_openai',provider_adapter:'local_openai',model_kind:'vlm',
    base_url:'http://fixture.invalid',model_name:'fixture',enabled:true,
  }});
  expect(createdModel.ok(),await createdModel.text()).toBe(true);
  const modelId=(await createdModel.json()).id;
  const receive=(method,pathname)=>page.waitForResponse(response=>
    response.request().method()===method&&new URL(response.url()).pathname===pathname);
  const configuration=`/app/#/projects/${project}/ai-configuration`;
  await page.goto(configuration);
  const catalog=page.locator('.ai-prompt');
  const field=(dialog,label)=>dialog.locator('.el-form-item').filter({hasText:label}).getByRole('textbox');
  const saveTemplate=async(open,first)=>{
    await open.click();
    const dialog=page.getByRole('dialog',{name:first?'新增模型标注模板':'编辑模型标注模板',exact:true});
    if(first){
      await field(dialog,'模板名称').fill(templateName);
      await field(dialog,'目标标签（逗号分隔）').fill('person');
    }
    await dialog.locator('textarea').first().fill(`门岗模板 ${first?'第一版':'第二版'} {{labels_json}} {{output_schema}}`);
    const result=receive(first?'POST':'PUT',first?'/api/v35/prompt-templates':`/api/v35/prompt-templates/${initial.id}`);
    await dialog.getByRole('button',{name:'保存模板',exact:true}).click();
    const saved=await result;
    expect(saved.ok(),await saved.text()).toBe(true);
    await expect(dialog).toBeHidden();
    return saved.json();
  };
  const initial=await saveTemplate(catalog.getByRole('button',{name:'新增模板',exact:true}),true);
  expect(initial.version).toBe(1);
  const images={};
  for(const [offset,name] of [[16,'source-a'],[43,'source-b'],[69,'reference']]){
    const upload=await request.post(`/api/projects/${project}/images`,{multipart:{
      dataset_id:'default',files:{name:`${name}.png`,mimeType:'image/png',buffer:execFileSync('python',['-c',media,String(offset)])},
    }});
    expect(upload.ok()).toBe(true);
    images[name]=(await upload.json()).uploaded[0];
  }
  const reference=images.reference;
  const gt=await request.post(`/api/projects/${project}/annotations/${reference.id}`,{data:{
    boxes:[{class_id:0,label:'person',x1:69,y1:16,x2:91,y2:71}],annotation_state:'annotated',
    reviewed_label_codes:['person'],expected_version:reference.annotation_version,source_content_sha256:reference.content_sha256,
  }});
  expect(gt.ok(),await gt.text()).toBe(true);
  await page.goto(`/app/#/projects/${project}/ai/create`);
  const filtering=page.getByRole('region',{name:'待标注素材范围'});
  const find=async name=>{
    await filtering.getByRole('textbox',{name:'图片名称'}).fill(name);
    await filtering.getByRole('button',{name:'查询素材',exact:true}).click();
    await expect(filtering.getByText(`${name}.png`,{exact:true})).toBeVisible();
    await expect(filtering.getByRole('checkbox',{name:`${name}.png`,exact:true})).toBeEnabled();
  };
  await find('source-a');
  await filtering.getByRole('button',{name:'冻结全部筛选结果',exact:true}).click();
  await expect(filtering.getByRole('status').filter({hasText:/已选 1 张/})).toBeVisible();
  await expect(filtering.getByRole('status').filter({hasText:/已冻结基线 1 张/})).toBeVisible();
  await find('source-b');
  await filtering.getByRole('button',{name:'选本页',exact:true}).click();
  await expect(filtering.getByRole('status').filter({hasText:/已选 2 张/})).toBeVisible();
  await expect(filtering.getByRole('status').filter({hasText:/已明确追加 1 张/})).toBeVisible();
  await find('reference');
  await filtering.getByRole('button',{name:'设为参考',exact:true}).click();
  await page.getByRole('button',{name:/模型与配置/}).click();
  await page.getByRole('radio',{name:modelName,exact:true}).click();
  await page.locator('.el-select__wrapper').filter({has:page.getByRole('combobox',{name:'提示词模板',exact:true})}).click();
  await page.getByRole('option',{name:`${templateName} · v1`,exact:true}).click();
  await page.getByRole('textbox',{name:'任务名称',exact:true}).fill(taskName);
  await page.getByText('提示词和业务要求',{exact:true}).click();
  const override='只识别门岗地面人员。{{labels_json}} {{output_schema}}';
  await page.getByRole('textbox',{name:'提示词覆盖',exact:true}).fill(override);
  await page.getByRole('button',{name:'渲染提示词',exact:true}).click();
  await expect(page.locator('.rendered-prompt')).toContainText('只识别门岗地面人员');
  await page.getByRole('button',{name:'下一步',exact:true}).click();
  await expect(page.getByRole('button',{name:'确认创建任务',exact:true})).toBeVisible({timeout:30000});
  const confirmedSummary=page.locator('.ai-create-dialog .create-summary');
  const confirmedFooter=page.locator('.ai-create-dialog .create-footer-scope');
  await expect(confirmedFooter).toHaveText('已选范围：已核对 2 张');
  await expect(confirmedSummary).not.toContainText('已选素材');
  await expect(confirmedSummary).not.toContainText('已核对素材');
  await expect(confirmedSummary).not.toContainText('已选标签 1 个');
  await expect(confirmedSummary.getByText('已选标签（1）',{exact:true})).toHaveCount(1);
  const confirmedFacts=await confirmedSummary.locator('.readonly-facts').first().evaluate(node=>{
    const pairs={};
    for(const label of node.querySelectorAll('dt'))pairs[label.textContent.trim()]=label.nextElementSibling?.textContent.trim()||'';
    return pairs;
  });
  const scopeDetailFacts=await confirmedSummary.locator('.technical-evidence .readonly-facts').evaluate(node=>{
    const pairs={};
    for(const label of node.querySelectorAll('dt'))pairs[label.textContent.trim()]=label.nextElementSibling?.textContent.trim()||'';
    return pairs;
  });
  expect(confirmedFacts['已明确追加数量']).toBe('1');
  expect(scopeDetailFacts['原冻结基线数量']).toBe('1');
  let writes=0,packet,accepted;
  await page.route(`**${base}/annotation-tasks`,async route=>{
    if(route.request().method()!=='POST')return route.continue();
    writes++;
    packet=route.request().postDataJSON();
    const response=await route.fetch();
    expect(response.status(),await response.text()).toBe(202);
    accepted=await response.json();
    await route.abort('failed');
  });
  await page.getByRole('button',{name:'确认创建任务',exact:true}).click();
  await expect(page.getByText('创建结果待核验',{exact:true})).toBeVisible();
  const pendingSummary = page.locator('.ai-create-dialog .create-summary');
  await expect(pendingSummary).toContainText('已选素材');
  await expect(pendingSummary).toContainText('已核对素材');
  await expect(pendingSummary).toContainText('已明确追加数量');
  await expect(pendingSummary.getByText('已选标签（1）',{exact:true})).toHaveCount(1);
  await expect(pendingSummary).not.toContainText('已选标签 1 个');
  const pendingFooter = page.locator('.ai-create-dialog .create-footer-scope');
  await expect(pendingFooter).toContainText('已选 2 张');
  await expect(pendingFooter).toContainText('已冻结 2 张（服务端回执）');
  await expect(pendingFooter).not.toContainText('已核对 2 张');
  await expect(page.getByText('请核对原请求回执。',{exact:true})).toHaveCount(1);
  await expect(page.getByText('核对本次任务',{exact:true})).toHaveCount(0);
  await expect.poll(()=>accepted?.id).toBeTruthy();
  await page.screenshot({path:info.outputPath('ai-create-original-receipt-1280x720.png'),animations:'disabled'});
  await page.reload();
  const original=receive('GET',`${base}/annotation-tasks/by-request/${packet.request_id}`);
  await page.getByRole('button',{name:'核对原请求',exact:true}).click();
  expect((await(await original).json()).id).toBe(accepted.id);
  await expect(page).toHaveURL(/\/ai\/tasks\?created=/);
  expect(writes).toBe(1);
  const list=await request.get(base+'/annotation-tasks');
  expect((await list.json()).items.map(task=>task.id)).toEqual([accepted.id]);
  expect(packet).toMatchObject({model_config_id:modelId,prompt_template_id:initial.id,prompt_override:override,reference_image_ids:[reference.id]});
  expect(packet.selection_ref).toBeTruthy();
  await page.goto(configuration);
  const edited=await saveTemplate(catalog.getByRole('row').filter({hasText:templateName}).getByRole('button',{name:'编辑'}),false);
  expect(edited.version).toBe(2);
  expect(edited.version_id).not.toBe(initial.version_id);
  const roots=readdirSync(tmpdir()).filter(name=>name.startsWith('xjalgo-browser-'))
    .map(name=>join(tmpdir(),name)).filter(path=>existsSync(join(path,'projects',project,'meta.json')));
  expect(roots).toHaveLength(1);
  const frozen=JSON.parse(execFileSync('python',['-c',
    "import app,json,sys; r=app.shared_task_repository().get(sys.argv[1]); f=app.shared_task_artifacts().read_json(r.task_id,r.payload_ref); print(json.dumps({k:f[k] for k in ('image_ids','reference_image_ids','prompt_template_snapshot','effective_prompt_template','prompt_source')}))",
    accepted.id],{encoding:'utf8',env:{...process.env,MC_TRAIN_DATA_DIR:roots[0],MC_PLATFORM_VERSION:'browser-test',YOLO_CONFIG_DIR:join(roots[0],'ultralytics')}}));
  expect(frozen.image_ids.sort()).toEqual([images['source-a'].id,images['source-b'].id].sort());
  expect(frozen.reference_image_ids).toEqual([reference.id]);
  expect(frozen.prompt_template_snapshot.version_id).toBe(initial.version_id);
  expect(frozen.effective_prompt_template).toBe(override);
  expect(frozen.prompt_source).toBe('task_override');
});
