/**
 * 应用内更新中心（对齐 EVE-NG Lab Exam）：
 * 官方 GitHub Release 在线升级 + 从官方 Release 手动下载后「选择本地安装包」校验升级，
 * Ed25519 验签清单 + SHA-256/大小校验安装包 + 更新前备份数据。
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

/** 最近一次通过 Ed25519 验签的官方清单：GitHub 暂时不可达时仍能校验本地安装包 */
let cachedTrustedManifest = null;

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
    mode: 'installed',
    githubRepo: source.githubRepo || '',
    officialUrl: source.githubRepo ? `https://github.com/${source.githubRepo}` : '',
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
  const hasUpdate = cmpVersion(raw.version, info.version) > 0;
  return {
    version: raw.version,
    buildId: raw.buildId,
    builtAt: raw.builtAt,
    notes: raw.notes || '',
    signed: true,
    signatureVerified: true,
    keyId: raw.keyId,
    channel: 'github',
    sourceConfigured: true,
    channelState: hasUpdate ? 'ok' : 'same',
    currentVersion: info.version,
    officialUrl: info.officialUrl,
    hasUpdate,
    files: raw.files,
    downloads,
  };
}

async function checkOnline() {
  const info = getInfo();
  if (!source.githubRepo) {
    return {
      configured: false, channel: 'github', currentVersion: info.version, buildId: info.buildId,
      officialUrl: '', signatureVerified: false,
      message: '未配置在线更新仓库，可从官方 Release 页面下载安装包后手动升级',
    };
  }
  const api = (source.githubApi || 'https://api.github.com').replace(/\/+$/, '');
  let release = null;
  try {
    release = await httpJson(`${api}/repos/${source.githubRepo}/releases/latest`);
  } catch (_) { /* 还没有 Release 时尝试仓库内官方清单 */ }
  const assets = release?.assets || [];
  const mfAsset = assets.find((a) => a.name === 'latest.json' || a.name.endsWith('/latest.json'));
  const rawBase = (source.rawBase || 'https://raw.githubusercontent.com').replace(/\/+$/, '');
  const branch = source.rawBranch || 'main';
  const manifestPath = source.manifestPath || 'updates/latest.json';
  const rawUrl = `${rawBase}/${source.githubRepo}/${branch}/${manifestPath}`;
  let raw = null;
  let lastErr = null;
  if (mfAsset) {
    try { raw = await httpJson(mfAsset.browser_download_url); }
    catch (e) { lastErr = e; }
  }
  if (!raw) {
    try { raw = await httpJson(rawUrl); }
    catch (e) { lastErr = e; }
  }
  if (!raw) throw new Error(`获取官方更新清单失败：${lastErr?.message || '网络不可用'}`);
  const downloads = {};
  const tag = release?.tag_name || `${source.releaseTagPrefix || 'v'}${raw.version}`;
  const name = raw.files?.setup?.fileName;
  if (name) {
    // GitHub Release 会把资产文件名里的空格转成点号，匹配时两种写法都要兼容
    const sanitized = name.replace(/\s+/g, '.');
    const asset = assets.find((a) => a.name === name || a.name === sanitized);
    const urls = [];
    if (asset?.url) urls.push(asset.url);
    if (asset?.browser_download_url) urls.push(asset.browser_download_url);
    urls.push(`https://github.com/${source.githubRepo}/releases/download/${tag}/${encodeURIComponent(sanitized)}`);
    downloads.setup = { url: urls[0], urls, fileName: name };
  }
  const result = { configured: true, ...normalizeManifest(raw, { downloads }) };
  if (result.signatureVerified) cachedTrustedManifest = raw;
  return result;
}

function downloadHeaders(url) {
  // GitHub API 资产端点需要 Accept: application/octet-stream 才返回二进制；
  // 若沿用 JSON Accept 会拿到 1KB 左右的资产元数据，误存为 exe。
  const isAssetApi = /\/releases\/assets\/\d+/.test(url);
  return {
    'User-Agent': 'network-automation-updater',
    Accept: isAssetApi ? 'application/octet-stream' : '*/*',
  };
}

