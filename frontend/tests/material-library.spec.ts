import {test,expect} from '@playwright/test';
import {fixture} from './fixture';
test('embedded material library uses the shared gallery, lazy images and explicit GT detail',async({page},info)=>{
 const reads:string[]=[];const box={x1:64,y1:48,x2:320,y2:240,label:'smoke'};
 const row=(i:number)=>({id:`m${i}`,filename:`合成素材 ${i}.jpg`,width:640,height:480,annotation_state:'annotated',box_count:40,annotation_preview:[box],thumbnail_url:`/api/v61/projects/p/materials/m${i}/content/thumbnail?edge=384`,content_url:`/api/v61/projects/p/materials/m${i}/content`,labels:['smoke']});
 await page.route('**/material-fixture*',r=>r.fulfill({contentType:'text/html',body:fixture}));
 await page.route('**/api/**',r=>{const u=new URL(r.request().url());reads.push(u.pathname+u.search);if(u.pathname==='/api/auth/session')return r.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});if(u.pathname.includes('/content'))return r.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="480"><rect width="640" height="480" fill="#e4e9f2"/><rect x="64" y="48" width="256" height="192" fill="#b6c7e5"/></svg>'});if(u.pathname.includes('/annotations/')){const id=u.pathname.split('/').at(-1)!;return r.fulfill({json:{ok:true,project_id:'p',image:row(Number(id.slice(1))),annotation:{boxes:Array.from({length:40},()=>box),annotation_state:'annotated',annotation_version:9},boxes_total:40,boxes_truncated:false}})}if(u.pathname==='/api/v61/projects/p/materials'){const p=Number(u.searchParams.get('page')||1),items=Array.from({length:p===1?48:1},(_,i)=>row(i+(p===1?0:48)));return r.fulfill({json:{ok:true,project_id:'p',items,total:49,page:p,page_size:48,total_pages:2,has_next:p===1}})}return r.fulfill({json:{ok:true,items:[],page:1,page_size:10,total:0,revision:1,templates:[]}})});
 await page.goto('/material-fixture?vue_material_library=1');await page.waitForFunction(()=>window.fixtureReady);await page.evaluate(()=>window.setPage('素材库正式浏览'));
 const library=page.getByRole('region',{name:'素材库浏览',exact:true});
 await expect(library).toBeVisible();
 await expect(library.getByRole('tablist',{name:'素材状态',exact:true})).toBeVisible();
 await expect(library.locator('.material-card')).toHaveCount(48);
 await expect(page.getByRole('link',{name:'上传素材',exact:true})).toBeVisible();await expect(page.getByRole('button',{name:'更多操作',exact:true})).toBeVisible();
 await expect(page.getByRole('link',{name:/原生标注|原生标签管理|进入正式素材库|正式 ZIP 数据集导入/})).toHaveCount(0);
 expect(reads.some(url=>url.includes('/annotations/'))).toBe(false);expect(reads.some(url=>/\/content$/.test(url))).toBe(false);
 await page.setViewportSize({width:1440,height:900});await page.screenshot({path:info.outputPath('embedded-material-library-gallery-1440x900.png'),animations:'disabled'});
 await page.locator('.material-card').first().getByRole('button',{name:'预览 合成素材 0.jpg',exact:true}).click();
 const detail=page.getByRole('dialog',{name:'合成素材 0.jpg',exact:true});
 await expect(detail.getByRole('button',{name:'放大图片',exact:true})).toBeVisible();await expect(detail.locator('.full .box-layer rect')).toHaveCount(40);
 await expect(detail.locator('.full .box-layer')).toHaveAttribute('viewBox','0 0 640 480');await expect(detail.locator('.full .box-layer rect').first()).toHaveAttribute('width','256');
 await detail.getByRole('button',{name:'关闭',exact:true}).click();await expect(detail).toBeHidden();
 await page.getByRole('button',{name:'下一页',exact:true}).click();await expect(page.locator('.material-card')).toHaveCount(1);await expect(page.getByText('共 49 张素材',{exact:true})).toBeVisible();
 await page.getByRole('button',{name:'上一页',exact:true}).click();await page.getByRole('textbox',{name:'素材名称',exact:true}).fill('合成');
 await expect.poll(()=>reads.some(url=>url.includes('query=%E5%90%88%E6%88%90')||url.includes('query=合成'))).toBe(true);
 for(const width of [1366,768]){await page.setViewportSize({width,height:1000});await expect.poll(()=>page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);await page.screenshot({path:`../test-results/vue-catalog/material-library-${width}.png`,fullPage:true,animations:'disabled'})}
 for(const kind of ['正样本','负样本']){
  const tab=library.getByRole('tab',{name:kind,exact:true});
  await tab.click();await expect(tab).toHaveAttribute('aria-selected','true');
  await expect.poll(()=>reads.some(url=>url.includes(`sample_kind=${kind==='正样本'?'positive':'negative'}`)&&!url.includes('annotation_state='))).toBe(true);
 }
});
