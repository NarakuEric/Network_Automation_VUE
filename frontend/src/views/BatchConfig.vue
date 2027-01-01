<template>
  <div>
    <h2 class="page-title">批量配置下发</h2>
    <p class="page-desc">对多台设备逐条下发配置命令，可选保存配置并实时查看执行结果</p>

    <div class="bc-layout">
      <div class="naop-card bc-left">
        <div class="section-title">选择目标设备</div>
        <div class="bc-dev-toolbar">
          <el-checkbox v-model="checkAll" @change="toggleAll">全选可见</el-checkbox>
          <el-tag size="small" type="info">已选 {{ selectedIds.length }} 台</el-tag>
        </div>
        <el-input v-model="keyword" size="small" clearable placeholder="搜索设备名 / IP" style="margin-bottom:8px" />
        <div class="bc-device-list">
          <el-checkbox-group v-model="selectedIds">
            <div v-for="d in filteredDevices" :key="d.id" class="bc-device-item">
              <el-checkbox :value="d.id">
                <span class="bc-name">{{ d.name }}</span>
                <span class="bc-ip">{{ d.ip }}</span>
              </el-checkbox>
            </div>
          </el-checkbox-group>
          <el-empty v-if="!filteredDevices.length" description="暂无设备" :image-size="50" />
        </div>
      </div>

      <div class="naop-card bc-right">
        <div class="section-title">下发命令</div>
        <el-input v-model="commandsText" type="textarea" :rows="10"
          placeholder="每行一条命令，例如：&#10;interface GigabitEthernet0/1&#10;description uplink-to-core&#10;no shutdown"
          class="naop-mono" />
        <div class="naop-muted" style="font-size:11px;margin-top:6px">以 # 或 ! 开头的行视为注释，会被忽略</div>
        <div class="bc-options">
          <el-checkbox v-model="saveAfter">下发后保存配置</el-checkbox>
          <el-checkbox v-model="stopOnError">遇到失败立即中断（默认跳过失败继续）</el-checkbox>
        </div>
        <div class="bc-actions">
          <el-button type="primary" :loading="running" :disabled="!selectedIds.length || running" @click="start">
            下发配置
          </el-button>
          <el-button v-if="running" type="danger" plain @click="cancelRun">停止下发</el-button>
          <el-button :disabled="running" @click="reset">重置</el-button>
        </div>
      </div>
    </div>

    <div class="naop-card" style="margin-top:14px">
      <div class="section-title">
        执行结果
        <el-tag size="small" :type="statusType" style="margin-left:10px">{{ statusText }}</el-tag>
      </div>
      <div class="naop-pre" style="min-height:120px;max-height:380px">{{ output || '// 点击「下发配置」后在此输出结果…' }}</div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import { ElMessage } from 'element-plus';
import { api } from '@/api';
import { confirmBox } from '@/utils/confirm';
import { useRefresh } from '@/utils/refresh';

const devices = ref([]);
const selectedIds = ref([]);
const keyword = ref('');
const checkAll = ref(false);
const commandsText = ref('');
const saveAfter = ref(true);
const stopOnError = ref(false);
const running = ref(false);
const statusText = ref('等待执行');
const statusType = ref('info');
const output = ref('');
const cancelRequested = ref(false);

const filteredDevices = computed(() => {
  const kw = keyword.value.trim().toLowerCase();
  return kw ? devices.value.filter((d) => [d.name, d.ip].some((v) => String(v || '').toLowerCase().includes(kw))) : devices.value;
});

watch(keyword, () => { checkAll.value = false; });
function toggleAll(val) {
  selectedIds.value = val ? filteredDevices.value.map((d) => d.id) : [];
}
function println(text) {
  output.value += (output.value ? '\n' : '') + text;
}
function now() {
  return new Date().toLocaleTimeString('zh-CN', { hour12: false });
}
function reset() {
  selectedIds.value = [];
  commandsText.value = '';
  saveAfter.value = true;
  stopOnError.value = false;
  output.value = '';
  statusText.value = '等待执行';
  statusType.value = 'info';
}

function cancelRun() {
  if (!running.value) return;
  cancelRequested.value = true;
  println(`[${now()}] 收到停止指令，将在当前命令完成后中止…`);
  statusText.value = '正在停止…';
}

async function loadDevices() {
  const res = await api.get('/api/devices/', { page: 1, size: 1000, all: 1 });
  devices.value = res.devices || [];
}

