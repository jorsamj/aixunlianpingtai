import {test,expect} from '@playwright/test';
import {fixture} from './fixture';
const vendors=Array.from({length:12},(_,i)=>({id:`vendor-${i}`,name:i===0?'瑞芯微视觉计算':`计算厂商 ${String(i).padStart(2,'0')}`,template_id:'rknn',template_name:'RKNN Toolkit2',enabled:true,implemented:true,chip_count:2,enabled_chip_count:1}));
async function setup(page:any,suffix=""){
  const requests:{method:string;url:string}[]=[];let fail=false,hold=false;
  await page.route('**/preview-fixture*',route=>route.fulfill({contentType:'text/html',body:fixture}));
  await page.route('**/api/**',async route=>{
    const request=route.request(),url=new URL(request.url());requests.push({method:request.method(),url:request.url()});
    if(url.pathname==='/api/auth/session')return route.fulfill({json:{authenticated:true,provider:'local',user:{username:'原有登录用户'},remaining_seconds:7200}});
    const readonly=url.searchParams.get('observe_only')==='true';
    if(readonly&&hold)await new Promise(resolve=>setTimeout(resolve,700));
    if(readonly&&fail)return route.fulfill({status:503,json:{message:'字典服务暂不可用'}});
    const entity=url.searchParams.get('entity')||'vendors';
    if(url.pathname.endsWith('/records')){
      let items=entity==='vendors'?vendors:[{id:'rk3588',name:'RK3588',sdk_code:'rk3588',enabled:true,capability:{allowed_precisions:[],resources:[]}}];
      const query=url.searchParams.get('query')||'';items=items.filter(row=>row.name.includes(query));
      if(url.searchParams.get('enabled')==='false')items=[];
      if(url.searchParams.get('sort')==='name_desc')items=[...items].reverse();
      const index=Number(url.searchParams.get('page')||1);return route.fulfill({json:{ok:true,items:items.slice((index-1)*10,index*10),page:index,page_size:10,total:items.length,revision:7,templates:[{id:'rknn',name:'RKNN Toolkit2'}]}});
    }
    return route.fulfill({json:{ok:true,item:{id:'rk3588',name:'RK3588',enabled:true,sdk_code:'rk3588',capability:{resources:[]}},revision:7,references:{check_status:'UNVERIFIED'}}});
  });
  await page.goto('/preview-fixture?vue_catalog_preview=1'+suffix);
  await expect(page.getByText('原有登录用户')).toBeVisible();
  return {requests,setFail:(v:boolean)=>fail=v,setHold:(v:boolean)=>hold=v};
}

test('original session and management coexist with paged read-only Vue preview',async({page})=>{
  const jsErrors:string[]=[];page.on('pageerror',e=>jsErrors.push(e.message));
  const h=await setup(page);
  await page.getByRole('button',{name:'只读预览',exact:true}).click();
  await expect(page.getByRole('heading',{name:'厂商与芯片',exact:true})).toBeVisible();
  await expect(page.getByText('未核验',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'查看RK3588详情'}).click();
  await expect(page.getByText('历史引用未核验，不能据此判断可删除或改挂。')).toBeVisible();
  await page.getByRole('button',{name:'关闭详情'}).click();
  const vendorList=page.getByRole('region',{name:'厂商列表',exact:true});
  await vendorList.locator('.el-pagination .btn-next').click();
  await expect.poll(()=>h.requests.some(r=>r.url.includes('entity=vendors')&&r.url.includes('page=2'))).toBe(true);
  await page.getByRole('textbox',{name:'搜索厂商',exact:true}).fill('不存在');
  await vendorList.getByRole('button',{name:'查询',exact:true}).click();
  await expect(page.getByText('暂无匹配记录')).toBeVisible();
  await page.getByRole('textbox',{name:'搜索厂商',exact:true}).fill('');await vendorList.getByRole('button',{name:'查询',exact:true}).click();
  for(const width of [1366,768]){
    await page.setViewportSize({width,height:900});await expect(page.getByText('RK3588',{exact:true})).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    await page.screenshot({path:`../test-results/vue-catalog/catalog-${width}.png`,fullPage:true});
  }
  await page.getByRole('button',{name:'返回厂商与芯片',exact:true}).click();
  await expect(page.getByRole('button',{name:'+ 新增厂商'})).toBeVisible();
  await expect(page.locator('.catalog-preview')).toHaveCount(0);
  const before=h.requests.filter(r=>r.url.includes('observe_only=true')&&r.url.includes('entity=vendors')).length;
  await page.getByRole('button',{name:'只读预览',exact:true}).click();await expect(page.getByText('RK3588',{exact:true})).toBeVisible();
  expect(h.requests.filter(r=>r.url.includes('observe_only=true')&&r.url.includes('entity=vendors')).length).toBe(before+1);
 expect(h.requests.every(r=>r.method==='GET')).toBe(true);expect(jsErrors).toEqual([]);
});

