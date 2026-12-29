/**
 * UI 风格守卫：禁止 Windows / HTML 原生表单与对话框控件，统一使用 Element Plus。
 * 接入 npm run build:web，违规直接构建失败（对齐 EVE-NG Lab Exam）。
 *
 * 白名单口径：自定义图标关闭按钮 <button>（终端胶囊、弹窗关闭、拓扑筛选芯片）与
 * CSV 上传隐藏 <input type="file"> 属于样式受限的辅助控件，不改变业务表单口径；
 * 业务表单、下拉选择、对话框与消息提示一律必须使用 Element Plus。
 */
const fs = require('node:fs');
const path = require('node:path');

const root = path.join(__dirname, '..', 'frontend', 'src');
const forbidden = [
  { re: /<(?:select|option|datalist|dialog)\b/i, label: 'HTML 原生选择/对话框控件' },
  { re: /<input\b(?![^>]*type="file")/i, label: 'HTML 原生输入框（文件上传除外）' },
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
  const lines = fs.readFileSync(file, 'utf8').split('\n');
  lines.forEach((line, i) => {
    for (const rule of forbidden) {
      if (rule.re.test(line)) {
        console.error(`[ui-style] ${path.relative(root, file)}:${i + 1} ${rule.label}: ${line.trim()}`);
        errors++;
      }
    }
  });
}
if (errors) {
  console.error(`[ui-style] 发现 ${errors} 处违规，请改用 Element Plus 组件。`);
  process.exit(1);
}
console.log('[ui-style] 通过：未使用原生控件');
