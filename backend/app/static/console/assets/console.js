"use strict";
const uiLabels = {
  "No data":"暂无数据",Goals:"目标",Runs:"运行",Run:"运行",Goal:"目标",Record:"记录",Type:"类型",Phase:"阶段",By:"创建者",Deps:"依赖",Sources:"来源",Content:"内容",Packets:"上下文包",Packet:"上下文包",
  "Pending approvals":"待审批","Verified skills":"已验证技能","Eval suite runs":"评估套件运行","Regression failures":"回归失败",Tools:"工具",Tool:"工具","Last activity":"最近活动",none:"无",
  Capability:"能力",Status:"状态",Description:"说明",Iteration:"轮次",Updated:"更新时间",Strategy:"策略",Tokens:"词元数",Warnings:"警告",Created:"创建时间",Approval:"审批",Action:"动作",Request:"请求",
  Skill:"技能",Name:"名称",Version:"版本","Eval cases":"评估用例",Permission:"权限","Side effect":"外部影响",Callers:"调用方",Audit:"审计",yes:"是",no:"否",
  Suites:"评估套件","Suite runs":"套件运行","Failed suite runs":"套件运行失败",Regressions:"回归","Model comparisons":"模型对比","Context comparisons":"上下文对比","Last eval activity":"最近评估活动","Score / Count":"分数 / 数量",
  "Latest score":"最新分数","Evidence coverage":"证据覆盖率","Citation coverage":"引用覆盖率","Token usage":"词元用量","n/a":"未评估",
  implemented:"已实现",placeholder:"占位能力",planned:"计划中",completed:"已完成",failed:"失败",pending:"等待执行",running:"运行中",paused:"已暂停",cancelled:"已取消",waiting_for_human:"等待人工确认",
  verified:"已验证",draft:"草稿",safe:"安全",restricted:"受限",dangerous:"危险",passed:"通过",approved:"已批准",rejected:"已拒绝",pause:"暂停",resume:"继续",cancel:"取消",retry:"重试",
  observe:"观察",plan:"计划",act:"执行",verify:"验证",record:"记录",decide:"决策",external:"外部",internal:"内部",public:"公开",
  goal:"目标",evidence:"证据",decision:"判断",failure:"失败",retrieval:"检索",verification:"验证",model_invocation:"模型调用",tool_invocation:"工具调用",context:"上下文",trust_audit:"安全审计",approval:"审批",checkpoint:"检查点",system:"系统",agent:"智能体",model:"模型",tool:"工具",user:"用户",runtime:"运行时",
  evidence_first:"证据优先",recency_first:"时效优先",token_budget:"词元预算",failure_recovery:"失败恢复",expired:"已过期",deprecated:"已弃用",degraded:"能力受限",
  "Wenda Kernel":"闻达内核","Wenda World Model":"世界状态","Wenda Runtime":"运行时","Wenda Context":"上下文引擎","Wenda Record":"记录系统","Wenda Evidence":"证据系统","Wenda Trust":"安全治理","Wenda Eval":"评估系统","Wenda Skill Foundry":"技能管理","Wenda Tool & Protocol":"工具与协议","Wenda Compatibility":"兼容层","Wenda Shell":"操作界面","Wenda Shell / Control Plane":"操作界面与控制平面"
};

Object.assign(uiLabels,{
  free:"自主执行",same_evidence:"同证据诊断",verdict:"逐项验收",fail:"未通过",pass:"通过",unknown:"未确定",invalid:"格式不合规",
  request:"模型输入",response:"模型响应",observation:"工具返回",unavailable:"调用不可用",invalid_action:"动作无法解析",tool_fault:"工具异常",round_limit:"步数用尽",
  review:"人工复核",rights:"权限记录",accept:"接受",reject:"拒绝",correct:"已纠正",read_brief:"读取任务说明",run_probe:"读取原始材料",
  unsupported_response_model_not_installed:"本机未安装该模型",unsupported_response_local_model_required:"需要本机模型",unsupported_response_incomplete_inference:"返回不完整",model_not_configured:"未配置模型",
  budget_exhausted:"预算耗尽",timeout:"核验超时",evidence_missing:"证据记录不完整",invalid_response:"响应无法核验",
  queued:"等待执行",interrupted:"已中断",insufficient:"证据不足",conflict:"来源冲突",
  success_criteria_satisfied:"达到验收条件",grounding_failed:"未通过证据核验",max_cost:"预算耗尽",
  max_iterations:"达到轮次上限",model_unavailable:"模型不可用",output_budget_exhausted:"输出预算耗尽",
  calculation_review_required:"计算结果待复核",retrieval_failed:"资料检索失败",
  supported:"有依据",unsupported:"缺少依据",contradicted:"存在矛盾",citation:"引用",keyword:"关键词",hybrid:"混合检索",vector:"向量",
});
const $=id=>document.getElementById(id);
const state={selectedRunId:"", runs:[], runCoverage:"loading", verifications:new Map(), revision:0, ticket:0, busy:false};

