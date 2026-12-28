import {test,expect} from '@playwright/test';
import {execFileSync} from 'node:child_process';
import {mkdtempSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {chromium} from 'playwright';

// Objective PC layout matrix: the page itself must never overflow horizontally,
// the application sidebar must stay reachable, and collapsing/expanding the
// sidebar must not push content out of the viewport. Visual quality is reviewed
// separately; this gate only protects verifiable geometry.
test('PC layout matrix keeps every primary route inside the viewport',async({page,request},info)=>{
  test.setTimeout(360000);
  const setup=await request.post('/api/projects',{data:{name:'PC布局矩阵',labels:[{code:'person'}]}});
  expect(setup.ok()).toBe(true);
  const project=(await setup.json()).id;
  for(const [i,name] of ['matrix-a.png','matrix-b.png'].entries()){
    const buffer=execFileSync('python',['-c',
      "from PIL import Image,ImageDraw; import sys; i=int(sys.argv[1]); im=Image.new('RGB',(320,240),'#d8e4ed'); ImageDraw.Draw(im).rectangle((10+i*20,20,200,200),fill='#3f6580'); im.save(sys.stdout.buffer,'PNG')",
      String(i)]);
    await request.post(`/api/projects/${project}/images`,{multipart:{dataset_id:'default',files:{name,mimeType:'image/png',buffer}}});
  }
  const algorithm=await request.post(`/api/v12/projects/${project}/algorithms`,{data:{name:'PC布局算法',algorithm_type:'yolo_ultralytics'}});
  expect(algorithm.ok(),await algorithm.text()).toBe(true);
  const routes=['overview','quality','algorithms','training/tasks','materials','ai/cleaning','labels','nodes/environments','migration-center','training-presets','storage','changlian-data'];
  const ready={
    overview:'.overview', quality:'.quality-centre', algorithms:'.algorithm-library',
    'training/tasks':'.training-tasks', materials:'.material-library', 'ai/cleaning':'.cleaning',
    labels:'.label-tabs', 'nodes/environments':'.training-environments',
    'migration-center':'.migration-center', 'training-presets':'.preset-page',
    storage:'section[aria-label="存储管理"]', 'changlian-data':'.cloud-browser',
  };
  const viewports=[[1280,720],[1366,768],[1440,900],[1920,1080]];
  for(const [width,height] of viewports){
    await page.setViewportSize({width,height});
    for(const route of routes){
      await page.goto(`/app/#/projects/${project}/${route}`);
      await page.evaluate(()=>window.scrollTo(0,0));
      // A route-owned ready marker, not a fixed sleep, is the page-loaded evidence.
      await expect(page.locator(ready[route])).toBeVisible({timeout:20000});
      const geometry=await page.evaluate(()=>{
        const width=window.innerWidth;
        const overflow=document.documentElement.scrollWidth-width;
        const main=document.querySelector('main');
        const mainRight=main?Math.round(main.getBoundingClientRect().right):null;
        const sidebar=document.querySelector('[aria-label="应用侧栏"]');
        const sidebarBox=sidebar?sidebar.getBoundingClientRect():null;
        return {
          overflow, mainRight,
          sidebarVisible:!!sidebarBox&&sidebarBox.width>0&&sidebarBox.height>0,
          sidebarInside:sidebarBox?sidebarBox.left>=-1&&sidebarBox.right<=width+1:false,
        };
      });
      expect(geometry.overflow,`${route} ${width}x${height} page overflow`).toBeLessThanOrEqual(1);
      expect(geometry.mainRight,`${route} ${width}x${height} main right`).toBeLessThanOrEqual(width+1);
      expect(geometry.sidebarVisible,`${route} ${width}x${height} sidebar visible`).toBe(true);
      expect(geometry.sidebarInside,`${route} ${width}x${height} sidebar inside viewport`).toBe(true);
      // Verify both sidebar states on every primary route, not only training.
      const expand=page.getByRole('button',{name:'展开菜单',exact:true});
      if(await expand.isVisible().catch(()=>false))await expand.click();
      const collapse=page.getByRole('button',{name:'收起菜单',exact:true});
      await expect(collapse).toBeVisible({timeout:10000});
      await collapse.click();
      const collapsedLayout=await page.evaluate(()=>{
        const width=window.innerWidth,main=document.querySelector('main');
        const sidebar=document.querySelector('[aria-label="应用侧栏"]')?.getBoundingClientRect();
        return {overflow:document.documentElement.scrollWidth-width,
          mainRight:main?Math.round(main.getBoundingClientRect().right):null,
          sidebarInside:sidebar?sidebar.left>=-1&&sidebar.right<=width+1:false};
      });
      expect(collapsedLayout.overflow,`${route} ${width}x${height} collapsed overflow`).toBeLessThanOrEqual(1);
      expect(collapsedLayout.mainRight,`${route} ${width}x${height} collapsed main`).toBeLessThanOrEqual(width+1);
      expect(collapsedLayout.sidebarInside,`${route} ${width}x${height} collapsed sidebar`).toBe(true);
      await page.getByRole('button',{name:'展开菜单',exact:true}).click();
    }
    // R21.2: the real training-create dialog must stay horizontally centered,
    // inside the viewport and never exceed its width at every PC size.
    await page.goto(`/app/#/projects/${project}/training/tasks`);
    await page.evaluate(()=>window.scrollTo(0,0));
    await page.getByRole('button',{name:'新建训练',exact:true}).click();
    const createDialog=page.getByRole('dialog',{name:'创建训练任务',exact:true});
    await createDialog.getByRole('button',{name:/PC布局算法/}).click();
    await expect(createDialog.getByRole('heading',{name:'数据与模型',exact:true})).toBeVisible({timeout:30000});
    await expect(createDialog.locator('.el-skeleton')).toHaveCount(0,{timeout:30000});
    await expect(createDialog.getByRole('heading',{name:'模型与训练资源',exact:true})).toBeVisible();
    await expect(createDialog.getByRole('heading',{name:'Train / Val / Test',exact:true})).toBeVisible();
    await expect(createDialog.locator('.training-layout')).toBeVisible();
    const createBox=await createDialog.boundingBox();
    expect(createBox).not.toBeNull();
    expect(Math.abs(createBox.x+createBox.width/2-width/2)).toBeLessThanOrEqual(2);
    expect(createBox.x).toBeGreaterThanOrEqual(0);
    expect(createBox.x+createBox.width).toBeLessThanOrEqual(width+1);
    expect(createBox.y).toBeGreaterThanOrEqual(0);
    expect(createBox.y+createBox.height).toBeLessThanOrEqual(height+1);
    // The fixed footer must stay reachable without losing the dialog body.
    const createCancel=createDialog.getByRole('button',{name:'取消',exact:true});
    await expect(createCancel).toBeInViewport();
    await page.screenshot({path:info.outputPath(`pc-create-dialog-${width}x${height}.png`),animations:'disabled'});
    await createDialog.locator('.el-dialog__headerbtn').click();
    await expect(createDialog).toBeHidden();
    await expect(page.getByRole('button',{name:'新建训练',exact:true})).toBeFocused();
    await page.reload();
    // Both sidebar states keep the same geometry contract; a missing desktop
    // collapse control is a failure, never a silently skipped check.
    await page.goto(`/app/#/projects/${project}/training/tasks`);
    await expect(page.locator('main')).not.toHaveAttribute('aria-busy','true',{timeout:30000});
    const collapse=page.getByRole('button',{name:'收起菜单',exact:true});
    await expect(collapse).toBeVisible({timeout:30000});
    await collapse.click();
    const collapsed=await page.evaluate(()=>document.documentElement.scrollWidth-window.innerWidth);
    expect(collapsed,`collapsed ${width}x${height}`).toBeLessThanOrEqual(1);
    await expect(page.getByRole('button',{name:'展开菜单',exact:true})).toBeVisible();
    await page.getByRole('button',{name:'展开菜单',exact:true}).click();
    const expanded=await page.evaluate(()=>document.documentElement.scrollWidth-window.innerWidth);
    expect(expanded,`expanded ${width}x${height}`).toBeLessThanOrEqual(1);
    await page.screenshot({path:info.outputPath(`pc-layout-${width}x${height}.png`),animations:'disabled'});
  }
});

test('real Chrome 125 and 150 percent zoom keeps key router-owned desktop pages usable',async({request},info)=>{
  test.setTimeout(240000);
  const setup=await request.post('/api/projects',{data:{name:'PC真实缩放矩阵',labels:[{code:'person'}]}});
  expect(setup.ok()).toBe(true);
  const project=(await setup.json()).id;
  for(const [i,name] of ['zoom-a.png','zoom-b.png'].entries()){
    const buffer=execFileSync('python',['-c',
      "from PIL import Image,ImageDraw; import sys; i=int(sys.argv[1]); im=Image.new('RGB',(320,240),'#d8e4ed'); ImageDraw.Draw(im).rectangle((10+i*20,20,200,200),fill='#3f6580'); im.save(sys.stdout.buffer,'PNG')",
      String(i)]);
    await request.post(`/api/projects/${project}/images`,{multipart:{dataset_id:'default',files:{name,mimeType:'image/png',buffer}}});
  }
  const algorithm=await request.post(`/api/v12/projects/${project}/algorithms`,{data:{name:'PC缩放算法',algorithm_type:'yolo_ultralytics'}});
  expect(algorithm.ok(),await algorithm.text()).toBe(true);
  const health=await request.get('/api/health');
  const origin=new URL(health.url()).origin;
  const directory=mkdtempSync(join(tmpdir(),'pc-zoom-'));
  let context;
  try{
    context=await chromium.launchPersistentContext(join(directory,'chrome-pc-zoom'),{
      channel:'chrome',viewport:{width:1280,height:720},
    });
    const page=context.pages()[0];
    const settings=await context.newPage();
    await settings.goto('chrome://settings/appearance',{waitUntil:'domcontentloaded'});
    const routes=[
      ['overview','.overview'],['quality','.quality-centre'],['algorithms','.algorithm-library'],
      ['training/tasks','.training-tasks'],['materials','.material-library'],
      ['ai/cleaning','.cleaning'],['labels','.label-tabs'],
      ['storage','section[aria-label="存储管理"]'],['nodes/environments','.training-environments'],
      ['migration-center','.migration-center'],['training-presets','.preset-page'],['changlian-data','.cloud-browser'],
      ['materials/zip','.zip-native'],['ai/tasks','.ai-tasks'],['materials/annotate','.formal-workbench'],
      ['quality/mother-model-evaluations','.mme'],['video-tasks','.video-workspace'],
    ];
    for(const zoom of [1.25,1.5]){
      await settings.evaluate(value=>chrome.settingsPrivate.setDefaultZoom(value),zoom);
      await expect.poll(()=>page.evaluate(()=>devicePixelRatio)).toBe(zoom);
      await expect.poll(async()=>Math.abs(await page.evaluate(()=>innerWidth)-1280/zoom)).toBeLessThan(1);
      for(const [route,ready] of routes){
        await page.goto(`${origin}/app/#/projects/${project}/${route}`);
        await expect(page.locator(ready)).toBeVisible({timeout:30000});
        const geometry=await page.evaluate(()=>({
          overflow:document.documentElement.scrollWidth-window.innerWidth,
          mainRight:Math.round(document.querySelector('main')?.getBoundingClientRect().right||0),
          width:window.innerWidth,
        }));
        expect(geometry.overflow,`${route} zoom ${zoom*100} overflow`).toBeLessThanOrEqual(1);
        expect(geometry.mainRight,`${route} zoom ${zoom*100} main right`).toBeLessThanOrEqual(geometry.width+1);
        await page.screenshot({path:info.outputPath(`pc-zoom-${route.replaceAll('/','-')}-1280x720-zoom-${zoom*100}.png`),animations:'disabled'});
        if(!['materials/annotate','materials/zip'].includes(route)){
          const expand=page.getByRole('button',{name:'展开菜单',exact:true});
          if(await expand.isVisible().catch(()=>false))await expand.click();
          const collapse=page.getByRole('button',{name:'收起菜单',exact:true});
          await expect(collapse).toBeVisible({timeout:10000});
          await collapse.click();
          expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+1),`${route} zoom ${zoom*100} collapsed overflow`).toBe(true);
          await page.getByRole('button',{name:'展开菜单',exact:true}).click();
        }
      }
      await page.goto(`${origin}/app/#/projects/${project}/training/tasks`);
      await page.getByRole('button',{name:'新建训练',exact:true}).click();
      const create=page.getByRole('dialog',{name:'创建训练任务',exact:true});
      await create.getByRole('button',{name:/PC缩放算法/}).click();
      await expect(create.getByRole('heading',{name:'数据与模型',exact:true})).toBeVisible({timeout:30000});
      // The step heading is present while the real form is still loading. Wait for
      // the Skeleton to disappear and for both real business sections before
      // judging geometry or taking the screenshot.
      await expect(create.locator('.el-skeleton')).toHaveCount(0,{timeout:30000});
      await expect(create.getByRole('heading',{name:'模型与训练资源',exact:true})).toBeVisible();
      await expect(create.getByRole('heading',{name:'Train / Val / Test',exact:true})).toBeVisible();
      await expect(create.locator('.training-layout')).toBeVisible();
      const dialogBody=create.locator('.creation-scroll');
      const body=await dialogBody.evaluate(element=>({
        overflowY:getComputedStyle(element).overflowY,
        horizontal:element.scrollWidth-element.clientWidth,
        scrollHeight:element.scrollHeight,
        clientHeight:element.clientHeight,
      }));
      expect(body.overflowY,'training step content must own internal scrolling').toBe('auto');
      expect(body.horizontal,'create dialog body horizontal overflow').toBeLessThanOrEqual(1);
      await dialogBody.evaluate(element=>{element.scrollTop=element.scrollHeight});
      const createCancel=create.getByRole('button',{name:'取消',exact:true});
      const createNext=create.getByRole('button',{name:'下一步',exact:true});
      await expect(createCancel).toBeInViewport();
      await expect(createNext).toBeInViewport();
      await page.screenshot({path:info.outputPath(`pc-create-dialog-actions-1280x720-zoom-${zoom*100}.png`),animations:'disabled'});
      await dialogBody.evaluate(element=>{element.scrollTop=0});
      const box=await create.boundingBox();
      const innerWidth=await page.evaluate(()=>window.innerWidth);
      expect(box).not.toBeNull();
      expect(box.x,`create zoom ${zoom*100} left`).toBeGreaterThanOrEqual(-1);
      expect(box.x+box.width,`create zoom ${zoom*100} right`).toBeLessThanOrEqual(innerWidth+1);
      expect(box.y,`create zoom ${zoom*100} top`).toBeGreaterThanOrEqual(-1);
      await page.screenshot({path:info.outputPath(`pc-create-dialog-1280x720-zoom-${zoom*100}.png`),animations:'disabled'});
      const stepHeading=create.locator('.creation-step-heading');
      await createNext.click();
      await expect(stepHeading).toHaveText('训练方案');
      await expect(stepHeading).toBeFocused();
      await expect(create.getByRole('heading',{name:'训练模式与设备',exact:true})).toBeVisible();
      await create.getByRole('button',{name:'下一步',exact:true}).click();
      await expect(stepHeading).toHaveText('确认创建');
      await expect(stepHeading).toBeFocused();
      await expect(create.getByText('本次训练基座',{exact:true})).toBeVisible();
      if(zoom===1.5){
        await dialogBody.evaluate(element=>{element.scrollTop=0});
        await page.screenshot({path:info.outputPath('pc-create-dialog-step3-1280x720-zoom-150.png'),animations:'disabled'});
      }
      await create.locator('.el-dialog__headerbtn').click();
      await expect(create).toBeHidden();
      await expect(page.getByRole('button',{name:'新建训练',exact:true})).toBeFocused();
    }
    await settings.evaluate(()=>chrome.settingsPrivate.setDefaultZoom(1));
    await expect.poll(()=>page.evaluate(()=>devicePixelRatio)).toBe(1);
    await settings.close();
  }finally{
    await context?.close();
  }
});

