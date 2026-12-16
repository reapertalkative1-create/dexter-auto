import test from 'node:test';
import assert from 'node:assert/strict';
import {routeInvite,InviteDevice} from './invite.mjs';
function setup(){
 const objects=new Map(), stores=new Map();
 const env={INVITE_DEVICES:{idFromName:n=>n,get:n=>{
  if(!objects.has(n)){const m=new Map();stores.set(n,m);const s={get:async k=>structuredClone(m.get(k)),put:async(k,v)=>m.set(k,structuredClone(v)),delete:async k=>m.delete(k),deleteAll:async()=>m.clear(),setAlarm:async()=>{}};s.transaction=async fn=>fn(s);objects.set(n,new InviteDevice({storage:s}));}return objects.get(n);
 }}};
 const call=(path,b,auth='',ip='test',origin='https://example.test')=>routeInvite(new Request('https://example.test/api/invite/'+path,{method:path.endsWith('/status')?'GET':'POST',headers:{'Content-Type':'application/json','Authorization':'Bearer '+auth,'Origin':origin,'CF-Connecting-IP':ip},...(b===undefined?{}:{body:JSON.stringify(b)})}),env);
 return {call,stores};
}
test('100 independent web-generated invitations, claims and revocations',async t=>{
 const seen=new Set();
 for(let i=0;i<100;i++)await t.test('cycle '+(i+1),async()=>{
  const {call}=setup();
  const created=await call('create',{mode:'windows'});assert.equal(created.status,200);
  const c=await created.json();assert.match(c.code,/^[a-f0-9]{32}$/);assert.ok(!seen.has(c.code));seen.add(c.code);
  assert.equal((await call('claim',{code:c.code,mode:'vps'})).status,401);
  const claimed=await call('claim',{code:c.code,mode:'windows'});assert.equal(claimed.status,200);
  const a=await claimed.json();assert.equal(a.id,c.id);
  assert.equal((await call('claim',{code:c.code,mode:'windows'})).status,401);
  assert.equal((await call(c.id+'/heartbeat',{online:true},c.browser_token)).status,401);
  assert.equal((await call(c.id+'/heartbeat',{online:true,cpu_percent:10,secret:'x'},a.agent_token)).status,200);
  assert.equal((await call(c.id+'/status',undefined,a.agent_token)).status,401);
  const s=await (await call(c.id+'/status',undefined,c.browser_token)).json();assert.equal(s.online,true);assert.equal(s.cpu_percent,10);assert.equal(s.secret,undefined);
  assert.equal((await call(c.id+'/disconnect',{},c.browser_token)).status,200);
  assert.equal((await call(c.id+'/heartbeat',{online:true},a.agent_token)).status,404);
 });
});
test('origin, expiry, quota and isolation',async()=>{
 const {call,stores}=setup();
 assert.equal((await call('create',{mode:'vps'},'','test','https://evil.test')).status,403);
 const a=await (await call('create',{mode:'windows'})).json(),b=await (await call('create',{mode:'windows'})).json();
 assert.notEqual(a.id,b.id);assert.equal((await call(b.id+'/status',undefined,a.browser_token)).status,401);
 const state=stores.get(a.id).get('invite');state.expires=Date.now()-1;stores.get(a.id).set('invite',state);
 assert.equal((await call('claim',{mode:'windows',code:a.code})).status,401);
 for(let i=0;i<3;i++)assert.equal((await call('create',{mode:'windows'})).status,200);
 assert.equal((await call('create',{mode:'windows'})).status,429);
});
