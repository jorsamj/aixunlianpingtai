import {expect,test} from '@playwright/test';
import {writeFileSync} from 'node:fs';

function syntheticImage(width=480,height=320,index=0){
  const palettes=[[44,96,156],[49,130,113],[166,96,54],[104,78,151],[161,66,82],[66,122,143]];
  const [r,g,b]=palettes[index%palettes.length];
  const rowBytes=Math.ceil(width*3/4)*4;
  const pixelBytes=rowBytes*height;
  const buffer=Buffer.alloc(54+pixelBytes);
  buffer.write('BM',0,'ascii');buffer.writeUInt32LE(buffer.length,2);buffer.writeUInt32LE(54,10);
  buffer.writeUInt32LE(40,14);buffer.writeInt32LE(width,18);buffer.writeInt32LE(height,22);
  buffer.writeUInt16LE(1,26);buffer.writeUInt16LE(24,28);buffer.writeUInt32LE(pixelBytes,34);
  for(let y=0;y<height;y+=1){
    for(let x=0;x<width;x+=1){
      const offset=54+y*rowBytes+x*3;
      const wave=Math.round(24*Math.sin((x+y+index*31)/57));
      let red=Math.max(0,Math.min(255,r+wave)),green=Math.max(0,Math.min(255,g+wave)),blue=Math.max(0,Math.min(255,b+wave));
      const dx=x-(90+(index%4)*80),dy=y-(90+(index%3)*50);
      if(dx*dx+dy*dy<46*46){red=245;green=245;blue=235}
      if(x>width*0.62&&y>height*0.54&&x<width*0.64+70+(index%3)*20&&y<height*0.56+48){red=226;green=168;blue=86}
      buffer[offset]=blue;buffer[offset+1]=green;buffer[offset+2]=red;
    }
  }
  return buffer;
}

async function createMaterialEvidenceProject(request){
  const response=await request.post('/api/projects',{
    data:{name:'素材库产品整改 · 隔离视觉项目',labels:[{code:'part',display_name:'零件',color:'#4f8ef7'}]},
  });
  expect(response.ok()).toBeTruthy();
  const project=await response.json();
  const images=[];
  for(let index=0;index<12;index+=1){
    const uploaded=await request.post(`/api/projects/${project.id}/images`,{multipart:{
      dataset_id:'default',
      files:{name:`装配线_零件_${String(index+1).padStart(2,'0')}.bmp`,mimeType:'image/bmp',buffer:syntheticImage(480,320,index)},
    }});
    expect(uploaded.ok()).toBeTruthy();
    const result=await uploaded.json();
    expect(result.uploaded_count).toBe(1);
    images.push(result.uploaded[0]);
  }
  for(const index of [0,3,6,9]){
    const image=images[index];
    const annotated=await request.post(`/api/projects/${project.id}/annotations/${image.id}`,{
      data:{boxes:[
        {class_id:0,label:'part',x1:64,y1:44,x2:176,y2:146},
        {class_id:0,label:'part',x1:260,y1:120,x2:390,y2:230},
      ],expected_version:image.annotation_version,source_content_sha256:image.content_sha256,reviewed_label_codes:['part']},
    });
    expect(annotated.ok()).toBeTruthy();
  }
  for(const index of [1,5]){
    const image=images[index];
    const empty=await request.post(`/api/projects/${project.id}/annotations/${image.id}`,{
      data:{boxes:[],annotation_state:'confirmed_empty',reviewed_label_codes:['part'],
        expected_version:image.annotation_version,source_content_sha256:image.content_sha256},
    });
    expect(empty.ok()).toBeTruthy();
  }
  return project;
}

async function waitVisibleImages(page,selector){
  await expect.poll(async()=>page.evaluate(selector=>{
    const viewportHeight=window.innerHeight,viewportWidth=window.innerWidth;
    const nodes=[...document.querySelectorAll(selector)].filter(node=>{
      const rect=node.getBoundingClientRect();
      return rect.width>0&&rect.height>0&&rect.bottom>0&&rect.top<viewportHeight&&rect.right>0&&rect.left<viewportWidth;
    });
    return nodes.length>0&&nodes.every(node=>{
      const image=node.querySelector('img');
      return node.getAttribute('aria-busy')==='false'&&image?.complete===true&&image.naturalWidth>0;
    });
  },selector),{timeout:30000}).toBe(true);
}

const mixedCardExpectations=index=>{
  if([0,3,6,9].includes(index))return {status:'已标注',boxes:'2 框'};
  if([1,5].includes(index))return {status:'已确认无目标',boxes:'0 框'};
  return {status:'待标注',boxes:'0 框'};
};

async function readMaterialGridGeometry(page){
  return page.locator('.material-results.grid').evaluate(grid=>{
    const rect=element=>{
      const bounds=element.getBoundingClientRect();
      return {left:bounds.left,right:bounds.right,top:bounds.top,bottom:bounds.bottom,width:bounds.width,height:bounds.height};
    };
    const metrics=element=>({...rect(element),scrollWidth:element.scrollWidth,clientWidth:element.clientWidth,scrollHeight:element.scrollHeight,clientHeight:element.clientHeight});
    return {
      grid:{...metrics(grid),columnCount:getComputedStyle(grid).gridTemplateColumns.split(' ').length},
      cards:[...grid.querySelectorAll('.material-card')].map((card,index)=>{
        const badge=card.querySelector('.workspace-status');
        const label=badge.querySelector('span:last-child');
        const box=card.querySelector('.material-card-status > span:not(.workspace-status)');
        const statusRow=card.querySelector('.material-card-status');
        const actions=card.querySelector('.material-card-actions');
        const annotate=actions?.querySelector('.workspace-action-soft');
        const more=actions?.querySelector('[aria-label^="更多操作"]');
        const labelRange=document.createRange();labelRange.selectNodeContents(label);
        const boxRange=document.createRange();boxRange.selectNodeContents(box);
        return {
          index,
          filename:card.querySelector('.material-card-name')?.textContent?.trim(),
          nameOpacity:getComputedStyle(card.querySelector('.material-card-name')).opacity,
          name:metrics(card.querySelector('.material-card-name')),
          card:metrics(card),statusRow:metrics(statusRow),badge:metrics(badge),
          label:{...metrics(label),text:label.textContent.trim(),lineCount:labelRange.getClientRects().length,whiteSpace:getComputedStyle(label).whiteSpace},
          box:{...metrics(box),text:box.textContent.trim(),lineCount:boxRange.getClientRects().length,whiteSpace:getComputedStyle(box).whiteSpace},
          actions:actions?{...metrics(actions),opacity:getComputedStyle(actions).opacity}:null,
          annotate:annotate?{...metrics(annotate),text:annotate.textContent.trim(),opacity:getComputedStyle(annotate).opacity,pointerEvents:getComputedStyle(annotate).pointerEvents,visibility:getComputedStyle(annotate).visibility}:null,
          more:more?{...metrics(more),label:more.getAttribute('aria-label'),opacity:getComputedStyle(more).opacity,pointerEvents:getComputedStyle(more).pointerEvents,visibility:getComputedStyle(more).visibility}:null,
        };
      }),
    };
  });
}

