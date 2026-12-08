import {expect, test} from '@playwright/test';
import {resolve} from 'node:path';

test('external retirement previews both operations and shows original CAS conflict without writes', async ({page}) => {
  const base = '/api/v12/projects/p/algorithms';
  const catalog = {id:'a',name:'算法 A',source_type:'EXTERNAL',provider_type:'CHANG_LIAN',current_version_id:'v5'};
  const project_id = 'p', algorithm_id = 'a';
  const requests: string[] = [];
  const receiptQueries: string[] = [];
  let completed = false;
  let cleanupBlocked = false;
  await page.route('**/app/**', route => {
    const asset = new URL(route.request().url()).pathname.slice('/app/'.length) || 'index.html';
    return route.fulfill({path:resolve('../static/vue-app', asset),
      contentType:asset.endsWith('.css') ? 'text/css' : asset.endsWith('.js') ? 'text/javascript' : 'text/html'});
  });
  await page.route('**/api/**', route => {
    const request = route.request();
    const {pathname, searchParams} = new URL(request.url());
    expect(request.method()).toBe('GET');
    if (pathname === '/api/auth/session') return route.fulfill({json:{authenticated:true,user:{username:'隔离验收'}}});
    if (pathname === '/api/projects') return route.fulfill({json:[{id:project_id,name:'隔离项目'}]});
    if (pathname === base) return route.fulfill({json:{project_id,ok:true,items:[catalog],page:1,page_size:10,total:1}});
    if (pathname === base + '/a') return route.fulfill({json:{project_id,ok:true,algorithm:catalog,page:1,page_size:20,total:2,
      items:[{id:'v5',algorithm_id,version_name:'V5'},{id:'v4',algorithm_id,version_name:'V4'}]}});
    if (pathname === base + '/a/version-retirement/preflight') {
      const action = searchParams.get('action');
      requests.push(action || '');
      expect(searchParams.get('expected_current_version_id')).toBe('v5');
      expect(searchParams.get(action === 'rollback' ? 'target_version_id' : 'retirement_version_id')).toBe('v4');
      return route.fulfill({json:{identity:{project_id,algorithm_id},execution_enabled:false,
        retirement_version_id:action === 'rollback' ? 'v5' : 'v4',persisted_current_version_id:'v5',
        authoritative_previous_version_id:'v4',artifact_count:1,cache_reference_state:'UNKNOWN',
        cache_references:[{kind:'CROSS_PROJECT_ARTIFACT',count:2},{kind:'DOWNLOAD_LOCK_PRESENT',count:1},
          {kind:'FROZEN_TRAINING_CACHE',count:3},{kind:'VERSION_WEIGHT_CACHE',count:2},
          {kind:'CROSS_PROJECT_WEIGHT_CACHE',count:4},{kind:'HISTORICAL_FROZEN_TRAINING_CACHE',count:5},
          {kind:'CROSS_PROJECT_FROZEN_TRAINING_CACHE',count:6},{kind:'WEIGHT_DOWNLOAD_AUTHORIZED',count:7},
          {kind:'WEIGHT_DOWNLOAD_UNRESOLVED',count:8},{kind:'UNKNOWN_TEST_KIND',count:99}],
        preflight_passed:false,active_references:[],shared_object_evidence:[],exclusive_object_evidence:[],
        unknown_object_evidence:[{legacy_publication_candidates:2,aliased_catalog_candidates:3,aliased_publication_candidates:4}],
        blockers:[{code:'DEPLOYMENT_REFERENCE_UNAVAILABLE',message:'部署引用查询失败'}],warnings:[]}});
    }
    if (pathname === base + '/a/version-retirement/status') {
      receiptQueries.push(searchParams.toString());
      return route.fulfill({json:{project_id,algorithm_id,execution_enabled:false,
        operation:{operation_id:'op-retire',stage:completed ? 'COMPLETED' : cleanupBlocked ? 'ASSET_CLEANUP_PENDING' : 'REMOTE_RETIRED_LOCAL_CONFLICT',retirement_version_id:'v5',
          target_version_id:'v4',local_cas_conflict:!completed && !cleanupBlocked,expected_current_version_id:'v5',current_version_id:'v5',
          expected_algorithm_revision:7,algorithm_revision:8,
          ...(cleanupBlocked && !completed ? {cleanup_blocker:{code:'RETIREMENT_CLEANUP_EXCLUSIVITY_UNPROVEN',
            message:'无法确认资产仍为独占引用'}} : {}),
          ...(completed ? {cleanup_progress:{total:4,deleted:2,retained:2,authorized_pending:0,pending:0}} : {})}}});
    }
    return route.fulfill({json:{ok:true,items:[]}});
  });
  // The Legacy version row links to this same diagnostic surface.
  await page.goto('/app/#/projects/p/algorithms?algorithm=a&retirement=v4');
  const dialog = page.getByRole('dialog',{name:'外部版本退役预检'});
  await expect(dialog.getByText('待退役 v4 · 已查制品 1',{exact:true})).toBeVisible();
  await expect(dialog.getByText('部署引用查询失败',{exact:false})).toBeVisible();
  await expect(dialog.getByText('有历史发布引用候选的制品 1',{exact:true})).toBeVisible();
  await expect(dialog.getByText('跨项目制品引用 2',{exact:true})).toBeVisible();
  await expect(dialog.getByText('已发现下载锁 1',{exact:true})).toBeVisible();
  await expect(dialog.getByText('本项目冻结训练缓存引用 3',{exact:true})).toBeVisible();
  for (const text of ['有同址 OSS 制品引用候选的制品 1','有同址 OSS 历史发布引用候选的制品 1',
    '本项目其他版本 Weight 缓存引用 2','跨项目 Weight 缓存引用 4','本项目历史训练缓存引用 5',
    '跨项目冻结训练缓存引用 6','有效 Weight 下载授权 7','待核对 Weight 下载授权 8']) {
    await expect(dialog.getByText(text,{exact:true})).toBeVisible();
  }
  await expect(dialog.getByText('UNKNOWN_TEST_KIND')).toHaveCount(0);
  await expect(dialog.getByText('下载缓存引用 未知',{exact:true})).toBeVisible();
  await expect(dialog.getByText('远端已退役，本地版本冲突',{exact:false})).toBeVisible();
  await dialog.getByText('相邻版本回退',{exact:true}).click();
  await expect(dialog.getByText('待退役 v5 · 已查制品 1',{exact:true})).toBeVisible();
  await expect(dialog.getByRole('button',{name:'执行退役'})).toHaveCount(0);
  // D12 is closed: the only execution affordance is disabled and says why.
  await expect(dialog.getByRole('button',{name:'确认退役'})).toBeDisabled();
  await expect(dialog.getByText('正式退役执行尚未开放',{exact:false})).toBeVisible();
  expect(requests).toEqual(['delete_version', 'rollback']);
  cleanupBlocked = true;
  await dialog.getByRole('button',{name:'查询退役状态'}).click();
  await expect(dialog.getByText('无法确认资产仍为独占引用',{exact:false})).toBeVisible();
  completed = true;
  await page.reload();
  await expect(dialog.getByText('op-retire · 完成',{exact:true})).toBeVisible();
  await expect(dialog.getByText(/清理清单 4 · 已删除 2 · 已保留 2/)).toBeVisible();
  await expect(dialog.getByText('无法确认资产仍为独占引用',{exact:false})).toHaveCount(0);
  await dialog.getByRole('button',{name:'查询退役状态'}).click();
  await expect.poll(() => receiptQueries).toEqual([
    'include_latest=true','operation_id=op-retire','include_latest=true','operation_id=op-retire',
  ]);
});
