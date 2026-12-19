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
 await p.click("#teleLogin");
 await p.click("#teleLogin");
 const cards=p.locator(".loginCard");
 const ids=await cards.evaluateAll(els=>els.map(el=>el.dataset.id));
 assert.equal(new Set(ids).size,2);
 for(let n=0;n<2;n++){
  const posted=p.waitForResponse(r=>r.url().endsWith("/add/"+ids[n]));
  await cards.nth(n).locator(".startLogin").click();
  assert.equal((await posted).status(),202);
  await cards.nth(n).getByText("TEST LOGIN STARTED").waitFor();
  assert.equal(await p.isEnabled("#teleLogin"),true);
 }
 await cards.first().getByText("TEST LOGIN CANCELLED").waitFor();
 await cards.nth(1).getByText("TEST LOGIN CANCELLED").waitFor();
 assert.equal(await cards.first().locator(".startLogin").isEnabled(),true);
}finally{
 proc.kill();
 if(browser)await browser.close();
}