async function expectMixedCardGrid(page,info,label,{columns}={}){
  await page.mouse.move(1,1);
  await expect.poll(()=>page.locator('.material-card-name').evaluateAll(nodes=>nodes.every(node=>getComputedStyle(node).opacity==='1'))).toBe(true);
  const cards=page.locator('.material-card');
  await expect(cards).toHaveCount(12);
  const geometry=await readMaterialGridGeometry(page);
  if(columns!==undefined)expect(geometry.grid.columnCount).toBe(columns);
  expect(geometry.grid.scrollWidth).toBeLessThanOrEqual(geometry.grid.clientWidth+1);
  expect(geometry.cards).toHaveLength(12);
  const widths=geometry.cards.map(card=>card.card.width);
  const heights=geometry.cards.map(card=>Math.round(card.card.height));
  expect(Math.max(...widths)-Math.min(...widths),'cards in the same grid must share width').toBeLessThanOrEqual(1);
  expect(Math.max(...heights)-Math.min(...heights),'cards across all rows must share height').toBeLessThanOrEqual(1);
  geometry.cards.forEach((card,index)=>{
    const expected=mixedCardExpectations(index);
    expect(card.filename).toBe(`装配线_零件_${String(index+1).padStart(2,'0')}.bmp`);
    expect(card.label.text).toBe(expected.status);
    expect(card.box.text).toBe(expected.boxes);
    expect(card.name.width,'文件名在动作隐藏时不应让出横向空间').toBeGreaterThan(card.card.width-24);
    for(const part of ['card','statusRow','badge','label','box','actions','annotate','more']){
      const item=card[part];
      expect(item,`${part} must exist for ${card.filename}`).toBeTruthy();
      expect(item.scrollWidth,`${part} direct content overflow for ${card.filename}`).toBeLessThanOrEqual(item.clientWidth+1);
      expect(item.left,`${part} left overflow for ${card.filename}`).toBeGreaterThanOrEqual(card.card.left-1);
      expect(item.right,`${part} right overflow for ${card.filename}`).toBeLessThanOrEqual(card.card.right+1);
    }
    expect(card.label.lineCount).toBe(1);
    expect(card.box.lineCount).toBe(1);
    expect(card.label.whiteSpace).toBe('nowrap');
    expect(card.box.whiteSpace).toBe('nowrap');
    expect(card.annotate.text).toBe('标注');
    expect(card.nameOpacity).toBe('1');
    expect(card.actions.opacity).toBe('0');
    expect(card.annotate.pointerEvents).toBe('none');
    expect(card.annotate.visibility).toBe('visible');
    expect(card.more.label).toBe(`更多操作 ${card.filename}`);
    expect(card.more.pointerEvents).toBe('none');
    expect(card.more.visibility).toBe('visible');
  });
  const actionOffsets=geometry.cards.map(card=>card.actions.top-card.card.top);
  expect(Math.max(...actionOffsets)-Math.min(...actionOffsets),'action rows must be arranged by card width, not status length').toBeLessThanOrEqual(1);
  writeFileSync(info.outputPath(`material-grid-${label}-1440x900.json`),JSON.stringify(geometry,null,2));
  return geometry;
}

test('material filter chips preserve the remaining server filters on keyboard removal',async({page,request},info)=>{
  const created=await request.post('/api/projects',{
    data:{name:'素材筛选 · 隔离视觉项目',labels:[{code:'part',display_name:'零件'},{code:'bolt',display_name:'螺栓'}]},
  });
  expect(created.ok()).toBe(true);
  const {id}=await created.json();
  const project=encodeURIComponent(id);
  const size={width:1440,height:900};
  await page.setViewportSize(size);
  await page.goto(`/app/#/projects/${project}/materials?query=${encodeURIComponent('轴承')}&label=part&label=bolt`);
  const applied=page.getByRole('group',{name:'已应用筛选',exact:true});
  const query=applied.getByRole('button',{name:'移除筛选 名称：轴承',exact:true});
  const part=applied.getByRole('button',{name:'移除筛选 标签：零件',exact:true});
  const bolt=applied.getByRole('button',{name:'移除筛选 标签：螺栓',exact:true});
  await expect(query).toBeVisible();
  await expect(part).toBeVisible();
  await expect(bolt).toBeVisible();
  await expect(page.getByText('当前条件下没有素材',{exact:true})).toBeVisible();
  await page.screenshot({path:info.outputPath('materials-filter-tags-1440x900.png'),animations:'disabled'});
  const requestAfterRemoval=page.waitForResponse(response=>{
    const url=new URL(response.url());
    return url.pathname===`/api/v61/projects/${project}/materials`
      && !url.searchParams.has('query')&&url.searchParams.getAll('label').sort().join(',')==='bolt,part';
  });
  await query.press('Enter');
  expect((await requestAfterRemoval).ok()).toBe(true);
  await expect(query).toHaveCount(0);
  await expect(part).toBeVisible();
  await expect(bolt).toBeVisible();
  await expect(page.getByRole('textbox',{name:'素材名称',exact:true})).toBeFocused();
  await expect(page).toHaveURL(/\/materials\?label=part&label=bolt$/);
  const afterPart=page.waitForResponse(response=>{
    const url=new URL(response.url());
    return url.pathname===`/api/v61/projects/${project}/materials`
      && url.searchParams.getAll('label').join(',')==='bolt';
  });
  await part.press('Enter');
  expect((await afterPart).ok()).toBe(true);
  await expect(part).toHaveCount(0);
  await expect(bolt).toBeVisible();
  await expect(page).toHaveURL(/\/materials\?label=bolt$/);
  await page.screenshot({path:info.outputPath('materials-filter-removed-1440x900.png'),animations:'disabled'});
});

