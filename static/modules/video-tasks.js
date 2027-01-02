import {
  canonicalTaskProgressPercent,
  canonicalTaskStatus,
  exactTaskQueuePosition,
  isCanonicalTaskActive,
} from './task-runtime-truth.js';

const STATUS_TEXT = {
  ACCEPTED: '已受理',
  QUEUED: '排队中',
  WAITING_RESOURCE: '等待资源',
  PREPARING: '准备中',
  RUNNING: '处理中',
  PAUSING: '暂停中',
  PAUSED: '已暂停',
  RESUMING: '恢复中',
  RETRYING: '重试中',
  AWAITING_CONFIRMATION: '待确认',
  PARTIAL_SUCCESS: '部分成功',
  SUCCEEDED: '已完成',
  CANCEL_REQUESTED: '正在停止',
  CANCELLED: '已停止',
  FAILED: '失败',
  BLOCKED_BY_ENVIRONMENT: '缺少运行环境',
  BLOCKED_BY_HARDWARE: '缺少硬件',
};

function positive(value, field) {
  const number = Number(value);
  if (!Number.isFinite(number) || number <= 0) throw new Error(`${field} 必须大于 0`);
  return number;
}

export function videoTaskFormValues(mode, values = {}) {
  const payload = {mode};
  if (mode === 'interval_seconds') payload.interval_seconds = positive(values.intervalSeconds, '时间间隔');
  else if (mode === 'fps') payload.extract_fps = positive(values.extractFps, '抽帧率');
  else if (mode === 'fixed_count') payload.fixed_count = Math.trunc(positive(values.fixedCount, '固定帧数'));
  else throw new Error('不支持的切帧方式');
  if (Number(values.maxFrames) > 0) payload.max_frames = Math.trunc(Number(values.maxFrames));
  if (values.ingestionMode === 'preview') {
    if ((payload.fixed_count || 0) > 5000 || (payload.max_frames || 0) > 5000) throw new Error('暂存预览每次最多 5000 帧');
    payload.ingestion_mode = 'preview';
  }
  return payload;
}

export function isActiveVideoTask(task) {
  return isCanonicalTaskActive(task);
}

export function normalizeVideoTask(task = {}) {
  const status = canonicalTaskStatus(task);
  const progressPercent = canonicalTaskProgressPercent(task);
  const reportedProgress = [task.training_display_progress?.overall_progress, task.progress_percent, task.progress]
    .find(value => value !== null && value !== undefined && value !== '');
  const progressKnown = (typeof reportedProgress === 'number' || (typeof reportedProgress === 'string' && reportedProgress.trim() !== ''))
    && Number.isFinite(Number(reportedProgress));
  let samplingText = '未知方式';
  if (task.mode === 'fixed_count') samplingText = `固定抽取 ${Number(task.fixed_count || 0)} 帧`;
  else if (task.mode === 'fps') samplingText = `每秒 ${Number(task.extract_fps || 0)} 帧`;
  else if (task.mode === 'interval_seconds') samplingText = `每 ${Number(task.interval_seconds || 0)} 秒 1 帧`;
  if (task.operation === 'ingest_staged_frames') samplingText = '确认入库';
  const queuePosition = exactTaskQueuePosition(task);
  const waitReason = String(task.resource_wait_reason || '').trim();
  const queuedRuntime = queuePosition
    ? `资源队列第 ${queuePosition} 位${waitReason ? ` · ${waitReason}` : ''}`
    : (waitReason ? `等待资源 · ${waitReason}` : '');
  const attempt = Math.max(0, Math.trunc(Number(task.attempt || 0)));
  const recoveryRuntime = (
    attempt > 1
    && ['RUNNING', 'RESUMING', 'RETRYING', 'CANCEL_REQUESTED'].includes(status)
  ) ? `恢复执行 · 第 ${attempt} 次执行` : '';
  const runtimeText = ['QUEUED', 'WAITING_RESOURCE'].includes(status)
    ? queuedRuntime
    : recoveryRuntime;
  const extractedRaw = task.result?.extracted_frames ?? task.extracted_frames;
  const extractedFramesKnown = typeof extractedRaw === 'number'
    && Number.isSafeInteger(extractedRaw) && extractedRaw >= 0;
  return {
    ...task,
    status,
    progress: progressPercent,
    progress_percent: progressPercent,
    progressKnown,
    statusText: STATUS_TEXT[status] || status,
    queuePosition,
    waitReason,
    attempt,
    runtimeText,
    samplingText,
    extractedFrames: extractedFramesKnown ? extractedRaw : 0,
    extractedFramesKnown,
  };
}

