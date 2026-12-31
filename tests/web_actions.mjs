// Exercise the actual inline controller against the live loopback server, with a minimal DOM.
import {runInNewContext, runInContext} from "node:vm";
import {strict as assert} from "node:assert";
import {setTimeout as delay} from "node:timers/promises";
const origin=process.env.TEST_ORIGIN;
import {get} from "node:http";
const markup=await new Promise((resolve,reject)=>{
 get(origin+"/desktop/panel",{headers:{"Sec-Fetch-Dest":"iframe"}},r=>{
  let html="";r.setEncoding("utf8");r.on("data",s=>html+=s);r.on("end",()=>resolve(html));
 }).on("error",reject);
});
class Element {
  constructor(){this.value="";this.dataset={};this.children=[];this.open=false;this.hidden=false;this.textContent="";this.style={};this.className="";this.classList=new Set();
  this.classList.toggle=(name,on)=>on?this.classList.add(name):this.classList.delete(name)}
 append(...nodes){this.children.push(...nodes)}
 insertBefore(node,ref){this.children.splice(ref?this.children.indexOf(ref):this.children.length,0,node)}
 removeChild(node){this.children.splice(this.children.indexOf(node),1)}
 replaceChildren(...nodes){this.children=nodes}
 setAttribute(key,value){this[key]=String(value)}
 getAttribute(key){return this[key]??null}
 focus(){}
 showModal(){this.open=true}
 close(result){this.returnValue=result;this.open=false;this.onclose?.()}
 reset(){}
 getContext(){return {fillRect(){}}}
}
const ids=Object.fromEntries(Array.from(markup.matchAll(/ id="([^"]+)"/g),m=>[m[1],new Element()]));
assert(!["shutdown","pair","share","pairCode","pairState","pairNote"].some(id=>id in ids));
assert(!markup.includes("Đồng bộ trạng thái lên web")&&!markup.includes("Dừng backend"));
// The dashboard tiles are created while the page renders, so an element joins
// the lookup table the moment its id is set.
Object.defineProperty(Element.prototype,"id",{get(){return this._id||""},
 set(v){this._id=v;ids[v]=this}});
const $=id=>ids[id];
const tileEls=()=>[...$("dashGroups").children,...$("dashHealths").children];
const filtersShown=()=>tileEls().map(t=>t.dataset.filter);
const selectState=value=>{$("accountFilter").value=value;$("accountFilter").onchange()};
// The real page ships the selection bar hidden and lets the controller reveal
// it, so the simulation has to start from the same state or a missing line
// would slip through unnoticed.
$("bulkBar").hidden=true;
$("bulkOps").hidden=true;
const storage=new Map();
const source=markup.split(/<script nonce="[^"]+">/)[1].split("</script>")[0];
let tick=async()=>{},writes=0,listener,visibility;
// The startup switch talks to Windows' Run key, which belongs to the machine
// running the suite rather than to a throwaway backend, so the page's request
// is answered here and the write is never forwarded to the real controller.
const auto={calls:[],reply:{ok:true,autostart:true},fail:"",state:null};
const events=[];
const calls=[];
const hook={fn:null};
const parent={postMessage(event,to){assert.equal(to,"https://dexter-auto.finnhr.workers.dev");events.push(event)}};
const window={addEventListener(name,fn){if(name==="message")listener=fn}};
// All tiles are shortcuts into the filter box.
// The page builds <option> nodes for the region filter, so the shim needs one.
class Option {constructor(text,value){this.text=text;this.value=value;this.textContent=text}}
const ctx={window,parent,setTimeout,clearTimeout,Option,document:{getElementById:$,createElement:()=>new Element(),documentElement:new Element(),querySelectorAll:(sel)=>sel.startsWith(".dash .tile")?tileEls().filter(el=>sel.includes("[data-filter]")?"filter" in el.dataset:true):[]},location:{hash:"#"+process.env.TEST_KEY,pathname:"/"},history:{replaceState(){}},localStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},AbortSignal,setInterval(fn){tick=fn},fetch:async(path,opts)=>{
 calls.push({path,method:(opts&&opts.method)||"GET",body:opts&&opts.body});
 if(hook.fn){const hit=await hook.fn(path,opts);if(hit)return hit}
 if(path==="/configure")writes++;
 if(path==="/autostart"){
  auto.calls.push(JSON.parse(opts.body));
  const answer=auto.fail?{status:409,body:{error:auto.fail}}:{status:202,body:auto.reply};
  if(!auto.fail)auto.state=!!auto.reply.autostart;
  return new Response(JSON.stringify(answer.body),{status:answer.status,headers:{"Content-Type":"application/json"}});
 }
 const res=await fetch(origin+path,{...opts,headers:{...opts.headers,Origin:origin}});
 // Keep the snapshot in step with the switch Windows would report after the
 // fake write, so a poll that was already in flight cannot undo it.
 if(auto.state!==null&&path.startsWith("/accounts")){
  const j=await res.json();j.autostart=auto.state;
  return new Response(JSON.stringify(j),{status:res.status,headers:{"Content-Type":"application/json"}});
 }
 return res;
}};
// The page starts on the account tab; a message that belongs to one tab is
// shown only while that tab is open, so the shim has to start there too.
ctx.document.addEventListener=(event,fn)=>{if(event==="visibilitychange")visibility=fn};
const accountCalls=()=>calls.filter(c=>c.path.startsWith("/accounts?"));
const params=path=>new URL(path,origin).searchParams;
ctx.document.documentElement.dataset.view="manager";
runInNewContext(source,ctx);
async function until(ok){
 for(let i=0;i<120;i++){if(ok())return;await delay(15);await tick()}
 throw Error("Timeout "+$("error").textContent+" / "+$("banner").textContent+" / "+$("teleNote").textContent)
}
const submit=id=>$(id).onsubmit({preventDefault(){}});
await until(()=>$("health").textContent==="Backend đang chạy");
assert(accountCalls().length>=2);
assert(accountCalls().every(c=>params(c.path).get("compact")==="1"),"the token check and manager skip all queues");
const whenVisible=accountCalls().length;
ctx.document.hidden=true;
await visibility();
await tick();await tick();
assert.equal(accountCalls().length,whenVisible,"a hidden tab does not poll");
ctx.document.hidden=false;
await visibility();
assert.equal(accountCalls().length,whenVisible+1,"show refreshes immediately");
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
// The startup switch sits in Settings beside the API form, starts in step
// with the snapshot, and sends one boolean per flick.
assert(/<input type="checkbox" id="autostart"/.test(markup),"startup switch in Settings");
assert(/Tự khởi động cùng Windows/.test(markup),"startup switch has a visible label");
const startBox=$("autostart"),startNote=$("autostartNote");
startBox.checked=true;startBox.onchange();
await until(()=>auto.calls.length===1&&!startBox.disabled);
assert.deepEqual(auto.calls[0],{enabled:true});
assert.equal(startBox.checked,true);
assert(startNote.textContent.includes("Đã bật"));
// A refused registry write flips the box back and shows the backend's words.
auto.fail="Không sửa được mục khởi động cùng Windows. Windows từ chối quyền ghi.";
startBox.checked=false;startBox.onchange();
await until(()=>auto.calls.length===2&&!startBox.disabled);
assert.deepEqual(auto.calls[1],{enabled:false});
assert.equal(startBox.checked,true,"failed off keeps the box on");
assert(startNote.textContent.includes("Không sửa được"),startNote.textContent);
assert(startNote.className.includes("bad"));
auto.fail="";
startBox.checked=false;startBox.onchange();
await until(()=>auto.calls.length===3&&!startBox.disabled);
assert.deepEqual(auto.calls[2],{enabled:false});
assert.equal(startBox.checked,true);
$("teleLogin").onclick();
assert($("tgModal").open&&!$("methods").hidden);
assert(/id="importSession"[^>]*>Nhập tệp phiên</.test(markup));
assert(/id="importFile"[^>]*multiple/.test(markup));
for(const id of ["importResults","importSummary","importList"])assert(id in ids,id);
// The ceiling is the backend's slot limit, so the page carries a placeholder
// that importMax() fills from the snapshot instead of a hard-coded number.
assert(/id="importStop"/.test(markup)&&/id="importCap"/.test(markup),"import ceiling shown");
assert(/id="proxyPool"[^>]*>Proxy</.test(markup),"proxy button");
assert(/id="proxyFile"[^>]*type="file"/.test(markup),"proxy file picker");
// The hub is one dialog for two jobs: a tab per job, and each tab carries its
// own progress. Nothing that binds a proxy to an account belongs in it.
for(const id of ["hubModal","hubTabSessions","hubTabProxy","hubSessions","hubProxy","hubClose",
                 "importProgress","importBar"])assert(id in ids,id);
assert(!("proxyAssign" in ids),"no assign button in the hub dialog");
assert.equal((markup.match(/<dialog id="hubModal"/g)||[]).length,1,"one dialog, not two");
assert(!/id="importModal"|id="proxyModal"/.test(markup),"the old dialogs are gone");
assert(/class="primary" id="importGo"/.test(markup)&&/class="primary" id="proxyCheck"/.test(markup),
 "each tab keeps one primary button");
