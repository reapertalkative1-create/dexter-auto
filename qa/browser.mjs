import {chromium} from "playwright";
import {createServer} from "node:http";
import {readFileSync,mkdirSync,writeFileSync} from "node:fs";
import assert from "node:assert/strict";
import {handle} from "../cloudflare/worker.mjs";
import {InviteDevice} from "../cloudflare/invite.mjs";
const shard=Number(process.argv[2]||0), mobile=process.argv[3]==="mobile";
const results=[];
let objects=new Map();
function storage(){const m=new Map();let chain=Promise.resolve();const s={get:async k=>structuredClone(m.get(k)),put:async(k,v)=>m.set(k,structuredClone(v)),delete:async k=>m.delete(k),deleteAll:async()=>m.clear(),setAlarm:async()=>{}};s.transaction=fn=>{const run=chain.then(()=>fn(s));chain=run.catch(()=>{});return run};return s}
const env={INVITE_DEVICES:{idFromName:n=>n,get:n=>{if(!objects.has(n))objects.set(n,new InviteDevice({storage:storage()}));return objects.get(n)}}};
const server=createServer(async(req,res)=>{try{const chunks=[];for await(const c of req)chunks.push(c);const input=new Request("http://"+req.headers.host+req.url,{method:req.method,headers:req.headers,...(["GET","HEAD"].includes(req.method)?{}:{body:Buffer.concat(chunks)})});const out=await handle(input,env);res.writeHead(out.status,Object.fromEntries(out.headers));res.end(Buffer.from(await out.arrayBuffer()))}catch(e){res.writeHead(500);res.end("Test adapter error")}});
await new Promise(r=>server.listen(0,"127.0.0.1",r));
const base="http://127.0.0.1:"+server.address().port;
const browser=await chromium.launch({headless:true});
mkdirSync("qa-results",{recursive:true});
try{
 for(let i=0;i<25;i++){
  const cycle=shard*25+i+1,start=Date.now();objects=new Map();
  const context=await browser.newContext({viewport:mobile?{width:390,height:844}:{width:1440,height:900},reducedMotion:"reduce",acceptDownloads:true});
  const page=await context.newPage();page.setDefaultTimeout(7000);
  const errors=[];page.on("pageerror",e=>errors.push(String(e)));
  const row={cycle,mobile,checks:[],ok:false};
  const mark=s=>row.checks.push(s);
  const click=async selector=>page.locator(selector).click();
  const nav=async key=>{await click('nav a[href="#'+key+'"]');await page.locator('[data-page="'+key+'"]').waitFor({state:"visible"})};
  const fill=(id,value)=>page.locator("#"+id).fill(value);
  const waitText=(selector,expected)=>page.locator(selector).filter({hasText:expected}).first().waitFor({state:"attached"});
  async function dismiss(){
   await page.locator(".dex-toast .dex-close").evaluateAll(buttons=>buttons.forEach(b=>b.click()));
   await page.locator(".dex-toast").first().waitFor({state:"detached"});
  }
  async function api(path,payload,token=""){const response=await fetch(base+"/api/invite/"+path,{method:"POST",headers:{"Content-Type":"application/json",...(token?{Authorization:"Bearer "+token}:{})},body:JSON.stringify(payload)});assert.equal(response.status,200);return response.json()}
  async function pair(mode,name){
   const before=await page.locator("#pairCode").inputValue();await fill("deviceName",name);await page.locator("#pairDevice").selectOption(mode);await click("#pairConnect");
   await page.locator("#pairConnect:enabled").waitFor();
   const current=await page.locator("#pairCode").inputValue();
   assert.match(current,/^[a-f0-9]{32}$/i);assert.notEqual(current,before);
   await waitText(".dex-toast","Đã tạo mã kết nối");await dismiss();
   const code=await page.locator("#pairCode").inputValue(),agent=await api("claim",{mode,code});
   await api(agent.id+"/heartbeat",{online:false,cpu_percent:17,ram_percent:38,accounts:mode==="windows"?[{slot:1,name:"Minh Anh",username:"minhanh_qa",state:"live",checked:1700000000},{slot:2,name:"Hoàng Nam",username:"nam_qa",state:"saved",checked:0}]:[]},agent.agent_token);return agent
  }
  try{
   await page.goto(base);await nav("support");await pair("windows","Windows QA");await pair("vps","Ubuntu QA");
   await click('[data-page="support"] [data-refresh]');await waitText("#fleetOnline","2");await dismiss();mark("pair-two-devices");
   const card=page.locator("#fleetList .fleet-card").filter({hasText:"Windows QA"});
   await card.getByRole("button",{name:"Đổi tên"}).click();await page.locator("#dexDialogInput").fill("Windows Edited");await click("#dexDialogSubmit");await waitText("#fleetList","Windows Edited");await dismiss();mark("custom-rename");
   await fill("fleetSearch","Ubuntu");assert.equal(await page.locator("#fleetList .fleet-card").count(),1);await fill("fleetSearch","");await page.locator("#fleetFilter").selectOption("windows");assert.equal(await page.locator("#fleetList .fleet-card").count(),1);await page.locator("#fleetFilter").selectOption("all");mark("filters");
   await nav("manager");await waitText("#accounts","Minh Anh");
   assert.equal(await page.locator("#teleStats,#profileSummary,#webSessions,#adminTasks").count(),0);
   assert.equal(await page.locator(".account-row").count(),2);
   await click("#teleLogin");
   await page.evaluate(()=>{for(let i=0;i<11;i++)document.getElementById("teleLogin").click()});
   assert.equal(await page.locator("#tgModal[open]").count(),1);
   assert.equal(await page.locator(".loginCard,#loginCards").count(),0);
   for(const sel of ["#tgQr","#tgPhone"])assert.ok(await page.isVisible(sel));
   if(!shard&&!i)await page.screenshot({path:"qa-results/manager-"+(mobile?"mobile":"desktop")+".png"});
   await page.route("http://127.0.0.1:18769/desktop/**",route=>route.abort("connectionrefused"));
   for(const selector of ["#tgQr","#tgPhone"]){
    await click(selector);
    await page.locator("#tgRecovery").waitFor({state:"visible"});
    assert.ok(await page.isVisible("#tgDownload"));
    assert.ok(await page.isVisible("#tgLaunch"));
    assert.ok(await page.isEnabled(selector));
    assert.ok((await page.textContent("#tgStatus")).includes(selector==="#tgQr"?"QR":"điện thoại"));
   }
   if(!shard&&!i)await page.screenshot({path:"qa-results/login-recovery-"+(mobile?"mobile":"desktop")+".png"});
   mark("both-login-options-when-offline");
   await page.keyboard.press("Escape");
   await click("#teleLogin");await click("#tgClose");
   assert.equal(await page.locator("#tgModal[open]").count(),0);
   assert.equal(await page.locator(".account-row").count(),2);
   await fill("accountSearch","@nam_qa");assert.equal(await page.locator(".account-row").count(),1);
   await fill("accountSearch","");await page.locator("#accountFilter").selectOption("live");
   assert.equal(await page.locator(".account-row").count(),1);
   await page.locator("#accountFilter").selectOption("");mark("backend-accounts");
   await nav("forward");await fill("forwardLink","https://t.me/example_channel/123");await fill("forwardText","QA draft");await page.locator("#forwardConsent").check();assert.ok((await page.locator("#forwardOpen").getAttribute("href")).startsWith("https://t.me/share/url?"));mark("manual-draft-no-send");
   await nav("overview");
   const links=await page.locator(".overview-actions a").evaluateAll(els=>els.map(el=>el.hash).sort());
   assert.deepEqual(links,["#forward","#manager","#settings","#support","#terminal"]);
   assert.equal(await page.locator("nav a").count(),6);
   if(!shard&&!i)await page.screenshot({path:"qa-results/overview-"+(mobile?"mobile":"desktop")+".png",fullPage:true});
   mark("workspace-links");
   await nav("terminal");await waitText("#eventLog","Kết nối online");const logDownload=page.waitForEvent("download");await click("#exportLogs");assert.equal((await logDownload).suggestedFilename(),"DEXTER-connection-log.txt");await click("#clearLogs");await click("#dexDialogSubmit");await waitText("#eventLog","Chưa có sự kiện");mark("logs-export-clear");
   await nav("settings");await page.locator("#themeSelect").selectOption("light");await page.locator('html[data-theme="light"]').waitFor();await page.locator("#themeSelect").selectOption("dark");await page.locator('html[data-theme="dark"]').waitFor();mark("theme");
   await nav("support");await page.reload();await page.locator("#fleetList").waitFor();await waitText("#fleetList","Windows Edited");const target=page.locator("#fleetList .fleet-card").filter({hasText:"Ubuntu QA"});
   await target.getByRole("button",{name:"Xóa thiết bị"}).click();await click("#dexDialogCancel");assert.equal(await target.count(),1);await target.getByRole("button",{name:"Xóa thiết bị"}).click();await click("#dexDialogSubmit");await target.waitFor({state:"detached"});await waitText("#fleetList","Windows Edited");mark("persist-cancel-revoke");
   await nav("overview");assert.equal(errors.length,0,errors.join("\n"));row.ok=true;
  }catch(e){row.error=String(e.stack||e).slice(0,2000);await page.screenshot({path:"qa-results/fail-"+(mobile?"mobile":"desktop")+"-"+cycle+".png",fullPage:true}).catch(()=>{});}
  finally{row.ms=Date.now()-start;results.push(row);console.log("Chromium "+cycle+" "+(mobile?"mobile":"desktop")+": "+(row.ok?"PASS":"FAIL "+row.error));writeFileSync("qa-results/browser-"+(mobile?"mobile":"desktop")+"-"+shard+".json",JSON.stringify(results,null,2));await context.close()}
 }
}finally{await browser.close();await new Promise(r=>server.close(r))}
if(results.some(r=>!r.ok))process.exitCode=1;
