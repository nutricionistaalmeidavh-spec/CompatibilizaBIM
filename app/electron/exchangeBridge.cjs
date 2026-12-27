'use strict';
// Confere um IFC para troca com o Revit e o Navisworks e grava uma cópia com a posição no mapa. O original só é lido.
const crypto=require('node:crypto');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {checkIfc}=require('./frameBridge.cjs');
const {runEngine}=require('./hydraulicsBridge.cjs');
const {pythonStudioCommand}=require('./studioWindow.cjs');

const MAX_REQUEST=20_000;
// A tela só conhece um código: ela não escolhe caminho de arquivo, nem para ler nem para gravar.
const chosen=new Map();
const same=(a,b)=>path.resolve(a).toLowerCase()===path.resolve(b).toLowerCase();

async function exchangeRequest(input,{appSourceDir,resourcesDir,chooseFile,chooseOutput,startProcess}){
  if(!input||typeof input!=='object'||Array.isArray(input))throw Error('Pedido inválido.');
  const {action,token,request}=input;
  if(action==='choose'){
    const file=await chooseFile();
    if(!file)return {ok:true,canceled:true};
    const size=checkIfc(file),id=crypto.randomUUID();
    chosen.clear();chosen.set(id,file);
    return {ok:true,token:id,name:path.basename(file),size};
  }
  if(action!=='inspect'&&action!=='write')throw Error('Operação desconhecida.');
  const source=typeof token==='string'?chosen.get(token):undefined;
  if(!source)throw Error('Escolha o arquivo IFC de novo.');
  checkIfc(source);
  let body={action},output;
  if(action==='write'){
    if(!request||typeof request!=='object'||Array.isArray(request))throw Error('Falta a posição no mapa.');
    output=await chooseOutput(source.replace(/\.ifc$/i,'')+'-no-mapa.ifc');
    if(!output)return {ok:true,canceled:true};
    if(!/\.ifc$/i.test(output))output+='.ifc';
    if(same(output,source))return {ok:false,error:'Escolha outro nome: o arquivo original não é alterado.'};
    body={action,request,output};
  }
  const text=JSON.stringify(body);
  if(text.length>MAX_REQUEST)throw Error('O pedido é grande demais.');
  const command=pythonStudioCommand({appSourceDir,resourcesDir});
  const prefix=command.prefix[0]==='studio'?['georef']:['-m','compatibilizabim_core.georef.cli'];
  const temp=fs.mkdtempSync(path.join(os.tmpdir(),'cbim-troca-'));
  try{
    const file=path.join(temp,'pedido.json');
    fs.writeFileSync(file,text,{encoding:'utf8',mode:0o600});
    const answer=await runEngine(command,[...prefix,'--ifc',source,'--request',file],{timeout:600000,startProcess});
    let result;
    try{result=JSON.parse(answer.trim().split(/\r?\n/).at(-1));}catch{throw Error('O motor não devolveu uma resposta válida.');}
    return output&&result.ok?{...result,name:path.basename(output)}:result;
  }finally{fs.rmSync(temp,{recursive:true,force:true});}
}
module.exports={exchangeRequest};
