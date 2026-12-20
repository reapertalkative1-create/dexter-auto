import test from "node:test";
import assert from "node:assert/strict";
import vm from "node:vm";
import {PAGE,UI} from "./dashboard.mjs";
import {handle} from "./worker.mjs";

test("One isolated frame handles Settings and Telegram without navigating the top window",async()=>{
 const csp=(await handle(new Request("https://dexter-auto.finnhr.workers.dev/"),{})).headers.get("Content-Security-Policy");
 assert.ok(csp.includes("frame-src http://127.0.0.1:18769/desktop/panel;"));
 assert.equal(PAGE.split('id="desktopFrame"').length,2);
 assert.doesNotMatch(PAGE,/apiHash|id="apiId"|type="password"/);
 const calls=[],events={},messages=[];
 const ids=Object.fromEntries(["desktopPanel","desktopFrame","desktopHelp","desktopRetry","desktopNote","desktopTitle","crumb","remoteAccounts","remoteSessions"].map(id=>[id,{dataset:{},replaceChildren(){}}]));
 ids.crumb.textContent="manager";
 ids.desktopFrame.contentWindow={postMessage:(data,target)=>messages.push({data,target})};
 const context={document:{getElementById:id=>ids[id]},window:{addEventListener:(k,v)=>events[k]=v},root:{dataset:{}},URL,AbortSignal,attachment:"sample",devices:[],render(){},MutationObserver:class{observe(){}},setTimeout(){},clearTimeout(){},fetch:async(url,opts)=>{
  calls.push({url,opts});return {ok:true,json:async()=>({embedded:true})};
 }};
 vm.runInNewContext(UI.slice(UI.indexOf("const byId=id=>")),context);
 await new Promise(setImmediate);
 assert.equal(calls.length,1);assert.equal(calls[0].url,"http://127.0.0.1:18769/desktop/ready");
 assert.equal(calls[0].opts.body,undefined);assert.equal(calls[0].opts.credentials,"omit");
 const source=ids.desktopFrame.contentWindow;
 const data={kind:"dexter-panel",state:"ready"};
 events.message({origin:"https://other.invalid",source,data});
 assert.equal(messages.length,0);
 events.message({origin:"http://127.0.0.1:18769",source,data});
 assert.equal(messages[0].data.view,"manager");
 ids.crumb.textContent="settings";events.hashchange();
 assert.equal(messages[1].data.view,"settings");
 assert.equal(calls.length,1);
 assert.equal(ids.desktopFrame.src,"http://127.0.0.1:18769/desktop/panel#sample");
 assert.equal(ids.desktopFrame.hidden,false);
});
