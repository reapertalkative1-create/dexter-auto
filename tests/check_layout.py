"""Real-Chrome layout check for the account list.

The panel must draw the status column and the buttons in fixed columns: before
this check they started wherever the flexible name column happened to end, so
consecutive accounts never lined up and the status dropped under the name.

Accounts are seeded in a temporary Controller, so nothing here touches the real
data folder, and CI's unittest discovery ignores this file because it does not
start with "test".
"""
import asyncio, os, tempfile, subprocess, shutil
from pathlib import Path
from test_local import Controller, Fake, dashboard_url, session_b64

CHECK = r"""
const {createRequire} = await import("node:module");
const require = createRequire(process.env.PW_PATH + "/node_modules/");
const {chromium} = require("playwright-core");
const {handle} = await import(process.env.WORKER_URL);
const {attachLocal} = await import(process.env.HOP_URL);
const {strict: assert} = require("node:assert");
const origin = "https://dexter-auto.finnhr.workers.dev";
const browser = await chromium.launch({channel: "chrome", headless: true});
// Poll a locator's text instead of racing the 1.5s panel poll.
const waitText = async (locator, text, timeout = 15000) => {
 const end = Date.now() + timeout;
 let last = "";
 for (;;) {
  last = ((await locator.textContent().catch(() => "")) || "").trim();
  if (last.includes(text)) return last;
  if (Date.now() > end) throw new Error("Chờ '" + text + "' nhưng thấy: " + last);
  await new Promise(r => setTimeout(r, 80));
 }
};
const openPanel = async (viewport, key) => {
 const context = await browser.newContext({viewport});
 const page = await context.newPage();
 const session = await context.newCDPSession(page);
 const {targetInfo: {browserContextId}} = await session.send("Target.getTargetInfo");
 for (const name of ["loopback-network", "local-network-access", "local-network"]) {
  try {
   await session.send("Browser.setPermission",
     {permission: {name}, setting: "granted", origin, browserContextId});
  } catch (e) {}
 }
 await context.route(origin + "/**", async route => {
  const u = new URL(route.request().url());
  const r = await handle(new Request(u), {});
  await route.fulfill({status: r.status, headers: Object.fromEntries(r.headers), body: await r.text()});
 });
 await attachLocal(context, {origin, port: Number(process.env.TEST_PORT)});
 await page.goto(origin + "/#attach/" + key);
 return {context, page, panel: page.frameLocator("#desktopFrame")};
};
try {
 // Wide on purpose: every page must fill the window instead of sitting in a
 // centred reading column.
 const {page, panel} = await openPanel({width: 1500, height: 950}, process.env.KEY);
 await panel.locator("#accounts .row").first().waitFor({timeout: 20000});
 const rows = panel.locator("#accounts .row");
 const n = await rows.count();
 assert.ok(n >= 3, "not enough seeded rows: " + n);
 const stateX = [], actionsX = [], stack = [];
 for (let i = 0; i < n; i++) {
  const s = await rows.nth(i).locator(".state").boundingBox();
  const a = await rows.nth(i).locator(".actions").boundingBox();
  // Compare the first line of each column, not the box: a row with a reason
  // line is taller and its centred box would look offset even when it is not.
  const status = await rows.nth(i).locator(".state .status").boundingBox();
  const name = await rows.nth(i).locator(".info strong").first().boundingBox();
  stateX.push(Math.round(s.x));
  actionsX.push(Math.round(a.x));
  stack.push(Math.round(status.y - name.y));
 }
 assert.equal(new Set(stateX).size, 1, "status column not aligned: " + stateX.join(","));
 assert.equal(new Set(actionsX).size, 1, "buttons column not aligned: " + actionsX.join(","));
 assert.ok(stack.every(d => Math.abs(d) < 8), "status stacked under the name: " + stack.join(","));
 // Every page is a workspace: it must fill the window, not sit centred in a
 // reading column. Check the frame and the panel, then each sidebar page's main.
 const frame = await page.locator("#desktopFrame").boundingBox();
 const viewport = page.viewportSize();
 assert.ok(frame.width > viewport.width * 0.66,
   "control frame still narrowed: " + Math.round(frame.width) + " of " + viewport.width);
 const list = await panel.locator("section.panel").first().boundingBox();
 assert.ok(list.width > frame.width * 0.9,
   "account panel narrower than its frame: " + Math.round(list.width) + " of " + Math.round(frame.width));
 const pageWidths = {};
 for (const name of ["overview", "manager", "forward", "terminal", "support", "settings"]) {
  await page.evaluate(p => { location.hash = "#" + p; }, name);
  const main = page.locator("main");
  await main.waitFor({timeout: 10000});
  const box = await main.boundingBox();
  pageWidths[name] = Math.round(box.width);
  assert.ok(box.width > viewport.width * 0.7,
    name + " page still narrowed: " + Math.round(box.width) + " of " + viewport.width);
 }
 // The FORWARD page lives inside the embedded panel too; its block must fill
 // the frame and the account list must step aside.
 await page.evaluate(() => { location.hash = "#forward"; });
 const forward = panel.locator("#forwardPage");
 await forward.waitFor({state: "visible", timeout: 8000});
 const forwardBox = await forward.boundingBox();
 assert.ok(forwardBox.width > frame.width * 0.9,
   "forward panel narrower than its frame: " + Math.round(forwardBox.width) + " of " + Math.round(frame.width));
 assert.equal(await panel.locator("#accountsPage").isVisible(), false, "accounts panel hidden on forward");
 // The cluster form is taller than a laptop window: its middle may scroll, but
 // its action row has to stay on screen and on top. A page rule that hid every
 // footer on this tab used to collapse it to zero height, so the buttons were
 // unreachable.
 // A paused cluster with one sent group already has progress; the only action
 // left is Bắt đầu (fresh round), never "Chạy tiếp".
 const cardButton = panel.locator(".fw-card .fw-card-foot button").first();
 assert.equal((await cardButton.textContent()).trim(), "Bắt đầu",
  "paused cluster offers Bắt đầu, not continue");
 const loadedSessions = target => target.evaluate(()=>data.forward.clusters.flatMap(c=>c.sessions)
  .filter(s=>Array.isArray(s.items)).map(s=>s.id));
 assert.deepEqual(await loadedSessions(forward),[],"cards have no group lists");
 assert.equal(await forward.evaluate(()=>data.forward.saved.length),0,"cards skip account catalog");
 await panel.locator("#forwardNew").click();
 const form = panel.locator("#forwardDialog");
 await form.waitFor({state: "visible", timeout: 8000});
 const footBox = await form.locator(".fw-dialog-foot").boundingBox();
 assert.ok(footBox && footBox.height > 20,
   "cluster form footer collapsed: " + JSON.stringify(footBox));
 assert.ok(footBox.y + footBox.height <= viewport.height + 1,
   "cluster form footer off screen: bottom " + Math.round(footBox.y + footBox.height)
   + " of " + viewport.height);
 const onTop = await form.locator(".fw-dialog-foot").evaluate(el => {
  const r = el.getBoundingClientRect();
  const hit = el.ownerDocument.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  return !!hit && el.contains(hit);
 });
 assert.ok(onTop, "cluster form footer is covered by the scrolling body");
 const picker=panel.locator("#forwardPicker");
 assert.equal(await picker.count(),1,"account picker has a separate dialog");
 await form.locator("#forwardPost").fill("https://t.me/kenh/123");
 await form.locator("#forwardList").fill("@nhommau");
 assert.equal(await form.locator("#forwardCheck").isDisabled(),true);
 await form.locator("#forwardChoose").click();
 const pickRows=picker.locator("#forwardPickRows input");
 const checkDialog=async dialog=>{
  const fit=await dialog.evaluate(el=>{
   const foot=el.querySelector(".fw-dialog-foot").getBoundingClientRect();
   return {overflow:[el,...el.querySelectorAll(".body,.fw-dialog-foot,#forwardPickRows,.fw-person")]
    .some(node=>node.scrollWidth>node.clientWidth+1),bottom:foot.bottom,height:el.ownerDocument.defaultView.innerHeight};
  });
  assert.ok(!fit.overflow && fit.bottom<=fit.height+1,JSON.stringify(fit));
 };
 await picker.locator("#forwardSearch").fill("@user5");
 assert.equal(await pickRows.count(),1);
 await pickRows.first().check();
 await checkDialog(picker);
 await page.keyboard.press("Escape");
 assert.equal(await picker.isVisible(),false);
 assert.equal(await form.locator("#forwardCheck").isDisabled(),true,"Esc drops draft changes");
 await form.locator("#forwardDialogClose").click();
 assert.equal(await form.evaluate(el => el.open), false, "close button leaves the form");
 // A cluster with many groups: the detail dialog and the edit form must each
 // give the rows list its own scrollbar. Before this check the detail list had
 // no height limit, so it grew past the dialog and the last groups were
 // unreachable; the edit form clipped its list the same way on a short window.
 await panel.locator(".fw-card .fw-card-top").first().click();
 const view = panel.locator("#forwardViewDialog");
 await view.waitFor({state: "visible", timeout: 8000});
 await view.locator("#forwardViewList .fw-row").nth(39).waitFor();
 assert.deepEqual(await loadedSessions(view),[1]);
 const detailSize = await view.evaluate(el=>({width:el.clientWidth,frame:innerWidth}));
 assert.ok(detailSize.width>=detailSize.frame*.9,"detail too narrow: "+JSON.stringify(detailSize));
 const stressDetail = async (dialog,wide) => {
  const m=await dialog.evaluate(el=>{
   const c=forwardCluster(forwardState.view);
   const original=c.sessions;
   const items=Array.from({length:131},(_,i)=>({link:"https://t.me/nhomkiemtra"+i,state:"pending"}));
   const reason="Tài khoản chưa tìm thấy kênh nguồn. Các nhóm đang chờ sẽ được giữ nguyên. Tự thử lại sau 1 phút.";
   try{
    c.sessions=Array.from({length:142},(_,i)=>({id:i+5000,slot:290+i,items,
     running:true,hold:i<35?"source":"",reason:i<35?reason:"",pending:131,total:131,next_in:91}));
    drawForwardView();
    const a=el.querySelector("#forwardViewSessionList"),b=el.querySelector("#forwardViewList");
    const message=el.querySelector("#forwardViewMessage");
    const box=e=>e.getBoundingClientRect();
    const first=a.firstElementChild;
    a.scrollTop=560;b.scrollTop=480;
    const observer=new MutationObserver(()=>{});
    observer.observe(el,{attributes:true,childList:true,characterData:true,subtree:true});
    drawForwardView();
    const idleWrites=observer.takeRecords().length;
    c.sessions[0].next_in=90;
    drawForwardView();
    const clock=first.querySelector(".fw-session-pick > :last-child");
    const unrelated=observer.takeRecords().filter(r=>!clock.contains(r.target)).length;
    observer.disconnect();
    return {rows:a.children.length,groups:b.children.length,scroll:[a.scrollTop,b.scrollTop],
     idleWrites,unrelated,
     side:box(a).right<=box(b).left,stack:box(a).bottom<=box(b).top,
     fits:[el,a,b,message,el.querySelector(".body")].every(e=>e.scrollWidth<=e.clientWidth+1),
     height:box(a.firstElementChild).height,why:message.textContent,visible:message.scrollHeight<=message.clientHeight+1,
     stable:first===a.firstElementChild,clock:a.firstElementChild.innerText,
     listsVisible:box(b).bottom<=box(el.querySelector(".body")).bottom+1&&b.clientHeight>=70&&a.clientHeight>=85,
     action:box(el.querySelector("#forwardViewEdit")).bottom<=innerHeight+1};
   }finally{c.sessions=original;drawForwardView()}
  });
  assert.equal(m.rows,142);assert.equal(m.groups,131);
  assert.equal(m.idleWrites,0,"an unchanged poll must leave the detail dialog alone");
  assert.equal(m.unrelated,0,"ticking one clock must not redraw other fields");
  assert.deepEqual(m.scroll,[560,480]);
  assert.ok(m.fits&&m.action&&m.stable&&m.visible,JSON.stringify(m));
  assert.ok(m.listsVisible,"both lists must be visible without scrolling the whole dialog: "+JSON.stringify(m));
  assert.ok(wide?m.side&&m.height<=48:m.stack,JSON.stringify(m));
  assert.ok(m.why.includes("giữ nguyên")&&!m.why.includes("1 phút"));
  assert.ok(m.clock.includes("1:30")&&!m.clock.includes("tìm thấy"),m.clock);
 };
 await stressDetail(view,true);
 const viewScroll = await view.locator("#forwardViewList").evaluate(el => {
  const moved = el.scrollTop;
  el.scrollTop = 400;
  const box = el.getBoundingClientRect();
  const body = el.closest(".body").getBoundingClientRect();
  return {rows: el.children.length, scrollable: el.scrollHeight > el.clientHeight + 4,
   scrolled: el.scrollTop > moved, inside: box.bottom <= body.bottom + 1};
 });
 assert.ok(viewScroll.scrollable && viewScroll.scrolled,
  "detail group list cannot scroll: " + JSON.stringify(viewScroll));
 assert.ok(viewScroll.inside, "detail group list clipped by its dialog: " + JSON.stringify(viewScroll));
 const scroll=await view.locator("#forwardViewList").evaluate(async el=>{
  const before=el.scrollTop,first=el.firstElementChild;
  await refresh();
  return {before,after:el.scrollTop,reused:first===el.firstElementChild};
 });
 assert.ok(scroll.before>0 && scroll.after===scroll.before && scroll.reused,JSON.stringify(scroll));
 await view.locator("#forwardViewSessionList .fw-session-pick").nth(1).click();
 await view.locator("#forwardViewList .fw-row.sent").nth(1).waitFor();
 assert.deepEqual(await loadedSessions(view),[2]);
 await view.locator("#forwardViewEdit").click();
 await form.waitFor({state: "visible", timeout: 8000});
 await form.locator("#forwardRowsList .fw-row").nth(39).waitFor();
 assert.deepEqual(await loadedSessions(form),[1]);
 // Editing a stopped cluster shows the whole saved list, including groups
 // already sent, because Bắt đầu resets the round and sends them again.
 assert.equal((await form.locator("#forwardStart").textContent()).trim(), "Bắt đầu",
  "edit form offers Bắt đầu for a paused cluster with progress");
 assert.equal(await form.locator("#forwardRestart").count(), 0,
  "separate restart button is gone");
 const loaded = (await form.locator("#forwardList").inputValue()).split(/\r?\n/)
  .filter(line => line.trim()).length;
 assert.equal(loaded, 40, "edit form loads the full saved group list");
 await form.locator("#forwardChoose").click();
 assert.equal(await pickRows.count(),2,"keep even a member without a usable session");
 assert.equal(await picker.locator("#forwardPickRows input:enabled").count(),0);
 assert.equal(await picker.locator("#forwardPickFree").isVisible(),false);
 await picker.locator("#forwardPickDone").click();
 const editScroll = await form.locator("#forwardRowsList").evaluate(el => {
  el.scrollTop = 0;
  el.scrollTop = 400;
  return {rows: el.children.length, scrollable: el.scrollHeight > el.clientHeight + 4,
   scrolled: el.scrollTop > 0};
 });
 assert.ok(editScroll.scrollable && editScroll.scrolled,
  "edit form group list cannot scroll: " + JSON.stringify(editScroll));
 await form.locator("#forwardDialogClose").click();
 // A cluster with one held account and one sending account reads as sending:
 // the card is a cluster summary, not one account's wait. Countdown and reason
 // belong to the account rows in the detail dialog.
 const holdCard=panel.locator(".fw-card").nth(1);
 assert.equal((await holdCard.locator(".cluster-chip").textContent()).trim(),"đang gửi",
  "a cluster with a sending account reads as sending");
 const holdBody=await holdCard.locator(".fw-card-body").innerText();
 assert.ok(holdBody.includes("1 phiên đang gửi"),"sending count on card: "+holdBody);
 assert.ok(holdBody.includes("1 chờ Telegram"),"hold counted once per account: "+holdBody);
 assert.ok(holdBody.includes("Đã gửi 0 · Bỏ qua 1"),"aggregate totals on card: "+holdBody);
 assert.ok(!/chờ Telegram \d/.test(holdBody),"no session countdown on the card: "+holdBody);
 assert.ok(!/\d+\/\d+/.test(holdBody),"no fraction on the card: "+holdBody);
 assert.equal(await holdCard.locator(".fw-card-why").count(),0,
  "no per-session reason on the card");
 assert.equal((await holdCard.locator(".fw-card-foot button").first().textContent()).trim(),"Dừng",
  "running cluster can still be stopped");
 // The detail dialog lists one row per account; the held account carries the
 // live countdown, the server's reason and its own group rows.
 await holdCard.locator(".fw-card-top").click();
 await view.waitFor({state:"visible",timeout:8000});
 const sessionRows=view.locator("#forwardViewSessionList .fw-session");
 assert.equal(await sessionRows.count(),2,"one row per account");
 const heldRow=sessionRows.nth(0);
 const heldText=await heldRow.innerText();
 assert.ok(heldText.includes("#3"),"held account named: "+heldText);
 assert.ok(heldText.includes("8:33:58"),"live FloodWait countdown: "+heldText);
 assert.ok(!heldText.includes("tự chạy tiếp"));
 await waitText(view.locator("#forwardViewMessage"),"tự chạy tiếp");
 assert.equal(await view.locator("#forwardViewMessage").getAttribute("title"),
  "Telegram yêu cầu đợi 8 giờ 33 phút. Cụm tự chạy tiếp khi hết đợi.",
  "full FloodWait reason in the tooltip");
 await view.locator("#forwardViewFilter").selectOption("skipped");
 assert.equal(await view.locator("#forwardViewList .fw-row").count(),0,
  "held account has no skipped rows yet");
 await sessionRows.nth(1).locator("b").first().click();
 await view.locator("#forwardViewFilter").selectOption("skipped");
 await view.locator("#forwardViewList .fw-row.skipped").first().waitFor();
 assert.equal(await view.locator("#forwardViewList .fw-row").count(),1,
  "skipped filter keeps only skipped rows");
 const skipRow=view.locator("#forwardViewList .fw-row").first();
 assert.ok((await skipRow.innerText()).includes("Nhóm riêng tư"),"skipped reason shown");
 assert.equal(await skipRow.locator(".fw-why").getAttribute("title"),
  "Nhóm riêng tư, tài khoản không tự vào được.","full skipped note in the tooltip");
 await view.locator("#forwardViewFilter").selectOption("pending");
 assert.equal(await view.locator("#forwardViewList .fw-row").count(),29,
  "pending filter keeps pending rows");
 await view.locator("#forwardViewFilter").selectOption("");
 assert.equal(await view.locator("#forwardViewList .fw-row").count(),30,
  "empty filter shows every row again");
 await view.locator("#forwardViewSearch").fill("#3");
 assert.equal(await sessionRows.count(),1);
 await view.locator('#forwardViewStates [data-state="sending"]').click();
 assert.equal(await sessionRows.count(),0);
 assert.equal(await view.locator("#forwardViewList .fw-row").count(),0);
 await view.locator("#forwardViewClose").click();
 // CSS can hide the enclosing dashboard page without a visibilitychange on
 // the child document. It must not continue asking for large snapshots.
 const reads=[];
 page.on("request", r=>{if(new URL(r.url()).pathname==="/accounts")reads.push(r.url())});
 await page.evaluate(()=>{location.hash="#overview"});
 await page.locator("#desktopPanel").waitFor({state:"hidden"});
 await page.waitForTimeout(350);
 const hiddenReads=reads.length;
 await page.waitForTimeout(1800);
 assert.equal(reads.length,hiddenReads,"inactive dashboard iframe must stop polling");
 // --- Task 2: create a forward cluster from Quản lý Session ----------------
 const forwardPosts = [];
 page.on("request", r => {
  try {
   if (r.method() === "POST" && new URL(r.url()).pathname === "/forward") forwardPosts.push(r.postData() || "");
  } catch (e) {}
 });
 await page.evaluate(() => { location.hash = "#manager"; });
 const accountsPage = panel.locator("#accountsPage");
 await accountsPage.waitFor({state: "visible", timeout: 10000});
 await accountsPage.evaluate(()=>refresh());
 assert.equal(await accountsPage.evaluate(()=>data.forward),null);
 assert.equal(await panel.locator("#bulkForward").count(), 1, "missing #bulkForward");
 assert.equal((await panel.locator("#bulkForward").textContent()).trim(), "Tạo cụm chuyển tiếp");
 await panel.locator("#accounts .row").nth(6).waitFor({timeout: 10000});
 // Two pages, so "chọn theo bộ lọc" can prove it keeps rows it cannot see.
 await waitText(panel.locator("#pageInfo"), "1–100 / 117");
 const rowOfSlot = slot => panel.locator("#accounts .row").nth(slot - 1);
 for (const slot of [3, 5, 7]) {
  const text = await rowOfSlot(slot).innerText();
  assert.ok(text.includes("#" + slot), "row " + slot + ": " + text);
 }
 await rowOfSlot(3).locator("input[type=checkbox]").check();
 await rowOfSlot(5).locator("input[type=checkbox]").check();
 await rowOfSlot(7).locator("input[type=checkbox]").check();
 assert.equal((await panel.locator("#selectCount").textContent()).trim(), "3 đã chọn");
 assert.equal(await panel.locator("#bulkOps").isVisible(), true);
 assert.equal(await panel.locator("#bulkForward").isEnabled(), true);
 await panel.locator("#nextPage").click();
 await waitText(panel.locator("#pageInfo"), "101–117 / 117");
 assert.equal((await panel.locator("#selectCount").textContent()).trim(), "3 đã chọn · 3 ngoài trang");
 assert.equal(await panel.locator("#bulkForward").isEnabled(), true, "off-page selection can create a cluster");
 const hireForm = panel.locator("#forwardDialog");
 const clustersBefore = await panel.locator("#forwardClusterList .fw-card").count();
 await panel.locator("#bulkForward").click();
 await hireForm.waitFor({state: "visible", timeout: 10000});
 assert.equal(await page.evaluate(() => location.hash), "#manager", "parent page stays put");
 assert.equal((await hireForm.locator("#forwardDialogTitle").textContent()).trim(), "Thêm cụm");
 const source = await waitText(hireForm.locator("#forwardSource"), "thiếu điều kiện");
 assert.ok(source.includes("1 tài khoản hợp lệ"), source);
 assert.ok(source.includes("bỏ qua 1 tài khoản đã có cụm"), source);
 assert.ok(source.includes("bỏ qua 1 tài khoản thiếu điều kiện"), source);
 assert.ok((await hireForm.locator("#forwardSlotNote").textContent()).includes("#5"), "free account copied");
 assert.equal(await hireForm.locator("#forwardStart").isDisabled(), true, "missing post keeps create disabled");
 assert.equal(await hireForm.locator("#forwardCheck").isDisabled(), true);
 assert.equal(forwardPosts.length, 0, "opening the form must not save or start");
 await hireForm.locator("#forwardDialogClose").click();
 assert.equal(await hireForm.isVisible(), false);
 assert.equal((await panel.locator("#selectCount").textContent()).trim(), "3 đã chọn · 3 ngoài trang",
  "close keeps the selection");
 assert.ok((await panel.locator("#pageInfo").textContent()).trim().startsWith("101–117 / 117"), "close keeps the page");
 assert.equal(await panel.locator("#accountFilter").inputValue(), "");
 assert.equal(await panel.locator("#accountSearch").inputValue(), "");
 assert.equal(await panel.locator("#forwardClusterList .fw-card").count(), clustersBefore, "no cluster created");
 assert.equal(forwardPosts.length, 0);
 await panel.locator("#tileSelected").click();
 assert.equal((await panel.locator("#selectCount").textContent()).trim(), "0 đã chọn");
 // A filter selection keeps every matching slot across pages: 110 accounts,
 // ten of them on the second page. A bulk group assignment proves the same
 // selection reaches the backend, and creating a cluster copies all of it.
 await panel.locator("#accountSearch").fill("bulk");
 await waitText(panel.locator("#pageInfo"), "1–100 / 110");
 assert.equal(await panel.locator("#bulkOps").isHidden(), true);
 const allMatches = panel.locator("#selectAll");
 await allMatches.check();
 await waitText(panel.locator("#selectCount"), "110 đã chọn · 10 ngoài trang");
 assert.equal(await panel.locator("#selectAll").isChecked(), true);
 assert.equal(await panel.locator("#bulkForward").isEnabled(), true);
 await panel.locator("#groupManage").click();
 const groupDialog = panel.locator("#groupDialog");
 await groupDialog.waitFor({state: "visible", timeout: 8000});
 await groupDialog.locator("#groupName").fill("nhom-lon");
 await groupDialog.locator("#groupSave").click();
 await waitText(panel.locator("#groupChips"), "nhom-lon");
 await groupDialog.locator("#groupDialogClose").click();
 const gid = await panel.locator("#bulkGroup").evaluate(sel => {
  const option = [...sel.options].find(o => o.textContent.includes("nhom-lon"));
  return option ? option.value : "";
 });
 assert.ok(gid, "group option after creating it");
 await panel.locator("#bulkGroup").selectOption(gid);
 await panel.locator("#bulkGroupAdd").click();
 await waitText(panel.locator("#groupChips"), "nhom-lon · 110");
 await panel.locator("#nextPage").click();
 await waitText(panel.locator("#pageInfo"), "101–110 / 110");
 assert.equal((await panel.locator("#selectCount").textContent()).trim(), "110 đã chọn · 100 ngoài trang");
 const pageRows = panel.locator("#accounts .row");
 assert.equal(await pageRows.count(), 10);
 assert.equal(await pageRows.locator("input[type=checkbox]:checked").count(), 10, "whole page stays ticked");
 assert.equal(await panel.locator("#selectAll").isChecked(), true);
 assert.equal(await panel.locator("#bulkOps").isVisible(), true);
 await allMatches.uncheck();
 await waitText(panel.locator("#selectCount"), "0 đã chọn");
 assert.equal(await pageRows.locator("input[type=checkbox]:checked").count(), 0);
 await allMatches.check();
 await waitText(panel.locator("#selectCount"), "110 đã chọn · 100 ngoài trang");
 await page.waitForTimeout(1700);
 assert.equal((await panel.locator("#selectCount").textContent()).trim(), "110 đã chọn · 100 ngoài trang",
  "a poll keeps the off-page selection");
 await panel.locator("#bulkForward").click();
 await hireForm.waitFor({state: "visible", timeout: 10000});
 const fullSource = await waitText(hireForm.locator("#forwardSource"), "110 tài khoản hợp lệ");
 assert.ok(fullSource.includes("bỏ qua 0 tài khoản đã có cụm"), fullSource);
 assert.ok(fullSource.includes("bỏ qua 0 tài khoản thiếu điều kiện"), fullSource);
 const summary = await hireForm.locator("#forwardSlotNote").textContent();
 assert.ok(summary.includes("+107"), "summary names three and the rest: " + summary);
 assert.equal((await hireForm.locator("#forwardFootNote").textContent()).trim(), "110 tài khoản · 0 dòng nhóm");
 assert.equal(await hireForm.locator("#forwardStart").isDisabled(), true);
 assert.equal(forwardPosts.length, 0);
 await hireForm.locator("#forwardDialogClose").click();
 assert.equal((await panel.locator("#selectCount").textContent()).trim(), "110 đã chọn · 100 ngoài trang");
 assert.ok((await panel.locator("#pageInfo").textContent()).trim().startsWith("101–110 / 110"));
 // Changing the filter keeps only the accounts inside the new list.
 await panel.locator("#accountSearch").fill("bulk 110");
 await waitText(panel.locator("#pageInfo"), "1–1 / 1");
 await waitText(panel.locator("#selectCount"), "1 đã chọn");
 const afterFilter = (await panel.locator("#selectCount").textContent()).trim();
 assert.equal(afterFilter, "1 đã chọn", "out-of-list accounts are dropped: " + afterFilter);
 assert.equal(await panel.locator("#nextPage").isDisabled(), true);
 assert.equal(await panel.locator("#bulkForward").isEnabled(), true);
 // A fresh phone-width context: both dialogs have to fit the narrow window
 // and Xong has to apply the draft, without relying on a mid-session resize
 // (Chromium keeps stale iframe hit-test geometry after an emulated resize).
 const narrow = await openPanel({width: 390, height: 720}, process.env.KEY2);
 const nPage = narrow.page, nPanel = narrow.panel;
 await nPage.evaluate(() => { location.hash = "#forward"; });
 const nForward = nPanel.locator("#forwardPage");
 await nForward.waitFor({state: "visible", timeout: 20000});
 await nForward.locator(".fw-card").first().waitFor({timeout: 20000});
 await nForward.locator(".fw-card .fw-card-top").first().click();
 const nView=nPanel.locator("#forwardViewDialog");
 await nView.waitFor({state:"visible"});
 await nView.locator("#forwardViewList .fw-row").nth(39).waitFor();
 await stressDetail(nView,false);
 await nView.locator("#forwardViewClose").click();
 await nPanel.locator("#forwardNew").click();
 const nForm = nPanel.locator("#forwardDialog");
 await nForm.waitFor({state: "visible", timeout: 8000});
 await nForm.locator("#forwardPost").fill("https://t.me/kenh/123");
 await nForm.locator("#forwardList").fill("@nhommau");
 await nForm.locator("#forwardChoose").click();
 const nPicker = nPanel.locator("#forwardPicker");
 const nRows = nPicker.locator("#forwardPickRows input");
 await nPicker.waitFor({state: "visible", timeout: 8000});
 await checkDialog(nPicker);
 await nPicker.locator("#forwardTaken").click();
 assert.equal(await nRows.count(), 4);
 assert.equal(await nPicker.locator("#forwardPickRows input:enabled").count(), 0);
 await nPicker.locator("#forwardFree").click();
 await nPicker.locator("#forwardSearch").fill("#5");
 await nRows.first().check();
 await nPicker.locator("#forwardSelected").click();
 assert.equal(await nRows.count(), 1);
 await checkDialog(nPicker);
 await nPicker.locator("#forwardPickDone").click();
 await checkDialog(nForm);
 assert.equal(await nForm.locator("#forwardPost").inputValue(), "https://t.me/kenh/123");
 assert.equal(await nForm.locator("#forwardList").inputValue(), "@nhommau");
 assert.equal(await nForm.locator("#forwardStart").isEnabled(), true);
 await narrow.context.close();
 console.log("PASS layout: " + n + " rows, status x=" + stateX[0] + ", buttons x=" + actionsX[0]
   + ", frame " + Math.round(frame.width) + "/" + viewport.width
   + ", panel " + Math.round(list.width) + ", pages " + JSON.stringify(pageWidths)
   + ", narrow 390x720");
} finally {
 await browser.close();
}
"""


