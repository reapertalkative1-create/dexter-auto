// Fixed two-device telemetry only. No arbitrary RPC or Telegram APIs.
const keyPattern=/^[a-f0-9]{64}$/;
const pairPattern=/^[a-f0-9]{32}$/;
const PAIR_TTL=600000, SESSION_TTL=86400000, HEARTBEAT_TTL=90000;
const response=(data,status=200)=>Response.json(data,{status,headers:{"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"}});
const error=(code,status)=>response({code},status);
function token(bytes=32){return Array.from(crypto.getRandomValues(new Uint8Array(bytes)),n=>n.toString(16).padStart(2,"0")).join("");}
async function digest(value){return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(value))),n=>n.toString(16).padStart(2,"0")).join("");}
function equal(a,b){if(typeof a!=="string"||typeof b!=="string"||a.length!==b.length)return false;let d=0;for(let i=0;i<a.length;i++)d|=a.charCodeAt(i)^b.charCodeAt(i);return d===0;}
const validNumber=(v,max)=>typeof v==="number"&&Number.isFinite(v)&&v>=0&&v<=max?Math.round(v*10)/10:null;
export function cleanMetrics(v){
 if(!v||typeof v.online!=="boolean")return null;
 return {online:v.online,latency_ms:v.online?validNumber(v.latency_ms,10000):null,cpu_percent:validNumber(v.cpu_percent,100),ram_percent:validNumber(v.ram_percent,100)};
}
async function readJson(req){
 if(req.headers.get("Content-Type")?.split(";")[0]!=="application/json")throw Error("type");
 const reader=req.body?.getReader();if(!reader)throw Error("body");
 let size=0,chunks=[];try{while(true){const {done,value}=await reader.read();if(done)break;size+=value.length;if(size>2048){await reader.cancel();throw Error("size")}chunks.push(value)}}finally{reader.releaseLock()}
 const data=new Uint8Array(size);let offset=0;for(const chunk of chunks){data.set(chunk,offset);offset+=chunk.length;}return JSON.parse(new TextDecoder().decode(data));
}
const bearer=req=>req.headers.get("Authorization")?.match(/^Bearer ([a-f0-9]{64})$/)?.[1]||"";
export async function routePair(req,env){
 const path=new URL(req.url).pathname;
 const match=path.match(/^\/api\/pair\/(windows|vps)\/(register|heartbeat|redeem|status|disconnect|refresh)$/);
 if(!match)return error("not_found",404);
 const [,device,action]=match;
 if(req.method!==(action==="status"?"GET":"POST"))return error("method",405);
 if(!env.PAIR_DEVICES)return error("not_configured",503);
 if(action==="register"){
   if(!keyPattern.test(env.BACKEND_ENROLL_TOKEN||""))return error("not_configured",503);
   if(!equal(bearer(req),env.BACKEND_ENROLL_TOKEN))return error("unauthorized",401);
 }
 if(["heartbeat","status","disconnect","refresh"].includes(action)&&!bearer(req))return error("unauthorized",401);
 if(action==="redeem"&&req.headers.get("Origin")!==new URL(req.url).origin)return error("origin",403);
 if(action==="disconnect"&&req.headers.get("Origin")!==new URL(req.url).origin)return error("origin",403);
 // Forward only this fixed operation to the device-specific object.
 const stub=env.PAIR_DEVICES.get(env.PAIR_DEVICES.idFromName(device));
 return stub.fetch(req);
}
export class PairDevice {
 constructor(ctx,env){this.storage=ctx.storage;this.env=env;}
 async fetch(req){
  const action=new URL(req.url).pathname.split("/").pop();
  const now=Date.now();
  if(action==="register"){
   if(!keyPattern.test(this.env.BACKEND_ENROLL_TOKEN||"")||!equal(bearer(req),this.env.BACKEND_ENROLL_TOKEN))return error("unauthorized",401);
   let input={};if(req.body){try{input=await readJson(req)}catch{return error("bad_body",400)}}
   if(input?.pair_hash!==undefined&&!keyPattern.test(input.pair_hash))return error("bad_code",400);
   const agent=token(),code=input?.pair_hash?null:token(16);
   const state={agentHash:await digest(agent),pairHash:input?.pair_hash||await digest(code),pairUntil:now+PAIR_TTL,sessionHash:null,sessionUntil:0,lastSeen:0,metrics:null};
   await this.storage.put("state",state);
   return response({agent_token:agent,...(code?{pair_code:code}:{}),pair_expires_at:state.pairUntil});
  }
  let body=null,authHash=null,session=null,sessionHash=null;
  if(action==="redeem"||action==="heartbeat"||action==="refresh"){
    try{body=await readJson(req)}catch{return error("bad_body",400)}
  }
  if(action==="redeem"){
    if(typeof body?.code!=="string"||!pairPattern.test(body.code))return error("bad_code",400);
    authHash=await digest(body.code);session=token();sessionHash=await digest(session);
  } else {
    const auth=bearer(req);if(!auth)return error("unauthorized",401);
    authHash=await digest(auth);
  }
  const metrics=action==="heartbeat"?cleanMetrics(body):null;
  if(action==="heartbeat"&&!metrics)return error("bad_metrics",400);
  if(action==="refresh"&&!keyPattern.test(body?.pair_hash||""))return error("bad_code",400);
  // Transaction serializes one-time redemption, replacement and revocation.
  const result=await this.storage.transaction(async tx=>{
   const s=await tx.get("state");
   if(!s)return [404,{code:"not_registered"}];
   if(action==="refresh"){
    if(!equal(s.agentHash,authHash))return [401,{code:"unauthorized"}];
    s.pairHash=body.pair_hash;s.pairUntil=now+PAIR_TTL;await tx.put("state",s);return [200,{pair_expires_at:s.pairUntil}];
   }
   if(action==="heartbeat"){
    if(!equal(s.agentHash,authHash))return [401,{code:"unauthorized"}];
    s.metrics=metrics;s.lastSeen=now;await tx.put("state",s);return [200,{ok:true}];
   }
   if(action==="redeem"){
    if(!s.pairHash||now>=s.pairUntil||!equal(s.pairHash,authHash))return [401,{code:"invalid_or_expired"}];
    s.pairHash=null;s.pairUntil=0;s.sessionHash=sessionHash;s.sessionUntil=now+SESSION_TTL;
    await tx.put("state",s);return [200,{session_token:session,expires_at:s.sessionUntil}];
   }
   if(!s.sessionHash||now>=s.sessionUntil||!equal(s.sessionHash,authHash))return [401,{code:"session_expired"}];
   if(action==="disconnect"){s.sessionHash=null;s.sessionUntil=0;await tx.put("state",s);return [200,{ok:true}];}
   if(action==="status"){
    const connected=s.lastSeen>0&&now-s.lastSeen<HEARTBEAT_TTL;
    return [200,{connected,last_seen:s.lastSeen||null,online:connected&&s.metrics?.online===true,latency_ms:connected?s.metrics?.latency_ms??null:null,cpu_percent:connected?s.metrics?.cpu_percent??null:null,ram_percent:connected?s.metrics?.ram_percent??null:null}];
   }
   return [404,{code:"not_found"}];
  });
  return response(result[1],result[0]);
 }
}
