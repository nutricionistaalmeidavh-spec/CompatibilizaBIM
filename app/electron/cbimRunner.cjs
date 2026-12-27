'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { spawn } = require('node:child_process');
const { randomBytes } = require('node:crypto');
const { pythonStudioCommand, studioLicenseArguments } = require('./studioWindow.cjs');
const {monitor}=require('./processControl.cjs');
const activeConversions = new Set();

// Mesmo código de compatibilizabim_core.validation.cli: sem IfcOpenShell não há IFC.
const IFC_WRITER_UNAVAILABLE = 4;
// Desenho lido, mas sem medida conferida: a tela pede a medida e chama de novo.
const SCALE_NOT_CONFIRMED = 5;
const DISCIPLINES = new Set(['architecture', 'structure', 'hydraulic', 'fire']);

function parseCadRequest(input) {
  if (!input || typeof input !== 'object') throw new TypeError('Nenhum arquivo CAD foi recebido.');
  const original = String(input.name || '').trim();
  if (!/^.{1,180}\.(dwg|dxf)$/i.test(original)) throw new TypeError('Selecione um arquivo DWG ou DXF válido.');
  const format = path.extname(original).slice(1).toLowerCase();
  const discipline = String(input.discipline || '');
  if (!DISCIPLINES.has(discipline)) throw new TypeError('Informe uma disciplina válida para o CAD.');
  const encoded = String(input.base64 || '').replace(/\s/g, '');
  if (!encoded || !/^[A-Za-z0-9+/]+={0,2}$/.test(encoded) || encoded.length % 4 !== 0)
    throw new TypeError('Conteúdo CAD em base64 inválido.');
  const bytes = Buffer.from(encoded, 'base64');
  if (!bytes.length || bytes.toString('base64') !== encoded)
    throw new TypeError('Conteúdo CAD não corresponde à codificação informada.');
  const filename = path.basename(original).replace(/[^a-zA-Z0-9._-]/g, '_');
  return { filename, discipline, bytes, format, unitlessScaleToM: input.unitlessScaleToM,
    scaleConfirmation: parseScaleConfirmation(input.scaleConfirmation), drawingSetup: parseDrawingSetup(input.drawingSetup), ids: parseIds(input.idsText) };
}

function parseScaleConfirmation(input) {
  if (input === undefined || input === null) return null;
  const drawingUnits = Number(input.drawingUnits), realM = Number(input.realM);
  const confirmedBy = String(input.confirmedBy || '').trim();
  if (![drawingUnits, realM].every(value => Number.isFinite(value) && value > 0))
    throw new TypeError('Informe a medida no CAD e a medida real em metros, as duas maiores que zero.');
  if (!confirmedBy || confirmedBy.length > 120) throw new TypeError('Informe o nome de quem conferiu a medida.');
  return { value: drawingUnits + ':' + realM, confirmedBy };
}

// O motor valida o conteúdo; aqui só se limita forma e tamanho do que veio da tela.
function parseDrawingSetup(input) {
  if (input === undefined || input === null) return null;
  const confirmedBy = String(input.confirmedBy || '').trim();
  if (!confirmedBy || confirmedBy.length > 120) throw new TypeError('Informe o nome de quem conferiu as camadas.');
  const layers = Object.entries(input.layers || {}), storeys = input.storeys || [];
  if (layers.length > 5000 || !Array.isArray(storeys) || storeys.length > 60) throw new TypeError('Lista de camadas ou de pavimentos inválida.');
  return {
    confirmed_by: confirmedBy, office: String(input.office || '').trim().slice(0, 80) || null,
    layers: Object.fromEntries(layers.map(([name, use]) => [String(name), String(use)])),
    storeys: storeys.map(s => ({ name: String(s.name || '').trim(), elevation_m: Number(s.elevationM), height_m: Number(s.heightM),
      area: s.area ? s.area.map(Number) : null, common_point: s.commonPoint ? s.commonPoint.map(Number) : null })),
    materials: Object.fromEntries(Object.entries(input.materials || {}).map(([use, name]) => [String(use), String(name).slice(0, 120)]))
  };
}

