const API="/api";const $=s=>document.querySelector(s);const $$=s=>[...document.querySelectorAll(s)];
let config={};let currentSession=null;let currentRun=null;let selectedToolkit="github";let selectedEvent=0;let githubRepos=[];

async function api(path,opts={}){const r=await fetch(`${API}${path}`,{headers:{"Content-Type":"application/json"},...opts});const t=await r.text();const d=t?JSON.parse(t):{};if(!r.ok)throw new Error(d.detail||`${r.status}: ${t}`);return d;}
async function loadConfig(){config=await api("/config");renderToolkits();}
function navigate(view){$$('.view').forEach(x=>x.classList.remove('active-view'));$(`#${view}-view`).classList.add('active-view');$$('.nav-item').forEach(x=>x.classList.toggle('active',x.dataset.view===view));const titles={overview:'Agent control plane',toolkits:'Toolkits & tools',activity:'Activity stream',payload:'Payload inspector'};$('#page-title').textContent=titles[view]||'Agent control plane';if(view==='toolkits')renderToolkits();if(view==='activity')renderActivity();if(view==='payload')renderPayload();}
function bindNavigation(){$$('.nav-item').forEach(b=>b.addEventListener('click',()=>navigate(b.dataset.view)));$$('[data-view-target]').forEach(b=>b.addEventListener('click',()=>navigate(b.dataset.viewTarget)));}
function bindClick(selector,handler){const node=$(selector);if(node)node.addEventListener('click',handler);}
function bindChange(selector,handler){const node=$(selector);if(node)node.addEventListener('change',handler);}
function renderToolkits(){const list=$('#toolkit-list');list.innerHTML=Object.entries(toolkits).map(([key,t])=>`<div class="toolkit-item ${key===selectedToolkit?'selected':''}" data-toolkit="${key}"><strong>${t.icon||'◆'}&nbsp;&nbsp; ${t.label}</strong><span>${t.tools.length} tools</span></div>`).join('');$$('[data-toolkit]').forEach(x=>x.onclick=()=>{selectedToolkit=x.dataset.toolkit;$('#toolkit-select').value=selectedToolkit;renderToolkits();});const t=toolkits[selectedToolkit];$('#tool-detail').innerHTML=`<h3>${t.icon} ${t.label}</h3><p>${t.description}</p><div class="eyebrow">AVAILABLE CAPABILITIES</div>${t.tools.map(x=>`<div class="tool-card" data-tool="${x[0]}"><div><strong>${x[0]}</strong><small>${x[1]}</small></div><span class="risk ${x[2]}">${x[2]} risk</span></div>`).join('')}`;}

