'use strict';
// Percorre na tela a trava de escala: conversão parada, medida informada, resultado com o que ficou de fora.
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
          globalThis.qaRequests.push(input.scaleConfirmation||null);
          if(!input.scaleConfirmation)return {outputDir:'/tmp/x',scalePending:{status:'suspect',scale_to_m:.001,extent_m:6.38,
            reasons:['Os textos teriam 2 mm de altura em tamanho real.'],
            references:[{entity_id:'c1',layer:'COTA',text:'5,00',drawing_units:200,suggested_real_m:5}]}};
          return {ifcName:'rede.ifc',ifcBase64:null,tooLarge:true,outputDir:'/tmp/x',report:{ifc_sanity_passed:true,ifcopenshell_valid:true,import_coverage:1,
            relevant_elements:20,human_reviewed_count:0,human_reviewed_rate:0,recognition_rate:.8,eligible_source_entities:25,pipe_length_m:100,
            pipe_length_without_diameter_m:19.5,candidate_by_layer:{'H-AQ-TB':5},rejected_by_layer:{},pipes_without_diameter_by_layer:{'H-AF-TB':2}}};
        }}};
    });
    await page.goto('http://127.0.0.1:5173/',{waitUntil:'domcontentloaded'});
    await page.locator('.studio-sidebar').getByRole('button',{name:'BIM',exact:true}).click();
    await page.getByRole('button',{name:'+ Estudo'}).click();
    await page.locator('form input[name="name"]').fill('Escala QA');
    await page.getByRole('button',{name:'Criar estudo'}).click();
    await page.getByLabel('Converter CAD (DWG / DXF)').setInputFiles({name:'rede.dwg',mimeType:'application/acad',buffer:Buffer.from('AC1032')});
    const panel=page.getByRole('form',{name:'Confirmar medida do desenho'});
    await panel.getByRole('heading',{name:'Confirme uma medida de rede.dwg'}).waitFor();
    const submit=panel.getByRole('button',{name:'Confirmar medida e converter'});
    assert.equal(await submit.isDisabled(),true);
    await panel.getByRole('button',{name:/Cota .5,00/}).click();
    assert.equal(await panel.getByLabel('Medida real (metros)').inputValue(),'5');
    await panel.getByText(/multiplicado por 25/).waitFor();
    assert.equal(await submit.isDisabled(),true,'Falta o nome de quem conferiu');
    await panel.getByLabel('Quem conferiu').fill('Victor');
    await page.screenshot({path:path.join(artifacts,'p0-confirmar-medida.png'),fullPage:true});
    await submit.click();
    await page.getByRole('heading',{name:'O que foi convertido e o que ficou de fora'}).waitFor();
    await page.getByText('Conferidos por uma pessoa: 0 (0%)').waitFor();
    await page.getByText('Podem ser peças, mas faltou evidência para criar: 5').click();
    await page.getByText('H-AQ-TB: 5').waitFor();
    assert.equal(await panel.count(),0);
    assert.deepEqual(await page.evaluate(()=>globalThis.qaRequests),[null,{drawingUnits:200,realM:5,confirmedBy:'Victor'}]);
    await page.screenshot({path:path.join(artifacts,'p0-resultado-da-conversao.png'),fullPage:true});
    assert.deepEqual(errors,[]);
    console.log('Trava de escala na tela: ok');
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exit(1);});
