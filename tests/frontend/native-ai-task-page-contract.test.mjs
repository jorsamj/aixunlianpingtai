import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {annotationTaskView} from '../../static/modules/annotation-task-view.js';

const page=await readFile(new URL('../../frontend/src/app/AiTasks.vue',import.meta.url),'utf8');
const api=await readFile(new URL('../../frontend/src/api/ai-task-actions.ts',import.meta.url),'utf8');

test('AI task page gates every write with the original status/permission projection',()=>{
  assert.match(page,/import \{annotationTaskView,type AnnotationTaskViewModel\} from '\.\.\/\.\.\/\.\.\/static\/modules\/annotation-task-view\.js';/);
  assert.match(page,/function view\(row:AiTask\):AnnotationTaskViewModel\{/);
  assert.match(page,/return annotationTaskView\(\{\.\.\.row,summary,failed_count:counts\.failed\?\?undefined\} as Record<string,unknown>\);/);
  for(const gate of ['detailView.canCancel','detailView.canRetry','detailView.canRecoverReview','detailView.canReview'])
    assert.ok(page.includes(gate),`missing real-status gate ${gate}`);
  assert.match(page,/v-if="detailView\.canRetry"[^>]*@click="runRetry"/);
  assert.match(page,/if\(!current\|\|!view\(current\)\.canRetry\)return/);
  assert.match(page,/v-if="view\(row\)\.canReview"/);
});

test('AI task write buttons call only the existing v60 write endpoints',()=>{
  assert.match(page,/import \{cancelAiTask,fetchAiTaskDetail,fetchAiTaskFailures,recoverAiTaskReview,retryAiTask\} from '\.\.\/api\/ai-task-actions';/);
  assert.match(page,/const updated=await cancelAiTask\(projectId,current\.id,c\.signal\);/);
  assert.match(page,/const updated=await retryAiTask\(projectId,current\.id,c\.signal\);/);
  assert.match(page,/const updated=await retryAiTask\(projectId,current\.id,c\.signal,\[imageId\]\);/);
  assert.match(page,/await recoverAiTaskReview\(projectId,current\.id,c\.signal\);/);
  assert.match(api,/\$\{encodeURIComponent\(taskId\)\}\/cancel/);
  assert.match(api,/\$\{encodeURIComponent\(taskId\)\}\/retry/);
  assert.match(api,/\$\{encodeURIComponent\(taskId\)\}\/review-completed/);
});

test('AI tasks opens the native creation dialog in place while keeping project and material scope',async()=>{
  const create=await readFile(new URL('../../frontend/src/api/ai-annotation-create.ts',import.meta.url),'utf8');
  const creation=await readFile(new URL('../../frontend/src/app/AiCreate.vue',import.meta.url),'utf8');
  const createDialog=await readFile(new URL('../../frontend/src/app/AiCreateDialog.vue',import.meta.url),'utf8');
  const router=await readFile(new URL('../../frontend/src/app/main.ts',import.meta.url),'utf8');
  assert.match(page,/const createOpen=computed\(\{get:\(\)=>route\.query\.create==='1',set:open=>\{if\(!open\)closeCreate\(\)\}\}\);/);
  assert.match(page,/const createTarget=computed\(\(\)=>\(\{name:'ai-tasks',params:\{projectId\},query:\{\.\.\.contextQuery\.value,create:'1'\}\}\)\);/);
  assert.doesNotMatch(page,/legacyHref|原完整自动标注/);
  assert.match(page,/<el-button tag="router-link" type="primary" :to="createTarget">新建任务<\/el-button>/);
  assert.match(page,/<AiCreateDialog v-model="createOpen"\/>/, 'AI creation must mount one shared dialog host');
  assert.match(createDialog,/title="创建 AI 自动标注任务"/,'the shared creation dialog uses the product title');
  assert.match(createDialog,/createView\.value\?\.hasActiveWork\?\.\(\)/,'the shared host guards in-flight writes');
  assert.match(page,/if\(target\.params\.projectId===projectId\)\{void router\.replace\(target\);return\}/,'the dialog must only return to a same-project back target');
  assert.match(page,/const query=\{\.\.\.route\.query\};delete query\.create;/,'closing the dialog must remove only the create query');
  assert.match(creation,/projectId=String\(route\.params\.projectId\)/,'AI creation must read project identity from the same route');
  assert.match(creation,/const fromSelected=route\.query\.material_scope==='selected';/,'selected material scope must stay explicit');
  assert.match(creation,/const fromFrozen=route\.query\.material_scope==='frozen';/,'frozen material scope must stay explicit');
  assert.ok(creation.includes('inherited?.actorKey===actorKey&&inherited?.projectId===projectId'),'inherited material scope must stay project and actor owned');
  assert.ok(creation.includes('const routeInitialIds:string[]=fromSelected&&scopeOwned'),'selected scope must only restore when actor and project match');
  assert.ok(creation.includes('isLegacyAiFrozen'),'legacy v60 frozen references must have a distinct type guard');
  assert.ok(creation.includes('if(baseline&&legacyFrozen.value){'),'legacy v60 references must use the existing summary contract');
  assert.ok(creation.includes('if(baseline&&!legacyFrozen.value&&!hasDelta.value){')&&creation.includes('freezeAiMaterialsEdited(projectId,request,signal)'),'v61 must split unchanged baseline reuse from edited publication');
  assert.ok(creation.includes('if(legacyFrozen.value){')&&creation.includes('selection.previous_ref?{selection_ref:selection.previous_ref,excluded_image_ids:selection.excluded_image_ids}:{}'),'legacy v60 frozen reference and exclusions must enter the original create contract unchanged');
  assert.match(creation,/const task=await createAiTask\(projectId,\{\.\.\.current,request_id:id\}\);/,'the creation owner must remain the formal project-scoped request');
  assert.match(router,/name:'ai-create',redirect:to=>\(\{name:'ai-tasks',params:\{projectId:to\.params\.projectId\},query:\{\.\.\.to\.query,create:'1'\},state:to\.state\}\)/);
  assert.match(create,/post<AiTask>\(root\(project\)\+'\/annotation-tasks',body\)/);
  assert.match(create,/\/annotation-tasks\/by-request\//);
});

test('AI task page provides progress, review return, material location and cancels its own reads',()=>{
  assert.match(page,/async function loadDetail\(\)/);
  assert.match(page,/if\(!alive\|\|!detailOpen\.value\|\|detail\.value\?\.id!==id\)return;/);
  assert.match(page,/scheduleDetailPoll\(id\)/);
  assert.match(page,/if\(!detailView\.value\?\.active\)return;/,'progress polling must stop for terminal tasks');
  assert.match(page,/function openReview\(id\?:string\)\{[\s\S]*query:contextQuery\.value/);
  assert.match(page,/function enterReview\(\)\{[\s\S]*openReview\(id\)/);
  assert.match(page,/关闭详情/);
  assert.match(page,/function locateMaterial\(imageId:string\)\{/);
  assert.match(page,/router\.push\(\{name:'materials',params:\{projectId\},query:\{\.\.\.contextQuery\.value,detail:imageId,back:route\.fullPath\}\}\)/);
  assert.match(page,/const id=current\.id,c=new AbortController\(\);/);
  assert.match(page,/onBeforeUnmount\(\(\)=>\{alive=false;controller\.abort\(\);stopDetailPoll\(\);detailController\?\.abort\(\);failureController\?\.abort\(\);actionController\?\.abort\(\)\}\)/);
  assert.doesNotMatch(page,/\bfetch\(/,'native page must use the shared http owner');
  assert.doesNotMatch(page,/pinia|defineStore/,'no new global store is introduced');
});

test('AI task view projection derives cancel/retry/recover from real reader counts',()=>{
  const reader={id:'t',project_id:'p',status:'FAILED',statistics_known:true,
    counts:{total:8,success:5,empty:1,failed:2,accepted:0,rejected:0,unreviewed:8,boxes:0,gt_committed:0},
    total_count:8,completed_count:8,remaining_count:0,accepted:null};
  const summary={...(reader.counts)};
  const failedCounts={total:2,success:0,empty:0,failed:2,accepted:0,rejected:0,unreviewed:2,boxes:0,gt_committed:0};
  const failed=annotationTaskView({...reader,counts:failedCounts,summary:failedCounts,failed_count:2});
  assert.equal(failed.canRetry,true);
  assert.equal(failed.canCancel,false);
  assert.equal(failed.canRecoverReview,false,'no generated candidates means nothing to review');
  const recoveredSummary={total:2,success:1,empty:0,failed:1,accepted:0,rejected:0,unreviewed:2,boxes:0,gt_committed:0};
  const cancelled=annotationTaskView({...reader,status:'CANCELLED',total_count:2,completed_count:1,
    remaining_count:1,summary:recoveredSummary,failed_count:1});
  assert.equal(cancelled.canRetry,true);
  assert.equal(cancelled.canRecoverReview,true);
  const running=annotationTaskView({...reader,status:'RUNNING',summary});
  assert.equal(running.canCancel,true);
  assert.equal(running.canRetry,false);
  const awaiting=annotationTaskView({...reader,status:'AWAITING_CONFIRMATION',summary,failed_count:0});
  assert.equal(awaiting.canReview,true);
});
