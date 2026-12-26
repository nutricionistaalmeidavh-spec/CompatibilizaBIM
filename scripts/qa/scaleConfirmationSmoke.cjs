'use strict';
// Percorre na tela a conferência do desenho: medida, camadas, pavimentos, resultado e nova conversão.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('../../app/node_modules/playwright');
const artifacts=path.join(__dirname,'../../test/react-qa-artifacts');
(async()=>{
  fs.mkdirSync(artifacts,{recursive:true});
  const browser=await chromium.launch({headless:true,args:['--no-sandbox'],executablePath:process.env.QA_CHROMIUM||undefined});
  try{
    const page=await browser.newPage({viewport:{width:1440,height:1000}});
    const errors=[];page.on('pageerror',e=>errors.push(e.message));
    // O motor desktop é simulado aqui; o contrato dele é coberto por p0CbimRunner.test.cjs.
    await page.addInitScript(()=>{
      globalThis.qaRequests=[];
      globalThis.engineeringStorage={bim:{
        listWorkspaces:async()=>[],onProgress:()=>()=>{},
        convertDwgBase64:async input=>{
          globalThis.qaRequests.push(input.scaleConfirmation?{scale:input.scaleConfirmation,setup:input.drawingSetup}:null);
          if(!input.scaleConfirmation)return {outputDir:'/tmp/x',scalePending:{status:'suspect',scale_to_m:.001,extent_m:6.38,
            reasons:['Os textos teriam 2 mm de altura em tamanho real.'],
            references:[{entity_id:'c1',layer:'COTA',text:'5,00',drawing_units:200,suggested_real_m:5}]},
            survey:{offices:['Escritório B'],preview:[[0,0,80,0],[80,0,80,60],[300,0,380,0],[380,0,380,60]],
              areas:[{id:'area-1',title:'PLANTA BAIXA TÉRREO',area:[0,-10,90,70],entities:90,looks_like_plan:true},{id:'area-2',title:'PLANTA BAIXA 1º PAVIMENTO',area:[300,-10,390,70],entities:80,looks_like_plan:true}],
              layers:[{name:'HID-TUBO-01',lines:12,length_m:40,blocks:3,texts:0,others:0,samples:['PECA-7'],current:null,suggested:'cold_water',origin:'office',reason:'Confirmada antes no padrão Escritório B'},
                {name:'MARROM',lines:9,length_m:22,blocks:0,texts:0,others:0,samples:[],current:null,suggested:null,origin:'none',reason:''},
                {name:'PAREDE',lines:50,length_m:120,blocks:0,texts:0,others:0,samples:[],current:'wall',suggested:'wall',origin:'program',reason:'Nome que o programa já conhece'}]}};
          return {ifcName:'rede.ifc',ifcBase64:null,tooLarge:true,outputDir:'/tmp/x',report:{ifc_sanity_passed:true,ifcopenshell_valid:true,import_coverage:1,
            relevant_elements:20,human_reviewed_count:0,human_reviewed_rate:0,recognition_rate:.8,eligible_source_entities:25,pipe_length_m:100,
            pipe_length_without_diameter_m:19.5,requirements:{source:'x',title:'Cliente',error:null,results:[{name:'Tubos com bitola',applicable:9,passed:7,status:'failed',failure_count:2,failures:[{global_id:'g',name:'Tubo 7',ifc_class:'IfcPipeSegment',reason:'A propriedade pedida não foi informada'}]}]},candidate_by_layer:{'H-AQ-TB':5},rejected_by_layer:{},networks:[{system:'cold_water',name:'Água fria',pipe_length_m:80,main_length_m:80,pieces:1,breaks:[],break_count:0},{system:'sanitary',name:'Esgoto sanitário',pipe_length_m:100,main_length_m:94.6,pieces:2,break_count:1,breaks:[{x:12.5,y:3,reason:'gap',gap_m:.16,length_m:5.4,pipe_ids:['p']}]}],pipes_without_diameter_by_layer:{'H-AF-TB':2}}};
        }}};
    });
    await page.goto('http://127.0.0.1:5173/',{waitUntil:'domcontentloaded'});
    await page.locator('.studio-sidebar').getByRole('button',{name:'BIM',exact:true}).click();
    await page.getByRole('button',{name:'+ Estudo'}).click();
    await page.locator('form input[name="name"]').fill('Escala QA');
    await page.getByRole('button',{name:'Criar estudo'}).click();
    await page.getByLabel('Converter CAD (DWG / DXF)').setInputFiles({name:'rede.dwg',mimeType:'application/acad',buffer:Buffer.from('AC1032')});
    const panel=page.getByRole('form',{name:'Conferir o desenho'});
    await panel.getByRole('heading',{name:'Confira rede.dwg antes de converter'}).waitFor();
    const submit=panel.getByRole('button',{name:'Confirmar e converter'});
    assert.equal(await submit.isDisabled(),true);
    await panel.getByRole('button',{name:/Cota .5,00/}).click();
    assert.equal(await panel.getByLabel('Medida real (metros)').inputValue(),'5');
    await panel.getByText(/multiplicado por 25/).waitFor();
    assert.equal(await submit.isDisabled(),true,'Falta o nome de quem conferiu');
    await panel.getByLabel('Quem conferiu').fill('Victor');
    assert.equal(await submit.isDisabled(),true,'Faltam as cotas dos pavimentos');
    await panel.getByText('Informe a cota do piso de TÉRREO, em metros.').waitFor();
    assert.equal(await panel.getByLabel('Uso da camada HID-TUBO-01').inputValue(),'cold_water');
    await panel.getByLabel('Uso da camada MARROM').selectOption({label:'Esgoto'});
    const elevations=panel.getByLabel('Cota do piso (m)');
    await elevations.nth(0).fill('0');await elevations.nth(1).fill('3,10');
    await panel.getByText(/Sem ponto comum em TÉRREO, 1º PAVIMENTO/).waitFor();
    for(const [index,x] of [[0,'0'],[1,'300']]){await panel.getByLabel('Ponto comum x').nth(index).fill(x);await panel.getByLabel('Ponto comum y').nth(index).fill('0');}
    await panel.getByLabel('Água fria',{exact:true}).fill('PVC soldável');
    await page.screenshot({path:path.join(artifacts,'p1-conferir-desenho.png'),fullPage:true});
    await submit.click();
    await page.getByRole('heading',{name:'O que foi convertido e o que ficou de fora'}).waitFor();
    await page.getByText('Conferidos por uma pessoa: 0 (0%)').waitFor();
    await page.getByText('Podem ser peças, mas faltou evidência para criar: 5').click();
    await page.getByText('H-AQ-TB: 5').waitFor();
    await page.getByText('Água fria: uma rede só, com 80 m').waitFor();
    await page.getByText('Esgoto sanitário: 1 trecho solto (5,4 m de 100 m)').click();
    await page.getByText('x 12,5 · y 3: 5,4 m, vão no desenho de 16 cm').waitFor();
    assert.equal(await panel.count(),0);
    assert.deepEqual(await page.evaluate(()=>globalThis.qaRequests),[null,{scale:{drawingUnits:200,realM:5,confirmedBy:'Victor'},setup:{confirmedBy:'Victor',office:'Escritório B',
      layers:{'HID-TUBO-01':'cold_water',MARROM:'sanitary'},storeys:[
        {name:'TÉRREO',elevationM:0,heightM:2.8,area:[0,-10,90,70],commonPoint:[0,0]},{name:'1º PAVIMENTO',elevationM:3.1,heightM:2.8,area:[300,-10,390,70],commonPoint:[300,0]}],materials:{cold_water:'PVC soldável'}}}]);
    await page.getByText('Tubos com bitola: 2 de 9 não atendem').click();
    await page.getByText('Tubo 7: A propriedade pedida não foi informada').waitFor();
    await page.screenshot({path:path.join(artifacts,'p0-resultado-da-conversao.png'),fullPage:true});
    // Mudar uma camada reabre a mesma conferência já preenchida.
    await page.getByRole('button',{name:'Mudar camadas ou pavimentos e converter de novo'}).click();
    assert.equal(await panel.getByLabel('Uso da camada MARROM').inputValue(),'sanitary');
    await panel.getByLabel('Uso da camada MARROM').selectOption({label:'Água pluvial'});
    await submit.click();
    await page.getByRole('heading',{name:'O que foi convertido e o que ficou de fora'}).waitFor();
    assert.equal(await page.evaluate(()=>globalThis.qaRequests.at(-1).setup.layers.MARROM),'rainwater');
    assert.deepEqual(errors,[]);
    console.log('Conferência do desenho na tela: ok');
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exit(1);});