assert(/role="tabpanel"[^>]*hidden|id="hubProxy"[^>]*hidden/.test(markup),"the proxy tab starts hidden");
assert(/socks5:\/\/user:pass@host:port/.test(markup),"proxy format hint");
assert(/Xoá tất cả/.test(markup),"wipe keeps its red confirmation");
assert(!$("hubModal").open);
$("proxyPool").onclick();
assert($("hubModal").open);
// Opening from the proxy button lands on the proxy tab, and the other one is
// hidden rather than merely unselected.
assert.equal($("hubTabProxy").getAttribute("aria-selected"),"true");
assert.equal($("hubTabSessions").getAttribute("aria-selected"),"false");
assert($("hubProxy").hidden===false&&$("hubSessions").hidden===true);
// Nothing to check before a file is picked, and no export without rows.
assert($("proxyCheck").disabled,"nothing to check before a file is picked");
assert($("proxyExportAll").disabled&&$("proxyExportPick").disabled,"nothing to export");
$("hubTabSessions").onclick();
assert($("hubSessions").hidden===false&&$("hubProxy").hidden===true);
assert.equal($("hubTabSessions").getAttribute("aria-selected"),"true");
$("hubTabProxy").onclick();
assert($("hubProxy").hidden===false&&$("hubSessions").hidden===true);
$("hubClose").onclick();
assert(!$("hubModal").open);
$("importSession").onclick();
assert($("hubModal").open&&!$("importForm").hidden);
// The import button lands on the session tab, not on whichever tab was open.
assert($("hubSessions").hidden===false&&$("hubProxy").hidden===true);
// The pairing table: a picked proxy.txt becomes a per-file choice before the
// import starts, and a hand-picked row is labelled so a later preview keeps it.
for(const id of ["proxyPairFile","pairTable","pairGo","pairSplit","pairClear","pairHint"])
 assert(id in ids,"missing "+id);
// The shipped markup marks the table hidden and both buttons disabled, so the
// simulation starts from that same state.
$("pairTable").hidden=true;
$("pairSplit").disabled=true;
$("pairClear").disabled=true;
assert($("pairTable").hidden,"no table before a preview");
$("importFile").files=[{name:"acc01.session",size:512}];
$("proxyPairFile").value="acc01|socks5://1.2.3.4:1080\nacc02|socks5://5.6.7.8:1080\n";
await $("pairGo").onclick();
await until(()=>!$("pairTable").hidden&&$("pairTable").children.length===1);
assert.equal($("pairTable").children[0].dataset.how,"name");
assert.equal($("pairTable").children[0].dataset.file,"acc01.session","row names the file");
// Chia đều fills a blank row; bỏ ghép clears the whole table again.
$("pairSplit").onclick();
await until(()=>$("pairTable").children.length===1);
// A hand-picked proxy must be marked as a manual choice, and clearing the
// select must go back to "no proxy" instead of keeping the old one.
const row0=$("pairTable").children[0];
const pick0=row0.children[1];
pick0.value="";pick0.onchange();
assert.equal(row0.dataset.how,"none","cleared select drops the proxy");
pick0.value="0";pick0.onchange();
assert.equal(row0.dataset.how,"manual","hand-picked row is manual");
$("pairClear").onclick();
assert($("pairTable").hidden,"cleared table hides again");
$("importFile").files=[];
$("importResults").hidden=true;
$("hubClose").onclick();
assert(!$("hubModal").open);
await $("tgPhone").onclick();
await until(()=>$("value").type==="tel");
$("value").value="12025550199";$("value").oninput();
assert.equal($("value").value,"+12025550199");
$("value").value="0912345678";$("value").oninput();
assert.equal($("value").value,"+0912345678");
submit("answerForm");
assert($("error").textContent.includes("mã quốc gia"));
assert.equal($("value").value,"+0912345678");
$("value").value="0084912345678";$("value").oninput();
assert.equal($("value").value,"+84912345678");
$("value").value="8486 123 456";$("value").oninput();
assert.equal($("value").value,"+8486123456");
$("value").value="12025550199";submit("answerForm");
await until(()=>$("value").inputMode==="numeric");
$("value").value="00000";submit("answerForm");
await until(()=>$("value").inputMode==="text");
$("value").value="secret-test";submit("answerForm");
await until(()=>!$("tgModal").open&&$("tile-live")?.children[1].textContent==="1");
assert.equal(storage.size,1);
assert.equal($("value").value,"");assert.equal($("apiHash").value,"");
$("teleLogin").onclick();await $("tgQr").onclick();await until(()=>$("qrImage").width>80);
await $("cancel").onclick();await until(()=>!$("tgModal").open);
// Each row now shows one primary action plus a ⋯ menu, so the secondary
// actions are found inside that menu instead of at a fixed position.
const rowActions=()=>$("accounts").children[0].children[4];
const menuOf=()=>rowActions().children[rowActions().children.length-1].children[1].children;
const rowButton=async text=>{
 const menu=menuOf();
 const hit=[...menu].find(b=>b.textContent===text);
 assert(hit,{message:"Thiếu nút "+text+" trong menu dòng"});
 return hit;
};
assert.equal(rowActions().children[0].textContent,"Kiểm tra");
const pause=await rowButton("Tạm dừng");
await pause.onclick();await until(()=>!filtersShown().includes("live"));
const connect=rowActions().children[0];
assert.equal(connect.textContent,"Kết nối");
await connect.onclick();await until(()=>filtersShown().includes("live"));
assert.equal(writes,1);
assert.equal($("pageInfo").textContent,"1–1 / 1");
assert($("prevPage").disabled&&$("nextPage").disabled);
$("accountSearch").value="không có thật";$("accountSearch").oninput();
await until(()=>$("pageInfo").textContent==="");
assert.equal($("accounts").children[0].children[0].textContent,"Không tìm thấy tài khoản");
$("accountSearch").value="";$("accountSearch").oninput();
await until(()=>$("pageInfo").textContent==="1–1 / 1");
runInContext("const previousData=data;data={stored:27,total:1,counts:{saved:27},health_counts:{ok:26,blocked:1}};drawTiles()",ctx);
assert.deepEqual(filtersShown(),["","h:ok","h:blocked"]);
assert.deepEqual(tileEls().map(t=>t.children[1].textContent),["27","26","1"]);
runInContext("data.counts={live:1,saved:26};drawTiles()",ctx);
assert.deepEqual(filtersShown(),["","live","h:ok","h:blocked"]);
assert(markup.includes('<option value="saved">Đã lưu</option>'));
$("tileH-blocked").onclick();
assert.equal($("tileH-blocked").getAttribute("aria-pressed"),"true");
runInContext("data.health_counts={ok:27};drawTiles()",ctx);
assert.deepEqual(filtersShown(),["","live","h:ok"]);
assert.equal($("accountFilter").value,"h:blocked");
await until(()=>$("pageInfo").textContent==="");
$("tileTotal").onclick();
await until(()=>$("pageInfo").textContent==="1–1 / 1");
runInContext("data=previousData;drawTiles()",ctx);
$("tile-live").onclick();
assert.equal($("accountFilter").value,"live");
assert.equal($("tile-live").getAttribute("aria-pressed"),"true");
await until(()=>$("pageInfo").textContent==="1–1 / 1");
selectState("attention");
assert.equal($("accountFilter").value,"attention");
await until(()=>$("pageInfo").textContent==="");
$("tileTotal").onclick();
assert.equal($("accountFilter").value,"");
await until(()=>$("pageInfo").textContent==="1–1 / 1");
selectState("saved");
await until(()=>$("pageInfo").textContent==="");
$("tileTotal").onclick();
await until(()=>$("pageInfo").textContent==="1–1 / 1");
$("accountFilter").value="reauth";$("accountFilter").onchange();
await until(()=>$("pageInfo").textContent==="");
$("accountFilter").value="";$("accountFilter").onchange();
await until(()=>$("pageInfo").textContent==="1–1 / 1");
assert(!filtersShown().includes("h:ok"));
selectState("h:ok");
assert.equal($("accountFilter").value,"h:ok");
await until(()=>$("pageInfo").textContent==="");
$("tileTotal").onclick();
assert.equal($("accountFilter").value,"");
await until(()=>$("pageInfo").textContent==="1–1 / 1");
// The filter box offers every verdict the strips do, in the same wording, and
// never lists one verdict twice.
const opts=[...markup.matchAll(/<option value="([^"]*)">([^<]*)<\/option>/g)].map(m=>[m[1],m[2]]);
const verdicts=opts.filter(([v])=>v.startsWith("h:")||["ok","limited","spam","restricted","blocked","banned","deleted","revoked","missing","proxy","error"].includes(v));
assert.equal(new Set(verdicts.map(v=>v[1])).size,verdicts.length,"no duplicated verdict: "+verdicts.map(v=>v[1]).join(", "));
assert.equal(verdicts.length,12,"every verdict is offered once");
assert(/<optgroup label="Trạng thái kết nối">/.test(markup)&&/<optgroup label="Tình trạng kiểm tra">/.test(markup),
 "the filter box groups its entries");
