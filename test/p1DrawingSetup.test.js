import test from 'node:test';
import assert from 'node:assert/strict';
import {initialSetup,materialUses,setupRequest,layerContents,defaultUseLabel,previewShape} from '../src/bim/drawingSetup.js';
import {conversionSummary} from '../src/bim/conversionReport.js';

const survey={offices:[],layers:[{name:'A',current:null,suggested:'cold_water'},{name:'B',current:'wall',suggested:'wall'},{name:'C',current:null,suggested:null}],
  areas:[{title:'Planta Baixa Térreo - Escala 1:75',area:[0,0,10,10],looks_like_plan:true},{title:'DETALHE 1',area:[20,0,30,10],looks_like_plan:false},{title:null,area:[40,0,50,10],looks_like_plan:true}]};

test('só a sugestão que muda o que o programa faria entra marcada',()=>{
  const state=initialSetup(survey);
  assert.deepEqual(state.layers,{A:'cold_water'});
  assert.deepEqual(state.storeys.map(s=>[s.name,s.use]),[['Térreo',true],['DETALHE 1',false],['Pavimento 3',true]]);
  assert.deepEqual(initialSetup({layers:[],areas:[]}).storeys.map(s=>[s.name,s.elevation,s.area]),[['Térreo','0',null]]);
});
test('cota e altura são obrigatórias, e pavimento repetido é recusado',()=>{
  const state=initialSetup(survey);
  assert.match(setupRequest(state,'V').error,/cota do piso de Térreo/);
  state.storeys[0].elevation='0';state.storeys[2].elevation='0,00';
  assert.match(setupRequest(state,'V').error,/mesma cota/);
  state.storeys[2].elevation='3,1';
  const ready=setupRequest(state,'V');
  assert.deepEqual(ready.value.storeys.map(s=>[s.name,s.elevationM,s.heightM,s.commonPoint]),[['Térreo',0,2.8,null],['Pavimento 3',3.1,2.8,null]]);
  assert.match(ready.warning,/Sem ponto comum em Térreo, Pavimento 3/);
  state.storeys[0].x='1.200,5';
  assert.match(setupRequest(state,'V').error,/x e y do ponto comum/);
  state.storeys[0].y='-3';
  assert.deepEqual(setupRequest(state,'V').value.storeys[0].commonPoint,[1200.5,-3]);
});
test('a confirmação anterior volta preenchida',()=>{
  const state=initialSetup(survey);state.layers.C='sanitary';state.office='B';
  const again=initialSetup(survey,state);
  assert.deepEqual([again.layers.C,again.office],['sanitary','B']);
  again.layers.C='wall';assert.equal(state.layers.C,'sanitary');
});
test('textos da tabela de camadas',()=>{
  assert.equal(layerContents({lines:1,length_m:4.04,blocks:2,texts:0,others:0}),'1 linha (4 m) · 2 blocos');
  assert.equal(defaultUseLabel({current:null}),'Ninguém sabe: fica de fora');
  assert.equal(defaultUseLabel({current:'cold_water'}),'O programa usa como água fria');
});
test('a miniatura põe o norte do desenho para cima',()=>{
  const shape=previewShape({preview:[[0,0,10,0]],areas:[{area:[0,0,10,20]}]});
  assert.deepEqual([shape.width,shape.height],[500,1000]);
  assert.equal(shape.path,'M0 1000L500 1000');
  assert.equal(previewShape({}),null);
});
test('relatório mostra pavimentos, quem confirmou e pontos nas unidades do CAD',()=>{
  const {lines,networks}=conversionSummary({setup_confirmed_by:'Ana',setup_layer_count:3,outside_storeys:12,scale:{scale_to_m:.001},
    storeys:[{name:'Térreo',elevation_m:0,elements:5},{name:'1º',elevation_m:3.1,elements:7}],
    networks:[{name:'Esgoto',pipe_length_m:10,main_length_m:8,break_count:1,breaks:[{x:1.5,y:2,reason:'gap',gap_m:.2,length_m:2}]}]});
  assert.ok(lines.includes('Camadas confirmadas por Ana: 3'));
  assert.ok(lines.includes('Pavimentos: Térreo (0 m, 5 elementos); 1º (3,1 m, 7 elementos)'));
  assert.ok(lines.includes('Objetos fora das áreas dos pavimentos, não convertidos: 12'));
  assert.match(networks[0].breaks[0].text,/^x 1\.500 · y 2\.000/);
});
test('material só é perguntado para o que o desenho tem, e em branco não vai',()=>{
  const survey={layers:[{name:'A',current:null},{name:'B',current:'wall'},{name:'C',current:'annotation'}]};
  assert.deepEqual(materialUses(survey,{A:'sanitary'}).map(([use])=>use),['sanitary','wall']);
  const state=initialSetup(survey);state.materials={sanitary:' PVC ',wall:' '};
  assert.deepEqual(setupRequest(state,'V').value.materials,{sanitary:'PVC'});
});
test('requisitos mostram o que passou, falhou e não se aplica',()=>{
  const {requirements}=conversionSummary({requirements:{source:'cliente.ids',title:null,results:[
    {name:'A',status:'passed',applicable:3,passed:3,failure_count:0,failures:[]},{name:'B',status:'not_applicable',applicable:0,passed:0,failure_count:0,failures:[]},
    {name:'C',status:'failed',applicable:4,passed:1,failure_count:3,failures:[{global_id:'g',name:null,reason:'Sem material informado'}]}]}});
  assert.deepEqual(requirements.rows.map(r=>r.text),['A: atendido em 3','B: nenhuma peça neste modelo','C: 3 de 4 não atendem']);
  assert.deepEqual([requirements.title,requirements.rows[2].failures[0],requirements.rows[2].hidden],['cliente.ids','g: Sem material informado',2]);
  assert.equal(conversionSummary({requirements:{source:'x',error:'ilegível'}}).requirements.error,'ilegível');
});