test('final material library keeps the compact product workflow and captures evidence',async({page,request},info)=>{
  test.setTimeout(180_000);
  const project=await createMaterialEvidenceProject(request);
  const materials=`/app/#/projects/${project.id}/materials`;
  await page.setViewportSize({width:1440,height:900});
  await page.goto(materials);
  const materialHeader=page.locator('.material-library > .material-library-heading');
  await expect(materialHeader.getByRole('heading',{name:'素材库',exact:true})).toBeVisible();
  await expect(materialHeader.getByRole('button',{name:'上传素材',exact:true})).toBeVisible();
  await expect(materialHeader.getByRole('button',{name:'更多操作',exact:true})).toBeVisible();
  const selectionTools=page.locator('.selection-tools');
  await expect(selectionTools.getByRole('button',{name:'多选',exact:true})).toHaveClass(/workspace-action-secondary/);
  await expect(selectionTools.getByRole('button',{name:'选择本页',exact:true})).toHaveClass(/workspace-action-soft/);
  await expect(selectionTools.getByRole('button',{name:'反选本页',exact:true})).toHaveClass(/workspace-action-tertiary/);
  await expect(selectionTools.getByRole('button',{name:'更多选择',exact:true})).toHaveClass(/workspace-action-ghost/);
  await expect(page.getByRole('heading',{name:'素材库',exact:true})).toHaveCount(1);
  await expect(page.locator('#workspace-page-actions .el-button')).toHaveCount(0);
  await expect(page.locator('.density-controls')).toHaveCSS('background-color','rgb(242, 245, 250)');
  await expect(page.locator('.density-controls [aria-pressed="true"]')).toHaveCSS('background-color','rgb(255, 255, 255)');
  await expect(page.locator('.material-card')).toHaveCount(12);
  await expect(page.getByRole('button',{name:'上传素材',exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'更多操作',exact:true})).toBeVisible();
  for(const name of ['上传图片','上传 ZIP','正式上传图片','原生标签管理','完整素材管理','素材治理工作台'])await expect(page.getByText(name,{exact:true})).toHaveCount(0);
  const statusTabs=page.locator('.material-library').getByRole('tablist',{name:'素材状态',exact:true});
  await expect(statusTabs).toHaveCount(1);
  await expect(statusTabs.getByRole('tab')).toHaveCount(6);
  expect(await statusTabs.getByRole('tab').allTextContents()).toEqual(['全部','待标注','待审核','已标注','未检查','已处理']);
  await expect(statusTabs.getByRole('tab',{name:'正样本',exact:true})).toHaveCount(0);
  await expect(statusTabs.getByRole('tab',{name:'负样本',exact:true})).toHaveCount(0);
  await expect(page.locator('.material-scope-bar')).toContainText('当前范围：全部素材');
  await waitVisibleImages(page,'.material-card .media-scroll');
  await expect.poll(()=>page.locator('.material-card img').first().evaluate(img=>img.naturalWidth)).toBeGreaterThan(0);
  expect(await page.locator('.material-results.grid').evaluate(node=>getComputedStyle(node).gridTemplateColumns.split(' ').length)).toBe(5);
  const cardHeights=await page.locator('.material-card').evaluateAll(nodes=>nodes.map(node=>Math.round(node.getBoundingClientRect().height)));
  expect(Math.max(...cardHeights)-Math.min(...cardHeights)).toBeLessThanOrEqual(1);
  await expectMixedCardGrid(page,info,'standard-sidebar-open',{columns:5});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth-window.innerWidth)).toBeLessThanOrEqual(1);
  await page.screenshot({path:info.outputPath('material-rectification-grid-1440x900.png'),animations:'disabled'});
  const sidebar=page.locator('aside[aria-label="应用侧栏"]');
  await expect(sidebar).not.toHaveClass(/rail-collapsed/);
  await page.getByRole('button',{name:'收起菜单',exact:true}).click();
  await expect(sidebar).toHaveClass(/rail-collapsed/);
  await waitVisibleImages(page,'.material-card .media-scroll');
  await expectMixedCardGrid(page,info,'standard-sidebar-collapsed');
  await page.screenshot({path:info.outputPath('material-rectification-grid-standard-sidebar-collapsed-1440x900.png'),animations:'disabled'});
  await page.getByRole('button',{name:'紧凑',exact:true}).click();
  await waitVisibleImages(page,'.material-card .media-scroll');
  await expectMixedCardGrid(page,info,'compact-sidebar-collapsed');
  await page.screenshot({path:info.outputPath('material-rectification-grid-compact-sidebar-collapsed-1440x900.png'),animations:'disabled'});
  await page.getByRole('button',{name:'标准',exact:true}).click();
  await waitVisibleImages(page,'.material-card .media-scroll');
  await page.getByRole('button',{name:'展开菜单',exact:true}).click();
  await expect(sidebar).not.toHaveClass(/rail-collapsed/);
  await waitVisibleImages(page,'.material-card .media-scroll');
  for(const [label,name] of [['大图','material-density-large-1440x900.png'],['紧凑','material-density-compact-1440x900.png']]){
    await page.getByRole('button',{name:label,exact:true}).click();
    await expect(page.locator('.material-card').first()).toBeVisible();
    await waitVisibleImages(page,'.material-card .media-scroll');
    await expectMixedCardGrid(page,info,`${label==='大图'?'large':'compact'}-sidebar-open`);
    await page.screenshot({path:info.outputPath(name),animations:'disabled'});
  }
  await page.getByRole('button',{name:'标准',exact:true}).click();
  await waitVisibleImages(page,'.material-card .media-scroll');
  await statusTabs.getByRole('tab',{name:'已标注',exact:true}).click();
  await expect(page.locator('.material-card')).toHaveCount(4);
  await waitVisibleImages(page,'.material-card .media-scroll');
  await statusTabs.getByRole('tab',{name:'全部',exact:true}).click();
  await expect(page.locator('.material-card')).toHaveCount(12);
  await waitVisibleImages(page,'.material-card .media-scroll');
  await page.locator('.filter-trigger').click();
  await expect(page.locator('.filter-popover')).toBeVisible();
  await page.screenshot({path:info.outputPath('material-rectification-filter-1440x900.png'),animations:'disabled'});
  await page.getByRole('heading',{name:'素材库',exact:true}).click();
  await page.getByRole('button',{name:'上传素材',exact:true}).click();
  const uploadDialog=page.getByRole('dialog',{name:'上传素材',exact:true});
  await expect(uploadDialog).toBeVisible();
  await expect(uploadDialog.getByRole('tab',{name:'图片上传'})).toBeVisible();
  await expect(uploadDialog.getByRole('tab',{name:'ZIP 导入'})).toBeVisible();
  await expect(uploadDialog.getByLabel('保存位置',{exact:true})).toBeVisible();
  await expect(uploadDialog.locator('.uppy-host[data-uppy-ready="true"] .uppy-Dashboard')).toBeVisible({timeout:45000});
  await expect(uploadDialog.locator('.uppy-Dashboard input[type=file]').first()).toBeAttached();
  await expect(uploadDialog.locator('.uppy-Dashboard-browse').first()).toBeVisible();
  await expect(uploadDialog.getByRole('button',{name:'再选一批',exact:true})).toHaveCount(0);
  await expect(uploadDialog.locator('.upload-progress')).toHaveCount(0);
  await page.screenshot({path:info.outputPath('material-rectification-upload-dialog-1440x900.png'),animations:'disabled'});
  await uploadDialog.getByRole('tab',{name:'ZIP 导入',exact:true}).click();
  const zipPanel=uploadDialog.getByRole('tabpanel',{name:'ZIP 导入',exact:true});
  await expect(zipPanel).toBeVisible();
  await expect(zipPanel.getByText('平台本地存储',{exact:true})).toBeVisible();
  await expect(zipPanel.getByRole('button',{name:'选择文件',exact:true})).toBeEnabled({timeout:45000});
  await page.screenshot({path:info.outputPath('material-upload-zip-tab-1440x900.png'),animations:'disabled'});
  await uploadDialog.getByRole('button',{name:'关闭',exact:true}).click();
  await page.locator('.material-card').nth(0).hover();
  await page.screenshot({path:info.outputPath('material-card-hover-1440x900.png'),animations:'disabled'});
  await page.locator('.material-card-check').nth(0).click();
  await page.locator('.material-card').nth(1).hover();
  await page.locator('.material-card-check').nth(1).click();
  const bulk=page.locator('.material-bulk-bar');
  await expect(bulk).toBeVisible();
  await expect(bulk).toContainText('已选 2 张');
  await expect(bulk.getByRole('button',{name:'批量标注',exact:true})).toHaveClass(/el-button--primary/);
  await expect(bulk.getByRole('button',{name:'AI 预标注',exact:true})).toHaveClass(/workspace-action-secondary/);
  await expect(bulk.getByRole('button',{name:'质量检查',exact:true})).toHaveClass(/workspace-action-secondary/);
  await expect(bulk.getByRole('button',{name:'更多操作',exact:true})).toHaveClass(/workspace-action-tertiary/);
  await expect(bulk.getByRole('button',{name:/^删除所选/})).toHaveClass(/el-button--danger/);
  await expect(page.getByRole('navigation',{name:'素材分页'})).toBeInViewport();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await page.screenshot({path:info.outputPath('material-rectification-selection-1440x900.png'),animations:'disabled'});
  await page.evaluate(()=>window.scrollTo(0,document.documentElement.scrollHeight));
  await expect.poll(()=>page.evaluate(()=>{
    const cards=[...document.querySelectorAll('.material-card')].map(node=>node.getBoundingClientRect());
    const last=cards[cards.length-1];
    const dock=document.querySelector('.material-bottom-dock')?.getBoundingClientRect();
    return !!last&&!!dock&&last.top>=0&&last.bottom<=dock.top+1;
  })).toBe(true);
  await bulk.getByRole('button',{name:'清除选择',exact:true}).click();
  await expect(bulk).toBeHidden();
  await page.getByRole('button',{name:'列表',exact:true}).click();
  await expect(page.locator('.material-list-row')).toHaveCount(12);
  await waitVisibleImages(page,'.material-list-row .media-scroll');
  await page.screenshot({path:info.outputPath('material-rectification-list-1440x900.png'),animations:'disabled'});
  await page.getByRole('button',{name:'网格',exact:true}).click();
  await waitVisibleImages(page,'.material-card .media-scroll');
  const annotatedCard=page.locator('.material-card').filter({hasText:'装配线_零件_01.bmp'}).first();
  await annotatedCard.hover();
  await annotatedCard.locator('.media-open-button').click();
  const detail=page.locator('.detail-overview');
  await expect(detail).toBeVisible();
  await expect(page.locator('.detail-tab-panel[aria-label="标注信息"]')).toContainText('标注状态');
  await expect(page.locator('.detail-media .media-scroll')).toHaveAttribute('aria-busy','false');
  await expect.poll(()=>page.locator('.detail-media img').evaluate(img=>img.naturalWidth)).toBe(480);
  await expect(page.locator('.detail-media .box-layer rect')).toHaveCount(2);
  const materialDialog=page.getByRole('dialog',{name:'装配线_零件_01.bmp',exact:true});
  await expect(materialDialog.getByRole('button',{name:'标注',exact:true})).toHaveClass(/workspace-action-soft/);
  await page.screenshot({path:info.outputPath('material-rectification-detail-1440x900.png'),animations:'disabled'});
  await page.keyboard.press('Escape');
  await expect(detail).toBeHidden();
  await page.setViewportSize({width:1280,height:720});
  expect(await page.locator('.material-results.grid').evaluate(node=>getComputedStyle(node).gridTemplateColumns.split(' ').length)).toBe(4);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth-window.innerWidth)).toBeLessThanOrEqual(1);
  await waitVisibleImages(page,'.material-card .media-scroll');
  await page.screenshot({path:info.outputPath('material-rectification-grid-1280x720.png'),animations:'disabled'});
  await page.getByRole('button',{name:'更多操作',exact:true}).click();
  await page.getByRole('menuitem',{name:'清空项目素材库',exact:true}).click();
  const clearDialog=page.getByRole('dialog',{name:'清空项目素材库',exact:true});
  await expect(clearDialog).toContainText('素材库产品整改 · 隔离视觉项目');
  await clearDialog.getByRole('textbox',{name:'项目名称确认',exact:true}).fill('素材库产品整改 · 隔离视觉项目');
  await clearDialog.getByRole('button',{name:'生成清空预检',exact:true}).click();
  const deleteDialog=page.getByRole('dialog',{name:'删除素材',exact:true});
  await expect(deleteDialog).toContainText('本次将清空项目素材库');
  await expect(deleteDialog).toBeVisible();
  await deleteDialog.getByRole('button',{name:'取消',exact:true}).click();
  await expect(deleteDialog).toBeHidden();
  await page.setViewportSize({width:1440,height:900});
  const legacyReturn=`/?spa_handoff=1&project_id=${project.id}&page=数据集`;
  await page.goto(`/app/#/projects/${project.id}/materials/upload?back=${encodeURIComponent(`/projects/${project.id}/materials`)}&returnTo=${encodeURIComponent(legacyReturn)}`);
  const reopenedUploadDialog=page.getByRole('dialog',{name:'上传素材',exact:true});
  await expect(reopenedUploadDialog).toBeVisible();
  await expect(page.getByRole('button',{name:'返回素材库',exact:true})).toBeVisible();
  await reopenedUploadDialog.getByRole('button',{name:'关闭',exact:true}).click();
  await expect(reopenedUploadDialog).toBeHidden();
  const compat=page.getByRole('button',{name:'更多兼容入口',exact:true});
  await expect(compat).toBeVisible();
  await compat.click();
  await expect(page.getByRole('link',{name:/^返回旧版/})).toHaveAttribute('href',/spa_handoff=1&project_id=/);
  await compat.click();
  await page.getByRole('button',{name:'上传素材',exact:true}).click();
  await expect(reopenedUploadDialog).toBeVisible();
  await expect(page.locator('.uppy-host[data-uppy-ready="true"] .uppy-Dashboard')).toBeVisible({timeout:45000});
  await page.screenshot({path:info.outputPath('workspace-unified-back-upload-1440x900.png'),animations:'disabled'});
  await reopenedUploadDialog.getByRole('button',{name:'关闭',exact:true}).click();
  await expect(reopenedUploadDialog).toBeHidden();
  await page.getByRole('button',{name:'返回素材库',exact:true}).click();
  await expect(page).toHaveURL(new RegExp(`/projects/${project.id}/materials$`));
  const client=await page.context().newCDPSession(page);
  await client.send('Emulation.setTouchEmulationEnabled',{enabled:true,maxTouchPoints:1});
  await client.send('Emulation.setEmulatedMedia',{features:[{name:'hover',value:'none'},{name:'pointer',value:'none'}]});
  await page.mouse.move(1,1);
  const touchCard=page.locator('.material-card').first();
  await expect(touchCard.locator('.material-card-actions')).toHaveCSS('opacity','1');
  await expect(touchCard.locator('.material-card-actions')).toHaveCSS('pointer-events','auto');
  await expect(touchCard.locator('.material-card-name')).toHaveCSS('opacity','1');
  const touchMore=touchCard.getByRole('button',{name:/^更多操作 /});
  const touchName=(await touchCard.locator('.material-card-name').innerText()).trim();
  expect(await touchMore.getAttribute('aria-label')).toBe(`更多操作 ${touchName}`);
  await touchMore.scrollIntoViewIfNeeded();
  const touchBounds=await touchMore.boundingBox();
  if(!touchBounds)throw new Error('触屏更多操作按钮未渲染');
  const touchPoint={x:Math.round(touchBounds.x+touchBounds.width/2),y:Math.round(touchBounds.y+touchBounds.height/2),radiusX:4,radiusY:4,force:1};
  await client.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[touchPoint]});
  await client.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
  const touchMenu=page.getByRole('menu').last();
  await expect(touchMenu).toBeVisible();
  await expect(touchMenu.getByRole('menuitem',{name:'查看图片',exact:true})).toBeVisible();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(touchCard.locator('.material-card-check input')).not.toBeChecked();
  await expect(page.getByText(/已选 \d+ 张/)).toHaveCount(0);
  const neutralHeading=page.getByRole('heading',{name:'素材库',exact:true});
  const neutralBounds=await neutralHeading.boundingBox();
  if(!neutralBounds)throw new Error('素材库页标题不可用于点外关闭');
  await client.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x:Math.round(neutralBounds.x+neutralBounds.width/2),y:Math.round(neutralBounds.y+neutralBounds.height/2),radiusX:4,radiusY:4,force:1}]});
  await client.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
  await expect(touchMenu).toBeHidden();
  await expect(touchMore).toBeVisible();
  await expect(touchMore).toHaveCSS('opacity','1');
  await expect(page.locator('.detail-overview')).toHaveCount(0);
  await client.send('Emulation.setEmulatedMedia',{features:[]});
  await client.send('Emulation.setTouchEmulationEnabled',{enabled:false});
  await client.detach();
  await page.route('**/api/v53/bootstrap/snapshot**',async route=>{
    const url=new URL(route.request().url());
    url.searchParams.set('preferred_project_id',project.id);
    await route.fallback({url:url.toString()});
  });
  await page.addInitScript(()=>localStorage.setItem('mc_train_ui_state_v34',JSON.stringify({page:'素材库正式浏览'})));
  await page.goto('/?vue_material_library=1');
  await expect.poll(()=>page.evaluate(()=>Boolean(window.state?.uiReady||(typeof state!=='undefined'&&state.uiReady)))).toBe(true);
  await page.evaluate(()=>window.setPage('素材库正式浏览'));
  await expect(page.locator('.material-library')).toBeVisible({timeout:30000});
  await expect(page.getByRole('link',{name:'上传素材',exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'更多操作',exact:true})).toBeVisible();
  await waitVisibleImages(page,'.material-card .media-scroll');
  await page.screenshot({path:info.outputPath('embedded-material-library-simplified-1440x900.png'),animations:'disabled'});
  await page.getByRole('button',{name:'更多操作',exact:true}).click();
  await expect(page.getByRole('menuitem',{name:'打开素材库',exact:true})).toBeVisible();
  await expect(page.getByRole('menuitem',{name:/兼容旧版/})).toBeVisible();
  await page.screenshot({path:info.outputPath('embedded-material-library-more-1440x900.png'),animations:'disabled'});
});