function initSidebar(){
  const app=$("console-root"),toggle=$("sidebar-toggle"),media=matchMedia("(max-width:800px)");
  function sync(){
    const open=media.matches&&app.classList.contains("mobile-nav");
    document.querySelector(".workspace").inert=open;
    toggle.setAttribute("aria-expanded",String(media.matches?open:!app.classList.contains("collapsed")));
  }
  function dismiss(){
    if(!app.classList.contains("mobile-nav"))return;
    app.classList.remove("mobile-nav");
    sync();toggle.focus();
  }
  toggle.onclick=()=>{
    app.classList.toggle(media.matches?"mobile-nav":"collapsed");
    sync();
    if(media.matches)$("sidebar-close").focus();
  };
  $("sidebar-close").onclick=dismiss;
  document.querySelector(".scrim").onclick=dismiss;
  $("sidebar").addEventListener("click",e=>{if(e.target.closest("a,[data-page]"))dismiss()});
  document.addEventListener("keydown",e=>{if(e.key==="Escape")dismiss()});
  media.addEventListener("change",()=>{dismiss();sync()});
  sync();
}

function labelTables(root){
  root.querySelectorAll("table").forEach(table=>{
    const labels=Array.from(table.querySelectorAll("thead th"),th=>th.textContent);
    table.querySelectorAll("td").forEach(cell=>{cell.dataset.label=labels[cell.cellIndex]||""});
  });
}

async function api(path, options = {}) {
  const response = await fetch(path,{cache:"no-store",signal:AbortSignal.timeout(15000), ...options});
  if (!response.ok) throw new Error(String(response.status));
  return response.json();
}

function esc(value) {
  return String(value ?? "").replaceAll("&","&amp;").replaceAll("<","&lt;")
    .replaceAll(">","&gt;").replaceAll('"',"&quot;").replaceAll("'","&#39;");
}

function label(value) {return Object.hasOwn(uiLabels,value)?uiLabels[value]:value}
function localTime(value) {
  if (!value) return "无";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString("zh-CN", { hour12: false });
}
function badge(status, name=label(status)){
  const kind=["failed","rejected","dangerous"].includes(status)?"danger"
    :["completed","verified","safe","passed","approved","implemented","supported"].includes(status)?"ok"
    :["running","pending","waiting_for_human","insufficient","paused","restricted","queued","interrupted"].includes(status)?"warn":"";
  return '<span class="pill '+kind+'">'+esc(name)+'</span>';
}
function table(headers, rows, empty = "暂无数据") {
  if(!rows.length)return '<p class="status">'+esc(empty)+'</p>';
  return '<table><thead><tr>'+headers.map(h=>'<th scope="col">'+esc(label(h))+'</th>').join("")+'</tr></thead><tbody>'+rows.join("")+'</tbody></table>';
}
function row(cells, attrs = "") {
  return '<tr '+attrs+'>'+cells.map(item=>'<td>'+item+'</td>').join("")+'</tr>';
}
function metric(name, value) {
  const time = name==="Last activity"||name==="Last eval activity";
  return '<div class="metric'+(time?" time":"")+'"><span>'+esc(label(name))+'</span><strong>'+esc(value==null?"—":time?localTime(value):value)+'</strong></div>';
}
function raw(title, value) {
  return '<details class="trace"><summary>'+esc(title)+'</summary><pre>'+esc(JSON.stringify(value,null,2))+'</pre></details>';
}
function identifier(value){
  return '<span class="identifier">'+esc(value||"—")+'</span>';
}
const info = (key,value)=>'<dt>'+esc(key)+'</dt><dd>'+esc(value??"—")+'</dd>';
function resultLink(book,id){
  const path="/console/knowledge?"+new URLSearchParams({project:book,run:id});
  return '<a class="primary" href="'+esc(path)+'">查看核验结果</a>';
}
const runPanels=["run-timeline","trace-console","record-ledger","evidence-graph","context-inspector"];
function showSection(){
  const target=location.hash.slice(1);
  const panels=[...document.querySelectorAll(".panel")];
  const current=panels.some(el=>el.id===target)?target:"overview";
  panels.forEach(el=>{el.hidden=el.id!==current});
  document.querySelectorAll("#sidebar .subnav a").forEach(link=>{
    if(link.hash==="#"+current)link.setAttribute("aria-current","location");
    else link.removeAttribute("aria-current");
  });
  document.querySelector(".content").scrollTop=0;
  document.title=$(current).querySelector("h2").textContent+" · 系统管理 · 闻达";
}