test('vendor catalog row click switches chips while row buttons keep their own action',async({page})=>{
 const h=await setup(page);
 await page.getByRole('button',{name:'只读预览',exact:true}).click();
 const vendorList=page.getByRole('region',{name:'厂商列表',exact:true});
 const current=page.locator('.preview-current');
 await expect(current).toHaveText('瑞芯微视觉计算');
 await expect.poll(()=>h.requests.some(r=>r.url.includes('entity=chips')&&r.url.includes('vendor_id=vendor-0'))).toBe(true);
 const row=code=>vendorList.getByRole('row').filter({hasText:`计算厂商 ${code}`});
 await row('01').locator('td').nth(2).click();
 await expect(current).toHaveText('计算厂商 01');
 await expect.poll(()=>h.requests.some(r=>r.url.includes('entity=chips')&&r.url.includes('vendor_id=vendor-1'))).toBe(true);
 const detailRow=vendorList.getByRole('row').filter({hasText:'瑞芯微视觉计算'});
 const detail=detailRow.getByRole('button',{name:'查看瑞芯微视觉计算详情',exact:true});
 await detail.click();
 await expect(page.getByRole('button',{name:'关闭详情',exact:true})).toBeVisible();
 await expect(current).toHaveText('计算厂商 01');
 await page.getByRole('button',{name:'关闭详情',exact:true}).click();
 const before=h.requests.filter(entry=>entry.url.includes('entity=chips')&&entry.url.includes('vendor_id=vendor-2')).length;
 await vendorList.getByRole('button',{name:'计算厂商 02',exact:true}).focus();
 await page.keyboard.press('Enter');
 await expect(current).toHaveText('计算厂商 02');
 await expect.poll(()=>h.requests.filter(entry=>entry.url.includes('entity=chips')&&entry.url.includes('vendor_id=vendor-2')).length).toBe(before+1);
 const refreshVendors=vendorList.getByRole('button',{name:'刷新',exact:true});
 const beforeLoading=await refreshVendors.boundingBox();
 h.setHold(true);
 await refreshVendors.click();
 await expect(refreshVendors).toHaveClass(/is-loading/);
 await expect(refreshVendors).toBeDisabled();
 const duringLoading=await refreshVendors.boundingBox();
 expect(beforeLoading&&duringLoading&&Math.abs(duringLoading.width-beforeLoading.width)).toBeLessThanOrEqual(1);
 await expect(refreshVendors).not.toHaveClass(/is-loading/);
 h.setHold(false);
 await expect(refreshVendors).toBeEnabled();
 await expect(current).toHaveText('计算厂商 02');
});

test('failed reads can retry and navigation aborts pending preview reads',async({page})=>{
  const h=await setup(page);h.setFail(true);
  await page.getByRole('button',{name:'只读预览',exact:true}).click();
  await expect(page.getByText('字典服务暂不可用',{exact:true})).toBeVisible();
  h.setFail(false);await page.getByRole('button',{name:'重新读取'}).click();await expect(page.getByText('RK3588',{exact:true})).toBeVisible();
  h.setHold(true);let aborted=false;page.on('requestfailed',r=>{if(r.url().includes('observe_only=true'))aborted=true});
  await page.getByRole('region',{name:'厂商列表',exact:true}).getByRole('button',{name:'刷新',exact:true}).click();
  await page.getByRole('button',{name:'返回厂商与芯片',exact:true}).click();
  await expect(page.getByRole('button',{name:'+ 新增厂商'})).toBeVisible();await expect.poll(()=>aborted).toBe(true);
  await expect(page.locator('.catalog-preview')).toHaveCount(0);expect(h.requests.every(r=>r.method==='GET')).toBe(true);
});


