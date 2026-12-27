const { app, BrowserWindow, ipcMain: nativeIpc, shell, dialog } = require('electron');
const fs = require('node:fs'); const path = require('node:path'); const { spawn } = require('node:child_process');
const { convertDwg, cancelConversion } = require('./cbimRunner.cjs');
const { openStudioWindow, returnToMainWindow, studioWorkspaceForViewer, studioViewerTokenForWindow, listCbimWorkspaces, stopAllStudios } = require('./studioWindow.cjs');
const {cbimIfcGuid, resolveStudioIfcSource} = require('./studioIfc.cjs');
const { createCbimApplication } = require('./cbimApplication.cjs');
const { p2Request } = require('./p2Bridge.cjs');
const { hydraulicsRequest, stopHydraulics } = require('./hydraulicsBridge.cjs');
const { frameRequest } = require('./frameBridge.cjs');
const { exchangeRequest } = require('./exchangeBridge.cjs');
const { concreteRequest } = require('./concreteBridge.cjs');
const { createJobQueue } = require('./cbimJobQueue.cjs');
const cbimConversionQueue = createJobQueue((context,signal) => convertDwg({...context,signal}));
const cbimApplication = createCbimApplication({
  convertDwg: async context => {
    const job=cbimConversionQueue.enqueue(context);
    context.onProgress({jobId:job.id,stage:'Conversão na fila'});
    return job.promise;
  },
  cancelConversion,
  listWorkspaces: listCbimWorkspaces,
  openStudio: openStudioWindow
});
// Alguns computadores sem driver gráfico compatível encerram o renderer ao iniciar.
// O Engenharia 360 continua funcional offline sem aceleração de hardware.
const {moduleDirectory,monitor}=require('./processControl.cjs');
const activeBimProcesses=new Map();
const { atomicSaveSqlite, readSqliteFile } = require('./databaseStore.cjs');
const {saveStreamingArchive,inspectCompleteArchive,restoreCompleteArchive}=require('./engineeringArchive.cjs');
const databasePath = () => { const root = path.join(app.getPath('documents'), 'Engenharia360'); fs.mkdirSync(root, { recursive: true }); return path.join(root, 'engenharia360.sqlite'); };
const {guardedIpc,validateSources}=require('./ipcPolicy.cjs');
let mainWindow;
const dev=app.isPackaged ? undefined : process.env.VITE_DEV_SERVER_URL;
if(dev && dev!=='http://127.0.0.1:5173')throw Error('Servidor de desenvolvimento inválido.');
const home=dev ? new URL(dev) : require('node:url').pathToFileURL(path.join(__dirname,'..','dist','index.html'));
const ipcMain=guardedIpc(nativeIpc,()=>mainWindow,home,studioWorkspaceForViewer);
for(const method of ['put','read']){
  ipcMain.on('ifc:'+method,(event,value)=>{
    const store=require('./ifcStore.cjs').ifcStore(path.dirname(databasePath()));
    event.returnValue=store[method](value);
  });
}
ipcMain.on('engineering-db:load-sync', (event) => {
  try { const file = databasePath(); event.returnValue = fs.existsSync(file) ? readSqliteFile(file).toString('base64') : null; }
  catch (error) { event.returnValue = { ok: false, error: String(error.message || error) }; }
});
ipcMain.on('engineering-db:save-sync', (event, base64) => {
  try { atomicSaveSqlite(databasePath(), base64); event.returnValue = true; }
  catch (error) { event.returnValue = { ok: false, error: String(error.message || error) }; }
});
ipcMain.handle('engineering-db:path', () => databasePath());
ipcMain.handle('app:third-party-notices', async () => {
  const file = path.join(process.resourcesPath || '', 'licencas', 'AVISOS-DE-TERCEIROS.txt');
  if (!fs.existsSync(file)) throw Error('Os avisos de licença vêm com o programa instalado.');
  const problem = await shell.openPath(file);
  if (problem) throw Error('Não consegui abrir ' + file);
});

