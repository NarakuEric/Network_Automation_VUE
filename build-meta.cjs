/** 构建号与 build-info.json 生成（UTC+8，精确到分钟） */
const fs = require('node:fs');
const path = require('node:path');

const root = __dirname;

function formatStamp(date = new Date()) {
  const cn = new Date(date.getTime() + 8 * 3600 * 1000);
  const p = (n) => String(n).padStart(2, '0');
  return `${cn.getUTCFullYear()}${p(cn.getUTCMonth() + 1)}${p(cn.getUTCDate())}-${p(cn.getUTCHours())}${p(cn.getUTCMinutes())}`;
}

function getBuildMeta() {
  const pkg = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'));
  const stamp = process.env.NAOP_STAMP || formatStamp();
  const buildId = process.env.NAOP_BUILD_ID || `${pkg.version}+${stamp}`;
  const cn = new Date(Date.now() + 8 * 3600 * 1000);
  const p = (n) => String(n).padStart(2, '0');
  const builtAt = `${cn.getUTCFullYear()}-${p(cn.getUTCMonth() + 1)}-${p(cn.getUTCDate())} ${p(cn.getUTCHours())}:${p(cn.getUTCMinutes())}:${p(cn.getUTCSeconds())} +08:00`;
  return { product: 'Network Automation', version: pkg.version, buildId, stamp, builtAt };
}

function writeBuildInfo(dir) {
  const meta = getBuildMeta();
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, 'build-info.json'), JSON.stringify({ ...meta, generatedAt: new Date().toISOString() }, null, 2) + '\n');
  return meta;
}

module.exports = { getBuildMeta, writeBuildInfo, formatStamp };
