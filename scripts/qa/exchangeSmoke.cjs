'use strict';
// Percorre "Revit e Navisworks" na tela, com a ponte do Electron e o motor de verdade.
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {chromium}=require('../../app/node_modules/playwright');
const {exchangeRequest}=require('../../app/electron/exchangeBridge.cjs');
const root=path.join(__dirname,'../..'),artifacts=path.join(root,'test/react-qa-artifacts');
(async()=>{
  fs.mkdirSync(artifacts,{recursive:true});
  const folder=fs.mkdtempSync(path.join(os.tmpdir(),'cbim-troca-qa-')),ifc=path.join(folder,'estrutura.ifc'),output=path.join(folder,'copia.ifc');
  execFileSync(process.env.PYTHON||'python',[path.join(root,'integrations/cbim-2.1.0/compatibilizabim-core/tests/frame_building.py'),ifc,'2'],{stdio:'inherit'});
  const before=fs.readFileSync(ifc);
  const browser=await chromium.launch({headless:true,args:['--no-sandbox'],executablePath:process.env.QA_CHROMIUM||undefined});
  let page;
  try{
    page=await browser.newPage({viewport:{width:1440,height:1000}});page.setDefaultTimeout(8000);
    const errors=[];page.on('pageerror',e=>errors.push(e.message));
    await page.exposeFunction('qaExchange',request=>exchangeRequest(request,{appSourceDir:path.join(root,'app'),resourcesDir:'',chooseFile:async()=>ifc,chooseOutput:async()=>output}));
    await page.addInitScript(()=>{globalThis.engineeringStorage={bim:{onProgress:()=>()=>{},listWorkspaces:async()=>[],exchange:request=>globalThis.qaExchange(request)}};});
    await page.goto('http://127.0.0.1:5173/',{waitUntil:'domcontentloaded'});
    await page.locator('.studio-sidebar').getByRole('button',{name:'BIM',exact:false}).first().click();
    await page.getByRole('button',{name:'Revit e Navisworks'}).click();
    await page.getByRole('button',{name:'Escolher IFC',exact:true}).click();
    const checks=page.getByRole('table',{name:'Conferência do IFC'});
    await checks.getByRole('row',{name:/^Posição no mapa/}).waitFor({timeout:60000});
    assert.match(await checks.getByRole('row',{name:/^Posição no mapa/}).innerText(),/Conferir/);
    const save=page.getByRole('button',{name:'Gravar cópia'}),alert=page.getByRole('alert');
    await save.click();await alert.getByText('Escolha o fuso').waitFor();
    await page.getByLabel('Fuso do levantamento').selectOption('EPSG:31983');
    // Projeto girado 30°. O segundo canto fica a 30 m no X do projeto, com o milímetro da topografia arredondado.
    const fill=async(name,x,y,e,n)=>{for(const [label,v] of [['X no projeto (m)',x],['Y no projeto (m)',y],['E no mapa (m)',e],['N no mapa (m)',n]])await page.getByLabel(label+', '+name).fill(v);};
    await fill('ponto 1','0','0','208188.493','7655620.949');
    await fill('ponto 2','3000','0','208214,474','7655635,949');
    await save.click();await alert.getByText('centímetros').waitFor({timeout:60000});
    assert.equal(fs.existsSync(output),false);
    await fill('ponto 2','30','0','208214,474','7655635,949');
    await page.getByLabel('Altitude do nível zero (m)').fill('546,8');
    await save.click();
    const result=page.getByRole('region',{name:'Cópia gravada'});
    await result.getByText(/E 208\.188,493 m, N 7\.655\.620,949 m, altitude 546,80 m, ângulo 29,999\d/).waitFor({timeout:60000});
    await result.getByText(/Latitude -21,177500, longitude -47,810300/).waitFor();
    assert.match(await result.getByRole('row',{name:/^Posição no mapa/}).innerText(),/Certo/);
    assert.ok(before.equals(fs.readFileSync(ifc)));assert.match(fs.readFileSync(output,'latin1'),/IFCMAPCONVERSION/);
    await page.screenshot({path:path.join(artifacts,'p3-troca.png'),fullPage:true});
    assert.deepEqual(errors,[]);
    console.log('Revit e Navisworks: ok');
  }catch(e){await page?.screenshot({path:path.join(artifacts,'p3-troca-falha.png'),fullPage:true}).catch(()=>{});throw e;}
  finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
