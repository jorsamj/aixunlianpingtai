import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

const base = (epochs = 30) => ({
  epochs, imgsz: 640, workers: 12, precision: 'auto', amp: true, patience: 40,
  early_stopping_enabled: false, time: 1.5, optimizer: 'auto', lr0: 0.01,
  weight_decay: 0.0005, mosaic: 1, fliplr: 0.5, hsv_s: 0.7, degrees: 0,
});
const initialModes = () => ({
  quick: {first: base(), iteration: base(), resource: {strategy: 'auto', profile: 'performance'}},
  full: {first: base(), iteration: base(), resource: {strategy: 'auto', profile: 'performance'}},
  complex: {first: base(), iteration: base(), resource: {strategy: 'auto', profile: 'performance'}},
});
const clone = (value: any) => JSON.parse(JSON.stringify(value));

async function mount(page: any) {
  await page.route('**/app/**', (route: any) => {
    const name = new URL(route.request().url()).pathname.slice('/app/'.length) || 'index.html';
    return route.fulfill({path: resolve('../static/vue-app', name), contentType: name.endsWith('.js') ? 'text/javascript' : name.endsWith('.css') ? 'text/css' : 'text/html'});
  });
  const state: any = {revision: '3', modes: initialModes(), gets: 0, puts: 0, putsBodies: [], onceGet: null, putHandler: null, getHandler: null};
  const config = () => ({schema_version: 2, revision: state.revision, updated_at: '2026-12-06T10:00:00Z', updated_by: '管理员', modes: clone(state.modes)});
  const succeeded = (route: any, body: any, status = 200) => {
    state.revision = String(Number(body.expected_revision) + 1);
    state.modes = clone(body.modes);
    return route.fulfill({status, json: {ok: true, config: config()}});
  };
  state.config = config;
  state.succeeded = succeeded;
  await page.route('**/api/**', async (route: any) => {
    const path = new URL(route.request().url()).pathname, method = route.request().method();
    if (path === '/api/auth/session') return route.fulfill({json: {authenticated: true, user: {username: '管理员'}}});
    if (path === '/api/projects') return route.fulfill({json: [{id: 'p', name: '隔离项目'}]});
    if (path === '/api/training-presets' && method === 'GET') {
      state.gets++;
      if (state.getHandler) return state.getHandler(route);
      if (state.onceGet) { const snapshot = state.onceGet; state.onceGet = null;
        return route.fulfill({json: {ok: true, can_edit: true, actor: '管理员', config: snapshot,
          defaults: {schema_version: 2, revision: 0, updated_at: '', updated_by: '', modes: initialModes()}}});
      }
      return route.fulfill({json: {ok: true, can_edit: true, actor: '管理员', config: config(),
        defaults: {schema_version: 2, revision: 0, updated_at: '', updated_by: '', modes: initialModes()}}});
    }
    if (path === '/api/training-presets' && method === 'PUT') {
      state.puts++;
      const body = route.request().postDataJSON();
      state.putsBodies.push(body);
      if (state.putHandler) return state.putHandler(route, body);
      return succeeded(route, body);
    }
    return route.fulfill({status: 404, json: {detail: `unexpected ${path}`}});
  });
  return state;
}

async function openQuick(page: any) {
  await page.goto('/app/#/projects/p/training-presets');
  await expect(page.getByText('版本 3', {exact: true})).toBeVisible();
  await page.getByRole('tab', {name: '快速训练', exact: true}).click();
}
function epochsInput(page: any) {
  const card = page.locator('[aria-label="快速训练 · 首次训练"]');
  return card.locator('.preset-field').filter({has: page.locator('span', {hasText: /^训练轮数 Epochs$/})}).locator('input');
}

