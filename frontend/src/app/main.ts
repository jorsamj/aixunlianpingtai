import {createApp,ref,h} from 'vue';
import {createPinia,defineStore} from 'pinia';
import {createRouter,createWebHashHistory,type LocationQueryRaw} from 'vue-router';
import ElementPlus from 'element-plus';
import zhCn from 'element-plus/es/locale/lang/zh-cn';
import 'element-plus/dist/index.css';
import {request,login} from './http';
import {activateReadSnapshotScope} from './workspace-read-cache';
import {installAsyncLoadGuards,isAsyncModuleError,reportGlobalAsyncFailure} from './async-load';
import {asyncRoute} from './async-view';
import App from './App.vue';
import '../styles/workspace-tokens.css';
import '../styles/workspace-controls.css';
import './style.css';
interface Project {id:string;name:string}
interface WorkspaceSession {authenticated:boolean;provider?:string;user?:{username:string}}
export function readWorkspaceSession(signal?:AbortSignal){
  return request<WorkspaceSession>('/api/auth/session',{signal,cache:'no-store'});
}
export function workspaceActorKey(session:WorkspaceSession){
  return session.authenticated&&session.user?.username
    ? JSON.stringify([session.provider||'',session.user.username]) : '';
}
export const workspaceSessionNotice='changlian-session-changed';
const savedBrowseView=new Map<string,{query:LocationQueryRaw;top:number}>();
const browseQueryKeys:Record<string,string[]>={
  'training-tasks':['query','status','kind','group','algorithm','priority','cursor','previous'],
  materials:['query','label','annotation_state','sample_kind','processing_status','quality_status',
    'storage_source_id','source_batch_id','created_from','created_to','dataset_id','page','layout','density'],
  algorithms:['query','algorithm_type','industry','source_type','training_state','category_ids','sort','page'],
};
export function notifyWorkspaceSessionChange(){
  try{
    const channel=new BroadcastChannel(workspaceSessionNotice);
    channel.postMessage(null);
    channel.close();
  }catch{/* Focus also rechecks the session. */}
}
function mergeCompatibleReportBack(query:Record<string,string|string[]|undefined>,projectId:string,backgroundPath:string){
  const back=query.back;
  if(typeof back!=='string')return;
  try{
    const url=new URL(back,window.location.origin);
    const prefix=`/projects/${projectId}/`;
    if(url.origin!==window.location.origin||!url.pathname.startsWith(prefix))return;
    query.report_legacy_back='1';
    if(url.pathname===prefix+backgroundPath)for(const [key,value] of url.searchParams)query[key]=value;
  }catch{/* A non-path return context stays a no-op; report close falls back safely. */}
}
export const useWorkspace=defineStore('workspace',()=>{
  const projects=ref<Project[]>([]),username=ref(''),actorKey=ref('');
  const checking=ref(false),invalidated=ref(false);
  let ready:Promise<void>|undefined;
  let accessCheck:Promise<void>|undefined;
  let accessController:AbortController|undefined;
  function load(){return ready??=(async()=>{
    const session=await readWorkspaceSession();
    if(!session.authenticated){login();throw new Error('请先登录')}
    // Reuse the existing session renewal owner instead of adding another timer.
    void import('../../../static/auth-session.js');
    username.value=session.user?.username||'';
    actorKey.value=workspaceActorKey(session);
    projects.value=await request<Project[]>('/api/projects');
  })().catch(error=>{ready=undefined;throw error})}
  function invalidate(){
    activateReadSnapshotScope('','');
    savedBrowseView.clear();
    invalidated.value=true;
    projects.value=[];
    username.value='';
    actorKey.value='';
  }
  function refreshAccess(replacePending=false){
    if(invalidated.value||!ready||!actorKey.value)return Promise.resolve();
    if(accessCheck&&!replacePending)return accessCheck;
    accessController?.abort();
    const controller=new AbortController();
    accessController=controller;
    checking.value=true;
    const currentActor=actorKey.value;
    const check=(async()=>{
      try{
        const session=await readWorkspaceSession(controller.signal);
        controller.signal.throwIfAborted();
        if(!session.authenticated){invalidate();login();return}
        if(workspaceActorKey(session)!==currentActor){invalidate();location.reload();return}
        const allowed=await request<Project[]>('/api/projects',{signal:controller.signal,cache:'no-store'});
        controller.signal.throwIfAborted();
        projects.value=allowed;
      }catch(error){
        if(controller.signal.aborted)return;
        if((error as {httpStatus?:number}).httpStatus===401)invalidate();
        else throw error;
      }finally{
        if(accessController===controller){accessCheck=undefined;checking.value=false}
      }
    })();
    accessCheck=check;
    return check;
  }
  async function waitForAccess(){
    await load();
    while(accessCheck)await accessCheck;
  }
  return {projects,username,actorKey,checking,invalidated,load,refreshAccess,waitForAccess};
});
export const router=createRouter({history:createWebHashHistory('/app/'),
  scrollBehavior(to,from,saved){
    if(to.path===from.path||to.query.return_scroll)return false;
    return saved||{top:savedBrowseView.get(to.path)?.top||0};
  },
  routes:[
  {path:'/',component:{render:()=>h('p','当前账号没有可用项目。')}},
  {path:'/projects/:projectId/algorithms',name:'algorithms',component:asyncRoute(()=>import('./Algorithms.vue'),'算法库')},
  {path:'/projects/:projectId/materials/negative-pool',name:'public-negative-pool',props:true,component:asyncRoute(()=>import('./PublicNegativePool.vue'),'项目公共负样本池')},
  {path:'/projects/:projectId/materials/algorithm-negative-pool',name:'algorithm-negative-pool',props:true,component:asyncRoute(()=>import('./AlgorithmNegativePool.vue'),'算法负样本池')},
  {path:'/projects/:projectId/materials',name:'materials',component:asyncRoute(()=>import('./Materials.vue'),'素材库')},
  {path:'/projects/:projectId/video-tasks',name:'video-tasks',props:true,component:asyncRoute(()=>import('./VideoTasks.vue'),'视频切帧')},
  {path:'/projects/:projectId/overview',name:'overview',props:true,component:asyncRoute(()=>import('./Overview.vue'),'总览')},
  {path:'/projects/:projectId/quality',name:'quality-centre',props:true,component:asyncRoute(()=>import('./QualityCentre.vue'),'质量中心')},
  {path:'/projects/:projectId/quality/mother-model-evaluations',name:'mother-model-evaluation',props:true,component:asyncRoute(()=>import('./MotherModelEvaluation.vue'),'母模型评测')},
  {path:'/projects/:projectId/scenario-validation',name:'scenario-validation',props:true,component:asyncRoute(()=>import('./ScenarioValidation.vue'),'场景实测')},
  {path:'/projects/:projectId/conversion-environment',name:'conversion-environment',props:true,component:asyncRoute(()=>import('./ConversionEnvironment.vue'),'模型转换环境')},
  {path:'/projects/:projectId/ai-configuration',name:'ai-configuration',component:asyncRoute(()=>import('./AiConfiguration.vue'),'模型配置')},
  {path:'/projects/:projectId/storage',name:'storage-management',props:true,component:asyncRoute(()=>import('./StorageManagement.vue'),'存储管理')},
  {path:'/projects/:projectId/changlian-data',name:'changlian-data',props:true,component:asyncRoute(()=>import('./ChangLianData.vue'),'畅联云数据')},
  {path:'/projects/:projectId/materials/annotate',name:'formal-annotation',meta:{immersive:true},component:asyncRoute(()=>import('./FormalAnnotations.vue'),'人工标注')},
  {path:'/projects/:projectId/labels',name:'labels',component:asyncRoute(()=>import('./Labels.vue'),'标签管理')},
  // Historic upload deep links keep their address contract but restore the
  // material library behind the unified upload dialog instead of a full page.
  {path:'/projects/:projectId/materials/upload',name:'material-upload',redirect:to=>({name:'materials',params:{projectId:to.params.projectId},query:{...to.query,upload:'1'}})},
  {path:'/projects/:projectId/materials/zip',name:'material-zip-import',redirect:to=>({name:'materials',params:{projectId:to.params.projectId},query:{...to.query,upload:'zip'}})},
  {path:'/projects/:projectId/materials/tasks',name:'upload-tasks',component:asyncRoute(()=>import('./UploadTasks.vue'),'上传任务')},
  {path:'/projects/:projectId/training/tasks',name:'training-tasks',component:asyncRoute(()=>import('./TrainingTasks.vue'),'训练任务')},
  // Old report/deep-link URLs are compatibility entries: they restore the
  // owning list workspace and open the same business report dialog in place.
  {path:'/projects/:projectId/training/reports/:jobId',name:'training-report',redirect:to=>{
    const query:Record<string,string|string[]|undefined>={...to.query,report:to.params.jobId};
    if(typeof query.tab==='string'){query.report_tab=query.tab;delete query.tab}
    mergeCompatibleReportBack(query,String(to.params.projectId),'training/tasks');
    return {name:'training-tasks',params:{projectId:to.params.projectId},query,state:to.state};
  }},
  {path:'/projects/:projectId/algorithms/:algorithmId/versions/:versionId/report',name:'version-report',redirect:to=>{
    const query:Record<string,string|string[]|undefined>={...to.query,algorithm:to.params.algorithmId,version:to.params.versionId,report_version:to.params.versionId};
    if(typeof query.tab==='string'){query.report_tab=query.tab;delete query.tab}
    mergeCompatibleReportBack(query,String(to.params.projectId),'algorithms');
    return {name:'algorithms',params:{projectId:to.params.projectId},query,state:to.state};
  }},
  {path:'/projects/:projectId/training/create',name:'training-create',component:asyncRoute(()=>import('./TrainingCreateEntry.vue'),'创建训练任务')},
  {path:'/projects/:projectId/ai/tasks',name:'ai-tasks',component:asyncRoute(()=>import('./AiTasks.vue'),'AI 标注任务')},
  {path:'/projects/:projectId/ai/create',name:'ai-create',redirect:to=>({name:'ai-tasks',params:{projectId:to.params.projectId},query:{...to.query,create:'1'},state:to.state})},
  {path:'/projects/:projectId/ai/cleaning',name:'native-cleaning',component:asyncRoute(()=>import('./NativeCleaning.vue'),'自动清洗')},
  {path:'/projects/:projectId/ai/tasks/:taskId/review',name:'ai-review-native',props:true,meta:{immersive:true},component:asyncRoute(()=>import('./AiReview.vue'),'AI 候选审核')},
  {path:'/projects/:projectId/algorithms/:algorithmId/versions/:versionId/conversions',name:'version-conversions',props:true,component:asyncRoute(()=>import('./ConversionHistory.vue'),'转换记录')},
  {path:'/projects/:projectId/algorithms/:algorithmId/versions/:versionId/delivery',name:'version-delivery-native',props:true,component:asyncRoute(()=>import('./ModelDeliveryNative.vue'),'模型交付')},
  {path:'/projects/:projectId/conversions/new',name:'conversion-create-native',props:true,component:asyncRoute(()=>import('./ConversionCreate.vue'),'新建转换')},
  {path:'/projects/:projectId/conversions/:jobId',name:'conversion-detail-native',props:true,component:asyncRoute(()=>import('./ConversionDetail.vue'),'转换详情')},
  {path:'/projects/:projectId/nodes',name:'service-nodes-native',props:true,component:asyncRoute(()=>import('./ServiceNodes.vue'),'服务节点')},
 {path:'/projects/:projectId/nodes/environments',name:'training-environments-native',props:true,component:asyncRoute(()=>import('./TrainingEnvironments.vue'),'训练环境与母模型')},
 {path:'/projects/:projectId/training-presets',name:'training-presets',props:true,component:asyncRoute(()=>import('./TrainingPresets.vue'),'训练策略')},
  {path:'/projects/:projectId/external-publish',name:'external-publish-native',props:true,component:asyncRoute(()=>import('./ExternalPublish.vue'),'外部发布')},
  {path:'/projects/:projectId/platform-integration',name:'platform-integration',props:true,component:asyncRoute(()=>import('./PlatformIntegration.vue'),'平台对接')},
  {path:'/projects/:projectId/platform-integration/migration',name:'external-migration',props:true,component:asyncRoute(()=>import('./ExternalMigration.vue'),'新畅联迁移')},
  {path:'/projects/:projectId/migration-center',name:'migration-center',props:true,component:asyncRoute(()=>import('./MigrationCenter.vue'),'历史数据迁移中心')},
  {path:'/projects/:projectId/legacy/:page',name:'legacy',component:{render:()=>null}},
  {path:'/:pathMatch(.*)*',name:'not-found',component:{render:()=>h('p','页面不存在，请从侧栏选择业务入口。')}},
]});
// Root layout is outside RouterView; each project/route gets a fresh page scope.
router.beforeEach(async (to,from)=>{
  const store=useWorkspace();
  try{await store.waitForAccess()}catch{return false}
  if(store.invalidated)return false;
  if(to.path==='/')return store.projects.length?{name:'algorithms',params:{projectId:store.projects[0].id}}:true;
  if(to.params.projectId&&!store.projects.some(project=>project.id===to.params.projectId))return {name:'not-found',params:{pathMatch:['unknown-project']}};
  if(to.params.projectId!==from.params.projectId){
    savedBrowseView.clear();
    return;
  }
  if(to.path===from.path)return;
  const keys=browseQueryKeys[String(from.name)];
  if(keys){
    const query=Object.fromEntries(keys.filter(key=>from.query[key]!==undefined).map(key=>[key,from.query[key]]));
    savedBrowseView.set(from.path,{query,top:Math.max(0,window.scrollY)});
  }
  const previous=savedBrowseView.get(to.path);
  if(previous&&Object.keys(previous.query).length&&!Object.keys(to.query).length)
    return {path:to.path,query:previous.query};
});
router.afterEach((to,_from,failure)=>{
  if(!failure)activateReadSnapshotScope(useWorkspace().actorKey,String(to.params.projectId||''));
});
const routeLoadLabels:Record<string,string>={algorithms:'算法库','public-negative-pool':'项目公共负样本池','algorithm-negative-pool':'算法负样本池',materials:'素材库',overview:'总览',quality:'质量中心','mother-model-evaluation':'母模型评测','scenario-validation':'场景实测','conversion-environment':'模型转换环境','ai-configuration':'模型配置','storage-management':'存储管理','changlian-data':'畅联云数据','formal-annotation':'人工标注',labels:'标签管理','upload-tasks':'上传任务','training-tasks':'训练任务','training-create':'创建训练任务','ai-tasks':'AI 标注任务','native-cleaning':'自动清洗','ai-review-native':'AI 候选审核','version-conversions':'转换记录','version-delivery-native':'模型交付','conversion-create-native':'新建转换','conversion-detail-native':'转换详情','service-nodes-native':'服务节点','training-environments-native':'训练环境与母模型','training-presets':'训练策略','external-publish-native':'外部发布','platform-integration':'平台对接','external-migration':'新畅联迁移','migration-center':'历史数据迁移中心'};
installAsyncLoadGuards();
router.onError((error,to)=>{
  if(isAsyncModuleError(error)){void reportGlobalAsyncFailure(error,routeLoadLabels[String(to?.name||'')]||'页面');return;}
  console.error(error);
});
const app=createApp(App);
app.config.errorHandler=(error)=>{
  if(isAsyncModuleError(error)){void reportGlobalAsyncFailure(error,'页面组件');return;}
  console.error(error);
};
app.use(createPinia()).use(router).use(ElementPlus,{locale:zhCn}).mount('#app');
