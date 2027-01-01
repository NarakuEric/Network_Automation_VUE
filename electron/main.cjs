const { app, BrowserWindow, dialog, ipcMain, protocol, shell, net: electronNet } = require('electron');
const updater = require('./updater.cjs');
const { randomBytes } = require('node:crypto');
const { spawn } = require('node:child_process');
const net = require('node:net');
const path = require('node:path');
const fs = require('node:fs');
const http = require('node:http');
const { pathToFileURL } = require('node:url');

// 每次启动生成高熵本机 token，后端与渲染进程共享，阻止本机其它进程/网页未授权调用 API
const apiToken = randomBytes(32).toString('hex');

protocol.registerSchemesAsPrivileged([
  { scheme: 'naop', privileges: { secure: true, standard: true, supportFetchAPI: true } },
]);

const isDev = process.env.ELECTRON_DEV === '1';
const rootDir = path.join(__dirname, '..');
const backendDir = app.isPackaged ? path.join(process.resourcesPath, 'backend') : path.join(rootDir, 'backend');
const frontendDist = app.isPackaged ? path.join(process.resourcesPath, 'frontend', 'dist') : path.join(rootDir, 'frontend', 'dist');

let backendProc = null;
let backendPort = null;
let backendStopping = false;
let backendRestartTimer = null;
let backendRestartAttempts = 0;
let appQuitting = false;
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
      const req = http.get({
        host: '127.0.0.1', port, path: '/api/health/', timeout: 1500,
        headers: { 'X-NAOP-Token': apiToken },
      }, (res) => {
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
      if (Date.now() - start > timeoutMs) {
        return reject(new Error(`内嵌服务启动超时（${Math.round(timeoutMs / 1000)} 秒）`));
      }
      setTimeout(tick, 350);
    };
    tick();
  });
}

async function startBackend() {
  // 重启用同一端口，保证渲染进程持有的 apiBase 持续有效
  const port = backendPort || (process.env.NAOP_PORT ? Number(process.env.NAOP_PORT) : await pickPort());
  backendPort = port;
  const py = pythonExecutable();
  if (!fs.existsSync(py)) {
    throw new Error(`未找到 Python 解释器：${py}\n请先在 backend 目录执行 pip install -r requirements.txt`);
  }
  const userData = app.getPath('userData');
  const env = {
    ...process.env,
    NAOP_PORT: String(port),
    NAOP_EMBEDDED: '1',
    NAOP_API_TOKEN: apiToken,
    NAOP_DATA_DIR: userData,
    NAOP_MEDIA_ROOT: path.join(userData, 'media'),
    DJANGO_SETTINGS_MODULE: 'network_automation.settings',
    PYTHONUNBUFFERED: '1',
  };
  // 打包版将数据库放在 userData，避免 NSIS 覆盖升级时丢失设备与配置数据
  if (app.isPackaged) {
    const userDb = path.join(userData, 'db.sqlite3');
    const seedDb = path.join(backendDir, 'db.sqlite3');
    if (!fs.existsSync(userDb) && fs.existsSync(seedDb)) {
      fs.mkdirSync(path.dirname(userDb), { recursive: true });
      fs.copyFileSync(seedDb, userDb);
    }
    env.NAOP_DB_PATH = userDb;
  }
  backendProc = spawn(py, ['-m', 'daphne', '-b', '127.0.0.1', '-p', String(port), 'network_automation.asgi:application'], {
    cwd: backendDir,
    windowsHide: true,
    env,
  });
  let logs = '';
  const appendLog = (chunk) => {
    logs = (logs + chunk.toString()).slice(-8192);
  };
  const proc = backendProc;
  proc.stdout.on('data', appendLog);
  proc.stderr.on('data', appendLog);
  proc.on('exit', (code, signal) => {
    if (backendProc === proc) backendProc = null;
    if (backendStopping || appQuitting) return;
    // 非主动停止：自动重启内嵌服务并通知渲染进程，避免窗口活着但所有 API 失效
    scheduleBackendRestart(code, signal, logs);
  });
  await waitForHealth(port);
  backendRestartAttempts = 0;
  return port;
}

function scheduleBackendRestart(code, signal, logs) {
  if (appQuitting || backendStopping || backendRestartTimer) return;
  if (backendRestartAttempts >= 5) {
    if (mainWindow && !mainWindow.isDestroyed()) {
      dialog.showErrorBox('内嵌服务异常退出', `退出码：${code ?? signal}\n自动重启多次失败。\n\n${logs.slice(-1500)}`);
    }
    return;
  }
  backendRestartAttempts += 1;
  const delay = Math.min(8000, 1000 * backendRestartAttempts);
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send('naop:backend-restarting', { attempt: backendRestartAttempts, delay });
  }
  backendRestartTimer = setTimeout(async () => {
    backendRestartTimer = null;
    try {
      const port = await startBackend();
      const apiBase = `http://127.0.0.1:${port}`;
      if (mainWindow && !mainWindow.isDestroyed()) {
        mainWindow.webContents.send('naop:backend-ready', apiBase);
      }
    } catch (err) {
      scheduleBackendRestart('restart-failed', String(err && err.message || err), logs);
    }
  }, delay);
  backendRestartTimer.unref?.();
}