function checkDownloadResponse(res, expectedSize, isFetch = true) {
  if (isFetch ? !res.ok : (res.statusCode < 200 || res.statusCode >= 300)) {
    throw new Error(`下载失败 HTTP ${isFetch ? res.status : res.statusCode}`);
  }
  const ct = String(res.headers.get?.('content-type') || res.headers['content-type'] || '').toLowerCase();
  if (ct.includes('text/html') || ct.includes('application/json')) {
    throw new Error(`下载源返回了 ${ct}，不是安装包`);
  }
  const total = Number(res.headers.get?.('content-length') || res.headers['content-length'] || 0);
  if (expectedSize && total && total !== expectedSize) {
    throw new Error(`下载源大小与官方清单不一致：期望 ${expectedSize}，实际 ${total}`);
  }
  return total;
}

function checkDownloadedFile(dest, expectedSize) {
  const size = fs.statSync(dest).size;
  if (expectedSize && size !== expectedSize) {
    throw new Error(`下载不完整：期望 ${expectedSize} 字节，实际 ${size} 字节`);
  }
  const fd = fs.openSync(dest, 'r');
  const magic = Buffer.alloc(2);
  fs.readSync(fd, magic, 0, 2, 0);
  fs.closeSync(fd);
  if (magic[0] !== 0x4d || magic[1] !== 0x5a) {
    throw new Error('下载内容不是 Windows 可执行文件（MZ 头校验失败）');
  }
}

async function downloadFile(url, dest, onProgress, expectedSize = 0, redirects = 0) {
  if (redirects > 5) throw new Error('下载重定向次数过多');
  try { fs.unlinkSync(dest); } catch (_) {}
  const headers = downloadHeaders(url);
  if (electronNet?.fetch) {
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), 180000);
    try {
      const res = await electronNet.fetch(url, { headers, signal: ctl.signal });
      const total = checkDownloadResponse(res, expectedSize);
      let done = 0;
      const out = fs.createWriteStream(dest);
      try {
        const reader = res.body?.getReader?.();
        if (reader) {
          while (true) {
            const { done: end, value } = await reader.read();
            if (end) break;
            const buf = Buffer.from(value);
            done += buf.length;
            if (expectedSize && done > expectedSize) throw new Error('下载数据超过官方清单大小');
            onProgress?.(total ? Math.round(done / total * 100) : 0);
            if (!out.write(buf)) await new Promise((r) => out.once('drain', r));
          }
        } else {
          const buf = Buffer.from(await res.arrayBuffer());
          done = buf.length;
          if (expectedSize && done > expectedSize) throw new Error('下载数据超过官方清单大小');
          out.write(buf);
          onProgress?.(100);
        }
        await new Promise((resolve, reject) => {
          out.end(() => resolve(dest));
          out.on('error', reject);
        });
        checkDownloadedFile(dest, expectedSize);
        return dest;
      } catch (e) {
        out.destroy();
        try { fs.unlinkSync(dest); } catch (_) {}
        throw e;
      }
    } finally { clearTimeout(timer); }
  }
  return new Promise((resolve, reject) => {
    const attempt = (u, n = 0) => {
      if (n > 5) return reject(new Error('下载重定向次数过多'));
      const mod = u.startsWith('https:') ? https : http;
      const req = mod.get(u, { headers: downloadHeaders(u) }, (res) => {
        if (res.statusCode >= 300 && res.statusCode < 400 && res.headers.location) {
          res.resume();
          return attempt(new URL(res.headers.location, u).toString(), n + 1);
        }
        let total = 0;
        try { total = checkDownloadResponse(res, expectedSize, false); }
        catch (e) { res.resume(); return reject(e); }
        let done = 0;
        const out = fs.createWriteStream(dest);
        const fail = (e) => {
          req.destroy();
          res.destroy();
          out.destroy();
          try { fs.unlinkSync(dest); } catch (_) {}
          reject(e);
        };
        res.on('data', (c) => {
          done += c.length;
          if (expectedSize && done > expectedSize) return fail(new Error('下载数据超过官方清单大小'));
          onProgress?.(total ? Math.round(done / total * 100) : 0);
        });
        res.pipe(out);
        out.on('finish', () => {
          out.close(() => {
            try { checkDownloadedFile(dest, expectedSize); resolve(dest); }
            catch (e) { try { fs.unlinkSync(dest); } catch (_) {} reject(e); }
          });
        });
        out.on('error', fail);
      });
      req.on('error', (e) => { try { fs.unlinkSync(dest); } catch (_) {} reject(e); });
      req.setTimeout(120000, () => req.destroy(new Error('下载超时')));
    };
    attempt(url);
  });
}