function requestedRun(){return new URLSearchParams(location.search).get("run")||""}
function runUrl(id,section="run-timeline"){
  const params=new URLSearchParams();
  if(id)params.set("run",id);
  return "/console/system"+(id?"?"+params.toString():"")+"#"+section;
}
function syncRunLinks(){
  for(const key of runPanels){
    $("sidebar").querySelector('a[href$="#'+key+'"]').href=runUrl(state.selectedRunId,key);
  }
  document.querySelectorAll("[data-run]").forEach(link=>{
    const selected=link.dataset.run===state.selectedRunId;
    link.closest("tr").classList.toggle("selected",selected);
    if(selected)link.setAttribute("aria-current","true");else link.removeAttribute("aria-current");
  });
}
function restorePage(){
  showSection();
  const id=requestedRun()||state.selectedRunId||state.runs[0]?.run_id||"";
  if(id!==state.selectedRunId)selectRun(id);
}
document.addEventListener("click",event=>{
  const link=event.target.closest("[data-run],#sidebar .subnav a,a[data-panel]");
  if(!link||event.button!==0||event.metaKey||event.ctrlKey||event.altKey||event.shiftKey)return;
  event.preventDefault();
  if(location.href!==link.href)history.pushState(null,"",link.href);
  restorePage();
  const heading=document.querySelector(".panel:not([hidden]) h2");
  heading.tabIndex=-1;
  heading.focus({preventScroll:true});
});
window.addEventListener("popstate",restorePage);

function setRunMessage(message){
  document.querySelectorAll(".run-context").forEach(el=>el.remove());
  $("selected-run-label").textContent=state.selectedRunId;
  $("run-actions").replaceChildren();
  $("context-quality").replaceChildren();
  for(const id of ["run-summary","trace-detail","record-ledger-table","evidence-graph-canvas","context-packets"]){
    $(id).innerHTML='<p class="status" role="status">'+esc(message)+'</p>';
  }
  $("checkpoint-list").replaceChildren();
}

async function selectRun(id){
  const ticket=++state.ticket;
  state.selectedRunId=id;
  syncRunLinks();
  setRunMessage(id?"正在读取运行记录…":"没有选中的运行");
  if(!id)return;
  try{
    if(!/^[A-Za-z0-9_-]+$/.test(id))throw Error("404");
    const detail=await api("/api/console/runs/"+encodeURIComponent(id));
    if(ticket!==state.ticket)return;
    if(detail.run?.run_id!==id || (detail.trace&&detail.trace.run_id!==id))throw Error("mismatch");
    const book=detail.run.metadata?.verification_book_id;
    if(book){
      const verified=await api("/api/verifications/"+encodeURIComponent(id));
      if(ticket!==state.ticket)return;
      if(verified.run_id!==id||verified.book_id!==book)throw Error("mismatch");
      if(verified.reason==="evidence_missing"){
        setRunMessage(verified.message);
        $("run-actions").innerHTML=resultLink(book,id);
        return;
      }
      detail.verification=verified;
    }
    renderRunDetail(detail);
    for(const panel of runPanels)labelTables($(panel));
  }catch(error){
    if(ticket!==state.ticket)return;
    setRunMessage(error.message==="404"?"未找到这条运行记录。":error.message==="mismatch"?"运行编号不匹配，无法显示详情。":"运行记录暂时无法读取，请刷新重试。");
  }
}

