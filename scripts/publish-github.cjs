/**
 * 把当前构建的双 exe 与签名清单上传到 GitHub Release。
 *   npm run publish:github
 * 需要 update-source.json 配置 githubRepo，并已登录 gh CLI 或在
 * ~/network-automation-vue-signing/github-token.txt 放置带 repo 权限的 token。
 */
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const root = path.join(__dirname, '..');
const source = JSON.parse(fs.readFileSync(path.join(root, 'update-source.json'), 'utf8'));
const repo = source.githubRepo;
if (!repo || !/^[^/]+\/[^/]+$/.test(repo)) {
  console.error('[publish] 请先在 update-source.json 填写 githubRepo（owner/repo）');
  process.exit(1);
}
const manifest = JSON.parse(fs.readFileSync(path.join(root, 'updates', 'latest.json'), 'utf8'));
const tag = `v${manifest.version}`;
const assets = [
  path.join(root, 'release', manifest.files.setup.fileName),
  path.join(root, 'release', manifest.files.portable.fileName),
  path.join(root, 'updates', 'latest.json'),
];
for (const a of assets) {
  if (!fs.existsSync(a)) {
    console.error(`[publish] 缺少交付文件：${a}`);
    process.exit(1);
  }
}

const gh = (args) => spawnSync('gh', args, { cwd: root, stdio: 'inherit' });
const probe = spawnSync('gh', ['--version'], { stdio: 'ignore' });
let result = null;
if (probe.status === 0) {
  const exists = spawnSync('gh', ['release', 'view', tag, '--repo', repo], { stdio: 'ignore' }).status === 0;
  result = exists
    ? gh(['release', 'upload', tag, ...assets, '--repo', repo, '--clobber'])
    : gh(['release', 'create', tag, ...assets, '--repo', repo, '--title', `Network Automation ${tag}`, '--notes', manifest.notes || '']);
} else {
  const tokenFile = path.join(os.homedir(), 'network-automation-vue-signing', 'github-token.txt');
  if (!fs.existsSync(tokenFile)) {
    console.error('[publish] 未找到 gh CLI，也没有 token 文件；请先安装 gh 并登录，或配置 token 文件');
    process.exit(1);
  }
  const token = fs.readFileSync(tokenFile, 'utf8').trim();
  const api = source.githubApi || 'https://api.github.com';
  const headers = { Authorization: `Bearer ${token}`, Accept: 'application/vnd.github+json', 'User-Agent': 'network-automation-release' };
  const req = (method, url, body) => {
    const r = spawnSync('curl', ['-sS', '-X', method, '-H', `Authorization: Bearer ${token}`, '-H', 'Accept: application/vnd.github+json',
      '-H', 'User-Agent: network-automation-release', ...(body ? ['-d', body] : []), url], { encoding: 'utf8' });
    if (r.status !== 0) throw new Error(`curl 失败：${r.stderr}`);
    return JSON.parse(r.stdout || '{}');
  };
  const rel = req('POST', `${api}/repos/${repo}/releases`, JSON.stringify({ tag_name: tag, name: `Network Automation ${tag}`, body: manifest.notes || '' }));
  if (!rel.upload_url) throw new Error(`创建 Release 失败：${JSON.stringify(rel)}`);
  const uploadUrl = rel.upload_url.split('{')[0];
  for (const file of assets) {
    const name = path.basename(file);
    const r = spawnSync('curl', ['-sS', '-X', 'POST', '-H', `Authorization: Bearer ${token}`,
      '-H', 'User-Agent: network-automation-release', '-H', `Content-Type: application/octet-stream`,
      '--data-binary', `@${file}`, `${uploadUrl}?name=${encodeURIComponent(name)}`], { encoding: 'utf8' });
    console.log(`[publish] ${name}: ${(r.stdout || '').slice(0, 160)}`);
  }
  console.log(`\n[publish] 完成：https://github.com/${repo}/releases/tag/${tag}`);
  process.exit(0);
}
if (result.status !== 0) process.exit(result.status || 1);
console.log(`\n[publish] 完成：https://github.com/${repo}/releases/tag/${tag}`);
