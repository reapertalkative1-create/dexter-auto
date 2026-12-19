import {chromium} from "playwright";
import {createServer} from "node:http";
import {readFileSync,mkdirSync} from "node:fs";
import assert from "node:assert/strict";
const html=readFileSync("login/DEXTER-SESSION.html","utf8").replace("__DEXTER_KEY__","test-only");
let accounts=[],paths=[];
const server=createServer((req,res)=>{
 if(req.url==="/"){res.setHeader("Content-Type","text/html;charset=utf-8");return res.end(html)}
 if(req.headers["x-dexter"]!=="test-only"){res.writeHead(403);return res.end()}
 if(req.method==="POST"){
  paths.push(req.url);
  if(req.url==="/add")accounts.push({slot:accounts.length+1,name:["Minh Anh","Hoàng Nam","Thu Hương"][accounts.length],username:"demo_"+(accounts.length+1),state:"live",checked:Math.floor(Date.now()/1000)});
  if(req.url==="/stop/2")accounts[1].state="saved";
  if(req.url==="/check/2")accounts[1].state="live";
  if(req.url==="/logout/2")accounts.splice(1,1);
 }
 res.end(JSON.stringify({accounts,busy:false,note:""}))
});
await new Promise(r=>server.listen(0,"127.0.0.1",r));
const browser=await chromium.launch();
mkdirSync("qa-results",{recursive:true});
try{
 const page=await browser.newPage({reducedMotion:"reduce",viewport:{width:1200,height:700}});
 page.setDefaultTimeout(5000);
 await page.goto("http://127.0.0.1:"+server.address().port);
 for(let i=1;i<=3;i++){
  await page.click("#teleLogin");
  await page.getByText("@demo_"+i,{exact:false}).waitFor();
 }
 const second=page.locator(".account-row").nth(1);
 await second.getByText("Tạm dừng").click();
 await second.getByText("Đã lưu").waitFor();
 await page.screenshot({path:"qa-results/backend-pc.png"});
 await page.reload();
 await second.getByText("Kết nối",{exact:true}).waitFor();
 await page.setViewportSize({width:390,height:844});
 await page.screenshot({path:"qa-results/backend-mobile.png",fullPage:true,animations:"disabled"});
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
 await second.getByText("Kết nối",{exact:true}).click();
 await second.getByText("Check Live").click();
 await second.getByText("Đăng xuất").click();
 await page.getByText("@demo_2",{exact:false}).waitFor({state:"detached"});
 assert.equal(await page.locator(".account-row").count(),2);
 assert.deepEqual(paths,["/add","/add","/add","/stop/2","/check/2","/check/2","/logout/2"]);
}finally{await browser.close();server.close()}
