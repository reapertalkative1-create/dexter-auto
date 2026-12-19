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
  await p.getByText("TEST LOGIN STARTED "+method).waitFor();
  assert.ok(await p.isDisabled("#tgQr")&&await p.isDisabled("#tgPhone"));
  await p.click("#tgClose");await p.click("#teleLogin");
  await p.getByText("TEST LOGIN CANCELLED").waitFor({timeout:4500});
  assert.ok(await p.isEnabled("#tgQr"));
  await p.click("#tgClose");
 }
}finally{
 proc.kill();
 if(browser)await browser.close();
}
