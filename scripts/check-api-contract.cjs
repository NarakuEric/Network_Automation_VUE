/**
 * API 契约守卫：检查前端调用的每个 /api/... 路径都能在后端路由表中匹配。
 * 接入 npm test，防止前后端接口脱节。
 */
const fs = require('node:fs');
const path = require('node:path');

const root = path.join(__dirname, '..');
const frontendSrc = path.join(root, 'frontend', 'src');
const urlsFiles = [
  path.join(root, 'backend', 'network_automation', 'urls.py'),
  path.join(root, 'backend', 'app_network_automation', 'urls.py'),
];

function walk(dir, files = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full, files);
    else if (/\.(?:vue|js|ts)$/.test(entry.name)) files.push(full);
  }
  return files;
}

// 收集后端 path('...', ...) 路由模式并转为正则
const routes = [];
for (const file of urlsFiles) {
  const urlSrc = fs.readFileSync(file, 'utf8');
  for (const m of urlSrc.matchAll(/path\(\s*'([^']+)'/g)) {
    const pattern = '^/' + m[1].replace(/<[^:>]+:\w+>/g, '[^/]+') + '$';
    routes.push(new RegExp(pattern));
  }
}
routes.push(/^\/api\/health\/$/);

// 收集前端 api.get/post('/api/...') 与 http.get('/api/...')
const calls = new Map();
for (const file of walk(frontendSrc)) {
  const text = fs.readFileSync(file, 'utf8');
  const re = /\b(?:api\.(?:get|post)|http\.(?:get|post))\(\s*[`'"]([^`'"]*\/api\/[^`'"]*)[`'"]/g;
  for (const m of text.matchAll(re)) {
    const raw = m[1].replace(/\$\{[^}]+\}/g, '1').split('?')[0];
    if (!raw.startsWith('/api/')) continue;
    const key = raw;
    if (!calls.has(key)) calls.set(key, path.relative(root, file));
  }
}

let errors = 0;
for (const [url, file] of calls) {
  if (!routes.some((re) => re.test(url))) {
    console.error(`[api-contract] 未匹配后端路由：${url}（${file}）`);
    errors++;
  }
}
if (errors) {
  console.error(`[api-contract] 发现 ${errors} 处前后端路由不一致。`);
  process.exit(1);
}
console.log(`[api-contract] 通过：${calls.size} 个前端 API 路径全部匹配后端路由`);