function parseIds(text) {
  if (text === undefined || text === null || text === '') return null;
  if (typeof text !== 'string' || text.length > 5_000_000 || !/<(?:\w+:)?ids[\s>]/.test(text)) throw new TypeError('O arquivo de requisitos não é um IDS válido.');
  return text;
}

function readSurvey(file) {
  try { return JSON.parse(fs.readFileSync(file, 'utf8')); } catch { return null; }
}

function parseDwgRequest(input) {
  if (!/^.{1,180}\.dwg$/i.test(String(input?.name || '').trim())) throw new TypeError('Selecione um arquivo DWG válido.');
  return parseCadRequest(input);
}

function parseCbimBatch(batch, expectedDiscipline, format = 'dwg') {
  if (!batch || !Array.isArray(batch.reports)) throw new Error('Relatório CBIM inválido ou ausente.');
  const report = batch.reports.find(x => x?.discipline === expectedDiscipline);
  const provider = format === 'dxf' ? 'ezdxf' : 'acadsharp';
  // Sem relatório, o motivo da falha está nos blockers do próprio caso ("disciplina-arquivo: erro").
  const failure = !report && (batch.blockers || []).find(x => String(x).startsWith(expectedDiscipline + '-'));
  if (failure) throw new Error('A conversão falhou e nenhum relatório foi gerado. ' + failure);
  if (!report || report.provider !== provider) throw new Error(format === 'dxf'
    ? 'Relatório DXF não comprova processamento pelo ezdxf.'
    : 'Relatório CBIM não comprova processamento pelo ACadSharp.');
  if (typeof report.ifc_sanity_passed !== 'boolean' || typeof report.import_coverage !== 'number') throw new Error('Relatório CBIM não contém métricas essenciais.');
  return report;
}

async function runCbimProcess(program, args, { cwd, env, logPath, signal, onProgress = () => {} }) {
  const result = await new Promise((resolve, reject) => {
    const child = spawn(program, args, { cwd, env, detached:process.platform!=='win32', windowsHide: true });
    const control=monitor(child,{signal});
    activeConversions.add(control);
    let stdout = '', stderr = '';
    child.stdout.on('data', value => {
      stdout += value.toString();
      if (stdout.length > 5_000_000) control.stop("Limite de saída da conversão excedido.");
    });
    child.stderr.on('data', value => {
      const chunk = value.toString();
      stderr = (stderr + chunk).slice(-120_000);
      for (const line of chunk.split(/\r?\n/)) {
        if (line.includes('[CBIM]')) onProgress({ stage: line.trim(), status: 'running' });
      }
    });
    child.on('error', reject);
    child.on('close', code => {
      activeConversions.delete(control);
      if(control.failure)return reject(control.failure);
      resolve({ code, stdout, stderr });
    });
  });
  if (logPath) {
    try {
      fs.appendFileSync(logPath, new Date().toISOString() + ' ' + path.basename(program) + ' exit=' + result.code + '\n' + result.stderr.slice(-50000) + '\n', 'utf8');
    } catch { /* Logging failure cannot corrupt conversion results. */ }
  }
  return result;
}

function cancelConversion() {
  let stopped = 0;
  for (const control of activeConversions) {
    if(control.stop())stopped++;
  }
  return stopped > 0;
}

