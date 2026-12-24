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