async function loadAll(){
  const revision=++state.revision;
  const issues=[];
  state.runCoverage="loading";
  let overview;
  function updateMetrics(){
    const complete=state.runCoverage==="ready";
    const attention=complete?state.runs.filter(r=>matchesRunFilter("attention",runStatus(r))).length:null;
    $("overview-grid").innerHTML=[
      metric("运行记录",complete?state.runs.length:null),
      metric("需关注",attention),
      metric("Pending approvals",overview?.control_dashboard?.pending_approvals),
      metric("Last activity",overview?.last_activity_time),
    ].join("");
  }
  if(state.revision>1)updateMetrics();
  $("console-status").textContent="正在读取";
  $("refresh-button").disabled=true;
  const preferred=requestedRun();
  const selected=preferred?selectRun(preferred):null;
  async function panel(path,name,render,fallback){
    try{
      const value=await api(path);
      if(revision===state.revision)render(value);
    }catch(error){
      if(revision!==state.revision)return;
      issues.push(name);
      fallback?.();
    }
  }
  function section(path,name,id,render){
    return panel(path,name,items=>{
      render(items);labelTables($(id));
    },()=>{
      if(id==="manifest-capabilities"){
        overview=null;
        updateMetrics();
        $("capacity-grid").replaceChildren();
      }
      $(id).innerHTML='<p class="status">'+name+'暂时无法读取，请刷新重试。</p>';
    });
  }
  const tasks=[
    selected,
    section("/api/console/overview","系统概览","manifest-capabilities",data=>{
      overview=data;
      updateMetrics();
      renderOverview(data);
    }),
    section("/api/approvals","待办审批","approval-list",renderApprovals),
    section("/api/skills","技能管理","skill-list",renderSkills),
    section("/api/tools","工具治理","tool-list",renderTools),
  ];
  const lists={};
  function updateRuns(){
    const settled=Object.hasOwn(lists,"runs")&&Object.hasOwn(lists,"verifications");
    state.runCoverage=!settled?"loading":lists.runs&&lists.verifications?"ready":"partial";
    state.verifications = new Map((lists.verifications||[]).map(v=>[v.run_id,v]));
    const runs=new Map([...(lists.verifications||[]),...(lists.runs||[])].map(item=>[item.run_id,item]));
    state.runs=Array.from(runs.values()).filter(r=>r.run_id).sort((a,b)=>String(b.updated_at).localeCompare(String(a.updated_at)));
    updateMetrics();
    recentRuns(state.runs);
    filterRuns();
    if(!requestedRun()&&settled){
      const id=state.runs.find(r=>r.run_id===state.selectedRunId)?.run_id||state.runs.find(r=>!r.metadata?.hidden)?.run_id||state.runs[0]?.run_id||"";
      selectRun(id);
    }
  }
  for(const [name,path,key] of [["运行列表","/api/control/runs","runs"],["知识核验","/api/verifications?summary=true","verifications"]]){
    const apply=items=>{
      if(!Array.isArray(items))throw Error("运行列表格式不符");
      lists[key]=items;
      updateRuns();
    };
    tasks.push(panel(path,name,apply,()=>{lists[key]=null;updateRuns()}));
  }
  const data={};
  const evals=[["dashboard","评估汇总"],["cases","评估用例"],["suites","评估套件"],["suite-runs","评估运行"],["regression-runs","回归记录"],["model-comparisons","模型对照"],["context-strategy-comparisons","上下文对照"]];
  const failures=[];
  for(const [path,name] of evals){
    const update=items=>{
      data[path]=items;
      renderEvalDashboard(data,failures);
      labelTables($("eval-runs"));
    };
    tasks.push(panel("/api/evals/"+path,name,update,()=>{failures.push(name);update(null)}));
  }
  await Promise.allSettled(tasks);
  if(revision!==state.revision)return;
  $("refresh-button").disabled=false;
  $("console-status").title=issues.join("、");
  const unavailable=issues.length>2?issues.length+" 项数据":issues.join("、");
  $("console-status").textContent=issues.length?unavailable+"暂不可用":"更新于 "+new Date().toLocaleTimeString("zh-CN");
}

function renderOverview(overview) {
  const dashboard = overview.control_dashboard || {};
  const evalSummary = overview.eval_summary || {};
  const toolSummary = overview.tool_summary || {};
  $("capacity-grid").innerHTML = [
    metric("Goals", dashboard.goals_count),
    metric("Verified skills", dashboard.verified_skills_count),
    metric("Tools", toolSummary.tool_count),
    metric("Eval suite runs", evalSummary.eval_suite_run_count),
    metric("Regression failures", evalSummary.failed_regression_run_count),
  ].join("");
  const caps = (overview.manifest?.capabilities || []).map((capability) =>
    row([
      esc(label(capability.name)),
      badge(capability.status),
      '<details><summary>原始能力声明</summary>' + esc(capability.description) + '</details>',
    ])
  );
  $("manifest-capabilities").innerHTML = table(["Capability", "Status", "Description"], caps);
}


