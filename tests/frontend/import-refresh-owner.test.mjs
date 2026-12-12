import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const app = readFileSync(new URL('../../static/app.js', import.meta.url), 'utf8');
const zipRuntime = readFileSync(new URL('../../static/modules/zip-import-runtime.js', import.meta.url), 'utf8');
const native = readFileSync(new URL('../../frontend/src/app/ZipImport.vue', import.meta.url), 'utf8');

function region(source,startToken,endToken) {
  const start=source.indexOf(startToken);
  const end=source.indexOf(endToken,start+startToken.length);
  assert.ok(start>=0&&end>start,`missing region ${startToken}`);
  return source.slice(start,end);
}

test('durable ZIP completion keeps review ownership and refreshes only label/material domains', () => {
  const owner=region(zipRuntime,'async function applyCompletion(project,job,reason)','function publishTaskCenterJob');
  assert.match(owner,/completeZipImportReview412\?\.\(id,\{autoOpen:false\}\)/);
  assert.match(zipRuntime,/refreshLabels=\(\)=>window\.refreshLabels414\?\.\(false\)/);
  assert.match(owner,/completionEffects\.has\(id\)/);
  assert.match(owner,/completionEffects\.add\(id\);foregroundImports\.delete\(id\)/);
  assert.match(owner,/await refreshLabels\(\);\s*if\(!isCurrentProject\(project\)\)return/);
  assert.match(owner,/if\(!onReview&&[^\n]+await window\.reloadMaterialPage61\?\.\(\)/);
  assert.match(native,/onReview:showReview,refreshLabels:loadLabels/);
  assert.match(native,/await projectLabels\(projectId,controller\.signal\);\s*if\(!alive\(\)\)return/);
  assert.doesNotMatch(owner,/loadRelated\s*\(/);
  assert.doesNotMatch(owner,/loadAll\s*\(/);
  assert.equal((zipRuntime.match(/window\.doUploadZip426=/g)||[]).length,1);
  assert.equal((app.match(/window\.doUploadZip426=/g)||[]).length,0);
});

test('post-import label remap refresh stays label/material scoped', () => {
  const owner=region(app,'async function refreshImportReviewAfterRemap414(task,source,target){','window.pollImportRemap414=async function');
  assert.match(owner,/refreshLabels414\(false\)/);
  assert.match(owner,/reloadMaterialPage61\?\.\(\)/);
  assert.match(owner,/\/import\/jobs\/\$\{jobId\}\/review/);
  assert.doesNotMatch(owner,/loadCore412|loadAll\s*\(|loadRelated\s*\(/);
});

test('server storage import confirmation stays mapping-only and never broad-loads', () => {
  const owner=region(app,'window.confirmStorageImport61=async function(taskId){','window.beforeCloseStorageImport61=function()');
  assert.match(owner,/serverApi\(\)\.buildImportConfirmation\(rows/);
  assert.doesNotMatch(owner,/refreshLabels414/);
  assert.match(owner,/state\.page==='数据集'\)await window\.reloadMaterialPage61\?\.\(\)/);
  assert.doesNotMatch(owner,/loadRelated\s*\(/);
  assert.doesNotMatch(owner,/loadAll\s*\(/);
});

test('v36 source import polling remains page-scoped through PollRegistry', () => {
  const owner=region(app,"const SOURCE_IMPORT_POLL_KEY_V36='source-import-v36';",'// Keep the existing dataset page clean;');
  assert.match(owner,/PollRegistryRuntime\?\.startTimeout\?\.\(/);
  assert.match(owner,/'数据集'/);
  assert.match(owner,/PollRegistryRuntime\?\.clear\?\.\(SOURCE_IMPORT_POLL_KEY_V36\)/);
  assert.doesNotMatch(owner,/__sourceImportTimerV36/);
});


test('post-import review reads the imported batch directly without broad bootstrap refresh', () => {
  const owner=region(app,'function importRows414()','/* M4 final activation:');
  assert.match(owner,/Array\.isArray\(r\.images\)\?r\.images/);
  assert.match(owner,/images:rr\.images\|\|\[\]/);
  assert.match(owner,/refreshLabels414\(false\)/);
  assert.doesNotMatch(owner,/showImportReview412=async function\(jobId\)\{await window\.loadCore412/);
  assert.doesNotMatch(owner,/importRows414\(\).*state\.images/s);
  assert.match(owner,/runMaterialBatch62\('MARK_CLEAN_SKIPPED',\{scope:'SELECTED',imageIds:ids,skipConfirm:true\}\)/);
});
