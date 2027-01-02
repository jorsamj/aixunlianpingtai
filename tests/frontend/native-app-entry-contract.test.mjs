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

test('normal Vue conversion and review pages keep business owners while the shell owns compatibility return',()=>{
 const algorithmDetail=source('app/Algorithms.vue');
 const conversionHistory=source('app/ConversionHistory.vue');
 assert.match(algorithmDetail,/function openCreateConversion\(versionId:string,algorithmName\?:string,versionName\?:string\)\{[\s\S]*?nestedQuery\(\{convert_version:versionId/,'the version row must bind the selected version into the conversion dialog query');
 assert.ok(algorithmDetail.includes('watch([selected,()=>route.query.convert_version]'),'the nested conversion entry must follow the selected algorithm and dialog version');
 assert.ok(algorithmDetail.includes('conversionEntry.value={algorithm,version};'),'the conversionEntry must retain the algorithm and version identity from the query');
 assert.match(algorithmDetail,/@click="openConversions\(row\.id\)">转换<\/el-button>/,'each version must keep one persistent conversion entry');
 assert.match(algorithmDetail,/<ConversionHistoryView[^>]*:algorithm-id="selected" :version-id="effectiveConversionsVersion"/,'the conversion record dialog must bind the selected algorithm and version');
 assert.ok(algorithmDetail.includes(':key="selected+\':\'+effectiveConversionsVersion"'),'the conversion record dialog must remount when the selected algorithm or version changes');
 assert.match(conversionHistory,/openConversionCreate:[\s\S]*?convert_version:selection\.versionId/,'new conversion inside the conversion dialog must retain the selected version identity');
 assert.match(algorithmDetail,/:project-id="projectId" :source-algorithm="conversionEntry\.algorithm" :source-version="conversionEntry\.version"/,'the create dialog must bind project, algorithm and version identity');
 assert.doesNotMatch(conversion,/legacyUrl\(/,'conversion creation must stay in the formal Vue workflow');
 assert.doesNotMatch(conversion,/完整转换工作台/,'the duplicate legacy workbench entry must stay out of the normal page');
 assert.ok(main.includes("path:'/projects/:projectId/conversions/new'"),'standalone conversion deep link must stay');
 assert.ok(algorithms.includes('转换记录'),'native conversion entry missing');
 assert.ok(main.includes("name:'version-conversions'"),'native conversion route target missing');
 assert.doesNotMatch(review, /legacyUrl\(|完整审核工作台|返回任务列表/,'normal review navigation is owned by the shared shell');
 assert.match(app, /WorkspaceBackButton/,'the shared shell owns the business return button');
 assert.match(app, /legacyEntryUrl/,'the compatibility entry is centralized in the workspace navigation');
 assert.match(navigation, /new URLSearchParams\(\{spa_handoff:'1',project_id:projectId,page,/,'Legacy handoff must encode project and page');
 assert.ok(app.includes("route.name==='ai-tasks'")&&app.includes("route.name==='version-conversions'")&&app.includes("route.name==='service-nodes-native'"),'native page titles missing from shell');
 assert.ok(app.includes("if(page==='算法列表')return {name:'algorithms',params:project};"),'menu target mapping for the algorithm library changed');
 assert.ok(app.includes("if(page==='训练任务')return {name:'training-tasks',params:project};"),'menu target mapping for training tasks changed');
 assert.ok(navigation.includes("['算力与节点','服务节点']"),'service-node menu name/hierarchy changed');
 assert.ok(navigation.includes("['自动标注及清洗','自动标注及清洗']"),'AI annotation menu name/hierarchy changed');
});

test('training creation keeps app-owned validation instead of native constraint blocking',()=>{
 const training=source('app/TrainingCreate.vue');
 // Decimal custom hyper-parameters (lr0/lrf/momentum…) render as native number inputs with
 // step="1"; native constraint validation must not swallow the submit event, otherwise
 // 「核验并创建训练」 becomes a dead button with no preview, no POST and no feedback.
 assert.match(training,/<el-form[^>]*\bnovalidate\b[^>]*@submit\.prevent=/,'training form must not be blocked by native constraint validation');
 assert.match(training,/numericFields=\[\['epochs','Epochs'\]/,'custom hyper-parameters must stay configurable');
 const draft=readFileSync(new URL('../../static/modules/training-draft.js',import.meta.url),'utf8');
 assert.match(draft,/lr0:\s*\.?0*1\b/,'decimal custom defaults must stay available');
});
