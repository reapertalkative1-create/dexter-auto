import test from 'node:test';
import assert from 'node:assert/strict';
import {handle,normalizeStatus,targetFor} from './worker.mjs';
const password='A'.repeat(40);
const env={DASHBOARD_PASSWORD:password,WINDOWS_HEALTH_URL:'https://monitor.example.org/health',WINDOWS_HEALTH_TOKEN:'B'.repeat(40),WINDOWS_ACCESS_ID:'fake-id',WINDOWS_ACCESS_SECRET:'fake-secret'};
const req=(path,method='GET',auth=true)=>new Request('https://dashboard.example.org'+path,{method,headers:auth?{Authorization:'Basic '+btoa('dexter:'+password)}:{}});
test('fail closed and authenticate',async()=>{
 assert.equal((await handle(req('/'),{})).status,503);
 assert.equal((await handle(req('/','GET',false),env)).status,401);
 assert.equal((await handle(req('/'),env)).status,200);
});
test('fixed read-only routes',async()=>{
 assert.equal((await handle(req('/api/state'),env)).status,404);
 assert.equal((await handle(req('/api/status/windows','POST'),env)).status,405);
 assert.equal((await handle(req('/api/status/vps'),env)).status,503);
 assert.equal(targetFor('/api/state'),null);
});
test('authenticated fixed origin and strict response',async()=>{
 let called=0;
 const res=await handle(req('/api/status/windows'),env,async(url,options)=>{
  called++;
  assert.equal(url,env.WINDOWS_HEALTH_URL);
  assert.equal(options.redirect,'error');
  assert.equal(options.headers.Authorization,'Bearer '+env.WINDOWS_HEALTH_TOKEN);
  return Response.json({online:true,latency_ms:12,secret:'never forward'});
 });
 assert.equal(called,1);
 assert.deepEqual(await res.json(),{online:true,latency_ms:12});
 assert.throws(()=>normalizeStatus({online:'yes'}));
});
test('reject unsafe origin and malformed response',async()=>{
 const noFetch=async()=>{throw Error('unexpected fetch');};
 assert.equal((await handle(req('/api/status/windows'),{...env,WINDOWS_HEALTH_URL:'http://example.org/health'},noFetch)).status,502);
 assert.equal((await handle(req('/api/status/windows'),env,async()=>Response.json({online:'yes'}))).status,502);
});