// Ticking is the way into the bulk actions: the bar itself must be visible as
// soon as a page has accounts, even before anything is selected.
assert.equal($("bulkBar").hidden,false);
assert.equal($("bulkOps").hidden,true);
$("selectAll").checked=true;await $("selectAll").onchange();
assert.equal($("bulkOps").hidden,false);
assert.equal($("selectCount").textContent,"1 đã chọn");
$("aliasInput").value="Nick QA";$("labelInput").value="team-A";
await $("aliasSave").onclick();
await until(()=>$("accounts").children[0].children[2].children[0].textContent==="Nick QA");
await until(()=>[...$("labelFilter").children].some(o=>o.value==="team-A"));
assert.equal($("labelFilter").children[0].textContent,"Tất cả nhãn (1)");
$("labelFilter").value="team-A";$("labelFilter").onchange();
await until(()=>$("pageInfo").textContent==="1–1 / 1");
$("selectAll").checked=true;await $("selectAll").onchange();
assert.equal($("tileSelected").hidden,false);
selectState("reauth");
await until(()=>$("pageInfo").textContent==="");
// A new filter means a new list: a tick that is not in it is dropped instead
// of being acted on invisibly.
await until(()=>$("selectCount").textContent==="0 đã chọn");
assert.equal($("bulkBar").hidden,true,"an empty list with nothing kept hides the bar");
assert.equal($("bulkOps").hidden,true,"no operations without a selection");
assert.equal($("tileSelected").hidden,true);
$("tileSelected").onclick();
assert.equal($("selectCount").textContent,"0 đã chọn");
assert.equal($("tileSelected").hidden,true);
assert.equal($("accountFilter").value,"reauth");
assert.equal($("labelFilter").value,"team-A");
$("tileTotal").onclick();
await until(()=>$("pageInfo").textContent==="1–1 / 1");
$("selectAll").checked=true;await $("selectAll").onchange();
$("labelFilter").value="";$("labelFilter").onchange();
await until(()=>$("pageInfo").textContent==="1–1 / 1");
// Account groups: the chip bar sits above the selection bar, "+ Nhóm" opens
// the group dialog, and the bulk action row assigns or removes a group.
for(const id of ["groupBar","groupChips","groupManage","groupDialog","groupName","groupSave",
                 "groupEditCancel","groupList","groupListEmpty","bulkGroup","bulkGroupAdd",
                 "bulkGroupRemove","forwardGroup","forwardGroupNote","importGroup",
                 "importGroupNote"])assert(id in ids,"missing "+id);
assert(markup.indexOf('id="groupBar"')<markup.indexOf('id="bulkBar"'),"group bar above selection bar");
assert(markup.indexOf('id="labelFilter"')<markup.indexOf('id="groupBar"'),"group bar under the label row");
$("groupManage").onclick();
assert.equal($("groupDialog").open,true,"+ Nhóm opens the dialog");
assert.equal($("groupListEmpty").hidden,false,"empty list hint");
$("groupName").value="ban-hang";
await $("groupSave").onclick();
await until(()=>$("groupList").children.length===1&&$("groupChips").children.length===1);
assert($("groupChips").children[0].textContent.includes("ban-hang"));
assert($("groupChips").children[0].textContent.includes("0"),"new group starts empty");
// The same name is refused inside the dialog instead of adding a duplicate.
$("groupName").value="ban-hang";
await $("groupSave").onclick();
assert($("groupDialogNote").textContent.includes("trùng"),$("groupDialogNote").textContent);
assert.equal($("groupList").children.length,1);
// Rename from the list's Đổi tên button.
$("groupList").children[0].children[2].onclick();
assert.equal($("groupName").value,"ban-hang");
assert.equal($("groupEditCancel").hidden,false);
$("groupName").value="ban-hang-moi";
await $("groupSave").onclick();
await until(()=>$("groupChips").children[0].textContent.includes("ban-hang-moi"));
assert.equal($("groupList").children.length,1,"rename keeps one group");
$("groupDialogClose").onclick();
assert.equal($("groupDialog").open,false);
// Account #1 is still selected from the label step; assign it in bulk.
assert.equal($("selectCount").textContent,"1 đã chọn");
const gid=$("bulkGroup").children[1].value;
assert(gid,"group option in the bulk picker");
$("bulkGroup").value=gid;
await $("bulkGroupAdd").onclick();
await until(()=>$("groupChips").children[0].textContent.includes("1")&&
               $("accounts").children[0].children[2].children.some(c=>String(c.className).includes("tag group")&&c.textContent==="ban-hang-moi"));
assert($("bulkGroup").children.some(o=>o.value===gid&&o.textContent.includes("ban-hang-moi")),"pick kept after refresh");
// The import form can put the files it brings into one group. Its picker
// reuses the same group list, and nothing is uploaded until a file is picked.
const impGroupText=markup.match(/<label class="import-group">[\s\S]*?<\/label>/);
assert(impGroupText&&/Gán vào nhóm \(không bắt buộc\)/.test(impGroupText[0]),"import group picker in the form");
$("importSession").onclick();
assert.equal($("hubModal").open,true,"import opens the hub");
assert($("importGroup").children.some(o=>o.value===gid&&o.textContent.includes("ban-hang-moi")),"import group picker lists the group");
$("importGroup").value=gid;$("importGroup").onchange();
assert($("importGroupNote").textContent.includes("ban-hang-moi"),$("importGroupNote").textContent);
$("importGroup").value="";$("importGroup").onchange();
assert.equal($("importGroupNote").textContent,"");
$("hubClose").onclick();
assert.equal($("hubModal").open,false);
// The chip toggles the group filter for the account list (AND with labels).
$("groupChips").children[0].onclick();
await until(()=>$("groupChips").children[0].getAttribute("aria-pressed")==="true"&&$("pageInfo").textContent==="1–1 / 1");
$("labelFilter").value="team-A";$("labelFilter").onchange();
await until(()=>$("pageInfo").textContent==="1–1 / 1");
$("labelFilter").value="";$("labelFilter").onchange();
await until(()=>$("pageInfo").textContent==="1–1 / 1");
// Chọn tất cả respects the group filter too.
$("selectAll").checked=false;await $("selectAll").onchange();
assert.equal($("selectCount").textContent,"0 đã chọn");
$("selectAll").checked=true;await $("selectAll").onchange();
assert.equal($("selectCount").textContent,"1 đã chọn","select matching honours the group filter");
$("groupChips").children[0].onclick();
await until(()=>$("groupChips").children[0].getAttribute("aria-pressed")==="false");
$("selectAll").checked=true;await $("selectAll").onchange();
await $("bulkCheck").onclick();
await until(()=>$("bulkProgress").textContent.includes("xong"));
// The dedicated health check is a separate, read-only action.
await until(()=>!$("bulkHealth").disabled);
await $("bulkHealth").onclick();
await until(()=>$("bulkProgress").textContent.startsWith("check spam"));
assert($("teleNote").textContent.includes("kiểm tra sức khoẻ"));
await until(()=>$("bulkProgress").textContent.includes("xong"));
// FORWARD: account selection is a draft until the user accepts the picker.
listener({source:parent,origin:"https://dexter-auto.finnhr.workers.dev",data:{kind:"dexter-view",view:"forward"}});
for(const id of ["forwardPicker","forwardPost","forwardList","forwardCheck","forwardStart","forwardStop","forwardClear","forwardRowsList","forwardReason","forwardInvalidBox","forwardClusterList","forwardEmpty","forwardNew","forwardDialog","forwardViewDialog","forwardViewList"])assert(id in ids,"missing "+id);
assert(!("forwardRestart" in ids),"old restart button is gone");
assert(!markup.includes("Chạy tiếp"),"continue label is gone");
assert(/id="forwardList"[^>]*rows="8"/.test(markup),"group list box");
await until(()=>runInContext("!!data?.forward",ctx));
assert.equal(runInContext("data.forward.saved.length",ctx),0,"cards do not need the picker");
assert(!params(accountCalls().at(-1).path).has("picker"));
// The card grid is the face of the tab; the form lives in a dialog that the
// "+ Thêm cụm" buttons open.
assert.equal($("forwardEmpty").hidden,false,"empty state first");
assert.equal($("forwardDialog").open,false,"form starts closed");
$("forwardNew").onclick();
assert.equal($("forwardDialog").open,true,"add opens the form");
await until(()=>runInContext("data?.forwardLoaded&&data.forward.saved.length===1",ctx));
assert.equal(params(accountCalls().at(-1).path).get("picker"),"1");
assert.equal($("forwardDialogTitle").textContent,"Thêm cụm");
assert.equal($("forwardStart").disabled,true);
assert.equal($("forwardProgressBlock").hidden,true);
$("forwardChoose").onclick();
assert.equal($("forwardPicker").open,true);
assert.equal($("forwardPickRows").children.length,1);
// Picking a group ticks every free member and names the group in the note.
assert.equal($("forwardGroup").disabled,false,"group pick available for a new cluster");
assert($("forwardGroup").children.some(o=>o.value===gid&&o.textContent.includes("ban-hang-moi")),"group in the FORWARD picker");
$("forwardGroup").value=gid;$("forwardGroup").onchange();
await until(()=>$("forwardGroupNote").textContent.includes("ban-hang-moi"));
assert($("forwardGroupNote").textContent.includes("1 tài khoản rảnh"),$("forwardGroupNote").textContent);
assert.deepEqual([...ctx.forwardPicked()],[],"group choice is still a draft");
$("forwardPickDone").onclick();
assert.deepEqual([...ctx.forwardPicked()],[1]);
assert($("forwardSlotNote").textContent.includes("#1"),"summary names the account");
$("forwardChoose").onclick();
$("forwardPickNone").onclick();
$("forwardPickCancel").onclick();
assert.deepEqual([...ctx.forwardPicked()],[1],"cancel keeps applied accounts");
$("forwardPost").value="t.me/kenh/12";$("forwardPost").oninput();
$("forwardList").value="@GiaDinh\nhttps://t.me/ChoTot\nrac\n@GiaDinh";$("forwardList").oninput();
assert.equal($("forwardLineCount").textContent,"4 dòng");
await $("forwardCheck").onclick();
await until(()=>$("forwardProgress").textContent==="0/2");
assert.equal(JSON.parse(calls.findLast(c=>c.path==="/forward").body).compact,true);
assert.equal(params(accountCalls().at(-1).path).get("session"),"1","post-check fetches the saved list once");
assert($("forwardCheckNote").textContent.includes("2 nhóm hợp lệ"),$("forwardCheckNote").textContent);
assert($("forwardCheckNote").textContent.includes("1 dòng bỏ qua"),$("forwardCheckNote").textContent);
assert.equal($("forwardInvalidBox").hidden,false);
assert.equal($("forwardInvalid").children.length,1);
assert.equal($("forwardStart").textContent,"Bắt đầu");
assert.equal($("forwardStart").disabled,false);
assert.equal($("forwardProgressBlock").hidden,false);
assert.equal($("forwardDialogTitle").textContent,"Sửa cụm #1");
// A class handed to add() as its second argument used to be printed instead of
// applied, which is what broke the cluster cards. Check the source once so the
// mistake cannot come back anywhere else in the page.
const badAdd=[...markup.matchAll(/add\("([a-z0-9]+)","([a-z][a-z0-9-]*)"\)/g)]
 .filter(m=>["div","li","span","ul","p","ol","section","article","header","footer","small","b","strong","em","h1","h2","h3","label"].includes(m[1]));
