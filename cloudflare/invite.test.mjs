import test from 'node:test';
import assert from 'node:assert/strict';
import {routeInvite,InviteDevice,IDLE_LEASE_MS} from './invite.mjs';
function setup(){
 const objects=new Map(), stores=new Map();
 const env={INVITE_DEVICES:{idFromName:n=>n,get:n=>{
  if(!objects.has(n)){const m=new Map();stores.set(n,m);const s={get:async k=>structuredClone(m.get(k)),put:async(k,v)=>m.set(k,structuredClone(v)),delete:async k=>m.delete(k),deleteAll:async()=>m.clear(),setAlarm:async()=>{}};s.transaction=async fn=>fn(s);objects.set(n,new InviteDevice({storage:s}));}return objects.get(n);
 }}};
 const call=(path,b,auth='',ip='test',origin='https://example.test')=>routeInvite(new Request('https://example.test/api/invite/'+path,{method:path.endsWith('/status')||(path.endsWith('/workspace')&&b===undefined)?'GET':'POST',headers:{'Content-Type':'application/json','Authorization':'Bearer '+auth,'Origin':origin,'CF-Connecting-IP':ip},...(b===undefined?{}:{body:JSON.stringify(b)})}),env);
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

test('device-scoped administrative workspace supports CRUD backup and revision conflicts',async()=>{const {call}=setup();const c=await(await call('create',{mode:'windows'})).json();const d=await(await call('create',{mode:'vps'})).json();const agent=await(await call('claim',{mode:'windows',code:c.code})).json();await call('claim',{mode:'vps',code:d.code});const read=()=>call(c.id+'/workspace',undefined,c.browser_token);const write=(b,token=c.browser_token,origin='https://example.test')=>call(c.id+'/workspace',b,token,'test',origin);assert.equal((await write({op:'add'},agent.agent_token)).status,401);assert.equal((await write({op:'add'},d.browser_token)).status,401);assert.equal((await write({op:'add'},c.browser_token,'https://evil.test')).status,403);const start=await(await write({op:'add',type:'profile',revision:0,value:{label:'Personal',state:'active',secret:'discard'}})).json();assert.equal(start.profiles.length,1);assert.equal(start.profiles[0].secret,undefined);assert.deepEqual(await(await read()).json(),start);assert.equal((await call(c.id+'/workspace',undefined,agent.agent_token)).status,401);assert.equal((await call(c.id+'/workspace',undefined,d.browser_token)).status,401);assert.equal((await write({op:'add',type:'task',revision:0,value:{label:'Check',state:'pending'}})).status,409);const next=await(await write({op:'add',type:'task',revision:1,value:{label:'Check',state:'pending'}})).json();assert.equal(next.tasks.length,1);const edited=await(await write({op:'edit',type:'task',id:next.tasks[0].id,revision:2,value:{label:'Check',state:'done'}})).json();assert.equal(edited.tasks[0].state,'done');const restored=await(await write({op:'restore',revision:3,data:{profiles:[],tasks:edited.tasks}})).json();assert.equal(restored.profiles.length,0);const removed=await(await write({op:'remove',type:'task',id:edited.tasks[0].id,revision:4})).json();assert.equal(removed.tasks.length,0);assert.equal((await call(c.id+'/disconnect',{},c.browser_token)).status,200);assert.equal((await write({op:'add'})).status,404);});

test('telemetry schema filters unknown data and invalid metrics',async()=>{
 const {call}=setup();
 const c=await(await call('create',{mode:'windows'})).json();
 const a=await(await call('claim',{mode:'windows',code:c.code})).json();
 const post=payload=>call(c.id+'/heartbeat',payload,a.agent_token);
 const read=async()=>(await call(c.id+'/status',undefined,c.browser_token)).json();
 assert.equal((await post({online:true,latency_ms:1.23,cpu_percent:200,ram_percent:30,session:'secret'})).status,200);
 let status=await read();
 assert.equal(status.latency_ms,1.2);assert.equal(status.cpu_percent,null);assert.equal(status.ram_percent,30);assert.equal(status.session,undefined);
 assert.equal((await post({online:'yes'})).status,400);
});

test('paired account list only returns display fields and clears on opt-out',async()=>{
 const {call}=setup();
 const c=await(await call('create',{mode:'windows'})).json();
 const a=await(await call('claim',{mode:'windows',code:c.code})).json();
 const post=accounts=>call(c.id+'/heartbeat',{online:false,accounts},a.agent_token);
 const read=async()=> (await call(c.id+'/status',undefined,c.browser_token)).json();
 const rows=Array.from({length:50},(_,i)=>({name:"Tên thử",username:"qa",slot:i+1,state:"saved",checked:1}));
 assert.equal((await post([...rows.map(r=>({...r,phone:"private",token:"secret"}))])).status,200);
 assert.deepEqual((await read()).accounts,rows);
 await post([rows[0],rows[0],{...rows[1],state:"invalid"}]);
 assert.deepEqual((await read()).accounts,[rows[0]]);
 await post(undefined);assert.equal((await read()).accounts,null);
});
