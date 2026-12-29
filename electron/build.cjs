/**
 * 打包 Windows 安装包：每次构建前删除 release/ 中的旧安装包与调试文件，
 * 确保只保留最新一份 exe 安装包（及 blockmap）。
 *
 * 对齐 EVE-NG Lab Exam 的做法：electron-builder 在独立暂存 output 目录构建，
 * 避免固定 win-unpacked 目录被占用或被系统删除保护拦截时卡住整个发版。
 */
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');

const root = path.join(__dirname, '..');
const releaseDir = path.join(root, 'release');

function cleanOldInstallers(keep = []) {
  if (!fs.existsSync(releaseDir)) return;
  for (const name of fs.readdirSync(releaseDir)) {
    if (keep.includes(name)) continue;
    if (name.endsWith('.exe') || name.endsWith('.blockmap') ||
        name === 'builder-debug.yml' || name === 'builder-effective-config.yaml') {
      fs.unlinkSync(path.join(releaseDir, name));
      console.log('[build] 已删除旧产物:', name);
    }
  }
}

function removeQuietly(target, label) {
  try {
    fs.rmSync(target, { recursive: true, force: true });
    return true;
  } catch (e) {
    console.log(`[build] 中间目录未能自动清理（${label}）: ${String(e.message).split('\n')[0]}`);
    return false;
  }
}

function run(cmd, args) {
  const res = spawnSync(cmd, args, { cwd: root, stdio: 'inherit', shell: process.platform === 'win32' });
  if (res.status !== 0) process.exit(res.status || 1);
}

cleanOldInstallers();
run('npm', ['test']);
run('npm', ['run', 'build:web']);

const stageOut = path.join(releaseDir, `.stage-${Date.now()}`);
const cfgPath = path.join(root, 'electron-builder.yml');
const tmpCfg = path.join(releaseDir, '.builder-stage.yml');
const stagePosix = stageOut.replace(/\\/g, '/');
const cfg = fs.readFileSync(cfgPath, 'utf8').replace(/^(\s*output\s*:\s*).*$/m, `$1${stagePosix}`);
fs.writeFileSync(tmpCfg, cfg);
try {
  run(path.join(root, 'node_modules', '.bin', 'electron-builder'), [
    '--win', '--publish', 'never', '--config', tmpCfg,
  ]);
} finally {
  try { fs.unlinkSync(tmpCfg); } catch { /* 忽略 */ }
}

// 校验安装产物包含内嵌 Python 解释器，避免 extraResources 过滤误伤导致启动失败
const bundledPython = path.join(stageOut, 'win-unpacked', 'resources', 'backend', '.venv', 'Scripts', 'python.exe');
if (!fs.existsSync(bundledPython)) {
  throw new Error('打包产物缺少内嵌 Python：resources/backend/.venv/Scripts/python.exe，请检查 electron-builder.yml 的 extraResources 过滤');
}

// 把新产物从暂存目录搬回 release/，再清理暂存与历史解包目录
const fresh = fs.readdirSync(stageOut).filter((f) => f.endsWith('.exe') || f.endsWith('.blockmap'));
for (const name of fresh) {
  fs.renameSync(path.join(stageOut, name), path.join(releaseDir, name));
}
cleanOldInstallers(fresh);
removeQuietly(stageOut, '本次暂存输出');
removeQuietly(path.join(releaseDir, 'win-unpacked'), '历史解包目录');

const artifacts = fs.readdirSync(releaseDir).filter((f) => f.endsWith('.exe'));
console.log('[build] 最终安装包:', artifacts.join(', ') || '(未生成)');