async function readCardGeometryStates(page){
  return page.evaluate(()=>{
    const rect=element=>{
      if(!element)return null;
      const box=element.getBoundingClientRect();
      return {left:box.left,right:box.right,top:box.top,bottom:box.bottom,width:box.width,height:box.height};
    };
    const grid=document.querySelector('.material-results.grid');
    return {
      document:{scrollWidth:document.documentElement.scrollWidth,clientWidth:document.documentElement.clientWidth,scrollHeight:document.documentElement.scrollHeight,scrollY:window.scrollY,scrollX:window.scrollX},
      grid:{...rect(grid),scrollWidth:grid.scrollWidth,clientWidth:grid.clientWidth},
      cards:[...document.querySelectorAll('.material-card')].map((card,index)=>{
        const actions=card.querySelector('.material-card-actions');
        const actionStyle=actions?getComputedStyle(actions):null;
        const name=card.querySelector('.material-card-name');
        return {
          index,filename:name?.textContent?.trim()||'',selected:card.classList.contains('is-selected'),
          card:rect(card),
          imageWrap:rect(card.querySelector('.material-image-wrap')),
          media:rect(card.querySelector('.material-image-wrap .media-scroll')),
          image:rect(card.querySelector('.material-image-wrap img')),
          copy:rect(card.querySelector('.material-card-copy')),
          head:rect(card.querySelector('.material-card-head')),
          name:rect(name),
          namePaddingRight:name?getComputedStyle(name).paddingInlineEnd:null,
          nameScrollWidth:name?.scrollWidth||0,nameClientWidth:name?.clientWidth||0,
          statusRow:rect(card.querySelector('.material-card-status')),
          badge:rect(card.querySelector('.material-card-status .workspace-status')),
          box:rect(card.querySelector('.material-card-status > span:not(.workspace-status)')),
          actions:rect(actions),
          actionsPosition:actionStyle?.position||null,
          actionsOpacity:actionStyle?.opacity||null,
          actionsPointerEvents:actionStyle?.pointerEvents||null,
          annotate:rect(actions?.querySelector('.workspace-action-soft')),
          more:rect(actions?.querySelector('[aria-label^="更多操作"]')),
          check:rect(card.querySelector('.material-card-check')),
        };
      }),
    };
  });
}