test('real Chrome 150 percent valid training configuration shows selected mother model resource and annotated materials',async({request},info)=>{
  test.setTimeout(240000);
  const setup=await request.post('/api/projects',{data:{name:'PC真实缩放合法训练创建',labels:[{code:'person'}]}});
  expect(setup.ok()).toBe(true);
  const project=(await setup.json()).id;
  const images=[];
  for(const [i,name] of ['valid-a.png','valid-b.png'].entries()){
    const buffer=execFileSync('python',['-c',
      "from PIL import Image,ImageDraw; import sys; i=int(sys.argv[1]); im=Image.new('RGB',(320,240),'#d8e4ed'); ImageDraw.Draw(im).rectangle((10+i*20,20,200,200),fill='#3f6580'); im.save(sys.stdout.buffer,'PNG')",
      String(i)]);
    const upload=await request.post(`/api/projects/${project}/images`,{multipart:{dataset_id:'default',files:{name,mimeType:'image/png',buffer}}});
    expect(upload.ok()).toBeTruthy();
    images.push((await upload.json()).uploaded[0]);
  }
  for(const image of images){
    const annotation=await request.post(`/api/projects/${project}/annotations/${image.id}`,{data:{boxes:[{
      class_id:0,label:'person',x1:20,y1:20,x2:180,y2:180,
    }],annotation_state:'annotated',reviewed_label_codes:['person'],
      expected_version:image.annotation_version,source_content_sha256:image.content_sha256}});
    expect(annotation.ok(),await annotation.text()).toBeTruthy();
  }
  const ready=await request.post(`/api/v52/projects/${project}/images/mark-ready`,{data:{image_ids:images.map(row=>row.id)}});
  expect(ready.ok(),await ready.text()).toBeTruthy();
  const algorithm=await request.post(`/api/v12/projects/${project}/algorithms`,{data:{
    name:'PC缩放合法训练算法',algorithm_type:'yolo_ultralytics',
  }});
  expect(algorithm.ok(),await algorithm.text()).toBe(true);
  const origin=new URL((await request.get('/api/health')).url()).origin;
  const directory=mkdtempSync(join(tmpdir(),'pc-zoom-valid-'));
  let context;
  let creates=0;
  try{
    context=await chromium.launchPersistentContext(join(directory,'chrome-pc-valid'),{
      channel:'chrome',viewport:{width:1280,height:720},
    });
    const page=context.pages()[0];
    const settings=await context.newPage();
    await settings.goto('chrome://settings/appearance',{waitUntil:'domcontentloaded'});
    await settings.evaluate(value=>chrome.settingsPrivate.setDefaultZoom(value),1.5);
    await expect.poll(()=>page.evaluate(()=>devicePixelRatio)).toBe(1.5);
    await page.route('**/api/training_options**',route=>route.fulfill({json:{targets:[{
      id:'valid-cpu',name:'合规CPU资源',type:'local',framework:'ultralytics',status:'ready',
      environment_status:'AVAILABLE',
      algorithms:[{key:'yolo_detect',name:'Detect',base_model:'pc-mother-a.pt',default_epochs:3,default_imgsz:640,default_batch:2}],
      base_models:[
        {value:'pc-mother-a.pt',name:'合法母模型甲',model_status:'FOUND',trainable:true,public_mother_eligible:true,
          source:'upload',framework:'ultralytics',nc:1,names:['person'],validation_status:'VERIFIED',
          verification_method:'official_release_sha256'},
        {value:'pc-mother-b.pt',name:'合法母模型乙',model_status:'FOUND',trainable:true,public_mother_eligible:true,
          source:'upload',framework:'ultralytics',nc:1,names:['person'],validation_status:'VERIFIED',
          verification_method:'official_release_sha256'},
      ],
    }]}}));
    await page.route('**/api/system/recommendation',route=>route.fulfill({json:{
      device:'cpu',batch:2,workers:0,precision:'auto',safe_batch_max:32,
    }}));
    await page.route('**/api/v62/training-devices',route=>route.fulfill({json:{
      recommended:'cpu',options:[{id:'cpu',label:'CPU',available:true}],
    }}));
    await page.route(`**/api/v62/projects/${project}/training-materials/compatibility`,route=>route.fulfill({json:{
      compatible:true,issue_count:0,issue_counts:{},items:[],material_revision:1,annotation_revision:1,
      filtered_count:0,next_cursor:null,
    }}));
    await page.route('**/api/v62/projects/*/algorithms/*/transfer-plan',route=>route.fulfill({json:{
      ok:true,preview:{
        resolved_strategy:'mapped_transfer',requested_strategy:'auto',explanation:'',
        mapped_class_count:0,new_class_count:1,plan_digest:'pc-valid-fixture-plan',
        source:{label:'合法母模型乙',asset_id:'pc-mother-b.pt',nc:1},target:{nc:1},
        classes:[{target_class_id:0,target_code:'person',target_output_name:'person',source_class_id:null,
          source_name:null,status:'newly_initialized',decision:'unmatched'}],
        source_classes:[{class_id:0,name:'person'}],
      },
    }}));
    await page.route(`**/api/v12/projects/${project}/train/start`,route=>{creates+=1;return route.fulfill({
      status:409,json:{detail:'隔离测试禁止真实训练提交'},
    })});
    await page.goto(`${origin}/app/#/projects/${project}/training/tasks`);
    await expect(page.locator('.training-tasks')).toBeVisible({timeout:30000});
    await page.getByRole('button',{name:'新建训练',exact:true}).click();
    const create=page.getByRole('dialog',{name:'创建训练任务',exact:true});
    await create.getByRole('button',{name:/PC缩放合法训练算法/}).click();
    await expect(create.getByRole('heading',{name:'数据与模型',exact:true})).toBeVisible({timeout:30000});
    await expect(create.locator('.el-skeleton')).toHaveCount(0,{timeout:30000});
    await expect(create.getByRole('heading',{name:'模型与训练资源',exact:true})).toBeVisible();
    await expect(create.getByRole('heading',{name:'Train / Val / Test',exact:true})).toBeVisible();
    // Choose a ready training resource, then a real public mother model.
    const resource=create.locator('.el-form-item').filter({hasText:'训练资源'}).getByRole('combobox');
    await resource.press('ArrowDown');
    await page.getByRole('option',{name:'合规CPU资源',exact:true}).click();
    const mother=create.locator('.el-form-item').filter({hasText:'母模型'}).getByRole('combobox');
    await mother.press('ArrowDown');
    await page.getByRole('option',{name:/合法母模型乙/}).click();
    // Select the real annotated, ready material through the existing picker.
    await create.getByRole('button',{name:/选择训练素材/}).click();
    const picker=page.getByRole('dialog',{name:'选择训练素材',exact:true});
    await expect(picker).toBeVisible();
    await expect(picker).toContainText('valid-a.png');
    await picker.getByRole('button',{name:'选择本页',exact:true}).click();
    await expect(picker).toContainText('已选 2 张');
    await picker.getByRole('button',{name:'确认选择',exact:true}).click();
    await expect(picker).toBeHidden();
    const label=create.getByRole('checkbox',{name:'person',exact:true}).locator('xpath=ancestor::label[1]');
    await expect(label).toBeVisible();
    await label.click();
    const summary=create.getByRole('complementary',{name:'训练摘要'});
    await expect(summary).toContainText('合法母模型乙');
    await expect(summary).toContainText('合规CPU资源');
    await expect(summary).toContainText('已选训练素材');
    await expect(summary).toContainText('2 张');
    await expect(summary).toContainText('正式 GT 标签');
    await expect(summary).toContainText('1 项');
    const body=create.locator('.creation-scroll');
    const metrics=await body.evaluate(element=>({
      overflowY:getComputedStyle(element).overflowY,
      scrollHeight:element.scrollHeight,clientHeight:element.clientHeight,
      horizontal:element.scrollWidth-element.clientWidth,
    }));
    expect(metrics.overflowY,'training step content must own internal scrolling').toBe('auto');
    expect(metrics.scrollHeight,'valid create dialog must really scroll at 150 percent').toBeGreaterThan(metrics.clientHeight);
    expect(metrics.horizontal).toBeLessThanOrEqual(1);
    await body.evaluate(element=>{element.scrollTop=element.scrollHeight});
    const cancel=create.getByRole('button',{name:'取消',exact:true});
    const next=create.getByRole('button',{name:'下一步',exact:true});
    await expect(cancel).toBeInViewport();
    await expect(next).toBeInViewport();
    await page.screenshot({path:info.outputPath('pc-create-dialog-valid-actions-1280x720-zoom-150.png'),animations:'disabled'});
    await body.evaluate(element=>{element.scrollTop=0});
    await page.screenshot({path:info.outputPath('pc-create-dialog-valid-1280x720-zoom-150.png'),animations:'disabled'});
    await next.click();
    await expect(create.locator('.creation-step-heading')).toHaveText('训练方案');
    await create.getByRole('button',{name:'下一步',exact:true}).click();
    await expect(create.locator('.creation-step-heading')).toHaveText('确认创建');
    await expect(create.getByText('本次训练基座',{exact:true})).toBeVisible();
    await expect(summary).toContainText('合法母模型乙');
    await expect(summary).toContainText('合规CPU资源');
    await expect(summary).toContainText('2 张');
    await body.evaluate(element=>{element.scrollTop=0});
    await page.screenshot({path:info.outputPath('pc-create-dialog-valid-confirm-1280x720-zoom-150.png'),animations:'disabled'});
    expect(creates).toBe(0);
    await settings.evaluate(()=>chrome.settingsPrivate.setDefaultZoom(1));
    await expect.poll(()=>page.evaluate(()=>devicePixelRatio)).toBe(1);
    await settings.close();
  }finally{
    await context?.close();
  }
});
