<template>
  <div>
    <h2 class="page-title">网络拓扑</h2>
    <p class="page-desc">基于 LLDP 自动发现设备互联与链路聚合；首次采集可能需要 1~3 分钟</p>

    <div class="topo-card">
      <div class="topo-toolbar">
        <div class="topo-toolbar-left">
          <span id="topoSub" class="topo-sub is-warning">正在加载拓扑…</span>
        </div>
        <div class="topo-toolbar-right">
          <el-input v-model="keyword" size="small" clearable placeholder="搜索设备名 / IP…"
            style="width:190px" @input="onSearch" @keyup.enter="topo?.focusFirstHit?.()">
            <template #prefix><el-icon><Search /></el-icon></template>
          </el-input>
          <el-select v-model="subnetFilter" size="small" clearable placeholder="全部子网"
            style="width:132px" @change="v => topo?.setSubnetFilter(v)">
            <el-option v-for="s in subnets" :key="s" :label="s" :value="s" />
          </el-select>
          <el-button size="small" type="primary" :loading="fetching" @click="runFetch">获取拓扑信息</el-button>
          <el-button size="small" :loading="refreshing" @click="runRefresh">刷新</el-button>
          <el-button size="small" @click="topo?.fitView()">适应视图</el-button>
          <el-button size="small" @click="topo?.resetLayout()">重置布局</el-button>
          <el-select v-model="linkLabelMode" size="small" style="width:112px"
            @change="v => topo?.setLinkLabelMode(v)">
            <el-option label="两端接口名" value="port" />
            <el-option label="利用率" value="util" />
            <el-option label="隐藏接口" value="off" />
          </el-select>
          <el-button size="small" @click="labelsVisible = topo?.toggleLabels()">
            {{ labelsVisible ? '隐藏标签' : '显示标签' }}
          </el-button>
        </div>
      </div>

      <div class="topo-subbar">
        <div class="topo-chips">
          <el-button v-for="f in filterDefs" :key="f.key" size="small"
            class="topo-chip" :class="{ 'is-active': filters[f.key] }"
            :type="filters[f.key] ? 'primary' : 'default'" plain
            @click="toggleFilter(f.key)">
            <i class="chip-dot" :style="{ background: f.color }"></i>{{ f.label }}
            <span v-if="f.countId" class="chip-count" :id="f.countId">0</span>
          </el-button>
        </div>
        <div class="topo-stats" id="topoStats">
          <span><b id="statNodes">0</b> 台设备</span>
          <span class="stat-sep">·</span>
          <span><b id="statLinks">0</b> 条链路</span>
          <span class="stat-sep">·</span>
          <span><b id="statLags">0</b> 组聚合</span>
          <span class="stat-sep">·</span>
          <span id="statMix">—</span>
        </div>
      </div>

      <div class="topo-stage" id="topoStage"
        data-icon-router="/icons/router.svg"
        data-icon-switch="/icons/switch.svg"
        data-icon-firewall="/icons/firewall.svg"
        data-icon-ac="/icons/ac.svg"
        data-icon-server="/icons/server.svg">
        <svg id="topoSvg"></svg>
        <div class="topo-boxselect" id="topoBoxSelect" hidden></div>
        <div class="topo-hint">滚轮缩放 · 拖拽平移 · 拖动节点调整 · 框选批量移动 · 右键菜单</div>

        <div class="topo-legend">
          <span class="legend-item"><i class="legend-dot" style="background:#10b981"></i>在线</span>
          <span class="legend-item"><i class="legend-dot" style="background:#f59e0b"></i>告警</span>
          <span class="legend-item"><i class="legend-dot" style="background:#ef4444"></i>离线</span>
          <span class="legend-sep"></span>
          <span class="legend-item"><i class="legend-dot" style="background:#10b981"></i>&lt;20%</span>
          <span class="legend-item"><i class="legend-dot" style="background:#409eff"></i>20-50%</span>
          <span class="legend-item"><i class="legend-dot" style="background:#f59e0b"></i>50-80%</span>
          <span class="legend-item"><i class="legend-dot" style="background:#ef4444"></i>&gt;80%</span>
          <span class="legend-sep"></span>
          <span class="legend-item"><img src="/icons/router.svg" alt="">路由器</span>
          <span class="legend-item"><img src="/icons/switch.svg" alt="">交换机</span>
          <span class="legend-item"><img src="/icons/firewall.svg" alt="">防火墙</span>
          <span class="legend-item"><img src="/icons/ac.svg" alt="">无线控制器</span>
          <span class="legend-item"><img src="/icons/server.svg" alt="">服务器</span>
        </div>

        <TopologySidePanel
          :mode="panelMode"
          :title="panelTitle"
          :node-payload="nodePayload"
          :link-payload="linkPayload"
          @close="closePanel"
          @goto-node="gotoNode"
          @open-detail-card="openDetailCard"
        />

        <TopologyContextMenu
          :visible="ctxVisible"
          :x="ctxX"
          :y="ctxY"
          :items="ctxItems"
          @select="chooseContextItem"
        />
      </div>
    </div>

    <TopologyDeviceCard
      v-model="detailVisible"
      :device-id="detailDeviceId"
      :node="detailNode"
      @open-terminal="store.openTerminal($event)"
      @goto-device="gotoNode(String($event))"
    />
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, reactive, ref } from 'vue';
import { Search } from '@element-plus/icons-vue';
import { useAppStore } from '@/store/app';
import { useRefresh } from '@/utils/refresh';
import '@/styles/topology.scss';
import { initTopology, type TopoContextItem, type TopoNodePanelPayload } from '@/assets/topology-engine';
import type { TopologyLink, TopologyNode } from '@/types';
import TopologyDeviceCard from '@/components/topology/TopologyDeviceCard.vue';
import TopologySidePanel from '@/components/topology/TopologySidePanel.vue';
import TopologyContextMenu from '@/components/topology/TopologyContextMenu.vue';