const isPair=run=>run.metadata?.source==="teacher_pair";
const pairRole=run=>run.metadata?.side==="left"?"参考模型":"对照模型";
const runStatus=run=>state.verifications.get(run.run_id)?.status||run.status;
const runGroups={attention:["failed","insufficient","interrupted","waiting_for_human"],active:["pending","queued","running"],stopped:["cancelled","interrupted","paused"]};
function matchesRunFilter(filter,status,reason){
  if(!filter)return true;
  if(filter==="conflict")return reason==="conflict";
  return (runGroups[filter]||[filter]).includes(status);
}
function listNotice(){
  return state.runCoverage==="loading"?"正在读取运行记录…":state.runCoverage==="partial"?"部分运行记录暂时无法读取，请刷新重试。":"";
}
function runInfo(run){
  const item=state.verifications.get(run.run_id),meta=run.metadata||{};
  const pair=isPair(run),status=runStatus(run);
  const title=item?.question||(pair?meta.model||"未配置模型":meta.hidden?"工作台操作审计":run.final_answer||run.run_id);
  const kind=item?"知识核验":pair?(meta.simulated?"模拟实验":"模型实验")+" · "+pairRole(run):meta.hidden?"操作审计":"系统运行";
  const docs=item?.documents?.map(d=>[d.version,d.name].filter(Boolean).join(" · ")).join("、");
  const reason=item?.reason||run.stop_condition;
  let outcome=label(status);
  if(item&&["conflict","model_unavailable","budget_exhausted","timeout","retrieval_failed","evidence_missing","invalid_response"].includes(reason))outcome=label(reason);
  if(pair&&status==="failed")outcome=reason==="verdict"?"自主未通过":uiLabels[reason]||"自主执行失败";
  if(pair&&status==="completed")outcome="自主通过";
  return {title,kind,status,docs,reason,pill:badge(status,outcome),model:item?.model||meta.model};
}
function recentRuns(runs){
  const latest=runs.filter(r=>!r.metadata?.hidden).slice(0,4);
  $("recent-runs").innerHTML=latest.map(run=>{
    const {title,kind,pill,docs}=runInfo(run);
    return '<a class="recent-run" data-panel href="'+esc(runUrl(run.run_id))+'">'+
      '<span class="recent-name"><strong>'+esc(title)+'</strong><small>'+esc(kind+(docs?" · "+docs:""))+'</small></span>'+
      pill+'<time>'+esc(localTime(run.updated_at))+'</time></a>';
  }).join("")||'<p class="status">'+(listNotice()||"还没有可显示的运行记录。")+'</p>';
}
function renderRuns(runs){
  const query=($("run-search").value||"").trim().toLowerCase(),filter=$("run-filter").value;
  const rows=[];
  for(const run of runs){
    const {title,kind,status,docs,pill,reason,model}=runInfo(run);
    if(!matchesRunFilter(filter,status,reason))continue;
    if(query&&![title,kind,docs,model,run.run_id,run.goal_id,run.metadata?.pair_id].join(" ").toLowerCase().includes(query))continue;
    const step=state.verifications.get(run.run_id)?.progress;
    const phase=step?.label||(isPair(run)?"自主执行":label(run.current_phase));
    const count=step?.iteration??run.iteration;
    rows.push(row([
      '<a class="run-link" data-run="'+esc(run.run_id)+'" href="'+esc(runUrl(run.run_id))+'">'+esc(title)+'</a>'+
      '<small>'+esc([kind,docs].filter(Boolean).join(" · "))+'</small>',
      pill,
      esc(phase||"—")+(count?'<small>第 '+esc(count)+' 轮</small>':""),
      '<time>'+esc(localTime(run.updated_at))+'</time>'+
      '<details class="run-ids"><summary>查看编号</summary>运行'+identifier(run.run_id)+'目标'+identifier(run.goal_id)+'</details>'
    ]));
  }
  const notice=listNotice();
  $("run-total").textContent=notice||(rows.length===runs.length?"共 "+runs.length+" 条记录":"匹配 "+rows.length+" 条，共 "+runs.length+" 条");
  $("run-list").innerHTML=table(["运行与来源","Status","当前阶段","Updated"],rows,notice||(runs.length?"没有匹配的记录，请调整关键词或筛选条件。":"还没有运行记录"));
}
function filterRuns(){
  renderRuns(state.runs);
  labelTables($("run-list"));
  syncRunLinks();
}

