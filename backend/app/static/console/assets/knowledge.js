"use strict";
(() => {
  const $=id=>document.getElementById(id), root="/api/notebooks";
  let book="", data, modelList=[], catalog, view="conversation", controller=null, generation=0;
  let pending=null, uploading=false, returnTo=null, sourceTicket=0, previousOpen=false;
  const status=s=>{$("status").textContent=s};
  function node(tag,text,cls){const el=document.createElement(tag);el.textContent=text??"";if(cls)el.className=cls;return el}
  function btn(text,handler,cls){const b=node("button",text,cls);b.type="button";b.onclick=()=>run(handler);return b}
  async function run(fn){try{await fn()}catch(e){status(e.name==="AbortError"?"已停止；未保存不完整回答。":e.message)}}
  async function request(path,options){const r=await fetch(root+path,options);
    if(!r.ok){const e=await r.json().catch(()=>({}));throw Error(typeof e.detail==="string"?e.detail:"请求失败："+r.status)}return r}
  const json=(path,options)=>request(path,options).then(r=>r.json());
  const post=d=>({method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(d)});
  const ico=name=>{const i=document.createElement("i");i.dataset.lucide=name;return i};
  function icons(){window.lucide?.createIcons()}
  function controls(){
    const busy=!!controller||uploading;
    for(const k of ["start-check","new","upload","left","right","swap","configure","import","skill","models"])$(k).disabled=busy;
    $("model").disabled=busy||!!data?.assistant;
    $("send").disabled=busy||!$("left").value||!$("model").value;
    $("compare").disabled=busy||!$("model").value;$("stop").hidden=!controller;
    $("swap").disabled=busy||!$("right").value;$("compare").hidden=!$("right").value;
    $("question").readOnly=!!controller;syncCheck();
  }
  function opt(el,value,label){el.add(new Option(label,value))}
  function pickModel(wanted){const el=$("model");el.replaceChildren();modelList.forEach(p=>p.models.forEach(m=>opt(el,p.provider+"/"+m,m+" · "+p.provider)));
    if([...el.options].some(o=>o.value===wanted))el.value=wanted;
    else if(wanted){opt(el,"","原模型不可用，请重新选择");el.value=""}
    if(!el.length)opt(el,"","无可用本地模型");controls()}
  function assigned(){const a=data?.assistant;return a?a.provider+"/"+a.model:""}
  async function models(){modelList=await json("/models");pickModel(assigned()||$("model").value||localStorage.getItem("wenda-private-model"));
    if(book&&view==="conversation"&&!$("model").value){$("settings").open=true;status("没有可用的本地模型。请启动本地服务，再点「重新检测模型」。")}}
  // General navigation and recently used documents.
  const params=()=>new URLSearchParams(location.search);
  const drawer=matchMedia("(max-width:800px)");
  function nav(open){
    const small=drawer.matches;
    document.body.classList.toggle("drawer",small&&open);
    document.body.classList.toggle("collapsed",!small&&!open);
    $("shade").hidden=!(small&&open);
    $("desk").inert=small&&open;
    $("toggle").setAttribute("aria-expanded",String(open));
    if(small&&open)$("close-rail").focus();
  }
  nav(!drawer.matches);
  drawer.addEventListener("change",()=>nav(!drawer.matches));
  $("toggle").onclick=()=>nav($("toggle").getAttribute("aria-expanded")!=="true");
  $("close-rail").onclick=$("shade").onclick=()=>{nav(false);$("toggle").focus()};
  document.addEventListener("keydown",e=>{
    if(e.key==="Escape"&&document.body.classList.contains("drawer"))$("shade").click();
  });
  let libraryRows=[], recentChecks=[],newCheck=false,opening="";
  const fmt=new Intl.DateTimeFormat("zh-CN",{month:"short",day:"numeric",hour:"2-digit",minute:"2-digit",hour12:false});
  const stamp=d=>fmt.format(new Date(d));
  const href=(project,id)=>"?project="+encodeURIComponent(project)+(id?"&run="+encodeURIComponent(id):"");
  function showBooks(expanded=false){
    const q=$("find-books").value.trim().toLowerCase();
    const matches=libraryRows.filter(b=>b.title.toLowerCase().includes(q));
    $("books").replaceChildren();
    const cap=libraryPage||newCheck?32:4;
    for(const x of matches.slice(0,expanded?Math.max(cap,Number(expanded)):cap)){
      const a=node("a"),icon=node("span","","file-icon");
      icon.append(ico("files"));a.href=href(x.id)+(newCheck?"&verify=1":"");a.title=x.title+" · "+stamp(x.created_at);
      a.append(icon,node("strong",x.title,"book-title"),node("small",stamp(x.created_at)),ico("chevron-right"));
      $("books").append(a);
    }
    const count=Math.max(cap,Number(expanded)||0);
    if(matches.length>count){
      const more=btn("再显示 "+Math.min(32,matches.length-count)+" 份资料",()=>{
        showBooks(count+32);
        $("books").querySelectorAll("a")[count]?.focus();
      },"more");$("books").append(more);
    }
    $("empty").hidden=matches.length>0;
    $("empty").textContent=q?"没有匹配的资料":"还没有读过的资料";
    icons();
  }
  $("find-books").oninput=()=>showBooks();
  async function library(id){
    const rows=await json("");
    book=rows.some(x=>x.id===id)?id:"";
    const historyPage=!book&&params().has("history");
    libraryPage=!book&&!historyPage&&params().has("library");
    $("library-link").classList.toggle("current",libraryPage);
    $("health").hidden=!!book;
    if(historyPage){
      $("filter-status").value=params().get("status")||"all";
      if(!$("filter-status").value)$("filter-status").value="all";
      historyPageNo=Math.min(10000000,Math.max(1,parseInt(params().get("page"),10)||1));
      $("find-runs").value=history.state?.query||"";
    }
    const recent=book||localStorage.getItem("wenda-recent-book");
    libraryRows=rows.reverse().sort((a,b)=>Number(b.id===recent)-Number(a.id===recent));
    $("all-runs").classList.toggle("current",historyPage);
    $("all-docs").classList.toggle("current",!historyPage&&!libraryPage&&!book);
    $("recent").replaceChildren();
    $("recent-block").hidden=!rows.length;
    for(const x of libraryRows.slice(0,8)){
      const a=node("a");a.href=href(x.id);a.title=x.title;
      a.classList.toggle("current",x.id===book);a.append(ico("file-text"),node("span",x.title));
      $("recent").append(a);
    }
    $("history-view").hidden=!historyPage;
    $("home").hidden=!!book||historyPage;
    $("active").hidden=!book;$("configure").hidden=!book;
    $("crumb-title").hidden=!book&&!historyPage;
    $("crumb-title").href=historyPage?"?history=1":"/console/knowledge";
    $("crumb-title").textContent=historyPage?"核验记录":"我的资料";
    if(book){
      localStorage.setItem("wenda-recent-book",book);
      $("question").value=sessionStorage.getItem("wenda-question-"+book)||"";
      $("check-question").value=sessionStorage.getItem("wenda-check-"+book)||"";
      await refresh();
    } else if(id){opening="";status("没有找到这份资料。");showBooks()}
    else if(!historyPage) showBooks();
    icons();
    if(!opening)await loadChecks();
  }
  async function refresh(){const n=++generation,key=book,d=await json("/"+key);if(key!==book||generation!==n)return;data=d;$("title").textContent=d.book.title;
    const prev=d.turns.filter(x=>x.kind==="answer").at(-1);
    const saved=JSON.parse(localStorage.getItem("wenda-docs-"+key)||"null")||prev?.document_ids||[];
    for(const [i,id] of ["left","right"].entries()){const el=$(id);el.replaceChildren();if(i)opt(el,"","不对照");d.documents.forEach(x=>opt(el,x.id,x.version+" · "+x.name));
      const target=saved[i]??(i===0?d.documents[0]?.id:d.documents.length===2?d.documents[1]?.id:"");if([...el.options].some(o=>o.value===target))el.value=target}
    pickModel(assigned()||localStorage.getItem("wenda-private-model")||(prev?prev.provider+"/"+prev.model:""));showAssistant();render()}
  function showAssistant(){const a=data.assistant, el=$("skill");el.replaceChildren();$("skill-field").hidden=!a;
    $("assistant-name").textContent=a?a.name:"尚未配置";$("assistant-meta").textContent=a?a.model+" · "+a.skills.length+" 项技能":"";
    for(const key of a?.skills||[]){const s=catalog.skills.find(s=>s.key===key);if(s)opt(el,key,s.name+" · "+s.version)}
    const chosen=localStorage.getItem("wenda-skill-"+book);if([...el.options].some(o=>o.value===chosen))el.value=chosen}
  $("skill").onchange=()=>localStorage.setItem("wenda-skill-"+book,$("skill").value);
  function choice(parent,value,label,description,checked){const l=node("label","","choice"),c=document.createElement("input");c.type="checkbox";c.value=value;c.checked=checked;
    l.append(c,node("span",label),node("small",description));parent.append(l)}
  $("configure").onclick=()=>run(async()=>{retireSource();await models();const a=data.assistant;$("assistant-error").textContent="";
    $("aname").value=a?.name||"";$("arole").value=a?.role||"";$("amodel").replaceChildren(...[...$("model").options].map(o=>o.cloneNode(true)));$("amodel").value=$("model").value;
    $("askills").replaceChildren();$("atools").replaceChildren();
    catalog.skills.forEach(s=>choice($("askills"),s.key,s.name+" · "+s.version,s.source,a?.skills.includes(s.key)??false));
    catalog.tools.forEach(t=>choice($("atools"),t.name,t.description,"项目内只读",a?.allowed_tools.includes(t.name)??false));
    $("assistant-dialog").showModal()});
  $("assistant-form").onsubmit=async e=>{e.preventDefault();const sel=$("amodel").value,i=sel.indexOf("/");
    const checked=id=>[...$(id).querySelectorAll(":checked")].map(c=>c.value);const skills=checked("askills");
    if(!skills.length){$("assistant-error").textContent="请至少选择一项技能。";return}
    $("save-assistant").disabled=true;try{await json("/"+book+"/assistant",{...post({name:$("aname").value,role:$("arole").value,provider:sel.slice(0,i),model:sel.slice(i+1),
      skills,allowed_tools:checked("atools"),previous_revision:data.assistant?.id||null}),method:"PUT"});$("assistant-dialog").close();await refresh();status("")}
    catch(err){$("assistant-error").textContent=err.message}finally{$("save-assistant").disabled=false}};
  function remember(){localStorage.setItem("wenda-docs-"+book,JSON.stringify([$("left").value,$("right").value]))}
  function mobile(){return matchMedia("(max-width:720px)").matches}
  function hideSource(){
    ++sourceTicket;$("source").hidden=true;$("source").removeAttribute("open");document.querySelector("main").classList.remove("reading");
    $("workspace").inert=false;document.querySelector("header").inert=false;$("rail").inert=false;
    if(returnTo){const b=returnTo.button.isConnected?returnTo.button:[...document.querySelectorAll(".ref,.proof")].find(el=>el.dataset.link===returnTo.key);
      if(b){const prev=b.closest(".previous");if(prev)prev.open=true;b.focus({preventScroll:true});
        window.scrollBy(0,b.getBoundingClientRect().top-returnTo.top)}returnTo=null}
  }
  function retireSource(){
    ++sourceTicket;
    if(!$("source").hidden)hideSource();
    if(history.state?.citation)history.replaceState({},"",location.href);
  }
  function closeSource(){if(history.state?.citation)history.back();else hideSource()}
  let shownLocation=location.pathname+location.search;
  function showLocation(path,state={}){
    history.replaceState(state,"",path);
    shownLocation=location.pathname+location.search;
  }
  function preserveRun(){
    if(current&&params().get("run")===current.run_id&&!history.state?.citation){
      history.pushState({}, "", location.href);
    }
    retireSource();
  }
  window.addEventListener("popstate",e=>{
    if(shownLocation!==location.pathname+location.search){
      clearTimeout(timer);pollId++;sourceTicket++;location.reload();return;
    }
    if(!$("source").hidden)hideSource();
    if(e.state?.citation){
      const b=[...document.querySelectorAll("[data-link]")].find(b=>b.dataset.link===e.state.citation&&b.getClientRects().length);
      if(b)b.click();else history.replaceState({},"",location.href);
    }
  });
  function sourceLayout(){if($("source").hidden)return;$("workspace").inert=mobile();document.querySelector("header").inert=mobile();$("rail").inert=mobile()}
  matchMedia("(max-width:720px)").addEventListener("change",sourceLayout);
  const invalidSource="引用与保存的原文不一致，无法定位。";
  function searchSlice(url,lines,line){
    const hasRange=url.has("start_offset")||url.has("end_offset");
    const hasFocus=url.has("focus_start")||url.has("focus_end");
    if(!lines[line-1]?.trim())throw Error(invalidSource);
    if(!hasRange&&!hasFocus)return null; // Older links pin only a version and line.
    if(!url.get("sha256"))throw Error(invalidSource);
    // Python offsets count Unicode code points from the start of the extracted text.
    // Split at newlines first to preserve empty lines and astral characters.
    const chars=Array.from(lines[line-1]);
    const base=line===1?0:Array.from(lines.slice(0,line-1).join("\n")).length+1;
    const offset=key=>{
      const number=url.get(key);
      if(!/^\d{1,9}$/.test(number))throw Error(invalidSource);
      return Number(number)-base;
    };
    const start=offset("start_offset"),end=offset("end_offset");
    const from=hasFocus?offset("focus_start"):start,to=hasFocus?offset("focus_end"):end;
    if(start<0||end>chars.length||from<start||to>end||from>=to)throw Error(invalidSource);
    const part=(a,b)=>chars.slice(a,b).join("");
    return {before:part(0,start),prefix:part(start,from),focus:part(from,to),
      suffix:part(to,end),after:part(end)};
  }
  async function source(c,button){const ticket=++sourceTicket,d=await json("/"+book+"/documents/"+c.document_id);if(ticket!==sourceTicket||d.id!==c.document_id||!button.isConnected||!button.getClientRects().length)return;
    const lines=d.text.split("\n");
    if(c.sha256&&c.sha256!==d.sha256||!c.lookup&&!lines[c.line-1]?.includes(c.quote))throw Error(invalidSource);
    const slice=c.lookup?searchSlice(c.lookup,lines,c.line):null;
    returnTo={button,key:button.dataset.link,top:button.getBoundingClientRect().top};
    $("srctitle").textContent=d.version+" · "+d.name;$("hash").textContent="文档 SHA-256："+d.sha256;
    const area=$("original");area.replaceChildren();let hit;
    lines.forEach((s,i)=>{
      const p=node("p",s);p.dataset.line=i+1;
      if(i+1===c.line){
        p.className="hit";hit=p;
        if(slice){
          const fragment=node("span","","search-fragment");
          hit=node("mark",slice.focus);
          fragment.append(slice.prefix,hit,slice.suffix);
          p.replaceChildren(slice.before,fragment,slice.after);
          p.classList.add("partial");
        }
      }
      area.append(p);
    });
    $("line-info").textContent="第 "+c.line+" 行";$("source").hidden=false;$("source").setAttribute("open","");
    document.querySelector("main").classList.add("reading");sourceLayout();
    if(!history.state?.citation)history.pushState({citation:button.dataset.link},"",location.href);
    else history.replaceState({citation:button.dataset.link},"",location.href);
    if(!mobile())window.scrollBy(0,button.getBoundingClientRect().top-returnTo.top);
    if(hit){
      const rect=hit.getBoundingClientRect();
      const padding=Math.max(0,(area.clientHeight-rect.height)/2);
      area.scrollTop=rect.top-area.getBoundingClientRect().top+area.scrollTop-padding;
    }
    $("source").querySelector("button").focus({preventScroll:true})}
  $("source").querySelector("[data-close]").onclick=closeSource;
  document.addEventListener("keydown",e=>{if(e.key==="Escape"&&!$("source").hidden){e.preventDefault();closeSource()}});
  function answer(el,t){const p=node("p","");const refs=new Map(t.citations.map(c=>["["+c.ref+"]",c]));
    for(const part of t.answer.split(/(\[D\d+:L\d+\]|`[^`\n]+`)/)){const c=refs.get(part);if(c){const pair=new Set(t.citations.map(r=>r.document_id)).size===2;
      const b=btn((c.version?c.version+" · ":pair?(c.ref.startsWith("D1:")?"第一份 · ":"第二份 · "):"")+"原文 · "+c.line+" 行",()=>source(c,b),"ref");
      b.dataset.ref=c.ref;b.dataset.link=t.id+"-"+c.ref;b.title=c.name+" · "+c.version+" · "+c.quote;p.append(b)
    }else if(part.startsWith("`")&&part.endsWith("`"))p.append(node("code",part.slice(1,-1)));
    else for(const s of part.split(/(\*\*[^*\n]+\*\*)/))p.append(s.startsWith("**")&&s.endsWith("**")?node("strong",s.slice(2,-2)):document.createTextNode(s))}el.append(p)}
  function render(){const feed=$("feed");feed.replaceChildren();$("ask").hidden=view!=="conversation";for(const id of ["notes","conversation","verify"])$(id).setAttribute("aria-pressed",String(id===view));
    if(view==="verify"){controls();return}
    const rows=view==="notes"?data.notes:data.turns;if(!rows.length&&view==="notes")feed.append(node("p","还没有保存的笔记","muted"));
    const historyCount=view==="conversation"?Math.max(0,rows.length-1):0;const prev=node("details","","previous");
    if(historyCount){prev.open=previousOpen;prev.append(node("summary","之前的对话（"+historyCount+"）"));feed.append(prev);prev.ontoggle=()=>{if(prev.isConnected)previousOpen=prev.open}}
    rows.forEach((t,i)=>{const el=node("article","");el.dataset.id=t.id;if(t.kind==="legacy"){el.append(node("small","旧版闻达导入 · 未验证引用"));t.messages.forEach(m=>el.append(node("p",(m.role==="user"?"提问：":"旧版回答：")+m.content)))}
      else{el.append(node("h3",t.question));answer(el,t);if(t.execution_id)receipt(el,t);
        if(view==="conversation"){const b=btn(data.notes.some(n=>n.turn_id===t.id)?"查看笔记":"存为笔记",async()=>{
          const saved=data.notes.find(n=>n.turn_id===t.id);if(saved){view="notes";render();feed.querySelector('[data-id="'+saved.id+'"]')?.scrollIntoView({block:"center"});return}
          b.disabled=true;try{const n=await json("/"+book+"/turns/"+t.id+"/note",{method:"POST"});data.notes.push(n);b.textContent="查看笔记"}finally{b.disabled=false}
        });el.append(b)}}(i<historyCount?prev:feed).append(el)});
    if(pending&&view==="conversation")feed.append(pending);
    $("question").placeholder=rows.length?"接着问点什么？":"你想从文件里了解什么？";controls()}
  async function upload(files){
    if(opening||controller||uploading||submitting||isBusy(current)||lostId)return;retireSource();const list=[...files];if(!list.length)return;
    if(list.length>2)throw Error("每次可添加一份或两份文件。");
    for(const f of list){if(!/\.(txt|md|pdf|docx|html)$/i.test(f.name)||!f.size||f.size>4000000)throw Error(f.name+"：请选择 4 MB 以内的 TXT、Markdown、PDF、DOCX 或 HTML 文件。")}
    uploading=true;controls();status("正在读取文件…");let target=book, ids=[],failure="";
    try{if(!target){const title=list.length===2&&list[0].name===list[1].name?list[0].name+" · 两版对照":list.map(f=>f.name).join("、");target=(await json("",post({title:title.slice(0,120)}))).id}
      for(const [i,f] of list.entries()){const form=new FormData();form.append("file",f);form.append("version","文件 "+((data?.documents.length||0)+i+1));
        const d=await json("/"+target+"/documents",{method:"POST",body:form});ids.push(d.id)}
    }catch(e){failure=e.message}finally{uploading=false;controls()}
    if(target){const prev=view==="verify"?"":$("left").value;
      if(ids.length&&current){current=null;pollId++;clearTimeout(timer)}if(ids.length)localStorage.setItem("wenda-docs-"+target,JSON.stringify(ids.length===1?(prev&&prev!==ids[0]?[prev,ids[0]]:[ids[0],""]):ids));
      view=(newCheck||view==="verify")?"verify":"conversation";showLocation(href(target)+(view==="verify"?"&verify=1":""));newCheck=false;await library(target)}
    status(failure?(ids.length?"已添加 "+ids.length+" 份；":"")+failure:"");if(!failure){if(!$("model").value)await models();$(view==="verify"?"check-question":"question").focus({preventScroll:true})}
  }
  $("new").onclick=$("upload").onclick=()=>$("uploads").click();
  $("start-check").onclick=()=>{
    newCheck=!newCheck;
    if(!libraryRows.length){newCheck=true;$("uploads").click();return}
    $("home-title").textContent=newCheck?"选择核验资料":"我的资料";
    $("books-title").textContent=newCheck?"已有资料":"继续阅读";
    $("start-check").replaceChildren(ico(newCheck?"x":"list-checks"),document.createTextNode(newCheck?"取消":"新建核验"));
    $("start-check").classList.toggle("primary",!newCheck);
    $("start-check").setAttribute("aria-pressed",String(newCheck));
    $("find-books").value="";showBooks();showChecks();status("");
    if(newCheck)$("find-books").focus({preventScroll:true});
  };
  $("uploads").oncancel=()=>{if(!libraryRows.length)newCheck=false};
  $("uploads").onchange=()=>{const files=Array.from($("uploads").files);$("uploads").value="";run(()=>upload(files)).finally(()=>{if(!libraryRows.length)newCheck=false})};
  for(const id of ["drop-home","drop-active"]){const el=$(id);
    el.ondragover=e=>{e.preventDefault();if(!uploading&&!controller)el.classList.add("dragging")};
    el.ondragleave=e=>{if(!el.contains(e.relatedTarget))el.classList.remove("dragging")};
    el.ondrop=e=>{e.preventDefault();el.classList.remove("dragging");run(()=>upload(e.dataTransfer.files))}}
  $("import").onclick=()=>{$("field").hidden=true;$("edtitle").textContent="导入旧聊天";$("file").accept=".json";$("file").required=true;$("file").value="";err.textContent="";$("editor").showModal()};
  $("edit").onsubmit=e=>{e.preventDefault();run(async()=>{const f=new FormData();f.append("file",$("file").files[0]);await json("/"+book+"/legacy",{method:"POST",body:f});
    $("editor").close();view="conversation";await refresh();status("")}).then(()=>{if($("editor").open)err.textContent=$("status").textContent})};
  const err=node("p","");err.id="edit-error";err.setAttribute("role","alert");$("edit").append(err);
  document.querySelectorAll("dialog [data-close]").forEach(b=>b.onclick=()=>b.closest("dialog").close());
  ["conversation","notes","verify"].forEach(id=>$(id).onclick=()=>switchMode(id));
  $("swap").onclick=()=>{retireSource();const left=$("left").value;$("left").value=$("right").value;$("right").value=left;remember();controls()};
  $("left").onchange=$("right").onchange=()=>{retireSource();remember();controls()};
  $("models").onclick=()=>run(models);$("model").onchange=()=>{localStorage.setItem("wenda-private-model",$("model").value);controls()};
  $("question").oninput=()=>sessionStorage.setItem("wenda-question-"+book,$("question").value);
  const compareQuestion="比较这两份文件，列出最重要的变化，并分别引用两份原文。";
  $("compare").onclick=()=>{switchMode("conversation");
    if(data.assistant?.skills.includes("version_review@1.0.0")){$("skill").value="version_review@1.0.0";$("skill").onchange()}submit(true)};
  $("stop").onclick=()=>controller?.abort();
  $("ask").onsubmit=e=>{e.preventDefault();submit(false)};
  function submit(comparing){if(controller)return;run(async()=>{
    const oldDraft=$("question").value,question=comparing?compareQuestion:oldDraft.trim(),ids=[$("left").value,$("right").value].filter(Boolean),sel=$("model").value,i=sel.indexOf("/");
    if(!question||!ids.length||i<1)throw Error("请选择本地模型、文档并输入问题。");if(new Set(ids).size!==ids.length)throw Error("对照需要两个不同版本。");
    if(comparing&&!oldDraft){$("question").value=question;$("question").oninput()}
    pending=node("article","");const draft=node("p","");pending.append(node("h3",question),node("small","正在阅读原文…"),draft);$("feed").append(pending);
    if(comparing)pending.scrollIntoView({block:"nearest"});
    controller=new AbortController();controls();status("");let saved=false;
    try{const a=data.assistant;const r=await request("/"+book+"/ask",{...post({question,provider:sel.slice(0,i),model:sel.slice(i+1),documents:ids,compare:ids.length===2,
      ...(a?{assistant_revision:a.id,skill_key:$("skill").value}:{})}),signal:controller.signal});
      const reader=r.body.getReader(),decoder=new TextDecoder();let buffer="";
      while(true){const {done,value}=await reader.read();buffer+=decoder.decode(value,{stream:!done});let pos;
        while((pos=buffer.indexOf("\n"))>=0){const msg=JSON.parse(buffer.slice(0,pos));buffer=buffer.slice(pos+1);
          if(msg.type==="delta")draft.append(document.createTextNode(msg.data));if(msg.type==="error")throw Error(msg.data);if(msg.type==="saved")saved=true}if(done)break}
      if(!saved)throw Error("连接中断，未收到保存回执。");$("question").value=comparing?oldDraft:"";$("question").oninput();remember();localStorage.setItem("wenda-private-model",sel)
    }finally{controller=null;pending.remove();pending=null;controls();if(saved)await refresh()}})}
  const isBusy=r=>r&&["running","queued"].includes(r.status);
  const checkURL="/api/verifications";
  const descriptions={completed:"有原文支持",failed:"核验失败",insufficient:"证据不足",queued:"排队中",running:"核验中",cancelled:"已停止",interrupted:"已中断"};
  const why={conflict:"资料冲突",model_unavailable:"模型不可用",timeout:"核验超时",budget_exhausted:"预算耗尽",evidence_missing:"原始记录不完整"};
  const badge=r=>node("span",why[r.reason]||descriptions[r.status]||r.status,"badge "+r.status);
  let current=null,submitting=false,timer=0,pollId=0,listId=0,lostId="";
  const pendingKey=()=>"wenda-pending-"+book;
  const draftKey=()=>"wenda-check-"+book;
  const selected=()=>[$("left").value,$("right").value].filter(Boolean);
  async function verification(path="",options={}){
    const r=await fetch(checkURL+path,{...options,signal:AbortSignal.timeout(15000)});
    if(!r.ok){
      const d=await r.json().catch(()=>({}));
      const error=new Error(typeof d.detail==="string"?d.detail:"核验请求失败 ("+r.status+")");
      error.code=r.status;throw error;
    }
    return r.json();
  }
  let historyPageNo=1,historyTask=0,historyClock=0,libraryPage=false,followed=null;
  let recentTotal=0,extraCount=0;
  const isHistory=()=>!$("history-view").hidden;
  const discover=()=>!book&&!isHistory()&&!libraryPage&&!newCheck;
  const isDashboard=()=>discover()&&!params().has("demo")&&!params().has("search");
  const titles=r=>(r.documents||[]).map(d=>d.name+" · "+d.version).join("、");
  const activeLabel=r=>r.progress?.label||descriptions[r.status];
  const preview=r=>isBusy(r)?activeLabel(r):r.answer?.split("\n")[0]||r.message||why[r.reason]||"";
  function updateHome(){
    const dashboard=isDashboard(), using=dashboard&&!!libraryRows.length;
    const lookup=discover()&&params().has("search");
    const demo=!lookup&&discover()&&(params().has("demo")||!libraryRows.length);
    $("showcase").hidden=!demo;
    $("lookup-form").hidden=!lookup;
    $("lookup").classList.toggle("current",lookup);
    $("open-showcase").classList.toggle("current",demo&&params().has("demo"));
    $("all-docs").classList.toggle("current",dashboard);
    $("workspace").classList.toggle("discover",demo);
    $("start-check").hidden=lookup||demo;
    $("book-section").hidden=lookup||(demo&&params().has("demo"));
    if(demo||lookup)document.dispatchEvent(new CustomEvent("discovery",{detail:{lookup,libraryRows}}));
    $("workspace").classList.toggle("returning",using);
    $("workspace").classList.toggle("history",isHistory());
    $("home-title").textContent=lookup?"检索原文":demo?"核验工作台":newCheck?"选择核验资料":using?"工作台":"我的资料";
    $("books-title").textContent=newCheck?"已有资料":using?"我的资料":"继续阅读";
    $("attention").hidden=!dashboard||!extraCount;
    $("attention").textContent="需关注 "+extraCount;
    const el=$("resume");
    el.hidden=true;el.replaceChildren();
    if(!using)return;
    let first=recentChecks.find(isBusy)||followed||recentChecks[0];
    if(!first)return;
    const a=node("a","","resume-card"),top=node("div","","resume-top");
    const important=isBusy(first);
    a.dataset.run=first.run_id;a.href=href(first.book_id,first.run_id);
    top.append(ico(important?"loader-circle":"history"),node("span",important?"正在核验":first===followed?"上次查看":"上次核验"),node("time",(first===followed&&!important?"核验于 ":"")+stamp(first.created_at)),badge(first));
    const info=node("div","","resume-info");
    info.append(top,node("h2",first.question));
    const text=preview(first);
    if(text)info.append(node("p",text.slice(0,132)+(text.length>132?"…":"")));
    const file=node("small","","from");file.append(ico("file-text"),node("span",titles(first)));
    const go=node("span",important?"查看进度":"查看记录","go");go.append(ico("arrow-right"));
    info.append(file);a.append(info,go);el.append(a);el.hidden=false;
    return first.run_id;
  }
  function showChecks(){
    const all=isHistory(),dashboard=isDashboard(),featured=updateHome();
    const rows=recentChecks.filter(r=>r.run_id!==current?.run_id&&r.run_id!==featured);
    $("run-block").hidden=!!(book&&view!=="verify")||(!book&&!all&&!dashboard)||(!all&&!rows.length&&!(dashboard&&libraryRows.length));
    $("recent-heading").hidden=all;
    const list=$("runs"),focused=list.contains(document.activeElement)?document.activeElement.dataset.run:null;
    list.replaceChildren();
    if(!rows.length){
      const message=all?($("find-runs").value||$("filter-status").value!=="all"?"没有匹配的记录":"还没有核验记录"):featured?"其余记录会显示在这里":"还没有核验记录";
      list.append(node("p",message,"muted"));
    }
    for(const r of all?rows:rows.slice(0,5)){
      const a=node("a"),info=node("div","","run-info"),meta=node("small","","run-meta");
      a.href=href(r.book_id,r.run_id);a.dataset.run=r.run_id;
      const text=preview(r);
      if(text)info.append(node("span",text.slice(0,86)+(text.length>86?"…":""),"preview"));
      meta.append(node("span",titles(r)),node("time",stamp(r.created_at)));
      info.prepend(node("strong",r.question));info.append(meta);
      a.append(info,badge(r),ico("chevron-right"));list.append(a);
      if(focused===r.run_id)a.focus({preventScroll:true});
    }
    $("paging").hidden=!all||recentTotal<=20;
    $("found").textContent="共 "+recentTotal+" 条";
    $("page-number").textContent=historyPageNo+" / "+Math.max(1,Math.ceil(recentTotal/20));
    $("prev-page").disabled=historyPageNo<=1;
    $("next-page").disabled=historyPageNo*20>=recentTotal;
    icons();
  }
  function historyRoute(){
    if(!isHistory())return;
    const q=new URLSearchParams({history:"1"});
    if($("filter-status").value!=="all")q.set("status",$("filter-status").value);
    if(historyPageNo>1)q.set("page",historyPageNo);
    // Keep the search phrase out of URLs, logs, and clipboard links.
    showLocation("?"+q,{query:$("find-runs").value});
  }
  function findChecks(page=1,wait=0){
    clearTimeout(historyTask);clearTimeout(historyClock);listId++;
    historyPageNo=page;historyRoute();
    $("runs").setAttribute("aria-busy","true");
    historyTask=setTimeout(()=>loadChecks(),wait);
  }
  $("find-runs").oninput=()=>findChecks(1,160);
  $("filter-status").onchange=()=>findChecks();
  $("prev-page").onclick=()=>findChecks(Math.max(1,historyPageNo-1));
  $("next-page").onclick=()=>findChecks(historyPageNo+1);
  async function loadChecks(){
    const seq=++listId,all=isHistory(),dashboard=isDashboard();
    clearTimeout(historyClock);
    if(!all&&!dashboard&&!book){showChecks();return}
    const query=new URLSearchParams({page_size:all?"20":"6",page:all?String(historyPageNo):"1",include_answer:"1"});
    if(book)query.set("book_id",book);
    if(all){query.set("q",$("find-runs").value.trim());query.set("status",$("filter-status").value)}
    try{
      const [response,attention]=await Promise.all([verification("/history?"+query),
        dashboard?verification("/history?status=unresolved&page_size=1").catch(()=>null):null]);
      if(seq!==listId)return;
      if(all&&response.page>1&&!response.items.length){
        findChecks(Math.max(1,Math.ceil(response.total/20)));return;
      }
      recentChecks=response.items;recentTotal=response.total;extraCount=attention?.total||0;
      followed=null;
      const last=dashboard&&localStorage.getItem("wenda-last-verification");
      if(last&&/^run_v[a-f0-9]+$/.test(last)){
        followed=recentChecks.find(row=>row.run_id===last)||await verification("/"+last).catch(()=>null);
        if(seq!==listId)return;
      }
      showChecks();
      if((all||dashboard)&&[...recentChecks,followed].some(isBusy)){
        historyClock=setTimeout(()=>{if(!document.hidden)loadChecks()},2000);
      }
    }catch(e){
      if(seq===listId){
        $("runs").replaceChildren(btn("重新读取核验记录",loadChecks));
        $("run-block").hidden=!!book&&view!=="verify";
        $("paging").hidden=true;$("found").textContent="";
      }
    }finally{if(seq===listId)$("runs").removeAttribute("aria-busy")}
  }
  document.addEventListener("visibilitychange",()=>{
    if(!document.hidden&&!book&&(isHistory()||isDashboard()))loadChecks();
  });
  function syncCheck(){
    const checking=view==="verify";
    const frozen=!!(checking&&(current||submitting||lostId||opening));
    $("workspace").classList.toggle("opening",!!opening);
    for(const key of ["conversation","notes","configure"] )$(key).disabled=!!opening||!!controller||uploading;
    $("verification").hidden=!checking;
    $("check-form").hidden=!!(current||lostId||opening);
    $("result").hidden=!current&&!lostId&&!opening;
    $("check-submit").disabled=!!opening||submitting||!$("left").value||uploading||!!controller;
    $("check-question").readOnly=submitting;
    $("feed").hidden=checking;
    $("compare").hidden=checking||!$("right").value;
    $("drop-active").hidden=view==="notes"||!!opening||!!(checking&&current);
    $("upload").hidden=view==="notes";
    $("import").hidden=checking||view==="notes";
    $("upload").disabled=!!(opening||isBusy(current)||submitting||controller||uploading||lostId);
    for(const id of ["left","right","swap"]){
      $(id).disabled=frozen||!!controller||uploading||(id==="swap"&&!$("right").value);
    }
    $("verify").disabled=!!opening||!!controller||uploading;
    if(frozen&&current?.documents){
      $("left").value=current.documents[0]?.id||"";$("right").value=current.documents[1]?.id||"";
    }
    if(book)$("run-block").hidden=!checking||!recentChecks.some(r=>r.run_id!==current?.run_id);
  }
  function route(r){
    showLocation(href(book,r?.run_id)+(r?"":view==="verify"?"&verify=1":""));
  }
  function switchMode(id){
    retireSource();
    view=id;status("");render();
    if(id!=="verify"){showLocation(href(book));return}
    route(current);
    if(!current)$("check-question").focus({preventScroll:true});
  }
  function fresh(){
    preserveRun();
    clearTimeout(timer);pollId++;
    const old=current;current=null;
    if(old&&!$("check-question").value&&old.status!=="completed"){$("check-question").value=old.question;$("check-question").oninput()}
    remember();showChecks();switchMode("verify");$("check-question").focus();
  }
  function eventList(r){
    const ol=node("ol","","events");
    for(const ev of r.progress?.events||[]){
      const row=node("li","","event"),clock=node("time",new Date(ev.at).toLocaleTimeString("zh-CN",{hour12:false}));
      row.dataset.phase=ev.phase;clock.dateTime=ev.at;
      const label=ev.phase==="completed"?descriptions.completed:ev.label;
      row.append(clock,node("span",label));
      if(ev.iteration>0&&!["completed","failed","cancelled","insufficient","interrupted"].includes(ev.phase)){
        row.append(node("small","第 "+ev.iteration+" 轮"));
      }
      ol.append(row);
    }
    return ol;
  }
  function updateProgress(r){
    const section=$("result").querySelector(".live-progress");
    if(!section||!r.progress)return;
    const id=r.progress.events.at(-1)?.at;
    if(section.dataset.tick===id)return;
    section.dataset.tick=id;
    section.replaceChildren(eventList(r));
  }
  function evidenceDetails(r){
    const d=r.details||{}, box=node("details","","details"), list=node("dl");
    box.append(node("summary","执行记录 · "+(r.model||"未配置模型")+" · "+r.call_count+" 次调用"));
    const add=(label,value)=>{if(value)list.append(node("dt",label),node("dd",value))};
    add("创建时间",new Date(r.created_at).toLocaleString("zh-CN"));
    add("资料版本",r.documents.map(x=>x.name+" · "+x.version).join("、"));
    add("复核",d.review_reason);
    if(!isBusy(r))add("结束原因",why[r.reason]||r.message||descriptions[r.status]);
    for(const call of d.calls||[]){
      const u=call.inference?.usage||call.usage||{};
      const usage=u.completion_tokens?" · 输出 "+u.completion_tokens+" tokens":"";
      add(call.purpose==="grounding_check"?"复核模型":"摘录模型",call.model+usage);
    }
    for(const [k,label] of Object.entries({goal_id:"目标",run_id:"运行编号",context_packet_id:"输入包",
      snapshot_id:"状态快照",eval_case_id:"评测用例",eval_run_id:"评测",verification_record_id:"核验记录",
      decision_record_id:"决策记录",trace_id:"执行追踪",retry_of:"原运行"}))add(label,r[k]||d[k]);
    for(const c of r.citations||[])add("证据 · "+c.ref,c.evidence_id);
    const a=node("a","查看运行时间线");a.href="/console/system?run="+encodeURIComponent(r.run_id)+"#run-timeline";
    if(r.reason!=="evidence_missing"&&r.progress?.events?.length>1)box.append(eventList(r));
    if(r.duration_ms!=null)add("核验耗时",(r.duration_ms/1000).toFixed(1)+" 秒");
    box.append(list,a);return box;
  }
  function drawResult(r){
    const el=$("result"),head=node("div","","outcome");
    el.replaceChildren();el.dataset.state=r.status;el.dataset.run=r.run_id;
    head.append(badge(r),node("small",stamp(r.created_at)));
    const copy=btn("复制链接",async()=>{
      const url=new URL(href(book,r.run_id),location.href).href;
      try{await navigator.clipboard.writeText(url);copy.textContent="已复制"}
      catch{const input=node("input");input.readOnly=true;input.value=url;head.append(input);input.select()}
    });
    head.append(copy);
    el.append(head,node("h2",r.question));
    if(r.answer){
      const answer=node("p","","conclusion");
      for(const part of r.answer.split(/(\d+(?:\.\d+)?\s*(?:天|小时|个月|元|周|件|字符|分钟|%|MB|GB))/g)){
        answer.append(/^\d+(?:\.\d+)?\s*(?:天|小时|个月|元|周|件|字符|分钟|%|MB|GB)$/.test(part)?node("strong",part):document.createTextNode(part));
      }
      el.append(answer);
    }
    if(r.message&&!isBusy(r)&&(!r.answer||r.message.includes("片段")))el.append(node("p",r.message,"muted"));
    if(isBusy(r))el.append(node("p",titles(r),"muted"));
    if(!isBusy(r)&&r.reason!=="evidence_missing"&&r.progress?.events?.length>1){
      const flow=node("div","","check-flow");
      const labels={retrieval:"检索",inference:"提取",review:"复核",retry:"重试",completed:"通过",insufficient:r.reason==="conflict"?"冲突":"缺证",failed:"失败",interrupted:"中断",cancelled:"停止"};
      for(const event of r.progress.events){
        if(!labels[event.phase])continue;
        const step=node("span",labels[event.phase]);step.title=event.label;flow.append(step);
      }
      if(r.duration_ms!=null)flow.append(node("small",(r.duration_ms/1000).toFixed(1)+" 秒"));
      el.append(flow);
    }
    if(r.citations?.length){
      el.append(node("h3",r.reason==="conflict"?"冲突原文":"原文依据"));
      const proofs=node("div","",r.citations.length===2?"two-proofs":"proofs");
      el.append(proofs);
      for(const c of r.citations){
        const b=btn("",()=>source(c,b),"proof");b.dataset.link=r.run_id+"-"+c.ref;
        const title=node("div","","row");
        title.append(ico("file-text"),node("span",c.name+" · "+c.version+" · 第 "+c.line+" 行"),ico("chevron-right"));
        b.append(title);
        if(r.citations.length>1||!r.answer||!r.answer.includes(c.quote.trim()))b.append(node("p",c.quote));
        proofs.append(b);
      }
    }
    const actions=node("div","","actions");
    if(!isBusy(r)&&r.reason!=="evidence_missing"){
      const rerun=node("a","纠错与复验","recheck-link");
      rerun.href="/console/recheck?run="+encodeURIComponent(r.run_id);
      rerun.prepend(ico("list-restart"));actions.append(rerun);
    }
    if(isBusy(r)){
      el.append(node("div","","live-progress"));
      const cancel=btn("停止核验",async()=>{
        cancel.disabled=true;
        const ticket=++pollId;clearTimeout(timer);
        try{await accept(await verification("/"+r.run_id+"/cancel",{method:"POST"}),ticket)}
        catch{if(ticket===pollId)lost(r.request_id)}
      });
      actions.append(cancel);
    }else{
      el.append(evidenceDetails(r));
      if(r.documents.length===1&&data.documents.length>1&&r.reason!=="evidence_missing"){
        const alternate=btn("换版核验",()=>{
          const others=data.documents.filter(d=>d.id!==r.documents[0].id);
          fresh();
          $("left").value=others.length===1?others[0].id:"";
          $("right").value="";
          $("check-question").value=r.question;$("check-question").oninput();
          remember();controls();$("left").focus();
        });
        alternate.prepend(ico("arrow-left-right"));actions.append(alternate);
      }
      if(r.status!=="completed"&&r.reason!=="evidence_missing")actions.append(btn("重新核验",()=>begin(r)));
      const b=btn("新建核验",fresh,"primary");b.prepend(ico("plus"));actions.append(b);
    }
    el.append(actions);icons();
  }
  function lost(requestId){
    lostId=requestId;submitting=false;syncCheck();
    $("result").hidden=false;$("check-form").hidden=true;
    $("result").replaceChildren(node("p","连接中断，尚未确认核验结果。","muted"),
      btn("查询原核验",()=>recover(requestId,++pollId)));
    $("verify").disabled=false;
  }
  async function recover(id,ticket){
    try{
      const r=await verification("/requests/"+encodeURIComponent(id));
      if(r.request_id!==id)throw Error("原请求编号不符");
      if(ticket===pollId)await accept(r,ticket);
    }catch(e){
      if(ticket!==pollId)return;
      if(e.code===404){
        submitting=false;lostId="";current=null;sessionStorage.removeItem(pendingKey());
        syncCheck();status("没有查到原核验，请确认后再提交。");
      }else lost(id);
    }
  }
  async function accept(r,ticket){
    if(ticket!==pollId)return;
    if(r.book_id!==book)throw Error("核验与当前资料不符。");
    submitting=false;
    const redraw=!!lostId||!current||current.run_id!==r.run_id||current.status!==r.status;
    current=r;lostId="";opening="";
    if(view==="verify"&&redraw)localStorage.setItem("wenda-last-verification",r.run_id);
    if(sessionStorage.getItem(pendingKey())===r.request_id){
      sessionStorage.removeItem(pendingKey());
      if($("check-question").value.trim()===r.question){$("check-question").value="";sessionStorage.removeItem(draftKey())}
    }
    clearTimeout(timer);
    if(view==="verify"&&!(history.state?.citation&&params().get("run")===r.run_id))route(r);
    if(redraw){
      syncCheck();drawResult(r);showChecks();
      if(!isBusy(r)&&view==="verify"&&$("result").contains(document.activeElement))$("result").focus({preventScroll:true});
    }
    if(isBusy(r)){
      updateProgress(r);
      timer=setTimeout(async()=>{
        try{
          const next=await verification("/"+r.run_id);
          if(next.run_id!==r.run_id)throw Error("核验编号不匹配。");
          await accept(next,ticket);
        }catch{if(ticket===pollId)lost(r.request_id)}
      },1000);
    }else await loadChecks();
  }
  async function begin(retry){
    if(opening||submitting||controller||uploading||isBusy(current))return;
    const documents=retry?retry.documents.map(d=>d.id):selected();
    const question=retry?retry.question:$("check-question").value.trim();
    if(!question||!documents.length||new Set(documents).size!==documents.length){
      status("请选择资料并输入问题。对照时需选择两份不同的文件。");return;
    }
    if(retry)preserveRun();
    const existing=sessionStorage.getItem(pendingKey());
    if(existing)return recover(existing,++pollId);
    const id=crypto.randomUUID(), ticket=++pollId;
    sessionStorage.setItem(pendingKey(),id);
    submitting=true;status("");syncCheck();
    $("check-submit").textContent="提交中…";
    $("result").querySelectorAll("button").forEach(b=>b.disabled=true);
    try{
      const r=await verification("",post({book_id:book,documents,question,request_id:id,retry_of:retry?.run_id}));
      if(r.request_id!==id)throw Error("核验请求编号不匹配。");
      await accept(r,ticket);
    }catch(e){
      if(ticket!==pollId)return;
      if(e.code>=400&&e.code<500){
        submitting=false;sessionStorage.removeItem(pendingKey());
        syncCheck();if(current)drawResult(current);status(e.message);
      }else await recover(id,ticket);
    }finally{$("check-submit").replaceChildren(ico("scan-line"),document.createTextNode("开始核验"));icons()}
  }
  $("check-form").onsubmit=e=>{e.preventDefault();run(()=>begin(null))};
  $("check-question").oninput=()=>sessionStorage.setItem(draftKey(),$("check-question").value);
  window.addEventListener("pagehide",()=>{clearTimeout(timer);clearTimeout(historyTask);clearTimeout(historyClock);listId++;pollId++});
  window.addEventListener("pageshow",e=>{if(e.persisted){if(book)location.reload();else loadChecks()}});
  let checkingModel=false;
  async function detectModel(){
    if(checkingModel)return;
    checkingModel=true;
    let result;
    try{result=await json("/verification-model",{signal:AbortSignal.timeout(10000)})}
    catch{result={ok:false,reason:"暂时无法检测本机模型"}}
    for(const key of ["model-check","health"]){
      const control=$(key);
      control.classList.toggle("unavailable",!result.ok);
      control.querySelector("span").textContent=result.ok?result.model+" · 本机":(result.model||"核验模型")+" · 不可用";
      control.title=(result.reason?result.reason+"  ":"")+"重新检测核验模型";
    }
    checkingModel=false;
  }
  $("model-check").onclick=$("health").onclick=detectModel;
  async function openRun(id){
    const ticket=++pollId;
    opening=id;
    syncCheck();
    $("result").replaceChildren(node("p","正在读取核验记录…","muted"));
    try{
      const target=await verification("/"+encodeURIComponent(id));
      if(ticket!==pollId)return;
      if(target.run_id!==id||target.book_id!==book)throw Error("原记录与资料不匹配。");
      await accept(target,ticket);
    }catch(e){
      if(ticket!==pollId)return;
      const retry=node("div","","read-error");
      retry.append(node("p",e.code===404?"没有找到原核验记录。":"暂时无法读取原核验记录。","muted"),btn("读取原记录",()=>openRun(id)));
      $("result").replaceChildren(retry);
      loadChecks();
    }
  }
  async function init(){
    detectModel();
    const url=params();
    if(history.state?.citation&&!url.has("match"))showLocation(location.href);
    if(url.has("verify")||url.has("run"))view="verify";
    if(url.has("project"))$("home").hidden=true;
    if(url.has("run")&&url.has("project"))opening=url.get("run")||"missing";
    catalog=await json("/assistant-catalog").catch(()=>({skills:[],tools:[]}));
    await library(url.get("project"));
    if(!book)opening="";
    let lookupError="";
    if(book&&url.has("match")&&!opening){
      const doc=data.documents.find(x=>x.id===url.get("match"));
      const line=Number(url.get("line"));
      if(!doc||!Number.isSafeInteger(line)||line<1||(url.has("sha256")&&url.get("sha256")!==doc.sha256)){
        lookupError=invalidSource;
      }else{
        $("left").value=doc.id;$("right").value="";controls();
        const item={document_id:doc.id,sha256:doc.sha256,line,lookup:url};
        const btnHit=btn("查看命中原文 · 第 "+line+" 行",()=>source(item,btnHit),"proof");
        btnHit.dataset.link="search-"+doc.id+"-"+line;
        $("active").querySelector(".tabs").before(btnHit);
        try{await source(item,btnHit)}catch(e){lookupError=e.message}
      }
    }
    if(book){
      const last=sessionStorage.getItem(pendingKey());
      if(opening)await openRun(opening);
      else if(last&&!url.has("match")){view="verify";render();await recover(last,++pollId)}
    }
    try{await models()}catch{if(book&&view==="conversation")status("未能读取本机模型，请重新检测。")}
    if(lookupError)status(lookupError);
  }
  icons();run(init);

  function receipt(el,t){const id=t.execution_id,summary=data.assistant_results?.find(r=>r.execution_id===id);
    const box=node("details","","receipt"),title=node("summary",summary?summary.assistant+" · "+summary.skill+" · 执行记录":"执行记录");
    box.append(title);el.append(box);const project=book;box.ontoggle=async()=>{if(!box.open||box.dataset.loaded)return;
      try{const r=await json("/"+project+"/assistant-executions/"+id),a=r.execution.profile,s=r.execution.skill;
        box.append(node("small",s.source+" · "+s.name+" "+s.version+" · "+a.model),node("small","本轮角色："+a.role));const list=node("ol","");
        for(const c of r.calls){const out=c.output;
          const detail=c.status!=="completed"?c.error:(out.sha256?out.version+" · "+out.name+" · "+out.lines+" 行":"旧版 "+out.old_changed_lines+" 行 / 新版 "+out.new_changed_lines+" 行发生变化");
          list.append(node("li",c.label+"："+detail))}box.append(list);box.dataset.loaded="1"
      }catch(err){status(err.message)}}}
})();
