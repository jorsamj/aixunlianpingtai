import {expect,test} from '@playwright/test';

test('the label catalog preserves class identity after rename and recovers the original deletion',async({page,request},info)=>{
  await page.setViewportSize({width:1280,height:720});
  const setup=await request.post('/api/projects',{data:{name:'标签回执隔离验证',labels:[
    {code:'first_class',display_name:'安全帽'},{code:'second_class',display_name:'反光衣'}
  ]}});
  expect(setup.ok()).toBe(true);
  const project=(await setup.json()).id;
  const catalog=`/api/v12/projects/${project}/labels`;
  const read=async()=>{const response=await request.get(catalog);expect(response.ok()).toBe(true);return (await response.json()).items};
  const initial=await read();
  const source=initial.find(row=>row.code==='first_class');
  const other=initial.find(row=>row.code==='second_class');
  expect(source).toBeDefined();
  expect(other).toBeDefined();
  const longName='北侧产线入口与室外装卸通道安全帽佩戴检测类别';
  await page.goto(`/app/#/projects/${project}/labels`);
  const original=page.getByRole('row').filter({hasText:source.code});
  await original.getByRole('button',{name:'编辑',exact:true}).click();
  const editor=page.getByRole('dialog',{name:'编辑标签'});
  await editor.getByRole('textbox',{name:'标签显示名称'}).fill(longName);
  await editor.getByRole('button',{name:'保存',exact:true}).click();
  await expect(editor).toBeHidden();
  await expect(original.getByText(longName,{exact:true})).toBeVisible();
  expect((await read()).find(row=>row.code===source.code)).toMatchObject({class_id:source.class_id,display_name:longName});
  const endpoint=`${catalog}/${source.class_id}`;
  let writes=0;
  await page.route(`**${endpoint}`,async route=>{
    if(route.request().method()!=='DELETE')return route.continue();
    writes++;
    const accepted=await route.fetch();
    expect(accepted.ok()).toBe(true);
    await route.abort('failed');
  });
  await original.getByRole('button',{name:'删除',exact:true}).click();
  const deletion=page.getByRole('dialog',{name:'删除标签'});
  await deletion.getByRole('button',{name:'确认删除',exact:true}).click();
  await expect(deletion).toContainText('删除结果待核对，请勿重复提交。');
  await expect.poll(async()=>(await read()).some(row=>row.class_id===source.class_id)).toBe(false);
  await expect(deletion).not.toContainText('Failed to fetch');
  await page.screenshot({path:info.outputPath('label-delete-unknown-1280x720.png'),animations:'disabled'});
  await deletion.getByRole('button',{name:'核对删除结果',exact:true}).click();
  await expect(deletion).toBeHidden();
  await expect(original).toHaveCount(0);
  await expect(page.getByText('标签已停用，历史类别 ID 保留。',{exact:true})).toBeVisible();
  const schema=await request.get(`/api/v54/projects/${project}/label-schema`);
  expect(schema.ok()).toBe(true);
  const {items,governance}=await schema.json();
  expect(items).toEqual(expect.arrayContaining([expect.objectContaining({class_id:other.class_id,code:other.code})]));
  expect(governance).toEqual(expect.arrayContaining([expect.objectContaining({class_id:source.class_id,code:source.code})]));
  expect(writes).toBe(1);
});
