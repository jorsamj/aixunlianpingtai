import {expect,test} from '@playwright/test';
import {uxSample} from './ux-sample-evidence';
import {resolve} from 'node:path';



for(const acknowledged of [false,true]){
test(`native material library keeps scoped browsing, selection and original workflow links (${acknowledged?'acknowledged':'unknown'} write)`,async({page})=>{
  await page.setViewportSize({width:1920,height:1080});
  const queries:URL[]=[];
  const names=new Map<string,string>();
  let renameRequests=0,annotationCountsReads=0;
  let materialRevision=7;
  const warehouse='<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32"><path fill="#a9bdc8" d="M0 0h32v32H0z"/><path fill="#e2d5b9" d="M0 6h27v17H0z"/><path fill="#47586a" d="M0 22h32v10H0z"/><path fill="#566975" d="M1 10h7v10H1zm9 0h7v10h-7zm9 0h7v10h-7z"/><path stroke="#eae9cc" d="M1 28h4m3 0h4m3 0h4m3 0h4m3 0h2"/><path fill="#e3a44e" d="M6 17h8v5H6zm13 1h5v4h-5z"/><path fill="#1e293b" d="M7 21h2v2H7zm4 0h2v2h-2zm8 0h2v2h-2zm3 0h2v2h-2z"/></svg>';
  const sha='a'.repeat(64);
  const written:Record<string,unknown>[]=[];
  const originalBox={id:'existing',class_id:1,label:'person',x1:2,y1:2,x2:6,y2:6,source:'manual'};
  let formal={version:3,annotation_state:'annotated',annotation_scope:['person'],boxes:[originalBox]};
  const beforeWrite=formal;
  let receiptVisible=false;
  let releaseSlow!:()=>void,notifySlow!:()=>void;
  const slowGate=new Promise<void>(done=>{releaseSlow=done});
  const slowStarted=new Promise<void>(done=>{notifySlow=done});
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',async route=>{
    const url=new URL(route.request().url()),path=url.pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目甲'},{id:'q',name:'项目乙'}]});
    const project=path.includes('/projects/q/')?'q':'p';
    const row=(id:string)=>({id,filename:names.get(id)||id+'.png',width:32,height:32,annotation_state:'annotated',box_count:1,content_sha256:sha,quality_status:'processed',
      storage_source_id:'local',content_url:'/api/v61/projects/'+project+'/materials/'+id+'/content',
      thumbnail_url:'/api/v61/projects/'+project+'/materials/'+id+'/content/thumbnail',
      annotation_preview:[{label:'smoke',x1:1,y1:1,x2:7,y2:7}]});
    if(path==='/api/v47/projects/p/images/p1'&&route.request().method()==='PUT'){
      renameRequests++;
      expect(route.request().postDataJSON()).toEqual({name:'现场照片.png'});
      names.set('p1','现场照片.png');
      // The write may have committed even when the client misses the response.
      return route.abort('failed');
    }
    if(path.endsWith('/annotation-counts')){
      annotationCountsReads++;
      const term=url.searchParams.get('query');
      if(term==='慢查询'){await slowGate;return route.fulfill({json:{total:100,annotated:100,unannotated:0,confirmed_empty:0,unknown:0}}).catch(()=>{});}
      if(term==='新查询')return route.fulfill({status:503,json:{detail:'统计服务暂不可用'}});
      return route.fulfill({json:{total:96,annotated:55,unannotated:35,confirmed_empty:4,unknown:2}});
    }
    if(path.endsWith('/materials')){
      queries.push(url);
      const itemPage=Number(url.searchParams.get('page'));
      expect(url.searchParams.get('reader_view')).toBe('true');
      expect(url.searchParams.get('page_size')).toBe('48');
      const term=url.searchParams.get('query');
      const shrunk=formal.version===4&&url.searchParams.get('annotation_state')==='needs_review'&&!term;
      if(shrunk&&itemPage===2)return route.fulfill({status:400,json:{detail:'page 2 exceeds total_pages 1'}});
      if(term==='慢查询'){notifySlow();await slowGate;}
      const id=term==='慢查询'?'stale':term==='新查询'?'fresh':project+itemPage;
      return route.fulfill({json:{ok:true,project_id:project,page:itemPage,page_size:48,total:shrunk?48:96,total_pages:shrunk?1:2,has_next:!shrunk&&itemPage===1,items:[row(id)],repository_revision:materialRevision}}).catch(()=>{});
    }
    if(path.endsWith('/annotation-selections/summary')){
      const {image_ids,excluded_image_ids}=route.request().postDataJSON();
      expect(project).toBe('p');
      expect([['p1','p2'],['p2']]).toContainEqual(image_ids.slice().sort());
      expect(excluded_image_ids).toEqual([]);
      return route.fulfill({json:{count:image_ids.length,state_counts:{annotated:image_ids.length},repository_revision:materialRevision}});
    }
    if(path.endsWith('/labels'))return route.fulfill({json:{items:[{code:'smoke',class_id:0},{code:'person',class_id:1}]}});
    if(path.includes('/annotations/')){
      const id=path.split('/').at(-1)!;
      if(route.request().method()==='POST'){
        expect(id).toBe('p2');
        const body=route.request().postDataJSON();
        written.push(body);
        expect(body.expected_version).toBe(3);
        expect(body.source_content_sha256).toBe(sha);
        expect(body.annotation_state).toBe('annotated');
        expect(body.reviewed_label_codes).toEqual([]);
        expect(body.boxes[0]).toEqual(originalBox);
        formal={...formal,version:4,boxes:body.boxes.map((box:typeof originalBox)=>({...box,source:box.source||'manual'}))};
        if(acknowledged)return route.fulfill({json:{ok:true,image:row(id),annotation:formal}});
        return route.abort('failed');
      }
      if(!url.searchParams.has('reader_view'))return route.fulfill({json:{ok:true,image:row(id),
        annotation:id==='p2'?(receiptVisible?formal:beforeWrite):{version:0,boxes:[],annotation_state:'unannotated',annotation_scope:[]}}});
      expect(url.searchParams.get('reader_view')).toBe('true');
      return route.fulfill({json:{ok:true,project_id:id==='foreign'?'q':project,image:row(id),annotation:{boxes:row(id).annotation_preview,annotation_state:'annotated'},boxes_total:1}});
    }
    if(url.searchParams.has('expected_sha256')){
      expect(url.searchParams.get('expected_sha256')).toBe(sha);
      return route.fulfill({contentType:'image/svg+xml',body:warehouse});
    }
    if(path.endsWith('/history'))return route.fulfill({json:{page:1,page_size:20,total:1,items:[{task_id:'frozen-task',role:'test'}]}});
    if(path.includes('/content'))return route.fulfill({contentType:'image/svg+xml',body:warehouse});
    return route.fulfill({status:404,json:{detail:'unexpected request'}});
  });
  await page.goto('/app/#/projects/p/materials?label=smoke&annotation_state=needs_review&quality_status=processed&source_batch_id=zip-1&dataset_id=dataset-p');
  await page.getByRole('button',{name:'标注统计',exact:true}).click();
  const counts=page.getByRole('status').filter({hasText:'当前范围 共 96 张'});
  await expect(counts).toContainText('已标注 55');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('heading',{name:'素材库',exact:true})).toBeVisible();
  const image=page.getByRole('img',{name:'p1.png',exact:true});
  await expect(image).toHaveAttribute('loading','lazy');
  for(const [key,value] of Object.entries({label:'smoke',annotation_state:'needs_review',quality_status:'processed',source_batch_id:'zip-1',dataset_id:'dataset-p'}))
    expect(queries[0].searchParams.get(key)).toBe(value);
  const firstCard=page.locator('.material-card').filter({hasText:'p1.png'});
  await firstCard.hover();
  await expect(firstCard.getByRole('button',{name:'标注',exact:true})).toBeVisible();
  await firstCard.getByRole('button',{name:'更多操作 p1.png',exact:true}).click();
  await page.getByRole('menuitem',{name:'改名',exact:true}).click();
  await page.getByRole('textbox',{name:'新素材名称'}).fill('现场照片.png');
  await page.getByRole('button',{name:'保存名称'}).click();
  await expect(page.getByText('未收到改名回执，请核对当前名称。')).toBeVisible();
  await page.getByRole('button',{name:'核对名称',exact:true}).click();
  await expect(page.getByRole('img',{name:'现场照片.png',exact:true})).toBeVisible();
  expect(renameRequests).toBe(1);
  expect(queries).toHaveLength(1);
  const countsAfterLookup=annotationCountsReads;
  await page.getByRole('button',{name:'选择本页'}).click();
  await page.getByRole('button',{name:'下一页',exact:true}).click();
  await expect(page.getByRole('img',{name:'p2.png',exact:true})).toBeVisible();
  await expect(page).toHaveURL(/dataset_id=dataset-p.*page=2/);
  expect(annotationCountsReads).toBe(countsAfterLookup);
  await page.getByRole('button',{name:'选择本页'}).click();
  await page.getByRole('button',{name:'列表',exact:true}).click();
  await expect(page.locator('.material-results')).toHaveClass(/list/);
  await uxSample(page,'materials-selected');
  if(process.env.MC_UX_SAMPLE_EVIDENCE){
    const filter=page.getByRole('combobox',{name:'标注状态',exact:true});
    await page.locator('.el-select__wrapper').filter({has:filter}).click();
    await expect(page.getByRole('listbox',{name:'标注状态',exact:true})).toBeVisible();
    await uxSample(page,'materials-filter-open');
    await filter.press('Escape');
    await expect(page.getByRole('listbox',{name:'标注状态',exact:true})).toBeHidden();
  }
  await page.getByRole('button',{name:'预览 p2.png',exact:true}).click();
  const drawer=page.locator('.el-dialog').filter({has:page.locator('.detail-overview')});
  await expect(drawer.getByRole('heading',{name:'p2.png'})).toBeVisible();
  await expect(drawer.getByRole('img',{name:'p2.png'})).toHaveAttribute('src','/api/v61/projects/p/materials/p2/content?expected_sha256='+sha);
  await expect(drawer.locator('svg rect')).toHaveCount(1);
  await uxSample(page,'materials-detail');
  await drawer.getByRole('tab',{name:'使用记录',exact:true}).click();
  await drawer.getByRole('button',{name:'读取历史使用记录'}).click();
  await expect(drawer.getByText('frozen-task')).toBeVisible();
  await page.reload();
  await expect(drawer.getByRole('heading',{name:'p2.png'})).toBeVisible();
  await expect(page.getByText('已选 2 张',{exact:false}).first()).toBeVisible();
  await drawer.getByRole('button',{name:'标注',exact:true}).click();
  await expect(page).toHaveURL(/materials\/annotate.*image=p2/);
  const editor=page.getByRole('region',{name:'正式人工标注编辑'});
  const draw=editor.getByRole('button',{name:'画框',exact:true});
  await expect(draw).toBeEnabled();
  await expect(editor.locator('svg.a9s-annotationlayer')).toHaveCount(1);
  const boxes=editor.locator('.a9s-annotation[data-id]');
  await expect(boxes).toHaveCount(1);
  await expect(boxes).toHaveAttribute('data-id','existing');
  await page.screenshot({path:'../test-results/vue-catalog/native-formal-annotation.png',animations:'disabled'});
  await uxSample(page,'formal-annotation-workbench');
  await editor.getByLabel('显示类别').selectOption('smoke');
  await expect(boxes).toHaveCount(0);
  await draw.click();
  const frame=await editor.locator('.editor-world img').boundingBox();
  if(!frame)throw new Error('原图未渲染');
  const x=(value:number)=>frame.x+frame.width*value/32;
  const y=(value:number)=>frame.y+frame.height*value/32;
  // Annotorious 3.9.5 accepts quick drags only when the image-space area exceeds 100 px².
  await page.mouse.move(x(10),y(10));await page.mouse.down();await page.mouse.move(x(24),y(20),{steps:8});await page.mouse.up();
  await expect(boxes).toHaveCount(1);
  await page.reload();
  await expect(editor.getByText('已恢复此标签页的未保存草稿。')).toBeVisible();
  await expect(editor.getByRole('button',{name:'选择第2个框'})).toBeVisible();
  expect(written).toHaveLength(0);
  await editor.getByLabel('显示类别').selectOption('smoke');
  await page.evaluate(()=>{
    const set=Storage.prototype.setItem;
    Storage.prototype.setItem=function(key,value){
      if(key.startsWith('formal-annotation-draft:')&&JSON.parse(value).pending){
        Storage.prototype.setItem=set;
        throw new DOMException('Storage unavailable','QuotaExceededError');
      }
      return set.call(this,key,value);
    };
  });
  await editor.getByRole('button',{name:'保存标注',exact:true}).click();
  await expect(editor.getByRole('alert')).toContainText('未提交正式标注');
  expect(written).toHaveLength(0);
  await editor.getByRole('button',{name:'保存标注',exact:true}).click();
  await expect(editor.getByRole('button',{name:'核对保存结果'})).toBeVisible();
  if(acknowledged)await expect(editor.getByText(/尚未读到原保存回执/)).toBeVisible();
  await editor.getByRole('button',{name:'核对保存结果'}).click();
  await expect(editor.getByText(/尚未读到原保存回执/)).toBeVisible();
  await expect(editor.getByRole('button',{name:'保存标注',exact:true})).toBeDisabled();
  expect(written).toHaveLength(1);
  receiptVisible=true;
  await editor.getByRole('button',{name:'核对保存结果'}).click();
  await expect(editor.getByRole('heading',{name:'现场照片.png'})).toBeVisible();
  expect(written).toHaveLength(1);
  expect(formal.boxes).toHaveLength(2);
  expect(formal.boxes[1].x1).toBeCloseTo(10,0);
  expect(formal.boxes[1].x2).toBeCloseTo(24,0);
  expect(formal.boxes[1].y2).toBeCloseTo(20,0);
  await expect(boxes).toHaveCount(0);
  await page.getByRole('button',{name:'返回素材库',exact:true}).click();
  await expect(page.locator('svg.a9s-annotationlayer')).toHaveCount(0);
  await expect(drawer.getByRole('heading',{name:'p2.png'})).toBeVisible();
  await expect(page).toHaveURL(/materials\?.*annotation_state=needs_review.*dataset_id=dataset-p/);
  await expect.poll(()=>queries.at(-1)?.searchParams.get('page')).toBe('1');
  await drawer.getByRole('button',{name:'关闭',exact:true}).click();
  const search=page.getByRole('textbox',{name:'素材名称'});
  await search.fill('慢查询');
  await search.press('Enter');
  await slowStarted;
  await search.fill('新查询');
  await search.press('Enter');
  await expect(page.getByRole('img',{name:'fresh.png',exact:true})).toBeVisible();
  releaseSlow();
  await page.getByRole('button',{name:'标注统计',exact:true}).click();
  await expect(page.getByRole('alert').filter({hasText:'标注状态统计读取失败'})).toContainText('统计服务暂不可用');
  await expect(page.getByRole('img',{name:'stale.png',exact:true})).toHaveCount(0);
  await expect(page.locator('.selection-count')).toContainText('已选 2 张');
  await page.locator('.selection-count').click();
  const summary=page.getByRole('dialog',{name:'已选素材摘要',exact:true});
  await summary.getByRole('button',{name:'移除',exact:true}).first().click();
  await summary.getByRole('button',{name:'关闭',exact:true}).click();
  await expect(page.locator('.selection-count')).toContainText('已选 1 张');
  await page.locator('.session-tools .el-select__wrapper').click();
  await page.getByRole('option',{name:'项目乙',exact:true}).click();
  await expect(page).toHaveURL(/projects\/q\/materials/);
  await expect(page.getByRole('img',{name:'q1.png',exact:true})).toBeVisible();
  // The previous project's explicit selection must not leak into the new project as an empty bar.
  await expect(page.locator('.selection-count')).toHaveCount(0);
  await expect(page.locator('.selected-materials')).toHaveCount(0);
  await expect(page.getByRole('button',{name:/^删除所选 \d+ 张$/})).toHaveCount(0);
  await page.goto('/app/#/projects/p/materials?detail=foreign');
  await expect(page.getByRole('dialog',{name:'素材详情',exact:true}).getByText('素材响应项目身份不一致')).toBeVisible();
  materialRevision++;
  await page.reload();
  await expect(page.getByText('素材库修订已变化，请重新选择素材。')).toBeVisible();
  await expect(page.locator('.selection-count')).toHaveCount(0);
  await expect(page.locator('.selected-materials')).toHaveCount(0);
  await expect(page.getByRole('button',{name:/^删除所选 \d+ 张$/})).toHaveCount(0);
});
}

