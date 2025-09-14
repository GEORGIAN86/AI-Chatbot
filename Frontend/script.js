// script.js
// If FastAPI mounts API under /api (recommended), keep this:
const API_BASE = window.location.origin + "/api";

const $ = (s) => document.querySelector(s);

const repoForm     = $("#repoForm");
const repoUrlEl    = $("#repo_url");
const orgNameEl    = $("#org_name");
const apiTokenEl   = $("#api_token");
const fileInputEl  = $("#fileInput");
const fileChipsEl  = $("#fileChips");
const analyzeBtn   = $("#analyzeBtn");
const statusEl     = $("#status");
const chatMessages = $("#chatMessages");
const chatInput    = $("#chatInput");
const sendChatBtn  = $("#sendChatBtn");

function appendBubble(text){const d=document.createElement("div");d.className="bubble";d.textContent=text;chatMessages.appendChild(d);chatMessages.scrollTop=chatMessages.scrollHeight;}
function listFiles(fs){fileChipsEl.innerHTML="";if(!fs||!fs.length)return;[...fs].forEach(f=>{const s=document.createElement("span");s.className="file-chip";s.textContent=`${f.name} (${Math.max(1,Math.round(f.size/1024))} KB)`;fileChipsEl.appendChild(s);});}
function canAnalyze(){return repoUrlEl.value.trim()&&orgNameEl.value.trim()&&apiTokenEl.value.trim()&&fileInputEl.files.length>0;}
function updateAnalyzeState(){analyzeBtn.disabled=!canAnalyze();}
function yq(s){return String(s??"").replace(/\\/g,"\\\\").replace(/"/g,'\\"');}
function generateConfigYaml({orgName,gitToken,apiBaseUrl="",pollingInterval=300,debugMode=false,localMode=false,reposPath="test_repos",modelName="gpt-3.5-turbo",openaiKey=""}={}) {
  return `# Configuration for the Code Review Agent System

git:
  api_token: "${yq(gitToken)}"
  api_base_url: "${yq(apiBaseUrl)}"
  org: "${yq(orgName)}"

general:
  polling_interval: ${Number(pollingInterval)||300}
  debug_mode: ${Boolean(debugMode)}
  local_mode: ${Boolean(localMode)}

local:
  repos_path: "${yq(reposPath)}"

model:
  name: "${yq(modelName)}"
  api_token: "${yq(openaiKey)}"
`;
}

async function saveConfigYamlToServer(yamlText,{relDir=null,filename="config.yaml"}={}) {
  const res = await fetch(`${API_BASE}/save-config`,{
    method:"POST",
    headers:{"Content-Type":"application/json"},
    body:JSON.stringify({yaml_text:yamlText,rel_dir:relDir,filename})
  });
  if(!res.ok){throw new Error(await res.text().catch(()=>`HTTP ${res.status}`));}
  const data = await res.json();
  if(!data?.saved_to){throw new Error("Unexpected server response");}
  return data.saved_to;
}

fileInputEl.addEventListener("change",()=>{listFiles(fileInputEl.files);updateAnalyzeState();});
[repoUrlEl,orgNameEl,apiTokenEl].forEach(el=>el.addEventListener("input",updateAnalyzeState));

repoForm.addEventListener("submit",(e)=>{
  e.preventDefault();
  if(!repoUrlEl.value.trim()||!orgNameEl.value.trim()||!apiTokenEl.value.trim()){
    statusEl.textContent="Please fill in all required fields.";return;
  }
  appendBubble(`Settings saved for ${orgNameEl.value.trim()} → ${repoUrlEl.value.trim()}`);
  statusEl.textContent="Settings saved (demo).";
});

analyzeBtn.addEventListener("click", async () => {
  if (!canAnalyze()) {
    statusEl.textContent = "Add files and fill all fields before analyzing.";
    return;
  }

  statusEl.textContent = "Analyzing…";
  analyzeBtn.disabled = true;

  try {
    const filesArray = [...fileInputEl.files];
    const fileNames = filesArray.map(f => f.name).join(", ");

    appendBubble(`Analyzing files: ${fileNames}\nRepo: ${repoUrlEl.value.trim()}\nOrg: ${orgNameEl.value.trim()}`);

    // Generate YAML config
    const yamlText = generateConfigYaml({
      orgName: orgNameEl.value.trim(),
      gitToken: apiTokenEl.value,
      apiBaseUrl: "",
      pollingInterval: 300,
      debugMode: false,
      localMode: false,
      reposPath: "test_repos",
      modelName: "gpt-3.5-turbo",
      openaiKey: ""
    });

    // Save config on the server
    const savedPath = await saveConfigYamlToServer(yamlText);
    appendBubble(`config.yaml saved on server: ${savedPath}`);

    // Now call the backend to actually run the analysis
    const analysisRes = await fetch(`${API_BASE}/run-analysis`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ config_path: savedPath })
    });

    if (!analysisRes.ok) {
      throw new Error(await analysisRes.text().catch(() => `HTTP ${analysisRes.status}`));
    }

    const analysisData = await analysisRes.json();

    // Display the results in chat box
    appendBubble(`Analysis Result:\n${JSON.stringify(analysisData, null, 2)}`);
    statusEl.textContent = "Analysis complete.";

  } catch (err) {
    console.error("ANALYSIS ERROR:", err);
    statusEl.textContent = "Analysis failed. Check console/backend.";
  } finally {
    analyzeBtn.disabled = !canAnalyze();
  }
});


function sendChat(){
  const msg=chatInput.value.trim(); if(!msg)return;
  appendBubble(`You: ${msg}`); chatInput.value="";
  setTimeout(()=>appendBubble("Bot: (demo) I received your message."),300);
}
sendChatBtn.addEventListener("click",sendChat);
chatInput.addEventListener("keydown",e=>{if(e.key==="Enter"&&!e.shiftKey){e.preventDefault();sendChat();}});
updateAnalyzeState();

// Optional: quick health check in console so you know the API_BASE is correct
fetch(`${API_BASE}/health`).then(r=>r.json()).then(j=>console.log("API health:",j)).catch(e=>console.warn("API health failed:",e));
