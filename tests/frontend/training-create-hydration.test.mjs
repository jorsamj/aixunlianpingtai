import test from 'node:test';
import assert from 'node:assert/strict';
import {
  installTrainingCreateHydrationRuntime,
  trainingCreationInputsReady,
  trainingOptionsHydrated,
  trainingResourceUnavailableReason,
} from '../../static/modules/training-create-hydration.js';

test('training resources require a complete target while recommendation is optional', () => {
  assert.equal(trainingOptionsHydrated([{status: 'ready'}]), false);
  assert.equal(trainingOptionsHydrated([{status: 'ready', algorithms: [], base_models: []}]), false);
  assert.equal(trainingOptionsHydrated([{status: 'ready', algorithms: [{key: 'yolo11n'}], base_models: []}]), true);
  assert.equal(trainingCreationInputsReady({
    targets: [{status: 'ready', algorithms: [{key: 'yolo11n'}], base_models: []}],
    rec: null,
  }), true);
});

test('warning-only training options are diagnosed as missing model evidence, not a generic GPU outage', () => {
  assert.match(trainingResourceUnavailableReason([{status:'warning',algorithms:[{key:'detect'}],base_models:[]}]), /基础模型或训练配置/);
  assert.match(trainingResourceUnavailableReason([{status:'offline'}]), /离线/);
  assert.match(trainingResourceUnavailableReason([]), /未发现训练资源/);
});

test('an unavailable response or a replaced shared target list never poisons the five-minute training cache', async () => {
  const previousWindow=globalThis.window;
  const state={targets:[],rec:null};
  let calls=0;
  globalThis.window={};
  try{
    const runtime=installTrainingCreateHydrationRuntime({
      getState:()=>state,projectId:()=> 'p',openTrainingForm:()=> 'opened',
      request:async url=>{
        assert.match(url,/^\/api\/training_options/);
        calls++;
        return calls===1
          ? {targets:[{id:'unready',status:'warning',algorithms:[{key:'detect'}],base_models:[]}]}
          : {targets:[{id:'gpu-a800',status:'ready',algorithms:[{key:'detect'}],base_models:[]}]};
      },
    });
    await runtime.hydrateOptions({requireTrainable:false});
    assert.equal(state.trainingCreationLoading.resources.status,'unavailable');
    assert.match(state.trainingCreationLoading.resources.error,/基础模型/);
    await runtime.hydrateOptions({requireTrainable:false});
    assert.equal(calls,2,'a warning response must not remain cached');
    assert.equal(state.trainingCreationLoading.resources.status,'ready');
    state.targets=[]; // Another page may update shared state after the GET.
    await runtime.hydrateOptions({requireTrainable:false});
    assert.equal(calls,3,'a timestamp cannot authorize an empty target list');
    assert.equal(state.targets[0].id,'gpu-a800');
    runtime.destroy();
  }finally{globalThis.window=previousWindow;}
});

test('first training open mounts the real form immediately and publishes independent hydration', async () => {
  const originalWindow = globalThis.window;
  const calls = [];
  let formOpenCalls = 0;
  const shellCalls = [];
  let releaseOptions;
  let releaseRecommendation;
  const optionsGate = new Promise(resolve => { releaseOptions = resolve; });
  const recommendationGate = new Promise(resolve => { releaseRecommendation = resolve; });
  const state = {targets: [{id: 'stale', status: 'ready'}], rec: null};
  globalThis.window = {};
  const openTrainingForm = aid => {
    formOpenCalls += 1;
    assert.equal(aid, 'alg-1');
    assert.equal(state.targets[0].id, 'stale');
    assert.equal(state.rec, null);
    return 'opened';
  };
  try {
    const runtime = installTrainingCreateHydrationRuntime({
      getState: () => state,
      openTrainingForm,
      projectId: () => 'project-1',
      request: async url => {
        calls.push(url);
        if (url.startsWith('/api/training_options')) {
          await optionsGate;
          return {targets: [{id: 'gpu-a800', status: 'ready', algorithms: [{key: 'yolo11n'}], base_models: [{value: 'yolo11n.pt'}]}]};
        }
        if (url === '/api/system/recommendation') {
          await recommendationGate;
          return {device: 'cuda:0'};
        }
        throw new Error(`unexpected request ${url}`);
      },
      openShell: (aid, token) => shellCalls.push({aid, token}),
      isShellCurrent: () => true,
      closeShell: () => shellCalls.push({closed: true}),
    });
    const pending = runtime.start('alg-1');
    assert.equal(formOpenCalls, 1);
    assert.equal(shellCalls.length, 0);
    await pending;
    assert.deepEqual(calls, ['/api/training_options?project_id=project-1&algorithm_id=alg-1', '/api/system/recommendation']);
    releaseRecommendation();
    releaseOptions();
    const result = await pending;
    assert.equal(result, 'opened');
    assert.equal(formOpenCalls, 1);
    assert.equal(shellCalls.length, 0);
    await new Promise(resolve=>setTimeout(resolve,0));
    assert.equal(state.targets[0].id,'gpu-a800');
    assert.equal(state.rec.device,'cuda:0');
    runtime.destroy();
  } finally {
    globalThis.window = originalWindow;
  }
});


