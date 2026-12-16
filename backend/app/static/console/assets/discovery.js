"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const ui = (tag, text, cls) => {
    const e = document.createElement(tag);
    if (text != null) e.textContent = text;
    if (cls) e.className = cls;
    return e;
  };
  const icon = name => {
    const i = ui("i");
    i.dataset.lucide = name;
    return i;
  };
  async function read(path, body) {
    const options = body ? {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)} : {};
    const res = await fetch(path, {...options, cache:"no-store"});
    if (!res.ok) {
      const error = await res.json().catch(()=>({}));
      throw Error(typeof error.detail==="string" ? error.detail : "无法读取本机数据");
    }
    return res.json();
  }

  const names = {change:"版本对读", missing:"证据不足", conflict:"资料冲突", correction:"纠错回放"};
  const root = $("showcase");
  const offline = $("offline-replay");
  function showExample(replay, past, chosen) {
    const data = replay.cases[chosen];
    const kind = data.id;
    const changing = kind === "change", correcting = kind === "correction";
    root.replaceChildren();
    const bar = ui("div",null,"example-bar"), tabs = ui("div",null,"scenes");
    const stamp = ui("span", "真实记录回放", "replay-badge");
    stamp.prepend(icon("circle-play"));
    for (const [i,sample] of replay.cases.entries()) {
      const b = ui("button", names[sample.id]);
      b.dataset.case = sample.id;
      b.setAttribute("aria-pressed",String(i===chosen));
      b.onclick = () => {showExample(replay,past,i);root.querySelector('[aria-pressed=true]').focus({preventScroll:true})};
      tabs.append(b);
    }
    bar.append(tabs,stamp);
    const panel = ui("div",null,"evidence-desk");
    const top = ui("div",null,"case-top");
    const prompt=ui("div");
    prompt.append(ui("small","示例问题   /   0"+(chosen+1)),ui("h2",data.question));
    top.append(prompt);
    if (changing) {
      const comparison = ui("div", null, "compare-num");
      for(const [i,d] of data.documents.entries()) {
        const days = d.lines[2].match(/\d+/)[0];
        const stat = ui("span",days);
        stat.append(ui("small","天"));
        if(i)comparison.append(icon("move-right"));
        comparison.append(stat);
      }
      top.append(comparison);
    }
    panel.append(top);
    const sheets = ui("div",null,"sample-sheets");
    for (const [di,d] of data.documents.entries()) {
      const paper = ui("section", null, "paper");
      const caption = ui("div",null,"paper-header");
      caption.append(icon("file-text"),ui("strong",d.name),ui("small",d.version));
      paper.append(caption);
      for (const [i,line] of d.lines.entries()) {
        const ref = "D"+(di+1)+":L"+(i+1);
        const hit = data.refs.includes(ref);
        const p = ui("div", null, "paper-line"+(hit?" cited":""));
        const sentence = ui("span");
        if (changing && hit) {
          line.split(/(\d+ 天)/).forEach(part=>sentence.append(/^\d+ 天$/.test(part) ? ui("mark",part) : document.createTextNode(part)));
        } else sentence.textContent = line;
        p.append(ui("small",String(i+1).padStart(2,"0")),sentence);
        paper.append(p);
      }
      paper.title="SHA-256 · "+data.hashes[di];
      sheets.append(paper);
    }
    panel.append(sheets);
    if (correcting) {
      const sample = ui("details",null,"wrong");
      sample.append(ui("summary","展开当时的错误回答 · "+past.model),ui("p",past.answer),ui("small",past.run_id));
      panel.append(sample);
    }
    const conclusion=ui("div",null,"example-note");
    const result = {change:"两份同名文件的第 3 行不同。各自的原文和版本都已保留。",
      missing:"资料没有约定逾期扣款金额，核验结果为证据不足。",
      conflict:"第 1 行允许带出，第 3 行禁止带出。两条规定同时保留。",
      correction:"旧版把餐费当成了交通补助。复测时，闻达判定现有证据不足。"};
    conclusion.append(icon(changing?"check-check":"scan-search"),ui("span",result[kind]));
    panel.append(conclusion);
    const row=ui("div",null,"demo-actions");
    const record=ui("details",null,"sample-record");
    const summary=ui("summary",replay.model+"  ·  "+data.calls.length+" 次调用  ·  "+(data.duration_ms/1000).toFixed(1)+" 秒");
    summary.title="查看本次运行的真实回执";
    const chain=ui("ol");
    data.events.forEach(e=>chain.append(ui("li",e.label)));
    record.append(summary,chain,ui("code",data.run_id),ui("code","模型 SHA-256 · "+replay.digest));
    if (offline) {
      row.append(record);
      root.append(bar,panel,row);
      window.lucide?.createIcons({root});
      return;
    }
    const form=ui("form",null,"try-it");
    let days;
    if(changing){
      const change=ui("label","修订为");
      days=ui("input");days.id="example-days";days.value="88";days.min="1";days.max="999";days.type="number";days.required=true;
      change.append(days,document.createTextNode("天"));
      form.append(change);
    }
    const button = ui("button",changing?"用新数字核验":"用本机模型核验","primary");
    button.id="try-example";button.append(icon("arrow-up-right"));
    const feedback=ui("p",null,"demo-error");feedback.setAttribute("role","status");
    form.append(button);
    form.onsubmit=async e=>{
      e.preventDefault();
      if(button.disabled)return;
      const input={key:kind,days:days?days.valueAsNumber:58};
      const controls=[...root.querySelectorAll(".scenes button"),...form.elements];
      feedback.textContent="";
      controls.forEach(b=>b.disabled=true);
      const restore=()=>controls.forEach(b=>b.disabled=false);
      try{
        const model=await read("/api/notebooks/verification-model");
        if(!model.ok)throw Error("请先启动本机 Ollama 并配置核验模型。历史回放仍可查看。");
        const obj=await read("/api/library/example",input);
        const pendingKey="wenda-pending-"+obj.book;
        let request_id=sessionStorage.getItem(pendingKey);
        if(!request_id){
          request_id=crypto.randomUUID();
          sessionStorage.setItem(pendingKey,request_id);
          try{
            await read("/api/verifications",{request_id,question:obj.question,book_id:obj.book,documents:obj.documents});
          }catch(error){
            const existing=await read("/api/verifications/requests/"+request_id).catch(()=>null);
            if(!existing)throw error;
          }
        }
        window.addEventListener("pageshow",restore,{once:true});
        location.assign("/console/knowledge?project="+obj.book+"&verify=1");
      }catch(e){feedback.textContent=e.message;restore()}
    };

    row.append(record,form);
    root.append(bar,panel,row,feedback);
    window.lucide?.createIcons({root});
  }
  if (offline) {
    showExample(JSON.parse(offline.textContent),JSON.parse($("offline-error").textContent),0);
    return;
  }
  let ready=false;
  async function examples(){
    if(ready)return;
    ready=true;
    try{
      const [replay,past]=await Promise.all(["replay","wrong-answer"].map(file=>read("/console/assets/"+file+".json")));
      showExample(replay,past,0);
    }catch(e){root.textContent="无法读取示例记录。";ready=false;console.error(e)}
  }

  let searching=false;
  async function lookup(books) {
    if(searching)return;
    searching=true;
    const scope=$("lookup-scope"),mode=$("lookup-mode");
    scope.add(new Option("全部资料",""));
    books.forEach(b=>scope.add(new Option(b.title,b.id)));
    $("lookup-status").textContent=books.length?"":"请先在「我的资料」添加文件。";
    $("lookup-input").focus();
    const service=await read("/api/library/models").catch(()=>({models:[]}));
    for(const model of service.models)mode.add(new Option("语义 + 全文 · "+model,model));
  }
  function searchLink(item,match) {
    // The notebook document id pins the project, filename, version and original hash.
    // Positions are Unicode code points, not UTF-16 units. Keep the search text off the URL.
    const params=new URLSearchParams({project:item.project,match:item.document_id,line:item.line,sha256:item.sha256});
    if(Number.isSafeInteger(item.start_offset)&&Number.isSafeInteger(item.end_offset)){
      params.set("start_offset",item.start_offset);
      params.set("end_offset",item.end_offset);
      if(match){
        const offset=item.start_offset+Array.from(item.quote.slice(0,match.index)).length;
        params.set("focus_start",offset);
        params.set("focus_end",offset+Array.from(match[0]).length);
      }
    }
    return "?"+params;
  }
  $("lookup-form").onsubmit=async e=>{
    e.preventDefault();
    const form=e.currentTarget, q=$("lookup-input").value.trim(), project=$("lookup-scope").value;
    const embedding=$("lookup-mode").value, list=$("lookup-list"), msg=$("lookup-status");
    if(!q||$("lookup-run").disabled)return;
    list.replaceChildren();
    msg.textContent=embedding?"正在本机计算向量并检索…":"正在检索…";
    const lock=b=>Array.from(form.elements).forEach(el=>el.disabled=b);
    lock(true);
    try{
      const res=await read("/api/library/search",{q,project,embedding});
      msg.textContent=res.items.length?res.documents+" 份文件 · "+res.passages+" 个片段"+
        (embedding?" · "+res.embedded+" 个片段参与语义排序":""):"没有匹配的原文";
      const literal=new RegExp(q.replace(/[.*+?^${}()|[\]\\]/g,"\\$&"),"iu");
      for(const item of res.items){
        const link=ui("a",null,"lookup-item");
        const match=literal.exec(item.quote);
        link.href=searchLink(item,match);
        const top=ui("div");
        top.append(icon("file-text"),ui("strong",item.name),ui("small",item.version+" · 第 "+item.line+" 行"));
        if(item.cosine!==null)top.append(ui("small","语义相似度 "+item.cosine.toFixed(2)));
        const text=ui("p");
        if(!match)text.textContent=item.quote;
        else text.append(item.quote.slice(0,match.index),ui("mark",match[0]),item.quote.slice(match.index+match[0].length));
        link.append(top,text);
        list.append(link);
      }
      window.lucide?.createIcons({root:list});
    }catch(e){msg.textContent=e.message}
    finally{lock(false)}
  };
  document.addEventListener("discovery",e=>e.detail.lookup?lookup(e.detail.libraryRows):examples());
})();
