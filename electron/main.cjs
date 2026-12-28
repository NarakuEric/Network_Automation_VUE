const { app, BrowserWindow, dialog, ipcMain, protocol, net: electronNet } = require('electron');
const updater = require('./updater.cjs');
const { spawn } = require('node:child_process');
const net = require('node:net');
const path = require('node:path');
const fs = require('node:fs');
const http = require('node:http');
const { pathToFileURL } = require('node:url');

protocol.registerSchemesAsPrivileged([
  { scheme: 'naop', privileges: { secure: true, standard: true, supportFetchAPI: true, bypassCSP: true } },
]);

const isDev = process.env.ELECTRON_DEV === '1';
const rootDir = path.join(__dirname, '..');
const backendDir = app.isPackaged ? path.join(process.resourcesPath, 'backend') : path.join(rootDir, 'backend');
const frontendDist = app.isPackaged ? path.join(process.resourcesPath, 'frontend', 'dist') : path.join(rootDir, 'frontend', 'dist');

let backendProc = null;
let mainWindow = null;

function pickPort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.on('error', reject);
    srv.listen(0, '127.0.0.1', () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
  });
}

function pythonExecutable() {
  if (process.env.NAOP_PYTHON) return process.env.NAOP_PYTHON;
  return process.platform === 'win32'
    ? path.join(backendDir, '.venv', 'Scripts', 'python.exe')
    : path.join(backendDir, '.venv', 'bin', 'python');
}

function waitForHealth(port, timeoutMs = 30000) {
  const start = Date.now();
  return new Promise((resolve, reject) => {
    const tick = () => {
      const req = http.get({ host: '127.0.0.1', port, path: '/api/health/', timeout: 1500 }, (res) => {
        let body = '';
        res.on('data', (c) => { body += c; });
        res.on('end', () => {
          try {
            const json = JSON.parse(body);
            if (json.ok) return resolve();
          } catch (_) { /* ignore */ }
          retry();
        });
      });
      req.on('error', retry);
      req.on('timeout', () => { req.destroy(); retry(); });
    };
    const retry = () => {
      if (Date.now() - start > timeoutMs) return reject(new Error('内嵌服务启动超时（30 秒）'));
      setTimeout(tick, 350);
    };
    tick();
  });
}

async function startBackend() {
  const port = process.env.NAOP_PORT ? Number(process.env.NAOP_PORT) : await pickPort();
  const py = pythonExecutable();
  if (!fs.existsSync(py)) {
    throw new Error(`未找到 Python 解释器：${py}\n请先在 backend 目录执行 pip install -r requirements.txt`);
  }
  backendProc = spawn(py, ['-m', 'daphne', '-b', '127.0.0.1', '-p', String(port), 'network_automation.asgi:application'], {
    cwd: backendDir,
    windowsHide: true,
    env: {
      ...process.env,
      NAOP_PORT: String(port),
      DJANGO_SETTINGS_MODULE: 'network_automation.settings',
      PYTHONUNBUFFERED: '1',
    },
  });
  let logs = '';
  backendProc.stdout.on('data', (d) => { logs += d.toString(); });
  backendProc.stderr.on('data', (d) => { logs += d.toString(); });
  backendProc.on('exit', (code) => {
    if (code && code !== 0 && mainWindow && !mainWindow.isDestroyed()) {
      dialog.showErrorBox('内嵌服务异常退出', `退出码：${code}\n\n${logs.slice(-1500)}`);
    }
  });
  await waitForHealth(port);
  return port;
}

function stopBackend() {
  if (!backendProc) return;
  const proc = backendProc;
  backendProc = null;
  try {
    if (process.platform === 'win32') {
      spawn('taskkill', ['/pid', String(proc.pid), '/T', '/F'], { windowsHide: true });
    } else {
      proc.kill('SIGTERM');
    }
  } catch (_) { /* ignore */ }
}

async function createWindow(apiBase) {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1024,
    minHeight: 680,
    title: 'Network Automation · 网络自动化运维平台',
    icon: app.isPackaged
      ? path.join(process.resourcesPath, 'frontend', 'dist', 'favicon.png')
      : path.join(rootDir, 'frontend', 'public', 'favicon.png'),
    autoHideMenuBar: true,
    show: false,
    webPreferences: {
      additionalArguments: [`--naop-api=${apiBase}`],
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
    },
  });
  mainWindow.once('ready-to-show', () => mainWindow.show());
  mainWindow.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  mainWindow.webContents.on('will-navigate', (event, url) => {
    if (!url.startsWith('naop://app/') && !url.startsWith('http://127.0.0.1:5173')) event.preventDefault();
  });
  mainWindow.on('closed', () => { mainWindow = null; });
  return mainWindow;
}

ipcMain.handle('naop:update-info', () => updater.getInfo());
ipcMain.handle('naop:update-check', async (_e, mode) => {
  if (mode === 'offline') return updater.pickOfflineManifest();
  return updater.checkOnline();
});
ipcMain.handle('naop:update-apply', (_e, manifest, kind) =>
  updater.applyUpdate(manifest, kind, (pct, stage) => {
    if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send('naop:update-progress', { pct, stage });
  })
);
ipcMain.handle('naop:update-rollback', () => updater.rollback());

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });

  app.whenReady().then(async () => {
    try {
      protocol.handle('naop', (request) => {
        const u = new URL(request.url);
        const rel = decodeURIComponent(u.pathname).replace(/^\/+/, '') || 'index.html';
        const file = path.resolve(frontendDist, rel);
        if (!file.startsWith(path.resolve(frontendDist))) {
          return new Response('Forbidden', { status: 403 });
        }
        return electronNet.fetch(pathToFileURL(file).toString());
      });
      const port = await startBackend();
      const apiBase = `http://127.0.0.1:${port}`;
      const win = await createWindow(apiBase);
      const url = isDev ? 'http://127.0.0.1:5173/' : 'naop://app/index.html';
      await win.loadURL(url);
      win.webContents.send('naop:backend-ready', apiBase);
    } catch (err) {
      dialog.showErrorBox('启动失败', String(err && err.message || err));
      app.quit();
    }
  });

  app.on('before-quit', stopBackend);
  app.on('window-all-closed', () => {
    stopBackend();
    app.quit();
  });
}
