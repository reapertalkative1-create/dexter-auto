// Exercise the packaged Worker and HTTP server together. All Telegram responses are simulated.
import {handle} from "../cloudflare/worker.mjs";
import {createRequire} from "node:module";
import {strict as assert} from "node:assert";
import {join} from "node:path";
import {readFileSync} from "node:fs";
import {attachLocal,APP} from "./localhop.mjs";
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
 // waitForFunction() evaluates inside the page, which the strict CSP forbids;
 // evaluate() goes through CDP instead, so poll with it.
 const until=async(fn,timeout=8000)=>{
  const end=Date.now()+timeout;
  for(;;){
   if(await page.evaluate(fn))return;
   if(Date.now()>end){
    console.log("Wait state:",await page.evaluate(()=>[
     document.getElementById("logNote")?.textContent,
     document.getElementById("logArea")?.value,
     [...document.querySelectorAll("#eventLog .event-row")].map(r=>r.textContent)]));
    throw Error("timeout waiting for "+fn.toString().slice(0,90));
   }
   await page.waitForTimeout(80);
  }
 };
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
 // Lets the terminal page test a closed desktop app: abort its log reads on
 // demand, then fall back to the real loopback hop again.
 let logBlocked=false;
 await context.route(APP+"/desktop/logs**",async route=>{
  if(logBlocked)await route.abort();else await route.fallback();
 });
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
 // Connection and health filters occupy separate rows. Selection is a bulk action.
 assert.equal(await panel.locator("#dashGroups .tile").count(),6);
 assert.equal(await panel.locator("#dashHealths .tile").count(),12);
 assert.equal(await panel.locator(".dash small,#healthLine,#dashSelected,#dashLabels").count(),0);
 assert.equal(await panel.locator("#bulkBar #tileSelected").count(),1);
 assert.deepEqual(await panel.locator(".dash .dash-label").allTextContents(),["Kết nối","Kiểm tra"]);
 const viewport=page.viewportSize();
 for(const width of [1920,480]){
  await page.setViewportSize({...viewport,width});
  const metrics=await panel.locator("#dash").evaluate(d=>{
   const [a,b]=d.querySelectorAll(".group");
   const lines=g=>new Set([...g.children].map(x=>Math.round(x.getBoundingClientRect().top))).size;
   return {separate:a.getBoundingClientRect().bottom<=b.getBoundingClientRect().top,
    fits:[d,a,b].every(x=>x.scrollWidth<=x.clientWidth),rows:[lines(a),lines(b)],width:d.clientWidth};
  });
  assert.ok(metrics.separate&&metrics.fits,JSON.stringify(metrics));
  // The strip is as tight as its column allows: the six connection tiles fit
  // one row, and the twelve verdicts fit at most two. Asking for one row of
  // twelve would demand tiles too narrow to read on a normal window.
  if(width===1920)assert.ok(metrics.rows[0]===1&&metrics.rows[1]<=2,JSON.stringify(metrics));
  else assert.ok(metrics.rows[1]>1,JSON.stringify(metrics));
 }
 await page.setViewportSize(viewport);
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
 assert.equal(await panel.locator("#tile-live").evaluate(el=>getComputedStyle(el).opacity),"1");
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
 // The system log page reads the real backend events of this machine.
 await page.locator('nav a[href="#terminal"]').click();
 const logRows=page.locator("#eventLog .event-row");
 await logRows.first().waitFor({timeout:8000});
 const rowTexts=await logRows.allInnerTexts();
 const at=msg=>rowTexts.findIndex(t=>t.includes(msg));
 for(const msg of ["Tài khoản #2 (cụm #1) dừng","Đã kiểm tra 2 proxy","Đăng nhập slot #7 thất bại",
  "Bắt đầu cụm #1","DEXTER khởi động"])
  assert.ok(at(msg)>=0,"log row present: "+msg+" in "+rowTexts.join(" || "));
 assert.ok(at("Tài khoản #2 (cụm #1) dừng")<at("Đã kiểm tra 2 proxy")&&
  at("Đã kiểm tra 2 proxy")<at("Đăng nhập slot #7 thất bại")&&
  at("Đăng nhập slot #7 thất bại")<at("Bắt đầu cụm #1")&&
  at("Bắt đầu cụm #1")<at("DEXTER khởi động"),"rows are newest first");
 const errorRow=logRows.nth(at("Tài khoản #2 (cụm #1) dừng"));
 assert.match(await errorRow.locator("time").textContent(),/^\d{2}:\d{2}:\d{2} \d{2}\/\d{2}$/);
 assert.equal(await errorRow.locator(".event-level").textContent(),"Lỗi");
 assert.equal(await errorRow.locator(".event-area").textContent(),"Chuyển tiếp");
 assert.match(await errorRow.locator(".event-level").getAttribute("class"),/level-error/);
 assert.match(await page.locator("#logNote").textContent(),/Cập nhật lúc \d{2}:\d{2}:\d{2} · \d+ sự kiện/);
 // The area filter asks the backend for that area only.
 // The panel's proxy import also checked its one proxy, so two real proxy
 // rows exist: the check from this test run (newest) and the seeded warning.
 await page.locator("#logArea").selectOption("proxy");
 await until(()=>{
  const rows=[...document.querySelectorAll("#eventLog .event-row")];
  return rows.length===2&&
   rows[0].textContent.includes("Đã kiểm tra 1 proxy: 0 sống, 1 chết.")&&
   rows[1].textContent.includes("Đã kiểm tra 2 proxy: 1 sống, 1 chết.");
 });
 assert.equal(await logRows.locator(".event-area").allTextContents().then(a=>a.join(",")),"Proxy,Proxy");
 assert.match(await page.locator("#logNote").textContent(),/· 2 sự kiện/);
 // Export writes the loaded events as TXT.
 const [download]=await Promise.all([page.waitForEvent("download"),page.locator("#exportLogs").click()]);
 assert.equal(download.suggestedFilename(),"DEXTER-system-log.txt");
 const exported=readFileSync(await download.path(),"utf8").trim().split(/\r?\n/);
 assert.equal(exported.length,2);
 assert.match(exported[0],/^\d{2}:\d{2}:\d{2} \d{2}\/\d{2} \| INFO \| Proxy \| Đã kiểm tra 1 proxy: 0 sống, 1 chết\.$/);
 assert.match(exported[1],/^\d{2}:\d{2}:\d{2} \d{2}\/\d{2} \| WARN \| Proxy \| Đã kiểm tra 2 proxy: 1 sống, 1 chết\.$/);
 // Clearing asks first (the new dialog, not the old browser-log one), then
 // shows only the audit line.
 await page.locator("#logArea").selectOption("");
 await until(()=>document.querySelectorAll("#eventLog .event-row").length>=5);
 await page.locator("#clearLogs").click();
 await page.locator("#dexDialog[open]").waitFor({timeout:4000});
 assert.equal(await page.locator("#dexDialogTitle").textContent(),"Xóa nhật ký");
 assert.equal(await page.locator("#dexDialogMessage").textContent(),
  "Xóa toàn bộ nhật ký hệ thống đã lưu trên máy này?");
 await page.locator("#dexDialogCancel").click();
 await page.locator("#dexDialog").waitFor({state:"hidden",timeout:4000});
 assert.ok(await logRows.count()>=5,"cancel keeps the log");
 await page.locator("#clearLogs").click();
 await page.locator("#dexDialog[open]").waitFor({timeout:4000});
 await page.locator("#dexDialogSubmit").click();
 await until(()=>{
  const rows=[...document.querySelectorAll("#eventLog .event-row")];
  return rows.length===1&&rows[0].textContent.includes("Đã xoá nhật ký hệ thống.");
 });
 assert.equal(await logRows.first().locator(".event-level").textContent(),"Tin");
 assert.equal(await logRows.first().locator(".event-area").textContent(),"Hệ thống");
 // A closed desktop app is named in Vietnamese, and the last list stays dimmed.
 logBlocked=true;
 await page.locator("#refreshLogs").click();
 await until(()=>document.getElementById("logNote").textContent
  ==="Mở trên máy đang chạy DEXTER.exe để xem nhật ký.");
 assert.equal(await page.locator("#eventLog").evaluate(el=>el.classList.contains("offline")),true);
 assert.equal(await logRows.count(),1,"last good rows stay on screen");
 logBlocked=false;
 await page.locator("#refreshLogs").click();
 await until(()=>document.getElementById("logNote").textContent
  .startsWith("Cập nhật lúc "));
 assert.equal(await page.locator("#eventLog").evaluate(el=>el.classList.contains("offline")),false);
 assert.equal(context.pages().length,1);
 assert.deepEqual(failures,[]);
 console.log("PASS Chrome: dashboard, settings, autosave, QR and phone in a single hosted tab.");
}finally{await browser.close()}
