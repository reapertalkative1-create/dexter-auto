// Exercise the packaged Worker and HTTP server together. All Telegram responses are simulated.
import {handle} from "../cloudflare/worker.mjs";
import {createRequire} from "node:module";
import {strict as assert} from "node:assert";
import {join} from "node:path";
import {attachLocal} from "./localhop.mjs";
const {chromium}=createRequire(import.meta.url)(join(process.env.PW_PATH,"node_modules","playwright-core"));
const browser=await chromium.launch({channel:"chrome",headless:true});
try{
 const origin="https://dexter-auto.finnhr.workers.dev";
 const context=await browser.newContext();
 const page=await context.newPage();
 page.setDefaultTimeout(9500);
 const session=await context.newCDPSession(page);
 const {targetInfo:{browserContextId}}=await session.send("Target.getTargetInfo");
 // Choose "Allow" for the loopback permission on this disposable test context only.
 let granted=false;
 for(const name of ["loopback-network","local-network-access","local-network"]){
  try{
   await session.send("Browser.setPermission",{permission:{name},setting:"granted",origin,browserContextId});
   granted=true;console.log("Test context permission:",name);
  }catch(e){console.log("Permission unavailable:",name,e.message)}
 }
 if(!granted)throw Error("No loopback permission in this browser");
 const failures=[];
 page.on("pageerror",e=>{failures.push(e.name);console.log("Page error:",e.message.slice(0,140))});
 page.on("requestfailed",r=>console.log("Request failed",new URL(r.url()).pathname,r.failure().errorText));
 page.on("console",m=>{if(m.type()==="error")console.log("Renderer:",m.text().replace(/#.+/g,"").slice(0,230))});
 // Intercept the production origin so tests run the checked-out Worker even before deployment.
 await context.route(origin+"/**",async route=>{
   const u=new URL(route.request().url());
   assert.equal(route.request().method(),"GET");
   const r=await handle(new Request(u),{});
   await route.fulfill({status:r.status,headers:Object.fromEntries(r.headers),body:await r.text()});
 });
 await attachLocal(context,{origin,port:Number(process.env.TEST_PORT)});
 await page.goto(origin+"/#attach/"+process.env.TEST_KEY);
 const panel=page.frameLocator("#desktopFrame");
 try{
  await panel.getByText("Backend đang chạy").first().waitFor({timeout:15000});
 }catch{
  console.log("Controller:",await page.locator("#desktopNote").textContent(),page.frames().map(f=>f.url().split("#")[0]));
  throw Error("Dashboard could not attach the control frame");
 }
 assert.equal(page.url(),origin+"/#manager");
 assert.equal(await panel.locator("#shutdown, #pair, #share, #pairCode").count(),0);
 assert.equal(await panel.getByText("Đồng bộ trạng thái lên web").count(),0);
 assert.equal(await panel.getByText("Dừng backend").count(),0);
 await panel.locator("#prevPage").waitFor({timeout:6000});
 // Five connection tiles plus one per check verdict, and the selection tile
 // stands apart because it clears rather than filters.
 assert.equal(await panel.locator("#dashGroups .tile").count(),6);
 assert.equal(await panel.locator("#dashHealths .tile").count(),12);
 assert.equal(await panel.locator(".dash .tile[data-clear]").count(),1);
 // A verdict with no account is shown as a dimmed zero instead of vanishing, so
 // the strip keeps the same shape whatever the last check found.
 assert.equal(await panel.locator("#tileH-proxy").getAttribute("data-empty"),"true");
 assert.equal(await panel.locator("#tileTotal").getAttribute("aria-pressed"),"true");
 await panel.locator("#tile-live").click();
 await panel.locator("#accountFilter").waitFor({timeout:4000});
 // A tile is a toggle, so a click that lands while the page reflows can be
 // delivered twice and toggle straight back. Re-assert the intended state.
 for(let i=0;i<3&&(await panel.locator("#accountFilter").inputValue())!=="live";i++){
  await panel.locator("#tile-live").click();
  await page.waitForTimeout(120);
 }
 assert.equal(await panel.locator("#accountFilter").inputValue(),"live");
 assert.equal(await panel.locator("#tile-live").getAttribute("aria-pressed"),"true");
 await panel.locator("#tile-live").click();
 assert.equal(await panel.locator("#accountFilter").inputValue(),"");
 await panel.locator("#accountFilter").selectOption("attention");
 assert.equal(await panel.locator("#tile-attention").getAttribute("aria-pressed"),"true");
 // A check verdict is a filter of its own, and the box agrees with the tile.
 // The tiles are rebuilt on every poll, so a click can land on the old node and
 // be replayed on the new one; re-assert the intended state like above.
 for(let i=0;i<3&&(await panel.locator("#accountFilter").inputValue())!=="h:ok";i++){
  await panel.locator("#tileH-ok").click();
  await page.waitForTimeout(120);
 }
 assert.equal(await panel.locator("#accountFilter").inputValue(),"h:ok");
 assert.equal(await panel.locator("#tileH-ok").getAttribute("aria-pressed"),"true");
 assert.equal(await panel.locator("#tile-attention").getAttribute("aria-pressed"),"false",
  "only one tile is lit at a time");
 await panel.locator("#tileTotal").click();
 assert.equal(await panel.locator("#accountFilter").inputValue(),"");
 assert.equal(await panel.locator("#tileH-ok").getAttribute("aria-pressed"),"false");
 assert.equal(await panel.locator("#prevPage").isDisabled(),true);
 assert.equal(await panel.locator("#nextPage").isDisabled(),true);
 assert.equal(await panel.locator("#selectAll").count(),1);
 assert.equal(await panel.locator("#labelFilter").count(),1);
 // Every row must share the same columns: the status and the buttons used to
 // start wherever the flexible name ended, so consecutive accounts never lined
 // up. The status must also sit on the same line as the name, not stacked under
 // it. Measure the boxes instead of trusting the stylesheet. This install has
 // no accounts, so the check only runs when rows are actually present.
 const rows=panel.locator("#accounts .row");
 if(await rows.count()){
  const edges=[],drop=[];
  for(let i=0;i<await rows.count();i++){
   const s=await rows.nth(i).locator(".state").boundingBox();
   const n=await rows.nth(i).locator(".info").boundingBox();
   edges.push(Math.round(s.x));
   drop.push(Math.round(s.y-n.y));
  }
  assert.equal(new Set(edges).size,1,"status column is not aligned: "+edges.join(","));
  assert.ok(drop.every(d=>Math.abs(d)<8),"status is stacked under the name: "+drop.join(","));
 }
 assert.equal(await panel.locator("#bulkCheck, #bulkHealth, #bulkConnect, #bulkPause, #bulkForget").count(),5);
 assert.equal(await panel.locator("#bulkLogout").count(),0);
 assert.equal(await panel.locator("#bulkForget.danger").count(),1);
 assert.equal(await panel.locator("#bulkForget").isDisabled(),true);
 assert.equal(await panel.locator("#teleLogin, #importSession").count(),2);
 await panel.locator("#proxyPool").click();
 await panel.locator("#hubModal[open]").waitFor({timeout:4000});
 // The proxy button lands on the proxy tab; the session tab is the hidden one.
 assert.equal(await panel.locator("#hubProxy").isHidden(),false);
 assert.equal(await panel.locator("#hubSessions").isHidden(),true);
 assert.equal(await panel.locator("#proxyFile").count(),1);
 assert.equal(await panel.locator("#proxyCheck").isDisabled(),true);
 await panel.locator("#proxyFile").setInputFiles({name:"proxy.txt",mimeType:"text/plain",buffer:Buffer.from("socks5://127.0.0.1:9\nnot a proxy\n")});
 await panel.locator("#proxyImport").click();
 // The dialog is a checker now: an import lands in a paged table, and the bad
 // line is reported in the note instead of living as a list row.
 await panel.locator("#proxyTable li").first().waitFor({timeout:20000});
 assert.match(await panel.locator("#proxyNote").innerText(),/Đã thêm 1 proxy/);
 assert.equal(await panel.locator("#proxyTable li").count(),1);
 // The tally counts the whole pool, so one row must read as one proxy in total.
 // innerText applies the CSS uppercase, so the label arrives as TỔNG.
 assert.match(await panel.locator("#proxyTally").innerText(),/TỔNG\s*1/i);
 assert.equal(await panel.locator("#proxyExportAll").isDisabled(),false);
 // Switching tabs inside the hub keeps the frame and hides only the other pane.
 await panel.locator("#hubTabSessions").click();
 assert.equal(await panel.locator("#hubSessions").isHidden(),false);
 assert.equal(await panel.locator("#hubProxy").isHidden(),true);
 await panel.locator("#hubTabProxy").click();
 assert.equal(await panel.locator("#hubProxy").isHidden(),false);
 await panel.locator("#hubClose").click();
 await panel.locator("#hubModal").waitFor({state:"hidden",timeout:4000});
 // API credentials come first: a batch import refuses to start without them,
 // so the dialog is opened only once the backend is configured.
 await page.locator('nav a[href="#settings"]').click();
 await panel.locator("#apiId").fill("1234");
 await panel.locator("#apiHash").fill("b".repeat(32));
 await panel.getByText("Đã lưu trên backend",{exact:true}).first().waitFor({timeout:7000});
 await page.locator('nav a[href="#manager"]').click();
 // The view message closes the settings section inside the frame; wait for that layout shift before clicking the toolbar.
 await panel.locator("#settings").waitFor({state:"hidden",timeout:6000});
 await panel.locator("#importSession").click();
 await panel.locator("#hubModal[open]").waitFor({timeout:4000});
 // The import button lands on the session tab, so the file picker is on screen.
 assert.equal(await panel.locator("#hubSessions").isHidden(),false);
 assert.equal(await panel.locator("#hubProxy").isHidden(),true);
 assert.equal(await panel.locator("#importFile").count(),1);
 assert.equal(await panel.locator("#importFile[multiple]").count(),1);
 await panel.locator("#importFile").setInputFiles({name:"bad.session",mimeType:"application/octet-stream",buffer:Buffer.from("not a session")});
 await panel.locator("#importGo").click();
 await panel.locator("#importResults li.bad").first().waitFor({timeout:9000});
 assert.match(await panel.locator("#importList li.bad").first().innerText(),/bad.session/);
 assert.match(await panel.locator("#importSummary").innerText(),/0 tệp thành công · 1 tệp lỗi/);
 await panel.locator("#hubClose").click();
 await panel.locator("#hubModal").waitFor({state:"hidden",timeout:4000});
 await panel.locator("#teleLogin").click({timeout:6000});
 try{await panel.locator("#tgModal[open]").waitFor({timeout:5000})}catch{
  console.log("Panel state:",await panel.locator("body").evaluate(el=>[el.innerText.slice(0,270),el.querySelector("#tgModal").open,el.querySelector("#methods").hidden]));
  throw Error("Login dialog did not open");
 }
 await panel.locator("#tgQr").click();
 await panel.locator("#qrImage").waitFor({state:"visible",timeout:8000});
 await panel.locator("#cancel").click();
 await panel.locator("#tgModal").waitFor({state:"hidden",timeout:6000});
 await panel.locator("#teleLogin").click({timeout:6000});
 try{await panel.locator("#tgModal[open]").waitFor({timeout:5000})}catch{
  console.log("Panel state:",await panel.locator("body").evaluate(el=>[el.innerText.slice(0,270),el.querySelector("#tgModal").open,el.querySelector("#methods").hidden]));
  throw Error("Login dialog did not open");
 }
 await panel.locator("#tgPhone").click();
 await panel.locator('input[type="tel"]').waitFor({timeout:5000});
 await panel.locator("#value").pressSequentially("84912345678");
 assert.equal(await panel.locator("#value").inputValue(),"+84912345678");
 await panel.locator("#value").fill("0912345678");
 await panel.locator("#answerForm button").click();
 await panel.locator("#error").filter({hasText:"mã quốc gia"}).waitFor({timeout:4000});
 assert.equal(await panel.locator("#value").inputValue(),"+0912345678");
 await panel.locator("#value").fill("");
 await panel.locator("#value").pressSequentially("+84912345678");
 assert.equal(await panel.locator("#error").textContent(),"");
 await panel.locator("#cancel").click();
 assert.equal(page.url(),origin+"/#manager");
 // A restart used to leave the open tab holding a stale panel token, so the
 // "Kết nối lại" button could only ever answer 403 and the panel stayed
 // locked. Simulate that exact state and prove the tab recovers by itself.
 const panelFrame=page.frames().find(f=>f.url().includes("/desktop/panel"));
 assert.ok(panelFrame,"panel frame not found");
 await panelFrame.evaluate(()=>localStorage.setItem("dexter-control","0".repeat(64)));
 await page.evaluate(()=>document.getElementById("desktopRetry").click());
 await panel.getByText("Backend đang chạy").first().waitFor({timeout:20000});
 const healed=await panelFrame.evaluate(()=>localStorage.getItem("dexter-control"));
 assert.match(healed,/^[a-f0-9]{64}$/);
 assert.notEqual(healed,"0".repeat(64));
 assert.equal(context.pages().length,1);
 assert.deepEqual(failures,[]);
 console.log("PASS Chrome: dashboard, settings, autosave, QR and phone in a single hosted tab.");
}finally{await browser.close()}
