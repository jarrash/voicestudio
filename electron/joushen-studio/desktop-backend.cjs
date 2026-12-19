"use strict";
const {spawn}=require("node:child_process");
const {randomBytes,createHmac,timingSafeEqual}=require("node:crypto");
const path=require("node:path");
const {validOrigin}=require("./desktop-policy.cjs");
function backendProof(token,port,challenge){return createHmac("sha256",token).update("joushen-desktop-v1:"+port+":"+challenge).digest("hex");}
async function launchBackend({stateDir,token,brandLogo=process.env.JOUSHEN_STUDIO_BRAND_LOGO||"",python="python3",root=path.resolve(__dirname,"../..")}){
  if(typeof stateDir!=="string"||!path.isAbsolute(stateDir)||typeof token!=="string"||!/^[!-~]{32,256}$/.test(token))
    throw Error("Local state and random private token required");
  // Trusted operator controls local Python / checkout; inherited secret is never on argv or stdout.
  const child=spawn(python,["-m","joushen_voice.studio","--state-dir",stateDir,"--port","0"],
    {cwd:root,env:{...process.env,JOUSHEN_STUDIO_TOKEN:token,JOUSHEN_STUDIO_BRAND_LOGO:brandLogo},stdio:["ignore","pipe","ignore"],shell:false,windowsHide:true});
  try{
    const origin=await new Promise((resolve,reject)=>{
      let buffer="";
      const timer=setTimeout(()=>reject(Error("Local backend readiness timeout")),10000);
      const fail=()=>{clearTimeout(timer);reject(Error("Local backend failed"));};
      child.once("error",fail);child.once("exit",fail);
      child.stdout.on("data",chunk=>{
        buffer+=chunk.toString("utf8");if(buffer.length>1024){fail();return;}
        const line=buffer.split("\n")[0],match=/^Local studio: (http:\/\/127\.0\.0\.1:\d{4,5})\r?$/.exec(line);
        if(buffer.includes("\n")){clearTimeout(timer);if(match&&validOrigin(match[1]))resolve(match[1]);else reject(Error("Invalid readiness")); }
      });
    });
    const challenge=randomBytes(32).toString("hex"),port=new URL(origin).port;
    const result=await fetch(origin+"/api/desktop-proof",{headers:{"X-Joushen-Challenge":challenge},redirect:"error",signal:AbortSignal.timeout(4000)});
    const body=await result.json(),expected=backendProof(token,port,challenge);
    if(!result.ok||typeof body.proof!=="string"||!/^[a-f0-9]{64}$/.test(body.proof)||!timingSafeEqual(Buffer.from(expected,"hex"),Buffer.from(body.proof,"hex")))throw Error("Backend identity check failed");
    if(child.exitCode!==null||child.signalCode!==null)throw Error("Local backend exited");
    return {origin,child,stop:()=>child.kill()};
  }catch(e){child.kill();throw e;}
}
module.exports={launchBackend,backendProof};
