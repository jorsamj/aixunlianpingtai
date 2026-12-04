import test from 'node:test';import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const source=path=>readFileSync(new URL('../../frontend/src/'+path,import.meta.url),'utf8');
const conversion=source('app/ConversionCreate.vue');
const main=source('app/main.ts'),app=source('app/App.vue'),algorithms=source('app/Algorithms.vue'),review=source('app/AiReview.vue'),navigation=source('app/navigation.ts');

test('W13 native routes stay ahead of legacy/catch-all and keep every existing route name',()=>{
 const catchAll=main.indexOf("path:'/:pathMatch(.*)*'"),legacy=main.indexOf("name:'legacy'");
 assert.ok(catchAll>0&&legacy>0);
 const native=[['ai-tasks',"path:'/projects/:projectId/ai/tasks'"],['version-conversions',"path:'/projects/:projectId/algorithms/:algorithmId/versions/:versionId/conversions'"],['service-nodes-native',"path:'/projects/:projectId/nodes'"]];
 for(const [name,path] of native){
  assert.ok(main.includes(path),`route path missing: ${path}`);
  const at=main.indexOf("name:'"+name+"'");
  assert.ok(at>0&&at<catchAll,`route must be registered before catch-all: ${name}`);
  assert.ok(at<legacy,`route must be registered before the legacy handoff: ${name}`);
 }
 for(const name of ['algorithms','public-negative-pool','materials','material-upload','material-zip-import','upload-tasks','training-tasks','training-report','version-report','training-create','ai-review-native','legacy','not-found'])
  assert.ok(main.includes("name:'"+name+"'"),`existing route was dropped: ${name}`);
});

test('conversion create and history retain separate owner links and the existing menu names stay',()=>{
 assert.match(algorithms,/convert_version:row\.id/,'version identity must remain bound to the create dialog');
 assert.match(algorithms,/:source-algorithm="conversionEntry\.algorithm" :source-version="conversionEntry\.version"/);
 assert.match(conversion,/legacyUrl\(projectId,'算法列表',algorithmId,versionId,'conversion'\)/,'the complete workbench retains project, algorithm and version identity');
 assert.match(conversion,/:href="legacy">完整转换工作台<\/a>/);
 assert.ok(main.includes("path:'/projects/:projectId/conversions/new'"),'standalone conversion deep link must stay');
 assert.ok(algorithms.includes('转换记录'),'native conversion entry missing');
 assert.ok(algorithms.includes("name:'version-conversions'"),'native conversion route target missing');
 assert.match(review, /legacyUrl\(props\.projectId,'自动标注及清洗'\)/,'Legacy review must open in the current project');
 assert.match(review, /<el-button\s+tag="a"\s+:href="legacy">完整审核工作台<\/el-button>/,'Legacy workbench link must stay');
 assert.match(review, /<router-link\s+:to="\{name:'ai-tasks',params:\{projectId\}\}">返回任务列表<\/router-link>/,'native task-list link must keep the current project');
 assert.match(navigation, /new URLSearchParams\(\{spa_handoff:'1',project_id:projectId,page,/,'Legacy handoff must encode project and page');
 assert.ok(app.includes("route.name==='ai-tasks'")&&app.includes("route.name==='version-conversions'")&&app.includes("route.name==='service-nodes-native'"),'native page titles missing from shell');
 assert.ok(app.includes("if(page==='算法列表')return {name:'algorithms',params:project};"),'menu target mapping for the algorithm library changed');
 assert.ok(app.includes("if(page==='训练任务')return {name:'training-tasks',params:project};"),'menu target mapping for training tasks changed');
 assert.ok(navigation.includes("['算力与节点','服务节点']"),'service-node menu name/hierarchy changed');
 assert.ok(navigation.includes("['自动标注及清洗','自动标注及清洗']"),'AI annotation menu name/hierarchy changed');
});
