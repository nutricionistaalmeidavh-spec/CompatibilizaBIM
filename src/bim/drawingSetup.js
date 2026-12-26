/** Confirmação das camadas e dos pavimentos antes de converter um DWG ou DXF. */

export const LAYER_USES=[
  ['cold_water','Água fria'],['hot_water','Água quente'],['sanitary','Esgoto'],['rainwater','Água pluvial'],['fire_protection','Incêndio'],
  ['wall','Paredes'],['column','Pilares'],['beam','Vigas'],['slab','Lajes e pisos'],['door','Portas'],['window','Janelas'],['stair','Escadas'],
  ['annotation','Textos e cotas'],['ignore','Não usar']
];
const USE_LABEL=Object.fromEntries(LAYER_USES);
const number=(value,digits=1)=>Number(value||0).toLocaleString('pt-BR',{maximumFractionDigits:digits});

function decimal(text){
  const clean=String(text??'').trim().replace(/\.(?=\d{3}(?:\D|$))(?=.*,)/g,'').replace(',','.');
  return clean!==''&&Number.isFinite(Number(clean))?Number(clean):null;
}

export const COMMON_MATERIALS=['PVC soldável','PVC série normal','PVC série reforçada','CPVC','PPR','PEX','PEAD','Cobre','Aço galvanizado','Ferro fundido','Concreto armado','Bloco cerâmico','Bloco de concreto'];
const WITH_MATERIAL=new Set(['cold_water','hot_water','sanitary','rainwater','fire_protection','wall','column','beam','slab']);

/** Sistemas e elementos que o desenho terá, para perguntar o material de cada um. */
export function materialUses(survey,layers){
  const used=new Set((survey?.layers||[]).map(row=>layers[row.name]||row.current));
  return LAYER_USES.filter(([use])=>used.has(use)&&WITH_MATERIAL.has(use));
}

export function layerContents(row){
  return [row.lines&&number(row.lines,0)+(row.lines===1?' linha':' linhas')+(row.length_m>=.1?' ('+number(row.length_m)+' m)':''),
    row.blocks&&number(row.blocks,0)+(row.blocks===1?' bloco':' blocos'),row.texts&&number(row.texts,0)+(row.texts===1?' texto':' textos'),
    row.others&&number(row.others,0)+(row.others===1?' outro objeto':' outros objetos')].filter(Boolean).join(' · ');
}

/** Sem escolha, vale o que o programa já faz com a camada. */
export function defaultUseLabel(row){
  return row.current==='ignore'?'O programa deixa de fora':row.current?'O programa usa como '+USE_LABEL[row.current].toLowerCase():'Ninguém sabe: fica de fora';
}

function planName(title,index){
  const clean=String(title||'').replace(/^\s*planta(?:\s+baixa)?(?:\s+d[aeo])?\s*[-–:]?\s*/i,'').replace(/\s*[-–]?\s*esc(?:ala)?\.?\s*1[:/]\d+.*$/i,'').trim();
  return clean||'Pavimento '+(index+1);
}

export function initialSetup(survey,previous=null){
  const layers=previous?.layers??Object.fromEntries((survey?.layers||[])
    .filter(row=>row.suggested&&row.suggested!==row.current).map(row=>[row.name,row.suggested]));
  const areas=survey?.areas||[],several=areas.length>1;
  const storeys=previous?.storeys??(several?areas.map((item,index)=>({area:item.area,title:item.title||'',use:Boolean(item.looks_like_plan),
    name:planName(item.title,index),elevation:'',height:'2,80',x:'',y:''}))
    :[{area:null,title:areas[0]?.title||'',use:true,name:areas[0]?.title&&areas[0].looks_like_plan?planName(areas[0].title,0):'Térreo',elevation:'0',height:'2,80',x:'',y:''}]);
  return {layers:{...layers},storeys:storeys.map(s=>({...s})),materials:{...(previous?.materials||{})},office:previous?.office??(survey?.offices?.length===1?survey.offices[0]:'')};
}

/** O que falta preencher ou o pedido pronto para o motor. */
export function setupRequest(state,confirmedBy){
  const used=state.storeys.filter(s=>s.use),storeys=[];
  for(const item of used){
    const name=item.name.trim(),elevation=decimal(item.elevation),height=decimal(item.height);
    if(!name)return {error:'Dê um nome a cada pavimento.'};
    if(elevation===null)return {error:'Informe a cota do piso de '+name+', em metros.'};
    if(height===null||height<=0)return {error:'Informe a altura de '+name+', em metros.'};
    const x=decimal(item.x),y=decimal(item.y);
    if((x===null)!==(y===null))return {error:'Informe x e y do ponto comum de '+name+'.'};
    storeys.push({name,elevationM:elevation,heightM:height,area:item.area,commonPoint:x===null?null:[x,y]});
  }
  const repeated=(values,text)=>new Set(values).size!==values.length?{error:text}:null;
  const problem=repeated(storeys.map(s=>s.name.toLocaleLowerCase('pt-BR')),'Dois pavimentos estão com o mesmo nome.')
    ||repeated(storeys.map(s=>s.elevationM),'Dois pavimentos estão com a mesma cota.');
  if(problem)return problem;
  const missing=storeys.length>1?storeys.filter(s=>!s.commonPoint).map(s=>s.name):[];
  return {value:{confirmedBy,office:state.office.trim(),layers:Object.fromEntries(Object.entries(state.layers).filter(([,use])=>use)),storeys,
      materials:Object.fromEntries(Object.entries(state.materials||{}).map(([use,name])=>[use,name.trim()]).filter(([,name])=>name))},
    warning:missing.length?'Sem ponto comum em '+missing.join(', ')+': esses pavimentos ficam lado a lado, como no desenho.':''};
}

/** Miniatura do desenho em SVG, com y para cima como no CAD. */
export function previewShape(survey){
  const lines=survey?.preview||[],areas=survey?.areas||[];
  const boxes=areas.length?areas.map(a=>a.area):lines.map(([a,b,c,d])=>[Math.min(a,c),Math.min(b,d),Math.max(a,c),Math.max(b,d)]);
  if(!boxes.length)return null;
  const x0=Math.min(...boxes.map(b=>b[0])),y0=Math.min(...boxes.map(b=>b[1])),x1=Math.max(...boxes.map(b=>b[2])),y1=Math.max(...boxes.map(b=>b[3]));
  const scale=1000/Math.max(x1-x0,y1-y0,1e-9),px=x=>Math.round((x-x0)*scale*10)/10,py=y=>Math.round((y1-y)*scale*10)/10;
  return {width:px(x1),height:py(y0),path:lines.map(([a,b,c,d])=>'M'+px(a)+' '+py(b)+'L'+px(c)+' '+py(d)).join(''),
    areas:areas.map((item,index)=>({label:String(index+1),x:px(item.area[0]),y:py(item.area[3]),width:px(item.area[2])-px(item.area[0]),height:py(item.area[1])-py(item.area[3])}))};
}