test('focused training resource hydration publishes options before recommendation finishes', async () => {
  const originalWindow = globalThis.window;
  let releaseOptions;
  let releaseRecommendation;
  const optionsGate = new Promise(resolve => { releaseOptions = resolve; });
  const recommendationGate = new Promise(resolve => { releaseRecommendation = resolve; });
  const state = {targets: [], rec: null};
  globalThis.window = {};
  try {
    const runtime = installTrainingCreateHydrationRuntime({
      getState: () => state,
      projectId: () => 'project-1',
      openTrainingForm: () => 'opened',
      request: async url => {
        if (url.startsWith('/api/training_options')) {
          await optionsGate;
          return {targets: [{id: 'focused-gpu', status: 'ready', algorithms: [], base_models: []}]};
        }
        if (url === '/api/system/recommendation') {
          await recommendationGate;
          return {device: 'cpu'};
        }
        throw new Error(`unexpected request ${url}`);
      },
    });
    const focused = runtime.hydrateCommon();
    releaseOptions();
    await focused;
    assert.equal(state.targets[0]?.id, 'focused-gpu');
    assert.equal(state.rec, null);
    releaseRecommendation();
    await Promise.resolve();
    runtime.destroy();
  } finally {
    globalThis.window = originalWindow;
  }
});

test('training resources become ready even if optional recommendation never resolves', async () => {
  const originalWindow = globalThis.window;
  const state = {targets: [], rec: null};
  globalThis.window = {};
  try {
    const runtime = installTrainingCreateHydrationRuntime({
      getState: () => state,
      projectId: () => 'project-1',
      openTrainingForm: () => 'opened',
      request: async url => {
        if (url.startsWith('/api/training_options')) {
          return {targets: [{id: 'worker-a800', status: 'ready', algorithms: [{key:'yolo11n'}], base_models: []}]};
        }
        if (url === '/api/system/recommendation') return new Promise(() => {});
        throw new Error(`unexpected request ${url}`);
      },
    });
    const completed = await Promise.race([
      runtime.hydrate().then(() => 'ready'),
      new Promise(resolve => setTimeout(() => resolve('blocked'), 50)),
    ]);
    assert.equal(completed, 'ready', 'advisory recommendation cannot block training resources');
    assert.equal(state.targets[0].id, 'worker-a800');
    assert.equal(state.rec, null);
    runtime.destroy();
  } finally {
    globalThis.window = originalWindow;
  }
});


test('shared training truth requests carry their own signal so page navigation cannot suspend them', async () => {
  const originalWindow = globalThis.window;
  const state = {targets: [], rec: null};
  const seen = [];
  globalThis.window = {};
  try {
    const runtime = installTrainingCreateHydrationRuntime({
      getState: () => state,
      projectId: () => 'project-1',
      openTrainingForm: () => 'opened',
      request: async (url, options = {}) => {
        seen.push({url, signal: options.signal});
        if (url.startsWith('/api/training_options')) {
          return {targets: [{id: 'shared-target', status: 'ready', algorithms: [], base_models: []}]};
        }
        if (url === '/api/system/recommendation') return {device: 'cpu'};
        throw new Error(`unexpected request ${url}`);
      },
    });
    await runtime.hydrate({requireTrainable: false});
    assert.equal(seen.length, 2);
    assert.ok(seen.every(item => item.signal instanceof AbortSignal));
    assert.equal(state.targets[0]?.id, 'shared-target');
    assert.equal(state.rec?.device, 'cpu');
    runtime.destroy();
  } finally {
    globalThis.window = originalWindow;
  }
});