test('backend status labels survive false SDK readiness in list and resource details',async({page})=>{
  await setup(page);
  const statuses=[['pending_configuration','待配置'],['pending_detection','待检测'],['detection_in_progress','检测中'],['detection_expired','检测已过期'],['detection_failed','检测失败'],['not_convertible','不兼容'],['not_adapted','暂未适配'],['service_unavailable','转换资源不可用'],['convertible','可转换']];
  const chips=statuses.map(([status,status_label],i)=>({id:`chip-${i}`,name:`证据芯片 ${i}`,enabled:true,capability:{sdk_ready:false,status,status_label,resources:[{resource_id:`resource-${i}`,resource_name:'原资源证据',ready:false,status,status_label}]}}));
  const raw={id:'chip-raw',name:'原始状态芯片',enabled:true,capability:{sdk_ready:false,status:'future_backend_status',status_label:'',resources:[]}};
  await page.route('**/api/v39/deploy/catalog/records**',route=>{
    const url=new URL(route.request().url());
    if(url.pathname.endsWith('/records')&&url.searchParams.get('entity')==='chips')return route.fulfill({json:{ok:true,items:[...chips,raw],page:1,page_size:10,total:10,revision:7,templates:[]}});
    const chip=chips.find(item=>url.pathname.endsWith('/'+item.id));
    if(chip)return route.fulfill({json:{ok:true,item:chip,revision:7,references:{check_status:'UNVERIFIED'}}});
    return route.fallback();
  });
  await page.getByRole('button',{name:'只读预览',exact:true}).click();
  const list=page.getByRole('region',{name:'芯片列表',exact:true});
  for(const [i,[,label]] of statuses.entries()){
    await expect(list.getByText(label,{exact:true})).toBeVisible();
    await page.getByRole('button',{name:`查看证据芯片 ${i}详情`,exact:true}).click();
    await expect(page.locator('.preview-resource').getByText(label,{exact:true})).toBeVisible();
    await page.getByRole('button',{name:'关闭详情'}).click();
  }
  await expect(list.getByText('future_backend_status',{exact:true})).toBeVisible();
});

