const assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const test=require('node:test');
const {EventEmitter}=require('node:events');
const {exchangeRequest}=require('../app/electron/exchangeBridge.cjs');

test('coordenada com ponto decimal não perde a escala',async()=>{
  const {coordinate}=await import('../src/bim/exchange.js');
  for(const [text,value] of [['208188.493',208188.493],['208.188,493',208188.493],['208188,493',208188.493],['7.655.620',7655620],['7 655 620,9',7655620.9],['-12,5',-12.5],['',null]])assert.equal(coordinate(text),value,text);
  assert.ok(Number.isNaN(coordinate('12a')));
});
test('a tela diz qual campo falta e acusa E e N trocados',async()=>{
  const {initialPosition,positionRequest}=await import('../src/bim/exchange.js');
  const inspection={crs:null,checks:[{name:'Distância da origem',status:'problem'}]};
  const state=initialPosition(inspection);
  assert.equal(state.recenter,true);assert.match(positionRequest(state,inspection).error,/fuso/);
  const p={x:'0',y:'0',easting:'208188,493',northing:'7655620,949'},full={...state,crs:'EPSG:31983',first:p,second:{x:'30',y:'0',easting:'208218,493',northing:'7655620,949'}};
  assert.deepEqual(positionRequest(full,inspection).value.first,{x:0,y:0,easting:208188.493,northing:7655620.949});
  assert.match(positionRequest({...full,first:{...p,easting:p.northing,northing:p.easting}},inspection).error,/trocados no ponto 1/);
  assert.match(positionRequest({...full,second:{...p,x:''}},inspection).error,/X no projeto, ponto 2/);
  assert.match(positionRequest({...full,mode:'angle'},inspection).error,/Ângulo/);
  assert.match(positionRequest(full,{...inspection,crs:'EPSG:31983'}).error,/já tem posição/);
});
test('a ponte não grava por cima do original nem aceita caminho da tela',async()=>{
  const folder=fs.mkdtempSync(path.join(os.tmpdir(),'cbim-troca-teste-')),ifc=path.join(folder,'a.ifc');
  fs.writeFileSync(ifc,'ISO-10303-21;\nHEADER;\nENDSEC;');
  let body;
  const base={appSourceDir:path.join(__dirname,'../app'),resourcesDir:'',chooseFile:async()=>ifc,startProcess:(program,args)=>{const child=new EventEmitter();child.stdout=new EventEmitter();child.stderr=new EventEmitter();child.pid=1;child.kill=()=>{};
    setImmediate(()=>{body=JSON.parse(fs.readFileSync(args[args.indexOf('--request')+1],'utf8'));child.stdout.emit('data',Buffer.from('{"ok":true,"inspection":{}}'));child.emit('close',0);});return child;}};
  await assert.rejects(exchangeRequest({action:'inspect',token:ifc},base),/Escolha o arquivo IFC de novo/);
  const {token}=await exchangeRequest({action:'choose'},base);
  assert.match((await exchangeRequest({action:'write',token,request:{}},{...base,chooseOutput:async()=>ifc.toUpperCase()})).error,/original não é alterado/);
  assert.deepEqual(await exchangeRequest({action:'write',token,request:{}},{...base,chooseOutput:async()=>undefined}),{ok:true,canceled:true});
  let suggested;
  const saved=await exchangeRequest({action:'write',token,request:{crs:'x'},output:'/tmp/outro.ifc'},{...base,chooseOutput:async s=>{suggested=s;return path.join(folder,'b');}});
  assert.equal(suggested,path.join(folder,'a-no-mapa.ifc'));assert.equal(body.output,path.join(folder,'b.ifc'));assert.equal(saved.name,'b.ifc');
});
