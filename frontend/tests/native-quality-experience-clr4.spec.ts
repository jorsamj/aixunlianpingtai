import {expect,test} from '@playwright/test';
import {resolve} from 'node:path';

test('quality centre exposes five ordered actions with consistent visual buttons and working return path',async({page})=>{
 await page.route('**/app/**',route=>{
  const path=new URL(route.request().url()).pathname.slice(5)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',path),contentType:path.endsWith('.js')?'text/javascript':path.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',route=>{
  const req=route.request(),url=new URL(req.url()),path=url.pathname;
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'tester'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v53/bootstrap/snapshot')return route.fulfill({json:{ok:true,project:{id:'p'},material_summary:{total:10,annotated:8,boxes:20}}});
  if(path==='/api/v62/projects/p/tasks/summary')return route.fulfill({json:{ok:true,project_id:'p',window_days:7,counts:{},total:0,prepare_total:0}});
  if(path==='/api/v61/projects/p/materials')return route.fulfill({json:{ok:true,project_id:'p',items:[],total:0,page:1,page_size:30,total_pages:0,has_next:false}});
  if(path==='/api/v62/projects/p/tasks')return route.fulfill({json:{ok:true,project_id:'p',items:[],next_cursor:null,filter_options:{}}});
  return route.fulfill({json:{ok:true,items:[],total:0}});
 });
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/app/#/projects/p/quality');
 await expect(page.getByRole('heading',{name:'标注与训练质量',exact:true})).toBeVisible();
 const nav=page.getByRole('navigation',{name:'质量中心操作',exact:true});
 const labels=['标签审计','清洗与治理','高级评测','母模型评测','场景实测任务'];
 for(const name of labels)await expect(nav.getByText(name,{exact:true})).toBeVisible();
 const actions=nav.locator('.quality-action');
 await expect(actions).toHaveCount(5);
 const hrefs=await actions.evaluateAll(elements=>elements.map(el=>(el as HTMLAnchorElement).getAttribute('href')||''));
 expect(hrefs[0]).toContain('/projects/p/labels');
 expect(hrefs[0]).toContain('back=');
 expect(hrefs[1]).toContain('/projects/p/ai/cleaning');
 expect(hrefs[2]).toContain('quality_tab=advanced');
 expect(hrefs[3]).toContain('/projects/p/quality/mother-model-evaluations');
 expect(hrefs[4]).toContain('/projects/p/scenario-validation');
 const heights=await actions.evaluateAll(elements=>elements.map(el=>Math.round(el.getBoundingClientRect().height)));
 expect(new Set(heights).size).toBe(1);
 // Real navigation keeps the return path back to the quality centre.
 await nav.getByText('标签审计',{exact:true}).click();
 await expect(page).toHaveURL(/\/projects\/p\/labels\?back=/);
 await page.goBack();
 await expect(page).toHaveURL(/\/projects\/p\/quality/);
 await expect(page.getByRole('heading',{name:'标注与训练质量',exact:true})).toBeVisible();
 await page.setViewportSize({width:1366,height:768});
 await expect.poll(()=>page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 await page.screenshot({path:'../artifacts/test-runs/CL-R4-P5/quality-centre-after-1366x768.png',animations:'disabled',fullPage:true});
});
