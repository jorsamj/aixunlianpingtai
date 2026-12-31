import {expect,test} from '@playwright/test';
import {writeFile} from 'node:fs/promises';

const viewports=[
  {width:1366,height:768},
  {width:1440,height:900},
  {width:1920,height:1080},
];
const examples=[
  {name:'装配线零件外观缺陷检测',industry:'工业质检',algorithm_type:'yolo_ultralytics',remark:'复核输送线上零件的划痕、缺口与装配位置，支持不同工位的图像采集。'},
  {name:'作业区安全帽与反光衣识别',industry:'安全生产',algorithm_type:'yolo_ultralytics',remark:'夜班场景先复核低照度、反光和人员遮挡条件。'},
  {name:'分拣工位包装完整性检查',industry:'仓储物流',algorithm_type:'yolo_ultralytics',remark:'识别外箱破损与缺件，兼顾跨班次和相机角度变化。'},
];
const longName='视觉复核·装配线多相机螺栓与封签位置核验并分工位记录跨班次遮挡异常与读码失败样本';

test('capture nonempty algorithm libraries from the same isolated project',async({browser,request},info)=>{
  const stage=process.env.MC_VUE_ALGORITHM_STAGE||'candidate';
  expect(['before','candidate']).toContain(stage);
  const projectResponse=await request.post('/api/projects',{data:{name:'算法库产品视觉对照',labels:[{code:'part',display_name:'零件'}]}});
  expect(projectResponse.ok()).toBe(true);
  const {id}=await projectResponse.json();
  const projectPath=encodeURIComponent(id);
  const algorithmApi=`/api/v12/projects/${projectPath}/algorithms`;
  const algorithmPath=`/app/#/projects/${projectPath}/algorithms`;
  async function register(data){
    const response=await request.post(algorithmApi,{data});
    expect(response.ok()).toBe(true);
    const {algorithm}=await response.json();
    expect(algorithm).toMatchObject({id:expect.any(String),name:data.name,industry:data.industry});
    return algorithm.id;
  }
  const registered=[];
  for(const data of examples)registered.push(await register(data));
  expect(new Set(registered).size).toBe(examples.length);
  const context=await browser.newContext({deviceScaleFactor:1,viewport:viewports[1]});
  const legacy=await context.newPage();
  const vue=await context.newPage();
  await legacy.route('**/api/v53/bootstrap/snapshot**',route=>{
    const url=new URL(route.request().url());
    url.searchParams.set('preferred_project_id',id);
    return route.continue({url:url.toString()});
  });
  await legacy.goto('/');
  await expect.poll(()=>legacy.evaluate(()=>typeof state!=='undefined'&&state.uiReady&&state.project?.id)).toBe(id);
  await legacy.locator('[data-nav-page="算法列表"]').click();
  await expect(legacy.locator('#title')).toHaveText('算法库');
  await vue.goto(algorithmPath);
  await expect(vue.getByRole('heading',{name:'算法库',exact:true}).first()).toBeVisible();
  const measured={};
  for(const [source,page,cardSelector] of [
    ['legacy',legacy,'.alg428-card'],
    [`vue-${stage}`,vue,'.algorithm-card'],
  ]){
    const cards=page.locator(cardSelector);
    await expect(cards).toHaveCount(examples.length);
    for(const algorithm of examples){
      const card=cards.filter({hasText:algorithm.name});
      await expect(card).toBeVisible();
      await expect(card).toContainText(algorithm.industry);
      if(source==='vue-candidate'){
        await expect(card).toContainText('YOLO / Ultralytics');
        await expect(card).toContainText('尚未训练');
        await expect(card).toContainText('暂无指标');
      }
    }
    measured[source]={};
    for(const viewport of viewports){
      const dimensions=`${viewport.width}x${viewport.height}`;
      await page.setViewportSize(viewport);
      await page.mouse.move(viewport.width-5,viewport.height-5);
      const result=await cards.evaluateAll(nodes=>({
        scale:visualViewport.scale,dpr:devicePixelRatio,windowWidth:innerWidth,
        viewportWidth:document.documentElement.scrollWidth,
        cards:nodes.map(node=>{
          const bounds=node.getBoundingClientRect(),style=getComputedStyle(node);
          return {x:bounds.x,y:bounds.y,width:bounds.width,height:bounds.height,
            background:style.backgroundColor,border:style.border,corner:style.borderRadius,shadow:style.boxShadow};
        }),
      }));
      expect(result).toMatchObject({scale:1,dpr:1,windowWidth:viewport.width});
      expect(result.viewportWidth).toBeLessThanOrEqual(viewport.width);
      measured[source][dimensions]=result;
      await page.screenshot({path:info.outputPath(`algorithm-library-${source}-${dimensions}.png`),animations:'disabled'});
    }
    await page.setViewportSize(viewports[1]);
    const hovered=cards.filter({hasText:examples[0].name});
    const normalBounds=await hovered.boundingBox();
    await hovered.hover();
    await page.screenshot({path:info.outputPath(`algorithm-library-${source}-1440x900-hover.png`),animations:'disabled'});
    measured[source].hover=await hovered.evaluate(node=>{
      const style=getComputedStyle(node);
      const bounds=node.getBoundingClientRect();
      return {height:bounds.height,bounds:{x:bounds.x,y:bounds.y,width:bounds.width,height:bounds.height},
        border:style.border,shadow:style.boxShadow,transform:style.transform};
    });
    expect(measured[source].hover.bounds.height).toBe(normalBounds.height);
  }
  if(stage==='candidate'){
    const controls=vue.locator('.algorithm-filters');
    const evidenceCards=vue.locator('.algorithm-card');
    const referenceCard=evidenceCards.first();
    const ordinaryControls=[
      ['primary',vue.getByRole('button',{name:'新增算法',exact:true})],
      ['secondary',controls.getByRole('button',{name:'查询',exact:true})],
      ['soft-training',referenceCard.getByRole('link',{name:'训练',exact:true})],
      ['ghost',controls.getByRole('button',{name:'重置',exact:true})],
    ];
    const capture=async(width,height,suffix)=>{
      await vue.screenshot({path:info.outputPath(`algorithm-library-vue-candidate-${width}x${height}-${suffix}.png`),animations:'disabled'});
    };
    await expect(vue.getByRole('heading',{name:'算法库',exact:true})).toHaveCount(1);
    await expect(referenceCard.locator('[data-tone=ready]')).toHaveText('可训练');
    await expect(referenceCard.locator('[data-tone=pending]')).toHaveText('尚未训练');
    await expect(referenceCard.locator('footer').getByRole('button')).toHaveCount(1);
    await expect(referenceCard.locator('footer').getByRole('link')).toHaveCount(1);
    await expect(referenceCard.getByRole('link',{name:'训练',exact:true})).toHaveAttribute('href',/training\/create\?algorithm=/);
    await expect(referenceCard.getByText('算法报告',{exact:true})).toHaveCount(0);
    await expect(referenceCard.getByText('详情与版本',{exact:true})).toHaveCount(0);
    const interactionStates={};
    for(const {width,height} of viewports){
      const dimension=`${width}x${height}`;
      const typeSelector=controls.getByRole('combobox',{name:'算法类型',exact:true});
      await vue.setViewportSize({width,height});
      await vue.mouse.move(width-5,height-5);
      const normal=await referenceCard.evaluate(node=>{
        const box=node.getBoundingClientRect(),style=getComputedStyle(node);
        return {top:box.top,height:box.height,border:style.border,shadow:style.boxShadow};
      });
      await referenceCard.hover({position:{x:12,y:12}});
      await capture(width,height,'card-hover');
      const hovered=await referenceCard.evaluate(node=>{
        const box=node.getBoundingClientRect(),style=getComputedStyle(node);
        return {top:box.top,height:box.height,border:style.border,shadow:style.boxShadow};
      });
      expect.soft(hovered.top,`${dimension} card hover elevation`).toBeCloseTo(normal.top-2,0);
      expect(hovered.height).toEqual(normal.height);
      expect.soft(hovered.border,`${dimension} card hover border`).not.toBe(normal.border);
      expect.soft(hovered.shadow,`${dimension} card hover shadow`).not.toBe(normal.shadow);
      interactionStates[dimension]={normal,hovered,controls:{}};
      for(const [role,control] of ordinaryControls){
        const controlStyles=()=>control.evaluate(node=>{
          const style=getComputedStyle(node);
          return {background:style.backgroundColor,color:style.color,border:style.border,shadow:style.boxShadow};
        });
        await vue.mouse.move(width-5,height-5);
        const normalControl=await controlStyles();
        await control.hover();
        await capture(width,height,role+'-hover');
        const hoveredControl=await controlStyles();
        expect.soft(hoveredControl,`${dimension} ${role} hover appearance`).not.toEqual(normalControl);
        interactionStates[dimension].controls[role]={normal:normalControl,hovered:hoveredControl};
      }
      const more=referenceCard.getByRole('button',{name:/^更多操作：/});
      await more.focus();
      await more.press('Enter');
      const report=vue.getByRole('menuitem',{name:'算法报告',exact:true});
      await expect(report).toBeVisible();
      await expect(vue.getByRole('menuitem',{name:'基本编辑',exact:true})).toBeVisible();
      await expect(vue.getByRole('menuitem',{name:'删除算法',exact:true})).toBeVisible();
      const menuBounds=await report.locator('..').boundingBox();
      expect(menuBounds.x).toBeGreaterThanOrEqual(0);
      expect(menuBounds.x+menuBounds.width).toBeLessThanOrEqual(width);
      expect(menuBounds.y).toBeGreaterThanOrEqual(0);
      expect(menuBounds.y+menuBounds.height).toBeLessThanOrEqual(height);
      await capture(width,height,'more-open');
      await vue.keyboard.press('Escape');
      await expect(vue.getByRole('menuitem',{name:'基本编辑',exact:true})).toBeHidden();
      await vue.mouse.move(width-5,height-5);
      await typeSelector.focus();
      await vue.keyboard.press('ArrowDown');
      await expect(typeSelector).toHaveAttribute('aria-expanded','true');
      await capture(width,height,'type-select-open');
      await vue.keyboard.press('Escape');
      // 原“更多筛选”折叠面板承载外部分类筛选；7fd10b1dd 已将其替换为
      // 主查询行的项目级“算法品目”多级选择器。保留原交互断言（打开状态、
      // 筛选面板可见、截图、关闭后收起与焦点归还），不靠延长超时或删断言。
      const advanced=controls.getByRole('button',{name:'算法品目',exact:true});
      await advanced.click();
      await expect(advanced).toHaveAttribute('aria-expanded','true');
      const categoryPanel=vue.getByRole('region',{name:'选择算法品目',exact:true});
      await expect(categoryPanel).toBeVisible();
      await capture(width,height,'category-picker-open');
      await vue.keyboard.press('Escape');
      await expect(advanced).toHaveAttribute('aria-expanded','false');
      await expect(categoryPanel).toBeHidden();
      await expect(advanced).toBeFocused();
      await vue.getByRole('button',{name:'收起菜单',exact:true}).click();
      await capture(width,height,'sidebar-collapsed');
      await vue.getByRole('button',{name:'展开菜单',exact:true}).click();
    }
    measured['vue-candidate'].interactions=interactionStates;

    // Only this additional read-side visual state uses a substitute. The
    // underlying three registered algorithms and the other screenshots are real.
    const listPath=`**${algorithmApi}?*`;
    async function failedVisualSubstitute(route){
      if(!new URL(route.request().url()).searchParams.has('library_view'))return route.continue();
      const response=await route.fetch();
      const result=await response.json();
      const items=result.items.map(item=>item.id===registered[0]?{
        ...item,training_status:'FAILED',trainable:false,trainability_message:'视觉验收：无训练资格为测试替身。',remark:'视觉验收：失败状态为测试替身。'
      }:item);
      return route.fulfill({response,json:{...result,items}});
    }
    await vue.route(listPath,failedVisualSubstitute);
    try{
      await vue.reload();
      const failed=evidenceCards.filter({hasText:examples[0].name});
      await expect(failed.locator('[data-tone=failed]')).toHaveText(/失败/);
      await expect(failed.getByText('不可训练',{exact:true})).toBeVisible();
      await expect(failed.getByRole('link',{name:'训练',exact:true})).toHaveCount(0);
      await expect(failed.getByText('视觉验收：失败状态为测试替身。',{exact:true})).toBeVisible();
      for(const {width,height} of viewports){
        await vue.setViewportSize({width,height});
        await vue.mouse.move(width-5,height-5);
        await capture(width,height,'test-substitute-failed');
      }
    }finally{
      await vue.unroute(listPath,failedVisualSubstitute);
    }
    await vue.reload();
    await expect(evidenceCards.filter({hasText:examples[0].name}).locator('[data-tone=pending]')).toHaveText('尚未训练');

    for(const zoom of [125,150]){
      const width=Math.round(1366/(zoom/100)),height=Math.round(768/(zoom/100));
      await vue.setViewportSize({width,height});
      expect(await vue.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      await expect(controls.getByRole('textbox',{name:'搜索算法',exact:true})).toBeVisible();
      await vue.screenshot({path:info.outputPath(`algorithm-library-vue-candidate-equivalent-${zoom}pct-${width}x${height}.png`),animations:'disabled'});
    }
    await vue.setViewportSize(viewports[1]);
    const typeSelector=controls.getByRole('combobox',{name:'算法类型',exact:true});
    await typeSelector.focus();
    await vue.keyboard.press('ArrowDown');
    await expect(typeSelector).toHaveAttribute('aria-expanded','true');
    const listbox=vue.getByRole('listbox').filter({has:vue.getByRole('option',{name:'YOLO / Ultralytics',exact:true})});
    await expect(listbox).toBeVisible();
    const box=await listbox.boundingBox();
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x+box.width).toBeLessThanOrEqual(1440);
    const firstTitle=await vue.locator('.algorithm-card h2').first().boundingBox();
    expect(box.y+box.height).toBeLessThanOrEqual(firstTitle.y);
    await vue.screenshot({path:info.outputPath('algorithm-library-vue-candidate-1440x900-select-keyboard.png'),animations:'disabled'});
    await vue.keyboard.press('Escape');
    await expect(typeSelector).toHaveAttribute('aria-expanded','false');
    await expect(typeSelector).toBeFocused();
    await expect(vue.getByRole('link',{name:'完整算法管理'})).toHaveCount(0);
    await vue.getByRole('button',{name:'新增算法',exact:true}).click();
    const editor=vue.getByRole('dialog',{name:'新增算法',exact:true});
    await expect(editor.getByRole('textbox',{name:'算法名称',exact:true})).toBeVisible();
    await vue.screenshot({path:info.outputPath('algorithm-library-vue-candidate-1440x900-create.png'),animations:'disabled'});
    const dialogBounds=await editor.locator('.el-dialog').boundingBox();
    expect(dialogBounds.height).toBeLessThan(650);
    expect(dialogBounds.y).toBeGreaterThan(0);
    expect(dialogBounds.y+dialogBounds.height).toBeLessThan(900);
    measured['vue-candidate'].createDialog=dialogBounds;
    await vue.keyboard.press('Escape');
    await expect(editor).toBeHidden();
    await typeSelector.click();
    await typeSelector.fill('未登记类型xyz');
    await expect(vue.getByRole('option',{name:'YOLO / Ultralytics',exact:true})).toBeHidden();
    await expect(vue.getByText('无匹配数据',{exact:true}).filter({visible:true})).toBeVisible();
    await vue.screenshot({path:info.outputPath('algorithm-library-vue-candidate-1440x900-filter-no-matches.png'),animations:'disabled'});
    await vue.keyboard.press('Escape');
    await typeSelector.click();
    await vue.getByRole('option',{name:'YOLO / Ultralytics',exact:true}).click();
    await controls.getByRole('combobox',{name:'行业',exact:true}).click();
    await vue.getByRole('option',{name:'工业质检',exact:true}).click();
    const search=vue.getByRole('textbox',{name:'搜索算法',exact:true});
    await search.fill('装配线零件');
    const filteredResponse=vue.waitForResponse(response=>{
      const url=new URL(response.url());
      return response.ok()&&url.pathname===algorithmApi&&url.searchParams.get('query')==='装配线零件'&&
        url.searchParams.get('algorithm_type')==='yolo_ultralytics'&&url.searchParams.get('industry')==='工业质检';
    });
    await search.press('Enter');
    await filteredResponse;
    const cards=vue.locator('.algorithm-card');
    await expect(cards).toHaveCount(1);
    await vue.screenshot({path:info.outputPath('algorithm-library-vue-candidate-1440x900-combined-filters.png'),animations:'disabled'});
    const card=cards.first();
    await expect(card).toContainText(examples[0].name);
    const detailsResponse=vue.waitForResponse(response=>{
      const url=new URL(response.url());
      return response.ok()&&url.pathname===`${algorithmApi}/${registered[0]}`&&url.searchParams.get('asset_view')==='true';
    });
    const nameLink=card.getByRole('link',{name:examples[0].name,exact:true});
    await nameLink.focus();
    await nameLink.press('Enter');
    await detailsResponse;
    const algorithmDialog=vue.getByRole('dialog',{name:examples[0].name,exact:true});
    await expect(algorithmDialog).toBeVisible();
    const detail=algorithmDialog.getByRole('region',{name:'算法详情与版本',exact:true});
    await expect(detail.getByRole('heading',{name:'模型版本',exact:true})).toBeVisible();
    await expect(detail.getByText('暂无版本',{exact:true})).toBeVisible();
    await expect(cards).toHaveCount(1);
    await expect(vue).toHaveURL(new RegExp('algorithm='+registered[0]));
    for(const {width,height} of viewports){
      await vue.setViewportSize({width,height});
      await capture(width,height,'details');
    }
    await vue.setViewportSize(viewports[1]);
    const algorithmSurface=vue.locator('.algorithm-detail-dialog');
    const algorithmOverlay=vue.locator('.el-overlay').filter({has:algorithmSurface});
    await algorithmDialog.getByRole('button',{name:'关闭',exact:true}).click();
    await expect(detail).toBeHidden();
    await expect(algorithmSurface).toBeHidden();
    await expect(algorithmOverlay).toBeHidden();
    await expect(vue).not.toHaveURL(new RegExp(`[?&]algorithm=${registered[0]}`));
    await expect(search).toHaveValue('装配线零件');
    await expect(nameLink).toBeFocused();
    await card.getByRole('button',{name:`更多操作：${examples[0].name}`,exact:true}).click();
    await expect(vue.getByRole('menuitem',{name:'基本编辑',exact:true})).toBeVisible();
    await expect(algorithmSurface).toBeHidden();
    await expect(algorithmOverlay).toBeHidden();
    await expect(vue).not.toHaveURL(new RegExp(`[?&]algorithm=${registered[0]}`));
    await capture(1440,900,'actions');
    const reportResponse=vue.waitForResponse(response=>response.ok()&&new URL(response.url()).pathname===
      `/api/v49/projects/${projectPath}/algorithms/${registered[0]}/report`);
    await vue.getByRole('menuitem',{name:'算法报告',exact:true}).click();
    await reportResponse;
    const report=vue.getByRole('dialog',{name:'算法报告',exact:true});
    await expect(report.getByRole('heading',{name:examples[0].name,exact:true})).toBeVisible();
    await capture(1440,900,'report');
    await vue.keyboard.press('Escape');
    await expect(report).toBeHidden();
    await expect(vue.locator('.el-overlay').filter({has:report})).toBeHidden();
    await expect(algorithmSurface).toBeHidden();
    await expect(vue).not.toHaveURL(new RegExp(`[?&]algorithm=${registered[0]}`));
    await search.fill('当前项目未登记的算法-xyz');
    await search.press('Enter');
    await expect(cards).toHaveCount(0);
    await expect(vue.getByText('暂无匹配算法',{exact:true})).toBeVisible();
    await vue.screenshot({path:info.outputPath('algorithm-library-vue-candidate-1440x900-empty.png'),animations:'disabled'});

    for(let number=4;number<=12;number++){
      await register({...examples[number%examples.length],name:number===12?longName:`视觉复核·作业工位 ${number}`});
    }
    await vue.goto(algorithmPath);
    await expect(vue.getByText('共 12 个算法',{exact:true})).toBeVisible();
    await expect(cards).toHaveCount(10);
    await expect(vue.locator('.el-overlay:visible')).toHaveCount(0);
    await expect(vue).toHaveURL(new RegExp(`/projects/${projectPath}/algorithms$`));
    const longTitle=vue.getByRole('link',{name:longName,exact:true});
    await expect(longTitle).toBeVisible();
    await vue.screenshot({path:info.outputPath('algorithm-library-vue-candidate-1440x900-12-items.png'),animations:'disabled',fullPage:true});
    const pageTwoResponse=vue.waitForResponse(response=>{
      const url=new URL(response.url());
      return response.ok()&&url.pathname===algorithmApi&&url.searchParams.get('page')==='2';
    });
    await vue.getByLabel('第 2 页',{exact:true}).click();
    await pageTwoResponse;
    await expect(cards).toHaveCount(2);
    await expect(vue.getByText('共 12 个算法',{exact:true})).toBeVisible();
    await vue.evaluate(()=>scrollTo(0,0));
    await vue.screenshot({path:info.outputPath('algorithm-library-vue-candidate-1440x900-page-2.png'),animations:'disabled'});
  }
  await writeFile(info.outputPath(`algorithm-library-${stage}-layout.json`),JSON.stringify(measured,null,2));
  await context.close();
});
