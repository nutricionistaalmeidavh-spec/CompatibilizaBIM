'use strict';
const reviewChannels = new Set(['cbim:render-studio-ifc','cbim:return-to-app']);

function guardedIpc(native, getWindow, home, reviewWorkspace) {
  function authorize(event, channel) {
    const win = getWindow();
    if (!win || win.isDestroyed() || event.sender !== win.webContents ||
        !event.senderFrame || event.senderFrame !== event.sender.mainFrame ||
        event.senderFrame.url !== event.sender.getURL()) throw Error('Origem IPC inválida.');
    if (reviewChannels.has(channel)) return reviewWorkspace(win);
    const current = new URL(event.senderFrame.url);
    current.hash = '';
    if (current.href !== home.href) throw Error('Operação indisponível nesta tela.');
  }
  return {
    handle(channel, handler) {
      native.handle(channel,(event,...args)=>{
        authorize(event,channel);
        return handler(event,...args);
      });
    },
    on(channel, handler) {
      native.on(channel,(event,...args)=>{
        try { authorize(event,channel); handler(event,...args); }
        catch(error) { event.returnValue={ok:false,error:error.message}; }
      });
    }
  };
}

function validateSources(files,options) {
  if (!Array.isArray(files)||!files.length||files.length>12||(options!==undefined&&files.length!==2))
    throw Error('Quantidade de arquivos IFC inválida.');
  if (options!==undefined) {
    const {mode='intersection',tolerance=.002,clearance=.05}=options;
    if (!['intersection','collision','clearance'].includes(mode)||
        !Number.isFinite(tolerance)||tolerance<0||tolerance>1||
        !Number.isFinite(clearance)||clearance<0||clearance>100)
      throw Error('Parâmetros IFC inválidos.');
  }
  for (const file of files) {
    if (typeof file?.name!=='string'||!/[.]ifc$/i.test(file.name)||file.name.length>255||
        typeof file.base64!=='string'||file.base64.length>90000000) throw Error('Fonte IFC inválida.');
    const bytes=Buffer.from(file.base64,'base64');
    if (bytes.length>64*1024*1024||bytes.toString('base64')!==file.base64||
        !bytes.subarray(0,512).toString('latin1').includes('ISO-10303-21'))
      throw Error('Conteúdo IFC inválido.');
  }
}
module.exports={guardedIpc,validateSources};
