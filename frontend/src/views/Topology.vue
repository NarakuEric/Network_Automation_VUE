<template>
  <div>
    <h2 class="page-title">网络拓扑</h2>
    <p class="page-desc">基于 LLDP 自动发现设备互联与链路聚合；首次采集可能需要 1~3 分钟</p>

    <div class="naop-toolbar">
      <el-button type="primary" :loading="busy" @click="refresh(false)"><el-icon><Refresh /></el-icon> 刷新拓扑</el-button>
      <el-button :loading="busy" @click="refresh(true)">强制重新采集</el-button>
      <el-tag v-if="taskStatus" :type="taskStatus === 'done' ? 'success' : 'warning'" size="small">{{ taskText }}</el-tag>
      <div class="spacer"></div>
      <el-select v-model="layout" style="width:130px" @change="renderGraph">
        <el-option label="力导向" value="force" /><el-option label="环形" value="circular" /><el-option label="网格" value="grid" />
      </el-select>
      <el-tag type="info" size="small">{{ nodes.length }} 个节点 / {{ links.length }} 条链路</el-tag>
    </div>

    <div class="naop-card" style="position:relative">
      <div ref="canvas" class="topo-canvas"></div>
      <div v-if="!nodes.length && !busy" class="empty-tip">
        暂无拓扑数据，请点击「强制重新采集」从设备获取 LLDP 邻居
      </div>
    </div>

    <div v-if="selected" class="naop-card" style="margin-top:14px">
      <div class="section-title">节点详情 · {{ selected.name || selected.id }}</div>
      <el-descriptions :column="4" size="small" border>
        <el-descriptions-item label="管理 IP">{{ selected.ip }}</el-descriptions-item>
        <el-descriptions-item label="类型">{{ selected.type }}</el-descriptions-item>
        <el-descriptions-item label="厂商">{{ selected.vendor }}</el-descriptions-item>
        <el-descriptions-item label="状态">{{ selected.status }}</el-descriptions-item>
        <el-descriptions-item label="型号" :span="4">{{ selected.model }}</el-descriptions-item>
      </el-descriptions>
    </div>
  </div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue';
import { Graph } from '@antv/g6';
import { api, okMessage } from '@/api';

const canvas = ref(null);
const nodes = ref([]);
const links = ref([]);
const busy = ref(false);
const layout = ref('force');
const taskStatus = ref('');
const selected = ref(null);
let graph = null;
let pollTimer = null;

function statusColor(s) {
  return s === 'online' ? '#10b981' : s === 'alarm' ? '#f59e0b' : '#ef4444';
}

function renderGraph() {
  if (graph) { graph.destroy(); graph = null; }
  if (!canvas.value || !nodes.value.length) return;
  graph = new Graph({
    container: canvas.value,
    autoFit: true,
    padding: 30,
    data: {
      nodes: nodes.value.map((n) => ({ id: String(n.id), data: n })),
      edges: links.value.map((l, i) => ({
        id: `e-${i}`,
        source: String(l.source),
        target: String(l.target),
        data: l,
      })),
    },
    layout: { type: layout.value },
    node: {
      style: {
        size: 36,
        fill: (d) => statusColor(d.data?.status),
        stroke: '#ffffff',
        lineWidth: 2,
        labelText: (d) => `${d.data?.name || d.id}\n${d.id}`,
        labelPlacement: 'bottom',
        labelFontSize: 11,
        labelFill: (d) => (document.documentElement.classList.contains('dark') ? '#e5e7eb' : '#1f2937'),
      },
    },
    edge: {
      style: {
        stroke: '#94a3b8',
        lineWidth: 1.5,
        labelText: (d) => d.data?.localPort ? `${d.data.localPort} ↔ ${d.data.remotePort || ''}` : '',
        labelFontSize: 10,
      },
    },
    behaviors: ['drag-canvas', 'zoom-canvas', 'drag-element', 'click-select'],
  });
  graph.on('node:click', (evt) => {
    selected.value = evt.target?.data?.data || null;
  });
  graph.render();
}

async function applyData(data) {
  nodes.value = data.nodes || [];
  links.value = data.links || [];
  renderGraph();
}

async function pollTask(taskId) {
  clearInterval(pollTimer);
  pollTimer = setInterval(async () => {
    try {
      const res = await api.get('/api/lldp/topology/status/', { task_id: taskId });
      taskStatus.value = res.status;
      if (res.status === 'done') {
        clearInterval(pollTimer);
        busy.value = false;
        await applyData(res);
        okMessage('拓扑采集完成');
      } else if (res.status === 'error') {
        clearInterval(pollTimer);
        busy.value = false;
      }
    } catch (_) {
      clearInterval(pollTimer);
      busy.value = false;
    }
  }, 3000);
}

async function refresh(force = false) {
  busy.value = true;
  taskStatus.value = 'running';
  try {
    const res = await api.get('/api/lldp/topology/', { force: force ? 1 : 0 });
    if (res.async || res.status === 'running') {
      await pollTask(res.task_id);
    } else {
      taskStatus.value = 'done';
      busy.value = false;
      await applyData(res);
    }
  } catch (_) {
    busy.value = false;
    taskStatus.value = 'error';
  }
}

onMounted(() => refresh(false));
onBeforeUnmount(() => { clearInterval(pollTimer); graph?.destroy(); });
</script>

<style scoped>
.topo-canvas { height: 620px; width: 100%; }
.empty-tip { position: absolute; inset: 0; display: grid; place-items: center; color: var(--naop-muted); pointer-events: none; }
.section-title { font-size: 14px; font-weight: 600; margin-bottom: 10px; }
</style>
