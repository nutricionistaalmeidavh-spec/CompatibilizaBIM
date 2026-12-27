import React from 'react';
import {previewScale} from '../../../../src/bim/conversionReport.js';
import {initialSetup,setupRequest} from '../../../../src/bim/drawingSetup.js';
import {DrawingSetupFields,type SetupState} from './DrawingSetupFields';

export type DrawingAnswers={units:string;real:string;name:string;setup:SetupState|null};
export type DrawingConfirmation={scale:{drawingUnits:number;realM:number;confirmedBy:string};setup:any;answers:DrawingAnswers};
type Props={fileName:string;assessment:any;survey:any;answers?:DrawingAnswers|null;busy:boolean;onCancel:()=>void;onConfirm:(value:DrawingConfirmation)=>void};
const decimal=(value:number)=>String(value).replace('.',',');

/** A conversão para aqui até alguém informar uma distância conhecida e conferir camadas e pavimentos. */
export function ScaleConfirmationPanel({fileName,assessment,survey,answers,busy,onCancel,onConfirm}:Props){
  const [units,setUnits]=React.useState(answers?.units||'');
  const [real,setReal]=React.useState(answers?.real||'');
  const [name,setName]=React.useState(answers?.name||'');
  const [setup,setSetup]=React.useState<SetupState|null>(()=>survey?initialSetup(survey,answers?.setup):null);
  const request:any=setup?setupRequest(setup,name.trim()):null;
  const preview=previewScale(assessment,units,real);
  const references=(assessment.references||[]).slice(0,8);
  return <form className="cbim-react-panel" aria-label="Conferir o desenho" onSubmit={e=>{
    e.preventDefault();
    if(preview&&name.trim()&&!request?.error)onConfirm({scale:{drawingUnits:preview.drawingUnits,realM:preview.realM,confirmedBy:name.trim()},setup:request?.value||null,answers:{units,real,name,setup}});
  }}>
    <h2>Confira {fileName} antes de converter</h2>
    <h3>Uma medida conhecida</h3>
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
    {setup&&<DrawingSetupFields survey={survey} state={setup} onChange={setSetup}/>}
    {(request?.error||request?.warning)&&<p role="status">{request.error||request.warning}</p>}
    <div className="cbim-react-toolbar"><button type="submit" disabled={busy||!preview||!name.trim()||Boolean(request?.error)}>Confirmar e converter</button><button type="button" disabled={busy} onClick={onCancel}>Cancelar</button></div>
  </form>;
}
