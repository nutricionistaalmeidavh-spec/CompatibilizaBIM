import React from 'react';
import {COMMON_MATERIALS,LAYER_USES,materialUses,defaultUseLabel,layerContents,previewShape} from '../../../../src/bim/drawingSetup.js';

type Storey={area:number[]|null;title:string;use:boolean;name:string;elevation:string;height:string;x:string;y:string};
export type SetupState={layers:Record<string,string>;storeys:Storey[];materials:Record<string,string>;office:string};
type Props={survey:any;state:SetupState;onChange:(state:SetupState)=>void};

function LayerTable({rows,state,onChange}:{rows:any[];state:SetupState;onChange:Props['onChange']}){
  return <div className="cbim-setup-scroll"><table className="cbim-setup-table"><thead><tr><th scope="col">Camada</th><th scope="col">O que tem nela</th><th scope="col">Usar como</th></tr></thead>
    <tbody>{rows.map(row=><tr key={row.name}><th scope="row">{row.name}</th>
      <td>{layerContents(row)}{row.samples?.length>0&&<small>{row.samples.join(' · ')}</small>}</td>
      <td><select aria-label={'Uso da camada '+row.name} value={state.layers[row.name]||''} onChange={e=>onChange({...state,layers:{...state.layers,[row.name]:e.target.value}})}>
        <option value="">{defaultUseLabel(row)}</option>{LAYER_USES.map(([value,label])=><option key={value} value={value}>{label}</option>)}</select>
        {row.reason&&<small>{row.reason}</small>}</td></tr>)}</tbody></table></div>;
}

/** Camadas e pavimentos: vêm sugeridos, e só valem depois que a pessoa confirma. */
export function DrawingSetupFields({survey,state,onChange}:Props){
  const rows=survey.layers||[];
  const pending=rows.filter((r:any)=>r.current===null||r.suggested!==r.current),known=rows.filter((r:any)=>!pending.includes(r));
  const several=(survey.areas||[]).length>1,shape=several?previewShape(survey):null;
  const setStorey=(index:number,change:Partial<Storey>)=>onChange({...state,storeys:state.storeys.map((s,i)=>i===index?{...s,...change}:s)});
  return <>
    <fieldset><legend>Camadas</legend>
      {pending.length>0?<><p>Confira o uso destas {pending.length} camadas. As que ficarem sem uso não viram elemento.</p><LayerTable rows={pending} state={state} onChange={onChange}/></>
        :<p>O programa já conhece todas as camadas deste desenho.</p>}
      {known.length>0&&<details><summary>Camadas que o programa já conhece: {known.length}</summary><LayerTable rows={known} state={state} onChange={onChange}/></details>}
      <label>Guardar como padrão do escritório<input maxLength={80} list="cbim-offices" value={state.office} placeholder="Opcional: nome do escritório" onChange={e=>onChange({...state,office:e.target.value})}/></label>
      <datalist id="cbim-offices">{(survey.offices||[]).map((name:string)=><option key={name} value={name}/>)}</datalist>
    </fieldset>
    <fieldset><legend>Materiais</legend>
      <p>O material escrito no desenho vale mais. O que ficar em branco sai do IFC sem material e aparece na lista de pendências.</p>
      <div className="cbim-react-form-grid">{materialUses(survey,state.layers).map(([use,label])=><label key={use}>{label}<input list="cbim-materials" maxLength={120} value={state.materials[use]||''} onChange={e=>onChange({...state,materials:{...state.materials,[use]:e.target.value}})}/></label>)}</div>
      <datalist id="cbim-materials">{COMMON_MATERIALS.map(name=><option key={name} value={name}/>)}</datalist>
    </fieldset>
    <fieldset><legend>Pavimentos</legend>
      {several&&<p>O desenho tem {survey.areas.length} partes separadas. Marque as que são pavimentos; o resto não é convertido. Sem nenhuma marcada, o desenho inteiro entra.</p>}
      {shape&&<svg className="cbim-setup-preview" role="img" aria-label="Miniatura do desenho com as partes numeradas" viewBox={`-10 -10 ${shape.width+20} ${shape.height+20}`}>
        <path d={shape.path} vectorEffect="non-scaling-stroke"/>
        {shape.areas.map((a:any,i:number)=><g key={a.label} className={state.storeys[i]?.use?'used':''}><rect x={a.x} y={a.y} width={a.width} height={a.height} vectorEffect="non-scaling-stroke"/><text x={a.x+8} y={a.y+36}>{a.label}</text></g>)}</svg>}
      {state.storeys.map((s,index)=><div key={index} className="cbim-setup-storey">
        {several&&<label className="cbim-setup-check"><input type="checkbox" checked={s.use} onChange={e=>setStorey(index,{use:e.target.checked})}/> Parte {index+1}{s.title?' · '+s.title:''}</label>}
        {s.use&&<div className="cbim-react-form-grid">
          <label>Nome<input required maxLength={80} value={s.name} onChange={e=>setStorey(index,{name:e.target.value})}/></label>
          <label>Cota do piso (m)<input required inputMode="decimal" value={s.elevation} onChange={e=>setStorey(index,{elevation:e.target.value})}/></label>
          <label>Altura (m)<input required inputMode="decimal" value={s.height} onChange={e=>setStorey(index,{height:e.target.value})}/></label>
          {several&&<><label>Ponto comum x<input inputMode="decimal" value={s.x} onChange={e=>setStorey(index,{x:e.target.value})}/></label>
            <label>Ponto comum y<input inputMode="decimal" value={s.y} onChange={e=>setStorey(index,{y:e.target.value})}/></label></>}
        </div>}</div>)}
      {several&&<p className="studio-muted">O ponto comum empilha as plantas: use o comando ID do CAD no mesmo pilar ou na mesma prumada em cada planta.</p>}
    </fieldset>
  </>;
}
