/**
 * 清理可重建的中间产物，保留 release/ 中的当前版本交付 exe 与 blockmap。
 * 每次 `npm run release` 末尾自动执行，也可 `npm run clean` 手动执行（对齐 Lab Exam）。
 */
const fs = require('node:fs');
const path = require('node:path');

const releaseDir = path.join(__dirname, '..', 'release');

function cleanup() {
  if (!fs.existsSync(releaseDir)) return;
  const targets = ['win-unpacked', '.build-stage', 'builder-debug.yml', 'builder-effective-config.yaml'];
  for (const name of fs.readdirSync(releaseDir)) {
    if (/^\.(?:build-stage|stage)-\d+$/.test(name) || name === '.builder-stage.yml') targets.push(name);
  }
  for (const name of targets) {
    const full = path.join(releaseDir, name);
    if (!fs.existsSync(full)) continue;
    try {
      fs.rmSync(full, { recursive: true, force: true });
      console.log(`[cleanup] 已删除 ${name}`);
    } catch (e) {
      console.log(`[cleanup] 跳过 ${name}: ${String(e.message).split('\n')[0]}`);
    }
  }
}

if (require.main === module) cleanup();
module.exports = { cleanup };