assert.equal(badAdd.length,0,"add() called with a class where the text belongs: "+
 badAdd.map(m=>m[0]).join(", "));
// The page now draws a cluster card list; the status line names the cluster
// the form is editing instead of speaking for a single queue.
assert($("forwardStatus").textContent.includes("Cụm #"),$("forwardStatus").textContent);
assert.equal($("forwardClusterList").children.length,1,"one cluster card");
const card=$("forwardClusterList").children[0];
// The shim does not join child text, so the card's label is read from the body
// itself: the post link is the first line of a card.
assert(card.children[1].children[0].textContent.includes("t.me/"),
 "card body shows the post link: "+card.children[1].children[0].textContent);
// A card is built from empty shells that carry a class, so the class has to be
// the third argument of add(tag,text,cls); passing it as the text painted the
// class name across the card and collapsed the layout.
assert.equal(card.className,"fw-card","card carries its own class, not its text");
assert.equal(card.children[0].className,"fw-card-top","card header class");
assert.equal(card.children[1].className,"fw-card-body","card body class");
assert.equal(card.children[2].className,"fw-card-bar","progress bar class");
assert.equal(card.children[3].className,"fw-card-foot","card footer class");
assert(!/fw-card/.test(card.children[0].textContent),"the class name is never shown as text");
// The detail dialog has to be able to show a whole sentence: its table keeps
// three columns and the last one is the reason. The header is static markup, so
// it is read from the page source rather than from a dialog that is not open.
const viewHead=/<div class="fw-row fw-row-head"><span>[^<]+<\/span><span>[^<]+<\/span><span>Lý do<\/span><\/div>/
 .test(markup);
assert.ok(viewHead,"reason table keeps a named reason column");
assert.equal($("forwardEmpty").hidden,true,"empty state goes away");
assert($("forwardClusterNote").textContent.includes("1 cụm"));
assert.equal($("forwardPost").value,"https://t.me/kenh/12");
assert.equal($("forwardRowsList").children.length,2);
// Escape closes the form and leaves the tab on the card grid.
$("forwardDialog").oncancel({preventDefault(){}});
assert.equal($("forwardDialog").open,false,"escape closes the form");
await ctx.refresh();
assert(!params(accountCalls().at(-1).path).has("session"));
assert(!params(accountCalls().at(-1).path).has("picker"));
// Clicking the card opens the detail dialog, which lists the same groups.
card.onclick({target:{closest:()=>null}});
assert.equal($("forwardViewDialog").open,true,"card opens the detail");
assert.equal(params(accountCalls().at(-1).path).get("session"),"1");
await until(()=>$("forwardViewList").children.length===2);
assert.equal($("forwardViewList").children.length,2,"detail lists both groups");
$("forwardViewClose").onclick();
assert.equal($("forwardViewDialog").open,false,"close leaves the detail");
// Back in a new-cluster form, picking the group again leaves the member that
// already owns a cluster locked and unticked, and says how many were skipped.
$("forwardNew").onclick();
await until(()=>runInContext("!!data?.forwardLoaded",ctx));
assert($("forwardSlotNote").textContent.includes("cụm #1"),"all accounts taken: name their cluster");
$("forwardChoose").onclick();
assert.equal($("forwardPickFree").disabled,true);
$("forwardTaken").onclick();
assert.equal($("forwardPickRows").children[0].children[0].disabled,true);
$("forwardPickFree").onclick();
$("forwardGroup").value=gid;$("forwardGroup").onchange();
await until(()=>$("forwardGroupNote").textContent.includes("Bỏ qua 1"),$("forwardGroupNote").textContent);
assert($("forwardGroupNote").textContent.includes("0 tài khoản rảnh"),$("forwardGroupNote").textContent);
$("forwardPickDone").onclick();
assert.deepEqual([...ctx.forwardPicked()],[],"owned account stays unticked");
$("forwardDialogClose").onclick();
// Editing is read-only for members.
const editCard=$("forwardClusterList").children[0];
editCard.children[3].children[1].onclick({stopPropagation(){}});
assert.equal($("forwardDialog").open,true,"edit opens the form");
await until(()=>$("forwardList").value.split("\n").length===2);
assert.equal(params(accountCalls().at(-1).path).get("session"),"1");
$("forwardChoose").onclick();
assert.equal($("forwardGroup").disabled,true,"group pick waits for a new cluster");
$("forwardPickDone").onclick();
$("forwardDialog").oncancel({preventDefault(){}});
assert.equal($("forwardDialog").open,false);
// Deleting a group from the dialog leaves its accounts alone: the list, the
// chips and the cluster that owns the account all survive.
$("groupManage").onclick();
const removing=(async()=>{for(let i=0;i<80&&!$("ask").open;i++)await delay(15);
 assert($("question").textContent.includes("nhóm vẫn được giữ"));$("yes").onclick()})();
await $("groupList").children[0].children[3].onclick();await removing;
await until(()=>$("groupList").children.length===0);
assert($("groupChips").children[0].textContent.includes("Chưa có nhóm nào"));
assert.equal($("groupDialog").open,true,"the group dialog stays open");
$("groupDialogClose").onclick();
assert.equal($("groupDialog").open,false);
$("nextPage").onclick();await delay(60);
await until(()=>$("pageInfo").textContent==="1–1 / 1");
const rowButtons=()=>menuOf();
assert.equal(rowButtons().filter(b=>b.textContent==="Xoá").length,1);
const forget=rowButtons().find(b=>b.textContent==="Xoá");
const confirming=(async()=>{for(let i=0;i<80&&!$("ask").open;i++)await delay(15);
 assert($("question").textContent.includes("khỏi DEXTER"));assert($("question").textContent.includes("điện thoại"));$("yes").onclick()})();
