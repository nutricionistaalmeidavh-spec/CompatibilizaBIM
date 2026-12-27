const assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const test=require('node:test');
const {EventEmitter}=require('node:events');
const {frameRequest}=require('../app/electron/frameBridge.cjs');

const frame={
  bars:{P1:{id:'P1',name:'P1',kind:'column',section:'20×40 cm',storey:'Térreo',material:'Concreto C35',notices:[]},V1:{id:'V1',name:'V1',kind:'beam',section:'15×50 cm',storey:'',material:'',notices:[]}},
  nodes:{N1:{id:'N1',x:0,y:0,z:0},N2:{id:'N2',x:0,y:0,z:3},N3:{id:'N3',x:4,y:0,z:3}},
  members:{'P1.1':{id:'P1.1',bar:'P1',i:'N1',j:'N2',length:3},'V1.1':{id:'V1.1',bar:'V1',i:'N2',j:'N3',length:4}},
  levels:{L1:{id:'L1',z:3,name:'Superior'}},suggested_supports:['N1'],free_ends:['N3'],loose_bars:[],ignored:{},notices:[],
  panels:{Q1:{id:'Q1',level:'L1',area:10,slab_cover:1,slab_thickness_m:.12},Q2:{id:'Q2',level:'L1',area:6,slab_cover:0}},
};
function engine(answer,seen=[]){return (program,args)=>{seen.push(args);const child=new EventEmitter();child.stdout=new EventEmitter();child.stderr=new EventEmitter();child.pid=1;child.kill=()=>{};
  setImmediate(()=>{seen.body=JSON.parse(fs.readFileSync(args[args.indexOf('--request')+1],'utf8'));child.stdout.emit('data',Buffer.from(JSON.stringify(answer)));child.emit('close',0);});return child;};}

