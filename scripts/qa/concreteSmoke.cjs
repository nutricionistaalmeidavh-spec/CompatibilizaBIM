'use strict';
// Todas as calculadoras de concreto na tela, com a segunda conta feita pelo motor de verdade.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('../../app/node_modules/playwright');
const {concreteRequest}=require('../../app/electron/concreteBridge.cjs');
const root=path.join(__dirname,'../..'),artifacts=path.join(root,'test/react-qa-artifacts');
(async()=>{
  fs.mkdirSync(artifacts,{recursive:true});
  const {CALCULADORAS}=await import('../../app/src/calculatorCatalog.js'),{CALCULADORAS_COM_SEGUNDA_CONTA}=await import('../../src/validation/concreteSecondOpinion.js');
  const browser=await chromium.launch({headless:true,args:['--no-sandbox'],executablePath:process.env.QA_CHROMIUM||undefined});
  let page;
  try{
    page=await browser.newPage({viewport:{width:1440,height:1000}});page.setDefaultTimeout(8000);
    const errors=[];page.on('pageerror',e=>errors.push(e.message));
    await page.exposeFunction('qaConcrete',cases=>concreteRequest(cases,{appSourceDir:path.join(root,'app'),resourcesDir:''}));
    await page.addInitScript(()=>{globalThis.engineeringStorage={bim:{onProgress:()=>()=>{},listWorkspaces:async()=>[]},math:{concrete:cases=>globalThis.qaConcrete(cases)}};});
    await page.goto('http://127.0.0.1:5173/',{waitUntil:'domcontentloaded'});
    await page.locator('.studio-sidebar').getByRole('button',{name:'Cálculos',exact:true}).click();
    const second=page.getByRole('region',{name:'Segunda conta'}),search=page.getByLabel('Encontrar calculadora');
    const calculate=async(id,values={})=>{
      await search.fill(CALCULADORAS[id].label);
      await page.getByRole('button',{name:CALCULADORAS[id].label,exact:true}).click();
      for(const [label,value] of Object.entries(values))await page.locator('form.cbim-react-panel label').filter({hasText:label}).locator('input').fill(value);
      await page.getByRole('button',{name:'Calcular e validar'}).click();
    };
    for(const id of CALCULADORAS_COM_SEGUNDA_CONTA){
      await calculate(id);await second.locator('tbody tr').first().waitFor({timeout:30000});
      for(const row of await second.locator('tbody tr').all()){const text=(await row.innerText()).replace(/\s+/g,' ');console.log(id+':',text);assert.match(await row.getAttribute('class'),/agree|watch/,text);}
      if(id==='vigaFlexao')await second.screenshot({path:path.join(artifacts,'p3-segunda-conta.png')});
    }
    // Pilar com muita carga: as contas divergem e a tela avisa.
    await calculate('pilar',{'Carga (kN)':'2000'});await second.getByRole('alert').getByText('As duas contas divergem').waitFor({timeout:30000});
    await calculate('curvaIdf');await page.getByRole('region',{name:'Resultado de cálculo'}).waitFor();assert.equal(await second.count(),0);
    assert.deepEqual(errors,[]);
    console.log('Segunda conta de concreto: ok');
  }catch(e){await page?.screenshot({path:path.join(artifacts,'p3-segunda-conta-falha.png'),fullPage:true}).catch(()=>{});throw e;}
  finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