function expectCardGeometrySame(before,after,label){
  const fields=['card','imageWrap','media','image','copy','head','name','statusRow','badge','box','actions','annotate','more','check'];
  const edges=['left','right','top','bottom','width','height'];
  expect(after.cards,`${label} card count`).toHaveLength(before.cards.length);
  for(let index=0;index<before.cards.length;index+=1){
    for(const field of fields){
      const left=before.cards[index][field],right=after.cards[index][field];
      if(!left&&!right)continue;
      expect(right,`${label} card ${index} ${field} exists`).toBeTruthy();
      for(const edge of edges){
        expect(Math.abs(right[edge]-left[edge]),`${label} card ${index} ${field}.${edge}`).toBeLessThanOrEqual(1);
      }
    }
  }
  for(const edge of ['left','right','top']){
    expect(Math.abs(after.grid[edge]-before.grid[edge]),`${label} grid.${edge}`).toBeLessThanOrEqual(1);
  }
  expect(Math.abs(after.grid.width-before.grid.width),`${label} grid.width`).toBeLessThanOrEqual(1);
  expect(after.grid.scrollWidth).toBe(before.grid.scrollWidth);
  expect(after.grid.clientWidth).toBe(before.grid.clientWidth);
  expect(after.document.scrollWidth).toBe(before.document.scrollWidth);
  expect(after.document.scrollY).toBe(before.document.scrollY);
  expect(after.document.scrollX).toBe(before.document.scrollX);
  expect(after.document.scrollWidth).toBeLessThanOrEqual(after.document.clientWidth+1);
}

