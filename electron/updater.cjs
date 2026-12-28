/**
 * 应用内更新中心：在线 GitHub Release 与本地离线包双通道，
 * Ed25519 验签清单 + SHA-256 校验安装包 + 更新前备份数据，便携版支持回滚。
 */
const { app, dialog, net: electronNet } = require('electron');
const { spawn } = require('node:child_process');
const { createHash } = require('node:crypto');
const fs = require('node:fs');
const http = require('node:http');
const https = require('node:https');
const os = require('node:os');
const path = require('node:path');

const { verifyManifest, publicKeyInfo } = require('../scripts/sign-manifest.cjs');

const rootDir = path.join(__dirname, '..');
const source = (() => {
  try { return JSON.parse(fs.readFileSync(path.join(rootDir, 'update-source.json'), 'utf8')); }
  catch { return {}; }
})();

function readBuildInfo() {
  const p = app.isPackaged
    ? path.join(process.resourcesPath, 'frontend', 'dist', 'build-info.json')
    : path.join(rootDir, 'frontend', 'dist', 'build-info.json');
  try { return JSON.parse(fs.readFileSync(p, 'utf8')); }
  catch { return { version: app.getVersion(), buildId: app.getVersion() }; }
}

function getInfo() {
  const bi = readBuildInfo();
  return {
    version: app.getVersion() || bi.version,
    buildId: bi.buildId,
    builtAt: bi.builtAt || '',
    mode: process.env.PORTABLE_EXECUTABLE_FILE ? 'portable' : 'installed',
    githubRepo: source.githubRepo || '',
    keyId: publicKeyInfo().keyId,
  };
}

function cmpVersion(a, b) {
  const x = String(a || '0.0.0').split('.').map(Number);
  const y = String(b || '0.0.0').split('.').map(Number);
  return (x[0] - y[0]) || (x[1] - y[1]) || (x[2] - y[2]);
}

const FETCH_HEADERS = { 'User-Agent': 'network-automation-updater', Accept: 'application/vnd.github+json' };

/** 优先用 Electron net.fetch（跟随系统代理 / WPAD / PAC），否则回退 Node https */
async function httpJson(url, redirects = 0) {
  if (redirects > 5) throw new Error('重定向次数过多');
  if (electronNet?.fetch) {
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), 15000);
    try {
      const res = await electronNet.fetch(url, { headers: FETCH_HEADERS, signal: ctl.signal });
      const body = await res.text();
      if (!res.ok) throw new Error(`HTTP ${res.status}：${body.slice(0, 160)}`);
      try { return JSON.parse(body); } catch { throw new Error('响应不是合法 JSON'); }
    } finally { clearTimeout(timer); }
  }
  return new Promise((resolve, reject) => {
    const mod = url.startsWith('https:') ? https : http;
    const req = mod.get(url, { headers: FETCH_HEADERS }, (res) => {
      if (res.statusCode >= 300 && res.statusCode < 400 && res.headers.location) {
        res.resume();
        return httpJson(new URL(res.headers.location, url).toString(), redirects + 1).then(resolve, reject);
      }
      let body = '';
      res.on('data', (c) => { body += c; });
      res.on('end', () => {
        if (res.statusCode < 200 || res.statusCode >= 300) return reject(new Error(`HTTP ${res.statusCode}：${body.slice(0, 160)}`));
        try { resolve(JSON.parse(body)); } catch { reject(new Error('响应不是合法 JSON')); }
      });
    });
    req.on('error', reject);
    req.setTimeout(12000, () => req.destroy(new Error('请求超时')));
  });
}

function normalizeManifest(raw, opts = {}) {
  const v = verifyManifest(raw);
  if (!v.ok) throw new Error(v.reason);
  const info = getInfo();
  const downloads = { ...(opts.downloads || {}) };
  return {
    version: raw.version,
    buildId: raw.buildId,
    builtAt: raw.builtAt,
    notes: raw.notes || '',
    signed: true,
    keyId: raw.keyId,
    hasUpdate: cmpVersion(raw.version, info.version) > 0,
    files: raw.files,
    downloads,
  };
}

