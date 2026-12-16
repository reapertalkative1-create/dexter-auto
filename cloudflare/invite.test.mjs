import test from 'node:test';
import assert from 'node:assert/strict';
import {routeInvite,InviteDevice,IDLE_LEASE_MS} from './invite.mjs';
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

test('Windows and VPS can be online together without a local service listener; disconnect remains truthful',async()=>{
 const {call,stores}=setup();
 const devices=[];
 for(const mode of ['windows','vps']){
  const c=await (await call('create',{mode})).json();
  const a=await (await call('claim',{mode,code:c.code})).json();
  assert.equal((await call(c.id+'/heartbeat',{online:false,cpu_percent:17,ram_percent:25},a.agent_token)).status,200);
  devices.push({c,a});
 }
 for(const {c} of devices){
  const data=await (await call(c.id+'/status',undefined,c.browser_token)).json();
  assert.equal(data.connected,true);
  assert.equal(data.online,false);
  assert.equal(data.cpu_percent,17);
 }
 const {c:first}=devices[0],{c:second}=devices[1];
 const state=stores.get(first.id).get('invite');
 state.lastSeen=Date.now()-91000;
 stores.get(first.id).set('invite',state);
 assert.equal((await (await call(first.id+'/status',undefined,first.browser_token)).json()).connected,false);
 assert.equal((await (await call(second.id+'/status',undefined,second.browser_token)).json()).connected,true);
});

test('active leases survive the former 24h cutoff and renew before idle expiry',async()=>{const {call,stores}=setup();const c=await(await call('create',{mode:'windows'})).json();const a=await(await call('claim',{code:c.code,mode:'windows'})).json();assert.ok(a.expires_at>Date.now()+29*86400000);const state=stores.get(c.id).get('invite');state.until=Date.now()+60000;stores.get(c.id).set('invite',state);assert.equal((await call(c.id+'/heartbeat',{online:true},c.browser_token)).status,401);assert.equal(stores.get(c.id).get('invite').until,state.until);const renewed=await(await call(c.id+'/heartbeat',{online:true},a.agent_token)).json();assert.ok(renewed.expires_at>=Date.now()+IDLE_LEASE_MS-1000);const status=await(await call(c.id+'/status',undefined,c.browser_token)).json();assert.equal(status.expires_at,renewed.expires_at);assert.equal(status.connected,true);assert.equal((await call(c.id+'/disconnect',{},c.browser_token)).status,200);assert.equal((await call(c.id+'/heartbeat',{online:true},a.agent_token)).status,404);});
test('expired idle lease cannot be resurrected',async()=>{const {call,stores}=setup();const c=await(await call('create',{mode:'vps'})).json();const a=await(await call('claim',{code:c.code,mode:'vps'})).json();const s=stores.get(c.id).get('invite');s.until=Date.now()-1;stores.get(c.id).set('invite',s);assert.equal((await call(c.id+'/heartbeat',{online:true},a.agent_token)).status,401);});

test('only authorized opted-in profile counts are exposed, never account secrets',async()=>{const {call}=setup();const c=await(await call('create',{mode:'windows'})).json();const a=await(await call('claim',{mode:'windows',code:c.code})).json();assert.equal((await call(c.id+'/heartbeat',{online:true,profile_counts:{total:4,with_session:3,authorized:2,secret:'private'},session:'private'},a.agent_token)).status,200);const s=await(await call(c.id+'/status',undefined,c.browser_token)).json();assert.deepEqual(s.profile_counts,{total:4,with_session:3,authorized:2});assert.equal(s.session,undefined);assert.equal((await call(c.id+'/status',undefined,a.agent_token)).status,401);});
