"use strict";
const test=require("node:test"),assert=require("node:assert/strict");
const p=require("../electron/joushen-studio/desktop-policy.cjs");
test("same-origin allowlist",()=>{for(const path of ["/","/studio.css","/studio.js","/api/bootstrap","/api/handoff","/api/direction/load","/api/direction/save","/api/direction/handoff","/api/direction/reference","/api/direction/timed","/api/direction/execution","/api/direction/review/template","/api/direction/review/check"])assert(p.allowsRequest(p.ORIGIN+path));assert(p.allowsRequest("blob:"+p.ORIGIN+"/abc"));});
test("external, lookalike and unsupported paths denied",()=>{for(const url of ["https://example.invalid","http://localhost:3923/","http://127.0.0.1:3924/","http://127.0.0.1:3923.evil.invalid/","http://user@127.0.0.1:3923/","http://127.0.0.1:3923/?token=x","http://127.0.0.1:3923/api/generate","http://127.0.0.1:3923/api/direction/generate","file:///tmp/a","blob:https://example.invalid/a","data:text/html,x","javascript:alert(1)"])assert.equal(p.allowsRequest(url),false,url);});
test("navigation and export policy",()=>{assert(p.allowsNavigation(p.ORIGIN+"/"));assert(!p.allowsNavigation(p.ORIGIN+"/api/bootstrap"));assert(p.allowsDownload("blob:"+p.ORIGIN+"/id"));assert(!p.allowsDownload(p.ORIGIN+"/studio.js"));});
test("secure ephemeral renderer preferences",()=>{assert.equal(p.webPreferences.nodeIntegration,false);assert.equal(p.webPreferences.sandbox,true);assert.equal(p.webPreferences.contextIsolation,true);assert.equal(p.webPreferences.webSecurity,true);assert.equal(p.webPreferences.webviewTag,false);assert(!p.webPreferences.partition.startsWith("persist:"));});
test("dynamic origin cannot grant other origins or proof access",()=>{
  const o="http://127.0.0.1:45123";
  assert(p.allowsRequest(o+"/api/bootstrap",o));assert(!p.allowsRequest(o+"/api/desktop-proof",o));
  assert(!p.allowsRequest(p.ORIGIN+"/",o));assert(!p.validOrigin("http://example.invalid:45123"));
});
test("launcher owns ephemeral Python process and verifies its HMAC proof",async()=>{
  const fs=require("node:fs"),os=require("node:os"),path=require("node:path");
  const {launchBackend}=require("../electron/joushen-studio/desktop-backend.cjs");
  const state=fs.mkdtempSync(path.join(os.tmpdir(),"joushen-desktop-test-"));let backend;
  try {
    backend=await launchBackend({stateDir:state,token:"d".repeat(64),brandLogo:""});
    assert(p.validOrigin(backend.origin));const r=await fetch(backend.origin+"/api/bootstrap",{headers:{Authorization:"Bearer "+"d".repeat(64)}});
    assert.equal(r.status,200);assert.equal((await r.json()).policy.release_authorized,false);
  }finally{if(backend){const done=new Promise(resolve=>backend.child.once("exit",resolve));backend.stop();await done;}fs.rmSync(state,{recursive:true,force:true});}
});
