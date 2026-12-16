(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  const run = params.get("run"), root = "/api/rechecks";
  const path = root + "/" + encodeURIComponent(run || "");
  const labels = {supported:"有原文支持", insufficient:"证据不足", conflict:"资料冲突",
    failed:"未计分", pending:"待复验", passed:"复验通过", mismatch:"未通过", running:"复验中"};
  const tones = {supported:"completed", passed:"completed", conflict:"insufficient",
    insufficient:"insufficient", mismatch:"insufficient", failed:"failed", running:"running"};
  const date = text => new Date(text).toLocaleString("zh-CN", {hour12:false});
  let data, chosen = params.get("correction") || "", busy = false, dirty = false, timer, seq = 0;
  let docs = [], page = 1, shown = 80;
  const picked = new Set();
  const narrow = matchMedia("(max-width:800px)");
  function nav(open) {
    document.body.classList.toggle("drawer", narrow.matches && open);
    document.body.classList.toggle("collapsed", !narrow.matches && !open);
    $("shade").hidden = !narrow.matches || !open;
    $("toggle").setAttribute("aria-expanded", String(open));
  }
  $("toggle").onclick = () => nav($("toggle").getAttribute("aria-expanded") !== "true");
  $("shade").onclick = $("close-rail").onclick = () => nav(false);
  narrow.addEventListener("change", () => nav(!narrow.matches));
  document.addEventListener("keydown", e => {if (e.key === "Escape" && narrow.matches) nav(false)});
  nav(!narrow.matches);
  window.lucide?.createIcons();

  function node(tag, text = "", cls = "") {
    const n = document.createElement(tag);
    n.textContent = text;
    if (cls) n.className = cls;
    return n;
  }
  function link(text, href, cls) {
    const a = node("a", text, cls);
    a.href = href;
    return a;
  }
  function badge(status) {return node("span", labels[status], "badge " + (tones[status] || ""))}
  function resultHref(r) {
    return "/console/knowledge?" + new URLSearchParams({project:r.book_id, run:r.run_id});
  }
  function pageHref(id, correction) {
    return "/console/recheck?" + new URLSearchParams({run:id, correction});
  }
  async function api(url, body) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 20000);
    try {
      const response = await fetch(url, {cache:"no-store", signal:controller.signal,
        ...(body ? {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)} : {})});
      const result = await response.json();
      if (!response.ok) {
        throw new Error(typeof result.detail === "string" ? result.detail : "请核对选择的内容。");
      }
      return result;
    } finally {clearTimeout(timeout)}
  }
  function error(e) {
    $("loading").hidden = true;
    $("error").textContent = e.name === "TypeError" || e.name === "AbortError" || e.name === "SyntaxError"
      ? "没有收到完整回执，请重新读取记录。" : e.message;
    $("notice").hidden = false;
    $("notice").scrollIntoView({block:"nearest"});
  }
  function entry(text, description, href, status) {
    const a = link("", href, "entry"), body = node("span");
    body.append(node("strong", text), node("small", description));
    a.append(body, badge(status));
    return a;
  }
  function historyList(list) {
    $("list").hidden = false;
    $("blank").hidden = list.total > 0;
    $("count").textContent = list.total + " 条人工修正";
    $("history").replaceChildren(...list.items.map(item =>
      entry(item.question, date(item.created_at) + " · 预期" + labels[item.expected],
        pageHref(item.run_id, item.id), item.status)));
    $("paging").hidden = page === 1 && !list.has_more;
    $("page").textContent = "第 " + page + " 页";
    $("prev").disabled = page === 1;
    $("next").disabled = !list.has_more;
  }
  function quotes(container, refs) {
    for (const ref of refs) {
      const block = node("p", "", "quote");
      block.append(node("small", ref.name + " · " + ref.version + " · 第 " + ref.line + " 行"),
                   document.createTextNode(ref.quote));
      container.append(block);
    }
  }
  function displayResult(container, item) {
    const expanded = container.querySelector("details")?.open;
    container.replaceChildren();
    const outcome = item.status === "completed" ? "supported" : item.status === "insufficient"
      ? (item.reason === "conflict" ? "conflict" : "insufficient")
      : ["running", "queued"].includes(item.status) ? "running" : "failed";
    container.append(badge(outcome));
    if (item.answer && item.answer !== item.citations.map(c => c.quote).join("\n"))
      container.append(node("p", item.answer));
    quotes(container, item.citations);
    if (item.message) container.append(node("p", item.message, "muted"));
    const log = node("details", "", "receipt");
    log.open = !!expanded;
    log.append(node("summary", "执行记录 · " + item.call_count + " 次调用"),
      node("small", (item.model || "未配置模型") + " · " + date(item.created_at)));
    const events = node("ol");
    for (const event of item.progress.events)
      events.append(node("li", new Date(event.at).toLocaleTimeString("zh-CN", {hour12:false}) + "　" + event.label));
    log.append(events);
    if (item.duration_ms != null) log.append(node("small", "耗时 " + (item.duration_ms / 1000).toFixed(1) + " 秒"));
    for (const call of item.details.calls) {
      const tokens = call.usage?.completion_tokens;
      log.append(node("small", (call.purpose === "grounding_check" ? "复核" : "摘录") + " · " +
        (call.model || item.model) + (tokens ? " · 输出 " + tokens + " tokens" : "")));
    }
    log.append(node("small", "核验编号 " + item.run_id));
    if (item.details.trace_id) log.append(node("small", "执行追踪 " + item.details.trace_id));
    container.append(log, link("查看核验记录", resultHref(item)));
  }
  function selection() {
    $("chosen").textContent = "已选 " + picked.size + " / 8";
    $("picked").replaceChildren();
    for (const ref of picked) {
      const [doc, line] = ref.slice(1).split(":L");
      const b = node("button", "文件 " + doc + " · 第 " + line + " 行 ×", "accent");
      b.type = "button";
      b.setAttribute("aria-label", "取消选择文件 " + doc + " 第 " + line + " 行");
      b.onclick = () => {
        picked.delete(ref);
        for (const input of $("lines").querySelectorAll("input")) if (input.value === ref) input.checked = false;
        dirty = true; selection();
      };
      $("picked").append(b);
    }
    $("validation").textContent = "";
  }
  function lines() {
    const q = $("search").value.trim().toLowerCase();
    $("lines").replaceChildren();
    docs.forEach((doc, i) => {
      const group = node("div");
      let count = 0;
      for (let n = 0; n < doc.lines.length; n++) {
        const text = doc.lines[n], ref = "D" + (i+1) + ":L" + (n+1);
        if (!text.trim() || (q && !text.toLowerCase().includes(q) && String(n+1) !== q &&
                             ref.toLowerCase() !== q)) continue;
        if (count++ === shown) {
          const more = node("button", "查看更多原文");
          more.type = "button";
          more.onclick = () => {shown += 80; lines()};
          group.append(more);
          break;
        }
        const input = node("input"), label = node("label");
        input.type = "checkbox";
        input.value = ref;
        input.checked = picked.has(ref);
        input.onchange = () => {
          if (input.checked && picked.size >= 8) {
            input.checked = false;
            $("validation").textContent = "最多选择 8 行。";
            return;
          }
          if (input.checked) picked.add(ref); else picked.delete(ref);
          selection();
        };
        label.append(input, node("small", String(n+1)), node("span", text));
        group.append(label);
      }
      if (count) $("lines").append(node("h3", "文件 " + (i+1) + " · " + doc.name + " · " + doc.version), group);
    });
    if (!$("lines").childElementCount) $("lines").append(node("p", "没有匹配的原文。"));
  }
  function changeExpected() {
    const value = $("expected").value;
    $("picker").hidden = value === "insufficient";
    $("prompt").textContent = value === "conflict" ? "选择冲突的原文，至少两行" : "选择应引用的完整原文行";
    selection();
  }
  function edit(from) {
    $("correction-form").hidden = false;
    $("comparison").classList.remove("saved");
    ["expectation","actual","controls","older"].forEach(id => $(id).hidden = true);
    $("version-field").hidden = true;
    $("discard").hidden = !from;
    $("baseline").textContent = "";
    $("expected").value = from?.expected || "supported";
    $("reason").value = from?.reason || "";
    $("search").value = "";
    shown = 80;
    picked.clear();
    for (const ref of from?.refs || []) picked.add(ref.ref);
    lines(); changeExpected();
    dirty = false;
  }
  function render(record) {
    data = record;
    const {original, correction, versions, original_score, attempts} = record;
    if (record.sources) docs = record.sources.map(d => ({...d, lines:d.text.split("\n")}));
    $("record").hidden = false;
    $("question").textContent = original.question;
    $("back").href = resultHref(original);
    $("back").firstChild.textContent = "返回原核验";
    $("files").replaceChildren(...original.documents.map((d, i) => {
      const detail = node("details");
      detail.append(node("summary", "文件 " + (i+1) + " · " + d.name + " · " + d.version),
        node("small", "文件 SHA-256　" + d.sha256), node("small", "正文 SHA-256　" + d.text_sha256));
      return detail;
    }));
    displayResult($("original-result"), original);
    if (!correction) {
      if (!dirty) edit(null);
      return;
    }
    chosen = correction.id;
    dirty = false;
    $("version-field").hidden = versions.length < 2;
    $("version").replaceChildren(...versions.map((v,i) =>
      new Option("第 " + (versions.length-i) + " 次 · " + date(v.created_at), v.id, false, v.id === chosen)));
    $("correction-form").hidden = true;
    $("comparison").classList.add("saved");
    ["expectation","actual","controls"].forEach(id => $(id).hidden = false);
    $("baseline").textContent = original_score.status === "passed" ? "原结果与预期一致" :
      original_score.status === "mismatch" ? "原结果与预期不同" : "原核验未计分";
    const box = $("expected-result");
    box.replaceChildren(badge(correction.expected));
    quotes(box, correction.refs);
    const note = node("p", "", "note");
    note.append(node("small", "修正依据"), document.createTextNode(correction.reason));
    box.append(note, node("small", date(correction.created_at)));
    const last = attempts[0], active = last?.status === "running";
    if (last?.result) displayResult($("actual-result"), last.result);
    else $("actual-result").replaceChildren(node("p", last?.message || "尚未使用原问题和原资料复验。", "muted"));
    const status = last?.status || "pending";
    $("verdict").dataset.status = status;
    $("verdict").textContent = labels[status];
    $("explanation").textContent = last?.message || "";
    $("new-correction").hidden = active;
    $("stop").hidden = !active;
    $("start").hidden = active;
    $("start").textContent = last ? "再次复验" : "按原资料复验";
    $("model").textContent = "本机模型 " + (record.model || "未配置") +
      "。仅使用原问题与原资料，人工预期只用于结果对照。";
    $("older").hidden = attempts.length < 2;
    $("previous").replaceChildren(...attempts.slice(1).map(a => a.result
      ? entry(date(a.created_at), a.result.model + " · " + a.message, resultHref(a.result), a.status)
      : node("p", date(a.created_at) + " · " + a.message)));
    if (active) timer = setTimeout(() => refresh(), 1000);
  }

  function lock(value) {
    busy = value;
    for (const id of ["read","start","stop","new-correction","save","discard","version"])
      $(id).disabled = value;
    for (const input of $("correction-form").querySelectorAll("input,textarea,select"))
      input.disabled = value;
  }
  async function refresh() {
    clearTimeout(timer);
    const n = ++seq;
    const qs = new URLSearchParams({correction:chosen,include_sources:String(!docs.length)});
    const result = await api(run ? path + "?" + qs : root + "?page=" + page).catch(e => {
      if (n === seq) error(e);
      return null;
    });
    if (n !== seq || !result) return;
    $("loading").hidden = $("notice").hidden = true;
    if (run) render(result);
    else historyList(result);
  }
  async function act(action) {
    if (busy) return;
    clearTimeout(timer);
    ++seq;
    lock(true);
    $("notice").hidden = true;
    try {
      await action();
      await refresh();
    } catch(e) {error(e)}
    finally {lock(false)}
  }
  $("search").oninput = () => {shown = 80; lines(); $("lines").scrollTop = 0};
  $("expected").onchange = changeExpected;
  $("correction-form").oninput = e => {if (e.target !== $("search")) dirty = true};
  $("correction-form").onsubmit = e => {
    e.preventDefault();
    const expected = $("expected").value, reason = $("reason").value.trim();
    const refs = expected === "insufficient" ? [] : [...picked];
    if (expected === "supported" && !refs.length) $("validation").textContent = "请选择应引用的原文行。";
    else if (expected === "conflict" && refs.length < 2) $("validation").textContent = "请至少选择两行冲突的原文。";
    else if (!reason) $("validation").textContent = "请填写修正依据。";
    else act(async () => {
      const saved = await api(path, {expected, refs, reason, previous_id:data.versions[0]?.id || ""});
      chosen = saved.id;
      dirty = false;
      history.replaceState(null, "", pageHref(run, chosen));
    });
  };
  $("new-correction").onclick = () => {edit(data.correction); $("expected").focus()};
  $("discard").onclick = () => {dirty = false; render(data)};
  $("start").onclick = () => act(async () => {
    await api(path + "/" + encodeURIComponent(chosen) + "/verify", {previous_run_id:data.attempts[0]?.run_id || ""});
  });
  $("stop").onclick = () => act(async () => {
    await api("/api/verifications/" + encodeURIComponent(data.attempts[0].run_id) + "/cancel", {});
  });
  $("version").onchange = () => location.assign(pageHref(run, $("version").value));
  $("read").onclick = () => refresh();
  $("prev").onclick = () => {page = Math.max(1, page-1); refresh()};
  $("next").onclick = () => {page++; refresh()};
  window.addEventListener("beforeunload", e => {if (dirty) {e.preventDefault(); e.returnValue = ""}});
  window.addEventListener("pagehide", () => {clearTimeout(timer); ++seq});
  window.addEventListener("pageshow", e => {if (e.persisted && !dirty) refresh()});
  refresh();
})();
