import {chromium,test,expect} from '@playwright/test';
import {execFileSync,spawn} from 'node:child_process';
import {mkdtempSync,writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createServer} from 'node:net';

import {zipFixtureImage} from './helpers/uppy-zip.mjs';

function reviewScene(index) {
  return execFileSync('python', ['-c', `
from PIL import Image, ImageDraw
import sys
index = int(sys.argv[1])
image = Image.new('RGB', (640, 400), '#525e65')
draw = ImageDraw.Draw(image)
draw.rectangle((0, 245, 640, 400), fill='#8c8b80')
for x in (22, 178, 345, 510):
    draw.rectangle((x, 34, x + 120, 237), fill='#323d44', outline='#a8b3be', width=5)
    for y in (103, 165, 226):
        draw.line((x, y, x + 120, y), fill='#b29f76', width=6)
        draw.rectangle((x + 7, y - 43, x + 58, y - 4), fill='#977854')
        draw.rectangle((x + 63, y - 48, x + 114, y - 4), fill='#b4976f')
x = 254 + 68 * index
draw.rounded_rectangle((x, 176, x + 115, 267), radius=8, fill='#d8a042')
draw.rectangle((x + 12, 181, x + 54, 224), fill='#768a93')
draw.rectangle((x + 92, 152, x + 101, 275), fill='#293135')
draw.ellipse((x + 4, 246, x + 40, 282), fill='#252b2f')
draw.ellipse((x + 69, 246, x + 105, 282), fill='#252b2f')
draw.line((187, 253, 96, 400), fill='#e8cf82', width=5)
draw.line((468, 253, 573, 400), fill='#e8cf82', width=5)
image.save(sys.stdout.buffer, format='JPEG', quality=87)
`, String(index)]);
}

function freePort() {
  return new Promise(resolve => {
    const socket = createServer();
    socket.listen(0, '127.0.0.1', () => {
      const {port} = socket.address();
      socket.close(() => resolve(port));
    });
  });
}
function crc32(buffer) {
  let table = crc32.table;
  if (!table) {
    table = crc32.table = [];
    for (let n = 0; n < 256; n += 1) {
      let c = n;
      for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
      table[n] = c >>> 0;
    }
  }
  let crc = 0xffffffff;
  for (const byte of buffer) crc = table[(crc ^ byte) & 0xff] ^ (crc >>> 8);
  return (crc ^ 0xffffffff) >>> 0;
}
function storedZip(entries) {
  const locals = [], centrals = [];
  let offset = 0;
  for (const entry of entries) {
    const name = Buffer.from(entry.name, 'utf8');
    const data = Buffer.isBuffer(entry.buffer) ? entry.buffer : Buffer.from(entry.buffer, 'utf8');
    const crc = crc32(data);
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0); local.writeUInt16LE(20, 4);
    local.writeUInt32LE(crc, 14); local.writeUInt32LE(data.length, 18);
    local.writeUInt32LE(data.length, 22); local.writeUInt16LE(name.length, 26);
    locals.push(local, name, data);
    const central = Buffer.alloc(46);
    central.writeUInt32LE(0x02014b50, 0); central.writeUInt16LE(20, 4); central.writeUInt16LE(20, 6);
    central.writeUInt32LE(crc, 16); central.writeUInt32LE(data.length, 20);
    central.writeUInt32LE(data.length, 24); central.writeUInt16LE(name.length, 28);
    central.writeUInt32LE(offset, 42);
    centrals.push(central, name);
    offset += local.length + name.length + data.length;
  }
  const centralBuffer = Buffer.concat(centrals);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0); end.writeUInt16LE(entries.length, 8);
  end.writeUInt16LE(entries.length, 10); end.writeUInt32LE(centralBuffer.length, 12);
  end.writeUInt32LE(offset, 16);
  return Buffer.concat([...locals, centralBuffer, end]);
}
async function startIsolated(env) {
  const port = await freePort();
  const origin = `http://127.0.0.1:${port}`;
  const child = spawn('python', ['-m', 'uvicorn', 'app:app', '--host', '127.0.0.1',
    '--port', String(port), '--log-level', 'info'], {env, stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true});
  await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('isolated server startup timeout')), 40000);
    child.once('exit', code => { clearTimeout(timer); reject(new Error(`isolated server exited ${code}`)); });
    const onData = chunk => { if (String(chunk).includes('Uvicorn running on')) { clearTimeout(timer); resolve(); } };
    child.stdout.on('data', onData);
    child.stderr.on('data', onData);
  });
  const worker = spawn('python', ['task_worker.py', '--data-dir', env.MC_TRAIN_DATA_DIR, '--roles', 'storage', '--worker-id', `browser-storage-${process.pid}-${port}`], {env, stdio: 'ignore', windowsHide: true});
  child.worker = worker;
  return {origin, child};
}
async function openZip(page, origin, projectId) {
  await page.goto(`${origin}/app/#/projects/${projectId}/materials/zip`);
  await expect(page.getByRole('button',{name:'选择文件',exact:true})).toBeEnabled({timeout: 45000});
}
async function choose(page, zips) {
  await page.locator('input[aria-label="选择 ZIP 文件"]').setInputFiles(zips);
  const upload = page.getByRole('button',{name:'上传待传文件',exact:true});
  await expect(upload).toBeVisible({timeout: 15000});
  await upload.click();
}

