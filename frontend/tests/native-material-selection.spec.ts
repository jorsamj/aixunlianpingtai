import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

test('material selection supports invert page and exclude page selected',async({page})=>{
  let summaryRevision=8;
  const row=(id:string)=>({id,filename:id+'.png',width:32,height:32,annotation_state:'annotated',box_count:1,content_sha256:'a'.repeat(64),quality_status:'processed',storage_source_id:'local',content_url:'/api/v61/projects/p/materials/'+id+'/content',thumbnail_url:'/api/v61/projects/p/materials/'+id+'/content/thumbnail',annotation_preview:[],dataset_id:'ds-fire',source_batch_id:'batch-7'});
  await page.route('**/app/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
  });
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
    if(path.endsWith('/materials'))return route.fulfill({json:{ok:true,project_id:'p',page:1,page_size:48,total:2,total_pages:1,has_next:false,items:[row('m1'),row('m2')]}});
    if(path.endsWith('/annotation-selections')){
      expect(route.request().postDataJSON()).toEqual({query:'',labels:[],annotation_state:null,image_ids:[],excluded_image_ids:[]});
      return route.fulfill({json:{selection_ref:'materials-frozen',count:2,repository_revision:7}});
    }
    if(path.endsWith('/annotation-selections/summary')){
      expect(route.request().postDataJSON()).toEqual({image_ids:[],previous_ref:'materials-frozen',excluded_image_ids:['m1']});
      return route.fulfill({json:{count:1,repository_revision:summaryRevision,state_counts:{annotated:1}}});
    }
    if(path.endsWith('/annotation-selections/membership')){
      expect(route.request().postDataJSON().selection_ref).toBe('materials-frozen');
      return route.fulfill({json:{items:['m1','m2']}});
    }
    if(path==='/api/projects/p/annotations/m1')return route.fulfill({json:{ok:true,project_id:'p',image:row('m1'),annotation:{boxes:[],annotation_state:'annotated'},boxes_total:0,boxes_truncated:false}});
    if(path.endsWith('/status-counts'))return route.fulfill({json:{total:2,annotated:2,boxes:2,unprocessed:0,processed:2,revision:1}});
    if(path.endsWith('/labels'))return route.fulfill({json:{items:[{code:'fire',class_id:0}]}});
    return route.fulfill({json:{ok:true,items:[]}});
  });
  await page.goto('/app/#/projects/p/materials');
  await expect(page.getByText('m1.png')).toBeVisible();
  await expect(page.getByText('已标注 2 · 待处理 0 · 检测框 2')).toBeVisible();
  await expect(page.getByText('数据集 ds-fire · 批次 batch-7').first()).toBeVisible();
  await page.getByLabel('素材名称').fill('m1');
  await page.getByRole('button',{name:'重置筛选'}).click();
  await expect(page.getByLabel('素材名称')).toHaveValue('');
  await page.getByRole('button',{name:'详情'}).first().click();
  const drawer=page.getByRole('dialog',{name:'素材详情'});
  await expect(drawer).toContainText('数据集ds-fire');
  await drawer.getByRole('button',{name:'返回素材库'}).click();
  await page.getByRole('button',{name:'选择本页'}).click();
  await expect(page.getByText('已选素材摘要 · 2 张')).toBeVisible();
  await page.getByRole('button',{name:'反选本页'}).click();
  await expect(page.getByText('已选素材摘要 · 2 张')).toHaveCount(0);
  await page.getByRole('button',{name:'选择本页'}).click();
  await page.getByRole('button',{name:'排除本页已选'}).click();
  await expect(page.getByText('已选素材摘要 · 2 张')).toHaveCount(0);
  await page.getByRole('button',{name:'全选筛选结果'}).click();
  await expect(page.locator('.selection-count')).toContainText('已选 2 张');
  await page.getByRole('button',{name:'反选本页'}).click();
  await expect(page.locator('.selection-count')).toContainText('已选 0 张');
  await page.getByRole('button',{name:'反选本页'}).click();
  await expect(page.locator('.selection-count')).toContainText('已选 2 张');
  await page.locator('.material-card').filter({hasText:'m1.png'}).locator('label.el-checkbox').click();
  await expect(page.locator('.selection-count')).toContainText('已排除 1 张');
  await page.reload();
  await expect(page.locator('.selection-count')).toContainText('已排除 1 张');
  await expect(page.locator('.material-card').filter({hasText:'m1.png'}).getByRole('checkbox')).not.toBeChecked();
  await page.getByRole('button',{name:'AI 预标注',exact:true}).click();
  await expect(page.getByRole('alert').filter({hasText:'筛选范围或排除项已变化'})).toBeVisible();
  await expect(page.locator('.selection-count')).toContainText('已排除 1 张');
  summaryRevision=7;
  await page.getByRole('button',{name:'AI 预标注',exact:true}).click();
  await expect(page).toHaveURL(/material_scope=frozen/);
  await expect(page.getByText(/冻结引用 2 张/)).toContainText('手动排除 1 张');
  await page.reload();
  await expect(page.getByText(/冻结引用 2 张/)).toContainText('手动排除 1 张');
  await expect(page.locator('.material-choice article').filter({hasText:'m1.png'}).getByRole('checkbox')).not.toBeChecked();
  await page.goto('/app/#/projects/p/materials');
  await page.getByRole('textbox',{name:'素材名称'}).fill('m2');
  await page.getByRole('button',{name:'查询素材'}).click();
  await expect(page.locator('.selection-count')).toHaveText('已选 0 张');
});