function stopBackend() {
  backendStopping = true;
  if (backendRestartTimer) {
    clearTimeout(backendRestartTimer);
    backendRestartTimer = null;
  }
  if (!backendProc) return;
  const proc = backendProc;
  backendProc = null;
  try {
    // 先尝试优雅关闭，超时后再强制结束子进程
    proc.kill('SIGTERM');
    const killTimer = setTimeout(() => {
      try {
        if (proc.exitCode === null) {
          if (process.platform === 'win32') {
            spawn('taskkill', ['/pid', String(proc.pid), '/T', '/F'], { windowsHide: true });
          } else {
            proc.kill('SIGKILL');
          }
        }
      } catch (_) { /* ignore */ }
    }, 3000);
    killTimer.unref();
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
      // token 不再通过渲染进程命令行传递（避免被本机其它进程读取），改为 preload 经 IPC 从主进程获取
      additionalArguments: [`--naop-api=${apiBase}`],
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  // 仅对本应用窗口放行剪贴板读取（终端右键「粘贴」需要）
  mainWindow.webContents.session.setPermissionRequestHandler((webContents, permission, callback) => {
    const allowed = webContents.id === mainWindow.webContents.id
      && (permission === 'clipboard-read' || permission === 'clipboard-sanitized-write');
    callback(allowed);
  });
  mainWindow.once('ready-to-show', () => mainWindow.show());
  mainWindow.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  mainWindow.webContents.on('will-navigate', (event, url) => {
    const allowed = url.startsWith('naop://app/')
      || (isDev && url.startsWith('http://127.0.0.1:5173'));
    if (!allowed) event.preventDefault();
  });
  mainWindow.on('closed', () => { mainWindow = null; });
  return mainWindow;
}

let initialUpdate = null;
let initialUpdateAt = 0;
async function silentCheckUpdate() {
  try {
    initialUpdate = await updater.checkOnline();
    initialUpdateAt = Date.now();
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send('naop:update-initial', initialUpdate);
    }
  } catch { /* 启动阶段静默失败，不打扰用户 */ }
}

// 渲染进程仅能通过 preload 的同步 IPC 获取 token，不再暴露在命令行参数里
ipcMain.on('naop:get-token', (event) => {
  const url = event.senderFrame?.url || event.sender?.getURL?.() || '';
  const trusted = url.startsWith('naop://app/') || (isDev && url.startsWith('http://127.0.0.1:5173'));
  event.returnValue = trusted ? apiToken : '';
});

ipcMain.handle('naop:update-info', () => updater.getInfo());
ipcMain.handle('naop:update-initial', async () => {
  if (initialUpdate && Date.now() - initialUpdateAt < 10 * 60 * 1000) return initialUpdate;
  await silentCheckUpdate();
  return initialUpdate;
});
ipcMain.handle('naop:update-check', async (_e, mode) => {
  if (mode === 'offline') return updater.pickOfflineManifest();
  return updater.checkOnline();
});
ipcMain.handle('naop:update-apply', (_e, manifest, kind) =>
  updater.applyUpdate(manifest, kind, (pct, stage) => {
    if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send('naop:update-progress', { pct, stage });
  })
);
ipcMain.handle('naop:update-pick-local', () => updater.pickLocalInstaller());
ipcMain.handle('naop:update-install-local', (_e, file) =>
  updater.installLocalUpdate(file, (pct, stage) => {
    if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send('naop:update-progress', { pct, stage });
  })
);
ipcMain.handle('naop:open-external', async (_e, url) => {
  try {
    const u = new URL(String(url));
    const allowed = ['github.com', 'www.emulatedlab.com', 'emulatedlab.com', 'creativecommons.org'];
    if (u.protocol !== 'https:' || !allowed.includes(u.hostname)) return false;
    await shell.openExternal(u.toString());
    return true;
  } catch { return false; }
});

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
        const base = path.resolve(frontendDist);
        const file = path.resolve(base, rel);
        const relative = path.relative(base, file);
        if (!relative || relative.startsWith('..') || path.isAbsolute(relative)) {
          return new Response('Forbidden', { status: 403 });
        }
        return electronNet.fetch(pathToFileURL(file).toString());
      });
      const port = await startBackend();
      const apiBase = `http://127.0.0.1:${port}`;
      const win = await createWindow(apiBase);
      void silentCheckUpdate();
      const url = isDev ? 'http://127.0.0.1:5173/' : 'naop://app/index.html';
      await win.loadURL(url);
      win.webContents.send('naop:backend-ready', apiBase);
    } catch (err) {
      dialog.showErrorBox('启动失败', String(err && err.message || err));
      app.quit();
    }
  });

  app.on('before-quit', () => { appQuitting = true; stopBackend(); });
  app.on('window-all-closed', () => {
    appQuitting = true;
    stopBackend();
    app.quit();
  });
}