test('material cache echo restores filter, scroll and verified selection before background refresh completes',async({page,request},info)=>{
  test.setTimeout(120000);
  const project=await createMaterialEvidenceProject(request);
  await page.setViewportSize({width:1366,height:768});
  await page.goto(`/app/#/projects/${project.id}/materials?query=${encodeURIComponent('装配线')}`);
  const cards=page.locator('.material-results .material-card');
  await expect(cards).toHaveCount(12,{timeout:30000});
  await expect(page.locator('.material-results')).toHaveAttribute('aria-busy','false');
  const negativeLink=page.locator('.sample-library-tabs').getByRole('link',{name:'负样本',exact:true});
  const sourceUrl=page.url();
  const copiedHref=new URL(await negativeLink.getAttribute('href'),sourceUrl).href;
  expect(copiedHref).toContain('/materials/negative-pool?');
  for(const click of [{modifiers:[process.platform==='darwin'?'Meta':'Control']},{button:'middle'}]){
    const [tab]=await Promise.all([page.context().waitForEvent('page'),negativeLink.click(click)]);
    try{
      await expect(tab).toHaveURL(copiedHref);
      await expect(page).toHaveURL(sourceUrl);
    }finally{await tab.close()}
  }
  await cards.first().locator('.el-checkbox').evaluate(element=>element.click());
  await expect(page.locator('.material-card.is-selected')).toHaveCount(1);
  await page.evaluate(()=>window.scrollTo(0,260));
  const savedScroll=await page.evaluate(()=>Math.round(window.scrollY));
  expect(savedScroll).toBeGreaterThan(100);
  // Preserve the real click handler while keeping the scrolled departure state.
  await negativeLink.evaluate(element=>element.click());
  await expect(page).toHaveURL(new RegExp(`/projects/${project.id}/materials/negative-pool`));
  await expect(page.getByRole('heading',{name:'项目公共负样本池',exact:true})).toBeVisible({timeout:30000});
  let held=false,release;
  const gate=new Promise(resolve=>{release=resolve});
  const pattern=new RegExp(`/api/v61/projects/${project.id}/materials\\?`);
  const writes=[];
  page.on('request',request=>{
    if(!['POST','PUT','PATCH','DELETE'].includes(request.method()))return;
    const path=new URL(request.url()).pathname;
    if(!/\/annotation-selections\/summary$/.test(path))writes.push(`${request.method()} ${path}`);
  });
  let completed=false;
  try{
    await page.route(pattern,async route=>{
      const url=new URL(route.request().url());
      if(route.request().method()==='GET'&&!held&&url.searchParams.get('reader_view')==='true'){
        held=true;
        await gate;
        return route.continue().catch(()=>{});
      }
      return route.continue();
    });
    await page.getByRole('button',{name:'返回素材库',exact:true}).click();
    await expect(cards).toHaveCount(12,{timeout:3000});
    expect(held).toBe(true);
    await expect(page).toHaveURL(/\/materials\?query=/);
    await expect.poll(()=>page.evaluate(()=>Math.round(window.scrollY))).toBe(savedScroll);
    await expect(page.getByText('正在更新素材 · 显示上次读取结果')).toBeVisible();
    // The cached rows are display-only until the authority read verifies selection.
    await expect(page.locator('.material-card.is-selected')).toHaveCount(0);
    await expect(page.locator('.material-bulk-bar')).toHaveCount(0);
    await expect(cards.first().locator('.material-card-check')).toBeDisabled();
    await expect(cards.first().locator('.material-card-actions .workspace-action-soft')).toBeDisabled();
    const selectionTools=page.locator('.selection-tools');
    for(const name of ['多选','选择本页','反选本页'])await expect(selectionTools.getByRole('button',{name,exact:true})).toBeDisabled();
    await page.screenshot({path:info.outputPath('final-06-p1z02-held-authority-1366x768.png'),animations:'disabled'});
    expect(writes).toEqual([]);
    release();
    await page.unroute(pattern);
    await expect(page.locator('.material-results')).toHaveAttribute('aria-busy','false',{timeout:30000});
    await expect(page.locator('.material-card.is-selected')).toHaveCount(1);
    await expect(cards.first().locator('.material-card-check')).toBeEnabled();
    await expect(selectionTools.getByRole('button',{name:'多选',exact:true})).toBeEnabled();
    await expect(selectionTools.getByRole('button',{name:'选择本页',exact:true})).toBeEnabled();
    await expect(selectionTools.getByRole('button',{name:'反选本页',exact:true})).toBeEnabled();
    await page.screenshot({path:info.outputPath('final-06-p1z02-verified-selection-1366x768.png'),animations:'disabled'});
    expect(writes).toEqual([]);
    completed=true;
  }finally{
    if(!completed)release();
    if(!completed)await page.unroute(pattern).catch(()=>{});
  }
});

