function same(a,b) {
  if (typeof a !== "string" || typeof b !== "string" || a.length !== b.length) return false;
  let diff = 0;
  for (let i=0;i<a.length;i++) diff |= a.charCodeAt(i)^b.charCodeAt(i);
  return diff === 0;
}

function targetFor(path) {
  return path === "/api/status/windows" ? "WINDOWS" : path === "/api/status/vps" ? "VPS" : null;
}

function normalizeStatus(value) {
  if (!value || typeof value.online !== "boolean") throw new Error("Invalid health response");
  return {online:value.online, latency_ms:value.online && Number.isFinite(value.latency_ms) && value.latency_ms >= 0 && value.latency_ms <= 10000 ? Math.round(value.latency_ms) : null};
}
const PAGE="<!doctype html>\n<html lang=\"vi\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>DEXTER AUTO | Monitor</title><link rel=\"stylesheet\" href=\"/style.css\"></head>\n<body><main><header><span class=\"mark\">D</span><div><h1>DEXTER AUTO</h1><p>TRUNG TÂM GIÁM SÁT BACKEND</p></div></header>\n<section class=\"panel\"><h2>Trạng thái hệ thống</h2><p>Giám sát kết nối TCP local, không truy cập tài khoản Telegram.</p><div class=\"grid\"><article><h3>Windows PC</h3><strong id=\"windows\">Chưa kiểm tra</strong><p id=\"windows-detail\">—</p></article><article><h3>Ubuntu VPS</h3><strong id=\"vps\">Chưa kiểm tra</strong><p id=\"vps-detail\">—</p></article></div><button id=\"refresh\">Làm mới trạng thái</button><p id=\"updated\" aria-live=\"polite\"></p></section><footer>DEXTER · Read-only monitor · Dữ liệu nghiệp vụ vẫn lưu local</footer></main><script src=\"/app.js\" defer></script></body></html>";
const CSS=":root{color-scheme:dark light;font-family:system-ui,sans-serif;background:#181818;color:#e8e4dc}*{box-sizing:border-box}body{margin:0}main{max-width:960px;margin:auto;padding:clamp(16px,5vw,48px)}header{display:flex;align-items:center;gap:16px;margin-bottom:32px}.mark{display:grid;place-items:center;background:#cb795e;color:#161616;width:48px;height:48px;border-radius:10px;font-size:28px;font-weight:800}h1{font-size:26px;margin:0}header p,footer,p{color:#a9a59f;font-size:14px}.panel{border:1px solid #45423e;border-radius:12px;padding:24px;background:#222120}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,230px),1fr));gap:16px;margin:24px 0}article{border:1px solid #45423e;border-radius:10px;padding:20px}h3{margin-top:0}strong{display:block;overflow-wrap:anywhere}.online{color:#79c99b}.offline{color:#e09c82}button{font:inherit;color:#171717;background:#d99b81;border:0;border-radius:7px;padding:10px 18px;cursor:pointer}button:disabled{opacity:.6}footer{margin-top:24px}@media(prefers-color-scheme:light){:root{background:#f6f3ed;color:#26231e}.panel{background:#fff;border-color:#d9d2c8}article{border-color:#d9d2c8}header p,footer,p{color:#655d52}.online{color:#276943}.offline{color:#9b4632}}";
const UI="\"use strict\";\nconst button=document.getElementById(\"refresh\");\nasync function check(name){\n const label=document.getElementById(name),detail=document.getElementById(name+\"-detail\");\n label.textContent=\"Đang kiểm tra…\";label.className=\"\";detail.textContent=\"—\";\n try{\n   const res=await fetch(\"/api/status/\"+name,{cache:\"no-store\"});\n   const data=await res.json();\n   if(!res.ok){label.textContent=data.code===\"not_configured\"?\"Chưa cấu hình\":\"Không kết nối được monitor\";label.className=\"offline\";return;}\n   label.textContent=data.online?\"Cổng backend đang mở\":\"Backend offline\";\n   label.className=data.online?\"online\":\"offline\";\n   detail.textContent=data.latency_ms===null?\"—\":\"TCP local: \"+data.latency_ms+\" ms\";\n }catch{label.textContent=\"Không nhận được phản hồi\";label.className=\"offline\";}\n}\nasync function refresh(){button.disabled=true;try{await Promise.all([\"windows\",\"vps\"].map(check));document.getElementById(\"updated\").textContent=\"Cập nhật: \"+new Date().toLocaleString(\"vi-VN\");}finally{button.disabled=false;}}\nbutton.addEventListener(\"click\",refresh);refresh();\n";
const SECURITY={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY","Referrer-Policy":"no-referrer","Content-Security-Policy":"default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"};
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
 const pwd=env.DASHBOARD_PASSWORD;
 if(typeof pwd!=="string"||!/^[A-Za-z0-9]{32,}$/.test(pwd))return json({code:"not_configured"},503);
 if(!same(request.headers.get("Authorization"),"Basic "+btoa("dexter:"+pwd)))return reply("Unauthorized",401,"text/plain; charset=utf-8",{"WWW-Authenticate":'Basic realm="DEXTER monitor", charset="UTF-8"'});
 if(request.method!=="GET")return json({code:"read_only"},405);
 const path=new URL(request.url).pathname;
 if(path==="/")return reply(PAGE,200,"text/html; charset=utf-8");
 if(path==="/style.css")return reply(CSS,200,"text/css; charset=utf-8");
 if(path==="/app.js")return reply(UI,200,"application/javascript; charset=utf-8");
 const target=targetFor(path);
 return target?statusFor(target,env,fetcher):json({code:"not_found"},404);
}
export default {fetch(request,env){return handle(request,env);}};
export {same,targetFor,normalizeStatus};
