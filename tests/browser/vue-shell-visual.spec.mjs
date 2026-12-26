import {expect,test} from '@playwright/test';
import {writeFile} from 'node:fs/promises';
import {resolve,extname} from 'node:path';

const viewports=[
  {width:1366,height:768},
  {width:1440,height:900},
  {width:1920,height:1080},
];
const selectors={
  legacy:{
    sidebar:'#sidebar', brand:'.brand-company', logo:'.brand-company-symbol', scroll:'#nav',
    group:'.nav-group-title', normal:'[data-nav-page="质量中心"]', active:'[data-nav-page="算法列表"]',
    icon:'[data-nav-page="算法列表"] i', arrow:'[data-nav-page="质量中心"] .nav-arrow',
    disclosure:'.nav-advanced427 button', advanced:'[data-nav-page="算力与节点"]',
    product:'.nav-night-isolated-btn', footer:'.nav-footer', collapse:'.side-collapse', header:'.top',
    title:'#title', breadcrumb:'#crumb', version:'#versionBadge', account:'#authIdentity',
    refresh:'#refreshBtn', logout:'#logoutBtn',
  },
  'vue-before':{
    sidebar:'.sidebar', brand:'.sidebar .brand', logo:'.brand-mark', scroll:'nav[aria-label="主导航"]',
    group:'.sidebar h2', normal:'nav [aria-label="质量中心"]', active:'nav [aria-label="算法库"]',
    icon:'nav [aria-label="算法库"] .menu-icon', arrow:'nav [aria-label="质量中心"] .nav-arrow',
    disclosure:'button[aria-label$="高级功能"]', advanced:'nav [aria-label="算力与节点"]',
    product:'.demo-link', footer:'.sidebar-version', collapse:'.collapse-control', header:'.app-header',
    title:'.app-header h1', breadcrumb:'.app-breadcrumb', version:'.app-version', account:'.session-user',
    refresh:'button[aria-label="刷新"]', logout:'.session-tools > button:last-child',
  },
  'vue-candidate':{
    sidebar:'.shell-navigation', brand:'.shell-brand', logo:'.shell-brand-mark', scroll:'.shell-nav',
    group:'.shell-nav-heading', normal:'nav [aria-label="质量中心"]', active:'nav [aria-label="算法库"]',
    icon:'nav [aria-label="算法库"] .shell-nav-icon', arrow:'nav [aria-label="质量中心"] .shell-nav-chevron',
    disclosure:'.shell-advanced', advanced:'nav [aria-label="算力与节点"]',
    product:'.shell-demo', footer:'.shell-nav-version', collapse:'.shell-collapse', header:'.app-header',
    title:'.algorithm-library-heading h1', breadcrumb:'.app-crumb', version:'.app-version', account:'.session-user',
    refresh:'button[aria-label="刷新页面"]', logout:'button[aria-label="退出"]',
  },
};
selectors['vue-current']={...selectors['vue-candidate'],title:'.app-header h1'};

async function styles(page,source){
  return page.evaluate(mapping=>{
    const properties=['height','width','margin','padding','gap','color','backgroundColor','backgroundImage',
      'fontSize','fontWeight','lineHeight','border','borderRadius','boxShadow','overflow','scrollbarWidth','backdropFilter'];
    const elements=Object.fromEntries(Object.entries(mapping).map(([name,selector])=>{
      const node=document.querySelector(selector);
      if(!node)return [name,null];
      const style=getComputedStyle(node);
      return [name,Object.fromEntries(properties.map(property=>[property,style[property]]))];
    }));
    return {dpr:devicePixelRatio,viewportScale:visualViewport.scale,innerWidth,innerHeight,elements};
  },selectors[source]);
}

