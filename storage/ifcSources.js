const tables=['bim_modelos','bim_modelos_avulsos'];
const prefix='ifc:sha256:';
function transfer(method,value){
  const result=globalThis.engineeringStorage?.[method]?.(value);
  if(typeof result!=='string')throw Error(result?.error||'Fonte IFC indisponível. Restaure o backup completo.');
  return result;
}
export function storeSource(data){
  const value=data.arquivoBase64??null;
  if(!value||!globalThis.engineeringStorage?.putIfc||!/[.]ifc$/i.test(data.arquivoNome||data.nome))return value;
  return prefix+transfer('putIfc',value);
}
export function modelRow(item){
  const ref=item.arquivo_base64;
  const row={...item,elementos:JSON.parse(item.elementos_json||'[]')};
  if(ref?.startsWith(prefix)){
    let cached;
    Object.defineProperty(row,'arquivo_base64',{enumerable:true,get(){
      return cached??=transfer('readIfc',ref.slice(prefix.length));
    }});
  }
  return row;
}
function rewrite(db,portable){
  let count=0;
  for(const table of tables){
    const where=portable?"arquivo_base64 LIKE 'ifc:sha256:%'":
      "lower(arquivo_nome) LIKE '%.ifc' AND arquivo_base64 IS NOT NULL AND arquivo_base64 NOT LIKE 'ifc:sha256:%'";
    const ids=db.exec('SELECT id FROM '+table+' WHERE '+where)[0]?.values||[];
    for(const [id] of ids){
      const [[data]]=db.exec('SELECT arquivo_base64 FROM '+table+' WHERE id=?',[id])[0].values;
      // Older installations could store unsupported or oversized originals.
      // Keep them inline rather than blocking startup or discarding them.
      if(!portable){
        if(!data||data.length>89478488)continue;
        try{if(!atob(data.slice(0,680)).includes('ISO-10303-21'))continue;}
        catch{continue;}
      }
      const value=portable?transfer('readIfc',data.slice(prefix.length)):storeSource({nome:'model.ifc',arquivoBase64:data});
      db.run('UPDATE '+table+' SET arquivo_base64=? WHERE id=?',[value,id]);
      count++;
    }
  }
  return count;
}
export function migrateSources(db){
  if(!globalThis.engineeringStorage?.putIfc)return;
  db.run('BEGIN');
  let count;
  try{count=rewrite(db,false);db.run('COMMIT');}
  catch(error){db.run('ROLLBACK');throw error;}
  if(count)db.run('VACUUM');
}
export function portableDatabase(db){
  const bytes=db.export();
  if(!globalThis.engineeringStorage?.readIfc)return bytes;
  const copy=new db.constructor(bytes);
  try{return rewrite(copy,true)?copy.export():bytes;}
  finally{copy.close();}
}
