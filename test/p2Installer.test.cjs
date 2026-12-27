'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {execFileSync,spawnSync}=require('node:child_process');
const root=path.join(__dirname,'..'),read=file=>fs.readFileSync(path.join(root,file),'utf8');

test('instalador em português, sem administrador, com atalho, avisos de licença e dados preservados',()=>{
  const {build,author}=JSON.parse(read('app/package.json'));
  assert.equal(author,'ArtiSys');
  assert.deepEqual([build.nsis.installerLanguages,build.nsis.perMachine,build.nsis.deleteAppDataOnUninstall,build.nsis.createDesktopShortcut],[['pt_BR'],false,false,true]);
  assert.ok(build.extraResources.some(r=>r.from==='../runtime_min/licencas'&&r.to==='licencas'));
  const script=read('scripts/build-p1-windows.ps1');
  assert.ok(script.indexOf('third_party_notices.py')<script.indexOf('npm run dist:p1:windows'),'os avisos saem antes do instalador');
  assert.match(script,/hydraulics --self-test/);assert.match(script,/additional-hooks-dir/);
  assert.match(read('.github/workflows/p1-cbim-validation.yml'),/install-windows\.ps1/);
  assert.ok(!/publish (always|onTag)/.test(script+read('app/package.json')),'a montagem não publica nada');
});

test('avisos: GPL não avaliada para a montagem; LGPL e licença dupla passam',t=>{
  const python=process.env.PYTHON||'python3';
  if(spawnSync(python,['-c','import packaging,tomllib']).status!==0)return t.skip('Python com packaging não está neste ambiente');
  const code=`import sys;sys.path.insert(0,${JSON.stringify(path.join(root,'scripts'))})
from third_party_notices import only_forbidden as f, STATIC, TEXTS
print([f(x) for x in ('GPL-3.0-or-later','AGPL-3.0','GNU General Public License v2 (GPLv2)','LGPL-3.0-or-later','GNU Lesser General Public License v3 or later (LGPLv3+)','MIT OR GPL-2.0','MIT')])
print(all((TEXTS/t).is_file() for row in STATIC for t in row[4]))`;
  assert.deepEqual(execFileSync(python,['-c',code]).toString().trim().split(/\r?\n/),['[True, True, True, False, False, False, False]','True']);
});