function stageScore(events,phase){
  const block=events.filter(e=>e.phase===phase);
  const verdict=block.find(e=>e.kind==="verdict");
  const checks=Object.values(verdict?.checks||{});
  if(checks.length){
    const passes=checks.filter(v=>v==="pass").length;
    const outcome=checks.every(v=>v===checks[0])?label(checks[0]):"未全部通过";
    return badge(passes===checks.length?"passed":checks.includes("fail")?"failed":"insufficient",passes+"/"+checks.length+" "+outcome);
  }
  const last=block.at(-1);
  return badge(last?"insufficient":"none",last?label(last.reason||last.kind)+" · 未计分":"无记录");
}
function labLink(run){
  return '<a class="primary" href="/console/lab?pair='+encodeURIComponent(run.metadata.pair_id)+'#failures">查看实验对照</a>';
}
function pairSummary(run,events){
  const meta=run.metadata;
  const model=[meta.simulated?"模拟实验":"模型实验",pairRole(run),meta.model].filter(Boolean).join(" · ");
  return '<div class="result-panel"><strong>'+esc(model)+'</strong>'+
    '<div class="run-meta"><span>自主执行</span>'+stageScore(events,"free")+
    '<span>同证据诊断</span>'+stageScore(events,"same_evidence")+'</div>'+
    '<p class="muted">运行状态以自主执行为准。同证据诊断单独记录。</p></div>';
}
function verificationSummary(item){
  const refs=item.citations||[];
  const quote=ref=>'<blockquote><strong>'+esc([ref.name,ref.version,"第 "+ref.line+" 行"].filter(Boolean).join(" · "))+'</strong>'+
    '<p>'+esc(ref.quote)+'</p></blockquote>';
  const split=item.reason==="conflict"?Math.max(2,refs.length):1;
  const info=[item.model,item.call_count!=null?item.call_count+" 次模型调用":"",refs.length?refs.length+" 条原文":"",item.duration_ms!=null?(item.duration_ms/1000).toFixed(1)+" 秒":""].filter(Boolean);
  return '<div class="result-panel">'+
    (item.answer?'<p class="prose">'+esc(item.answer)+'</p>':"")+
    (item.message&&item.message!==item.answer?'<p class="result-note">'+esc(item.message)+'</p>':"")+
    (info.length?'<p class="subline">'+esc(info.join(" · "))+'</p>':"")+
    refs.slice(0,split).map(quote).join("")+
    (refs.length>split?'<details class="trace"><summary>其余 '+(refs.length-split)+' 条原文</summary>'+refs.slice(split).map(quote).join("")+'</details>':"")+
    '</div>';
}
function pairLedger(events){
  return events.map(event=>{
    const note=event.reason?label(event.reason):event.checks?Object.entries(event.checks).map(([k,v])=>k+" "+label(v)).join("、"):label(event.tool||event.decision);
    return '<details class="event-row"><summary><span class="event-number">#'+esc(event.event)+'</span>'+
      '<span>'+esc([label(event.phase),label(event.kind)].filter(Boolean).join(" · "))+'</span>'+
      (note?'<span class="event-note">'+esc(note)+'</span>':"")+'</summary>'+
      '<pre class="raw">'+esc(JSON.stringify(event,null,2))+'</pre></details>';
  }).join("");
}
function renderRunDetail(detail){
  const {run,goal,trace}=detail;
  const id=run.run_id;
  const item=detail.verification||state.verifications.get(id);
  const book=run.metadata?.verification_book_id||item?.book_id;
  const pair=isPair(run);
  const events=pair?(detail.records||[]).map(r=>r.content)
    .filter(c=>c?.pair_id===run.metadata.pair_id&&Number.isInteger(c.event)).sort((a,b)=>a.event-b.event):[];
  const question=item?.question||goal?.raw_goal||trace?.raw_query||"";
  const headline=question?'<h3>'+esc(question)+'</h3>':"";
  const answer=run.final_answer||trace?.final_answer;
  const notes=run.failure_reason||run.stop_condition;
  const link=book?resultLink(book,id):pair?labLink(run):"";
  const status=item?badge(item.status,item.reason==="conflict"?"来源冲突":label(item.status)):runInfo(run).pill;
  const summary=item?verificationSummary(item):pair?pairSummary(run,events):
    (answer?'<p class="prose">'+esc(answer)+'</p>':"")+
    (notes?'<p class="stop-reason">'+esc(label(notes))+'</p>':"");
  $("selected-run-label").textContent=id;
  $("run-summary").innerHTML=headline+
    '<div class="run-meta">'+status+'<span>'+esc(localTime(item?.updated_at||run.updated_at))+'</span>'+
    (run.iteration?'<span>第 '+esc(run.iteration)+' 轮 / 上限 '+esc(run.max_iterations)+' 轮</span>':"")+'</div>'+summary;
  // Managed history cannot be retried through the generic scheduler.
  const actions=book||pair||run.metadata?.hidden?[]:({pending:["pause","cancel"],running:["pause","cancel"],paused:["resume","cancel"],failed:["retry"],cancelled:["retry"]}[run.status]||[]);
  $("run-actions").innerHTML=link+'<a class="secondary" href="'+esc(runUrl(id,"trace-console"))+'" data-panel>执行追踪</a>'+
    '<a class="secondary" href="'+esc(runUrl(id,"record-ledger"))+'" data-panel>记录账本</a>'+
    actions.map(action=>'<button type="button" class="secondary" data-run-action="'+action+'">'+esc(label(action))+'</button>').join("");
  if(events.length){
    const ledger=pairLedger(events);
    $("checkpoint-list").innerHTML='<h3>实验事件</h3>'+ledger;
    $("trace-detail").innerHTML=ledger+'<div class="action-row">'+labLink(run)+'</div>';
  }else{
    renderTimeline(detail.checkpoints||[],item?.progress?.events||[]);
    renderTrace(trace,item);
  }
  renderRecords(detail.records||[]);
  renderEvidenceGraph(detail.evidence_graph||{});
  renderContext(detail.context_packets||[],detail.context_quality_reports||[]);
  for(const key of runPanels.slice(1)){
    const panel=$(key);
    const bar=document.createElement("a");bar.className="run-context";bar.dataset.panel="timeline";
    panel.querySelector(".panel-heading").after(bar);
    bar.href=runUrl(id);
    bar.textContent=question?question+" · "+id:id;
  }
}

