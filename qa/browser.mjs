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
   await api(agent.id+"/heartbeat",{online:false,cpu_percent:17,ram_percent:38,profile_counts:{total:2,with_session:1,authorized:0}},agent.agent_token);return agent
  }
  try{
   await page.goto(base);await nav("support");await pair("windows","Windows QA");await pair("vps","Ubuntu QA");
   await click('[data-page="support"] [data-refresh]');await waitText("#fleetOnline","2");await dismiss();mark("pair-two-devices");
   const card=page.locator("#fleetList .fleet-card").filter({hasText:"Windows QA"});
   await card.getByRole("button",{name:"Đổi tên"}).click();await page.locator("#dexDialogInput").fill("Windows Edited");await click("#dexDialogSubmit");await waitText("#fleetList","Windows Edited");await dismiss();mark("custom-rename");
   await fill("fleetSearch","Ubuntu");assert.equal(await page.locator("#fleetList .fleet-card").count(),1);await fill("fleetSearch","");await page.locator("#fleetFilter").selectOption("windows");assert.equal(await page.locator("#fleetList .fleet-card").count(),1);await page.locator("#fleetFilter").selectOption("all");mark("filters");
   await nav("manager");await waitText("#profileSummary","Hồ sơ: 2");
   await page.locator("#adminDevice").selectOption({label:"Windows Edited · Windows"});await click("#adminLoad");await waitText("#adminNotice","Đã tải");
   await fill("adminProfileName","QA Profile");await click("#adminProfileForm button");await waitText("#adminProfiles","QA Profile");
   await fill("adminTaskName","QA Task");await click("#adminTaskForm button");await waitText("#adminTasks","QA Task");
   await page.locator("#adminTasks").getByRole("button",{name:"Hoàn thành",exact:true}).click();await waitText("#adminTasks p","Hoàn thành");await dismiss();
   const action=async (root,name)=>page.locator(root).getByRole("button",{name,exact:true}).click();
   for(const [root,label] of [["#adminProfiles","Edited Profile"],["#adminTasks","Edited Task"]]){
    await action(root,"Đổi tên");await fill("dexDialogInput",label);await click("#dexDialogSubmit");await waitText(root+" strong",label);await dismiss();
   }
   await action("#adminProfiles","Lưu trữ");await waitText("#adminProfiles p","Đã lưu trữ");await dismiss();
   await action("#adminProfiles","Khôi phục");await waitText("#adminProfiles p","Đang quản lý");await dismiss();
   await action("#adminTasks","Mở lại");await waitText("#adminTasks p","Chưa hoàn thành");await dismiss();
   mark("rename-archive-reopen");
   const download=page.waitForEvent("download");await click("#adminExport");const file=await download;assert.equal(file.suggestedFilename(),"DEXTER-workspace-backup.json");
   const buffer=readFileSync(await file.path()),backup=JSON.parse(buffer);
   assert.deepEqual(Object.keys(backup).sort(),["profiles","tasks","version"]);
   assert.equal(backup.profiles[0].label,"Edited Profile");assert.equal(backup.tasks[0].state,"pending");
   for(const root of ["#adminProfiles","#adminTasks"]){
    await action(root,"Xóa");await click("#dexDialogSubmit");await waitText(root,"Chưa có mục nào");await dismiss();
   }
   await page.locator("#adminFile").setInputFiles({name:"backup.json",mimeType:"application/json",buffer});
   await click("#dexDialogSubmit");await waitText("#adminProfiles","Edited Profile");await waitText("#adminTasks","Edited Task");await dismiss();
   await click("#adminLoad");await waitText("#adminTasks","Edited Task");mark("admin-crud-backup-restore");
   await fill("adminProfileName","Hỗ trợ khách hàng");await click("#adminProfileForm button");await waitText("#adminProfiles","Hỗ trợ khách hàng");await dismiss();
   await page.locator("#ssAll").check();
   assert.equal(await page.locator("#adminProfiles input:checked").count(),2);
   assert.equal(await page.locator("#ssOpen").isEnabled(),true);
   const link=await page.evaluate(()=>loginLink(adminId,[...choices]));
   assert.match(link,/^dexter-login:\/\/open\/[0-9a-f]{64}\/[0-9a-f]{32},[0-9a-f]{32}$/);
   if(!shard&&!i)await page.locator('[data-page="manager"]').screenshot({path:"qa-results/manager-"+(mobile?"mobile":"desktop")+".png"});
   await fill("ssSearch","Hỗ trợ");assert.equal(await page.locator("#adminProfiles input:checked").count(),1);
   await page.locator("#ssFilter").selectOption("archived");assert.equal(await page.locator("#ssOpen").isDisabled(),true);
   mark("multi-select-no-launch");
   await nav("forward");await fill("forwardLink","https://t.me/example_channel/123");await fill("forwardText","QA draft");await page.locator("#forwardConsent").check();assert.ok((await page.locator("#forwardOpen").getAttribute("href")).startsWith("https://t.me/share/url?"));mark("manual-draft-no-send");
   await nav("network-diagnostic");await click("#networkCheck");await waitText("#networkResult","Phản hồi thành công");mark("https-diagnostic");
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
