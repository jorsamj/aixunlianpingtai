import {expect,test} from '@playwright/test';

test('material filter chips preserve the remaining server filters on keyboard removal',async({page,request},info)=>{
  const created=await request.post('/api/projects',{
    data:{name:'素材筛选 · 隔离视觉项目',labels:[{code:'part',display_name:'零件'}]},
  });
  expect(created.ok()).toBe(true);
  const {id}=await created.json();
  const project=encodeURIComponent(id);
  const size={width:1440,height:900};
  await page.setViewportSize(size);
  await page.goto(`/app/#/projects/${project}/materials?query=${encodeURIComponent('轴承')}&label=part`);
  const applied=page.getByRole('group',{name:'已应用筛选',exact:true});
  const query=applied.getByRole('button',{name:'移除筛选 名称：轴承',exact:true});
  const label=applied.getByRole('button',{name:'移除筛选 标签：part',exact:true});
  await expect(query).toBeVisible();
  await expect(label).toBeVisible();
  await expect(page.getByText('当前条件下没有素材',{exact:true})).toBeVisible();
  await page.screenshot({path:info.outputPath('materials-filter-tags-1440x900.png'),animations:'disabled'});
  const requestAfterRemoval=page.waitForResponse(response=>{
    const url=new URL(response.url());
    return url.pathname===`/api/v61/projects/${project}/materials`
      && !url.searchParams.has('query')&&url.searchParams.get('label')==='part';
  });
  await query.press('Enter');
  expect((await requestAfterRemoval).ok()).toBe(true);
  await expect(query).toHaveCount(0);
  await expect(label).toBeVisible();
  await expect(page.getByRole('textbox',{name:'素材名称',exact:true})).toBeFocused();
  await expect(page).toHaveURL(/\/materials\?label=part$/);
  await page.screenshot({path:info.outputPath('materials-filter-removed-1440x900.png'),animations:'disabled'});
});
