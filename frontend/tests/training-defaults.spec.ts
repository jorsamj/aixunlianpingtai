import {expect,test} from '@playwright/test';

test('preset and manual resource modes never run together',async({page})=>{
  await page.goto('/static/modules/training-submit.js');
  const build=async(draft:any)=>page.evaluate(async(value)=>{
    const submit=await import('/static/modules/training-submit.js');
    const draftModule=await import('/static/modules/training-draft.js');
    return submit.buildTrainingStartPayload({
      draft:value,
      target:{id:'target-1',framework:'ultralytics',type:'local',base_model:'yolo11n.pt'},
      algorithm:{key:'algo-1',base_model:'yolo11n.pt'},
      trainingDraftToRequest:draftModule.trainingDraftToRequest,
    });
  },draft);
  const base={algorithmId:'algo-1',baseVersionId:'',materialIds:['m1'],splitMode:'random_test_from_training_pool',newLabelCodes:['fire'],validationPercent:20,experimentPercent:20,config:{model:'yolo11n.pt'}};
  const preset=await build({...base,trainingMode:'full',resource:{}});
  expect(preset.resource_strategy).toBe('auto');
  expect(preset.resource_profile).toBe('performance');
  const manual=await build({...base,trainingMode:'custom',resource:{strategy:'manual',profile:'stability',batch:8,workers:2,cache:true}});
  expect(manual.resource_strategy).toBe('manual');
  expect(manual.resource_profile).toBe('stability');
  expect(manual.batch).toBe(8);
  expect(manual.workers).toBe(2);
  expect(String(manual.cache).toLowerCase()).toBe('true');
});

test('server training presets override the local fallback',async({page})=>{
  await page.goto('/static/modules/training-submit.js');
  const result=await page.evaluate(async()=>{
    const module=await import('/static/modules/training-submit.js');
    return {
      fromServer:module.trainingModePresetFrom('full',false,{modes:{full:{first:{epochs:300,imgsz:768,workers:4}}}}),
      iteration:module.trainingModePresetFrom('complex',true,{modes:{complex:{iteration:{epochs:120,imgsz:640}}}}),
      fallback:module.trainingModePresetFrom('full',false,null),
      partial:module.trainingModePresetFrom('quick',false,{modes:{quick:{first:{epochs:'x'}}}}),
    };
  });
  expect(result.fromServer).toEqual({epochs:300,imgsz:768,workers:4});
  expect(result.iteration).toEqual({epochs:120,imgsz:640});
  expect(result.fallback).toEqual({epochs:250,imgsz:800,workers:12});
  // A partial/garbage server preset never becomes the task configuration.
  expect(result.partial).toEqual({epochs:30,imgsz:640});
});

test('inherited actual parameters come only from the recorded base version',async({page})=>{
  await page.goto('/static/modules/training-draft.js');
  const result=await page.evaluate(async()=>{
    const module=await import('/static/modules/training-draft.js');
    const algorithm={versions:[
      {id:'v1',training_lineage:{parameters:{actual:{effective_precision:'fp16',imgsz:800,epochs:150,weight_dtype:'float16'}}}},
      {id:'v2',report:{actual_train_params:{precision:'fp32',epochs:30}}},
      {id:'v3'},
    ]};
    return {
      recorded:module.trainingInheritedActual(algorithm,'v1'),
      report:module.trainingInheritedActual(algorithm,'v2'),
      empty:module.trainingInheritedActual(algorithm,'v3'),
      missing:module.trainingInheritedActual(algorithm,'nope'),
      noVersions:module.trainingInheritedActual({},'v1'),
      bad:module.trainingInheritedActual(null,'v1'),
    };
  });
  expect(result.recorded).toEqual({effective_precision:'fp16',imgsz:800,epochs:150,weight_dtype:'float16'});
  expect(result.report).toEqual({precision:'fp32',epochs:30});
  expect(result.empty).toEqual({});
  expect(result.missing).toEqual({});
  expect(result.noVersions).toEqual({});
  expect(result.bad).toEqual({});
});

