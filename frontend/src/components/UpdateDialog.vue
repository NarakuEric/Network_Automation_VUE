<template>
  <el-dialog
    v-model="visible"
    width="680px"
    class="update-center"
    :show-close="false"
    align-center
    destroy-on-close
  >
    <template #header>
      <div class="uc-header">
        <div class="uc-logo">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M12 3v12M8 7l4-4 4 4" />
            <path d="M4 17v2a2 2 0 002 2h12a2 2 0 002-2v-2" />
          </svg>
        </div>
        <div class="uc-head-text">
          <div class="uc-title">更新中心</div>
          <div class="uc-sub">检查官方发布的新版本 · 桌面版可一键安全升级</div>
        </div>
        <el-button text circle class="uc-close" title="关闭" @click.stop="closeDialog">
          <el-icon :size="16"><Close /></el-icon>
        </el-button>
      </div>
    </template>

    <div class="uc-body">
      <!-- 状态横幅 -->
      <div class="uc-hero" :class="'uc-hero-' + statusKind">
        <div class="uc-hero-icon">
          <el-icon :size="22">
            <Loading v-if="statusKind === 'checking'" class="is-loading" />
            <WarningFilled v-else-if="statusKind === 'error'" />
            <UploadFilled v-else-if="statusKind === 'available'" />
            <CircleCheckFilled v-else />
          </el-icon>
        </div>
        <div class="uc-hero-text">
          <div class="uc-hero-title">{{ heroTitle }}</div>
          <div class="uc-hero-sub">{{ heroSub }}</div>
        </div>
        <div v-if="statusKind === 'available'" class="uc-hero-badge">NEW</div>
      </div>

      <!-- 版本对比 -->
      <div class="uc-version-card">
        <div class="uc-version-col">
          <div class="uc-ver-label">当前安装版本</div>
          <div class="uc-ver-num uc-mono">v{{ info.version }}</div>
          <div class="uc-ver-meta uc-mono">{{ info.buildId || '—' }}</div>
        </div>
        <div class="uc-version-arrow"><el-icon :size="18"><Right /></el-icon></div>
        <div class="uc-version-col">
          <div class="uc-ver-label">官方最新版本</div>
          <div class="uc-ver-num uc-mono" :class="{ 'uc-ver-new': result?.hasUpdate }">
            {{ result?.hasUpdate ? `v${result.version}` : `v${info.version}` }}
          </div>
          <div class="uc-ver-meta uc-mono">{{ result?.hasUpdate ? (result.buildId || '已签名') : '已是最新' }}</div>
        </div>
      </div>

      <!-- 更新说明 -->
      <div v-if="result?.hasUpdate && noteLines.length" class="uc-notes-card">
        <div class="uc-section-label">本次更新内容</div>
        <div class="uc-notes">
          <div v-for="(line, i) in noteLines" :key="i" :class="line.heading ? 'uc-note-head' : 'uc-note-line'">
            {{ line.text }}
          </div>
        </div>
      </div>

      <!-- 下载进度 -->
      <div v-if="progress" class="uc-progress-card">
        <div class="uc-progress-text"><span>{{ progress.stage }}</span><span class="uc-mono">{{ progress.pct }}%</span></div>
        <el-progress :percentage="progress.pct || 0" :stroke-width="8" :show-text="false" />
      </div>

      <!-- 错误与提示 -->
      <div v-if="error" class="uc-alert uc-alert-error">
        <div class="uc-alert-title">检查更新失败</div>
        <div class="uc-alert-detail">{{ error }}</div>
        <div class="uc-alert-hint">可稍后重试，或打开官方 Release 页面手动下载安装包。</div>
      </div>
      <div v-else-if="message" class="uc-alert" :class="{ 'uc-alert-error': message.startsWith('更新失败') }">
        {{ message }}
      </div>

      <!-- 来源与签名 -->
      <div class="uc-section-label">官方来源与安全校验</div>
      <div class="uc-source-card">
        <div class="uc-source-row">
          <span class="uc-source-key">官方仓库</span>
          <a v-if="officialUrl" class="uc-link" :href="officialUrl" @click.prevent="openExternal(officialUrl)">{{ officialUrl }}</a>
          <span v-else class="uc-muted">未配置</span>
        </div>
        <div class="uc-source-row">
          <span class="uc-source-key">清单签名</span>
          <el-tag v-if="signatureVerified" type="success" size="small" effect="light">
            已验证 · {{ result?.keyId || info.keyId }}
          </el-tag>
          <el-tag v-else type="warning" size="small" effect="light">未验证 · 仅可手动下载</el-tag>
        </div>
        <div class="uc-source-row">
          <span class="uc-source-key">更新源状态</span>
          <span class="uc-channel-badge" :class="channelBadgeClass">{{ channelText }}</span>
        </div>
      </div>
    </div>

    <template #footer>
      <div class="uc-footer">
        <div class="uc-footer-left">
          <el-button :loading="busy" :disabled="installing" @click="check">重新检查</el-button>
          <el-button :disabled="installing" @click="openOfficialRelease">官方 Release 页面</el-button>
          <el-button :loading="picking" :disabled="installing" @click="pickLocal">选择本地安装包</el-button>
        </div>
        <el-tooltip :content="installHint" placement="top">
          <span class="uc-install-wrap">
            <el-button
              type="primary"
              class="uc-primary-btn"
              :loading="installing"
              :disabled="!canInstall"
              @click="apply"
            >
              {{ installing ? '更新中…' : (result?.hasUpdate ? '立即更新' : '已是最新版本') }}
            </el-button>
          </span>
        </el-tooltip>
      </div>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import {
  CircleCheckFilled, Close, Loading, Right, UploadFilled, WarningFilled,
} from '@element-plus/icons-vue';

