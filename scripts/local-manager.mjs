import {PAGE,UI,CSS} from "../cloudflare/dashboard.mjs";
import {readFileSync,writeFileSync} from "node:fs";
import vm from "node:vm";
const workspace=readFileSync(new URL("../cloudflare/workspace.mjs",import.meta.url),"utf8").replaceAll("export ","");
const panel=PAGE.slice(PAGE.indexOf('<section class="workspace-page" data-page="manager"'),PAGE.indexOf('<section class="workspace-page" data-page="forward"'))
 .replace('data-page="manager" hidden','data-page="manager"')
 .replace(/<details><summary>Thống kê thiết bị[\s\S]*?<\/details>/,'')
 .replace('<a href="#support">Ghép thiết bị ↗</a>','<button id="switchMode">Sáng / tối</button>')
 .replace('trên mỗi thiết bị','trong trình duyệt này').replace('cho thiết bị đã chọn','trên máy này');
const js=`"use strict";
const root=document.documentElement;
const devices=[{id:"0".repeat(64),name:"Máy này",mode:"local"}];
document.querySelector("#switchMode").onclick=()=>root.dataset.theme=root.dataset.theme==="dark"?"light":"dark";
${workspace}
${UI.slice(UI.indexOf('const noticeIcons='),UI.indexOf('const pairForm='))}
${UI.match(/function element\([^\n]+/)[0]}
async function adminRequest(device,mutation){
 const key="dexter.local.manager.v1";
 const state=JSON.parse(localStorage.getItem(key)||"null")||emptyWorkspace();
 if(!mutation)return state;
 const next=changeWorkspace(state,mutation,crypto.randomUUID().replaceAll("-",""));
 if(!next)throw Error("409");
 localStorage.setItem(key,JSON.stringify(next));return next
}
${UI.slice(UI.indexOf("const choices="),UI.indexOf("render.syncAdmin=")).replace(/async function adminRequest[^\n]+/,"").replace('?"Windows":"Ubuntu VPS"','?"Windows":"Cục bộ"').replace("Không tải được dữ liệu quản trị.","Không đọc được bộ nhớ. Hãy cho phép lưu trữ trong trình duyệt.")}
`;
new vm.Script(js);
const html=`<!DOCTYPE html><html lang="vi" data-theme="dark"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>DEXTER · Quản lý Session</title><style>${CSS}</style></head><body><main><div class="hero"><span class="tag">DEXTER / CỤC BỘ</span><h1>Quản lý Session</h1><p>Danh sách được lưu riêng trong trình duyệt này. Sao lưu JSON trước khi di chuyển tệp.</p></div>${panel}</main>${PAGE.slice(PAGE.indexOf("<dialog "),PAGE.indexOf("</body>"))}<script>${js}</script></body></html>`;
writeFileSync('DEXTER-SESSION.html',html);
