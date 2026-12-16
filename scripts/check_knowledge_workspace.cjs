// Opt-in live UI acceptance. Creates local data; does not install models or call a relay.
const {chromium}=require("playwright");
const fs=require("node:fs"), path=require("node:path"), assert=require("node:assert/strict");
const base=process.env.WENDA_TEST_URL||"http://127.0.0.1:18081";
const dir=process.env.WENDA_NOTEBOOK_RECEIPTS;
if(!dir||!["localhost","127.0.0.1"].includes(new URL(base).hostname))throw Error("Set a local receipt directory and loopback URL");
fs.mkdirSync(dir,{recursive:true});
const receipt=path.join(dir,"workspace.json"), legacy=path.join(dir,"旧格式聊天记录.json");
async function main(){
  const browser=await chromium.launch({channel:"chrome",headless:true,args:["--start-maximized"]});
  try{
    const context=await browser.newContext({viewport:null}), page=await context.newPage();
    const errors=[];page.on("pageerror",e=>errors.push(e.message));
    const $=s=>page.locator(s);
    async function ask(q){
      const count=await $("#feed article").count();await $("#question").fill(q);await $("#send").click();
      await page.waitForFunction(()=>!document.querySelector("#stop").hidden||document.querySelector("#status").textContent);
      await $("#stop").waitFor({state:"hidden",timeout:240000});
      assert.equal(await $("#status").innerText(),"");
      await page.waitForFunction(c=>document.querySelectorAll("#feed article").length>c,count);
      const last=$("#feed article").last();assert.ok(await last.locator(".ref").count());return last
    }
    if(process.argv[2]==="resume"){
      const old=JSON.parse(fs.readFileSync(receipt));assert.equal(new URL(old.url).origin,new URL(base).origin);
      await page.goto(old.url);
      await $("#model option[value='ollama/qwen3:8b']").waitFor({state:"attached"});
      assert.equal(await $("#feed article").count(),old.turns);await $("#notes").click();
      assert.ok(await $("#feed article .ref").count());await $("#conversation").click();
      if(process.env.WENDA_NEXT_MODEL){await $("#settings summary").click();await $("#model").selectOption(process.env.WENDA_NEXT_MODEL)}
      const last=await ask("结合刚才的版本对照，外部 Python 环境在两个版本中分别写了什么？请各引用一行。");
      const resumed={model:await $("#model").inputValue(),answer:await last.innerText(),width:await page.evaluate(()=>[outerWidth,innerWidth,document.documentElement.clientWidth])};
      fs.writeFileSync(path.join(dir,"resume.json"),JSON.stringify(resumed,null,2));
      await page.screenshot({path:path.join(dir,"workspace.png"),fullPage:true});console.log("RESUMED",old.url,resumed.model);return;
    }
    await page.goto(base+"/console");
    const samples=["v1","v2"].map(v=>path.join(__dirname,"../samples/reader",v,"README.md"));
    const chooser=page.waitForEvent("filechooser");await $("#new").click();
    await (await chooser).setFiles(samples);
    await $("#compare").waitFor();if(!await $("#settings").evaluate(s=>s.open)) await $("#settings summary").click();
    await $("#model").selectOption("ollama/qwen3:8b");
    const first=await ask("比较旧版和新版的离线验收步骤：原来用哪个脚本？新版额外增加了哪个脚本、验证什么？不要执行命令，两版各给出行引用。");
    assert.match(await first.innerText(),/verify_trl_contract\.py/);
    await first.locator(".ref").first().click();await $("#original .hit").waitFor();
    const line=await $("#original .hit").innerText();await page.screenshot({path:path.join(dir,"citation.png")});await $("#source [data-close]").click();
    const second=await ask("接着上一个回答，这个新增校验会不会创建 Trainer？旧版对是否执行训练又是怎么说的？各引用一行。");
    await second.getByText("存为笔记",{exact:true}).click();await second.getByText("查看笔记").waitFor();
    const url=page.url(), id=new URL(url).searchParams.get("project");
    const d=await (await page.request.get(base+"/api/notebooks/"+id)).json();
    // Run the ORIGINAL Wenda exporter in an isolated page with the real first Q/A as input.
    const exporterPath=path.join(__dirname,"../autos/导入导出聊天记录.js");
    if(fs.existsSync(exporterPath)){
      const exporter=await context.newPage();try{
        await exporter.evaluate(msg=>{window.app={chat:msg};window.alert=()=>{}},[
          {role:"user",content:d.turns[0].question},{role:"AI",content:d.turns[0].answer}]);
        await exporter.addScriptTag({path:exporterPath});
        const dl=exporter.waitForEvent("download");await exporter.evaluate(()=>document.dispatchEvent(new KeyboardEvent("keydown",{key:"s",ctrlKey:true,metaKey:true})));await (await dl).saveAs(legacy);
      }finally{await exporter.close()}
    }else{
      // The standalone archive tests JSON import only and omits the legacy browser.
      fs.writeFileSync(legacy,JSON.stringify([
        {role:"user",content:d.turns[0].question},{role:"AI",content:d.turns[0].answer}]));
    }
    await $("#import").click();await $("#file").setInputFiles(legacy);await $("#edit button.primary").click();await page.getByText("旧版闻达导入 · 未验证引用").waitFor();
    assert.deepEqual(errors,[]);const report={url,legacyExporter:fs.existsSync(exporterPath),turns:3,notes:d.notes.length,model:d.turns[0].model,line,documents:d.documents,answers:d.turns.map(t=>({question:t.question,answer:t.answer,citations:t.citations}))};
    fs.writeFileSync(receipt,JSON.stringify(report,null,2));console.log("VERIFIED",url);await context.close();
  }finally{await browser.close()}
}
main().catch(e=>{console.error(e.message);process.exitCode=1});
