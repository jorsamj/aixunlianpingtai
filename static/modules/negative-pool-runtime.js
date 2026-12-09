import {withRequestDeadline} from './api.js?v=20261021s';

// Bounded sequential requests owned by the existing dialog, never a background job.
export async function runNegativePoolBatches({ids=[],result,request,isCurrent=()=>true,onProgress=()=>{}}={}) {
  if(!result){
    const frozen=[...new Set(ids.map(String))];
    result={total:frozen.length,cancelled:false,batches:[]};
    for(let offset=0;offset<frozen.length;offset+=200)result.batches.push({ids:frozen.slice(offset,offset+200),status:'pending'});
  }
  for(const batch of result.batches){
    if(result.cancelled||!isCurrent()){result.cancelled=true;break}
    if(!['pending','failed','unknown'].includes(batch.status))continue;
    const uncertain=batch.status==='unknown'||batch.wasUnknown;
    batch.status='running';onProgress(result);
    try{
      const response=await request(batch.ids);
      batch.status=uncertain?'verified':'succeeded';batch.wasUnknown=!!uncertain;batch.error='';
      const added=response.added??response.removed,existing=response.already_present??response.already_absent;
      const counted=Number.isInteger(added)&&added>=0&&Number.isInteger(existing)&&existing>=0&&added+existing===batch.ids.length;
      batch.added=!uncertain&&counted?added:null;
      batch.existing=!uncertain&&counted?existing:null;
    }catch(error){
      const status=Number(error.httpStatus||error.status||0);
      batch.status=!uncertain&&status>=400&&status<500?'failed':'unknown';
      batch.wasUnknown=!!uncertain||batch.status==='unknown';batch.error=error.message||String(error);
    }
    if(!isCurrent())result.cancelled=true;
    if(!result.cancelled)onProgress(result);
  }
  return result;
}

