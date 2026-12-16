"use strict";
const $=id=>document.getElementById(id), E=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const icon=n=>'<i data-lucide="'+n+'"></i>', raw=v=>'<pre class="raw">'+E(typeof v==="string"?v:JSON.stringify(v,null,2))+'</pre>';
const names={tasks:"任务",failures:"失败分析",samples:"样本审核",versions:"训练版本",validations:"版本验证",datasets:"数据交付",history:"历史验收样例"};
const words={not_run:"未执行",model_not_configured:"模型未配置",output_budget_exhausted:"输出预算耗尽",response_quarantined:"响应已隔离",unsupported_response_model_not_installed:"本机未安装该模型",unsupported_response_local_model_required:"需要本机模型",unsupported_response_incomplete_inference:"模型未完整返回结果",running:"运行中",finished:"已结束",failed:"运行异常",cancelled:"已停止",stopping:"等待当前请求结束",interrupted:"运行中断",pass:"通过",fail:"未通过",unknown:"未确定",invalid:"格式不合规",unsupported:"证据不足",accept:"已接受",correct:"已纠正",reject:"已拒绝",valid:"格式合规",nonconforming_wrapper:"附加包装",inconclusive:"证据不足",regressed:"此任务出现退化",improved_on_task:"此任务有改善",no_measured_gain:"未测得提升",request:"模型输入",response:"模型响应",observation:"工具返回",verdict:"验收结果",invalid_action:"动作无法解析",unavailable:"调用不可用",tool_fault:"工具异常",round_limit:"达到步数上限",free:"自主执行",same_evidence:"同证据诊断"};
const label=v=>words[v]||v;
const criterionTitle=(key,text)=>({restored_A:"备份目标 A 是否恢复",retained_B:"现有目标 B 是否保留",visible_before_restart:"旧进程是否立即可见",visible_after_restart:"新进程是否可见",subtotal_correct:"报价小计是否正确",delivery_correct:"运费条款是否正确"}[key]||text);
const badge=(s,cls="")=>'<span class="badge '+cls+'">'+E(label(s))+'</span>';
const btn=(action,text,id="",cls="textbutton")=>'<button type="button" class="'+cls+'" data-action="'+action+'" data-id="'+E(id)+'">'+text+'</button>';
const date=v=>v?new Date(v).toLocaleString("zh-CN",{month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit"}):"";
let db={tasks:[],versions:[],validations:[],exports:[],handoffs:[],runs:[]},details={},catalog={},page="tasks",selected="",phase="free",query="",timer,revision=0,dirty=false,busy=false,submitForm;
let lastFocus=null,awaitingRefresh=false;
function icons(){window.lucide?.createIcons()}
function banner(e){$("banner").hidden=!e;$("banner").textContent=e?.message||""}
function formerror(e){$("formerror").hidden=!e;$("formerror").textContent=e?.message||""}
function friendly(detail){
  if(typeof detail==="string"){
    const errors={"not independently verified from evidence available at this step":"纠正后的结论未通过当前证据验收，不能作为正样本。","not a single supported action":"请保留完整 JSON：answers、evidence、note。","new or unobserved tool actions must be re-run":"不能签收未执行过的工具动作，请重新运行。","review must be attributable and free of secrets":"请填写审核人和理由，并移除疑似密钥。"};
    if(/Expecting |JSON|ambiguous action/.test(detail)&&!/[\u4e00-\u9fff]/.test(detail))return "响应不是有效的 JSON，请核对括号、字段和引号。";
    if(detail==="quarantined export"||detail==="secret in rights metadata")return "内容中发现疑似敏感信息，已阻止导出。";
    return errors[detail]||detail;
  }
  return "请检查必填字段、长度与验收依据；填写内容未被保存。";
}
async function api(path,opts={}){
  let r;try{r=await fetch(path,{cache:"no-store",...opts})}catch{throw Error("无法连接本地服务。请检查后端是否运行，再点击刷新。")}
  if(!r.ok){let x;try{x=await r.json()}catch{}throw Error(friendly(x?.detail||"请求未完成（"+r.status+"）"))}
  return r.json();
}
const post=(url,body,key)=>api(url,{method:"POST",headers:{"Content-Type":"application/json",...(key?{"X-Wenda-Relay-Key":key}:{})},body:JSON.stringify(body)});
function taskFor(run){return db.tasks.find(t=>t.id===run?.task)}
function titleFor(run){return taskFor(run)?.title||catalog.tasks?.[run?.task]||run?.task||"本地运行"}
function runsFor(t){return db.runs.filter(r=>r.task===t.id)}
function empty(title,text,symbol="inbox",action="",actionText=""){return '<section class="empty">'+icon(symbol)+'<h2>'+E(title)+'</h2><p>'+E(text)+'</p>'+(action?btn(action,actionText,"","primary"):"")+'</section>'}
function table(headers,rows){return '<div class="tablewrap"><table><thead><tr>'+headers.map(h=>'<th>'+E(h)+'</th>').join("")+'</tr></thead><tbody>'+rows.join("")+'</tbody></table></div>'}
const tr=c=>'<tr>'+c.map(x=>'<td>'+x+'</td>').join("")+'</tr>';
function issues(d){return (d?.events||[]).filter(e=>["invalid_action","unavailable","tool_fault","round_limit"].includes(e.kind)||(e.kind==="verdict"&&Object.values(e.checks).some(v=>v!=="pass")))}
function updates(){
  const counts={tasks:db.tasks.length,versions:db.versions.length,validations:db.validations.length,
    failures:db.runs.filter(r=>taskFor(r)&&issues(details[r.id]).length).length,
    samples:Object.values(details).reduce((n,d)=>n+(taskFor(d)?d.events.filter(e=>e.kind==="response"&&!d.events.some(x=>x.kind==="review"&&x.response===e.seq)).length:0),0)};
  for(const [k,v] of Object.entries(counts))$("n-"+k).textContent=v||"";
}
let routed=false,pendingPair="";
async function load(initial=false,poll=false){
  const gen=++revision;
  clearTimeout(timer);
  $("refresh").disabled=true;
  const current=()=>gen===revision;
  const read=path=>api(path,{signal:AbortSignal.timeout(15000)});
  try{
    const [d,c]=await Promise.all([read("/api/workbench/state"),
      poll?catalog:read("/api/pair-lab/catalog").catch(()=>null)]);
    if(!current())return;
    catalog=c||{};
    const saved=details;
    db=d;
    db.handoffs=(d.handoffs||[]).sort((a,b)=>b.created_at.localeCompare(a.created_at));
    details=Object.fromEntries(d.runs.map(r=>[r.id,saved[r.id]||{...r,events:[],loading:true}]));
    if(!routed){
      restoreRoute();
      routed=true;
    }
    $("statusline").textContent="本地工作空间 · "+db.tasks.length+" 个任务";
    $("evidence-status").textContent=db.validations.some(v=>v.outcome==="improved_on_task")?"已记录单项改善，尚不代表通用能力提升":"尚未验证模型提升";
    if(!poll&&!$("sheet").open)render();
    const queue=d.runs.filter(r=>!poll||r.status!=="finished"||saved[r.id]?.status!=="finished"||saved[r.id]?.error);
    queue.sort((a,b)=>Number(b.id===selected)-Number(a.id===selected));
    async function next(){
      while(current()&&queue.length){
        const run=queue.shift();
        let info;
        try{
          info=await read("/api/pair-lab/runs/"+encodeURIComponent(run.id));
          if(info.id!==run.id||!Array.isArray(info.events))throw Error();
        }catch{
          info={...run,events:[],error:true};
        }
        if(!current())return;
        details[run.id]=info;
        if(selected===run.id&&!$("sheet").open&&queue.length>3)render();
      }
    }
    const streams=Array.from({length:Math.min(queue.length,4)},next);
    await Promise.all(streams);
    if(!current())return;
    updates();
    banner(c?null:Error("模型目录暂不可用，可继续查看本地记录。"));
    if(!$("sheet").open)render();
  }catch(e){
    if(!current())return;
    banner(e);
    if(initial||!routed)$("body").innerHTML=empty("暂时无法读取本地数据","检查后端连接后重试。","wifi-off","refresh","重新读取");
  }finally{
    if(current()){
      $("refresh").disabled=false;
      if(db.runs.some(r=>["running","stopping"].includes(r.status)))timer=setTimeout(()=>load(false,true),2000);
    }
  }
}
function navigate(p,id=""){
  history.pushState(null,"","/console/lab#"+p);
  routed=true;pendingPair="";
  page=p;selected=id;query="";$("search").value="";phase="free";
  render();
}
function restoreRoute(){
  const params=new URLSearchParams(location.search),r=params.get("run"),t=params.get("task"),h=location.hash.slice(1);
  page=Object.hasOwn(names,h)?h:"tasks";selected=t||"";phase=params.get("phase")==="same_evidence"?"same_evidence":"free";
  pendingPair=r?"":params.get("pair")||"";
  if(pendingPair){page="failures";selected=""}
  if(r){
    const known=db.runs.find(x=>x.id===r);
    page=known?(taskFor(known)?h==="samples"?"samples":"failures":"history"):"history";
    selected=r;
  }
}
function workflow(task){
  const exports=db.exports.filter(e=>e.task_id===task.id),versions=db.versions.filter(v=>exports.some(x=>x.id===v.export_id));
  const executed=runsFor(task).some(r=>r.status==="finished");
  const stages=task.purpose==="validation"
    ? [["任务冻结",true],["执行记录",executed],["版本验证",db.validations.some(v=>v.task_id===task.id)]]
    : [["任务冻结",true],["执行记录",executed],["数据交付",exports.length],["版本登记",versions.length],
       ["版本验证",db.validations.some(v=>versions.some(x=>x.id===v.version_id))]];
  return '<div class="workflow">'+stages.map(([name,done])=>'<div class="'+(done?"done":"")+'">'+
    icon(done?"check-circle-2":"circle")+'<span>'+name+'</span><span class="sr-only">'+(done?"已有记录":"暂无记录")+'</span></div>').join("")+'</div>';
}
function taskDetail(t){
  const rs=runsFor(t),count=t.criteria.length;
  const draft=t.evaluation_source==="codex_draft";
  return '<div class="contenthead"><div><h2>'+E(t.title)+'</h2><p class="subline">'+E(date(t.created_at))+' · '+E(t.source_name)+'</p></div>'+(draft?badge("待人工复核","warn"):btn("run",icon("play")+"运行任务",t.id,"primary"))+'</div>'+workflow(t)+
    (draft?'<p class="notice">Codex 根据真实源码准备的独立评测草案。尚未人工签收、尚未运行，不能计为封存验证或能力提升。</p>':"")+
    '<div class="section"><div class="sectionhead"><h3>任务目标</h3>'+badge(t.purpose==="validation"?"验证专用":"开发任务",t.purpose==="validation"?"blue":"")+'</div><p class="prose">'+E(t.objective)+'</p></div>'+
    '<div class="section"><div class="sectionhead"><h3>验收依据</h3><small class="muted">'+count+' 项 · '+(draft?'Codex 草拟，待人工复核':'人工标注')+'</small></div>'+
    table(["待核验陈述","预期","材料原文"],t.criteria.map(c=>tr([E(c.label),c.expected?"成立":"不成立",E(c.evidence)])))+'</div>'+
    '<div class="section"><div class="sectionhead"><h3>运行记录</h3><small class="muted">'+rs.length+' 次</small></div>'+
    (rs.length?table(["运行模型","状态",""],rs.map(r=>tr([E(r.models.left)+'<br><small>'+E(r.models.right||"单模型运行")+'</small>',badge(r.status,["running","stopping"].includes(r.status)?"blue":""),btn("open-run","查看过程",r.id)]))):'<p class="small-empty">尚未执行</p>')+'</div>'+
    '<details class="trace"><summary>原始材料 · '+t.chunks.length+' 个切片</summary><p class="prose">'+E(t.material)+'</p></details>'+
    '<details class="trace"><summary>任务快照</summary>'+raw({任务指纹:t.task_hash,材料指纹:t.material_hash,目标记录:t.goal_id})+'</details>';
}
function taskView(){
  const list=db.tasks.filter(t=>(t.title+t.objective+t.source_name).toLowerCase().includes(query));
  if(!list.length)return empty(db.tasks.length?"没有匹配的任务":"从一个真实任务开始",db.tasks.length?"试试其他关键词。":"添加你的资料和验收依据，先保存为本地任务。","square-pen",db.tasks.length?"":"new","新建任务");
  let t=list.find(t=>t.id===selected)||list[0];selected=t.id;
  return '<div class="listpane"><div class="listheading">全部任务 <span>'+list.length+'</span></div>'+list.map(x=>'<button class="taskrow '+(x.id===t.id?"selected":"")+'" data-action="select-task" data-id="'+E(x.id)+'" aria-pressed="'+(x.id===t.id)+'"><strong>'+E(x.title)+'</strong><p>'+E(x.objective)+'</p><div class="rowmeta"><span>'+E(x.source_name)+(date(x.created_at)?'<br>'+date(x.created_at):"")+'</span>'+badge(x.purpose==="validation"?"验证专用":runsFor(x).length?"已有运行":"待执行")+'</div></button>').join("")+'</div><article class="detail">'+taskDetail(t)+'</article>';
}
function sourceWord(tool){return {run_probe:"读取原始材料 / 执行探针",read_brief:"读取任务说明"}[tool]||tool}
const stageKeys=["free","same_evidence"];
const runSides=d=>["left","right"].filter(side=>Object.hasOwn(d.models,side));
const sideName=(side,d)=>runSides(d).length===1?"单模型运行":side==="left"?"参考模型":"对照模型";
const issueKinds=["invalid_action","unavailable","tool_fault","round_limit"];
function scoreFor(checks,fields){
  // Only the verifier's recorded verdict counts. A parsed output is not a verdict.
  const keys=Object.keys(fields),values=keys.map(k=>checks?.[k]).filter(Boolean);
  if(!values.length)return {text:"未计分",count:"",tone:"neutral"};
  const passes=values.filter(v=>v==="pass").length;
  const text=values.length!==keys.length?"部分计分":values.every(v=>v===values[0])?label(values[0]):"未全部通过";
  return {text,count:passes+"/"+values.length,tone:passes===keys.length?"good":values.includes("fail")?"bad":"warn"};
}
function evidenceAt(d,response,refs){
  const reply=d.events.find(e=>e.kind==="response"&&e.seq===response);
  const req=reply&&d.events.find(e=>e.seq===reply.request&&e.kind==="request"&&e.side===reply.side&&e.phase===reply.phase);
  if(!req?.visible)return "未记录该步可见证据";
  const available=Object.values(req.visible);
  const seen=available.includes("run_probe")?(taskFor(d)?"已提供原始材料":"已提供探针结果"):
    available.length?"未提供探针结果":"未见工具返回";
  if(!refs?.length)return seen+"，未引用";
  const missing=refs.filter(ref=>typeof ref!=="string"||!Object.hasOwn(req.visible,ref));
  if(missing.length)return seen+"，引用 "+missing.join("、")+" 未匹配";
  return seen+"，引用 "+refs.join("、")+" 已匹配";
}
function stageBlock(d,side,key){
  const {pair,sides}=d.summary,p=sides[side].phases[key],score=scoreFor(p.recorded_checks,pair.fields);
  const last=sides[side].timeline.filter(e=>e.phase===key).at(-1);
  const reason=issueKinds.includes(last?.kind)?label(last.reason||last.kind):p.status==="not_run"?"未执行":"";
  const evidence=score.count?evidenceAt(d,p.response,p.evidence):reason;
  const tools=p.response?
    '<div class="stage-links">'+btn("locate-response","原始响应 #"+p.response,p.response)+
    (d.status==="finished"&&taskFor(d)?btn("open-review","复核",d.id+":"+p.response):"")+'</div>':"";
  return '<div class="stage-result '+score.tone+'"><span>'+label(key)+'</span>'+
    '<div class="stage-score">'+(score.count?'<b>'+score.count+'</b>':"")+E(score.text)+'</div>'+
    '<p>'+E(evidence)+'</p>'+tools+'</div>';
}
function diagnosis(d){
  const {pair,sides}=d.summary,keys=Object.keys(pair.fields);
  const reports=[],skipped=[];
  for(const side of runSides(d)){
    const {free,same_evidence:other}=sides[side].phases;
    const unavailable=sides[side].timeline.find(e=>e.kind==="unavailable");
    const model=E(d.models[side]||"未配置模型");
    if(unavailable&&!free.response&&!other.response){
      skipped.push('<p class="unscored">'+icon("circle-alert")+'<span>'+sideName(side,d)+' · '+model+'　'+E(label(unavailable.reason||"unavailable"))+'，未计分</span></p>');
      continue;
    }
    const changed=keys.filter(k=>free.recorded_checks?.[k]&&other.recorded_checks?.[k]&&free.recorded_checks[k]!==other.recorded_checks[k]);
    const focus=changed[0]||keys[0];
    const title=focus&&(changed.length||keys.length===1)?(changed.length>1?"等 "+changed.length+" 项结果不同":changed.length?"结果不同":""):"";
    const subject=focus&&(changed.length||keys.length===1)?"「"+criterionTitle(focus,pair.fields[focus])+"」"+title:keys.length+" 项验收";
    reports.push('<section class="stage-report" data-side="'+side+'"><div class="stage-title"><h3>'+model+'</h3>'+
      '<span>'+sideName(side,d)+(pair.simulated?.[side]?" · 模拟运行":"")+'</span><p>'+E(subject)+'</p></div>'+
      '<div class="stage-compare">'+stageKeys.map(k=>stageBlock(d,side,k)).join("")+'</div></section>');
  }
  return '<section class="diagnosis" aria-label="跨阶段对照">'+reports.join("")+skipped.join("")+
    (reports.length?'<p class="diagnosis-note">同证据诊断单独计分。仅凭本次结果无法确定差异原因或给模型排名。</p>':"")+'</section>';
}
function sampleResult(d,e){
  const verdict=d.events.find(v=>v.kind==="verdict"&&v.response===e.seq);
  const phaseData=d.summary.sides[e.side].phases[e.phase];
  const score=scoreFor(verdict?.checks,d.summary.pair.fields);
  const event=d.events.find(v=>v.response===e.seq&&v.kind!=="review");
  const text=score.count?score.count+" "+score.text:label(event?.kind)||"未计分";
  return badge(text,score.tone)+(score.count&&phaseData.response===e.seq?'<small>'+E(evidenceAt(d,e.seq,phaseData.evidence))+'</small>':"");
}
function runDetail(d){
  if(d.loading)return '<section class="loading" role="status">正在读取本地记录…</section>';
  if(d.error)return empty("运行记录暂不可读","请刷新后重试。","file-warning","refresh","刷新");
  const s=d.summary,real=taskFor(d),active=["running","stopping"].includes(d.status);
  const samples=page==="samples";
  let head='<div class="contenthead"><div><h2>'+E(titleFor(d))+'</h2><p class="subline">'+E(d.id.slice(-12))+' · '+(real?"用户任务":"隔离验收样例，不计入能力提升")+'</p></div>'+badge(d.status,active?"blue":"")+'</div>'+
    (active?'<div class="notice">'+(d.status==="stopping"?"停止已请求，当前模型调用仍可能计费。":'正在执行，记录会自动更新。 '+btn("cancel","停止后续调用",d.id))+'</div>':"");
  if(!s)return head+'<p class="small-empty">尚无已完成的验证记录。</p>';
  if(samples){
    const reviews=d.events.filter(e=>e.kind==="review"),replies=d.events.filter(e=>e.kind==="response");
    return head+'<div class="sectionhead"><h3>可见输出审核</h3>'+(real?.purpose==="development"&&d.status==="finished"?btn("export",icon("package-check")+"冻结数据",d.id,"secondary"):"")+'</div>'+
      (replies.length?table(["响应","模型 / 阶段","原始验收","最新决定",""],replies.map(e=>{const review=reviews.filter(r=>r.response===e.seq).at(-1);
        return tr(["#"+e.seq,E(d.models[e.side])+'<small>'+E(label(e.phase))+'</small>',sampleResult(d,e),badge(review?.decision||"待审核",review?.decision==="accept"?"good":""),d.status==="finished"?btn("review","查看与签收",d.id+":"+e.seq):""])})):'<p class="small-empty">本次没有可复核的模型响应。</p>')+
      '<div class="section"><h3>审核账本</h3>'+ (reviews.length?reviews.map(r=>'<details class="trace"><summary>#'+r.seq+' · '+E(r.reviewer)+' · '+E(label(r.decision))+'</summary><p class="prose">'+E(r.reason)+'</p>'+raw(r.correction||"未改写原响应")+raw(r.revalidation)+'</details>').join(""):'<p class="small-empty">没有人工签收记录</p>')+'</div>'+
      '<div class="notice">签收只确认该输出。训练和导出许可需要在数据冻结时单独确认。</div>';
  }
  const fields=Object.keys(s.pair.fields);
  const pairs=runSides(d).map(side=>{
    const p=s.sides[side].phases[phase],events=s.sides[side].timeline.filter(e=>e.phase===phase);
    const errors=events.filter(e=>issueKinds.includes(e.kind));
    const score=scoreFor(p.recorded_checks,s.pair.fields);
    return '<section class="pairside"><small class="muted">'+sideName(side,d)+'</small><h3>'+E(d.models[side]||"未配置模型")+
      badge(score.count?score.count+" "+score.text:active?"待验":score.text,score.tone)+'</h3>'+
      '<p class="subline">'+(events.length?p.requests+' 次调用'+(p.response?" · "+E(label(p.protocol)):""):active?"等待执行":"本阶段未执行")+'</p>'+
      (p.note?'<p class="prose">'+E(p.note)+'</p>':"")+
      (errors.length?'<p class="notice">'+errors.map(e=>E(label(e.kind))+(e.reason?' · '+E(label(e.reason)):"")).join("，")+'</p>':"")+
      '<div class="event-list">'+events.map(e=>'<details class="trace" id="event-'+e.seq+'"><summary>#'+e.seq+' · '+E(label(e.kind))+(e.tool?' · '+E(sourceWord(e.tool)):"")+'</summary>'+raw(e.messages??e.content??e.result??e.checks??e.reason??label(e.kind))+
      (e.kind==="response"&&d.status==="finished"?btn("review","复核这条响应",d.id+":"+e.seq):"")+'</details>').join("")+'</div></section>';
  }).join("");
  return head+(!active&&real?diagnosis(d):"")+
    '<div class="sectionhead"><div class="segmented" role="tablist" aria-label="运行阶段">'+stageKeys.map(p=>'<button role="tab" id="phase-'+p+'" aria-controls="phase-events" tabindex="'+(p===phase?0:-1)+'" aria-selected="'+(p===phase)+'" data-action="phase" data-id="'+p+'">'+label(p)+'</button>').join("")+'</div>'+
    (real?btn("to-samples","进入样本审核",d.id):"")+'</div><div class="pairgrid" id="phase-events" role="tabpanel" aria-labelledby="phase-'+phase+'">'+pairs+'</div>'+
    '<div class="section"><div class="sectionhead"><h3>逐项验收</h3><small class="muted">'+(real?"依据人工冻结的标签":"仅限此隔离任务")+'</small></div>'+
    table(["验收项",...runSides(d).map(side=>sideName(side,d))],fields.map(k=>tr([E(criterionTitle(k,s.pair.fields[k])),...runSides(d).map(side=>badge(s.sides[side].phases[phase].recorded_checks?.[k]||"未计分",s.sides[side].phases[phase].recorded_checks?.[k]==="pass"?"good":"warn"))])))+'</div>';
}
function runView(){
  let list=db.runs.filter(r=>page==="history"?!taskFor(r):!!taskFor(r));
  if(page==="failures"){
    if(!selected&&list.some(r=>details[r.id].loading))return '<section class="loading" role="status">正在读取本地记录…</section>';
    list=list.filter(r=>details[r.id].error||issues(details[r.id]).length||r.id===selected||["running","stopping","failed","interrupted"].includes(r.status));
  }
  list=list.filter(r=>(titleFor(r)+r.models.left+(r.models.right||"")+r.id).toLowerCase().includes(query));
  if(!list.length&&query)return empty("没有匹配的运行","试试其他关键词。","search");
  if(!list.length)return empty(page==="samples"?"还没有待审核的输出":page==="history"?"没有历史验收样例":"没有待分析的失败",page==="failures"?"运行任务后，未通过的判断和调用异常会出现在这里。":"记录会在实际运行后出现。",page==="samples"?"clipboard-check":"scan-search","to-tasks","查看任务");
  const r=list.find(r=>r.id===selected)||list[0];selected=r.id;
  return '<div class="listpane"><div class="listheading">'+E(names[page])+' <span>'+list.length+'</span></div>'+list.map(x=>'<button class="taskrow '+(x.id===selected?"selected":"")+'" data-action="select-run" data-id="'+E(x.id)+'" aria-pressed="'+(x.id===selected)+'"><strong>'+E(titleFor(x))+'</strong><p>'+E(Object.values(x.models).filter(Boolean).join(" / "))+'</p><div class="rowmeta">'+badge(x.status)+'<span class="run-id">'+E(x.id.slice(-8))+'</span>'+ (issues(details[x.id]).length?'<span>'+issues(details[x.id]).length+' 条异常</span>':"")+'</div></button>').join("")+'</div><article class="detail">'+runDetail(details[r.id])+'</article>';
}
function versionsView(){
  const list=db.versions.filter(v=>(v.name+v.candidate.model).toLowerCase().includes(query));
  if(!list.length&&query)return empty("没有匹配的训练版本","试试其他关键词。","search");
  if(!list.length)return empty("尚未接入训练版本","外部训练完成后，登记模型版本、数据批次和训练回执。","box","version","接入训练结果");
  return '<article class="detail full"><div class="contenthead"><div><h2>训练版本</h2><p class="subline">外部产物登记与本地验收分开记录</p></div></div>'+table(["版本","新旧模型","训练数据","验证",""],list.map(v=>{
    const vs=db.validations.filter(x=>x.version_id===v.id);const batch=db.exports.find(e=>e.id===v.export_id);
    return tr(['<b>'+E(v.name)+'</b><small>'+date(v.created_at)+'</small>',E(v.parent.model)+' → '+E(v.candidate.model)+'<small>'+E(v.candidate.provider==="ollama"?"本机 Ollama":"兼容中转")+'</small>',
      E(batch?.manifest.counts.messages||0)+' 条正样本',badge(vs[0]?label(vs[0].outcome):"待验证",vs[0]?.outcome==="improved_on_task"?"good":""),btn("validate","新旧版本验证",v.id)+'<br>'+btn("version-detail","查看回执",v.id)])}))+'</article>';
}
function datasetsView(){
  const list=db.exports.filter(v=>(v.id+(db.tasks.find(t=>t.id===v.task_id)?.title||"")).toLowerCase().includes(query));
  if(!list.length&&query)return empty("没有匹配的批次","试试其他关键词。","search");
  if(!list.length)return empty("还没有冻结的数据批次","先审核真实输出，再确认材料和模型输出的训练、导出许可。","archive","to-samples","前往样本审核");
  return '<article class="detail full handoff-view"><div class="contenthead"><h2>数据交付</h2></div>'+table(["任务 / 批次","正样本 / 偏好对","审核与许可",""],list.map(v=>tr([
    E(db.tasks.find(t=>t.id===v.task_id)?.title||v.task_id)+'<small>'+E(v.id.slice(-12))+' · '+date(v.created_at)+'</small>',
    v.manifest.counts.messages+' / '+v.manifest.counts.preferences,E(v.reviewer)+'<details class="trace"><summary>查看本地导出授权</summary><p class="prose">'+E(v.rights_basis)+'</p></details>',
    btn("handoff-build",icon("package-check")+"准备 TRL 交付",v.id)+"<br>"+btn("download",icon("download")+"原始数据包",v.id)+"<br>"+btn("version","登记训练结果",v.id)])))+
    '<section class="section"><div class="sectionhead"><h3>TRL 交付包</h3><small class="muted">仅本地交付 · 未训练 · 未外传</small></div>'+
    ((db.handoffs||[]).length?table(["来源 / 分词器","样本","预检",""],db.handoffs.filter(h=>list.some(e=>e.id===h.export_id)).map(h=>tr([
      E(h.preflight.tokenizer.model)+'<small>'+E(h.id.slice(-12))+' · '+date(h.created_at)+'</small>',h.preflight.sample_count+' 条 / '+h.preflight.task_family_count+' 个任务族',
      badge(h.status==="ready"?"分词预检通过":"交付已阻止",h.status==="ready"?"good":"bad")+'<small>尚无训练产物</small>',
      btn("handoff-detail","查看分词与溯源",h.id)+(h.status==="ready"?'<br>'+btn("handoff-download",icon("download")+"下载 TRL 包",h.id):"")]))):'<p class="small-empty">尚未准备 TRL 交付包</p>')+'</section>'+
    '<section class="section"><div class="sectionhead"><h3>独立评测准备</h3></div>'+evaluationList(db.tasks.filter(t=>t.purpose==="validation"))+'</section></article>';
}
function evaluationList(tasks){
  return tasks.length?table(["任务","标注状态","执行",""],tasks.map(t=>tr([E(t.title),badge(t.evaluation_source==="codex_draft"?"待人工复核":"人工标注",t.evaluation_source==="codex_draft"?"warn":""),runsFor(t).length+' 次',btn("to-tasks","查看材料与验收项",t.id)]))):'<p class="small-empty">尚未准备独立评测任务</p>';
}
function buildHandoff(id){
  const candidates=db.tasks.filter(t=>t.purpose==="validation");
  show("准备 TRL 本地交付",'<dl class="facts"><dt>固定分词器</dt><dd>Qwen/Qwen3-1.7B</dd><dt>损失范围</dt><dd>仅最后一条已签收回答</dd><dt>超长处理</dt><dd>阻止交付，不截断</dd></dl>'+
    field("max_length","最大序列长度（token）","input","8192","required type=number min=128 max=32768 step=1")+
    '<h3>关联独立评测草案</h3>'+candidates.map(t=>'<label class="check"><input name="eval_task" type="checkbox" value="'+E(t.id)+'">'+E(t.title)+(t.evaluation_source==="codex_draft"?' · 待人工复核':'')+'</label>').join("")+
    '<p class="notice">只在本地转换当前已授权批次。独立评测正文和答案不进入训练包；不下载模型、不训练、不上传。</p>',"运行本地预检",async()=>{
      await post("/api/workbench/exports/"+id+"/handoffs",{max_length:Number(input("max_length").value),evaluation_task_ids:[...$("sheet-form").querySelectorAll('[name="eval_task"]:checked')].map(e=>e.value)});page="datasets";
    });
}
function handoffDetail(id){
  const h=db.handoffs.find(h=>h.id===id),p=h.preflight;
  const errorNames={sequence_exceeds_max_length:"序列超过长度上限，未截断",chat_template_prefix_mismatch:"模板前缀不一致，无法隔离答案",target_roundtrip_mismatch:"分词后无法无损还原签收答案",missing_target_eos:"缺少答案结束符"};
  show("TRL 交付预检",'<div class="sectionhead">'+badge(h.status==="ready"?"分词预检通过":"交付已阻止",h.status==="ready"?"good":"bad")+(h.status==="ready"?btn("handoff-download",icon("download")+"下载 TRL 包",id,"secondary"):"")+'</div>'+
    '<dl class="facts"><dt>分词器</dt><dd>'+E(p.tokenizer.model)+'</dd><dt>固定版本</dt><dd>'+E(p.tokenizer.revision)+'</dd><dt>长度上限</dt><dd>'+p.max_length+' token · 不截断</dd><dt>溯源校验</dt><dd>原批次、签收目标、许可、事件关联一致</dd><dt>监督范围</dt><dd>最终答案和结束符；历史 assistant、工具返回、输入均掩码</dd><dt>训练产物</dt><dd>无</dd></dl>'+
    '<section class="section"><h3>逐样本预检</h3>'+table(["响应 / 作者","总 token","掩码 / 监督","截断","结论"],p.samples.map(s=>{const m=h.sample_map.find(m=>m.sample_id===s.sample_id);return tr([
      '#'+E(m?.response)+'<small>'+E(m?.author==="human"?"人工纠正":m?.model)+'</small>',s.total_tokens??"未计算",(s.masked_tokens??"—")+' / '+(s.supervised_tokens??"—"),s.would_truncate_tokens?'超出 '+s.would_truncate_tokens:s.truncated_tokens??"未计算",badge(s.status==="passed"?"通过":"阻止",s.status==="passed"?"good":"bad")])}))+'</section>'+
    (p.errors.length?'<p class="notice">'+p.errors.map(e=>E(errorNames[e]||e)).join('<br>')+'</p>':"")+
    '<section class="section"><h3>溯源账本</h3>'+table(["响应","审核事件","许可事件","署名"],h.sample_map.map(m=>tr(['#'+m.response,'#'+m.review,'#'+m.rights,E(m.reviewer)])))+'</section>'+
    '<section class="section"><h3>独立评测</h3>'+evaluationList(db.tasks.filter(t=>h.evaluation_tasks.some(e=>e.task_id===t.id)))+'</section>'+
    '<p class="notice">'+p.warnings.map(E).join('<br>')+'</p>'+
    '<details class="trace"><summary>token 范围与校验码</summary>'+raw(p)+'</details><details class="trace"><summary>交付清单与文件 SHA-256</summary>'+raw(h.manifest||{})+'</details>',"",null);
}
function validationsView(){
  const list=db.validations.filter(v=>(db.versions.find(x=>x.id===v.version_id)?.name||"").toLowerCase().includes(query));
  if(!list.length&&query)return empty("没有匹配的验证记录","试试其他关键词。","search");
  if(!list.length)return empty("还没有新旧版本验证","接入真实的新模型版本后，使用预先冻结的验证任务执行对照。","git-compare-arrows","to-versions","查看训练版本");
  return '<article class="detail full"><div class="contenthead"><h2>版本验证</h2></div>'+table(["训练版本 / 验收任务","旧版","新版","结论",""],list.map(v=>{
    const a=v.scores.left,b=v.scores.right;return tr([E(db.versions.find(x=>x.id===v.version_id)?.name||v.version_id)+'<small>'+E(db.tasks.find(x=>x.id===v.task_id)?.title||v.task_id)+'</small>',
      (a.measured?a.passed+"/"+a.count:"不可计分")+'<small>'+a.calls+' 次调用</small>',
      (b.measured?b.passed+"/"+b.count:"不可计分")+'<small>'+b.calls+' 次调用</small>',
      badge(v.outcome,v.outcome==="improved_on_task"?"good":v.outcome==="regressed"?"bad":"")+"<small>仅当前任务；权重身份未核实</small>",btn("open-run","查看证据",v.pair_name)])
  }))+'</article>';
}
function restoreFocus(target){
  if(!target)return;
  if(target.isConnected){target.focus({preventScroll:true});return}
  const replacement=[...$("body").querySelectorAll("[data-action]")].find(el=>el.dataset.action===target.dataset.action&&el.dataset.id===target.dataset.id);
  (replacement||$("sidebar-toggle")).focus({preventScroll:true});
}
let displayed="";
function render(){
  const body=$("body"),focused=body.contains(document.activeElement)?document.activeElement:null;
  const top=body.querySelector(".detail")?.scrollTop||0,listTop=body.querySelector(".listpane")?.scrollTop||0,bodyTop=body.scrollTop;
  const open=[...body.querySelectorAll("details[open][id]")].map(e=>e.id);
  $("page-title").textContent=names[page];document.title=names[page]+" · 闻达";
  $("search").placeholder="搜索"+names[page];
  $("search").setAttribute("aria-label",$("search").placeholder);
  document.querySelectorAll("[data-page]").forEach(b=>{
    b.classList.toggle("active",b.dataset.page===page);
    b.setAttribute("aria-current",b.dataset.page===page?"location":"false");
  });
  const primary=$("primary");
  primary.hidden=!["tasks","versions"].includes(page);
  primary.title=page==="versions"?"接入版本":"新建任务";
  primary.innerHTML=icon("plus")+"<span>"+primary.title+"</span>";
  const runPage=["failures","samples","history"].includes(page);
  if(pendingPair){
    const match=Object.values(details).find(d=>d.summary?.pair?.id===pendingPair);
    if(!match){
      body.innerHTML=Object.values(details).some(d=>d.loading)?'<section class="loading" role="status">正在定位实验记录…</section>':
        empty("暂时找不到这次实验","请确认本机实验记录完整，或刷新后重试。","file-warning","refresh","刷新");
      icons();return;
    }
    selected=match.id;page=taskFor(match)?"failures":"history";pendingPair="";
  }
  const missing=selected&&!query&&((page==="tasks"&&!db.tasks.some(t=>t.id===selected))||(runPage&&!db.runs.some(r=>r.id===selected)));
  const content=missing?empty("没有找到这条记录","请检查链接，或刷新后重试。","file-warning","refresh","刷新"):
    page==="tasks"?taskView():runPage?runView():page==="versions"?versionsView():page==="datasets"?datasetsView():validationsView();
  const route=[page,selected,phase].join("/");
  const same=displayed===route;
  body.innerHTML=content;
  labelTables(body);
  const params=new URLSearchParams();
  if(selected&&page==="tasks")params.set("task",selected);
  if(selected&&runPage)params.set("run",selected);
  if(runPage&&phase==="same_evidence")params.set("phase",phase);
  history.replaceState(null,"","/console/lab"+(params.size?"?"+params:"")+"#"+page);
  if(same)for(const id of open)if($(id))$(id).open=true;
  const detail=body.querySelector(".detail"),list=body.querySelector(".listpane");
  if(detail&&same)detail.scrollTop=top;
  body.scrollTop=same?bodyTop:0;
  if(list){
    if(displayed.split("/")[0]===page)list.scrollTop=listTop;
    const target=list.querySelector(".selected");
    if(target&&!same){
      const outer=list.getBoundingClientRect(),inner=target.getBoundingClientRect();
      if(inner.top<outer.top||inner.bottom>outer.bottom)list.scrollTop+=inner.top-outer.top;
    }
  }
  displayed=route;
  icons();
  restoreFocus(focused);
}
function show(title,html,button,handler){
  lastFocus=document.activeElement;dirty=false;busy=false;submitForm=handler;formerror(null);
  $("sheet-title").textContent=title;$("sheet-content").innerHTML=html;$("sheet-submit").textContent=button;
  $("sheet-cancel").textContent=handler?"取消":"关闭";
  $("sheet-submit").hidden=!handler;$("sheet-submit").disabled=false;$("sheet-cancel").disabled=false;$("save-state").textContent="";
  labelTables($("sheet-content"));icons();$("sheet").showModal();const el=$("sheet-content").querySelector("input:not([type=checkbox]),textarea,select");if(el)setTimeout(()=>el.focus(),40);
}
const field=(name,title,type="input",value="",extra="")=>'<label class="field">'+title+(type==="textarea"?'<textarea name="'+name+'" rows="3" '+extra+'>'+E(value)+'</textarea>':'<input name="'+name+'" value="'+E(value)+'" '+extra+'>')+'</label>';
const sel=(name,title,choices,chosen)=>'<label class="field">'+title+'<select name="'+name+'">'+choices.map(([v,t])=>'<option value="'+E(v)+'" '+(v===chosen?"selected":"")+'>'+E(t)+'</option>').join("")+'</select></label>';
const input=name=>$("sheet-form").elements.namedItem(name);
function criterion(){
  return '<div class="criterion"><div class="criterion-head"><input name="criterion_label" required minlength="2" maxlength="300" aria-label="待核验陈述" placeholder="待核验陈述"><select name="criterion_expected" aria-label="预期判断"><option value="true">成立</option><option value="false">不成立</option></select><button class="icon" type="button" data-action="remove-criterion" title="删除验收项" aria-label="删除验收项">'+icon("minus-circle")+'</button></div><label class="field">验收依据原文<textarea name="criterion_evidence" required minlength="2" rows="2" placeholder="从本次材料中摘录"></textarea></label></div>';
}
function newTask(){
  show("新建任务",field("title","任务名称","input","","required minlength=2 maxlength=100")+
    field("objective","希望完成什么","textarea","","required minlength=5 maxlength=4000")+
    '<div class="fields">'+sel("purpose","任务用途",[["development","开发任务 · 可审核后导出"],["validation","验证专用 · 禁止导出"]],"development")+field("source_name","材料来源","input","","required maxlength=200")+'</div>'+
    '<label class="field">导入资料<input id="material-file" type="file" accept=".txt,.md,.pdf,.docx,.html"></label>'+
    field("material","原始材料","textarea","","required minlength=10 maxlength=18000 rows=5")+
    '<div class="sectionhead"><h3>验收项</h3>'+btn("add-criterion",icon("plus")+"添加")+'</div><div id="criteria">'+criterion()+'</div>'+
    '<p class="notice">验收标签由你确定，不发送给执行模型。任务保存后冻结；验证专用任务应在训练数据交付前建立。</p>',"保存任务",async()=>{
      const rows=[...$("criteria").children].map(r=>({label:r.querySelector('[name=criterion_label]').value,expected:r.querySelector('[name=criterion_expected]').value==="true",evidence:r.querySelector('[name=criterion_evidence]').value}));
      const row=await post("/api/workbench/tasks",{...Object.fromEntries(["title","objective","source_name","material","purpose"].map(k=>[k,input(k).value])),criteria:rows});
      selected=row.id;page="tasks";query="";$("search").value="";
    });
  let readVersion=0;
  $("material-file").onchange=async e=>{
    const field=e.target,version=++readVersion,f=field.files[0];
    if(!f){$("sheet-submit").disabled=false;$("save-state").textContent="";return}
    const latest=()=>field.isConnected&&version===readVersion;
    $("sheet-submit").disabled=true;$("save-state").textContent="正在解析资料…";
    try{const body=new FormData();body.append("file",f);const m=await api("/api/workbench/materials",{method:"POST",body});if(!latest())return;input("material").value=m.material;input("source_name").value=m.source_name;dirty=true;formerror(null)}
    catch(e){if(latest())formerror(e)}finally{if(latest()){$("sheet-submit").disabled=false;$("save-state").textContent=""}}};
}
function modelFields(side,title,{optional=false,initial=""}={}){
  const providers=[["ollama","本机 Ollama"]];
  if(catalog.relay_host)providers.push(["relay","兼容中转"]);
  return '<div><h3>'+title+'</h3>'+sel(side+"_provider","运行位置",providers,"ollama")+
    field(side+"_model","模型标识","input",initial,(optional?'placeholder="留空只运行一个模型"':'required placeholder="选择或填写模型标识"')+
      ' maxlength=120 autocomplete=off list="'+side+'-list"')+'<datalist id="'+side+'-list"></datalist></div>';
}
const authFields=()=>'<div id="cloud-approval" hidden></div>'+
  '<label class="check"><input name="authorize" type="checkbox" required><span id="run-consent"></span></label>';
function approval(cloud,count){
  const region=$("cloud-approval");
  const host=catalog.relay_host;
  region.hidden=!cloud;
  if(!cloud)region.replaceChildren();
  else if(!host){
    region.textContent="此版本使用的中转尚未启用。请先由操作者在服务端配置。";
  }else if(!input("authorize_cloud")||region.dataset.host!==host){
    region.dataset.host=host;
    region.innerHTML=(catalog.configured?"":field("credential","本次中转密钥","input","","required type=password autocomplete=off maxlength=512"))+
      '<label class="check"><input name="authorize_cloud" type="checkbox" required><span>我授权本次付费调用。任务与材料将发送到 '+E(host)+'。</span></label>';
  }
  $("sheet-submit").disabled=!!cloud&&!host;
  input("authorize").checked=false;
  if(input("authorize_cloud"))input("authorize_cloud").checked=false;
  $("run-consent").textContent="确认本次"+(cloud?"":"本机")+(count===1?"单模型运行":"双模型对照")+
    "，最多 "+(4*count)+" 次请求，每次最多 1200 个输出 token，不自动重试。";
}
function consent(){
  const cloud=!!input("authorize_cloud")?.checked;
  return {authorize:input("authorize").checked,...(cloud?{authorize_cloud:true,relay_host:$("cloud-approval").dataset.host}:{})};
}
function wireModels(running){
  const sync=()=>{
    const right=input("right_model");
    const cloud=["left","right"].some(side=>input(side+"_provider").value==="relay");
    if(running){
      right.required=input("right_provider").value==="relay";
      approval(cloud,right.value.trim()||right.required?2:1);
    }
  };
  for(const side of ["left","right"]){
    const model=input(side+"_model"),provider=input(side+"_provider");
    function options(){
      const choices=provider.value==="relay"?catalog.models:catalog.local_models;
      $(side+"-list").replaceChildren(...(choices||[]).map(name=>new Option(name,name)));
    }
    options();
    provider.onchange=()=>{options();model.value="";sync()};
    model.oninput=sync;
  }
  sync();
}
function runTask(id){
  const t=db.tasks.find(x=>x.id===id);
  const unavailable=catalog.local_models?.length?"":'<p class="notice">未检测到可用的本机模型。请启动 Ollama 并确认已安装对话模型，再刷新实验室。</p>';
  show("运行 · "+t.title,'<div class="notice">材料 '+E(t.source_name)+' · '+t.criteria.length+' 项验收 · 预期判断不发给模型</div>'+
    unavailable+'<div class="fields">'+modelFields("left","运行模型",{initial:catalog.local_models?.[0]})+
    modelFields("right","对照模型（可选）",{optional:true})+'</div>'+authFields(),"开始运行",async()=>{
    const ref=side=>({provider:input(side+"_provider").value,model:input(side+"_model").value.trim()});
    const right=ref("right");
    const body={left:ref("left"),right:right.model?right:null,...consent()};
    const r=await post("/api/workbench/tasks/"+id+"/runs",body,input("credential")?.value);selected=r.id;page="failures";
  });
  wireModels(true);
}
function reviewRun(id){
  const [name,seq]=id.split(":"),d=details[name],e=d.events.find(x=>x.seq===Number(seq));
  const req=d.events.find(x=>x.seq===e.request),obs=d.events.filter(x=>x.kind==="observation"&&x.side===e.side&&x.phase===e.phase&&x.seq<e.seq);
  let parsed;try{parsed=JSON.parse(e.content)}catch{try{parsed=JSON.parse(e.content.match(/\x60\x60\x60(?:json)?\s*([\s\S]*?)\x60\x60\x60/)[1])}catch{}}
  const structured=parsed?.answers&&typeof parsed.answers==="object"&&Array.isArray(parsed.evidence);
  const answerFields=structured?Object.entries(d.summary.pair.fields).map(([k,title])=>sel("answer_"+k,E(criterionTitle(k,title)),[["true","成立"],["false","不成立"],["unknown","未确定"]],String(parsed.answers[k]))).join("")+
    field("answer_note","交付说明","textarea",parsed.note||"","maxlength=4000")+field("answer_evidence","证据编号","input",parsed.evidence.join(", "),"maxlength=200"):"";
  const original=structured?'<p class="prose">'+E(parsed.note)+'</p>'+table(["陈述","原判断"],Object.entries(d.summary.pair.fields).map(([k,title])=>tr([E(criterionTitle(k,title)),parsed.answers[k]===true?"成立":parsed.answers[k]===false?"不成立":"未确定"])))+
    '<p class="subline">引用：'+E(parsed.evidence.join("、"))+'</p><details class="trace"><summary>原始响应</summary>'+raw(e.content)+'</details>':raw(e.content);
  show("复核响应 #"+seq,'<div class="notice">'+E(d.models[e.side])+' · '+E(label(e.phase))+'　'+sampleResult(d,e)+'</div><div class="section"><h3>原始输出</h3>'+original+'</div>'+
    '<details class="trace"><summary>该步实际输入与可见证据</summary>'+raw(req.messages)+obs.map(o=>raw(o.result)).join("")+'</details>'+
    '<div class="fields">'+field("reviewer","审核人","input","","required maxlength=100")+
    sel("decision","审核决定",[["","请选择审核决定"],["accept","接受"],["correct","纠正"],["reject","拒绝"],["unknown","暂不能确定"]],"")+'</div>'+
    '<div id="correction-wrap" hidden>'+(structured?answerFields:field("correction","纠正后的完整 JSON","textarea",e.content,"maxlength=18000 rows=6"))+'</div>'+
    field("reason","审核理由","textarea","","required maxlength=1000")+
    '<p class="notice">签收不改写原响应。不允许补入该步尚未看到的证据，也不代表训练或导出授权。</p>',
    "签收",async()=>{
      const replacement=structured?JSON.stringify({answers:Object.fromEntries(Object.keys(d.summary.pair.fields).map(k=>[k,input("answer_"+k).value==="unknown"?"unknown":input("answer_"+k).value==="true"])),
        evidence:input("answer_evidence").value.split(/[,，]/).map(s=>s.trim()).filter(Boolean),note:input("answer_note").value}):input("correction").value;
      await post("/api/pair-lab/runs/"+name+"/reviews",{response:Number(seq),decision:input("decision").value,reviewer:input("reviewer").value,reason:input("reason").value,correction:input("decision").value==="correct"?replacement:null});
      selected=name;page=taskFor(d)?"samples":"history";
    });
  input("decision").required=true;
  input("decision").onchange=()=>{$("correction-wrap").hidden=input("decision").value!=="correct";if(!structured)input("correction").required=input("decision").value==="correct"};
}
function freezeData(id){
  const d=details[id],t=taskFor(d);
  if(!t||t.purpose!=="development")throw Error("验收样例和验证专用任务不能作为训练数据交付。");
  show("冻结训练数据",'<div class="notice">仅包含已签收、通过验收的正样本。模拟输出不会导出。</div>'+
    field("reviewer","授权人","input","","required maxlength=100")+
    field("basis","材料与教师输出的训练、导出许可依据","textarea","","required minlength=5 maxlength=2000")+
    runSides(d).map(side=>'<label class="check"><input name="'+side+'" type="checkbox">'+E(d.models[side])+'</label>').join("")+
    '<label class="check"><input name="consent" type="checkbox" required>我已核实所选材料与模型输出可用于训练和导出，且拥有相应授权。</label>',"冻结数据",async()=>{
      await post("/api/workbench/runs/"+id+"/exports",{reviewer:input("reviewer").value,basis:input("basis").value,sides:runSides(d).filter(s=>input(s).checked),consent:input("consent").checked});page="datasets";selected="";
    });
}
function importVersion(exportId){
  if(!db.exports.length){show("接入训练结果",'<div class="empty">'+icon("archive")+'<h2>尚无已交付的数据批次</h2><p>先审核样本并冻结数据，再关联外部训练产物。</p></div>',"",null);return}
  const batches=db.exports.map(e=>[e.id,(db.tasks.find(t=>t.id===e.task_id)?.title||e.id)+" · "+e.manifest.counts.messages+" 条"]);
  show("接入外部训练结果",field("name","版本名称","input","","required minlength=2 maxlength=100")+
    sel("export_id","训练使用的数据批次",batches,exportId)+
    '<div class="fields">'+modelFields("left","训练前基线")+modelFields("right","训练后版本")+'</div>'+
    field("artifact_sha256","模型产物 SHA-256","input","","required pattern=[a-fA-F0-9]{64} maxlength=64")+
    field("receipt","外部训练回执 / 作业编号","textarea","","required minlength=5 maxlength=4000")+
    field("imported_by","登记人","input","","required maxlength=100")+
    '<p class="notice">闻达不执行训练。此处登记外部产物声明，尚未读取权重或核实训练过程；结果必须另行验证。</p>',"登记版本",async()=>{
      await post("/api/workbench/versions",{name:input("name").value,parent:{provider:input("left_provider").value,model:input("left_model").value},candidate:{provider:input("right_provider").value,model:input("right_model").value},
        export_id:input("export_id").value,artifact_sha256:input("artifact_sha256").value,receipt:input("receipt").value,imported_by:input("imported_by").value});page="versions";selected="";
    });
  wireModels(false);
}
function validateVersion(id){
  const v=db.versions.find(x=>x.id===id),batch=db.exports.find(x=>x.id===v.export_id);
  const tasks=db.tasks.filter(t=>t.purpose==="validation"&&t.created_at<=batch.created_at&&t.material_hash!==batch.material_hash);
  if(!tasks.length){show("新旧版本验证",'<div class="empty">'+icon("shield-alert")+'<h2>没有符合隔离要求的任务</h2><p>需要训练数据冻结前建立、且材料不重合的验证专用任务。不能把新补的题当作原先封存的测试。</p></div>',"",null);return}
  show("验证 · "+v.name,'<dl class="facts"><dt>基线模型</dt><dd>'+E(v.parent.model)+'</dd><dt>新模型</dt><dd>'+E(v.candidate.model)+'</dd></dl>'+
    sel("task_id","封存验证任务",tasks.map(t=>[t.id,t.title]),tasks[0].id)+authFields()+
    '<p class="notice">固定同一任务、工具和预算。同内容指纹会被拦截，近似题及外部训练数据的泄漏仍需人工核对。只报告本任务结果，不自动晋级模型。</p>',"开始验证",async()=>{
      const r=await post("/api/workbench/versions/"+id+"/validations",{task_id:input("task_id").value,...consent()},input("credential")?.value);selected=r.id;page="failures";
    });
  const refreshApproval=()=>approval([v.parent,v.candidate].some(ref=>ref.provider!=="ollama"),2);
  input("task_id").onchange=refreshApproval;
  refreshApproval();
}
async function action(type,id,target){
  banner(null);
  if(type==="new")return newTask();
  if(type==="version")return importVersion(id);
  if(type==="run")return runTask(id);
  if(type==="review"||type==="open-review")return reviewRun(id);
  if(type==="locate-response"){
    const reply=details[selected]?.events.find(e=>e.seq===Number(id)&&e.kind==="response");
    if(!reply)throw Error("这条响应暂时无法读取，请刷新后重试。");
    phase=reply.phase;
    render();
    const row=$("event-"+reply.seq);
    row.open=true;
    row.querySelector("summary").focus({preventScroll:true});
    row.scrollIntoView({block:"center"});
    return;
  }
  if(type==="export")return freezeData(id);
  if(type==="handoff-build")return buildHandoff(id);
  if(type==="handoff-detail")return handoffDetail(id);
  if(type==="validate")return validateVersion(id);
  if(type==="version-detail"){const v=db.versions.find(v=>v.id===id);show(v.name,raw({数据批次:v.export_id,训练前:v.parent,训练后:v.candidate,权重校验码声明:v.artifact_sha256,权重身份已核实:v.artifact_verified,回执:v.receipt,登记人:v.imported_by}),"",null);return}
  if(type==="refresh")return load();
  if(type.startsWith("to-")){if($("sheet").open){dirty=false;$("sheet").close()}return navigate(type.slice(3),id)}
  if(type==="select-task"||type==="select-run"){
    if(id!==selected){history.pushState(null,"",location.href);phase="free"}
    selected=id;render();return;
  }
  if(type==="phase"){
    const previous=target.getBoundingClientRect().top;
    phase=id;render();
    const tab=$("phase-"+phase),detail=tab.closest(".detail");
    tab.focus({preventScroll:true});
    const scroller=detail.scrollHeight>detail.clientHeight?detail:$("body");
    scroller.scrollTop+=tab.getBoundingClientRect().top-previous;
    tab.scrollIntoView({block:"nearest"});
    return;
  }
  if(type==="open-run")return navigate(taskFor(details[id])?"failures":"history",id);
  if(type==="add-criterion"){if($("criteria").children.length>=12)throw Error("最多 12 项验收");$("criteria").insertAdjacentHTML("beforeend",criterion());dirty=true;icons();return}
  if(type==="remove-criterion"){if($("criteria").children.length>1){target.closest(".criterion").remove();dirty=true}return}
  if(type==="cancel"){show("停止后续调用",'<p class="notice">当前请求可能已在执行并计费。停止后不会启动下一轮，已完成记录保留。</p>',"停止后续调用",async()=>{await post("/api/workbench/runs/"+id+"/cancel",{})});return}
  if(type==="download"||type==="handoff-download"){
    target.disabled=true;
    try{
      const r=await fetch("/api/workbench/"+(type==="download"?"exports/":"handoffs/")+id+"/download");if(!r.ok){const x=await r.json();throw Error(friendly(x.detail))}
      const url=URL.createObjectURL(await r.blob()),a=document.createElement("a");a.href=url;a.download=id+(type==="handoff-download"?"-trl":"")+".zip";a.click();setTimeout(()=>URL.revokeObjectURL(url),1500);
    }finally{target.disabled=false}return;
  }
}
document.addEventListener("click",e=>{const b=e.target.closest("[data-action]");if(b)Promise.resolve(action(b.dataset.action,b.dataset.id,b)).catch(e=>$("sheet").open?formerror(e):banner(e))});
document.querySelectorAll("[data-page]").forEach(b=>b.onclick=()=>navigate(b.dataset.page));
$("search").oninput=e=>{query=e.target.value.toLowerCase();render()};
$("primary").onclick=()=>page==="versions"?importVersion():newTask();
$("refresh").onclick=()=>load();
$("sheet-form").addEventListener("input",()=>{dirty=true;formerror(null)});
function closeSheet(){
  if(busy)return;
  if(dirty){$("discard").showModal();return}
  $("sheet").close();
}
$("sheet-close").onclick=closeSheet;$("sheet-cancel").onclick=closeSheet;
$("sheet").addEventListener("cancel",e=>{e.preventDefault();closeSheet()});
$("sheet").addEventListener("close",()=>{$("sheet-content").replaceChildren();dirty=false;submitForm=null;if(!awaitingRefresh){render();restoreFocus(lastFocus)}});
$("keep-editing").onclick=()=>$("discard").close();
$("discard-editing").onclick=()=>{$("discard").close();dirty=false;$("sheet").close()};
$("sheet-form").onsubmit=async e=>{
  e.preventDefault();if(busy||!submitForm||$("sheet-submit").disabled)return;busy=true;formerror(null);$("sheet-submit").disabled=true;$("sheet-cancel").disabled=true;$("save-state").textContent="正在保存…";
  try{await submitForm();dirty=false;query="";$("search").value="";$("announce").textContent="已保存到本地记录";busy=false;awaitingRefresh=true;$("sheet").close();await load()}
  catch(e){
    if(input("authorize"))input("authorize").checked=false;
    if(input("authorize_cloud"))input("authorize_cloud").checked=false;
    formerror(e);
  }finally{awaitingRefresh=false;busy=false;$("sheet-submit").disabled=false;$("sheet-cancel").disabled=false;$("save-state").textContent=""}
};
window.addEventListener("beforeunload",e=>{if(dirty){e.preventDefault();e.returnValue=""}});
window.addEventListener("popstate",()=>{restoreRoute();query="";$("search").value="";render()});
document.addEventListener("keydown",e=>{if((e.metaKey||e.ctrlKey)&&e.key==="f"&&!$("sheet").open){e.preventDefault();$("search").focus()}});
document.addEventListener("keydown",e=>{
  const tabs=e.target.closest('[role="tablist"]');if(!tabs||!["ArrowLeft","ArrowRight","Home","End"].includes(e.key))return;
  e.preventDefault();const buttons=[...tabs.querySelectorAll('[role="tab"]')],n=buttons.indexOf(e.target);
  const next=e.key==="Home"?0:e.key==="End"?buttons.length-1:(n+(e.key==="ArrowRight"?1:-1)+buttons.length)%buttons.length;
  buttons[next].click();document.querySelectorAll('[role="tablist"] [role="tab"]')[next]?.focus();
});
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

initSidebar();icons();load(true);
