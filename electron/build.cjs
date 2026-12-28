/**
 * 打包 Windows 安装包：每次构建前删除 release/ 中的旧安装包与调试文件，
 * 确保只保留最新一份 exe 安装包（及 blockmap）。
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

function run(cmd, args) {
  const res = spawnSync(cmd, args, { cwd: root, stdio: 'inherit', shell: process.platform === 'win32' });
  if (res.status !== 0) process.exit(res.status || 1);
}

cleanOldInstallers();
run('npm', ['run', 'build:web']);
run(path.join(root, 'node_modules', '.bin', 'electron-builder'), ['--win', '--publish', 'never']);
const fresh = fs.readdirSync(releaseDir).filter((f) => f.endsWith('.exe') || f.endsWith('.blockmap'));
cleanOldInstallers(fresh);
try {
  fs.rmSync(path.join(releaseDir, 'win-unpacked'), { recursive: true, force: true });
} catch (e) {
  console.log('[build] 中间解包目录未能自动清理:', e.message);
}

const artifacts = fs.readdirSync(releaseDir).filter((f) => f.endsWith('.exe'));
console.log('[build] 最终安装包:', artifacts.join(', ') || '(未生成)');
