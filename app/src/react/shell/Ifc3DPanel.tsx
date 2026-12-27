import React from 'react';
import {categoryName} from '../viewer3d/ifcNames';
import {fileIdentity,readCached,writeCached} from '../viewer3d/fragmentCache';
import type {Group,ModelScene,Selection} from '../viewer3d/modelScene';

const LIMIT=1024*1024*1024;
const megabytes=(n:number)=>(n/1048576).toLocaleString('pt-BR',{maximumFractionDigits:n<10485760?1:0})+' MB';

function importIfc(file:File,onProgress:(p:number)=>void,keep:(worker:Worker|null)=>void):Promise<Uint8Array>{
  return new Promise((resolve,reject)=>{
    const worker=new Worker(new URL('../viewer3d/ifcImport.worker.ts',import.meta.url),{type:'module'});
    keep(worker);
    const end=()=>{worker.terminate();keep(null);};
    worker.onmessage=({data})=>{
      if(data.progress!==undefined)onProgress(data.progress);
      else if(data.bytes){end();resolve(data.bytes);}
      else{end();reject(Error('Não consegui ler o IFC: '+(data.error||'arquivo inválido')));}
    };
    worker.onerror=event=>{end();reject(Error('A leitura do IFC parou: '+(event.message||'falta de memória')));};
    worker.postMessage({file});
  });
}