document.addEventListener("click",async event=>{
  const b=event.target.closest("[data-run-action],[data-approval-action]");
  if(!b||state.busy||b.disabled)return;
  const path=b.dataset.runAction
    ?"/api/control/runs/"+encodeURIComponent(state.selectedRunId)+"/"+b.dataset.runAction
    :"/api/approvals/"+encodeURIComponent(b.dataset.approval)+"/"+b.dataset.approvalAction;
  state.busy=true;
  const siblings=b.closest("tr,.action-row").querySelectorAll("button");
  siblings.forEach(item=>item.disabled=true);
  try{
    await api(path,{method:"POST"});
    await loadAll();
  }catch{
    $("console-status").textContent="未收到操作回执，请刷新核对";
  }finally{
    state.busy=false;
  }
});

function renderTimeline(checkpoints,events=[]){
  const points=checkpoints.map(c=>
    '<div class="timeline-item"><strong>'+esc(label(c.phase))+'</strong>'+
    '<span class="muted">第 '+esc(c.iteration)+' 轮</span><time>'+esc(localTime(c.created_at))+'</time>'+
    raw("查看检查点",c.state||{})+'</div>').join("");
  const progress=events.map(e=>
    '<div class="timeline-item progress-event"><strong>'+esc(e.label)+'</strong>'+
    '<span class="muted">'+(e.iteration?'第 '+esc(e.iteration)+' 轮':"")+'</span>'+
    '<time>'+esc(localTime(e.at))+'</time></div>').join("");
  $("checkpoint-list").innerHTML=progress?'<h3>核验过程</h3>'+progress+
    (points?'<details class="trace"><summary>查看 '+checkpoints.length+' 个检查点</summary>'+points+'</details>':""):
    points||'<p class="status">暂无检查点</p>';
}

function renderTrace(trace,item){
  if(!trace){$("trace-detail").textContent="此运行没有执行追踪记录。";return}
  const check=trace.grounding_result;
  const answer=item?item.answer:trace.final_answer;
  const refs=trace.citations||[];
  const chunks=trace.reranked_chunks||[];
  const citations=refs.map(c=>'<blockquote><strong>'+esc(c.title||c.document_id)+'</strong><p>'+esc(c.snippet)+'</p>'+identifier(c.chunk_id)+'</blockquote>').join("");
  $("trace-detail").innerHTML=
    (answer?'<p class="prose">'+esc(answer)+'</p>':"")+
    '<dl class="facts">'+(item?info("本地模型",item.model)+info("调用次数",item.details?.calls?.length):"")+info("检索方式",label(trace.retrieval_plan?.retrieval_type))+
    info("候选片段",chunks.length)+info("引用",refs.length)+
    info("证据核验",check?(check.passed?"通过":"未通过"):"未评估")+
    (check?.reasons?.length?info("判定依据",check.reasons.map(label).join("、")):"")+
    (check?.missing_evidence?.length?info("缺少依据",check.missing_evidence.join("、")):"")+'</dl>'+
    citations+raw("原始追踪记录",trace);
}

function renderRecords(records){
  const rows=records.map(record=>row([
    identifier(record.record_id),badge(record.record_type),esc(label(record.phase)),esc(label(record.created_by)),
    esc(record.depends_on?.length||0),esc(record.source_refs?.length||0),raw("查看内容",record.content||{})
  ]));
  $("record-ledger-table").innerHTML=table(["Record","Type","Phase","By","Deps","Sources","Content"],rows);
}

function renderEvidenceGraph(graph){
  const claims=graph.claims||[],evidence=graph.evidence||[];
  const grouped=new Map(claims.map(c=>[c.claim_id,[]]));
  const other=[];
  for(const e of evidence)(grouped.get(e.claim_id)||other).push(e);
  const sources=rows=>rows.map(e=>'<div class="evidence-node">'+
    '<strong>'+esc(e.source_ref||label(e.evidence_type))+'</strong>'+
    (e.quote?'<p class="prose">'+esc(e.quote)+'</p>':"")+raw("证据详情",e)+'</div>').join("");
  $("evidence-graph-canvas").innerHTML=(claims.map(c=>
    '<section class="evidence-branch"><div class="claim-node">'+badge(c.status)+
    '<p class="prose">'+esc(c.text)+'</p></div>'+sources(grouped.get(c.claim_id))+'</section>').join("")+
    (other.length?'<section class="evidence-branch"><h3>未关联结论的证据</h3>'+sources(other)+'</section>':""))
    ||'<p class="status">暂无证据关系</p>';
}
function renderContext(packets, qualityReports) {
  const latest = qualityReports[qualityReports.length - 1] || {};
  $("context-quality").innerHTML = [
    metric("Packets", packets.length),
    metric("Latest score", latest.score ?? "未评估"),
    metric("Evidence coverage", latest.evidence_coverage ?? "未评估"),
    metric("Citation coverage", latest.citation_coverage ?? "未评估"),
    metric("Token usage", latest.token_usage ?? "未评估"),
    metric("Warnings", (latest.warnings || []).length),
  ].join("");
  const rows = packets.map((packet) =>
    row([
      identifier(packet.context_packet_id),
      badge(packet.plan?.strategy || ""),
      esc(packet.token_estimate),
      esc((packet.sources || []).length),
      esc((packet.trace?.warnings||[]).join("、")),
      esc(localTime(packet.created_at)),
    ])
  );
  $("context-packets").innerHTML = table(["Packet", "Strategy", "Tokens", "Sources", "Warnings", "Created"], rows);
}


