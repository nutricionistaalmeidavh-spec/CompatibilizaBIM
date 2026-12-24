const test=require('node:test');
const assert=require('node:assert/strict');
const {guardedIpc,validateSources}=require('../app/electron/ipcPolicy.cjs');

test('only the registered top frame can use its own IPC channels',()=>{
  const home=new URL('file:///studio/dist/index.html');
  const handlers={};
  const frame={url:home.href};
  const sender={mainFrame:frame,getURL:()=>frame.url};
  const win={webContents:sender,isDestroyed:()=>false};
  const event={sender,senderFrame:frame};
  const register=(name,fn)=>{handlers[name]=fn;};
  const ipc=guardedIpc({handle:register,on:register},()=>win,home,()=>{
    if(frame.url!=='http://127.0.0.1:5000/')throw Error('review');
  });
  ipc.handle('db',()=>true);
  ipc.handle('cbim:return-to-app',()=>true);
  ipc.on('sync',e=>{e.returnValue=true;});
  assert.equal(handlers.db(event),true);
  assert.throws(()=>handlers.db({...event,senderFrame:{...frame}}));
  assert.throws(()=>handlers.db({...event,sender:{...sender}}));
  assert.throws(()=>handlers['cbim:return-to-app'](event));
  frame.url='file:///other/index.html';
  handlers.sync(event);
  assert.equal(event.returnValue.ok,false);
  frame.url='http://127.0.0.1:5000/';
  assert.throws(()=>handlers.db(event));
  assert.equal(handlers['cbim:return-to-app'](event),true);
});

test('IFC source validation enforces STEP, pair size and finite parameters',()=>{
  const file={name:'a.ifc',base64:Buffer.from('ISO-10303-21;HEADER;ENDSEC;').toString('base64')};
  validateSources([file,file],{});
  assert.throws(()=>validateSources([file],{}));
  assert.throws(()=>validateSources([file,file],{clearance:NaN}));
  assert.throws(()=>validateSources([{...file,base64:'QQ=='}]));
});
