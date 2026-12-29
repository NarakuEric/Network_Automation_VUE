<template>
  <el-dialog
    v-model="visible"
    width="640px"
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
          <div class="uc-sub">检查官方发布的新版本 · 桌面版可自动升级</div>
        </div>
        <button class="uc-close" type="button" title="关闭" @click.stop="closeDialog">
          <el-icon :size="16"><Close /></el-icon>
        </button>
      </div>
    </template>

    <div class="uc-body">
      <!-- 版本与来源信息 -->
      <div class="uc-info">
        <div class="uc-row"><span>当前版本</span><strong class="uc-mono">v{{ info.version }}</strong></div>
        <div class="uc-row"><span>构建号</span><strong class="uc-mono">{{ info.buildId }}</strong></div>
        <div class="uc-row">
          <span>官方更新源</span>
          <a v-if="officialUrl" class="uc-link" :href="officialUrl" @click.prevent="openExternal(officialUrl)">{{ officialUrl }}</a>
          <strong v-else class="uc-muted">未配置</strong>
        </div>
        <div class="uc-row">
          <span>清单签名</span>
          <strong :class="signatureVerified ? 'uc-ok' : 'uc-warn'">
            {{ signatureVerified ? `已验证（${result?.keyId || info.keyId}）` : '未验证 · 仅可手动下载' }}
          </strong>
        </div>
      </div>

      <!-- 检查中 -->
      <div v-if="busy" class="uc-panel uc-panel-busy">
        <el-icon class="is-loading uc-spin" :size="16"><Loading /></el-icon>
        <span>正在检查官方更新源…</span>
      </div>

      <!-- 错误 -->
      <div v-else-if="error" class="uc-panel uc-panel-error">
        <div class="uc-panel-title">检查更新失败</div>
        <div class="uc-err-detail">{{ error }}</div>
        <div class="uc-hint">可稍后重试，或打开官方 Release 页面手动下载安装包。</div>
      </div>

      <!-- 有新版本 -->
      <div v-else-if="result && result.hasUpdate" class="uc-panel uc-panel-new">
        <div class="uc-new-title">发现新版本 <span class="uc-mono">v{{ result.version }}</span></div>
        <div class="uc-new-sub uc-mono">
          当前 v{{ result.currentVersion || info.version }} → v{{ result.version }}
          <template v-if="result.buildId"> · {{ result.buildId }}</template>
        </div>
        <div v-if="noteLines.length" class="uc-notes">
          <div v-for="(line, i) in noteLines" :key="i" :class="line.heading ? 'uc-note-head' : 'uc-note-line'">
            {{ line.text }}
          </div>
        </div>
        <div v-if="progress" class="uc-progress-wrap">
          <div class="uc-progress-text"><span>{{ progress.stage }}</span><span class="uc-mono">{{ progress.pct }}%</span></div>
          <div class="uc-progress-bar"><div class="uc-progress-fill" :style="{ width: `${progress.pct}%` }" /></div>
        </div>
        <div v-if="message" class="uc-message" :class="{ 'uc-message-err': message.startsWith('更新失败') }">{{ message }}</div>
      </div>

      <!-- 已是最新 -->
      <div v-else-if="result" class="uc-panel uc-panel-latest">
        <div class="uc-panel-title">当前已是最新版本</div>
        <div class="uc-hint">已检查官方更新源，没有比 <span class="uc-mono">v{{ info.version }}</span> 更新的版本。</div>
        <div v-if="message" class="uc-message">{{ message }}</div>
      </div>

      <!-- 未配置 -->
      <div v-else class="uc-panel uc-panel-idle">
        <div class="uc-panel-title">检查更新</div>
        <div class="uc-hint">{{ result?.message || '点击下方「重新检查」获取官方更新源状态。' }}</div>
      </div>

      <!-- 更新源状态 -->
      <div v-if="!error" class="uc-channel-label">更新源状态</div>
      <div v-if="!error" class="uc-channel">
        <span>GitHub Releases（官方在线）</span>
        <span class="uc-channel-badge" :class="channelBadgeClass">{{ channelText }}</span>
      </div>
    </div>

    <template #footer>
      <div class="uc-footer">
        <div class="uc-footer-left">
          <el-button :loading="busy" :disabled="installing" @click="check">重新检查</el-button>
          <el-button :disabled="installing" @click="openOfficialRelease">官方 Release 页面</el-button>
          <el-button :loading="picking" :disabled="installing" @click="pickLocal">选择本地安装包</el-button>
        </div>
        <el-tooltip :content="installHint" :disabled="!installHint" placement="top">
          <span class="uc-install-wrap">
            <el-button type="primary" class="uc-primary-btn" :loading="installing" :disabled="!canInstall" @click="apply">
              {{ installing ? '更新中…' : '立即更新' }}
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
import { Close, Loading } from '@element-plus/icons-vue';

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
  if (!result.value?.hasUpdate) return '当前没有可安装的新版本';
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
  --uc-surface: #f8fafc;
  --uc-card: #ffffff;
  --uc-border: #e2e8f0;
  --uc-text: #0f172a;
  --uc-muted: #64748b;
  --uc-primary: #2563eb;
  --uc-primary-soft: #eff6ff;
  --uc-success-soft: #ecfdf5;
  --uc-success: #059669;
  --uc-danger-soft: #fef2f2;
  --uc-danger: #dc2626;
  --uc-warn: #d97706;
  --el-dialog-bg-color: var(--uc-card);
  --el-dialog-border-radius: 14px;
  --el-dialog-padding-primary: 0;
  border: 1px solid var(--uc-border);
  border-radius: 14px;
  overflow: hidden;
  box-shadow: 0 24px 64px rgba(15, 23, 42, 0.22);
  color: var(--uc-text);
}
html.dark .update-center {
  --uc-surface: #111827;
  --uc-card: #1e293b;
  --uc-border: #334155;
  --uc-text: #e2e8f0;
  --uc-muted: #94a3b8;
  --uc-primary: #60a5fa;
  --uc-primary-soft: rgba(37, 99, 235, 0.18);
  --uc-success-soft: rgba(16, 185, 129, 0.15);
  --uc-success: #34d399;
  --uc-danger-soft: rgba(239, 68, 68, 0.15);
  --uc-danger: #f87171;
  --uc-warn: #fbbf24;
}
.uc-mono { font-family: 'Consolas', 'Courier New', monospace; }
.uc-muted { color: var(--uc-muted); font-weight: 400; }
.uc-ok { color: var(--uc-success); }
.uc-warn { color: var(--uc-warn); }