test('Catalog opt-in controls share the teleported theme and keep focus on dismissal',async({page})=>{
  await setup(page,'&ux_controls_preview=1');
  await page.getByRole('button',{name:'只读预览',exact:true}).click();
  const panel=page.getByRole('region',{name:'控件预览'});
  await expect(panel).toBeVisible();
  const select=page.getByRole('combobox',{name:'搜索并多选',exact:true});
  const options=page.getByRole('listbox',{name:'搜索并多选',exact:true});
  const screenshots=process.env.MC_UX_CONTROLS_EVIDENCE;
  const scene=async (name:string,width:number,height:number)=>{
    if(screenshots)await page.screenshot({path:`${screenshots}/${name}-${width}x${height}.png`,animations:'disabled'});
  };
  for(const [width,height] of (screenshots?[[1280,720],[1440,900],[1920,1080]]:[[1280,720]])){
    await page.setViewportSize({width,height});
    const selectWrapper=panel.locator('.el-select__wrapper').filter({has:select});
    await selectWrapper.hover();
    await selectWrapper.locator('.el-select__clear').click();
    await selectWrapper.click();
    await expect(options.getByRole('option',{name:/已归档测试集/})).toBeDisabled();
    await expect(options.getByRole('option',{name:/低照度巡检/})).toBeVisible();
    await scene('catalog-multiselect',width,height);
    const query=width===1280?'密集目标':width===1440?'室外交通流量':'低照度巡检';
    await select.fill(query);
    await options.getByRole('option',{name:new RegExp(query)}).click();
    await expect(select).toHaveAttribute('aria-expanded','true');
    await expect(options.getByRole('option',{name:new RegExp(query)})).toHaveAttribute('aria-selected','true');
    await select.press('Escape');
    await expect(select).toHaveValue('');
    await expect(select).toHaveAttribute('aria-expanded','true');
    await select.press('Escape');
    await expect(options).toBeHidden();
    const calendar=panel.getByLabel('日期',{exact:true});
    await calendar.click();
    await expect(page.locator('.el-picker-panel:visible')).toBeVisible();
    await expect.poll(async()=>Math.round((await page.locator('.el-picker-panel:visible').boundingBox())?.width||0)).toBeGreaterThan(280);
    await scene('catalog-date-panel',width,height);
    await calendar.press('Escape');
    await expect(page.locator('.el-picker-panel:visible')).toHaveCount(0);
    const opener=panel.getByRole('button',{name:'打开对话框'});
    await opener.click();
    const dialog=page.getByRole('dialog',{name:'示例对话框'});
    await expect(dialog).toBeVisible();
    expect(await dialog.evaluate(el=>({outer:!el.closest('.catalog-preview'),brand:getComputedStyle(el).getPropertyValue('--el-color-primary').trim()}))).toEqual({outer:true,brand:'#315be8'});
    await scene('catalog-dialog',width,height);
    await dialog.getByRole('button',{name:'取消'}).click();
    await expect(opener).toBeFocused();
    const openDrawer=panel.getByRole('button',{name:'打开抽屉'});
    await openDrawer.click();
    const drawer=page.getByRole('dialog',{name:'示例抽屉'});
    await expect(drawer).toBeVisible();
    await scene('catalog-drawer',width,height);
    await page.keyboard.press('Escape');
    await expect(drawer).toBeHidden();
    await expect(openDrawer).toBeFocused();
  }
  await page.setViewportSize({width:1440,height:900});
  const matrix=panel.getByRole('region',{name:'按钮状态矩阵'});
  const focusButton=panel.getByRole('button',{name:'焦点操作',exact:true});
  await panel.getByRole('button',{name:'主要操作',exact:true}).focus();
  for(let tab=0;tab<14;tab++){
    await page.keyboard.press('Tab');
    if(await focusButton.evaluate(el=>document.activeElement===el))break;
  }
  await expect(focusButton).toBeFocused();
  await expect.poll(()=>focusButton.evaluate(el=>el.matches(':focus-visible'))).toBe(true);
  await matrix.scrollIntoViewIfNeeded();
  if(screenshots)await page.screenshot({path:`${screenshots}/catalog-button-states-1440x900.png`,animations:'disabled'});
  await panel.getByRole('button',{name:'更多操作'}).click();
  const menuItem=page.getByRole('menuitem',{name:'示例操作'});
  await expect(menuItem).toBeVisible();
  await menuItem.press('Enter');
  await expect(menuItem).toBeHidden();
  await panel.getByRole('button',{name:'危险菜单示例',exact:true}).click();
  const dangerItem=page.getByRole('menuitem',{name:'危险操作',exact:true});
  await expect(dangerItem).toBeVisible();
  await expect(dangerItem).toHaveClass(/workspace-menu-danger/);
  if(screenshots)await page.screenshot({path:`${screenshots}/catalog-danger-menu-1440x900.png`,animations:'disabled'});
  await panel.getByRole('button',{name:'危险菜单示例',exact:true}).click();
  await expect(dangerItem).toBeHidden();
  await panel.getByRole('button',{name:'悬停提示'}).hover();
  await expect(page.getByRole('tooltip',{name:'控件提示'})).toBeVisible();
  await panel.getByRole('button',{name:'查看说明'}).click();
  await expect(page.getByText('这是一段本地示例说明。')).toBeVisible();
  await panel.getByRole('tab',{name:'状态'}).click();
  await expect(panel.getByRole('alert')).toContainText('示例错误状态');
});
