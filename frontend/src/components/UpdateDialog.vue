<template>
  <el-dialog v-model="visible" title="更新中心" width="620px" destroy-on-close>
    <div class="upd-head">
      <div>
        <div class="upd-label">当前版本</div>
        <div class="upd-ver">v{{ info.version }} <span class="upd-build">{{ info.buildId }}</span></div>
      </div>
      <el-tag size="small" effect="plain">{{ info.mode === 'portable' ? '便携版' : '安装版' }}</el-tag>
    </div>

    <div class="upd-actions">
      <el-button :loading="busy" @click="check('online')">检查在线更新</el-button>
      <el-button :loading="busy" @click="check('offline')">选择离线更新包</el-button>
      <el-button v-if="info.mode === 'portable'" :loading="busy" @click="rollback">回滚上一版本</el-button>
    </div>

    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon style="margin-bottom:12px" />

    <div v-if="result">
      <el-divider content-position="left">检查结果</el-divider>
      <div v-if="result.configured === false" class="upd-muted">
        {{ result.message }}：把 <code>latest.json</code> 与对应 exe 放在同一文件夹，点「选择离线更新包」即可验签升级。
      </div>
      <template v-else>
        <div class="upd-summary">
          <div>最新版本 <strong>v{{ result.version }}</strong> <span class="upd-build">{{ result.buildId }}</span></div>
          <el-tag :type="result.hasUpdate ? 'warning' : 'success'" size="small">
            {{ result.hasUpdate ? '有新版本' : '已是最新' }}
          </el-tag>
          <el-tag type="success" size="small" effect="plain">Ed25519 已验签</el-tag>
        </div>
        <div v-if="result.notes" class="upd-notes">{{ result.notes }}</div>
        <div v-if="result.hasUpdate" class="upd-install">
          <el-radio-group v-model="kind" size="small">
            <el-radio-button value="setup">安装版</el-radio-button>
            <el-radio-button value="portable">便携版</el-radio-button>
          </el-radio-group>
          <span class="upd-muted">
            {{ result.files?.[kind] ? `${(result.files[kind].size / 1048576).toFixed(1)} MB · SHA-256 ${result.files[kind].sha256.slice(0, 12)}…` : '当前更新源无此类型包' }}
          </span>
          <el-button type="primary" :loading="installing" :disabled="!result.downloads?.[kind]" @click="apply">
            下载并安装
          </el-button>
        </div>
        <el-progress v-if="installing" :percentage="progress.pct" :status="progress.pct === 100 ? 'success' : undefined" style="margin-top:12px">
          <span>{{ progress.stage }} {{ progress.pct }}%</span>
        </el-progress>
        <div class="upd-muted" style="margin-top:10px">
          升级前自动备份数据库；便携版更新失败可用「回滚上一版本」恢复。
        </div>
      </template>
    </div>
  </el-dialog>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { ElMessage } from 'element-plus';

const props = defineProps({ modelValue: Boolean });
const emit = defineEmits(['update:modelValue']);
const visible = ref(props.modelValue);
watch(() => props.modelValue, (v) => { visible.value = v; });
watch(visible, (v) => emit('update:modelValue', v));

const upd = window.naop?.update;
const meta = typeof __NAOP_BUILD_META__ !== 'undefined' ? __NAOP_BUILD_META__ : { version: '', buildId: '' };
const info = ref({ version: meta.version, buildId: meta.buildId, mode: 'installed' });
const result = ref(null);
const kind = ref('setup');
const busy = ref(false);
const installing = ref(false);
const error = ref('');
const progress = ref({ pct: 0, stage: '' });
let offProgress = null;

onMounted(async () => {
  try {
    if (upd) info.value = await upd.info();
  } catch { /* 开发模式下无桌面 IPC */ }
  if (info.value.mode === 'portable') kind.value = 'portable';
  if (upd) offProgress = upd.onProgress((p) => { progress.value = p; });
});
onBeforeUnmount(() => offProgress?.());

async function check(mode) {
  busy.value = true; error.value = ''; result.value = null;
  try {
    if (!upd) throw new Error('仅在桌面版中可用');
    result.value = await upd.check(mode);
    if (result.value?.hasUpdate && result.value.downloads?.portable && info.value.mode === 'portable') kind.value = 'portable';
    else if (result.value?.hasUpdate) kind.value = result.value.downloads?.setup ? 'setup' : 'portable';
  } catch (e) {
    error.value = e.message || String(e);
  } finally { busy.value = false; }
}

async function apply() {
  installing.value = true; error.value = '';
  progress.value = { pct: 0, stage: '准备中' };
  try {
    const r = await upd.apply(result.value, kind.value);
    ElMessage.success(r.message || '更新已启动');
    visible.value = false;
  } catch (e) {
    error.value = e.message || String(e);
  } finally { installing.value = false; }
}

async function rollback() {
  busy.value = true; error.value = '';
  try {
    const r = await upd.rollback();
    ElMessage.success(r.message);
    visible.value = false;
  } catch (e) {
    error.value = e.message || String(e);
  } finally { busy.value = false; }
}
</script>

<style scoped>
.upd-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 14px; }
.upd-label { color: var(--naop-muted); font-size: 12px; }
.upd-ver { font-size: 18px; font-weight: 600; }
.upd-build { font-size: 11px; font-weight: 400; color: var(--naop-muted); margin-left: 6px; }
.upd-actions { display: flex; gap: 8px; flex-wrap: wrap; }
.upd-muted { color: var(--naop-muted); font-size: 12px; line-height: 1.6; }
.upd-summary { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; }
.upd-notes { background: var(--naop-bg); border: 1px solid var(--naop-border); border-radius: 6px; padding: 10px 12px; white-space: pre-wrap; font-size: 12px; line-height: 1.6; max-height: 200px; overflow: auto; }
.upd-install { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-top: 12px; }
</style>
