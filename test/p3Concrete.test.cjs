const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const test=require('node:test');
const {EventEmitter}=require('node:events');
const {concreteRequest}=require('../app/electron/concreteBridge.cjs');
const root=path.join(__dirname,'..');

test('cada calculadora de concreto leva a própria seção para a segunda conta',async()=>{
  const {CALCULADORAS}=await import('../app/src/calculatorCatalog.js'),{CALCULADORAS_COM_SEGUNDA_CONTA,casosDeConcreto}=await import('../src/validation/concreteSecondOpinion.js');
  for(const id of CALCULADORAS_COM_SEGUNDA_CONTA){
    const {fn,fields}=CALCULADORAS[id],entrada=Object.fromEntries(fields.map(([k,,v])=>[k,v])),casos=casosDeConcreto(id,fn(entrada));
    assert.ok(casos.length,id);
    for(const c of casos){
      assert.ok(c.width_cm>0&&c.height_cm>0&&c.fck>0&&c.fyk>0&&c.action>0,id+' '+JSON.stringify(c));
      if(c.kind==='flexure')assert.ok(c.depth_cm<c.height_cm,id);
    }
  }
  const viga=CALCULADORAS.vigaFlexao.fn({}),[caso]=casosDeConcreto('vigaFlexao',viga);
  assert.equal(caso.steel_cm2,viga.resultados.asCalc);assert.equal(caso.action,80);assert.equal(caso.depth_cm,46);
  assert.deepEqual(casosDeConcreto('curvaIdf',CALCULADORAS.curvaIdf.fn({})),[]);
});
test('a diferença aparece com sinal e a seção que não resolve não vira zero',async()=>{
  const {linhasDaSegundaConta}=await import('../src/validation/concreteSecondOpinion.js');
  const [a,b]=linhasDaSegundaConta([{id:'a',label:'A',calculator_cm2:4.2,second_cm2:4.41,difference_percent:5,status:'watch',text:''},{id:'b',label:'B',calculator_cm2:null,second_cm2:null,difference_percent:null,status:'both_refuse',text:''}]);
  assert.equal(a.diferenca,'+5,0%');assert.equal(a.calculadora,'4,20 cm²');assert.equal(b.diferenca,'–');assert.equal(b.segunda,'não resolve');
});
test('pilar muito carregado pede barras pela armadura calculada, não pela mínima',async()=>{
  const {calcularPilar}=await import('../src/calculators/pilar.js');
  const {resultados:r,verificacoes:v}=calcularPilar({cargaKN:2000});
  assert.ok(r.asCalc>r.asMin);assert.equal(r.asAdotada,r.asCalc);assert.equal(r.barras20,Math.ceil(r.asCalc/3.15));assert.equal(v.secao,'OK');
  assert.equal(calcularPilar({cargaKN:5000}).verificacoes.secao,'SEÇÃO INSUFICIENTE');
  const leve=calcularPilar({}).resultados;assert.equal(leve.asAdotada,leve.asMin);
});
test('a ponte manda só as seções e devolve a resposta do motor',async()=>{
  let body;const startProcess=(_p,args)=>{const child=new EventEmitter();child.stdout=new EventEmitter();child.stderr=new EventEmitter();child.pid=1;child.kill=()=>{};
    setImmediate(()=>{body=JSON.parse(fs.readFileSync(args[args.indexOf('--request')+1],'utf8'));child.stdout.emit('data',Buffer.from('{"ok":true,"answers":[]}'));child.emit('close',0);});return child;};
  const options={appSourceDir:path.join(root,'app'),resourcesDir:'',startProcess};
  assert.deepEqual(await concreteRequest([{id:'a'}],options),{ok:true,answers:[]});assert.deepEqual(body,{cases:[{id:'a'}]});
  await assert.rejects(concreteRequest([],options),/inválidas/);await assert.rejects(concreteRequest('x',options),/inválidas/);
});
test('o MeshPy não entra no instalador nem nas dependências',()=>{
  const read=f=>fs.readFileSync(path.join(root,f),'utf8');
  assert.match(read('scripts/build-p1-windows.ps1'),/--no-deps 'structuralcodes==0\.8\.0'/);assert.match(read('scripts/build-p1-windows.ps1'),/'--exclude-module', 'meshpy'/);
  assert.doesNotMatch(read('integrations/cbim-2.1.0/compatibilizabim-core/pyproject.toml'),/meshpy|structuralcodes/i);
});
