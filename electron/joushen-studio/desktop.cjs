"use strict";
// Opt-in secure local development host, using a launcher-owned loopback backend.
const path=require("node:path"),fs=require("node:fs");
const { app, BrowserWindow, session } = require("electron");
const { launchBackend }=require("./desktop-backend.cjs");
const { allowsRequest, allowsNavigation, allowsDownload, webPreferences } = require("./desktop-policy.cjs");
app.setName("Joushen Voice Studio Review");
const userData=path.join(app.getPath("appData"),"JoushenVoiceStudioReview");
fs.mkdirSync(userData,{recursive:true,mode:0o700});
app.setPath("userData",userData);
app.commandLine.appendSwitch("disable-background-networking");
app.commandLine.appendSwitch("disable-component-update");
app.commandLine.appendSwitch("disable-sync");
app.commandLine.appendSwitch("no-proxy-server");
app.commandLine.appendSwitch("dns-prefetch-disable");
app.commandLine.appendSwitch("disable-features","OptimizationHints,MediaRouter,AutofillServerCommunication");
if (!app.requestSingleInstanceLock()) app.quit();
else {
  let window,backend,quitting=false;
  app.on("second-instance",()=>{ if(window&&!window.isDestroyed()){window.restore();window.focus();} });
  app.on("window-all-closed",()=>app.quit());
  app.on("before-quit",()=>{quitting=true;if(backend)backend.stop();});
  app.whenReady().then(async()=>{
    backend=await launchBackend({stateDir:process.env.JOUSHEN_STUDIO_STATE_DIR,token:process.env.JOUSHEN_STUDIO_TOKEN});
    const {origin, child}=backend;
    child.once("exit",()=>{if(quitting)return;if(window&&!window.isDestroyed())window.destroy();app.exit(2);});
    const isolated=session.fromPartition(webPreferences.partition,{cache:false});
    isolated.webRequest.onBeforeRequest((details,callback)=>callback({cancel:!allowsRequest(details.url,origin)}));
    isolated.setPermissionRequestHandler((_wc,_permission,callback)=>callback(false));
    isolated.setPermissionCheckHandler(()=>false);
    isolated.on("will-download",(event,item)=>{
      if(!allowsDownload(item.getURL(),origin)){event.preventDefault();return;}
      item.setSaveDialogOptions({title:"Save local review export"});
    });
    window=new BrowserWindow({width:1440,height:960,minWidth:390,minHeight:600,show:false,
      title:"Joushen Voice Studio · Local Review",autoHideMenuBar:true,webPreferences:{...webPreferences}});
    const contents=window.webContents;
    contents.setWindowOpenHandler(()=>({action:"deny"}));
    contents.on("will-navigate",(event,url)=>{if(!allowsNavigation(url,origin))event.preventDefault();});
    contents.on("will-redirect",(event,url)=>{if(!allowsNavigation(url,origin))event.preventDefault();});
    contents.on("will-attach-webview",event=>event.preventDefault());
    window.once("ready-to-show",()=>window.show());
    window.on("closed",()=>{window=undefined;});
    await window.loadURL(origin+"/");
  }).catch(()=>{if(backend)backend.stop();console.error("Local studio backend preflight failed.");app.exit(2);});
}
