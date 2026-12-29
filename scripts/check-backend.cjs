/**
 * 后端静态守卫：检查未使用导入、未定义名称与重复定义。
 * 接入 npm run check / build:web，防止重构后残留死代码。
 */
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');

const root = path.resolve(__dirname, '..');
const backend = path.join(root, 'backend');
const py = fs.existsSync(path.join(backend, '.venv', 'Scripts', 'python.exe'))
  ? path.join(backend, '.venv', 'Scripts', 'python.exe')
  : 'python';

const r = spawnSync(py, ['-m', 'pyflakes', 'app_network_automation', 'network_automation', 'manage.py'], {
  cwd: backend,
  encoding: 'utf8',
});

if (r.error) {
  console.log('[check-backend] 跳过：无法运行 pyflakes（' + r.error.message + '）');
  process.exit(0);
}
const out = ((r.stdout || '') + (r.stderr || '')).trim();
if (out) {
  console.error('[check-backend] 后端存在未使用代码或潜在错误：\n' + out);
  process.exit(1);
}
console.log('[check-backend] 通过：无未使用导入 / 未定义名称');
