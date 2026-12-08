export const FULL_MATERIAL_PAGES = new Set([
  // Canonical product pages are server/API-driven. Features that still need
  // the complete material catalog must call ensureFullPool explicitly at the
  // user action boundary instead of blocking page navigation.
]);

export function requiresFullMaterialPool(page) {
  return FULL_MATERIAL_PAGES.has(String(page || ''));
}

export function buildMaterialQuery({
  limit = 48,
  cursor = '',
  page = null,
  pageSize = null,
  query = '',
  sourceId = 'all',
  processingStatus = '',
  labels = [],
  annotated = 'all', sourceBatchId='', annotationState='', qualityStatus='', createdFrom='', createdTo='',
} = {}) {
  const params = new URLSearchParams();
  if (page !== null && page !== undefined) {
    params.set('page', String(Math.max(1, Number(page) || 1)));
    params.set('page_size', String(Math.max(1, Math.min(1000, Number(pageSize) || Number(limit) || 48))));
  } else {
    params.set('limit', String(Math.max(1, Math.min(1000, Number(limit) || 48))));
    if (cursor) params.set('cursor', String(cursor));
  }
  if (query) params.set('query', String(query));
  if (sourceId && sourceId !== 'all') params.append('storage_source_id', String(sourceId));
  for(const [key,value] of Object.entries({source_batch_id:sourceBatchId,annotation_state:annotationState,quality_status:qualityStatus,created_from:createdFrom,created_to:createdTo}))if(value)params.set(key,String(value));
  if (processingStatus) params.set('processing_status', String(processingStatus));
  for (const label of labels || []) if (label) params.append('label', String(label));
  if (annotated === 'marked' || annotated === true) params.set('annotated', 'true');
  if (annotated === 'unmarked' || annotated === false) params.set('annotated', 'false');
  return params;
}

async function responseJson(response) {
  if (response.ok) return response.json();
  const text = await response.text();
  let body = {};
  try { body = JSON.parse(text); } catch (_error) { body = {detail: text}; }
  throw new Error(body.message || body.detail || `HTTP ${response.status}`);
}

function escHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, char => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[char]);
}

export function materialLabelCandidates(labels, selected, query, limit = 40) {
  const term = String(query || '').trim().toLocaleLowerCase();
  const rows = new Map();
  for (const label of (labels || []).filter(Boolean)) {
    const code = String(typeof label === 'string' ? label : label.code || label.name || '');
    if (!rows.has(code)) rows.set(code, {code, name: String(label.display_name || label.name || code)});
  }
  return [...rows.values()].filter(row => row.code && (!term || `${row.code} ${row.name}`.toLocaleLowerCase().includes(term)))
    .sort((a,b) => Number(selected?.has(b.code)) - Number(selected?.has(a.code))).slice(0, limit);
}

export function materialRowsByCardIdentity(cards, rows) {
  const byId = new Map((rows || []).map(row => [String(row.id), row]));
  return [...cards].map(card => byId.get(String(card.dataset?.materialId || '')));
}

