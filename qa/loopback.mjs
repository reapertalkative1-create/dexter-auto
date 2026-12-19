import {handle} from "../cloudflare/worker.mjs";
import {chromium} from "playwright";
import {spawn} from "node:child_process";
import {once} from "node:events";
import assert from "node:assert/strict";
const proc=spawn("python3",["qa/loopback.py"],{stdio:["ignore","pipe","inherit"]});
let browser;
try {
 const [output]=await once(proc.stdout,"data",{signal:AbortSignal.timeout(12000)});
 assert.ok(output.toString().includes("READY"));
 browser=await chromium.launch();
 const p=await browser.newPage();
 p.setDefaultTimeout(6000);
 await p.goto("http://127.0.0.1:18769/");
 for(const method of ["qr","phone"]){
  await p.click("#teleLogin");
  const posted=p.waitForResponse(r=>r.url().endsWith("/"+method));
  await p.click(method==="qr"?"#tgQr":"#tgPhone");
  assert.equal((await posted).status(),202);
  await p.locator("#tgStatus").filter({hasText:"TEST LOGIN STARTED "+method}).waitFor();
  assert.ok(await p.isDisabled("#tgQr")&&await p.isDisabled("#tgPhone"));
  await p.click("#tgClose");await p.click("#teleLogin");
  await p.locator("#tgStatus").filter({hasText:"TEST LOGIN CANCELLED"}).waitFor({timeout:4500});
  assert.ok(await p.isEnabled("#tgQr"));
  await p.click("#tgClose");
 }
 // Serve the actual Worker from its HTTPS origin in Chromium and use the
 // real Python HTTP listener. No production requests or Telegram connections.
 const web=await browser.newPage();
 web.setDefaultTimeout(8000);
 const site="https://dexter-auto.finnhr.workers.dev";
 await web.route(site+"/**",async route=>{
  const response=await handle(new Request(route.request().url()),{});
  await route.fulfill({status:response.status,headers:Object.fromEntries(response.headers),body:await response.text()});
 });
 web.on("console",msg=>{if(msg.type()==="error")console.log(msg.text())});
 await web.goto(site+"/#manager");
 await web.click("#teleLogin");
 for(const method of ["qr","phone"]){
  const sent=web.waitForResponse(r=>r.url().includes("/desktop/start/"+method+"/")&&r.request().method()==="POST");
  await web.click(method==="qr"?"#tgQr":"#tgPhone");
  const accepted=await sent;
  assert.equal(accepted.status(),202);
  assert.deepEqual(await accepted.json(),{phase:"confirm"});
  await web.locator("#tgStatus").filter({hasText:"Tiếp tục trong DEXTER Login"}).waitFor();
  assert.ok(await web.isDisabled("#tgQr")&&await web.isDisabled("#tgPhone"));
  const id=accepted.url().split("/").pop();
  const job=await p.evaluate(async id=>{
    const r=await fetch("/accounts",{headers:{"X-Dexter":localKey}});
    return (await r.json()).logins[id];
  },id);
  assert.equal(job.note,"TEST LOGIN STARTED "+method);
  await web.locator("#tgStatus").filter({hasText:"Chưa hoàn tất"}).waitFor();
  assert.ok(await web.isEnabled("#tgPhone"));
  console.log("Desktop confirmation and dispatch OK",method);
 }
}finally{
 proc.kill();
 if(browser)await browser.close();
}