export function mountVideoStage(root, {projectId,taskId,split,request}) {
  const base = `/api/v33/projects/${encodeURIComponent(projectId)}/video-tasks/${encodeURIComponent(taskId)}/staged-frames`;
  const batch = `/app/#/projects/${encodeURIComponent(projectId)}/materials?source_batch_id=${encodeURIComponent(taskId)}`;
  const escape = value => String(value??'').replace(/[&<>"']/g, ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
  const states = {PENDING_CONFIRMATION:'待确认',IMPORTED:'已入库',FAILED:'入库失败',EXCLUDED:'已排除'};
  const operations = {QUEUED:'等待入库',RUNNING:'正在入库',SUCCEEDED:'入库完成',PARTIAL_SUCCESS:'部分入库',FAILED:'入库失败',CANCELLED:'入库已停止'};
  let page, offset=0, all=false, purpose='unclassified', category='', label='', affirmative=false, busy=false, message='', epoch=0;
  let labels=[],categories=[];
  const selected=new Set();
  function draw() {
    if (!root.isConnected) return;
    const receipt=page?.ingestion;
    const complete=receipt?.result;
    const frozen=Boolean(receipt);
    const count=all?(page?.total||0)-selected.size:selected.size;
    const valid=count>0 && (purpose==='unclassified'||(purpose==='positive'&&label)||(purpose==='negative'&&category&&affirmative));
    const cards=(page?.items||[]).map(row=>{
      const index=Number(row.frame_index);
      const src=`${base}/${index}/content`;
      return `<article class="card"><a href="${escape(src)}" target="_blank" rel="noopener" aria-label="查看源帧 ${index}"><img loading="lazy" width="128" height="96" src="${escape(src)}?thumbnail=true" alt="源帧 ${index}"></a>
        <div>${frozen?`源帧 ${index} · ${escape(states[row.state]||row.state)}`:`<label><input type="checkbox" data-frame="${index}" ${all!==selected.has(index)?'checked':''}> 源帧 ${index}</label>`} · ${Number(row.frame_time_seconds).toFixed(3)} 秒</div>
        ${row.error?`<small>${escape(row.error)}</small>`:''}<a href="${escape(src)}?download=true">下载</a></article>`;
    }).join('');
    const options=(items,key,current)=>`<option value="">请选择</option>${items.map(item=>`<option value="${escape(item[key])}" ${item[key]===current?'selected':''}>${escape(item.display_name||item.name||item[key])}</option>`).join('')}`;
    root.innerHTML=`<div class="row"><strong>暂存切帧结果</strong><button class="btn mini" data-action="refresh">刷新入库状态</button>${complete?.ingested_frames?`<a href="${escape(batch)}">查看该视频入库素材</a>`:''}</div>
    ${message?`<div class="alert warn" role="alert">${escape(message)}</div>`:''}
    ${page?`<p role="status">已抽取 ${Number(page.total)} 张 · ${escape(receipt?operations[receipt.status]||receipt.status:'待确认入库')}${complete?` · 已入库 ${Number(complete.ingested_frames)} · 失败 ${Number(complete.failed_frames)} · 已排除 ${Number(complete.excluded_frames)}`:''}</p>`:''}
    ${page&&!frozen?`<div class="row"><button class="btn mini" data-action="page">选择本页</button><button class="btn mini" data-action="all">选择全部暂存帧</button><button class="btn mini" data-action="clear">取消选择</button><span>已选 ${count} 张${all?`，排除 ${selected.size} 张`:''}</span></div>`:''}
    <div class="card-list" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(145px,1fr));gap:.5rem">${cards}</div>
    ${page?`<div class="row"><button class="btn mini" data-action="previous" ${offset?'':'disabled'}>上一页</button><button class="btn mini" data-action="next" ${page.next_offset===null?'disabled':''}>下一页</button></div>`:''}
    ${page&&!frozen?`<div class="row"><label>入库用途 <select data-purpose><option value="unclassified">原始待处理素材</option><option value="positive" ${purpose==='positive'?'selected':''}>正样本待标注</option>${split==='test'?'':`<option value="negative" ${purpose==='negative'?'selected':''}>负样本</option>`}</select></label>
      ${purpose==='positive'?`<label>目标标签 <select data-label>${options(labels,'code',label)}</select></label>`:''}
      ${purpose==='negative'?`<label>负样本分类 <select data-category>${options(categories,'id',category)}</select></label><label><input type="checkbox" data-affirmative ${affirmative?'checked':''}> 已核对所选帧，不含需保留的标注目标</label>`:''}
      <button class="btn primary" data-action="confirm" ${!valid||busy?'disabled':''}>确认所选帧入库</button></div>`:''}
    ${receipt&&['FAILED','PARTIAL_SUCCESS','CANCELLED'].includes(receipt.status)?`<button class="btn" data-action="retry" ${busy?'disabled':''}>重试未完成入库</button>`:''}`;
  }
  async function load(next=offset) {
    const generation=++epoch;
    try{
      const nextPage=await request(`${base}?offset=${next}`);
      if(generation!==epoch||!root.isConnected)return;
      if(page&&page.revision!==nextPage.revision){selected.clear();all=false;}
      page=nextPage;offset=next;
    }catch(error){if(generation===epoch)message=error.message||'暂存帧读取失败';}
    if(generation===epoch)draw();
  }
  async function write(action) {
    if(busy||!page)return;
    busy=true;message='';draw();
    try{
      const payload={manifest_revision:page.revision,purpose,
        selection:{mode:all?'filtered':'explicit',frame_indices:all?[]:[...selected],excluded_frame_indices:all?[...selected]:[]},
        label_codes:purpose==='positive'?[label]:[],category_ids:purpose==='negative'?[category]:[],affirmative_negative:purpose==='negative'&&affirmative};
      await request(`${base}/${action}`,{method:'POST',headers:{'Content-Type':'application/json'},body:action==='confirm'?JSON.stringify(payload):undefined});
    }catch(error){message=error.message||'入库请求结果未知';}
    finally{busy=false;if(root.isConnected)await load();}
  }
  root.addEventListener('click', event=>{
    const action=event.target.closest('button')?.dataset.action;
    if(action==='refresh'){message='';void load();}
    if(action==='previous')void load(Math.max(0,offset-24));
    if(action==='next'&&page?.next_offset!==null)void load(page.next_offset);
    if(action==='all'||action==='clear'){selected.clear();all=action==='all';draw();}
    if(action==='page'){
      for(const row of page?.items||[]){if(all)selected.delete(row.frame_index);else selected.add(row.frame_index);}
      draw();
    }
    if(action==='confirm'||action==='retry')void write(action);
  });
  root.addEventListener('change', async event=>{
    const field=event.target;
    if(field.dataset.frame!==undefined){const index=Number(field.dataset.frame);if(all!==field.checked)selected.add(index);else selected.delete(index);}
    if(field.dataset.label!==undefined)label=field.value;
    if(field.dataset.category!==undefined)category=field.value;
    if(field.dataset.affirmative!==undefined)affirmative=field.checked;
    if(field.dataset.purpose!==undefined){
      purpose=field.value;label='';category='';affirmative=false;message='';
      try{
        if(purpose==='positive'&&!labels.length){
          const result=await request(`/api/projects/${encodeURIComponent(projectId)}`);
          labels=(result.project?.labels||[]).filter(row=>typeof row==='string'||(row.active!==false&&(!row.status||row.status==='active'))).map(row=>typeof row==='string'?{code:row}:row);
        }
        if(purpose==='negative'&&!categories.length){
          const result=await request(`/api/v61/projects/${encodeURIComponent(projectId)}/negative-pool/categories`);
          categories=(result.items||[]).filter(row=>row.enabled);
        }
      }catch(error){message=error.message;}
    }
    draw();
  });
  draw();
  void load();
}
