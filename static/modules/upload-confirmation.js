import {withRequestDeadline} from './api.js?v=20261021s';
const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export const uploadSessionKey = projectId => `material-upload-session:${projectId}`;
// Confirmation UI/decision state is intentionally separate from the upload
// request identity.  It must never replace the active request_id of another tab.
export const confirmationSessionKey = (projectId, sessionId = '') =>
  `material-upload-confirmation:v1:${projectId}${sessionId ? `:${sessionId}` : ''}`;

export function confirmationRows(batches) {
  const seen = new Set();
  return batches.flatMap(batch => (batch.items || []).filter(item => {
    const id = String(item.image_id || '');
    if (!id || seen.has(id) || item.missing || !item.image || String(item.image.id) !== id || item.image.retired_at || item.image.lifecycle_status === 'retired') return false;
    seen.add(id);
    return true;
  }).map(item => ({...item, batchId: String(batch.id), cleanTaskId: batch.clean_task_id || ''})));
}

export function decisionGroups(rows, selected, decision) {
  const groups = new Map();
  for (const row of rows) {
    if (!selected.has(String(row.image_id)) || row.decision !== 'pending') continue;
    if (decision === 'clean' && row.cleanTaskId) throw new Error('该批次已有清洗任务；剩余图片可直接标注或稍后处理');
    if (decision === 'clean' && (row.image.annotated || (row.image.annotation_state && row.image.annotation_state !== 'unannotated'))) throw new Error('已产生标注的图片请使用现有标注质量审计');
    if (!groups.has(row.batchId)) groups.set(row.batchId, []);
    groups.get(row.batchId).push(String(row.image_id));
  }
  return groups;
}

export function uploadSampleSelectionValid(kind) {
  // Labels and negative categories are optional: ordinary uploads may be
  // confirmed without preselecting targets, and pool categories are management
  // metadata. Only the material purpose is required.
  return kind === 'positive' || kind === 'negative';
}

