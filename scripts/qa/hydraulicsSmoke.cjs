'use strict';
// Percorre o cálculo de água e de esgoto na tela, com a ponte do Electron e o motor de verdade.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {execFileSync}=require('node:child_process');
const {chromium}=require('../../app/node_modules/playwright');
const {hydraulicsRequest}=require('../../app/electron/hydraulicsBridge.cjs');
const {listCbimWorkspaces}=require('../../app/electron/studioWindow.cjs');
const root=path.join(__dirname,'../..'),artifacts=path.join(root,'test/react-qa-artifacts');
(async()=>{
  fs.mkdirSync(artifacts,{recursive:true});
  const documentsDir=fs.mkdtempSync(path.join(os.tmpdir(),'cbim-agua-qa-'));
  const core=path.join(root,'integrations/cbim-2.1.0');
  execFileSync(process.env.PYTHON||'python',[path.join(__dirname,'hydraulics_project.py'),path.join(documentsDir,'Engenharia360/CBIM/jobs/job-qa')],
    {env:{...process.env,PYTHONPATH:[path.join(core,'compatibilizabim-core/src'),path.join(core,'cbim-sdk/python/src')].join(path.delimiter)},stdio:'inherit'});
  const browser=await chromium.launch({headless:true,args:['--no-sandbox'],executablePath:process.env.QA_CHROMIUM||undefined});
  try{
    const page=await browser.newPage({viewport:{width:1440,height:1000}});
    page.setDefaultTimeout(8000);
    const errors=[],opened=[];page.on('pageerror',e=>errors.push(e.message));
    await page.exposeFunction('qaHydraulics',request=>hydraulicsRequest(request,{documentsDir,appSourceDir:path.join(root,'app'),resourcesDir:'',openPath:async file=>{opened.push(file);return '';}}));
    await page.exposeFunction('qaWorkspaces',()=>listCbimWorkspaces(documentsDir));
    await page.addInitScript(()=>{globalThis.engineeringStorage={bim:{onProgress:()=>()=>{},listWorkspaces:()=>globalThis.qaWorkspaces(),hydraulics:request=>globalThis.qaHydraulics(request)}};});
    await page.goto('http://127.0.0.1:5173/',{waitUntil:'domcontentloaded'});
    await page.locator('.studio-sidebar').getByRole('button',{name:'BIM',exact:true}).click();
    await page.getByRole('button',{name:'Água e esgoto',exact:true}).click();
    await page.getByLabel('Projeto convertido').selectOption({index:1});
    await page.getByRole('button',{name:'Abrir a rede'}).click();
    const plan=page.getByRole('group',{name:'Planta da rede'});
    await plan.waitFor({timeout:60000});
    const calculate=page.getByRole('button',{name:'Calcular',exact:true}),alert=page.getByRole('alert');
    await calculate.click();
    await alert.getByText('Escolha na planta o ponto por onde a água chega.').waitFor();
    // Origem à esquerda; as outras pontas recebem aparelho.
    const place=async type=>page.locator('.cbim-network .point').evaluateAll((all,which)=>all.map(g=>({name:g.getAttribute('aria-label'),x:Number(g.querySelector('circle').getAttribute('cx')),y:Number(g.querySelector('circle').getAttribute('cy'))}))
      .sort((a,b)=>which==='left'?a.x-b.x:b.x-a.x)[0].name,type);
    await plan.getByRole('button',{name:await place('left')}).click();
    await page.getByRole('button',{name:'A água chega por aqui'}).click();
    const fixtures=page.locator('.cbim-setup-table').first().locator('select');
    assert.equal(await fixtures.count(),2);
    await fixtures.nth(0).selectOption({label:'Chuveiro ou ducha'});await fixtures.nth(1).selectOption({label:'Pia de cozinha'});
    await page.getByLabel('Cota do nível da água (m)').fill('5,5');
    await calculate.click();
    // O ramal desenhado sem bitola trava a conta e leva a pessoa até ele.
    await alert.getByText(/sem bitola no caminho da água/).waitFor({timeout:60000});
    await page.screenshot({path:path.join(artifacts,'p2-agua-sem-bitola.png'),fullPage:true});
    await alert.getByRole('button',{name:/^T\d+$/}).click();
    await page.getByLabel('Bitola nominal (mm)').fill('25');
    await calculate.click();
    const result=page.getByRole('region',{name:'Resultado do cálculo'});
    await result.getByText(/Menor folga em P\d+/).waitFor({timeout:60000});
    await result.getByText('pessoa, no cálculo').first().waitFor();
    await page.screenshot({path:path.join(artifacts,'p2-agua-resultado.png'),fullPage:true});
    await page.getByRole('button',{name:'Gerar memória em PDF'}).click();
    await page.getByText(/Memória salva em .*memoria-cold_water\.pdf/).waitFor({timeout:60000});
    assert.equal(fs.readFileSync(opened[0]).subarray(0,4).toString(),'%PDF');
    // Reabrir traz o último cálculo do mesmo modelo.
    await page.getByRole('button',{name:'Abrir a rede'}).click();
    await result.getByText(/Menor folga em P\d+/).waitFor({timeout:60000});
    assert.equal(await page.getByLabel('Cota do nível da água (m)').inputValue(),'5,5');
    await page.getByLabel('Sistema').selectOption({label:'Esgoto'});
    await page.getByRole('button',{name:'Abrir a rede'}).click();
    await plan.waitFor({timeout:60000});
    await plan.getByRole('button',{name:await place('right')}).click();
    await page.getByRole('button',{name:'O esgoto sai por aqui'}).click();
    await page.locator('.cbim-setup-table').first().locator('select').first().selectOption({label:'Bacia sanitária'});
    await calculate.click();
    await result.getByText('Soma na saída: 6 unidades de Hunter.').waitFor({timeout:60000});
    await result.getByText('texto do desenho').first().waitFor();
    await page.screenshot({path:path.join(artifacts,'p2-esgoto-resultado.png'),fullPage:true});
    assert.deepEqual(errors,[]);
    console.log('Água e esgoto na tela, com o motor real: ok');
  }finally{await browser.close();fs.rmSync(documentsDir,{recursive:true,force:true});}
})().catch(error=>{console.error(error);process.exit(1);});