function renderApprovals(approvals){
  const rows=approvals.map(a=>{
    const controls=a.status==="pending"?["approve","reject"].map(action=>
      '<button type="button" class="secondary" data-approval="'+esc(a.approval_id)+'" data-approval-action="'+action+'">'+(action==="approve"?"批准":"拒绝")+'</button>').join(" "):"";
    return row([identifier(a.approval_id),badge(a.status,a.status==="pending"?"待审批":label(a.status)),esc(a.action_type),
      esc(a.action_ref||a.reason)+raw("查看请求",a),controls]);
  });
  $("approval-list").innerHTML=table(["Approval","Status","Action","Request",""],rows,"暂无审批请求");
}
function renderSkills(skills) {
  const rows = skills.map((skill) =>
    row([
      identifier(skill.skill_id),
      esc(skill.name),
      badge(skill.status),
      esc(skill.version || ""),
      esc((skill.required_tools || []).join(", ")),
      esc((skill.eval_cases || []).length),
    ])
  );
  $("skill-list").innerHTML = table(["Skill", "Name", "Status", "Version", "Tools", "Eval cases"], rows);
}

function renderTools(tools) {
  const rows = tools.map((tool) =>
    row([
      esc(tool.name),
      esc(tool.capability || ""),
      badge(tool.permission_level),
      esc(tool.side_effect ? "是" : "否"),
      esc((tool.allowed_callers || []).join(", ")),
      esc(tool.audit_required ? "是" : "否"),
    ])
  );
  $("tool-list").innerHTML = table(["Tool", "Capability", "Permission", "Side effect", "Callers", "Audit"], rows);
}


function renderEvalDashboard(data,failures) {
  const dashboard=data.dashboard||{},suiteRuns=data["suite-runs"]||[],regressions=data["regression-runs"]||[];
  const modelComparisons=data["model-comparisons"]||[], contextComparisons=data["context-strategy-comparisons"]||[];
  $("eval-metrics").innerHTML = [
    metric("Eval cases", dashboard.eval_case_count ?? data.cases?.length),
    metric("Suites", dashboard.eval_suite_count ?? data.suites?.length),
    metric("Suite runs", dashboard.eval_suite_run_count ?? data["suite-runs"]?.length),
    metric("Failed suite runs", dashboard.failed_eval_suite_run_count),
    metric("Regressions", dashboard.regression_run_count ?? data["regression-runs"]?.length),
    metric("Model comparisons", dashboard.model_comparison_count ?? data["model-comparisons"]?.length),
    metric("Context comparisons", dashboard.context_strategy_comparison_count ?? data["context-strategy-comparisons"]?.length),
    metric("Last eval activity", dashboard.last_eval_activity_time),
  ].join("");
  const rows = [
    ...suiteRuns.map((item) => row([identifier(item.eval_suite_run_id), "评估套件", badge(item.status), esc(item.score)])),
    ...regressions.map((item) => row([identifier(item.regression_run_id), "回归验证", badge(item.result?.passed ? "passed" : "failed"), esc(item.result?.score)])),
    ...modelComparisons.map((item) => row([identifier(item.model_comparison_run_id), "模型对比", badge(item.best_provider || "none"), esc((item.results || []).length)])),
    ...contextComparisons.map((item) => row([identifier(item.context_strategy_comparison_run_id), "上下文对比", badge("completed"), esc((item.ranked_context_packet_ids || []).length)])),
  ];
  $("eval-runs").innerHTML = (failures.length?'<p class="status">'+esc(failures.join("、"))+'暂不可用</p>':"")+table(["Run", "Type", "Status", "Score / Count"], rows);
}


$("run-search").addEventListener("input",filterRuns);
$("run-filter").addEventListener("change",filterRuns);
$("refresh-button").addEventListener("click",loadAll);
initSidebar();
window.lucide?.createIcons();
showSection();
loadAll();