test('ZIP partial label creation preserves the first label and reconciles the original missing acknowledgement', async ({page,request})=>{
  const data=mkdtempSync(join(tmpdir(),'xjalgo-zip-label-partial-'));
  const env={...process.env,MC_TRAIN_DATA_DIR:data,MC_PLATFORM_VERSION:'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS:'1',YOLO_CONFIG_DIR:join(data,'ultralytics')};
  const {origin,child}=await startIsolated(env);
  try{
    const projectResponse=await request.post(origin+'/api/projects',{data:{name:'正式标签部分登记隔离',labels:[{code:'existing',display_name:'现有标签'}]}});
    expect(projectResponse.ok()).toBe(true);
    const project=(await projectResponse.json()).id;
    const archive=storedZip([
      {name:'images/train/paired.jpg',buffer:reviewScene(0)},
      {name:'labels/train/paired.txt',buffer:'0 0.4 0.5 0.3 0.3\n1 0.8 0.5 0.2 0.2\n'},
      {name:'data.yaml',buffer:'train: images/train\nnames: [audit_a, audit_b]\n'},
    ]);
    await openZip(page,origin,project);
    await choose(page,[{name:'partial-labels.zip',mimeType:'application/zip',buffer:archive}]);
    const review=page.locator('.zip-label-confirm[data-review-key]');
    await expect(review).toBeVisible();
    const id=await review.getAttribute('data-review-key');
    const job=`${origin}/api/v19/projects/${project}/import/jobs/${id}`;
    const row=code=>review.locator(`[data-source-name="${code}"]`);
    for(const code of ['audit_a','audit_b']){
      const trigger=row(code).getByRole('button',{name:'更多操作'});
      await trigger.click();
      await expect(trigger).toHaveAttribute('aria-expanded','true');
      const popup=await trigger.getAttribute('aria-controls');
      await page.locator(`[id="${popup}"]`).getByRole('menuitem',{name:'使用原标签',exact:true}).click();
      await expect(trigger).toHaveAttribute('aria-expanded','false');
      await expect(row(code).getByText(`确认导入时将新建 ${code}`,{exact:true})).toHaveCount(1);
    }
    const writes=[];
    const labels=`${origin}/api/projects/${project}/labels`;
    await page.route(labels,route=>{
      if(route.request().method()!=='POST')return route.continue();
      const code=route.request().postDataJSON().label;
      writes.push(code);
      return code==='audit_b'?route.abort('failed'):route.continue();
    });
    const consent=page.getByRole('dialog',{name:'正式创建标签',exact:true});
    const confirmNames=async()=>{
      await page.getByRole('button',{name:'核对导入范围',exact:true}).click();
      await consent.getByRole('button',{name:'创建标签',exact:true}).click();
      await expect(review.getByRole('alert').filter({hasText:'标签 audit_b 的登记结果待核验'})).toBeVisible();
    };
    await confirmNames();
    expect(writes).toEqual(['audit_a','audit_b']);
    const catalog=await (await request.get(`${origin}/api/v12/projects/${project}/labels`)).json();
    expect(catalog.items.map(item=>item.code).sort()).toEqual(['audit_a','existing']);
    await confirmNames();
    expect(writes).toEqual(['audit_a','audit_b']);
    expect((await (await request.get(job)).json()).status).toBe('selecting');
    await row('audit_b').getByRole('combobox',{name:'匹配平台标签'}).click();
    await page.getByRole('option',{name:/^(existing|现有标签)$/}).click();
    await page.getByRole('button',{name:'核对导入范围',exact:true}).click();
    await page.locator('[data-zip-confirm-button]').click();
    await expect.poll(async()=>(await (await request.get(job)).json()).status).toBe('done');
    expect(writes).toEqual(['audit_a','audit_b']);
    const materials=await (await request.get(`${origin}/api/v61/projects/${project}/materials`)).json();
    expect(materials.total).toBe(1);
    const gt=await (await request.get(`${origin}/api/projects/${project}/annotations/${materials.items[0].id}?reader_view=true`)).json();
    expect(gt.annotation.boxes.map(box=>box.label).sort()).toEqual(['audit_a','existing']);
  }finally{child.kill(); child.worker?.kill()}
});

test('annotated ZIP maps two original classes and preserves real boxes and labels', async ({page, request}) => {
  test.setTimeout(240_000);
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-zip-annotated-'));
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const {origin, child} = await startIsolated(env);
  try {
    const project = await (await request.post(origin + '/api/projects', {
      data: {name: 'ZIP 两类别映射', labels: [{code: 'fire', display_name: '明火'},
        {code: 'smoke', display_name: '烟雾'}]},
    })).json();
    const archive = storedZip([
      {name: 'images/a.jpg', buffer: zipFixtureImage('a')},
      {name: 'labels/a.txt', buffer: '0 0.5 0.5 0.4 0.6\n1 0.25 0.25 0.2 0.2\n'},
      {name: 'images/b.jpg', buffer: zipFixtureImage('b')},
      {name: 'labels/b.txt', buffer: '1 0.3 0.3 0.2 0.2\n'},
      {name: 'classes.txt', buffer: 'fire\nvehicle\n'},
    ]);
    await openZip(page, origin, project.id);
    await choose(page, [{name: 'annotated.zip', mimeType: 'application/zip', buffer: archive}]);
    const modal = page.locator('#native-zip-modal-root');
    await expect(modal.locator('.zip-label-confirm')).toBeVisible({timeout: 90000});
    await expect(modal.locator('[data-zip-class]')).toHaveCount(2);
    const vehicle = modal.locator('[data-zip-class]').filter({hasText: 'vehicle'});
    await vehicle.getByRole('combobox',{name:'匹配平台标签'}).click();
    const smoke=page.getByRole('option',{name:/^(smoke|烟雾)$/});
    await expect(smoke).toBeVisible();
    await smoke.click();
    await expect(vehicle.getByRole('combobox',{name:'原始类别用途'})).toHaveValue('positive');
    const review = modal.locator('[data-review-key]');
    const originalJobId = await review.getAttribute('data-review-key');
    await modal.getByRole('button',{name:'关闭窗口',exact:true}).click();
    await page.evaluate(()=>window.ZipImportRuntime.reconcile('test-dismissed'));
    await expect(review).toHaveCount(0);
    await page.getByRole('row').filter({hasText:'annotated.zip'}).getByRole('button',{name:'确认标签与用途'}).click();
    await expect(review).toHaveAttribute('data-review-key',originalJobId);
    await expect(vehicle.locator('[data-zip-target]')).toContainText(/smoke|烟雾/);

    await modal.getByRole('button',{name:'核对导入范围',exact:true}).click();
    const confirm = modal.locator('[data-zip-confirm-button]');
    await expect(confirm).toBeEnabled({timeout: 15000});
    await confirm.click();

    await expect.poll(async () => {
      const result = await (await request.get(
        `${origin}/api/v19/projects/${project.id}/import/jobs`)).json();
      return result.items?.every(job => job.status === 'done') && result.items?.length === 1;
    }, {timeout: 120000}).toBe(true);
    const jobs = await (await request.get(
      `${origin}/api/v19/projects/${project.id}/import/jobs`)).json();
    expect(jobs.items[0].report.imported_images).toBe(2);
    expect(jobs.items[0].report.boxes).toBe(3);

    const list = await (await request.get(
      `${origin}/api/v61/projects/${project.id}/materials?reader_view=true&page=1&page_size=48`)).json();
    expect(list.total).toBe(2);
    const labels = [];
    let boxes = 0;
    for (const row of list.items) {
      const detail = await (await request.get(
        `${origin}/api/projects/${project.id}/annotations/${row.id}?reader_view=true`)).json();
      for (const box of detail.annotation?.boxes || []) {
        boxes += 1;
        if (box.label) labels.push(String(box.label));
      }
    }
    expect(boxes).toBe(3);
    expect(new Set(labels)).toEqual(new Set(['fire', 'smoke']));
    const projectDetail = await (await request.get(`${origin}/api/projects/${project.id}`)).json();
    expect(projectDetail.project.labels.map(label => String(label.code || label)).sort())
      .toEqual(['fire', 'smoke']);
  } finally { child.kill(); child.worker?.kill(); }
});

test('ZIP label pager, search and staged creation work before mixed-purpose import', async ({request},info) => {
  const data = mkdtempSync(join(tmpdir(),'xjalgo-zip-review-audit-'));
  const env = {...process.env,MC_TRAIN_DATA_DIR:data,MC_PLATFORM_VERSION:'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS:'1',YOLO_CONFIG_DIR:join(data,'ultralytics')};
  const {origin,child}=await startIsolated(env);
  let context;
  try {
    context=await chromium.launchPersistentContext(join(data,'chrome-pc-zoom'),{
      channel:'chrome',viewport:{width:1280,height:720},
    });
    const page=context.pages()[0]||await context.newPage();
    const codes=Array.from({length:11},(_,i)=>`object_${i}`);
    const project=(await (await request.post(origin+'/api/projects',{data:{
      name:'ZIP 映射审计',labels:codes.map(code=>({code,display_name:code})),
    }})).json());
    const archive=storedZip([
      {name:'images/train/detection.jpg',buffer:reviewScene(0)},
      {name:'labels/train/detection.txt',buffer:codes.map((_,i)=>`${i} 0.5 0.5 0.2 0.2`).join('\n')},
      {name:'images/test/unlabeled.jpg',buffer:reviewScene(1)},
      {name:'labels/test/unlabeled.txt',buffer:''},
      {name:'images/train/missing.jpg',buffer:reviewScene(2)},
      {name:'classes.txt',buffer:codes.join('\n')},
    ]);
    await openZip(page,origin,project.id);
    await choose(page,[{name:'mixed-review.zip',mimeType:'application/zip',buffer:archive}]);
    const review=page.locator('#native-zip-modal-root [data-review-key]');
    await expect(review).toBeVisible({timeout:30000});
    await expect(page.getByRole('dialog',{name:'原图与标注'})).toHaveCount(0);
    await review.locator('[data-zip-class]').first().getByRole('button',{name:'查看样本'}).click();
    const preview=page.getByRole('dialog',{name:'原图与标注'});
    await expect(preview.getByRole('img',{name:'detection.jpg',exact:true})).toHaveJSProperty('naturalWidth',640);
    await expect(preview.locator('.review-samples i').first()).toBeVisible();
    await page.setViewportSize({width:1280,height:720});
    await page.screenshot({path:info.outputPath('zip-sample-1280x720.png'),animations:'disabled'});
    await page.keyboard.press('Escape');
    await expect(preview).toBeHidden();
    const pager=review.getByRole('navigation',{name:'ZIP 外部标签映射分页'});
    await pager.getByRole('combobox',{name:'每页条数'}).selectOption('10');
    await expect(review.locator('[data-zip-class]')).toHaveCount(10);
    const selectPage=review.getByRole('checkbox',{name:'全选本页类别'});
    await selectPage.check();
    await expect(review.locator('[aria-label="批量操作"]')).toContainText('已选 10 项');
    await review.getByRole('checkbox',{name:'批量选择'}).first().uncheck();
    await expect(selectPage).toHaveJSProperty('indeterminate',true);
    await pager.getByRole('button',{name:'下一页'}).click();
    await expect(review.locator('[data-zip-class]')).toHaveCount(1);
    await expect(selectPage).not.toBeChecked();
    await expect(review.locator('[aria-label="批量操作"]')).toContainText('已选 9 项');
    await review.getByRole('button',{name:'清除选择'}).click();
    await review.getByRole('textbox',{name:'搜索原始标签'}).fill('object_10');
    await review.getByRole('button',{name:'搜索',exact:true}).click();
    const target=review.locator('[data-source-name="object_10"]');
    await expect(target).toBeVisible();
    await target.getByRole('button',{name:'更多操作'}).click();
    await page.getByRole('menuitem',{name:'新建平台标签',exact:true}).click();
    const newLabel=page.getByRole('dialog',{name:'新建平台标签'});
    await newLabel.getByRole('textbox',{name:'英文标签编码'}).fill('audit_new');
    await newLabel.getByRole('button',{name:'加入待创建'}).click();
    await expect(review.getByRole('status').filter({hasText:'确认导入时将新建'})).toContainText('audit_new');
    const readLabels=async()=> (await (await request.get(origin+'/api/projects/'+project.id)).json()).project.labels;
    expect((await readLabels()).map(label=>label.code||label)).not.toContain('audit_new');

    await review.getByRole('textbox',{name:'搜索原始标签'}).fill('object_0');
    await review.getByRole('button',{name:'搜索',exact:true}).click();
    const negative=review.locator('[data-source-name="object_0"]');
    await negative.getByRole('checkbox',{name:'批量选择'}).check();
    await review.getByRole('button',{name:'批量用途',exact:true}).click();
    await page.getByRole('menuitem',{name:'将选中项设为负样本',exact:true}).click();
    await expect(negative.locator('[data-zip-target]')).toHaveCount(0);
    await expect(page.getByRole('button',{name:'核对导入范围',exact:true})).toBeDisabled();
    await review.getByRole('button',{name:'定位待确认类别',exact:true}).click();
    await expect(review.locator('[data-zip-class]')).toHaveCount(1);
    await review.getByRole('button',{name:'显示全部类别',exact:true}).click();
    await negative.getByRole('button',{name:'更多操作'}).click();
    await page.getByRole('menuitem',{name:'新建负样本分类'}).click();
    const newCategory=page.getByRole('dialog',{name:'新建负样本分类'});
    const category='仓库照明遮挡与镜面反光的夜间巡检特殊素材分类';
    await newCategory.getByRole('textbox',{name:'新分类名称'}).fill(category);
    await newCategory.getByRole('button',{name:'保存分类'}).click();
    await expect(negative.locator('.negative-category-select')).toHaveAttribute('title',category);
    const groups=review.locator('[data-zip-unannotated-group]');
    await expect(groups.filter({hasText:'空 TXT'})).toHaveCount(1);
    await expect(groups.filter({hasText:'缺失 TXT'})).toHaveCount(1);
    await review.getByRole('textbox',{name:'搜索原始标签'}).fill('');
    await review.getByRole('button',{name:'搜索',exact:true}).click();
    const table=review.getByRole('table',{name:'ZIP 标签映射'});
    await expect(table.getByRole('columnheader')).toHaveCount(6);
    const dialogBody=page.locator('.zip-vue-review > .el-dialog__body');
    const aboveFooter=async locator=>await locator.evaluate(node=>{
      const body=node.closest('.el-dialog__body');
      return node.getBoundingClientRect().bottom<=body.getBoundingClientRect().bottom+1;
    });
    for(const [width,height] of [[1280,720],[1366,768],[1920,1080],[1440,900]]){
      await page.setViewportSize({width,height});
      await dialogBody.evaluate(node=>{node.scrollTop=0});
      await expect(page.getByRole('button',{name:'核对导入范围',exact:true})).toBeInViewport();
      await expect.poll(()=>aboveFooter(pager)).toBe(true);
      const sizing=await table.evaluate(element=>({
        rows:[...element.querySelectorAll('tbody tr')].map(row=>row.getBoundingClientRect().height),
        overflow:element.parentElement.scrollWidth-element.parentElement.clientWidth,
      }));
      expect(sizing.overflow).toBeLessThanOrEqual(1);
      expect(sizing.rows.every(row=>row>=48&&row<=56)).toBeTruthy();
      await page.screenshot({path:info.outputPath(`zip-mapping-${width}x${height}.png`),animations:'disabled'});
    }
    await page.setViewportSize({width:1280,height:720});
    const settings=await context.newPage();
    await settings.goto('chrome://settings/appearance',{waitUntil:'domcontentloaded'});
    for(const zoom of [1.25,1.5]){
      await settings.evaluate(value=>chrome.settingsPrivate.setDefaultZoom(value),zoom);
      await expect.poll(()=>page.evaluate(()=>devicePixelRatio)).toBe(zoom);
      await expect.poll(async()=>Math.abs(await page.evaluate(()=>innerWidth)-1280/zoom)).toBeLessThan(1);
      await dialogBody.evaluate(node=>{node.scrollTop=0});
      await expect(page.getByRole('button',{name:'核对导入范围',exact:true})).toBeInViewport();
      await expect(table.getByRole('columnheader',{name:'图片／框数量'})).toBeVisible();
      await expect.poll(()=>table.locator('tbody tr').nth(1).evaluate(row=>{
        const scroll=row.closest('.review-table-scroll');
        return row.getBoundingClientRect().bottom<=scroll.getBoundingClientRect().bottom+1;
      })).toBe(true);
      await expect.poll(()=>aboveFooter(pager)).toBe(true);
      await page.screenshot({path:info.outputPath(`zip-mapping-1280x720-zoom-${zoom*100}.png`),animations:'disabled'});
    }
    await settings.evaluate(()=>chrome.settingsPrivate.setDefaultZoom(1));
    await expect.poll(()=>page.evaluate(()=>devicePixelRatio)).toBe(1);
    await settings.close();
    await page.setViewportSize({width:1440,height:900});

    const id=await review.getAttribute('data-review-key');
    const jobUrl=`${origin}/api/v19/projects/${project.id}/import/jobs/${id}`;
    const unconfirmed=await(await request.get(jobUrl)).json();
    expect(unconfirmed.impact_required).toBe(true);
    expect((await request.post(jobUrl+'/start',{data:{source_scan_digest:unconfirmed.source_scan_digest,class_purposes:{}}})).status()).toBe(409);
    await review.getByRole('button',{name:'逐图用途',exact:true}).click();
    const images=page.getByRole('dialog',{name:'逐图用途',exact:true});
    const imagePath='images/train/missing.jpg';
    const scan=await(await request.get(jobUrl+'/impact-images')).json();
    expect((await request.get(jobUrl+'/impact-image-content',{params:{path:imagePath,scan_digest:'0'.repeat(64)}})).status()).toBe(409);
    expect((await request.get(jobUrl+'/impact-image-content',{params:{path:'unknown.jpg',scan_digest:scan.scan_digest}})).status()).toBe(404);
    await images.getByRole('button',{name:imagePath,exact:true}).click();
    const individual=page.getByRole('dialog',{name:'扫描原图',exact:true});
    await expect.poll(()=>individual.getByRole('img',{name:imagePath,exact:true}).evaluate(image=>image.naturalWidth)).toBeGreaterThan(100);
    await page.screenshot({path:info.outputPath('zip-scan-image-1440x900.png'),animations:'disabled'});
    await page.keyboard.press('Escape');
    await expect(individual).toBeHidden();
    await images.getByText('显示缩略图',{exact:true}).click();
    await expect(images.getByRole('checkbox',{name:'显示缩略图',exact:true})).toBeChecked();
    const thumbnail=images.getByRole('img',{name:imagePath,exact:true});
    await expect.poll(()=>thumbnail.evaluate(image=>image.naturalWidth)).toBeGreaterThan(100);
    await images.getByRole('combobox',{name:`逐图用途 ${imagePath}`,exact:true}).selectOption('negative');
    await images.getByRole('combobox',{name:`逐图分类 ${imagePath}`,exact:true}).click();
    await page.getByRole('option').filter({hasText:category}).click();
    await expect(images.getByRole('row').filter({hasText:imagePath})).toContainText('缺失 TXT');
    await images.getByText('仅本页已覆盖',{exact:true}).click();
    await expect(images.getByRole('checkbox',{name:'仅本页已覆盖',exact:true})).toBeChecked();
    await expect(images.getByRole('row')).toHaveCount(2);
    await page.screenshot({path:info.outputPath('zip-individual-purpose-1440x900.png'),animations:'disabled'});
    await images.getByText('仅本页已覆盖',{exact:true}).click();
    await images.getByRole('button',{name:'完成',exact:true}).click();
    await page.reload();
    await expect(page.getByRole('row').filter({hasText:'mixed-review.zip'})).toBeVisible();
    if(!await review.isVisible())await page.getByRole('row').filter({hasText:'mixed-review.zip'}).getByRole('button',{name:'确认标签与用途'}).click();
    await review.getByRole('button',{name:'逐图用途',exact:true}).click();
    await expect(images.getByRole('combobox',{name:`逐图用途 ${imagePath}`,exact:true})).toHaveValue('negative');
    await expect(images.getByRole('row').filter({hasText:imagePath})).toContainText(category);
    await images.getByRole('button',{name:'完成',exact:true}).click();
    await page.getByRole('button',{name:'核对导入范围',exact:true}).click();
    const authorize=page.getByRole('dialog',{name:'正式创建标签',exact:true});
    await expect(authorize).toContainText('audit_new');
    await expect.poll(async()=>(await authorize.locator('.el-message-box').boundingBox())?.width).toBeLessThanOrEqual(480);
    await page.screenshot({path:info.outputPath('zip-label-consent-1440x900.png'),animations:'disabled'});
    await authorize.getByRole('button',{name:'返回映射',exact:true}).click();
    expect((await readLabels()).map(label=>label.code||label)).not.toContain('audit_new');
    let labelWrites=0;
    const labelEndpoint=`${origin}/api/projects/${project.id}/labels`;
    await page.route(labelEndpoint,async route=>{
      if(route.request().method()!=='POST'||route.request().postDataJSON()?.label!=='audit_new')return route.continue();
      labelWrites++;
      const committed=await route.fetch();
      expect(committed.ok()).toBe(true);
      await route.abort('failed');
    });
    const previewResponse=page.waitForResponse(response=>response.url()===jobUrl+'/impact-preview');
    await page.getByRole('button',{name:'核对导入范围',exact:true}).click();
    await authorize.getByRole('button',{name:'创建标签',exact:true}).click();
    const previewResult=await previewResponse;
    expect(previewResult.ok()).toBe(true);
    expect(labelWrites).toBe(1);
    expect((await readLabels()).map(label=>label.code||label)).toContain('audit_new');
    const previewPacket=previewResult.request().postDataJSON();
    const proof=await previewResult.json();
    expect(proof.impact).toMatchObject({unique_images:3,importable_images:3,negative:1,positive:1,unclassified:1});
    expect((await request.post(jobUrl+'/start',{data:previewPacket})).status()).toBe(409);
    expect((await request.post(jobUrl+'/start',{data:{...previewPacket,impact_token:proof.impact_token,image_purposes:{}}})).status()).toBe(409);
    const confirm=page.locator('[data-zip-confirm-button]');
    await expect(confirm).toBeEnabled();
    // Confirmation itself has not been captured at true browser zoom yet.
    // Reuse the same live review, before any mutation, and only change the
    // browser's real default zoom while preserving the pending confirmation.
    const confirmZoomSettings=await context.newPage();
    await confirmZoomSettings.goto('chrome://settings/appearance',{waitUntil:'domcontentloaded'});
    const confirmZoomGeometry={};
    for(const zoom of [1.25,1.5]){
      await page.setViewportSize({width:1280,height:720});
      await confirmZoomSettings.evaluate(value=>chrome.settingsPrivate.setDefaultZoom(value),zoom);
      await expect.poll(()=>page.evaluate(()=>devicePixelRatio)).toBe(zoom);
      await expect.poll(async()=>Math.abs(await page.evaluate(()=>innerWidth)-1280/zoom)).toBeLessThan(1);
      await expect(confirm).toBeInViewport();
      const confirmBox=await confirm.boundingBox();
      const layout=await page.evaluate(()=>({width:innerWidth,height:innerHeight,dpr:devicePixelRatio,documentWidth:document.documentElement.scrollWidth}));
      expect(confirmBox).not.toBeNull();
      expect(confirmBox.x>=0&&confirmBox.y>=0&&confirmBox.x+confirmBox.width<=layout.width+1&&confirmBox.y+confirmBox.height<=layout.height+1).toBe(true);
      expect(layout.documentWidth).toBeLessThanOrEqual(layout.width+1);
      await expect(page.getByRole('dialog',{name:'ZIP 导入确认',exact:true})).toBeVisible();
      await expect(page.getByRole('button',{name:'返回映射',exact:true})).toBeInViewport();
      await page.screenshot({path:info.outputPath(`zip-confirm-1280x720-zoom-${zoom*100}.png`),animations:'disabled'});
      confirmZoomGeometry[String(zoom*100)]={layout,confirm:confirmBox};
    }
    writeFileSync(info.outputPath('zip-confirm-zoom-geometry.json'),JSON.stringify(confirmZoomGeometry,null,2));
    await confirmZoomSettings.evaluate(()=>chrome.settingsPrivate.setDefaultZoom(1));
    await expect.poll(()=>page.evaluate(()=>devicePixelRatio)).toBe(1);
    await confirmZoomSettings.close();
    await page.setViewportSize({width:1440,height:900});
    const changed=await request.post(`${origin}/api/v61/projects/${project.id}/negative-pool/categories`,{data:{name:'令旧签名失效的分类修订'}});
    expect(changed.ok()).toBe(true);
    const stale=page.waitForResponse(response=>response.url()===jobUrl+'/start');
    await confirm.click();
    expect((await stale).status()).toBe(409);
    await expect(review.getByRole('alert').filter({hasText:'正式影响预检已过期或依据变化'})).toBeVisible();
    const excluded = await request.post(jobUrl+'/impact-preview',{data:{...previewPacket,image_purposes:{
      ...previewPacket.image_purposes,'images/test/unlabeled.jpg':{purpose:'exclude',category_id:''},
    }}});
    expect(excluded.ok()).toBe(true);
    expect((await excluded.json()).impact).toMatchObject({excluded_paths:1,importable_images:2,unclassified:0});
    const refreshed=page.waitForResponse(response=>response.url()===jobUrl+'/impact-preview');
    await page.getByRole('button',{name:'核对导入范围',exact:true}).click();
    const nextProof=await (await refreshed).json();
    expect(nextProof.impact_token).not.toBe(proof.impact_token);
    await expect(review.getByLabel('正式影响预检')).toContainText('负样本1');
    await expect(review.getByRole('row').filter({hasText:'object_0'})).toContainText(category);
    for(const [width,height] of [[1280,720],[1366,768],[1440,900],[1920,1080]]){
      await page.setViewportSize({width,height});
      await expect(confirm).toBeInViewport();
      await page.screenshot({path:info.outputPath(`zip-confirm-${width}x${height}.png`),animations:'disabled'});
    }
    const peer=await context.newPage();
    await openZip(peer,origin,project.id);
    const peerReview=peer.locator('#native-zip-modal-root [data-review-key]');
    await expect(peer.getByRole('row').filter({hasText:'mixed-review.zip'})).toBeVisible();
    if(!await peerReview.isVisible())await peer.getByRole('row').filter({hasText:'mixed-review.zip'}).getByRole('button',{name:'确认标签与用途'}).click();
    await expect(peerReview).toHaveAttribute('data-review-key',id);
    await expect(peer.getByRole('dialog',{name:'ZIP 导入确认',exact:true}).getByRole('button',{name:'核对导入范围',exact:true})).toBeEnabled();
    let allowStart, posts=0, acceptedStatus;
    const gated=new Promise(resolve=>{allowStart=resolve});
    await context.route(jobUrl+'/start', async route=>{
      posts++;
      await gated;
      acceptedStatus=(await route.fetch()).status();
      await route.fulfill({status:429,json:{code:'OUTCOME_UNKNOWN',message:'隔离回执被中断'}});
    });
    try{
      await confirm.click();
      await expect.poll(()=>posts).toBe(1);
      const blocked=await peer.evaluate(async ({jobId,token})=>{
        try {await window.ZipImportRuntime.confirmLabels(jobId,{impactToken:token});return '';}
        catch(error){return error.message;}
      },{jobId:id,token:nextProof.impact_token});
      expect(blocked).toContain('原导入请求结果待核验');
      expect(posts).toBe(1);
    }finally{allowStart()}
    await expect.poll(()=>acceptedStatus).toBe(200);
    await expect(review.getByRole('alert').filter({hasText:'隔离回执被中断'})).toBeVisible();
    await peer.close();
    const job=async()=> (await (await request.get(`${origin}/api/v19/projects/${project.id}/import/jobs/${id}`)).json());
    await expect.poll(async()=>(await job()).status).toBe('done');
    expect((await job()).report).toMatchObject({imported_images:3,boxes:10});
    expect(posts).toBe(1);
    const list=await (await request.get(`${origin}/api/v61/projects/${project.id}/materials?reader_view=true&page=1&page_size=48`)).json();
    expect(list.items.map(item=>item.filename).sort()).toEqual(['detection.jpg','missing.jpg','unlabeled.jpg']);
    const pool=await (await request.get(`${origin}/api/v61/projects/${project.id}/negative-pool`)).json();
    expect(pool.items.map(item=>item.id)).toEqual([list.items.find(item=>item.filename==='missing.jpg').id]);
    expect(pool.items[0].negative_pool.categories.map(row=>row.name)).toEqual([category]);
    const replay=await request.post(jobUrl+'/start',{data:{...previewPacket,impact_token:nextProof.impact_token}});
    expect(replay.ok()).toBe(true);
    expect((await replay.json()).id).toBe(id);
    expect((await readLabels()).map(label=>label.code||label)).toContain('audit_new');
  } finally { await context?.close();child.kill(); child.worker?.kill(); }
});

test('a paused ZIP reopened in a new page resumes the original upload id', async ({page, request}) => {
  test.setTimeout(240_000);
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-zip-reopen-'));
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const {origin, child} = await startIsolated(env);
  try {
    const project = await (await request.post(origin + '/api/projects', {
      data: {name: 'ZIP 重开续传', labels: [{code: 'fire', display_name: '明火'}]},
    })).json();
    const sessionIds = [];
    page.on('response', async response => {
      const url = new URL(response.url());
      if (response.request().method() === 'POST' && url.pathname.endsWith('/datasets/default/import/uploads')) {
        try { const body = await response.json(); if (body.upload_id) sessionIds.push(String(body.upload_id)); }
        catch { /* navigated */ }
      }
    });
    await page.route('**/import/uploads/*/parts/*', async route => {
      await new Promise(resolve => setTimeout(resolve, 900));
      return route.continue();
    });
    const archive = storedZip([
      {name: 'images/reopen.jpg', buffer: zipFixtureImage('reopen')},
      {name: 'padding.bin', buffer: Buffer.alloc(1024 * 1024, 7)},
    ]);
    await page.route('**/resume-fixture.zip', route => route.fulfill({
      contentType: 'application/zip', body: archive,
    }));
    const fixedLastModified = 1700000000000;
    await openZip(page, origin, project.id);
    await page.locator('input[aria-label="选择 ZIP 文件"]').evaluate(async (input, args) => {
      const response = await fetch(args.url);
      const blob = await response.blob();
      const file = new File([blob], args.name, {type: 'application/zip', lastModified: args.lastModified});
      const transfer = new DataTransfer();
      transfer.items.add(file);
      input.files = transfer.files;
      input.dispatchEvent(new Event('change', {bubbles: true}));
    }, {url: `${origin}/resume-fixture.zip`, name: 'reopen.zip', lastModified: fixedLastModified});
    const startUpload = page.getByRole('button',{name:'上传待传文件',exact:true});
    await expect(startUpload).toBeVisible({timeout: 15000});
    await startUpload.click();
    const reopenFile = page.locator('.zip-file').filter({hasText:'reopen.zip'});
    await reopenFile.getByRole('button',{name:'暂停上传',exact:true}).click();
    await expect(reopenFile.getByRole('button',{name:'恢复上传',exact:true})).toBeVisible({timeout: 60000});

    await page.route('**/resume-fixture.zip', route => route.fulfill({
      contentType: 'application/zip', body: archive,
    }));
    await page.goto(`${origin}/app/?reopen-paused=1#/projects/${project.id}/materials/zip`);
    const row = page.getByRole('row').filter({hasText: 'reopen.zip'});
    await expect(row).toContainText('已暂停', {timeout: 45000});
    const lastModified = fixedLastModified;
    await row.locator('.zip-resume input[type=file]').evaluate(async (input, args) => {
      const response = await fetch(args.url);
      const blob = await response.blob();
      const file = new File([blob], args.name, {type: 'application/zip', lastModified: args.lastModified});
      const transfer = new DataTransfer();
      transfer.items.add(file);
      input.files = transfer.files;
      input.dispatchEvent(new Event('change', {bubbles: true}));
    }, {url: `${origin}/resume-fixture.zip`, name: 'reopen.zip', lastModified});
    const modal = page.locator('#native-zip-modal-root');
    const confirm = modal.locator('[data-zip-confirm-button]');
    await expect(modal.getByRole('dialog')).toBeVisible({timeout: 120000});
    await expect(modal.getByRole('combobox',{name:'无标注图片用途'}).first()).toHaveValue('unclassified');
    await modal.getByRole('button',{name:'核对导入范围',exact:true}).click();
    await confirm.click();
    await expect.poll(async () => {
      const result = await (await request.get(
        `${origin}/api/v19/projects/${project.id}/import/jobs`)).json();
      return {count: result.items?.length || 0,
        done: result.items?.filter(job => job.status === 'done').length || 0};
    }, {timeout: 180000}).toEqual({count: 1, done: 1});
    expect(new Set(sessionIds).size).toBe(1);
  } finally { child.kill(); child.worker?.kill(); }
});

test('a paused ZIP resumes the original upload session without a second import job', async ({page, request}) => {
  test.setTimeout(240_000);
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-zip-pause-'));
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const {origin, child} = await startIsolated(env);
  try {
    const project = await (await request.post(origin + '/api/projects', {
      data: {name: 'ZIP 暂停续传', labels: [{code: 'fire', display_name: '明火'}]},
    })).json();
    const sessionIds = [];
    page.on('response', async response => {
      const url = new URL(response.url());
      if (response.request().method() === 'POST' && url.pathname.endsWith('/datasets/default/import/uploads')) {
        try { const body = await response.json(); if (body.upload_id) sessionIds.push(String(body.upload_id)); }
        catch { /* response was navigated away */ }
      }
    });
    let releasePause;
    const pauseGate=new Promise(resolve=>{releasePause=resolve});
    await page.route('**/import/uploads/*/pause',async route=>{await pauseGate;await route.continue()});
    await page.route('**/import/uploads/*/parts/*',async route=>{
      await new Promise(resolve=>setTimeout(resolve,1600));
      await route.continue().catch(()=>{});
    });
    const archive = storedZip([
      {name: 'images/pause.jpg', buffer: zipFixtureImage('pause')},
      {name: 'padding.bin', buffer: Buffer.alloc(1024 * 1024, 7)},
    ]);
    await openZip(page, origin, project.id);
    await choose(page, [{name: 'pause.zip', mimeType: 'application/zip', buffer: archive}]);
    const file = page.locator('.zip-file').filter({hasText:'pause.zip'});
    const uploadRow=page.getByRole('row').filter({hasText:'pause.zip'});
    await expect(uploadRow).toContainText('正在上传');
    await file.getByRole('button',{name:'暂停上传',exact:true}).click();
    await expect(file.getByText('正在核验暂停')).toBeVisible();
    await expect(uploadRow).toContainText('暂停待确认');
    const beforePause=await (await request.get(`${origin}/api/v19/projects/${project.id}/import/jobs`)).json();
    expect(beforePause.items.find(row=>row.file_name==='pause.zip').status).toBe('uploading');
    releasePause();
    await expect(uploadRow).toContainText('已暂停');
    const resume = file.getByRole('button',{name:'恢复上传',exact:true});
    await expect(resume).toBeVisible({timeout: 60000});
    await resume.click();
    const modal = page.locator('#native-zip-modal-root');
    const confirm = modal.locator('[data-zip-confirm-button]');
    await expect(modal.getByRole('dialog')).toBeVisible({timeout: 90000});
    await expect(modal.getByRole('combobox',{name:'无标注图片用途'}).first()).toHaveValue('unclassified');
    await modal.getByRole('button',{name:'核对导入范围',exact:true}).click();
    await confirm.click();
    await expect.poll(async () => {
      const result = await (await request.get(
        `${origin}/api/v19/projects/${project.id}/import/jobs`)).json();
      return {count: result.items?.length || 0,
        done: result.items?.filter(job => job.status === 'done').length || 0};
    }, {timeout: 180000}).toEqual({count: 1, done: 1});
    expect(new Set(sessionIds).size).toBe(1);
    expect(sessionIds.length).toBeGreaterThanOrEqual(1);
    await page.goto(`${origin}/app/?reopen=1#/projects/${project.id}/materials/zip`);
    await expect(page.getByRole('row').filter({hasText: 'pause.zip'})).toBeVisible({timeout: 30000});
  } finally { child.kill(); child.worker?.kill(); }
});

test('three ZIPs keep unique identities and all complete without cross-task replacement', async ({page, request}) => {
  test.setTimeout(240_000);
  const data = mkdtempSync(join(tmpdir(), 'xjalgo-zip-multi-'));
  const env = {...process.env, MC_TRAIN_DATA_DIR: data, MC_PLATFORM_VERSION: 'browser-test',
    MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS: '1', YOLO_CONFIG_DIR: join(data, 'ultralytics')};
  const {origin, child} = await startIsolated(env);
  try {
    const project = await (await request.post(origin + '/api/projects', {
      data: {name: 'ZIP 多任务', labels: [{code: 'fire', display_name: '明火'}]},
    })).json();
    const zips = ['multi-a.zip', 'multi-b.zip', 'multi-c.zip'].map(name => ({
      name, mimeType: 'application/zip',
      buffer: storedZip([{name: `images/${name}.jpg`, buffer: zipFixtureImage(name)}]),
    }));
    await openZip(page, origin, project.id);
    await choose(page, zips);
    const modal = page.locator('#native-zip-modal-root');
    for (let index = 0; index < 3; index += 1) {
      const confirm = modal.locator('[data-zip-confirm-button]');
      await expect(modal.getByRole('dialog')).toBeVisible({timeout: 90000});
      const key = await modal.locator('.zip-label-confirm').getAttribute('data-review-key');
      await expect(modal.getByRole('combobox',{name:'无标注图片用途'}).first()).toHaveValue('unclassified');
      await modal.getByRole('button',{name:'核对导入范围',exact:true}).click();
      await expect(confirm).toBeEnabled({timeout: 15000});
      await confirm.click();
      await expect(modal.locator(`.zip-label-confirm[data-review-key="${key}"]`))
        .toHaveCount(0, {timeout: 60000});
    }
    await expect.poll(async () => {
      const result = await (await request.get(
        `${origin}/api/v19/projects/${project.id}/import/jobs`)).json();
      return {count: result.items?.length || 0,
        done: result.items?.filter(job => job.status === 'done').length || 0};
    }, {timeout: 180000}).toEqual({count: 3, done: 3});
    const result = await (await request.get(
      `${origin}/api/v19/projects/${project.id}/import/jobs`)).json();
    const ids = result.items.map(job => job.id);
    expect(new Set(ids).size).toBe(3);
    expect(new Set(result.items.map(job => job.file_name)).size).toBe(3);
    expect(result.items.every(job => job.report?.imported_images === 1)).toBe(true);
    const list = await (await request.get(
      `${origin}/api/v61/projects/${project.id}/materials?reader_view=true&page=1&page_size=48`)).json();
    expect(list.total).toBe(3);
    for(const job of result.items){
      const taskRow=page.getByRole('row').filter({hasText:job.file_name});
      await expect(taskRow).toHaveCount(1);
      await expect(taskRow.getByText('导入完成',{exact:true})).toBeVisible();
    }
  } finally { child.kill(); child.worker?.kill(); }
});