test('material card states keep geometry stable from hover to selection and clearing',async({page,request},info)=>{
  test.setTimeout(180_000);
  const project=await createMaterialEvidenceProject(request);
  await page.setViewportSize({width:1440,height:900});
  await page.goto(`/app/#/projects/${project.id}/materials`);
  await waitVisibleImages(page,'.material-card .media-scroll');
  const cards=page.locator('.material-card');
  await expect(cards).toHaveCount(12);
  await page.mouse.move(1,1);
  await page.locator('.material-library-heading h1').click();
  await expect(cards.nth(0).locator('.material-card-actions')).toHaveCSS('opacity','0');
  const states={};
  states.default=await readCardGeometryStates(page);
  await page.screenshot({path:info.outputPath('material-card-default-1440x900.png'),animations:'disabled'});
  const target=cards.nth(5);
  await target.hover();
  await expect(target.locator('.material-card-actions')).toHaveCSS('opacity','1');
  states.hover=await readCardGeometryStates(page);
  await expect(target.locator('.material-card-name')).toHaveAttribute('title','装配线_零件_06.bmp');
  expect(states.hover.cards[5].nameScrollWidth).toBeGreaterThan(states.hover.cards[5].nameClientWidth);
  expect(states.default.cards[5].nameScrollWidth).toBe(states.default.cards[5].nameClientWidth);
  await page.screenshot({path:info.outputPath('material-card-hover-1440x900.png'),animations:'disabled'});
  expect(states.hover.cards[5].actionsPointerEvents).toBe('auto');
  expect(states.hover.cards[5].namePaddingRight).toBe('104px');
  expect(states.hover.cards[5].name.right-104).toBeLessThanOrEqual(states.hover.cards[5].actions.left-1);
  expect(states.hover.cards[5].actions.bottom).toBeLessThanOrEqual(states.hover.cards[5].statusRow.top+0.5);
  const more=target.getByRole('button',{name:/^更多操作 /});
  await page.mouse.move(1,1);
  await expect(target.locator('.material-card-actions')).toHaveCSS('opacity','0');
  states.leave=await readCardGeometryStates(page);
  await more.focus();
  await expect(target.locator('.material-card-actions')).toHaveCSS('opacity','1');
  states.focus=await readCardGeometryStates(page);
  await page.screenshot({path:info.outputPath('material-card-focus-1440x900.png'),animations:'disabled'});
  await page.evaluate(()=>{if(document.activeElement instanceof HTMLElement)document.activeElement.blur()});
  await target.hover();
  await target.locator('.material-card-check').click();
  await page.mouse.move(1,1);
  await expect(target).toHaveClass(/is-selected/);
  await expect(target.locator('.material-card-actions')).toHaveCSS('opacity','1');
  states.selected=await readCardGeometryStates(page);
  await page.screenshot({path:info.outputPath('material-card-selected-1440x900.png'),animations:'disabled'});
  expect(states.selected.cards[5].actionsOpacity).toBe('1');
  expect(states.selected.cards[5].namePaddingRight).toBe('104px');
  for(const index of [4,6]){
    const card=cards.nth(index);
    if(index===6){
      // The sticky bottom dock overlays the center of the second row. Hover the
      // visible top area so a normal pointer interaction does not auto-scroll.
      const box=await card.boundingBox();
      expect(box,`material card ${index} visible`).toBeTruthy();
      await card.hover({position:{x:Math.floor(box.width/2),y:20}});
    }else{
      await card.hover();
    }
    await card.locator('.material-card-check').click();
  }
  await page.mouse.move(1,1);
  await expect(page.locator('.material-card.is-selected')).toHaveCount(3);
  for(const index of [4,5,6])await expect(cards.nth(index).locator('.material-card-actions')).toHaveCSS('opacity','1');
  states.multi=await readCardGeometryStates(page);
  await page.screenshot({path:info.outputPath('material-card-multi-selected-1440x900.png'),animations:'disabled'});
  await cards.nth(4).hover();
  await cards.nth(4).locator('.material-card-check').click();
  await page.mouse.move(1,1);
  await expect(page.locator('.material-card.is-selected')).toHaveCount(2);
  for(const index of [5,6])await expect(cards.nth(index).locator('.material-card-actions')).toHaveCSS('opacity','1');
  states.partial=await readCardGeometryStates(page);
  await page.locator('.material-bulk-bar').getByRole('button',{name:'清除选择',exact:true}).click();
  await expect(page.locator('.material-card.is-selected')).toHaveCount(0);
  await expect(page.locator('.material-bulk-bar')).toHaveCount(0);
  await page.mouse.move(1,1);
  await page.locator('.material-library-heading h1').click();
  await expect(cards.nth(5).locator('.material-card-actions')).toHaveCSS('opacity','0');
  states.cleared=await readCardGeometryStates(page);
  await page.screenshot({path:info.outputPath('material-card-cleared-1440x900.png'),animations:'disabled'});
  writeFileSync(info.outputPath('material-card-state-geometry.json'),JSON.stringify(states,null,2));
  for(const key of ['hover','leave','focus','selected','multi','partial','cleared']){
    expectCardGeometrySame(states.default,states[key],key);
  }
  expect(states.default.cards[5].namePaddingRight).toBe('0px');
  expect(states.cleared.cards[5].namePaddingRight).toBe('0px');
  const touch=await page.context().newCDPSession(page);
  try{
    await touch.send('Emulation.setTouchEmulationEnabled',{enabled:true,maxTouchPoints:1});
    await touch.send('Emulation.setEmulatedMedia',{features:[{name:'hover',value:'none'},{name:'pointer',value:'none'}]});
    await page.mouse.move(1,1);
    const first=cards.nth(0);
    await expect(first.locator('.material-card-actions')).toHaveCSS('opacity','1');
    await expect(first.locator('.material-card-actions')).toHaveCSS('pointer-events','auto');
    await expect(first.locator('.material-card-actions')).toHaveCSS('position','static');
    const touchDefault=await readCardGeometryStates(page);
    await page.getByRole('button',{name:'多选',exact:true}).click();
    await first.locator('.material-card-check').click();
    await expect(page.locator('.material-card.is-selected')).toHaveCount(1);
    const touchSelected=await readCardGeometryStates(page);
    await page.screenshot({path:info.outputPath('material-card-touch-selected-1440x900.png'),animations:'disabled'});
    await page.locator('.material-bulk-bar').getByRole('button',{name:'清除选择',exact:true}).click();
    await expect(page.locator('.material-card.is-selected')).toHaveCount(0);
    const touchCleared=await readCardGeometryStates(page);
    writeFileSync(info.outputPath('material-card-touch-geometry.json'),JSON.stringify({touchDefault,touchSelected,touchCleared},null,2));
    expectCardGeometrySame(touchDefault,touchSelected,'touch selection');
    expectCardGeometrySame(touchDefault,touchCleared,'touch clearing');
  }finally{
    await touch.send('Emulation.setEmulatedMedia',{features:[]});
    await touch.send('Emulation.setTouchEmulationEnabled',{enabled:false});
    await touch.detach();
  }
});
