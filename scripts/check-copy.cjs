/**
 * 文案守卫：禁止已删除模块或已废弃称谓残留在源码中（对齐 EVE-NG Lab Exam）。
 * 接入 npm run build:web，违规直接构建失败。
 */
const fs = require('node:fs');
const path = require('node:path');

const root = path.join(__dirname, '..', 'frontend', 'src');
const forbidden = [
  'BPF表达式生成器', '机房管理', '设备台账', '离线更新包', '便携版',
  "'AC'", '"AC"', "'AP'", '"AP"', "'终端'", '"终端"',
];
// 合法用途：Web SSH 终端、终端提示符等，不算设备类型
const allowedIfIncludes = ['Web SSH 终端', '终端提示符', 'SSH 终端', '打开终端', '终端对话框'];

function walk(dir, files = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full, files);
    else if (/\.(?:vue|js|ts)$/.test(entry.name)) files.push(full);
  }
  return files;
}

let errors = 0;
for (const file of walk(root)) {
  const lines = fs.readFileSync(file, 'utf8').split('\n');
  lines.forEach((line, i) => {
    for (const word of forbidden) {
      if (!line.includes(word)) continue;
      if (word.includes('终端') && allowedIfIncludes.some((a) => line.includes(a))) continue;
      console.error(`[check-copy] ${path.relative(root, file)}:${i + 1} 过时文案「${word}」: ${line.trim()}`);
      errors++;
    }
  });
}
if (errors) {
  console.error(`[check-copy] 发现 ${errors} 处过时文案。`);
  process.exit(1);
}
console.log('[check-copy] 通过：无过时文案');
