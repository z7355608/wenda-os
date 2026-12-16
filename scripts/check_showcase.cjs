// Local acceptance only. Mutating steps require --live + a matching isolated data directory.
const {chromium} = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const [port, out, home, mode] = process.argv.slice(2);
assert(/^\d{4,5}$/.test(port) && out && home);
const base = "http://127.0.0.1:"+port;
const report = {parent:process.ppid,pid:process.pid,command:process.argv,dir:process.cwd(),port,views:{},errors:[]};
const read = async url => (await fetch(base+url,{redirect:"error"})).json();
async function check() {
  const ready = await read("/api/health/ready");
  assert.equal(ready.status,"ready");
  assert.equal(ready.checks.state_db.path,path.resolve(fs.realpathSync(home),"state.sqlite"));
  assert(fs.existsSync(path.join(home,"instance.json")));
  fs.mkdirSync(out,{recursive:true});
  const browser=await chromium.launch({channel:"chrome",headless:!process.env.SHOW,
    args:["--start-maximized","--disable-background-networking"]});
  let ctx, p;
  try {
    ctx=await browser.newContext({viewport:null,locale:"zh-CN",serviceWorkers:"block"});
    await ctx.route("**/*",r=>new URL(r.request().url()).origin===base?r.continue():r.abort());
    p=await ctx.newPage();
    report.contexts=browser.contexts().length;report.tabs=ctx.pages().length;
    p.on("pageerror",e=>report.errors.push(e.message));
    p.setDefaultTimeout(45000);
    const $ = s=>p.locator(s);
    const dims = ()=>p.evaluate(()=>[outerWidth,innerWidth,document.documentElement.clientWidth,document.documentElement.scrollWidth]);
    const shot = async(name,width)=>{
      const original=await p.evaluate(()=>({width:innerWidth,height:innerHeight}));
      try {
        if(width)await p.setViewportSize({width,height:width>820?900:850});
        await p.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
        const sizes=await dims();
        report.views[name]={url:p.url(),sizes};
        await p.screenshot({path:path.join(out,name+".png"),fullPage:true});
        assert(sizes[3]<=sizes[1]+1,name+" overflow "+sizes);
      } finally { if(width) await p.setViewportSize(original); }
    };
    await p.goto(base+"/console");
    await $("#try-example").waitFor();
    await shot("home");
    await shot("desktop",1440);await shot("mobile",390);await shot("tiny",320);
    for (const key of ["missing","conflict","correction","change"]) {
      await $('[data-case="'+key+'"]').click();
      if(key==="correction")await $(".wrong summary").click();
      await shot(key,1280);
    }
    if(mode==="--live"){
      assert.equal((await read("/api/notebooks")).length,0,"Use a new acceptance directory");
      await $("#example-days").fill("83");
      await $("#try-example").click();
      await $("#result[data-run]").waitFor({timeout:45000});
      await p.reload();
      await $("#result[data-state=completed]").waitFor({timeout:180000});
      const resultId=await $("#result").getAttribute("data-run");
      const result=await read("/api/verifications/"+resultId);
      assert.equal(result.status,"completed");
      assert.match(result.answer,/37 天/);assert.match(result.answer,/83 天/);
      assert.deepEqual(result.citations.map(c=>c.ref).sort(),["D1:L3","D2:L3"]);
      assert.equal((await read("/api/verifications")).length,1);
      report.verification={run_id:resultId,project:result.book_id,answer:result.answer,calls:result.call_count};
      await shot("live",1440);await shot("live-small",390);
      await $("#result .proof").last().click();
      await $("#original .hit").waitFor();await shot("source",1440);
      await $("#source [data-close]").click();
      await $(".recheck-link").click();
      await $("#expected").selectOption("supported");
      for(const ref of ["D1:L3","D2:L3"])await $('input[value="'+ref+'"]').check();
      await $("#reason").fill("演示资料两份版本的第 3 行分别给出反馈期限，复验应同时保留。");
      await $("#save").click();await $("#start").click();
      await $("#verdict[data-status=passed]").waitFor({timeout:180000});
      const j=await read("/api/rechecks/"+resultId);
      assert.equal(j.attempts.length,1);assert.equal(j.attempts[0].status,"passed");
      assert.notEqual(j.attempts[0].run_id,resultId);
      report.repeat={status:j.attempts[0].status,id:j.attempts[0].run_id};
      await shot("recheck",1440);await shot("recheck-small",390);
      await p.goto(base+"/console/knowledge?search=1");
      await $("#lookup-input").fill("83 天");await $("#lookup-run").click();
      await $(".lookup-item").first().click();await $("#original .hit").waitFor();
      assert.match(await $("#original .hit").innerText(),/83 天/);
      // Reopen the result in a clean tab. An astral character, a blank line and
      // a long line exercise both document-relative and Unicode offsets.
      const title="定位测试", needle="松林驿站", longText="🌳位置\n\n"+"沿河".repeat(375)+needle+"步行五分钟。";
      const book=await ctx.request.post(base+"/api/notebooks",{data:{title}});
      const where=(await book.json()).id;
      const upload=await ctx.request.post(base+"/api/notebooks/"+where+"/documents",
        {multipart:{version:"测试",file:{name:"步道.txt",mimeType:"text/plain",buffer:Buffer.from(longText)}}});
      assert(upload.ok());await p.goto(base+"/console/knowledge?search=1");
      await $("#lookup-input").fill(needle);await $("#lookup-run").click();
      const first=$(".lookup-item").first();await first.waitFor();
      const urlNew=await first.evaluate(link=>link.href);
      assert(!decodeURIComponent(urlNew).includes(needle));
      const expected=await first.locator("p").textContent();
      const next=await ctx.newPage();
      report.tabs=Math.max(report.tabs,ctx.pages().length);
      try{
        await next.goto(urlNew);
        const fragment=next.locator("#original .hit .search-fragment");
        assert.equal(await fragment.locator("mark").textContent({timeout:10000}),needle);
        assert.equal(await fragment.textContent(),expected);
        report.independentLink={line:new URL(urlNew).searchParams.get("line"),matched:true};
        assert.equal(report.independentLink.line,"3");
      }finally{await next.close()}
      await p.goto(base+"/console/chat");
      await $("#model").selectOption("qwen3:8b");
      await $("#template").selectOption("summarize");
      await $("#question").fill("河畔读书会改在周五晚上举行。大家约好七点到松树书店集合。");
      await $("#send").click();
      await $("#export").waitFor({timeout:180000});
      await p.waitForFunction(()=>location.search.includes("thread="));
      const answer=$("#messages article[data-role=assistant] .content").last();
      await answer.waitFor();
      report.chat=await answer.innerText();
      assert.match(report.chat,/松树书店/);
      await p.reload();await answer.waitFor();assert.equal(await answer.innerText(),report.chat);
      await shot("chat",1440);await shot("chat-small",390);
      await $("#import-file").setInputFiles({name:"classic.json",mimeType:"application/json",
        buffer:Buffer.from(JSON.stringify([{role:"user",content:"旧版读书会"},{role:"AI",content:"迁移对话已保存"}]))});
      await p.getByText("迁移对话已保存",{exact:true}).first().waitFor();
      const url=await $("#export").getAttribute("href");
      const exported=await p.evaluate(async url=>(await fetch(url)).json(),url);
      assert.equal(exported.at(-1).content,"迁移对话已保存");report.imported=exported.length;
      await p.goto(base+"/console/lab");
      await $("#primary").waitFor();await shot("lab",1440);
      assert.equal((await read("/api/workbench/state")).tasks.length,0);
      await p.goto(base+"/console/system");
      await $("#overview-grid > *").first().waitFor();
      await shot("system",1280);
    }
    assert.deepEqual(report.errors,[]);
    report.ok=true;
  } catch(e){
    if(p)await p.screenshot({path:path.join(out,"failure.png"),fullPage:true}).catch(()=>{});
    report.error=e.message;throw e;
  } finally {
    if(ctx)await ctx.close().catch(()=>{});
    await browser.close();
    report.closed=!browser.isConnected();
    fs.writeFileSync(path.join(out,"review.json"),JSON.stringify(report,null,2));
    console.log("browser",report.ok,report.closed,Object.keys(report.views).length);
  }
}
check().catch(e=>{console.error(e);process.exitCode=1});
