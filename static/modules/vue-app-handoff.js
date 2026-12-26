// Consumed only by the complete legacy page after its canonical project loads.
// The independent Vue app performs a full navigation; it never calls these owners.
const pages=new Set(['总览','质量中心','算法列表','训练任务','数据集','视频切帧','自动标注及清洗','标签管理','服务节点','部署资源','模型配置','存储配置','平台对接','畅联云数据','AI算法底座']);
const materialPages={
 'material-manage':'数据集','material-manual':'数据集','material-upload':'数据集',
 'material-zip':'数据集','material-annotate':'数据集','material-negative':'数据集',
 'material-integrity':'数据集','material-ai':'自动标注及清洗','material-clean':'自动标注及清洗',
 'material-clean-task':'自动标注及清洗','material-smart-audit':'数据集',
 'material-labels':'标签管理',
};
function mountBusinessReturn(documentRoot,link){
 link.className='btn ghost small handoff-business-return';
 const header=documentRoot.querySelector?.('.top .top-right');
 if(header?.prepend)header.prepend(link);
 else documentRoot.body.append(link);
}
async function resumeMaterials({project,action,query,state,navigate,request,windowRoot,documentRoot}){
 const page=materialPages[action];
 if(query.get('page')!==page)throw new Error('素材工作台入口不匹配');
 await navigate(page);
 const active=()=>state.project?.id===project&&state.page===page;
 if(!active())throw new Error('原素材工作台未就绪');
 const id=query.get('material_id')||'';
 const taskId=query.get('task_id')||'';
 if(action==='material-clean-task'){
  if(!taskId||/[\\/]/.test(taskId)||taskId==='.'||taskId==='..')throw new Error('清洗任务身份无效');
  const owner=windowRoot.showCleanTaskProgress429;
  if(typeof owner!=='function')throw new Error('原清洗任务进度入口未就绪');
  return owner.call(windowRoot,taskId);
 }
 if(action==='material-smart-audit'){
  const ids=[...new Set(String(query.get('image_ids')||'').split(',').map(value=>value.trim()).filter(Boolean))];
  if(!ids.length||ids.length>500||ids.some(value=>/[\\/]/.test(value)||value==='.'||value==='..'))
   throw new Error('智能质检素材范围无效');
  const owner=windowRoot.openSmartMaterialAudit;
  if(typeof owner!=='function')throw new Error('原智能质检入口未就绪');
  return owner.call(windowRoot,{imageIds:ids,projectId:project,source:String(query.get('source')||'upload')});
 }
 if(action==='material-annotate'){
  if(!id||/[\\/]/.test(id)||id==='.'||id==='..')throw new Error('素材身份无效');
  const result=await request(`/api/projects/${encodeURIComponent(project)}/annotations/${encodeURIComponent(id)}?reader_view=true`);
  if(result?.ok!==true||result.project_id!==project||result.image?.id!==id||!active())
   throw new Error('素材身份不一致，未打开标注');
 }
 const incoming=new URLSearchParams(query.get('return_query')||'');
 const back=new URLSearchParams();
 for(const key of ['query','label','annotation_state','quality_status','storage_source_id','source_batch_id',
  'created_from','created_to','page','layout','detail']){
  const value=incoming.get(key);
  if(value)back.set(key,value);
 }
 if(action==='material-annotate')back.set('detail',id);
 const link=documentRoot.createElement('a');
 link.textContent='返回素材库';
 link.href=`/app/#/projects/${encodeURIComponent(project)}/materials${back.size?'?'+back:''}`;
 mountBusinessReturn(documentRoot,link);
 windowRoot.history.replaceState(null,'',windowRoot.location.pathname);
 const aiArgs=query.get('source_batch_id')?[{source_batch_id:String(query.get('source_batch_id'))}]:[];
 const actions={
  'material-annotate':[windowRoot,'openAnnotation','人工标注',id],
  'material-manual':[windowRoot,'setData412Tab','人工标注','unannotated'],
  'material-upload':typeof windowRoot.ImageUppyView?.open==='function'
   ?[windowRoot.ImageUppyView,'open','图片上传',{projectId:project}]
   :[windowRoot,'openDataUpload426','图片上传'],
  'material-zip':[windowRoot,'openUppyZipUpload','ZIP 导入'],
  'material-negative':[windowRoot.NegativePoolRuntime,'open','负样本池'],
  'material-ai':[windowRoot,'createAiLabel429','AI 预标注',...aiArgs],
  'material-clean':[windowRoot,'createClean427','素材清洗'],
  'material-integrity':[windowRoot,'openMaterialIntegrityAudit47','删除与安全审核'],
 };
 const entry=actions[action];
 if(!entry)return; // These entries only navigate to the existing page.
 const [owner,method,label,...args]=entry;
 const open=owner?.[method];
 if(typeof open!=='function')throw new Error(`原工作台的${label}入口未就绪，请返回素材库后重试`);
 return open.apply(owner,args);
}
async function resumeTrainingTask({project, action, query, state, navigate, request, windowRoot, documentRoot}) {
 const taskId = query.get('task_id') || '';
 if (!taskId || query.get('page') !== '训练任务') throw new Error('训练任务身份不完整');
 const readUrl = `/api/v62/projects/${encodeURIComponent(project)}/tasks/${encodeURIComponent(taskId)}?reader_view=true`;
 await navigate('训练任务');
 if (state.project?.id !== project || state.page !== '训练任务') throw new Error('原训练任务页未就绪');
 const result = await request(readUrl);
 const task = result?.task;
 if (result?.ok !== true || result.project_id !== project || task?.project_id !== project ||
     task.task_id !== taskId || task.kind !== 'TRAINING' || state.project?.id !== project || state.page !== '训练任务') {
  throw new Error('训练任务身份不一致，未执行操作');
 }
 if (action === 'task-stop' && (!['QUEUED','WAITING_RESOURCE','RUNNING','PAUSED'].includes(task.status) ||
     ['cancelling','stopping','starting','pausing','resuming','cleaning_training_process','process_cleanup_blocked'].includes(task.phase))) {
  throw new Error('任务当前状态不允许再次停止，请刷新核对');
 }
 const owner = action === 'task-stop' ? windowRoot.stopTrain428 : action === 'task-report' ? windowRoot.openJobReport429 : windowRoot.openTrainingRecoveryDetail;
 if (typeof owner !== 'function') throw new Error('原训练任务操作入口未就绪');
 const back = new URLSearchParams({task:taskId});
 for (const key of ['query','kind','status','cursor','previous']) {
  for (const value of query.getAll(key)) back.append(key,value);
 }
 const link = documentRoot.createElement('a');
 link.textContent = '返回训练任务';
 link.href = `/app/#/projects/${encodeURIComponent(project)}/training/tasks?${back}`;
 mountBusinessReturn(documentRoot,link);
 windowRoot.history.replaceState(null,'',windowRoot.location.pathname);
 return owner.call(windowRoot,taskId);
}
export async function resumeVueHandoff({state,navigate,request,windowRoot=window,documentRoot=document}){
 const query=new URLSearchParams(windowRoot.location.search);
 if(query.get('spa_handoff')!=='1')return;
 const versionActions=new Set(['conversion','delivery','report','lineage','evaluation','delete-version','rollback','download']);
 const actions=new Set(['','train','algorithm-report','delete-algorithm',...versionActions]);
 let algorithm;
 const project=query.get('project_id'),page=query.get('page'),algorithmId=query.get('algorithm_id')||'',versionId=query.get('version_id')||'',action=query.get('action')||'';
 const expectedEvaluation=action==='evaluation' ? query.get('expected_evaluation_id') : '';
 if(Object.hasOwn(materialPages,action)){
  if(!project||state.project?.id!==project)throw new Error('原素材工作台的当前项目与请求项目不一致，未打开操作');
  return resumeMaterials({project,action,query,state,navigate,request,windowRoot,documentRoot});
 }
 if(project&&state.project?.id===project&&['task-stop','task-detail','task-report'].includes(action))return resumeTrainingTask({project,action,query,state,navigate,request,windowRoot,documentRoot});
 if(!project||state.project?.id!==project||!pages.has(page)||!actions.has(action))throw new Error('新版入口的项目或页面身份不匹配，未执行操作');
 if(action&&(!algorithmId||page!=='算法列表'||(versionActions.has(action)&&!versionId)))throw new Error('版本操作身份不完整');
 async function readAlgorithm(){
  const result=await request(`/api/v12/projects/${encodeURIComponent(project)}/algorithms/${encodeURIComponent(algorithmId)}`);
  if(result.algorithm?.id!==algorithmId||(versionId&&!result.algorithm.versions?.some(row=>row.id===versionId)))throw new Error('原算法或版本已不存在');
  if(state.project?.id!==project)throw new Error('项目已切换，未执行操作');
  if(expectedEvaluation&&result.algorithm.versions.find(row=>row.id===versionId)?.evaluation?.evaluation_id!==expectedEvaluation)throw new Error('冻结评测已变化，请返回重新读取报告');
  algorithm=result.algorithm;
  state.algorithms=(state.algorithms||[]).filter(row=>row.id!==algorithmId).concat([result.algorithm]);
 }
 if(algorithmId&&!expectedEvaluation)await readAlgorithm();
 const external=String(algorithm?.source_type||'').toUpperCase()==='EXTERNAL';
 const changLian=external&&String(algorithm?.provider_type||'').toUpperCase()==='CHANG_LIAN';
 const version=algorithm?.versions?.find(row=>row.id===versionId);
 if((action==='delete-algorithm'&&external)||(['delete-version','rollback'].includes(action)&&changLian))throw new Error('外部算法禁止此删除或回退入口');
 if(action==='rollback'&&(!algorithm?.current_version_id||!algorithm.versions?.some(row=>row.id===algorithm.current_version_id)||algorithm.current_version_id===versionId))throw new Error('当前版本或回退目标无效');
 if(action==='delivery'&&algorithm?.external_deletion_status&&algorithm.external_deletion_status!=='NORMAL')throw new Error('外部算法状态待核实或正在清理，新发布暂缓');
 if(action==='download'&&!String(version?.stored_path||'').trim())throw new Error('该版本没有可下载模型');
 if(state.project?.id!==project)throw new Error('项目已切换，未执行操作');
 await navigate(page);
 if(expectedEvaluation)await readAlgorithm();
 if(state.project?.id!==project||state.page!==page)throw new Error('原业务页未就绪，未执行操作');
 if(page==='质量中心'&&query.get('quality_tab')==='advanced'){
  if(typeof windowRoot.setQualityCenterTab411!=='function')throw new Error('高级评测原入口未就绪');
  await windowRoot.setQualityCenterTab411('advanced');
 }
 const link=documentRoot.createElement('a');
 link.textContent='返回算法库';
 const path=`/projects/${encodeURIComponent(project)}/algorithms`;
 const back=new URLSearchParams();
 const [returnPath,returnQuery]=(query.get('return_to')||'').split('?',2);
 if(algorithmId)back.set('algorithm',algorithmId);
 if(action==='report'||action==='evaluation')back.set('version',versionId);
 if(returnPath===path){
  const original=new URLSearchParams(returnQuery);
  if(!algorithmId&&original.get('algorithm'))back.set('algorithm',original.get('algorithm'));
  for(const key of ['query','algorithm_type','industry','source_type','training_state','category_ids','sort','page','version_page']){
   const value=original.get(key);
   if(value)back.set(key,value);
  }
 }
 const menuReturns={
  '总览':['总览','overview'],'质量中心':['质量中心','quality'],'训练任务':['训练任务','training/tasks'],
  '数据集':['素材库','materials'],'视频切帧':['视频切帧','video-tasks'],'自动标注及清洗':['AI 标注任务','ai/tasks'],
  '标签管理':['标签管理','labels'],'服务节点':['算力与节点','nodes'],'部署资源':['模型转换环境','conversion-environment'],
  '模型配置':['AI 辅助配置','ai-configuration'],'存储配置':['存储管理','storage'],'畅联云数据':['畅联云数据','changlian-data'],
  '平台对接':['平台对接','platform-integration'],'AI算法底座':['算法训练工作台','algorithms'],
 };
 const menuReturn=!action&&returnPath!==path?menuReturns[page]:null;
 if(menuReturn){
  link.textContent='返回'+menuReturn[0];
  link.href=`/app/#/projects/${encodeURIComponent(project)}/${menuReturn[1]}`;
 } else link.href=`/app/#${path}${back.size?'?'+back:''}`;
 mountBusinessReturn(documentRoot,link);
 // Refreshing the old page must not replay an action or reopen a form.
 windowRoot.history.replaceState(null,'',windowRoot.location.pathname);
 const owners={'report':'openVersionReport429','lineage':'openVersionLineage429','evaluation':'openVersionEvaluation429','algorithm-report':'algorithmReport429','delete-algorithm':'delAlgorithm','delete-version':'delVersion','rollback':'openVersionRollback'};
 if(action==='download')return windowRoot.location.assign(`/api/v12/projects/${encodeURIComponent(project)}/algorithms/${encodeURIComponent(algorithmId)}/versions/${encodeURIComponent(versionId)}/download`);
 if(owners[action]){
  if(typeof windowRoot[owners[action]]!=='function')throw new Error('原业务操作入口未就绪');
  return windowRoot[owners[action]](algorithmId,...(versionActions.has(action)?[versionId]:[]));
 }
 if(action==='train')return windowRoot.startAlgorithmTraining429?.(algorithmId);
 if(action==='conversion')return windowRoot.openVersionConvert428?.(algorithmId,versionId);
 if(action==='delivery')return windowRoot.ExternalAlgorithmPublishRuntime?.publishVersion?.(algorithmId,versionId);
}