BULK = 110


def seed(c):
    """Give the panel a few accounts with the states it has to draw.

    Slots 8..117 are dull "bulk" accounts: they exist so a selection can span
    several pages, which a handful of rows could never show.
    """
    import base64
    b = c.backend
    last = 7 + BULK
    for i in range(1, last + 1):
        (b.folder / f"slot-{i}.session").write_bytes(base64.b64decode(session_b64(i)))
    with b.db:
        for i in range(1, 8):
            b.db.execute(
                "INSERT INTO accounts(slot,name,username,state,checked) VALUES(?,?,?,?,?)",
                 (i, f"Tai khoan {i}", f"user{i}", "saved", 1797843132))
        b.db.executemany(
            "INSERT INTO accounts(slot,name,username,state,checked) VALUES(?,?,?,?,?)",
            [(i, f"Tai khoan bulk {i - 7}", f"bulk{i - 7}", "saved", 1797843132)
             for i in range(8, last + 1)])
        b.db.execute("UPDATE accounts SET alias=? WHERE slot=5", ("Tên" + "x"*75,))
        b.db.execute("UPDATE accounts SET state='reauth' WHERE slot=2")
        # Slot 7 is the "missing a condition" account for the handover: no
        # usable session, so no cluster may offer it.
        b.db.execute("UPDATE accounts SET state='reauth' WHERE slot=7")
    for i, verdict, note in ((1, "ok", ""), (2, "ok", ""),
                             (3, "blocked", "Tạm khoá do vi phạm điều khoản Telegram."),
                             (4, "blocked", "Tạm khoá do vi phạm điều khoản Telegram."),
                             (5, "limited", "Tạm khoá: bị hạn chế gửi tin."),
                             (6, "limited", "Tạm khoá: bị hạn chế gửi tin.")):
        b.registry.health(i, verdict, note, 0)
    # Without credentials the panel writes "Cần cấu hình API" over the state and
    # hides the health badge, so seed the config the other tests use.
    from backend import check_config
    b.config = check_config("1234", "b" * 32)
    # One paused cluster with more groups than fit in the list: the detail
    # dialog and the edit form both have to scroll it, never clip it. A cluster
    # is one post sent by several accounts, so it holds two sessions here.
    with b.db:
        b.db.execute("INSERT INTO forward_clusters(link,created) VALUES('https://t.me/kenh/12',0)")
        b.db.execute("INSERT INTO forward_sessions(cluster,slot,round,phase,reason)"
                     " VALUES(1,1,1,'paused','')")
        b.db.execute("INSERT INTO forward_sessions(cluster,slot,round,phase,reason)"
                     " VALUES(1,2,2,'paused','')")
        b.db.executemany(
            "INSERT INTO forward_group(round,key,link,title,state,note,at)"
            " VALUES(1,?,?,?,?,'',0)",
            [(f"username:nhom{i}", f"https://t.me/baobanthantai7979yoko{i}", "",
              "sent" if i == 1 else "pending")
             for i in range(1, 41)])
        b.db.executemany(
            "INSERT INTO forward_group(round,key,link,title,state,note,at)"
            " VALUES(2,?,?,?,?,'',0)",
            [(f"username:nhom{i}", f"https://t.me/baobanthantai7979yoko{i}", "",
              "sent" if i <= 2 else "pending")
             for i in range(1, 41)])
    # A second cluster whose first session is parked by a Telegram FloodWait
    # while the sibling keeps sending: the card speaks for the cluster (one
    # sending, one waiting) and the account detail carries the countdown and
    # the server's reason. One skipped group gives the filter something to keep.
    with b.db:
        b.db.execute("INSERT INTO forward_clusters(link,created) VALUES('https://t.me/kenh/99',0)")
        b.db.execute("INSERT INTO forward_sessions(cluster,slot,round,phase,reason)"
                     " VALUES(2,3,3,'running','')")
        b.db.execute("INSERT INTO forward_sessions(cluster,slot,round,phase,reason)"
                     " VALUES(2,4,4,'running','')")
        b.db.executemany(
            "INSERT INTO forward_group(round,key,link,title,state,note,at)"
            " VALUES(3,?,?,?,'pending','',0)",
            [(f"username:nhomc{i}", f"https://t.me/nhomc{i}", "")
             for i in range(1, 31)])
        b.db.executemany(
            "INSERT INTO forward_group(round,key,link,title,state,note,at)"
            " VALUES(4,?,?,?,?,?,0)",
            [(f"username:nhomc{i}", f"https://t.me/nhomc{i}", "",
              "skipped" if i == 1 else "pending",
              "Nhóm riêng tư, tài khoản không tự vào được." if i == 1 else "")
             for i in range(1, 31)])
    b.forward_runs[3]={"id":3,"cluster":2,"session":3,"phase":"running","round":3,
                       "running":True,"hold":"flood","next_in":30838,
                       "reason":"Telegram yêu cầu đợi 8 giờ 33 phút. Cụm tự chạy tiếp khi hết đợi.",
                       "sent":0,"failed":0,"slot":3,"gap":(150,180)}
    b.forward_runs[4]={"id":4,"cluster":2,"session":4,"phase":"running","round":4,
                       "running":True,"hold":"","next_in":95,
                       "reason":"","sent":5,"failed":0,"slot":4,"gap":(150,180)}


async def main():
    with tempfile.TemporaryDirectory() as temp:
        subprocess.run([shutil.which("npm.cmd") or "npm", "install", "--prefix", temp,
                        "--ignore-scripts", "--no-audit", "--no-fund", "--no-save",
                        "playwright-core@1.51.1"], check=True, timeout=180)
        c = Controller(Path(temp) / "home", 0, public="127.0.0.1:18769")
        await c.open(True, Fake)
        try:
            seed(c)
            env = dict(os.environ, PW_PATH=temp, TEST_PORT=str(c.port),
                       HOP_URL=Path(__file__).with_name("localhop.mjs").as_uri(),
                       WORKER_URL=Path(__file__).resolve().parent.parent.joinpath(
                           "cloudflare", "worker.mjs").as_uri(),
                       KEY=dashboard_url(c.authority).split("#attach/")[1],
                       KEY2=dashboard_url(c.authority).split("#attach/")[1])
            child = await asyncio.create_subprocess_exec(
                "node", "--input-type=module", "-e", CHECK, env=env)
            if await asyncio.wait_for(child.wait(), 180):
                raise SystemExit(1)
        finally:
            await c.close()


asyncio.run(main())
