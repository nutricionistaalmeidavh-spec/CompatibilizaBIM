'use strict';
// Pórtico a partir de um IFC escolhido pela pessoa. O IFC só é lido; o que ela confirmou fica na pasta do programa.
const crypto=require('node:crypto');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {runEngine}=require('./hydraulicsBridge.cjs');
const {pythonStudioCommand}=require('./studioWindow.cjs');

const MAX_IFC=1024*1024*1024,MAX_REQUEST=4_000_000;
// A tela só conhece um código: ela não escolhe caminho de arquivo.
const chosen=new Map();

function checkIfc(file){
  if(typeof file!=='string'||!/\.ifc$/i.test(file))throw Error('Escolha um arquivo .ifc.');
  const stat=fs.statSync(file);
  if(!stat.isFile()||stat.size<20)throw Error('O arquivo está vazio.');
  if(stat.size>MAX_IFC)throw Error('O IFC passa de 1 GB. Exporte só a estrutura.');
  const handle=fs.openSync(file,'r');
  try{const head=Buffer.alloc(512);fs.readSync(handle,head,0,512,0);if(!head.toString('latin1').includes('ISO-10303-21'))throw Error('O arquivo não começa como um IFC.');}
  finally{fs.closeSync(handle);}
  return stat.size;
}

async function frameRequest(input,{documentsDir,appSourceDir,resourcesDir,chooseFile,startProcess}){
  if(!input||typeof input!=='object'||Array.isArray(input))throw Error('Pedido de cálculo inválido.');
  const {action,token,request}=input;
  if(action==='choose'){
    const file=await chooseFile();
    if(!file)return {ok:true,canceled:true};
    const size=checkIfc(file),id=crypto.randomUUID();
    chosen.clear();chosen.set(id,file);
    return {ok:true,token:id,name:path.basename(file),size};
  }
  if(action!=='open'&&action!=='calculate')throw Error('Operação de cálculo desconhecida.');
  const source=typeof token==='string'?chosen.get(token):undefined;
  if(!source)throw Error('Escolha o arquivo IFC de novo.');
  if(action==='calculate'&&(!request||typeof request!=='object'||Array.isArray(request)))throw Error('Faltam os dados do cálculo.');
  const body=JSON.stringify({action,...(action==='calculate'?{request}:{})});
  if(body.length>MAX_REQUEST)throw Error('O pedido de cálculo é grande demais.');
  checkIfc(source);
  const folder=path.join(documentsDir,'Engenharia360','CBIM','porticos');
  fs.mkdirSync(folder,{recursive:true});
  const command=pythonStudioCommand({appSourceDir,resourcesDir});
  const prefix=command.prefix[0]==='studio'?['frame']:['-m','compatibilizabim_core.frame.cli'];
  const temp=fs.mkdtempSync(path.join(os.tmpdir(),'cbim-portico-'));
  try{
    const file=path.join(temp,'pedido.json');
    fs.writeFileSync(file,body,{encoding:'utf8',mode:0o600});
    const output=await runEngine(command,[...prefix,'--ifc',source,'--folder',folder,'--request',file],{timeout:600000,startProcess});
    try{return JSON.parse(output.trim().split(/\r?\n/).at(-1));}catch{throw Error('O motor de cálculo não devolveu uma resposta válida.');}
  }finally{fs.rmSync(temp,{recursive:true,force:true});}
}
module.exports={frameRequest,checkIfc};
