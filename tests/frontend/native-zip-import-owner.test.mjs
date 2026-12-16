import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';

const page=await readFile(new URL('../../frontend/src/app/ZipImport.vue',import.meta.url),'utf8');
const runtime=await readFile(new URL('../../static/modules/zip-import-runtime.js',import.meta.url),'utf8');
const adapter=await readFile(new URL('../../static/modules/uppy-zip-adapter.js',import.meta.url),'utf8');
const declarations=await readFile(new URL('../../frontend/src/app/upload-modules.d.ts',import.meta.url),'utf8');

test('native ZIP page no longer runs a second list poller next to the durable runtime',()=>{
  assert.doesNotMatch(page,/\/import\/jobs/,'the Vue page must not GET the v19 job list itself');
  assert.doesNotMatch(page,/from '\.\/http'/,'the Vue page now reads runtime state instead of issuing its own API calls');
  assert.match(page,/const MIRROR_INTERVAL_MS=1000, MAX_JOBS=50;/);
  assert.equal((page.match(/setInterval\(/g)||[]).length,1,'exactly one in-memory snapshot mirror timer');
  assert.match(page,/mirrorTimer=window\.setInterval\(syncJobs,MIRROR_INTERVAL_MS\)/);
  assert.doesNotMatch(page,/setInterval\([^)]*loadJobs/,'the mirror timer must not fetch the job list');
  // The runtime stays the only network/durable status owner for that upload task.
  assert.equal((runtime.match(/listZipJobs\(project/g)||[]).length>=1,true);
  assert.match(runtime,/pollOwner:'zip-import-runtime'/);
  assert.match(page,/await runtime\?\.recoverImpact\(job\)/);
  assert.equal((runtime.match(/\+'\/impact-recovery'/g)||[]).length,1,'the original Runtime alone dispatches recovery');
});

test('native ZIP mirror reads the single owner snapshot and explicit reconcile only',()=>{
  assert.match(page,/const snapshot=runtime\?\.snapshot\?\.\(\);/);
  assert.match(page,/jobs\.value=Array\.isArray\(snapshot\?\.jobs\)\?snapshot\.jobs\.slice\(0,MAX_JOBS\):\[\];/);
  assert.match(page,/async function loadJobs\(reason='native-page-refresh'\)/);
  assert.match(page,/if\(!alive\(\)\|\|!runtime\|\|jobsRefreshing\.value\)return;/);
  assert.match(page,/await runtime\.reconcile\?\.\(reason\)/);
  assert.match(page,/finally\{jobsRefreshing\.value=false;syncJobs\(\)\}/);
  // A successful upload must not trigger an extra list read from the page.
  assert.match(page,/if\(event\.type==='success'\)syncJobs\(\)/);
  assert.equal((page.match(/loadJobs\(/g)||[]).length,3,'definition, mount bootstrap and manual refresh only');
});

test('native ZIP page cancels its polling and destroys its runtime on unmount',()=>{
  const unmount=page.slice(page.indexOf('onBeforeUnmount('));
  assert.match(unmount,/controller\.abort\(\);if\(mirrorTimer!==undefined\)\{window\.clearInterval\(mirrorTimer\);mirrorTimer=undefined\}/);
  assert.match(unmount,/handle\?\.destroy\(\);handle=null;/);
  assert.match(unmount,/runtime\?\.destroy\?\.\(\);runtime=null;/);
  assert.doesNotMatch(page,/innerHTML|installShims|runtime\?\.openTask\(job.id\)/);
  assert.match(page,/onReview:showReview,refreshLabels:loadLabels/);
});

test('Uppy chunked upload, resume and pause owners remain intact on the native page',()=>{
  assert.match(page,/mountUppyZipAdapter\(\{target:target\.value,runtime:runtime!/);
  assert.doesNotMatch(page,/const transfer\s*=/,'Vue must not shadow Uppy’s per-file transfer state');
  assert.match(adapter,/runtime\.pauseUpload\(record\.uploadId\)/);
  assert.match(adapter,/runtime\.resumeTransfer\(record\.file, record\.uploadId\)/);
  assert.match(page,/resumeFromFile\?\.\(input,String\(job\.upload_id\|\|job\.id\)\)/);
  assert.match(page,/const job=cancelTarget\.value;/);
  assert.match(page,/await runtime\.cancelJob\?\.\(job\.id,true\);syncJobs\(\)/);
  assert.match(runtime,/if\(!skipConfirm&&!window\.confirm/);
  assert.match(page,/@click="cancelJob">确认取消任务/);
  assert.doesNotMatch(page,/legacyUrl\(projectId,'数据集','','','material-zip'\)/);
  assert.doesNotMatch(page,/完整 ZIP 工作台/);
  assert.match(page,/function materialsTarget/,'returning to the material library keeps the inherited scope');
  // The original runtime/adapter contracts stay untouched.
  assert.match(adapter,/export async function mountUppyZipAdapter/);
  assert.match(runtime,/export async function uploadZipMultipartJob/);
  assert.match(runtime,/function resumeFromFile/);
});

test('ZIP jobs list re-renders from runtime snapshot fields including unknown verification',()=>{
  assert.match(page,/ZipImportSnapshotJob as ZipJob/);
  const job=declarations.match(/interface ZipImportSnapshotJob \{([^]*?)\n  \}/)?.[1]?.replace(/\s/g,'')??'';
  for(const field of ['id:string;','batch_id?:string;','file_name?:string;','status?:string;','zip_display_progress?:{overall_progress?:number|null};'])
    assert.ok(job.includes(field),`missing ZIP job snapshot field: ${field}`);
  assert.match(page,/zipDisplayProgress\(job\)\?\.overall_progress/);
  assert.match(page,/const STATUS:Record<string,string>=\{uploading:'正在上传'.*unknown:'状态待核验'\}/);
  assert.match(page,/unknown:'状态待核验'/);
});
