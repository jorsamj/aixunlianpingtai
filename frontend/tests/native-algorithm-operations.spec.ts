import {test,expect,type Locator,type Page} from '@playwright/test';
import {resolve} from 'node:path';

async function expectHistoryReady(history:Locator){
  await expect(history.locator('.el-loading-mask')).toHaveCount(0);
  await expect(history.locator('.el-dialog__headerbtn')).toBeVisible();
}

async function assets(page:Page){
  await page.route('**/app/**',route=>{
    const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
    return route.fulfill({path:resolve('../static/vue-app',name),
      contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
  });
}

const algorithm={id:'a',name:'隔离算法 A',algorithm_type:'yolo_ultralytics',source_type:'local',trainable:true,
  industry:'工业',remark:'版本弹窗焦点与布局回归',version_count:2,current_version_id:'v2',
  current_version:{id:'v2',version_name:'当前版本 V2'},latest_created_version:{id:'v3',version_name:'最新创建 V3'},
  map50_percent:82.4,successful_training_count:6,editable:true,updated_at:'2026-12-28T03:30:00Z'};
const versions=[
  {id:'v2',algorithm_id:'a',version_name:'当前版本 V2',training_status:'SUCCEEDED',framework:'ultralytics',has_model:true},
  {id:'v1',algorithm_id:'a',version_name:'历史版本 V1',training_status:'SUCCEEDED',framework:'ultralytics',has_model:true},
];

async function mockApi(page:Page, options:{historyStatus?:number; items?:unknown[]}={}){
  await assets(page);
  await page.route('**/api/**',route=>{
    const request=route.request();
    const url=new URL(request.url()),path=url.pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'验收用户'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
    if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.615'}});
    if(path==='/api/v12/projects/p/algorithms')return route.fulfill({json:{ok:true,project_id:'p',items:[algorithm],total:1,page:1,page_size:10,filter_options:{}}});
    if(path==='/api/v12/projects/p/algorithms/a')return route.fulfill({json:{ok:true,project_id:'p',algorithm,items:versions,
      total:versions.length,page:1,page_size:20,latest_created_version:{id:'v3',version_name:'最新创建 V3'},versions_deferred:false}});
    if(path==='/api/v12/projects/p/algorithms/a/version-operations'){
      expect(request.method()).toBe('GET');
      if(options.historyStatus)return route.fulfill({status:options.historyStatus,json:{detail:{code:'FORBIDDEN',message:'当前账号没有版本历史权限'}}});
      return route.fulfill({json:{project_id:'p',algorithm_id:'a',
        items:options.items??[{id:'op-1001',action:'rollback_and_delete',deleted_version_id:'v0',to_version_id:'v1',cleanup_status:'cleanup_completed',created_at:'2026-12-20 10:00'},
          {id:'op-1002',action:'version_delete',deleted_version_id:'v00',cleanup_status:'cleanup_failed',created_at:'2026-12-21 11:30'}],total:2}});
    }
    return route.fulfill({status:404,json:{detail:'unhandled '+path}});
  });
}

test('version operation history keeps layer focus, independent scroll and real permission handling', async ({page})=>{
  await mockApi(page);
  await page.setViewportSize({width:1440,height:900});
  await page.goto('/app/#/projects/p/algorithms');
  const titleLink=page.getByRole('link',{name:'隔离算法 A',exact:true});
  await titleLink.click();
  const detail=page.getByRole('dialog',{name:'隔离算法 A',exact:true});
  await expect(detail).toBeVisible();
  await expect(detail.getByRole('region',{name:'算法详情与版本'})).toContainText('模型版本 2 个');
  const historyTrigger=detail.getByRole('button',{name:'版本操作历史',exact:true});
  for(const viewport of [{width:1440,height:900},{width:1366,height:768}]){
    await page.setViewportSize(viewport);
    await historyTrigger.click();
    const history=page.getByRole('dialog',{name:'版本操作历史',exact:true});
    await expect(history).toBeVisible();
    await expect(history.locator('.catalog-ops-identity')).toContainText('隔离算法 A');
    await expect(history.locator('.catalog-ops-identity')).toContainText('只读查看版本回退');
    await expect(history.getByRole('row').filter({hasText:'op-1001'})).toContainText('清理完成');
    await expect(history.getByRole('row').filter({hasText:'op-1002'})).toContainText('清理失败');
    await expect(history.getByRole('button',{name:'重试清理',exact:true})).toBeEnabled();
    await expect.poll(async()=>{
      const box=await history.boundingBox();
      return Boolean(box&&box.y>=-1&&box.y+box.height<=viewport.height+1);
    }).toBe(true);
    const footer=history.locator('.el-dialog__footer');
    await expect(footer.getByRole('button',{name:'关闭',exact:true})).toBeInViewport();
    await expectHistoryReady(history);
    await page.keyboard.press('Escape');
    await expect(history).toBeHidden();
    await expect(detail).toBeVisible();
    await expect(historyTrigger).toBeFocused();
  }
  await page.keyboard.press('Escape');
  await expect(detail).toBeHidden();
  await expect(titleLink).toBeFocused();
  await page.unroute('**/api/v12/projects/p/algorithms/a/version-operations');
});

test('version operation history reports empty and refused reads without inventing rows', async({page})=>{
  await mockApi(page,{items:[]});
  await page.goto('/app/#/projects/p/algorithms?algorithm=a');
  const detail=page.getByRole('dialog',{name:'隔离算法 A',exact:true});
  await expect(detail).toBeVisible();
  const historyTrigger=detail.getByRole('button',{name:'版本操作历史',exact:true});
  await historyTrigger.click();
  const history=page.getByRole('dialog',{name:'版本操作历史',exact:true});
  await expect(history).toContainText('暂无版本操作记录');
  await expectHistoryReady(history);
  await page.keyboard.press('Escape');
  await expect(history).toBeHidden();
  await expect(detail).toBeVisible();
  await expect(historyTrigger).toBeFocused();
  await page.unroute('**/api/**');
  await mockApi(page,{historyStatus:403});
  await page.reload();
  const refreshed=page.getByRole('dialog',{name:'隔离算法 A',exact:true});
  await expect(refreshed).toBeVisible();
  const refusedTrigger=refreshed.getByRole('button',{name:'版本操作历史',exact:true});
  await refusedTrigger.click();
  const refused=page.getByRole('dialog',{name:'版本操作历史',exact:true});
  await expect(refused).toContainText('当前账号没有版本历史权限');
  await expect(refused.getByRole('row').filter({hasText:'op-1001'})).toHaveCount(0);
  await expectHistoryReady(refused);
  await page.keyboard.press('Escape');
  await expect(refused).toBeHidden();
  await expect(refreshed).toBeVisible();
  await expect(refusedTrigger).toBeFocused();
});

test('external retirement diagnostics keeps focus on the detail trigger and never offers execution', async({page})=>{
  const external={id:'e',name:'外部算法 E',algorithm_type:'yolo_ultralytics',source_type:'external',provider_type:'CHANG_LIAN',
    trainable:false,version_count:1,current_version_id:'ev1',current_version:{id:'ev1',version_name:'外部 V1'},editable:false};
  await assets(page);
  await page.route('**/api/**',route=>{
    const url=new URL(route.request().url()),path=url.pathname;
    if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'验收用户'}}});
    if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'隔离项目'}]});
    if(path==='/api/system/version')return route.fulfill({json:{version:'42.24.615'}});
    if(path==='/api/v12/projects/p/algorithms')return route.fulfill({json:{ok:true,project_id:'p',items:[external],total:1,page:1,page_size:10,filter_options:{}}});
    if(path==='/api/v12/projects/p/algorithms/e')return route.fulfill({json:{ok:true,project_id:'p',algorithm:external,
      items:[{id:'ev1',algorithm_id:'e',version_name:'外部 V1',training_status:'SUCCEEDED',framework:'rknn',has_model:true}],
      total:1,page:1,page_size:20,versions_deferred:false}});
    if(path==='/api/v12/projects/p/algorithms/e/version-retirement/preflight')return route.fulfill({json:{identity:{project_id:'p',algorithm_id:'e'},
      execution_enabled:false,retirement_version_id:'ev0',persisted_current_version_id:'ev1',authoritative_previous_version_id:'ev0',
      artifact_count:1,cache_reference_state:'UNKNOWN',cache_references:[],preflight_passed:false,active_references:[],
      shared_object_evidence:[],exclusive_object_evidence:[],unknown_object_evidence:[],blockers:[],warnings:[]}});
    if(path==='/api/v12/projects/p/algorithms/e/version-retirement/status')return route.fulfill({json:{project_id:'p',algorithm_id:'e',execution_enabled:false,operation:null}});
    return route.fulfill({status:404,json:{detail:'unhandled '+path}});
  });
  await page.goto('/app/#/projects/p/algorithms?algorithm=e');
  const detail=page.getByRole('dialog',{name:'外部算法 E',exact:true});
  await expect(detail).toBeVisible();
  const trigger=detail.getByRole('button',{name:'外部退役诊断',exact:true});
  await trigger.click();
  const drawer=page.getByRole('dialog',{name:'外部版本退役预检',exact:true});
  await expect(drawer).toBeVisible();
  await expect(drawer.locator('.retirement-identity')).toContainText('外部算法 E');
  await expect(drawer.getByRole('button',{name:'确认退役',exact:true})).toBeDisabled();
  await expect(drawer.getByRole('button',{name:'执行退役',exact:true})).toHaveCount(0);
  await page.keyboard.press('Escape');
  await expect(drawer).toBeHidden();
  await expect(detail).toBeVisible();
  await expect(trigger).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(detail).toBeHidden();
});
