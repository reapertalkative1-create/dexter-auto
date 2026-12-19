import {PAGE,UI,CSS} from "../cloudflare/dashboard.mjs";
import {writeFileSync} from "node:fs";
import vm from "node:vm";
const panel=PAGE.slice(PAGE.indexOf('<section class="workspace-page" data-page="manager"'),PAGE.indexOf('<section class="workspace-page" data-page="forward"')).replace('data-page="manager" hidden','data-page="manager"');
if(!panel.includes('id="teleLogin"') || panel.match(/data-page=/g)?.length!==1)throw Error("Expected only the session manager panel");
const js=`"use strict";
document.querySelector("#switchMode").onclick=()=>{const r=document.documentElement;r.dataset.theme=r.dataset.theme==="dark"?"light":"dark"};
${UI.match(/function element\([^\n]+/)[0]}
${UI.slice(UI.indexOf("const byId=id=>")).replace('const localKey=""','const localKey="__DEXTER_KEY__"')}`;
new vm.Script(js);
if(!js.includes("__DEXTER_KEY__"))throw Error("Missing backend key placeholder");
writeFileSync("login/DEXTER-SESSION.html",`<!DOCTYPE html><html lang="vi" data-theme="dark"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>DEXTER · Quản lý Session</title><style>${CSS}</style></head><body><main><div class="hero session-line"><h1>Quản lý Session</h1><button id="switchMode">Sáng / tối</button></div>${panel}</main><script>${js}</script></body></html>`);