const props = defineProps({ modelValue: Boolean });
const emit = defineEmits(['update:modelValue']);
const visible = ref(props.modelValue);
watch(() => props.modelValue, (v) => { visible.value = v; });
watch(visible, (v) => emit('update:modelValue', v));

const upd = window.naop?.update;
const meta = typeof __NAOP_BUILD_META__ !== 'undefined' ? __NAOP_BUILD_META__ : { version: '', buildId: '' };
const info = ref({ version: meta.version, buildId: meta.buildId, mode: 'installed', officialUrl: '', keyId: '' });
const result = ref(null);
const busy = ref(false);
const picking = ref(false);
const installing = ref(false);
const error = ref('');
const message = ref('');
const progress = ref(null);
let offProgress = null;
let offInitial = null;

const officialUrl = computed(() => result.value?.officialUrl || info.value.officialUrl || '');
const officialReleaseUrl = computed(() => `${officialUrl.value}/releases`);
const signatureVerified = computed(() => Boolean(result.value?.signatureVerified));

const noteLines = computed(() =>
  String(result.value?.notes || '')
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => ({ heading: /^\*\*[^*]+\*\*$/.test(line), text: line.replace(/\*\*/g, '') })),
);

const statusKind = computed(() => {
  if (busy.value || installing.value) return 'checking';
  if (error.value) return 'error';
  if (result.value?.hasUpdate) return 'available';
  if (result.value) return 'latest';
  return 'idle';
});
const heroTitle = computed(() => ({
  checking: installing.value ? '正在安装更新…' : '正在检查官方更新源…',
  error: '暂时无法连接官方更新源',
  available: `发现新版本 v${result.value?.version || ''}`,
  latest: '当前已是最新版本',
  idle: '准备检查更新',
}[statusKind.value]));
const heroSub = computed(() => ({
  checking: '请稍候，校验签名与下载进度会实时显示在下方的区域',
  error: '网络或代理异常时可稍后重试，也可手动下载官方安装包',
  available: `当前 v${info.value.version} · 升级前自动备份数据库、密钥与配置备份`,
  latest: `已检查官方更新源，没有比 v${info.value.version} 更新的版本`,
  idle: '点击下方「重新检查」获取官方更新源状态',
}[statusKind.value]));

