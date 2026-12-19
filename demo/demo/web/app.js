const $ = id => document.getElementById(id);
const actions = {library:"Search guides",traffic:"Request volume",errors:"HTTP errors",logs:"Recent logs",traces:"Recent traces",issues:"GitHub issues",commits:"GitHub commits"};
let settings={}, busy=false;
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
  $("connect").textContent=connected()?"Model settings":"Connect OpenAI";
  $("modelLine").textContent=$("model").value+" · "+(connected()?"Enter to send · Shift + Enter for a new line":"Connect a key for AI answers or inspect a source directly.");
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
  steps.forEach((step,i)=>add("div",(i+1)+". "+step.server+" / "+step.tool+" · "+step.action+" · "+step.ms+" ms · "+step.status,path));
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
  $("send").disabled=true;
  document.body.classList.add("active");
  $("output").replaceChildren();
  add("h2",source?actions[source]:"Investigating…");
  try{
    const path=source?"/inspect/"+source:"/"+$("mode").value;
    const result=await post(path,{question:q||"Recent activity",model:$("model").value,embedding:$("embed").value,prompt_version:$("version").value});
    if(source)showSource(source,result);else showAnswer(result);
  }catch(e){$("output").replaceChildren();add("p",e.message).className="error"}
  finally{busy=false;$("send").disabled=false}
}
for(const [id,label] of Object.entries(actions))add("button",label,$("sources")).onclick=()=>run(id);
document.querySelectorAll("[data-q]").forEach(el=>el.onclick=()=>{
  $("question").value=el.dataset.q;
  $("mode").value=el.dataset.mode;
  $("question").focus();
});
$("composer").onsubmit=e=>{e.preventDefault();run()};
$("question").onkeydown=e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();$("composer").requestSubmit()}};
$("new").onclick=()=>{
  if(busy)return;
  $("output").replaceChildren();
  $("question").value="";
  $("question").placeholder="Ask a question about your application…";
  document.body.classList.remove("active");
  $("question").focus();
};
fetch("/health").then(r=>r.json()).then(data=>{
  settings=data;
  $("model").value=data.model;
  githubStatus();
  update();
});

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
    $("mcpOpen").textContent="MCP servers · "+online+"/"+rows.length;
    $("mcpSummary").textContent=online+" of "+rows.length+" connected · "+total+" available tools · "+new Date(data.checked*1000).toLocaleTimeString();
    $("mcpList").replaceChildren();
    for(const row of rows){
      const card=add("div","",$("mcpList"));card.className="ghCard";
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
