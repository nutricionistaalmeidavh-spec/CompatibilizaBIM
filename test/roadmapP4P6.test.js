import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import initSqlJs from 'sql.js';
import {createJobQueue} from '../app/electron/cbimJobQueue.cjs';
import {runCbimProcess} from '../app/electron/cbimRunner.cjs';
import {moduleDirectory} from '../app/electron/processControl.cjs';
import {ifcStore} from '../app/electron/ifcStore.cjs';
import {migrateSources,portableDatabase,modelRow} from '../storage/ifcSources.js';
import {saveStreamingArchive,restoreCompleteArchive} from '../app/electron/engineeringArchive.cjs';

test('development finds repository modules, packaged app refuses missing resources',()=>{
  assert.equal(moduleDirectory(null,path.resolve('app'),false),path.resolve('modules'));
  assert.throws(()=>moduleDirectory(null,path.resolve('app'),true));
});

test('cancel running and queued jobs independently without retaining payloads',async()=>{
  const queue=createJobQueue(async(name,signal)=>{
    if(name==='first')await runCbimProcess(process.execPath,['-e','setInterval(()=>{},1000)'],{signal});
    return name;
  });
  const a=queue.enqueue('first'), b=queue.enqueue('second'), c=queue.enqueue('third');
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(queue.cancel(b.id),true);
  assert.equal(queue.cancel(a.id),true);
  await Promise.all([assert.rejects(a.promise,/cancelada/),assert.rejects(b.promise,/cancelada/)]);
  assert.equal(await c.promise,'third');
  assert.deepEqual(queue.snapshot().map(j=>j.status),['cancelled','cancelled','completed']);
  assert.ok(queue.snapshot().every(j=>!('input' in j)&&!('result' in j)));
});

test('IFC migration, lazy read, deduplication, portable SQLite and streamed restore',async t=>{
  const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'cbim-qa-'));
  t.after(()=>{delete globalThis.engineeringStorage;fs.rmSync(tmp,{recursive:true,force:true});});
  const root=path.join(tmp,'Engenharia360'),store=ifcStore(root);
  let reads=0;
  globalThis.engineeringStorage={putIfc:store.put,readIfc:id=>{reads++;return store.read(id);}};
  const SQL=await initSqlJs();
  const db=new SQL.Database();
  const data=Buffer.from('ISO-10303-21;HEADER;'+'a'.repeat(401000)).toString('base64');
  for(const table of ['bim_modelos','bim_modelos_avulsos']){
    db.run('CREATE TABLE '+table+' (id TEXT,arquivo_nome TEXT,arquivo_base64 TEXT)');
    db.run('INSERT INTO '+table+' VALUES (?,?,?)',['x','a.ifc',data]);
  }
  migrateSources(db);
  migrateSources(db);
  assert.equal(fs.readdirSync(path.join(root,'ifc-blobs')).length,1);
  const ref=db.exec('SELECT arquivo_base64 FROM bim_modelos')[0].values[0][0];
  const row=modelRow({arquivo_base64:ref});
  assert.equal(reads,0);
  assert.equal(row.arquivo_base64,data);
  assert.equal(reads,1);
  const copy=new SQL.Database(portableDatabase(db));
  assert.equal(copy.exec('SELECT arquivo_base64 FROM bim_modelos_avulsos')[0].values[0][0],data);
  assert.ok(db.export().length<50000);
  fs.writeFileSync(path.join(root,'engenharia360.sqlite'),db.export());
  const archive=path.join(tmp,'saved.gz');
  await saveStreamingArchive(tmp,archive);
  const id=ref.split(':').at(-1);
  fs.writeFileSync(path.join(root,'ifc-blobs',id+'.ifc'),'changed');
  assert.throws(()=>store.read(id),/Integridade/);
  restoreCompleteArchive(tmp,archive);
  assert.equal(store.read(id),data);
  db.close();copy.close();
});

test('binary SQLite saves preserve previous snapshot and reject invalid bytes',async t=>{
  const {atomicSaveSqlite,readSqliteSnapshot}=await import('../app/electron/databaseStore.cjs');
  const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'cbim-bin-'));
  t.after(()=>fs.rmSync(tmp,{recursive:true,force:true}));
  const file=path.join(tmp,'data.sqlite');
  const SQL=await initSqlJs();
  const db=new SQL.Database();
  db.run('CREATE TABLE items(id INTEGER)');
  const original=db.export();
  atomicSaveSqlite(file,original);
  db.run('INSERT INTO items VALUES(1)');
  atomicSaveSqlite(file,db.export());
  assert.deepEqual(readSqliteSnapshot(file),Buffer.from(original));
  assert.throws(()=>atomicSaveSqlite(file,new Uint8Array(5)));
  db.close();
});