export function installUploadConfirmationRuntime({getState, api, getContainer, previewImage, notify, title = "完成图片上传", showReceiptTotals = () => true, storage = globalThis.localStorage, document: doc = globalThis.document, window: win = globalThis.window} = {}) {
  let session = null, batches = [], selected = new Set(), visible = false, busy = false, loading = false, error = '', page = 1, failurePage = 1, generation = 0;
  let sampleKind = '', targetLabels = new Set(), negativeCategories = new Set(), categories = [], categoryError = '', categoryLoading = false;
  const PAGE_SIZE = 48;
  const state = () => getState?.() || {};
  const activeProject = () => String(state().project?.id || state().projectId || '');
  const say = message => (notify || win?.toast)?.(message);
  const endpoint = (project, batch) => `/api/v55/projects/${encodeURIComponent(project)}/upload-batches/${encodeURIComponent(batch)}`;
  const current = (project, token) => token === generation && (!activeProject() || activeProject() === String(project));
  const request = (url, options={}) => withRequestDeadline(signal => api(url, {...options,signal}), {timeoutMs:30000,label:'上传回执'});
  const sessionIdentity = value => String(value?.requestIds?.[0] || value?.batchIds?.[0] || '');
  let sessionWriteError = '';
  const read = (project, sessionId = '') => {
    try {
      if (sessionId) {
        const current = JSON.parse(storage?.getItem(confirmationSessionKey(project, sessionId)) || 'null');
        return current || null;
      }
      const pointer = JSON.parse(storage?.getItem(confirmationSessionKey(project)) || 'null');
      if (pointer?.sessionId) {
        const current = JSON.parse(storage?.getItem(confirmationSessionKey(project, String(pointer.sessionId))) || 'null');
        if (current) return current;
      }
      // Legacy old page only; Vue scoped storage deliberately returns null for
      // the upload-identity key so another tab's request can never be adopted.
      return JSON.parse(storage?.getItem(uploadSessionKey(project)) || 'null');
    } catch { return null; }
  };
  function readAny(project) {
    const pointed = read(project);
    if (pointed) return pointed;
    let best = null;
    try {
      const prefix = confirmationSessionKey(project) + ':';
      for (let index = 0; index < (storage?.length || 0); index += 1) {
        const key = storage.key(index) || '';
        if (!key.startsWith(prefix)) continue;
        const value = JSON.parse(storage.getItem(key) || 'null');
        if (!value || String(value.projectId || project) !== String(project)) continue;
        if (!best || String(value.updatedAt || '') > String(best.updatedAt || '')) best = value;
      }
    } catch { /* corrupted confirmation state is ignored, upload identity stays separate */ }
    return best;
  }
  function recordSession(value) {
    const projectId = String(value.projectId || '');
    if (!projectId) return null;
    const sessionId = sessionIdentity(value);
    if (!sessionId) return null;
    const prior = read(projectId, sessionId) || {};
    const next = {...prior, ...value, failed:Array.isArray(value.failed)?value.failed.length:(value.failed??prior.failed??0), projectId, batchIds: [...new Set((value.batchIds || prior.batchIds || []).map(String))], updatedAt: new Date().toISOString()};
    sessionWriteError = '';
    try {
      storage?.setItem(confirmationSessionKey(projectId, sessionId), JSON.stringify(next));
      // Pointer is confirmation-only: another session may replace it without
      // touching the active upload request identity.
      storage?.setItem(confirmationSessionKey(projectId), JSON.stringify({
        sessionId, updatedAt: next.updatedAt,
      }));
    } catch {
      sessionWriteError = '上传确认状态未能保存到浏览器；为避免误报，请检查存储空间后重试。';
    }
    return next;
  }
  const sessionIdsOf = value => [...new Set([...(value?.batchIds || []),...(value?.requestIds || [])].map(String))];
  const sessionComplete = () => Boolean(session) && unconfirmedCount() === 0
    && !confirmationRows(batches).some(row => row.decision === 'pending' || row.decision === 'clean')
    && !batches.some(batch => batch.clean_task_id);
  function forgetCompletedSession() {
    if (!session || !sessionComplete()) return false;
    try {
      const sessionId = sessionIdentity(session);
      if (sessionId) storage?.removeItem?.(confirmationSessionKey(session.projectId, sessionId));
      const pointer = JSON.parse(storage?.getItem?.(confirmationSessionKey(session.projectId)) || 'null');
      if (!sessionId || String(pointer?.sessionId || '') === sessionId) {
        storage?.removeItem?.(confirmationSessionKey(session.projectId));
      }
      // Never delete the legacy upload-identity key: another tab's request may
      // still own it. Server receipts remain the completion evidence.
    } catch { /* unreadable local state must never resurrect a finished banner */ }
    return true;
  }
  async function fetchReceipts(projectId, ids, token = generation, recovering = false) {
    const results = [];
    for (const id of ids) {
      if(!current(projectId,token)) throw new Error('项目已切换');
      let receipt;
      try {receipt = await request(endpoint(projectId, id));} catch(e) {if(recovering && e.httpStatus===404)continue;throw e;}
      if(!current(projectId,token)) throw new Error('项目已切换');
      if(recovering && receipt.upload_request_status && receipt.upload_request_status !== 'SUCCEEDED') continue;
      if (String(receipt.id) !== String(id)) throw new Error('上传批次回执不匹配');
      results.push(receipt);
    }
    return results;
  }
  const sessionIds = value => [...new Set([...(value?.batchIds || []),...(value?.requestIds || [])].map(String))];
  const accountedFiles = batch => {
    const items = (batch.items || []).length + (batch.upload_failed || []).length;
    const manifest = Array.isArray(batch.upload_request_manifest) ? batch.upload_request_manifest.length : 0;
    // A SUCCEEDED receipt is the durable completion proof: every manifest file
    // was imported, rejected, or proven duplicate. Never keep a stale
    // "待核验" badge for a completed upload session.
    return String(batch.upload_request_status || '').toUpperCase() === 'SUCCEEDED' ? Math.max(items, manifest) : items;
  };
  const unconfirmedCount = () => Math.max(0, Number(session?.totalFiles || 0) - batches.reduce((count, batch) => count + accountedFiles(batch), 0));
  const availableLabels = () => {
    const data = state(), byCode = new Map();
    const projectLabels = (data.project?.labels || []).map((row,index) => typeof row === 'string'
      ? {code:row,...(data.project?.label_meta?.[index] || {})} : row);
    for (const row of [...(data.labels || []), ...projectLabels]) {
      const code = String(typeof row === 'string' ? row : row?.code || '');
      if (!code || (typeof row === 'object' && ((row.status && row.status !== 'active') || row.active === false || row.enabled === false))) continue;
      if (!byCode.has(code)) byCode.set(code, String(typeof row === 'string' ? row : row.display_name || row.name || code));
    }
    return [...byCode].map(([code, name]) => ({code, name}));
  };
  async function loadCategories(projectId = session?.projectId, token = generation) {
    if (!projectId || categoryLoading) return;
    categoryLoading = true; categoryError = ''; mount();
    try {
      const result = await request(`/api/v61/projects/${encodeURIComponent(projectId)}/negative-pool/categories`);
      if (current(projectId, token)) categories = (result.items || []).filter(row => row.enabled !== false);
    } catch (e) { if (current(projectId, token)) categoryError = String(e.message || e); }
    finally { if (current(projectId, token)) { categoryLoading = false; mount(); } }
  }
  function sampleMarkup() {
    const labels = availableLabels();
    return `<fieldset class="uc-sample-kind"><legend><b>素材用途</b> · 本次所选图片统一设置</legend><div class="uc-sample-options"><label><input type="radio" name="uc-kind" value="positive" ${sampleKind==='positive'?'checked':''}> 普通素材（待标注）</label><label><input type="radio" name="uc-kind" value="negative" ${sampleKind==='negative'?'checked':''}> 负样本素材</label></div>
      ${sampleKind==='positive'?`<div class="uc-sample-options">${labels.map(row=>`<label><input type="checkbox" data-uc-label="${escapeHtml(row.code)}" ${targetLabels.has(row.code)?'checked':''}> ${escapeHtml(row.name)} · ${escapeHtml(row.code)}</label>`).join('')||'<span>暂无可用标签；以后在标注工作台选择即可。</span>'}</div><small>标签选填。不选择标签也不会创建 GT 或目标框；图片只进入“待标注”。</small>`:''}
      ${sampleKind==='negative'?`<div class="uc-sample-options">${categories.map(row=>`<label><input type="checkbox" data-uc-category="${escapeHtml(row.id)}" ${negativeCategories.has(String(row.id))?'checked':''}> ${escapeHtml(row.name)}</label>`).join('')||'<span>暂无可用负样本分类，可留空。</span>'}<button type="button" class="btn mini" data-upload-action="create-category">新建分类</button><button type="button" class="btn mini" data-upload-action="reload-categories" ${categoryLoading?'disabled':''}>刷新分类</button></div>${categoryError?`<p class="uc-error" role="alert">${escapeHtml(categoryError)}</p>`:''}<small>分类选填、可多选。图片只作为背景素材加入公共负样本池，不写入目标标签；如原图已有正式标注，转入时会按确认清理当前标注。</small>`:''}
      <p class="uc-hint">默认不执行清洗；文件格式、有效性、内容身份与存储完整性仍会检查。</p></fieldset>`;
  }
  function mount(container = getContainer?.()) {
    if (!container || !session || activeProject() && activeProject() !== session.projectId) return;
    let root = container.querySelector('[data-upload-confirmation]');
    if (!root) {root = doc.createElement('section'); root.dataset.uploadConfirmation = ''; container.prepend(root);}
    if(visible && container.firstElementChild !== root || visible && container.children?.length > 1) container.replaceChildren(root);
    root.className = 'upload-confirmation';
    const rows = confirmationRows(batches), pending = rows.filter(r => r.decision === 'pending');
    if (!visible) {
      root.innerHTML = pending.length || unconfirmedCount() || error ? `<button class="btn" data-upload-action="open">${escapeHtml(title)} · ${pending.length} 张待处理${unconfirmedCount()?` · 待核验回执 ${unconfirmedCount()} 张`:''}</button>${error ? `<span role="status">${escapeHtml(error)}</span>` : ''}` : '';
    } else {
      const failures = batches.flatMap(b => b.upload_failed || []);
      const successfulNames = new Set(batches.flatMap(batch => batch.items || []).map(row => String(row.image?.filename || '')));
      const retryNames = [...new Set(failures.map(row => String(row.name || '')).filter(name => name && !successfulNames.has(name)))];
      const total = session.totalFiles || batches.reduce((n,b) => n + (b.upload_request_manifest?.length || b.items?.length || 0), 0);
      const start = (page - 1) * PAGE_SIZE, pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
      root.innerHTML = `<style>.upload-confirmation{margin:16px 0}.upload-confirmation .uc-workspace{padding:24px;background:var(--panel,#fff);border:1px solid var(--line,#dce3ec);border-radius:16px}.upload-confirmation .uc-head,.upload-confirmation .uc-actions{display:flex;gap:12px;align-items:center;flex-wrap:wrap;justify-content:space-between}.upload-confirmation .uc-summary{display:flex;gap:24px;flex-wrap:wrap;margin:20px 0;color:var(--muted,#64748b)}.upload-confirmation .uc-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:16px;margin:20px 0}.upload-confirmation .uc-card{border:1px solid var(--line,#dce3ec);border-radius:12px;overflow:hidden}.upload-confirmation .uc-card:has(input:checked){outline:2px solid #3665ef}.upload-confirmation .uc-card img{width:100%;height:150px;object-fit:contain;background:#f1f5f9}.upload-confirmation .uc-card button{border:0;padding:0;width:100%;cursor:zoom-in}.upload-confirmation .uc-caption{padding:10px;display:grid;gap:8px}.upload-confirmation .uc-name{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.upload-confirmation .uc-error{color:#b42318}.upload-confirmation .uc-sample-kind{margin:20px 0;padding:16px;border:1px solid var(--line,#dce3ec);border-radius:12px}.upload-confirmation .uc-sample-options{display:flex;flex-wrap:wrap;align-items:center;gap:12px 20px;margin:12px 0}.upload-confirmation .uc-sample-options label{display:inline-flex;gap:6px;align-items:center}</style><div class="uc-workspace" aria-busy="${loading || busy}"><div class="uc-head"><h2>${escapeHtml(title)}</h2><button class="btn" data-upload-action="later" ${busy?'disabled':''}>稍后处理</button></div><div class="uc-summary">${showReceiptTotals()?`<span>本次选择 <b>${total}</b> 张</span><span>成功入库 <b>${rows.length}</b> 张</span><span>上传失败 <b>${failures.length || (Array.isArray(session.failed)?session.failed.length:Number(session.failed)||0)}</b> 张</span>`:''}<span>等待处理 <b>${pending.length}</b> 张</span>${showReceiptTotals()||unconfirmedCount()?`<span>待核验回执 <b>${unconfirmedCount()}</b> 张</span>`:''}</div>${unconfirmedCount()?`<p role="status">仍有图片等待服务端回执核验。<button class="btn" data-upload-action="refresh" ${loading?'disabled':''}>重新核验上传回执</button></p>`:''}${loading?'<p role="status">正在核对服务端上传回执…</p>':''}${error?`<p class="uc-error" role="alert">${escapeHtml(error)} <button class="btn" data-upload-action="refresh">重新读取</button></p>`:''}<div class="uc-actions"><label><input type="checkbox" data-upload-action="all" ${pending.length && pending.every(r=>selected.has(String(r.image_id)))?'checked':''} ${busy?'disabled':''}> 全选待处理图片</label><span>已选择 ${selected.size} 张</span></div><div class="uc-grid">${rows.slice(start,start+PAGE_SIZE).map(r=>`<article class="uc-card"><button data-preview="${escapeHtml(r.image_id)}" aria-label="查看 ${escapeHtml(r.image.filename)} 大图"><img src="${escapeHtml(r.image.thumbnail_url || `/api/v61/projects/${encodeURIComponent(session.projectId)}/materials/${encodeURIComponent(r.image_id)}/content/thumbnail?edge=384`)}" loading="lazy" decoding="async" alt="${escapeHtml(r.image.filename)}"></button><div data-thumbnail-error="${escapeHtml(r.image_id)}" hidden role="status">缩略图加载失败 <button class="btn mini" data-retry-thumbnail="${escapeHtml(r.image_id)}">重试</button></div><div class="uc-caption"><label class="uc-name" title="${escapeHtml(r.image.filename)}"><input type="checkbox" data-id="${escapeHtml(r.image_id)}" ${selected.has(String(r.image_id))?'checked':''} ${busy || r.decision!=='pending'?'disabled':''}> ${escapeHtml(r.image.filename)}</label><span>${r.decision==='clean'?'已提交清洗':r.decision==='ready'?(sampleKind==='negative'?'无需清洗 · 已加入负样本池':'无需清洗 · 待标注'):'待处理'}</span>${r.cleanTaskId?`<button class="btn mini" data-task="${escapeHtml(r.cleanTaskId)}">查看清洗进度</button>`:''}</div></article>`).join('')}</div><div class="uc-actions"><span>第 ${page} / ${pages} 页</span><div><button class="btn" data-upload-action="prev" ${page<=1?'disabled':''}>上一页</button> <button class="btn" data-upload-action="next" ${page>=pages?'disabled':''}>下一页</button></div></div>${failures.length?`<details><summary>上传失败 ${failures.length} 张</summary>${failures.slice((failurePage-1)*48,failurePage*48).map(f=>`<p>${escapeHtml(f.name)}：${escapeHtml(f.reason)}</p>`).join('')}<div class="uc-actions"><button class="btn" data-upload-action="failure-prev" ${failurePage<=1?'disabled':''}>上一页</button><span>第 ${failurePage} / ${Math.ceil(failures.length/48)} 页</span><button class="btn" data-upload-action="failure-next" ${failurePage*48>=failures.length?'disabled':''}>下一页</button><button class="btn" data-upload-action="retry" ${retryNames.length?'':'disabled'}>${retryNames.length?'重新选择失败图片':'失败文件与成功文件同名，请核对后重新上传'}</button></div></details>`:''}${sampleMarkup()}<div class="uc-actions" style="margin-top:24px"><button class="btn" data-upload-action="smart" ${busy||!selected.size?'disabled':''}>智能质量分析</button><button class="btn" data-upload-action="clean" ${busy||!selected.size?'disabled':''}>清洗后继续</button><button class="btn" data-upload-action="ready-annotate" ${busy||!selected.size||sampleKind==='negative'?'disabled':''}>确定并进入标注</button><button class="btn primary" data-upload-action="ready" ${busy||!selected.size?'disabled':''}>确定</button></div></div>`;
    }
    root.querySelectorAll?.('.uc-card img').forEach(img => {img.onerror = () => {const card=img.closest('.uc-card');const feedback=card?.querySelector('[data-thumbnail-error]');if(feedback)feedback.hidden=false;img.hidden=true;};});
    root.onchange = event => {
      if (busy) return;
      const input = event.target;
      if (input.dataset.uploadAction === 'all') selected = input.checked ? new Set(pending.map(r=>String(r.image_id))) : new Set();
      else if (input.dataset.id) {if(input.checked)selected.add(input.dataset.id);else selected.delete(input.dataset.id);}
      else if (input.name === 'uc-kind') {sampleKind = input.value;if(sampleKind==='negative')void loadCategories();}
      else if (input.dataset.ucLabel) {if(input.checked)targetLabels.add(input.dataset.ucLabel);else targetLabels.delete(input.dataset.ucLabel);}
      else if (input.dataset.ucCategory) {if(input.checked)negativeCategories.add(input.dataset.ucCategory);else negativeCategories.delete(input.dataset.ucCategory);}
      mount(container);
    };
    root.onclick = event => {
      const button = event.target.closest('button'); if (!button || button.disabled) return;
      if(button.dataset.retryThumbnail){const card=button.closest('.uc-card'),img=card?.querySelector('img'),feedback=card?.querySelector('[data-thumbnail-error]');if(img){if(feedback)feedback.hidden=true;img.hidden=false;const source=img.getAttribute('src');img.removeAttribute('src');img.setAttribute('src',source);}return;}
      if (button.dataset.preview) {const row = rows.find(r=>String(r.image_id)===button.dataset.preview); if(row) previewImage?.(row.image); return;}
      if (button.dataset.task) {win?.showTaskProgress427?.('clean',button.dataset.task);return;}
      const action = button.dataset.uploadAction;
      if (action==='later') {
        session=recordSession({...session,deferred:true});
        if(sessionWriteError){visible=true;error=sessionWriteError;say(error);mount(container);return;}
        visible=false;win?.renderDatasets424?.();mount(container);
      }
      if (action==='open'||action==='refresh') void open(session);
      if (action==='prev'||action==='next') {page += action==='prev'?-1:1;mount(container);}
      if(action==='failure-prev'||action==='failure-next'){failurePage+=action==='failure-prev'?-1:1;mount(container);container.querySelector('details')?.setAttribute('open','');}
      if(action==='retry') {
        const successfulNames = new Set(batches.flatMap(batch => batch.items || []).map(row => String(row.image?.filename || '')));
        const retryNames = [...new Set(batches.flatMap(batch => batch.upload_failed || []).map(row => String(row.name || '')).filter(name => name && !successfulNames.has(name)))];
        if(retryNames.length) win?.ImageUppyView?.open?.({retryNames});
      }
      if(action==='smart')void win?.openSmartMaterialAudit?.({imageIds:[...selected],projectId:session.projectId,source:'upload'});
      if(action==='reload-categories')void loadCategories();
      if(action==='create-category')void (async()=>{const name=win?.prompt?.('新建负样本分类名称');if(!name?.trim())return;const projectId=session.projectId,token=generation;try{const created=await request(`/api/v61/projects/${encodeURIComponent(projectId)}/negative-pool/categories`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:name.trim()})});if(!current(projectId,token))return;const id=String(created.item?.id||created.category?.id||created.id||'');if(id)negativeCategories.add(id);await loadCategories(projectId,token);}catch(e){if(current(projectId,token)){categoryError=String(e.message||e);mount();}}})();
      if (action==='clean') void submit('clean');
      if (action==='ready') void submit('ready');
      if (action==='ready-annotate') void submit('ready',{annotate:true});
    };
  }
  async function open(value) {
    if (busy) return false;
    session = recordSession({...value,deferred:false}); if (!session) return false;
    const recordedError=sessionWriteError;
    const token = ++generation; visible=true;loading=true;error=recordedError;selected.clear();batches=[];page=1;failurePage=1;sampleKind='positive';targetLabels.clear();negativeCategories.clear();categories=[];categoryLoading=false;categoryError='';
    await win?.setPage?.('数据集'); if(!current(session.projectId,token))return false;mount();
    try {const next=await fetchReceipts(session.projectId,sessionIds(session),token,true);if(!current(session.projectId,token))return false;batches=next;session=recordSession({...session,batchIds:[...new Set([...(session.batchIds||[]),...next.map(batch=>String(batch.id))])]});}
    catch(e){error=String(e.message||e);}
    finally {if(token===generation){loading=false;if(current(session.projectId,token))mount();}}
    return !error;
  }
  async function restoreForProject(projectId, {autoOpen = true, sessionId = ''} = {}) {
    // Navigation may restore while open() is awaiting setPage; keep that request owner.
    if (busy || loading) return false;
    const value=sessionId?read(String(projectId),String(sessionId)):readAny(String(projectId));
    if(!value || !(value.batchIds?.length || value.requestIds?.length))return false;
    const token=++generation;session=value;visible=false;error='';sampleKind='positive';targetLabels.clear();negativeCategories.clear();categories=[];categoryError='';categoryLoading=false;
    try {const next=await fetchReceipts(String(projectId),sessionIds(value),token,true);if(!current(session.projectId,token))return false;batches=next;session=recordSession({...value,batchIds:[...new Set([...(value.batchIds||[]),...next.map(b=>String(b.id))])]});if(sessionWriteError)error=sessionWriteError;const complete=sessionComplete();if(complete)forgetCompletedSession();visible=!complete && autoOpen && (confirmationRows(batches).some(r=>r.decision==='pending') || unconfirmedCount()>0) && !value.deferred;mount();return true;}catch(e){if(!current(String(projectId),token))return false;error=String(e.message||e);mount();return false;}
  }
  async function submit(decision, {annotate = false} = {}) {
    if(busy||loading||!session)return false;
    busy=true;error='';mount();const projectId=session.projectId, token=generation, chosen=new Set(selected), ready=[];
    try {
      batches=await fetchReceipts(projectId,session.batchIds,token);if(!current(projectId,token))return false;
      const isClean = decision === 'clean';
      const pendingIds=confirmationRows(batches).filter(r=>r.decision==='pending').map(r=>String(r.image_id));
      const targets=chosen.size?chosen:new Set(pendingIds);
      const groups=decisionGroups(confirmationRows(batches),targets,isClean?'clean':'ready');
      const imageIds=[...groups.values()].flat();
      if (!sampleKind) throw new Error('请选择素材用途：普通素材或负样本素材');
      if (!imageIds.length) throw new Error('所选图片已处理，请刷新上传回执');
      // Empty labels/categories are legal: ordinary images may be confirmed
      // without preselected targets, and negative categories are optional.
      await request(`/api/v61/projects/${encodeURIComponent(projectId)}/negative-pool/upload-intent`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({image_ids:imageIds,sample_type:sampleKind,label_codes:sampleKind==='positive'?[...targetLabels]:[],category_ids:sampleKind==='negative'?[...negativeCategories]:[]})});
      if(!current(projectId,token))return false;
      for(const [batchId,ids] of groups){
        if(!current(projectId,token))return false;
        const updated=await request(`${endpoint(projectId,batchId)}/decisions`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({clean_image_ids:isClean?ids:[],ready_image_ids:isClean?[]:ids})});
        if(!current(projectId,token))return false;
        batches=batches.map(b=>String(b.id)===batchId?updated:b);
        if(!isClean)ready.push(...ids);
      }
      selected.clear();
      if(sampleKind==='positive'&&annotate&&ready.length && (!activeProject() || activeProject()===projectId)){state().annotationQueue414=ready;await win?.openAnnotation?.(ready[0]);}
      if (forgetCompletedSession()) { selected.clear(); }
      return true;
    }catch(e){if(current(projectId,token)){error=String(e.message||e);say(error);}return false;}finally{busy=false;if(current(projectId,token))mount();}
  }
  const runtime={open,recordSession,restoreForProject,mount,submit,renderIfActive(){if(!visible||!session||(activeProject() && activeProject()!==session.projectId))return false;mount();return true;},getSession:()=>session,destroy(){generation++;doc?.querySelectorAll('[data-upload-confirmation]').forEach(el=>el.remove());session=null;batches=[];selected.clear();sampleKind='';targetLabels.clear();negativeCategories.clear();categories=[];}};
  if(win)win.UploadConfirmationRuntime=runtime;
  return runtime;
}



