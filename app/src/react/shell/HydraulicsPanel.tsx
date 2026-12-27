import React from 'react';
import {SYSTEMS,hydraulicRequest,initialHydraulics,isSewer,listedPoints,networkShape,resultSummary,resultTables,stretchText} from '../../../../src/bim/hydraulics.js';

const runtime=()=>(globalThis as any).engineeringStorage?.bim;
type Fixture={kind:string;quantity:string;height:string};
const EMPTY:Fixture={kind:'',quantity:'1',height:''};

/** Água e esgoto sobre a rede do projeto convertido: a pessoa diz a origem, os aparelhos e os limites. */
export function HydraulicsPanel({workspaces}:{workspaces:any[]}){
  const [workspace,setWorkspace]=React.useState('');
  const [system,setSystem]=React.useState('cold_water');
  const [data,setData]=React.useState<any>(null);
  const [state,setState]=React.useState<any>(null);
  const [picked,setPicked]=React.useState<{type:'point'|'stretch';id:string}|null>(null);
  const [result,setResult]=React.useState<any>(null);
  const [busy,setBusy]=React.useState(false);
  const [message,setMessage]=React.useState('');
  const [problem,setProblem]=React.useState<{text:string;items:string[]}|null>(null);
  const sewer=isSewer(system);
  const change=(value:any)=>{setState((s:any)=>({...s,...value}));setResult(null);setProblem(null);setMessage('');};
  const setFixture=(id:string,value:Partial<Fixture>)=>change({fixtures:{...state.fixtures,[id]:{...EMPTY,...state.fixtures[id],...value}}});
  const ask=async(body:any)=>{
    setBusy(true);setProblem(null);setMessage('');
    try{
      if(!runtime()?.hydraulics)throw Error('O cálculo de água e esgoto precisa do aplicativo instalado no computador.');
      const answer=await runtime().hydraulics({workspace,system,...body});
      if(!answer.ok){setProblem({text:answer.error,items:answer.items||[]});return null;}
      return answer;
    }catch(e:any){setProblem({text:e.message||String(e),items:[]});return null;}
    finally{setBusy(false);}
  };
  const reset=()=>{setData(null);setState(null);setResult(null);setPicked(null);setProblem(null);setMessage('');};
  const load=async()=>{
    reset();
    const answer=await ask({action:'network'});
    if(answer){setData(answer);setState(initialHydraulics(answer.previous));setResult(answer.previous?.result||null);}
  };
  const calculate=async(action:'calculate'|'memory')=>{
    const request:any=hydraulicRequest(system,state);
    if(request.error){setProblem({text:request.error,items:[]});return;}
    const answer=await ask({action,request:request.value});
    if(!answer)return;
    setResult(answer.result);
    if(answer.pdf)setMessage(answer.openError?'Memória salva em '+answer.pdf+', mas não consegui abrir o arquivo.':'Memória salva em '+answer.pdf);
  };
  const shape=React.useMemo(()=>data?networkShape(data.network):null,[data]);
  const options=data?(sewer?data.options.sewer:data.options.water):[];
  const network=data?.network,many=network&&Object.keys(network.points).length>80;
  const marked=new Set(problem?.items||[]);
  const point=picked?.type==='point'?network?.points[picked.id]:null,stretch=picked?.type==='stretch'?network?.stretches[picked.id]:null;
  const place=(p:any)=>p.id+(p.label?' · '+p.label:'')+(p.kind==='box'?' (caixa)':'')+(p.storey?' · '+p.storey:'');
  const fixtureSelect=(id:string)=><select aria-label={'Aparelho em '+id} value={state.fixtures[id]?.kind||''} onChange={e=>setFixture(id,{kind:e.target.value})}>
    <option value="">Sem aparelho</option>{options.map((o:any)=><option key={o.id} value={o.id}>{o.name}</option>)}</select>;
  return <div className="cbim-react-panel" aria-label="Água e esgoto"><h2>Água e esgoto</h2>
    <p>O cálculo usa os tubos, as bitolas e as peças do projeto convertido. Ele mostra as hipóteses e a origem de cada dado, e não declara conformidade com norma.</p>
    <div className="cbim-react-form-grid">
      <label>Projeto convertido<select value={workspace} disabled={busy} onChange={e=>{setWorkspace(e.target.value);reset();}}><option value="">Selecione</option>{workspaces.map(w=><option key={w.path} value={w.path}>{w.project_name} · revisão {w.revision}</option>)}</select></label>
      <label>Sistema<select value={system} disabled={busy} onChange={e=>{setSystem(e.target.value);reset();}}>{SYSTEMS.map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label>
    </div>
    <div className="cbim-react-toolbar"><button type="button" disabled={busy||!workspace} onClick={()=>{void load();}}>Abrir a rede</button></div>
    {data&&state&&<form onSubmit={e=>{e.preventDefault();void calculate('calculate');}}>
      <p>Clique num ponto ou num trecho da planta para preencher. {shape?.stretches.some((s:any)=>s.missing)?'Trechos tracejados estão sem bitola.':''}</p>
      {shape&&<svg className="cbim-network" role="group" aria-label="Planta da rede" viewBox={`-30 -30 ${shape.width+90} ${shape.height+70}`}>
        {shape.stretches.map((s:any)=><g key={s.id} role="button" aria-label={'Trecho '+s.id} className={[s.missing&&!state.diameters[s.id]?'missing':'',state.excluded.includes(s.id)?'out':'',marked.has(s.id)?'marked':'',picked?.id===s.id?'picked':''].join(' ')} onClick={()=>setPicked({type:'stretch',id:s.id})}>
          <polyline className="hit" points={s.points}/><polyline points={s.points}/>{!many&&<text x={s.x+5} y={s.y-5}>{s.id}</text>}</g>)}
        {shape.points.map((p:any)=><g key={p.id} role="button" aria-label={'Ponto '+p.id} className={['point',p.id===state.origin?'origin':'',state.fixtures[p.id]?.kind?'used':'',marked.has(p.id)?'marked':'',picked?.id===p.id?'picked':''].join(' ')} onClick={()=>setPicked({type:'point',id:p.id})}>
          <circle cx={p.x} cy={p.y} r={many?6:9}/>{(!many||p.kind!=='joint')&&<text x={p.x+9} y={p.y+18}>{p.id}</text>}</g>)}
      </svg>}
      {point&&<fieldset><legend>Ponto {place(point)}</legend><div className="cbim-react-toolbar">
        <button type="button" disabled={point.id===state.origin} onClick={()=>change({origin:point.id})}>{sewer?'O esgoto sai por aqui':'A água chega por aqui'}</button>
        {point.id!==state.origin&&<label>Aparelho{fixtureSelect(point.id)}</label>}</div></fieldset>}
      {stretch&&<fieldset><legend>Trecho {stretchText(stretch)}</legend><div className="cbim-react-form-grid">
        <label>Bitola nominal (mm)<input inputMode="decimal" placeholder={stretch.nominal_mm?String(stretch.nominal_mm):'Informe'} value={state.diameters[stretch.id]||''} onChange={e=>change({diameters:{...state.diameters,[stretch.id]:e.target.value}})}/></label>
        {sewer&&<label>Declividade (%)<input inputMode="decimal" value={state.slopes[stretch.id]||''} onChange={e=>change({slopes:{...state.slopes,[stretch.id]:e.target.value}})}/></label>}
        <label className="cbim-setup-check"><input type="checkbox" checked={state.excluded.includes(stretch.id)} onChange={e=>change({excluded:e.target.checked?[...state.excluded,stretch.id]:state.excluded.filter((i:string)=>i!==stretch.id)})}/> Tirar do cálculo</label></div></fieldset>}
      <fieldset><legend>{sewer?'Saída e limites':'Alimentação e limites'}</legend><div className="cbim-react-form-grid">
        <label>{sewer?'Ponto de saída':'Ponto de alimentação'}<select value={state.origin} onChange={e=>change({origin:e.target.value})}><option value="">Selecione</option>
          {Object.values(network.points).filter((p:any)=>p.kind!=='joint'||p.id===state.origin).map((p:any)=><option key={p.id} value={p.id}>{place(p)}</option>)}</select></label>
        <label>{sewer?'Cota do fundo na saída (m, opcional)':'Cota do nível da água (m)'}<input inputMode="decimal" value={state.level} onChange={e=>change({level:e.target.value})}/></label>
        {sewer?<><label>Declividade onde o desenho não diz (%)<input inputMode="decimal" value={state.slope} onChange={e=>change({slope:e.target.value})}/></label>
          <label>Pavimentos atendidos pelo tubo de queda<input inputMode="numeric" value={state.storeys} onChange={e=>change({storeys:e.target.value})}/></label></>
        :<><label>Descida que não está no desenho (m)<input inputMode="decimal" value={state.extraLength} onChange={e=>change({extraLength:e.target.value})}/></label>
          <label>Bitola da descida (mm)<input inputMode="decimal" value={state.extraDiameter} onChange={e=>change({extraDiameter:e.target.value})}/></label>
          <label>Vazão<select value={state.demand} onChange={e=>change({demand:e.target.value})}><option value="probable">Provável, pelos pesos</option><option value="simultaneous">Todos os pontos abertos juntos</option></select></label>
          <label>Perda no tubo<select value={state.formula} onChange={e=>change({formula:e.target.value})}><option value="darcy">Darcy-Weisbach</option><option value="hazen">Hazen-Williams</option></select></label>
          <label>Material<select value={state.material} onChange={e=>change({material:e.target.value})}>{data.options.materials.map((m:any)=><option key={m.id} value={m.id}>{m.id}</option>)}</select></label>
          <label>Velocidade máxima (m/s)<input inputMode="decimal" value={state.maxVelocity} onChange={e=>change({maxVelocity:e.target.value})}/></label>
          <label>Pressão parada máxima (mca)<input inputMode="decimal" value={state.maxStatic} onChange={e=>change({maxStatic:e.target.value})}/></label></>}
      </div></fieldset>
      <fieldset><legend>Aparelhos</legend><div className="cbim-setup-scroll"><table className="cbim-setup-table"><thead><tr><th scope="col">Ponto</th><th scope="col">Aparelho</th><th scope="col">Quantidade</th>{!sewer&&<th scope="col">Cota do uso (m)</th>}</tr></thead>
        <tbody>{listedPoints(network,state).map((p:any)=><tr key={p.id}><th scope="row">{place(p)}</th><td>{fixtureSelect(p.id)}</td>
          <td><input aria-label={'Quantidade em '+p.id} inputMode="numeric" disabled={!state.fixtures[p.id]?.kind} value={state.fixtures[p.id]?.quantity??'1'} onChange={e=>setFixture(p.id,{quantity:e.target.value})}/></td>
          {!sewer&&<td><input aria-label={'Cota do uso em '+p.id} inputMode="decimal" disabled={!state.fixtures[p.id]?.kind} placeholder={p.z.toFixed(2).replace('.',',')} value={state.fixtures[p.id]?.height||''} onChange={e=>setFixture(p.id,{height:e.target.value})}/></td>}</tr>)}</tbody></table></div>
        <p className="studio-muted">{data.options.sources[sewer?1:0]}</p></fieldset>
      <div className="cbim-react-toolbar"><button type="submit" disabled={busy}>Calcular</button><button type="button" disabled={busy} onClick={()=>{void calculate('memory');}}>Gerar memória em PDF</button></div>
    </form>}
    {busy&&<p role="status">Calculando…</p>}{message&&<p role="status">{message}</p>}
    {problem&&<div role="alert" className="cbim-react-error"><p>{problem.text}</p>{problem.items.length>0&&<div className="cbim-react-toolbar">{problem.items.slice(0,40).map(id=>/^[PT]\d+$/.test(id)
      ?<button key={id} type="button" onClick={()=>setPicked({type:id[0]==='P'?'point':'stretch',id})}>{id}</button>:<span key={id}>{id}</span>)}</div>}</div>}
    {result&&<section aria-label="Resultado do cálculo"><h3>Resultado</h3><ul>{resultSummary(result).map(line=><li key={line}>{line}</li>)}</ul>
      {resultTables(result).map(table=><details key={table.title} open><summary>{table.title}</summary><div className="cbim-setup-scroll"><table className="cbim-setup-table"><thead><tr>{table.columns.map(c=><th key={c} scope="col">{c}</th>)}</tr></thead>
        <tbody>{table.rows.map((row:any[])=><tr key={row[0]}>{row.map((cell,i)=><td key={i}>{cell}</td>)}</tr>)}</tbody></table></div></details>)}
      <details><summary>Hipóteses, fórmulas e origem dos valores</summary>{[['Hipóteses',result.hypotheses],['Fórmulas',result.formulas],['Origem dos valores de tabela',result.sources]].map(([title,items]:any)=><React.Fragment key={title}><h4>{title}</h4><ul>{items.map((i:string)=><li key={i}>{i}</li>)}</ul></React.Fragment>)}</details>
      {result.out_of_calculation.length>0&&<p>Fora da conta: {result.out_of_calculation.length} trecho(s) do desenho.</p>}
    </section>}
  </div>;
}
