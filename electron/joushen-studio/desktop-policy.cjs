"use strict";
const ORIGIN = "http://127.0.0.1:3923";
const PATHS = new Set(["/","/studio.css","/studio.js","/api/bootstrap","/api/projects/create","/api/projects/update","/api/lexicon/preview","/api/handoff","/api/brand-logo","/api/direction/load","/api/direction/save","/api/direction/handoff","/api/direction/reference","/api/direction/timed","/api/direction/execution","/api/direction/review/template","/api/direction/review/check"]);
function validOrigin(value) {
  try {const u=new URL(value);return u.origin===value&&u.protocol==="http:"&&u.hostname==="127.0.0.1"&&Number(u.port)>=1024&&Number(u.port)<=65535;}catch{return false;}
}
function allowsRequest(value,origin=ORIGIN) {
  if(!validOrigin(origin))return false;
  try {
    const u = new URL(value);
    if (u.protocol === "blob:") return u.origin === origin;
    return u.origin === origin && !u.username && !u.password && !u.search && !u.hash && PATHS.has(u.pathname);
  } catch { return false; }
}
function allowsNavigation(value,origin=ORIGIN) { return validOrigin(origin)&&value === origin + "/"; }
function allowsDownload(value,origin=ORIGIN) {
  try { const u = new URL(value); return validOrigin(origin)&&u.protocol === "blob:" && u.origin === origin; } catch { return false; }
}
const webPreferences = Object.freeze({
  nodeIntegration:false,contextIsolation:true,sandbox:true,webSecurity:true,
  allowRunningInsecureContent:false,webviewTag:false,devTools:false,
  spellcheck:false,partition:"joushen-studio-ephemeral"
});
module.exports={ORIGIN,validOrigin,allowsRequest,allowsNavigation,allowsDownload,webPreferences};