async function createSession(){
  const userId=$('#user-id').value.trim();const toolkit=$('#toolkit-select').value;
  if(!userId){alert('Enter a Composio user ID');return;}
  if(currentSession&&currentSession.user_id===userId&&currentSession.toolkit===toolkit){setStatus(`Session ${currentSession.session_id} already active`);return;}
  const button=$('#create-session-btn');if(button)button.disabled=true;
  setStatus('Creating session...');
  try{
    currentSession=await api("/sessions",{method:"POST",body:JSON.stringify({user_id:userId,toolkit})});
    selectedToolkit=toolkit;
    $('#run-id').textContent=currentSession.session_id;
    $('#run-label').textContent=`${toolkits[toolkit].label} · ready`;
    $('#workflow-state').textContent='Session created';
    $('#workflow-sub').textContent=`session ${currentSession.session_id}`;
    updateEnvPill(true);setStatus(`Session ${currentSession.session_id} created`);
  }catch(e){setStatus(e.message,true);}finally{if(button)button.disabled=false;}
}
async function checkConnection(){
  if(!currentSession){alert('Create a session first');return;}
  setStatus('Checking connection...');
  try{
    const res=await api(`/sessions/${currentSession.session_id}/connection`);
    const ok=!!res.connected;
    updateEnvPill(ok);
    if(!ok){setStatus(`Not connected: ${res.message}`);renderConnectLink(res.message);}
    else{setStatus('Toolkit connected');$('#workflow-state').textContent='Connected';}
  }catch(e){setStatus(e.message,true);}
}
async function runWorkflow(){
  if(!currentSession){await createSession();if(!currentSession)return;}
  const prompt=$('#prompt-input').value.trim();if(!prompt)return;
  setStatus('Running workflow...');
  try{
    currentRun=await api("/run",{method:"POST",body:JSON.stringify({session_id:currentSession.session_id,prompt})});
    renderRun();
    navigate('overview');
  }catch(e){setStatus(e.message,true);}
}
function renderRun(){
  if(!currentRun)return;
  const messages=currentRun.messages||[];
  const lastMsg=messages[messages.length-1];
  const finalText=(lastMsg&&lastMsg.role==='AI'?lastMsg.content:'')||'';
  const connectMatch=finalText.match(/\[Connect ([^\]]+)\]\(([^)]+)\)/);
  $('#workflow-state').textContent=connectMatch?'Auth needed':(finalText?'Completed':'No response');
  $('#workflow-sub').textContent=connectMatch?'Complete OAuth in the link below':(finalText.slice(0,80)||'Run finished');
  $('#event-count').textContent=currentRun.event_count||0;
  $('#span-count').textContent=(currentRun.messages||[]).filter(m=>(m.tool_calls||[]).length).length;
  $('#verdict').textContent='ALLOW';$('#verdict-sub').textContent='Governance evaluated';
  $('#run-id').textContent=currentRun.session_id;
  const tk=currentRun.toolkit||selectedToolkit;
  $('#run-label').textContent=`${toolkits[tk]?.label||tk} · ${$('#prompt-input').value}`;
  renderTree();
  renderActivity();
  renderPayload();
  if(connectMatch)renderConnectLink(finalText);
  else setStatus('Workflow completed');
}
function renderConnectLink(text){
  const m=text.match(/\[Connect ([^\]]+)\]\(([^)]+)\)/);
  if(!m)return;
  $('#tree').insertAdjacentHTML('afterbegin',`<div class="tree-node completed"><span class="node-badge">AUTH</span><div class="node-title">Connection required</div><div class="node-meta">Open this link in your browser, then run again.</div><a class="span-pill" href="${m[2]}" target="_blank" rel="noopener">Connect ${m[1]} → ${m[2].slice(0,40)}...</a></div>`);
}
function setStatus(msg,err=false){const el=$('#workflow-sub');if(el)el.textContent=msg;const chip=$('.status-chip');if(chip){chip.style.color=err?'#c45a4a':'';chip.textContent=err?`! ${msg}`:msg.slice(0,50);}}
function updateEnvPill(connected){const pill=$('.env-pill i');if(pill){pill.classList.toggle('off',!connected);}}
function renderTree(){
  const tree=$('#tree');
  if(!currentRun||!currentRun.audit){tree.innerHTML='<div class="empty-state"><div class="empty-icon">⌁</div><strong>Run a workflow to populate the trace</strong><span>Every lifecycle event and span will appear here.</span></div>';return;}
  const events=currentRun.audit;
  tree.innerHTML=events.map((e,i)=>`<div class="tree-node completed" data-event="${i}"><span class="node-badge">${e.event_type}</span><div class="node-title">${e.stage}</div><div class="node-meta">tool: ${e.tool_slug||'-'}</div>${e.metadata&&e.metadata.spans?`<span class="span-pill">✦ ${e.metadata.spans.length} span(s)</span>`:''}<div class="node-meta">intent: ${e.intent||'-'}</div></div>`).join('');
  $$('.tree-node').forEach(n=>n.onclick=()=>{selectedEvent=Number(n.dataset.event);navigate('payload');});
}
function renderActivity(){const box=$('#activity-list');if(!currentRun||!currentRun.audit){box.innerHTML='<div class="empty-state">Run a workflow first.</div>';return;}box.innerHTML=currentRun.audit.map(e=>`<div class="activity-item"><div class="activity-icon">${(e.metadata&&e.metadata.spans)?'✦':'◌'}</div><div><strong>${e.event_type}</strong><p>${e.stage} · ${e.tool_slug||'workspace'} · risk ${e.risk||'-'}<br /><span class="mono">activity: ${e.activity_id||'-'}</span></p></div><span class="time">${e.timestamp?new Date(e.timestamp).toLocaleTimeString():'-'}</span></div>`).join('');}
function renderPayload(){const list=$('#payload-events');if(!currentRun||!currentRun.audit){list.innerHTML='<div class="empty-state">No events yet.</div>';$('#payload-json').textContent='Select an event';return;}list.innerHTML=currentRun.audit.map((e,i)=>`<div class="payload-event ${i===selectedEvent?'selected':''}" data-event="${i}"><strong>${e.event_type}</strong><span>${e.stage} · ${e.tool_slug||'-'}</span></div>`).join('');$$('[data-event]').forEach(x=>x.onclick=()=>{selectedEvent=Number(x.dataset.event);renderPayload();});$('#payload-json').textContent=JSON.stringify(currentRun.audit[selectedEvent],null,2);}

