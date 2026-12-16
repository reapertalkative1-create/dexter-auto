// Device-scoped administrative inventory. No commands, account credentials, or external network operations.
const ID=/^[a-f0-9]{32}$/;
const types=["profile","task"];
const states={profile:["active","archived"],task:["pending","done"]};
const max={profile:50,task:50};
function cleanLabel(v,n){if(typeof v!=="string")throw Error("label");const s=v.trim();if(!s||s.length>n||/[\x00-\x1f\x7f]/.test(s))throw Error("label");return s;}
function record(type,value,id){
 if(!types.includes(type)||!value||typeof value!=="object"||Array.isArray(value)||!ID.test(id))throw Error("record");
 if(!states[type].includes(value.state))throw Error("state");
 return {id,label:cleanLabel(value.label,60),state:value.state};
}
export const emptyWorkspace=()=>({profiles:[],tasks:[],revision:0});
export function changeWorkspace(current,input,newId){
 if(!input||typeof input!=="object"||Array.isArray(input))throw Error("input");
 if(!Number.isSafeInteger(input.revision)||input.revision!==current.revision)return null;
 const next={profiles:current.profiles.slice(),tasks:current.tasks.slice(),revision:current.revision+1};
 if(input.op==="restore"){
  for(const type of types){const key=type+"s",list=input.data?.[key];if(!Array.isArray(list)||list.length>max[type])throw Error("limit");const seen=new Set();next[key]=list.map(v=>{const r=record(type,v,v?.id);if(seen.has(r.id))throw Error("duplicate");seen.add(r.id);return r;});}
  return next;
 }
 const type=input.type;if(!types.includes(type))throw Error("type");const list=next[type+"s"];
 if(input.op==="add"){if(list.length>=max[type])throw Error("limit");list.push(record(type,input.value,newId));}
 else if(input.op==="edit"||input.op==="remove"){const at=list.findIndex(v=>v.id===input.id);if(at<0)throw Error("missing");if(input.op==="edit")list[at]=record(type,input.value,input.id);else list.splice(at,1);}
 else throw Error("op");
 return next;
}
