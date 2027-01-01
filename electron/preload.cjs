const { contextBridge, ipcRenderer } = require('electron');

const arg = process.argv.find((a) => a.startsWith('--naop-api='));
const apiBase = arg ? arg.slice('--naop-api='.length) : 'http://127.0.0.1:18765';
const wsBase = apiBase.replace(/^http/, 'ws');
// token 经主进程同步 IPC 获取，不再出现在渲染进程命令行中
let apiToken = '';
try { apiToken = ipcRenderer.sendSync('naop:get-token') || ''; } catch (_) { apiToken = ''; }

contextBridge.exposeInMainWorld('naop', {
  apiBase,
  wsBase,
  apiToken,
  isDesktop: true,
  openExternal: (url) => ipcRenderer.invoke('naop:open-external', url),
  onBackendRestart: (cb) => {
    const l = (_e, p) => cb(p);
    ipcRenderer.on('naop:backend-restarting', l);
    return () => ipcRenderer.removeListener('naop:backend-restarting', l);
  },
  update: {
    info: () => ipcRenderer.invoke('naop:update-info'),
    initial: () => ipcRenderer.invoke('naop:update-initial'),
    onInitial: (cb) => {
      const listener = (_e, r) => cb(r);
      ipcRenderer.on('naop:update-initial', listener);
      return () => ipcRenderer.removeListener('naop:update-initial', listener);
    },
    check: (mode = 'online') => ipcRenderer.invoke('naop:update-check', mode),
    apply: (manifest, kind) => ipcRenderer.invoke('naop:update-apply', manifest, kind),
    pickLocalInstaller: () => ipcRenderer.invoke('naop:update-pick-local'),
    installLocal: (file) => ipcRenderer.invoke('naop:update-install-local', file),
    onProgress: (cb) => {
      const listener = (_e, p) => cb(p);
      ipcRenderer.on('naop:update-progress', listener);
      return () => ipcRenderer.removeListener('naop:update-progress', listener);
    },
  },
});