const toolkits={github:{label:'GitHub',icon:'◉',description:'Repositories, issues, pull requests, and collaboration.',tools:[['GITHUB_LIST_REPOSITORIES_FOR_THE_AUTHENTICATED_USER','List authenticated repositories','low'],['GITHUB_GET_THE_AUTHENTICATED_USER','Get signed-in identity','low'],['GITHUB_CREATE_AN_ISSUE','Create an issue','medium'],['GITHUB_UPDATE_A_PULL_REQUEST','Update a pull request','high']]},gmail:{label:'Gmail',icon:'✉',description:'Email retrieval and draft creation with connection-scoped access.',tools:[['GMAIL_FETCH_EMAILS','Fetch emails','low'],['GMAIL_CREATE_EMAIL_DRAFT','Create email draft','medium']]},slack:{label:'Slack',icon:'#',description:'Channels, messages, threads, and workspace operations.',tools:[['SLACK_LIST_ALL_CHANNELS','List channels','low'],['SLACK_SEND_MESSAGE','Send a message','high']]},notion:{label:'Notion',icon:'N',description:'Pages, databases, and workspace content.',tools:[['NOTION_SEARCH_NOTION','Search Notion','low'],['NOTION_CREATE_PAGE','Create a page','medium']]},googlesheets:{label:'Google Sheets',icon:'▦',description:'Read and update spreadsheet data.',tools:[['GOOGLESHEETS_GET_SPREADSHEET_INFO','Get spreadsheet info','low'],['GOOGLESHEETS_BATCH_UPDATE','Update spreadsheet','high']]},jira:{label:'Jira',icon:'◆',description:'Issues, projects, and team workflows.',tools:[['JIRA_SEARCH_ISSUES','Search issues','low'],['JIRA_CREATE_ISSUE','Create issue','medium']]}};

