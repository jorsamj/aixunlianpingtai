import {withRequestDeadline} from './api.js?v=20261021s';

export function trainingOptionsHydrated(targets = []) {
  return (targets || []).some(target => (
    target?.status === 'ready'
    && Array.isArray(target.algorithms)
    && target.algorithms.length > 0
    && Array.isArray(target.base_models)
  ));
}

export function trainingResourceUnavailableReason(targets = []) {
  if (!Array.isArray(targets) || !targets.length) {
    return '未发现训练资源；请检查训练环境或在线训练节点，并重新读取资源';
  }
  const ready = targets.filter(row => String(row?.status || '').toLowerCase() === 'ready');
  if (ready.length && ready.every(row => !Array.isArray(row.algorithms) || !row.algorithms.length)) {
    return '训练资源已连接，但未提供可执行的训练算法；请检查训练引擎配置';
  }
  if (targets.some(row => String(row?.status || '').toLowerCase() === 'warning')) {
    return '已发现训练环境，但基础模型或训练配置尚未就绪；请检查 .pt 权重、当前有效版本及训练环境';
  }
  if (targets.every(row => ['offline', 'unavailable', 'disabled', 'error'].includes(String(row?.status || '').toLowerCase()))) {
    return '训练节点当前离线或不可用；请检查 Web/Worker、节点状态和训练环境';
  }
  return '训练资源暂不可用于本次训练；请重新读取资源并检查训练引擎';
}

export function trainingCreationInputsReady(state = {}) {
  return trainingOptionsHydrated(state.targets);
}

