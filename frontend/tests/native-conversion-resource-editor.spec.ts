import {expect,test,type Page} from '@playwright/test';
import {resolve} from 'node:path';

const remoteExisting={
  id:'remote-existing',name:'既有远程资源',kind:'rockchip',mode:'remote',base_url:'http://existing.invalid:8030',
  status:'ready',targets:['rockchip'],has_api_key:true,detection:{state:'available'},remark:'',
};
async function serve(page:Page,records:any[]){
 await page.route('**/app/**',route=>{
  const name=new URL(route.request().url()).pathname.slice('/app/'.length)||'index.html';
  return route.fulfill({path:resolve('../static/vue-app',name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.route('**/api/**',async route=>{
  const request=route.request(),path=new URL(request.url()).pathname,method=request.method();
  if(path==='/api/auth/session')return route.fulfill({json:{authenticated:true,user:{username:'隔离用户'}}});
  if(path==='/api/projects')return route.fulfill({json:[{id:'p',name:'项目 P'}]});
  if(path==='/api/v39/deploy/resources'&&method==='GET')return route.fulfill({json:{ok:true,items:[remoteExisting]}});
  if(path==='/api/v39/deploy/resources'&&method==='POST'){
   const body=request.postDataJSON();records.push({method,body});
   return route.fulfill({json:{id:'resource-created',...body,status:'unchecked',targets:[],detection:{state:'not_checked'},has_api_key:!!body.api_key}});
  }
  if(path==='/api/v39/deploy/resources/remote-existing'&&method==='PUT'){
   const body=request.postDataJSON();records.push({method,body});
   return route.fulfill({json:{...remoteExisting,...body,id:'remote-existing',has_api_key:!!body.api_key}});
  }
  return route.fulfill({json:{ok:true,items:[]}});
 });
}
async function choose(page:Page,dialog:any,label:string,option:string){
 await dialog.getByRole('combobox',{name:label,exact:true}).locator('xpath=ancestor::div[contains(@class,"el-select__wrapper")][1]').click();
 await page.getByRole('option',{name:option,exact:true}).click();
}

test('conversion resource editor sends only fields for the active location and toolchain',async({page})=>{
 const records:any[]=[];
 await serve(page,records);
 await page.goto('/app/#/projects/p/conversion-environment');
 const add=page.getByRole('button',{name:'新增部署资源',exact:true});
 await add.click();
 let dialog=page.getByRole('dialog',{name:'新增部署资源'});
 await expect(dialog.getByRole('combobox',{name:'运行位置',exact:true}).locator('xpath=ancestor::div[contains(@class,"el-select__wrapper")][1]')).toContainText('本机');
 await dialog.getByRole('textbox',{name:'资源名称',exact:true}).fill('切换后本机');
 await choose(page,dialog,'运行位置','远程转换服务器');
 await choose(page,dialog,'资源类型','NVIDIA TensorRT');
 await dialog.getByRole('textbox',{name:'服务地址',exact:true}).fill('http://isolated.invalid:8030');
 await dialog.getByRole('textbox',{name:'API Key',exact:true}).fill('fixture-secret-A');
 await choose(page,dialog,'运行位置','本机');
 await expect(dialog.getByRole('textbox',{name:'服务地址',exact:true})).toHaveCount(0);
 await expect(dialog.getByRole('textbox',{name:'API Key',exact:true})).toHaveCount(0);
 await dialog.getByRole('textbox',{name:'工具目录',exact:true}).fill('/isolated/tensorrt');
 await dialog.getByRole('textbox',{name:'Python 路径',exact:true}).fill('/isolated/python');
 await dialog.getByRole('textbox',{name:'trtexec 路径',exact:true}).fill('/isolated/trtexec');
 await dialog.getByRole('button',{name:'保存并返回',exact:true}).click();
 await expect(dialog).toHaveCount(0);
 expect(records.at(-1)).toEqual({method:'POST',body:{name:'切换后本机',kind:'tensorrt',mode:'local',remark:'',tool_root:'/isolated/tensorrt',python_path:'/isolated/python',trtexec_path:'/isolated/trtexec'}});
 expect(JSON.stringify(records.at(-1))).not.toContain('fixture-secret-A');
 expect(JSON.stringify(records.at(-1))).not.toContain('isolated.invalid');

 await add.click();
 dialog=page.getByRole('dialog',{name:'新增部署资源'});
 await dialog.getByRole('textbox',{name:'资源名称',exact:true}).fill('远程改Agent');
 await choose(page,dialog,'资源类型','瑞芯微 RKNN-Toolkit2');
 await choose(page,dialog,'运行位置','远程转换服务器');
 await dialog.getByRole('textbox',{name:'服务地址',exact:true}).fill('http://agent-source.invalid:8030');
 await dialog.getByRole('textbox',{name:'API Key',exact:true}).fill('fixture-secret-B');
 await choose(page,dialog,'运行位置','服务节点 Agent');
 await expect(dialog.getByRole('textbox',{name:'API Key',exact:true})).toHaveCount(0);
 await dialog.getByRole('button',{name:'保存并返回',exact:true}).click();
 await expect(dialog).toHaveCount(0);
 expect(records.at(-1)).toEqual({method:'POST',body:{name:'远程改Agent',kind:'rockchip',mode:'agent',remark:''}});

 await add.click();
 dialog=page.getByRole('dialog',{name:'新增部署资源'});
 await dialog.getByRole('textbox',{name:'资源名称',exact:true}).fill('本机改远程');
 await choose(page,dialog,'资源类型','华为 CANN / ATC');
 await dialog.getByRole('textbox',{name:'工具目录',exact:true}).fill('/isolated/ascend');
 await dialog.getByRole('textbox',{name:'ATC 路径',exact:true}).fill('/isolated/atc');
 await choose(page,dialog,'运行位置','远程转换服务器');
 await dialog.getByRole('textbox',{name:'服务地址',exact:true}).fill('http://remote-new.invalid:8030');
 await dialog.getByRole('textbox',{name:'API Key',exact:true}).fill('fixture-secret-C');
 await dialog.getByRole('button',{name:'保存并返回',exact:true}).click();
 await expect(dialog).toHaveCount(0);
 expect(records.at(-1)).toEqual({method:'POST',body:{name:'本机改远程',kind:'ascend',mode:'remote',remark:'',base_url:'http://remote-new.invalid:8030',api_key:'fixture-secret-C'}});
});

test('MagicMind resource uses the registered local interpreter and drops previous remote fields',async({page},info)=>{
 const records:any[]=[];
 await serve(page,records);
 await page.setViewportSize({width:390,height:844});
 await page.goto('/app/#/projects/p/conversion-environment');
 await page.getByRole('button',{name:'新增部署资源',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'新增部署资源'});
 await dialog.getByRole('textbox',{name:'资源名称'}).fill('MLU370-S4 编译资源');
 await choose(page,dialog,'运行位置','远程转换服务器');
 await dialog.getByRole('textbox',{name:'服务地址'}).fill('http://isolated.invalid:8030');
 await dialog.getByRole('textbox',{name:'API Key'}).fill('fixture-secret-magicmind');
 await choose(page,dialog,'资源类型','寒武纪 MagicMind');
 const mode=dialog.getByRole('combobox',{name:'运行位置'});
 await expect(mode).toBeDisabled();
 await expect(mode.locator('xpath=ancestor::div[contains(@class,"el-select__wrapper")][1]')).toContainText('本机');
 await expect(dialog.getByRole('textbox',{name:'服务地址'})).toHaveCount(0);
 await expect(dialog.getByRole('textbox',{name:'API Key'})).toHaveCount(0);
 await expect(dialog.getByRole('textbox',{name:'Python 路径'})).toHaveCount(0);
 await expect(dialog.getByRole('textbox',{name:'工具目录'})).toHaveCount(0);
 const profile=dialog.locator('.resource-profile');
 await expect(profile).toBeVisible();
 await expect(profile.locator('strong')).toHaveText('MLU370-S4 离线编译');
 const guidance=profile.locator('p');
 await expect(guidance).toContainText(/管理员登记的 MagicMind 1\.14\.2/);
 await expect(guidance).toContainText(/宿主 Python/);
 await expect(guidance).toContainText(/固定镜像受控容器入口/);
 await expect(guidance).toContainText(/保存后.*执行检测/);
 await expect(guidance).toContainText(/不填写镜像或容器路径/);
 for(const name of ['镜像','镜像路径','Docker Socket','容器路径','入口脚本','工作根','Profile','Runner Socket']){
  await expect(dialog.getByRole('textbox',{name,exact:true})).toHaveCount(0);
 }
 await expect(dialog.getByRole('button',{name:'保存并返回'})).toBeInViewport();
 await page.screenshot({path:info.outputPath('magicmind-resource-390x844.png'),animations:'disabled'});
 await dialog.getByRole('button',{name:'保存并返回'}).click();
 await expect(dialog).toHaveCount(0);
 expect(records).toEqual([{method:'POST',body:{name:'MLU370-S4 编译资源',kind:'cambricon',mode:'local',remark:''}}]);
 expect(JSON.stringify(records)).not.toContain('fixture-secret-magicmind');
 expect(JSON.stringify(records)).not.toContain('isolated.invalid');
});

test('editing remote resource clears typed secret on address/vendor/mode changes but keeps blank reuse for same service',async({page})=>{
 const records:any[]=[];
 await serve(page,records);
 await page.goto('/app/#/projects/p/conversion-environment');
 const open=async()=>{
  await page.getByRole('button',{name:'编辑',exact:true}).click();
  return page.getByRole('dialog',{name:'编辑部署资源'});
 };
 let dialog=await open();
 await expect(dialog.getByRole('textbox',{name:'API Key',exact:true})).toHaveValue('');
 await dialog.getByRole('textbox',{name:'API Key',exact:true}).fill('fixture-secret-D');
 await dialog.getByRole('textbox',{name:'服务地址',exact:true}).fill('http://changed.invalid:8030');
 await expect(dialog.getByRole('textbox',{name:'API Key',exact:true})).toHaveValue('');
 await dialog.getByRole('button',{name:'保存并返回',exact:true}).click();
 await expect(dialog).toHaveCount(0);
 expect(records.at(-1).method).toBe('PUT');
 expect(records.at(-1).body).toMatchObject({mode:'remote',kind:'rockchip',base_url:'http://changed.invalid:8030',api_key:''});
 expect(records.at(-1).body).not.toHaveProperty('tool_root');
 expect(records.at(-1).body).not.toHaveProperty('python_path');

 dialog=await open();
 await dialog.getByRole('button',{name:'保存并返回',exact:true}).click();
 await expect(dialog).toHaveCount(0);
 expect(records.at(-1).body).toMatchObject({mode:'remote',kind:'rockchip',base_url:'http://existing.invalid:8030',api_key:''});

 dialog=await open();
 await dialog.getByRole('textbox',{name:'API Key',exact:true}).fill('fixture-secret-E');
 await choose(page,dialog,'资源类型','华为 CANN / ATC');
 await expect(dialog.getByRole('textbox',{name:'API Key',exact:true})).toHaveValue('');
 await choose(page,dialog,'运行位置','本机');
 await expect(dialog.getByRole('textbox',{name:'API Key',exact:true})).toHaveCount(0);
 await dialog.getByRole('button',{name:'保存并返回',exact:true}).click();
 await expect(dialog).toHaveCount(0);
 expect(records.at(-1).body).toMatchObject({mode:'local',kind:'ascend'});
 expect(records.at(-1).body).not.toHaveProperty('api_key');
 expect(records.at(-1).body).not.toHaveProperty('base_url');
 expect(JSON.stringify(records)).not.toContain('fixture-secret-D');
 expect(JSON.stringify(records)).not.toContain('fixture-secret-E');
});
