'use strict';
// Percorre o pórtico a partir do IFC na tela, com a ponte do Electron e o motor de verdade.
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {chromium}=require('../../app/node_modules/playwright');
const {frameRequest}=require('../../app/electron/frameBridge.cjs');
const root=path.join(__dirname,'../..'),artifacts=path.join(root,'test/react-qa-artifacts');
(async()=>{
  fs.mkdirSync(artifacts,{recursive:true});
  const folder=fs.mkdtempSync(path.join(os.tmpdir(),'cbim-portico-qa-')),ifc=path.join(folder,'estrutura.ifc');
  execFileSync(process.env.PYTHON||'python',[path.join(root,'integrations/cbim-2.1.0/compatibilizabim-core/tests/frame_building.py'),ifc,'4'],{stdio:'inherit'});
  const browser=await chromium.launch({headless:true,args:['--no-sandbox'],executablePath:process.env.QA_CHROMIUM||undefined});
  let page;
  try{
    page=await browser.newPage({viewport:{width:1440,height:1000}});page.setDefaultTimeout(8000);
    const errors=[];page.on('pageerror',e=>errors.push(e.message));
    await page.exposeFunction('qaFrame',request=>frameRequest(request,{documentsDir:folder,appSourceDir:path.join(root,'app'),resourcesDir:'',chooseFile:async()=>ifc}));
    await page.addInitScript(()=>{globalThis.engineeringStorage={bim:{onProgress:()=>()=>{},listWorkspaces:async()=>[],frame:request=>globalThis.qaFrame(request)}};});
    await page.goto('http://127.0.0.1:5173/',{waitUntil:'domcontentloaded'});
    const open=async()=>{
      await page.locator('.studio-sidebar').getByRole('button',{name:'Estruturas',exact:true}).click();
      await page.getByRole('button',{name:'Pórtico a partir do IFC'}).click();
      await page.getByRole('button',{name:'Escolher IFC da estrutura'}).click();
      await page.getByRole('group',{name:'Vista do pórtico'}).waitFor({timeout:60000});
    };
    await open();
    const calculate=page.getByRole('button',{name:'Calcular',exact:true}),alert=page.getByRole('alert');
    assert.equal(await page.locator('.cbim-frame .support').count(),6);
    assert.equal(await page.getByLabel('fck dos pilares (MPa)').inputValue(),'30');
    for(const level of ['3,00','6,00','9,00','12,00']){
      await page.getByLabel(new RegExp('^Permanente em .*'+level+' m')).fill('4,5');
      await page.getByLabel(new RegExp('^Variável em .*'+level+' m')).fill('2');
      await page.getByLabel(new RegExp('^Horizontal X em .*'+level+' m')).fill('15');
    }
    // Nada calcula antes de a pessoa confirmar apoios, cargas e nome.
    await calculate.click();await alert.getByText('Confira os apoios').waitFor({timeout:60000});
    await page.getByLabel('Conferi os apoios').check();await calculate.click();await alert.getByText('Confira as cargas').waitFor({timeout:60000});
    await page.getByLabel(/Conferi as cargas/).check();await calculate.click();await alert.getByText('quem conferiu').waitFor({timeout:60000});
    await page.getByLabel('Quem conferiu').fill('Engenheira de teste');await calculate.click();
    const result=page.getByRole('region',{name:'Resultado do pórtico'});
    await result.getByText(/Segunda conta: o pórtico do próprio programa chegou aos mesmos deslocamentos em 4 combinações/).waitFor({timeout:60000});
    // Peso próprio + laje, à mão: 4 × (6 × 0,08 × 3 + 2,4 + 0,192) × 25 + 4 × 40 × 6,5.
    const total=(4*(6*.08*3+2.4+.192)*25+4*40*6.5).toLocaleString('pt-BR',{minimumFractionDigits:2});
    const service=result.getByRole('row',{name:/^Serviço/}).first();
    assert.ok((await service.innerText()).includes('60,00 / 0,00 / -'+total),await service.innerText());
    assert.ok((await service.innerText()).includes('-60,00 / 0,00 / '+total));
    await page.screenshot({path:path.join(artifacts,'p3-portico.png'),fullPage:true});
    // Mudar um apoio derruba a confirmação e tira o resultado da tela.
    await page.getByLabel('Apoio em N1',{exact:true}).selectOption('pinned');
    assert.equal(await page.getByLabel('Conferi os apoios').isChecked(),false);assert.equal(await result.count(),0);
    // Reabrir o mesmo arquivo traz as cargas, sem a confirmação.
    await page.reload();await open();
    assert.equal(await page.getByLabel(/^Permanente em .*3,00 m/).inputValue(),'4,5');
    assert.equal(await page.getByLabel(/Conferi as cargas/).isChecked(),false);
    assert.deepEqual(errors,[]);
    console.log('Pórtico a partir do IFC: ok');
  }catch(e){await page?.screenshot({path:path.join(artifacts,'p3-portico-falha.png'),fullPage:true}).catch(()=>{});throw e;}
  finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
