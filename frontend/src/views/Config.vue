<template>
  <div>
    <h2 class="page-title">设备配置</h2>
    <p class="page-desc">建立交互式配置会话，逐条下发命令并保存配置；也可以打开 Web SSH 终端</p>

    <div class="naop-toolbar">
      <DeviceSelect v-model="deviceId" managed-only placeholder="选择要配置的设备" />
      <el-button type="primary" :loading="busy" @click="connect"><el-icon><Link /></el-icon> 建立会话</el-button>
      <el-button :disabled="!sessionId" @click="save"><el-icon><Document /></el-icon> 保存配置</el-button>
      <el-button type="danger" plain :disabled="!sessionId" @click="disconnect">断开会话</el-button>
      <div class="spacer"></div>
      <el-tag v-if="sessionId" type="success" size="small">会话已建立 · {{ deviceType }}</el-tag>
      <el-button v-if="deviceId" @click="openTerminal">打开 SSH 终端</el-button>
    </div>

    <div class="naop-card">
      <div class="cmd-row">
        <el-input v-model="command" placeholder="输入配置命令，回车执行（支持多次执行）" :disabled="!sessionId" @keyup.enter="exec" />
        <el-button type="primary" :disabled="!sessionId || !command.trim()" :loading="busy" @click="exec">执行</el-button>
      </div>
      <div class="naop-pre" style="margin-top:12px;min-height:320px">{{ output || '// 会话输出将显示在这里' }}</div>
    </div>
  </div>
</template>

<script setup>
import { onBeforeUnmount, ref } from 'vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import { api, okMessage } from '@/api';
import DeviceSelect from '@/components/DeviceSelect.vue';
import { useAppStore } from '@/store/app';

const store = useAppStore();
const deviceId = ref(null);
const sessionId = ref('');
const deviceType = ref('');
const command = ref('');
const output = ref('');
const busy = ref(false);

const DANGER_RE = /(?:^|[;\n|&])\s*(?:reload|reboot|poweroff|halt|erase|delete|format|factory-reset|write\s+erase|clear\s+startup-config|reset\s+saved-configuration)\b/i;

async function connect() {
  if (!deviceId.value) return ElMessage.warning('请先选择设备');
  busy.value = true;
  try {
    // 切换设备前释放旧 SSH 会话，避免会话泄漏
    if (sessionId.value) {
      await api.post('/api/config/disconnect/', { session_id: sessionId.value }).catch(() => {});
      sessionId.value = '';
    }
    const res = await api.post('/api/config/connect/', { device_id: deviceId.value });
    sessionId.value = res.session_id;
    deviceType.value = res.device_type || '';
    output.value = `[会话已建立] ${deviceType.value} · 耗时 ${res.elapsed}ms\n\n`;
    okMessage('配置会话已建立');
  } finally { busy.value = false; }
}

async function exec() {
  if (!sessionId.value || !command.value.trim()) return;
  const cmd = command.value.trim();
  let confirm = false;
  if (DANGER_RE.test(cmd)) {
    try {
      await ElMessageBox.confirm(
        `即将下发可能影响设备运行或配置的命令：\n${cmd}\n\n请确认已核对目标设备与命令。`,
        '危险命令二次确认',
        { type: 'warning', confirmButtonText: '确认执行', cancelButtonText: '取消' },
      );
      confirm = true;
    } catch { return; }
  }
  busy.value = true;
  try {
    const res = await api.post('/api/config/exec/', { session_id: sessionId.value, command: cmd, confirm });
    output.value += `\n$ ${cmd}\n${res.output || ''}${res.error ? '\n[错误] ' + res.error : ''}\n`;
    command.value = '';
  } catch { /* 错误由拦截器统一提示 */ }
  finally { busy.value = false; }
}

async function save() {
  const res = await api.post('/api/config/save/', { session_id: sessionId.value });
  output.value += `\n[保存配置] ${res.output || '完成'}\n`;
  okMessage('配置已保存');
}

async function disconnect() {
  await api.post('/api/config/disconnect/', { session_id: sessionId.value });
  sessionId.value = '';
  output.value += '\n[会话已断开]\n';
  okMessage('会话已断开');
}

function openTerminal() {
  const d = store.devices.find((x) => x.id === deviceId.value);
  store.openTerminal(d || { id: deviceId.value });
}

onBeforeUnmount(() => {
  if (sessionId.value) {
    api.post('/api/config/disconnect/', { session_id: sessionId.value }).catch(() => {});
    sessionId.value = '';
  }
});
</script>

<style scoped>
.cmd-row { display: flex; gap: 8px; }
</style>