ipcMain.handle('engineering-backup:save',async()=>{
 const choice=await dialog.showSaveDialog({title:'Exportar obra completa (SQLite + arquivos BIM/IFC/DWG)',defaultPath:path.join(app.getPath('documents'),'CompatibilizaBIM-completo-'+new Date().toISOString().slice(0,10)+'.cbim.gz'),filters:[{name:'Backup completo CompatibilizaBIM',extensions:['gz']}]});
 if(choice.canceled||!choice.filePath)return {canceled:true};
 if(activeBimProcesses.size||cbimConversionQueue.snapshot().some(j=>!j.finishedAt))
   throw Error('Aguarde o processamento BIM antes de exportar o backup.');
 return saveStreamingArchive(app.getPath('documents'),choice.filePath);
});
let selectedBackup=null;
ipcMain.handle('engineering-backup:preview',async()=>{
 const choice=await dialog.showOpenDialog({title:'Selecionar backup completo',properties:['openFile'],filters:[{name:'Backup completo CompatibilizaBIM',extensions:['gz']}]});
 if(choice.canceled||!choice.filePaths?.length)return {canceled:true};
 const preview=inspectCompleteArchive(choice.filePaths[0]);
 selectedBackup=preview.path;
 return preview;
});
ipcMain.handle('engineering-backup:restore',async(_event,file)=>{
 if(file!==selectedBackup||typeof file!=='string'||!path.isAbsolute(file)||!fs.existsSync(file))throw Error('Selecione um backup completo válido.');
 const preview=inspectCompleteArchive(file);
 const confirmation=await dialog.showMessageBox({type:'warning',buttons:['Cancelar','Restaurar e reiniciar'],defaultId:0,cancelId:0,noLink:true,
   title:'Restaurar todos os dados locais?',message:'Restaurar '+preview.count+' arquivos do backup completo?',
   detail:'O diretório atual Engenharia360 será preservado numa pasta before-restore. A aplicação será reiniciada.'});
 if(confirmation.response!==1)return {canceled:true};
 if(activeBimProcesses.size||cbimConversionQueue.snapshot().some(j=>!j.finishedAt))
   throw Error('Aguarde o processamento BIM antes de restaurar o backup.');
 const result=restoreCompleteArchive(app.getPath('documents'),file);
 app.relaunch();app.quit();
 return result;
});