.uc-header {
  display: flex; align-items: center; gap: 12px;
  padding: 18px 22px; background: var(--uc-surface);
  border-bottom: 1px solid var(--uc-border);
}
.uc-logo {
  width: 38px; height: 38px; border-radius: 11px; flex-shrink: 0;
  background: var(--uc-primary-soft); color: var(--uc-primary);
  display: flex; align-items: center; justify-content: center;
}
.uc-logo svg { width: 21px; height: 21px; }
.uc-head-text { flex: 1; min-width: 0; }
.uc-title { font-size: 15px; font-weight: 700; }
.uc-sub { font-size: 11px; color: var(--uc-muted); margin-top: 3px; }
.uc-close {
  position: relative; z-index: 2;
  border: 0; background: transparent; color: var(--uc-muted);
  width: 28px; height: 28px; border-radius: 8px; cursor: pointer;
  display: flex; align-items: center; justify-content: center;
}
.uc-close:hover { background: var(--uc-border); color: var(--uc-text); }

.uc-body { padding: 18px 22px 14px; display: flex; flex-direction: column; gap: 12px; }
.uc-info { border: 1px solid var(--uc-border); border-radius: 10px; padding: 6px 16px; }
.uc-row {
  display: flex; align-items: center; justify-content: space-between; gap: 16px;
  padding: 7px 0; font-size: 12px;
}
.uc-row > span { color: var(--uc-muted); flex-shrink: 0; }
.uc-row > strong { font-weight: 600; text-align: right; word-break: break-all; }
.uc-link { color: var(--uc-primary); text-decoration: none; font-size: 12px; font-weight: 500; word-break: break-all; }
.uc-link:hover { text-decoration: underline; }

