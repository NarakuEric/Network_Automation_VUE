/**
 * 统一发版（对齐 EVE-NG Lab Exam 的发布节奏）：
 *   npm run release                     # 自动递增 patch、构建双 exe、生成签名清单、清旧包
 *   NAOP_VERSION=2.0.0 npm run release   # 指定精确版本（大版本里程碑）
 *   NAOP_PUBLISH=1 npm run release       # 配置好 GitHub 仓库后顺带发布 Release
 */
const { spawnSync } = require('node:child_process');
const { createHash } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

const root = path.join(__dirname, '..');
const pkgPath = path.join(root, 'package.json');
const releaseDir = path.join(root, 'release');
const updatesDir = path.join(root, 'updates');
const { getBuildMeta, writeBuildInfo } = require('../build-meta.cjs');
const { signManifest } = require('./sign-manifest.cjs');

function cmpVersion(a, b) {
  const x = String(a || '0.0.0').split('.').map(Number);
  const y = String(b || '0.0.0').split('.').map(Number);
  return (x[0] - y[0]) || (x[1] - y[1]) || (x[2] - y[2]);
}

function bumpVersion() {
  const pkg = JSON.parse(fs.readFileSync(pkgPath, 'utf8'));
  let published = '';
  try {
    published = JSON.parse(fs.readFileSync(path.join(updatesDir, 'latest.json'), 'utf8')).version || '';
  } catch { /* 首次发布 */ }
  const exact = process.env.NAOP_VERSION;
  if (exact) {
    if (!/^\d+\.\d+\.\d+$/.test(exact)) throw new Error(`NAOP_VERSION 格式无效：${exact}`);
    if (cmpVersion(exact, published) <= 0) throw new Error(`指定版本 ${exact} 未高于已发布版本 ${published}，拒绝降级发布`);
    pkg.version = exact;
  } else {
    const base = cmpVersion(published, pkg.version) > 0 ? published : pkg.version;
    const parts = String(base).split('.').map(Number);
    parts[2] = (parts[2] || 0) + 1;
    pkg.version = parts.slice(0, 3).join('.');
  }
  fs.writeFileSync(pkgPath, JSON.stringify(pkg, null, 2) + '\n');
  return pkg.version;
}

function run(cmd, args = []) {
  const r = spawnSync(cmd, args, { cwd: root, stdio: 'inherit', shell: process.platform === 'win32', env: process.env });
  if (r.status !== 0) process.exit(r.status || 1);
}

function sha(buf, alg) {
  return createHash(alg).update(buf).digest('hex');
}

function latestNotes() {
  try {
    const log = fs.readFileSync(path.join(root, 'CHANGELOG.md'), 'utf8');
    const m = log.match(/##[^\n]*\n([\s\S]*?)(?=\n## |$)/);
    return m ? m[1].trim().slice(0, 600) : '';
  } catch { return ''; }
}

const version = bumpVersion();
const meta = getBuildMeta();
process.env.NAOP_BUILD_ID = meta.buildId;
process.env.NAOP_STAMP = meta.stamp;
console.log(`\n=== Network Automation 统一发布 ${meta.buildId} ===\n`);

// 构建双 exe + 清理旧包
run('node', [path.join(root, 'electron', 'build.cjs')]);
writeBuildInfo(path.join(root, 'release'));
writeBuildInfo(path.join(root, 'frontend', 'dist'));

const setupName = `Network Automation Setup ${version}.exe`;
const portableName = `Network Automation ${version}.exe`;
function fileInfo(name) {
  const p = path.join(releaseDir, name);
  if (!fs.existsSync(p)) throw new Error(`缺少构建产物：${p}`);
  const buf = fs.readFileSync(p);
  return { fileName: name, size: buf.length, sha256: sha(buf, 'sha256'), sha512: sha(buf, 'sha512') };
}

const source = JSON.parse(fs.readFileSync(path.join(root, 'update-source.json'), 'utf8'));
const manifest = {
  version,
  buildId: meta.buildId,
  builtAt: meta.builtAt,
  notes: latestNotes(),
  githubRepo: source.githubRepo || '',
  files: {
    setup: fileInfo(setupName),
    portable: fileInfo(portableName),
  },
};

fs.mkdirSync(updatesDir, { recursive: true });
const { manifest: signed, signed: ok, reason } = signManifest(manifest);
const manifestPath = path.join(updatesDir, 'latest.json');
fs.writeFileSync(manifestPath, JSON.stringify(signed, null, 2) + '\n');
console.log(`\n[release] 更新清单：updates/latest.json（${ok ? `Ed25519 已签名 · ${signed.keyId}` : reason}）`);
console.log(`[release] 安装版：release/${setupName} (${signed.files.setup.size} B, sha256 ${signed.files.setup.sha256.slice(0, 16)}…)`);
console.log(`[release] 便携版：release/${portableName} (${signed.files.portable.size} B, sha256 ${signed.files.portable.sha256.slice(0, 16)}…)`);

if (process.env.NAOP_PUBLISH === '1' && source.githubRepo) {
  run('node', [path.join(root, 'scripts', 'publish-github.cjs')]);
} else if (!source.githubRepo) {
  console.log('[release] update-source.json 未配置 githubRepo，跳过 GitHub Release 上传；可在应用内使用离线更新包。');
}

console.log(`\n=== 发布完成 ${meta.buildId} ===`);
