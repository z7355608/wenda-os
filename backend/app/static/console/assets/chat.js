"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const root = "/api/chat";
  let thread = "", turns = [], templates = [], role = "", models = [];
  let controller = null, loading = true, generation = 0, searching = 0, timer;
  const drafts = new Map();
  const mobile = matchMedia("(max-width:800px)");
  const date = new Intl.DateTimeFormat("zh-CN", {month:"short", day:"numeric", hour:"2-digit", minute:"2-digit"});
  const status = message => $("status").textContent = message;
  const node = (tag, text, cls) => {
    const el = document.createElement(tag);
    el.textContent = text || "";
    if (cls) el.className = cls;
    return el;
  };
  const post = value => ({method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(value)});
  async function request(path, options) {
    const response = await fetch(root + path, {cache:"no-store", ...options});
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw Error(typeof error.detail === "string" ? error.detail : "无法完成请求，请检查输入内容。");
    }
    return response;
  }
  const json = async (path, options) => (await request(path, options)).json();
  const run = task => task().catch(error => status(error.message));
  const newId = () => crypto.randomUUID().replaceAll("-", "");
  const page = id => "/console/chat" + (id ? "?thread=" + encodeURIComponent(id) : "");
  const current = () => new URLSearchParams(location.search).get("thread") || "";
  const last = list => list[list.length - 1];
  const bottom = () => $("scroll").scrollTop = $("scroll").scrollHeight;

  function nav(open) {
    const overlay = mobile.matches && open;
    document.body.classList.toggle("drawer", overlay);
    document.body.classList.toggle("collapsed", !mobile.matches && !open);
    $("shade").hidden = !overlay;
    $("desk").inert = overlay;
    $("toggle").setAttribute("aria-expanded", String(open));
    if (overlay) $("close-rail").focus();
  }
  nav(!mobile.matches);
  mobile.addEventListener("change", () => nav(!mobile.matches));
  $("toggle").onclick = () => nav($("toggle").getAttribute("aria-expanded") !== "true");
  $("close-rail").onclick = $("shade").onclick = () => {nav(false); $("toggle").focus()};
  document.addEventListener("keydown", e => {
    if (e.key === "Escape" && document.body.classList.contains("drawer")) $("shade").click();
  });
  function controls() {
    const busy = loading || !!controller;
    for (const id of ["new","model","refresh","template","manager","settings","import"]) $(id).disabled = busy;
    document.querySelectorAll("#starters button").forEach(el => el.disabled = busy);
    $("question").readOnly = busy;
    $("send").disabled = busy || !$("model").value || !$("question").value.trim();
    $("send").hidden = !!controller;
    $("stop").hidden = !controller;
    $("settings").classList.toggle("on", !!role);
    $("settings").title = role || "设置角色";
    $("settings").setAttribute("aria-pressed", String(!!role));
  }
  function chooseModel(wanted) {
    const select = $("model");
    select.replaceChildren();
    for (const name of models) select.add(new Option(name, name));
    if (!models.length) select.add(new Option("无可用模型", ""));
    else if (wanted && !models.includes(wanted)) select.add(new Option("请选择模型", ""));
    if (wanted) select.value = models.includes(wanted) ? wanted : "";
    controls();
  }
  async function detect() {
    const wanted = $("model").value || last(turns)?.model || "";
    $("refresh").disabled = true;
    try {
      models = (await json("/models")).models;
      status(models.length ? "" : "未检测到本机模型，请准备好 Ollama 模型后重新检测。");
    } catch (error) {
      models = [];
      status(error.message);
    } finally {
      chooseModel(wanted);
    }
  }
  $("refresh").onclick = () => run(detect);
  $("model").onchange = controls;

  function selectTemplate(key) {
    const el = $("template");
    el.value = key || "";
    const item = templates.find(t => t.id === el.value);
    el.parentElement.classList.toggle("on", !!item);
    el.title = item?.prompt || "自由对话";
    $("question").placeholder = ({
      write:"想写什么？可以告诉我主题、读者和语气",
      summarize:"粘贴想总结的文字",
      rewrite:"粘贴需要改写的文字"
    })[key] || (item ? "输入要处理的内容" : "输入消息，Shift + Enter 换行");
    document.querySelectorAll("#starters button").forEach(button =>
      button.setAttribute("aria-pressed", String(button.dataset.template === el.value)));
  }
  async function choices(key) {
    templates = await json("/templates");
    for (const id of ["template", "source-template"]) {
      const select = $(id);
      select.replaceChildren(new Option(id === "template" ? "自由对话" : "新模板", ""));
      templates.forEach(t => select.add(new Option(t.name, t.id)));
    }
    selectTemplate(key);
  }
  $("template").onchange = e => selectTemplate(e.target.value);
  document.querySelectorAll("#starters button").forEach(button => button.onclick = () => {
    const key = button.dataset.template;
    selectTemplate($("template").value === key ? "" : key);
    $("question").focus();
  });
  document.querySelectorAll("[data-close]").forEach(button => button.onclick = () => button.closest("dialog").close());
  $("settings").onclick = () => {
    $("role").value = role;
    $("role-dialog").showModal();
  };
  $("role-form").onsubmit = e => {
    e.preventDefault();
    role = $("role").value.trim();
    $("role-dialog").close();
    controls();
    $("question").focus();
  };
  function edit(item) {
    $("template-error").textContent = "";
    $("source-template").value = item?.id || "";
    $("template-name").value = item?.name || "";
    $("prompt").value = item?.prompt || "";
  }
  $("manager").onclick = () => {
    edit(templates.find(t => t.id === $("template").value));
    $("template-dialog").showModal();
  };
  $("source-template").onchange = e => edit(templates.find(t => t.id === e.target.value));
  const formTemplate = () => ({name:$("template-name").value.trim(), prompt:$("prompt").value.trim()});
  $("template-form").onsubmit = async event => {
    event.preventDefault();
    $("save-template").disabled = true;
    try {
      const spec = formTemplate();
      const item = templates.find(t => t.name === spec.name && t.prompt === spec.prompt)
        || await json("/templates", post(spec));
      await choices(item.id);
      $("template-dialog").close();
      $("question").focus();
    } catch (error) {
      $("template-error").textContent = error.message;
    } finally {
      $("save-template").disabled = false;
    }
  };
  $("import-template").onclick = () => $("template-file").click();
  $("template-file").onchange = async e => {
    const file = e.target.files[0];
    e.target.value = "";
    if (!file) return;
    try {
      if (file.size > 16384) throw Error();
      const data = JSON.parse(await file.text());
      if (Object.keys(data).sort().join(",") !== "name,prompt" ||
          typeof data.name !== "string" || !data.name.trim() || data.name.length > 32 ||
          /[\r\n\t]/.test(data.name) || typeof data.prompt !== "string" ||
          !data.prompt.trim() || data.prompt.length > 1200) throw Error();
      edit(data);
    } catch {
      $("template-error").textContent = "请选择只包含 name 和 prompt 两个文本字段的模板 JSON。";
    }
  };
  $("export-template").onclick = () => {
    if (!$("template-form").reportValidity()) return;
    const blob = new Blob([JSON.stringify(formTemplate(), null, 2)], {type:"application/json"});
    const link = node("a");
    link.href = URL.createObjectURL(blob);
    link.download = "wenda-template.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  };

  async function search() {
    const ticket = ++searching, q = $("search").value.trim();
    const rows = q ? await json("/search", post({query:q})) : await json("/threads");
    if (ticket !== searching) return;
    const list = $("history");
    list.replaceChildren();
    for (const item of rows) {
      const link = node("a");
      link.href = page(item.id);
      link.title = item.title;
      if (item.id === thread) link.setAttribute("aria-current", "page");
      link.append(node("span", item.title), node("small", date.format(new Date(item.updated_at)) + " · " + item.count + " 条"));
      link.onclick = e => {
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        e.preventDefault();
        visit(item.id);
      };
      list.append(link);
    }
    if (!rows.length) list.append(node("p", q ? "没有匹配的对话" : "还没有对话"));
  }
  $("search").oninput = () => {
    ++searching;
    clearTimeout(timer);
    timer = setTimeout(() => run(search), 160);
  };
  function renderText(area, text) {
    // Model output is text only. Even links, raw tags and fenced scripts stay inert.
    area.replaceChildren();
    text.split("```").forEach((part, i) => {
      if (i % 2) area.append(node("pre", part.replace(/^[\w+-]*\n/, "")));
      else part.split(/(\*\*[^*\n]+\*\*)/).forEach((piece, j) => {
        if (j % 2) area.append(node("strong", piece.slice(2, -2)));
        else area.append(document.createTextNode(piece));
      });
    });
  }
  function message(msg, turn) {
    const article = node("article");
    article.dataset.role = msg.role;
    const area = node("div", msg.content, "content");
    if (msg.role === "assistant") {
      const byline = node("div", "", "byline");
      byline.append(node("strong", turn.model || "旧版闻达"));
      if (turn.template) byline.append(node("small", turn.template.name));
      if (turn.role) {
        const chip = node("small", "自定义角色");
        chip.title = turn.role;
        byline.append(chip);
      }
      if (msg.content) {
        const copy = node("button", "复制");
        copy.onclick = async () => {
          try {
            await navigator.clipboard.writeText(msg.content);
            copy.textContent = "已复制";
            setTimeout(() => copy.textContent = "复制", 1500);
          } catch {status("浏览器未允许复制，请选中文字复制。")}
        };
        byline.append(copy);
        if (!turn.imported) renderText(area, msg.content);
      }
      article.append(byline);
    }
    article.append(area);
    $("messages").append(article);
    return area;
  }
  function render() {
    $("messages").replaceChildren();
    $("chat").classList.toggle("idle", !turns.length);
    $("export").hidden = !thread;
    if (thread) $("export").href = root + "/threads/" + encodeURIComponent(thread) + "/export";
    for (const turn of turns) for (const msg of turn.messages) message(msg, turn);
    bottom();
  }
  async function openThread(id) {
    const ticket = ++generation;
    controller?.abort();
    controller = null;
    loading = true;
    controls();
    let rows;
    try {
      rows = id ? await json("/threads/" + encodeURIComponent(id)) : [];
    } catch (error) {
      if (ticket !== generation) return;
      history.replaceState(null, "", page(thread));
      loading = false;
      controls();
      run(search);
      throw error;
    }
    if (ticket !== generation) return;
    thread = id;
    turns = rows;
    const draft = drafts.get(id);
    role = draft?.role ?? last(rows)?.role ?? "";
    $("question").value = draft?.question || "";
    selectTemplate(draft?.template ?? last(rows)?.template?.id);
    chooseModel(draft?.model || last(rows)?.model || $("model").value);
    render();
    loading = false;
    controls();
    if (mobile.matches) nav(false);
    run(search);
  }
  function visit(id, push = true) {
    if (push && (loading || controller)) return;
    drafts.set(thread, {...formValues(), question:$("question").value});
    if (push && id !== current()) history.pushState(null, "", page(id));
    if (models.length) status("");
    run(() => openThread(id));
  }
  window.onpopstate = () => visit(current(), false);
  $("new").onclick = () => {
    if (!thread) {
      $("question").value = "";
      role = "";
      selectTemplate("");
      $("search").value = "";
    }
    visit("");
    $("question").focus();
  };
  $("import").onclick = () => $("import-file").click();
  $("import-file").onchange = e => {
    const file = e.target.files[0];
    e.target.value = "";
    if (!file) return;
    run(async () => {
      if (file.size > 2000000) throw Error("聊天记录超过 2 MB。");
      const form = new FormData();
      form.append("file", file);
      const ticket = generation;
      loading = true;
      controls();
      let item;
      try {
        item = await json("/import", {method:"POST", body:form});
      } finally {
        if (ticket === generation) { loading = false; controls(); }
      }
      if (ticket !== generation) return;
      $("search").value = "";
      visit(item.thread_id);
    });
  };

  function formValues() {
    return {thread_id:thread || null, previous:last(turns)?.id || "", question:$("question").value.trim(),
            role, template:$("template").value, model:$("model").value};
  }
  async function readStream(response, area, ticket) {
    const stream = response.body.getReader(), decoder = new TextDecoder();
    let buffer = "", result;
    while (true) {
      const {value, done} = await stream.read();
      if (done) break;
      if (generation !== ticket) {await stream.cancel(); return}
      buffer += decoder.decode(value, {stream:true});
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines) {
        if (!line) continue;
        const {type, data} = JSON.parse(line);
        if (type === "error") throw Error(data);
        if (type === "delta") {
          const el = $("scroll"), follow = el.scrollHeight - el.scrollTop - el.clientHeight < 70;
          area.append(document.createTextNode(data));
          if (follow) bottom();
        }
        if (type === "saved") result = data;
      }
    }
    if (!result) throw Error("连接已中断，请检查对话历史。");
    return result;
  }
  let pending;
  async function send() {
    if ($("send").disabled) return;
    const body = formValues(), key = JSON.stringify(body);
    if (pending?.key !== key) pending = {key, id:newId()};
    body.request_id = pending.id;
    const ticket = generation;
    controller = new AbortController();
    status("");
    controls();
    $("question").value = "";
    $("chat").classList.remove("idle");
    message({role:"user", content:body.question});
    const area = message({role:"assistant"}, {...body, template:templates.find(t => t.id === body.template)});
    bottom();
    try {
      const response = await request("/stream", {...post(body), signal:controller.signal});
      const saved = await readStream(response, area, ticket);
      if (ticket !== generation) return;
      pending = null;
      drafts.delete(thread);
      if (!thread) {
        thread = saved.project_id;
        history.replaceState(null, "", page(thread));
      }
      turns.push(saved);
      $("search").value = "";
      run(search);
    } catch (error) {
      if (ticket !== generation) return;
      $("question").value = body.question;
      status(error.name === "AbortError" ? "已停止生成。" : error.message);
      run(search);
    } finally {
      if (ticket === generation) {
        controller = null;
        render();
        controls();
      }
    }
  }
  $("compose").onsubmit = event => {event.preventDefault(); run(send)};
  $("question").oninput = controls;
  $("question").onkeydown = e => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing && e.keyCode !== 229 && !mobile.matches) {
      e.preventDefault();
      run(send);
    }
  };
  $("stop").onclick = () => controller?.abort();
  window.lucide?.createIcons();
  run(async () => {
    controls();
    await Promise.all([detect(), choices("").catch(error => status(error.message))]);
    await openThread(current());
  });
})();