.uc-panel { border-radius: 10px; padding: 14px 16px; border: 1px solid transparent; }
.uc-panel-title { font-size: 13px; font-weight: 600; margin-bottom: 6px; }
.uc-hint { font-size: 11px; color: var(--uc-muted); line-height: 1.7; }
.uc-panel-busy {
  display: flex; align-items: center; justify-content: center; gap: 9px;
  background: var(--uc-primary-soft); color: var(--uc-primary); font-size: 12px;
  border-color: var(--uc-border);
}
.uc-spin { animation: uc-rotate 1.1s linear infinite; }
@keyframes uc-rotate { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }
.uc-panel-error { background: var(--uc-danger-soft); color: var(--uc-danger); }
.uc-err-detail { font-size: 11px; color: var(--uc-danger); word-break: break-all; line-height: 1.6; }
.uc-panel-error .uc-hint { color: var(--uc-muted); margin-top: 6px; }
.uc-panel-latest { background: var(--uc-success-soft); }
.uc-panel-latest .uc-panel-title { color: var(--uc-success); }
.uc-panel-idle { background: var(--uc-surface); border-color: var(--uc-border); }

.uc-panel-new { background: var(--uc-primary-soft); border-color: var(--uc-border); }
.uc-new-title { font-size: 14px; font-weight: 700; color: var(--uc-primary); }
.uc-new-sub { font-size: 11px; color: var(--uc-muted); margin-top: 5px; }
.uc-notes {
  margin-top: 12px; padding: 10px 12px; border-radius: 8px;
  background: var(--uc-card); border: 1px solid var(--uc-border);
  max-height: 150px; overflow: auto; font-size: 11px; line-height: 1.65;
}
.uc-note-head { font-weight: 700; color: var(--uc-text); margin: 6px 0 2px; }
.uc-note-head:first-child { margin-top: 0; }
.uc-note-line { color: var(--uc-muted); }
.uc-progress-wrap { margin-top: 12px; }
.uc-progress-text { display: flex; justify-content: space-between; font-size: 11px; color: var(--uc-primary); margin-bottom: 5px; }
.uc-progress-bar { height: 6px; border-radius: 999px; background: var(--uc-border); overflow: hidden; }
.uc-progress-fill { height: 100%; background: var(--uc-primary); transition: width 0.2s; }
.uc-message { margin-top: 10px; font-size: 11px; font-weight: 500; color: var(--uc-primary); }
.uc-message-err { color: var(--uc-danger); }

.uc-channel-label { font-size: 11px; font-weight: 600; color: var(--uc-muted); margin-top: 2px; }
.uc-channel {
  display: flex; align-items: center; justify-content: space-between; gap: 12px;
  border: 1px solid var(--uc-border); border-radius: 9px; padding: 9px 13px; font-size: 11px;
}
.uc-channel > span:first-child { color: var(--uc-muted); }
.uc-channel-badge { border: 1px solid var(--uc-border); border-radius: 999px; padding: 3px 10px; white-space: nowrap; }
.uc-badge-ok { background: var(--uc-primary-soft); color: var(--uc-primary); border-color: var(--uc-primary); }
.uc-badge-same { background: var(--uc-surface); color: var(--uc-muted); }
.uc-badge-error { background: var(--uc-danger-soft); color: var(--uc-danger); }
.uc-badge-idle { background: var(--uc-surface); color: var(--uc-muted); }

.uc-footer {
  display: flex; align-items: center; justify-content: space-between; gap: 10px;
  flex-wrap: wrap; padding: 12px 22px; background: var(--uc-surface);
  border-top: 1px solid var(--uc-border);
}
.uc-footer-left { display: flex; gap: 8px; flex-wrap: wrap; flex: 1 1 auto; }
.uc-install-wrap { display: inline-block; flex: none; margin-left: auto; }
.uc-primary-btn { background: var(--uc-primary) !important; border-color: var(--uc-primary) !important; }
.uc-primary-btn.is-disabled {
  background: var(--uc-surface) !important;
  border-color: var(--uc-border) !important;
  color: var(--uc-muted) !important;
  opacity: 1 !important;
}
@media (max-width: 640px) {
  .uc-footer { flex-direction: column; align-items: stretch; }
  .uc-install-wrap { margin-left: 0; }
}
</style>
