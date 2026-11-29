import {expect,test} from '@playwright/test';

test('full training mode keeps the required default epochs and image size',async({page})=>{
  await page.goto('/static/modules/training-submit.js');
  const preset=await page.evaluate(async()=>{
    const module=await import('/static/modules/training-submit.js');
    return module.trainingModePreset('full',false);
  });
  expect(preset).toEqual({epochs:250,imgsz:800,workers:12});
});
