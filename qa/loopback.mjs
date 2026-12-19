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
 const posted=p.waitForResponse(r=>r.url().endsWith("/add"));
 await p.click("#teleLogin");
 assert.equal((await posted).status(),202);
 await p.getByText("TEST LOGIN STARTED").waitFor();
 assert.equal(await p.isDisabled("#teleLogin"),true);
 await p.getByText("TEST LOGIN CANCELLED").waitFor();
 assert.equal(await p.isEnabled("#teleLogin"),true);
}finally{
 proc.kill();
 if(browser)await browser.close();
}
