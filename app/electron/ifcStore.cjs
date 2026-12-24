'use strict';
const fs=require('node:fs');
const path=require('node:path');
const {createHash,randomUUID}=require('node:crypto');
const {validateSources}=require('./ipcPolicy.cjs');
const digest=bytes=>createHash('sha256').update(bytes).digest('hex');

function ifcStore(root){
  const dir=path.join(root,'ifc-blobs');
  function target(id){
    if(!/^[a-f0-9]{64}$/.test(id))throw Error('Identificador IFC inválido.');
    fs.mkdirSync(dir,{recursive:true});
    if(fs.lstatSync(dir).isSymbolicLink())throw Error('Pasta IFC inválida.');
    return path.join(dir,id+'.ifc');
  }
  function read(id){
    const file=target(id);
    const stat=fs.lstatSync(file);
    if(!stat.isFile()||stat.size>64*1024*1024)throw Error('Fonte IFC inválida.');
    const bytes=fs.readFileSync(file);
    if(digest(bytes)!==id)throw Error('Integridade IFC comprometida. Restaure o backup completo.');
    return bytes.toString('base64');
  }
  function put(data){
    validateSources([{name:'model.ifc',base64:data}]);
    const bytes=Buffer.from(data,'base64');
    const id=digest(bytes), file=target(id);
    if(fs.existsSync(file)){read(id);return id;}
    const tmp=file+'.'+randomUUID()+'.pending';
    try{
      fs.writeFileSync(tmp,bytes,{flag:'wx',mode:0o600,flush:true});
      fs.renameSync(tmp,file);
    }finally{fs.rmSync(tmp,{force:true});}
    return id;
  }
  return {put,read};
}
module.exports={ifcStore};
