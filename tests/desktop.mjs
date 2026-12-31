// DEXTER's own window: the control page loaded top-level by WebView2.
// Chrome stands in for WebView2; the controller is the throwaway test one.
import {createRequire} from "node:module";
import {strict as assert} from "node:assert";
import {join} from "node:path";
import {attachLocal, APP} from "./localhop.mjs";
const {chromium}=createRequire(import.meta.url)(join(process.env.PW_PATH,"node_modules","playwright-core"));
const browser=await chromium.launch({channel:"chrome",headless:true});
const control=APP+"/desktop/control";
const failures=[];
try{
 const context=await browser.newContext({viewport:{width:1180,height:820}});
 await attachLocal(context,{origin:"https://dexter-auto.finnhr.workers.dev",port:Number(process.env.TEST_PORT),dest:"document"});
 const page=await context.newPage();
 page.setDefaultTimeout(10000);
 await page.clock.install();
 await page.addInitScript(()=>{
  window.statReads=0;
  const request=window.fetch;
  window.fetch=(url,...args)=>{
   if(url==="/desktop/stats")window.statReads++;
   return request(url,...args);
  };
 });
 page.on("pageerror",e=>{failures.push(e.message);console.log("Page error:",e.message.slice(0,160))});
 await page.goto(process.env.TEST_CONTROL);
 // The window comes up on the backend control surface, already unlocked by
 // the launch grant in the fragment, even on a clean WebView2 profile.
 await page.locator("#statusDot.on, #statusDot.off").waitFor({timeout:15000});
 assert.equal(await page.locator("#status").textContent(),"Backend đang chạy","cold launch from control_url");
 assert.equal(await page.evaluate(async grant=>(await fetch("/claim",{
  method:"POST",headers:{"X-Dexter-Grant":grant}
 })).status,new URL(process.env.TEST_CONTROL).hash.slice(1)),403,"the window already redeemed its one-use grant");
 assert.ok(!new URL(page.url()).hash,"the grant does not stay in the location bar");
 assert.equal(await page.locator("#statusDot").getAttribute("class"),"dot on");
 // It is not the panel: none of the account-manager furniture is here.
 assert.equal(await page.locator("#accountsPage").count(),0);
 assert.equal(await page.locator("#appbar").count(),0);
 // Quick figures for a fresh profile, plus the version from the backend.
 assert.equal(await page.locator("#statAccounts").textContent(),"0");
 assert.equal(await page.locator("#statProxies").textContent(),"0/0");
 assert.equal(await page.locator("#statPaired").textContent(),"Chưa");
 assert.match(await page.locator("#version").textContent(),/^Phiên bản \d+\.\d+\.\d+$/);
 const visible=hidden=>page.evaluate(value=>{
  Object.defineProperty(document,"hidden",{configurable:true,value});
  document.dispatchEvent(new Event("visibilitychange"));
  return window.statReads;
 },hidden);
 const initial=await visible(true);
 assert.ok(initial>0);
 await page.clock.fastForward(11000);
 assert.equal(await page.evaluate(()=>window.statReads),initial,"hidden desktop must not poll");
 assert.equal(await visible(false),initial+1,"restoring the desktop refreshes immediately");
 // The startup switch round-trips and reports what Windows now holds.
 assert.equal(await page.locator("#autostart").isChecked(),false);
 await page.locator(".switch").click();
 await page.locator("#autostartNote").filter({hasText:"Đã bật"}).waitFor({timeout:8000});
 assert.equal(await page.locator("#autostart").isChecked(),true);
 await page.locator(".switch").click();
 await page.locator("#autostartNote").filter({hasText:"Đã tắt"}).waitFor({timeout:8000});
 // An empty box is refused before anything is sent.
 await page.locator("#pairSave").click();
 await page.locator("#pairNote").filter({hasText:"Hãy dán mã"}).waitFor({timeout:4000});
 // A real-looking code pairs, then the swap button appears.
 assert.equal(await page.locator("#swapKey").isHidden(),true);
 await page.locator("#pairCode").fill("e".repeat(32));
 await page.locator("#pairSave").click();
 // Paired: the figures say so, the box is cleared and the swap button appears.
 // (The note itself may already be the periodic refresh's own wording.)
 await page.locator("#swapKey").waitFor({state:"visible",timeout:15000});
 assert.match(await page.locator("#pairNote").textContent(),/ghép nối/);
 assert.equal(await page.locator("#pairCode").inputValue(),"");
 assert.equal(await page.locator("#statPaired").textContent(),"Có");
 // "Ghép mã khác" unlinks so a new code can be pasted.
 await page.locator("#swapKey").click();
 await page.locator("#pairNote").filter({hasText:"Đã ngắt ghép nối"}).waitFor({timeout:8000});
 // The account manager opens in the system browser, outside this window.
 const handoff=page.waitForResponse(r=>r.url()===APP+"/desktop/open-panel"&&r.request().method()==="POST");
 await page.locator("#openPanel").click();
 assert.equal((await handoff).status(),202);
 // The button stays disabled until the response body has been read.
 await page.locator("#openPanel:enabled").waitFor();
 assert.equal(await page.locator("#status").textContent(),"Backend đang chạy");
 // Uninstall asks first and can be called off.
 await page.locator("#uninstall").click();
 await page.locator("#confirmUninstall").waitFor({state:"visible",timeout:4000});
 assert.equal(await page.locator("#confirmUninstall").evaluate(el=>el.open),true);
 const dialog=await page.locator("#confirmUninstall").innerText();
 assert.match(dialog,/không thể hoàn tác/);
 assert.match(dialog,/DEXTER\.exe/);
 await page.locator("#uninstallCancel").click();
 await page.locator("#confirmUninstall").waitFor({state:"hidden",timeout:4000});
 assert.equal(await page.locator("#status").textContent(),"Backend đang chạy");
 // A second window without the key in the URL reuses the stored token...
 await page.goto(control);
 await page.getByText("Backend đang chạy").waitFor({timeout:15000});
 // ...and with the token gone but no key it stays locked instead of acting.
 await page.evaluate(()=>localStorage.removeItem("dexter-control"));
 await page.goto(control);
 await page.getByText("Backend không phản hồi").waitFor({timeout:15000});
 await page.locator(".switch").click();
 await page.locator("#autostartNote").filter({hasText:"Không đổi được"}).waitFor({timeout:8000});
 assert.deepEqual(failures,[]);
 console.log("PASS desktop: control page, quick figures, startup switch, pairing and swap, panel handoff, uninstall confirm, token reuse.");
}finally{
 await browser.close();
}