async function start() {
  const cmds = commandsText.value.split('\n')
    .map((s) => s.trim())
    .filter((s) => s && !s.startsWith('#') && !s.startsWith('!'));
  if (!selectedIds.value.length) return ElMessage.warning('请选择至少一台设备');
  if (!cmds.length) return ElMessage.warning('请至少输入一条有效命令');
  const ok = await confirmBox(
    `即将向 ${selectedIds.value.length} 台设备下发 ${cmds.length} 条配置命令${saveAfter.value ? '并保存配置' : ''}，请确认。`,
    '确认批量下发',
    { confirmButtonText: '开始下发', cancelButtonText: '取消', type: 'warning' },
  );
  if (!ok) return;

  running.value = true;
  cancelRequested.value = false;
  output.value = '';
  statusText.value = '执行中';
  statusType.value = 'warning';
  println(`[${now()}] 批量配置下发开始（${selectedIds.value.length} 台设备 / ${cmds.length} 条命令）`);
  const byId = Object.fromEntries(devices.value.map((d) => [d.id, d]));
  let failedDevices = 0;
  try {
    for (const id of selectedIds.value) {
      if (cancelRequested.value) break;
      const dev = byId[id];
      const label = `${dev?.name || `#${id}`} (${dev?.ip || ''})`;
      println(`\n[${now()}] ${label}`);
      let sessionId = null;
      let devFailed = false;
      try {
        const conn = await api.post('/api/config/connect/', { device_id: id });
        sessionId = conn.session_id;
        println('  ✔ 会话已建立');
        for (const command of cmds) {
          if (cancelRequested.value) { devFailed = true; break; }
          try {
            const r = await api.post('/api/config/exec/', { session_id: sessionId, command });
            if (r.error) {
              println(`  ✕ ${command}：${r.error}`);
              devFailed = true;
            } else {
              println(`  ✔ ${command}`);
              if (r.output) println(`    ${String(r.output).trim().split('\n').join('\n    ')}`);
            }
          } catch (e) {
            println(`  ✕ ${command}：${e.message}`);
            devFailed = true;
          }
          if (devFailed && stopOnError.value) break;
        }
        if (saveAfter.value && !devFailed) {
          try {
            const saved = await api.post('/api/config/save/', { session_id: sessionId });
            println(`  ✔ 配置已保存 ${saved.output ? '：' + String(saved.output).trim().slice(0, 120) : ''}`);
          } catch (e) {
            println(`  ⚠ 保存配置失败：${e.message}`);
          }
        }
      } catch (e) {
        println(`  ✕ 连接失败：${e.message}`);
        devFailed = true;
      } finally {
        if (sessionId) {
          try { await api.post('/api/config/disconnect/', { session_id: sessionId }); } catch { /* 忽略 */ }
        }
      }
      if (devFailed) failedDevices++;
      if (devFailed && stopOnError.value) { println('已启用「遇到失败立即中断」，停止后续设备。'); break; }
    }
    if (cancelRequested.value) {
      println(`\n[${now()}] 已手动停止批量下发：失败 ${failedDevices} 台`);
      statusText.value = '已手动停止';
      statusType.value = 'info';
    } else {
      println(`\n[${now()}] 批量下发结束：失败 ${failedDevices} 台`);
      statusText.value = failedDevices ? `完成（失败 ${failedDevices} 台）` : '全部完成';
      statusType.value = failedDevices ? 'warning' : 'success';
    }
  } finally { running.value = false; }
}

useRefresh(loadDevices);
onMounted(loadDevices);
</script>

<style scoped lang="scss">
.section-title { font-size: 14px; font-weight: 600; margin-bottom: 10px; }
.bc-layout { display: grid; grid-template-columns: 320px minmax(0, 1fr); gap: 14px; }
.bc-dev-toolbar { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }
.bc-device-list { max-height: 420px; overflow: auto; border: 1px solid var(--naop-border); border-radius: 6px; padding: 4px 8px; }
.bc-device-item { padding: 5px 0; border-bottom: 1px solid var(--naop-border); }
.bc-device-item:last-child { border-bottom: 0; }
.bc-name { font-weight: 500; margin-right: 8px; }
.bc-ip { color: var(--naop-muted); font-family: Consolas, monospace; font-size: 11px; }
.bc-options { display: flex; flex-direction: column; gap: 8px; margin-top: 12px; }
.bc-actions { display: flex; gap: 10px; margin-top: 16px; }
@media (max-width: 820px) { .bc-layout { grid-template-columns: 1fr; } }
</style>
