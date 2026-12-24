'use strict';
const fs=require('node:fs');
const path=require('node:path');
const {spawn}=require('node:child_process');

function moduleDirectory(resources,appRoot,packaged){
  const roots=[resources,...(packaged?[]:[path.resolve(appRoot,'..')])];
  for(const root of roots){
    if(root && fs.existsSync(path.join(root,'modules','compatibilizabim','__init__.py')))
      return path.join(root,'modules');
  }
  throw Error('Módulos BIM não encontrados. Verifique o runtime da instalação.');
}

function monitor(child,{signal,timeout=900000}={}){
  let failure;
  function stop(reason='Processamento cancelado.'){
    if(failure||child.exitCode!==null||child.signalCode!==null)return false;
    failure=new Error(reason);
    if(process.platform==='win32' && child.pid){
      const killer=spawn(path.join(process.env.SystemRoot,'System32','taskkill.exe'),
        ['/PID',String(child.pid),'/T','/F'],{windowsHide:true,stdio:'ignore'});
      killer.once('error',()=>child.kill());
      killer.once('close',code=>{if(code)child.kill();});
    }else if(child.pid){
      try{process.kill(-child.pid,'SIGKILL');}catch{child.kill('SIGKILL');}
    }
    return true;
  }
  const abort=()=>stop();
  const timer=setTimeout(()=>stop('Tempo limite do motor BIM excedido.'),timeout);
  timer.unref();
  signal?.addEventListener('abort',abort,{once:true});
  if(signal?.aborted)abort();
  child.once('close',()=>{
    clearTimeout(timer);
    signal?.removeEventListener('abort',abort);
  });
  return {stop,get failure(){return failure;}};
}
module.exports={moduleDirectory,monitor};
