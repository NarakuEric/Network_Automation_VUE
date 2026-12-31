<template>
  <aside v-if="mode !== 'none'" class="topo-panel topo-panel-vue">
    <div class="topo-panel-head">
      <h4>{{ title }}</h4>
      <el-button text circle aria-label="关闭" @click="emit('close')">
        <el-icon><Close /></el-icon>
      </el-button>
    </div>

    <div class="topo-panel-body">
      <template v-if="mode === 'node' && nodePayload">
        <div class="panel-device">
          <img :src="iconOf(nodePayload.node.type)" alt="">
          <div>
            <div class="pd-name">{{ nodePayload.node.name }}</div>
            <div class="pd-sub">{{ nodePayload.node.vendor }} · {{ nodePayload.node.model }}</div>
          </div>
        </div>
        <el-descriptions :column="1" size="small" border class="panel-fields">
          <el-descriptions-item label="管理 IP"><span class="mono">{{ nodePayload.node.ip }}</span></el-descriptions-item>
          <el-descriptions-item label="类型">{{ TYPE_LABEL[nodePayload.node.type] || nodePayload.node.type }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            <el-tag :type="statusTagType(nodePayload.node.status)" size="small" effect="plain">{{ statusText(nodePayload.node.status) }}</el-tag>
          </el-descriptions-item>
        </el-descriptions>
        <el-button size="small" type="primary" text @click="emit('open-detail-card', nodePayload.node.id)">查看完整设备卡片</el-button>

        <div class="panel-neighbors-title">LLDP 邻居 ({{ nodePayload.plainNeighbors.length }})</div>
        <div class="panel-neighbors">
          <div v-if="!nodePayload.plainNeighbors.length" class="tdc-note">无邻居</div>
          <div
            v-for="(nb, i) in nodePayload.plainNeighbors"
            :key="i"
            class="panel-neighbor"
            @click="goto(nb.other?.id)"
          >
            <div class="pn-name">{{ nb.other?.name || '未知设备' }}</div>
            <div class="pn-ports mono">{{ prettyPort(nb.local) }} ↔ {{ prettyPort(nb.remote) }}</div>
          </div>
        </div>

        <template v-if="nodePayload.aggGroups.length">
          <div class="panel-neighbors-title">聚合端口 ({{ nodePayload.aggGroups.length }})</div>
          <div class="panel-neighbors">
            <div
              v-for="(g, i) in nodePayload.aggGroups"
              :key="i"
              class="panel-neighbor panel-neighbor-lag"
              @click="goto(g.other?.id)"
            >
              <div class="pn-name">
                <el-tag size="small" type="primary" effect="plain">{{ g.group }}</el-tag>
                {{ g.other?.name || '未知设备' }}
              </div>
              <div class="pn-ports mono">
                {{ g.ports.map((p: any) => `${prettyPort(p.local)} ↔ ${prettyPort(p.remote)}`).join(' · ') }}
              </div>
            </div>
          </div>
        </template>
      </template>

      <template v-else-if="mode === 'link' && linkPayload">
        <div class="tdc-section">
          <div class="tdc-section-head">
            <span>{{ linkKind }}</span>
            <el-tag :type="healthTag" size="small" effect="plain">{{ healthText }}</el-tag>
          </div>
          <div class="td-endpoints">
            <div class="td-endpoint" @click="goto(linkPayload.source?.id)">
              <img :src="iconOf(linkPayload.source?.type)" alt="">
              <div><b>{{ linkPayload.source?.name }}</b><span class="mono">{{ linkPayload.source?.ip }}</span></div>
            </div>
            <span class="td-arrow">↔</span>
            <div class="td-endpoint" @click="goto(linkPayload.target?.id)">
              <img :src="iconOf(linkPayload.target?.type)" alt="">
              <div><b>{{ linkPayload.target?.name }}</b><span class="mono">{{ linkPayload.target?.ip }}</span></div>
            </div>
          </div>
        </div>

        <div class="tdc-section">
          <div class="tdc-section-head"><span>两端端口与带宽</span></div>
          <el-descriptions :column="1" size="small" border>
            <el-descriptions-item :label="`${linkPayload.source?.name || '本端'} 端口`">
              <span class="mono">{{ localPortText }}</span>
            </el-descriptions-item>
            <el-descriptions-item :label="`${linkPayload.source?.name || '本端'} 利用率`">
              {{ utilText(linkPayload.link.localUtil, linkPayload.link.localStatus) }}
              <span v-if="linkPayload.link.localInUtil != null" class="tdc-note">入 {{ linkPayload.link.localInUtil }}% / 出 {{ linkPayload.link.localOutUtil }}%</span>
            </el-descriptions-item>
            <el-descriptions-item :label="`${linkPayload.target?.name || '对端'} 端口`">
              <span class="mono">{{ remotePortText }}</span>
            </el-descriptions-item>
            <el-descriptions-item :label="`${linkPayload.target?.name || '对端'} 利用率`">
              {{ utilText(linkPayload.link.remoteUtil, linkPayload.link.remoteStatus) }}
              <span v-if="linkPayload.link.remoteInUtil != null" class="tdc-note">入 {{ linkPayload.link.remoteInUtil }}% / 出 {{ linkPayload.link.remoteOutUtil }}%</span>
            </el-descriptions-item>
            <el-descriptions-item label="聚合组">
              <el-tag v-if="agg.isAggregated" size="small" type="primary" effect="plain">{{ agg.group || 'LAG' }}</el-tag>
              <span v-else class="tdc-note">未聚合</span>
              <span v-if="agg.memberCount > 1" class="tdc-note">（{{ agg.memberCount }} 成员）</span>
            </el-descriptions-item>
            <el-descriptions-item label="峰值利用率">{{ linkPayload.link.util ?? 0 }}%</el-descriptions-item>
            <el-descriptions-item v-if="isBundle" label="物理链路">{{ linkPayload.link._memberCount }} 条</el-descriptions-item>
          </el-descriptions>
        </div>

        <div v-if="isBundle && Array.isArray(linkPayload.link._members)" class="tdc-section">
          <div class="tdc-section-head"><span>成员链路</span><span class="tdc-note">{{ linkPayload.link._memberCount }} 条</span></div>
          <div class="panel-neighbors">
            <div v-for="(m, i) in linkPayload.link._members" :key="i" class="panel-neighbor">
              <span class="td-idx">{{ i + 1 }}</span>
              <span class="mono">{{ prettyPort(m.localPort) }} ↔ {{ prettyPort(m.remotePort) }}</span>
              <span class="tdc-note">{{ m.util != null ? m.util + '%' : '—' }}</span>
            </div>
          </div>
        </div>

        <div class="panel-actions">
          <el-button size="small" type="primary" @click="goto(linkPayload.source?.id)">查看本端设备</el-button>
          <el-button size="small" @click="goto(linkPayload.target?.id)">查看对端设备</el-button>
          <el-button size="small" @click="copyPorts">复制端口对</el-button>
        </div>
      </template>
    </div>
  </aside>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import { ElMessage } from 'element-plus';
import { Close } from '@element-plus/icons-vue';
import type { TopologyLink, TopologyNode } from '@/types';

const props = defineProps<{
  mode: 'none' | 'node' | 'link';
  title: string;
  nodePayload?: { node: TopologyNode; plainNeighbors: any[]; aggGroups: any[] } | null;
  linkPayload?: { link: TopologyLink; source: TopologyNode; target: TopologyNode } | null;
}>();
const emit = defineEmits<{
  (e: 'close'): void;
  (e: 'goto-node', id: string): void;
  (e: 'open-detail-card', id: number | string): void;
}>();

const ICONS: Record<string, string> = {
  router: '/icons/router.svg', switch: '/icons/switch.svg', firewall: '/icons/firewall.svg',
  ac: '/icons/ac.svg', server: '/icons/server.svg',
};
const TYPE_LABEL: Record<string, string> = {
  router: '路由器', switch: '交换机', firewall: '防火墙', ac: '无线控制器', server: '服务器',
};
const PORT_PREFIX: Record<string, string> = {
  'GigabitEthernet': 'Gi', 'Ten-GigabitEthernet': 'XGe', 'Twenty-FiveGigE': '25Ge',
  'FortyGigE': '40Ge', 'HundredGigE': '100Ge', 'Ethernet': 'Eth',
  'ge-': 'ge-', 'xe-': 'xe-', 'et-': 'et-', 'ae': 'ae',
};

const agg = computed(() => props.linkPayload?.link.aggregation || { isAggregated: false, group: '', memberCount: 0 });
const isBundle = computed(() => !!props.linkPayload?.link._isBundle && (props.linkPayload.link._memberCount || 0) > 1);
const linkKind = computed(() => agg.value.isAggregated ? '链路聚合（LAG）' : (isBundle.value ? '多物理链路' : '单条物理链路'));
const healthText = computed(() => {
  const u = props.linkPayload?.link.util || 0;
  return u >= 80 ? '拥塞' : u >= 50 ? '高负载' : '正常';
});
const healthTag = computed(() => (healthText.value === '拥塞' ? 'danger' : healthText.value === '高负载' ? 'warning' : 'success') as 'danger' | 'warning' | 'success');
const localPortText = computed(() => {
  const l = props.linkPayload?.link;
  return agg.value.isAggregated ? (agg.value.localGroup || agg.value.group || 'LAG') : prettyPort(l?.localPort);
});
const remotePortText = computed(() => {
  const l = props.linkPayload?.link;
  return agg.value.isAggregated ? (agg.value.remoteGroup || agg.value.group || 'LAG') : prettyPort(l?.remotePort);
});

function iconOf(type?: string) { return ICONS[type || ''] || ICONS.server; }
function statusTagType(s?: string) { return s === 'online' ? 'success' : s === 'alarm' ? 'warning' : s === 'offline' ? 'danger' : 'info'; }
function statusText(s?: string) { return ({ online: '在线', alarm: '告警', offline: '离线' } as Record<string, string>)[s || ''] || '未知'; }
function utilText(u?: number, status?: string) {
  const st = ({ up: 'Up', down: 'Down', admin_down: '管理关闭', unknown: '未知' } as Record<string, string>)[status || ''] || '未知';
  return `${u != null ? u + '%' : '—'}（${st}）`;
}
function prettyPort(port?: string): string {
  if (!port) return '—';
  let p = String(port);
  for (const [full, short] of Object.entries(PORT_PREFIX)) {
    if (p.startsWith(full)) return short + p.slice(full.length);
  }
  return p;
}
function goto(id?: string) { if (id) emit('goto-node', id); }
function copyPorts() {
  const l = props.linkPayload?.link;
  if (!l) return;
  const txt = isBundle.value && Array.isArray(l._members)
    ? l._members.map(m => `${prettyPort(m.localPort)} ↔ ${prettyPort(m.remotePort)}`).join('\n')
    : `${prettyPort(l.localPort)} ↔ ${prettyPort(l.remotePort)}`;
  navigator.clipboard?.writeText(txt)
    .then(() => ElMessage.success('已复制端口对'))
    .catch(() => ElMessage.error('复制失败'));
}
</script>

<style scoped lang="scss">
.panel-device { display: flex; align-items: center; gap: 10px; margin-bottom: 12px; img { width: 34px; height: 34px; } }
.pd-name { font-size: 14px; font-weight: 600; }
.pd-sub { color: var(--naop-muted); font-size: 12px; }
.panel-fields { margin-bottom: 10px; }
.panel-neighbors-title { font-size: 12.5px; font-weight: 600; margin: 14px 0 8px; }
.panel-neighbors { display: flex; flex-direction: column; gap: 6px; }
.panel-neighbor {
  padding: 7px 9px; border-radius: $radius-sm; cursor: pointer;
  background: var(--naop-bg); font-size: 12px;
  &:hover { background: var(--naop-border); }
  .pn-name { font-weight: 500; margin-bottom: 3px; }
  .pn-ports { color: var(--naop-muted); font-size: 11px; word-break: break-all; }
}
.panel-actions { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 14px; }
.td-endpoints { display: flex; align-items: center; gap: 8px; margin-top: 8px; }
.td-endpoint {
  display: flex; align-items: center; gap: 6px; flex: 1; min-width: 0;
  padding: 6px; border-radius: $radius-sm; background: var(--naop-bg); cursor: pointer;
  img { width: 26px; height: 26px; }
  b { display: block; font-size: 12px; }
  span { display: block; font-size: 11px; color: var(--naop-muted); }
}
.td-arrow { color: var(--naop-muted); }
.td-idx { display: inline-block; width: 16px; color: var(--naop-muted); }
.mono { font-family: $font-mono; }
.tdc-note { color: var(--naop-muted); font-size: 11.5px; }
.tdc-section { margin-bottom: 14px; }
.tdc-section-head { display: flex; align-items: center; justify-content: space-between; font-size: 13px; font-weight: 600; margin-bottom: 8px; }
</style>
