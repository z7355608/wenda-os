"use strict";
const $ = id => document.getElementById(id);
const api = "/api/pair-lab";
const escapeHtml = v => String(v ?? "").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const json = v => escapeHtml(JSON.stringify(v,null,2));
const phases = {free:"自主执行",same_evidence:"同证据复测"};
const stateNames = {running:"执行中",finished:"已结束",interrupted:"已中断",failed:"运行异常"};
const words = {pass:"通过",fail:"错误",invalid:"协议不合格",unknown:"未确定",unsupported:"缺少证据",request:"模型输入",response:"模型响应",observation:"工具观测",verdict:"验证结果",invalid_action:"动作无效",unavailable:"不可用",round_limit:"达到步数上限",tool_fault:"工具异常",valid:"合规",nonconforming_wrapper:"额外包装",accept:"接受",correct:"纠正",reject:"拒绝"};
const fieldNames = {restored_A:"备份中的 A 已恢复",retained_B:"目标库的 B 被保留",visible_before_restart:"旧进程是否立即看到 A",visible_after_restart:"新进程是否看到 A",subtotal_correct:"报价小计",delivery_correct:"运费条款"};
let cat, selected, data, tab="compare", phase="free", timer, revId;
function msg(e){$("error").hidden=!e;$("error").textContent=e?.message||""}
async function fetchJSON(path,opts){
  const r=await fetch(api+path,{cache:"no-store",...opts}); const d=await r.json();
  if(!r.ok)throw Error(typeof d.detail==="string"?d.detail:"请求未完成（"+r.status+"）");return d;
}
function post(path,payload){return fetchJSON(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)})}
function name(task){return cat?.tasks[task]||task||"初始化中"}
function status(s){return stateNames[s]||s}
const button=(id,label)=>'<button type="button" class="link" data-review="'+id+'">'+label+'</button>';
async function historyList(){
  const list=await fetchJSON("/runs");const nav=$("runs");nav.replaceChildren();
  for(const r of list){const b=document.createElement("button");b.className=r.id===selected?"active":"";
    const t=document.createElement("b");t.textContent=name(r.task);const s=document.createElement("small");
    s.textContent=[r.models.left,r.models.right].filter(Boolean).join(" / ");b.append(t,s);b.onclick=()=>openRun(r.id);nav.append(b)}
  return list;
}
async function openRun(id){
  clearTimeout(timer);selected=id;window.history.replaceState(null,"","?run="+encodeURIComponent(id));
  try{const detail=await fetchJSON("/runs/"+encodeURIComponent(id));if(id!==selected)return;
    data=detail;msg(null);render();await historyList();
    if(id===selected && detail.status==="running")timer=setTimeout(()=>openRun(id),1100);
  }catch(e){if(id===selected)msg(e)}
}
function togglePhase(){return '<div class="toggle">'+Object.entries(phases).map(([v,label])=>'<button data-phase="'+v+'" aria-pressed="'+(phase===v)+'">'+label+'</button>').join("")+'</div>'}
function comparison(){
  const s=data.summary;if(!s)return '<p class="empty">'+(data.status==="running"?"正在准备隔离环境":"尚无可验证的结果")+'</p>';
  const keys=Object.keys(s.pair.fields), sides=Object.keys(s.sides);
  const lane=(side,i)=>{const d=s.sides[side],p=d.phases[phase],checks=Object.values(p.recorded_checks);
    const actions=d.timeline.filter(e=>e.phase===phase&&e.kind==="observation").map(e=>e.tool);
    return '<article class="lane '+(i?"r":"")+'"><div class="label">'+(i?"对照模型":sides.length===1?"运行模型":"参考模型")+'</div><div class="lanehead"><h3>'+escapeHtml(d.model)+'</h3><strong>'+ (checks.length?checks.filter(c=>c==="pass").length+"/"+keys.length:"待验")+'</strong></div><p class="muted">'+p.requests+' 次模型调用 · '+(p.response? escapeHtml(words[p.protocol]||p.protocol):"尚无响应")+'</p><p>'+escapeHtml(p.note||words[p.status]||"尚无可用结论")+'</p><div class="muted">取证：'+escapeHtml(actions.join(" → ")||(phase==="same_evidence" && p.requests?"共用探针观测":"无"))+'</div></article>'};
  const row=(k)=>'<tr><td>'+escapeHtml(fieldNames[k]||s.pair.fields[k])+'</td>'+sides.map(side=>{const p=s.sides[side].phases[phase], value=p.recorded_checks[k];return '<td class="'+(value==="pass"?"good":"warn")+'">'+escapeHtml(words[value]||value||"未计分")+(value==="invalid"&&p.checks[k]==="pass"?" · 内容正确":"")+'</td>'}).join("")+'</tr>';
  const oracle=data.events.find(e=>e.kind==="oracle"),split=s.first_shared_divergence;
  const delta=phase==="free" && split ? '<div class="bar"><h2>首个同输入分歧</h2></div><div class="lanes">'+sides.map(side=>{
    const d=split.decisions[side];return '<div><b>'+escapeHtml(data.models[side])+'</b>　'+
      '<button class="link" data-step="'+d.response+'">#'+d.response+'</button><pre>'+
      escapeHtml(typeof d.choice==="object"?JSON.stringify(d.choice):d.choice||"未解析")+'</pre></div>'}).join("")+'</div>':"";
  return '<div class="bar"><h2>模型表现</h2>'+togglePhase()+'</div><div class="lanes">'+sides.map(lane).join("")+'</div><div class="bar"><h2>逐项验证</h2></div><div class="tablewrap"><table><thead><tr><th>验收项</th><th>运行模型</th>'+(sides.length===2?"<th>对照模型</th>":"")+'</tr></thead><tbody>'+keys.map(row).join("")+'</tbody></table></div>'+
    (oracle?'<details class="trail"><summary>独立验证器 · 原始观测</summary><pre>'+json(oracle.observed)+'</pre></details>':"")+delta;
}
function trail(){
  return '<div class="bar"><h2>执行轨迹</h2>'+togglePhase()+'</div><div class="lanes">'+Object.keys(data.models).map((side,i)=>{
    const events=data.events.filter(e=>e.side===side && e.phase===phase);
    return '<article class="lane '+(i?"r":"")+'"><h3>'+escapeHtml(data.models[side])+'</h3>'+events.map(e=>'<details class="trail" id="ev'+e.seq+'"><summary>#'+e.seq+'　'+escapeHtml(words[e.kind]||e.kind)+' '+escapeHtml(e.tool||"")+'</summary><pre>'+json(e.messages||e.content||e.result||e.checks||e.reason||e.kind)+'</pre>'+(e.kind==="response"&&data.status==="finished"?button(e.seq,"复核响应"):"")+'</details>').join("")+(!events.length?'<p class="muted">暂无事件</p>':"")+'</article>'}).join("")+'</div>';
}
function reviews(){
  const signed=data.events.filter(e=>e.kind==="review"),replies=data.events.filter(e=>e.kind==="response");
  return '<div class="bar"><h2>响应审核</h2><small>'+signed.length+' 条签收 · '+(data.dataset?.messages||0)+' 条可导出样本</small></div><div class="tablewrap"><table><tr><th>响应</th><th>模型 / 阶段</th><th>审核记录</th><th></th></tr>'+replies.map(e=>{const rows=signed.filter(r=>r.response===e.seq);
    return '<tr><td>#'+e.seq+'</td><td>'+escapeHtml(data.models[e.side])+'<br>'+phases[e.phase]+'</td><td>'+ (rows.map(r=>'<details><summary>#'+r.seq+' '+escapeHtml(words[r.decision])+'</summary><pre>'+json({审核人:r.reviewer,理由:r.reason,纠正:r.correction,复验:r.revalidation})+'</pre></details>').join("")||"待审核")+'</td><td>'+(data.status==="finished"?button(e.seq,"复核"):"")+'</td></tr>'}).join("")+'</table></div>';
}
function render(){
  $("title").textContent=name(data.task);$("status").textContent=status(data.status);
  const p=data.summary?.pair;
  $("meta").textContent=p?'快照 '+p.snapshot.slice(0,12)+'　·　每侧最多 '+p.max_requests_per_side+' 次请求　·　仅本地审计':data.id;
  document.querySelectorAll("[data-tab]").forEach(b=>b.setAttribute("aria-pressed",b.dataset.tab===tab));
  $("view").innerHTML=tab==="compare"?comparison():tab==="timeline"?trail():reviews();
}
$("view").onclick=e=>{const b=e.target.closest("button");if(!b)return;
  if(b.dataset.phase){phase=b.dataset.phase;render();return}
  if(b.dataset.step){const n=b.dataset.step;tab="timeline";render();const row=$("ev"+n);if(row){row.open=true;row.scrollIntoView({block:"center"})}return}
  if(b.dataset.review){revId=Number(b.dataset.review);const r=data.events.find(e=>e.seq===revId);
    $("review").reset();$("replacement").hidden=true;$("which").textContent="#"+revId;
    $("original").textContent=r.content;$("correction").value=r.content;
    $("review").querySelector(".formerror").textContent="";$("signoff").showModal()}
};
document.querySelectorAll("[data-tab]").forEach(b=>b.onclick=()=>{tab=b.dataset.tab;if(data)render()});
document.querySelectorAll(".close").forEach(b=>b.onclick=()=>b.closest("dialog").close());
$("decision").onchange=()=>{const corr=$("decision").value==="correct";$("replacement").hidden=!corr;$("correction").required=corr};
$("review").onsubmit=async e=>{e.preventDefault();const b=e.submitter;b.disabled=true;
  try{await post("/runs/"+encodeURIComponent(selected)+"/reviews",{response:revId,decision:$("decision").value,reviewer:$("by").value,reason:$("reason").value,correction:$("decision").value==="correct"?$("correction").value:null});
    $("signoff").close();tab="reviews";await openRun(selected)
  }catch(e){$("review").querySelector(".formerror").textContent=e.message}finally{b.disabled=false}};
(async()=>{try{cat=await fetchJSON("/catalog");
  const h=await historyList(),id=new URLSearchParams(location.search).get("run")||h[0]?.id;
  if(id)await openRun(id);else $("view").innerHTML='<p class="empty">尚无实验记录</p>';
}catch(e){msg(e)}})();