export function negativePoolReviewItems(records) {
  return records.map(record=>{
    const annotation=record.annotation||{}, image=record.image||{};
    const hash=String(image.content_sha256||'');
    if(!image.id||!Number.isInteger(annotation.version)||!/^[a-f0-9]{64}$/.test(hash))throw Error('图片摘要或标注版本缺失，请刷新后重试');
    return {image_id:String(image.id),expected_version:annotation.version,source_content_sha256:hash};
  });
}
export function negativePoolQuery(filters = {}, page = 1) {
  const q = new URLSearchParams({page: String(page), page_size: '48'});
  for (const key of ['query','joined_days','joined_from','joined_to','review_status']) if (filters[key]) q.set(key, filters[key]);
  if (filters.uncategorized) q.set('uncategorized','true');
  for (const key of ['category_id','label','target_label']) for (const value of filters[key] || []) q.append(key,value);
  return q;
}
export function installNegativePoolRuntime({getState,api,pid,esc,toast,modal,closeModal,addToDraft} = {}) {
  if (window.NegativePoolRuntime) return window.NegativePoolRuntime;
  let project='', active='materials', labelTab='positive', page=1, total=0, rows=[], categories=[], filters={}, selected=new Set(), epoch=0;
  let activeRead=null, categoryRevision=0, materialActionsObserver=null, materialActionsHost=null, materialActionsQueued=false;
  const categoryCache=new Map(), categoryFlights=new Map();
  const memberRuns=new Set();
  let actionEpoch=0;
  const CATEGORY_TTL_MS=60*1000;
  function invalidateCategories(){categoryRevision++;categoryCache.clear();categoryFlights.clear()}
  function categoriesFor(kind,projectId){
    const q=kind==='categories'?String(filters.categoryQuery||''):'';
    const key=JSON.stringify([projectId,q]);
    const cached=categoryCache.get(key);
    if(cached&&Date.now()-cached.at<CATEGORY_TTL_MS)return Promise.resolve(cached.data);
    const flight=categoryFlights.get(key);
    if(flight)return flight;
    const revision=categoryRevision;
    const url=base()+'/categories'+(q?'?query='+encodeURIComponent(q):'');
    let promise;
    promise=Promise.resolve().then(()=>api(url)).then(data=>{
      if(projectId===String(pid())&&revision===categoryRevision)categoryCache.set(key,{data,at:Date.now()});
      return data;
    }).finally(()=>{if(categoryFlights.get(key)===promise)categoryFlights.delete(key)});
    categoryFlights.set(key,promise);
    return promise;
  }
  const view=()=>document.getElementById('view');
  const base=()=>`/api/v61/projects/${encodeURIComponent(pid())}/negative-pool`;
  const reviewName=value=>({annotated:'已标注',unannotated:'待标注',confirmed_empty:'已确认空图',stale:'审核已过期',unknown:'未知 / 未核验'}[value]||'未知 / 未核验');
  const usageName=value=>{if(!value||value==='unknown')return '未知';if(typeof value==='string')return value;return [value.current_algorithm_trained?'当前算法已使用':'',value.other_algorithm_trained?'其他算法已使用':'',({used:'已参与训练',possible:'可能已参与训练',selected:'仅被选入任务',eval_only:'仅用于评估',unused:'有据未使用',unknown:'历史未知'})[value.state]||'历史未知'].filter(Boolean).join(' · ')||'未知'};
  const button=(action,text,extra='')=>`<button type="button" class="btn" data-np="${action}" ${extra}>${text}</button>`;
  const err=e=>toast(e.message||String(e));
  function resetProject(){if(project!==String(pid())){
    actionEpoch++;memberRuns.forEach(run=>run.cancelled=true);
    activeRead?.controller.abort();activeRead=null;invalidateCategories();
    project=String(pid());active='materials';labelTab='positive';filters={};selected.clear();page=1;epoch++;
  }}
  function tabs(kind){const pool=kind==='materials';return `<nav class="negative-pool-tabs" aria-label="${pool?'素材管理':'标签管理'}">${button(pool?'materials':'positive',pool?'训练素材':'正样本标签',`aria-pressed="${pool?active==='materials':labelTab==='positive'}"`)}${button(pool?'pool':'categories',pool?'负样本池':'负样本分类',`aria-pressed="${pool?active==='pool':labelTab==='categories'}"`)}</nav>`}
  function current(token,host,projectId,kind){return token===epoch&&host===view()&&host.isConnected&&String(pid())===projectId&&getState().page===(kind==='pool'?'数据集':'标签管理')&&(kind==='pool'?active==='pool':labelTab==='categories')}
  function selectionText(){
    const el=document.getElementById('negativePoolSelection');if(!el)return;
    if(!selected.size){el.textContent='未选择素材';return}
    const onPage=new Set(rows.map(row=>String(row.id)));
    const offPage=[...selected].filter(id=>!onPage.has(id)).length;
    el.textContent=`已选 ${selected.size} 张${offPage?`（其中 ${offPage} 张不在当前页）`:''}（跨页保留）`;
  }
  function syncSelection(){
    view()?.querySelectorAll?.('[data-np-select]').forEach(box=>{
      box.checked=selected.has(String(box.dataset.npSelect));
    });
    selectionText();
  }
  function load(kind){
    resetProject();
    const host=view();if(!host)return Promise.resolve(null);
    const projectId=String(pid());
    const listUrl=kind==='pool'?base()+'?'+negativePoolQuery(filters,page):'';
    const queryKey=JSON.stringify([projectId,kind,listUrl,kind==='categories'?filters.categoryQuery||'':'']);
    if(activeRead?.key===queryKey&&activeRead.host===host)return activeRead.promise;
    activeRead?.controller.abort();
    const controller=new AbortController(),token=++epoch;
    const shell=host.querySelector?.('#negativePoolShell');
    if(kind==='pool'&&shell){
      // Local refresh: the filter bar, category popover and toolbar keep their
      // DOM (and focus). Only the result grid and pager are repainted.
      const results=host.querySelector?.('#negativePoolResults');
      if(results&&!rows.length)results.innerHTML=poolSkeletonHTML();
      else results?.classList?.add?.('is-refreshing');
    }else{
      host.innerHTML=tabs(kind==='pool'?'materials':'labels')+(kind==='pool'
        ?`<section class="panel negative-pool" id="negativePoolShell">${poolSkeletonHTML()}</section>`
        :'<section class="panel negative-pool"><div role="status">正在读取…</div></section>');
    }
    let promise;
    promise=(async()=>{
      try{
        const [cats,data]=await Promise.all([
          categoriesFor(kind,projectId),
          kind==='pool'?api(listUrl,{signal:controller.signal}):Promise.resolve(null)
        ]);
        if(controller.signal.aborted||!current(token,host,projectId,kind))return;
        categories=cats.items||[];
        if(data){rows=data.items||[];total=Number(data.total||0);}
        const liveShell=kind==='pool'?host.querySelector?.('#negativePoolShell'):null;
        if(kind==='pool'&&liveShell?.isConnected&&host.querySelector('#negativePoolResults'))paintPool(host);
        else if(kind==='pool')host.innerHTML=tabs('materials')+poolHTML();
        else host.innerHTML=tabs('labels')+categoryHTML();
      }catch(e){
        if(controller.signal.aborted||!current(token,host,projectId,kind))return;
        const results=host.querySelector?.('#negativePoolResults');
        if(kind==='pool'&&results&&host.querySelector('#negativePoolShell')){
          results.classList?.remove?.('is-refreshing');
          results.innerHTML=`<div class="alert err" role="alert">${esc(e.message||e)}</div><p>${button('retry','重新读取')}</p>`;
        }else{
          host.innerHTML=tabs(kind==='pool'?'materials':'labels')
            +`<section class="panel negative-pool"><div class="alert err" role="alert">${esc(e.message||e)}</div>${button('retry','重试')}</section>`;
        }
      }finally{if(activeRead?.promise===promise)activeRead=null}
    })();
    activeRead={key:queryKey,host,controller,promise};
    return promise;
  }
  const options=(values,chosen=[])=>values.map(x=>`<option value="${esc(x.id)}" ${chosen.includes(String(x.id))?'selected':''}>${esc(x.name)}</option>`).join('');
  function poolSkeletonHTML(){
    return '<div class="negative-pool-skeleton" role="status" aria-live="polite"><span></span><span></span><span></span><span></span></div>';
  }
  function categoryLabel(){
    if(filters.uncategorized)return '未分类';
    const chosen=(filters.category_id||[]).map(id=>categories.find(c=>String(c.id)===String(id))?.name||id);
    return chosen.length?chosen.join('、'):'全部';
  }
  function categoryMenuHTML(){
    const chosen=(filters.category_id||[]).map(String);
    return `<details class="negative-pool-catfilter" data-np-catfilter>
      <summary><span>分类</span><b>${esc(categoryLabel())}</b></summary>
      <div class="negative-pool-catmenu">
        <input class="input" data-np-cat-search placeholder="搜索分类" aria-label="搜索负样本分类">
        <div class="negative-pool-catlist">
          <label class="negative-pool-catoption"><input type="checkbox" data-np-uncategorized ${filters.uncategorized?'checked':''}><span>未分类</span><small>无分类关联</small></label>
          ${categories.map(c=>`<label class="negative-pool-catoption" data-cat-name="${esc(String(c.name||'').toLowerCase())}"><input type="checkbox" data-np-cat="${esc(c.id)}" ${chosen.includes(String(c.id))?'checked':''}><span>${esc(c.name)}${c.enabled===false?'（已停用）':''}</span><small>${Number(c.material_count||0)}</small></label>`).join('')||'<div class="empty">暂无分类</div>'}
        </div>
        <p class="negative-pool-hint">多选表示命中任一分类；同一图片不会重复计数。</p>
        <div class="row end">${button('clear-categories','清空分类筛选')}</div>
      </div>
    </details>`;
  }
  function cardHTML(row){
    const id=String(row.id),pool=row.negative_pool||{},cats=Array.isArray(pool.categories)?pool.categories:[];
    const conflict=Boolean(pool.requires_annotation_transfer);
    const unavailable=row.source_available===false;
    const state=conflict?'存在正式目标标注，需处理':unavailable?'文件不可用':reviewName(pool.annotation_state||pool.review_status);
    return `<article class="negative-pool-card${conflict?' is-conflict':''}">
      <label class="negative-pool-card-select"><input type="checkbox" data-np-select="${esc(id)}" ${selected.has(id)?'checked':''}><b title="${esc(row.filename||id)}">${esc(row.filename||id)}</b></label>
      <div class="negative-pool-preview" data-np="preview" data-id="${esc(id)}">${window.materialMedia412?.(row,true)||`<img src="${esc(row.thumbnail_url||row.url||'')}" loading="lazy" alt="${esc(row.filename||id)}">`}<button type="button" class="btn mini" data-np="preview" data-id="${esc(id)}" aria-label="查看 ${esc(row.filename||id)}">查看</button></div>
      <div class="negative-pool-card-body">
        <div class="negative-pool-card-tags">${cats.length?cats.map(c=>`<span class="negative-pool-tag${c.enabled===false?' is-off':''}">${esc(c.name)}</span>`).join(''):'<span class="negative-pool-tag is-muted">未分类</span>'}</div>
        <p class="negative-pool-card-status${conflict||unavailable?' is-warn':''}">${esc(state)}</p>
        <details class="negative-pool-detail"><summary>详情</summary><dl>
          <dt>加入时间</dt><dd>${esc(pool.joined_at||'未知')}</dd>
          <dt>训练使用</dt><dd>${esc(usageName(pool.training_usage))}</dd>
          ${conflict?`<dt>当前正式标注</dt><dd>${Number(pool.target_box_count||0)} 个目标框，清理后可合法作为背景素材</dd>`:''}
          <dt>素材 ID</dt><dd><code>${esc(id)}</code></dd>
        </dl>${conflict?`<button type="button" class="btn mini" data-np="clear-annotation" data-id="${esc(id)}">清理当前标注</button>`:''}</details>
      </div>
    </article>`;
  }
  function pagerHTML(){
    const pages=Math.max(1,Math.ceil(total/48));
    return `<span>共 ${total} 张 · 第 ${page} / ${pages} 页</span>${button('prev','上一页',page<=1?'disabled':'')}${button('next','下一页',page>=pages?'disabled':'')}`;
  }
  function paintPool(host){
    const results=host.querySelector?.('#negativePoolResults');
    if(results){
      results.classList?.remove?.('is-refreshing');
      results.innerHTML=rows.map(cardHTML).join('')||`<div class="empty">${total?'当前页没有素材':'当前筛选没有素材'}</div>`;
    }
    const pager=host.querySelector?.('#negativePoolPager');if(pager)pager.innerHTML=pagerHTML();
    const menu=host.querySelector?.('[data-np-catfilter]');
    if(menu){
      const chosen=new Set((filters.category_id||[]).map(String));
      menu.querySelectorAll?.('[data-np-cat]').forEach(box=>{box.checked=chosen.has(String(box.dataset.npCat))});
      const uncategorized=menu.querySelector?.('[data-np-uncategorized]');
      if(uncategorized)uncategorized.checked=Boolean(filters.uncategorized);
      const label=menu.querySelector?.('summary b');if(label)label.textContent=categoryLabel();
    }
    syncSelection();
  }
  function poolHTML(){
    return `<section class="panel negative-pool" id="negativePoolShell">
      <header class="negative-pool-head"><div><h2>负样本池</h2><p>统一管理项目背景素材，供算法训练选择使用。池内素材不含目标标注，仅参与 Train。</p></div>
        <div class="negative-pool-head-actions">${button('upload','上传负样本')}${button('join','从素材库加入')}${button('categories','分类管理')}</div></header>
      <form data-np-form="filters" class="negative-pool-filters">
        <label class="negative-pool-search">名称 / 文件名 / ID<input class="input" name="query" value="${esc(filters.query||'')}" placeholder="搜索素材"></label>
        ${categoryMenuHTML()}
        <details class="negative-pool-advanced"><summary>更多筛选</summary><div class="negative-pool-advanced-fields">
          <label>加入时间<select class="select" name="joined_days"><option value="">全部时间</option><option value="7" ${filters.joined_days==='7'?'selected':''}>最近 7 天</option><option value="30" ${filters.joined_days==='30'?'selected':''}>最近 30 天</option></select></label>
          <label>起始日期<input class="input" name="joined_from" type="date" value="${esc(filters.joined_from||'')}"></label>
          <label>截止日期<input class="input" name="joined_to" type="date" value="${esc(filters.joined_to||'')}"></label>
          <label>标注状态<select class="select" name="review_status"><option value="">全部状态</option>${['unannotated','annotated','confirmed_empty','stale','unknown'].map(status=>`<option value="${status}" ${filters.review_status===status?'selected':''}>${reviewName(status)}</option>`).join('')}</select></label>
        </div></details>
        <button class="btn primary" type="submit">筛选</button>${button('reset','重置')}
      </form>
      <div class="row negative-pool-tools"><span id="negativePoolSelection">未选择素材</span>${button('page-select','选中本页')}${button('all-select','全选当前结果')}${button('draft','加入训练草稿')}
        <details class="negative-pool-more"><summary>更多操作</summary><div>${button('clear','取消全选')}${button('assign','批量设置分类')}${button('unassign','批量移除分类')}${button('remove','移出负样本池')}</div></details>
      </div>
      <div id="negativePoolResults">${rows.map(cardHTML).join('')||`<div class="empty">${total?'当前页没有素材':'当前筛选没有素材'}</div>`}</div>
      <footer id="negativePoolPager" class="row end">${pagerHTML()}</footer>
    </section>`;
  }
  function categoryHTML(){return `<section class="panel negative-pool"><header class="row between"><div><h2>负样本分类</h2><p>一级管理分类，不参与目标检测类别映射。删除分类只移除关联。</p></div>${button('create-category','新建分类')}</header><form class="row" data-np-form="category-search"><input class="input" name="query" placeholder="搜索分类" value="${esc(filters.categoryQuery||'')}"><button class="btn" type="submit">搜索</button></form><div class="negative-pool-category-list">${categories.map(c=>`<article class="row between"><div><b>${esc(c.name)}</b> · ${Number(c.material_count||0)} 张 · ${c.enabled?'启用':'停用'}</div><div class="row">${button('edit-category','编辑',`data-id="${esc(c.id)}"`)}${button('toggle-category',c.enabled?'停用':'启用',`data-id="${esc(c.id)}"`)}${button('delete-category','删除',`data-id="${esc(c.id)}"`)}</div></article>`).join('')||'<div class="empty">暂无分类</div>'}</div></section>`}
  function dialog(title,body,submit){
    const projectId=String(pid()),originPage=getState().page,originEpoch=actionEpoch;
    const layer=modal(title,`<form id="negativePoolDialog" class="negative-pool-dialog">${body}<div class="row end"><button type="button" class="btn" data-np-cancel>取消</button><button class="btn primary" type="submit">确认</button></div><div role="alert" data-np-error></div></form>`,true);
    const form=document.getElementById('negativePoolDialog');
    const lease=window.ModalContentRuntime?.captureOwner?.();
    const current=()=>form.isConnected&&!layer?.classList?.contains('hidden')&&String(pid())===projectId&&getState().page===originPage&&actionEpoch===originEpoch&&(!lease||lease.isCurrent());
    form.querySelector('[data-np-cancel]').onclick=()=>window.closeModalLayer424(layer);
    form.onsubmit=async e=>{e.preventDefault();const btn=form.querySelector('[type=submit]');btn.disabled=true;
      try{if(!current())return;await submit(new FormData(form),current,()=>window.closeModalLayer424(layer));if(!current())return;window.closeModalLayer424(layer);if(originPage==='标签管理')await window.renderLabelManagement414();else if(originPage==='数据集')await window.renderDatasets424()}
      catch(error){if(current())form.querySelector('[data-np-error]').textContent=error.message||String(error)}
      finally{if(current())btn.disabled=false}
    };
  }
  const write=async(path,body,method='POST')=>{
    const result=await api(base()+path,{method,headers:{'Content-Type':'application/json'},...(body?{body:JSON.stringify(body)}:{})});
    if(path.startsWith('/categories')||path.startsWith('/members'))invalidateCategories();
    return result;
  };
  function transferNotice(conflictCount){
    const base='转入负样本池后，这些素材将不再携带当前目标标签和标注框，仅作为背景素材管理；原图、训练历史与历史标注版本保留。';
    if(conflictCount===0)return base;
    if(conflictCount>0)return `${base} 其中 ${conflictCount} 张存在正式目标标注，本次确认会清理其当前标注。`;
    return `${base} 如所选素材已有正式标注，请确认后一并清理其当前标注。`;
  }
  async function preflightAnnotations(ids){
    const merged={count:0,items:[],annotation_versions:{}};
    for(let offset=0;offset<ids.length;offset+=5000){
      const chunk=ids.slice(offset,offset+5000);
      const data=await api(base()+'/members/preflight',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({image_ids:chunk})});
      merged.count+=Number(data.count||0);
      merged.items.push(...(data.items||[]));
      Object.assign(merged.annotation_versions,data.annotation_versions||{});
    }
    return merged;
  }
  async function memberDialog(ids,{action='add',onComplete}={}){
    const frozen=[...new Set(ids.map(String))],projectId=String(pid()),originPage=getState().page,originEpoch=actionEpoch;
    if(!frozen.length)return toast('请先选择素材');
    if(frozen.length>50000)return toast('每次最多选择50000张，请缩小范围');
    const adding=action!=='remove';
    let preflight=null;
    if(adding){
      try{preflight=await preflightAnnotations(frozen)}
      catch(error){toast(error.message||String(error));return}
      if(String(pid())!==projectId||actionEpoch!==originEpoch)return;
    }
    const annotationVersions=preflight?.annotation_versions||{};
    const conflictCount=adding?Number(preflight?.count||0):null;
    const needsConfirm=adding&&conflictCount>0;
    const title=adding?'转入负样本池':'移出负样本池';
    const categoryOptions=categories.filter(c=>c.enabled!==false);
    const layer=modal(title,`<form id="negativePoolMembers" class="negative-pool-dialog">
      <p>本次选择 ${frozen.length} 张。</p>
      ${adding?`<p>${esc(transferNotice(conflictCount))}</p>
        <fieldset class="negative-pool-dialog-cats"><legend>负样本分类（选填，可多选）</legend>${categoryOptions.map(c=>`<label class="negative-pool-catoption"><input type="checkbox" name="category_ids" value="${esc(c.id)}"><span>${esc(c.name)}</span></label>`).join('')||'<p class="muted">暂无分类，可稍后在“分类管理”中创建。</p>'}</fieldset>
        ${needsConfirm?'<label class="negative-pool-confirm"><input type="checkbox" name="annotation_confirmed" required>我已了解并确认：转入后清理所选素材的当前正式标注</label>':''}`
        :'<p>素材本身、原始图片与历史训练记录不会被删除。</p>'}
      <div data-np-member-result role="status" aria-live="polite"></div>
      <div class="row end"><button type="button" class="btn" data-np-stop>关闭</button><button type="submit" class="btn primary">${adding?'确认转入':'确认移出'}</button></div>
    </form>`,true);
    const form=layer?.querySelector?.('#negativePoolMembers')||document.getElementById('negativePoolMembers');if(!form)return;
    const lease=window.ModalContentRuntime?.captureOwner?.();
    const control={cancelled:false},submit=form.querySelector('[type=submit]'),stop=form.querySelector('[data-np-stop]'),status=form.querySelector('[data-np-member-result]');
    memberRuns.add(control);
    let result=null,running=false,clearAllowed=needsConfirm;
    const alive=()=>form.isConnected&&!layer?.classList?.contains('hidden')&&String(pid())===projectId&&getState().page===originPage&&actionEpoch===originEpoch&&(!lease||lease.isCurrent());
    const current=()=>!control.cancelled&&alive();
    const draw=()=>{
      if(!form.isConnected)return;
      const batches=result?.batches||[],sum=fn=>batches.reduce((n,b)=>n+(fn(b)?b.ids.length:0),0);
      const processed=sum(b=>['succeeded','verified'].includes(b.status)),failed=sum(b=>b.status==='failed'),unknown=sum(b=>b.status==='unknown');
      const added=batches.reduce((n,b)=>n+(b.added||0),0),existing=batches.reduce((n,b)=>n+(b.existing||0),0);
      const uncounted=sum(b=>['succeeded','verified'].includes(b.status)&&b.added===null);
      const known=processed-uncounted,addedText=uncounted?(known?`已知${action==='remove'?'已移出':'新增'} ${added}`:`${action==='remove'?'已移出':'新增'} 未知`):`${action==='remove'?'已移出':'新增'} ${added}`;
      const existingText=uncounted?(known?`已知${action==='remove'?'原已不在池':'已存在'} ${existing}`:`${action==='remove'?'原已不在池':'已存在'} 未知`):`${action==='remove'?'原已不在池':'已存在'} ${existing}`;
      const annotationErrors=batches.some(b=>b.error&&/标注|annotat/i.test(b.error));
      const versionError=batches.some(b=>b.error&&/标注版本|annotation version|ANNOTATION_VERSION/i.test(b.error));
      status.innerHTML=`<p>本次选择 ${frozen.length} · 已处理 ${processed} · ${addedText} · ${existingText} · 失败 ${failed} · 待核验 ${unknown} · 未处理 ${frozen.length-processed-failed-unknown}</p>${uncounted?`<p>${uncounted} 张已核验处理，首次变更数量未提供或无法确认。</p>`:''}${control.cancelled?'<p>已停止后续批次，已提交的变更保留。</p>':''}${versionError?'<p>标注已在确认后更新。请关闭本窗口，重新执行转入并确认最新标注；系统没有清除任何未经确认的新标注。</p>':annotationErrors?'<p>服务端仍发现正式目标标注。请关闭本窗口后重新转入并确认最新标注。</p>':''}<ul>${batches.filter(b=>b.error).map(b=>`<li>${b.status==='unknown'?'待核验':'整批未更改'} ${b.ids.length} 张：${esc(b.error)}<details><summary>查看素材ID</summary>${esc(b.ids.join('、'))}</details></li>`).join('')}</ul>`;
      if(annotationErrors){submit.hidden=true;submit.style.display='none';submit.disabled=true}
    };
    stop.onclick=()=>{const alreadyStopped=control.cancelled;control.cancelled=true;if(result)result.cancelled=true;memberRuns.delete(control);if(running&&!alreadyStopped){stop.textContent='关闭';if(alive())draw();return}const refresh=alive();window.closeModalLayer424(layer);if(refresh)void window.renderDatasets424?.()};
    form.onsubmit=async event=>{
      event.preventDefault();if(running||!current())return;
      const data=new FormData(form);
      if(adding&&needsConfirm&&!data.get('annotation_confirmed')&&!clearAllowed)return;
      const categoryIds=adding?data.getAll('category_ids').map(String):[];
      running=true;submit.disabled=true;stop.textContent='停止后续批次';
      try{
        result=await runNegativePoolBatches({ids:frozen,result,request:async chunk=>{
          const body={image_ids:chunk,action,report_counts:true};
          if(adding){
            body.clear_annotations=Boolean(clearAllowed);body.category_ids=categoryIds;
            if(clearAllowed){const map={};for(const id of chunk){if(annotationVersions[id]!=null)map[id]=annotationVersions[id]}body.annotation_versions=map}
          }
          const response=await withRequestDeadline(signal=>api(`/api/v61/projects/${encodeURIComponent(projectId)}/negative-pool/members`,{method:'POST',signal,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}),{timeoutMs:30000,mutation:true,label:'负样本池操作'});
          invalidateCategories();return response;
        },isCurrent:current,onProgress:value=>{result=value;draw()}});
        if(alive())onComplete?.(result.batches.filter(b=>['succeeded','verified'].includes(b.status)).flatMap(b=>b.ids));
        if(current()){
          draw();const retry=result.batches.some(b=>['failed','unknown'].includes(b.status));
          const annotationFailure=result.batches.some(b=>b.error&&/标注|annotat/i.test(b.error));
          submit.hidden=annotationFailure||!retry;submit.style.display=(annotationFailure||!retry)?'none':'';
          submit.textContent=retry?'重试失败 / 核验待确认批次':'确认';
          await window.renderDatasets424?.();
        }
      }finally{running=false;if(!current())memberRuns.delete(control);if(alive()){submit.disabled=false;stop.textContent='关闭';if(control.cancelled){submit.hidden=true;submit.style.display='none';draw()}}}
    };
  }
  function browseMaterials(){
    const projectId=String(pid()),originPage=getState().page,originEpoch=actionEpoch;let pageNo=1,requestId=0;const chosen=new Set(),known=new Map();
    const layer=modal('从素材库加入负样本池',`<form id="negativePoolBrowse" class="negative-pool-dialog"><div class="row"><input class="input" name="query" placeholder="搜索文件名 / 素材 ID"><button type="button" class="btn" data-np-search>搜索</button></div><p class="negative-pool-hint">已有正式标注的素材也可以转入；确认后只会清理它们的当前标注，历史记录保留。</p><div data-np-browse-list role="status">正在读取素材…</div><div class="row between"><span data-np-browse-count>已选 0 张</span><div class="row"><button type="button" class="btn" data-np-prev>上一页</button><span data-np-page></span><button type="button" class="btn" data-np-next>下一页</button></div></div><div class="row end"><button type="button" class="btn" data-np-cancel>取消</button><button type="submit" class="btn primary">加入所选素材</button></div><div role="alert" data-np-error></div></form>`,true);
    const form=layer?.querySelector?.('#negativePoolBrowse')||document.getElementById('negativePoolBrowse');
    if(!form)return;
    const lease=window.ModalContentRuntime?.captureOwner?.();
    const list=form.querySelector('[data-np-browse-list]'),count=form.querySelector('[data-np-browse-count]');
    let pages=1;
    const conflictCount=()=>[...chosen].filter(id=>{const row=known.get(id);return row&&(row.annotation_state==='annotated'||(row.labels||[]).length>0)}).length;
    const sync=()=>{const n=conflictCount();count.textContent=`已选 ${chosen.size} 张（跨页保留）${n?` · 其中 ${n} 张已有正式标注`:''}`;list.querySelectorAll('[data-np-image]').forEach(box=>{box.checked=chosen.has(box.dataset.npImage)})};
    async function loadPage(){
      const own=++requestId,query=String(new FormData(form).get('query')||'').trim();
      list.textContent='正在读取素材…';
      try{
        const queryString=new URLSearchParams({page:String(pageNo),page_size:'24',query});
        const data=await api(`/api/v61/projects/${encodeURIComponent(projectId)}/materials?${queryString}`);
        if(own!==requestId||!form.isConnected||String(pid())!==projectId)return;
        pages=Math.max(1,Number(data.total_pages)||1);
        (data.items||[]).forEach(row=>known.set(String(row.id),row));
        list.innerHTML=`<div class="negative-pool-browse-grid">${(data.items||[]).map(row=>{const conflict=row.annotation_state==='annotated'||(row.labels||[]).length>0;return `<label class="negative-pool-browse-card${conflict?' is-conflict':''}"><input type="checkbox" data-np-image="${esc(row.id)}" ${chosen.has(String(row.id))?'checked':''}><img src="${esc(row.thumbnail_url||row.url||'')}" loading="lazy" alt=""><b title="${esc(row.filename||'')}">${esc(row.filename||row.id)}</b><small>${conflict?'含正式目标标注':'无正式目标标注'}</small></label>`}).join('')||'<p>没有符合条件的素材</p>'}</div>`;
        form.querySelector('[data-np-page]').textContent=`${pageNo} / ${pages}`;
        form.querySelector('[data-np-prev]').disabled=pageNo<=1;
        form.querySelector('[data-np-next]').disabled=pageNo>=pages;
        sync();
      }catch(error){if(own===requestId&&form.isConnected)list.textContent=error.message||String(error)}
    }
    form.querySelector('[data-np-cancel]').onclick=()=>window.closeModalLayer424(layer);
    form.querySelector('[data-np-search]').onclick=()=>{pageNo=1;void loadPage()};
    form.querySelector('[data-np-prev]').onclick=()=>{pageNo=Math.max(1,pageNo-1);void loadPage()};
    form.querySelector('[data-np-next]').onclick=()=>{pageNo=Math.min(pages,pageNo+1);void loadPage()};
    form.querySelector('[name="query"]').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();pageNo=1;void loadPage()}};
    form.addEventListener('change',e=>{if(e.target.matches?.('[data-np-image]')){e.target.checked?chosen.add(e.target.dataset.npImage):chosen.delete(e.target.dataset.npImage);sync()}});
    form.onsubmit=async e=>{e.preventDefault();const submit=form.querySelector('[type=submit]');submit.disabled=true;
      try{if(!chosen.size)throw Error('请先选择素材');if(String(pid())!==projectId)throw Error('项目已变化，请重新操作');
        if(!form.isConnected||layer?.classList?.contains('hidden')||String(pid())!==projectId||getState().page!==originPage||actionEpoch!==originEpoch||(lease&&!lease.isCurrent()))return;window.closeModalLayer424(layer);memberDialog([...chosen],{conflictCount:conflictCount()});
      }catch(error){if(form.isConnected)form.querySelector('[data-np-error]').textContent=error.message||String(error)}finally{if(form.isConnected)submit.disabled=false}};
    void loadPage();
  }
  function requireSelection(){if(!selected.size)throw Error('请先选择素材');return [...selected]}
  async function action(name,id){resetProject();
    if(['materials','pool'].includes(name)){active=name;return window.renderDatasets424()}
    if(['positive','categories'].includes(name)){labelTab=name;return window.renderLabelManagement414()}
    if(name==='retry')return load(getState().page==='标签管理'?'categories':'pool');
    if(name==='reset'){filters={};page=1;return load('pool')}
    if(name==='prev'||name==='next'){page+=name==='prev'?-1:1;return load('pool')}
    if(name==='preview')return window.previewData429(id,rows.find(x=>String(x.id)===id));
    if(name==='clear'){selected.clear();syncSelection();return}
    if(name==='page-select'){rows.forEach(x=>selected.add(String(x.id)));syncSelection();return}
    if(name==='all-select'){const token=epoch,projectId=String(pid()),result=await api(base()+'/ids?'+negativePoolQuery(filters));if(token!==epoch||String(pid())!==projectId||active!=='pool'||getState().page!=='数据集')return;selected=new Set((result.items||[]).map(String));syncSelection();return}
    if(name==='clear-categories'){filters.category_id=[];filters.uncategorized=false;page=1;return load('pool')}
    if(name==='clear-annotation'){
      const row=rows.find(x=>String(x.id)===id)||{};
      if(row.negative_pool?.requires_annotation_transfer===false)return toast('该素材当前没有正式目标标注');
      return dialog('清理当前标注',`<p>素材 ${esc(row.filename||id)} 仍保留正式目标标注。清理后它以“已确认空图”的当前状态继续作为背景素材；原标注版本保留在变更日志中，可追溯。</p><label><input type="checkbox" name="confirmed" required>我已了解并确认清理当前正式标注</label>`,async data=>{
        if(!data.get('confirmed'))throw Error('请确认后再清理');
        await write('/members',{image_ids:[String(id)],action:'add',clear_annotations:true,report_counts:true});
        toast('已清理当前标注');
      });
    }
    if(name==='draft'){const ids=requireSelection();if(!addToDraft)throw Error('请先打开原创建训练窗口建立训练草稿');await addToDraft(ids);toast(`已将 ${ids.length} 张素材加入训练草稿`);return}
    if(name==='join'){browseMaterials();return}
    if(name==='upload'){
      const uploadProject=String(pid());
      let stagedIds=[];
      dialog('上传负样本','<label>选择图片（支持批量）<input class="input" name="files" type="file" accept="image/*,.zip" multiple required></label><p>原图先进入统一素材库，再加入公共负样本池。新图片没有正式标注，无需选择目标标签或算法。</p><div data-np-upload-progress role="status"></div>',async (data,isCurrent,closeOwned)=>{
        if(!stagedIds.length){
          const files=data.getAll('files').filter(file=>file?.size>0);
          if(!files.length)throw Error('请先选择图片');
          const archives=files.filter(file=>/\.zip$/i.test(file.name));
          if(archives.length){
            if(archives.length!==files.length)throw Error('ZIP 与图片请分批上传');
            if(!window.ZipImportRuntime?.uploadBatch)throw Error('ZIP 导入尚未就绪，请稍后重试');
            closeModal?.();
            await window.ZipImportRuntime.uploadBatch({files:archives,value:'',externalView:true,sampleClassification:true});
            toast('ZIP 已交由原导入任务处理，请确认负样本分类后入池');return;
          }
          const body=new FormData();files.forEach(file=>body.append('files',file));body.append('dataset_id','default');
          const status=document.querySelector('#negativePoolDialog [data-np-upload-progress]');
          const upload=await api(`/api/projects/${encodeURIComponent(uploadProject)}/images`,{method:'POST',body,
            onUploadProgress:progress=>{if(status&&status.isConnected&&progress.total)status.textContent=`已上传 ${Math.round(progress.loaded/progress.total*100)}%`}});
          stagedIds=(upload.uploaded_image_ids||upload.uploaded||[]).map(item=>String(item?.id||item)).filter(Boolean);
          if(!stagedIds.length)throw Error('没有成功导入的新图片，请检查重复图片或上传失败记录');
          if(status?.isConnected)status.textContent=`已上传 ${stagedIds.length} 张，正在加入负样本池…`;
        }
        if(String(pid())!==uploadProject)throw Error('项目在上传期间已切换；图片已保存在原项目素材库，请返回原项目加入负样本池');
        if(!isCurrent())return;
        closeOwned();
        memberDialog(stagedIds,{conflictCount:0});
      });return;
    }
    if(name==='join-one')return window.NegativePoolRuntime.joinSelected([id]);
    if(name==='remove')return memberDialog(requireSelection(),{action:'remove',onComplete:ids=>ids.forEach(x=>selected.delete(x))});
    if(name==='assign'||name==='unassign'){const ids=requireSelection();dialog(name==='assign'?'设置分类':'移除分类',`<label>分类（多选）<select class="select" multiple name="category_ids" ${name==='unassign'?'required':''}>${options(categories.filter(c=>name==='unassign'||c.enabled))}</select></label><p>仅更新分类关联，不影响正式标注。${name==='assign'?'不选择分类即设为未分类。':''}</p>`,data=>write('/categories/assign',{image_ids:ids,category_ids:data.getAll('category_ids'),action:name==='assign'?'set':'remove'}));return}
    const category=categories.find(x=>String(x.id)===id);
    if(name==='create-category'||name==='edit-category'){dialog(name==='create-category'?'新建负样本分类':'编辑负样本分类',`<label>分类名称<input class="input" name="name" required maxlength="100" value="${esc(category?.name||'')}"></label>`,data=>write(category?'/categories/'+encodeURIComponent(id):'/categories',{name:String(data.get('name')).trim()},category?'PATCH':'POST'));return}
    if(name==='toggle-category'){await write('/categories/'+encodeURIComponent(id),{enabled:!category.enabled},'PATCH');return load('categories')}
    if(name==='delete-category'){dialog('删除分类',`<p>删除“${esc(category.name)}”及其分类关联，素材本身保留。</p>`,()=>write('/categories/'+encodeURIComponent(id),null,'DELETE'));return}
  }
  document.addEventListener('click',e=>{const target=e.target.closest?.('[data-np]');if(!target)return;e.preventDefault();e.stopPropagation();if(target.disabled)return;target.disabled=true;Promise.resolve(action(target.dataset.np,target.dataset.id)).catch(err).finally(()=>{if(target.isConnected)target.disabled=false})});
  document.addEventListener('change',e=>{
    if(e.target.matches?.('[data-np-select]')){const id=e.target.dataset.npSelect;e.target.checked?selected.add(id):selected.delete(id);selectionText();return}
    if(e.target.matches?.('[data-np-cat]')){
      const id=String(e.target.dataset.npCat),chosen=new Set((filters.category_id||[]).map(String));
      e.target.checked?chosen.add(id):chosen.delete(id);
      filters.category_id=[...chosen];filters.uncategorized=false;page=1;void load('pool');return;
    }
    if(e.target.matches?.('[data-np-uncategorized]')){
      filters.uncategorized=Boolean(e.target.checked);
      if(filters.uncategorized)filters.category_id=[];
      page=1;void load('pool');
    }
  });
  document.addEventListener('input',e=>{
    if(!e.target.matches?.('[data-np-cat-search]'))return;
    const query=String(e.target.value||'').trim().toLowerCase();
    const menu=e.target.closest?.('.negative-pool-catmenu');if(!menu)return;
    menu.querySelectorAll?.('[data-cat-name]').forEach(option=>{
      option.hidden=Boolean(query)&&!String(option.dataset.catName||'').includes(query);
    });
  });
  document.addEventListener('submit',e=>{const kind=e.target.dataset?.npForm;if(!kind)return;e.preventDefault();const data=new FormData(e.target);
    if(kind==='category-search'){filters.categoryQuery=String(data.get('query')||'');void load('categories');return}
    // Category state is owned by the checkbox handlers; the form only owns text/date/status.
    filters={...filters,...Object.fromEntries(['query','joined_days','joined_from','joined_to','review_status'].map(key=>[key,String(data.get(key)||'')]))};
    selected.clear();page=1;void load('pool');
  });
  // Card owners can replace .data426-actions after async annotation refresh.
  // Keep one observer on the current view, rather than competing HTML owners.
  function repairMaterialActions(host){
    if(!host||host!==view()||getState().page!=='数据集'||active!=='materials')return;
    host.querySelectorAll?.('[data-material-id]').forEach(card=>{
      const actions=card.querySelector('.data426-actions');
      if(actions&&!actions.querySelector('[data-np="join-one"]'))
        actions.insertAdjacentHTML('beforeend',button('join-one','加入负样本池',`data-id="${esc(card.dataset.materialId)}"`));
    });
  }
  function disconnectMaterialActions(){
    materialActionsObserver?.disconnect();materialActionsObserver=null;materialActionsHost=null;materialActionsQueued=false;
  }
  function watchMaterialActions(host){
    if(typeof MutationObserver!=='function'||!host?.isConnected)return;
    if(materialActionsHost===host)return;
    disconnectMaterialActions();
    materialActionsHost=host;
    materialActionsObserver=new MutationObserver(()=>{
      if(materialActionsQueued)return;
      materialActionsQueued=true;
      queueMicrotask(()=>{
        materialActionsQueued=false;
        if(host!==view()||getState().page!=='数据集'||active!=='materials'){
          disconnectMaterialActions();return;
        }
        repairMaterialActions(host);
      });
    });
    materialActionsObserver.observe(host,{subtree:true,childList:true});
  }
  function decorateOriginal(kind){
    resetProject();
    if((kind==='materials'&&active==='pool')||(kind==='labels'&&labelTab==='categories'))return;
    epoch++;
    const host=view();if(!host)return;
    if(!host.querySelector('.negative-pool-tabs'))host.insertAdjacentHTML('afterbegin',tabs(kind));
    if(kind==='materials'){
      repairMaterialActions(host);
      watchMaterialActions(host);
    }else disconnectMaterialActions();
  }
  window.NegativePoolRuntime={
    renderTabs:tabs,
    active(kind){resetProject();return kind==='materials'?active==='pool':labelTab==='categories'},
    renderPool:kind=>load(kind==='materials'?'pool':'categories'),
    decorateOriginal,
    refresh:()=>load(getState().page==='标签管理'?'categories':'pool'),
    beforeNavigate(nextPage){
      if(nextPage!==getState().page){actionEpoch++;memberRuns.forEach(run=>run.cancelled=true);memberRuns.clear()}
      if(nextPage!=='数据集')disconnectMaterialActions();
      const owner=active==='pool'?'数据集':labelTab==='categories'?'标签管理':null;
      if(owner&&nextPage!==owner){
        activeRead?.controller.abort();activeRead=null;epoch++;
      }
    },
    joinSelected(ids){
      memberDialog(ids,{conflictCount:null});
    },
    open:()=>action('pool'),getSelected:()=>[...selected]
  };
  return window.NegativePoolRuntime;
}