await forget.onclick();await confirming;
await until(()=>$("pageInfo").textContent==="");
assert.equal($("accounts").children[0].children[0].textContent,"Chưa có tài khoản");
assert.equal($("tileTotal").children[1].textContent,"0");
assert.deepEqual(filtersShown(),[""]);
assert($("bulkForget").disabled);
assert.equal(writes,1);
// A cluster card is a summary of the whole cluster: aggregate state counts,
// totals and a percent bar. One session's hold, countdown or reason never sits
// on the card; that detail lives in "Chi tiết cụm", one click away.
assert.equal(typeof ctx.drawForwardClusters,"function","forward card drawer");
assert.equal(ctx.forwardClock(30838),"8:33:58","long wait shows hours");
assert.equal(ctx.forwardClock(179),"2:59","short wait stays m:ss");
const holdText="Telegram yêu cầu đợi 8 giờ 33 phút. Cụm tự chạy tiếp khi hết đợi.";
const seededSessions=[
 {id:31,cluster:10,slot:1,round:5,phase:"running",running:true,hold:"",reason:"",
  next_in:40,done:3,pending:1,skipped:1,total:5,
  items:[{key:"u:a",link:"https://t.me/nhoma",state:"sent",note:""},
         {key:"u:b",link:"https://t.me/nhomb",state:"sent",note:""},
         {key:"u:c",link:"https://t.me/nhomc",state:"sent",note:""},
         {key:"u:d",link:"https://t.me/nhomd",state:"skipped",note:"Nhóm riêng tư, tài khoản không tự vào được."},
         {key:"u:e",link:"https://t.me/nhome",state:"pending",note:""}]},
 {id:32,cluster:10,slot:2,round:6,phase:"running",running:true,hold:"flood",reason:holdText,
  next_in:30838,done:0,pending:1,skipped:0,total:1,
  items:[{key:"u:a",link:"https://t.me/nhoma",state:"pending",note:"Mất kết nối tới Telegram."}]}];
const seededCluster={id:10,link:"https://t.me/kenh/12",created:0,phase:"running",running:true,
 sending:1,holding:1,paused:0,done:3,pending:2,skipped:1,total:6,percent:50,count:2,
 sessions:seededSessions};
const waitingSource={...seededSessions[1],hold:"source"};
const onlySource={...seededCluster,sending:0,sessions:[waitingSource]};
assert.equal(ctx.forwardSessionChip(waitingSource),"chờ nguồn");
assert.equal(ctx.forwardChipLabel(onlySource),"chờ nguồn");
assert.equal(ctx.forwardSessionSummary({...seededCluster,sessions:[seededSessions[0],waitingSource]}),
 "1 phiên đang gửi · 1 chờ nguồn");
ctx.drawForwardClusters([seededCluster]);
const holdCard=$("forwardClusterList").children[0];
assert.equal(holdCard.children[0].children[1].textContent,"đang gửi","cluster chip from aggregates");
assert(holdCard.children[0].children[1].className.includes("run"),"sending chip uses run tone");
const holdBody=holdCard.children[1];
assert(holdBody.children[0].textContent.includes("t.me/"),"card still names the post");
assert(holdBody.children[1].textContent.includes("1 phiên đang gửi · 1 chờ Telegram"),
 "aggregate state line: "+holdBody.children[1].textContent);
assert(holdBody.children[2].textContent.includes("Đã gửi 3 · Bỏ qua 1"),
 "aggregate totals: "+holdBody.children[2].textContent);
const cardText=holdBody.children.map(c=>c.textContent).join(" | ");
assert(!/chờ Telegram \d/.test(cardText),"no session countdown on the card: "+cardText);
assert(!/\d+\/\d+/.test(cardText),"no fraction on the card: "+cardText);
assert.equal(holdCard.children[2].children[0].style.width,"50%","bar follows cluster percent");
assert.equal(holdCard.children[3].children[3].textContent,"50%","footer percent");
assert.equal(holdCard.children[3].children[0].textContent,"Dừng","running cluster offers Dừng");
assert.equal(holdBody.children.length,3,"card has no per-session reason line");
// Chip priority follows what the cluster as a whole is doing.
const chipClusters=[
 {id:21,link:"https://t.me/kenh/12",phase:"running",running:true,sending:0,holding:1,paused:0,
  done:0,pending:10,skipped:0,total:10,percent:0,count:1,sessions:[{id:41,slot:1,hold:"flood",running:true}]},
 {id:22,link:"https://t.me/kenh/12",phase:"paused",running:false,sending:0,holding:0,paused:1,
  done:5,pending:5,skipped:0,total:10,percent:50,count:1,sessions:[{id:42,slot:1,phase:"paused"}]},
 {id:23,link:"https://t.me/kenh/12",phase:"ready",running:false,sending:0,holding:0,paused:0,
  done:10,pending:0,skipped:0,total:10,percent:100,count:1,sessions:[{id:43,slot:1,phase:"ready"}]},
 {id:24,link:"https://t.me/kenh/12",phase:"ready",running:false,sending:0,holding:0,paused:0,
  done:0,pending:10,skipped:0,total:10,percent:0,count:1,sessions:[{id:44,slot:1,phase:"ready"}]}];
ctx.drawForwardClusters(chipClusters);
const chipAt=n=>$("forwardClusterList").children[n].children[0].children[1];
assert.equal(chipAt(0).textContent,"chờ Telegram","only holding reads as waiting");
assert.equal(chipAt(1).textContent,"tạm dừng","paused cluster reads paused");
assert.equal(chipAt(2).textContent,"xong vòng","done cluster reads finished");
assert.equal(chipAt(3).textContent,"sẵn sàng","fresh cluster reads ready");
ctx.drawForwardClusters([{...chipClusters[0],sessions:[waitingSource]},...chipClusters.slice(1)]);
assert.equal(chipAt(0).textContent,"chờ nguồn","same number waiting, different reason");
assert(!$("forwardClusterNote").textContent.includes("1 đang gửi"));
assert.equal($("forwardChip").textContent,"Chờ nguồn");
// Detail dialog: one row per account, each with its own state, countdown and
// reason; picking an account shows that account's own group rows.
runInContext("data={forward:{clusters:"+JSON.stringify([seededCluster])+"}};",ctx);
ctx.openForwardView(10);
assert.equal($("forwardViewDialog").open,true,"detail opens from the card");
assert($("forwardViewMeta").textContent.includes("Đã gửi 3 · Bỏ qua 1"),
 "detail meta totals: "+$("forwardViewMeta").textContent);
assert($("forwardViewSearch")&&$("forwardViewStates"),"search and filter sessions");
const viewState=key=>$("forwardViewStates").children.find(b=>b.dataset.state===key);
assert(viewState("flood")&&viewState("sending"));
assert(!$("forwardViewMeta").textContent.includes("t.me/"));
assert($("forwardViewSource").textContent.includes("kenh/12"));
let sessionRows=$("forwardViewSessionList").children;
assert.equal(sessionRows.length,2,"one row per account");
assert(sessionRows[0].children[0].children[0].textContent.includes("#1"),"first account named");
assert.equal(sessionRows[0].children[0].children[1].textContent,"đang gửi","first account chip");
assert(sessionRows[1].children[0].children[0].textContent.includes("#2"),"second account named");
assert.equal(sessionRows[1].children[0].children[1].textContent,"chờ Telegram","held account chip");
assert.equal(sessionRows[1].children[0].children[2].textContent,"0/1");
assert.equal(sessionRows[1].children[0].children[3].textContent,"8:33:58");
assert.equal(sessionRows[1].children[1].textContent,"Dừng");
assert.equal(sessionRows[0].children[1].textContent,"Dừng");
assert($("forwardViewMessage").hidden);
// The dialog opens on the first account: its 5 rows.
assert.equal($("forwardViewList").children.length,5,"detail lists the picked account's groups");
// Selecting the second account switches the group rows to its own list only.
sessionRows[1].children[0].onclick();
sessionRows=$("forwardViewSessionList").children;
assert(sessionRows[1].className.includes("picked"),"picked account is marked");
assert.equal(sessionRows[1].children[0].getAttribute("aria-pressed"),"true");
assert.equal($("forwardViewMessage").title,holdText);
assert($("forwardViewMessage").textContent.includes("tự chạy tiếp"));
assert(!$("forwardViewMessage").textContent.includes("8 giờ"));
assert.equal($("forwardViewList").children.length,1,"second account has its own row set");
assert($("forwardViewList").children[0].children[2].textContent.includes("Mất kết nối"),
 "second account's row note follows the account");
// Back to the first account and its filters.
sessionRows[0].children[0].onclick();
assert.equal($("forwardViewList").children.length,5,"first account rows return");
$("forwardViewFilter").value="sent";$("forwardViewFilter").onchange();
assert.equal($("forwardViewList").children.length,3,"sent filter keeps sent rows");
assert($("forwardViewList").children.every(r=>r.className.includes("sent")),"only sent rows");
$("forwardViewFilter").value="skipped";$("forwardViewFilter").onchange();
assert.equal($("forwardViewList").children.length,1,"skipped filter keeps skipped rows");
const skippedRow=$("forwardViewList").children[0];
assert(skippedRow.children[2].className.includes("fw-why"),"row reason is a clamped line");
assert.equal(skippedRow.children[2].title,"Nhóm riêng tư, tài khoản không tự vào được.",
 "row reason tooltip keeps the full note");