test('a tela sugere apoio, fck e vazio, e nunca traz a confirmação pronta',async()=>{
  const {initialFrame,frameRequest:ask,levelHints}=await import('../src/bim/frame.js');
  const state=initialFrame(frame,{request:{supports:{N1:'pinned'},confirmed_by:'Ana',supports_confirmed:true,loads_confirmed:true,columns:{kind:'concrete',fck:35},beams:{kind:'concrete',fck:30},levels:{L1:{permanent:3.5}}}});
  assert.equal(state.supportsConfirmed,false);assert.equal(state.loadsConfirmed,false);assert.equal(state.supports.N1,'pinned');assert.equal(state.levels.L1.permanent,'3,5');
  const fresh=initialFrame(frame,null);
  assert.equal(fresh.columns.fck,'35');assert.equal(fresh.beams.fck,'');assert.deepEqual(fresh.voids,['Q2']);assert.deepEqual(fresh.supports,{N1:'fixed'});
  assert.match(ask(fresh).error,/fck das vigas/);
  assert.match(levelHints(frame).L1,/12 cm no IFC: só ela pesa 3,0 kN/);
});
test('número com vírgula e campo vazio chegam certos ao motor',async()=>{
  const {initialFrame,frameRequest:ask}=await import('../src/bim/frame.js');
  const state={...initialFrame(frame,null),beams:{kind:'custom',E:'28,5',density:'25'},levels:{L1:{permanent:'4,25',variable:'',side_x:'1.200,5',side_y:''}},lines:[{bar:'V1',permanent:'6',variable:''},{bar:'',permanent:'',variable:''}]};
  const {value}=ask(state);
  assert.deepEqual(value.levels,{L1:{permanent:4.25,side_x:1200.5}});assert.deepEqual(value.lines,{V1:{permanent:6,variable:0}});assert.equal(value.beams.E,28.5e6);assert.equal(value.supports_confirmed,false);
  assert.match(ask({...state,lines:[{bar:'V1',permanent:'6'},{bar:'V1',permanent:'7'}]}).error,/duas vezes/);
  assert.match(ask({...state,gammaG:'x'}).error,/coeficiente das cargas permanentes/);
});
test('a segunda conta usa o pórtico do programa e acusa diferença',async()=>{
  const {conferirPortico}=await import('../src/analysis/frameCheck.js'),{checkText}=await import('../src/bim/frame.js');
  // Balanço de 3 m, engastado no pé, com 10 kN no topo na direção X do IFC: FL³/3EI.
  const E=25e6,I=.3**4/12,flecha=10*27/(3*E*I)*1000;
  const linear={nodes:[{id:'N1',x:0,y:0,z:0,support:'fixed'},{id:'N2',x:0,y:3,z:0,support:null}],elements:[{id:'P',nodeI:'N1',nodeJ:'N2',E,G:E/2.4,A:.09,Iy:I,Iz:I,J:2*I,referencia:[1,0,0]}],combinations:{A:{members:{P:0},nodes:{N2:[10,0,0]}}}};
  const igual=conferirPortico(linear,'A',{N1:[0,0,0],N2:[flecha,0,0]});
  assert.ok(igual.diferenca_mm<1e-6);assert.equal(checkText([igual]).ok,true);
  const outro=conferirPortico(linear,'A',{N1:[0,0,0],N2:[flecha*1.1,0,0]});
  assert.equal(checkText([outro]).ok,false);assert.match(checkText([outro]).text,/10,0%/);
});
test('a inércia forte segue a direção da altura da seção',async()=>{
  const {analisarPorticoEspacial3D}=await import('../src/analysis/portal3d.js');
  const fixo={ux:true,uy:true,uz:true,rx:true,ry:true,rz:true},E=25e6,forte=.2*.4**3/12,fraca=.4*.2**3/12;
  const topo=referencia=>analisarPorticoEspacial3D({nos:[{id:'a',x:0,y:0,z:0,supports:fixo},{id:'b',x:0,y:3,z:0,loads:{fx:10}}],elementos:[{id:'p',nodeI:'a',nodeJ:'b',E,A:.08,Iy:fraca,Iz:forte,J:1e-3,referencia}]}).displacement.b.ux;
  assert.ok(Math.abs(topo([1,0,0])-90/(E*forte))<1e-9);assert.ok(Math.abs(topo([0,0,1])-90/(E*fraca))<1e-9);
});
test('a ponte só calcula arquivo escolhido na janela e confere o conteúdo',async()=>{
  const folder=fs.mkdtempSync(path.join(os.tmpdir(),'cbim-portico-teste-')),ifc=path.join(folder,'a.ifc'),fake=path.join(folder,'b.ifc');
  fs.writeFileSync(ifc,'ISO-10303-21;\nHEADER;\nENDSEC;');fs.writeFileSync(fake,'x'.repeat(100));
  const base={documentsDir:folder,appSourceDir:path.join(__dirname,'../app'),resourcesDir:''};
  await assert.rejects(frameRequest({action:'open',token:ifc},base),/Escolha o arquivo IFC de novo/);
  await assert.rejects(frameRequest({action:'choose'},{...base,chooseFile:async()=>fake}),/não começa como um IFC/);
  assert.deepEqual(await frameRequest({action:'choose'},{...base,chooseFile:async()=>undefined}),{ok:true,canceled:true});
  const chosen=await frameRequest({action:'choose'},{...base,chooseFile:async()=>ifc});
  assert.equal(chosen.name,'a.ifc');assert.equal(JSON.stringify(chosen).includes(folder),false);
  const seen=[];const answer=await frameRequest({action:'calculate',token:chosen.token,request:{supports:{}}},{...base,startProcess:engine({ok:false,error:'Confira os apoios',items:[]},seen)});
  assert.equal(answer.error,'Confira os apoios');assert.deepEqual(seen.body,{action:'calculate',request:{supports:{}}});assert.ok(seen[0].includes(ifc));
  await assert.rejects(frameRequest({action:'calculate',token:chosen.token},base),/Faltam os dados/);
});
