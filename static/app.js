"use strict";
const $=id=>document.getElementById(id);
const number=(v,digits=1)=>v===null||v===undefined?"—":Number(v).toFixed(digits);
const statusName={up:"Responding",down:"No response",error:"Probe error",unknown:"No samples"};
let mode="demo", data=null, refreshId=0, busy=false, selectedDevice="";
function notice(text){$("notice").textContent=text;}
async function call(path,opts={}){
 const response=await fetch(path,opts);
 if(!response.ok){let detail;try{detail=(await response.json()).detail;}catch(_){}throw new Error(Array.isArray(detail)?detail.map(x=>x.msg).join("; "):detail||"Request failed.");}
 return response.status===204?null:response.json();
}
function clear(node){node.replaceChildren();}
function element(tag,text,className){const el=document.createElement(tag);if(text!==undefined)el.textContent=text;if(className)el.className=className;return el;}
function stateTag(state){return element("span","● "+statusName[state],"state "+state);}
function currentStatus(device){return device.latest?.status||"unknown";}
function setMode(next){
 mode=next;data=null;selectedDevice="";const demo=mode==="demo";
 for(const name of ["demo","live"]){$(name+"-mode").classList.toggle("active",mode===name);$(name+"-mode").setAttribute("aria-pressed",String(mode===name));}
 $("mode-badge").textContent=demo?"DEMO · SIMULATED":"LIVE · LOCAL";
 $("mode-badge").classList.toggle("demo",demo);$("mode-note").classList.toggle("live",!demo);
 $("mode-note").textContent=demo?"Demo data is simulated. The demo itself does not probe these targets.":"Live checks only target devices you explicitly register. A failed probe does not prove that a device is offline.";
 $("live-panel").hidden=demo;notice("");refresh();
}
async function refresh(){
 const request=++refreshId, current=mode;
 try{const result=await call("/api/"+(current==="demo"?"demo":"snapshot")+"?hours="+$("hours").value);
  if(request!==refreshId||current!==mode)return;
  data=result;render();
 }catch(e){if(request===refreshId)notice(e.message);}
}
function render(){
 const list=data.devices, up=list.filter(d=>currentStatus(d)==="up").length, down=list.filter(d=>currentStatus(d)==="down").length;
 const latencies=list.map(d=>d.average_latency).filter(v=>v!==null);
 $("total").textContent=list.length;$("up").textContent=up;$("down").textContent=down;
 $("unknown-note").textContent=(list.length-up-down)+" unknown / probe error";
 $("latency").textContent=latencies.length?number(latencies.reduce((a,b)=>a+b,0)/latencies.length)+" ms":"—";
 const selector=$("chart-device");clear(selector);
 for(const d of list){const option=element("option",d.name);option.value=d.id;selector.append(option);}
 if(!list.some(d=>d.id===selectedDevice))selectedDevice=list[0]?.id||"";
 selector.value=selectedDevice;selector.disabled=!list.length;
 renderChart(list.find(d=>d.id===selectedDevice));renderStatus(list);renderTargets(list);renderIncidents(data.incidents);
}
function renderStatus(list){
 const container=$("status-list");clear(container);
 if(!list.length){container.append(element("div","Register a target in the live workspace.","empty"));return;}
 for(const d of list){const row=element("div",undefined,"status-row");row.append(element("strong",d.name),stateTag(currentStatus(d)));container.append(row);}
}
function renderTargets(list){
 const body=$("targets");clear(body);
 if(!list.length){const row=element("tr"),cell=element("td","No registered devices yet.","empty");cell.colSpan=7;row.append(cell);body.append(row);return;}
 for(const d of list){
  const row=element("tr");row.append(element("td",d.name));
  const address=element("td",d.address);address.append(element("small",d.method==="tcp"?"TCP :"+d.port:"ICMP"));row.append(address);
  const status=element("td");status.append(stateTag(currentStatus(d)));if(d.latest)status.title=d.latest.detail;row.append(status);
  row.append(element("td",d.latest?.latency_ms!=null?number(d.latest.latency_ms,2)+" ms":"—"),element("td",d.success_ratio!=null?number(d.success_ratio)+"%":"—"),element("td",String(d.sample_count)));
  const action=element("td");
  if(mode==="live"){const button=element("button","Remove","remove");button.type="button";button.addEventListener("click",async()=>{
   if(!window.confirm("Remove "+d.name+" and its measurement history?"))return;
   try{await call("/api/devices/"+d.id,{method:"DELETE"});await refresh();}catch(e){notice(e.message);}
  });action.append(button);}row.append(action);body.append(row);
 }
}
function utc(ts){return new Date(ts*1000).toLocaleString();}
function renderIncidents(list){
 const container=$("incidents");clear(container);if(!list.length){container.append(element("div","No failed-probe sequences recorded in this window.","empty"));return;}
 for(const item of list){const row=element("div",undefined,"incident");const left=element("div");left.append(element("strong",item.device),element("small","First failed observation: "+utc(item.started)));
  const right=element("div");right.append(element("strong",item.state==="recovered"?"Recovered":item.state==="ongoing"?"Ongoing":"Unknown",item.state),
    element("small",item.ended?"Next successful observation: "+utc(item.ended):"End not observed"));row.append(left,right);container.append(row);}
}
const NS="http://www.w3.org/2000/svg";
function svg(tag,attrs,text){const el=document.createElementNS(NS,tag);for(const [k,v]of Object.entries(attrs))el.setAttribute(k,v);if(text!==undefined)el.textContent=text;return el;}
function renderChart(device){
 const container=$("chart");clear(container);
 const history=device?.history||[];
 if(!history.length){container.append(element("div","No measurement history for this target.","empty"));return;}
 const W=640,H=240,L=48,R=12,T=15,B=33, pw=W-L-R,ph=H-T-B;
 const first=history[0].ts,last=history[history.length-1].ts,span=Math.max(1,last-first);
 const valid=history.map(h=>h.latency_ms).filter(v=>v!==null);
 const max=Math.max(5,...valid)*1.15;
 const x=(t)=>history.length===1?L+pw/2:L+(t-first)/span*pw;
 const y=(v)=>T+ph-(v/max)*ph;
 const root=svg("svg",{viewBox:`0 0 ${W} ${H}`,role:"img","aria-label":`Response time chart for ${device.name}; ${history.length} samples`});
 for(let i=0;i<=4;i++){const val=max*i/4, yy=y(val);root.append(svg("line",{x1:L,x2:W-R,y1:yy,y2:yy,stroke:"#27374e","stroke-dasharray":"4 4"}),svg("text",{x:L-7,y:yy+4,fill:"#8ea1ba","font-size":"10","text-anchor":"end"},number(val,1)));}
 for(let i=0;i<=3;i++){const ts=first+(last-first)*i/3;root.append(svg("text",{x:L+i*pw/3,y:H-9,fill:"#91a4bf","font-size":"10","text-anchor":i===0?"start":i===3?"end":"middle"},new Date(ts*1000).toLocaleTimeString([], {hour:"2-digit",minute:"2-digit"})));}
 let path="",active=false;
 for(const h of history){if(h.status==="up"&&h.latency_ms!==null){path+=(active?" L ":" M ")+x(h.ts)+" "+y(h.latency_ms);active=true;}else active=false;}
 root.append(svg("path",{d:path,fill:"none",stroke:"#83b0ff","stroke-width":"2.4","stroke-linecap":"round","stroke-linejoin":"round"}));
 for(const h of history){if(h.status==="down")root.append(svg("circle",{cx:x(h.ts),cy:T+ph-4,r:3.2,fill:"#ff818c"}));else if(h.status==="up"&&h.latency_ms!==null)root.append(svg("circle",{cx:x(h.ts),cy:y(h.latency_ms),r:2,fill:"#99bcff"}));}
 container.append(root);
}
$("demo-mode").addEventListener("click",()=>setMode("demo"));$("live-mode").addEventListener("click",()=>setMode("live"));
$("hours").addEventListener("change",refresh);$("refresh").addEventListener("click",refresh);
$("chart-device").addEventListener("change",e=>{selectedDevice=e.target.value;renderChart(data?.devices.find(d=>d.id===selectedDevice));});
$("method").addEventListener("change",()=>{$("port-field").hidden=$("method").value!=="tcp";$("port").required=$("method").value==="tcp";});
$("device-form").addEventListener("submit",async e=>{
 e.preventDefault();if(busy||mode!=="live")return;busy=true;notice("");
 try{await call("/api/devices",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({name:$("device-name").value,address:$("address").value,method:$("method").value,port:$("method").value==="tcp"?Number($("port").value):null})});e.target.reset();$("port-field").hidden=true;$("port").required=false;await refresh();}catch(error){notice(error.message);}finally{busy=false;}
});
$("run-check").addEventListener("click",async()=>{
 if(busy||mode!=="live")return;busy=true;$("run-check").disabled=true;notice("Checking registered devices…");
 try{await call("/api/check",{method:"POST"});notice("");await refresh();}catch(e){notice(e.message);}finally{busy=false;$("run-check").disabled=false;}
});
call("/api/status").then(s=>{$("interval-note").textContent=`Scheduled checks wait ${s.interval_seconds} seconds after each cycle. History retained for ${s.retention_days} days.`;}).catch(()=>{});
setMode("demo");setInterval(refresh,15000);
