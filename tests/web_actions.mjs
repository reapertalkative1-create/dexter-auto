// Exercise the actual inline controller against the live loopback server, with a minimal DOM.
import {runInNewContext} from "node:vm";
import {strict as assert} from "node:assert";
import {setTimeout as delay} from "node:timers/promises";
const origin=process.env.TEST_ORIGIN;
const markup=await (await fetch(origin+"/")).text();
class Element {
 constructor(){this.value="";this.dataset={};this.children=[];this.open=false;this.hidden=false;this.textContent=""}
 append(...nodes){this.children.push(...nodes)}
 replaceChildren(...nodes){this.children=nodes}
 focus(){}
 showModal(){this.open=true}
 close(result){this.returnValue=result;this.open=false;this.onclose?.()}
 reset(){}
 getContext(){return {fillRect(){}}}
}
const ids=Object.fromEntries(Array.from(markup.matchAll(/ id="([^"]+)"/g),m=>[m[1],new Element()]));
const $=id=>ids[id];
const storage=new Map();
const source=markup.split(/<script nonce="[^"]+">/)[1].split("</script>")[0];
let tick, writes=0;
const ctx={setTimeout,clearTimeout,document:{getElementById:$,createElement:()=>new Element(),documentElement:new Element(),querySelectorAll:()=>[]},location:{hash:"#"+process.env.TEST_KEY+"/settings",pathname:"/"},history:{replaceState(){}},sessionStorage:{setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},AbortSignal,setInterval(fn){tick=fn},fetch:(path,opts)=>{
 if(path==="/configure")writes++;
 return fetch(origin+path,{...opts,headers:{...opts.headers,Origin:origin}});
}};
runInNewContext(source,ctx);
async function until(ok){
 for(let i=0;i<120;i++){if(ok())return;await delay(15);await tick()}
 throw Error("Timeout "+$("error").textContent+" / "+$("banner").textContent+" / "+$("teleNote").textContent)
}
const submit=id=>$(id).onsubmit({preventDefault(){}});
await until(()=>$("health").textContent==="Backend đang chạy");
$("teleLogin").onclick();
assert(!$("tgModal").open&&$("settings").open&&!$("apiForm").hidden);
$("apiId").value="2345";$("apiId").oninput();
$("apiHash").value="f".repeat(31);$("apiHash").oninput();
await delay(780);assert.equal(writes,0);
$("apiHash").value+="f";$("apiHash").oninput();$("apiHash").oninput();
await until(()=>$("tgModal").open&&!$("methods").hidden);
assert.equal(writes,1);
assert.equal($("apiId").value,"");assert.equal($("apiHash").value,"");
assert($("apiForm").hidden&&$("configured").textContent.includes("Đã lưu"));
assert.deepEqual([...storage.keys()],["dexter-control"]);
await $("cancel").onclick();
$("editApi").onclick();
$("apiId").value="4321";$("apiHash").value="b".repeat(32);$("apiHash").oninput();
await delay(780);assert.equal(writes,1);
$("cancelEdit").onclick();assert.equal($("apiHash").value,"");
$("teleLogin").onclick();
assert($("tgModal").open&&!$("methods").hidden);
await $("tgPhone").onclick();
await until(()=>$("value").type==="tel");
$("value").value="+12025550199";submit("answerForm");
await until(()=>$("value").inputMode==="numeric");
$("value").value="00000";submit("answerForm");
await until(()=>$("value").inputMode==="text");
$("value").value="secret-test";submit("answerForm");
await until(()=>!$("tgModal").open&&$("count").textContent.includes("1 đang kết nối"));
assert.equal(storage.size,1);
assert.equal($("value").value,"");assert.equal($("apiHash").value,"");
$("teleLogin").onclick();await $("tgQr").onclick();await until(()=>$("qrImage").width>80);
await $("cancel").onclick();await until(()=>!$("tgModal").open);
const buttons=$("accounts").children[0].children[3].children;
assert.equal(buttons[1].textContent,"Tạm dừng");
await buttons[1].onclick();await until(()=>$("count").textContent.includes("0 đang kết nối"));
const connect=$("accounts").children[0].children[3].children[0];
assert.equal(connect.textContent,"Kết nối");
await connect.onclick();await until(()=>$("count").textContent.includes("1 đang kết nối"));
assert.equal(writes,1);
const fresh=Object.fromEntries(Object.keys(ids).map(id=>[id,new Element()]));
const next={...ctx,document:{...ctx.document,getElementById:id=>fresh[id]},setInterval(){}};
runInNewContext(source,next);
await until(()=>fresh.configured.textContent.includes("Đã lưu"));
assert(fresh.settings.open&&fresh.apiForm.hidden&&!fresh.tgModal.open);
assert.equal(writes,1);
const stop=$("shutdown").onclick();$("yes").onclick();await stop;
await until(()=>$("health").textContent==="Đã dừng");
console.log("PASS: embedded web actions, one-time API autosave, edit cancellation, reuse, phone, OTP, 2FA, QR canvas, cancel, pause, resume, shutdown. Simulated DOM + Telegram, real HTTP backend.");
