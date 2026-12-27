'use strict';
// Abre um IFC de verdade no visualizador leve e mede tempo e memória.
// Uso: node ifcViewerSmoke.cjs [arquivo.ifc]. Com QA_ELECTRON=1, abre a janela do aplicativo em file://, como instalado.
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const root=path.join(__dirname,'../..'),artifacts=path.join(root,'test/react-qa-artifacts');
const playwright=require('../../app/node_modules/playwright');
let source=process.argv[2];
const custom=Boolean(source),inElectron=process.env.QA_ELECTRON==='1';

/** Memória somada do navegador e dos processos filhos; só no Linux. */
function memory(pid){
  if(process.platform!=='linux'||!pid)return 0;
  const rows=execFileSync('ps',['-eo','pid=,ppid=,rss=']).toString().trim().split('\n').map(r=>r.trim().split(/\s+/).map(Number));
  const family=new Set([pid]);for(let more=true;more;){more=false;for(const [p,parent] of rows)if(family.has(parent)&&!family.has(p)){family.add(p);more=true;}}
  return rows.filter(r=>family.has(r[0])).reduce((sum,r)=>sum+r[2],0)/1024;
}
async function launch(){
  if(!inElectron){
    const server=await playwright.chromium.launchServer({headless:true,args:['--no-sandbox','--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader'],executablePath:process.env.QA_CHROMIUM||undefined});
    const browser=await playwright.chromium.connect(server.wsEndpoint());
    const page=await browser.newPage({viewport:{width:1440,height:1000}});
    return {page,pid:server.process().pid,url:'http://127.0.0.1:5173/',close:async()=>{await browser.close();await server.close();}};
  }
  const home=fs.mkdtempSync(path.join(os.tmpdir(),'cbim-3d-qa-'));
  const app=await playwright._electron.launch({cwd:path.join(root,'app'),args:['--no-sandbox','--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader','--user-data-dir='+home,'.'],executablePath:require('../../app/node_modules/electron')});
  return {page:await app.firstWindow(),pid:app.process().pid,url:'',close:()=>app.close()};
}
(async()=>{
  fs.mkdirSync(artifacts,{recursive:true});
  if(!source){source=path.join(fs.mkdtempSync(path.join(os.tmpdir(),'cbim-3d-')),'predio.ifc');execFileSync(process.env.PYTHON||'python',[path.join(__dirname,'synthetic_ifc.py'),source,'3'],{stdio:'inherit'});}
  const {page,pid,url,close}=await launch();
  let peak=0;const timer=setInterval(()=>{peak=Math.max(peak,memory(pid));},500);
  try{
    page.setDefaultTimeout(15000);
    const errors=[];page.on('pageerror',e=>errors.push(e.message));
    if(url)await page.goto(url,{waitUntil:'domcontentloaded'});
    await page.locator('.studio-sidebar').getByRole('button',{name:'BIM',exact:true}).click();
    await page.getByRole('button',{name:'Ver em 3D',exact:true}).click();
    const input=page.getByLabel('Abrir IFC do computador'),alert=page.getByRole('alert'),canvas=page.locator('.cbim-viewer3d-canvas canvas');
    await input.setInputFiles({name:'nota.ifc',mimeType:'text/plain',buffer:Buffer.from('isto não é um IFC')});
    await alert.getByText('não começa como um IFC').waitFor();
    const base=memory(pid);peak=0;
    const open=async()=>{
      await input.setInputFiles(source);
      await page.getByText(/aberto em [\d,]+ s/).or(alert).first().waitFor({timeout:900000});
      if(await alert.count())throw Error(await alert.innerText());
      return page.getByText(/aberto em [\d,]+ s/).innerText();
    };
    const first=await open();
    await page.waitForTimeout(1500);
    await page.screenshot({path:path.join(artifacts,custom?'p3-visualizador-grande.png':'p3-visualizador.png')});
    console.log('Primeira abertura:',first.split('\n').pop(),'| pico',Math.round(peak),'MB (antes de abrir',Math.round(base),'MB) | agora',Math.round(memory(pid)),'MB');
    const seconds=Number(first.match(/aberto em ([\d,]+) s/)[1].replace(',','.'));
    if(process.env.QA_MAX_SECONDS)assert.ok(seconds<=Number(process.env.QA_MAX_SECONDS),`abriu em ${seconds} s`);
    if(process.env.QA_MAX_MB&&peak)assert.ok(peak<=Number(process.env.QA_MAX_MB),`usou ${Math.round(peak)} MB`);
    // Clica no meio da vista: tem de cair num elemento e trazer GUID e propriedades.
    const box=await canvas.boundingBox(),selected=page.getByRole('region',{name:'Elemento selecionado'});
    for(const [x,y] of [[.5,.5],[.45,.55],[.55,.6],[.5,.4]]){await page.mouse.click(box.x+box.width*x,box.y+box.height*y);await page.waitForTimeout(1200);if(await selected.count())break;}
    await selected.waitFor();
    const chosen=await selected.innerText();assert.match(chosen,/[0-9A-Za-z_$]{22}/);
    if(!custom)assert.match(chosen,/CBIM_Dados · Codigo\s+E-\d+/);
    console.log('Elemento clicado:',chosen.split('\n').slice(0,3).join(' | '));
    await page.getByRole('button',{name:'Ir até a seleção'}).click();
    await page.waitForTimeout(1200);
    await page.screenshot({path:path.join(artifacts,custom?'p3-visualizador-grande-selecao.png':'p3-visualizador-selecao.png')});
    await page.getByRole('button',{name:'Enquadrar tudo'}).click();
    if(!custom){
      assert.equal(await page.getByRole('group',{name:'Pavimentos'}).getByRole('checkbox').count(),4);
      const before=await canvas.screenshot();
      for(const name of ['Paredes','Lajes'])await page.getByRole('group',{name:'Tipos de elemento'}).getByRole('checkbox',{name:new RegExp('^'+name)}).uncheck();
      await page.waitForTimeout(1200);
      const without=await canvas.screenshot();assert.notDeepEqual(without,before);
      await page.screenshot({path:path.join(artifacts,'p3-visualizador-sem-paredes.png')});
      await page.getByLabel('Corte horizontal').focus();for(let i=0;i<7;i++)await page.keyboard.press('PageDown');
      await page.waitForTimeout(1200);
      const low=await canvas.screenshot();assert.notDeepEqual(low,without);
      // Uma vista vazia comprime para quase nada.
      assert.ok(low.length>8000,'o corte apagou o modelo');
      await page.screenshot({path:path.join(artifacts,'p3-visualizador-corte.png')});
    }
    const second=await open().then(async text=>{await page.waitForTimeout(300);return text;});assert.match(second,/já lido antes/);
    console.log('Segunda abertura:',second.split('\n').pop());
    assert.deepEqual(errors,[]);
    console.log('Visualizador 3D: ok'+(inElectron?' no Electron':''));
  }catch(e){await page.screenshot({path:path.join(artifacts,'p3-visualizador-falha.png')}).catch(()=>{});throw e;}
  finally{clearInterval(timer);await close();}
})().catch(e=>{console.error(e);process.exit(1);});