test('subsequent internal training open reuses hydrated configuration without a loading shell', async () => {
  const originalWindow = globalThis.window;
  let requests = 0;
  let opens = 0;
  let shells = 0;
  const state = {
    targets: [{status: 'ready', algorithms: [{key: 'yolo11n'}], base_models: []}],
    rec: {device: 'cuda:0'},
  };
  globalThis.window = {};
  const openTrainingForm = () => { opens += 1; };
  try {
    const runtime = installTrainingCreateHydrationRuntime({
      getState: () => state,
      openTrainingForm,
      projectId: () => 'project-1',
      request: async url => { requests += 1; return url.startsWith('/api/training_options')?{targets:state.targets}:{device:'cpu'}; },
      openShell: () => { shells += 1; },
      isShellCurrent: () => true,
      closeShell: () => {},
    });
    await runtime.prewarm('alg-1',{includePreflight:false});
    assert.equal(requests,2);
    requests=0;
    await runtime.start('alg-1');
    await runtime.start('alg-1');
    assert.equal(requests, 0);
    assert.equal(opens, 2);
    assert.equal(shells, 0);
  } finally {
    globalThis.window = originalWindow;
  }
});

test('external preflight starts in parallel with training options and recommendation', async () => {
  const originalWindow = globalThis.window;
  const started = [];
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  const state = {
    algorithms: [{id: 'external-1', source_type: 'EXTERNAL', provider_type: 'CHANG_LIAN'}],
    targets: [],
    rec: null,
  };
  globalThis.window = {};
  const openTrainingForm = () => 'opened';
  try {
    const runtime = installTrainingCreateHydrationRuntime({
      getState: () => state,
      openTrainingForm,
      projectId: () => 'project-1',
      request: async url => {
        started.push(url);
        await gate;
        if (url.startsWith('/api/training_options')) return {targets: [{status: 'ready', algorithms: [{key: 'yolo'}], base_models: []}]};
        return {device: 'cpu'};
      },
      preflight: async aid => { started.push(`preflight:${aid}`); await gate; },
      openShell: () => started.push('shell'),
      isShellCurrent: () => true,
      closeShell: () => {},
    });
    const pending = runtime.start('external-1');
    assert.equal(await pending,'opened');
    await Promise.resolve();
    assert.deepEqual(new Set(started), new Set(['/api/training_options?project_id=project-1&algorithm_id=external-1', '/api/system/recommendation', 'preflight:external-1']));
    release();
    await pending;
  } finally {
    globalThis.window = originalWindow;
  }
});

test('superseded hydration never reopens a form after its immediate initial mount', async () => {
  const originalWindow = globalThis.window;
  const opened = [];
  const currentTokens = new Set();
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  const state = {targets: [], rec: null};
  globalThis.window = {};
  const openTrainingForm = aid => opened.push(aid);
  try {
    const runtime = installTrainingCreateHydrationRuntime({
      getState: () => state,
      openTrainingForm,
      projectId: () => 'project-1',
      request: async url => {
        await gate;
        if (url.startsWith('/api/training_options')) return {targets: [{status: 'ready', algorithms: [{key: 'yolo'}], base_models: []}]};
        return {device: 'cpu'};
      },
      openShell: (_aid, token) => currentTokens.add(token),
      isShellCurrent: token => currentTokens.has(token),
      closeShell: token => currentTokens.delete(token),
    });
    const first = runtime.start('alg-1');
    currentTokens.clear();
    const second = runtime.start('alg-2');
    release();
    await Promise.all([first, second]);
    assert.deepEqual(opened, ['alg-1','alg-2']);
    await new Promise(resolve=>setTimeout(resolve,0));
    assert.deepEqual(opened,['alg-1','alg-2']);
    runtime.destroy();
  } finally {
    globalThis.window = originalWindow;
  }
});


