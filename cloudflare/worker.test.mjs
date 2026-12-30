import vm from "node:vm";
import test from 'node:test';
import assert from 'node:assert/strict';
import {handle} from './worker.mjs';
const env={};
const req=(path,method='GET')=>new Request('https://dashboard.example.org'+path,{method});
test('public dashboard works without secrets or login',async()=>{
 for(const path of ['/','/style.css','/app.js','/theme-init.js','/favicon.svg']){
  const response=await handle(req(path),{});
  assert.equal(response.status,200);
  assert.equal(response.headers.get('WWW-Authenticate'),null);
 }
});
test('fixed read-only routes and removed legacy APIs',async()=>{
 assert.equal((await handle(req('/api/state'),env)).status,404);
 assert.equal((await handle(req('/api/pair/windows/status'),env)).status,404);
 assert.equal((await handle(req('/api/status/windows'),env)).status,404);
 assert.equal((await handle(req('/style.css','POST'),env)).status,405);
 assert.equal((await handle(req('/api/invite/unknown'),env)).status,404);
 assert.equal((await handle(req('/api/invite/create','POST'),env)).status,503);
});

test('dashboard uses original workspace navigation and theme initialization',async()=>{
 const page=await (await handle(req('/'),{})).text();
 assert.match(page,/class="shell"/);
 assert.match(page,/id="themeToggle"/);
 assert.equal((page.match(/<a[^>]*href="#[^"]+"[^>]*><svg class="dex-icon"/g)||[]).length,6);
 assert.ok(page.indexOf('/theme-init.js')<page.indexOf('/style.css'));
 assert.match(page,/Web online/);
 assert.equal((await handle(req('/api/session'),{})).status,404);
});

test('dashboard permits the embedded control panel but never redirects to localhost',async()=>{
 const page=await handle(req('/'),{});
 const html=await page.text(),js=await(await handle(req('/app.js'),{})).text();
 assert.match(html,/id="pairForm"/);
 assert.doesNotMatch(html,/http:\/\/127\.0\.0\.1/);
 const endpoint='http://127.0.0.1:18769/desktop/';
 assert.ok(page.headers.get('Content-Security-Policy').includes("connect-src 'self' "+endpoint+";"));
 assert.equal(js.split(endpoint).length,2);
 assert.doesNotMatch(js,/location(?:.href)?\s*=\s*desktopBase/);
 assert.equal((await handle(req('/api/pair/windows/status'),{})).status,404);
});

test('both desktop entry points download the same DEXTER application',async()=>{
 const page=await(await handle(req('/'),{})).text();
 const link=id=>page.split(id+' href="')[1].split('"')[0];
 const download=link('backend-download-button"');
 assert.equal(download,link('id="tgDownload"'));
 assert.equal(download,"https://github.com/reapertalkative1-create/dexter-auto/releases/download/desktop-latest/DEXTER.exe");
 assert.ok(page.includes("actions/workflows/windows-exe.yml"));
 assert.equal(page.split("Tải DEXTER cho Windows").length-1,2);
 assert.doesNotMatch(page,/DEXTER Connect|DEXTER Login|DexterLogin\.exe|session-client\.yml/);
});

test('dashboard connection labels depend on real heartbeat, not on local service port',async()=>{
 const script=await (await handle(req('/app.js'),{})).text();
 const start=script.indexOf('function connectionView(data){');
 const end=script.indexOf('async function check(device){',start);
 assert.ok(start>=0&&end>start);
 const context=vm.createContext({});
 vm.runInContext(script.slice(start,end),context);
 const view=context.connectionView({connected:true,online:false,cpu_percent:11,ram_percent:42});
 assert.equal(view.label,'Kết nối online');
 assert.equal(view.cls,'is-online');
 assert.match(view.detail,/chưa được phát hiện/);
 assert.equal(context.connectionView({connected:false,claimed:true}).label,'Mất kết nối thiết bị');
 assert.equal(context.connectionView({connected:false,claimed:false}).label,'Chờ ghép nối');
});

test('DEXTER vector brand and six SVG navigation icons',async()=>{const page=await (await handle(req('/'),{})).text();const nav=page.match(/<nav[^>]*>[\s\S]*?<\/nav>/)[0];assert.match(page,/class="dex-brand-logo"/);assert.equal((nav.match(/<svg class="dex-icon"/g)||[]).length,6);assert.doesNotMatch(nav,/[⌘▦◎▣▤◇⚙]/);assert.match(page,/id="eyebrowText"/);const fav=await handle(req('/favicon.svg'),{});assert.equal(fav.status,200);assert.equal(fav.headers.get('content-type'),'image/svg+xml');});

test('Ubuntu VPS is merged into operations center',async()=>{const page=await (await handle(req('/'),{})).text();const js=await (await handle(req('/app.js'),{})).text();assert.doesNotMatch(page,/href="#vps-setup"/);assert.match(page,/id="vps-guide"/);assert.ok(page.indexOf('id="vps-guide"')>page.indexOf('data-page="support"'));assert.ok(page.indexOf('id="vps-guide"')<page.indexOf('data-page="settings"'));assert.ok(js.includes('raw==="vps-setup"?"support"'));});

test('fleet adds independent devices, migrates old slots and removes only selected device',async()=>{const script=await (await handle(req('/app.js'),{})).text();const ctx=vm.createContext({});vm.runInContext(script.slice(script.indexOf('const FLEET_KEY='),script.indexOf('let devices=loadFleet')),ctx);const list=vm.runInContext('let l=[];for(let i=0;i<50;i++)l=addFleet(l,{id:i.toString(16).padStart(64,"0"),token:"b".repeat(64),mode:i%2?"windows":"vps",name:"Device "+i});l',ctx);assert.equal(list.length,50);assert.equal(ctx.removeFleet(list,list[0].id).length,49);assert.equal(list.length,50);assert.throws(()=>ctx.addFleet(list,list[0]));const storage={getItem:()=>null},legacy={getItem:k=>k.endsWith("windows")?JSON.stringify({id:"a".repeat(64),token:"b".repeat(64)}):null};assert.equal(ctx.loadFleet(storage,legacy).length,1);assert.doesNotMatch(script,/sessions\[device\]/);const page=await(await handle(req('/'),{})).text();assert.match(page,/id="fleetList"/);assert.match(page,/id="deviceName"/);});

test('custom accessible notifications replace all browser popups',async()=>{const page=await(await handle(req('/'),{})).text(),script=await(await handle(req('/app.js'),{})).text();assert.match(page,/<dialog id="dexDialog"/);assert.match(page,/aria-labelledby="dexDialogTitle"/);assert.match(page,/id="dexToasts"[^>]*aria-live="polite"/);assert.doesNotMatch(script,/\b(?:alert|confirm|prompt)\s*\(/);assert.match(script,/await openDexDialog/);assert.match(script,/dexDialog.showModal\(\)/);assert.match(script,/heading.textContent=title;p.textContent=message/);assert.doesNotThrow(()=>new vm.Script(script));});

test('navigation and overview link to exactly the supported workspace pages',async()=>{
 const page=await(await handle(req('/'),{})).text();
 const js=await(await handle(req('/app.js'),{})).text();
 const expected=['forward','manager','overview','settings','support','terminal'];
 assert.deepEqual([...page.matchAll(/data-page="([^"]+)"/g)].map(m=>m[1]).sort(),expected);
 const links=html=>[...html.matchAll(/href="#([^"]+)"/g)].map(m=>m[1]).sort();
 assert.deepEqual(links(page.match(/<nav\b[\s\S]*?<\/nav>/)[0]),expected);
 assert.deepEqual(links(page.split('class="overview-actions"')[1].split('</section>')[0]),expected.filter(p=>p!=='overview'));
 assert.doesNotThrow(()=>new vm.Script(js));
});

test('account list replaces browser slots and device summary',async()=>{
 const page=await(await handle(req('/'),{})).text(),js=await(await handle(req('/app.js'),{})).text();
 for(const id of ['desktopPanel','desktopFrame','desktopRetry','remoteAccounts'])assert.ok(page.includes('id="'+id+'"'));
 assert.doesNotMatch(page,/adminTaskForm|adminProfileForm|webSessions|profileSummary|teleStats|Telegram Web/);
 assert.doesNotMatch(js,/dexter-login:\/\/open|dexter.local.manager/);
 assert.doesNotMatch(js,/dexter-login:/);
 assert.ok(js.includes('frame.src=desktopBase+"panel"'));
 assert.doesNotMatch(js,/followDesktop|window.open\(|start\/qr|start\/phone/);
});

test('FORWARD page embeds the control panel instead of the old share draft',async()=>{
 const page=await(await handle(req('/'),{})).text(),js=await(await handle(req('/app.js'),{})).text();
 assert.match(page,/<section class="workspace-page" data-page="forward" hidden><\/section>/);
 assert.doesNotMatch(page,/forwardConsent|forwardLink|forwardCopy|forwardOpen|forwardNotice|Bản nháp|DRAFT/);
 assert.ok(js.includes('host.hidden=!(view==="manager"||view==="settings"||view==="forward")'));
 assert.ok(js.includes('forward:["FORWARD","Gửi một link bài viết kênh vào các nhóm đã tham gia."]'));
 assert.ok(js.includes('view==="forward"?"Chuyển tiếp bài viết"'));
});

test('system log script is served GET-only and keeps the strict CSP',async()=>{
 const response=await handle(req('/system-log.js'),{});
 assert.equal(response.status,200);
 assert.equal(response.headers.get('content-type'),'application/javascript; charset=utf-8');
 assert.equal(response.headers.get('cache-control'),'no-store');
 const csp=response.headers.get('content-security-policy');
 assert.ok(csp.includes("script-src 'self';"));
 assert.ok(!csp.includes('unsafe-inline')&&!csp.includes('unsafe-eval'));
 const body=await response.text();
 assert.ok(body.length>500);
 assert.doesNotThrow(()=>new vm.Script(body));
 assert.ok(body.includes('http://127.0.0.1:18769/desktop/logs'));
 assert.ok(body.includes('DEXTER-system-log.txt'));
 assert.ok(body.includes('Mở trên máy đang chạy DEXTER.exe để xem nhật ký.'));
 assert.ok(!/\b(?:alert|confirm|prompt)\s*\(/.test(body));
 assert.ok(!/setInterval|setTimeout\s*\([^)]*load/.test(body),'no automatic refresh timer');
 assert.ok(!/innerHTML/.test(body),'all log text is drawn through textContent');
 assert.equal((await handle(req('/system-log.js','POST'),{})).status,405);
 assert.equal((await handle(req('/system-log.js','PUT'),{})).status,405);
});

test('terminal page loads the system log script after app.js and carries the area filter',async()=>{
 const response=await handle(req('/'),{});
 const page=await response.text();
 const appAt=page.indexOf('<script defer src="/app.js"></script>');
 const logAt=page.indexOf('<script defer src="/system-log.js"></script>');
 assert.ok(appAt>=0&&logAt>appAt,'system-log.js loads after app.js');
 assert.ok(page.indexOf('id="desktopFrame"')>logAt,'the panel frame is still in the page');
 for(const id of ['eventLog','exportLogs','clearLogs','logArea','logNote','refreshLogs'])
  assert.ok(page.includes('id="'+id+'"'),'terminal page keeps #'+id);
 const area=page.match(/<select id="logArea">([\s\S]*?)<\/select>/);
 assert.ok(area,'#logArea select exists');
 for(const value of ['forward','account','proxy','system'])
  assert.ok(area[1].includes('<option value="'+value+'">'),'area option '+value);
 assert.ok(page.includes('Nhật ký hệ thống'));
 assert.ok(page.includes('Sự kiện thật do DEXTER.exe ghi lại trên máy này'));
 assert.ok(page.includes('Tối đa 1000 mục.'));
 assert.ok(page.includes('Chỉ xem được trên máy đang chạy DEXTER.exe. Không ghi token, mã kết nối hay link nhóm.'));
 for(const gone of ['importModal','proxyModal','proxyClose','importClose'])
  assert.ok(!page.includes(gone),'removed id '+gone+' stays gone');
 const csp=response.headers.get('content-security-policy');
 assert.ok(csp.includes("script-src 'self';"));
});

test('terminal log rows have level, area and offline styles',async()=>{
 const css=await(await handle(req('/style.css'),{})).text();
 for(const rule of ['.event-row','.event-level','.level-warn','.level-error','.event-area','.event-log.offline','.log-tools'])
  assert.ok(css.includes(rule),'style '+rule);
 assert.ok(/\.event-row\{[^}]*grid-template-columns:/.test(css));
});