test('clearing formal boxes autosaves pending annotation and keeps undo available',async({page})=>{
  const sha='a'.repeat(64);
  const box={id:'existing',class_id:1,label:'person',x1:2,y1:2,x2:18,y2:18,source:'manual'};
  let annotation={version:3,annotation_state:'annotated',annotation_scope:['person'],boxes:[box]};
  const writes:Record<string,unknown>[]=[];
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',route=>{
    const url=new URL(route.request().url()),path=url.pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目甲'}]});
    if(path.endsWith('/labels'))return route.fulfill({json:{items:[{code:'person',class_id:1}]}});
    if(path.includes('/content'))return route.fulfill({contentType:'image/svg+xml',
      body:'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"><rect width="32" height="32" fill="white"/></svg>'});
    if(path.endsWith('/annotations/p1')){
      if(route.request().method()==='POST'){
        const payload=route.request().postDataJSON();
        writes.push(payload);
        expect(payload.expected_version).toBe(annotation.version);
        expect(payload.source_content_sha256).toBe(sha);
        annotation={version:annotation.version+1,annotation_state:payload.annotation_state,
          annotation_scope:payload.reviewed_label_codes,boxes:payload.boxes};
      }
      return route.fulfill({json:{ok:true,annotation,image:{id:'p1',filename:'p1.png',width:32,height:32,
        annotation_state:annotation.annotation_state,content_sha256:sha}}});
    }
    if(path.endsWith('/materials')){
      const items=annotation.annotation_state==='annotated'
        ?[{id:'p1',filename:'p1.png',width:32,height:32,annotation_state:'annotated',content_sha256:sha}]:[];
      return route.fulfill({json:{ok:true,project_id:'p',page:1,page_size:48,total:items.length,total_pages:1,has_next:false,items}});
    }
    return route.fulfill({status:404,json:{detail:'unexpected '+path}});
  });
  await page.goto('/app/#/projects/p/materials/annotate?image=p1&annotation_state=annotated');
  const editor=page.getByRole('region',{name:'正式人工标注编辑'});
  await editor.getByRole('button',{name:'清空标注框',exact:true}).click();
  await page.getByRole('dialog',{name:'清空标注框'}).getByRole('button',{name:'清空标注框'}).click();
  await expect(editor.getByText('已自动保存正式标注',{exact:true})).toBeVisible();
  expect(writes[0]).toMatchObject({annotation_state:'unannotated',boxes:[],reviewed_label_codes:[]});
  await expect(editor.getByRole('button',{name:'确认所选类别无目标'})).toBeDisabled();
  await expect(page).toHaveURL(/image=p1/);
  await editor.getByRole('button',{name:'撤销',exact:true}).click();
  await expect.poll(()=>writes.length).toBe(2);
  expect(writes[1]).toMatchObject({annotation_state:'annotated',boxes:[box],expected_version:4});
  await editor.getByRole('button',{name:'删除第1个框'}).click();
  await expect.poll(()=>writes.length).toBe(3);
  expect(writes[2]).toMatchObject({annotation_state:'unannotated',boxes:[],expected_version:5});
});

