/**
 * 统一回归测试入口：API 契约守卫 + 后端 pytest 单元测试。
 */
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');

const root = path.join(__dirname, '..');
const run = (cmd, args) => {
  const r = spawnSync(cmd, args, { cwd: root, stdio: 'inherit', shell: process.platform === 'win32' });
  if (r.status !== 0) process.exit(r.status || 1);
};

run(process.execPath, [path.join(root, 'scripts', 'check-api-contract.cjs')]);
const pyWin = path.join(root, 'backend', '.venv', 'Scripts', 'python.exe');
const pyUnix = path.join(root, 'backend', '.venv', 'bin', 'python');
const py = fs.existsSync(pyWin) ? pyWin : (fs.existsSync(pyUnix) ? pyUnix : 'python');
run(py, ['-m', 'pytest', path.join(root, 'backend', 'tests'), '-q']);