function selectTool(toolSlug){const tool=toolkits[selectedToolkit].tools.find(x=>x[0]===toolSlug);if(!tool)return;$('#prompt-input').value=`Use ${toolSlug} to fulfill my request.`;$$('[data-tool]').forEach(x=>x.classList.toggle('selected',x.dataset.tool===toolSlug));if(['GITHUB_LIST_REPOSITORIES_FOR_THE_AUTHENTICATED_USER','GITHUB_GET_THE_AUTHENTICATED_USER','GMAIL_FETCH_EMAILS','SLACK_LIST_ALL_CHANNELS'].includes(toolSlug)){executeSelectedTool(toolSlug);}else{renderToolForm(toolSlug);}}
function repoOptions(){return githubRepos.map(repo=>`<option value="${repo.full_name||repo.name}">${repo.full_name||repo.name}</option>`).join('');}
function renderToolForm(toolSlug){let form;if(toolSlug==='GITHUB_CREATE_AN_ISSUE')form=`<form class="tool-form" data-tool-form="${toolSlug}"><label>Repository<select name="repo" required>${repoOptions()||'<option value="">Load repositories first</option>'}</select></label><label>Issue title<input name="title" required placeholder="Describe the issue" /></label><label>Issue description<textarea name="body" rows="4" placeholder="Explain the problem or request"></textarea></label><button class="primary-btn" type="submit">Create governed issue →</button></form>`;else if(toolSlug==='GITHUB_UPDATE_A_PULL_REQUEST')form=`<form class="tool-form" data-tool-form="${toolSlug}"><label>Repository<select name="repo" required>${repoOptions()||'<option value="">Load repositories first</option>'}</select></label><label>Pull request number<input name="pull_number" type="number" required placeholder="e.g. 12" /></label><label>Title<input name="title" placeholder="Updated pull request title" /></label><label>Description<textarea name="body" rows="4" placeholder="Updated pull request description"></textarea></label><label>State<select name="state"><option value="open">Open</option><option value="closed">Closed</option></select></label><button class="primary-btn" type="submit">Update governed pull request →</button></form>`;else if(toolSlug==='GMAIL_CREATE_EMAIL_DRAFT')form=`<form class="tool-form" data-tool-form="${toolSlug}"><label>Recipient email<input name="recipient_email" type="email" required placeholder="recipient@example.com" /></label><label>Subject<input name="subject" required placeholder="Email subject" /></label><label>Message<textarea name="body" rows="6" required placeholder="Write your draft message"></textarea></label><button class="primary-btn" type="submit">Create governed Gmail draft →</button></form>`;else if(toolSlug==='SLACK_SEND_MESSAGE')form=`<form class="tool-form" data-tool-form="${toolSlug}"><label>Channel ID<input name="channel" required placeholder="e.g. C0123456789" /></label><label>Message<textarea name="markdown_text" rows="5" required placeholder="Write your Slack message"></textarea></label><button class="primary-btn" type="submit">Send governed Slack message →</button></form>`;else return;$('#tool-detail').insertAdjacentHTML('beforeend',form);const node=$(`[data-tool-form="${toolSlug}"]`);node?.addEventListener('submit',event=>{event.preventDefault();const data=Object.fromEntries(new FormData(node));let args;if(toolSlug==='GITHUB_CREATE_AN_ISSUE'||toolSlug==='GITHUB_UPDATE_A_PULL_REQUEST'){const [owner,repo]=String(data.repo||'').split('/');args=toolSlug==='GITHUB_CREATE_AN_ISSUE'?{owner,repo,title:data.title,body:data.body||''}:{owner,repo,pull_number:Number(data.pull_number),title:data.title||undefined,body:data.body||undefined,state:data.state};}else args={recipient_email:data.recipient_email,subject:data.subject,body:data.body};executeSelectedTool(toolSlug,args);});setStatus('Enter the tool arguments, then submit for governed execution.');}
async function executeSelectedTool(toolSlug,arguments_={}){if(currentSession&&currentSession.toolkit!==selectedToolkit)currentSession=null;if(!currentSession){await createSession();if(!currentSession)return;}setStatus(`Executing ${toolSlug}...`);try{currentRun=await api('/tools/execute',{method:'POST',body:JSON.stringify({session_id:currentSession.session_id,tool_slug:toolSlug,arguments:arguments_})});if(currentRun&&currentRun.connection_pending&&currentRun.redirect_url){$('#tree').innerHTML=`<div style="padding:24px;background:#fff;border:2px solid var(--blue);border-radius:12px;margin-bottom:16px"><div style="font-size:16px;font-weight:700;margin-bottom:12px">${currentRun.toolkit} connection required</div><div style="font-size:13px;color:var(--muted);margin-bottom:16px">Click the button below to authorize ${currentRun.toolkit}, then come back and retry the tool.</div><a href="${currentRun.redirect_url}" target="_blank" rel="noopener" style="display:inline-block;padding:12px 24px;background:var(--blue);color:#fff;border-radius:8px;font-weight:700;font-size:14px;text-decoration:none">Connect ${currentRun.toolkit} →</a></div>`;$('#workflow-state').textContent='Pending';$('#workflow-sub').textContent=`${currentRun.toolkit} connection required`;setStatus(`Click here to connect ${currentRun.toolkit}: ${currentRun.redirect_url}`);navigate('overview');return;}renderDirectToolResult();navigate('overview');}catch(e){setStatus(e.message,true);}}
function renderDirectToolResult(){if(!currentRun)return;const output=currentRun.output;const outputText=typeof output==='string'?output:JSON.stringify(output,null,2);currentRun.messages=[{role:'AI',content:outputText,tool_calls:[{name:currentRun.tool_slug,args:currentRun.arguments||{}}]}];$('#workflow-state').textContent='Completed';$('#workflow-sub').textContent=`${currentRun.tool_slug} completed`;$('#event-count').textContent=currentRun.event_count||0;$('#span-count').textContent=(currentRun.audit||[]).filter(e=>e.metadata&&e.metadata.spans).reduce((n,e)=>n+e.metadata.spans.length,0);$('#verdict').textContent='ALLOW';$('#verdict-sub').textContent='Governance evaluated';$('#run-id').textContent=currentRun.session_id;$('#run-label').textContent=`${toolkits[selectedToolkit]?.label||selectedToolkit} · ${currentRun.tool_slug}`;renderTree();if(currentRun.tool_slug==='GITHUB_LIST_REPOSITORIES_FOR_THE_AUTHENTICATED_USER')renderRepositories(output);if(currentRun.tool_slug==='GITHUB_GET_THE_AUTHENTICATED_USER')renderIdentity(output);if(currentRun.tool_slug==='GMAIL_FETCH_EMAILS')renderEmails(output);if(currentRun.tool_slug==='SLACK_LIST_ALL_CHANNELS')renderSlackChannels(output);renderActivity();renderPayload();setStatus('Tool execution completed');}
function renderRepositories(output){const repos=output?.repositories||output?.data?.repositories||[];if(!Array.isArray(repos)||!repos.length)return;githubRepos=repos;const items=repos.map(repo=>`<div class="node-meta"><strong>${repo.name||repo.full_name||'Repository'}</strong>${repo.language?` · ${repo.language}`:''}${repo.html_url?` · <a href="${repo.html_url}" target="_blank" rel="noopener">View on GitHub</a>`:''}</div>`).join('');$('#tree').insertAdjacentHTML('afterbegin',`<div class="tree-node completed"><span class="node-badge">${repos.length} REPOS</span><div class="node-title">Authenticated GitHub repositories</div>${items}</div>`);}
function renderIdentity(output){const user=output?.data?.user||output?.user||output?.data||output;if(!user||typeof user!=='object')return;const login=user.login||user.username||user.name;const name=user.name&&user.name!==login?` · ${user.name}`:'';if(!login)return;$('#tree').insertAdjacentHTML('afterbegin',`<div class="tree-node completed"><span class="node-badge">GITHUB USER</span><div class="node-title">Authenticated GitHub account</div><div class="node-meta"><strong>@${login}</strong>${name}${user.html_url?` · <a href="${user.html_url}" target="_blank" rel="noopener">View profile</a>`:''}</div></div>`);}
function renderEmails(output){const emails=output?.emails||output?.messages||output?.data?.emails||output?.data?.messages||[];if(!Array.isArray(emails)||!emails.length)return;const items=emails.slice(0,25).map(email=>`<div class="node-meta"><strong>${email.subject||email.snippet||'Email'}</strong>${email.from?` · ${email.from}`:''}${email.date?` · ${email.date}`:''}</div>`).join('');$('#tree').insertAdjacentHTML('afterbegin',`<div class="tree-node completed"><span class="node-badge">${emails.length} EMAILS</span><div class="node-title">Fetched Gmail messages</div>${items}</div>`);}
function renderSlackChannels(output){const channels=output?.channels||output?.data?.channels||output?.data?.response?.channels||output?.response?.channels||[];const count=Array.isArray(channels)?channels.length:0;const items=count?channels.slice(0,50).map(ch=>`<div class="node-meta"><strong>#${ch.name||ch.id||'channel'}</strong>${ch.is_private?' · private':''}${ch.num_members!=null?` · ${ch.num_members} members`:''}</div>`).join(''):'<div class="node-meta">No channels found in this workspace.</div>';$('#tree').insertAdjacentHTML('afterbegin',`<div class="tree-node completed"><span class="node-badge">${count} CHANNELS</span><div class="node-title">Slack channels</div>${items}</div>`);}