function copyDirRecursive(src, dest) {
  if (!fs.existsSync(src)) return;
  fs.mkdirSync(dest, { recursive: true });
  for (const entry of fs.readdirSync(src, { withFileTypes: true })) {
    const from = path.join(src, entry.name);
    const to = path.join(dest, entry.name);
    if (entry.isDirectory()) copyDirRecursive(from, to);
    else fs.copyFileSync(from, to);
  }
}

function backupUserData() {
  const userData = app.getPath('userData');
  const backupRoot = path.join(userData, 'update-backups');
  const ts = new Date().toISOString().replace(/[:.]/g, '-');
  const dir = path.join(backupRoot, ts);
  fs.mkdirSync(dir, { recursive: true });
  const files = [];
  const userDb = path.join(userData, 'db.sqlite3');
  const legacyBackend = path.join(app.isPackaged ? process.resourcesPath : rootDir, 'backend');
  const legacyDb = path.join(legacyBackend, 'db.sqlite3');
  for (const db of [userDb, legacyDb]) {
    if (!fs.existsSync(db)) continue;
    const name = files.includes('db.sqlite3') ? 'db-legacy.sqlite3' : 'db.sqlite3';
    fs.copyFileSync(db, path.join(dir, name));
    files.push(name);
  }
  // 密钥文件与备份目录必须随升级保留，否则设备密码无法解密或配置备份丢失
  for (const name of ['secrets.json', 'known_hosts']) {
    const src = path.join(userData, name);
    if (fs.existsSync(src)) {
      fs.copyFileSync(src, path.join(dir, name));
      files.push(name);
    }
  }
  const userMedia = path.join(userData, 'media');
  if (fs.existsSync(userMedia)) {
    copyDirRecursive(userMedia, path.join(dir, 'media'));
    files.push('media/');
  }
  const legacyMedia = path.join(legacyBackend, 'media');
  if (fs.existsSync(legacyMedia)) {
    copyDirRecursive(legacyMedia, path.join(dir, 'media-legacy'));
    files.push('media-legacy/');
  }
  // 从旧版（数据在安装目录）升级时，把旧数据迁入 userData 供新版读取
  if (!fs.existsSync(userDb) && fs.existsSync(legacyDb)) {
    fs.copyFileSync(legacyDb, userDb);
  }
  if (!fs.existsSync(userMedia) && fs.existsSync(legacyMedia)) {
    copyDirRecursive(legacyMedia, userMedia);
  }
  pruneBackupDirs(backupRoot, 3);
  return { dir, files };
}

/** 仅保留最近 N 次升级前的备份，避免 update-backups 长期累积占用磁盘 */
function pruneBackupDirs(backupRoot, keep = 3) {
  try {
    if (!fs.existsSync(backupRoot)) return;
    const dirs = fs.readdirSync(backupRoot, { withFileTypes: true })
      .filter((e) => e.isDirectory())
      .map((e) => e.name)
      .sort()
      .reverse();
    for (const name of dirs.slice(keep)) {
      fs.rmSync(path.join(backupRoot, name), { recursive: true, force: true });
    }
  } catch { /* 清理失败不影响升级流程 */ }
}