export function installTrainingCreateHydrationRuntime({
  getState,
  projectId,
  request = async (url, options) => {
    const response = await fetch(url, options);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  },
  requestTimeoutMs = 30000,
  preflightTimeoutMs = 9500,
  preflight,
  preflightFresh,
  preflightStatus,
  openTrainingForm,
  openShell,
  isShellCurrent,
  closeShell,
  notify = () => {},
} = {}) {
  if (typeof window === 'undefined') return null;
  if (window.__trainingCreateHydrationInstalled) return window.TrainingCreateHydrationRuntime || null;

  const openForm = openTrainingForm || window.openTrainingCreateCanonical429;
  if (typeof openForm !== 'function') return null;

  let optionsInflight = null;
  let recommendationInflight = null;
  let optionsController = null;
  let recommendationController = null;
  // Bootstrap targets are a snapshot, not evidence of a live hydration request.
  let commonLoadedAt = 0;
  let commonProjectId = String(projectId?.()||'');
  let commonAlgorithmId = '';
  let recommendationLoadedAt = 0;
  let activeOpening = null;
  let openEpoch = 0;
  let destroyed = false;
  const COMMON_INPUT_TTL_MS = 5 * 60 * 1000;
  const prewarmInflight = new Map();

  const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
  const clockNow=()=>globalThis.performance?.now?.()??Date.now();
  const jsonSize=value=>typeof TextEncoder==='undefined'?null:new TextEncoder().encode(JSON.stringify(value)).length;
  const stageLabels={resources:'训练资源',recommendation:'推荐配置',preflight:'外部算法状态'};
  const liveOpening=()=>activeOpening && !destroyed && activeOpening.project===String(projectId?.()||'') && activeOpening.root?.isConnected && activeOpening.root===document.querySelector('.train429-create');
  function paintStages(){
    if(!liveOpening())return;
    const stages=getState?.()?.trainingCreationLoading||{};
    let box=activeOpening.root.querySelector('[data-training-input-status]');
    if(!box){box=document.createElement('div');box.dataset.trainingInputStatus='1';activeOpening.root.prepend(box);}
    box.setAttribute('aria-live','polite');
    const html=Object.entries(stageLabels).map(([key,title])=>{
      const value=stages[key]||{},status=value.status||'idle';
      const label=({ready:'已就绪',warning:'可训练 · 信息有更新',loading:'正在读取',error:'读取失败',unavailable:'暂无可用资源',idle:'未检查'})[status]||status;
      const note=key==='recommendation'&&['loading','error'].includes(status)?'使用内置默认配置，尚未获取实时推荐':'';
      return `<div data-training-input="${key}" data-status="${status}"><b>${title}</b><span>${escapeHtml(label)}</span>${note?`<small>${note}</small>`:''}${value.warning?`<small>${escapeHtml(value.warning)}</small>`:''}${value.error?`<small>${escapeHtml(value.error)}</small>`:''}${['error','unavailable'].includes(status)?`<button type="button" class="btn mini" data-training-input-retry="${key}">重试</button>`:''}</div>`;
    }).join('');
    if(box.innerHTML!==html)box.innerHTML=html;
    if(!box.dataset.bound){box.dataset.bound='1';box.addEventListener('click',event=>{const key=event.target.closest('[data-training-input-retry]')?.dataset.trainingInputRetry;if(key)void retry(key);});}
    window.TrainingSubmitRuntime?.updateReadiness?.();
  }
  function stage(name,patch){
    const state=getState?.()||{},pid=String(projectId?.()||'');
    if(!state.trainingCreationLoading||state.trainingCreationLoading.projectId!==pid)state.trainingCreationLoading={projectId:pid};
    state.trainingCreationLoading[name]={...(state.trainingCreationLoading[name]||{}),...patch};
    paintStages();
  }
  async function retry(name){
    if(!liveOpening())return null;
    try{
      if(name==='resources')return await hydrateOptions({force:true,requireTrainable:false});
      if(name==='recommendation')return await hydrateRecommendation({force:true});
      return await hydratePreflight(activeOpening.aid,{force:true});
    }catch(error){return null;}
  }
  function diagnostics(){return JSON.parse(JSON.stringify(getState?.()?.trainingCreationLoading||{}));}
  const projectContext = () => {
    const state = getState?.() || {};
    const pid = projectId?.();
    if (!pid) throw new Error('当前项目尚未加载完成');
    const projectKey = String(pid);
    if (commonProjectId && commonProjectId !== projectKey) {
      commonLoadedAt = 0;
      recommendationLoadedAt = 0;
      state.rec = null;
      state.targets = [];
      optionsController?.abort?.('project-changed');
      recommendationController?.abort?.('project-changed');
      optionsController = null;
      recommendationController = null;
      optionsInflight = null;
      recommendationInflight = null;
      commonAlgorithmId = '';
    }
    commonProjectId = projectKey;
    return {state, pid, projectKey};
  };

  const hydrateOptions = async ({force = false, requireTrainable = true, revalidate = false, maxAgeMs = COMMON_INPUT_TTL_MS, algorithmId = ''} = {}) => {
    const {state, pid, projectKey} = projectContext();
    const requestedAlgorithm = String(algorithmId || '');
    const contextKey = projectKey + ':' + requestedAlgorithm;
    const age = Date.now() - Number(commonLoadedAt || 0);
    const fresh = commonLoadedAt > 0 && age >= 0 && age < Math.max(0, Number(maxAgeMs) || 0)
      && commonAlgorithmId === requestedAlgorithm;
    const usable = requireTrainable
      ? trainingOptionsHydrated(state.targets)
      : Array.isArray(state.targets) && state.targets.length > 0;
    // A timestamp does not prove a target is still present: page refreshes may
    // replace state.targets, and a previous response may contain only warning
    // / offline targets. Never cache that lack of training capability for 5m.
    if (!force && usable && trainingOptionsHydrated(state.targets)
        && commonAlgorithmId === requestedAlgorithm
        && (fresh || (!revalidate && !commonLoadedAt))) {
      if(!commonLoadedAt)commonLoadedAt=Date.now();
      stage('resources',{status:'ready',cacheHit:true,error:''});
      return state.targets || [];
    }
    // The project-wide public mother catalog is algorithm-independent. If it is
    // already hydrated (or in flight) for the same project, an algorithm open
    // must reuse it instead of issuing a second request; the authoritative base
    // resolution still decides whether that algorithm may use a mother model.
    if (!force && requestedAlgorithm && commonLoadedAt > 0 && commonAlgorithmId === ''
        && trainingOptionsHydrated(state.targets)
        && age >= 0 && age < Math.max(0, Number(maxAgeMs) || 0)) {
      stage('resources',{status:'ready',cacheHit:true,error:''});
      return state.targets || [];
    }
    if (requestedAlgorithm && optionsInflight?.algorithmId === '') {
      return optionsInflight.promise;
    }
    if (optionsInflight?.contextKey === contextKey) return optionsInflight.promise;

    const started=clockNow();stage('resources',{status:'loading',error:'',cacheHit:false,url:'/api/training_options',requestCount:Number(state.trainingCreationLoading?.resources?.requestCount||0)+1});
    optionsController = new AbortController();
    const controller = optionsController;
    const optionsUrl = `/api/training_options?project_id=${encodeURIComponent(pid)}`
      + (requestedAlgorithm ? `&algorithm_id=${encodeURIComponent(requestedAlgorithm)}` : '');
    const task = withRequestDeadline(signal=>request(optionsUrl, {signal}),{timeoutMs:requestTimeoutMs,label:'训练资源准备',signal:controller.signal})
      .then(optionsResult => {
        if (destroyed || controller.signal.aborted || String(projectId?.() || '') !== projectKey) return getState?.()?.targets || [];
        const liveDraftAlgorithm = String((getState?.() || {}).trainingDraft?.algorithmId || '');
        const liveOpeningAlgorithm = String(activeOpening?.aid || '');
        if (requestedAlgorithm && (
          (liveDraftAlgorithm && liveDraftAlgorithm !== requestedAlgorithm)
          || (liveOpeningAlgorithm && liveOpeningAlgorithm !== requestedAlgorithm)
        )) return getState?.()?.targets || [];
        if (!requestedAlgorithm && liveDraftAlgorithm && commonAlgorithmId === liveDraftAlgorithm) {
          // A project-wide request was overtaken by the algorithm-specific
          // response; do not replace the newer authoritative targets.
          return getState?.()?.targets || [];
        }
        const liveState = getState?.() || state;
        liveState.targets = Array.isArray(optionsResult?.targets) ? optionsResult.targets : [];
        const hydrated = trainingOptionsHydrated(liveState.targets);
        commonLoadedAt = hydrated ? Date.now() : 0;
        commonProjectId = projectKey;
        commonAlgorithmId = requestedAlgorithm;
        if(liveOpening())window.applyTrainingCreationResources?.();
        stage('resources',{status:hydrated?'ready':'unavailable',durationMs:Math.round(clockNow()-started),jsonBytes:jsonSize(optionsResult),error:hydrated?'':trainingResourceUnavailableReason(liveState.targets)});
        return liveState.targets;
      })
      .catch(error=>{if(!destroyed&&String(projectId?.()||'')===projectKey&&!controller.signal.aborted)stage('resources',{status:'error',durationMs:Math.round(clockNow()-started),error:String(error.message||error)});throw error;})
      .finally(() => {
        if (optionsInflight?.promise === task) optionsInflight = null;
        if (optionsController === controller) optionsController = null;
      });
    optionsInflight = {projectKey, algorithmId: requestedAlgorithm, contextKey, promise: task};
    return task;
  };

  const hydrateRecommendation = async ({force = false} = {}) => {
    const {state, projectKey} = projectContext();
    if (!force && state.rec != null && recommendationLoadedAt>0 && Date.now()-recommendationLoadedAt<60000){if(!recommendationLoadedAt)recommendationLoadedAt=Date.now();stage('recommendation',{status:'ready',cacheHit:true,error:''});return state.rec;}
    if (recommendationInflight?.projectKey === projectKey) return recommendationInflight.promise;

    const started=clockNow();stage('recommendation',{status:'loading',error:'',cacheHit:false,url:'/api/system/recommendation',requestCount:Number(state.trainingCreationLoading?.recommendation?.requestCount||0)+1});
    recommendationController = new AbortController();
    const controller = recommendationController;
    const task = withRequestDeadline(signal=>request('/api/system/recommendation', {signal}),{timeoutMs:requestTimeoutMs,label:'训练推荐配置',signal:controller.signal})
      .then(recommendationResult => {
        if (destroyed || controller.signal.aborted || String(projectId?.() || '') !== projectKey) return getState?.()?.rec ?? null;
        const liveState = getState?.() || state;
        liveState.rec = recommendationResult;
        recommendationLoadedAt=Date.now();
        stage('recommendation',{status:'ready',durationMs:Math.round(clockNow()-started),jsonBytes:jsonSize(recommendationResult),error:''});
        return recommendationResult;
      })
      .catch(error=>{if(!destroyed&&String(projectId?.()||'')===projectKey&&!controller.signal.aborted)stage('recommendation',{status:'error',durationMs:Math.round(clockNow()-started),error:String(error.message||error)});throw error;})
      .finally(() => {
        if (recommendationInflight?.promise === task) recommendationInflight = null;
        if (recommendationController === controller) recommendationController = null;
      });
    recommendationInflight = {projectKey, promise: task};
    return task;
  };

  const hydrate = async ({force = false, requireTrainable = true, revalidateOptions = false} = {}) => {
    const {state} = projectContext();
    const ready = requireTrainable
      ? trainingCreationInputsReady(state)
      : Array.isArray(state.targets) && state.targets.length > 0 && state.rec != null;
    if (!force && !revalidateOptions && ready) return state;

    // Recommendation is advisory; a slow/unavailable Web-side probe must not
    // hold up the actual training resource readiness path.
    void hydrateRecommendation({force}).catch(() => null);
    await hydrateOptions({force, requireTrainable, revalidate: revalidateOptions});
    const result = getState?.() || state;
    if (requireTrainable && !trainingOptionsHydrated(result.targets)) {
      throw new Error('没有发现可用的训练目标。请先到「训练资源」页面读取环境，确认本机或远程训练节点已就绪后重试。');
    }
    return result;
  };

  const hydrateCommon = async ({force = false, maxAgeMs = COMMON_INPUT_TTL_MS} = {}) => {
    const {state, projectKey} = projectContext();
    const algorithmId = String(activeOpening?.aid || state.trainingDraft?.algorithmId || '');
    const age = Date.now() - Number(commonLoadedAt || 0);
    if (!force && commonLoadedAt > 0 && commonProjectId === projectKey
        && commonAlgorithmId === algorithmId
        && trainingOptionsHydrated(state.targets)
        && age >= 0 && age < Math.max(0, Number(maxAgeMs) || 0)) {
      return state;
    }
    await hydrateOptions({force, requireTrainable: false, revalidate: !force, maxAgeMs, algorithmId});
    if ((getState?.() || state).rec == null) void hydrateRecommendation().catch(() => {});
    return getState?.() || state;
  };

  const prewarm = async (aid = '', {includePreflight = true} = {}) => {
    if (destroyed) return null;
    const algorithmId = String(aid || '');
    const state = getState?.() || {};
    const algorithm = algorithmId
      ? (state.algorithms || []).find(item => String(item?.id || '') === algorithmId)
      : null;
    const externalChangLian = Boolean(algorithm)
      && String(algorithm?.source_type || '').toUpperCase() === 'EXTERNAL'
      && ['CHANG_LIAN', 'CHANGLIAN'].includes(String(algorithm?.provider_type || '').toUpperCase());
    const key = String(projectId?.()||'')+':'+algorithmId+':'+(includePreflight?'with-preflight':'common');
    if (prewarmInflight.has(key)) return prewarmInflight.get(key);
    const task = (async () => {
      const jobs = [hydrateOptions({requireTrainable:false,revalidate:true,algorithmId}), hydrateRecommendation()];
      const externalPreflightFresh = externalChangLian
        && typeof preflightFresh === 'function'
        && preflightFresh(algorithmId) === true;
      if (includePreflight && externalChangLian && !externalPreflightFresh && typeof preflight === 'function') {
        jobs.push(hydratePreflight(algorithmId));
      }
      return Promise.all(jobs);
    })().catch(() => null).finally(() => prewarmInflight.delete(key));
    prewarmInflight.set(key, task);
    return task;
  };

  const preflightInflight=new Map();
  const preflightControllers=new Map();
  const preflightPresentation=result=>{
    const details=(typeof preflightStatus==='function'?preflightStatus(result?.algorithmId):null)||result?.value;
    const drift=details?.drift_detected===true;
    return {status:drift?'warning':'ready',warning:drift?'外部算法信息有更新，不影响现有视觉分析方式；可稍后同步。':''};
  };
  async function hydratePreflight(aid,{force=false}={}){
    const project=String(projectId?.()||''),key=project+':'+aid;
    const algorithm=(getState?.()?.algorithms||[]).find(row=>String(row.id)===String(aid));
    const external=String(algorithm?.source_type||'').toUpperCase()==='EXTERNAL'&&['CHANG_LIAN','CHANGLIAN'].includes(String(algorithm?.provider_type||'').toUpperCase());
    if(!external||!force&&preflightFresh?.(aid)===true){stage('preflight',{...preflightPresentation({algorithmId:aid}),error:'',cacheHit:true});return null;}
    if(preflightInflight.has(key))return preflightInflight.get(key);
    stage('preflight',{status:'loading',error:'',warning:''});const started=clockNow();
    const controller=new AbortController();preflightControllers.set(key,controller);
    const pending=withRequestDeadline(signal=>preflight(aid,{signal,force}),{timeoutMs:preflightTimeoutMs,label:'算法状态核验',signal:controller.signal})
      .then(result=>{if(!destroyed&&String(projectId?.()||'')===project&&activeOpening?.aid===String(aid))stage('preflight',{...preflightPresentation({algorithmId:aid,value:result}),durationMs:Math.round(clockNow()-started),error:''});return result;})
      .catch(error=>{if(!destroyed&&String(projectId?.()||'')===project&&activeOpening?.aid===String(aid)&&!controller.signal.aborted)stage('preflight',{status:'error',durationMs:Math.round(clockNow()-started),warning:'',error:String(error.message||error)});throw error;})
      .finally(()=>{preflightInflight.delete(key);preflightControllers.delete(key);});preflightInflight.set(key,pending);return pending;
  }
  const start = async aid => {
    const token=++openEpoch,project=String(projectId?.()||''),started=clockNow();
    projectContext();
    const opened=await openForm(aid);
    if(destroyed||token!==openEpoch||project!==String(projectId?.()||''))return null;
    const root=typeof document==='undefined'?null:document.querySelector('.train429-create');
    activeOpening={token,project,aid:String(aid),root};
    stage('resources',{openedInMs:Math.round(clockNow()-started)});
    // Start independent loads after the real form has mounted. Neither recommendation
    // nor preflight success is invented; submission still uses its canonical checks.
    void hydrateOptions({requireTrainable:false,revalidate:true,algorithmId:aid}).catch(()=>{});
    void hydrateRecommendation().catch(()=>{});
    void hydratePreflight(aid).catch(()=>{});
    paintStages();return opened;
  };

  window.startAlgorithmTraining429 = start;
  window.startAlgorithmTraining423 = start;
  const runtime = Object.freeze({
    hydrate,
    hydrateCommon,
    hydrateOptions,
    hydrateRecommendation,
    diagnostics,
    retry,
    start,
    prewarm,
    // Bootstrap snapshots are a cache, not the authority for training inputs.
    // Tell the snapshot applier whether live resources already won for a project
    // so a late snapshot cannot overwrite them with stale targets/recommendation.
    authoritative(pid) {
      const state = getState?.() || {};
      const key = String(pid ?? projectId?.() ?? '');
      const sameProject = commonProjectId === key;
      return {
        options: sameProject && commonLoadedAt > 0 && trainingOptionsHydrated(state.targets)
          && (!String(state.trainingDraft?.algorithmId || '') || commonAlgorithmId === String(state.trainingDraft?.algorithmId || '')),
        recommendation: sameProject && recommendationLoadedAt > 0 && state.rec != null,
      };
    },
    build: 'training-create-hydration-20261028',
    invalidateOptions(project = null) {
      if (project != null && String(project) !== String(projectId?.() || '')) return false;
      commonLoadedAt = 0;
      commonAlgorithmId = '';
      optionsController?.abort?.('options-invalidated');
      optionsController = null;
      optionsInflight = null;
      return true;
    },
    destroy() {
      destroyed = true;
      openEpoch += 1;
      activeOpening=null;
      optionsController?.abort?.('runtime-destroyed');
      recommendationController?.abort?.('runtime-destroyed');
      for(const controller of preflightControllers.values())controller.abort('runtime-destroyed');
      preflightControllers.clear();
      optionsController = null;
      recommendationController = null;
      optionsInflight = null;
      recommendationInflight = null;
      prewarmInflight.clear();
      if (window.startAlgorithmTraining429 === start) window.startAlgorithmTraining429 = openForm;
      if (window.TrainingCreateHydrationRuntime === runtime) window.TrainingCreateHydrationRuntime = null;
      window.__trainingCreateHydrationInstalled = false;
    },
  });
  window.TrainingCreateHydrationRuntime = runtime;
  window.__trainingCreateHydrationInstalled = true;
  return runtime;
}
