// Explicit live, loopback-only reader acceptance. No model downloads or external services.
const fs=require("node:fs"), path=require("node:path"), assert=require("node:assert/strict");
const {chromium}=require("playwright");
const base=process.env.WENDA_TEST_URL||"http://127.0.0.1:18081", out=process.env.WENDA_READER_RECEIPTS;
if(!out||new URL(base).hostname!=="127.0.0.1")throw Error("Set a receipt directory and loopback URL");
const docs=["v1","v2"].map(version=>
  fs.readFileSync(path.join(__dirname,"../samples/reader",version,"README.md"),"utf8"));
async function main(){
  fs.mkdirSync(out,{recursive:true});
  const b=await chromium.launch({channel:"chrome",args:["--start-maximized"]});
  try{
    const p=await b.newPage({viewport:null}), errors=[];p.on("pageerror",e=>errors.push(e.message));
    await p.goto(base+"/console/knowledge");const $=s=>p.locator(s);
    const dims=()=>p.evaluate(()=>[window.outerWidth,window.innerWidth,document.documentElement.clientWidth,document.documentElement.scrollWidth]);
    await $("#home").waitFor();await $("#new").waitFor();
    await p.screenshot({path:path.join(out,"home.png")});
    const dt=await p.evaluateHandle(texts=>{const d=new DataTransfer();
      texts.forEach((s,i)=>d.items.add(new File([s],(i?"修订版":"原版")+"交付说明.md",{type:"text/markdown"})));return d},docs);
    await $("#drop-home").dispatchEvent("drop",{dataTransfer:dt});await dt.dispose();await $("#compare").waitFor();
    const pair=async()=>[await $("#left").inputValue(),await $("#right").inputValue()];
    if(!await $("#settings").evaluate(s=>s.open)) await $("#settings summary").click();
    await $("#model").selectOption("ollama/qwen3:8b");await $("#settings summary").click();
    const original=await pair();await $("#swap").click();assert.deepEqual(await pair(),[original[1],original[0]]);
    await $("#swap").click();assert.deepEqual(await pair(),original);
    await $("#compare").click();await $("#stop").waitFor();await $("#stop").waitFor({state:"hidden",timeout:220000});
    const first=$("#feed article").last();await first.locator(".ref").first().waitFor();assert.equal(await $("#status").innerText(),"");
    const firstAnswer=await first.innerText();
    const ref=first.locator(".ref").first(), refName=await ref.innerText();await ref.click();await $("#source[open]").waitFor();
    const vr=await dims();assert.ok(vr[1]>720);assert.equal(vr[2],vr[3]);
    const panel=await $("#source").boundingBox(),ans=await first.boundingBox();assert.ok(panel.x>=ans.x+ans.width-1);
    const hit=await $("#original .hit").innerText();await p.screenshot({path:path.join(out,"desktop-source.png")});
    await $("#source [data-close]").click();await $("#source").waitFor({state:"hidden"});
    await first.getByRole("button",{name:"存为笔记",exact:true}).click();
    await first.getByRole("button",{name:"查看笔记"}).click();await $("#notes[aria-pressed=true]").waitFor();
    assert.ok(await $("#feed .ref").count());await $("#conversation").click();
    const follow="接着看离线验收步骤，新版是否真的会启动训练？分别引用两份文件。";
    await $("#question").fill(follow);await $("#send").click();await $("#stop").waitFor();
    await $("#feed .ref").first().click();await $("#original .hit").waitFor();await $("#source [data-close]").click();
    await $("#notes").click();await $("#feed .ref").first().waitFor();await $("#conversation").click();
    await $("#stop").click();await $("#stop").waitFor({state:"hidden"});assert.equal(await $("#question").inputValue(),follow);
    await p.reload();await $("#send").waitFor();await p.waitForFunction(q=>document.querySelector("#question").value===q,follow);
    await $("#send").click();await $("#stop").waitFor();await $("#stop").waitFor({state:"hidden",timeout:220000});
    await $("#feed article").last().locator(".ref").first().waitFor();assert.equal(await $("#status").innerText(),"");
    const turn=await $("#feed article").last().innerText(),url=p.url(),desktop=await dims();
    await p.setViewportSize({width:390,height:844});await $("#feed article").last().locator(".ref").first().scrollIntoViewIfNeeded();
    const lastRef=$("#feed article").last().locator(".ref").first(),y=(await lastRef.boundingBox()).y;
    await lastRef.click();await $("#source[open]").waitFor();await $("#original .hit").waitFor();
    assert.ok(await $("#workspace").evaluate(e=>e.inert));
    await p.screenshot({path:path.join(out,"mobile-source.png")});await p.goBack();
    await $("#source").waitFor({state:"hidden"});assert.ok(Math.abs((await lastRef.boundingBox()).y-y)<3);
    const mobile=await dims();assert.equal(mobile[2],mobile[3]);await p.screenshot({path:path.join(out,"mobile-reading.png")});
    assert.deepEqual(errors,[]);fs.writeFileSync(path.join(out,"acceptance.json"),JSON.stringify({url,refName,hit,
      firstAnswer,follow,turn,desktop,mobile,stoppedDraftRestored:true,noteOpened:true},null,2));
    console.log("VERIFIED",url,desktop,mobile);
  }finally{await b.close()}
}
main().catch(e=>{console.error(e.message);process.exitCode=1});
