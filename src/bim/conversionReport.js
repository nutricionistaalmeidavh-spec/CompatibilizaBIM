/** Textos da conversão CAD: o que o programa fez, o que ficou de fora e o que falta conferir. */

const number=(value,digits=1)=>Number(value||0).toLocaleString('pt-BR',{maximumFractionDigits:digits});
const percent=value=>number(100*Number(value||0))+'%';

export function parseMeasure(text){
  const value=Number(String(text??'').trim().replace(/\.(?=\d{3}(?:\D|$))(?=.*,)/g,'').replace(',','.'));
  return Number.isFinite(value)&&value>0?value:null;
}

/** Mostra a consequência da medida antes de a pessoa confirmar. */
export function previewScale(assessment,drawingUnits,realM){
  const units=parseMeasure(drawingUnits),real=parseMeasure(realM);
  if(!units||!real)return null;
  const scaleToM=real/units,ratio=scaleToM/Number(assessment?.scale_to_m||1);
  const keepsDeclared=Math.abs(ratio-1)<=.01;
  const extent=assessment?.extent_m?assessment.extent_m*(keepsDeclared?1:ratio):null;
  return {drawingUnits:units,realM:real,keepsDeclared,extentM:extent,
    text:(keepsDeclared?'A medida confirma a unidade do arquivo.':'O desenho será multiplicado por '+number(ratio,4)+'.')
      +(extent?' Ele terá '+number(extent,2)+' m de ponta a ponta.':'')};
}

const layers=counts=>Object.entries(counts||{}).sort((a,b)=>b[1]-a[1]);

const BREAK_REASONS={gap:'vão no desenho',height:'encostam na planta, mas as alturas são diferentes',crossing:'cruza outro tubo sem conexão desenhada',isolated:'sem outro tubo do sistema por perto'};

/** Uma linha por sistema e, quando ele não é uma rede só, onde cada trecho solto fica. */
export function networkSummary(networks,scaleToM=1){
  // O relatório está em metros; o CAD mostra as unidades do desenho.
  const units=value=>value/(Number(scaleToM)||1);
  return (networks||[]).map(net=>({
    name:net.name,whole:net.break_count===0,
    text:net.break_count===0?net.name+': uma rede só, com '+number(net.pipe_length_m)+' m'
      :net.name+': '+number(net.break_count,0)+(net.break_count===1?' trecho solto':' trechos soltos')+' ('+number(net.pipe_length_m-net.main_length_m)+' m de '+number(net.pipe_length_m)+' m)',
    breaks:(net.breaks||[]).map(item=>({x:item.x,y:item.y,
      text:'x '+number(units(item.x),2)+' · y '+number(units(item.y),2)+': '+number(item.length_m)+' m, '+(BREAK_REASONS[item.reason]||'motivo não identificado')
        +(item.reason==='gap'&&item.gap_m!=null?' de '+number(item.gap_m*100,0)+' cm':'')})),
    hidden:Math.max(0,net.break_count-(net.breaks||[]).length)
  }));
}

/** Requisitos do cliente ou os mínimos: o que passou, o que falhou e em quais peças. */
export function requirementSummary(report){
  if(!report)return null;
  if(report.error)return {title:report.source,error:report.error,rows:[]};
  return {title:report.title||report.source,error:null,rows:(report.results||[]).map(item=>({
    name:item.name,failed:item.status==='failed',
    text:item.name+': '+(item.status==='not_applicable'?'nenhuma peça neste modelo':item.status==='passed'?'atendido em '+number(item.applicable,0)
      :item.applicable?number(item.applicable-item.passed,0)+' de '+number(item.applicable,0)+' não atendem':'o modelo não tem nenhuma peça exigida'),
    failures:(item.failures||[]).slice(0,50).map(f=>(f.name||f.global_id)+': '+f.reason),
    hidden:Math.max(0,item.failure_count-Math.min(50,(item.failures||[]).length))
  }))};
}

/** Convertido e conferido nunca aparecem somados: o primeiro é do programa, o segundo é de uma pessoa. */
export function conversionSummary(report){
  const left=layers(report?.candidate_by_layer),rejected=layers(report?.rejected_by_layer),unsized=layers(report?.pipes_without_diameter_by_layer);
  const lines=[
    'Convertidos: '+number(report?.relevant_elements,0)+' elementos',
    'Conferidos por uma pessoa: '+number(report?.human_reviewed_count,0)+' ('+percent(report?.human_reviewed_rate)+')'
  ];
  if(report?.eligible_source_entities)lines.push('Peças do desenho que viraram elemento: '+percent(report.recognition_rate));
  if(report?.pipe_length_m)lines.push('Tubos sem bitola escrita no desenho: '+number(report.pipe_length_without_diameter_m)+' m de '+number(report.pipe_length_m)+' m');
  if(report?.setup_confirmed_by)lines.push('Camadas confirmadas por '+report.setup_confirmed_by+': '+number(report.setup_layer_count,0));
  if(report?.storeys?.length>1)lines.push('Pavimentos: '+report.storeys.map(s=>s.name+' ('+number(s.elevation_m,2)+' m, '+number(s.elements,0)+' elementos)').join('; '));
  if(report?.outside_storeys)lines.push('Objetos fora das áreas dos pavimentos, não convertidos: '+number(report.outside_storeys,0));
  if(report?.pipe_length_diameter_inherited_m)lines.push('Bitola seguida do trecho vizinho, pelo joelho: '+number(report.pipe_length_diameter_inherited_m)+' m');
  const list=(title,rows)=>rows.length?{title,rows:rows.map(([layer,count])=>({layer:layer||'(sem camada)',count}))}:null;
  return {lines,requirements:requirementSummary(report?.requirements),networks:networkSummary(report?.networks,report?.scale?.scale_to_m),lists:[
    list('Podem ser peças, mas faltou evidência para criar',left),
    list('Recusadas por parecerem hachura ou escada',rejected),
    list('Trechos sem bitola, por camada',unsized)
  ].filter(Boolean)};
}
