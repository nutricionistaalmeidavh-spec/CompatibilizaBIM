const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { convertDwg, parseDwgRequest, parseCbimBatch } = require('../app/electron/cbimRunner.cjs');

test('bloqueia nome com formato não DWG e disciplina inválida', () => {
  assert.throws(() => parseDwgRequest({ name: '../x.exe', discipline: 'hydraulic', base64: 'QQ==' }), /DWG válido/);
  assert.throws(() => parseDwgRequest({ name: 'x.dwg', discipline: 'unknown', base64: 'QQ==' }), /disciplina válida/);
});
test('bloqueia bytes em base64 inválidos', () => {
  assert.throws(() => parseDwgRequest({ name: 'x.dwg', discipline: 'fire', base64: '::::' }), /base64 inválido/);
});
test('normaliza nome seguro sem escapar pasta do job', () => {
  const request = parseDwgRequest({ name: '../projeto.dwg', discipline: 'hydraulic', base64: 'QUJDRA==' });
  assert.equal(request.filename, 'projeto.dwg');
  assert.equal(request.bytes.toString(), 'ABCD');
});
test('recusa relatório sem comprovação do provider real', () => {
  assert.throws(() => parseCbimBatch({ reports: [{ discipline:'fire', provider:'fixture', import_coverage:1, ifc_sanity_passed:true }] }, 'fire'), /ACadSharp/);
});
test('aceita relatório real com pendências sem confundir com precisão', () => {
  const report = parseCbimBatch({ reports: [{discipline:'hydraulic',provider:'acadsharp',import_coverage:.96,ifc_sanity_passed:true,review_pending_count:1312}] }, 'hydraulic');
  assert.equal(report.review_pending_count, 1312);
});
test('mostra o motivo registrado quando a conversão falha sem relatório', () => {
  const blockers = ['hydraulic-rede: ValueError: Valor IFC não finito', 'all_four_disciplines_not_validated'];
  assert.throws(() => parseCbimBatch({ reports: [], blockers }, 'hydraulic'), /Valor IFC não finito/);
});
test('sem IfcOpenShell a conversão para e mostra a mensagem do motor', async t => {
  const documentsDir = fs.mkdtempSync(path.join(os.tmpdir(), 'cbim-sem-ifc-'));
  t.after(() => fs.rmSync(documentsDir, { recursive: true, force: true }));
  const commands = [];
  const runProcess = async (program, args) => {
    commands.push(args);
    return { code: 4, stdout: '', stderr: 'O IfcOpenShell não está disponível, então nenhum IFC foi gravado.\n' };
  };
  await assert.rejects(convertDwg({
    input: { name: 'rede.dxf', discipline: 'hydraulic', base64: 'QUJDRA==' }, documentsDir, runProcess,
    appSourceDir: path.resolve(__dirname, '..', 'app'), resourcesDir: ''
  }), { message: 'O IfcOpenShell não está disponível, então nenhum IFC foi gravado.' });
  assert.equal(commands.length, 1);
  assert.ok(!commands[0].includes('--ifc-backend'));
});
test('sem medida conferida devolve a avaliação da escala e repassa a confirmação', async t => {
  const documentsDir = fs.mkdtempSync(path.join(os.tmpdir(), 'cbim-escala-'));
  t.after(() => fs.rmSync(documentsDir, { recursive: true, force: true }));
  const commands = [];
  const runProcess = async (program, args) => {
    commands.push(args);
    fs.writeFileSync(path.join(args[args.indexOf('--output') + 1], 'hydraulic-rede.scale.json'), '{"status":"suspect","reasons":["x"]}');
    return { code: 5, stdout: '', stderr: '' };
  };
  const convert = extra => convertDwg({
    input: { name: 'rede.dxf', discipline: 'hydraulic', base64: 'QUJDRA==', ...extra }, documentsDir, runProcess,
    appSourceDir: path.resolve(__dirname, '..', 'app'), resourcesDir: ''
  });
  assert.equal((await convert()).scalePending.status, 'suspect');
  assert.ok(!commands[0].includes('--confirm-scale'));
  await convert({ scaleConfirmation: { drawingUnits: 205, realM: 5.125, confirmedBy: 'Victor' } });
  const at = commands[1].indexOf('--confirm-scale');
  assert.deepEqual(commands[1].slice(at, at + 4), ['--confirm-scale', '205:5.125', '--scale-confirmed-by', 'Victor']);
  for (const scaleConfirmation of [{ drawingUnits: 0, realM: 1, confirmedBy: 'x' }, { drawingUnits: 1, realM: 1, confirmedBy: ' ' }])
    await assert.rejects(convert({ scaleConfirmation }), TypeError);
});
test('camadas e pavimentos confirmados vão ao motor num arquivo do job', async t => {
  const documentsDir = fs.mkdtempSync(path.join(os.tmpdir(), 'cbim-camadas-'));
  t.after(() => fs.rmSync(documentsDir, { recursive: true, force: true }));
  let args;
  const runProcess = async (program, given) => {
    args = given; const output = given[given.indexOf('--output') + 1];
    fs.writeFileSync(path.join(output, 'hydraulic-rede.scale.json'), '{"status":"suspect"}');
    fs.writeFileSync(path.join(output, 'hydraulic-rede.survey.json'), '{"layers":[{"name":"A"}]}');
    return { code: 5, stdout: '', stderr: '' };
  };
  const convert = drawingSetup => convertDwg({
    input: { name: 'rede.dxf', discipline: 'hydraulic', base64: 'QUJDRA==', drawingSetup }, documentsDir, runProcess,
    appSourceDir: path.resolve(__dirname, '..', 'app'), resourcesDir: ''
  });
  const result = await convert({ confirmedBy: ' Ana ', office: '', layers: { A: 'wall' }, storeys: [{ name: 'Térreo', elevationM: 0, heightM: 3, area: [0, 0, 1, 1], commonPoint: null }], materials: { cold_water: 'PVC' } });
  assert.equal(result.survey.layers[0].name, 'A');
  assert.equal(args[args.indexOf('--office-profiles') + 1], path.join(documentsDir, 'Engenharia360', 'CBIM', 'perfis'));
  assert.deepEqual(JSON.parse(fs.readFileSync(args[args.indexOf('--setup') + 1], 'utf8')), { confirmed_by: 'Ana', office: null, layers: { A: 'wall' },
    storeys: [{ name: 'Térreo', elevation_m: 0, height_m: 3, area: [0, 0, 1, 1], common_point: null }], materials: { cold_water: 'PVC' } });
  await convert();
  assert.ok(!args.includes('--setup'));
  await assert.rejects(convert({ confirmedBy: '' }), /quem conferiu as camadas/);
});