/** Abre um IFC do computador sem passar pelo banco do projeto. O arquivo original não é alterado nem enviado. */
export default function Ifc3DPanel({models}:{models:any[]}){
  const host=React.useRef<HTMLDivElement>(null),scene=React.useRef<ModelScene|null>(null),worker=React.useRef<Worker|null>(null),turn=React.useRef(0);
  const [status,setStatus]=React.useState('');
  const [error,setError]=React.useState('');
  const [opened,setOpened]=React.useState<{name:string;size:number;total:number;seconds:number;cached:boolean}|null>(null);
  const [groups,setGroups]=React.useState<{categories:Group[];storeys:Group[]}>({categories:[],storeys:[]});
  const [hidden,setHidden]=React.useState<Set<string>>(new Set());
  const [heights,setHeights]=React.useState<{min:number;max:number}|null>(null);
  const [cut,setCut]=React.useState<number|null>(null);
  const [selection,setSelection]=React.useState<Selection|null>(null);
  const close=React.useCallback(async()=>{worker.current?.terminate();worker.current=null;const old=scene.current;scene.current=null;await old?.dispose();},[]);
  React.useEffect(()=>()=>{turn.current++;void close();},[close]);
  const open=async(file:File)=>{
    const mine=++turn.current,started=performance.now(),alive=()=>mine===turn.current;
    setError('');setOpened(null);setSelection(null);setGroups({categories:[],storeys:[]});setHidden(new Set());setCut(null);setHeights(null);
    try{
      await close();
      if(!/\.ifc$/i.test(file.name))throw Error('Escolha um arquivo .ifc.');
      if(file.size>LIMIT)throw Error('O arquivo passa de 1 GB. Divida o modelo por disciplina ou por pavimento.');
      if(!(await file.slice(0,512).text()).includes('ISO-10303-21'))throw Error('O arquivo não começa como um IFC.');
      setStatus('Conferindo o arquivo…');
      const id=await fileIdentity(file);
      let bytes=await readCached(id);const cached=Boolean(bytes);
      if(!bytes){
        setStatus('Lendo o IFC: 0%');
        bytes=await importIfc(file,p=>{if(alive())setStatus('Lendo o IFC: '+Math.round(100*p)+'%');},w=>{worker.current=w;});
        void writeCached(id,bytes);
      }
      if(!alive())return;
      setStatus('Montando a vista…');
      const {ModelScene}=await import('../viewer3d/modelScene');
      if(!alive()||!host.current)return;
      const view=new ModelScene(host.current,item=>{if(alive())setSelection(item);});
      scene.current=view;
      await view.load(bytes,()=>{});
      const found=await view.groups();
      if(!alive())return;
      setGroups(found);setHeights(view.heights);
      setOpened({name:file.name,size:file.size,total:found.total,seconds:(performance.now()-started)/1000,cached});
      host.current?.scrollIntoView?.({block:'nearest'});
      if(!found.total)setError('O arquivo abriu, mas nenhum elemento tem geometria.');
    }catch(e:any){if(alive())setError(e.message||String(e));}
    finally{if(alive())setStatus('');}
  };
  const cancel=()=>{turn.current++;void close();setStatus('');};
  const toggle=(kind:string,group:Group)=>{
    const key=kind+group.name,next=new Set(hidden),visible=next.has(key);visible?next.delete(key):next.add(key);setHidden(next);
    void scene.current?.show(group.ids,visible);
  };
  const list=(title:string,kind:string,rows:Group[],label:(name:string)=>string)=>rows.length>0&&<fieldset><legend>{title}</legend>{rows.map(g=><label key={g.name} className="cbim-setup-check">
    <input type="checkbox" checked={!hidden.has(kind+g.name)} onChange={()=>toggle(kind,g)}/> {label(g.name)} <small>{g.ids.length.toLocaleString('pt-BR')}</small></label>)}</fieldset>;
  const stored=models.filter(m=>m.arquivo_base64&&/\.ifc$/i.test(m.arquivo_nome||''));
  return <div className="cbim-react-panel" aria-label="Visualizador 3D"><h2>Ver IFC em 3D</h2>
    <p>Serve para olhar e conferir. O arquivo fica no seu computador e não é alterado.</p>
    <div className="cbim-react-form-grid"><label>Abrir IFC do computador<input type="file" accept=".ifc" onChange={e=>{const file=e.target.files?.[0];e.target.value='';if(file)void open(file);}}/></label>
      {stored.length>0&&<label>Ou um modelo deste estudo<select value="" onChange={e=>{const m=stored.find(x=>x.id===e.target.value);if(m)void open(new File([Uint8Array.from(atob(m.arquivo_base64),c=>c.charCodeAt(0))],m.arquivo_nome));}}>
        <option value="">Selecione</option>{stored.map(m=><option key={m.id} value={m.id}>{m.nome}</option>)}</select></label>}</div>
    {status&&<div className="cbim-react-toolbar"><p role="status">{status}</p><button type="button" onClick={cancel}>Cancelar</button></div>}
    {error&&<p role="alert" className="cbim-react-error">{error}</p>}
    <div className={'cbim-viewer3d'+(opened?' open':'')}>
      <div ref={host} className="cbim-viewer3d-canvas" role="img" aria-label={opened?'Modelo 3D de '+opened.name:'Área do modelo 3D'}/>
      {opened&&<aside>
        <p><strong>{opened.name}</strong><br/>{megabytes(opened.size)} · {opened.total.toLocaleString('pt-BR')} elementos · aberto em {opened.seconds.toLocaleString('pt-BR',{maximumFractionDigits:1})} s{opened.cached?', já lido antes':''}</p>
        <div className="cbim-react-toolbar"><button type="button" onClick={()=>scene.current?.frameAll()}>Enquadrar tudo</button><button type="button" disabled={!selection} onClick={()=>{void scene.current?.frameSelected();}}>Ir até a seleção</button></div>
        {selection?<section aria-label="Elemento selecionado"><h3>{selection.name}</h3><p>{categoryName(selection.category)}<br/><small>{selection.guid}</small></p>
          <table className="cbim-setup-table"><tbody>{selection.rows.slice(0,60).map(([name,text],i)=><tr key={i}><th scope="row">{name}</th><td>{text}</td></tr>)}</tbody></table></section>
          :<p className="studio-muted">Clique num elemento para ver os dados. Arraste para girar, use a roda para aproximar e o botão direito para mover.</p>}
        {heights&&<label>Corte horizontal<input type="range" min={heights.min} max={heights.max} step={(heights.max-heights.min)/200||.1} value={cut??heights.max} onChange={e=>{const v=Number(e.target.value),off=v>=heights.max;setCut(off?null:v);void scene.current?.cut(off?null:v);}}/></label>}
        {list('Pavimentos','p',groups.storeys,name=>name)}{list('Tipos de elemento','c',groups.categories,categoryName)}
      </aside>}
    </div>
  </div>;
}
