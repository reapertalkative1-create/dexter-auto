// The local panel loaded top-level, the way a browser tab or the old window
// showed it. Chrome stands in for the user's browser; the controller is the
// throwaway test one. The window's own control surface is tested in desktop.mjs.
import {createRequire} from "node:module";
import {strict as assert} from "node:assert";
import {join} from "node:path";
import {attachLocal, APP} from "./localhop.mjs";
const {chromium}=createRequire(import.meta.url)(join(process.env.PW_PATH,"node_modules","playwright-core"));
const browser=await chromium.launch({channel:"chrome",headless:true});
const panel=APP+"/desktop/panel";
const failures=[];
try{
 const context=await browser.newContext({acceptDownloads:true,viewport:{width:1180,height:820}});
 await attachLocal(context,{origin:"https://dexter-auto.finnhr.workers.dev",port:Number(process.env.TEST_PORT),dest:"document"});
 const page=await context.newPage();
 page.setDefaultTimeout(10000);
 page.on("pageerror",e=>{failures.push(e.message);console.log("Page error:",e.message.slice(0,160))});
 await page.goto(panel+"#"+process.env.TEST_KEY);
 await page.getByText("Backend đang chạy").first().waitFor({timeout:15000});
 // Standalone mode: the page knows it is top-level and draws its own app bar.
 assert.equal(await page.locator("html").getAttribute("data-standalone"),"");
 assert.equal(await page.locator("#appbar").isVisible(),true);
 assert.deepEqual(await page.locator("#appNav button").allTextContents(),["Tài khoản","Chuyển tiếp","Cài đặt"]);
 assert.equal(await page.locator("#navManager").getAttribute("aria-current"),"page");
 assert.equal(await page.locator("#standaloneRetry").isHidden(),true);
 assert.equal(await page.locator("#switchMode").isVisible(),true);
 assert.equal(await page.locator("#footNote").textContent(),"Đóng cửa sổ vẫn chạy trong khay hệ thống.");
 // The bar switches the views without any message from a parent page.
 await page.locator("#navForward").click();
 assert.equal(await page.locator("html").getAttribute("data-view"),"forward");
 assert.equal(await page.locator("#navForward").getAttribute("aria-current"),"page");
 assert.equal(await page.locator("#forwardPage").isVisible(),true);
 assert.equal(await page.locator("#accountsPage").isHidden(),true);
 await page.locator("#navSettings").click();
 assert.equal(await page.locator("html").getAttribute("data-view"),"settings");
 assert.equal(await page.locator("#settings").evaluate(el=>el.open),true);
 assert.equal(await page.locator("#navSettings").getAttribute("aria-current"),"page");
 assert.equal(await page.locator("#navForward").getAttribute("aria-current"),null);
 await page.locator("#navManager").click();
 assert.equal(await page.locator("html").getAttribute("data-view"),"manager");
 assert.equal(await page.locator("#navManager").getAttribute("aria-current"),"page");
 assert.equal(await page.locator("#accountsPage").isVisible(),true);
 // The theme switch lives in the page now instead of the dashboard shell.
 const before=await page.locator("html").getAttribute("data-theme");
 await page.locator("#switchMode").click();
 assert.notEqual(await page.locator("html").getAttribute("data-theme"),before);
 await page.locator("#switchMode").click();
 assert.equal(await page.locator("html").getAttribute("data-theme"),before);
 // Proxy export is a real download from the window.
 await page.locator("#proxyPool").click();
 await page.locator("#hubModal[open]").waitFor({timeout:4000});
 assert.equal(await page.locator("#proxyFile").count(),1);
 // A URL line and a bare line: the export must hand each one back in the
 // shape it arrived in, not rebuild both as URLs.
 await page.locator("#proxyFile").setInputFiles({name:"proxy.txt",mimeType:"text/plain",buffer:Buffer.from("socks5://bob:pw@1.2.3.4:1080\n9.9.9.9:3128:ann:secret\n")});
 await page.locator("#proxyImport").click();
 await page.locator("#proxyTable li").first().waitFor({timeout:20000});
 const downloading=page.waitForEvent("download",{timeout:8000});
 await page.locator("#proxyExportAll").click();
 const download=await downloading;
 assert.equal(download.suggestedFilename(),"proxy.txt");
 const stream=await download.createReadStream();
 let exported="";
 for await(const chunk of stream)exported+=chunk.toString("utf8");
 assert.equal(exported,"socks5://bob:pw@1.2.3.4:1080\n9.9.9.9:3128:ann:secret\n");
 await page.locator("#hubClose").click();
 await page.locator("#hubModal").waitFor({state:"hidden",timeout:4000});
 // Reopening the window without a grant reuses the stored token...
 await page.goto(panel);
 await page.getByText("Backend đang chạy").first().waitFor({timeout:15000});
 // ...and with the token gone, the same-origin ticket + claim recover it.
 await page.evaluate(()=>localStorage.removeItem("dexter-control"));
 await page.goto(panel);
 await page.getByText("Backend đang chạy").first().waitFor({timeout:15000});
 // A stale token with the ticket refused lands on "locked", where the page's
 // own "Kết nối lại" asks for a fresh ticket and recovers.
 await page.evaluate(()=>localStorage.setItem("dexter-control","0".repeat(64)));
 await page.route(APP+"/desktop/ticket",route=>route.fulfill({status:403,body:"{}"}));
 await page.goto(panel);
 await page.locator("#standaloneRetry").waitFor({state:"visible",timeout:15000});
 assert.match(await page.locator("#banner").innerText(),/DEXTER\.exe/);
 await page.unroute(APP+"/desktop/ticket");
 await page.locator("#standaloneRetry").click();
 await page.getByText("Backend đang chạy").first().waitFor({timeout:15000});
 assert.equal(await page.locator("#standaloneRetry").isHidden(),true);
 assert.equal(await page.locator("#banner").isHidden(),true);
 assert.deepEqual(failures,[]);
 console.log("PASS panel: top-level local panel, app bar views, theme, proxy export download, token recovery, reconnect.");
}finally{
 await browser.close();
}