const channelText = computed(() => {
  if (error.value) return `不可用：${error.value}`;
  if (!result.value) return '未启用';
  if (result.value.configured === false) return '未配置';
  if (result.value.hasUpdate) return `发现新版本 v${result.value.version}`;
  return `版本 v${result.value.version}，不高于当前版本`;
});
const channelBadgeClass = computed(() => {
  if (error.value) return 'uc-badge-error';
  if (result.value?.hasUpdate) return 'uc-badge-ok';
  if (result.value) return 'uc-badge-same';
  return 'uc-badge-idle';
});

const canInstall = computed(() =>
  Boolean(upd && result.value?.hasUpdate && result.value?.signatureVerified && !busy.value && !installing.value),
);
function closeDialog() {
  // 安装进行中只隐藏弹窗，不重置安装态，避免重复触发下载/安装
  if (installing.value) {
    visible.value = false;
    return;
  }
  busy.value = false;
  progress.value = null;
  visible.value = false;
}

const installHint = computed(() => {
  if (installing.value || busy.value) return '正在处理，请稍候…';
  if (!upd) return '仅在桌面版中可自动升级';
  if (!result.value?.signatureVerified) return '更新清单未通过官方签名验证，为防冒名分发只允许手动下载';
  if (!result.value?.hasUpdate) return `当前已是最新版本 v${info.value.version}，无需更新`;
  return '下载并校验官方安装包后自动升级，升级前自动备份数据库、密钥与配置备份';
});

function openExternal(url) {
  if (!url) return;
  if (window.naop?.openExternal) window.naop.openExternal(url);
  else window.open(url, '_blank', 'noopener');
}
function openOfficialRelease() {
  openExternal(officialReleaseUrl.value);
}

onMounted(async () => {
  try {
    if (upd) info.value = await upd.info();
  } catch { /* 开发模式下无桌面 IPC */ }
  if (upd) {
    offProgress = upd.onProgress((p) => { progress.value = p; });
    offInitial = upd.onInitial?.((r) => {
      if (r && !busy.value && !installing.value) { error.value = ''; result.value = r; }
    });
    busy.value = true;
    try {
      const cached = await upd.initial?.();
      if (cached) result.value = cached;
      else await check();
    } finally { busy.value = false; }
  }
});
onBeforeUnmount(() => { offProgress?.(); offInitial?.(); });

async function check() {
  busy.value = true; error.value = ''; message.value = ''; result.value = null; progress.value = null;
  try {
    if (!upd) throw new Error('仅在桌面版中可用');
    result.value = await upd.check('online');
  } catch (e) {
    error.value = e.message || String(e);
  } finally { busy.value = false; }
}

async function apply() {
  if (!canInstall.value) return;
  const ok = await ElMessageBox.confirm(
    `即将把 v${info.value.version} 更新到 v${result.value.version}。\n\n安装时应用会自动退出并重启，设备与配置数据不会丢失。`,
    '确认更新',
    { confirmButtonText: '开始更新', cancelButtonText: '取消', type: 'info' },
  ).catch(() => false);
  if (!ok) return;
  installing.value = true; error.value = ''; message.value = '';
  progress.value = { pct: 0, stage: '准备中' };
  try {
    // IPC 只能克隆纯对象，Vue ref/reactive 代理会导致 "An object could not be cloned"
    const plain = JSON.parse(JSON.stringify(result.value));
    const r = await upd.apply(plain, 'setup');
    if (r && r.ok === false) throw new Error(r.error || '更新失败');
    message.value = r?.message || '安装包已通过官方校验，正在启动升级…';
    ElMessage.success(message.value);
  } catch (e) {
    message.value = `更新失败：${e.message || String(e)}。可点「官方 Release 页面」手动下载，再用「选择本地安装包」升级。`;
  } finally { installing.value = false; }
}

async function pickLocal() {
  picking.value = true; error.value = ''; message.value = '';
  try {
    if (!upd?.pickLocalInstaller) throw new Error('当前版本不支持本地安装包校验');
    const file = await upd.pickLocalInstaller();
    if (!file) return;
    installing.value = true;
    progress.value = { pct: 0, stage: '校验安装包' };
    const r = await upd.installLocal(file);
    if (r && r.ok === false) throw new Error(r.error || '更新失败');
    message.value = r?.message || '本地安装包已通过官方校验，正在启动升级…';
    ElMessage.success(message.value);
  } catch (e) {
    message.value = `更新失败：${e.message || String(e)}`;
  } finally { picking.value = false; installing.value = false; }
}
</script>

