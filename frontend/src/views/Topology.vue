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
          <el-button size="small" @click="labelsVisible = topo.toggleLabels()">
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

        <aside class="topo-panel" id="topoPanel" style="display:none">
          <div class="topo-panel-head">
            <h4 id="topoPanelTitle">详情</h4>
            <el-button text circle class="topo-panel-close" id="btnTopoPanelClose" aria-label="关闭" @click="topo?.closePanel()">
              <el-icon><Close /></el-icon>
            </el-button>
          </div>
          <div class="topo-panel-body" id="topoPanelBody"></div>
        </aside>

        <div class="topo-context" id="topoContext" hidden></div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, reactive, ref } from 'vue';
import { Close, Search } from '@element-plus/icons-vue';
import { useAppStore } from '@/store/app';
import '@/styles/topology.css';
import { initTopology } from '@/assets/topology-legacy.js';

const store = useAppStore();
const subnets = ref([]);
const subnetFilter = ref('');
const keyword = ref('');
const labelsVisible = ref(true);
const linkLabelMode = ref('port');
const fetching = ref(false);
const refreshing = ref(false);
const filters = reactive({ online: true, alarm: true, offline: true, lag: false });
const filterDefs = [
  { key: 'online', label: '在线', color: '#10b981', countId: 'chipCountOnline' },
  { key: 'alarm', label: '告警', color: '#f59e0b', countId: 'chipCountAlarm' },
  { key: 'offline', label: '离线', color: '#ef4444', countId: 'chipCountOffline' },
  { key: 'lag', label: '只看聚合', color: '#409eff' },
];
let topo = null;
let searchTimer = null;

function onSearch() {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => topo?.setSearch(keyword.value), 200);
}

function toggleFilter(key) {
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
  });
});
onBeforeUnmount(() => {
  clearTimeout(searchTimer);
  topo?.destroy();
  topo = null;
});
</script>