test('P1-12 held PUT disables refresh/reset; late stale GET cannot overwrite saved revision4', async ({page}) => {
  const state = await mount(page);
  let release!: () => void;
  const gate = new Promise<void>(resolve => {release = resolve});
  state.putHandler = async (route: any, body: any) => {await gate; return state.succeeded(route, body)};
  await openQuick(page);
  const epochs = epochsInput(page);
  await epochs.fill('33'); await epochs.blur();
  await expect(page.getByText('有未保存的修改')).toBeVisible();
  const refresh = page.getByRole('button', {name: '刷新', exact: true});
  const reset = page.getByRole('button', {name: '恢复平台默认值', exact: true});
  const save = page.getByRole('button', {name: '保存训练策略', exact: true});
  await save.click();
  await expect.poll(() => state.puts).toBe(1);
  await expect(page.getByText('版本 3', {exact: true})).toBeVisible();
  await expect(refresh).toBeDisabled();
  await expect(reset).toBeDisabled();
  await expect(save).toBeDisabled();
  await expect(epochs).toBeDisabled();
  expect(state.gets).toBe(1);
  expect(state.putsBodies[0].expected_revision).toBe(3);
  expect(state.putsBodies[0].modes.quick.first.epochs).toBe(33);
  release();
  await expect(page.getByText('版本 4', {exact: true})).toBeVisible();
  await expect(page.getByText(/版本 4 · 训练策略已保存；新创建的任务将使用该版本。/)).toBeVisible();
  await expect(epochs).toHaveValue('33');
  await expect(epochs).toBeEnabled();
  await expect(refresh).toBeEnabled();
  await expect(reset).toBeEnabled();
  // An older in-flight/server snapshot returning revision3 must not replace
  // the just-saved rev4 draft or steal edit permission.
  state.onceGet = {schema_version: 2, revision: '3', updated_at: '', updated_by: '', modes: initialModes()};
  await refresh.click();
  await expect.poll(() => state.gets).toBe(2);
  await expect(page.getByText('版本 4', {exact: true})).toBeVisible();
  await expect(epochs).toHaveValue('33');
  await expect(reset).toBeEnabled();
  await expect(page.getByText(/版本 4 · 训练策略已保存/)).toBeVisible();
  expect(state.puts).toBe(1);
});

test('P1-12 ordinary refresh confirms before discarding dirty draft and keeps it on cancel', async ({page}) => {
  const state = await mount(page);
  await openQuick(page);
  const epochs = epochsInput(page);
  await epochs.fill('44'); await epochs.blur();
  const refresh = page.getByRole('button', {name: '刷新', exact: true});
  page.once('dialog', async dialog => {expect(dialog.type()).toBe('confirm'); await dialog.dismiss()});
  await refresh.click();
  await expect(epochs).toHaveValue('44');
  await expect(page.getByText('有未保存的修改')).toBeVisible();
  expect(state.gets).toBe(1);
  page.once('dialog', async dialog => {expect(dialog.type()).toBe('confirm'); await dialog.accept()});
  await refresh.click();
  await expect.poll(() => state.gets).toBe(2);
  await expect(epochs).toHaveValue('30');
  await expect(page.getByText('有未保存的修改')).toHaveCount(0);
});

test('P1-12 save 403 removes write capability without reporting success', async ({page}) => {
  const state = await mount(page);
  state.putHandler = (route: any) => route.fulfill({status: 403, json: {detail: '无权修改全局训练策略'}});
  await openQuick(page);
  const epochs = epochsInput(page);
  await epochs.fill('31'); await epochs.blur();
  await page.getByRole('button', {name: '保存训练策略', exact: true}).click();
  await expect(page.getByRole('alert').filter({hasText: '当前账号没有训练策略配置权限'})).toBeVisible();
  await expect(page.getByText('当前账号可查看全局策略，个人训练参数在创建任务中配置', {exact: true})).toBeVisible();
  await expect(epochs).toBeDisabled();
  await expect(page.getByRole('button', {name: '保存训练策略', exact: true})).toBeDisabled();
  await expect(page.getByRole('button', {name: '恢复平台默认值', exact: true})).toBeDisabled();
  await expect(page.getByText(/训练策略已保存/)).toHaveCount(0);
  await expect(page.getByText('版本 3', {exact: true})).toBeVisible();
  expect(state.puts).toBe(1);
});

test('P1-12 failed refresh after an editable load cannot retain old administrator write capability', async ({page}) => {
  const state = await mount(page);
  await openQuick(page);
  const epochs = epochsInput(page);
  await expect(epochs).toBeEnabled();
  await expect(page.getByText('管理员：可维护全局策略', {exact: true}).first()).toBeVisible();
  state.getHandler = (route: any) => route.fulfill({status: 503, json: {detail: '策略读取暂不可用'}});
  await page.getByRole('button', {name: '刷新', exact: true}).click();
  await expect(page.getByRole('alert').filter({hasText: '策略读取暂不可用'})).toBeVisible();
  await expect(page.getByText('配置权限待核验', {exact: true}).first()).toBeVisible();
  await expect(page.getByText('管理员：可维护全局策略', {exact: true})).toHaveCount(0);
  await expect(epochs).toBeDisabled();
  await expect(page.getByRole('button', {name: '保存训练策略', exact: true})).toBeDisabled();
  await expect(page.getByRole('button', {name: '恢复平台默认值', exact: true})).toBeDisabled();
  expect(state.puts).toBe(0); expect(state.gets).toBe(2);
  state.getHandler = null;
  await page.getByRole('button', {name: '刷新', exact: true}).click();
  await expect(page.getByText('管理员：可维护全局策略', {exact: true}).first()).toBeVisible();
  await expect(epochs).toBeEnabled();
  expect(state.gets).toBe(3);
});

