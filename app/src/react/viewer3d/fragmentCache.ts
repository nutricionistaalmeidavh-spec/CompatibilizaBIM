// O modelo já lido fica guardado no computador: a segunda abertura do mesmo arquivo é imediata.
const NOME='cbim-modelos-3d',LIMITE=1024*1024*1024;
const open=()=>new Promise<IDBDatabase>((resolve,reject)=>{
  const request=indexedDB.open(NOME,1);
  request.onupgradeneeded=()=>{request.result.createObjectStore('bytes');request.result.createObjectStore('info',{keyPath:'id'});};
  request.onsuccess=()=>resolve(request.result);request.onerror=()=>reject(request.error);
});
const wait=<T,>(request:IDBRequest<T>)=>new Promise<T>((resolve,reject)=>{request.onsuccess=()=>resolve(request.result);request.onerror=()=>reject(request.error);});

export async function readCached(id:string):Promise<Uint8Array|null>{
  try{
    const db=await open(),tx=db.transaction(['bytes','info'],'readwrite');
    const bytes=await wait(tx.objectStore('bytes').get(id));
    if(bytes)tx.objectStore('info').put({id,size:bytes.byteLength,used:Date.now()});
    db.close();return bytes?new Uint8Array(bytes):null;
  }catch{return null;}
}
/** Guarda o modelo e tira os mais antigos quando passa de 1 GB. Sem espaço, só não guarda. */
export async function writeCached(id:string,bytes:Uint8Array):Promise<void>{
  try{
    const db=await open(),tx=db.transaction(['bytes','info'],'readwrite'),info=tx.objectStore('info'),store=tx.objectStore('bytes');
    const rows=(await wait(info.getAll())).filter((r:any)=>r.id!==id).sort((a:any,b:any)=>a.used-b.used);
    let total=rows.reduce((sum:number,r:any)=>sum+r.size,bytes.byteLength);
    while(total>LIMITE&&rows.length){const old:any=rows.shift();total-=old.size;info.delete(old.id);store.delete(old.id);}
    if(total<=LIMITE){store.put(bytes.slice().buffer,id);info.put({id,size:bytes.byteLength,used:Date.now()});}
    db.close();
  }catch{/* Guardar é só para ganhar tempo. */}
}
/** Identidade do arquivo sem carregar tudo de uma vez na memória. */
export async function fileIdentity(file:File):Promise<string>{
  const piece=4*1024*1024,parts:ArrayBuffer[]=[];
  for(let at=0;at<file.size;at+=piece)parts.push(await crypto.subtle.digest('SHA-256',await file.slice(at,at+piece).arrayBuffer()));
  const joined=new Uint8Array(await new Blob(parts).arrayBuffer());
  return 'f1:'+[...new Uint8Array(await crypto.subtle.digest('SHA-256',joined))].map(b=>b.toString(16).padStart(2,'0')).join('');
}