test('prewarm hydrates shared training inputs before click and coalesces external preflight', async () => {
  const originalWindow = globalThis.window;
  const calls = [];
  const state = {
    algorithms: [{id: 'external-1', source_type: 'EXTERNAL', provider_type: 'CHANG_LIAN'}],
    targets: [],
    rec: null,
  };
  globalThis.window = {};
  try {
    const runtime = installTrainingCreateHydrationRuntime({
      getState: () => state,
      projectId: () => 'project-1',
      openTrainingForm: () => 'opened',
      request: async url => {
        calls.push(url);
        if (url.startsWith('/api/training_options')) return {targets: [{status: 'ready', algorithms: [{key: 'yolo'}], base_models: []}]};
        return {device: 'cpu'};
      },
      preflight: async aid => { calls.push(`preflight:${aid}`); },
      preflightFresh: () => false,
    });
    await Promise.all([
      runtime.prewarm('external-1'),
      runtime.prewarm('external-1'),
    ]);
    assert.equal(calls.filter(row => row.startsWith('/api/training_options')).length, 1);
    assert.equal(calls.filter(row => row === '/api/system/recommendation').length, 1);
    assert.equal(calls.filter(row => row === 'preflight:external-1').length, 1);
    const before = calls.length;
    await runtime.prewarm('', {includePreflight: false});
    // Project-wide prewarm is a different option identity than the external
    // algorithm prewarm above; it must not reuse a response cached for another
    // algorithm. A second project-wide prewarm is coalesced by the cache.
    assert.equal(calls.length, before + 1);
    await runtime.prewarm('', {includePreflight: false});
    assert.equal(calls.length, before + 1);
    runtime.destroy();
  } finally {
    globalThis.window = originalWindow;
  }
});

test('recent external preflight opens the canonical training form without a preparation flash', async () => {
  const originalWindow = globalThis.window;
  let preflights = 0;
  let shells = 0;
  let opens = 0;
  const state = {
    algorithms: [{id: 'external-1', source_type: 'EXTERNAL', provider_type: 'CHANG_LIAN'}],
    targets: [{status: 'ready', algorithms: [{key: 'yolo11n'}], base_models: []}],
    rec: {device: 'cuda:0'},
  };
  globalThis.window = {};
  try {
    const runtime = installTrainingCreateHydrationRuntime({
      getState: () => state,
      projectId: () => 'project-1',
      openTrainingForm: () => { opens += 1; return 'opened'; },
      preflight: async () => { preflights += 1; },
      preflightFresh: () => true,
      openShell: () => { shells += 1; },
      isShellCurrent: () => true,
      closeShell: () => {},
    });
    const result = await runtime.start('external-1');
    assert.equal(result, 'opened');
    assert.equal(opens, 1);
    assert.equal(shells, 0);
    assert.equal(preflights, 0);
  } finally {
    globalThis.window = originalWindow;
  }
});

test('external metadata drift stays trainable and surfaces one compact sync advisory', async () => {
  const originalWindow=globalThis.window;
  const state={algorithms:[{id:'external-1',source_type:'EXTERNAL',provider_type:'CHANG_LIAN'}],targets:[],rec:null};
  globalThis.window={};
  try {
    const runtime=installTrainingCreateHydrationRuntime({
      getState:()=>state,projectId:()=> 'p',openTrainingForm:()=> 'opened',
      request:async url=>url.startsWith('/api/training_options')?{targets:[]}:{recommendation_source:'unverified_fallback'},
      preflight:async ()=>({drift_detected:true,drift_fields:['name','category']}),
      preflightFresh:()=>false,
    });
    await runtime.start('external-1');
    await new Promise(resolve=>setTimeout(resolve,0));
    assert.equal(runtime.diagnostics().preflight.status,'warning');
    assert.match(runtime.diagnostics().preflight.warning,/不影响现有视觉分析方式/);
    assert.equal(runtime.diagnostics().preflight.error,'');
    runtime.destroy();
  } finally {globalThis.window=originalWindow;}
});

