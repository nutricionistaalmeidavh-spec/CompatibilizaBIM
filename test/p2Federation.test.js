import test from 'node:test';
import assert from 'node:assert/strict';
import { federarModelos, reconciliarConflitos, validarConfiguracaoFederacao, validarDecisaoConflito, compararRevisoesConflitos } from '../src/bim/p2Coordination.js';
const model=(id,x)=>({id,nome:id,arquivo_nome:id+'.json',arquivo_hash:id+'-v1',revisao:1,disciplina:'hydraulic',elementos:[{id:'e-'+id,bbox:{min:[x,0,0],max:[x+2,1,1]}}]});
test('F4 N model pairs are all analyzed, never just the first two',async()=>{
 const a=[model('a',0),model('b',1),model('c',1.5)];
 const r=await federarModelos(a,{modo:'intersection',tolerancia:0.002}, {analisarManifestos:async([x,y])=>[{aGlobalId:x.id,bGlobalId:y.id,ponto:[1,0,0]}]});
 assert.equal(r.pairs.length,3);assert.equal(r.conflitos.length,3);
 assert.equal(r.motor,'manifesto_bbox');assert.ok(r.conflitos.every(x=>x.modo==='intersection'&&x.chave&&x.modelos.length===2));
});
test('F4 mixed IFC/manifest cannot claim real geometry and negative tolerance fails closed',async()=>{
 await assert.rejects(()=>federarModelos([model('a',0),{...model('b',1),arquivo_nome:'b.ifc',arquivo_base64:'QUJD'}],{},{}),/mesmo formato/);
 assert.throws(()=>validarConfiguracaoFederacao({tolerancia:-1}),/tolerância/);
});
test('F4 decision survives identical evidence but not a changed revision; old issue not silently resolved',()=>{
 const old=[{chave:'issue1',fingerprint:'A@v1+B@v1',status:'em_revisao',responsavel:'Engenheira',comentarios:[{texto:'Conferir'}]}];
 const result=reconciliarConflitos([{chave:'issue1',fingerprint:'A@v1+B@v1'},{chave:'issue2',fingerprint:'B@v1+C@v1'}],old);
 assert.equal(result[0].status,'em_revisao');assert.equal(result[0].responsavel,'Engenheira');
 assert.equal(result[1].status,'aberto');
 const changed=reconciliarConflitos([{chave:'issue1',fingerprint:'A@v2+B@v1'}],old);
 assert.equal(changed[0].status,'aberto');assert.equal(changed[0].revisaoAlterada,true);
});

test('F4 require accountable decision and nonempty ignore reason',()=>{
 assert.throws(()=>validarDecisaoConflito({status:'resolvido',responsavel:''}),/responsável/);
 assert.throws(()=>validarDecisaoConflito({status:'ignorado',responsavel:'Equipe',motivo:''}),/motivo/);
 assert.equal(validarDecisaoConflito({status:'em_revisao',responsavel:'Equipe',prazo:'2026-11-02'}).status,'em_revisao');
 assert.throws(()=>validarDecisaoConflito({status:'resolved'}),/Estado/);
});

test('F4 revision comparison distinguishes new/persistent/unobserved without calling absent issue resolved',()=>{
 const before=[{chave:'same',fingerprint:'v1'},{chave:'gone',fingerprint:'v1'}];
 const now=[{chave:'same',fingerprint:'v1'},{chave:'new',fingerprint:'v1'}];
 const diff=compararRevisoesConflitos(before,now);
 assert.equal(diff.novos.length,1);assert.equal(diff.persistentes.length,1);
 assert.equal(diff.naoObservados.length,1);
 assert.match(diff.naoObservados[0].observacao,/não é resolução/i);
});

test('reopens conflicts on changed parameters and keeps the most recent decision',async()=>{
 const models=[model('a',0),model('b',1)];
 const services={analisarManifestos:async()=>[{aGlobalId:'A',bGlobalId:'B'}]};
 const run=async config=>(await federarModelos(models,config,services)).conflitos;
 const [original]=await run({});
 const history=[{...original,status:'resolvido'},{...original,status:'ignorado'}];
 assert.equal(reconciliarConflitos(await run({}),history)[0].status,'resolvido');
 for(const config of [{tolerancia:.01},{afastamento:.1}]){
   assert.equal(reconciliarConflitos(await run(config),history)[0].status,'aberto');
 }
});

test('decision references its analysis and reopens on changed measured distance',async()=>{
 const models=[model('a',0),model('b',1)];
 const run=async distanciaM=>(await federarModelos(models,{},{
   analisarManifestos:async()=>[{aGlobalId:'A',bGlobalId:'B',distanciaM}]
 })).conflitos;
 const previous=[{...(await run(.02))[0],analiseId:'first',status:'resolvido'}];
 assert.equal(reconciliarConflitos(await run(.02),previous)[0].decisaoOrigem,'first');
 assert.equal(reconciliarConflitos(await run(.03),previous)[0].status,'aberto');
 assert.equal(reconciliarConflitos([{chave:'x'}],[{chave:'x',status:'resolvido'}])[0].status,'aberto');
});

test('pares com malha aberta chegam à federação como não conferidos',async()=>{
 const ifc=(id,disciplina)=>({id,disciplina,nome:id+'.ifc',arquivo_nome:id+'.ifc',arquivo_base64:'SVNP'});
 const report=await federarModelos([ifc('a','structure'),ifc('b','hydraulic')],{modo:'intersection'},
  {analisarIfc:async()=>({conflitos:[],paresNaoConferidos:[{aGlobalId:'x',bGlobalId:'y'}]})});
 assert.equal(report.conflitos.length,0);
 assert.equal(report.pairs[0].naoConferidos,1);
});