function bindControls(){document.addEventListener('click',event=>{const card=event.target.closest('[data-tool]');if(card)selectTool(card.dataset.tool);});bindClick('#create-session-btn',createSession);bindClick('#check-connection-btn',checkConnection);bindClick('#run-btn',runWorkflow);bindClick('#activity-run',()=>{navigate('overview');runWorkflow();});bindClick('#copy-payload',()=>navigator.clipboard?.writeText($('#payload-json').textContent));bindClick('#reset-btn',()=>{currentSession=null;currentRun=null;$('#run-id').textContent='-';$('#run-label').textContent='No run selected';$('#workflow-state').textContent='Ready';$('#workflow-sub').textContent='Waiting for a run';$('#event-count').textContent='0';$('#span-count').textContent='0';$('#verdict').textContent='-';$('#verdict-sub').textContent='No decision yet';$('#tree').innerHTML='<div class="empty-state"><div class="empty-icon">⌁</div><strong>Run a workflow to populate the trace</strong><span>Every lifecycle event and span will appear here.</span></div>';updateEnvPill(false);setStatus('Reset');});bindChange('#toolkit-select',e=>{selectedToolkit=e.target.value;renderToolkits();});}

async function init(){bindNavigation();bindControls();try{await loadConfig();renderToolkits();}catch(err){console.error('Config load failed',err);setStatus(err.message||'Unable to load config',true);}}

if(document.readyState==='loading'){document.addEventListener('DOMContentLoaded',init);}else{init();}