<style scoped>
.update-center {
  --uc-surface: var(--el-fill-color-light, #f8fafc);
  --uc-card: var(--el-bg-color, #ffffff);
  --uc-border: var(--el-border-color-light, #e2e8f0);
  --uc-text: var(--el-text-color-primary, #0f172a);
  --uc-muted: var(--el-text-color-secondary, #64748b);
  --uc-primary: var(--el-color-primary, #2563eb);
  --uc-primary-soft: color-mix(in srgb, var(--uc-primary) 10%, transparent);
  --uc-success: var(--el-color-success, #059669);
  --uc-success-soft: color-mix(in srgb, var(--uc-success) 10%, transparent);
  --uc-danger: var(--el-color-danger, #dc2626);
  --uc-danger-soft: color-mix(in srgb, var(--uc-danger) 10%, transparent);
  --uc-warn: var(--el-color-warning, #d97706);
  --el-dialog-bg-color: var(--uc-card);
  --el-dialog-border-radius: 16px;
  --el-dialog-padding-primary: 0;
  border: 1px solid var(--uc-border);
  border-radius: 16px;
  overflow: hidden;
  box-shadow: 0 24px 70px rgba(15, 23, 42, 0.22);
  color: var(--uc-text);
}
.uc-mono { font-family: 'Consolas', 'Courier New', monospace; }
.uc-muted { color: var(--uc-muted); font-weight: 400; }

.uc-header {
  display: flex; align-items: center; gap: 12px;
  padding: 16px 22px; background: var(--uc-surface);
  border-bottom: 1px solid var(--uc-border);
}
.uc-logo {
  width: 38px; height: 38px; border-radius: 11px; flex-shrink: 0;
  background: var(--uc-primary-soft); color: var(--uc-primary);
  display: flex; align-items: center; justify-content: center;
}
.uc-logo svg { width: 20px; height: 20px; }
.uc-head-text { flex: 1; min-width: 0; }
.uc-title { font-size: 15px; font-weight: 700; letter-spacing: 0.2px; }
.uc-sub { font-size: 11px; color: var(--uc-muted); margin-top: 3px; }
.uc-close { flex: none; }

.uc-body { padding: 18px 22px 16px; display: flex; flex-direction: column; gap: 12px; }

.uc-hero {
  display: flex; align-items: center; gap: 14px;
  padding: 16px 18px; border-radius: 12px;
  border: 1px solid var(--uc-border); background: var(--uc-surface);
}
.uc-hero-icon {
  width: 42px; height: 42px; border-radius: 12px; flex-shrink: 0;
  display: flex; align-items: center; justify-content: center;
  background: var(--uc-card); color: var(--uc-muted);
}
.uc-hero-text { flex: 1; min-width: 0; }
.uc-hero-title { font-size: 15px; font-weight: 700; }
.uc-hero-sub { font-size: 11px; color: var(--uc-muted); margin-top: 4px; line-height: 1.5; }
.uc-hero-badge {
  font-size: 10px; font-weight: 700; letter-spacing: 1px;
  padding: 4px 9px; border-radius: 999px;
  background: var(--uc-primary); color: #fff;
}
.uc-hero-latest { background: var(--uc-success-soft); border-color: color-mix(in srgb, var(--uc-success) 28%, transparent); }
.uc-hero-latest .uc-hero-icon { background: var(--uc-success); color: #fff; }
.uc-hero-latest .uc-hero-title { color: var(--uc-success); }
.uc-hero-available { background: var(--uc-primary-soft); border-color: color-mix(in srgb, var(--uc-primary) 28%, transparent); }
.uc-hero-available .uc-hero-icon { background: var(--uc-primary); color: #fff; }
.uc-hero-available .uc-hero-title { color: var(--uc-primary); }
.uc-hero-error { background: var(--uc-danger-soft); border-color: color-mix(in srgb, var(--uc-danger) 28%, transparent); }
.uc-hero-error .uc-hero-icon { background: var(--uc-danger); color: #fff; }
.uc-hero-error .uc-hero-title { color: var(--uc-danger); }
.uc-hero-checking .uc-hero-icon { background: var(--uc-primary-soft); color: var(--uc-primary); }

.uc-version-card {
  display: flex; align-items: center; gap: 12px;
  border: 1px solid var(--uc-border); border-radius: 12px; padding: 14px 18px;
}
.uc-version-col { flex: 1; min-width: 0; }
.uc-version-arrow { color: var(--uc-muted); display: flex; align-items: center; }
.uc-ver-label { font-size: 11px; color: var(--uc-muted); }
.uc-ver-num { font-size: 21px; font-weight: 700; margin-top: 3px; }
.uc-ver-new { color: var(--uc-primary); }
.uc-ver-meta { font-size: 10px; color: var(--uc-muted); margin-top: 2px; }

.uc-section-label { font-size: 11px; font-weight: 600; color: var(--uc-muted); margin-top: 2px; }
.uc-notes-card { border: 1px solid var(--uc-border); border-radius: 12px; padding: 12px 14px; }
.uc-notes {
  margin-top: 8px; max-height: 148px; overflow: auto;
  font-size: 11px; line-height: 1.7;
}
.uc-note-head { font-weight: 700; margin: 6px 0 2px; }
.uc-note-head:first-child { margin-top: 0; }
.uc-note-line { color: var(--uc-muted); }

.uc-progress-card { border: 1px solid var(--uc-border); border-radius: 12px; padding: 12px 14px; }
.uc-progress-text { display: flex; justify-content: space-between; font-size: 11px; color: var(--uc-primary); margin-bottom: 8px; }
.uc-alert {
  border-radius: 10px; padding: 10px 14px; font-size: 11px; line-height: 1.6;
  background: var(--uc-primary-soft); color: var(--uc-primary);
}
.uc-alert-error { background: var(--uc-danger-soft); color: var(--uc-danger); }
.uc-alert-title { font-weight: 700; margin-bottom: 3px; }
.uc-alert-detail { word-break: break-all; }
.uc-alert-hint { color: var(--uc-muted); margin-top: 4px; }

.uc-source-card {
  border: 1px solid var(--uc-border); border-radius: 12px; padding: 6px 14px;
}
.uc-source-row {
  display: flex; align-items: center; justify-content: space-between; gap: 14px;
  padding: 8px 0; font-size: 11px;
}
.uc-source-row + .uc-source-row { border-top: 1px solid var(--uc-border); }
.uc-source-key { color: var(--uc-muted); flex-shrink: 0; }
.uc-link { color: var(--uc-primary); text-decoration: none; font-weight: 500; word-break: break-all; text-align: right; }
.uc-link:hover { text-decoration: underline; }
.uc-channel-badge { border-radius: 999px; padding: 2px 9px; white-space: nowrap; background: var(--uc-surface); color: var(--uc-muted); }
.uc-badge-ok { background: var(--uc-primary-soft); color: var(--uc-primary); }
.uc-badge-same, .uc-badge-idle { background: var(--uc-surface); color: var(--uc-muted); }
.uc-badge-error { background: var(--uc-danger-soft); color: var(--uc-danger); }

.uc-footer {
  display: flex; align-items: center; justify-content: space-between; gap: 10px;
  flex-wrap: wrap; padding: 14px 22px; background: var(--uc-surface);
  border-top: 1px solid var(--uc-border);
}
.uc-footer-left { display: flex; gap: 8px; flex-wrap: wrap; flex: 1 1 auto; }
.uc-install-wrap { display: inline-block; flex: none; margin-left: auto; }
.uc-primary-btn.is-disabled {
  background: var(--uc-surface) !important;
  border-color: var(--uc-border) !important;
  color: var(--uc-muted) !important;
  opacity: 1 !important;
}
@media (max-width: 680px) {
  .uc-footer { flex-direction: column; align-items: stretch; }
  .uc-install-wrap { margin-left: 0; }
}
</style>