async function checkOnline() {
  const info = getInfo();
  if (!source.githubRepo) {
    return { configured: false, currentVersion: info.version, buildId: info.buildId, message: '未配置在线更新仓库，可使用本地离线更新包' };
  }
  const api = (source.githubApi || 'https://api.github.com').replace(/\/+$/, '');
  let release = null;
  try {
    release = await httpJson(`${api}/repos/${source.githubRepo}/releases/latest`);
  } catch (_) { /* 还没有 Release 时尝试仓库内官方清单 */ }
  const assets = release?.assets || [];
  const mfAsset = assets.find((a) => a.name === 'latest.json' || a.name.endsWith('/latest.json'));
  let raw = null;
  if (mfAsset) {
    raw = await httpJson(mfAsset.browser_download_url);
  } else {
    const rawBase = (source.rawBase || 'https://raw.githubusercontent.com').replace(/\/+$/, '');
    const branch = source.rawBranch || 'main';
    const manifestPath = source.manifestPath || 'updates/latest.json';
    raw = await httpJson(`${rawBase}/${source.githubRepo}/${branch}/${manifestPath}`);
  }
  const downloads = {};
  const tag = release?.tag_name || `${source.releaseTagPrefix || 'v'}${raw.version}`;
  for (const kind of ['setup', 'portable']) {
    const name = raw.files?.[kind]?.fileName;
    if (!name) continue;
    // GitHub Release 会把资产文件名里的空格转成点号，匹配时两种写法都要兼容
    const sanitized = name.replace(/\s+/g, '.');
    const asset = assets.find((a) => a.name === name || a.name === sanitized);
    downloads[kind] = asset
      ? { url: asset.browser_download_url, fileName: name }
      : { url: `https://github.com/${source.githubRepo}/releases/download/${tag}/${encodeURIComponent(sanitized)}`, fileName: name };
  }
  return { configured: true, ...normalizeManifest(raw, { downloads }) };
}

function checkOffline(manifestPath) {
  if (!manifestPath || !fs.existsSync(manifestPath)) throw new Error('找不到离线更新清单 latest.json');
  const raw = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
  const dir = path.dirname(manifestPath);
  const downloads = {};
  for (const kind of ['setup', 'portable']) {
    const name = raw.files?.[kind]?.fileName;
    if (!name) continue;
    const p = path.join(dir, name);
    if (fs.existsSync(p)) downloads[kind] = { file: p, fileName: name };
  }
  return normalizeManifest(raw, { downloads });
}

async function pickOfflineManifest() {
  const r = await dialog.showOpenDialog({
    title: '选择离线更新清单 latest.json',
    properties: ['openFile'],
    filters: [{ name: '更新清单', extensions: ['json'] }],
  });
  if (r.canceled || !r.filePaths.length) return null;
  return checkOffline(r.filePaths[0]);
}

async function downloadFile(url, dest, onProgress, redirects = 0) {
  if (redirects > 5) throw new Error('下载重定向次数过多');
  if (electronNet?.fetch) {
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), 180000);
    try {
      const res = await electronNet.fetch(url, { headers: FETCH_HEADERS, signal: ctl.signal });
      if (!res.ok) throw new Error(`下载失败 HTTP ${res.status}`);
      const total = Number(res.headers.get('content-length') || 0);
      let done = 0;
      const out = fs.createWriteStream(dest);
      const reader = res.body?.getReader?.();
      if (reader) {
        while (true) {
          const { done: end, value } = await reader.read();
          if (end) break;
          const buf = Buffer.from(value);
          done += buf.length;
          onProgress?.(total ? Math.round(done / total * 100) : 0);
          if (!out.write(buf)) await new Promise((r) => out.once('drain', r));
        }
      } else {
        out.write(Buffer.from(await res.arrayBuffer()));
        onProgress?.(100);
      }
      await new Promise((resolve, reject) => {
        out.end(() => resolve(dest));
        out.on('error', reject);
      });
      return dest;
    } finally { clearTimeout(timer); }
  }
  return new Promise((resolve, reject) => {
    const attempt = (u, n = 0) => {
      if (n > 5) return reject(new Error('下载重定向次数过多'));
      const mod = u.startsWith('https:') ? https : http;
      const req = mod.get(u, { headers: FETCH_HEADERS }, (res) => {
        if (res.statusCode >= 300 && res.statusCode < 400 && res.headers.location) {
          res.resume();
          return attempt(new URL(res.headers.location, u).toString(), n + 1);
        }
        if (res.statusCode !== 200) {
          res.resume();
          return reject(new Error(`下载失败 HTTP ${res.statusCode}`));
        }
        const total = Number(res.headers['content-length'] || 0);
        let done = 0;
        const out = fs.createWriteStream(dest);
        res.on('data', (c) => {
          done += c.length;
          onProgress?.(total ? Math.round(done / total * 100) : 0);
        });
        res.pipe(out);
        out.on('finish', () => out.close(() => resolve(dest)));
        out.on('error', reject);
      });
      req.on('error', reject);
      req.setTimeout(120000, () => req.destroy(new Error('下载超时')));
    };
    attempt(url);
  });
}

