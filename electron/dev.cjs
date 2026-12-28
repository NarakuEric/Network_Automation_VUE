const { spawn } = require('node:child_process');
const path = require('node:path');
const http = require('node:http');

const root = path.join(__dirname, '..');
const vite = spawn('npx', ['vite', '--config', 'frontend/vite.config.js', '--port', '5173'], {
  cwd: root, stdio: 'inherit', shell: process.platform === 'win32', windowsHide: true,
});

function waitVite(cb) {
  const req = http.get('http://127.0.0.1:5173/', (res) => { res.resume(); cb(); });
  req.on('error', () => setTimeout(() => waitVite(cb), 300));
}

waitVite(() => {
  const childEnv = { ...process.env, ELECTRON_DEV: '1', NAOP_PORT: '18765' };
  delete childEnv.ELECTRON_RUN_AS_NODE;
  const electron = spawn('npx', ['electron', '.'], {
    cwd: root,
    stdio: 'inherit',
    shell: process.platform === 'win32',
    env: childEnv,
  });
  const shutdown = () => { vite.kill(); electron.kill(); process.exit(0); };
  electron.on('exit', shutdown);
  vite.on('exit', shutdown);
});
