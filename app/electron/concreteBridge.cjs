'use strict';
// Segunda conta das seções de concreto. Só números entram e só a resposta em JSON sai.
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {runEngine}=require('./hydraulicsBridge.cjs');
const {pythonStudioCommand}=require('./studioWindow.cjs');

async function concreteRequest(cases,{appSourceDir,resourcesDir,startProcess}){
  if(!Array.isArray(cases)||cases.length<1||cases.length>20)throw Error('Seções inválidas para a segunda conta.');
  const body=JSON.stringify({cases});
  if(body.length>50_000)throw Error('Pedido grande demais para a segunda conta.');
  const command=pythonStudioCommand({appSourceDir,resourcesDir});
  const prefix=command.prefix[0]==='studio'?['concrete']:['-m','compatibilizabim_core.concrete.second_opinion'];
  const folder=fs.mkdtempSync(path.join(os.tmpdir(),'cbim-concreto-'));
  try{
    const file=path.join(folder,'pedido.json');
    fs.writeFileSync(file,body,{encoding:'utf8',mode:0o600});
    const output=await runEngine(command,[...prefix,'--request',file],{timeout:60000,startProcess});
    try{return JSON.parse(output.trim().split(/\r?\n/).at(-1));}catch{throw Error('A segunda conta não devolveu uma resposta válida.');}
  }finally{fs.rmSync(folder,{recursive:true,force:true});}
}
module.exports={concreteRequest};
