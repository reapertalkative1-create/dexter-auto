import {routeInvite,InviteDevice} from "./invite.mjs";
export {InviteDevice};
import {PAGE,CSS,INIT,UI} from "./dashboard.mjs";
import {routePair,PairDevice} from "./pairing.mjs";
export {PairDevice};
function targetFor(path) {
  return path === "/api/status/windows" ? "WINDOWS" : path === "/api/status/vps" ? "VPS" : null;
}

function normalizeStatus(value) {
  if (!value || typeof value.online !== "boolean") throw new Error("Invalid health response");
  return {online:value.online, latency_ms:value.online && Number.isFinite(value.latency_ms) && value.latency_ms >= 0 && value.latency_ms <= 10000 ? Math.round(value.latency_ms) : null};
}
const SECURITY={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY","Referrer-Policy":"no-referrer","Content-Security-Policy":"default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self' http://127.0.0.1:18769/desktop/; frame-src http://127.0.0.1:18769/desktop/panel; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"};
function reply(body,status,type,extra={}){
 return new Response(body,{status,headers:{...SECURITY,"Content-Type":type,...extra}});
}
function json(body,status=200){return reply(JSON.stringify(body),status,"application/json; charset=utf-8");}
async function statusFor(key,env,fetcher){
 const raw=env[key+"_HEALTH_URL"],token=env[key+"_HEALTH_TOKEN"],id=env[key+"_ACCESS_ID"],secret=env[key+"_ACCESS_SECRET"];
 if(!raw||!token||!id||!secret||token.length<32)return json({code:"not_configured"},503);
 try{
   const url=new URL(raw);
   if(url.protocol!=="https:"||url.port||url.username||url.password||url.pathname!=="/health"||url.search||url.hash)throw new Error("invalid URL");
   const controller=new AbortController(), timer=setTimeout(()=>controller.abort(),5000);
   try{
     const res=await fetcher(url.href,{method:"GET",redirect:"error",headers:{"Authorization":"Bearer "+token,"CF-Access-Client-Id":id,"CF-Access-Client-Secret":secret,"Accept":"application/json"},signal:controller.signal});
     if(!res.ok)throw new Error("monitor rejected");
     return json(normalizeStatus(await res.json()));
   }finally{clearTimeout(timer);}
 }catch{return json({code:"monitor_unreachable"},502);}
}
export async function handle(request,env,fetcher=fetch){
 if(new URL(request.url).pathname.startsWith("/api/invite/"))return routeInvite(request,env);
 if(new URL(request.url).pathname.startsWith("/api/pair/"))return routePair(request,env);
 if(request.method!=="GET")return json({code:"read_only"},405);
 const path=new URL(request.url).pathname;
 if(path==="/")return reply(PAGE,200,"text/html; charset=utf-8");
 if(path==="/favicon.svg")return reply("<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 64 64\"><rect width=\"64\" height=\"64\" rx=\"14\" fill=\"#191916\"/><g fill=\"none\" stroke=\"#FB7631\" stroke-width=\"4\" stroke-linecap=\"round\" stroke-linejoin=\"round\"><path d=\"M18 12h-7l-5 40h7M46 12h7l-5 40h-7M21 23l10 9-12 9M34 43h11\"/></g></svg>",200,"image/svg+xml");
 if(path==="/style.css")return reply(CSS,200,"text/css; charset=utf-8");
 if(path==="/theme-init.js")return reply(INIT,200,"application/javascript; charset=utf-8");
 if(path==="/app.js")return reply(UI,200,"application/javascript; charset=utf-8");
 const target=targetFor(path);
 return target?statusFor(target,env,fetcher):json({code:"not_found"},404);
}
export default {fetch(request,env){return handle(request,env);}};
export {targetFor,normalizeStatus};
