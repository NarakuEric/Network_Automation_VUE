/**
 * Ed25519 更新清单签名 / 验签（与 EVE-NG Lab Exam 同一套规范）。
 * 私钥只存在本机 ~/network-automation-vue-signing/private-key.json，绝不进仓库。
 */
const { createPrivateKey, createPublicKey, sign, verify } = require('node:crypto');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const root = path.join(__dirname, '..');

function sortDeep(v) {
  if (Array.isArray(v)) return v.map(sortDeep);
  if (v && typeof v === 'object') {
    return Object.fromEntries(Object.keys(v).sort().map((k) => [k, sortDeep(v[k])]));
  }
  return v;
}

/** 规范化待签内容：按键排序、无缩进、剔除签名与运行时注入的下载地址 */
function canonicalManifest(manifest) {
  const { signature, keyId, downloadUrl, ...rest } = manifest;
  return Buffer.from(JSON.stringify(sortDeep(rest)), 'utf8');
}

function keyPath() {
  return process.env.NAOP_SIGN_KEY || path.join(os.homedir(), 'network-automation-vue-signing', 'private-key.json');
}

function publicKeyInfo() {
  return JSON.parse(fs.readFileSync(path.join(root, 'signing', 'public-key.json'), 'utf8'));
}

function signManifest(manifest) {
  const p = keyPath();
  if (!fs.existsSync(p)) {
    const { signature, keyId, ...rest } = manifest;
    return { manifest: rest, signed: false, reason: `未找到签名私钥 ${p}` };
  }
  const priv = JSON.parse(fs.readFileSync(p, 'utf8'));
  const pub = publicKeyInfo();
  if (priv.algorithm !== 'Ed25519') throw new Error('私钥算法不是 Ed25519');
  if (pub.keyId !== priv.keyId) throw new Error('公钥与私钥 keyId 不匹配');
  const key = createPrivateKey({ key: Buffer.from(priv.privateKey, 'base64'), format: 'der', type: 'pkcs8' });
  const { signature: _oldSig, keyId: _oldKeyId, ...rest } = manifest;
  const sig = sign(null, canonicalManifest(rest), key).toString('base64');
  return { manifest: { ...rest, keyId: priv.keyId, signature: sig }, signed: true };
}

function verifyManifest(manifest, pubInfo = publicKeyInfo()) {
  if (!manifest || typeof manifest !== 'object') return { ok: false, reason: '清单不是有效 JSON 对象' };
  if (manifest.keyId !== pubInfo.keyId) return { ok: false, reason: '签名 keyId 与本地公钥不匹配' };
  if (!manifest.signature) return { ok: false, reason: '清单未签名，拒绝自动安装' };
  const key = createPublicKey({ key: Buffer.from(pubInfo.publicKey, 'base64'), format: 'der', type: 'spki' });
  const ok = verify(null, canonicalManifest(manifest), key, Buffer.from(manifest.signature, 'base64'));
  return ok ? { ok: true } : { ok: false, reason: 'Ed25519 验签失败，清单可能被篡改' };
}

if (require.main === module) {
  const p = path.join(root, 'updates', 'latest.json');
  if (!fs.existsSync(p)) {
    console.error('[sign] 找不到 updates/latest.json');
    process.exit(1);
  }
  const manifest = JSON.parse(fs.readFileSync(p, 'utf8'));
  const { manifest: out, signed, reason } = signManifest(manifest);
  fs.writeFileSync(p, JSON.stringify(out, null, 2) + '\n');
  if (signed) console.log(`[sign] updates/latest.json 已用 Ed25519 签名（${out.keyId}）`);
  else console.warn(`[sign] ${reason}，清单保持未签名`);
}

module.exports = { canonicalManifest, signManifest, verifyManifest, publicKeyInfo, keyPath };
