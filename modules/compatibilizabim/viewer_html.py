from __future__ import annotations

import json
from pathlib import Path

from .viewer_ruler import RULER
from .viewer import ViewerSession, viewer_manifest


def write_viewer_html(path: Path, session: ViewerSession) -> None:
    write_viewer_manifest_html(path, viewer_manifest(session))


def write_viewer_manifest_html(path: Path, manifest: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(manifest, ensure_ascii=False, separators=(",", ":"))
    payload = payload.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    path.write_text(_HTML.replace("__RULER__", RULER).replace("__SESSION_JSON__", payload), encoding="utf-8")


_HTML = r'''<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>CompatibilizaBIM Viewer</title>
<style>
html,body{margin:0;width:100%;height:100%;font-family:Inter,system-ui,sans-serif;background:#101317;color:#eef2f6;overflow:hidden}
#app{display:grid;grid-template-columns:320px 1fr;height:100%}.panel{background:#171b21;border-right:1px solid #2a3038;overflow:auto;padding:16px;box-sizing:border-box}
h1{font-size:18px;margin:0 0 6px}.muted{color:#9ea9b6;font-size:12px}.group{margin-top:18px}.group h2{font-size:12px;text-transform:uppercase;letter-spacing:.08em;color:#9ea9b6}
button,.row{width:100%;box-sizing:border-box;border:1px solid #303844;background:#20262e;color:#eef2f6;border-radius:7px;padding:8px 10px;margin:4px 0;text-align:left;cursor:pointer}
button:hover,.row:hover{background:#28313b}.toolbar{display:flex;gap:6px}.toolbar button{width:auto;flex:1}.badge{display:inline-block;padding:2px 6px;border-radius:999px;background:#303844;font-size:11px;margin-left:5px}
label{font-size:12px;display:flex;gap:8px;align-items:center;margin:6px 0}input[type=range]{width:100%}.stage{position:relative;min-width:0}canvas{display:block;width:100%;height:100%}
body.cbim-embedded #app{grid-template-columns:minmax(0,1fr)}body.cbim-embedded .panel{display:none}
#status{position:absolute;left:12px;bottom:12px;background:#171b21dd;border:1px solid #303844;border-radius:7px;padding:8px 10px;font-size:12px;pointer-events:none}.selected{outline:1px solid #8ec5ff}

#tools{display:none;position:absolute;top:6px;right:8px;width:auto}
body.framed #tools{display:block}
select,#query{width:100%;box-sizing:border-box;padding:6px;margin:3px 0;background:#20262e;color:white;border:1px solid #465264;border-radius:5px}
#info,.row{overflow-wrap:anywhere}
#app{grid-template-rows:minmax(0,1fr)}
#dimension{position:absolute;inset:0;pointer-events:none;width:100%;height:100%}
#ruler{position:absolute;top:10px;left:10px;max-width:min(290px,calc(100% - 125px));background:#171b21ec;border-radius:8px;padding:4px;overflow-wrap:anywhere;font-size:13px}
#ruler button{width:auto;margin:2px}#reading:not(:empty){display:block;padding:6px;color:#ffdf5c}
</style>
</head>
<body>
<div id="app"><aside class="panel"><h1>CompatibilizaBIM</h1><div class="muted">Visualizador federado local</div>
<div class="group"><div class="toolbar"><button data-action="fit">Enquadrar</button><button data-action="viewpoint">Viewpoint</button></div></div>
<div class="group"><h2>Transparência</h2><input id="opacity" type="range" min="0.15" max="1" step="0.05" value="1"></div>
<div class="group" id="timeline-group" hidden><h2>Planejamento 4D</h2><input id="timeline" type="range" min="0" max="0" step="1" value="0"><div id="timeline-date" class="muted"></div><div id="timeline-summary" class="muted"></div></div><div class="group"><h2>Disciplinas</h2><div id="disciplines"></div></div>
<div class="group"><h2>Clashes</h2><div id="clashes"></div></div>
<div class="group"><h2>Elementos</h2><input id="query" aria-label="Pesquisar elementos" placeholder="Nome, GUID ou arquivo">
<select id="discipline" title="Todas as disciplinas"></select><select id="storey" title="Todos os pavimentos"></select><select id="ifc_class" title="Todas as categorias"></select>
<label><input type="checkbox" id="multi"> Seleção múltipla</label>
<div class="toolbar"><button id="only">Isolar</button><button id="hide">Ocultar</button><button id="restore">Restaurar</button></div>
<label>Corte Z<input id="clip" type="range" value="100"></label>
<p class="muted" id="info"></p><div class="toolbar"><button id="prev">Anterior</button><button id="next">Próxima</button></div><span id="count"></span>
<div id="elements"></div></div>
</aside><main class="stage"><button id="tools">Painel 3D</button><canvas id="viewer-canvas"></canvas><svg id="dimension" aria-hidden="true"></svg>
<div id="ruler"><select id="measureMode" aria-label="Modo de medição">
<option value="">Medir em 3D</option><option value="point">Ponto a ponto</option>
<option value="face">Face a face</option><option value="axis">Eixo a eixo</option>
<option value="min">Distância mínima</option></select>
<button hidden id="usePair">Medir seleção</button><button hidden id="resetRuler">Limpar</button>
<output id="reading" aria-live="polite"></output></div><div id="status">Arraste para orbitar · Shift+arraste para pan · roda para zoom</div></main></div>
<script id="session-data" type="application/json">__SESSION_JSON__</script>
<script>
(()=>{
const data=JSON.parse(document.getElementById('session-data').textContent),canvas=document.getElementById('viewer-canvas'),gl=canvas.getContext('webgl',{alpha:false,antialias:true});
if(!gl){document.getElementById('status').textContent='WebGL não disponível neste navegador.';return;}
const vs=`attribute vec3 p;uniform mat4 mvp;varying mediump vec3 pos;void main(){pos=p;gl_Position=mvp*vec4(p,1.0);}`;
const lighting=gl.getExtension('OES_standard_derivatives');
const fs=(lighting?`#extension GL_OES_standard_derivatives : enable
`:'')+`precision mediump float;
uniform vec4 color;
uniform float cut;
varying mediump vec3 pos;
void main(){
 if(pos.z>cut)discard;
 float light=1.0;
 ${lighting?'vec3 normal=normalize(cross(dFdx(pos),dFdy(pos)));light=.68+.32*abs(dot(normal,normalize(vec3(.25,.45,1.))));':''}
 gl_FragColor=vec4(color.rgb*light,color.a);
}`;
function shader(t,s){const x=gl.createShader(t);gl.shaderSource(x,s);gl.compileShader(x);if(!gl.getShaderParameter(x,gl.COMPILE_STATUS))throw new Error(gl.getShaderInfoLog(x));return x}
const prog=gl.createProgram();gl.attachShader(prog,shader(gl.VERTEX_SHADER,vs));gl.attachShader(prog,shader(gl.FRAGMENT_SHADER,fs));gl.linkProgram(prog);gl.useProgram(prog);
const locP=gl.getAttribLocation(prog,'p'),locM=gl.getUniformLocation(prog,'mvp'),locC=gl.getUniformLocation(prog,'color');
const colors={Architecture:[0.65,0.72,0.8],Structure:[0.72,0.72,0.68],MEP:[0.35,0.7,0.95],Unknown:[0.7,0.7,0.7]};const classColors={IfcWall:[.66,.75,.84],IfcWallStandardCase:[.66,.75,.84],IfcSlab:[.42,.52,.65],IfcBeam:[.8,.63,.38],IfcDoor:[.85,.56,.34],IfcWindow:[.36,.78,.91],IfcStairFlight:[.63,.73,.62],IfcRailing:[.76,.78,.79],IfcRoof:[.44,.52,.62],IfcCovering:[.6,.64,.68],IfcFurnishingElement:[.76,.62,.55],IfcFooting:[.6,.67,.72]};const statusColors={not_started:[.42,.45,.5],planned:[.28,.58,.95],in_progress:[1,.66,.12],completed:[.2,.75,.38],late:[.95,.23,.22]};let stateByGuid={};
const uintExt=gl.getExtension('OES_element_index_uint');const objs=data.elements.map(e=>{const vb=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,vb);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(e.vertices),gl.STATIC_DRAW);let maxIndex=0;for(const n of e.triangles)if(n>maxIndex)maxIndex=n;const use32=maxIndex>65535;if(use32&&!uintExt)throw new Error('Modelo exige índices de 32 bits, mas OES_element_index_uint não está disponível.');const ib=gl.createBuffer();gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,ib);gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,use32?new Uint32Array(e.triangles):new Uint16Array(e.triangles),gl.STATIC_DRAW);return{e,vb,ib,count:e.triangles.length,indexType:use32?gl.UNSIGNED_INT:gl.UNSIGNED_SHORT,visible:!['IfcSpace','IfcOpeningElement'].includes(e.ifc_class)}});
let opacity=1,selected=new Set(),target=[0,0,0],yaw=.8,pitch=.45,dist=Math.max(10,diag(data.bounds)*1.7);
if(window.parent!==window)document.body.classList.add('framed','cbim-embedded');

function diag(b){const a=b.minimum,c=b.maximum;return Math.hypot(c[0]-a[0],c[1]-a[1],c[2]-a[2])||10}
function mul(a,b){const o=new Array(16).fill(0);for(let r=0;r<4;r++)for(let c=0;c<4;c++)for(let k=0;k<4;k++)o[c*4+r]+=a[k*4+r]*b[c*4+k];return o}
function perspective(f,a,n,z){const t=1/Math.tan(f/2),q=1/(n-z);return[t/a,0,0,0,0,t,0,0,0,0,(z+n)*q,-1,0,0,2*z*n*q,0]}
function normalize(v){const l=Math.hypot(...v)||1;return v.map(x=>x/l)}function cross(a,b){return[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]]}
function lookAt(eye,ctr,up){const z=normalize([eye[0]-ctr[0],eye[1]-ctr[1],eye[2]-ctr[2]]),x=normalize(cross(up,z)),y=cross(z,x);return[x[0],y[0],z[0],0,x[1],y[1],z[1],0,x[2],y[2],z[2],0,-x[0]*eye[0]-x[1]*eye[1]-x[2]*eye[2],-y[0]*eye[0]-y[1]*eye[1]-y[2]*eye[2],-z[0]*eye[0]-z[1]*eye[1]-z[2]*eye[2],1]}
function eye(){const cp=Math.cos(pitch);return[target[0]+dist*cp*Math.cos(yaw),target[1]+dist*cp*Math.sin(yaw),target[2]+dist*Math.sin(pitch)]}
function resize(){const d=devicePixelRatio||1,w=Math.floor(canvas.clientWidth*d),h=Math.floor(canvas.clientHeight*d);if(canvas.width!==w||canvas.height!==h){canvas.width=w;canvas.height=h}gl.viewport(0,0,w,h)}
function render(){resize();
const ratio=Number(get('clip').value)/100;
gl.uniform1f(gl.getUniformLocation(prog,'cut'),ratio===1?65504:data.bounds.minimum[2]*(1-ratio)+data.bounds.maximum[2]*ratio);
gl.clearColor(.06,.075,.09,1);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);gl.enable(gl.DEPTH_TEST);gl.enable(gl.BLEND);gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);const mvp=mul(perspective(Math.PI/4,canvas.width/canvas.height,.01,Math.max(100000,dist*100)),lookAt(eye(),target,[0,0,1]));drawDimension(mvp);gl.uniformMatrix4fv(locM,false,new Float32Array(mvp));for(const o of objs){if(!visibleMesh(o))continue;gl.bindBuffer(gl.ARRAY_BUFFER,o.vb);gl.enableVertexAttribArray(locP);gl.vertexAttribPointer(locP,3,gl.FLOAT,false,0,0);gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,o.ib);const state=stateByGuid[o.e.global_id],c=selected.has(o.e.global_id)?[1,.28,.14]:(statusColors[state]||classColors[o.e.ifc_class]||colors[o.e.discipline]||colors.Unknown);gl.uniform4f(locC,c[0],c[1],c[2],selected.has(o.e.global_id)?1:opacity);gl.drawElements(gl.TRIANGLES,o.count,o.indexType,0)}}
function focusBounds(b){target=[(b.minimum[0]+b.maximum[0])/2,(b.minimum[1]+b.maximum[1])/2,(b.minimum[2]+b.maximum[2])/2];dist=Math.max(2,diag(b)*2);render()}
function selectGuid(g){selected=new Set([g]);const o=objs.find(x=>x.e.global_id===g);if(o)focusBounds(o.e.bounds);refreshSelected()}
function focusClash(c){selected=new Set([c.a_global_id,c.b_global_id]);target=c.point.slice();const matches=objs.filter(x=>selected.has(x.e.global_id));if(matches.length){const mins=[Infinity,Infinity,Infinity],maxs=[-Infinity,-Infinity,-Infinity];for(const o of matches){for(let i=0;i<3;i++){mins[i]=Math.min(mins[i],o.e.bounds.minimum[i]);maxs[i]=Math.max(maxs[i],o.e.bounds.maximum[i])}}dist=Math.max(2,diag({minimum:mins,maximum:maxs})*2)}render();refreshSelected()}
function refreshSelected(){inspect();document.querySelectorAll('.row').forEach(x=>x.classList.toggle('selected',selected.has(x.dataset.guid)))}
const notifySelection=(guids)=>{if(window.parent!==window)window.parent.postMessage({type:'cbim-viewer-selection',guids},'*')};
window.addEventListener('message',event=>{
 if(event.source!==window.parent||event.data?.type!=='cbim-viewer-focus')return;
 const ids=Array.isArray(event.data.guids)?event.data.guids.filter(x=>typeof x==='string'&&x.length<=128).slice(0,2):[];
 if(ids.length){isolated=null;for(const id of ids)hiddenIds.delete(id);get("clip").value=100;}
 selected=new Set(ids);
 const matches=objs.filter(x=>selected.has(x.e.global_id));
 if(matches.length){
  const mn=[Infinity,Infinity,Infinity],mx=[-Infinity,-Infinity,-Infinity];
  for(const obj of matches)for(let i=0;i<3;i++){mn[i]=Math.min(mn[i],obj.e.bounds.minimum[i]);mx[i]=Math.max(mx[i],obj.e.bounds.maximum[i]);}
  focusBounds({minimum:mn,maximum:mx});
 }else if(!ids.length){target=[0,0,0];dist=Math.max(10,diag(data.bounds)*1.7);render();}
 refreshSelected();
});
if(window.parent!==window)window.parent.postMessage({type:'cbim-viewer-ready'},'*');

const disc=document.getElementById('disciplines');for(const d of data.disciplines){const l=document.createElement('label'),i=document.createElement('input');i.type='checkbox';i.checked=true;i.onchange=()=>{objs.filter(o=>o.e.discipline===d).forEach(o=>o.visible=i.checked);render()};l.append(i,document.createTextNode(d));disc.append(l)}
const clashes=document.getElementById('clashes');data.clashes.forEach((c,i)=>{const b=document.createElement('button');b.className='row';b.append(document.createTextNode(`#${i+1} ${c.rule_name}`));const badge=document.createElement('span');badge.className='badge';badge.textContent=c.severity;b.append(badge);b.onclick=()=>{focusClash(c);notifySelection([c.a_global_id,c.b_global_id])};clashes.append(b)});if(!data.clashes.length){const empty=document.createElement('div');empty.className='muted';empty.textContent='Nenhum clash carregado.';clashes.append(empty)};
const get=id=>document.getElementById(id);
const hiddenIds=new Set();
let isolated=null, page=0;
__RULER__
get('tools').onclick=()=>{document.body.classList.toggle('cbim-embedded');render()};
get('hide').onclick=()=>{for(const id of selected)hiddenIds.add(id);render()};
get('only').onclick=()=>{if(selected.size)isolated=new Set(selected);render()};
get('restore').onclick=()=>{hiddenIds.clear();isolated=null;get('clip').value=100;render()};
get('clip').oninput=render;
const filters=['discipline','storey','ifc_class'];
const value=(e,k)=>e[k]||'Sem informação';
function list(){
 let rows=data.elements;
 for(const k of filters){
  const field=get(k), prior=field.value;
  field.replaceChildren(new Option(field.title,''));
  for(const name of [...new Set(rows.map(e=>value(e,k)))].sort())field.add(new Option(name,name));
  field.value=prior;
  if(field.value)rows=rows.filter(e=>value(e,k)===field.value);
 }
 const query=get('query').value.trim().toLowerCase();
 rows=rows.filter(e=>[e.name,e.global_id,e.source_file].join(' ').toLowerCase().includes(query));
 const start=page*80;
 get('count').textContent=rows.length? (start+1)+'–'+Math.min(start+80,rows.length)+' de '+rows.length:'Nenhum elemento';
 get('prev').disabled=!page;get('next').disabled=start+80>=rows.length;
 get('elements').replaceChildren();
 for(const e of rows.slice(start,start+80)){
  const b=document.createElement('button');
  b.className='row';b.dataset.guid=e.global_id;
  b.textContent=e.ifc_class+' · '+(e.name||e.global_id);
  b.onclick=()=>{
   if(get('multi').checked){
    if(selected.has(e.global_id))selected.delete(e.global_id);else selected.add(e.global_id);
    refreshSelected();render();
   }else {selectGuid(e.global_id);notifySelection([e.global_id])}
  };
  get('elements').append(b);
 }
 refreshSelected();
}
function inspect(){
 const items=data.elements.filter(e=>selected.has(e.global_id));
 const info=items.slice(0,2).map(e=>[e.source_file,e.storey,e.ifc_class,e.global_id,e.bounds.maximum.map((v,i)=>(v-e.bounds.minimum[i]).toFixed(3)).join(' × ')+' m (envoltória)'].filter(Boolean).join(' · '));
 get('info').textContent=items.length+' selecionado(s) '+info.join(' / ');
}
for(const k of [...filters,'query'])get(k).oninput=()=>{page=0;list()};
get('prev').onclick=()=>{page--;list()};
get('next').onclick=()=>{page++;list()};
list();

if(Array.isArray(data.timeline)&&data.timeline.length){const g=document.getElementById('timeline-group'),sl=document.getElementById('timeline'),dt=document.getElementById('timeline-date'),sm=document.getElementById('timeline-summary');g.hidden=false;sl.max=String(data.timeline.length-1);function applyTimeline(i){const row=data.timeline[i]||data.timeline[0];stateByGuid=row.state_by_guid||{};dt.textContent=row.date;const o=row.overall||{};sm.textContent=`Previsto ${Number(o.planned_progress||0).toFixed(1)}% · Real ${Number(o.actual_progress||0).toFixed(1)}% · Desvio ${Number(o.variance_percent||0).toFixed(1)} p.p.`;render()}sl.oninput=e=>applyTimeline(Number(e.target.value));applyTimeline(0)};document.getElementById('opacity').oninput=e=>{opacity=Number(e.target.value);render()};document.querySelector('[data-action="fit"]').onclick=()=>{target=[0,0,0];dist=Math.max(10,diag(data.bounds)*1.7);render()};
document.querySelector('[data-action="viewpoint"]').onclick=()=>{const blob=new Blob([JSON.stringify({origin:data.origin,target,yaw,pitch,distance:dist,selected:[...selected]},null,2)],{type:'application/json'}),a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='viewpoint.json';a.click();URL.revokeObjectURL(a.href)};
let drag=false,last=[0,0],pan=false;canvas.onmousedown=e=>{drag=true;last=[e.clientX,e.clientY];pan=e.shiftKey};window.onmouseup=()=>drag=false;window.onmousemove=e=>{if(!drag)return;const dx=e.clientX-last[0],dy=e.clientY-last[1];last=[e.clientX,e.clientY];if(pan){const s=dist*.0015;target[0]-=dx*s;target[2]+=dy*s}else{yaw-=dx*.008;pitch=Math.max(-1.45,Math.min(1.45,pitch+dy*.008))}render()};canvas.onwheel=e=>{e.preventDefault();dist*=Math.exp(e.deltaY*.001);dist=Math.max(.2,dist);render()};window.onresize=render;render();
})();
</script>
</body></html>'''
