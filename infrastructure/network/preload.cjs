// Download packages concurrently. apt verifies the cached files against its signed index.
const fs = require("node:fs");
const {execFileSync}=require("node:child_process");
fs.mkdirSync("/var/cache/apt/archives",{recursive:true});
const paths = execFileSync("apt-get",["--print-uris","--yes","--no-install-recommends","install","chromium-headless-shell","ca-certificates"],{encoding:"utf8"}).split("\n").filter(line=>line.startsWith("'"));
async function download(){
  while(paths.length){
    const [raw,file,size]=paths.pop().split(" ");
    const url=raw.slice(1,-1).replace(/^http:/,"https:");
    for(let attempt=0;attempt<4;attempt++){
      try{
        const response=await fetch(url,{signal:AbortSignal.timeout(180000)});
        if(!response.ok)throw Error(response.status);
        const buf=Buffer.from(await response.arrayBuffer());
        if(buf.length!==Number(size))throw Error("incomplete");
        fs.writeFileSync("/var/cache/apt/archives/"+file,buf);
        console.log(file);
        break;
      }catch(e){console.warn(file,e.message)}
    }
  }
}
Promise.all(Array.from({length:8},download)).catch(e=>{console.error(e);process.exitCode=1})

