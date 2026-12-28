const { spawn } = require('node:child_process');
const path = require('node:path');

const electronExe = require('electron');
const env = { ...process.env };
delete env.ELECTRON_RUN_AS_NODE;

const child = spawn(electronExe, [path.join(__dirname, '..')], {
  stdio: 'inherit',
  env,
});
child.on('exit', (code) => process.exit(code ?? 0));
