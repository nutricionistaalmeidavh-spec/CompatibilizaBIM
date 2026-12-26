import test from 'node:test';
import assert from 'node:assert/strict';
import {conversionSummary,parseMeasure,previewScale} from '../src/bim/conversionReport.js';
import {computeReport,confirmElements,reviseElement} from '../app/src/react/studio/domain.js';

test('lê medidas escritas com vírgula ou ponto e recusa o resto',()=>{
  assert.equal(parseMeasure('5,125'),5.125);
  assert.equal(parseMeasure('1.234,5'),1234.5);
  assert.equal(parseMeasure('205'),205);
  for(const value of ['',null,'0','-3','abc'])assert.equal(parseMeasure(value),null);
});
test('mostra o efeito da medida antes da confirmação',()=>{
  const assessment={scale_to_m:.001,extent_m:6.38};
  const changed=previewScale(assessment,'205','5,125');
  assert.equal(changed.keepsDeclared,false);
  assert.match(changed.text,/multiplicado por 25\. Ele terá 159,5 m/);
  assert.match(previewScale({scale_to_m:1,extent_m:63},'8,03','8').text,/confirma a unidade.*63 m/);
  assert.equal(previewScale(assessment,'','5'),null);
});
test('resumo separa convertido de conferido e lista o que ficou de fora',()=>{
  const summary=conversionSummary({relevant_elements:1062,human_reviewed_count:0,human_reviewed_rate:0,recognition_rate:.732,eligible_source_entities:1450,
    pipe_length_m:1486.9,pipe_length_without_diameter_m:289.7,candidate_by_layer:{'H-A':8,'H-B':380},rejected_by_layer:{},pipes_without_diameter_by_layer:{'H-A':3}});
  assert.ok(summary.lines.includes('Convertidos: 1.062 elementos'));
  assert.ok(summary.lines.includes('Conferidos por uma pessoa: 0 (0%)'));
  assert.ok(summary.lines.some(line=>line.includes('289,7 m de 1.486,9 m')));
  assert.deepEqual(summary.lists[0].rows[0],{layer:'H-B',count:380});
  assert.equal(summary.lists.length,2);
});
test('confirmação em lote só muda pendentes escolhidos e conta como conferido',()=>{
  const project={name:'P',elements:[{id:'a',review_state:'auto'},{id:'b',review_state:'rejected'},{id:'c',review_state:'auto'}]};
  const next=confirmElements(project,['a','b']);
  assert.deepEqual(next.elements.map(e=>e.review_state),['confirmed','rejected','auto']);
  assert.equal(project.elements[0].review_state,'auto');
  const plan={sources:[{enabled:true,discipline:'hydraulic'}],config:{project_name:'P',storeys:[{}]}};
  assert.equal(computeReport(next,plan).completion_rate,1/3);
});
test('bitola informada na revisão registra a origem',()=>{
  const project={elements:[{id:'p',type:'pipe',diameter:null,properties:{diameter_source:'missing'},review_state:'auto'}]};
  const fixed=reviseElement(project,'p',{diameter:.05}).elements[0];
  assert.deepEqual([fixed.diameter,fixed.properties.diameter_source,fixed.review_state],[.05,'reviewer','edited']);
  assert.equal(reviseElement(project,'p',{name:'x'}).elements[0].diameter,null);
});
test('rede inteira vira uma linha e rede quebrada mostra onde',()=>{
  const {networks}=conversionSummary({networks:[
    {name:'Água fria',pipe_length_m:80,main_length_m:80,break_count:0,breaks:[]},
    {name:'Esgoto',pipe_length_m:100,main_length_m:60,break_count:3,breaks:[{x:1.234,y:-5,reason:'height',gap_m:0,length_m:30},{x:0,y:0,reason:'gap',gap_m:.164,length_m:5}]}]});
  assert.deepEqual([networks[0].whole,networks[0].text],[true,'Água fria: uma rede só, com 80 m']);
  assert.equal(networks[1].text,'Esgoto: 3 trechos soltos (40 m de 100 m)');
  assert.match(networks[1].breaks[0].text,/^x 1,23 · y -5: 30 m, encostam na planta/);
  assert.match(networks[1].breaks[1].text,/vão no desenho de 16 cm$/);
  assert.equal(networks[1].hidden,1);
  assert.deepEqual(conversionSummary({}).networks,[]);
});