async function convertDwg({ signal, input, documentsDir, appSourceDir, resourcesDir, pythonExecutable, isPackaged = false, licenseMode = process.env.CBIM_STUDIO_LICENSE_MODE, runProcess = runCbimProcess, onProgress = () => {} }) {
  const request = parseCadRequest(input);
  const isDxf = request.format === 'dxf';
  const command = pythonStudioCommand({ appSourceDir, resourcesDir });
  const embedded = path.join(resourcesDir || '', 'runtime', 'cbim-runtime.exe');
  const packedRuntime = fs.existsSync(embedded);
  const bundled = path.join(resourcesDir || '', 'integrations', 'cbim-2.1.0');
  const integrated = fs.existsSync(path.join(bundled, 'compatibilizabim-core', 'src'))
    ? bundled : path.resolve(appSourceDir, '..', 'integrations', 'cbim-2.1.0');
  const core = path.join(integrated, 'compatibilizabim-core');
  const coreSrc = path.join(core, 'src');
  const sdkSrc = path.join(integrated, 'cbim-sdk', 'python', 'src');
  if (!fs.existsSync(coreSrc) || !fs.existsSync(sdkSrc)) throw new Error('Core 2.1 e contratos SDK ausentes nesta instalação.');

  if(isPackaged && !packedRuntime && !fs.existsSync(command.program))throw Error('Runtime CAD ausente na instalação.');
  signal?.throwIfAborted();
  const python = pythonExecutable || command.program;
  const env = command.env;
  // O modo gratuito é o padrão inclusive no instalador Windows.
  // Reutilize a política já aplicada ao Studio: só o modo commercial, escolhido
  // explicitamente, exige arquivos assinados e validação offline do recurso.
  const commercialArgs = studioLicenseArguments({ isPackaged, resourcesDir, documentsDir, mode: licenseMode });
  if (commercialArgs.length) {
    const verifyArgs = [
      ...(packedRuntime ? ['studio'] : ['-m', 'compatibilizabim_core.desktop.p1_launcher']),
      'verify', ...commercialArgs.slice(1), '--feature', 'cad_to_cbim'
    ];
    const check = await runProcess(python, verifyArgs, { signal, cwd: core, env });
    if (check.code !== 0) {
      throw new Error('Licença offline não autorizou conversão CAD: ' + (check.stderr || check.stdout || 'verificação recusada'));
    }
  }

  const outputDir = path.join(documentsDir, 'Engenharia360', 'CBIM', 'jobs', 'job-' + Date.now() + '-' + randomBytes(4).toString('hex'));
  fs.mkdirSync(outputDir, { recursive: true });
  const logPath = path.join(outputDir, 'conversion.log');
  const inputPath = path.join(outputDir, request.filename);
  fs.writeFileSync(inputPath, request.bytes);
  const stem = path.parse(request.filename).name;
  const name = request.discipline + '-' + stem;
  const bridge = path.join(resourcesDir || '', 'bridges', 'acadsharp', 'CompatibilizaBIM.ACadSharpBridge.exe');
  const bridgeProject = path.join(integrated, 'dwg-acadsharp-bridge', 'CompatibilizaBIM.ACadSharpBridge.csproj');
  const args = isDxf
    ? [...(packedRuntime ? ['validate-dxf'] : ['-m', 'compatibilizabim_core.validation.dxf_cli']),
       '--source', inputPath, '--discipline', request.discipline, '--output', outputDir]
    : [...(packedRuntime ? ['validate-dwg'] : ['-m', 'compatibilizabim_core.validation.cli']),
       '--' + request.discipline, inputPath, '--output', outputDir];
  if (isDxf) {
    if (request.unitlessScaleToM !== undefined) {
      const factor = Number(request.unitlessScaleToM);
      if (!Number.isFinite(factor) || factor <= 0 || factor > 1000) throw new Error('Escala do DXF sem unidade deve ser positiva e compatível com metros.');
      args.push('--unitless-scale-to-m', String(factor));
    }
  } else if (fs.existsSync(bridge)) args.push('--bridge-exe', bridge);
  else if (process.env.CBIM_ACADSHARP_BRIDGE && fs.existsSync(process.env.CBIM_ACADSHARP_BRIDGE)) args.push('--bridge-exe', process.env.CBIM_ACADSHARP_BRIDGE);
  else if (!isPackaged && fs.existsSync(bridgeProject)) args.push('--bridge-project', bridgeProject);
  else throw new Error('Ponte ACadSharp não empacotada ou indisponível para importar DWG.');
  if (request.scaleConfirmation) args.push(
    '--confirm-scale', (isDxf ? '' : request.discipline + '=') + request.scaleConfirmation.value,
    '--scale-confirmed-by', request.scaleConfirmation.confirmedBy);
  args.push('--office-profiles', path.join(documentsDir, 'Engenharia360', 'CBIM', 'perfis'));
  if (request.drawingSetup) {
    const setupPath = path.join(outputDir, 'camadas-e-pavimentos.json');
    fs.writeFileSync(setupPath, JSON.stringify(request.drawingSetup, null, 2));
    args.push('--setup', (isDxf ? '' : request.discipline + '=') + setupPath);
  }
  if (request.ids) {
    const idsPath = path.join(outputDir, 'requisitos-do-cliente.ids');
    fs.writeFileSync(idsPath, request.ids);
    args.push('--ids', idsPath);
  }
  onProgress({ stage: 'Importação '+request.format.toUpperCase()+' e reconhecimento CBIM', status: 'running' });
  const result = await runProcess(python, args, { signal, cwd: core, env, logPath, onProgress });

  if (result.code === IFC_WRITER_UNAVAILABLE) throw new Error(result.stderr.trim() || 'O IfcOpenShell não está disponível, então nenhum IFC foi gravado.');
  const surveyPath = path.join(outputDir, name + '.survey.json');
  const scalePath = path.join(outputDir, name + '.scale.json');
  if (result.code === SCALE_NOT_CONFIRMED && fs.existsSync(scalePath)) {
    onProgress({ stage: 'Falta confirmar uma medida do desenho', status: 'partial' });
    return { scalePending: JSON.parse(fs.readFileSync(scalePath, 'utf8')), survey: readSurvey(surveyPath), outputDir };
  }
  const batchPath = path.join(outputDir, 'validation-batch.json');
  if (!fs.existsSync(batchPath)) {
    throw new Error('Conversão não concluiu. Arquivos preservados em ' + outputDir + '. ' + (result.stderr.trim() || 'Código ' + result.code));
  }
  const batch = JSON.parse(fs.readFileSync(batchPath, 'utf8'));
  const report = parseCbimBatch(batch, request.discipline, request.format);
  const ifcName = name + '.ifc';
  const ifcPath = path.join(outputDir, ifcName);
  if (!fs.existsSync(ifcPath) || !report.ifc_exported || !report.ifc_sanity_passed) {
    throw new Error('IFC não validado. Confira pendências e logs preservados em ' + outputDir);
  }

  let workspaceDir = null, studioError = null;
  const cbimPath = path.join(outputDir, name + '.cbim.json');
  const validationPath = path.join(outputDir, name + '.validation.json');
  const workspace = path.join(outputDir, 'studio-workspace');
  if (fs.existsSync(cbimPath) && fs.existsSync(validationPath)) {
    onProgress({ stage: 'Criando workspace revisável', status: 'running' });
    const prepareArgs = [
      ...(packedRuntime ? ['studio'] : ['-m', 'compatibilizabim_core.desktop.p1_launcher']),
      'prepare', '--project', cbimPath, '--source', inputPath, '--discipline', request.discipline,
      '--workspace', workspace, '--validation-report', validationPath
    ];
    const prepared = await runProcess(python, prepareArgs, { signal, cwd: core, env, logPath, onProgress });
    if (prepared.code === 0 && fs.existsSync(path.join(workspace, 'workspace.json'))) workspaceDir = workspace;
    else studioError = 'O IFC foi exportado, mas não foi possível criar o Studio: ' + (prepared.stderr || 'erro de preparação');
  } else {
    studioError = 'CBIM canônico ou relatório de validação não foi produzido.';
  }
  const tooLarge = fs.statSync(ifcPath).size > 64 * 1024 * 1024;
  const needsReview = !report.passed || Number(report.review_pending_count || 0) > 0 || tooLarge || !workspaceDir;
  onProgress({ stage: needsReview ? 'Conversão concluída com pendências' : 'IFC validado e workspace criado', status: needsReview ? 'partial' : 'complete' });
  return {
    ifcName, ifcBase64: tooLarge ? null : fs.readFileSync(ifcPath).toString('base64'),
    report, outputDir, workspaceDir, studioError, validationPassed: batch.all_passed === true,
    needsReview, tooLarge, ifcPath, survey: readSurvey(surveyPath)
  };
}

module.exports = { parseCadRequest, parseScaleConfirmation, parseDrawingSetup, parseDwgRequest, parseCbimBatch, convertDwg, cancelConversion, runCbimProcess };
