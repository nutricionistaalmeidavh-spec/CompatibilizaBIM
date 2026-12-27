'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {spawn}=require('node:child_process');
const {validateHydraulicsRequest,hydraulicsRequest}=require('../app/electron/hydraulicsBridge.cjs');

const NETWORK={points:Object.fromEntries([['P1',0,0,'end'],['P2',5,0,'joint'],['P3',9,0,'end'],['P4',5,4,'end'],['P5',20,0,'end'],['P6',25,0,'end']].map(([id,x,y,kind])=>[id,{id,x,y,z:0,kind}])),
  stretches:Object.fromEntries([['T1','P1','P2',32],['T2','P2','P3',25],['T3','P2','P4',null],['T4','P5','P6',25]].map(([id,a,b,d])=>[id,{id,a,b,length_m:5,nominal_mm:d,path:[a,b].map(n=>({P1:[0,0],P2:[5,0],P3:[9,0],P4:[5,4],P5:[20,0],P6:[25,0]})[n])}]))};

test('só ficam na lista os pontos ligados à alimentação, e o pedido sai em unidades do motor',async()=>{
  const {initialHydraulics,listedPoints,hydraulicRequest,networkShape}=await import('../src/bim/hydraulics.js');
  const state={...initialHydraulics(),origin:'P1'};
  assert.deepEqual(listedPoints(NETWORK,state).map(p=>p.id),['P3','P4']);
  assert.deepEqual(listedPoints(NETWORK,{...state,excluded:['T3']}).map(p=>p.id),['P3']);
  assert.match(hydraulicRequest('cold_water',{...state,origin:''}).error,/por onde a água chega/);
  assert.match(hydraulicRequest('cold_water',state).error,/pelo menos um ponto/);
  state.fixtures={P3:{kind:'shower',quantity:'2',height:'2,10'},P4:{kind:'',quantity:'1',height:''}};
  assert.match(hydraulicRequest('cold_water',state).error,/nível da água/);
  state.level='6,5';state.diameters={T3:'25'};
  const {value}=hydraulicRequest('cold_water',state);
  assert.deepEqual(value.fixtures,[{point:'P3',kind:'shower',quantity:2,elevation_m:2.1}]);
  assert.deepEqual([value.source.water_level_m,value.diameters_mm,value.max_velocity_ms],[6.5,{T3:25},3]);
  assert.match(hydraulicRequest('cold_water',{...state,fixtures:{P3:{kind:'shower',quantity:'1,5'}}}).error,/inteiro/);
  assert.match(hydraulicRequest('cold_water',{...state,diameters:{T3:'-2'}}).error,/maior que zero/);
  const sewer=hydraulicRequest('sanitary',{...state,slope:'1,5',slopes:{T1:'2'},fixtures:{P3:{kind:'toilet',quantity:'1',height:'9'}}}).value;
  assert.deepEqual([sewer.default_slope,sewer.slopes,sewer.fixtures[0].elevation_m],[.015,{T1:.02},undefined]);
  // O cálculo salvo volta com os mesmos valores.
  assert.deepEqual(hydraulicRequest('cold_water',initialHydraulics({request:value})).value,value);
  assert.equal(networkShape(NETWORK).stretches.find(s=>s.id==='T3').missing,true);
});

test('a ponte só aceita operações conhecidas em projetos da pasta do programa',async()=>{
  const documentsDir=fs.mkdtempSync(path.join(os.tmpdir(),'cbim-agua-'));
  try{
    const workspace=path.join(documentsDir,'Engenharia360','CBIM','jobs','job-1','studio-workspace');
    fs.mkdirSync(path.join(workspace,'reports'),{recursive:true});fs.writeFileSync(path.join(workspace,'workspace.json'),'{}');
    for(const bad of [null,{workspace,action:'apagar',system:'sanitary'},{workspace,action:'network',system:'gas'},{workspace,action:'calculate',system:'sanitary'},{action:'network',system:'sanitary'}])
      assert.throws(()=>validateHydraulicsRequest(bad));
    const options={documentsDir,appSourceDir:path.join(__dirname,'..','app'),resourcesDir:''};
    await assert.rejects(hydraulicsRequest({workspace:documentsDir,action:'network',system:'sanitary'},options),/Workspace CBIM/);
    const pdf=path.join(workspace,'reports','memoria-sanitary.pdf');fs.writeFileSync(pdf,'%PDF');
    const outside=path.join(documentsDir,'fora.pdf');fs.writeFileSync(outside,'%PDF');
    const engine=answer=>(program,args,settings)=>{
      const request=JSON.parse(fs.readFileSync(args[args.indexOf('--request')+1],'utf8'));
      assert.equal(args[args.indexOf('--workspace')+1],fs.realpathSync(workspace));
      return spawn(process.execPath,['-e','console.log(process.argv[1])',JSON.stringify({...answer,request})],{stdio:settings.stdio});
    };
    const opened=[];
    const ask=answer=>hydraulicsRequest({workspace,action:'memory',system:'sanitary',request:{outlet:'P1'}},{...options,startProcess:engine(answer),openPath:async file=>{opened.push(file);return '';}});
    const done=await ask({ok:true,pdf});
    assert.deepEqual([done.request.request.outlet,done.openError,opened],['P1',null,[fs.realpathSync(pdf)]]);
    await assert.rejects(ask({ok:true,pdf:outside}),/fora do projeto/);
    const refused=await ask({ok:false,error:'Há trechos sem bitola',items:['T2']});
    assert.deepEqual([refused.ok,refused.items],[false,['T2']]);
    await assert.rejects(hydraulicsRequest({workspace,action:'network',system:'sanitary'},{...options,startProcess:(p,a,s)=>spawn(process.execPath,['-e','console.error("sem memória");process.exit(3)'],{stdio:s.stdio})}),/sem memória/);
  }finally{fs.rmSync(documentsDir,{recursive:true,force:true});}
});
