<template>
  <div>
    <h2 class="page-title">日志中心</h2>
    <p class="page-desc">操作审计与运行日志集中查看、筛选与导出；敏感信息自动脱敏，审计仅保留摘要</p>

    <div class="naop-toolbar">
      <el-radio-group v-model="source" size="small" @change="reload">
        <el-radio-button value="audit">操作审计</el-radio-button>
        <el-radio-button value="file">运行日志</el-radio-button>
      </el-radio-group>
      <el-select v-model="filters.level" size="small" clearable placeholder="全部级别" style="width:110px" @change="reload(1)">
        <el-option label="INFO" value="INFO" /><el-option label="WARNING" value="WARNING" /><el-option label="ERROR" value="ERROR" />
      </el-select>
      <template v-if="source === 'audit'">
        <el-select v-model="filters.category" size="small" clearable placeholder="全部类别" style="width:120px" @change="reload(1)">
          <el-option v-for="(label, key) in CATEGORIES" :key="key" :label="label" :value="key" />
        </el-select>
        <el-select v-model="filters.result" size="small" clearable placeholder="全部结果" style="width:105px" @change="reload(1)">
          <el-option label="成功" value="success" /><el-option label="失败" value="failure" /><el-option label="拒绝" value="denied" />
        </el-select>
      </template>
      <el-input v-model="filters.q" size="small" clearable placeholder="搜索关键字 / 设备 / 操作"
        style="width:220px" @keyup.enter="reload(1)" @clear="reload(1)" />
      <el-button type="primary" size="small" @click="reload(1)"><el-icon><Search /></el-icon> 查询</el-button>
      <div class="spacer"></div>
      <el-switch v-model="autoRefresh" size="small" active-text="自动刷新" @change="toggleAuto" />
      <el-button size="small" @click="reload()"><el-icon><Refresh /></el-icon> 刷新</el-button>
      <el-button size="small" @click="exportCsv">导出 CSV</el-button>
      <el-button size="small" type="danger" plain @click="clearLogs">清空</el-button>
    </div>

    <div class="naop-card">
      <el-table :data="rows" v-loading="loading" size="small" empty-text="暂无日志记录">
        <template v-if="source === 'audit'">
          <el-table-column prop="time" label="时间" width="165" class-name="naop-mono" />
          <el-table-column label="级别" width="90">
            <template #default="{ row }">
              <el-tag :type="levelType(row.level)" size="small">{{ row.level }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="categoryLabel" label="类别" width="105" />
          <el-table-column prop="action" label="操作" width="150" class-name="naop-mono" />
          <el-table-column label="设备" width="170" show-overflow-tooltip>
            <template #default="{ row }">{{ row.deviceName || (row.deviceIp || '—') }}</template>
          </el-table-column>
          <el-table-column label="结果" width="80">
            <template #default="{ row }">
              <el-tag :type="row.result === 'success' ? 'success' : row.result === 'denied' ? 'warning' : 'danger'" size="small">
                {{ resultLabel[row.result] || row.result }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="耗时" width="85">
            <template #default="{ row }">{{ row.durationMs != null ? row.durationMs + ' ms' : '—' }}</template>
          </el-table-column>
          <el-table-column prop="detail" label="摘要" min-width="220" show-overflow-tooltip />
        </template>
        <template v-else>
          <el-table-column prop="time" label="时间" width="180" class-name="naop-mono" />
          <el-table-column label="级别" width="90">
            <template #default="{ row }">
              <el-tag :type="levelType(row.level)" size="small">{{ row.level }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="logger" label="模块" width="210" show-overflow-tooltip class-name="naop-mono" />
          <el-table-column prop="file" label="文件" width="130" class-name="naop-mono" />
          <el-table-column prop="message" label="内容" min-width="320" show-overflow-tooltip />
        </template>
      </el-table>
      <el-pagination style="margin-top:12px;justify-content:flex-end" background
        layout="total, sizes, prev, pager, next" :total="total"
        v-model:current-page="page" v-model:page-size="size"
        :page-sizes="[50, 100, 200]" @current-change="load" @size-change="reload(1)" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, reactive, ref } from 'vue';
import { ElMessage } from 'element-plus';
import { Refresh, Search } from '@element-plus/icons-vue';
import { api, okMessage } from '@/api';
import { confirmBox } from '@/utils/confirm';
import { useRefresh } from '@/utils/refresh';
import { saveAs } from 'file-saver';

const CATEGORIES = {
  device: '设备管理', collect: '数据采集', backup: '备份', config: '配置下发',
  terminal: 'SSH 终端', topology: '拓扑', system: '系统', security: '安全', frontend: '前端异常',
};
const resultLabel = { success: '成功', failure: '失败', denied: '拒绝' };

const source = ref('audit');
const filters = reactive({ level: '', category: '', result: '', q: '' });
const rows = ref([]);
const total = ref(0);
const page = ref(1);
const size = ref(50);
const loading = ref(false);
const autoRefresh = ref(false);
let timer = null;

function levelType(level) {
  return level === 'ERROR' ? 'danger' : level === 'WARNING' ? 'warning' : 'info';
}
function params(extra = {}) {
  return {
    source: source.value,
    level: filters.level || undefined,
    category: source.value === 'audit' ? (filters.category || undefined) : undefined,
    result: source.value === 'audit' ? (filters.result || undefined) : undefined,
    q: filters.q.trim() || undefined,
    page: page.value,
    size: size.value,
    ...extra,
  };
}
async function load(p = page.value) {
  page.value = p;
  loading.value = true;
  try {
    const res = await api.get('/api/logs/', params({ page: p }));
    rows.value = res.logs || [];
    total.value = res.total || 0;
  } catch {
    rows.value = [];
  } finally {
    loading.value = false;
  }
}
function reload(p = page.value) { load(p); }
function toggleAuto() {
  clearInterval(timer);
  timer = null;
  if (autoRefresh.value) timer = setInterval(() => load(), 15000);
}
async function exportCsv() {
  try {
    const res = await api.get('/api/logs/export/', params(), { responseType: 'blob' } as any);
    saveAs(new Blob([res], { type: 'text/csv;charset=utf-8' }),
      source.value === 'audit' ? 'naop-audit-logs.csv' : 'naop-run-logs.csv');
    okMessage('日志已导出');
  } catch { /* 错误由请求拦截器统一提示 */ }
}
async function clearLogs() {
  const ok = await confirmBox(
    source.value === 'audit' ? '确认清空全部操作审计记录？' : '确认清空全部运行日志文件？',
    '清空日志', { type: 'warning' },
  );
  if (!ok) return;
  await api.post('/api/logs/clear/', { source: source.value });
  okMessage('已清空');
  reload(1);
}
useRefresh(() => load());
onMounted(() => load(1));
onBeforeUnmount(() => clearInterval(timer));
</script>
