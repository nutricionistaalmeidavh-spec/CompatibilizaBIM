import test from 'node:test';
import assert from 'node:assert/strict';
import {CALCULADORAS} from '../app/src/calculatorCatalog.js';
import {FAIXAS,ForaDaFaixaError,conferirFaixas} from '../src/calculators/limits.js';
import {calcularCapacidadeEstaca,calcularLajeDuasDirecoes,calcularVigaFlexao,calcularVigaMetalica} from '../src/index.js';
import {coeficientesPlacaApoiada} from '../src/calculators/lajes.js';
import {calcularPilarAvancado} from '../src/calculators/pilarAvancado.js';

const near=(a,b,tol)=>assert.ok(Math.abs(a-b)<=tol,a+' não está a '+tol+' de '+b);

test('concreto acima do C50 é recusado, com o motivo',()=>{
  assert.throws(()=>calcularVigaFlexao({fckMPa:80}),error=>error instanceof ForaDaFaixaError&&/fckMPa = 80, e a faixa é de 20 a 50/.test(error.message)&&/C20 ao C50/.test(error.message));
  assert.ok(calcularVigaFlexao({fckMPa:50}).resultados.asAdotada>0);
  for(const [id,campos] of Object.entries(FAIXAS))for(const campo of ['fckMPa','fck'])if(campos[campo])assert.deepEqual([campos[campo].min,campos[campo].max],[20,50],id);
});

for(const [id,definition] of Object.entries(CALCULADORAS)){
  if(id==='orcamentoCronograma')continue;
  const inputs=Object.fromEntries(definition.fields.map(([key,,value])=>[key,value]));
  test('faixa de '+id+': todo campo da tela tem limite, e fora dele a conta não sai',()=>{
    assert.doesNotThrow(()=>definition.fn(inputs));
    for(const [key] of definition.fields){
      const faixa=FAIXAS[id]?.[key];
      assert.ok(faixa,id+'.'+key+' está sem faixa');
      const step=Math.max(1,Math.abs(faixa.max));
      for(const bad of [faixa.min-step*.01-.001,faixa.max+step*.01+.001,NaN,'abc',''])
        assert.throws(()=>definition.fn({...inputs,[key]:bad}),Error,id+'.'+key+' aceitou '+bad);
    }
  });
}

test('mensagem usa o nome da tela e reúne tudo o que está fora',()=>{
  assert.throws(()=>conferirFaixas('vigaFlexao',{fckMPa:80,larguraCM:.2},{fckMPa:'fck (MPa)',larguraCM:'Largura (cm)'}),error=>error.errors.length===2&&/Largura \(cm\) = 0,2/.test(error.message)&&/fck \(MPa\) = 80/.test(error.message));
});

test('escolha desconhecida não vira outra em silêncio',()=>{
  assert.throws(()=>calcularCapacidadeEstaca({solo:'Turfa'}),/não existe nesta calculadora/);
  assert.throws(()=>CALCULADORAS.orcamentoCronograma.fn({etapas:[{nome:'Estrutura',valor:10,inicio:5,fim:14}]}),/meses entre 1 e 12/);
});

test('relações impossíveis entre campos são recusadas',()=>{
  assert.throws(()=>calcularLajeDuasDirecoes({vaoMenorM:3,vaoMaiorM:7}),/laje em uma direção/);
  assert.throws(()=>calcularLajeDuasDirecoes({vaoMenorM:5,vaoMaiorM:4}),/menor que o vão menor/);
  assert.throws(()=>calcularVigaFlexao({alturaCM:20,cobrimentoCM:10}),/cobrimento/);
});

test('laje em duas direções segue a placa apoiada de Timoshenko, e não um coeficiente fixo',()=>{
  // Timoshenko e Woinowsky-Krieger, tabela 8, ν = 0,3: momentos no centro em porcentagem de q·a².
  for(const [lambda,mx,my] of [[1,4.79,4.79],[1.2,6.27,5.01],[1.5,8.12,4.98],[2,10.17,4.64]]){
    const k=coeficientesPlacaApoiada(lambda,.3);near(k.mux,mx,.02);near(k.muy,my,.02);
  }
  const r=calcularLajeDuasDirecoes().resultados;
  near(r.mux,5.92,.01);near(r.muy,4.48,.01);near(r.mdx,.0592*1.4*4*16,.01);
});

test('viga metálica: momento plástico e cortante em kN e metro',()=>{
  // Zx = 470 cm³ = 4,70e-4 m³ e fy = 345 MPa = 345.000 kN/m²: Mpl = 162,15 kN·m; Vpl = 0,6 x 345.000 x 0,2 x 0,006 = 248,4 kN
  const r=calcularVigaMetalica({comprimentoDestravadoM:1});
  near(r.resultados.momentoPlasticoKNM,162.15,1e-9);near(r.resultados.momentoResistenteKNM,147.41,.01);near(r.resultados.resistenciaCisalhamentoKN,225.82,.01);
  assert.equal(r.verificacoes.flambagemLateral,'OK');
  assert.match(calcularVigaMetalica({comprimentoDestravadoM:6}).verificacoes.flambagemLateral,/FALTA VERIFICAR/);
  assert.equal(calcularVigaMetalica({cargaPermanenteKNM:30}).verificacoes.flexao,'SEÇÃO INSUFICIENTE');
});

test('pilar avançado: o momento resistente sai do concreto, na ordem de grandeza certa',()=>{
  // 0,15 x 0,30 x 0,37² x (0,85 x 25.000 / 1,4) = 93,5 kN·m. Com 100 kN·m a seção não passa.
  const base={cargaKN:0,larguraCM:30,alturaCM:40,comprimentoFlambagemM:3,fckMPa:25,fykMPa:500,cobrimentoCM:3};
  near(calcularPilarAvancado({...base,momentoKNM:46.76}).resultados.utilizacao,.5,.001);
  // Euler: π² x 30.000.000 x (0,30 x 0,40³ / 12) / 3² = 52.638 kN, bem acima dos 300 kN do exemplo da tela.
  const exemplo=calcularPilarAvancado({...base,cargaKN:300,momentoKNM:20});
  near(exemplo.resultados.cargaCriticaEulerKN,52638,1);assert.equal(exemplo.verificacoes.estabilidade,'OK');
  assert.equal(calcularPilarAvancado({...base,momentoKNM:100}).verificacoes.interacaoNM,'SEÇÃO INSUFICIENTE');
});
