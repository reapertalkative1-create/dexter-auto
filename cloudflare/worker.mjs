import {routeInvite,InviteDevice} from "./invite.mjs";
export {InviteDevice};
import {PAGE,CSS,INIT,UI} from "./dashboard.mjs";
import {SYSTEM_LOG} from "./systemlog.mjs";
const SECURITY={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY","Referrer-Policy":"no-referrer","Content-Security-Policy":"default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self' http://127.0.0.1:18769/desktop/; frame-src http://127.0.0.1:18769/desktop/panel; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"};
function reply(body,status,type,extra={}){
 return new Response(body,{status,headers:{...SECURITY,"Content-Type":type,...extra}});
}
function json(body,status=200){return reply(JSON.stringify(body),status,"application/json; charset=utf-8");}
export async function handle(request,env){
 const path=new URL(request.url).pathname;
 if(path.startsWith("/api/invite/"))return routeInvite(request,env);
 if(request.method!=="GET")return json({code:"read_only"},405);
 if(path==="/")return reply(PAGE,200,"text/html; charset=utf-8");
 if(path==="/favicon.svg")return reply("<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 64 64\"><rect width=\"64\" height=\"64\" rx=\"14\" fill=\"#191916\"/><g fill=\"none\" stroke=\"#FB7631\" stroke-width=\"4\" stroke-linecap=\"round\" stroke-linejoin=\"round\"><path d=\"M18 12h-7l-5 40h7M46 12h7l-5 40h-7M21 23l10 9-12 9M34 43h11\"/></g></svg>",200,"image/svg+xml");
 if(path==="/style.css")return reply(CSS,200,"text/css; charset=utf-8");
 if(path==="/theme-init.js")return reply(INIT,200,"application/javascript; charset=utf-8");
 if(path==="/app.js")return reply(UI,200,"application/javascript; charset=utf-8");
 if(path==="/system-log.js")return reply(SYSTEM_LOG,200,"application/javascript; charset=utf-8");
 return json({code:"not_found"},404);
}
export default {fetch(request,env){return handle(request,env);}};