function runBimPython(args) {
  return new Promise((resolve, reject) => {
    const root = path.join(__dirname, '..');
    const packagedRoot = process.resourcesPath || root;
    const moduleRoot = moduleDirectory(packagedRoot,root,app.isPackaged);
    const packagedCli = path.join(packagedRoot, 'runtime', 'cbim-runtime.exe');
    const embeddedPython = path.join(packagedRoot, 'runtime', process.platform === 'win32' ? 'python.exe' : 'python');
    let program, commandArgs;
    const env = { ...process.env };
    if (fs.existsSync(packagedCli)) {
      program = packagedCli;
      const commands = {
        'compatibilizabim.viewer_cli': 'ifc-viewer',
        'compatibilizabim.bridge_cli': 'ifc-clash',
        'compatibilizabim.p2_workflow': 'p2',
        'compatibilizabim.cli': 'ifc-legacy'
      };
      if (args[0] === '-m') {
        const selected = commands[args[1]];
        if (!selected) return reject(new Error('Comando BIM não suportado pelo runtime empacotado: ' + args[1]));
        commandArgs = [selected, ...args.slice(2)];
      } else {
        commandArgs = ['ifc-legacy', ...args];
      }
    } else {
      if(app.isPackaged&&!fs.existsSync(embeddedPython))throw Error('Runtime IFC ausente na instalação.');
      program = fs.existsSync(embeddedPython) ? embeddedPython : (process.env.PYTHON || 'python');
      const pythonRoot = path.dirname(program);
      if (fs.existsSync(embeddedPython)) env.PYTHONHOME = pythonRoot;
      env.PYTHONPATH = [moduleRoot, path.join(pythonRoot, 'Lib', 'site-packages'), process.env.PYTHONPATH].filter(Boolean).join(path.delimiter);
      commandArgs = args[0] === '-m' ? args : ['-m', 'compatibilizabim', ...args];
    }
    const child = spawn(program, commandArgs, { cwd: moduleRoot, env, detached:process.platform!=='win32', windowsHide: true });
    const control=monitor(child);
    activeBimProcesses.set(child,control);
    let stdout = '', stderr = '';
    child.stdout.on('data', chunk => {
      stdout += chunk.toString();
      if (stdout.length > 8_000_000) control.stop('Limite de saída BIM excedido.');
    });
    child.stderr.on('data', chunk => { stderr = (stderr + chunk.toString()).slice(-200_000); });
    child.on('error', error => { activeBimProcesses.delete(child); reject(error); });
    child.on('close', code => {
      activeBimProcesses.delete(child);
      if(control.failure)return reject(control.failure);
      if (code === 0) resolve({ stdout, stderr });
      else reject(new Error(stderr || stdout || 'Motor BIM encerrado com código ' + code));
    });
  });
}
ipcMain.handle('bim:p2', (_event, request) => p2Request(request, { documentsDir: app.getPath('documents'), runPython: runBimPython }));
ipcMain.handle('bim:hydraulics', (_event, request) => hydraulicsRequest(request, {
  documentsDir: app.getPath('documents'), appSourceDir: path.join(__dirname, '..'), resourcesDir: process.resourcesPath, openPath: file => shell.openPath(file)
}));
ipcMain.handle('bim:frame', (_event, request) => frameRequest(request, {
  documentsDir: app.getPath('documents'), appSourceDir: path.join(__dirname, '..'), resourcesDir: process.resourcesPath,
  chooseFile: async () => (await dialog.showOpenDialog(mainWindow, { title: 'Escolher IFC da estrutura', properties: ['openFile'], filters: [{ name: 'IFC', extensions: ['ifc'] }] })).filePaths?.[0]
}));
ipcMain.handle('bim:exchange', (_event, request) => exchangeRequest(request, {
  appSourceDir: path.join(__dirname, '..'), resourcesDir: process.resourcesPath,
  chooseFile: async () => (await dialog.showOpenDialog(mainWindow, { title: 'Escolher IFC', properties: ['openFile'], filters: [{ name: 'IFC', extensions: ['ifc'] }] })).filePaths?.[0],
  chooseOutput: async suggested => (await dialog.showSaveDialog(mainWindow, { title: 'Gravar cópia do IFC', defaultPath: suggested, filters: [{ name: 'IFC', extensions: ['ifc'] }] })).filePath
}));
ipcMain.handle('bim:generate-viewer-base64', async (_event, files) => { validateSources(files); const root = path.join(app.getPath('documents'), 'Engenharia360', 'BIM', 'models'); fs.mkdirSync(root, { recursive: true }); const paths = []; for (const file of files || []) { const target = path.join(root, `${require('node:crypto').randomUUID()}-${path.basename(file.name).replace(/[^a-zA-Z0-9._-]/g, '_')}`); fs.writeFileSync(target, Buffer.from(String(file.base64), 'base64')); paths.push(target); } const output = path.join(root, `../viewer-${Date.now()}.html`); await runBimPython(['-m', 'compatibilizabim.viewer_cli', ...paths, '--out', output]); await shell.openPath(output); return { output, paths }; });
// Isolated inline viewer generation: preserve the native IfcOpenShell mesh renderer,
 // but never navigate away from the canonical React application.
