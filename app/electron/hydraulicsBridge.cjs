'use strict';
// Cálculo de água e de esgoto sobre um projeto já convertido. O motor é o mesmo da revisão.
const crypto=require('node:crypto');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {spawn}=require('node:child_process');
const {monitor}=require('./processControl.cjs');
const {resolveCbimWorkspace,pythonStudioCommand}=require('./studioWindow.cjs');

const ACTIONS=new Set(['network','calculate','memory']);
const SYSTEMS=new Set(['cold_water','hot_water','sanitary']);
const MAX_REQUEST=4_000_000,MAX_ANSWER=64_000_000;
const running=new Set();

function validateHydraulicsRequest(input){
  if(!input||typeof input!=='object'||Array.isArray(input))throw Error('Pedido de cálculo inválido.');
  const {workspace,action,system,request}=input;
  if(typeof workspace!=='string'||!workspace||workspace.length>4096)throw Error('Escolha um projeto convertido.');
  if(!ACTIONS.has(action))throw Error('Operação de cálculo desconhecida.');
  if(!SYSTEMS.has(system))throw Error('Escolha água fria, água quente ou esgoto.');
  if(action!=='network'&&(!request||typeof request!=='object'||Array.isArray(request)))throw Error('Faltam os dados do cálculo.');
  const body=JSON.stringify({action,system,...(action==='network'?{}:{request})});
  if(body.length>MAX_REQUEST)throw Error('O pedido de cálculo é grande demais.');
  return {workspace,body};
}

function runEngine(command,args,{timeout=180000,startProcess=spawn}={}){
  return new Promise((resolve,reject)=>{
    const child=startProcess(command.program,args,{env:command.env,windowsHide:true,detached:process.platform!=='win32',stdio:['ignore','pipe','pipe']});
    const control=monitor(child,{timeout});
    running.add(control);
    const chunks=[];let size=0,stderr='';
    child.stdout.on('data',chunk=>{size+=chunk.length;if(size>MAX_ANSWER)control.stop('A resposta do cálculo passou do limite.');else chunks.push(chunk);});
    child.stderr.on('data',chunk=>{stderr=(stderr+chunk).slice(-4000);});
    child.once('error',error=>{running.delete(control);reject(error);});
    child.once('close',code=>{
      running.delete(control);
      if(control.failure)return reject(control.failure);
      if(code!==0)return reject(Error('O motor de cálculo parou: '+(stderr.trim().split(/\r?\n/).at(-1)||'código '+code)));
      resolve(Buffer.concat(chunks).toString('utf8'));
    });
  });
}

/** Erro de entrada volta como resposta com a lista do que falta; só falha do motor vira exceção. */
async function hydraulicsRequest(input,{documentsDir,appSourceDir,resourcesDir,openPath,startProcess}){
  const {workspace,body}=validateHydraulicsRequest(input);
  const target=resolveCbimWorkspace(documentsDir,workspace);
  const command=pythonStudioCommand({appSourceDir,resourcesDir});
  const prefix=command.prefix[0]==='studio'?['hydraulics']:['-m','compatibilizabim_core.hydraulics.cli'];
  const folder=fs.mkdtempSync(path.join(os.tmpdir(),'cbim-calculo-'));
  try{
    const file=path.join(folder,crypto.randomUUID()+'.json');
    fs.writeFileSync(file,body,{encoding:'utf8',mode:0o600});
    const output=await runEngine(command,[...prefix,'--workspace',target,'--request',file],{startProcess});
    let answer;
    try{answer=JSON.parse(output.trim().split(/\r?\n/).at(-1));}catch{throw Error('O motor de cálculo não devolveu uma resposta válida.');}
    if(answer.pdf){
      const pdf=fs.realpathSync(answer.pdf);
      if(path.dirname(pdf)!==path.join(target,'reports')||path.extname(pdf)!=='.pdf')throw Error('A memória foi gravada fora do projeto.');
      const problem=await openPath?.(pdf);
      answer.openError=problem||null;
    }
    return answer;
  }finally{fs.rmSync(folder,{recursive:true,force:true});}
}
function stopHydraulics(){for(const control of running)control.stop();}
module.exports={runEngine,validateHydraulicsRequest,hydraulicsRequest,stopHydraulics};
