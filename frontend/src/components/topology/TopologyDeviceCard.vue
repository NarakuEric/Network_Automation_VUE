<template>
  <el-dialog
    :model-value="modelValue"
    width="760px"
    top="6vh"
    class="topo-device-card"
    destroy-on-close
    :show-close="false"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <template #header>
      <div class="tdc-head">
        <img :src="iconSrc" alt="" class="tdc-icon">
        <div class="tdc-title">
          <div class="tdc-name">{{ detail?.device.name || node?.name || '设备详情' }}</div>
          <div class="tdc-sub">
            {{ detail?.device.ip || node?.ip || '' }} ·
            {{ detail?.device.vendor || node?.vendor || '—' }}
            {{ detail?.device.model || node?.model || '' }}
          </div>
        </div>
        <el-tag :type="statusTagType" size="small" effect="dark">{{ statusLabel }}</el-tag>
        <el-button text circle @click="emit('update:modelValue', false)">
          <el-icon><Close /></el-icon>
        </el-button>
      </div>
    </template>

    <div v-loading="loading" class="tdc-body">
      <template v-if="detail">
        <div class="tdc-summary">
          <div class="tdc-summary-item">
            <span class="k">链路 / 聚合</span>
            <span class="v">{{ summary.linkCount }} 条 · {{ summary.lagCount }} 组 / {{ summary.lagMemberCount }} 成员</span>
          </div>
          <div class="tdc-summary-item">
            <span class="k">端口状态</span>
            <span class="v">共 {{ summary.portTotal }} · Up {{ summary.portUp }} · Down {{ summary.portDown }}</span>
          </div>
          <div class="tdc-summary-item">
            <span class="k">端口 / LLDP 采集</span>
            <span class="v">{{ detail.collectedAt || '暂无采集记录' }}</span>
          </div>
          <div class="tdc-summary-item">
            <span class="k">最近配置备份</span>
            <span class="v">{{ detail.backup?.lastBackupAt || '尚未备份' }}<template v-if="detail.backup?.backupCount"> · 共 {{ detail.backup.backupCount }} 份</template></span>
          </div>
        </div>

        <div class="tdc-section">
          <div class="tdc-section-head">
            <span>基本信息</span>
            <span class="tdc-note">{{ detail.device.statusReason }}</span>
          </div>
          <el-descriptions :column="4" size="small" border>
            <el-descriptions-item label="设备类型">{{ typeLabel }}</el-descriptions-item>
            <el-descriptions-item label="管理 IP">{{ detail.device.ip }} : {{ detail.device.port || 22 }}</el-descriptions-item>
            <el-descriptions-item label="厂商">{{ detail.device.vendor || '—' }}</el-descriptions-item>
            <el-descriptions-item label="型号">{{ detail.device.model || '—' }}</el-descriptions-item>
            <el-descriptions-item label="序列号">{{ detail.device.serial || '—' }}</el-descriptions-item>
            <el-descriptions-item label="系统版本">{{ [detail.device.os, detail.device.version].filter(Boolean).join(' ') || '—' }}</el-descriptions-item>
            <el-descriptions-item label="运行时间">{{ detail.device.uptime || '—' }}</el-descriptions-item>
            <el-descriptions-item label="最近心跳">{{ detail.device.monitor_updated || '—' }}</el-descriptions-item>
          </el-descriptions>
        </div>

        <div class="tdc-section">
          <div class="tdc-section-head">
            <span>当前指标</span>
            <span class="tdc-note">超过阈值自动标色</span>
          </div>
          <div class="tdc-metrics">
            <div v-for="m in metricItems" :key="m.label" class="tdc-metric" :class="m.cls">
              <div class="tdc-metric-label">{{ m.label }}</div>
              <el-progress
                :percentage="m.value"
                :stroke-width="8"
                :color="m.color"
                :show-text="false"
              />
              <div class="tdc-metric-val">{{ m.text }}</div>
            </div>
            <div class="tdc-hw">
              <div class="tdc-hw-item"><span>风扇</span><el-tag :type="hwType(detail.metrics.fan)" size="small">{{ hwText(detail.metrics.fan) }}</el-tag></div>
              <div class="tdc-hw-item"><span>电源</span><el-tag :type="hwType(detail.metrics.power)" size="small">{{ hwText(detail.metrics.power) }}</el-tag></div>
            </div>
          </div>
        </div>

        <div class="tdc-section">
          <div class="tdc-section-head">
            <span>接口与邻接</span>
            <div class="tdc-section-tools">
              <el-switch v-model="onlyActive" size="small" active-text="仅活跃 / 邻接" />
              <span class="tdc-note">显示 {{ shownPorts.length }} / 共 {{ detail.portTotal }} 个</span>
            </div>
          </div>
          <el-table :data="shownPorts" size="small" max-height="260" empty-text="暂无端口数据">
            <el-table-column prop="name" label="接口" min-width="120" show-overflow-tooltip>
              <template #default="{ row }">
                <span class="mono">{{ row.name }}</span>
                <el-tag v-if="row.isAggregated" size="small" type="primary" effect="plain" class="tdc-lag">{{ row.lagGroup || 'LAG' }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="状态" width="92">
              <template #default="{ row }">
                <el-tag :type="portTagType(row.status)" size="small" effect="plain">{{ row.statusLabel || row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="speed" label="速率" width="82" show-overflow-tooltip />
            <el-table-column label="入 / 出利用率" width="150">
              <template #default="{ row }">
                <div class="tdc-util">
                  <el-progress :percentage="num(row.inUtil)" :stroke-width="5" :show-text="false" :color="utilColor(num(row.inUtil))" />
                  <span>{{ fmtUtil(row.inUtil) }}</span>
                </div>
                <div class="tdc-util">
                  <el-progress :percentage="num(row.outUtil)" :stroke-width="5" :show-text="false" :color="utilColor(num(row.outUtil))" />
                  <span>{{ fmtUtil(row.outUtil) }}</span>
                </div>
              </template>
            </el-table-column>
            <el-table-column label="对端设备 / 接口" min-width="180" show-overflow-tooltip>
              <template #default="{ row }">
                <span v-if="row.peerDeviceName" class="tdc-peer">
                  → {{ row.peerDeviceName }} <span class="mono">{{ prettyPort(row.peerPort) }}</span>
                </span>
                <span v-else class="tdc-note">{{ row.description || '—' }}</span>
              </template>
            </el-table-column>
          </el-table>
        </div>

        <div class="tdc-section">
          <div class="tdc-section-head">
            <span>LLDP 邻居</span>
            <span class="tdc-note">共 {{ detail.neighbors.length }} 条（点击可跳转设备）</span>
          </div>
          <div v-if="detail.neighbors.length" class="tdc-neighbors">
            <div
              v-for="n in detail.neighbors"
              :key="`${n.peerDeviceId}-${n.localPort}-${n.remotePort}`"
              class="tdc-neighbor"
              @click="emit('goto-device', n.peerDeviceId)"
            >
              <el-tag :type="statusTagTypeOf(n.peerStatus)" size="small" effect="plain">{{ statusTextOf(n.peerStatus) }}</el-tag>
              <span class="tdc-neighbor-name">{{ n.peerDeviceName }}</span>
              <span class="mono tdc-note">{{ n.peerDeviceIp }}</span>
              <span class="mono tdc-neighbor-port">{{ prettyPort(n.localPort) }} ↔ {{ prettyPort(n.remotePort) }}</span>
            </div>
          </div>
          <div v-else class="tdc-note">暂无邻居数据</div>
        </div>
      </template>
      <el-empty v-else-if="!loading" description="无法加载设备详情" />
    </div>

    <template #footer>
      <el-button size="small" @click="copyIp">复制 IP</el-button>
      <el-button size="small" type="primary" @click="openTerminal">打开 SSH 终端</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { ElMessage } from 'element-plus';
import { Close } from '@element-plus/icons-vue';
import { api } from '@/api';
import type { DeviceDetailResponse, DeviceStatus, TopologyNode } from '@/types';

const props = defineProps<{
  modelValue: boolean;
  deviceId: number | string | null;
  node?: TopologyNode | null;
}>();
const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void;
  (e: 'open-terminal', device: any): void;
  (e: 'goto-device', deviceId: number): void;
}>();

const ICONS: Record<string, string> = {
  router: '/icons/router.svg',
  switch: '/icons/switch.svg',
  firewall: '/icons/firewall.svg',
  ac: '/icons/ac.svg',
  server: '/icons/server.svg',
};
const TYPE_LABEL: Record<string, string> = {
  router: '路由器', switch: '交换机', firewall: '防火墙', ac: '无线控制器', server: '服务器',
};
const PORT_PREFIX: Record<string, string> = {
  'GigabitEthernet': 'Gi', 'Ten-GigabitEthernet': 'XGe', 'Twenty-FiveGigE': '25Ge',
  'FortyGigE': '40Ge', 'HundredGigE': '100Ge', 'Ethernet': 'Eth',
  'ge-': 'ge-', 'xe-': 'xe-', 'et-': 'et-', 'ae': 'ae',
};

const loading = ref(false);
const onlyActive = ref(false);
const detail = ref<DeviceDetailResponse | null>(null);

const iconSrc = computed(() => ICONS[detail.value?.device.type || props.node?.type || ''] || ICONS.server);
const typeLabel = computed(() => TYPE_LABEL[detail.value?.device.type || props.node?.type || ''] || detail.value?.device.type || '—');
const statusLabel = computed(() => ({ online: '在线', alarm: '告警', offline: '离线' }[detail.value?.device.status || props.node?.status || ''] || '未知'));
const statusTagType = computed(() => tagOfStatus(detail.value?.device.status || props.node?.status || 'unknown'));
const summary = computed(() => detail.value?.summary || {
  portTotal: detail.value?.portStats?.total || 0,
  portUp: detail.value?.portStats?.up || 0,
  portDown: detail.value?.portStats?.down || 0,
  linkCount: detail.value?.neighbors.length || 0,
  lagCount: 0,
  lagMemberCount: 0,
});
const shownPorts = computed(() => {
  const ports = detail.value?.ports || [];
  if (!onlyActive.value) return ports;
  return ports.filter(p => p.status === 'up' || p.peerDeviceName || p.isAggregated);
});

function tagOfStatus(s: string): 'success' | 'warning' | 'danger' | 'info' {
  return s === 'online' ? 'success' : s === 'alarm' ? 'warning' : s === 'offline' ? 'danger' : 'info';
}
function statusTagTypeOf(s?: DeviceStatus) { return tagOfStatus(s || 'unknown'); }
function statusTextOf(s?: DeviceStatus) {
  return ({ online: '在线', alarm: '告警', offline: '离线' } as Record<string, string>)[s || ''] || '未知';
}
function portTagType(s: string): 'success' | 'danger' | 'warning' | 'info' {
  return s === 'up' ? 'success' : s === 'down' ? 'info' : s === 'admin_down' ? 'warning' : 'info';
}
function num(v: unknown): number {
  const n = Number(v || 0);
  return Number.isFinite(n) ? Math.max(0, Math.min(100, n)) : 0;
}
function fmtUtil(v: unknown): string {
  return v == null || v === '' ? '—' : `${num(v)}%`;
}
function utilColor(u: number): string {
  return u >= 80 ? '#ef4444' : u >= 50 ? '#f59e0b' : u >= 20 ? '#409eff' : '#10b981';
}
function hwText(v: string): string {
  if (!v) return '—';
  if (v === 'err' || /fail|fault|abnormal/i.test(v)) return '异常';
  if (/^(ok|normal)/i.test(v)) return '正常';
  return v;
}
function hwType(v: string): 'success' | 'danger' | 'info' {
  if (!v) return 'info';
  if (v === 'err' || /fail|fault|abnormal/i.test(v)) return 'danger';
  if (/^(ok|normal)/i.test(v)) return 'success';
  return 'info';
}
function prettyPort(port?: string): string {
  if (!port) return '—';
  let p = String(port);
  for (const [full, short] of Object.entries(PORT_PREFIX)) {
    if (p.startsWith(full)) return short + p.slice(full.length);
  }
  return p;
}

const metricItems = computed(() => {
  const m: DeviceDetailResponse['metrics'] = detail.value?.metrics || { cpu: null, mem: null, temp: null, fan: '', power: '' };
  const metric = (label: string, val: number | null, unit: string, warn: number, err: number) => {
    const v = val == null ? null : Number(val);
    const cls = v == null ? '' : v >= err ? 'err' : v >= warn ? 'warn' : '';
    return {
      label,
      value: v == null ? 0 : Math.min(100, Math.max(0, v)),
      text: v == null ? '—' : `${v}${unit}`,
      color: v == null ? '#c0c4cc' : utilColor(v >= warn ? 60 + (v - warn) * 4 : v),
      cls,
    };
  };
  return [
    metric('CPU', m.cpu, '%', 60, 80),
    metric('内存', m.mem, '%', 70, 90),
    metric('温度', m.temp, '°C', 55, 70),
  ];
});

async function load() {
  if (!props.modelValue || !props.deviceId) return;
  loading.value = true;
  detail.value = null;
  try {
    detail.value = await api.get<DeviceDetailResponse>(`/api/devices/${props.deviceId}/detail/`);
  } catch { /* 错误由拦截器统一提示 */ }
  finally { loading.value = false; }
}

watch(() => [props.modelValue, props.deviceId], load, { immediate: true });

function copyIp() {
  const ip = detail.value?.device.ip || props.node?.ip || '';
  navigator.clipboard?.writeText(ip)
    .then(() => ElMessage.success(`已复制 ${ip}`))
    .catch(() => ElMessage.error('复制失败'));
}
function openTerminal() {
  if (!detail.value) return;
  emit('update:modelValue', false);
  emit('open-terminal', {
    id: detail.value.device.id,
    ip: detail.value.device.ip,
    name: detail.value.device.name,
    vendor: detail.value.device.vendor,
    type: detail.value.device.type,
    port: detail.value.device.port,
  });
}
</script>

<style scoped lang="scss">
.tdc-head { display: flex; align-items: center; gap: 10px; }
.tdc-icon { width: 34px; height: 34px; }
.tdc-title { flex: 1; min-width: 0; }
.tdc-name { font-size: 16px; font-weight: 600; }
.tdc-sub { color: var(--naop-muted); font-size: 12px; }
.tdc-body { max-height: 68vh; overflow: auto; }
.tdc-summary {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
  margin-bottom: 14px;
}
.tdc-summary-item {
  @include panel-surface($radius-sm);
  padding: 8px 10px;
  .k { display: block; color: var(--naop-muted); font-size: 11px; margin-bottom: 2px; }
  .v { font-size: 12.5px; font-weight: 500; }
}
.tdc-section { margin-bottom: 16px; }
.tdc-section-head {
  display: flex; align-items: center; justify-content: space-between;
  font-size: 13px; font-weight: 600; margin-bottom: 8px;
}
.tdc-section-tools { display: flex; align-items: center; gap: 10px; }
.tdc-note { color: var(--naop-muted); font-size: 11.5px; font-weight: 400; }
.tdc-metrics { display: flex; gap: 12px; flex-wrap: wrap; }
.tdc-metric {
  @include panel-surface($radius-sm);
  flex: 1; min-width: 120px; padding: 10px 12px;
  &.warn .tdc-metric-val { color: $color-alarm; }
  &.err .tdc-metric-val { color: $color-offline; }
}
.tdc-metric-label { color: var(--naop-muted); font-size: 11px; margin-bottom: 6px; }
.tdc-metric-val { font-size: 16px; font-weight: 600; margin-top: 6px; }
.tdc-hw { display: flex; flex-direction: column; gap: 6px; justify-content: center; min-width: 92px; }
.tdc-hw-item { display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 12px; }
.tdc-lag { margin-left: 4px; }
.tdc-util { display: flex; align-items: center; gap: 6px; font-size: 11px; .el-progress { flex: 1; } }
.tdc-peer { font-size: 12px; }
.tdc-neighbors { display: flex; flex-direction: column; gap: 6px; max-height: 200px; overflow: auto; }
.tdc-neighbor {
  display: flex; align-items: center; gap: 8px;
  padding: 6px 8px; border-radius: $radius-sm;
  background: var(--naop-bg); cursor: pointer;
  &:hover { background: var(--naop-border); }
}
.tdc-neighbor-name { font-size: 12.5px; font-weight: 500; }
.tdc-neighbor-port { margin-left: auto; font-size: 11.5px; }
.mono { font-family: $font-mono; }
</style>