test('P1-12 save 409 requires reload and blocks stale expected_revision until another admin revision is loaded', async ({page}) => {
  const state = await mount(page);
  state.putHandler = (route: any) => route.fulfill({status: 409, json: {detail: '训练策略已被其他管理员修改，请刷新后重试'}});
  await openQuick(page);
  const epochs = epochsInput(page);
  await epochs.fill('33'); await epochs.blur();
  const save = page.getByRole('button', {name: '保存训练策略', exact: true});
  await save.click();
  await expect(page.getByRole('alert').filter({hasText: '训练策略已被其他管理员修改，请重新读取后再保存。'})).toBeVisible();
  await expect(page.getByText(/已被其他管理员修改，请刷新后重试/)).toBeVisible();
  await expect(page.getByRole('button', {name: '重新读取', exact: true})).toBeVisible();
  await expect(save).toBeDisabled();
  await expect(page.getByRole('button', {name: '恢复平台默认值', exact: true})).toBeDisabled();
  await expect(epochs).toHaveValue('33');
  expect(state.puts).toBe(1);
  expect(state.putsBodies[0].expected_revision).toBe(3);
  // External administrator committed rev4. Reload must fetch that version.
  const latest = initialModes(); latest.quick.first.epochs = 55;
  state.revision = '4'; state.modes = clone(latest);
  page.once('dialog', async dialog => {expect(dialog.type()).toBe('confirm'); await dialog.accept()});
  await page.getByRole('button', {name: '重新读取', exact: true}).click();
  await expect(page.getByText('版本 4', {exact: true})).toBeVisible();
  await expect(epochs).toHaveValue('55');
  await expect(page.getByRole('alert').filter({hasText: '训练策略已被其他管理员修改，请重新读取后再保存。'})).toHaveCount(0);
  await epochs.fill('66'); await epochs.blur();
  state.putHandler = null;
  await save.click();
  await expect(page.getByText('版本 5', {exact: true})).toBeVisible();
  expect(state.puts).toBe(2);
  expect(state.putsBodies.map((body: any) => body.expected_revision)).toEqual([3, 4]);
  await expect(page.getByText(/版本 5 · 训练策略已保存/)).toBeVisible();
});

for (const failure of ['503', 'network'] as const) {
  test(`P1-12 ${failure} save is unknown, freezes writes and requires refresh before using revision4`, async ({page}) => {
    const state = await mount(page);
    state.putHandler = (route: any, body: any) => {
      if (state.puts === 1) {
        // The mutation may have committed even though its response is unavailable.
        state.revision = String(Number(body.expected_revision) + 1); state.modes = clone(body.modes);
        return failure === 'network' ? route.abort('failed') : route.fulfill({status: 503, json: {detail: '策略保存服务暂不可用'}});
      }
      return state.succeeded(route, body);
    };
    await openQuick(page);
    const epochs = epochsInput(page);
    await epochs.fill('33'); await epochs.blur();
    const refresh = page.getByRole('button', {name: '刷新', exact: true});
    const reset = page.getByRole('button', {name: '恢复平台默认值', exact: true});
    const save = page.getByRole('button', {name: '保存训练策略', exact: true});
    await save.click();
    await expect(page.getByRole('alert').filter({hasText: '保存结果尚未确认；请重新读取当前版本后再决定是否保存。'})).toBeVisible();
    await expect(page.getByRole('alert').filter({hasText: /^保存结果待核验：/})).toBeVisible();
    await expect(save).toBeDisabled();
    await expect(reset).toBeDisabled();
    await expect(epochs).toBeDisabled();
    await expect(refresh).toBeEnabled();
    await expect(page.getByText(/训练策略已保存/)).toHaveCount(0);
  await expect(page.getByText('版本 3', {exact: true})).toBeVisible();
    expect(state.puts).toBe(1); expect(state.putsBodies[0].expected_revision).toBe(3);
    page.once('dialog', async dialog => {expect(dialog.type()).toBe('confirm'); await dialog.accept()});
    await refresh.click();
  await expect(page.getByText('版本 4', {exact: true})).toBeVisible();
    await expect(epochs).toHaveValue('33'); await expect(epochs).toBeEnabled();
    await expect(page.getByRole('alert').filter({hasText: '保存结果尚未确认；请重新读取当前版本后再决定是否保存。'})).toHaveCount(0);
    await expect(save).toBeDisabled(); // draft now matches the refreshed saved value
    await epochs.fill('34'); await epochs.blur();
    await save.click();
  await expect(page.getByText('版本 5', {exact: true})).toBeVisible();
    expect(state.puts).toBe(2); expect(state.putsBodies[1].expected_revision).toBe(4);
  });
}
