/**
 * UI 风格守卫：前端 UI 全部使用 Element Plus，禁止 HTML / 浏览器原生表单与对话框控件。
 * 接入 npm run build:web，违规直接构建失败。
 *
 * 唯一例外：拓扑脚本 topology-legacy.js 通过原生 DOM 注入详情卡按钮，
 * 这些按钮必须带 Element Plus 的 el-button 类以保持一致外观。
 */
const fs = require('node:fs');
const path = require('node:path');

const root = path.join(__dirname, '..', 'frontend', 'src');
const forbidden = [
  { re: /<(?:select|option|datalist|dialog|input|table|label)\b/i, label: 'HTML 原生控件' },
  { re: /<button\b/i, label: 'HTML 原生按钮（请改用 el-button）' },
  { re: /\bwindow\.(?:confirm|alert|prompt)\s*\(/, label: '浏览器原生弹窗' },
  { re: /(?<!ElMessageBox\.)\b(?:alert|confirm|prompt)\s*\(\s*['"`]/, label: '原生弹窗调用' },
];

function walk(dir, files = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full, files);
    else if (/\.(?:vue|js|ts|jsx|tsx)$/.test(entry.name)) files.push(full);
  }
  return files;
}

let errors = 0;
for (const file of walk(root)) {
  const rel = path.relative(root, file).replace(/\\/g, '/');
  const isTopologyLegacy = rel === 'assets/topology-legacy.js';
  const lines = fs.readFileSync(file, 'utf8').split('\n');
  lines.forEach((line, i) => {
    for (const rule of forbidden) {
      if (!rule.re.test(line)) continue;
      // 拓扑详情卡由原生 DOM 注入，允许带 el-button 类的按钮
      if (isTopologyLegacy && rule.label.startsWith('HTML 原生按钮') && /class="[^"]*\bel-button\b/.test(line)) {
        continue;
      }
      console.error(`[ui-style] ${rel}:${i + 1} ${rule.label}: ${line.trim()}`);
      errors++;
    }
  });
}
if (errors) {
  console.error(`[ui-style] 发现 ${errors} 处违规，请改用 Element Plus 组件。`);
  process.exit(1);
}
console.log('[ui-style] 通过：全部前端 UI 使用 Element Plus');