test('the server training policy really drives the created task',async({page})=>{
  await page.goto('/static/modules/training-submit.js');
  const result=await page.evaluate(async()=>{
    const submit=await import('/static/modules/training-submit.js');
    const draftModule=await import('/static/modules/training-draft.js');
    const serverPresets={revision:'9',modes:{full:{first:{
      epochs:111,imgsz:704,workers:5,precision:'fp16',amp:true,patience:9,
      early_stopping_enabled:true,time:2.5,optimizer:'AdamW',lr0:0.002,weight_decay:0.001,
      mosaic:0.5,fliplr:0.25,hsv_s:0.4,degrees:10,resource:{strategy:'auto',profile:'balanced'},
    },iteration:{epochs:77,imgsz:704}}}};
    const draft={trainingMode:'full',algorithmId:'algo-1',baseVersionId:'',materialIds:['m1'],
      splitMode:'random_test_from_training_pool',newLabelCodes:['fire'],validationPercent:20,
      experimentPercent:20,resource:{strategy:'auto',profile:'balanced'},
      config:{model:'yolo11n.pt',imgsz:640,precision:'fp16',amp:true,patience:9,
        early_stopping_enabled:true,time:2.5,optimizer:'AdamW',lr0:0.002,weight_decay:0.001,
        mosaic:0.5,fliplr:0.25,hsv_s:0.4,degrees:10}};
    const target={id:'target-1',framework:'ultralytics',type:'local',base_model:'yolo11n.pt'};
    const algorithm={key:'algo-1',base_model:'yolo11n.pt'};
    return {
      mapped:submit.trainingModePresetFrom('full',false,serverPresets),
      invalid:submit.trainingModePresetFrom('quick',false,{modes:{quick:{first:{
        epochs:30,imgsz:640,workers:'x',patience:0,precision:'fp8',time:-1}}}}),
      payload:submit.buildTrainingStartPayload({draft,target,algorithm,
        trainingDraftToRequest:draftModule.trainingDraftToRequest,serverPresets}),
      iteration:submit.buildTrainingStartPayload({
        draft:{...draft,baseVersionId:'v1'},target,algorithm,
        trainingDraftToRequest:draftModule.trainingDraftToRequest,serverPresets}),
    };
  });
  expect(result.mapped).toMatchObject({epochs:111,imgsz:704,workers:5,patience:9,
    early_stopping_enabled:true,time:2.5,optimizer:'AdamW',lr0:0.002,weight_decay:0.001,
    mosaic:0.5,fliplr:0.25,hsv_s:0.4,degrees:10,precision:'fp16',resourceProfile:'balanced'});
  expect(result.invalid.workers).toBeUndefined();
  expect(result.invalid.patience).toBeUndefined();
  expect(result.invalid.precision).toBeUndefined();
  expect(result.invalid.time).toBeUndefined();
  expect(result.payload.epochs).toBe(111);
  expect(result.payload.imgsz).toBe(704);
  expect(result.payload.workers).toBe(5);
  expect(result.payload.patience).toBe(9);
  expect(result.payload.time).toBe(2.5);
  expect(result.payload.optimizer).toBe('AdamW');
  expect(result.payload.lr0).toBe(0.002);
  expect(result.payload.mosaic).toBe(0.5);
  expect(result.payload.resource_profile).toBe('balanced');
  expect(result.iteration.epochs).toBe(77);
});

test('full training mode keeps the required default epochs and image size',async({page})=>{
  await page.goto('/static/modules/training-submit.js');
  const preset=await page.evaluate(async()=>{
    const module=await import('/static/modules/training-submit.js');
    return module.trainingModePreset('full',false);
  });
  expect(preset).toEqual({epochs:250,imgsz:800,workers:12});
  const payload=await page.evaluate(async()=>{
    const submit=await import('/static/modules/training-submit.js');
    const draftModule=await import('/static/modules/training-draft.js');
    return submit.buildTrainingStartPayload({
      draft:{trainingMode:'full',algorithmId:'algo-1',baseVersionId:'',materialIds:['m1'],splitMode:'random_test_from_training_pool',newLabelCodes:['fire'],validationPercent:20,experimentPercent:20,config:{model:'yolo11n.pt',imgsz:640},resource:{}},
      target:{id:'target-1',framework:'ultralytics',type:'local',base_model:'yolo11n.pt'},
      algorithm:{key:'algo-1',base_model:'yolo11n.pt'},
      trainingDraftToRequest:draftModule.trainingDraftToRequest,
    });
  });
  expect(payload.epochs).toBe(250);
  expect(payload.imgsz).toBe(800);
  expect(payload.workers).toBe(12);
  const referencePayload=await page.evaluate(async()=>{
    const submit=await import('/static/modules/training-submit.js');
    const draftModule=await import('/static/modules/training-draft.js');
    return submit.buildTrainingStartPayload({
      draft:{trainingMode:'full',algorithmId:'algo-1',baseVersionId:'',materialIds:[],trainSelectionRef:'selected-ref',trainSelectionCount:25000,splitMode:'independent_test_set',testMaterialIds:['test-1'],newLabelCodes:['fire'],validationPercent:20,config:{model:'yolo11n.pt'},resource:{}},
      target:{id:'target-1',framework:'ultralytics',type:'local',base_model:'yolo11n.pt'},
      algorithm:{key:'algo-1',base_model:'yolo11n.pt'},
      trainingDraftToRequest:draftModule.trainingDraftToRequest,
    });
  });
  expect(referencePayload.train_selection_ref).toBe('selected-ref');
  expect(referencePayload.train_image_ids).toEqual([]);
});
