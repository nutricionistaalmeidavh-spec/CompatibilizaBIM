"""Offline geometry and picking for the standalone and embedded IFC viewer."""

RULER = r"""
const sub=(a,b)=>a.map((v,i)=>v-b[i]);
const along=(a,d,t)=>a.map((v,i)=>v+t*d[i]);
const dot=(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
const length3=v=>Math.hypot(...v);
const pair=(a,b)=>({a,b,d:length3(sub(a,b))});
const clamp=t=>Math.max(0,Math.min(1,t));
function projectSegment(p,a,b){
 const v=sub(b,a);
 return along(a,v,clamp(dot(sub(p,a),v)/(dot(v,v)||1)));
}
function segments([a,b],[c,d]){
 // A constrained minimum is either interior or an endpoint projection.
 const u=sub(b,a),v=sub(d,c),w=sub(c,a),n=cross(u,v),den=dot(n,n);
 const options=[pair(a,projectSegment(a,c,d)),pair(b,projectSegment(b,c,d)),
                pair(projectSegment(c,a,b),c),pair(projectSegment(d,a,b),d)];
 if(den>1e-24*dot(u,u)*dot(v,v)){
  const s=dot(cross(w,v),n)/den,t=dot(cross(w,u),n)/den;
  if(s>=0&&s<=1&&t>=0&&t<=1)options.push(pair(along(a,u,s),along(c,v,t)));
 }
 return options.reduce((x,y)=>x.d<=y.d?x:y);
}
function hitTriangle(origin,dir,[a,b,c]){
 const u=sub(b,a),v=sub(c,a),h=cross(dir,v),det=dot(u,h);
 if(Math.abs(det)<=1e-12*length3(u)*length3(h))return null;
 const w=sub(origin,a),q=cross(w,u),x=dot(w,h)/det,y=dot(dir,q)/det;
 if(x< -1e-10||y< -1e-10||x+y>1+1e-10)return null;
 return dot(v,q)/det;
}
const normal=t=>normalize(cross(sub(t[1],t[0]),sub(t[2],t[0])));
function triangleGap(a,b,best){
 for(const [x,y] of [[a,b],[b,a]]){
  const n=normal(y);
  for(let i=0;i<3;i++){
   const p=x[i],edge=sub(x[(i+1)%3],p),t=hitTriangle(p,edge,y);
   if(t!==null&&t>=0&&t<=1){
    const point=along(p,edge,t);
    return pair(point,point);
   }
   const offset=hitTriangle(p,n,y);
   if(offset!==null&&Math.abs(offset)<best.d){
    const foot=along(p,n,offset);
    best=x===a?pair(p,foot):pair(foot,p);
   }
  }
 }
 for(let i=0;i<3;i++)for(let j=0;j<3;j++){
  const candidate=segments([a[i],a[(i+1)%3]],[b[j],b[(j+1)%3]]);
  if(candidate.d<best.d)best=candidate;
 }
 return best;
}
function triangle(e,i){
 const result=[];
 for(let k=i;k<i+3;k++){
  const start=3*e.triangles[k];
  result.push(e.vertices.slice(start,start+3));
 }
 return result;
}
function surface(e,seed){
 const triangles=[];
 for(let i=0;i<e.triangles.length;i+=3)triangles.push(triangle(e,i));
 if(seed==null)return triangles;
 // Grow only across shared edges of the selected planar patch.
 const base=triangles[seed/3],n=normal(base),adj=new Map(),keys=new Map();
 for(const t of triangles){
  if(Math.abs(dot(n,normal(t)))<1-1e-10||t.some(p=>Math.abs(dot(n,sub(p,base[0])))>1e-6))continue;
  const edges=t.map((p,i)=>[p.join(','),t[(i+1)%3].join(',')].sort().join('|'));
  keys.set(t,edges);
  for(const key of edges){
   if(!adj.has(key))adj.set(key,[]);
   adj.get(key).push(t);
  }
 }
 const found=new Set([base]);
 for(const t of found)for(const key of keys.get(t)||[])for(const other of adj.get(key))found.add(other);
 return [...found];
}
function tree(ts){
 const lo=[Infinity,Infinity,Infinity],hi=lo.map(v=>-v);
 for(const t of ts)for(const p of t)for(let i=0;i<3;i++){
  lo[i]=Math.min(lo[i],p[i]);hi[i]=Math.max(hi[i],p[i]);
 }
 if(ts.length<=4)return {lo,hi,ts};
 const span=sub(hi,lo),k=span.indexOf(Math.max(...span));
 const center=t=>t[0][k]+t[1][k]+t[2][k];
 ts.sort((a,b)=>center(a)-center(b));
 const mid=ts.length>>1;
 return {lo,hi,size:ts.length,children:[tree(ts.slice(0,mid)),tree(ts.slice(mid))]};
}
function meshGap(left,right){
 let best={d:Infinity};
 function visit(a,b){
  const lower=length3(a.lo.map((x,i)=>Math.max(0,x-b.hi[i],b.lo[i]-a.hi[i])));
  if(lower>=best.d)return;
  if(a.ts&&b.ts){
   for(const x of a.ts)for(const y of b.ts){
    best=triangleGap(x,y,best);
    if(!best.d)return;
   }
  }else if(!a.ts&&(b.ts||a.size>=b.size)){
   for(const child of a.children)visit(child,b);
  }else for(const child of b.children)visit(a,child);
 }
 visit(tree(left),tree(right));
 return best;
}
function visibleMesh(o){
 const id=o.e.global_id;
 return !hiddenIds.has(id)&&(!isolated||isolated.has(id))&&(o.visible||selected.has(id));
}
function pick(event){
 const rect=canvas.getBoundingClientRect(),origin=eye(),f=normalize(sub(target,origin));
 const right=normalize(cross(f,[0,0,1])),up=cross(right,f),s=Math.tan(Math.PI/8);
 const x=(2*(event.clientX-rect.left)-rect.width)/rect.height;
 const y=1-2*(event.clientY-rect.top)/rect.height;
 const dir=along(along(f,right,x*s),up,y*s);
 const ratio=Number(get('clip').value)/100;
 const cut=ratio===1?Infinity:data.bounds.minimum[2]*(1-ratio)+data.bounds.maximum[2]*ratio;
 let nearest=null;
 for(const o of objs){
  if(!visibleMesh(o))continue;
  const e=o.e;
  let low=.01,high=nearest?.depth??Infinity;
  for(let i=0;i<3;i++){
   const a=e.bounds.minimum[i]-origin[i],b=e.bounds.maximum[i]-origin[i];
   if(!dir[i]){if(a>0||b<0)high=-1;continue}
   low=Math.max(low,Math.min(a/dir[i],b/dir[i]));
   high=Math.min(high,Math.max(a/dir[i],b/dir[i]));
  }
  if(high+1e-6<low)continue;
  for(let i=0;i<e.triangles.length;i+=3){
   const depth=hitTriangle(origin,dir,triangle(e,i));
   if(depth===null||depth<.01||depth>=(nearest?.depth??Infinity))continue;
   const p=along(origin,dir,depth);
   if(p[2]<=cut)nearest={e,i,p,depth};
  }
 }
 return nearest;
}
const mode=get('measureMode'),result=get('reading'),overlay=get('dimension');
let picks=[],measurement=null;
function drawDimension(m){
 const points=measurement?[measurement.a,measurement.b]:picks.map(h=>h.p).filter(Boolean);
 overlay.replaceChildren();
 const coords=points.map(p=>{
  const v=[...p,1],row=i=>v.reduce((sum,x,j)=>sum+x*m[4*j+i],0);
  if(row(3)<=0)return null;
  return [(1+row(0)/row(3))*canvas.clientWidth/2,(1-row(1)/row(3))*canvas.clientHeight/2];
 });
 if(coords.some(p=>!p))return;
 function mark(name,attrs){
  const el=document.createElementNS('http://www.w3.org/2000/svg',name);
  for(const [key,value] of Object.entries(attrs))el.setAttribute(key,value);
  overlay.append(el);
 }
 if(coords.length===2)mark('line',{x1:coords[0][0],y1:coords[0][1],x2:coords[1][0],y2:coords[1][1],stroke:'#ffdf5c','stroke-width':3});
 for(const [cx,cy] of coords)mark('circle',{cx,cy,r:5,fill:'#ffdf5c',stroke:'#171b21'});
}
function resetRuler(){
 picks=[];measurement=null;
 result.textContent=mode.value?'Clique em duas superfícies visíveis.':'';
 get('usePair').hidden=!['axis','min'].includes(mode.value);
 get('resetRuler').hidden=!mode.value;
 render();
}
function calculate(){
 const [a,b]=picks;
 if(mode.value==='point')measurement=pair(a.p,b.p);
 else if(mode.value==='axis'){
  if(!a.e.axis||!b.e.axis){
   result.textContent='Eixo reto IFC indisponível em um dos elementos.';render();return;
  }
  measurement=segments(a.e.axis,b.e.axis);
 }else{
  const face=mode.value==='face';
  measurement=meshGap(surface(a.e,face?a.i:null),surface(b.e,face?b.i:null));
 }
 const note={min:'malhas completas',face:'faces planas da malha',axis:'segmentos IFC',point:'pontos na malha'};
 result.textContent=(measurement.d*1000).toLocaleString('pt-BR',{maximumFractionDigits:2})+' mm · '+note[mode.value];
 render();
}
mode.onchange=resetRuler;
get('resetRuler').onclick=resetRuler;
get('usePair').onclick=()=>{
 resetRuler();
 const items=objs.filter(o=>selected.has(o.e.global_id));
 if(items.length!==2||selected.size!==2){result.textContent='Selecione dois elementos com GUIDs únicos.';return}
 picks=items.map(o=>({e:o.e}));
 calculate();
};
let startClick;
canvas.addEventListener('mousedown',e=>{startClick=[e.clientX,e.clientY]});
canvas.addEventListener('click',event=>{
 if(!mode.value||!startClick||Math.hypot(event.clientX-startClick[0],event.clientY-startClick[1])>3)return;
 const hit=pick(event);
 if(!hit){if(!measurement)result.textContent='Clique sobre a malha visível.';return}
 if(picks.length===2){picks=[];measurement=null}
 if(picks.length&&['axis','min'].includes(mode.value)&&picks[0].e===hit.e){
  result.textContent='Clique em outro elemento.';return;
 }
 picks.push(hit);
 if(picks.length===2)calculate();
 else {result.textContent='Primeiro ponto em '+(hit.e.name||hit.e.ifc_class)+' · escolha o segundo.';render()}
});
"""