$("forwardViewFilter").value="pending";$("forwardViewFilter").onchange();
assert.equal($("forwardViewList").children.length,1,"pending filter keeps pending rows");
assert($("forwardViewList").children[0].className.includes("pending"),"only pending rows");
$("forwardViewFilter").value="";$("forwardViewFilter").onchange();
assert.equal($("forwardViewList").children.length,5,"empty filter shows every row");
assert.equal($("forwardViewStop").hidden,false,"running cluster offers Dừng in the dialog");
assert("forwardViewEdit" in ids,"edit button stays");
assert(!("forwardViewCloseFoot" in ids),"one close button");
assert(markup.includes('id="forwardViewStop" hidden>Dừng cả cụm'));
const sentActions=[];
const sendOriginal=ctx.forwardSend;
ctx.forwardSend=body=>sentActions.push(JSON.parse(JSON.stringify(body)));
$("forwardViewSessionList").children[1].children[1].onclick();
$("forwardViewStop").onclick();
ctx.forwardSend=sendOriginal;
assert.deepEqual(sentActions,[{do:"stop",id:10,session:32},{do:"stop",id:10}]);
const searchView=q=>{$("forwardViewSearch").value=q;$("forwardViewSearch").oninput()};
runInContext(`Object.assign(data.forward.clusters[0].sessions[1],{slot:290,hold:"source",
 reason:"Phiên này chưa tìm thấy kênh nguồn. Tự thử lại sau 1 phút."});drawForwardView()`,ctx);
viewState("source").onclick();
searchView("#290");
assert.equal($("forwardViewSessionList").children.length,1);
assert($("forwardViewAccount").textContent.includes("#290"));
assert.equal($("forwardViewMessage").textContent,"Phiên này chưa tìm thấy kênh nguồn.");
searchView("#29");
assert(!$("forwardViewSessionList").children.length&&$("forwardViewNoSessions").hidden===false);
assert.equal($("forwardViewList").children.length,0);
searchView("290");
assert.equal($("forwardViewList").children.length,1);
runInContext(`Object.assign(data.forward.clusters[0].sessions[1],{hold:"",reason:""});drawForwardView()`,ctx);
assert.equal($("forwardViewSessionList").children.length,0);
assert.equal($("forwardViewList").children.length,0);
assert($("forwardViewMessage").hidden);
viewState("").onclick();
assert.equal($("forwardViewSessionList").children.length,1);
$("forwardViewClose").onclick();
assert.equal($("forwardViewDialog").open,false,"close leaves the detail");
// A paused, stopped cluster has no Dừng button in its dialog.
runInContext("data={forward:{clusters:"+JSON.stringify([{...chipClusters[1],sessions:[{...chipClusters[1].sessions[0],items:[]}]}])+"}};",ctx);
ctx.openForwardView(22);
assert.equal($("forwardViewStop").hidden,true,"stopped cluster hides Dừng");
assert.equal($("forwardViewFilter").value,"","filter resets on open");
assert.equal($("forwardViewSearch").value,"");
$("forwardViewClose").onclick();
// The picker paginates the view, never the selection. Prepare a large snapshot
// without creating real sessions, then simulate the next poll while it is open.
const catalog=Array.from({length:102},(_,i)=>({slot:i+1,cluster:0,username:"acct"+(i+1),
 name:"Tài khoản "+(i+1),alias:i===101?"Hải Đăng":"",proxy:"",groups:[]}));
ctx.catalog=catalog;
runInContext("data={groups:[],forwardLoaded:true,forward:{clusters:[],saved:catalog}}",ctx);
ctx.openForwardForm(null);
$("forwardChoose").onclick();
assert.equal($("forwardPickRows").children.length,50);
$("forwardPickFree").onclick();
$("forwardPickNext").onclick();
assert.equal($("forwardPickRows").children[0].children[0].checked,true);
const findAccount=q=>{$("forwardSearch").value=q;$("forwardSearch").oninput()};
findAccount("HẢI ĐĂNG");
assert.equal($("forwardPickRows").children.length,1);
findAccount("Tài khoản 102");
assert.equal($("forwardPickRows").children.length,1,"search original name even under an alias");
findAccount("@acct100");
assert.equal($("forwardPickRows").children.length,1);
$("forwardPickDone").onclick();
assert.equal(ctx.forwardPicked().length,102);
$("forwardChoose").onclick();
findAccount("#102");
runInContext("data.forward.saved=catalog.slice(1).map(a=>a.slot===2?{...a,cluster:8}:a);drawForward()",ctx);
assert.equal($("forwardSearch").value,"#102");
$("forwardPickDone").onclick();
assert.deepEqual([...ctx.forwardForm().slots],catalog.slice(2).map(a=>a.slot),"exclude newly owned and missing accounts");
runInContext("data.forward.saved=[];drawForward()",ctx);
assert.deepEqual([...ctx.forwardPicked()],[]);
assert($("forwardSlotNote").textContent.includes("phiên"),"explain missing sessions");
$("forwardDialogClose").onclick();
// --- Task 2: create a forward cluster from Quản lý Session -----------------
assert("bulkForward" in ids,"missing #bulkForward");
assert(/id="bulkForward"[^>]*>Tạo cụm chuyển tiếp</.test(markup),"bulk forward label");
const managerAccounts=[
 {slot:3,alias:"",name:"Đã có cụm",username:"owned",state:"saved",configured:true,paused:false,pending:false,health:"ok",checked:1,groups:[]},
 {slot:5,alias:"",name:"Rảnh",username:"free",state:"saved",configured:true,paused:false,pending:false,health:"ok",checked:1,groups:[]},
 {slot:7,alias:"",name:"Thiếu điều kiện",username:"bad",state:"reauth",configured:true,paused:false,pending:false,health:"",checked:0,groups:[]}];
const managerSaved=[
 {slot:3,name:"Đã có cụm",alias:"",username:"owned",proxy:"",cluster:2,groups:[]},
 {slot:5,name:"Rảnh",alias:"",username:"free",proxy:"",cluster:0,groups:[]}];
const managerSnapshot={
 accounts:managerAccounts,total:3,stored:3,offset:0,limit:100,
 counts:{live:0,saved:2,reauth:1,unknown:0},health_counts:{},labels:[],groups:[],bulk:null,
 forward:{saved:managerSaved,slots:[3,5],count:1,running:false,phase:"paused",clusters:[
  {id:2,link:"https://t.me/kenh/9",created:0,phase:"paused",running:false,sending:0,holding:0,
   paused:1,done:0,pending:1,skipped:0,total:1,percent:0,count:1,sessions:[
    {id:21,cluster:2,slot:3,round:2,phase:"paused",running:false,hold:"",reason:"",
     next_in:0,done:0,pending:1,skipped:0,total:1,items:[]}]}]},
 forwardLoaded:true,configured:true,autostart:false,proxy:{counts:{},total:0,alive:0,dead:0},login:null};
