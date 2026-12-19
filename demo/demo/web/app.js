const $ = id => document.getElementById(id);
const actions = {library:"Search guides",traffic:"Request volume",errors:"HTTP errors",logs:"Recent logs",traces:"Recent traces",issues:"GitHub issues",commits:"GitHub commits"};
let settings={}, busy=false;
function setDarkMode(dark){
  document.documentElement.dataset.theme=dark?"dark":"light";
  $("theme").setAttribute("aria-checked",String(dark));
  $("theme").title=dark?"Switch to light mode":"Switch to dark mode";
}
setDarkMode(document.documentElement.dataset.theme==="dark");
$("theme").onclick=()=>{
  setDarkMode(document.documentElement.dataset.theme!=="dark");
  try {
    localStorage.setItem("relay.theme",document.documentElement.dataset.theme);
  } catch { /* Keep the switch usable without persistent storage. */ }
};
function add(tag,text,parent=$("output")){
  const el=document.createElement(tag);
  el.textContent=text;
  parent.append(el);
  return el;
}
function link(label,url,parent){
  const a=add("a",label,parent);
  a.href=url;
  a.target="_blank";
  a.rel="noopener";
}
function detail(title,text,open=false){
  const item=add("details","");
  add("summary",title,item);
  add("pre",text,item);
  item.open=open;
  return item;
}
function connected(){return settings.openai||$("key").value.trim()}
function update(){
  $("keyStatus").textContent=settings.saved?"OpenAI key saved on this computer.":settings.openai?"Using server configuration.":"No saved OpenAI key.";
  $("key").placeholder=settings.saved?"Enter a new key to replace the saved key":"sk-...";
  $("clear").disabled=!settings.saved;
  $("connection").textContent=connected()?"Model settings":"Connect OpenAI";
  $("modelValue").textContent=$("model").value;
  $("hint").textContent=connected()?"Enter to send · Shift + Enter for a new line":"Explore sources without an API key";
}
async function post(path,body={},extra={}){
  const headers={"Content-Type":"application/json","X-Ops":"1",...extra};
  if(["/settings/save","/models"].includes(path))headers["X-OpenAI-API-Key"]=$("key").value.trim();
  const r=await fetch(path,{method:"POST",headers,body:JSON.stringify(body)});
  const data=await r.json();
  if(!r.ok)throw Error(typeof data.detail==="string"?data.detail:"Check the question and model settings.");
  return data;
}
function openSettings(){$("config").showModal()}
$("settings").onclick=$("connect").onclick=openSettings;
$("close").onclick=()=>$("config").close();
$("config").onclose=()=>{$("key").value="";update()};
async function changeKey(remove){
  $("save").disabled=$("clear").disabled=true;
  try{
    if(remove||$("key").value.trim()){
      settings=await post(remove?"/settings/forget":"/settings/save");
      $("key").value="";
    }
    $("check").textContent=remove?"Saved OpenAI key removed.":"";
    if(!remove)$("config").close();
  }catch(e){$("check").textContent=e.message}
  finally{$("save").disabled=false;update()}
}
$("save").onclick=()=>changeKey(false);
$("clear").onclick=()=>changeKey(true);
$("verify").onclick=async()=>{
  $("check").textContent="Checking OpenAI…";
  try{
    const ids=await post("/models");
    $("models").replaceChildren();
    for(const id of ids.filter(x=>/^(gpt-|o[0-9])/.test(x)).sort())add("option",id,$("models")).value=id;
    $("check").textContent=(ids.includes($("model").value)?"Chat model listed. ":"Model not listed. Choose one below. ")+(ids.includes($("embed").value)?"Embedding model listed.":"Embedding model not listed.");
  }catch(e){$("check").textContent=e.message}
};
function showSource(source,rows){
  const git=["commits","issues"].includes(source);
  const provider=settings.github?"GitHub MCP":"Public GitHub via library MCP";
  add("p","Direct MCP result · no model used"+(git?" · "+provider:""));
  if(!rows.length)add("p","No matching records. Try other keywords or send an AI request first.");
  for(const row of rows){
    const title=row.source||row.title||row.metric?.route||row.rootTraceName||row.line?.slice(0,65)||actions[source];
    const item=detail(title,row.text||JSON.stringify(row,null,2),rows.length<=4);
    if(row.url?.startsWith("https://github.com/"))link("View on GitHub ↗",row.url,item);
  }
}
function showAnswer(result){
  $("output").replaceChildren();
  add("h2",result.change_status?"GitHub result":"Answer");
  add("pre",result.answer,add("article",""));

  const u=result.usage;
  add("p",result.model+" · "+u.input_tokens+" input / "+u.output_tokens+" output tokens · "+(u.embedding_tokens||0)+" embedding tokens"+(u.ttft!=null?" · "+Math.round(u.ttft)+" ms to first token":""));
  const pane={a:{datasource:"tempo",queries:[{refId:"A",queryType:"traceql",query:result.trace_id}],range:{from:"now-1h",to:"now"}}};
  link("Open request trace in Grafana ↗","http://localhost:3000/explore?schemaVersion=1&panes="+encodeURIComponent(JSON.stringify(pane)));
  const steps=result.tool_path||[];
  const path=add("div","",$("output"));
  path.className="path";
  add("b",steps.length?"Tools used · "+steps.length:"No tools used",path);
  steps.forEach((step,i)=>{
    const line=add("div",(i+1)+". "+step.server+" / "+step.tool+" · "+step.action+" · "+step.ms+" ms · "+step.status,path);
    if(step.status==="failed")line.className="failed";
  });
  if(steps.length)link("View this prompt in Grafana ↗","http://localhost:3000/d/relay-mcp/relay-mcp?var-request="+result.trace_id,path);
  result.sources.forEach((s,i)=>detail("["+(i+1)+"] "+s.source,s.text));
}
async function run(source){
  if(busy)return;
  const q=$("question").value.trim();
  if(!source&&!connected()){openSettings();return}
  if(!q&&(!source||source==="library")){
    $("question").focus();
    $("question").placeholder="Enter keywords to search the project guides";
    return;
  }
  busy=true;
  $("location").textContent=actions[source]||"Assistant";
  $("status").textContent="Working…";
  $("output").setAttribute("aria-busy","true");
  for(const button of $("sources").children)button.classList.toggle("selected",button.dataset.icon===source);
  $("send").disabled=true;
  document.body.classList.add("active");
  $("output").replaceChildren();
  add("h2",source?actions[source]:"Investigating…");
  try{
    const path=source?"/inspect/"+source:"/"+$("mode").value;
    const result=await post(path,{question:q||"Recent activity",model:$("model").value,embedding:$("embed").value,prompt_version:$("version").value});
    if(source)showSource(source,result);else showAnswer(result);
    $("status").textContent="Ready";
  }catch(e){$("status").textContent="Request failed";$("output").replaceChildren();add("p",e.message).className="error"}
  finally{busy=false;$("send").disabled=false; $("output").removeAttribute("aria-busy")}
}
for(const [id,label] of Object.entries(actions)){
  const button=add("button",label,$("sources"));
  button.dataset.icon=id;
  button.title=label;
  button.onclick=()=>run(id);
}
document.querySelectorAll("[data-q]").forEach(el=>el.onclick=()=>{
  $("question").value=el.dataset.q;
  $("mode").value=el.dataset.mode;
  updateMode();
  $("question").focus();
});
function updateMode(){
  $("agentNotice").hidden=$("mode").value!=="agent";
}
$("mode").onchange=updateMode;
updateMode();
$("composer").onsubmit=e=>{e.preventDefault();run()};
$("question").onkeydown=e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();$("composer").requestSubmit()}};
$("new").onclick=()=>{
  if(busy)return;
  $("output").replaceChildren();
  $("status").textContent="Ready";
  $("location").textContent="Assistant";
  $("filter").value="";
  $("filter").oninput();
  $("question").value="";
  $("question").placeholder="Ask a question about your application…";
  document.body.classList.remove("active");
  for(const button of $("sources").children)button.classList.remove("selected");
  $("question").focus();
};
const paths={
  servers:"M3 3h18v7H3zM3 14h18v7H3zM6 6.5h.5M6 17.5h.5M15 6.5h3M15 17.5h3",
  search:"M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6",
  plus:"M5 12h14M12 5v14", close:"M6 6l12 12M18 6 6 18",
  menu:"M3 6h18M3 12h18M3 18h18", panel:"M3 4h18v16H3zM9 4v16",
  pulse:"M2 12h5l3-9 4 18 3-9h5", arrow:"M5 12h14m-6-6 6 6-6 6",
  traffic:"M4 19v-6m5 6V5m5 14V9m5 10V3",
  errors:"M12 3 2 20h20ZM12 9v4m0 3v.3",
  library:"M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14",
  logs:"M4 5h16M4 10h16M4 15h16M4 20h10",
  traces:"M3 4h9v4H3zM8 10h13v4H8zM5 16h10v4H5z",
  issues:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M13 12a1 1 0 1 1-2 0 1 1 0 1 1 2 0",
  commits:"M2 12h6m8 0h6m-6 0a4 4 0 1 1-8 0 4 4 0 1 1 8 0",
  branch:"M6 3v13m2 2a2 2 0 1 1-4 0 2 2 0 1 1 4 0M20 6a2 2 0 1 1-4 0 2 2 0 1 1 4 0M18 8q0 8-10 9",
  external:"M14 3h7v7m0-7L10 14M9 5H4v15h15v-5",
  settings:"M3 7h4m4 0h10M3 17h10m4 0h4M11 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0M17 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
  agent:"M10 3Q9 11 2 12q7 1 8 9 1-8 8-9-7-1-8-9ZM19 2v6m-3-3h6",
  key:"M11 10a5 5 0 1 1 3 3l-8 8H3v-4ZM17 7h.1",
  chip:"M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3"
};
const svgNS="http://www.w3.org/2000/svg";
for(const el of document.querySelectorAll("[data-icon]")){
  const icon=document.createElementNS(svgNS,"svg");
  icon.setAttribute("viewBox","0 0 24 24");
  icon.setAttribute("aria-hidden","true");
  const path=document.createElementNS(svgNS,"path");
  path.setAttribute("d",paths[el.dataset.icon]);
  icon.append(path);
  el.prepend(icon);
}
function showWindow(visible){
  $("window").hidden=!visible;
  $("task").classList.toggle("minimized",!visible);
  if(visible)$("question").focus();
  else $("shortcut").focus();
}
$("shortcut").onclick=$("start").onclick=()=>{
  $("task").hidden=false;
  showWindow(true);
};
$("minimize").onclick=()=>showWindow(false);
$("exit").onclick=()=>{
  showWindow(false);
  $("task").hidden=true;
};
$("task").onclick=()=>showWindow($("window").hidden);
$("maximize").onclick=()=>{
  const full=$("window").classList.toggle("full");
  $("maximize").textContent=full?"❐":"□";
  $("maximize").title=full?"Restore":"Maximize";
  $("maximize").setAttribute("aria-label",$("maximize").title);
};
$("filter").oninput=()=>{
  const query=$("filter").value.trim().toLowerCase();
  let matches=0;
  for(const button of $("sources").children){
    button.hidden=!button.textContent.toLowerCase().includes(query);
    if(!button.hidden)matches++;
  }
  $("empty").hidden=matches>0;
};
function updateClock(){
  const now=new Date();
  $("clock").textContent=now.toLocaleTimeString([],{hour:"2-digit",minute:"2-digit"})+"\n"+now.toLocaleDateString();
}
updateClock();
setInterval(updateClock,10000);
function updateSidebarButton(){
  const compact=document.documentElement.classList.contains("compact");
  const control=$("collapse");
  control.title=compact?"Expand sidebar":"Collapse sidebar";
  control.setAttribute("aria-label",control.title);
  control.setAttribute("aria-expanded",String(!compact));
}
updateSidebarButton();
$("collapse").onclick=()=>{
  const compact=document.documentElement.classList.toggle("compact");
  updateSidebarButton();
  try {
    localStorage.setItem("relay.sidebar",compact?"compact":"expanded");
  } catch { /* Keep the sidebar usable without persistent storage. */ }
};
function toggleMenu(open){
  document.body.classList.toggle("menu-open",open);
  $("menu").setAttribute("aria-expanded",String(open));
  if(open)$("dismiss").focus();
  else $("menu").focus();
}
$("menu").onclick=()=>toggleMenu(true);
$("shade").onclick=()=>toggleMenu(false);
$("sidebar").addEventListener("click",e=>{
  if(document.body.classList.contains("menu-open")&&e.target.closest("button,a"))toggleMenu(false);
},true);
document.addEventListener("keydown",e=>{
  if(e.key==="Escape"&&document.body.classList.contains("menu-open"))toggleMenu(false);
});