/** 优先 SHA-512（对齐 Lab Exam），兼容旧清单 SHA-256；流式哈希避免整包读入内存 */
function verifyInstallerFile(file, expected) {
  if (!expected) return;
  const size = fs.statSync(file).size;
  if (expected.size && size !== expected.size) {
    throw new Error(`安装包大小与官方清单不一致：期望 ${expected.size}，实际 ${size}`);
  }
  const alg = expected.sha512 ? 'sha512' : (expected.sha256 ? 'sha256' : null);
  if (!alg) return;
  const want = (expected.sha512 || expected.sha256).toLowerCase();
  const hash = createHash(alg);
  const fd = fs.openSync(file, 'r');
  const buf = Buffer.allocUnsafe(1024 * 1024);
  try {
    let read;
    while ((read = fs.readSync(fd, buf, 0, buf.length, null)) > 0) {
      hash.update(buf.subarray(0, read));
    }
  } finally {
    fs.closeSync(fd);
  }
  const actual = hash.digest('hex');
  if (actual !== want) {
    throw new Error(`${alg.toUpperCase()} 校验失败：期望 ${want.slice(0, 16)}…，实际 ${actual.slice(0, 16)}…`);
  }
}

/** 对齐 Lab Exam：延迟 2 秒释放运行文件，再以 /S 静默执行 NSIS 升级并退出 */
function launchInstaller(file, onProgress) {
  onProgress?.(100, '正在启动升级安装，应用即将退出…');
  setTimeout(() => {
    const child = spawn(file, ['/S'], { detached: true, stdio: 'ignore', windowsHide: true });
    child.once('error', (err) => console.error('[updater] 启动安装程序失败：', err));
    child.unref();
    app.exit(0);
  }, 2000);
}

async function applyUpdate(manifest, _kind, onProgress) {
  const dl = manifest.downloads?.setup;
  if (!dl) throw new Error('当前更新源未提供安装版安装包');
  const expected = manifest.files?.setup;
  let file = dl.file;
  if (!file) {
    const tmp = path.join(app.getPath('temp'), `naop-update-${manifest.version}-setup.exe`);
    const urls = [...new Set([...(dl.urls || []), dl.url].filter(Boolean))];
    let lastErr = null;
    for (const url of urls) {
      try {
        onProgress?.(0, '下载中');
        file = await downloadFile(url, tmp, (pct) => onProgress?.(pct, '下载中'), expected?.size || 0);
        break;
      } catch (e) { lastErr = e; }
    }
    if (!file) throw new Error(`所有官方下载通道均失败：${lastErr?.message || '网络不可用'}`);
  }
  onProgress?.(100, '校验安装包');
  verifyInstallerFile(file, expected);
  const backup = backupUserData();
  launchInstaller(file, onProgress);
  return { ok: true, action: 'installing', backup: backup.dir, message: '安装包已通过官方校验，应用即将退出并自动完成升级…' };
}

/** 对齐 Lab Exam：从官方 Release 页面手动下载安装包后，由已验签清单校验并升级 */
async function pickLocalInstaller() {
  const r = await dialog.showOpenDialog({
    title: '选择从官方 Release 页面下载的安装包',
    properties: ['openFile'],
    filters: [{ name: '安装包', extensions: ['exe'] }],
  });
  if (r.canceled || !r.filePaths.length) return null;
  return r.filePaths[0];
}

async function installLocalUpdate(filePath, onProgress) {
  if (!filePath || !fs.existsSync(filePath)) throw new Error('找不到所选安装包');
  // 优先复用启动/检查时缓存的已验签清单，GitHub 暂时不可达也能校验本地安装包
  let raw = cachedTrustedManifest;
  if (!raw) {
    const checked = await checkOnline();
    if (!checked.signed) throw new Error('尚未取得已验签的官方更新清单，请先点「重新检查」');
    raw = cachedTrustedManifest;
  }
  if (!raw) throw new Error('尚未取得已验签的官方更新清单，请先点「重新检查」');
  const name = path.basename(filePath);
  const expected = raw.files?.setup;
  const target = expected?.fileName;
  if (!target || (name !== target && name !== target.replace(/\s+/g, '.'))) {
    throw new Error('所选文件与官方清单中的安装包名称不匹配，请从官方 Release 页面下载');
  }
  onProgress?.(100, '校验本地安装包');
  verifyInstallerFile(filePath, expected);
  const backup = backupUserData();
  launchInstaller(filePath, onProgress);
  return { ok: true, action: 'installing', backup: backup.dir, message: '本地安装包已通过官方校验，应用即将退出并自动完成升级…' };
}

module.exports = {
  getInfo, checkOnline, pickLocalInstaller, installLocalUpdate, applyUpdate, verifyInstallerFile, downloadFile,
};