ipcMain.handle('bim:render-inline-viewer-base64', async (_event, files) => {
  if (!Array.isArray(files) || files.length < 1 || files.length > 12) throw Error('Selecione entre 1 e 12 arquivos IFC.');
  const temp = fs.mkdtempSync(path.join(app.getPath('temp'), 'cbim-inline-viewer-'));
  try {
    const sources=[];
    for (const [index,file] of files.entries()) {
      if (!file || typeof file.name !== 'string' || !/\.ifc$/i.test(file.name) ||
          typeof file.base64 !== 'string' || file.base64.length > 90_000_000 ||
          !/^[A-Za-z0-9+/]+={0,2}$/.test(file.base64)) throw Error('Arquivo IFC inválido ou acima do limite.');
      const buf=Buffer.from(file.base64,'base64');
      if (buf.length < 20 || buf.length > 64*1024*1024 || buf.toString('base64') !== file.base64 ||
          !buf.subarray(0,512).toString('latin1').includes('ISO-10303-21')) throw Error('Fonte IFC não passou na validação STEP.');
      const cleaned=path.basename(file.name).replace(/[^a-zA-Z0-9._-]/g,'_');
      const source=path.join(temp,index+'-'+cleaned);
      fs.writeFileSync(source,buf,{flag:'wx',mode:0o600});
      sources.push(source);
    }
    const output=path.join(temp,'viewer.html');
    await runBimPython(['-m','compatibilizabim.viewer_cli',...sources,'--out',output,'--max-elements','10000']);
    const stat=fs.statSync(output);
    if(stat.size>24*1024*1024)throw Error('Visualização IFC excedeu 24 MiB. Use um modelo reduzido ou o visualizador geométrico externo.');
    return {html:fs.readFileSync(output,'utf8'),source:'ifcopenshell_real',maxElementsPerFile:10000};
  } finally {fs.rmSync(temp,{recursive:true,force:true});}
});
// Restricted to the verified Studio session; never expose file paths, arbitrary IPC,
// SQLite or broad native capabilities to a loopback review renderer.
ipcMain.handle('cbim:render-studio-ifc', async (event, ids) => {
  const window = BrowserWindow.fromWebContents(event.sender);
  const workspace = studioWorkspaceForViewer(window);
  if (!Array.isArray(ids) || ids.length > 10000 ||
      ids.some(id => typeof id !== 'string' || !id || id.length > 512)) {
    throw new Error('IDs CBIM inválidos para seleção geométrica.');
  }
  const source = resolveStudioIfcSource(app.getPath('documents'), workspace);
  const desktop = path.join(workspace, 'desktop');
  fs.mkdirSync(desktop, {recursive: true});
  if (path.dirname(fs.realpathSync(desktop)) !== workspace) {
    throw new Error('Diretório de visualização fora do workspace autorizado.');
  }
  const staged = path.join(desktop, '.studio-ifc-' + require('node:crypto').randomBytes(8).toString('hex') + '.html');
  try {
    await runBimPython(['-m', 'compatibilizabim.viewer_cli', source.path, '--out', staged, '--max-elements', '10000']);
    const length = fs.statSync(staged).size;
    if (length > 24 * 1024 * 1024 || length < 200) {
      throw new Error('Malha IFC muito grande ou inválida para o Studio. Simplifique o IFC e tente novamente.');
    }
    fs.renameSync(staged, path.join(desktop, 'studio-ifc-viewer.html'));
    const guidsById = Object.fromEntries([...new Set(ids)].map(id => [id, cbimIfcGuid(id)]));
    return {ready: true, sourceFile: source.name, source:'ifcopenshell_real',
      viewerToken: studioViewerTokenForWindow(window),
      maxElementsPerFile:10000, guidsById};
  } finally {
    fs.rmSync(staged, {force: true});
  }
});

ipcMain.handle('bim:clash-base64', async (event, files, options = {}) => {
  validateSources(files,options);
  const root=path.dirname(databasePath());
  const store=require('./ifcStore.cjs').ifcStore(root);
  const paths=files.map(file=>path.join(root,'ifc-blobs',store.put(file.base64)+'.ifc'));
  event.sender.send('bim:progress',{percent:30,stage:'Processando geometria com IfcOpenShell'});
  const result=await runBimPython(['-m','compatibilizabim.bridge_cli',...paths,
    '--mode',options.mode||'intersection','--tolerance',String(options.tolerance??.002),
    '--clearance',String(options.clearance??.05)]);
  event.sender.send('bim:progress',{percent:100,stage:'Análise concluída'});
  return JSON.parse(result.stdout.trim());
});
ipcMain.handle('cbim:conversion-jobs', () => cbimConversionQueue.snapshot());
ipcMain.handle('cbim:list-workspaces', () => cbimApplication.query('GetHistory', { documentsDir: app.getPath('documents') }));
ipcMain.handle('cbim:open-studio', (event, workspacePath) => cbimApplication.execute('OpenProject', {
  workspacePath,
  documentsDir: app.getPath('documents'),
  appSourceDir: path.join(__dirname, '..'),
  resourcesDir: process.resourcesPath,
  BrowserWindow,
  hostWindow: BrowserWindow.fromWebContents(event.sender),
  isPackaged: app.isPackaged
}));
ipcMain.handle('cbim:return-to-app', (event) => returnToMainWindow(BrowserWindow.fromWebContents(event.sender)));
ipcMain.handle('bim:convert-dwg-base64', async (event, input) => cbimApplication.execute('StartConversion', {
  input,
  documentsDir: app.getPath('documents'),
  appSourceDir: path.join(__dirname, '..'),
  resourcesDir: process.resourcesPath,
  isPackaged: app.isPackaged,
  onProgress: (progress) => { if (!event.sender.isDestroyed()) event.sender.send('bim:progress', progress); }
}));
ipcMain.handle('bim:cancel', (_event,id) => {
  return typeof id==='string' && cbimConversionQueue.cancel(id);
});

