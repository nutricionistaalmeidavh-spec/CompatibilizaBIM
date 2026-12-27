/** Água e esgoto: do que a pessoa preenche na tela ao pedido do motor, e do resultado ao texto. */

export const SYSTEMS=[['cold_water','Água fria'],['hot_water','Água quente'],['sanitary','Esgoto']];
export const isSewer=system=>system==='sanitary';

export function decimal(text){
  const clean=String(text??'').trim().replace(/\.(?=\d{3}(?:\D|$))(?=.*,)/g,'').replace(',','.');
  return clean!==''&&Number.isFinite(Number(clean))?Number(clean):null;
}
const show=(value,digits=2)=>value===null||value===undefined?'-':Number(value).toLocaleString('pt-BR',{minimumFractionDigits:digits,maximumFractionDigits:digits});
const text=value=>value===null||value===undefined?'':String(value).replace('.',',');
const byNumber=(a,b)=>Number(a.slice(1))-Number(b.slice(1));

/** Pontos na mesma rede do ponto escolhido, já sem os trechos retirados. */
export function reachedFrom(network,start,excluded=[]){
  const out=new Set(excluded),next=new Map();
  for(const s of Object.values(network.stretches)){
    if(out.has(s.id))continue;
    for(const [a,b] of [[s.a,s.b],[s.b,s.a]])next.set(a,[...(next.get(a)||[]),b]);
  }
  const seen=new Set([start]),stack=[start];
  while(stack.length)for(const n of next.get(stack.pop())||[])if(!seen.has(n)){seen.add(n);stack.push(n);}
  return seen;
}

export function initialHydraulics(previous=null){
  const r=previous?.request;
  return {
    origin:r?.source?.point||r?.outlet||'',level:text(r?.source?.water_level_m??r?.outlet_invert_m),
    extraLength:r?.source?.extra_length_m?text(r.source.extra_length_m):'',extraDiameter:text(r?.source?.extra_diameter_mm),
    demand:r?.demand||'probable',formula:r?.formula||'darcy',material:r?.material||'PVC',
    maxVelocity:text(r?.max_velocity_ms??3),maxStatic:text(r?.max_static_mca??40),slope:r?.default_slope?text(+(100*r.default_slope).toFixed(4)):'',storeys:text(r?.storeys_served??1),
    fixtures:Object.fromEntries((r?.fixtures||[]).map(f=>[f.point,{kind:f.kind,quantity:text(f.quantity),height:text(f.elevation_m)}])),
    diameters:Object.fromEntries(Object.entries(r?.diameters_mm||{}).map(([k,v])=>[k,text(v)])),
    slopes:Object.fromEntries(Object.entries(r?.slopes||{}).map(([k,v])=>[k,text(+(100*v).toFixed(4))])),excluded:[...(r?.excluded||[])]
  };
}

/** Pontas e caixas aparecem na lista; um ponto do meio entra quando recebe aparelho. */
export function listedPoints(network,state){
  const near=state.origin?reachedFrom(network,state.origin,state.excluded):null;
  return Object.values(network.points).filter(p=>(p.kind!=='joint'||state.fixtures[p.id]?.kind)&&p.id!==state.origin&&(!near||near.has(p.id)||state.fixtures[p.id]?.kind))
    .sort((a,b)=>byNumber(a.id,b.id));
}

export function hydraulicRequest(system,state){
  const sewer=isSewer(system);
  if(!state.origin)return {error:sewer?'Escolha na planta o ponto por onde o esgoto sai.':'Escolha na planta o ponto por onde a água chega.'};
  const fixtures=[];
  for(const [point,f] of Object.entries(state.fixtures)){
    if(!f.kind||point===state.origin)continue;
    const quantity=decimal(f.quantity||'1');
    if(!Number.isInteger(quantity)||quantity<1)return {error:'A quantidade em '+point+' tem de ser um número inteiro.'};
    const row={point,kind:f.kind,quantity};
    if(!sewer&&String(f.height||'').trim()){
      row.elevation_m=decimal(f.height);
      if(row.elevation_m===null)return {error:'A cota do aparelho em '+point+' não é um número.'};
    }
    fixtures.push(row);
  }
  if(!fixtures.length)return {error:'Escolha o aparelho de pelo menos um ponto.'};
  const read=(rows,factor,label)=>{
    const out={};
    for(const [id,value] of Object.entries(rows)){
      if(!String(value).trim())continue;
      const n=decimal(value);
      if(n===null||n<=0)return {error:label+' de '+id+' tem de ser um número maior que zero.'};
      out[id]=n*factor;
    }
    return {value:out};
  };
  const diameters=read(state.diameters,1,'A bitola');
  if(diameters.error)return diameters;
  const common={fixtures,diameters_mm:diameters.value,excluded:state.excluded};
  const level=decimal(state.level);
  if(sewer){
    const slopes=read(state.slopes,.01,'A declividade');
    if(slopes.error)return slopes;
    const slope=String(state.slope).trim()?decimal(state.slope):null,storeys=decimal(state.storeys||'1');
    if(String(state.slope).trim()&&(slope===null||slope<=0))return {error:'A declividade geral tem de ser maior que zero.'};
    if(!Number.isInteger(storeys)||storeys<1)return {error:'O número de pavimentos atendidos tem de ser inteiro.'};
    return {value:{outlet:state.origin,outlet_invert_m:level,...common,slopes:slopes.value,default_slope:slope===null?null:slope/100,storeys_served:storeys}};
  }
  if(level===null)return {error:'Informe a cota do nível da água no reservatório, em metros.'};
  const velocity=decimal(state.maxVelocity),pressure=decimal(state.maxStatic);
  if(!(velocity>0)||!(pressure>0))return {error:'Informe os limites de velocidade e de pressão.'};
  const extra=String(state.extraLength).trim()?decimal(state.extraLength):0,extraDiameter=decimal(state.extraDiameter);
  if(extra===null||extra<0)return {error:'O comprimento da descida não é um número.'};
  if(extra>0&&!(extraDiameter>0))return {error:'Informe a bitola da descida do reservatório.'};
  return {value:{source:{point:state.origin,water_level_m:level,extra_length_m:extra,extra_diameter_mm:extra>0?extraDiameter:null},...common,
    demand:state.demand,formula:state.formula,material:state.material,max_velocity_ms:velocity,max_static_mca:pressure}};
}

