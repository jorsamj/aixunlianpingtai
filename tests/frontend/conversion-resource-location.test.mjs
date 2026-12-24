import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFileSync} from 'node:fs';

const source=readFileSync(new URL('../../static/app.js',import.meta.url),'utf8').split('\n');
const toggleLine=source.find(line=>line.trim().startsWith('window.toggleDeployResourceFields='))?.trim();
const saveLine=source.find(line=>line.trim().startsWith('window.saveDeployResource=async id=>'))?.trim();
assert.ok(toggleLine&&saveLine);
function harness(){
 const values={drMode:'local',drKind:'tensorrt',drName:'旧版资源',drRemark:'备注',drUrl:'',drKey:'',
  drPython:'',drRoot:'',drPaddleDir:'',drP2O:'',drTrtPath:'',drAtcPath:'',drEnv:''};
 const form={dataset:{}};
 const element=id=>({id,get value(){return values[id]??''},set value(v){values[id]=String(v)},
  classList:{toggle(){}},closest:key=>key==='.form'?form:null});
 const writes=[];const toasts=[];
 const ctx={window:null,document:{getElementById:element},api:async(url,options)=>{writes.push({url,...options,body:options.body?JSON.parse(options.body):undefined});return {};},
  toast:message=>toasts.push(String(message)),closeModal:()=>{},refreshDeployResourcesV39:async()=>{},renderDeployResources:()=>{}};
 ctx.window=ctx;
 vm.runInNewContext(toggleLine+'\n'+saveLine,ctx,{filename:'static/app.js:resource-location'});
 return {values,writes,toasts,form,...ctx};
}
const keys=body=>Object.keys(body).sort();

test('legacy deploy resource form never sends hidden remote credentials after switching to local or Agent',async()=>{
 const h=harness();
 Object.assign(h.values,{drName:'远程转本机',drMode:'remote',drKind:'tensorrt',drUrl:'http://isolated.invalid',drKey:'fixture-secret-A'});
 h.toggleDeployResourceFields();h.values.drMode='local';h.toggleDeployResourceFields();
 assert.equal(h.values.drKey,'');
 h.values.drRoot='/isolated/sdk';h.values.drTrtPath='/isolated/trtexec';
 await h.saveDeployResource('');
 assert.deepEqual(h.writes.at(-1).body,{name:'远程转本机',kind:'tensorrt',mode:'local',remark:'备注',
  python_path:'',tool_root:'/isolated/sdk',trtexec_path:'/isolated/trtexec'});
 assert.doesNotMatch(JSON.stringify(h.writes.at(-1).body),/fixture-secret-A|isolated\.invalid/);

 Object.assign(h.values,{drName:'远程转Agent',drMode:'local',drKind:'rockchip',drKey:''});
 h.values.drMode='remote';h.toggleDeployResourceFields();h.values.drUrl='http://agent-source.invalid';h.values.drKey='fixture-secret-B';
 h.values.drMode='agent';h.toggleDeployResourceFields();
 assert.equal(h.values.drKey,'');
 await h.saveDeployResource('');
 assert.deepEqual(keys(h.writes.at(-1).body),['kind','mode','name','remark']);
 assert.doesNotMatch(JSON.stringify(h.writes.at(-1).body),/fixture-secret-B|agent-source/);
});

test('legacy form recomposes fields for remote target and clears secret when remote URL changes',async()=>{
 const h=harness();
 Object.assign(h.values,{drName:'本机转远程',drMode:'local',drKind:'ascend',drRoot:'/isolated/ascend',drAtcPath:'/isolated/atc'});
 h.toggleDeployResourceFields();
 h.values.drMode='remote';h.toggleDeployResourceFields();
 h.values.drUrl='http://remote-new.invalid';h.values.drKey='fixture-secret-C';
 await h.saveDeployResource('');
 assert.deepEqual(h.writes.at(-1).body,{name:'本机转远程',kind:'ascend',mode:'remote',remark:'备注',
  base_url:'http://remote-new.invalid',api_key:'fixture-secret-C'});

 Object.assign(h.values,{drName:'既有远程',drMode:'remote',drKind:'rockchip',drUrl:'http://old.invalid',drKey:'',
  drRoot:'/stale/root',drPython:'/stale/python'});
 h.toggleDeployResourceFields();h.values.drKey='fixture-secret-D';h.values.drUrl='http://changed.invalid';h.toggleDeployResourceFields();
 assert.equal(h.values.drKey,'');
 await h.saveDeployResource('remote-existing');
 assert.deepEqual(h.writes.at(-1).body,{name:'既有远程',kind:'rockchip',mode:'remote',remark:'备注',
  base_url:'http://changed.invalid',api_key:''});
 assert.equal(h.writes.at(-1).url,'/api/v39/deploy/resources/remote-existing');
 assert.doesNotMatch(JSON.stringify(h.writes.at(-1).body),/fixture-secret-D|\.invalid\/stale|\/stale\//);
});
