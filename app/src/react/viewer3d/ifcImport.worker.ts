// Lê o IFC fora da tela. O arquivo é lido em pedaços do disco, e a memória é devolvida quando o trabalho acaba.
import {IfcImporter} from '@thatopen/fragments';
import wasmUrl from 'web-ifc/web-ifc.wasm?url';

const LEITURA=4*1024*1024;
self.onmessage=async(event:MessageEvent<{file:File}>)=>{
  try{
    const {file}=event.data,reader=new FileReaderSync();
    let start=-1,chunk=new Uint8Array(0);
    const read=(offset:number,size:number)=>{
      const from=Number(offset),length=Number(size);
      if(from<start||from+length>start+chunk.length){start=from;chunk=new Uint8Array(reader.readAsArrayBuffer(file.slice(from,from+Math.max(length,LEITURA))));}
      return chunk.subarray(from-start,from-start+length);
    };
    const importer=new IfcImporter();
    const wasm=new URL(wasmUrl,self.location.href).href;
    importer.wasm={path:wasm.slice(0,wasm.lastIndexOf('/')+1),absolute:true};
    // O nome do arquivo ganha um código na montagem; o web-ifc pede sempre o mesmo nome.
    importer.webIfcSettings={...importer.webIfcSettings,COORDINATE_TO_ORIGIN:true,MEMORY_LIMIT:2147483648};
    let last=0;
    const bytes=await importer.process({readFromCallback:true,readCallback:read,progressCallback:progress=>{
      if(progress-last>=.01||progress>=1){last=progress;self.postMessage({progress});}
    }});
    self.postMessage({bytes},{transfer:[bytes.buffer]} as any);
  }catch(error:any){self.postMessage({error:error?.message||String(error)});}
};
