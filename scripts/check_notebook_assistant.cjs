// Opt-in local acceptance: uses the existing two-version project, not test skills.
const {chromium}=require("playwright"), fs=require("node:fs"), path=require("node:path"), assert=require("node:assert/strict");
const project=new URL(process.env.WENDA_ASSISTANT_PROJECT);
if(project.hostname!=="127.0.0.1" || !project.searchParams.get("project")) throw Error("Expected loopback notebook project URL");
const out=process.env.WENDA_ASSISTANT_RECEIPTS;
fs.mkdirSync(out,{recursive:true});
const api=project.origin+"/api/notebooks/"+project.searchParams.get("project");
async function main(){
  const browser=await chromium.launch({channel:"chrome",args:["--start-maximized"]});
  try {
    const p=await browser.newPage({viewport:null});const errors=[];p.on("pageerror",e=>errors.push(e.message));
    await p.goto(project.href);const $=s=>p.locator(s);await $("#title").waitFor();
    const detail=async()=> (await p.request.get(api)).json();
    let before=await detail();
    assert.equal(before.documents.length,2,"Choose the isolated reader sample project");
    for(const [i,v] of ["v1","v2"].entries()){
      const raw=fs.readFileSync(path.join(__dirname,"../samples/reader",v,"README.md"));
      assert.equal(before.documents[i].sha256,require("node:crypto").createHash("sha256").update(raw).digest("hex"),
        "This script only accepts the two bundled documents");
    }
    const resume=process.argv[2]==="resume", inspect=process.argv[2]==="inspect";
    if(!resume&&!inspect){
      if(before.assistant)throw Error("Existing assistant found, refusing to overwrite.");
      await $("#configure").click();await $("#aname").fill("交付说明审阅助手");
      await $("#arole").fill("你是项目交付审阅员。区分原有步骤与新增步骤，每个结论注明原文行号，不推断训练结果。");
      await $("#amodel").selectOption("ollama/qwen3:8b");
      for(const key of ["version_review@1.0.0","source_check@1.0.0","notebook.read_version","notebook.compare_lines"])
        await p.locator('#assistant-form input[value="'+key+'"]').check();
      await $("#save-assistant").click();await $("#assistant-dialog").waitFor({state:"hidden"});
    }else if(resume){
      const old=JSON.parse(fs.readFileSync(path.join(out,"review.json")));
      assert.equal(before.assistant.id,old.revision);assert.ok(before.notes.find(n=>n.execution_id===old.execution_id));
      await $("#notes").click();const note=$("#feed article").filter({has: p.locator(".receipt")}).last();await note.locator("summary").click();
      await note.getByText(/版本审阅 1.0.0/).waitFor();await note.locator(".ref").first().click();await $("#original .hit").waitFor();
      await $("#source [data-close]").click();await $("#conversation").click()
    }
    if(!await $("#settings").evaluate(s=>s.open)) await $("#settings summary").click();
    await $("#assistant-name").getByText("交付说明审阅助手").waitFor();
    await $("#left").selectOption(before.documents[0].id);await $("#right").selectOption(before.documents[1].id);
    await $("#skill").selectOption("version_review@1.0.0");
    const question=resume?"接着上次的离线校验审阅，新增脚本会创建 Trainer 或执行训练吗？引用新版对 Trainer 的说明和旧版关于训练的原句。":
      "审阅这两版交付说明：旧版离线验收使用哪个脚本？新版增加了哪个校验脚本，具体检验什么？分别标注两版的原文行号。";
    if(!inspect){await $("#question").fill(question);await $("#send").click();await $("#stop").waitFor({state:"visible"});
      await $("#stop").waitFor({state:"hidden",timeout:200000})}
    assert.equal(await $("#status").innerText(),"");const row=$("#feed article").filter({has:p.getByRole("heading",{name:question,exact:true})}).last();
    await row.locator(".ref").first().waitFor();
    await row.locator("summary").click();await row.locator(".receipt li").last().waitFor();assert.equal(await row.locator(".receipt li").count(),3);
    const d=await detail(),t=d.turns.at(-1);assert.equal(t.question,question);
    const trace=await (await p.request.get(api+"/assistant-executions/"+t.execution_id)).json();
    assert.equal(trace.execution.skill.key,"version_review@1.0.0");assert.equal(trace.result.status,"completed");
    assert.deepEqual(trace.calls.map(c=>c.tool_name),["notebook.read_version","notebook.read_version","notebook.compare_lines"]);
    assert.ok(trace.calls.every(c=>c.status==="completed"));assert.equal(new Set(t.citations.map(c=>c.document_id)).size,2);
    const lines=[];for(const c of t.citations){await row.locator('[data-ref="'+c.ref+'"]').first().click();
      await $("#source[open]").waitFor();const original=await $("#original .hit").textContent();assert.ok(original.includes(c.quote));lines.push(original);await $("#source [data-close]").click()}
    if(!resume&&!d.notes.some(n=>n.execution_id===t.execution_id)){await row.getByRole("button",{name:"存为笔记",exact:true}).click();await row.getByText("查看笔记").waitFor()}
    assert.deepEqual(errors,[]);assert.equal(t.model,"qwen3:8b");
    await row.scrollIntoViewIfNeeded();await row.screenshot({path:path.join(out,(resume?"follow-up":"review")+".png")});
    fs.writeFileSync(path.join(out,(resume?"follow-up":"review")+".json"),JSON.stringify({
      url:project.href,revision:d.assistant.id,execution_id:t.execution_id,answer:t.answer,lines,trace,
      note_saved:(await detail()).notes.some(n=>n.execution_id===t.execution_id)},null,2));
    console.log(t.answer);
  }finally{await browser.close()}
}
main().catch(e=>{console.error(e.message);process.exitCode=1});
