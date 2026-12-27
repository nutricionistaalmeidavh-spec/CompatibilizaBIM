import React from 'react';
import {barName,checkText,frameRequest,frameShape,frameTables,initialFrame,levelHints,levelName,reactionTable} from '../../../../src/bim/frame.js';

const runtime=()=>(globalThis as any).engineeringStorage?.bim;
type Problem={text:string;items:string[]}|null;

function Table({title,columns,rows}:{title:string;columns:string[];rows:any[][]}){
  return <details open><summary>{title}</summary><div className="cbim-setup-scroll"><table className="cbim-setup-table"><thead><tr>{columns.map(c=><th key={c} scope="col">{c}</th>)}</tr></thead>
    <tbody>{rows.map((row,i)=><tr key={i}>{row.map((cell,j)=><td key={j}>{cell}</td>)}</tr>)}</tbody></table></div></details>;
}

/** Pilares e vigas do IFC viram pórtico. A pessoa confere apoios e cargas antes de qualquer conta. */
export function FramePanel(){
  const [file,setFile]=React.useState<{token:string;name:string}|null>(null);
  const [frame,setFrame]=React.useState<any>(null);
  const [state,setState]=React.useState<any>(null);
  const [picked,setPicked]=React.useState('');
  const [result,setResult]=React.useState<any>(null);
  const [checks,setChecks]=React.useState<any[]|null>(null);
  const [combination,setCombination]=React.useState('');
  const [busy,setBusy]=React.useState('');
  const [problem,setProblem]=React.useState<Problem>(null);
  const worker=React.useRef<Worker|null>(null);
  React.useEffect(()=>()=>worker.current?.terminate(),[]);
  const show=(value:any)=>{setResult(value);setCombination(value?.combinations.at(-1)?.name||'');setChecks(null);worker.current?.terminate();worker.current=null;
    if(!value)return;
    const next=new Worker(new URL('./frameCheck.worker.ts',import.meta.url),{type:'module'});worker.current=next;
    next.onmessage=({data})=>{setChecks(data);next.terminate();};
    next.onerror=()=>{setChecks([{erro:'a conferência parou'}]);next.terminate();};
    next.postMessage({linear:value.linear_model,combinations:value.combinations.map((c:any)=>({name:c.name,displacements:c.displacements}))});
  };
  // Mudou a entrada, o resultado antigo sai da tela e a confirmação daquele assunto cai.
  const change=(value:any,subject?:'supports'|'loads')=>{setState((s:any)=>({...s,...(subject?{[subject+'Confirmed']:false}:{}),...value}));if(result)show(null);setProblem(null);};
  const ask=async(body:any,text:string)=>{
    setBusy(text);setProblem(null);
    try{
      if(!runtime()?.frame)throw Error('O pórtico precisa do aplicativo instalado no computador.');
      const answer=await runtime().frame(body);
      if(!answer.ok){setProblem({text:answer.error,items:answer.items||[]});return null;}
      return answer;
    }catch(e:any){setProblem({text:e.message||String(e),items:[]});return null;}
    finally{setBusy('');}
  };
  const choose=async()=>{
    const answer=await ask({action:'choose'},'Escolhendo o arquivo…');
    if(!answer||answer.canceled)return;
    setFile(answer);setFrame(null);setState(null);setPicked('');show(null);
    const opened=await ask({action:'open',token:answer.token},'Lendo pilares e vigas…');
    if(!opened)return;
    setFrame(opened.frame);setState(initialFrame(opened.frame,opened.previous));
  };
  const calculate=async()=>{
    const request:any=frameRequest(state);
    if(request.error){setProblem({text:request.error,items:[]});return;}
    const answer=await ask({action:'calculate',token:file!.token,request:request.value},'Calculando…');
    if(answer)show(answer.result);
  };
  const chosen=result?.combinations.find((c:any)=>c.name===combination);
  const shape=React.useMemo(()=>frame?frameShape(frame,chosen?.displacements):null,[frame,chosen]);
  const hints=React.useMemo(()=>frame?levelHints(frame):{},[frame]);
  const beams=frame?Object.values(frame.bars).filter((b:any)=>b.kind==='beam'):[];
  const marked=new Set(problem?.items||[]),bar=picked?frame?.bars[picked]:null;
  const candidates:string[]=frame?[...new Set([...frame.suggested_supports,...Object.keys(state.supports)])] as string[]:[];
  const field=(label:string,value:string,set:(v:string)=>void,extra:any={})=><label>{label}<input inputMode="decimal" value={value} onChange={e=>set(e.target.value)} {...extra}/></label>;
  const material=(group:'columns'|'beams',title:string,found:string)=>{const m=state[group],set=(v:any)=>change({[group]:{...m,...v}},'loads');return <>
    <label>Material {title}<select value={m.kind} onChange={e=>set({kind:e.target.value})}><option value="concrete">Concreto</option><option value="steel">Aço</option><option value="custom">Informar E e peso</option></select><small>{found}</small></label>
    {m.kind==='concrete'&&field('fck '+title+' (MPa)',m.fck,v=>set({fck:v}))}
    {m.kind==='custom'&&<>{field('E '+title+' (GPa)',m.E,v=>set({E:v}))}{field('Peso específico '+title+' (kN/m³)',m.density,v=>set({density:v}))}</>}</>;};
  const materials=(kind:string)=>{const names=[...new Set(Object.values(frame.bars).filter((b:any)=>b.kind===kind).map((b:any)=>b.material).filter(Boolean))];return names.length?'No IFC: '+names.slice(0,3).join('; '):'O IFC não diz o material.';};
  const check=checks&&checkText(checks);
  return <section className="cbim-react-section"><div className="cbim-react-panel" aria-label="Pórtico a partir do IFC"><h2>Pórtico a partir do IFC</h2>
    <p>O programa lê pilares e vigas e sugere os apoios. As cargas são suas: o IFC não traz nenhuma. O resultado mostra hipóteses e fórmulas, e não declara conformidade com norma.</p>
    <div className="cbim-react-toolbar"><button type="button" disabled={Boolean(busy)} onClick={()=>{void choose();}}>Escolher IFC da estrutura</button>{file&&<span>{file.name}</span>}</div>
    {frame&&state&&<form onSubmit={e=>{e.preventDefault();void calculate();}}>
      <p>{beams.length} vigas e {Object.keys(frame.bars).length-beams.length} pilares, em {Object.keys(frame.nodes).length} nós. Clique numa barra para ver a seção ou tirá-la da conta.</p>
      {(frame.notices.length>0||frame.loose_bars.length>0||frame.free_ends.length>0||Object.keys(frame.ignored).length>0)&&<details open={frame.loose_bars.length>0}><summary>O que conferir no modelo</summary><ul>
        {frame.loose_bars.length>0&&<li>Barras que não chegam a nenhum apoio: {frame.loose_bars.join(', ')}. <button type="button" onClick={()=>change({excluded:[...new Set([...state.excluded,...frame.loose_bars])]},'loads')}>Tirar da conta</button></li>}
        {frame.free_ends.length>0&&<li>Pontas de viga sem apoio, tratadas como balanço: {frame.free_ends.join(', ')}</li>}
        {frame.notices.map((n:string)=><li key={n}>{n}</li>)}
        {Object.keys(frame.ignored).length>0&&<li>Não entram como barra: {Object.entries(frame.ignored).map(([k,n])=>n+' '+k).join(', ')}</li>}</ul></details>}
      {shape&&<svg className="cbim-frame" role="group" aria-label="Vista do pórtico" viewBox={`-30 -30 ${shape.width+60} ${shape.height+60}`}>
        {shape.members.map((m:any)=><g key={m.id} role="button" aria-label={'Barra '+m.bar} className={[m.kind,state.excluded.includes(m.bar)?'out':'',marked.has(m.bar)?'marked':'',picked===m.bar?'picked':''].join(' ')} onClick={()=>setPicked(m.bar)}>
          <line className="hit" x1={m.a[0]} y1={m.a[1]} x2={m.b[0]} y2={m.b[1]}/><line x1={m.a[0]} y1={m.a[1]} x2={m.b[0]} y2={m.b[1]}/></g>)}
        {shape.members.filter((m:any)=>m.ma&&!state.excluded.includes(m.bar)).map((m:any)=><line key={'d'+m.id} className="moved" x1={m.ma[0]} y1={m.ma[1]} x2={m.mb[0]} y2={m.mb[1]}/>)}
        {Object.entries(state.supports).filter(([,k])=>k).map(([n,k])=>shape.at[n]&&<g key={n} className={'support '+k}><path d={`M${shape.at[n][0]} ${shape.at[n][1]}l-8 13h16z`}/><title>{n+(k==='fixed'?' engastado':' rotulado')}</title></g>)}
      </svg>}
      {chosen&&shape&&shape.amplify>0&&<p className="studio-muted">Tracejado: forma deslocada em {chosen.name}, ampliada {Math.round(shape.amplify).toLocaleString('pt-BR')} vezes.</p>}
      {bar&&<fieldset><legend>{barName(bar)}</legend>{bar.notices.map((n:string)=><p key={n}>{n}</p>)}
        <label className="cbim-setup-check"><input type="checkbox" checked={state.excluded.includes(picked)} onChange={e=>change({excluded:e.target.checked?[...state.excluded,picked]:state.excluded.filter((b:string)=>b!==picked)},'loads')}/> Tirar da conta</label></fieldset>}
      <fieldset><legend>Apoios</legend><p>O programa sugere apoio na base de cada pilar sem outro embaixo.</p><div className="cbim-setup-scroll"><table className="cbim-setup-table"><thead><tr><th scope="col">Nó</th><th scope="col">X / Y / Z (m)</th><th scope="col">Apoio</th></tr></thead>
        <tbody>{candidates.map(n=>{const p=frame.nodes[n];return <tr key={n}><th scope="row">{n}</th><td>{[p.x,p.y,p.z].map(v=>v.toFixed(2).replace('.',',')).join(' / ')}</td><td><select aria-label={'Apoio em '+n} value={state.supports[n]||''} onChange={e=>change({supports:{...state.supports,[n]:e.target.value}},'supports')}>
          <option value="fixed">Engastado</option><option value="pinned">Rotulado</option><option value="">Sem apoio</option></select></td></tr>;})}</tbody></table></div>
        <label className="cbim-setup-check"><input type="checkbox" checked={state.supportsConfirmed} onChange={e=>change({supportsConfirmed:e.target.checked})}/> Conferi os apoios</label></fieldset>
      <fieldset><legend>Material e rigidez</legend><div className="cbim-react-form-grid">{material('columns','dos pilares',materials('column'))}{material('beams','das vigas',materials('beam'))}
        {field('Rigidez usada nos pilares (1 = cheia)',state.columnStiffness,v=>change({columnStiffness:v},'loads'))}{field('Rigidez usada nas vigas (1 = cheia)',state.beamStiffness,v=>change({beamStiffness:v},'loads'))}</div></fieldset>
      <fieldset><legend>Cargas</legend>
        <label className="cbim-setup-check"><input type="checkbox" checked={state.selfWeight} onChange={e=>change({selfWeight:e.target.checked},'loads')}/> Somar o peso próprio de pilares e vigas</label>
        <div className="cbim-setup-scroll"><table className="cbim-setup-table"><thead><tr><th scope="col">Pavimento</th><th scope="col">Permanente na laje (kN/m²)</th><th scope="col">Variável na laje (kN/m²)</th><th scope="col">Força horizontal X (kN)</th><th scope="col">Força horizontal Y (kN)</th></tr></thead>
          <tbody>{Object.values(frame.levels).reverse().map((l:any)=><tr key={l.id}><th scope="row">{levelName(l)}<br/><small>{(hints as any)[l.id]}</small></th>
            {([['permanent','Permanente'],['variable','Variável'],['side_x','Horizontal X'],['side_y','Horizontal Y']] as const).map(([k,t])=><td key={k}><input aria-label={t+' em '+levelName(l)} inputMode="decimal" value={state.levels[l.id][k]} onChange={e=>change({levels:{...state.levels,[l.id]:{...state.levels[l.id],[k]:e.target.value}}},'loads')}/></td>)}</tr>)}</tbody></table></div>
        {Object.keys(frame.panels).length>0&&<details><summary>Painéis de laje sem carga ({state.voids.length})</summary><div className="cbim-react-toolbar">{Object.values(frame.panels).map((p:any)=><label key={p.id} className="cbim-setup-check"><input type="checkbox" checked={state.voids.includes(p.id)} onChange={e=>change({voids:e.target.checked?[...state.voids,p.id]:state.voids.filter((v:string)=>v!==p.id)},'loads')}/> {p.id} · {p.area.toFixed(1).replace('.',',')} m² · {levelName(frame.levels[p.level])}</label>)}</div></details>}
        <p>Cargas por metro, como paredes sobre vigas:</p>
        {state.lines.map((l:any,i:number)=>{const set=(v:any)=>change({lines:state.lines.map((x:any,j:number)=>j===i?{...x,...v}:x)},'loads');return <div key={i} className="cbim-react-form-grid">
          <label>Viga<select value={l.bar} onChange={e=>set({bar:e.target.value})}><option value="">Selecione</option>{beams.map((b:any)=><option key={b.id} value={b.id}>{barName(b)}</option>)}</select></label>
          {field('Permanente (kN/m)',l.permanent,v=>set({permanent:v}))}{field('Variável (kN/m)',l.variable,v=>set({variable:v}))}<button type="button" onClick={()=>change({lines:state.lines.filter((_:any,j:number)=>j!==i)},'loads')}>Remover</button></div>;})}
        <button type="button" onClick={()=>change({lines:[...state.lines,{bar:bar?.kind==='beam'?picked:'',permanent:'',variable:''}]},'loads')}>+ Carga por metro</button>
        <div className="cbim-react-form-grid">{field('Coeficiente das permanentes',state.gammaG,v=>change({gammaG:v},'loads'))}{field('Coeficiente das variáveis',state.gammaQ,v=>change({gammaQ:v},'loads'))}{field('Coeficiente das horizontais',state.gammaH,v=>change({gammaH:v},'loads'))}</div>
        <label className="cbim-setup-check"><input type="checkbox" checked={state.loadsConfirmed} onChange={e=>change({loadsConfirmed:e.target.checked})}/> Conferi as cargas, os materiais e os coeficientes</label></fieldset>
      <div className="cbim-react-toolbar"><label>Quem conferiu<input value={state.confirmedBy} maxLength={120} onChange={e=>change({confirmedBy:e.target.value})}/></label><button type="submit" disabled={Boolean(busy)}>Calcular</button></div>
    </form>}
    {busy&&<p role="status">{busy}</p>}
    {problem&&<div role="alert" className="cbim-react-error"><p>{problem.text}</p>{problem.items.length>0&&<div className="cbim-react-toolbar">{problem.items.slice(0,40).map(id=>frame?.bars[id]?<button key={id} type="button" onClick={()=>setPicked(id)}>{id}</button>:<span key={id}>{id}</span>)}</div>}</div>}
    {result&&<section aria-label="Resultado do pórtico"><h3>Resultado</h3>
      <p role={check&&check.ok===false?'alert':'status'}>{check?check.text:'Fazendo a segunda conta…'}</p>
      <label>Combinação na vista e nas reações<select value={combination} onChange={e=>setCombination(e.target.value)}>{result.combinations.map((c:any)=><option key={c.name}>{c.name}</option>)}</select></label>
      {frameTables(result).map((t:any)=><Table key={t.title} {...t}/>)}{chosen&&<Table {...reactionTable(result,combination)}/>}
      <details><summary>Hipóteses, fórmulas e origem dos valores</summary>{[['Hipóteses',result.hypotheses],['Fórmulas',result.formulas],['Origem',result.sources]].map(([title,items]:any)=><React.Fragment key={title}><h4>{title}</h4><ul>{items.map((i:string)=><li key={i}>{i}</li>)}</ul></React.Fragment>)}</details>
    </section>}
  </div></section>;
}