type EngineHandle = ReturnType<typeof initTopology>;

const store = useAppStore();
const subnets = ref<string[]>([]);
const subnetFilter = ref('');
const keyword = ref('');
const labelsVisible = ref(true);
const linkLabelMode = ref('port');
const fetching = ref(false);
const refreshing = ref(false);
const filters = reactive<Record<string, boolean>>({ online: true, alarm: true, offline: true, lag: false });
const filterDefs = [
  { key: 'online', label: '在线', color: '#10b981', countId: 'chipCountOnline' },
  { key: 'alarm', label: '告警', color: '#f59e0b', countId: 'chipCountAlarm' },
  { key: 'offline', label: '离线', color: '#ef4444', countId: 'chipCountOffline' },
  { key: 'lag', label: '只看聚合', color: '#409eff' },
];

const panelMode = ref<'none' | 'node' | 'link'>('none');
const panelTitle = ref('详情');
const nodePayload = ref<TopoNodePanelPayload | null>(null);
const linkPayload = ref<{ link: TopologyLink; source: TopologyNode; target: TopologyNode } | null>(null);

const detailVisible = ref(false);
const detailDeviceId = ref<number | string | null>(null);
const detailNode = ref<TopologyNode | null>(null);

const ctxVisible = ref(false);
const ctxX = ref(0);
const ctxY = ref(0);
const ctxItems = ref<(TopoContextItem | '-')[]>([]);

let topo: EngineHandle = null;
let searchTimer: ReturnType<typeof setTimeout> | null = null;

function closePanel() {
  panelMode.value = 'none';
  nodePayload.value = null;
  linkPayload.value = null;
}
function openDetailCard(deviceId: number | string) {
  detailDeviceId.value = deviceId;
  detailNode.value = nodePayload.value?.node || null;
  detailVisible.value = true;
}
function gotoNode(id: string) {
  const target = topo?.focusNodeById?.(id);
  if (target) openDetailCard(target.id);
}

function onSearch() {
  if (searchTimer) clearTimeout(searchTimer);
  searchTimer = setTimeout(() => topo?.setSearch(keyword.value), 200);
}
function toggleFilter(key: string) {
  filters[key] = !filters[key];
  topo?.setFilter(key, filters[key]);
}
async function runFetch() {
  fetching.value = true;
  try { await topo?.fetchTopology(); } finally { fetching.value = false; }
}
async function runRefresh() {
  refreshing.value = true;
  try { await topo?.refresh(); } finally { refreshing.value = false; }
}
function chooseContextItem(item: TopoContextItem) {
  ctxVisible.value = false;
  item.action?.();
}

useRefresh(runFetch);
onMounted(() => {
  topo = initTopology({
    onSubnets: (list) => { subnets.value = list; },
    onOpenTerminal: (device) => store.openTerminal(device),
    onSearchText: (text) => { keyword.value = text; },
    onLabelsChange: (visible) => { labelsVisible.value = visible; },
    onLoading: (kind, active) => {
      if (kind === 'fetch') fetching.value = active;
      if (kind === 'refresh') refreshing.value = active;
    },
    onNodePanel: (payload) => {
      panelMode.value = 'node';
      panelTitle.value = payload.node.name;
      nodePayload.value = payload;
      linkPayload.value = null;
    },
    onLinkPanel: (payload) => {
      panelMode.value = 'link';
      panelTitle.value = payload.link._isBundle && (payload.link._memberCount || 0) > 1 ? '链路束详情' : '链路详情';
      linkPayload.value = payload;
      nodePayload.value = null;
    },
    onClosePanel: closePanel,
    onDetailCard: openDetailCard,
    onCloseDetailCard: () => { detailVisible.value = false; },
    onContextMenu: ({ x, y, items }) => {
      ctxX.value = x;
      ctxY.value = y;
      ctxItems.value = items;
      ctxVisible.value = true;
    },
    onCloseContextMenu: () => { ctxVisible.value = false; },
  });
});
onBeforeUnmount(() => {
  if (searchTimer) clearTimeout(searchTimer);
  topo?.destroy();
  topo = null;
});
</script>
