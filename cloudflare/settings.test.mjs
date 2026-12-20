import test from "node:test";
import assert from "node:assert/strict";
import vm from "node:vm";
import {PAGE, UI} from "./dashboard.mjs";

test("settings launches the local controller and never requests credentials",async()=>{
 const section=PAGE.split('data-page="settings"')[1].split('</section>')[0];
 assert.match(section,/id="openApiSettings"/);
 assert.doesNotMatch(section,/type="password"|id="apiId"|id="apiHash"/);
 const nodes={openApiSettings:{},apiSettingsStatus:{}};
 const calls=[];
 const launch=UI.slice(UI.indexOf("const desktopBase="),UI.indexOf("function offerDesktop"));
 vm.runInNewContext(launch,{byId:id=>nodes[id],AbortSignal,fetch:async(url,opts)=>{
   calls.push({url,opts});
   return {ok:true,json:async()=>({phase:"running"})};
 }});
 await nodes.openApiSettings.onclick();
 assert.equal(calls.length,1);
 assert.equal(calls[0].url,"http://127.0.0.1:18769/desktop/settings");
 assert.equal(calls[0].opts.method,"POST");
 assert.equal(calls[0].opts.body,undefined);
 assert.equal(calls[0].opts.credentials,"omit");
 assert.match(nodes.apiSettingsStatus.textContent,/Tiếp tục/);
});
