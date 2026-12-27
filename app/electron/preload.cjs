
const { contextBridge, ipcRenderer } = require('electron');
// The review UI is served at an authenticated ephemeral loopback port.
// It must NOT inherit the SQLite/motor bridge of the trusted file:// or Vite renderer.
const locationInfo = new URL(globalThis.location.href);
const devOrigin = process.env.VITE_DEV_SERVER_URL ? new URL(process.env.VITE_DEV_SERVER_URL).origin : '';
const trustedApp =
  (locationInfo.protocol === 'file:' && locationInfo.pathname.endsWith('/index.html')) ||
  (Boolean(devOrigin) && locationInfo.origin === devOrigin);
if (trustedApp) {
  contextBridge.exposeInMainWorld('engineeringStorage', {
    putIfc: data => ipcRenderer.sendSync('ifc:put',data),
    readIfc: id => ipcRenderer.sendSync('ifc:read',id),
    loadSync: () => ipcRenderer.sendSync('engineering-db:load-sync'),
    saveBytesSync: bytes => ipcRenderer.sendSync('engineering-db:save-sync',bytes),
    saveSync: (base64) => ipcRenderer.sendSync('engineering-db:save-sync', base64),
    path: () => ipcRenderer.invoke('engineering-db:path'),
    openThirdPartyNotices: () => ipcRenderer.invoke('app:third-party-notices'),
    backup: {
      saveComplete: () => ipcRenderer.invoke('engineering-backup:save'),
      previewComplete: () => ipcRenderer.invoke('engineering-backup:preview'),
      restoreComplete: (file) => ipcRenderer.invoke('engineering-backup:restore',file)
    },
    math: { calculate: (request) => ipcRenderer.invoke('math:calculate', request), concrete: (cases) => ipcRenderer.invoke('math:concrete', cases) },
    bim: {
      p2: (request) => ipcRenderer.invoke('bim:p2', request),
      generateViewerBase64: (files) => ipcRenderer.invoke('bim:generate-viewer-base64', files),
      renderInlineViewer: (files) => ipcRenderer.invoke('bim:render-inline-viewer-base64', files),
      clashBase64: (files, options) => ipcRenderer.invoke('bim:clash-base64', files, options),
      convertDwgBase64: (file) => ipcRenderer.invoke('bim:convert-dwg-base64', file),
      hydraulics: (request) => ipcRenderer.invoke('bim:hydraulics', request),
      frame: (request) => ipcRenderer.invoke('bim:frame', request),
      exchange: (request) => ipcRenderer.invoke('bim:exchange', request),
      openStudio: (workspacePath) => ipcRenderer.invoke('cbim:open-studio', workspacePath),
      listWorkspaces: () => ipcRenderer.invoke('cbim:list-workspaces'),
      jobs: () => ipcRenderer.invoke('cbim:conversion-jobs'),
      cancel: id => ipcRenderer.invoke('bim:cancel',id),
      onProgress: (callback) => {
        const listener = (_event, value) => callback(value);
        ipcRenderer.on('bim:progress', listener);
        return () => ipcRenderer.removeListener('bim:progress', listener);
      },
    }
  });
} else if (locationInfo.protocol === 'http:' && locationInfo.hostname === '127.0.0.1') {
  // The main process checks this window's registered session and exact origin.
  contextBridge.exposeInMainWorld('studioNavigation', {
    returnToApp: () => ipcRenderer.invoke('cbim:return-to-app'),
    renderStudioIfc: (elementIds) => ipcRenderer.invoke('cbim:render-studio-ifc', elementIds)
  });
}
