import test from 'node:test';
import assert from 'node:assert/strict';
import {routePair,PairDevice,cleanMetrics} from './pairing.mjs';
const enrollment='a'.repeat(64);
function setup(){
 const store=new Map();
 const storage={get:async k=>structuredClone(store.get(k)),put:async(k,v)=>store.set(k,structuredClone(v)),transaction:async fn=>fn(storage)};
 const objects=new Map(), env={BACKEND_ENROLL_TOKEN:enrollment};
 env.PAIR_DEVICES={idFromName:n=>n,get:n=>{if(!objects.has(n))objects.set(n,new PairDevice({storage:n==='windows'?storage:{...storage}},env));return objects.get(n)}};
 // Distinct storage for each object in tests too.
 env.PAIR_DEVICES.get=n=>{if(!objects.has(n)){const m=new Map();const st=n==='windows'?storage:{get:async k=>structuredClone(m.get(k)),put:async(k,v)=>m.set(k,structuredClone(v))};st.transaction=async fn=>fn(st);objects.set(n,new PairDevice({storage:st},env));}return objects.get(n);};
 const call=async(action,auth='',body,device='windows',origin='https://dexter.example')=>routePair(new Request('https://dexter.example/api/pair/'+device+'/'+action,{method:action==='status'?'GET':'POST',headers:{Authorization:'Bearer '+auth,Origin:origin,'Content-Type':'application/json'},...(body===undefined?{}:{body:JSON.stringify(body)})}),env);
 return {call,store};
}
test('enrollment, one-use pairing, isolated and revocable session',async()=>{
 const {call}=setup();
 assert.equal((await call('register','b'.repeat(64))).status,401);
 const reg=await (await call('register',enrollment)).json();
 assert.match(reg.pair_code,/^[a-f0-9]{32}$/);
 assert.equal((await call('status',reg.agent_token)).status,401);
 assert.equal((await call('heartbeat',reg.agent_token,{online:true,latency_ms:2,cpu_percent:12,ram_percent:40,secret:'x'})).status,200);
 assert.equal((await call('redeem','',{code:reg.pair_code},'windows','https://evil.example')).status,403);
 const pair=await (await call('redeem','',{code:reg.pair_code})).json();
 assert.match(pair.session_token,/^[a-f0-9]{64}$/);
 assert.equal((await call('redeem','',{code:reg.pair_code})).status,401);
 const status=await (await call('status',pair.session_token)).json();
 assert.equal(status.connected,true);assert.equal(status.cpu_percent,12);assert.equal(status.secret,undefined);
 assert.equal((await call('status',pair.session_token,undefined,'vps')).status,404);
 assert.equal((await call('heartbeat',pair.session_token,{online:true})).status,401);
 assert.equal((await call('disconnect',pair.session_token)).status,200);
 assert.equal((await call('status',pair.session_token)).status,401);
});
test('expiry, stale telemetry, registration rotates credentials',async()=>{
 const {call,store}=setup();
 let reg=await (await call('register',enrollment)).json();
 const expired=store.get('state');expired.pairUntil=Date.now()-1;store.set('state',expired);
 assert.equal((await call('redeem','',{code:reg.pair_code})).status,401);
 const oldAgent=reg.agent_token;reg=await (await call('register',enrollment)).json();
 assert.equal((await call('heartbeat',oldAgent,{online:true})).status,401);
 const p=await (await call('redeem','',{code:reg.pair_code})).json();
 await call('heartbeat',reg.agent_token,{online:true,latency_ms:2});
 const state=store.get('state');state.lastSeen=Date.now()-91000;store.set('state',state);
 const stale=await (await call('status',p.session_token)).json();assert.equal(stale.connected,false);assert.equal(stale.latency_ms,null);
 state.sessionUntil=Date.now()-1;store.set('state',state);assert.equal((await call('status',p.session_token)).status,401);
});
test('telemetry schema filters unknown data and invalid metrics',()=>{
 assert.deepEqual(cleanMetrics({online:true,latency_ms:1.23,cpu_percent:200,ram_percent:30,session:'secret'}),{online:true,latency_ms:1.2,cpu_percent:null,ram_percent:30});
 assert.equal(cleanMetrics({online:'yes'}),null);
});

test('agent-created code, rotation without re-enrollment',async()=>{
 const {call}=setup(),code='1'.repeat(32),next='2'.repeat(32);
 const hash=async s=>Buffer.from(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(s))).toString('hex');
 const reg=await (await call('register',enrollment,{pair_hash:await hash(code)})).json();
 assert.equal(reg.pair_code,undefined);
 const session=await (await call('redeem','',{code})).json();
 assert.match(session.session_token,/^[a-f0-9]{64}$/);
 assert.equal((await call('refresh',session.session_token,{pair_hash:await hash(next)})).status,401);
 assert.equal((await call('refresh',reg.agent_token,{pair_hash:await hash(next)})).status,200);
 assert.equal((await call('status',session.session_token)).status,200);
 assert.equal((await call('redeem','',{code})).status,401);
 assert.equal((await call('redeem','',{code:next})).status,200);
 assert.equal((await call('status',session.session_token)).status,401);
});

test('100 complete pairing cycles in isolated mock storage',async t=>{
 const {call}=setup();
 const seen=new Set();
 const hash=async s=>Buffer.from(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(s))).toString('hex');
 let agent=null;
 for(let i=0;i<100;i++){
  await t.test('cycle '+(i+1),async()=>{
   const code=Buffer.from(crypto.getRandomValues(new Uint8Array(16))).toString('hex');
   assert.ok(!seen.has(code));seen.add(code);
   if(!agent){const r=await call('register',enrollment,{pair_hash:await hash(code)});assert.equal(r.status,200);agent=(await r.json()).agent_token;}
   else assert.equal((await call('refresh',agent,{pair_hash:await hash(code)})).status,200);
   assert.equal((await call('heartbeat',agent,{online:true,latency_ms:3,cpu_percent:i,ram_percent:42})).status,200);
   const redeemed=await call('redeem','',{code});assert.equal(redeemed.status,200);
   const session=(await redeemed.json()).session_token;
   assert.equal((await call('redeem','',{code})).status,401);
   const status=await (await call('status',session)).json();
   assert.equal(status.online,true);assert.equal(status.cpu_percent,i);
   assert.equal((await call('disconnect',session)).status,200);
   assert.equal((await call('status',session)).status,401);
  });
 }
});