test('external preflight timeout terminates within its own budget and retry is not trapped by old work', async () => {
  const originalWindow=globalThis.window;
  const state={algorithms:[{id:'external-1',source_type:'EXTERNAL',provider_type:'CHANG_LIAN'}],targets:[],rec:null};
  globalThis.window={};
  let releaseFirst;
  const first=new Promise(resolve=>{releaseFirst=resolve;});
  let calls=0;
  try {
    const runtime=installTrainingCreateHydrationRuntime({
      getState:()=>state,projectId:()=> 'p',openTrainingForm:()=> 'opened',
      requestTimeoutMs:100,preflightTimeoutMs:20,
      request:async url=>url.startsWith('/api/training_options')?{targets:[]}:{device:'auto'},
      preflight:async()=>{calls++;return calls===1?first:{drift_detected:false};},
      preflightFresh:()=>false,
    });
    await runtime.start('external-1');
    await new Promise(resolve=>setTimeout(resolve,35));
    assert.equal(runtime.diagnostics().preflight.status,'error');
    assert.match(runtime.diagnostics().preflight.error,/超时/);
    await runtime.prewarm('external-1');
    assert.equal(calls,2);
    assert.equal(runtime.diagnostics().preflight.status,'ready');
    releaseFirst({drift_detected:true});
    await new Promise(resolve=>setTimeout(resolve,0));
    assert.equal(runtime.diagnostics().preflight.status,'ready','late timed-out response must not change the displayed result');
    runtime.destroy();
  } finally {globalThis.window=originalWindow;}
});


test('preparation deadline settles never-resolving inputs and prevents late publication', async () => {
  const previous=globalThis.window;globalThis.window={};
  const state={targets:[],rec:null};let release;const notices=[];let opened=0;
  const runtime=installTrainingCreateHydrationRuntime({getState:()=>state,projectId:()=> 'p',requestTimeoutMs:20,
    request:()=>new Promise(resolve=>{release=resolve;}),openTrainingForm:()=>{opened++;},openShell:()=>{},isShellCurrent:()=>true,notify:value=>notices.push(value)});
  try {
    await runtime.start('a');
    assert.equal(opened,1);
    await new Promise(resolve=>setTimeout(resolve,35));
    assert.equal(runtime.diagnostics().resources.status,'error');
    assert.match(runtime.diagnostics().resources.error,/超时/);
    assert.equal(runtime.diagnostics().recommendation.status,'error');
    release({targets:[{id:'late'}]});await new Promise(resolve=>setTimeout(resolve,0));
    assert.deepEqual(state.targets,[]);
  }finally{runtime.destroy();globalThis.window=previous;}
});


test('project mother catalog reuse respects TTL and explicit invalidation', async () => {
  const originalWindow = globalThis.window;
  const calls = [];
  const targets = [{status: 'ready', algorithms: [{key: 'yolo11n'}], base_models: [{value: 'yolo11n.pt'}]}];
  const state = {targets, rec: {device: 'cpu'}};
  globalThis.window = {};
  try {
    const runtime = installTrainingCreateHydrationRuntime({
      getState: () => state,
      openTrainingForm: () => 'opened',
      projectId: () => 'project-1',
      request: async url => { calls.push(url); return url.startsWith('/api/training_options') ? {targets} : {device: 'cpu'}; },
    });
    await runtime.prewarm('', {includePreflight: false});
    const afterProject = calls.length;
    await runtime.hydrateOptions({algorithmId: 'alg-1'});
    assert.equal(calls.length, afterProject);
    await runtime.hydrateOptions({algorithmId: 'alg-2', maxAgeMs: 0});
    assert.equal(calls.length, afterProject + 1);
    assert.match(calls.at(-1), /algorithm_id=alg-2/);
    runtime.invalidateOptions();
    await runtime.hydrateOptions({algorithmId: 'alg-1'});
    assert.equal(calls.length, afterProject + 2);
    assert.match(calls.at(-1), /algorithm_id=alg-1/);
  } finally {
    globalThis.window = originalWindow;
  }
});