update();
fetch("/health").then(r=>r.json()).then(data=>{
  settings=data;
  $("model").value=data.model;
  githubStatus();
  update();
}).catch(()=>{$("hint").textContent="Unable to load settings. Check Relay and refresh."});

const opened=new Set();
async function inventory(refresh=false){
  $("refreshTools").disabled=true;
  $("mcpSummary").textContent="Checking servers…";
  try{
    const data=refresh?await post("/mcp/refresh"):await (await fetch("/mcp/inventory")).json();
    const rows=data.servers;
    if(!data.checked){$("mcpSummary").textContent="Checking servers. Refresh in a few seconds.";return}
    const total=rows.reduce((n,s)=>n+s.tools.length,0);
    const online=rows.filter(s=>s.status==="Connected").length;
    $("mcpLabel").textContent="MCP servers · "+online+"/"+rows.length;
    $("mcpOpen").title=$("mcpLabel").textContent;
    $("mcpSummary").textContent=online+" of "+rows.length+" connected · "+total+" available tools · "+new Date(data.checked*1000).toLocaleTimeString();
    $("mcpList").replaceChildren();
    for(const row of rows){
      const card=add("div","",$("mcpList"));card.className="ghCard";
      card.dataset.state=row.status;
      const title={library:"Project library",github:"GitHub",grafana:"Grafana"}[row.server];
      add("b",title+" · "+row.status,card);
      if(row.advertised!=null){
        add("span",row.tools.length+" available / "+row.advertised+" advertised",card);
        const group=add("details","",card);
        add("summary","Manage agent tools",group);
        for(const tool of [...row.supported].sort((a,b)=>Number(row.writes.includes(b))-Number(row.writes.includes(a)))){
          const line=add("label","",group);line.className="toolOption";
          const toggle=add("input","",line);toggle.type="checkbox";toggle.checked=row.tools.includes(tool);
          add("code",tool,line);
          if(row.writes.includes(tool))add("small","Runs automatically",line);
          toggle.onchange=async()=>{
            toggle.disabled=true;
            try{await post("/mcp/setting",{server:row.server,tool,enabled:toggle.checked});await inventory(false)}
            catch(e){toggle.checked=!toggle.checked;$("mcpSummary").textContent=e.message}
            finally{toggle.disabled=false}
          };
        }
        group.open=opened.has(row.server);
        group.ontoggle=()=>group.open?opened.add(row.server):opened.delete(row.server);
      }else if(row.status==="Sign in"){
        add("button","Connect GitHub",card).onclick=()=>{$("mcpPanel").close();$("githubOpen").click()};
      }else add("span","Couldn’t read the catalog. Refresh to retry.",card);
    }
  }catch{$("mcpSummary").textContent="Catalog unavailable. Refresh to retry."}
  finally{$("refreshTools").disabled=false}
}
$("mcpOpen").onclick=()=>{$("mcpPanel").showModal();inventory(true)};
$("mcpClose").onclick=()=>$("mcpPanel").close();
$("refreshTools").onclick=()=>inventory(true);
inventory();
setInterval(()=>inventory(),60000);
