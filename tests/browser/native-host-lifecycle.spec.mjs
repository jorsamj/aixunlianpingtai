import {test, expect} from '@playwright/test';

test('Vue ZIP preserves the host and does not reattach a destroyed runtime', async ({page, request}) => {
  test.setTimeout(120_000);
  const projects = await (await request.get('/api/projects')).json();
  let project = projects[0];
  if (!project) {
    project = await (await request.post('/api/projects', {
      data: {name: '宿主生命周期', labels: [{code: 'fire', display_name: '明火'}]},
    })).json();
  }

  await page.goto(`/app/#/projects/${project.id}/materials/upload`);
  await expect(page.getByRole('dialog', {name: '上传素材', exact: true})).toBeVisible({timeout: 45000});
  await expect.poll(() => page.evaluate(() => (
    typeof window.UploadConfirmationRuntime?.open === 'function'
    && typeof window.ImageUppyView?.open === 'function'
  )), {timeout: 20000}).toBe(true);

  await page.goto(`/app/#/projects/${project.id}/materials`);
  await expect(page).toHaveURL(new RegExp(`/projects/${project.id}/materials$`));
  await expect.poll(() => page.evaluate(() => (
    typeof window.UploadConfirmationRuntime === 'undefined'
    && typeof window.ImageUppyView === 'undefined'
    && typeof window.showTaskProgress427 === 'undefined'
    && typeof window.openSmartMaterialAudit === 'undefined'
  ))).toBe(true);

  await page.goto(`/app/#/projects/${project.id}/materials/zip`);
  await expect(page.getByRole('button', {name: '选择文件', exact: true})).toBeEnabled({timeout: 45000});
  const installed = await page.evaluate(() => {
    window.__lifecycleProbe = window.ZipImportRuntime;
    return {ownerProject: window.ZipImportRuntime?.getProjectId(), modal: typeof window.modal,
      upload: typeof window.doUploadZip426, legacyImport: typeof window.doImportData};
  });
  expect(installed).toEqual({ownerProject:project.id,modal:'undefined',upload:'undefined',legacyImport:'undefined'});

  await page.goto(`/app/#/projects/${project.id}/materials`);
  await expect.poll(() => page.evaluate(() => (
    typeof window.ZipImportRuntime === 'undefined'
    && typeof window.modal === 'undefined'
    && typeof window.doUploadZip426 === 'undefined'
    && typeof window.doImportData === 'undefined'
  ))).toBe(true);

  await page.goto(`/app/#/projects/${project.id}/materials/zip`);
  await expect(page.getByRole('button', {name: '选择文件', exact: true})).toBeEnabled({timeout: 45000});
  const reentered = await page.evaluate(() => ({
    ownerProject: window.ZipImportRuntime?.getProjectId(),
    reusedDestroyed: window.ZipImportRuntime === window.__lifecycleProbe,
  }));
  expect(reentered).toEqual({ownerProject:project.id,reusedDestroyed:false});
  await page.goto(`/app/#/projects/${project.id}/materials`);
  await expect.poll(()=>page.evaluate(()=>window.ZipImportRuntime===undefined)).toBe(true);
  await page.evaluate(()=>{
    const host={runtime:{},modal:()=>{},upload:()=>{},legacyImport:()=>{}};
    window.__zipHost=host;
    Object.assign(window,{ZipImportRuntime:host.runtime,modal:host.modal,doUploadZip426:host.upload,doImportData:host.legacyImport});
  });
  const hostIntact=()=>page.evaluate(()=>{
    const host=window.__zipHost;
    return window.ZipImportRuntime===host.runtime&&window.modal===host.modal
      &&window.doUploadZip426===host.upload&&window.doImportData===host.legacyImport;
  });
  await page.goto(`/app/#/projects/${project.id}/materials/zip`);
  await expect(page.getByRole('button',{name:'选择文件',exact:true})).toBeEnabled();
  expect(await hostIntact()).toBe(true);
  await page.goto(`/app/#/projects/${project.id}/materials`);
  await expect(page.getByRole('heading',{name:'素材库',exact:true})).toBeVisible();
  expect(await hostIntact()).toBe(true);
});
