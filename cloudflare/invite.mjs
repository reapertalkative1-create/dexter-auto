// Isolated, read-only monitoring invites. No backend RPC.
import {emptyWorkspace,changeWorkspace} from "./workspace.mjs";
export const IDLE_LEASE_MS=30*24*60*60*1000;
const validNumber=(v,max)=>typeof v==="number"&&Number.isFinite(v)&&v>=0&&v<=max?Math.round(v*10)/10:null;
function cleanMetrics(v){
 if(!v||typeof v.online!=="boolean")return null;
 return {online:v.online,latency_ms:v.online?validNumber(v.latency_ms,10000):null,cpu_percent:validNumber(v.cpu_percent,100),ram_percent:validNumber(v.ram_percent,100)};
}
const RENEW_THRESHOLD_MS=7*24*60*60*1000;
const HEX=/^[a-f0-9]{64}$/, CODE=/^[a-f0-9]{32}$/;
const random=n=>Array.from(crypto.getRandomValues(new Uint8Array(n)),x=>x.toString(16).padStart(2,"0")).join("");
const hash=async x=>Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(x))),n=>n.toString(16).padStart(2,"0")).join("");
const eq=(a,b)=>{if(typeof a!=="string"||typeof b!=="string"||a.length!==b.length)return false;let d=0;for(let i=0;i<a.length;i++)d|=a.charCodeAt(i)^b.charCodeAt(i);return d===0};
const out=(body,status=200)=>Response.json(body,{status,headers:{"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"}});
const err=(code,status)=>out({code},status);
const bearer=req=>req.headers.get("Authorization")?.match(/^Bearer ([a-f0-9]{64})$/)?.[1]||"";
async function body(req,limit=2048){
 if(req.headers.get("Content-Type")?.split(";")[0]!=="application/json")throw Error("type");
 const reader=req.body?.getReader();if(!reader)throw Error("body");
 const chunks=[];let n=0;
 try{for(;;){const {done,value}=await reader.read();if(done)break;n+=value.length;if(n>limit){await reader.cancel();throw Error("large")}chunks.push(value)}}finally{reader.releaseLock()}
 const bytes=new Uint8Array(n);let p=0;for(const c of chunks){bytes.set(c,p);p+=c.length}return JSON.parse(new TextDecoder().decode(bytes));
}
export async function routeInvite(req,env){
 const url=new URL(req.url),path=url.pathname;
 const m=path.match(/^\/api\/invite\/(create|claim)$/)||path.match(/^\/api\/invite\/([a-f0-9]{64})\/(status|heartbeat|disconnect|workspace)$/);
 if(!m)return err("not_found",404);
 const action=m[2]||m[1],id=m[2]?m[1]:null;
 if(action==="workspace"?!["GET","POST"].includes(req.method):req.method!==(action==="status"?"GET":"POST"))return err("method",405);
 if(!env.INVITE_DEVICES)return err("not_configured",503);
 if((["create","disconnect"].includes(action)||(action==="workspace"&&req.method==="POST"))&&req.headers.get("Origin")!==url.origin)return err("origin",403);
 const stub=name=>env.INVITE_DEVICES.get(env.INVITE_DEVICES.idFromName(name));
 const call=(name,act,data)=>stub(name).fetch(new Request("https://internal.invalid/"+act,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)}));
 if(action==="create"||action==="claim"){
   let b;try{b=await body(req)}catch{return err("bad_body",400)}
   if(action==="create"){
     if(!["windows","vps"].includes(b?.mode))return err("bad_mode",400);
     const ip=req.headers.get("CF-Connecting-IP")||"unknown";
     const local=await call("quota:"+await hash(ip),"quota",{limit:5,window:600000});
     if(!local.ok)return err("rate_limit",429);
     const global=await call("quota:global","quota",{limit:60,window:60000});
     if(!global.ok)return err("rate_limit",429);
     const code=random(16),browser=random(32),key=await hash(code);
     const result=await call(key,"create",{browserHash:await hash(browser),mode:b.mode});
     if(!result.ok)return err("create_failed",503);
     const d=await result.json();
     return out({code,id:key,browser_token:browser,expires_at:d.expires_at});
   }
   if(typeof b?.code!=="string"||!CODE.test(b.code))return err("bad_code",400);
   // Bound unauthenticated claims before allocating per-code objects.
   const ip=req.headers.get("CF-Connecting-IP")||"unknown";
   const quota=await call("claim-quota:"+await hash(ip),"quota",{limit:20,window:600000});
   if(!quota.ok)return err("rate_limit",429);
   const key=await hash(b.code);
   const result=await call(key,"claim",{mode:b.mode});
   if(!result.ok)return result;
   return out({...await result.json(),id:key});
 }
 const auth=bearer(req);if(!auth)return err("unauthorized",401);
 let metrics=null;if(action==="heartbeat"){try{const raw=await body(req,32768);metrics=cleanMetrics(raw);if(metrics){
 if(Array.isArray(raw.accounts)&&raw.accounts.length<=200){
  const seen=new Set();
  metrics.accounts=[];
  for(const r of raw.accounts){
   if(!r||!Number.isInteger(r.slot)||r.slot<1||r.slot>100000||seen.has(r.slot)||
      !["live","saved","reauth","unknown"].includes(r.state)||typeof r.name!=="string"||
      typeof r.username!=="string"||!/^\w{0,32}$/.test(r.username)||!Number.isSafeInteger(r.checked)||r.checked<0||r.checked>1e10)continue;
   seen.add(r.slot);
   metrics.accounts.push({slot:r.slot,name:r.name.slice(0,80),username:r.username,state:r.state,checked:r.checked});
  }
 }
 const p=raw.profile_counts;if(p&&[p.total,p.with_session,p.authorized].every(n=>Number.isInteger(n)&&n>=0&&n<=100000)&&p.authorized<=p.with_session&&p.with_session<=p.total)metrics.profile_counts={total:p.total,with_session:p.with_session,authorized:p.authorized};}}catch{}if(!metrics)return err("bad_metrics",400)}
 let mutation=null;if(action==="workspace"&&req.method==="POST"){try{mutation=await body(req,32768);if(!mutation||typeof mutation!=="object"||Array.isArray(mutation))throw Error("body")}catch{return err("bad_body",400)}}
 return call(id,action,{authHash:await hash(auth),metrics,mutation,write:req.method==="POST"});
}
export class InviteDevice{
 constructor(ctx){this.storage=ctx.storage}
 async alarm(){
  const next=await this.storage.transaction(async tx=>{
   const s=await tx.get("invite"),q=await tx.get("quota");
   const deadline=s?(s.until||s.expires):q?.until;
   if(deadline&&deadline>Date.now())return deadline;
   await tx.delete("invite");await tx.delete("quota");await tx.delete("workspace");return 0;
  });
  if(next)await this.storage.setAlarm(next+1000);
 }
 async fetch(req){
  const action=new URL(req.url).pathname.slice(1),now=Date.now();
  let b;try{b=await req.json()}catch{return err("bad_body",400)}
  if(action==="quota"){
   const r=await this.storage.transaction(async tx=>{
    let s=await tx.get("quota");if(!s||now>=s.until)s={count:0,until:now+b.window};
    if(s.count>=b.limit)return [false,s.until];
    s.count++;await tx.put("quota",s);return [true,s.until];
   });
   if(r[0])await this.storage.setAlarm(r[1]+1000);
   return r[0]?out({ok:true}):err("rate_limit",429);
  }
  if(action==="create"){
   const r=await this.storage.transaction(async tx=>{
    if(await tx.get("invite"))return null;
    const s={mode:b.mode,browserHash:b.browserHash,agentHash:null,expires:now+600000,until:0,lastSeen:0,metrics:null};
    await tx.put("invite",s);return s;
   });
   if(!r)return err("exists",409);
   await this.storage.setAlarm(r.expires+1000);
   return out({expires_at:r.expires});
  }
  const agent=action==="claim"?random(32):null,agentHash=agent?await hash(agent):null;
  const r=await this.storage.transaction(async tx=>{
   const s=await tx.get("invite");if(!s)return [404,{code:"invalid_or_expired"}];
   if(action==="claim"){
    if(s.agentHash||now>=s.expires||s.mode!==b.mode)return [401,{code:"invalid_or_expired"}];
    s.agentHash=agentHash;s.until=now+IDLE_LEASE_MS;await tx.put("invite",s);
    return [200,{agent_token:agent,expires_at:s.until}];
   }
   if(action==="status"||action==="disconnect"){
    if(!eq(s.browserHash,b.authHash)||now>=(s.until||s.expires))return [401,{code:"session_expired"}];
    if(action==="disconnect"){await tx.delete("invite");await tx.delete("workspace");return [200,{ok:true}]}
    const connected=!!s.agentHash&&s.lastSeen>0&&now-s.lastSeen<90000;
    return [200,{claimed:!!s.agentHash,connected,expires_at:s.until||s.expires,online:connected&&s.metrics?.online===true,cpu_percent:connected?s.metrics?.cpu_percent??null:null,ram_percent:connected?s.metrics?.ram_percent??null:null,latency_ms:connected?s.metrics?.latency_ms??null:null,accounts:connected?s.metrics?.accounts??null:null,profile_counts:connected?s.metrics?.profile_counts??null:null}];
   }
   if(action==="workspace"){
    if(!s.agentHash||now>=s.until||!eq(s.browserHash,b.authHash))return [401,{code:"unauthorized"}];
    const current=await tx.get("workspace")||emptyWorkspace();
    if(!b.write)return [200,current];
    let next;try{next=changeWorkspace(current,b.mutation,random(16))}catch{return [400,{code:"invalid_workspace"}]}
    if(!next)return [409,{code:"revision_conflict"}];
    await tx.put("workspace",next);return [200,next];
   }
   if(action==="heartbeat"){
    if(!s.agentHash||now>=s.until||!eq(s.agentHash,b.authHash))return [401,{code:"session_expired"}];
    s.metrics=b.metrics;s.lastSeen=now;
    const renewed=s.until-now<IDLE_LEASE_MS-RENEW_THRESHOLD_MS;
    if(renewed)s.until=now+IDLE_LEASE_MS;
    await tx.put("invite",s);return [200,{ok:true,expires_at:s.until},renewed?s.until:0];
   }
   return [404,{code:"not_found"}];
  });
  if(action==="claim"&&r[0]===200)await this.storage.setAlarm(r[1].expires_at+1000);
  if(action==="heartbeat"&&r[2])await this.storage.setAlarm(r[2]+1000);
  return out(r[1],r[0]);
 }
}
