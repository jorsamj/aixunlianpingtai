import {test, expect} from '@playwright/test';

test('Legacy conversion creator shows one MLU370 entry from an old S4 dictionary and previews canonical mlu370', async ({page}) => {
  await page.goto('/');
  await expect.poll(() => page.evaluate(() => Boolean(typeof state !== 'undefined' && state.uiReady))).toBe(true);
  let resolveBodies = [];
  await page.route('**/api/v39/deploy/catalog', route => route.fulfill({json: {
    revision: 3,
    templates: [{id: 'cambricon', name: '寒武纪 MagicMind', adapter: 'cambricon', implemented: true, advanced_fields: []}],
    vendors: [{id: 'cam', name: '寒武纪', template_id: 'cambricon', enabled: true}],
    chips: [{id: 's4', vendor_id: 'cam', name: 'MLU370-S4', code: 'MLU370-S4',
             sdk_code: 'mtp_372', enabled: true, constraint_id: 'magicmind-mlu370-s4-fp16-v1'}],
    chip_capabilities: {s4: {status_label: '可转换', allowed_precisions: ['fp16'], resources: [{
      resource_id: 'res-mlu', ready: true, allowed_precisions: ['fp16'],
      last_checked_at: '2026-12-31T00:00:00Z', detection_state: 'available',
    }]}},
  }}));
  await page.route(/\/api\/v39\/deploy\/resources\?detect_missing=false/, route => route.fulfill({json: {items: [{
    id: 'res-mlu', name: '旧 S4 资源', kind: 'cambricon', mode: 'local', status: 'ready',
    targets: ['cambricon'], version: '1.14.2', supported_chips: ['mlu370-s4'],
    supported_precisions: ['fp16'], last_checked_at: '2026-12-31T00:00:00Z',
    detection: {state: 'available', checked_at: '2026-12-31T00:00:00Z'},
    chip_capabilities: {'mlu370-s4': {precisions: ['fp16']}},
  }]}}));
  await page.route(/\/api\/v42\/projects\/[^/]+\/algorithms\/a\/versions\/v\/deployments\?/, route => route.fulfill({json: {
    algorithm: {id: 'a', name: '算法 A'},
    version: {id: 'v', version_name: '版本 V1', model_name: 'best.pt', stored_path: '/isolated/best.pt',
              conversion_defaults: {training_precision: 'fp16', input_size: 640, input_height: 640,
                                    input_width: 640, input_size_source: 'fixture'}},
    items: [], page: 1, page_size: 20, total: 0, total_pages: 1, complete: true, unreadable_count: 0,
  }}));
  await page.route(/\/api\/v39\/projects\/[^/]+\/deploy\/resolve$/, route => {
    const body = route.request().postDataJSON();
    resolveBodies.push(body);
    return route.fulfill({json: {
      ready: true, status: 'convertible', allowed_precisions: ['fp16'],
      template: {id: 'cambricon', adapter: 'cambricon', implemented: true, advanced_fields: []},
      chip_options: [{id: 's4', name: 'MLU370', enabled: true, status: 'convertible',
                      status_label: '可转换', reason: ''}],
      params: {chip: 'mlu370', sdk_chip_code: 'mlu370', mlu_arch: 'mtp_372', precision: 'fp16',
               input_width: 640, input_height: 640, local_vendor_id: 'cam', local_chip_id: 's4'},
      parameter_sources: {precision: 'SDK/芯片约束', input_shape: 'fixture'},
      csc_capabilities: {modes: ['none'], presets: [], input_formats: []},
    }});
  });
  await page.evaluate(() => {
    state.algorithms = [{id: 'a', name: '算法 A', versions: [{
      id: 'v', version_name: '版本 V1', model_name: 'best.pt', stored_path: '/isolated/best.pt',
      conversion_defaults: {training_precision: 'fp16', input_size: 640, input_height: 640,
                            input_width: 640, input_size_source: 'fixture'},
    }]}];
    window.openNewConvert428('a', 'v');
  });
  const create = page.locator('.convert428-create');
  await expect(create).toBeVisible();
  const vendor = create.locator('label:has(input[name="conv428Target"][data-vendor-id="cam"])');
  await vendor.click();
  const chip = create.locator('#conv428Chip');
  await expect(chip.locator('option:not([value=""])')).toHaveCount(1);
  await expect(chip.locator('option:not([value=""])')).toHaveText(/^MLU370/);
  await expect(chip).toHaveValue('s4');
  await expect.poll(() => resolveBodies.length).toBeGreaterThan(0);
  expect(resolveBodies.at(-1)).toMatchObject({
    target: 'cambricon',
    params: {local_vendor_id: 'cam', local_chip_id: 's4'},
  });
  await expect(create.locator('#conv428InheritedHint')).toContainText('MLU370 系列');
  await expect(create.locator('#conv428InheritedHint')).toContainText('mtp_372');
  await expect(create.locator('#conv428ResourceStatus')).toContainText('MLU370-S4');
});