test('compare the actual legacy and Vue workspace shell at matched viewports',async({browser,request},info)=>{
  const projectResponse=await request.get('/api/projects');
  expect(projectResponse.ok()).toBe(true);
  const projects=await projectResponse.json();
  const project=projects[0]??await (await request.post('/api/projects',{data:{name:'侧栏视觉对照',labels:[]}})).json();
  expect(project.id).toBeTruthy();
  const context=await browser.newContext({deviceScaleFactor:1});
  const legacy=await context.newPage();
  const vue=await context.newPage();
  const stage=process.env.MC_VUE_SHELL_STAGE||'candidate';
  expect(['before','candidate']).toContain(stage);
  const vueKey=`vue-${stage}`;
  await legacy.addInitScript(()=>localStorage.setItem('cl_v427_advanced','1'));
  let legacyProject=project.id;
  await legacy.route('**/api/v53/bootstrap/snapshot**',route=>{
    const url=new URL(route.request().url());
    url.searchParams.set('preferred_project_id',legacyProject);
    return route.continue({url:url.toString()});
  });
  await legacy.goto('/');
  await expect.poll(()=>legacy.evaluate(()=>typeof state!=='undefined'&&state.uiReady&&state.project?.id)).toBe(project.id);
  await legacy.locator(selectors.legacy.active).click();
  await expect(legacy.locator(selectors.legacy.title)).toHaveText('算法库');
  await vue.goto(`/app/#/projects/${encodeURIComponent(project.id)}/algorithms`);
  await expect(vue.locator(selectors[vueKey].title)).toHaveText('算法库');
  const compare={legacy,[vueKey]:vue};
  const baselineDir=process.env.MC_VUE_SHELL_BASELINE_DIR;
  if(baselineDir){
    const current=await context.newPage();
    const contentTypes={'.html':'text/html','.js':'text/javascript','.css':'text/css'};
    await current.route('**/app/**',async route=>{
      const relative=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
      await route.fulfill({path:resolve(baselineDir,relative),contentType:contentTypes[extname(relative)]});
    });
    await current.goto(`/app/#/projects/${encodeURIComponent(project.id)}/algorithms`);
    await expect(current.locator(selectors['vue-current'].title)).toHaveText('算法库');
    compare['vue-current']=current;
  }
  const collected={};
  for(const [source,page] of Object.entries(compare)){
    const map=selectors[source];
    const disclosure=page.locator(map.disclosure);
    const active=page.locator(map.active),advanced=page.locator(map.advanced);
    if(await advanced.isHidden())await disclosure.click();
    await expect(advanced).toBeVisible();
    await expect(page.locator(map.product)).toBeVisible();
    await page.evaluate(()=>document.fonts.ready.then(()=>{}));
    collected[source]={};
    const capture=async(filename)=>{
      await page.screenshot({path:info.outputPath(`${source}-${filename}.png`),animations:'disabled'});
    };
    for(const size of viewports){
      await page.setViewportSize(size);
      const dimensions=`${size.width}x${size.height}`;
      await page.mouse.move(size.width-10,size.height-10);
      await active.evaluate(node=>node.closest('nav').scrollTop=0);
      if(source==='vue-candidate'){
        await expect(disclosure).toBeInViewport();
        await expect(page.locator(map.product)).toBeInViewport();
        await expect(page.locator(map.collapse)).toBeInViewport();
        expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(size.width);
      }
      await capture(`${dimensions}-expanded`);
      const measured=await styles(page,source);
      expect(measured).toMatchObject({dpr:1,viewportScale:1,innerWidth:size.width,innerHeight:size.height});
      collected[source][dimensions]=measured;
      if(baselineDir){
        await page.locator(map.normal).hover();
        await capture(`${dimensions}-row-hover`);
        await active.press('Shift+Tab');
        await capture(`${dimensions}-keyboard`);
        await disclosure.click();
        await expect(advanced).toBeHidden();
        await capture(`${dimensions}-group-closed`);
        await disclosure.click();
        await page.locator(map.collapse).click();
        await capture(`${dimensions}-rail-collapsed`);
        await page.locator(map.collapse).click();
      }
    }
    await page.setViewportSize(viewports[1]);
    await page.locator(map.normal).hover();
    await capture('1440x900-hover');
    collected[source].hover=await styles(page,source);
    await page.locator(map.product).scrollIntoViewIfNeeded();
    await page.mouse.move(1300,610);
    await capture('1440x900-product-and-footer');
    await disclosure.click();
    await expect(advanced).toBeHidden();
    await page.mouse.move(1300,610);
    await capture('1440x900-advanced-closed');
    await page.locator(map.collapse).click();
    await page.mouse.move(1300,610);
    await capture('1440x900-sidebar-collapsed');
    collected[source].collapsed=await styles(page,source);
    if(source==='legacy'||source==='vue-current'){
      await page.locator(map.collapse).click();
      await page.setViewportSize({width:390,height:844});
      await capture('390x844-reflow');
      await page.setViewportSize(viewports[1]);
    }
  }
  if(stage==='candidate'){
    const nav=vue.getByRole('navigation',{name:'主导航'});
    await expect(nav.getByRole('link',{name:'算法库',exact:true})).toHaveAttribute('aria-current','page');
    await expect(vue.getByRole('navigation',{name:'当前位置'})).toHaveText('算法生成');
    await expect(vue.locator(selectors[vueKey].version)).toHaveText('vbrowser-test');
    await expect(vue.locator(selectors[vueKey].footer)).toContainText('vbrowser-test');
    await expect(vue.locator(selectors[vueKey].account)).toContainText('isolated-test-runtime');
    await vue.getByRole('button',{name:'展开菜单',exact:true}).click();
    await vue.getByRole('button',{name:'展开高级功能',exact:true}).click();
    const projectPath=`/app/#/projects/${encodeURIComponent(project.id)}`;
    const destinations=['overview','quality','algorithms','training/tasks','materials','video-tasks',
      'ai/tasks','labels','nodes','conversion-environment','training-presets','ai-configuration','storage',
      'platform-integration','changlian-data','migration-center'];
    expect(await nav.getByRole('link').evaluateAll(links=>links.map(link=>{
      const target=new URL(link.href);
      return target.pathname+target.hash;
    })))
      .toEqual(destinations.map(path=>`${projectPath}/${path}`));
    const quality=nav.getByRole('link',{name:'质量中心',exact:true});
    await nav.getByRole('link',{name:'总览',exact:true}).focus();
    await vue.keyboard.press('Tab');
    await expect(quality).toBeFocused();
    expect(await quality.evaluate(node=>node.matches(':focus-visible'))).toBe(true);
    await vue.screenshot({path:info.outputPath('vue-candidate-1440x900-keyboard-focus.png'),animations:'disabled'});
    await quality.press('Enter');
    await expect(vue).toHaveURL(/\/quality$/);
    await expect(quality).toHaveAttribute('aria-current','page');
    await vue.goto(`/app/#/projects/${encodeURIComponent(project.id)}/quality/mother-model-evaluations`);
    await expect(nav.getByRole('link',{name:'质量中心',exact:true})).toHaveAttribute('aria-current','page');
    await expect(vue.getByRole('heading',{name:'母模型评测',exact:true})).toBeVisible();
    await expect(vue.getByRole('navigation',{name:'当前位置'}).getByRole('link',{name:'质量中心'})).toBeVisible();
    await vue.getByRole('button',{name:'刷新页面',exact:true}).click();
    await expect(vue.getByRole('heading',{name:'母模型评测',exact:true})).toBeVisible();
    const longProject='视觉对照第二项目 · 设备巡检、工业视觉质量追溯及多项目权限边界';
    const secondResponse=await request.post('/api/projects',{data:{name:longProject,labels:[]}});
    expect(secondResponse.ok()).toBe(true);
    const second=await secondResponse.json();
    await vue.goto(`${projectPath}/algorithms`);
    await vue.reload();
    await vue.getByRole('combobox',{name:'当前项目',exact:true}).click();
    await expect(vue.getByRole('option',{name:longProject,exact:true})).toBeVisible();
    await vue.screenshot({path:info.outputPath('vue-candidate-1440x900-project-picker.png'),animations:'disabled'});
    await vue.getByRole('option',{name:longProject,exact:true}).click();
    await expect(vue).toHaveURL(`/app/#/projects/${encodeURIComponent(second.id)}/algorithms`);
    await vue.screenshot({path:info.outputPath('vue-candidate-1440x900-project-switched.png'),animations:'disabled'});
    if(compare['vue-current']){
      const current=compare['vue-current'];
      await current.reload();
      await current.getByRole('combobox',{name:'当前项目',exact:true}).click();
      await expect(current.getByRole('option',{name:longProject,exact:true})).toBeVisible();
      await current.screenshot({path:info.outputPath('vue-current-1440x900-project-picker.png'),animations:'disabled'});
      await current.getByRole('option',{name:longProject,exact:true}).click();
      await expect(current).toHaveURL(`/app/#/projects/${encodeURIComponent(second.id)}/algorithms`);
      await current.screenshot({path:info.outputPath('vue-current-1440x900-project-switched.png'),animations:'disabled'});
      legacyProject=second.id;
      await legacy.reload();
      await expect.poll(()=>legacy.evaluate(()=>state.uiReady&&state.project?.id)).toBe(second.id);
      await legacy.locator(selectors.legacy.active).click();
      await expect(legacy.locator(selectors.legacy.title)).toHaveText('算法库');
      await legacy.screenshot({path:info.outputPath('legacy-1440x900-second-project.png'),animations:'disabled'});
    }
    await vue.goto('/app/#/projects/unknown-visual-project/quality/mother-model-evaluations');
    await expect(vue.getByText('页面不存在，请从侧栏选择业务入口。')).toBeVisible();
    await expect(vue.getByRole('heading',{name:'母模型评测',exact:true})).toHaveCount(0);
    await vue.setViewportSize({width:390,height:844});
    await vue.goto(`${projectPath}/algorithms`);
    await expect(vue.getByRole('heading',{name:'算法库',exact:true}).first()).toBeVisible();
    expect(await vue.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    await expect(vue.getByRole('combobox',{name:'当前项目',exact:true})).toBeInViewport();
    await vue.screenshot({path:info.outputPath('vue-candidate-390x844-reflow.png'),animations:'disabled'});
    const mobileMenu=vue.getByRole('button',{name:'菜单',exact:true});
    await expect(mobileMenu).toBeVisible();
    await expect(nav).toBeHidden();
    await mobileMenu.press('Enter');
    await expect(mobileMenu).toHaveAttribute('aria-expanded','true');
    await expect(nav.getByRole('link',{name:'算法库',exact:true})).toHaveAttribute('aria-current','page');
    await vue.screenshot({path:info.outputPath('vue-candidate-390x844-menu-expanded.png'),animations:'disabled'});
    await nav.getByRole('link',{name:'算法库',exact:true}).press('Escape');
    await expect(nav).toBeHidden();
    await expect(mobileMenu).toBeFocused();
    await mobileMenu.click();
    await nav.getByRole('link',{name:'质量中心',exact:true}).click();
    await expect(vue).toHaveURL(new RegExp('/quality$'));
    await expect(nav).toBeHidden();
    expect(await vue.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  }
  await writeFile(info.outputPath(`shell-${stage}-computed.json`),JSON.stringify(collected,null,2));
  await context.close();
});
