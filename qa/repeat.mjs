import {spawnSync} from "node:child_process";
import {mkdirSync,writeFileSync} from "node:fs";
const shard=Number(process.argv[2]||0), count=25;
const results=[];
mkdirSync("qa-results",{recursive:true});
for(let i=0;i<count;i++){
 const cycle=shard*count+i+1,start=Date.now();
 const suites=[["node",process.execPath,["--test","cloudflare/worker.test.mjs","cloudflare/pairing.test.mjs","cloudflare/invite.test.mjs"]],["python",process.env.PYTHON||"python",["-m","unittest","discover","-s","monitor","-v"]]];
 const row={cycle,suites:[]};
 for(const [name,cmd,args] of suites){const r=spawnSync(cmd,args,{encoding:"utf8",timeout:180000,maxBuffer:8*1024*1024});const ok=r.status===0&&!r.error;row.suites.push({name,ok,status:r.status});if(!ok)writeFileSync("qa-results/failure-"+cycle+"-"+name+".txt",String(r.error||"")+"\n"+(r.stdout||"")+"\n"+(r.stderr||""))}
 row.ms=Date.now()-start;results.push(row);console.log("Cycle "+cycle+": "+(row.suites.every(s=>s.ok)?"PASS":"FAIL"));writeFileSync("qa-results/unit-"+process.platform+"-"+shard+".json",JSON.stringify(results,null,2));
}
if(results.some(r=>r.suites.some(s=>!s.ok)))process.exitCode=1;
