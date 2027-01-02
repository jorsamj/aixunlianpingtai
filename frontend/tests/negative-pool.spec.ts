import {uxSample} from './ux-sample-evidence';
import {test,expect} from '@playwright/test';
import {fixture} from './fixture';
test('algorithm pool unknown write recovers exact receipt, then scoped removal preserves material',async({page})=>{
 const writes:any[]=[];let member=false,revision='0';const row={id:'m',filename:'隔离素材.jpg',width:640,height:480,annotation_state:'confirmed_empty',box_count:0,thumbnail_url:'/api/v61/projects/p/materials/m/content/thumbnail?edge=384'};
 const portrait={...row,id:'portrait',filename:'侧门背景.jpg',width:480,height:640,thumbnail_url:'/api/v61/projects/p/materials/portrait/content/thumbnail?edge=384'};
 let packet:any;
 await page.route('**/pool-fixture*',r=>r.fulfill({contentType:'text/html',body:fixture}));
 await page.route('**/api/**',r=>{const u=new URL(r.request().url()),path=u.pathname;
  if(path==='/api/auth/session')return r.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path.includes('/content')){const {width,height}=path.includes('/portrait/')?portrait:row;return r.fulfill({contentType:'image/svg+xml',body:`<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 100 100"><path fill="#c5d9e4" d="M0 0h100v100H0z"/><path fill="#768580" d="M0 64h100v36H0z"/><path fill="#e2d4b8" d="M12 31h72v43H12z"/><path fill="#626b76" d="M36 43h28v31H36z"/></svg>`})}
  if(path==='/api/v61/projects/p/materials')return r.fulfill({json:{ok:true,project_id:'p',items:[row],total:1,page:1,page_size:48,total_pages:1,has_next:false}});
  if(path==='/api/v12/projects/p/algorithms')return r.fulfill({json:{ok:true,project_id:'p',items:[{id:'a',name:'算法 A'}],total:1,page:1,page_size:20}});
  if(path.endsWith('/members')){packet=r.request().postDataJSON();writes.push(packet);member=packet.action==='add';revision=String(Number(revision)+1);if(writes.length===1)return r.abort('failed');return r.fulfill({json:{...packet,project_id:'p',operation_kind:'negative_pool.members.v1',negative_pool_revision:revision,removed:1,already_absent:0}})}
  if(path.includes('/operations/'))return r.fulfill({json:{...packet,project_id:'p',operation_kind:'negative_pool.members.v1',negative_pool_revision:revision,added:1,already_present:0}});
  if(path==='/api/v61/projects/p/negative-pool'){
   expect(u.searchParams.get('membership_scope')).toBe('algorithm');
   const items=member?[row,portrait].map(item=>({...item,negative_pool:{algorithm_id:'a',review_status:'confirmed_empty',qualification:'unconfirmed',categories:[{id:'background',name:'静态背景'}],training_usage:{state:'unknown'}}})):[];
   return r.fulfill({json:{items,total:items.length,page:1,page_size:48,negative_pool_revision:revision,scope_kind:'algorithm'}});
  }
  return r.fulfill({json:{ok:true,items:[],revision:0,templates:[],page:1,page_size:10,total:0}})
 });
 await page.goto('/pool-fixture?vue_material_library=1&vue_negative_pool=1&asset_project=p&asset_algorithm=a&asset_version=v');await page.waitForFunction(()=>window.fixtureReady);await page.evaluate(()=>window.setPage('素材库正式浏览'));await expect(page.locator('.material-card')).toHaveCount(1);await page.locator('.material-card').hover();await page.locator('.material-card .el-checkbox').click();await page.locator('.material-top-actions').getByRole('button',{name:'更多操作',exact:true}).click();await page.getByRole('menuitem',{name:'负样本池',exact:true}).click();await expect(page.getByRole('heading',{name:'负样本池',exact:true})).toBeVisible();await expect(page.getByText('当前算法与条件下没有池成员',{exact:true})).toBeVisible();await page.getByRole('button',{name:'加入已选素材',exact:true}).click();await page.getByRole('button',{name:'确认加入',exact:true}).click();await expect(page.getByText('有一笔操作结果待确认',{exact:true})).toBeVisible();await expect(page.getByRole('button',{name:'加入已选素材',exact:true})).toBeDisabled();await page.getByRole('button',{name:'查询原回执',exact:true}).click();await page.getByText('操作回执',{exact:true}).click();await expect(page.locator('.receipt')).toContainText('新增 1 张');await page.getByText('操作回执',{exact:true}).click();await expect(page.locator('.pool-copy .el-checkbox')).toHaveCount(2);await expect.poll(()=>page.locator('.pool-grid article img').evaluateAll(images=>images.filter(image=>image.naturalWidth>0).length)).toBe(2);await page.getByRole('button',{name:'选择算法',exact:true}).click();await expect(page.getByRole('textbox',{name:'搜索算法'})).toBeVisible();await page.getByRole('button',{name:'算法 A',exact:true}).click();await expect(page.getByRole('textbox',{name:'搜索算法'})).toBeHidden();await expect(page.getByRole('combobox',{name:'负样本分类'})).toBeVisible();await uxSample(page,'algorithm-negative-pool');expect(writes).toHaveLength(1);await expect(page.getByRole('button',{name:'从素材库添加',exact:true})).toBeEnabled();await page.locator('.pool-copy .el-checkbox').filter({hasText:'隔离素材.jpg'}).click();await expect(page.getByRole('checkbox',{name:'选择池素材 隔离素材.jpg'})).toBeChecked();await page.getByRole('button',{name:'移出池内选择',exact:true}).click();await page.getByRole('button',{name:'确认移出',exact:true}).click();await expect(page.locator('.receipt')).toContainText('移出 1 张');expect(writes).toHaveLength(2);expect(writes.every(p=>p.algorithm_id==='a'&&p.image_ids.join()==='m'&&typeof p.expected_revision==='string')).toBe(true);
 const poolResponse=(filter:string,value:string|null)=>page.waitForResponse(response=>{
  const url=new URL(response.url());
  return url.pathname==='/api/v61/projects/p/negative-pool'&&url.searchParams.get('membership_scope')==='algorithm'&&url.searchParams.get('page')==='1'&&url.searchParams.get(filter)===value;
 });
 const query=page.getByRole('textbox',{name:'池素材名称'});
 let applied=poolResponse('query','侧门');
 await query.fill('侧门');
 await applied;
 applied=poolResponse('query','背景');
 await query.fill('背景');
 await query.press('Enter');
 await applied;
 applied=poolResponse('review_status','stale');
 await page.locator('.pool-filters').getByText('全部审核状态',{exact:true}).click();
 await page.getByRole('option',{name:'需重新审核'}).click();
 await applied;
 applied=poolResponse('query',null);
 await page.getByRole('button',{name:'重置',exact:true}).click();
 expect(new URL((await applied).url()).searchParams.has('review_status')).toBe(false);
 expect(writes).toHaveLength(2);
 for(const [width,height] of [[1366,768],[1440,900],[1920,1080]]){
  await page.setViewportSize({width,height});
  await expect.poll(()=>page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 }
 await page.getByRole('button',{name:'返回素材库',exact:true}).click();await expect(page.locator('.material-card')).toHaveCount(1);
});
