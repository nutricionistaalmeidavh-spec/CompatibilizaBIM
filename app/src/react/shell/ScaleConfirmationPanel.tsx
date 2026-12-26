import React from 'react';
import {previewScale} from '../../../../src/bim/conversionReport.js';

type Props={fileName:string;assessment:any;busy:boolean;onCancel:()=>void;onConfirm:(value:{drawingUnits:number;realM:number;confirmedBy:string})=>void};
const decimal=(value:number)=>String(value).replace('.',',');

/** A conversão para aqui até alguém informar uma distância conhecida do desenho. */
export function ScaleConfirmationPanel({fileName,assessment,busy,onCancel,onConfirm}:Props){
  const [units,setUnits]=React.useState('');
  const [real,setReal]=React.useState('');
  const [name,setName]=React.useState('');
  const preview=previewScale(assessment,units,real);
  const references=(assessment.references||[]).slice(0,8);
  return <form className="cbim-react-panel" aria-label="Confirmar medida do desenho" onSubmit={e=>{
    e.preventDefault();
    if(preview&&name.trim())onConfirm({drawingUnits:preview.drawingUnits,realM:preview.realM,confirmedBy:name.trim()});
  }}>
    <h2>Confirme uma medida de {fileName}</h2>
    <p>No CAD, meça com o comando DIST uma parede ou um trecho que você conhece. Informe quanto o CAD mostrou e quanto mede de verdade.</p>
    <ul>{(assessment.reasons||[]).map((reason:string)=><li key={reason}>{reason}</li>)}</ul>
    {references.length>0&&<fieldset><legend>Ou use uma cota do desenho como ponto de partida</legend>
      {references.map((item:any)=><button key={item.entity_id} type="button" disabled={busy} onClick={()=>{setUnits(decimal(item.drawing_units));setReal(item.suggested_real_m?decimal(item.suggested_real_m):'');}}>
        Cota “{item.text}” · {decimal(item.drawing_units)} unidades</button>)}</fieldset>}
    <div className="cbim-react-form-grid">
      <label>Medida no CAD (unidades)<input required inputMode="decimal" value={units} onChange={e=>setUnits(e.target.value)}/></label>
      <label>Medida real (metros)<input required inputMode="decimal" value={real} onChange={e=>setReal(e.target.value)}/></label>
      <label>Quem conferiu<input required maxLength={120} value={name} onChange={e=>setName(e.target.value)}/></label>
    </div>
    {preview&&<p role="status">{preview.text}</p>}
    <div className="cbim-react-toolbar"><button type="submit" disabled={busy||!preview||!name.trim()}>Confirmar medida e converter</button><button type="button" disabled={busy} onClick={onCancel}>Cancelar</button></div>
  </form>;
}
