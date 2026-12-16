// Isolated synthetic contracts. One verified local model and one genuinely unavailable side.
const assert = require("node:assert/strict");
const {mkdirSync,statSync} = require("node:fs");
const {chromium} = require(process.env.WENDA_PLAYWRIGHT_MODULE || "playwright");
const base = process.env.WENDA_TEST_URL;
const model = process.env.WENDA_KNOWLEDGE_MODEL;
const missing = "wenda-absent:workbench-check";
if (base !== "http://127.0.0.1:18081" || !model || /cloud/i.test(model))
  throw Error("Set WENDA_TEST_URL to an isolated local server on port 18081 and select an installed Ollama model.");
const out = "outputs/workbench-acceptance/" + Date.now();
async function read(url) {
  const response = await fetch(url, {redirect:"error",signal:AbortSignal.timeout(5000)});
  assert.equal(response.status,200);
  return response.json();
}
(async()=>{
  assert.equal((await read(base+"/api/health")).mode,"local");
  const initial = await read(base+"/api/workbench/state");
  assert(Object.values(initial).every(rows=>Array.isArray(rows) && rows.length===0));
  assert.equal((await read(base+"/api/notebooks")).length,0);
  const tags=await read("http://127.0.0.1:11434/api/tags");
  const entry=tags.models.find(m=>m.name===model);
  assert(entry && /^[0-9a-f]{64}$/.test(entry.digest));
  assert(!tags.models.some(m=>m.name===missing));
  const development="当前运输合同约定：四百元报价已包含运输费用，不包含安装费用。";
  const validation="第二份合同规定价格包括运输和安装，但不包括异地手续费。";
  const comparisons=[["left",missing],["right",model]];
  mkdirSync(out, {recursive:true});
  const browser = await chromium.launch({channel:"chrome",args:["--start-maximized"]});
  let context;
  try {
    context=await browser.newContext({viewport:null,acceptDownloads:true,serviceWorkers:"block"});
    const p=await context.newPage(), errors=[],external=[];
    p.setDefaultTimeout(60000);
    p.on("pageerror",e=>errors.push(e.message));
    let taskId, validationId, runId, seq, versionId;
    // Deny all writes except the specific test objects. No synthetic HTTP responses.
    await context.route("**/*",route=>{
      const request=route.request(), {origin,pathname}=new URL(request.url());
      function deny() {
        external.push(origin+pathname);
        return route.abort();
      }
      if(origin!==base || request.headers()["x-wenda-relay-key"]) return deny();
      if(request.method()==="GET") return route.continue();
      if(request.method()!=="POST") return deny();
      const body=request.postDataJSON();
      function localPair(a,b) {
        return a?.provider==="ollama" && b?.provider==="ollama" && a.model===missing && b.model===model;
      }
      const allowed=(
        (pathname==="/api/workbench/tasks" && body.source_name==="界面验收专用合同.txt" &&
          (body.material===development && body.purpose==="development" ||
           body.material===validation && body.purpose==="validation")) ||
        (taskId && pathname==="/api/workbench/tasks/"+taskId+"/runs" && localPair(body.left,body.right)) ||
        (runId && pathname==="/api/pair-lab/runs/"+runId+"/reviews" && body.response===seq && body.decision==="correct") ||
        (runId && pathname==="/api/workbench/runs/"+runId+"/exports" &&
          body.sides.length===1 && body.sides[0]==="right" && body.consent===true) ||
        (pathname==="/api/workbench/versions" && localPair(body.parent,body.candidate)) ||
        (versionId && pathname==="/api/workbench/versions/"+versionId+"/validations" && body.task_id===validationId)
      );
      if(!allowed) return deny();
      return route.continue();
    });
    await p.goto(base+"/console/lab");
    console.log("viewport",await p.evaluate(()=>({window:outerWidth,view:innerWidth,root:document.documentElement.scrollWidth})));
    await p.locator("#page-title").waitFor();
    async function task(title,purpose,material){
      await p.locator("#primary").click();
      await p.locator('[name="title"]').fill(title);
      await p.locator('[name="objective"]').fill("核验这份合同是否包含运输费用，给出证据。");
      await p.locator('[name="purpose"]').selectOption(purpose);
      await p.locator('[name="source_name"]').fill("界面验收专用合同.txt");
      await p.locator('[name="material"]').fill(material);
      await p.locator('[name="criterion_label"]').fill("价格包含运输费用");
      await p.locator('[name="criterion_evidence"]').fill(material.slice(3,15));
      await p.locator("#sheet-submit").click();
      await p.locator("#sheet").waitFor({state:"hidden"});
      await p.getByRole("heading",{name:title,exact:true}).waitFor();
    }
    await task("[界面验收] 封存运输合同","validation",validation);
    await task("[界面验收] 当前运输合同","development",development);
    const frozen=(await read(base+"/api/workbench/state")).tasks;
    assert.equal(frozen.length,2);
    taskId=frozen.find(t=>t.purpose==="development" && t.material===development).id;
    validationId=frozen.find(t=>t.purpose==="validation" && t.material===validation).id;
    // Dirty-sheet keyboard dismissal must preserve work unless explicitly discarded.
    await p.locator("#primary").click();
    await p.locator('[name="title"]').fill("不能静默丢失");
    await p.keyboard.press("Escape");
    await p.locator("#discard").waitFor();
    await p.locator("#keep-editing").click();
    assert.equal(await p.locator('[name="title"]').inputValue(),"不能静默丢失");
    await p.locator("#sheet-close").click();
    await p.locator("#discard-editing").click();
    await p.locator('[data-action="run"]').click();
    for(const [side,model] of comparisons){
      await p.locator('[name="'+side+'_provider"]').selectOption("ollama");
      await p.locator('[name="'+side+'_model"]').fill(model);
    }
    assert.equal(await p.locator('[name="authorize"]').isChecked(),false);
    await p.locator('[name="authorize"]').check();
    await p.locator("#sheet-submit").click();
    await p.locator("#sheet").waitFor({state:"hidden"});
    await p.waitForFunction(()=>document.querySelector(".contenthead .badge")?.textContent==="已结束",null,{timeout:600000});
    await p.getByRole("tab",{name:"同证据诊断"}).click();
    await p.keyboard.press("ArrowLeft");
    assert.equal(await p.locator('[data-action="phase"][data-id="free"]').getAttribute("aria-selected"),"true");
    await p.getByRole("button",{name:"进入样本审核"}).click();
    const state=await read(base+"/api/workbench/state");
    assert.equal(state.runs.length,1);
    const run=await read(base+"/api/pair-lab/runs/"+state.runs[0].id);
    assert.equal(state.tasks.length,2);
    assert.equal(state.tasks.find(t=>t.id===run.task).material,development);
    assert.equal(state.tasks.find(t=>t.purpose==="validation").material,validation);
    assert.equal(run.task,taskId);
    runId=run.id;
    const sides=run.summary.sides;
    assert.equal(sides.left.phases.free.status,"unsupported_response_model_not_installed");
    const actual=sides.right.phases.same_evidence;
    seq=actual.response;
    assert(Number.isInteger(seq));
    assert.equal(actual.usage[0].installed_digest,entry.digest);
    assert.equal(actual.usage[0].reported_model,model);
    assert(actual.usage[0].tokens.completion_tokens>0);
    await p.locator('button[data-action="review"][data-id="'+run.id+':'+actual.response+'"]').click();
    await p.locator('[name="decision"]').selectOption("correct");
    const note="合成合同四百元报价已包含运输费用。";
    if(await p.locator('[name="answer_c1"]').count()) {
      await p.locator('[name="answer_c1"]').selectOption("true");
      await p.locator('[name="answer_evidence"]').fill("probe");
      await p.locator('[name="answer_note"]').fill(note);
    } else {
      await p.locator('[name="correction"]').fill(JSON.stringify({answers:{c1:true},evidence:["probe"],note}));
    }
    await p.locator('[name="reviewer"]').fill("自动化界面验收");
    await p.locator('[name="reason"]').fill("仅测试纠错表单，不是真实人工判断或模型能力证据。");
    await p.locator("#sheet-submit").click();
    await p.locator("#sheet").waitFor({state:"hidden"});
    await p.getByText("已纠正",{exact:false}).first().waitFor();
    await p.locator('[data-action="export"]').click();
    await p.locator('[name="reviewer"]').fill("自动化界面验收");
    await p.locator('[name="basis"]').fill("仅限自动化测试生成的合成材料，禁止用于实际训练。");
    await p.locator('[name="right"]').check();
    await p.locator('[name="consent"]').check();
    await p.locator("#sheet-submit").click();
    await p.locator("#sheet").waitFor({state:"hidden"});
    const [download]=await Promise.all([p.waitForEvent("download"),p.locator('[data-action="download"]').first().click()]);
    assert.equal(await download.failure(),null);
    assert(statSync(await download.path()).size>0); // Removed with the isolated browser context.

    await p.locator('[data-action="version"]').first().click();
    await p.locator('[name="name"]').fill("[界面验收] 外部候选版本");
    for(const [side,model] of comparisons){
      await p.locator('[name="'+side+'_provider"]').selectOption("ollama");
      await p.locator('[name="'+side+'_model"]').fill(model);
    }
    await p.locator('[name="artifact_sha256"]').fill(entry.digest);
    await p.locator('[name="receipt"]').fill("本机已安装模型清单摘录，未训练。运行编号 "+run.id);
    await p.locator('[name="imported_by"]').fill("自动化界面验收");
    await p.locator("#sheet-submit").click();
    await p.locator("#sheet").waitFor({state:"hidden"});
    const versions=(await read(base+"/api/workbench/state")).versions;
    assert.equal(versions.length,1);
    versionId=versions[0].id;
    assert.equal(versions[0].parent.provider,"ollama");
    assert.equal(versions[0].candidate.provider,"ollama");
    assert.equal(versions[0].candidate.model,model);
    assert.equal(versions[0].parent.model,missing);
    await p.locator('[data-action="validate"]').first().click();
    await p.locator('[name="authorize"]').check();
    await p.locator("#sheet-submit").click();
    await p.locator("#sheet").waitFor({state:"hidden"});
    await p.waitForFunction(()=>document.querySelector(".contenthead .badge")?.textContent==="已结束",null,{timeout:600000});
    await p.locator('nav [data-page="validations"]').click();
    await p.getByText("证据不足",{exact:true}).first().waitFor();
    const final=await read(base+"/api/workbench/state");
    assert.equal(final.validations.length,1);
    assert.equal(final.validations[0].outcome,"inconclusive");
    assert.equal(final.validations[0].rsi_proven,false);
    assert.equal(final.validations[0].scores.left.measured,false);
    assert(final.validations[0].scores.right.calls>0);
    await p.reload();
    await p.getByText("证据不足",{exact:true}).first().waitFor();
    await p.locator('nav [data-page="tasks"]').click();
    for(const [w,h] of [[1440,1000],[390,844]]){
      await p.setViewportSize({width:w,height:h});
      assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
      await p.screenshot({path:out+"/live-tasks-"+w+".png",fullPage:true,animations:"disabled"});
      console.log("viewport",await p.evaluate(()=>({window:outerWidth,view:innerWidth,root:document.documentElement.scrollWidth})));
    }
    await p.locator("#sidebar-toggle").click();
    await p.locator('nav [data-page="samples"]').click();
    assert.equal(await p.locator("#sidebar").isVisible(),false);
    await p.getByRole("button",{name:"查看与签收"}).first().click();
    await p.screenshot({path:out+"/live-review-mobile.png",fullPage:true,animations:"disabled"});
    await p.locator("#sheet-close").click();
    assert.deepEqual(errors,[]);
    assert.deepEqual(external,[]);
    console.log("Local Ollama UI acceptance passed. Synthetic contract only. Missing side stayed unscored. No training.");
  } finally {
    try { if(context) await context.close(); }
    finally { await browser.close(); }
  }
})().catch(e=>{console.error(e);process.exitCode=1});