test('material deep links retain the exact annotation filter for rows and counts', async ({page}, info) => {
  const reads: Array<{kind: string; project: string; state: string | null; dataset: string | null; batch: string | null; processing: string | null}> = [];
  await page.setViewportSize({width:1440, height:900});
  await page.route('**/app/**', route => {
    const path = new URL(route.request().url()).pathname.slice(5) || 'index.html';
    return route.fulfill({path:resolve('../static/vue-app', path), contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**', route => {
    const url = new URL(route.request().url());
    if (url.pathname === '/api/auth/session') return route.fulfill({json:{authenticated:true, user:{username:'tester'}}});
    if (url.pathname === '/api/projects') return route.fulfill({json:[{id:'p', name:'项目甲'}, {id:'q', name:'项目乙'}]});
    const match = /^\/api\/v61\/projects\/([^/]+)\/materials(?:\/(annotation-counts))?$/.exec(url.pathname);
    if (!match) return route.fulfill({json:{items:[]}});
    const [, project, countRoute] = match;
    const state = url.searchParams.get('annotation_state');
    const dataset = url.searchParams.get('dataset_id');
    const batch = url.searchParams.get('source_batch_id');
    const processing = url.searchParams.get('processing_status');
    reads.push({kind:countRoute?'counts':'rows', project, state, dataset, batch, processing});
    const matching = {id:`${project}-${state || 'unfiltered'}`, filename:`${state || 'unfiltered'}.png`, annotation_state:state || 'annotated'};
    const other = {id:`${project}-other`, filename:'other.png', annotation_state:'annotated'};
    const items = state ? [matching] : [matching, other];
    const total = items.length;
    if (countRoute) return route.fulfill({json:{total, annotated:state?0:2, unannotated:0, confirmed_empty:state==='confirmed_empty'?1:0, unknown:state==='partial'?1:0}});
    return route.fulfill({json:{ok:true, project_id:project, page:1, page_size:48, total, total_pages:1, has_next:false, repository_revision:7, items}});
  });
  for (const [project, dataset, state, label] of [
    ['p', 'dataset-p', 'confirmed_empty', '已确认无目标'],
    ['q', 'dataset-q', 'partial', '标注范围不完整'],
  ]) {
    reads.length = 0;
    const processing = project === 'q' ? 'processed' : null;
    const query = new URLSearchParams({annotation_state:state, dataset_id:dataset});
    if (processing) query.set('processing_status', processing);
    await page.goto(`/app/#/projects/${project}/materials?${query}`);
    const expected = {project, state, dataset, batch:null, processing};
    await expect.poll(() => reads).toEqual(expect.arrayContaining([{kind:'rows', ...expected}, {kind:'counts', ...expected}]));
    expect(reads.every(read => read.project === project && read.state === state)).toBe(true);
    const chip = page.getByRole('button', {name:`移除筛选 标注：${label}`});
    await expect(chip).toBeVisible();
    await expect(page.locator('.material-card')).toHaveCount(1);
    await expect(page.locator('.material-card')).toContainText(`${state}.png`);
    await expect(page).toHaveURL(new RegExp(`annotation_state=${state}`));

    await page.getByRole('button', {name:'标注统计', exact:true}).click();
    await expect(page.getByRole('status').filter({hasText:'当前范围 共 1 张'})).toBeVisible();
    await page.keyboard.press('Escape');
    await page.locator('.filter-trigger').click();
    await page.getByRole('textbox', {name:'导入批次'}).fill('batch-1');
    await page.getByRole('button', {name:'应用筛选', exact:true}).click();
    await expect.poll(() => reads.slice(-2)).toEqual(expect.arrayContaining([
      {kind:'rows', ...expected, batch:'batch-1'}, {kind:'counts', ...expected, batch:'batch-1'},
    ]));
    if (project === 'p') await page.getByRole('group', {name:'已应用筛选'}).screenshot({path:info.outputPath('material-filter-scope.png')});

    await chip.click();
    await expect(chip).toHaveCount(0);
    await expect(page).not.toHaveURL(/annotation_state=/);
    await expect.poll(() => reads.slice(-2)).toEqual(expect.arrayContaining([
      {kind:'rows', ...expected, state:null, batch:'batch-1'}, {kind:'counts', ...expected, state:null, batch:'batch-1'},
    ]));
    await expect(page.locator('.material-card')).toHaveCount(2);
  }
});

test('material evidence shows varied images, GT and cross-page selection',async({page},info)=>{
  const scenes=[
    {id:'warehouse',width:640,height:360,boxes:[{label:'forklift',x1:70,y1:150,x2:260,y2:300},{label:'person',x1:420,y1:100,x2:480,y2:310}]},
    {id:'vehicle',width:480,height:320,boxes:[{label:'truck',x1:90,y1:110,x2:390,y2:270},{label:'helmet',x1:25,y1:95,x2:65,y2:140}]},
    {id:'helmets',width:400,height:500,boxes:[{label:'helmet',x1:80,y1:60,x2:160,y2:140},{label:'helmet',x1:240,y1:90,x2:320,y2:170}]},
    {id:'loading',width:720,height:400,boxes:[{label:'person',x1:120,y1:100,x2:210,y2:350},{label:'pallet',x1:380,y1:220,x2:660,y2:350}]},
  ];
  const templates=[...scenes];
  const fixtures=Array.from({length:48},(_,i)=>{
    const base=templates[i===0?0:i===24?2:i%templates.length];
    return {...base,id:i===0?'warehouse':i===24?'helmets':`${base.id}-${String(i+1).padStart(2,'0')}`};
  });
  const row=(scene:typeof scenes[number])=>({...scene,filename:scene.id+'.svg',annotation_state:'annotated',box_count:scene.boxes.length,annotation_preview:scene.boxes,labels:scene.boxes.map(box=>box.label),quality_status:'processed',storage_source_id:'local',thumbnail_url:`/api/v61/projects/p/materials/${scene.id}/content/thumbnail`});
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',route=>{
    const url=new URL(route.request().url()),path=url.pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目甲'}]});
    if(path.endsWith('/annotation-counts'))return route.fulfill({json:{total:48,annotated:48,unannotated:0,confirmed_empty:0,unknown:0}});
    if(path.endsWith('/materials')){const n=Number(url.searchParams.get('page')||1);return route.fulfill({json:{ok:true,project_id:'p',page:n,page_size:24,total:48,total_pages:2,has_next:n===1,repository_revision:15,items:fixtures.slice((n-1)*24,n*24).map(row)}})}
    if(path.endsWith('/annotations/warehouse'))return route.fulfill({json:{ok:true,project_id:'p',image:row(scenes[0]),
      annotation:{annotation_state:'annotated',boxes:scenes[0].boxes},boxes_total:2,boxes_truncated:false}});
    if(path.includes('/content')){
      const scene=fixtures.find(item=>path.includes('/'+item.id+'/'))!;
      const shape:Record<string,string>={
        forklift:'<path fill="#e5aa3f" d="M5 39h64V55H5zM11 18h38v29H11z"/><path fill="#345261" d="M16 23h27v14H16zM63 6h7v47h-7zM71 50h23v4H71z"/><circle fill="#24313b" cx="20" cy="56" r="8"/><circle fill="#24313b" cx="59" cy="56" r="8"/>',
        person:'<circle fill="#e9b47d" cx="50" cy="11" r="10"/><path fill="#f3bf42" d="M32 22h36l12 39H20z"/><path fill="#35556a" d="M34 54h32l5 44H53l-3-25-4 25H29z"/>',
        truck:'<rect x="9" y="23" width="59" height="45" rx="4" fill="#d1dbe0"/><path fill="#346485" d="M68 36h17l12 18v19H68z"/><path fill="#a1cde0" d="M73 40h11l8 13H73z"/><path stroke="#8a9aa5" d="M15 31h47m-47 8h47m-47 8h47m-47 8h47"/><circle fill="#293741" cx="26" cy="76" r="9"/><circle fill="#293741" cx="83" cy="76" r="9"/>',
        helmet:'<path d="M17 63a33 35 0 0 1 66 0H17zm-8 2h82v12H9z" fill="#eebc43"/><path d="M45 34h8v26h-8z" fill="#d59428"/>',
        pallet:'<rect x="5" y="72" width="90" height="17" fill="#815636"/><path d="M10 26h37v43H10zM51 18h40v51H51z" fill="#b78357"/><path d="M24 26h9v43h-9zM65 18h10v51H65z" fill="#dfc39a"/>',
      };
      const subjects=scene.boxes.map(box=>`<svg x="${box.x1}" y="${box.y1}" width="${box.x2-box.x1}" height="${box.y2-box.y1}" viewBox="0 0 100 100" preserveAspectRatio="none">${shape[box.label]}</svg>`).join('');
      const lights=[.16,.39,.62,.85].map(x=>`<path d="M${scene.width*x} 26h${scene.width*.12}" stroke="#f8f3df" stroke-width="8"/>`).join('');
      const floor=scene.height*.69;
      const setting=`<rect width="100%" height="100%" fill="#c5ced0"/><path d="M0 0h${scene.width}v64H0z" fill="#607882"/>${lights}<path d="M0 ${floor}H${scene.width}V${scene.height}H0z" fill="#78878b"/><path d="M0 ${floor+30}h${scene.width}" stroke="#ebd89b" stroke-width="3" stroke-dasharray="20 10"/>`;
      return route.fulfill({contentType:'image/svg+xml',body:`<svg xmlns="http://www.w3.org/2000/svg" width="${scene.width}" height="${scene.height}">${setting}${subjects}</svg>`});
    }
    return route.fulfill({status:404,json:{detail:'unexpected request'}});
  });
  await page.goto('/app/#/projects/p/materials');
  const first=page.locator('.material-card').first();
  await expect(first.getByRole('img',{name:'warehouse.svg'})).toHaveJSProperty('naturalWidth',640);
  await expect(first.locator('svg.box-layer')).toHaveAttribute('viewBox','0 0 640 360');
  await expect(first.locator('svg.box-layer rect')).toHaveCount(2);
  for(const [width,height,columns] of [[1280,720,4],[1440,900,5],[390,844,2]]){
    await page.setViewportSize({width,height});
    await expect.poll(()=>page.locator('.material-results').evaluate(node=>getComputedStyle(node).gridTemplateColumns.split(' ').length)).toBe(columns);
    await page.screenshot({path:info.outputPath(`gallery-${width}x${height}.png`),animations:'disabled'});
  }
  await page.setViewportSize({width:1440,height:900});
  await first.hover();
  await page.locator('label.el-checkbox').filter({has:page.getByRole('checkbox',{name:'选择 warehouse.svg'})}).click();
  await expect(page.getByRole('checkbox',{name:'选择 warehouse.svg'})).toBeChecked();
  await page.screenshot({path:info.outputPath('gallery-selected-1440x900.png'),animations:'disabled'});
  await page.getByRole('button',{name:'下一页',exact:true}).click();
  await expect(page.getByRole('img',{name:'helmets.svg'})).toHaveJSProperty('naturalHeight',500);
  await page.locator('.material-card').filter({hasText:'helmets.svg'}).hover();
  await page.locator('label.el-checkbox').filter({has:page.getByRole('checkbox',{name:'选择 helmets.svg'})}).click();
  await expect(page.getByRole('checkbox',{name:'选择 helmets.svg'})).toBeChecked();
  await expect(page.locator('.selection-count')).toContainText('已选 2 张');
  await page.locator('.selection-count').click();
  const summary=page.getByRole('dialog',{name:'已选素材摘要',exact:true});
  await summary.getByRole('listitem').filter({hasText:/^warehouse/}).getByRole('button',{name:'查看素材',exact:true}).click();
  await expect(page.getByRole('heading',{name:'warehouse.svg'})).toBeVisible();
  await page.getByRole('dialog',{name:'warehouse.svg',exact:true}).getByRole('button',{name:'关闭',exact:true}).click();
  await expect(page.getByRole('button',{name:'删除所选 2 张'})).toBeVisible();
  await page.getByRole('textbox',{name:'素材名称'}).scrollIntoViewIfNeeded();
  await uxSample(page,'materials-evidence-grid');
  await page.getByRole('button',{name:'列表',exact:true}).click();
  await page.getByRole('button',{name:'筛选',exact:true}).click();
  await expect(page.getByText('导入批次',{exact:true})).toBeVisible();
  await expect(page.locator('.selection-count')).toContainText('已选 2 张');
  await expect(page.getByRole('button',{name:'删除所选 2 张'})).toBeVisible();
  await uxSample(page,'materials-evidence-list-filters');
  const date=page.getByRole('combobox',{name:'起始日期'});
  await date.click();
  await expect(page.locator('.el-picker-panel').filter({visible:true})).toBeVisible();
  await uxSample(page,'materials-date-open');
  await date.press('Escape');
  await expect(page.locator('.el-picker-panel').filter({visible:true})).toHaveCount(0);
});
