const { contextBridge, ipcRenderer } = require('electron');

const arg = process.argv.find((a) => a.startsWith('--naop-api='));
const apiBase = arg ? arg.slice('--naop-api='.length) : 'http://127.0.0.1:18765';
const wsBase = apiBase.replace(/^http/, 'ws');

contextBridge.exposeInMainWorld('naop', {
  apiBase,
  wsBase,
  isDesktop: true,
  update: {
    info: () => ipcRenderer.invoke('naop:update-info'),
    check: (mode = 'online') => ipcRenderer.invoke('naop:update-check', mode),
    apply: (manifest, kind) => ipcRenderer.invoke('naop:update-apply', manifest, kind),
    rollback: () => ipcRenderer.invoke('naop:update-rollback'),
    onProgress: (cb) => {
      const listener = (_e, p) => cb(p);
      ipcRenderer.on('naop:update-progress', listener);
      return () => ipcRenderer.removeListener('naop:update-progress', listener);
    },
  },
});
