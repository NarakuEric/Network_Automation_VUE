<template>
  <div>
    <h2 class="page-title">设备监控</h2>
    <p class="page-desc">CPU / 内存 / 温度指标与历史趋势（后台每 5 分钟自动采集，30 秒探活）</p>

    <div class="naop-toolbar">
      <el-button type="primary" @click="load"><el-icon><Refresh /></el-icon> 刷新</el-button>
      <el-button :disabled="!activeId" @click="loadHistory">刷新趋势</el-button>
      <span class="auto-refresh-hint">自动刷新：{{ countdown }} 秒</span>
      <div class="spacer"></div>
      <el-select v-model="activeId" placeholder="选择设备查看趋势" filterable clearable style="width:280px" @change="onSelectDevice">
        <el-option v-for="d in rows" :key="d.id" :label="`${d.name} (${d.ip})`" :value="d.id" />
      </el-select>
      <el-select v-model="hours" style="width:120px" @change="loadHistory">
        <el-option :value="1" label="近 1 小时" /><el-option :value="6" label="近 6 小时" />
        <el-option :value="24" label="近 24 小时" /><el-option :value="72" label="近 3 天" />
      </el-select>
    </div>

    <div v-if="activeId" class="naop-card" style="margin-bottom:14px">
      <div class="section-title">历史趋势 · {{ activeName }}</div>
      <EChart :option="trendOption" height="260px" />
    </div>

    <div class="naop-card">
      <el-table :data="rows" v-loading="loading" size="small" highlight-current-row @row-click="(r) => { activeId = r.id; activeName = r.name; loadHistory(); }">
        <el-table-column prop="name" label="设备名称" min-width="150" />
        <el-table-column prop="ip" label="管理 IP" width="140" />
        <el-table-column prop="vendor" label="厂商" width="110" />
        <el-table-column label="CPU %" width="130" sortable prop="cpu">
          <template #default="{ row }"><el-progress :percentage="Math.round(row.cpu)" :color="usageColor(row.cpu)" :stroke-width="8" /></template>
        </el-table-column>
        <el-table-column label="内存 %" width="130" sortable prop="mem">
          <template #default="{ row }"><el-progress :percentage="Math.round(row.mem)" :color="usageColor(row.mem)" :stroke-width="8" /></template>
        </el-table-column>
        <el-table-column label="温度 ℃" width="100" sortable prop="temp">
          <template #default="{ row }"><span :class="{ 'temp-alarm': row.temp >= 70 }">{{ row.temp }}</span></template>
        </el-table-column>
        <el-table-column prop="fan" label="风扇" width="100" />
        <el-table-column prop="power" label="电源" width="100" />
        <el-table-column prop="uptime" label="运行时长" min-width="140" show-overflow-tooltip />
        <el-table-column prop="updated_at" label="更新时间" width="170" />
      </el-table>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref } from 'vue';
import { api } from '@/api';
import { useRefresh } from '@/utils/refresh';
import EChart from '@/components/EChart.vue';

const rows = ref([]);
const loading = ref(false);
const activeId = ref(null);
const activeName = ref('');
const hours = ref(24);
const history = ref([]);
const countdown = ref(60);
let refreshTimer = null;

function usageColor(v) { return v >= 80 ? 'var(--naop-danger, #ef4444)' : v >= 60 ? 'var(--naop-warning, #f59e0b)' : 'var(--naop-success, #10b981)'; }

async function load() {
  loading.value = true;
  try {
    const res = await api.get('/api/monitor/', { page: 1, size: 1000 });
    rows.value = res.devices || [];
    if (!activeId.value && rows.value.length) {
      activeId.value = rows.value[0].id;
      activeName.value = rows.value[0].name;
      loadHistory();
    }
  } catch { /* 请求错误由拦截器统一提示 */ }
  finally { loading.value = false; }
}

function onSelectDevice(id) {
  const row = rows.value.find((d) => d.id === id);
  activeName.value = row?.name || '';
  loadHistory();
}

async function loadHistory() {
  if (!activeId.value) return;
  try {
    const res = await api.get('/api/monitor/history/', { device_id: activeId.value, hours: hours.value });
    history.value = res.data || [];
  } catch { history.value = []; }
}

const trendOption = computed(() => ({
  tooltip: { trigger: 'axis' },
  legend: { bottom: 0 },
  grid: { left: 50, right: 50, top: 20, bottom: 45 },
  xAxis: { type: 'category', data: history.value.map((h) => h.time) },
  yAxis: [
    { type: 'value', name: '%', min: 0, max: 100 },
    { type: 'value', name: '℃' },
  ],
  series: [
    { name: 'CPU %', type: 'line', smooth: true, data: history.value.map((h) => h.cpu), itemStyle: { color: '#409eff' } },
    { name: 'MEM %', type: 'line', smooth: true, data: history.value.map((h) => h.mem), itemStyle: { color: '#e6a23c' } },
    { name: '温度 ℃', type: 'line', yAxisIndex: 1, smooth: true, data: history.value.map((h) => h.temp), itemStyle: { color: '#ef4444' } },
  ],
}));

useRefresh(() => { load(); loadHistory(); });
onMounted(() => {
  load();
  refreshTimer = setInterval(() => {
    countdown.value -= 1;
    if (countdown.value <= 0) {
      countdown.value = 60;
      load();
    }
  }, 1000);
});
onBeforeUnmount(() => clearInterval(refreshTimer));
</script>

<style scoped lang="scss">
.section-title { font-size: 14px; font-weight: 600; margin-bottom: 10px; }
.auto-refresh-hint { font-size: 12px; color: var(--el-text-color-secondary); }
.temp-alarm { color: var(--naop-danger, #ef4444); font-weight: 600; }
</style>