listener({source:parent,origin:"https://dexter-auto.finnhr.workers.dev",data:{kind:"dexter-view",view:"manager"}});
$("accountSearch").value="";$("accountFilter").value="";$("labelFilter").value="";
runInContext("selection.clear();aliasOpen=false;groupFilter=0;offset=0;data="+JSON.stringify(managerSnapshot)+";render();",ctx);
const tickSlot=n=>{
 const row=[...$("accounts").children].find(r=>r.children[2].children[1].textContent.endsWith("#"+n));
 assert.ok(row,"row for #"+n);
 const box=row.children[0];box.checked=true;box.onchange();
};
tickSlot(3);tickSlot(5);tickSlot(7);
assert.equal($("selectCount").textContent,"3 đã chọn");
assert.equal($("bulkOps").hidden,false);
assert.equal($("bulkForward").disabled,false);
$("accountSearch").value="Tài";runInContext("offset=100",ctx);
const beforeOpen=calls.length,forwardsBefore=calls.filter(c=>c.path==="/forward").length;
$("bulkForward").onclick();
assert.equal($("forwardDialog").open,true,"bulk button opens the same form");
assert.equal($("forwardDialogTitle").textContent,"Thêm cụm");
assert.deepEqual([...ctx.forwardPicked()],[5],"only the free account is copied");
assert.equal($("forwardFootNote").textContent,"1 tài khoản · 0 dòng nhóm");
assert($("forwardSource").textContent.includes("1 tài khoản hợp lệ"),$("forwardSource").textContent);
assert($("forwardSource").textContent.includes("bỏ qua 1 tài khoản đã có cụm"),$("forwardSource").textContent);
assert($("forwardSource").textContent.includes("bỏ qua 1 tài khoản thiếu điều kiện"),$("forwardSource").textContent);
assert.equal($("forwardStart").disabled,true,"missing post keeps create disabled");
assert.equal($("forwardCheck").disabled,true);
assert.equal(runInContext("document.documentElement.dataset.view",ctx),"manager","parent view is unchanged");
assert.equal(calls.length,beforeOpen,"opening the form only reads the current snapshot");
// A free member becoming owned while the form is open leaves the draft safely.
runInContext("data.forward.saved=data.forward.saved.map(a=>a.slot===5?{...a,cluster:9}:a);drawForward()",ctx);
assert.deepEqual([...ctx.forwardPicked()],[]);
assert($("forwardSource").textContent.includes("bỏ qua 2 tài khoản đã có cụm"),$("forwardSource").textContent);
assert($("forwardSource").textContent.includes("bỏ qua 1 tài khoản thiếu điều kiện"),$("forwardSource").textContent);
assert($("forwardSlotNote").textContent.includes("Không có tài khoản nào trong lựa chọn"),$("forwardSlotNote").textContent);
$("forwardDialogClose").onclick();
assert.equal($("forwardDialog").open,false);
assert.deepEqual(JSON.parse(runInContext("JSON.stringify([...selection].sort((a,b)=>a-b))",ctx)),[3,5,7],"close keeps the manager selection");
assert.equal($("accountSearch").value,"Tài","close keeps the search");
assert.equal(runInContext("offset",ctx),100,"close keeps the page");
assert.equal(calls.filter(c=>c.path==="/forward").length,forwardsBefore,"open/close saves or starts nothing");
// The list is fetched only when the form needs it on the account tab.
$("forwardDialog").open=false;
runInContext("selection.clear();updateSelectionUi();",ctx);
await ctx.refresh();
assert.equal(runInContext("data.forwardLoaded",ctx),false);
assert(!runInContext("listQuery()",ctx).includes("view=forward"));
$("forwardDialog").open=true;
assert(runInContext("listQuery()",ctx).includes("view=forward"),"open form asks for the forward list");
$("forwardDialog").open=false;
const beforeNeed=calls.length;
// Slot 999 is in no cluster and has no usable session: it can only be
// reported as ineligible, never silently dropped.
ctx.openForwardForm(null,[999]);
await until(()=>runInContext("!!data?.forwardLoaded",ctx));
assert(calls.slice(beforeNeed).some(c=>c.path.startsWith("/accounts?")&&c.path.includes("view=forward")),
 "form loads the list on demand");
await until(()=>$("forwardSource").textContent.includes("thiếu điều kiện"));
assert($("forwardSource").textContent.includes("0 tài khoản hợp lệ"),$("forwardSource").textContent);
assert($("forwardSource").textContent.includes("bỏ qua 0 tài khoản đã có cụm"),$("forwardSource").textContent);
assert($("forwardSource").textContent.includes("bỏ qua 1 tài khoản thiếu điều kiện"),$("forwardSource").textContent);
assert($("forwardSlotNote").textContent.includes("Không có tài khoản nào trong lựa chọn"),$("forwardSlotNote").textContent);
assert.equal($("forwardStart").disabled,true);
assert.equal(calls.slice(beforeNeed).filter(c=>c.path==="/forward").length,0);
$("forwardDialogClose").onclick();
// A filter selection keeps every slot across pages and reports off-page rows.
const acc=slot=>({slot,name:"Tài khoản "+slot,alias:"",username:"u"+slot,state:"saved",
 configured:true,paused:false,pending:false,health:"ok",checked:1,groups:[]});
const base={total:230,stored:230,limit:100,counts:{live:0,saved:230,reauth:0,unknown:0},
 health_counts:{},labels:[],groups:[],bulk:null,configured:true,autostart:false,
 forward:{saved:[],slots:[],clusters:[],count:0,running:false,phase:"idle"},
 forwardLoaded:true,proxy:{counts:{},total:0,alive:0,dead:0},login:null};
runInContext("selection.clear();for(const n of [1,50,101])selection.add(n);data="+
 JSON.stringify({...base,accounts:[acc(1),acc(50)],offset:0})+";render();",ctx);
