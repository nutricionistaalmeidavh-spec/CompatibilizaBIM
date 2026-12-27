import React from 'react';
import {initialPosition,positionRequest,statusName} from '../../../../src/bim/exchange.js';

const runtime=()=>(globalThis as any).engineeringStorage?.bim;

function Checks({value,label}:{value:any;label:string}){
  return <div className="cbim-setup-scroll"><table className="cbim-setup-table" aria-label={label}><thead><tr><th scope="col">Item</th><th scope="col">Situação</th><th scope="col">O que foi lido</th></tr></thead>
    <tbody>{value.checks.map((c:any)=><tr key={c.name}><th scope="row">{c.name}</th><td>{(statusName as any)[c.status]}</td><td>{c.text}</td></tr>)}</tbody></table></div>;
}

/** Confere o IFC pelas regras do leitor do Revit e grava uma cópia com a posição no mapa. */
export function ExchangePanel(){
  const [file,setFile]=React.useState<{token:string;name:string}|null>(null);
  const [found,setFound]=React.useState<any>(null);
  const [state,setState]=React.useState<any>(null);
  const [saved,setSaved]=React.useState<any>(null);
  const [busy,setBusy]=React.useState('');
  const [problem,setProblem]=React.useState('');
  const change=(value:any)=>{setState((s:any)=>({...s,...value}));setSaved(null);setProblem('');};
  const ask=async(body:any,text:string)=>{
    setBusy(text);setProblem('');
    try{
      if(!runtime()?.exchange)throw Error('Esta conferência precisa do aplicativo instalado no computador.');
      const answer=await runtime().exchange(body);
      if(!answer.ok){setProblem(answer.error);return null;}
      return answer.canceled?null:answer;
    }catch(e:any){setProblem(e.message||String(e));return null;}
    finally{setBusy('');}
  };
  const choose=async()=>{
    const answer=await ask({action:'choose'},'Escolhendo o arquivo…');
    if(!answer)return;
    setFile(answer);setFound(null);setState(null);setSaved(null);
    const opened=await ask({action:'inspect',token:answer.token},'Lendo o modelo…');
    if(opened){setFound(opened);setState(initialPosition(opened.inspection));}
  };
  const write=async()=>{
    const request:any=positionRequest(state,found.inspection);
    if(request.error){setProblem(request.error);return;}
    const answer=await ask({action:'write',token:file!.token,request:request.value},'Gravando a cópia…');
    if(answer)setSaved(answer);
  };
  const field=(label:string,value:string,set:(v:string)=>void,extra:any={})=><label>{label}<input inputMode="decimal" value={value} onChange={e=>set(e.target.value)} {...extra}/></label>;
  const point=(key:'first'|'second',name:string)=>{const p=state[key],set=(v:any)=>change({[key]:{...p,...v}});return <fieldset><legend>{name[0].toUpperCase()+name.slice(1)}</legend><div className="cbim-react-form-grid">
    {field(`X no projeto (m), ${name}`,p.x,v=>set({x:v}))}{field(`Y no projeto (m), ${name}`,p.y,v=>set({y:v}))}{field(`E no mapa (m), ${name}`,p.easting,v=>set({easting:v}))}{field(`N no mapa (m), ${name}`,p.northing,v=>set({northing:v}))}</div></fieldset>;};
  const place=saved?.inspection,number=(v:number,d:number)=>v.toLocaleString('pt-BR',{minimumFractionDigits:d,maximumFractionDigits:d});
  return <section className="cbim-react-section"><div className="cbim-react-panel" aria-label="Revit e Navisworks"><h2>Revit e Navisworks</h2>
    <p>O programa confere o IFC pelas regras do leitor de IFC que a Autodesk publica e grava uma cópia com a posição no mapa. O arquivo original não muda.</p>
    <div className="cbim-react-toolbar"><button type="button" disabled={Boolean(busy)} onClick={()=>{void choose();}}>Escolher IFC</button>{file&&<span>{file.name}</span>}</div>
    {busy&&<p role="status">{busy}</p>}
    {found&&<><Checks value={found.inspection} label="Conferência do IFC"/><p className="studio-muted">{found.inspection.products} peças · {found.inspection.schema_name} · unidade: {found.inspection.length_unit}</p></>}
    {found&&state&&<form onSubmit={e=>{e.preventDefault();void write();}}><h3>Posição no mapa</h3>
      <div className="cbim-react-form-grid"><label>Fuso do levantamento<select value={state.crs} onChange={e=>change({crs:e.target.value})}><option value="">Selecione</option>{found.options.map((o:any)=><option key={o.id} value={o.id}>{o.name} (meridiano {Math.abs(o.meridian)}° O)</option>)}</select><small>Está no carimbo da planta topográfica.</small></label>
        <label>Como informar<select value={state.mode} onChange={e=>change({mode:e.target.value})}><option value="two_points">Dois pontos (recomendado)</option><option value="angle">Um ponto e o ângulo</option></select></label></div>
      {state.mode==='two_points'?<>{point('first','ponto 1')}{point('second','ponto 2')}<p className="studio-muted">Use dois cantos distantes do terreno. O programa acha o ângulo e confere a distância entre eles.</p></>
        :<>{point('first','ponto conhecido')}<div className="cbim-react-form-grid">{field('Ângulo (graus)',state.angle,v=>change({angle:v}))}</div><p className="studio-muted">Do Leste do mapa até o eixo X do projeto, no sentido anti-horário.</p></>}
      <div className="cbim-react-form-grid">{field('Altitude do nível zero (m)',state.height,v=>change({height:v}),{placeholder:'0'})}<label>Referência da altitude<input value={state.datum} maxLength={60} placeholder="Imbituba, por exemplo" onChange={e=>change({datum:e.target.value})}/></label></div>
      <label className="cbim-setup-check"><input type="checkbox" checked={state.recenter} onChange={e=>change({recenter:e.target.checked})}/> Trazer o modelo para perto da origem, sem mudar o lugar dele no mapa</label>
      {found.inspection.crs&&<label className="cbim-setup-check"><input type="checkbox" checked={state.replace} onChange={e=>change({replace:e.target.checked})}/> Trocar a posição que já existe</label>}
      <div className="cbim-react-toolbar"><button type="submit" disabled={Boolean(busy)}>Gravar cópia</button></div></form>}
    {problem&&<p role="alert">{problem}</p>}
    {place&&<section aria-label="Cópia gravada"><h3>Cópia gravada: {saved.name}</h3>
      <p>{place.crs_name}: E {number(place.easting,3)} m, N {number(place.northing,3)} m, altitude {number(place.height,2)} m, ângulo {number(place.angle_deg,4)}°. Latitude {number(place.latitude,6)}, longitude {number(place.longitude,6)}.</p>
      {saved.distance_ratio&&<p>A distância entre os dois pontos no mapa é {number(saved.distance_ratio*100,3)}% da distância no projeto.</p>}
      <Checks value={place} label="Conferência da cópia"/>
      <p>No Revit, use Inserir, Vincular IFC, e escolha a origem compartilhada. No Navisworks, abra ou anexe o IFC. As pendências saem na aba Coordenação, em “BCF para Revit e Navisworks”.</p></section>}
  </div></section>;
}