export function installMaterialPaginationRuntime() {
  if (typeof window === 'undefined' || typeof document === 'undefined') return false;
  if (window.__materialPaginationRuntime61Installed) return true;
  if (!window.__materialPaging61?.installed || typeof state === 'undefined') return false;

  window.__materialPaginationRuntime61Installed = true;
  const transport = window.__materialPaging61;
  const materialFetch = typeof transport.originalFetch === 'function'
    ? transport.originalFetch
    : window.fetch.bind(window);
  const baseRenderDatasets = window.renderDatasets424;
  const baseRenderCards = window.renderData412Cards;
  let requestSerial = 0;
  let pageLoadFlight = null;
  let pageLoadFlightKey = '';
  let pageLoadAbort = null;
  let statusCountsCache = null;
  let statusCountsRevision = 0;
  const STATUS_COUNTS_REUSE_MS = 3000;
  function invalidateStatusCounts61() {
    statusCountsRevision++;
    statusCountsCache = null;
    statusCountsFlight = null;
    statusCountsFlightKey = '';
  }
  let statusCountsFlight = null;
  let statusCountsFlightKey = '';
  let searchTimer = null;
  let suppressCardReload = false;
  let refreshBusy = false;
  let cachedEntryPending = false;
  const FULL_MATERIAL_REVISIT_REUSE_MS = 10 * 1000;
  let fullPoolCache = {projectId: '', items: [], loadedAt: 0};
  let fullPoolFlight = null;
  let fullPoolFlightProjectId = '';

  state.materialQuery61 = state.materialQuery61 || '';
  state.materialAnnotated61 = state.materialAnnotated61 || 'all';
  state.materialPage61 = state.materialPage61 || {
    cursor: '', nextCursor: '', cursorStack: [], page: 1, total: 0,
    unprocessedTotal: 0, processedTotal: 0,
    statusCountsAvailable: false, statusCountsScope: '',
  };
  if (typeof state.materialPage61.statusCountsAvailable !== 'boolean') {
    state.materialPage61.statusCountsAvailable = false;
  }
  state.materialShellSignature61 = state.materialShellSignature61 || '';

  const projectId = () => String(state.project?.id || '');
  const isPagedDataset = () => state.page === '数据集' && transport.mode === 'paged';

  function fullPoolSnapshot61() {
    const pid = projectId();
    if (!pid || fullPoolCache.projectId !== pid || !Array.isArray(fullPoolCache.items)) return null;
    const age = Date.now() - Number(fullPoolCache.loadedAt || 0);
    return {
      items: fullPoolCache.items.slice(),
      fresh: fullPoolCache.loadedAt > 0 && age >= 0 && age < FULL_MATERIAL_REVISIT_REUSE_MS,
    };
  }

  function rememberFullPool61(items, {fresh = false} = {}) {
    const pid = projectId();
    if (!pid || !Array.isArray(items)) return null;
    const sameProject = fullPoolCache.projectId === pid;
    fullPoolCache = {
      projectId: pid,
      items: items.slice(),
      loadedAt: fresh ? Date.now() : (sameProject ? Number(fullPoolCache.loadedAt || 0) : 0),
    };
    return fullPoolCache;
  }

  function restoreFullPool61() {
    const snapshot = fullPoolSnapshot61();
    if (!snapshot) return null;
    state.images = snapshot.items.slice();
    return snapshot;
  }

  function invalidateFullPool61() {
    if (fullPoolCache.projectId === projectId()) fullPoolCache.loadedAt = 0;
  }

  async function loadFullPool61() {
    const pid = projectId();
    if (!pid) return [];
    if (fullPoolFlight && fullPoolFlightProjectId === pid) return fullPoolFlight;
    const run = (async () => {
      const images = await responseJson(await materialFetch(`/api/projects/${encodeURIComponent(pid)}/images`, {
        headers: {Accept: 'application/json'},
        credentials: 'same-origin',
      }));
      const rows = Array.isArray(images) ? images : [];
      if (projectId() === pid) rememberFullPool61(rows, {fresh: true});
      return rows;
    })();
    fullPoolFlight = run;
    fullPoolFlightProjectId = pid;
    try {
      return await run;
    } finally {
      if (fullPoolFlight === run) {
        fullPoolFlight = null;
        fullPoolFlightProjectId = '';
      }
    }
  }

  async function ensureFullPool61({force = false} = {}) {
    const pid = projectId();
    if (!pid) return [];
    const snapshot = restoreFullPool61();
    if (!force && snapshot?.fresh) return snapshot.items.slice();
    const rows = await loadFullPool61();
    if (projectId() === pid) state.images = Array.isArray(rows) ? rows.slice() : [];
    return Array.isArray(rows) ? rows.slice() : [];
  }

  function filters61() {
    const tab = state.data412Tab || 'all';
    return {
      query: String(state.materialQuery61 || '').trim(),
      sourceId: String(state.materialSourceFilter61 || 'all'),
      processingStatus: tab === 'processed' ? 'processed' : tab === 'unprocessed' ? 'unprocessed' : '',
      annotationState: ['unannotated','annotated','needs_review'].includes(tab)?tab:'',sourceBatchId:state.materialBatchFilter61||'',qualityStatus:state.materialQualityFilter61||'',createdFrom:state.materialCreatedFrom61||'',createdTo:state.materialCreatedTo61||'',
      labels: [...(state.data412Labels || new Set())],
      annotated: tab === 'processed' ? (state.materialAnnotated61 || 'all') : 'all',
    };
  }

  function filterSignature61() {
    const f = filters61();
    return JSON.stringify([
      projectId(), state.data412Tab || 'unprocessed', f.query, f.sourceId,
      f.processingStatus, [...f.labels].sort(), f.annotated,f.sourceBatchId,f.annotationState,f.qualityStatus,f.createdFrom,f.createdTo,
    ]);
  }

  function shellSignature61() {
    return JSON.stringify([
      state.data412Tab || 'unprocessed',
      Boolean(state.data412DeleteMode),
    ]);
  }

  function hasDatasetShell61() {
    return Boolean(
      isPagedDataset()
      && document.querySelector('.data426-shell')
      && document.getElementById('data412Grid')
      && document.getElementById('data412Pager')
    );
  }

  function rememberDatasetPage61() {
    if (state.page !== '数据集' || transport.mode !== 'paged') return false;
    const info = state.materialPage61 || {};
    state.materialPageCache61 = {
      projectId: projectId(),
      signature: filterSignature61(),
      items: Array.isArray(state.images) ? state.images.slice() : [],
      page: {
        cursor: info.cursor || '',
        nextCursor: info.nextCursor || '',
        cursorStack: Array.isArray(info.cursorStack) ? info.cursorStack.slice() : [],
        page: Math.max(1, Number(info.page) || 1),
        total: Number(info.total || 0),
        unprocessedTotal: Number(info.unprocessedTotal || 0),
        processedTotal: Number(info.processedTotal || 0),
        statusCountsScope: info.statusCountsScope || '',
        statusCountsAvailable: info.statusCountsAvailable === true,
      },
    };
    return true;
  }

  function restoreDatasetPage61() {
    const cache = state.materialPageCache61;
    const signature = filterSignature61();
    if (!cache
        || String(cache.projectId || '') !== projectId()
        || String(cache.signature || '') !== signature
        || !Array.isArray(cache.items)) {
      cachedEntryPending = false;
      return false;
    }
    state.images = cache.items.slice();
    state.materialPage61 = {
      ...(state.materialPage61 || {}),
      ...(cache.page || {}),
      cursorStack: Array.isArray(cache.page?.cursorStack) ? cache.page.cursorStack.slice() : [],
    };
    state.materialFilterSignature61 = signature;
    cachedEntryPending = true;
    return true;
  }

  async function fetchMaterialPage61(page = 1, signal = null) {
    const pid = projectId();
    if (!pid) return {items: [], total: 0, next_cursor: null};
    const f = filters61();
    const params = buildMaterialQuery({
      ...f,
      page,
      pageSize: transport.pageSize || 48,
    });
    return responseJson(await materialFetch(`/api/v61/projects/${encodeURIComponent(pid)}/materials?${params}`, {
      headers: {Accept: 'application/json'},
      credentials: 'same-origin',
      ...(signal ? {signal} : {}),
    }));
  }

  async function fetchStatusCounts61({force = false} = {}) {
    const pid = projectId();
    if (!pid) return {unprocessed: 0, processed: 0};
    const sourceId = String(state.materialSourceFilter61 || 'all');
    const key = JSON.stringify([pid, sourceId]);
    if (!force && statusCountsCache?.key === key
        && Date.now() - statusCountsCache.at < STATUS_COUNTS_REUSE_MS) return statusCountsCache.data;
    if (statusCountsFlight && statusCountsFlightKey === key) return statusCountsFlight;
    const revision = statusCountsRevision;
    const params = new URLSearchParams();
    if (sourceId !== 'all') params.append('storage_source_id', sourceId);
    const task = materialFetch(`/api/v61/projects/${encodeURIComponent(pid)}/materials/status-counts?${params}`, {
      headers: {Accept: 'application/json'},
      credentials: 'same-origin',
    }).then(responseJson).then(data => {
      // Invalidation releases the flight slot, but earlier awaiters may still
      // be waiting. Never hand them a retired count that could rewrite totals.
      if (revision !== statusCountsRevision || projectId() !== pid || String(state.materialSourceFilter61 || 'all') !== sourceId)
        throw Object.assign(new Error('素材状态统计结果已过期'), {code:'MATERIAL_STATUS_COUNTS_RETIRED'});
      statusCountsCache = {key, at: Date.now(), data};
      return data;
    });
    statusCountsFlight = task;
    statusCountsFlightKey = key;
    try { return await task; }
    finally { if (statusCountsFlight === task) { statusCountsFlight = null; statusCountsFlightKey = ''; } }
  }

  async function refreshSummary61() {
    const pid = projectId();
    if (!pid || !isPagedDataset()) return;
    const expectedPage = state.page;
    try {
      const counts = await fetchStatusCounts61();
      if (projectId() !== pid) return;
      if (state.page !== expectedPage || !isPagedDataset()) return;
      state.materialSummary61 = {
        total: Number(counts.total || 0),
        annotated: Number(counts.annotated || 0),
      };
      decorateSummary61();
    } catch (_error) {
      // Summary enhancement must never block the page.
    }
  }

  function decorateSummary61() {
    if (transport.mode !== 'paged') return;
    const summary = state.materialSummary61;
    if (!summary) return;
    for (const stat of document.querySelectorAll('#summary .stat')) {
      const key = stat.querySelector('.k');
      const value = stat.querySelector('.v');
      if (!key || !value) continue;
      const text = key.textContent.trim();
      if (text === '图片 / 已标注' || text === '素材 / 已标注') {
        value.textContent = `${summary.total}/${summary.annotated}`;
      } else if (text === '标注框' || text === '当前页标注框') {
        key.textContent = '当前页标注框';
        value.textContent = String((state.images || []).reduce((sum, row) => sum + Number(row.box_count || 0), 0));
      }
    }
  }

  function restoreControls61() {
    const q = document.getElementById('data412Q');
    if (q) {
      q.value = state.materialQuery61 || '';
      q.oninput = () => {
        state.materialQuery61 = q.value || '';
        retireMaterialPage61();
        clearTimeout(searchTimer);
        searchTimer = setTimeout(() => loadMaterialPage61({reset: true}), 220);
      };
    }
    const ann = document.getElementById('data412Ann');
    if (ann) {
      ann.value = state.materialAnnotated61 || 'all';
      ann.onchange = () => {
        state.materialAnnotated61 = ann.value || 'all';
        loadMaterialPage61({reset: true});
      };
    }
    const source = document.getElementById('materialSource61');
    if (source) {
      source.value = state.materialSourceFilter61 || 'all';
      source.onchange = () => {
        state.materialSourceFilter61 = source.value || 'all';
        loadMaterialPage61({reset: true});
      };
    }
  }

  function decorateStorage61() {
    const storageApi = window.PlatformCore?.storage;
    const toolbar = document.querySelector('.data426-toolbar');
    if (toolbar && !document.getElementById('materialSource61')) {
      const enabled = storageApi?.enabledStorageSources?.(state.storageSources61 || []) || [];
      const selected = String(state.materialSourceFilter61 || 'all');
      toolbar.insertAdjacentHTML('afterbegin', `<select id="materialSource61" class="select storage61-filter"><option value="all">全部来源</option>${enabled.map(source => `<option value="${escHtml(source.id)}" ${String(source.id) === selected ? 'selected' : ''}>${escHtml(source.name)}</option>`).join('')}</select>`);
    }
    const sourceSelect = document.getElementById('materialSource61');
    if (sourceSelect) sourceSelect.value = String(state.materialSourceFilter61 || 'all');

    const cards = [...document.querySelectorAll('.data426-card')];
    const cardRows = materialRowsByCardIdentity(cards, state.images);
    cards.forEach((card, index) => {
      const row = cardRows[index];
      const meta = card.querySelector('.data426-meta');
      if (!row || !meta || meta.querySelector('.storage61-badge')) return;
      const source = (state.storageSources61 || []).find(item => item.id === (row.storage_source_id || 'default_local'));
      const label = storageApi?.storageSourceLabel?.(source) || row.storage_type || '本地';
      meta.insertAdjacentHTML('beforeend', `<span class="storage61-badge">${escHtml(label)}</span>`);
    });
  }

  function syncLabelChipState61() {
    const selected = state.data412Labels || new Set();
    const clear = document.querySelector('.data426-chip.clear');
    if (clear) clear.classList.toggle('on', selected.size === 0);
  }

  function decorateLabelSearch61() {
    const host = document.querySelector('.data426-filtertop');
    const chips = host?.querySelector('.data426-chips');
    if (!chips) return;
    let search = host.querySelector('[data-material-label-search]');
    if (!search) {
      search = document.createElement('input'); search.className = 'input';
      search.placeholder = '搜索标签名称或编码'; search.setAttribute('aria-label', '搜索素材标签');
      search.dataset.materialLabelSearch = ''; search.value = state.materialLabelQuery61 || '';
      chips.before(search);
    }
    const render = () => {
      const labels = [...(state.labels || []), ...(state.images || []).flatMap(row => row.labels || [])];
      const candidates = materialLabelCandidates(labels, state.data412Labels, search.value);
      chips.innerHTML = '<button class="data426-chip clear">全部</button>' + candidates.map(row =>
        `<button class="data426-chip ${state.data412Labels?.has(row.code) ? 'on' : ''}" data-label-code="${escHtml(row.code)}" title="${escHtml(row.code)}">${escHtml(row.name)}</button>`).join('');
      chips.querySelector('.clear').onclick = () => { window.clearLabels412(); render(); };
      chips.querySelectorAll('[data-label-code]').forEach(button => { button.onclick = () => window.toggleLabel412(button.dataset.labelCode); });
      syncLabelChipState61();
    };
    search.oninput = () => { state.materialLabelQuery61 = search.value; render(); };
    render();
  }

  function decorateDataset61() {
    const info = state.materialPage61;
    const tabs = [...document.querySelectorAll('.data424-tabs button')];
    if (tabs[0]?.querySelector('b')) tabs[0].querySelector('b').textContent = info.statusCountsAvailable === false ? '—' : String(info.unprocessedTotal || 0);
    if (tabs[1]?.querySelector('b')) tabs[1].querySelector('b').textContent = info.statusCountsAvailable === false ? '—' : String(info.processedTotal || 0);
    const count = document.getElementById('data412Count');
    if (count) count.textContent = `${info.total || 0} 张`;
    if (count?.parentElement) {
      let annotation = count.parentElement.querySelector('[data-material-annotation-counts]');
      if (!annotation) {
        annotation = document.createElement('span');
        annotation.dataset.materialAnnotationCounts = '';
        annotation.setAttribute('role', 'status');
        count.insertAdjacentElement('afterend', annotation);
      }
      const status = info.annotationCounts;
      annotation.textContent = status?.error ? '标注状态统计读取失败' : status
        ? `已标注 ${status.annotated} · 未标注 ${status.unannotated} · 已确认无目标 ${status.confirmed_empty} · 未知 ${status.unknown}`
        : '正在读取标注状态统计';
    }
    const filterCount = document.getElementById('materialFilterCount');
    if (filterCount) {
      const selectedLabels = state.data412Labels?.size || 0;
      const selectedFields = ['materialBatchFilter61', 'materialQualityFilter61', 'materialCreatedFrom61', 'materialCreatedTo61']
        .filter(key => String(state[key] || '').trim()).length;
      const activeFilters = selectedLabels + selectedFields;
      filterCount.textContent = String(activeFilters);
      filterCount.hidden = activeFilters === 0;
    }
    const selectedCount = document.getElementById('data412SelCount');
    if (selectedCount) selectedCount.textContent = `已选 ${(state.data412Selected || new Set()).size} 张`;
    const pager = document.getElementById('data412Pager');
    if (pager) {
      const pages = Math.max(1, Math.ceil(Number(info.total || 0) / Number(transport.pageSize || 48)));
      window.PlatformCore?.pagination?.mountPagination?.(pager, {
        page: info.page,
        pageSize: transport.pageSize || 48,
        total: Number(info.total || 0),
        totalPages: pages,
        hasPrevious: info.page > 1,
        hasNext: info.page < pages,
      }, {
        label: '数据集素材分页',
        showPageSize: true,
        pageSizes: [10, 20, 48, 50, 100],
        onPageChange: targetPage => loadMaterialPage61({page: targetPage}),
        onPageSizeChange: pageSize => {
          transport.pageSize = pageSize;
          return loadMaterialPage61({reset: true});
        },
      });
    }
    decorateStorage61();
    decorateLabelSearch61();
    restoreControls61();
    syncLabelChipState61();
    decorateSummary61();

    const buttons = [...document.querySelectorAll('.data426-head button')];
    const clean = buttons.find(button => button.textContent.trim() === '清洗当前素材');
    if (clean) clean.onclick = () => window.runMaterialBatch62?.('CLEAN');
    const ready = buttons.find(button => button.textContent.trim() === '当前素材无需清洗');
    if (ready) ready.onclick = () => window.runMaterialBatch62?.('MARK_CLEAN_SKIPPED');
  }

  function patchPagedDataset61() {
    if (!hasDatasetShell61() || typeof baseRenderCards !== 'function') return false;
    suppressCardReload = true;
    state.data412Page = 1;
    try { baseRenderCards(); } finally { suppressCardReload = false; }
    decorateDataset61();
    return true;
  }

  function renderPagedDataset61({forceShell = false} = {}) {
    if (window.UploadConfirmationRuntime?.renderIfActive?.()) return 'upload-confirmation';
    if(window.NegativePoolRuntime?.active('materials'))return window.NegativePoolRuntime.renderPool('materials');
    if (!isPagedDataset() || typeof baseRenderDatasets !== 'function') return false;
    const structure = shellSignature61();
    const needsShell = forceShell || !hasDatasetShell61() || state.materialShellSignature61 !== structure;
    if (needsShell) {
      suppressCardReload = true;
      state.data412Page = 1;
      try { baseRenderDatasets(); } finally { suppressCardReload = false; }
      state.materialShellSignature61 = structure;
      decorateDataset61();
      return 'shell';
    }
    patchPagedDataset61();
    return 'patch';
  }

  function retireMaterialPage61() {
    requestSerial++;
    pageLoadAbort?.abort();
    pageLoadAbort = null;
    pageLoadFlight = null;
    pageLoadFlightKey = '';
  }
  async function loadMaterialPage61({reset = false, page = undefined} = {}) {
    if (!isPagedDataset()) return {stale: true};
    const selectionScope=filterSignature61();if(state.materialSelectionScope549!==selectionScope){state.data412Selected?.clear?.();state.materialSelectionScope549=selectionScope}
    const info = state.materialPage61;
    if (reset) {
      info.page = 1;
    }
    const requestedPage = page === undefined ? Math.max(1, Number(info.page) || 1) : Math.max(1, Number(page) || 1);
    const flightKey = JSON.stringify([projectId(), filterSignature61(), requestedPage, transport.pageSize || 48]);
    if (pageLoadFlight && pageLoadFlightKey === flightKey) return pageLoadFlight;
    retireMaterialPage61();
    const controller = new AbortController();
    pageLoadAbort = controller;
    const countsScope = JSON.stringify([projectId(), String(state.materialSourceFilter61 || 'all')]);
    if (info.statusCountsScope !== countsScope) info.statusCountsAvailable = false;

    const run = (async () => {
      const serial = ++requestSerial;
      const expectedPage = state.page;
      try {
        const totalsPromise = fetchStatusCounts61().catch(error => ({error}));
        info.annotationCounts = null;
        const query = buildMaterialQuery({...filters61(), page: 1});
        query.delete('page');
        query.delete('page_size');
        void materialFetch(`/api/v61/projects/${encodeURIComponent(projectId())}/materials/annotation-counts?${query}`, {
          credentials: 'same-origin', signal: controller.signal,
        }).then(responseJson).then(counts => {
          if (!['total', 'annotated', 'unannotated', 'confirmed_empty', 'unknown'].every(key => Number.isSafeInteger(counts?.[key])))
            throw new Error('素材标注统计响应无效');
          return counts;
        }).catch(() => ({error: true})).then(counts => {
          if (controller.signal.aborted || serial !== requestSerial || state.page !== expectedPage
              || !isPagedDataset() || selectionScope !== filterSignature61()) return;
          info.annotationCounts = counts;
          decorateDataset61();
        });
        const materialPage = await fetchMaterialPage61(requestedPage, controller.signal);
        if (controller.signal.aborted || serial !== requestSerial || state.page !== expectedPage || !isPagedDataset()) return {stale: true};
        state.images = Array.isArray(materialPage.items) ? materialPage.items : [];
        info.nextCursor = materialPage.next_cursor || '';
        info.total = Number(materialPage.total || 0);
        info.page = Math.max(1, Number(materialPage.page || requestedPage));
        transport.lastPage = materialPage;
        state.materialFilterSignature61 = filterSignature61();
        rememberDatasetPage61();
        const mode = renderPagedDataset61();
    window.NegativePoolRuntime?.decorateOriginal('materials');
        // The page is ready when its records paint. Slow, revision-keyed
        // status badges must not hold navigation, search, or refresh open.
        // A later request owns the summary; retired page callbacks cannot
        // overwrite newer cards or counters.
        void totalsPromise.then(counts => {
          if (controller.signal.aborted || serial !== requestSerial
              || state.page !== expectedPage || !isPagedDataset()
              || countsScope !== JSON.stringify([projectId(), String(state.materialSourceFilter61 || 'all')])) return;
          if (counts.error?.code === 'MATERIAL_STATUS_COUNTS_RETIRED') return;
          if (counts.error) {
            info.statusCountsAvailable = false;
            window.toast?.(`素材状态数量读取失败，可刷新重试：${counts.error.message || counts.error}`);
          } else {
            info.unprocessedTotal = Number(counts.unprocessed || 0);
            info.processedTotal = Number(counts.processed || 0);
            info.statusCountsAvailable = true;
            info.statusCountsScope = countsScope;
            state.materialSummary61 = {
              total: Number(counts.total || 0),
              annotated: Number(counts.annotated || 0),
            };
            decorateSummary61();
          }
          rememberDatasetPage61();
          decorateDataset61();
        });
        return {stale: false, mode, items: state.images, total: info.total};
      } catch (error) {
        if (controller.signal.aborted || serial !== requestSerial) return {stale: true};
        if (isPagedDataset()) window.toast?.(error.message || String(error));
        return {stale: false, error};
      }
    })();

    pageLoadFlightKey = flightKey;
    pageLoadFlight = run;
    try {
      return await run;
    } finally {
      if (pageLoadFlight === run) {
        pageLoadFlight = null;
        pageLoadFlightKey = '';
        if (pageLoadAbort === controller) pageLoadAbort = null;
      }
    }
  }

  async function focusedRefresh61() {
    if (!isPagedDataset()) return false;
    const info = state.materialPage61;
    // Refresh completion belongs to the visible page. Summary counters may
    // take longer across a large repository, but must not hold the button.
    const pageRead = loadMaterialPage61({page: info.page || 1});
    void refreshSummary61();
    await pageRead;
    return true;
  }

  window.materialNext61 = async () => {
    const info = state.materialPage61;
    const pages = Math.max(1, Math.ceil(Number(info.total || 0) / Number(transport.pageSize || 48)));
    if (info.page >= pages) return;
    await loadMaterialPage61({page: info.page + 1});
  };

  window.materialPrev61 = async () => {
    const info = state.materialPage61;
    if (info.page <= 1) return;
    await loadMaterialPage61({page: info.page - 1});
  };

  window.materialFilteredIds61 = async () => {
    const pid = projectId();
    if (!pid) return [];
    const f = filters61();
    const ids = [];
    let cursor = '';
    do {
      const params = buildMaterialQuery({...f, cursor, limit: 1000});
      const page = await responseJson(await materialFetch(`/api/v61/projects/${encodeURIComponent(pid)}/materials/ids?${params}`, {headers: {Accept: 'application/json'}, credentials: 'same-origin'}));
      ids.push(...(page.items || []).map(String));
      cursor = page.next_cursor || '';
    } while (cursor);
    return ids;
  };

  const baseTab = window.setData412Tab;
  window.setData412Tab = function setPagedMaterialTab(tab) {
    if (!isPagedDataset()) return baseTab?.(tab);
    state.data412Tab = tab;
    state.data412Labels?.clear?.();
    state.data412Selected?.clear?.();
    state.data412DeleteMode = false;
    state.data412Page = 1;
    state.materialAnnotated61 = 'all';
    state.materialShellSignature61 = '';
    renderPagedDataset61({forceShell: true});
    void loadMaterialPage61({reset: true});
  };

  const baseToggleLabel = window.toggleLabel412;
  window.toggleLabel412 = function togglePagedMaterialLabel(label) {
    if (!isPagedDataset()) return baseToggleLabel?.(label);
    if (state.data412Labels.has(label)) state.data412Labels.delete(label);
    else state.data412Labels.add(label);
    const active = document.activeElement;
    if (active?.classList?.contains('data426-chip') && !active.classList.contains('clear')) {
      active.classList.toggle('on', state.data412Labels.has(label));
    }
    syncLabelChipState61();
    void loadMaterialPage61({reset: true});
  };

  const baseClearLabels = window.clearLabels412;
  window.clearLabels412 = function clearPagedMaterialLabels() {
    if (!isPagedDataset()) return baseClearLabels?.();
    state.data412Labels.clear();
    document.querySelectorAll('.data426-chip').forEach(button => button.classList.toggle('on', button.classList.contains('clear')));
    void loadMaterialPage61({reset: true});
  };

  window.setMaterialFilter549=(key,value)=>{state[key]=String(value||'');state.data412Selected.clear();void loadMaterialPage61({reset:true})};
  window.materialBatchFilters61 = () => {
    const value = filters61();
    return {
      query: value.query,
      storage_source_ids: value.sourceId && value.sourceId !== 'all' ? [value.sourceId] : [],
      processing_status: value.processingStatus,
      source_batch_id:value.sourceBatchId,annotation_state:value.annotationState,quality_status:value.qualityStatus,created_from:value.createdFrom,created_to:value.createdTo,
      labels: [...value.labels],
      // Raw-batch bulk actions must not include already annotated or index-pending rows.
      annotated: value.processingStatus === 'unprocessed' ? false : value.annotated === 'marked' ? true : value.annotated === 'unmarked' ? false : null,
    };
  };
  window.materialCurrentPageIds61 = () => (state.images || []).map(row => String(row.id));
  window.materialSelectedIds61 = () => [...(state.data412Selected || new Set())].map(String);
  // The durable batch owner estimates and freezes all matching IDs at one
  // repository revision; visible page cards are never the deletion truth.
  window.deleteFilteredMaterials61 = async () => {
    if (!isPagedDataset() || !state.data412DeleteMode) return window.toast?.('请先进入数据集批量操作');
    const filters = window.materialBatchFilters61?.() || {};
    const narrowed = Boolean(
      filters.source_batch_id||filters.annotation_state||filters.quality_status||filters.created_from||filters.created_to||String(filters.query || '').trim() || (filters.labels || []).length
      || (filters.storage_source_ids || []).length
      || (state.data412Tab === 'processed' && String(state.materialAnnotated61 || 'all') !== 'all')
    );
    if (!narrowed) return window.toast?.('请先按标签、名称、来源或标注状态筛选，不能一键删除整个素材池');
    return window.runMaterialBatch62?.('DELETE_INDEX', {scope: 'FILTERED'});
  };
  window.clearProjectMaterials61 = () => window.runMaterialBatch62?.('DELETE_INDEX', {scope:'PROJECT'});
  window.deleteData424 = imageId => window.runMaterialBatch62?.('DELETE_INDEX',{scope:'SELECTED',imageIds:[String(imageId)]});
  window.batchDelete426 = window.batchDelete429 = () => window.runMaterialBatch62?.('DELETE_INDEX',{scope:'SELECTED',imageIds:[...(state.data424Selected||[])]});
  window.reloadMaterialPage61 = async () => {
    invalidateFullPool61();
    invalidateStatusCounts61();
    // A mutation needs evidence newer than any same-filter request already in flight.
    // Starting the replacement increments requestSerial and fences the older response.
    pageLoadFlightKey = '';
    const result = await loadMaterialPage61({reset: true});
    try { await window.ZipImportRuntime?.reconcile?.('material-page'); } catch (_) {}
    return result;
  };

  const baseMarkReady = window.markReady412;
  window.markReady412 = async function markReadyAndRefreshPagedMaterials(imageIds) {
    const result = await baseMarkReady?.(imageIds);
    invalidateFullPool61();
    invalidateStatusCounts61();
    if (isPagedDataset()) await loadMaterialPage61({reset: true});
    return result;
  };

  const baseBatchDelete = window.batchDelete412;
  window.batchDelete412 = async function durablePagedDelete() {
    if (!isPagedDataset()) return baseBatchDelete?.();
    if (!(state.data412Selected?.size)) return window.toast?.('请选择要删除的素材');
    return window.runMaterialBatch62?.('DELETE_INDEX', {scope: 'SELECTED'});
  };

  window.renderData412Cards = function pagedMaterialCards() {
    if (!isPagedDataset() || suppressCardReload) return baseRenderCards?.();
    const q = document.getElementById('data412Q');
    const ann = document.getElementById('data412Ann');
    const nextQuery = q?.value || state.materialQuery61 || '';
    const nextAnn = ann?.value || state.materialAnnotated61 || 'all';
    const changed = nextQuery !== state.materialQuery61 || nextAnn !== state.materialAnnotated61;
    state.materialQuery61 = nextQuery;
    state.materialAnnotated61 = nextAnn;
    state.data412Page = 1;
    if (changed) {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => loadMaterialPage61({reset: true}), 220);
      return;
    }
    patchPagedDataset61();
  };

  window.renderDatasets424 = function serverPagedDatasets() {
    if (window.UploadConfirmationRuntime?.renderIfActive?.()) return 'upload-confirmation';
    if (!isPagedDataset()) return baseRenderDatasets?.();
    const signature = filterSignature61();
    const useCachedEntry = cachedEntryPending && signature === state.materialFilterSignature61;
    const needsLoad = !hasDatasetShell61() || signature !== state.materialFilterSignature61;
    const mode = renderPagedDataset61();
    if (needsLoad) {
      cachedEntryPending = false;
      const info = state.materialPage61 || {};
      if (useCachedEntry) void loadMaterialPage61({page: info.page || 1});
      else void loadMaterialPage61({reset: true});
    }
    return mode;
  };

  function beforeNavigate61(page) {
    const target = page === '自动标注' ? '自动标注及清洗' : String(page || '');
    const current = String(state.page || '');
    const leavingDataset = current === '数据集' && target !== '数据集' && transport.mode === 'paged';
    const leavingFull = requiresFullMaterialPool(current) && transport.mode === 'full';
    if (leavingDataset) {
      rememberDatasetPage61();
      clearTimeout(searchTimer);
      retireMaterialPage61();
    }
    if (leavingFull) rememberFullPool61(state.images);
    const full = requiresFullMaterialPool(target);
    transport.mode = full ? 'full' : 'paged';
    let restored = false;
    let fullPool = null;
    if (target === '数据集') {
      restored = restoreDatasetPage61();
      if (!restored) state.materialFilterSignature61 = '';
      state.materialShellSignature61 = '';
    } else if (full) {
      fullPool = restoreFullPool61();
    }
    return Object.freeze({
      target,
      full,
      restored,
      fullPoolRestored: Boolean(fullPool),
      fullPoolFresh: Boolean(fullPool?.fresh) && !leavingDataset,
    });
  }

  function afterNavigate61(page, navigation) {
    const target = String(navigation?.target || (page === '自动标注' ? '自动标注及清洗' : page || ''));
    const full = navigation?.full === true || (navigation?.full == null && requiresFullMaterialPool(target));
    if(target==='数据集')void window.UploadConfirmationRuntime?.restoreForProject?.(state.project?.id);
    if (full) {
      const action = window.NavigationStability?.action?.(target);
      if (navigation?.fullPoolFresh) return true;
      setTimeout(async () => {
        try {
          if (state.page !== target) return;
          const images = await loadFullPool61();
          const commit = () => {
            state.images = Array.isArray(images) ? images : [];
            if (typeof window.render === 'function') window.render();
            else if (typeof render === 'function') render();
          };
          if (action?.commit) action.commit(commit);
          else if (state.page === target) commit();
        } catch (error) {
          if (!action || action.isCurrent?.()) window.toast?.(error.message || String(error));
        }
      }, 0);
    } else if (target !== '数据集') {
      setTimeout(refreshSummary61, 0);
    }
    return true;
  }

  const onRefreshCapture = event => {
    const button = event?.target?.closest?.('#refreshBtn');
    if (!button || !isPagedDataset()) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    if (button.disabled || refreshBusy) return;
    refreshBusy = true;
    invalidateStatusCounts61();
    button.disabled = true;
    void focusedRefresh61().then(
      () => window.toast?.('素材已刷新'),
      error => window.toast?.(error?.message || error),
    ).finally(() => {
      refreshBusy = false;
      if (button?.isConnected !== false) button.disabled = false;
    });
  };
  document.addEventListener('click', onRefreshCapture, true);

  const runtime = {
    build: 'material-pagination-runtime-422212',
    load: loadMaterialPage61,
    ensureFullPool: ensureFullPool61,
    selectionFilters() {
      const value = filters61();
      const result = {};
      if (value.query) result.query = value.query;
      if (value.sourceId && value.sourceId !== 'all') result.storage_source_ids = [value.sourceId];
      if (value.processingStatus) result.processing_status = value.processingStatus;
      if (Array.isArray(value.labels) && value.labels.length) result.labels = value.labels.slice();
      if (value.annotated === 'marked') result.annotated = true;
      if (value.annotated === 'unmarked') result.annotated = false;
      return result;
    },
    refresh: focusedRefresh61,
    invalidate() {
      invalidateFullPool61();
      invalidateStatusCounts61();
      retireMaterialPage61();
      // Label remap updates MaterialRepository projection; a navigation cache
      // must never restore a pre-remap label card after this invalidation.
      state.materialPageCache61 = null;
      state.images = [];
      state.materialFilterSignature61 = '';
      state.materialShellSignature61 = '';
      cachedEntryPending = false;
      return true;
    },
    patch: patchPagedDataset61,
    render: renderPagedDataset61,
    beforeNavigate: beforeNavigate61,
    afterNavigate: afterNavigate61,
    state() {
      return {
        requestSerial,
        refreshBusy,
        pageReadPending: Boolean(pageLoadFlight),
        summaryCached: Boolean(statusCountsCache && Date.now() - statusCountsCache.at < STATUS_COUNTS_REUSE_MS),
        filterSignature: state.materialFilterSignature61 || '',
        shellSignature: state.materialShellSignature61 || '',
        cachedItems: Array.isArray(state.materialPageCache61?.items) ? state.materialPageCache61.items.length : 0,
        cachedEntryPending,
        fullPoolCachedItems: Array.isArray(fullPoolCache.items) ? fullPoolCache.items.length : 0,
        fullPoolInflight: Boolean(fullPoolFlight),
      };
    },
  };
  window.MaterialPaginationRuntime61 = runtime;

  setTimeout(() => {
    if (state.page !== '数据集') {
      refreshSummary61();
      return;
    }
    const signature = filterSignature61();
    const needsBootstrap = !hasDatasetShell61() || signature !== state.materialFilterSignature61;
    if (needsBootstrap) loadMaterialPage61({reset: true});
  }, 0);
  setTimeout(() => { if (state.page !== '数据集') refreshSummary61(); }, 1200);
  return true;
}
