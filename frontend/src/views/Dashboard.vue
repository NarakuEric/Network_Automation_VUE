<template>
  <div>
    <div class="dash-head">
      <div>
        <h2 class="page-title">仪表盘</h2>
        <p class="page-desc">设备状态概览、厂商分布与性能告警（每 30 秒自动刷新）</p>
      </div>
      <el-button :loading="exporting" @click="exportReport">
        <el-icon><Download /></el-icon><span>导出巡检报告</span>
      </el-button>
    </div>

    <div class="stat-grid">
      <div class="stat-card"><div class="label">纳管设备总数</div><div class="value">{{ agg.total || 0 }}</div></div>
      <div class="stat-card"><div class="label">在线</div><div class="value online">{{ agg.by_status?.online || 0 }}</div></div>
      <div class="stat-card"><div class="label">告警</div><div class="value alarm">{{ agg.by_status?.alarm || 0 }}</div></div>
      <div class="stat-card"><div class="label">离线</div><div class="value offline">{{ agg.by_status?.offline || 0 }}</div></div>
    </div>

    <div class="chart-grid">
      <div class="naop-card">
        <div class="section-title">设备状态分布</div>
        <EChart :option="statusOption" height="260px" />
      </div>
      <div class="naop-card">
        <div class="section-title">厂商 / 类型分布</div>
        <EChart :option="vendorOption" height="260px" />
      </div>
      <div class="naop-card">
        <div class="section-title">资源占用 Top 5</div>
        <EChart :option="topOption" height="260px" />
      </div>
    </div>

    <div class="naop-card">
      <div class="section-title">当前告警</div>
      <el-table :data="alarms" size="small" empty-text="暂无告警">
        <el-table-column prop="name" label="设备" min-width="160" />
        <el-table-column prop="ip" label="管理 IP" width="150" />
        <el-table-column label="告警原因" min-width="260">
          <template #default="{ row }">
            <el-tag v-for="r in row.reasons" :key="r" type="warning" size="small" class="mr">{{ r }}</el-tag>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref } from 'vue';
import { ElMessage } from 'element-plus';
import { saveAs } from 'file-saver';
import { api } from '@/api';
import { useRefresh } from '@/utils/refresh';
import EChart from '@/components/EChart.vue';

const exporting = ref(false);
async function exportReport() {
  exporting.value = true;
  try {
    const res = await api.get('/api/report/inspection/');
    saveAs(new Blob([res.markdown], { type: 'text/markdown;charset=utf-8' }), res.filename || '巡检报告.md');
    ElMessage.success('巡检报告已导出');
  } catch { /* 错误由拦截器统一提示 */ }
  finally { exporting.value = false; }
}

const agg = ref<{ total?: number; by_status: Record<string, any>; by_vendor: Record<string, { total: number }>; by_type: Record<string, any> }>({ by_status: {}, by_vendor: {}, by_type: {} });
const top5 = ref<any[]>([]);
const alarms = ref<any[]>([]);
let timer = null;

const TYPES = { router: '路由器', switch: '交换机', firewall: '防火墙', ac: '无线控制器', server: '服务器' };

async function load() {
  const [s, m] = await Promise.all([
    api.get('/api/dashboard/stats/'),
    api.get('/api/dashboard/monitor_summary/'),
  ]);
  agg.value = s;
  top5.value = m.top5 || [];
  alarms.value = m.alarms || [];
}

const statusOption = computed(() => {
  const b = agg.value.by_status || {};
  return {
    tooltip: { trigger: 'item' },
    legend: { bottom: 0, icon: 'circle' },
    series: [{
      type: 'pie', radius: ['50%', '72%'], center: ['50%', '44%'],
      label: { formatter: '{b}: {c}' },
      data: [
        { value: b.online || 0, name: '在线', itemStyle: { color: '#10b981' } },
        { value: b.alarm || 0, name: '告警', itemStyle: { color: '#f59e0b' } },
        { value: b.offline || 0, name: '离线', itemStyle: { color: '#ef4444' } },
      ],
    }],
  };
});

const vendorOption = computed(() => {
  const byVendor = agg.value.by_vendor || {};
  const vendors = Object.keys(byVendor).sort((a, b) => byVendor[b].total - byVendor[a].total);
  const keys = ['router', 'switch', 'firewall', 'ac', 'server'];
  return {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    legend: { bottom: 0 },
    grid: { left: 50, right: 20, top: 20, bottom: 50 },
    xAxis: { type: 'category', data: vendors },
    yAxis: { type: 'value', minInterval: 1 },
    series: keys.map((k, i) => ({
      name: TYPES[k] || k, type: 'bar', stack: 'total',
      data: vendors.map((v) => byVendor[v]?.[k] || 0),
      itemStyle: { color: ['#409eff', '#67c23a', '#e6a23c', '#f56c6c', '#909399'][i] },
    })),
  };
});

const topOption = computed(() => ({
  tooltip: { trigger: 'axis' },
  legend: { bottom: 0 },
  grid: { left: 110, right: 30, top: 20, bottom: 45 },
  xAxis: { type: 'value', max: 100 },
  yAxis: { type: 'category', data: top5.value.map((d) => d.name).reverse() },
  series: [
    { name: 'CPU %', type: 'bar', data: top5.value.map((d) => d.cpu).reverse(), itemStyle: { color: '#409eff' } },
    { name: 'MEM %', type: 'bar', data: top5.value.map((d) => d.mem).reverse(), itemStyle: { color: '#e6a23c' } },
  ],
}));

useRefresh(load);
onMounted(() => { load(); timer = setInterval(load, 30000); });
onBeforeUnmount(() => clearInterval(timer));
</script>

<style scoped lang="scss">
.section-title { font-size: 14px; font-weight: 600; margin-bottom: 12px; }
.mr { margin-right: 6px; }
.dash-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 14px; }
.dash-head .el-button .el-icon + span { margin-left: 5px; }
</style>