assert.equal($("selectCount").textContent,"3 đã chọn · 1 ngoài trang");
assert.equal($("bulkOps").hidden,false);
assert.equal($("bulkForward").disabled,false);
runInContext("data="+JSON.stringify({...base,accounts:[acc(101),acc(150)],offset:100})+";render();",ctx);
assert.equal($("selectCount").textContent,"3 đã chọn · 2 ngoài trang","off-page rows are counted");
assert.deepEqual(JSON.parse(runInContext("JSON.stringify([...selection].sort((a,b)=>a-b))",ctx)),[1,50,101],"polling a new page keeps the selection");
assert.equal($("accounts").children[0].children[0].checked,true);
assert.equal($("accounts").children[1].children[0].checked,false);
assert.equal($("bulkOps").hidden,false,"bulk actions stay usable off-page");
// Changing the filter keeps only accounts inside the new list.
const filterBodies=[];
hook.fn=async(path,opts)=>{
 if(path==="/select"){
  filterBodies.push(JSON.parse(opts.body));
  return new Response(JSON.stringify({slots:[50,101]}),{status:200,headers:{"Content-Type":"application/json"}});
 }
 return null;
};
await ctx.pruneSelectionForFilter();
hook.fn=null;
assert.deepEqual(JSON.parse(runInContext("JSON.stringify([...selection].sort((a,b)=>a-b))",ctx)),[50,101],"filter change drops out-of-list accounts");
assert.equal($("selectCount").textContent,"2 đã chọn · 1 ngoài trang");
assert.deepEqual(filterBodies,[{query:"Tài",state:"",label:"",group:0}],"the live filter is what narrows the selection");
// An answer that belongs to an older filter must never prune accounts picked
// after it, even when the filter changed while nothing was ticked.
let answerStale=null;
hook.fn=async(path,opts)=>{
 if(path==="/select"&&!answerStale)
  return new Promise(resolve=>{answerStale=()=>resolve(new Response(JSON.stringify({slots:[50]}),{status:200,headers:{"Content-Type":"application/json"}}))});
 return null;
};
runInContext("selection.clear();selection.add(1);render();",ctx);
const staleAnswer=ctx.pruneSelectionForFilter();
await until(()=>!!answerStale);
runInContext("selection.clear();updateSelectionUi();",ctx);
await ctx.pruneSelectionForFilter();
runInContext("selection.add(101);updateSelectionUi();",ctx);
answerStale();
await staleAnswer;
hook.fn=null;
assert.deepEqual(JSON.parse(runInContext("JSON.stringify([...selection])",ctx)),[101],"a stale filter answer cannot clear a newer selection");
// A full first page is still only part of the 132 matching accounts.
const allSlots=Array.from({length:132},(_,i)=>i+1);
const firstPage={...base,total:132,stored:132,offset:0,accounts:allSlots.slice(0,100).map(acc)};
runInContext("selection.clear();data="+JSON.stringify(firstPage)+";render()",ctx);
hook.fn=async path=>path==="/select"?Response.json({slots:allSlots}):null;
$("selectAll").checked=true;await $("selectAll").onchange();
assert.equal($("selectCount").textContent,"132 đã chọn · 32 ngoài trang");
assert($("selectAll").checked);
assert(!ids.selectMatching);
assert.match(markup,/id="selectAll">\s*Chọn tất cả/);
runInContext("for(let i=101;i<=132;i++)selection.delete(i);updateSelectionUi()",ctx);
assert(!$("selectAll").checked&&$("selectAll").indeterminate);
$("tileSelected").onclick();
let finishSelect;
hook.fn=async path=>{
 if(path.startsWith("/accounts?"))return Response.json(firstPage);
 if(path==="/select")return new Promise(resolve=>{finishSelect=()=>resolve(Response.json({slots:allSlots}))});
};
$("selectAll").checked=true;
const pendingSelect=$("selectAll").onchange();
$("accountSearch").value="new";
await ctx.pruneSelectionForFilter();
finishSelect();await pendingSelect;
assert.equal(runInContext("selection.size",ctx),0);
assert(!$("selectAll").checked);
// A slow selection for the text just typed survives the same search's debounce.
let applySearch;
ctx.setTimeout=fn=>{applySearch=fn};
$("accountSearch").value="Tài";
$("accountSearch").oninput();
ctx.setTimeout=setTimeout;
$("selectAll").checked=true;
const slowSelect=$("selectAll").onchange();
applySearch();
finishSelect();await slowSelect;
assert.equal(runInContext("selection.size",ctx),132,"debounce must preserve selection for the same query");
hook.fn=null;
// The bulk actions send the whole selection, not just the visible page.
runInContext("selection.clear();for(const n of [1,50,101])selection.add(n);render();",ctx);
const bulkBodies=[];
hook.fn=async(path,opts)=>{
 if(path.startsWith("/accounts?"))return Response.json(firstPage);
 if(path==="/bulk"){
  bulkBodies.push(JSON.parse(opts.body));
  return new Response(JSON.stringify({ok:true}),{status:200,headers:{"Content-Type":"application/json"}});
 }
 return null;
};
await $("bulkPause").onclick();
hook.fn=null;
assert.equal(bulkBodies.length,1);
assert.equal(bulkBodies[0].op,"stop");
assert.deepEqual([...bulkBodies[0].slots].sort((a,b)=>a-b),[1,50,101],"bulk action uses the full selection");
// A refused bulk delete keeps every tick so the user can retry.
let forgetBody=null;
hook.fn=async(path,opts)=>{
 if(path==="/bulk"){
  forgetBody=JSON.parse(opts.body);
  return new Response(JSON.stringify({error:"Không xoá được tài khoản."}),{status:500,headers:{"Content-Type":"application/json"}});
 }
 return null;
};
const forgetRun=$("bulkForget").onclick();
$("yes").onclick();
await forgetRun;
hook.fn=null;
assert.equal(forgetBody.op,"forget");
assert.deepEqual(JSON.parse(runInContext("JSON.stringify([...selection].sort((a,b)=>a-b))",ctx)),[1,50,101],"failed bulk delete keeps the selection");
assert(($("banner").textContent+$("error").textContent).includes("Không xoá được tài khoản."),$("banner").textContent+" / "+$("error").textContent);
// A successful bulk delete clears the ticks of the deleted rows.
hook.fn=async(path,opts)=>{
 if(path==="/bulk"){
  forgetBody=JSON.parse(opts.body);
  return new Response(JSON.stringify({ok:true}),{status:200,headers:{"Content-Type":"application/json"}});
 }
 return null;
};
const forgetOk=$("bulkForget").onclick();
$("yes").onclick();
await forgetOk;
hook.fn=null;
assert.equal(forgetBody.op,"forget");
assert.deepEqual(JSON.parse(runInContext("JSON.stringify([...selection])",ctx)),[],"successful bulk delete clears the selection");
// Real compact responses carry at most one queue. Deliver them out of order,
// including across a transition into the editor, with a different first slot.
const pendingDetail=[];
const compactData=(sid,editing=false)=>{
 const sessions=seededSessions.map(({items,...s})=>({...s,phase:"paused",running:false,hold:"",reason:"",
  ...(s.id===sid?{items}:{})}));
 return {...base,offset:0,accounts:[],total:0,forward:{saved:editing?catalog.slice(0,2):[],
   clusters:[{...seededCluster,revision:"old-panel",phase:"paused",running:false,sending:0,holding:0,paused:2,sessions}]}};
};
hook.fn=async path=>{
 if(!path.startsWith("/accounts?"))return null;
 const q=params(path),sid=Number(q.get("session"));
 assert.equal(q.get("compact"),"1");
 return new Promise(resolve=>pendingDetail.push({sid,picker:q.get("picker"),
  deliver:()=>resolve(Response.json(compactData(sid,q.has("picker"))))}));
};
const answer=async request=>{request.deliver();await new Promise(resolve=>setImmediate(resolve))};
ctx.initialCards=compactData(0);
runInContext("document.documentElement.dataset.view='forward';offset=0;data=initialCards;drawForward()",ctx);
ctx.openForwardView(10);
const firstLoad=pendingDetail.shift();
assert.equal(firstLoad.sid,31);
assert.equal(firstLoad.picker,null);
const pickDetail=i=>$("forwardViewSessionList").children[i].children[0].onclick();
pickDetail(1);
assert.equal($("forwardViewList").children.length,0,"only rows of the selected account may be visible");
const selectedLoad=pendingDetail.shift();
assert.equal(selectedLoad.sid,32);
await answer(selectedLoad);
await answer(firstLoad);
assert.equal($("forwardViewList").children.length,1);
assert.equal(runInContext("forwardState.focus",ctx),32);
assert.equal($("forwardViewList").children[0].children[2].textContent,"Mất kết nối tới Telegram.");
searchView("#1");
assert.equal($("forwardViewList").children.length,0,"clear stale rows during filter changes");
const fromSearch=pendingDetail.shift();
assert.equal(fromSearch.sid,31);
searchView("");
pickDetail(1);
await answer(fromSearch);
assert.equal(runInContext("forwardState.focus",ctx),32);
assert.equal($("forwardViewList").children.length,1,"return to an already loaded account cancels the slow switch");
const oldPoll=ctx.refresh(),oldDetail=pendingDetail.shift();
assert.equal(oldDetail.sid,32);
$("forwardViewEdit").onclick();
const editLoad=pendingDetail.shift();
assert.equal(editLoad.sid,31,"edit always uses the first member");
assert.equal(editLoad.picker,"1");
assert($("forwardStart").disabled&&$("forwardCheck").disabled);
await answer(editLoad);
assert.equal($("forwardList").value.split("\n").length,5);
$("forwardList").value="@nhomnhap";$("forwardList").oninput();
await answer(oldDetail);await oldPoll;
const nextEdit=ctx.refresh();
await answer(pendingDetail.shift());await nextEdit;
assert.equal($("forwardList").value,"@nhomnhap","a late response and later polls keep the user draft");
assert.equal($("forwardRowsList").children.length,5);
// Another window removes #10 and creates a different #10. Both numeric ids
// and all visible counters are identical, but the roster has changed.
const replaced=compactData(31,true);
replaced.forward.clusters[0].revision="replacement";
replaced.forward.clusters[0].sessions[0].slot=75;
const actions=[];
hook.fn=async(path,opts)=>{
 if(path.startsWith("/accounts?"))return Response.json(replaced);
 if(path==="/forward"){
  actions.push(JSON.parse(opts.body));
  return Response.json({error:"Cụm đã thay đổi."},{status:409});
 }
 return null;
};
const deleteOld=$("forwardClusterList").children[0].children[3].children[2].onclick({stopPropagation(){}});
await ctx.refresh();
$("yes").onclick();await deleteOld;
assert.equal($("forwardList").value,"@nhomnhap","the old draft remains visible");
assert($("forwardStart").disabled&&$("forwardCheck").disabled,"a stale editor must not send to the replacement");
assert.deepEqual([...ctx.forwardPicked()],[],"a stale editor cannot adopt the replacement roster");
assert(!actions.length||actions[0].revision==="old-panel","a pending confirmation cannot delete the new cluster");
await $("forwardStart").onclick();
await $("forwardCheck").onclick();
assert(!actions.some(a=>a.do!=="remove"));
$("forwardDialogClose").onclick();
ctx.openForwardView(10);
await $("forwardViewSessionList").children[0].children[1].onclick();
assert.equal(actions.at(-1).revision,"replacement","a fresh action uses the new revision");
replaced.forward.clusters[0].revision="changed-again";
await ctx.refresh();
assert(!$("forwardViewDialog").open,"the old detail dialog cannot control a replacement");
assert.equal(pendingDetail.length,0,"drawing a loaded queue does not cause another fetch");
hook.fn=null;
const fresh=Object.fromEntries(Object.keys(ids).map(id=>[id,new Element()]));
const next={...ctx,location:{hash:"",pathname:"/desktop/panel"},document:{...ctx.document,getElementById:id=>fresh[id]},setInterval(){}};
runInNewContext(source,next);
listener({source:parent,origin:"https://dexter-auto.finnhr.workers.dev",data:{kind:"dexter-view",view:"settings"}});
await until(()=>fresh.configured.textContent.includes("Đã lưu"));
assert(events.some(e=>e.state==="ready"));assert(fresh.settings.open&&fresh.apiForm.hidden&&!fresh.tgModal.open);
assert.equal(writes,1);
// An iframe can receive its first navigation message after the initial
// snapshot has left the browser, before there is any data or polling timer.
for(const [from,to] of [["manager","forward"],["forward","manager"]]){
 const els=Object.fromEntries(Object.keys(ids).map(id=>[id,new Element()]));
 const root=new Element();root.dataset.view=from;
 const reads=[];
 let finishFirst,ready,release,timerCount=0;
 const firstRequested=new Promise(resolve=>finishFirst=resolve);
 const state=new Promise(resolve=>ready=resolve);
 const cold={...ctx,location:{hash:"",pathname:"/desktop/panel"},
  document:{...ctx.document,documentElement:root,getElementById:id=>els[id]},
  parent:{postMessage(event){ready(event.state)}},setInterval(){return ++timerCount},
  fetch:async(path,opts)=>{
   if(path.startsWith("/accounts?")&&params(path).get("limit")!=="1"){
    reads.push(params(path).get("view")||"manager");
    if(reads.length===1){
     finishFirst();
     await new Promise(resolve=>release=resolve);
     if(from==="forward")throw Error("late failure for the previous view");
    }
   }
   return ctx.fetch(path,opts);
  }};
 runInNewContext(source,cold);
 await firstRequested;
 cold.setView(to);
 release();
 assert.equal(await state,"ready","changing the initial view must not lock an authenticated panel");
 assert.deepEqual(reads,[from,to]);
 assert.equal(timerCount,1);
 assert.equal(!!runInContext("data.forward",cold),to==="forward");
}
console.log("PASS: embedded web actions, account groups, session import dialog, one-time API autosave, edit cancellation, reuse, phone, OTP, 2FA, QR canvas, cancel, pause, resume. Simulated DOM + Telegram, real HTTP backend.");