function runEngineeringMath(request) {
  return new Promise((resolve,reject) => {
    if(!request || typeof request !== 'object' || typeof request.expression !== 'string' ||
       request.expression.length > 160 || !['analyze','differentiate','integrate','solve'].includes(request.operation))
      return reject(new Error('Requisição matemática inválida.'));
    const projectRoot=path.join(__dirname,'..','..');
    const resources=app.isPackaged?process.resourcesPath:projectRoot;
    const exe=path.join(resources,'runtime','cbim-runtime.exe');
    const packaged=process.platform==='win32'&&fs.existsSync(exe);
    const python=packaged?exe:(process.env.PYTHON||'python');
    const args=packaged?['math-study']:['-m','compatibilizabim.engineering_math'];
    const moduleRoot=fs.existsSync(path.join(resources,'modules'))?path.join(resources,'modules'):path.join(projectRoot,'modules');
    const child=spawn(python,args,{
      cwd:moduleRoot,windowsHide:true,stdio:['pipe','pipe','pipe'],
      env:{...process.env,PYTHONPATH:[moduleRoot,process.env.PYTHONPATH||''].filter(Boolean).join(path.delimiter)}
    });
    let stdout='',stderr='',completed=false;
    const finish=(err,value)=>{
      if(completed)return;completed=true;clearTimeout(timer);
      if(err)reject(err);else resolve(value);
    };
    const timer=setTimeout(()=>{child.kill();finish(new Error('Cálculo excedeu 12 segundos.'));},12000);
    child.stdout.on('data',chunk=>{
      stdout+=chunk.toString('utf8');
      if(stdout.length>100000){child.kill();finish(new Error('Saída matemática excede limite.'));}
    });
    child.stderr.on('data',chunk=>{stderr=(stderr+chunk.toString('utf8')).slice(-3000);});
    child.on('error',err=>finish(err));
    child.on('close',code=>{
      if(code!==0)return finish(new Error(stderr.trim()||'Falha no motor matemático local.'));
      try{finish(null,JSON.parse(stdout));}catch{finish(new Error('Retorno matemático inválido.'));}
    });
    child.stdin.on('error',()=>{});
    child.stdin.end(JSON.stringify(request));
  });
}
ipcMain.handle('math:calculate',(_event,request)=>runEngineeringMath(request));
ipcMain.handle('math:concrete',(_event,cases)=>concreteRequest(cases,{appSourceDir:path.join(__dirname,'..'),resourcesDir:process.resourcesPath}));

app.whenReady().then(async () => {
  const window = new BrowserWindow({ width: 1440, height: 900, webPreferences: { preload: path.join(__dirname, 'preload.cjs'), contextIsolation: true, nodeIntegration: false, sandbox: true } });
  mainWindow=window;
  window.webContents.setWindowOpenHandler(()=>({action:'deny'}));
  window.webContents.on('will-navigate',event=>event.preventDefault());
  window.webContents.session.setPermissionRequestHandler((_wc,_permission,done)=>done(false));
  if (dev) await window.loadURL(dev); else await window.loadFile(path.join(__dirname, '..', 'dist', 'index.html'));
});
app.on('window-all-closed', () => { if (process.platform !== 'darwin') app.quit(); });

app.on('before-quit', ()=>{
  cbimConversionQueue.cancelAll();
  stopHydraulics();
  for(const control of activeBimProcesses.values())control.stop();
  stopAllStudios();
});
