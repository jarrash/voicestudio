"use strict";
// Zero-install Chromium smoke test. Only use an already-installed browser.
// Synthetic project/audio/QA; no private ads; no provider or external network.
const fs=require("node:fs"),os=require("node:os"),path=require("node:path"),assert=require("node:assert/strict");
const {spawn,execFileSync}=require("node:child_process"),{createHash,randomBytes}=require("node:crypto");
const {setTimeout:sleep}=require("node:timers/promises");
const root=path.resolve(__dirname,".."),tmp=fs.mkdtempSync(path.join(os.tmpdir(),"joushen-cdp-"));
const state=path.join(tmp,"state"),downloads=path.join(tmp,"downloads"),profile=path.join(tmp,"profile");
fs.mkdirSync(state,{mode:0o700});fs.mkdirSync(downloads);fs.mkdirSync(profile);
let origin,backend;const token=randomBytes(32).toString("hex"),errors=[],requests=[];
let chrome,ws;
const wait=async(fn,description,limit=12000)=>{const end=Date.now()+limit;while(Date.now()<end){try{const result=await fn();if(result)return result;}catch{}await sleep(100);}throw Error("Timeout: "+description);};
function pickChrome(){
  for(const exe of [process.env.CHROMIUM_PATH,"google-chrome","chromium","chromium-browser"].filter(Boolean)){
    try {execFileSync(exe,["--version"],{stdio:"ignore",timeout:4000});return exe;}catch{}
  }
  throw Error("No working preinstalled Chromium; installation prohibited");
}
function tone(){
  const pcm=Buffer.alloc(16000);
  for(let i=0;i<8000;i++)pcm.writeInt16LE(Math.round(8000*Math.sin(i*.1)),i*2);
  const wav=Buffer.alloc(44);wav.write("RIFF");wav.writeUInt32LE(pcm.length+36,4);wav.write("WAVEfmt ",8);
  wav.writeUInt32LE(16,16);wav.writeUInt16LE(1,20);wav.writeUInt16LE(1,22);wav.writeUInt32LE(8000,24);
  wav.writeUInt32LE(16000,28);wav.writeUInt16LE(2,32);wav.writeUInt16LE(16,34);wav.write("data",36);wav.writeUInt32LE(pcm.length,40);
  return Buffer.concat([wav,pcm]);
}
async function main(){
  const executable=pickChrome();
  const logo=path.join(tmp,"synthetic.png");
  fs.writeFileSync(logo,Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a7s0AAAAASUVORK5CYII=","base64"));
  backend=await require("../electron/joushen-studio/desktop-backend.cjs").launchBackend({stateDir:state,token,brandLogo:logo,root});
  origin=backend.origin;
  chrome=spawn(executable,["--headless=new","--no-sandbox","--disable-dev-shm-usage","--disable-background-networking","--disable-component-update","--disable-sync","--no-first-run","--no-default-browser-check","--no-proxy-server","--remote-debugging-port=0","--user-data-dir="+profile,"about:blank"],{stdio:"ignore"});
  const port=await wait(()=>fs.existsSync(path.join(profile,"DevToolsActivePort"))&&fs.readFileSync(path.join(profile,"DevToolsActivePort"),"utf8").split("\n")[0],"Chrome DevTools ready");
  const targets=await (await fetch("http://127.0.0.1:"+port+"/json/list")).json();
  const target=targets.find(t=>t.type==="page");assert(target);
  ws=new WebSocket(target.webSocketDebuggerUrl);await new Promise((resolve,reject)=>{ws.addEventListener("open",resolve,{once:true});ws.addEventListener("error",reject,{once:true});});
  let seq=0;const pending=new Map();
  function cdp(method,params={}){return new Promise((resolve,reject)=>{const id=++seq;const timeout=setTimeout(()=>{pending.delete(id);reject(Error("CDP timeout "+method));},12000);pending.set(id,{resolve,reject,timeout});ws.send(JSON.stringify({id,method,params}));});}
  ws.addEventListener("message",e=>{const m=JSON.parse(e.data);
    if(m.id){const job=pending.get(m.id);if(job){pending.delete(m.id);clearTimeout(job.timeout);m.error?job.reject(Error(m.error.message)):job.resolve(m.result);}return;}
    if(m.method==="Runtime.exceptionThrown")errors.push(m.params.exceptionDetails.text);
    if(m.method==="Network.requestWillBeSent")requests.push({url:m.params.request.url,type:m.params.type,initiator:m.params.initiator?.type});
    if(m.method==="Fetch.requestPaused"){
      const u=m.params.request.url;
      const allow=u.startsWith(origin+"/")||u.startsWith("blob:"+origin+"/");
      cdp(allow?"Fetch.continueRequest":"Fetch.failRequest",allow?{requestId:m.params.requestId}:{requestId:m.params.requestId,errorReason:"BlockedByClient"}).catch(e=>errors.push(e.message));
    }
  });
  await cdp("Page.enable");await cdp("Runtime.enable");await cdp("Network.enable");await cdp("DOM.enable");
  await cdp("Fetch.enable",{patterns:[{urlPattern:"*"}]});
  await cdp("Emulation.setDeviceMetricsOverride",{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
  await cdp("Page.setDownloadBehavior",{behavior:"allow",downloadPath:downloads});
  async function run(expression){const r=await cdp("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true,userGesture:true});if(r.exceptionDetails)throw Error(r.exceptionDetails.text);return r.result.value;}
  const q=id=>"document.querySelector("+JSON.stringify(id)+")";
  const click=async id=>run(q(id)+".click()");
  const fill=async(id,value)=>run("(()=>{const e="+q(id)+";e.value="+JSON.stringify(value)+";e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}));})()");
  const textOf=id=>run(q(id)+".textContent");
  const condition=(expr,desc)=>wait(()=>run(expr),desc);
  async function file(id,fn){const doc=await cdp("DOM.getDocument");const n=await cdp("DOM.querySelector",{nodeId:doc.root.nodeId,selector:id});assert(n.nodeId);await cdp("DOM.setFileInputFiles",{nodeId:n.nodeId,files:[fn]});}
  await cdp("Page.navigate",{url:origin+"/"});
  await condition("!!document.querySelector('#unlock-form')","unlock screen");
  await fill("#token",token);await click("#unlock-form button[type=submit]");
  await condition("!document.querySelector('#studio').hidden","unlocked");
  assert.equal(await textOf("#metric-confidence"),"81.4%");
  await condition("!document.querySelector('#private-brand-logo').hidden && document.querySelector('#private-brand-logo').naturalWidth===1","synthetic authenticated logo");
  await fill("#script-input","دراس");await click("#preview");
  await condition("!!document.querySelector('#suggestions .suggestion')","lexicon preview");
  await click("#save");await condition("!document.querySelector('#toast').hidden","saved");
  await click("#lang");assert.equal(await run("document.documentElement.dir"),"ltr");
  assert.equal(await run(q("#script-input")+".value"),"دراس");
  const wav=tone(),digest=createHash("sha256").update(wav).digest("hex"),wavPath=path.join(tmp,"test.wav");
  fs.writeFileSync(wavPath,wav);
  const qaPath=path.join(tmp,"test.json");
  fs.writeFileSync(qaPath,JSON.stringify({schema:"joushen.voice.private-qa.v1",campaign_version:"v5",mode:"zero_cost_local",threshold:0.5,reference_script:"not_supplied",human_review:"pending",auto_repair_applied:false,model_bin_sha256:"a".repeat(64),clips:Array.from({length:5},(_,i)=>({clip_id:"D0"+(i+1),source_sha256:digest,review_all_dialogue:true,issues:[{word:"synthetic",start_s:.2,end_s:.3,confidence:.2,status:"needs_native_review",reason:"low_asr_confidence",confirmed_error:false}]}))}));
  await file("#media-file",wavPath);await file("#qa-file",qaPath);
  await condition("!!document.querySelector('#marker-list button:not([disabled])')","media hash and marker");
  await click("#marker-list button");assert(Math.abs(await run(q("#media-player")+".currentTime")-.2)<.1);
  await click("#play");await condition("!document.querySelector('#media-player').paused","audio playback");
  await click("#play");
  await click("#nav [data-view=quality]");assert.equal(await run("document.querySelectorAll('.quality-row').length"),5);assert.equal(await run("document.querySelectorAll('.repair-row').length"),5);assert((await textOf("#repair-pilot")).includes("D01"));
  await click("#nav [data-view=compare]");
  for(const k of ["a","b"]){await file("#sample-"+k,wavPath);await fill("#rating-"+k+"-naturalness","4");}
  await condition("!document.querySelector('#export-ratings').disabled","A/B hashes ready");
  await click("#export-ratings");
  const ratings=await wait(()=>{const f=path.join(downloads,"voice-ab-draft.json");return fs.existsSync(f)&&JSON.parse(fs.readFileSync(f,"utf8"));},"A/B export");
  assert.equal(ratings.sample_sha256.a,digest);assert.equal(ratings.complete,false);
  // M3.3: direction evidence persists, same-field edit after save is not lost.
  await click("#nav [data-view=direction]");
  await condition("!!document.querySelector('#dir-D01-reference_draft')&&!document.querySelector('#save-direction').disabled","direction load");
  await fill("#dir-D01-reference_draft","First synthetic draft");await click("#save-direction");
  await condition("document.querySelector('#direction-status').textContent==='Saved draft'","first direction save");
  await fill("#dir-D01-reference_draft","Second synthetic draft");
  for(let i=2;i<=5;i++)await fill("#dir-D0"+i+"-reference_draft","Synthetic clip "+i);
  await click("#add-pronunciation");await fill("#dict-written-0","test");await fill("#dict-hint-0","test hint");await click("#save-direction");
  await condition("document.querySelector('#direction-status').textContent==='Saved draft'","second direction save");
  assert.equal(await run(q("#dir-D01-reference_draft")+".value"),"Second synthetic draft");
  await fill("#reference-receipt","b".repeat(64));await click("#reference-attested");await click("#export-reference");
  const ref=await wait(()=>{const f=path.join(downloads,"voice-reference-record.json");return fs.existsSync(f)&&JSON.parse(fs.readFileSync(f,"utf8"));},"reference export");
  assert.equal(ref.clips[0].text,"Second synthetic draft");
  await click("#direction-handoff");
  const directionHandoff=await wait(()=>{const f=path.join(downloads,"voice-direction-handoff.json");return fs.existsSync(f)&&JSON.parse(fs.readFileSync(f,"utf8"));},"direction handoff");
  assert.equal(directionHandoff.clips,undefined);assert.equal(directionHandoff.reference_draft_count,5);assert.equal(directionHandoff.release_authorized,false);
  // M3.4: imported snapshot only (not a simulated live worker or release gate).
  const execPath=path.join(tmp,"execution.json");
  const execution={schema:"joushen.voice.execution-summary.v1",mode:"zero_cost_local",profile:{device:"cpu",compute_type:"int8",threads:1,workers:1,beam_size:1,language:"ar",vad_filter:false,word_timestamps:true,condition_on_previous_text:false},
    completed_count:1,clip_count:5,full_timed_asr_ready:false,provider_calls:0,reference_status:"not_supplied",native_review_status:"pending",generation_authorized:false,release_authorized:false,
    clips:Array.from({length:5},(_,i)=>({clip_id:"D0"+(i+1),status:i===0?"completed":i===1?"failed":"pending",attempts:i<2?1:0,reason:i===1?"worker_exit":"none",elapsed_ms:i<2?500:0,sampled_peak_rss_bytes:i<2?1048576:0,last_stage:i===0?"write":i===1?"inference":"not_started",last_exit_code:i===0?0:i===1?-9:null,observed_word_count:i===0?1:null,low_confidence_word_count:i===0?0:null}))};
  fs.writeFileSync(execPath,JSON.stringify(execution));await file("#execution-file",execPath);
  await condition("document.querySelectorAll('#execution-rows .execution-row').length===5","M3.4 imported queue rows");
  assert((await textOf("#execution-status")).includes("Full timed file unavailable"));
  assert((await textOf("#execution-rows")).includes("exit -9"));
  const adaptivePath=path.join(tmp,"adaptive.json");
  const adaptiveProfile={...execution.profile,strategy:"experimental_short_encoder_v1",core_seconds:4,context_seconds:0.5,encoder_frames:500,temperature:0.0,max_new_tokens:96,best_of:1};
  fs.writeFileSync(adaptivePath,JSON.stringify({...execution,profile:adaptiveProfile}));
  await file("#execution-file",adaptivePath);
  await condition("document.querySelector('#execution-status').textContent.includes('Experimental: short windows')","M3.5 adaptive snapshot distinguished");
  const timedPath=path.join(tmp,"timed.json");
  fs.writeFileSync(timedPath,JSON.stringify({schema:"joushen.voice.timed-asr.v1",campaign_version:"v5",mode:"zero_cost_local",provider_calls:0,model_bin_sha256:"a".repeat(64),clips:Array.from({length:5},(_,i)=>({clip_id:"D0"+(i+1),media_sha256:i===0?digest:"f".repeat(64),words:[{word:"synthetic",start_s:.2,end_s:.3,confidence:.4}]}))}));
  await file("#timed-file",timedPath);
  await condition("document.querySelector('#timed-status').textContent.includes('Imported')","timed import");
  await click("#nav [data-view=editor]");await condition("!!document.querySelector('#timed-list button:not([disabled])')","hash-matched observed word");
  await fill("#clip-select","D02");assert.equal(await run("document.querySelectorAll('#timed-list button').length"),0);
  await fill("#clip-select","D01");await click("#nav [data-view=direction]");
  const manifest={schema:"joushen.voice.saudi-acceptance-manifest.v1",campaign_version:"v5",qa_sha256:"a".repeat(64),reference_status:"operator_recorded",clips:Array.from({length:5},(_,i)=>({clip_id:"D0"+(i+1),media_sha256:digest,reference_sha256:"b".repeat(64),uncertainty_markers:[{issue_id:"D0"+(i+1)+"-U001",start_s:.2,end_s:.3,asr_confidence:.4}]})),required_reviewers:2,minimum_each_rating:4,mode:"zero_cost_local",generation_authorized:false,release_authorized:false};
  function sorted(x){if(Array.isArray(x))return x.map(sorted);if(x&&typeof x==="object")return Object.fromEntries(Object.keys(x).sort().map(k=>[k,sorted(x[k])]));return x;}
  const packetPath=path.join(tmp,"packet.json");
  fs.writeFileSync(packetPath,JSON.stringify({manifest,manifest_sha256:createHash("sha256").update(JSON.stringify(sorted(manifest))).digest("hex"),review_template:{},status:"awaiting_two_reviewers",release_authorized:false}));
  await file("#review-packet",packetPath);
  await condition("!!document.querySelector('#review-id')","review form");
  assert.equal(await run(q("#review-id")+".value"),"");
  await fill("#review-id","synthetic_reviewer");await fill("#review-receipt","c".repeat(64));
  await run(`(()=>{for(const s of document.querySelectorAll("#review-form select")){s.value=s.id.includes("additional_errors_found")?"false":s.id.endsWith("-U001")?"clear_as_spoken":["naturalness","intelligibility","saudi_fit","brand_fidelity"].some(k=>s.id.endsWith(k))?"4":"true";s.dispatchEvent(new Event("change",{bubbles:true}));}})()`);
  await click("#review-export");
  const reviewer=await wait(()=>{const f=path.join(downloads,"voice-native-review-record.json");return fs.existsSync(f)&&JSON.parse(fs.readFileSync(f,"utf8"));},"review export");
  assert.equal(reviewer.clips.length,5);assert.equal(reviewer.clips[0].ratings.saudi_fit,4);
  // Ordinary save must invalidate direction export, not disable editing indefinitely.
  await click("#save");
  await condition("document.querySelector('#direction-status').textContent.includes('Stale')&&!document.querySelector('#save-direction').disabled","ordinary save stale direction");
  await click("#save-direction");await condition("document.querySelector('#direction-status').textContent==='Saved draft'","resaved direction");
  await click("#nav [data-view=models]");assert.equal(await run("document.querySelectorAll('.model-row').length"),5);
  await click("#nav [data-view=integrations]");await click("#export-handoff");
  const handoff=await wait(()=>{const f=path.join(downloads,"voice-handoff-draft.json");return fs.existsSync(f)&&JSON.parse(fs.readFileSync(f,"utf8"));},"handoff export");
  assert.equal(handoff.schema,"joushen.voice.handoff.v2");assert.equal(handoff.release_authorized,false);
  await click("#nav [data-view=editor]");await click("#lang");
  assert.equal(await run("document.documentElement.dir"),"rtl");
  const screenshot=await cdp("Page.captureScreenshot",{format:"png"});assert(screenshot.data.length>1000);
  await cdp("Emulation.setDeviceMetricsOverride",{width:390,height:844,deviceScaleFactor:1,mobile:false});
  assert(await run("document.documentElement.scrollWidth<=innerWidth"),"mobile overflow");
  await click("#nav [data-view=direction]");assert(await run("document.documentElement.scrollWidth<=innerWidth"),"direction mobile overflow");
  await click("#add-project");await fill("#new-title","Synthetic test");await click("#new-form button[type=submit]");
  await condition("document.querySelector('#project-title').textContent==='Synthetic test'","new project");
  assert.equal(await textOf("#metric-confidence"),"—");await click("#nav [data-view=direction]");await condition("!!document.querySelector('#dir-P01-reference_draft')","generic direction scope");assert(await run("document.querySelector('#native-review').hidden"));assert(await run("document.querySelector('#execution-panel').hidden&&document.querySelectorAll('#execution-rows .execution-row').length===0"));await click("#nav [data-view=quality]");assert.equal(await run("document.querySelectorAll('.repair-row').length"),0);assert(await run("document.querySelector('#repair-pilot').hidden"));
  await click("#lock");await condition("!document.querySelector('#unlock').hidden","lock");
  assert.deepEqual(errors,[]);
  // Chromium native media controls emit Image events for embedded SVG UI icons.
  // They are data: objects, not network requests. Fetch interception remains
  // unchanged: only exact local origin / blobs continue; any remote URL fails.
  const nativeImage=r=>r.type==="Image"&&r.initiator==="other"&&r.url.startsWith("data:image/svg+xml;base64,");
  const unexpected=requests.filter(r=>!r.url.startsWith(origin+"/")&&!r.url.startsWith("blob:"+origin+"/")&&!nativeImage(r));
  console.log("Chromium internal non-network SVG image events:",requests.filter(nativeImage).length);
  assert.deepEqual(unexpected.map(r=>({url:r.url.startsWith("data:")?r.url.slice(0,32):r.url.slice(0,180),type:r.type,initiator:r.initiator})),[],"unexpected renderer request");
  console.log("CDP browser PASS: actual rendering RTL/LTR, local playback, hash/seek, A/B and handoff export, mobile width, new project, lock.");
}
main().catch(err=>{console.error(err.message);process.exitCode=1;}).finally(async()=>{if(ws)ws.close();if(chrome)chrome.kill();if(backend)backend.stop();await sleep(500);try{fs.rmSync(tmp,{recursive:true,force:true});}catch{}});