/** Planta com y para cima, como no CAD, e os números que aparecem nas tabelas. */
export function networkShape(network){
  const stretches=Object.values(network.stretches),all=stretches.flatMap(s=>s.path);
  if(!all.length)return null;
  const xs=all.map(p=>p[0]),ys=all.map(p=>p[1]),x0=Math.min(...xs),y1=Math.max(...ys);
  const k=1000/Math.max(Math.max(...xs)-x0,y1-Math.min(...ys),.5),px=x=>Math.round((x-x0)*k*10)/10,py=y=>Math.round((y1-y)*k*10)/10;
  return {width:px(Math.max(...xs)),height:py(Math.min(...ys)),
    stretches:stretches.map(s=>{const i=Math.floor((s.path.length-1)/2),[a,b]=[s.path[i],s.path[i+1]];
      return {id:s.id,points:s.path.map(([x,y])=>px(x)+','+py(y)).join(' '),x:(px(a[0])+px(b[0]))/2,y:(py(a[1])+py(b[1]))/2,missing:!s.nominal_mm};}),
    points:Object.values(network.points).map(p=>({id:p.id,x:px(p.x),y:py(p.y),kind:p.kind}))};
}

export function stretchText(s){
  return s.id+': '+s.a+' a '+s.b+', '+show(s.length_m)+' m, '+(s.nominal_mm?'Ø'+text(s.nominal_mm):'sem bitola')+(s.slope?', declividade de '+show(100*s.slope)+'%':'');
}

export function resultTables(result){
  if(result.kind==='sewer')return [{title:'Trechos',columns:['Trecho','De','Para','Tipo','Unidades','Limite','Ø','Origem da bitola','Declividade','Origem da declividade','Desnível (m)','Atenção'],
    rows:result.stretches.map(r=>[r.id,r.from_point,r.to_point,r.role,text(r.units),r.limit_units===null?'-':text(r.limit_units),text(r.nominal_mm)||'-',r.diameter_origin,
      r.slope===null?'-':show(100*r.slope)+'%',r.slope_origin,show(r.drop_m,3),r.notes.join('; ')])}];
  return [{title:'Pressão em cada ponto',columns:['Ponto','Aparelho','Parada (mca)','Em uso (mca)','Mínimo (mca)','Atenção'],
    rows:result.points.map(p=>[p.point,p.name,show(p.static_mca),show(p.pressure_mca),show(p.min_pressure_mca),p.notes.join('; ')])},
  {title:'Trechos',columns:['Trecho','De','Para','L (m)','Ø','Origem da bitola','Pesos','Q (L/s)','v (m/s)','Perda no tubo (m)','Perda nas peças (m)','Atenção'],
    rows:result.stretches.map(r=>[r.id,r.from_point,r.to_point,show(r.length_m),text(r.nominal_mm),r.diameter_origin,show(r.weight,1),show(r.flow_lps,3),show(r.velocity_ms),
      show(r.friction_loss_mca,3),show(r.local_loss_mca,3),r.notes.join('; ')])}];
}

export function resultSummary(result){
  const count=(n,one,many)=>n===1?'1 '+one:n+' '+many;
  if(result.kind==='sewer'){
    const flagged=result.stretches.filter(r=>r.notes.length).length;
    return ['Soma na saída: '+text(result.total_units)+' unidades de Hunter.',flagged?count(flagged,'trecho pede','trechos pedem')+' atenção.':'Nenhum limite informado foi ultrapassado.'];
  }
  const worst=result.points[0],flagged=result.points.filter(p=>p.notes.length).length+result.stretches.filter(r=>r.notes.length).length;
  return ['Menor folga em '+worst.point+' ('+worst.name+'): '+show(worst.pressure_mca)+' mca, para um mínimo de '+show(worst.min_pressure_mca)+'.',
    'Vazão na saída da alimentação: '+show(result.total_flow_lps,3)+' L/s.',
    ...(result.check_difference_mca===null?[]:['Conta refeita fora do EPANET: diferença de até '+show(result.check_difference_mca,3)+' mca.']),
    flagged?count(flagged,'aviso','avisos')+' nas tabelas.':'Nenhum limite informado foi ultrapassado.'];
}
