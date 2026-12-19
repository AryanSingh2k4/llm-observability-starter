let gh={}, flow=null, timer, expiry;
function message(text,failed=false){
  $("ghMessage").textContent=text;
  $("ghMessage").classList.toggle("error",failed);
}
function renderGithub(data){
  gh=data;
  settings.github=gh.connected;
  settings.repo=gh.repo;
  $("githubLabel").textContent=gh.connected?"GitHub · "+(gh.login||"Configured"):"Connect GitHub";
  $("githubOpen").title=$("githubLabel").textContent+" · "+gh.repo;
  $("githubOpen").classList.toggle("linked",gh.connected);
  $("ghIdentity").textContent=gh.connected?(gh.login?"Connected as @"+gh.login:"Configured by server"):"Public access only";
  $("ghProject").textContent=gh.repo;
  $("ghRepo").value=gh.repo;
  $("ghClient").value=gh.client_id||"";
  $("ghGuide").open=!gh.client_id;
  $("ghConnected").hidden=!gh.connected;
  $("ghRemove").hidden=gh.managed;
  $("ghSetup").hidden=gh.connected||!!flow;
  $("ghWaiting").hidden=!flow;
  message(gh.managed?"Remove GITHUB_TOKEN from the server configuration to disconnect.":gh.connected?"":"Public lookups use the project library until you connect.");
}
async function githubStatus(){
  try{
    const response=await fetch("/github/status");
    if(!response.ok)throw Error();
    renderGithub(await response.json());
  }catch{message("Unable to load GitHub settings. Reopen to retry.",true)}
}
$("githubOpen").onclick=$("githubSettings").onclick=()=>{
  $("config").close();
  $("ghDialog").showModal();
  githubStatus();
};
$("ghClose").onclick=()=>$("ghDialog").close();
function clearFlow(){
  clearTimeout(timer);clearInterval(expiry);
  flow=null;
  $("ghCode").textContent="";
  $("ghWaiting").hidden=true;
  $("ghSetup").hidden=!!gh.connected;
}
async function cancelFlow(){
  const id=flow;
  clearFlow();
  if(id){
    try{await post("/github/cancel",{},{"X-Relay-Flow":id})}catch{}
    await githubStatus();
  }
}
$("ghDialog").onclose=()=>{$("ghToken").value="";cancelFlow()};
$("ghCancel").onclick=cancelFlow;
function chooseGitHubMethod(device){
  $("ghDevice").hidden=!device;
  $("ghTokenBox").hidden=device;
  $("ghOAuth").setAttribute("aria-pressed",device);
  $("ghPAT").setAttribute("aria-pressed",!device);
  $("ghToken").value="";
  message("");
}
$("ghOAuth").onclick=()=>chooseGitHubMethod(true);
$("ghPAT").onclick=()=>chooseGitHubMethod(false);
async function work(task){
  const buttons=["ghSave","ghStart","ghTest","ghRemove","ghOAuth","ghPAT"];
  buttons.forEach(id=>$(id).disabled=true);
  try{await task()}catch(e){message(e.message,true)}
  finally{buttons.forEach(id=>$(id).disabled=false)}
}
function schedule(id,interval){
  timer=setTimeout(async()=>{
    if(flow!==id)return;
    try{
      const result=await post("/github/poll",{},{"X-Relay-Flow":id});
      if(flow!==id)return;
      if(result.interval)return schedule(id,result.interval);
      clearFlow();renderGithub(result);message("Connected. Commits and issues verified.");
    }catch(e){if(flow===id){clearFlow();message(e.message,true)}}
  },interval*1000);
}
$("ghStart").onclick=()=>work(async()=>{
  message("Requesting a sign-in code…");
  const result=await post("/github/start",{},{"X-GitHub-Client":$("ghClient").value.trim(),"X-Relay-Repo":$("ghRepo").value.trim()});
  flow=result.id;
  if(!$("ghDialog").open)return cancelFlow();
  $("ghCode").textContent=result.user_code;
  $("ghWaiting").hidden=false;$("ghSetup").hidden=true;
  message("Waiting for GitHub authorization…");
  const end=Date.now()+result.expires_in*1000;
  function tick(){
    const left=Math.max(0,Math.ceil((end-Date.now())/1000));
    $("ghExpiry").textContent="Code expires in "+Math.floor(left/60)+":"+String(left%60).padStart(2,"0");
  }
  tick();expiry=setInterval(tick,1000);schedule(flow,result.interval);
});
$("ghSave").onclick=()=>work(async()=>{
  message("Verifying identity and MCP permissions…");
  const token=$("ghToken").value.trim();
  $("ghToken").value="";
  renderGithub(await post("/github/token",{},{"X-GitHub-Token":token,"X-Relay-Repo":$("ghRepo").value.trim()}));
  message("Connected. Commits and issues verified.");
});
$("ghTest").onclick=()=>work(async()=>{
  message("Checking GitHub MCP…");
  const result=await post("/github/test");
  message("Verified read access to commits and issues as @"+result.login+".");
});
$("ghRemove").onclick=()=>work(async()=>{
  renderGithub(await post("/github/disconnect"));
  message("Saved credential removed from Relay.");
});
