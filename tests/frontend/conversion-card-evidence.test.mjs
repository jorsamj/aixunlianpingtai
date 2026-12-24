import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFileSync} from 'node:fs';

const source=readFileSync(new URL('../../static/app.js',import.meta.url),'utf8');
const cardStart=source.indexOf('  function deployResourceState(r){');
const cardEnd=source.indexOf('  window.renderDeployResources=function(){',cardStart);
assert.ok(cardStart>0&&cardEnd>cardStart);
const pill=source.split('\n').find(line=>line.trim().startsWith('function statusPill(s)'));
assert.ok(pill);
const ctx={esc:value=>String(value??''),targetName:value=>String(value),statusPill:null};
vm.runInNewContext(source.slice(cardStart,cardEnd)+'\n'+pill,ctx);
const card=row=>ctx.deployResourceCard(row);

test('legacy deployment card paints only canonical ready evidence and exposes detection failures',()=>{
 const base={id:'r1',name:'隔离资源',kind:'rockchip',mode:'local',status:'ready',targets:['rockchip']};
 const available=card({...base,detection:{state:'available'}});
 assert.match(available, /is-ready/);
 assert.match(available, />可用</);
 for(const [state,label] of [['expired','检测已过期'],['checking','检测中'],['failed','检测请求失败'],['unavailable','工具不可用'],['not_checked','待检测']]){
  const html=card({...base,detection:{state,error:state==='failed'?'探测请求超时':undefined}});
  assert.doesNotMatch(html,/is-ready/);
  assert.match(html,new RegExp(label));
  if(state==='failed')assert.match(html,/探测请求超时/);
 }
 const conflict=card({...base,status:'unchecked',detection:{state:'available'}});
 assert.doesNotMatch(conflict,/is-ready|>可用</);
 assert.match(conflict,/待核验/);
 const legacy=card(base);
 assert.match(legacy,/is-ready/);
 assert.match(legacy,/>可用</);
 for(const [status,label] of [['missing','不可用'],['unavailable','不可用'],['failed','失败'],['unchecked','未检测']]){
  const oldRecord=card({...base,status});
  assert.doesNotMatch(oldRecord,/is-ready/);
  assert.match(oldRecord,new RegExp(`>${label}<`));
 }
});

test('legacy detect action has its own busy state and canonical response toast',async()=>{
 let resolveRequest;const pending=new Promise(resolve=>{resolveRequest=resolve});
 const button={disabled:false,attrs:{},innerHTML:'',textContent:'检测',setAttribute(key,value){this.attrs[key]=value}};
 const state={deployResources:[{id:'r1',name:'隔离资源',status:'ready',detection:{state:'expired'}}]};
 const toasts=[];let renders=0;
 const line=source.split('\n').find(line=>line.trim().startsWith('window.detectDeployResource=async'));
 assert.ok(line);
 const env={window:null,state,document:{querySelectorAll:()=>[{dataset:{resourceId:'r1'},querySelector:()=>button}]},
  api:()=>pending,renderDeployResources:()=>{renders++},toast:value=>toasts.push(String(value)),
  deployResourceState:ctx.deployResourceState};
 env.window=env;vm.runInNewContext(line,env);
 const running=env.detectDeployResource('r1');
 assert.equal(button.disabled,true);
 assert.equal(button.attrs['aria-busy'],'true');
 assert.match(button.innerHTML,/tiny-spinner.*检测中/);
 resolveRequest({id:'r1',status:'ready',detection:{state:'expired',error:'环境证据已过期'}});
 await running;
 assert.equal(button.disabled,false);
 assert.equal(button.attrs['aria-busy'],'false');
 assert.equal(button.textContent,'检测');
 assert.equal(renders,1);
 assert.match(toasts.at(-1),/环境证据已过期/);
 assert.doesNotMatch(toasts.at(-1),/部署资源可用/);
});