function backupUserData() {
  const backupRoot = path.join(app.getPath('userData'), 'update-backups');
  const ts = new Date().toISOString().replace(/[:.]/g, '-');
  const dir = path.join(backupRoot, ts);
  fs.mkdirSync(dir, { recursive: true });
  const files = [];
  const db = path.join(app.isPackaged ? process.resourcesPath : rootDir, 'backend', 'db.sqlite3');
  if (fs.existsSync(db)) {
    fs.copyFileSync(db, path.join(dir, 'db.sqlite3'));
    files.push('db.sqlite3');
  }
  return { dir, files };
}

function verifyFileSha256(file, expected) {
  const actual = createHash('sha256').update(fs.readFileSync(file)).digest('hex');
  if (expected && actual.toLowerCase() !== expected.toLowerCase()) {
    throw new Error(`SHA-256 校验失败：期望 ${expected.slice(0, 16)}…，实际 ${actual.slice(0, 16)}…`);
  }
}

async function applyUpdate(manifest, kind, onProgress) {
  if (!['setup', 'portable'].includes(kind)) throw new Error('未知更新包类型');
  const dl = manifest.downloads?.[kind];
  if (!dl) throw new Error(`当前更新源未提供 ${kind === 'setup' ? '安装版' : '便携版'} 安装包`);
  const expected = manifest.files?.[kind]?.sha256;
  let file = dl.file;
  if (!file) {
    const tmp = path.join(os.tmpdir(), `naop-update-${manifest.version}-${kind}.exe`);
    onProgress?.(0, '下载中');
    file = await downloadFile(dl.url, tmp, (pct) => onProgress?.(pct, '下载中'));
  }
  onProgress?.(100, '校验安装包');
  verifyFileSha256(file, expected);
  const backup = backupUserData();

  const info = getInfo();
  if (info.mode === 'portable' && kind === 'portable') {
    const stub = process.env.PORTABLE_EXECUTABLE_FILE;
    if (!stub || !fs.existsSync(stub)) throw new Error('无法确定便携版主程序路径，请手动替换 exe');
    const bak = `${stub}.bak-${Date.now()}`;
    fs.copyFileSync(stub, bak);
    fs.writeFileSync(path.join(backup.dir, 'rollback.json'), JSON.stringify({ stub, bak, version: info.version }, null, 2));
    fs.copyFileSync(file, stub);
    const child = spawn(stub, [], { detached: true, stdio: 'ignore', windowsHide: false });
    child.unref();
    setTimeout(() => app.exit(0), 600);
    return { action: 'restarting', backup: backup.dir, message: '已备份并替换为新便携版，正在重新启动…' };
  }

  // 安装版或便携版下选择安装版：交给 NSIS 覆盖升级，退出当前进程避免占用文件
  const args = info.mode === 'installed' ? ['/S'] : [];
  const child = spawn(file, args, { detached: true, stdio: 'ignore', windowsHide: false });
  child.unref();
  setTimeout(() => app.exit(0), 600);
  return { action: 'installing', backup: backup.dir, message: '已备份数据库，正在执行安装升级…' };
}

function rollback() {
  const backupRoot = path.join(app.getPath('userData'), 'update-backups');
  if (!fs.existsSync(backupRoot)) throw new Error('没有可回滚的备份');
  const dirs = fs.readdirSync(backupRoot).sort().reverse();
  for (const d of dirs) {
    const rp = path.join(backupRoot, d, 'rollback.json');
    if (!fs.existsSync(rp)) continue;
    const { stub, bak } = JSON.parse(fs.readFileSync(rp, 'utf8'));
    if (!fs.existsSync(bak)) continue;
    fs.copyFileSync(bak, stub);
    const child = spawn(stub, [], { detached: true, stdio: 'ignore' });
    child.unref();
    setTimeout(() => app.exit(0), 600);
    return { ok: true, message: '已恢复上一版本便携版并重新启动' };
  }
  throw new Error('未找到便携版回滚记录（安装版请通过系统卸载/重装回退）');
}

module.exports = { getInfo, checkOnline, checkOffline, pickOfflineManifest, applyUpdate, rollback, verifyFileSha256 };
