<template>
  <div>
    <h2 class="page-title">设备列表</h2>
    <p class="page-desc">纳管设备、自动识别厂商型号、批量扫描与 Web SSH 终端</p>

    <div class="naop-toolbar">
      <el-button type="primary" @click="openAdd"><el-icon><Plus /></el-icon> 添加设备</el-button>
      <el-button @click="importVisible = true"><el-icon><Upload /></el-icon> 批量导入</el-button>
      <el-button @click="scanVisible = true"><el-icon><Odometer /></el-icon> 扫描网段</el-button>
      <el-button :disabled="!selected.length" :loading="collecting" @click="collectSelected">采集设备信息</el-button>
      <el-button @click="load()"><el-icon><Refresh /></el-icon> 刷新</el-button>
      <el-button type="danger" plain :disabled="!selected.length" @click="remove(selected.map(r => r.id))">批量删除</el-button>
      <el-button @click="exportCsv">导出 CSV</el-button>
      <span class="toolbar-count">{{ selected.length ? `已选中 ${selected.length} 台 / 共 ${total} 台` : `共 ${total} 台设备` }}</span>
      <div class="spacer"></div>
      <el-input v-model="keyword" placeholder="搜索名称 / IP / 厂商" clearable style="width:200px" @keyup.enter="load(1)" @clear="load(1)" />
      <el-select v-model="statusFilter" placeholder="状态" clearable style="width:110px" @change="load(1)">
        <el-option label="在线" value="online" /><el-option label="告警" value="alarm" /><el-option label="离线" value="offline" />
      </el-select>
      <el-button type="primary" @click="load(1)"><el-icon><Search /></el-icon> 查询</el-button>
    </div>

    <div class="naop-card">
      <el-table :data="rows" v-loading="loading" @selection-change="(v) => selected = v"
        @sort-change="onSortChange" size="small" :default-sort="{ prop: 'ip', order: 'ascending' }">
        <el-table-column type="selection" width="42" />
        <el-table-column prop="name" label="设备名称" min-width="130" sortable="custom" />
        <el-table-column prop="ip" label="管理 IP" width="140" sortable="custom" class-name="naop-mono" />
        <el-table-column prop="type" label="设备类型" width="105" sortable="custom">
          <template #default="{ row }"><el-tag size="small" effect="light">{{ typeLabel[row.type] || row.type || '—' }}</el-tag></template>
        </el-table-column>
        <el-table-column prop="user" label="用户名" width="100" sortable="custom" />
        <el-table-column prop="vendor" label="厂商信息" width="110" sortable="custom">
          <template #default="{ row }">
            <el-tag v-if="row.vendor && row.vendor !== '待识别'" size="small" class="vendor-tag" effect="light">{{ row.vendor }}</el-tag>
            <span v-else class="naop-muted">待识别</span>
          </template>
        </el-table-column>
        <el-table-column prop="serial" label="设备序列号" width="140" sortable="custom" show-overflow-tooltip />
        <el-table-column prop="model" label="设备型号" min-width="130" sortable="custom" show-overflow-tooltip />
        <el-table-column prop="os" label="操作系统类型" width="120" sortable="custom" show-overflow-tooltip />
        <el-table-column prop="version" label="操作系统版本" min-width="140" sortable="custom" show-overflow-tooltip />
        <el-table-column prop="status" label="状态" width="100" sortable="custom">
          <template #default="{ row }">
            <el-tag size="small" :type="statusType[row.status] || 'info'" effect="light" class="status-tag">
              <i class="st-dot" />{{ statusLabel[row.status] || row.status }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="220" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openTerminal(row)">终端</el-button>
            <el-button link type="primary" @click="collect([row])">采集</el-button>
            <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
            <el-button link type="danger" @click="remove([row.id])">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-pagination
        style="margin-top:14px;justify-content:flex-end"
        background layout="total, sizes, prev, pager, next, jumper"
        :total="total" v-model:current-page="page" v-model:page-size="size"
        :page-sizes="[20, 50, 100]" @current-change="load()" @size-change="load(1)"
      />
    </div>

    <el-dialog v-model="formVisible" :title="editing ? '编辑设备' : '添加设备'" width="560px" destroy-on-close>
      <el-form :model="form" label-width="100px">
        <el-form-item label="管理 IP" required><el-input v-model="form.ip" placeholder="如 192.168.1.1" /></el-form-item>
        <el-form-item label="设备类型" required>
          <el-select v-model="form.device_category" style="width:100%">
            <el-option v-for="(label, key) in typeLabel" :key="key" :label="label" :value="key" />
            <el-option v-if="!editing" label="自动识别" value="auto" />
          </el-select>
        </el-form-item>
        <el-form-item label="用户名" required><el-input v-model="form.username" /></el-form-item>
        <el-form-item :label="editing ? '新密码' : '密码'" :required="!editing">
          <el-input v-model="form.password" type="password" show-password :placeholder="editing && form.has_password ? '留空表示不修改' : ''" />
        </el-form-item>
        <el-form-item label="SSH 端口"><el-input-number v-model="form.port" :min="1" :max="65535" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="formVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="save">{{ saving ? '正在连接设备识别…' : '保存' }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="importVisible" title="批量导入设备" width="620px" destroy-on-close>
      <div class="naop-toolbar">
        <el-upload :auto-upload="false" :show-file-list="false" accept=".csv,text/csv" :on-change="onCsvFileChange">
          <el-button size="small">选择 CSV 文件</el-button>
        </el-upload>
        <el-button size="small" @click="downloadTemplate">下载模板</el-button>
        <span class="naop-muted">列：ip,username,password,port,device_category,device_type</span>
      </div>
      <el-input v-model="csvText" type="textarea" :rows="7" placeholder="或直接粘贴 CSV 内容（首行为表头）" class="naop-mono" />
      <div v-if="importResults.length" class="naop-pre" style="max-height:180px;margin-top:10px">{{ importResults.join('\n') }}</div>
      <template #footer>
        <el-button @click="importVisible = false">关闭</el-button>
        <el-button type="primary" :loading="importing" @click="runImport">开始导入</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="scanVisible" title="扫描网段" width="680px" destroy-on-close>
      <el-form :model="scanForm" label-width="100px">
        <el-form-item label="扫描目标" required>
          <el-input v-model="scanForm.targets" placeholder="如 192.168.1.0/24 或 192.168.1.1-254 或 192.168.1.1,192.168.1.5" />
          <div class="naop-muted" style="font-size:11px;margin-top:4px">支持 CIDR、区间、枚举，最多 1024 个 IP</div>
        </el-form-item>
        <el-form-item label="端口"><el-input-number v-model="scanForm.port" :min="1" :max="65535" /></el-form-item>
        <el-form-item label="并发数"><el-input-number v-model="scanForm.concurrency" :min="1" :max="200" /></el-form-item>
        <el-form-item label="超时(秒)"><el-input-number v-model="scanForm.timeout" :min="0.1" :max="10" :step="0.1" /></el-form-item>
      </el-form>

      <template v-if="scanResult.length">
        <el-divider content-position="left">扫描结果 · {{ scanSummary }}</el-divider>
        <div class="scan-result-list">
          <div v-for="r in scanResult" :key="r.ip" class="scan-result-item" :class="{ 'sr-existing': r.exists }">
            <el-checkbox v-model="scanSelected[r.ip]" :disabled="r.exists" />
            <span class="sr-ip">{{ r.ip }}</span>
            <span class="sr-port">{{ r.port }}/tcp 开放</span>
            <el-tag v-if="r.exists" size="small" type="warning">已存在</el-tag>
          </div>
        </div>
        <el-divider content-position="left">直接添加选中的设备</el-divider>
        <el-form label-width="100px">
          <el-form-item label="设备类型" required>
            <el-select v-model="batchAdd.device_category" style="width:100%">
              <el-option v-for="(label, key) in typeLabel" :key="key" :label="label" :value="key" />
              <el-option label="自动识别" value="auto" />
            </el-select>
          </el-form-item>
          <el-form-item label="用户名" required><el-input v-model="batchAdd.username" placeholder="admin" /></el-form-item>
          <el-form-item label="密码" required><el-input v-model="batchAdd.password" type="password" show-password /></el-form-item>
          <el-form-item label="设备驱动">
            <el-select v-model="batchAdd.device_type" clearable placeholder="自动识别" style="width:100%">
              <el-option label="自动识别" value="" /><el-option label="Cisco IOS" value="cisco_ios" />
              <el-option label="Huawei VRP" value="huawei" /><el-option label="H3C Comware" value="hp_comware" />
              <el-option label="Juniper Junos" value="juniper_junos" /><el-option label="Linux" value="linux" />
            </el-select>
          </el-form-item>
        </el-form>
      </template>

      <template #footer>
        <el-button @click="scanVisible = false">关闭</el-button>
        <el-button v-if="scanResult.length" @click="exportScanCsv">导出 CSV</el-button>
        <el-button v-if="scanResult.length" type="primary" :loading="batchAdding" @click="batchAddFromScan">
          添加选中设备 ({{ selectedScanIps.length }})
        </el-button>
        <el-button v-else type="primary" :loading="scanning" @click="runScan">开始扫描</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="progressVisible" title="批量添加进度" width="640px" :close-on-click-modal="false">
      <div class="bp-summary">
        <span>{{ progressText }}</span>
        <span class="naop-muted">{{ progressPercent }}%</span>
      </div>
      <el-progress :percentage="progressPercent" :stroke-width="8" :show-text="false" />
      <el-table :data="batchProgress" size="small" class="bp-table" max-height="320">
        <el-table-column prop="ip" label="管理 IP" width="160" class-name="naop-mono" />
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tag v-if="row.state === 'done'" type="success" size="small" effect="light">成功</el-tag>
            <el-tag v-else-if="row.state === 'failed'" type="danger" size="small" effect="light">失败</el-tag>
            <el-tag v-else-if="row.state === 'connecting'" type="primary" size="small" effect="light">连接中</el-tag>
            <el-tag v-else type="info" size="small" effect="plain">等待</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="msg" label="结果" min-width="180" show-overflow-tooltip />
      </el-table>
      <template #footer>
        <el-button :disabled="batchAdding" @click="progressVisible = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue';
import { ElMessage } from 'element-plus';
import { saveAs } from 'file-saver';
import { api, okMessage } from '@/api';
import { useAppStore } from '@/store/app';
import { confirmBox } from '@/utils/confirm';
import { useRefresh } from '@/utils/refresh';

const store = useAppStore();
const typeLabel = { router: '路由器', switch: '交换机', firewall: '防火墙', ac: '无线控制器', server: '服务器' };
const statusLabel = { online: '在线', alarm: '告警', offline: '离线' };
const statusType = { online: 'success', alarm: 'warning', offline: 'danger' };
const sortField = ref('ip');
const sortOrder = ref('asc');
const collecting = ref(false);
const progressPercent = computed(() => {
  if (!batchProgress.value.length) return 0;
  const done = batchProgress.value.filter((p) => p.state === 'done' || p.state === 'failed').length;
  return Math.round(done / batchProgress.value.length * 100);
});
let sse = null;

const rows = ref([]);
const importVisible = ref(false);
const csvText = ref('');
const importing = ref(false);
const importResults = ref([]);
const total = ref(0);
const page = ref(1);
const size = ref(20);
const keyword = ref('');
const statusFilter = ref('');
const selected = ref([]);
const loading = ref(false);
const saving = ref(false);
const formVisible = ref(false);
const editing = ref(null);
const form = reactive({ ip: '', device_category: 'auto', username: '', password: '', port: 22, has_password: false });
const scanVisible = ref(false);
const scanning = ref(false);
const scanForm = reactive({ targets: '', port: 22, concurrency: 50, timeout: 1.0 });
const scanResult = ref([]);
const scanSelected = reactive({});
const batchAdd = reactive({ device_category: 'auto', username: '', password: '', device_type: '' });
const batchAdding = ref(false);
const progressVisible = ref(false);
const batchProgress = ref([]);
const progressText = ref('');

async function load(p = page.value) {
  loading.value = true;
  page.value = p;
  try {
    const res = await api.get('/api/devices/', {
      page: p, size: size.value, all: 1,
      q: keyword.value.trim() || undefined,
      status: statusFilter.value || undefined,
      sort: sortField.value,
      order: sortOrder.value,
    });
    rows.value = res.devices || [];
    total.value = res.total || 0;
  } catch { rows.value = []; }
  finally { loading.value = false; }
}

function openAdd() {
  editing.value = null;
  Object.assign(form, { ip: '', device_category: 'auto', username: '', password: '', port: 22, has_password: false });
  formVisible.value = true;
}

function openEdit(row) {
  editing.value = row;
  Object.assign(form, { ip: row.ip, device_category: row.type, username: row.user, password: '', port: row.port || 22, has_password: row.has_password, });
  formVisible.value = true;
}

async function save() {
  saving.value = true;
  try {
    const payload = {
      ip: form.ip, device_category: form.device_category, username: form.username,
      password: form.password, port: form.port,
    };
    if (editing.value) {
      await api.post(`/api/devices/${editing.value.id}/update/`, payload);
      okMessage('设备已更新');
    } else {
      await api.post('/api/devices/add/', payload);
      okMessage('设备已添加并完成识别');
    }
    formVisible.value = false;
    load(1);
  } finally { saving.value = false; }
}

async function remove(ids) {
  if (!(await confirmBox(`确认删除 ${ids.length} 台设备？`))) return;
  await api.post('/api/devices/delete/', { ids });
  okMessage('已删除');
  load();
}

function onSortChange({ prop, order }) {
  sortField.value = prop || 'ip';
  sortOrder.value = order === 'descending' ? 'desc' : 'asc';
  load(1);
}

async function collect(targets) {
  const list = Array.isArray(targets) ? targets : [targets];
  if (!list.length) return;
  collecting.value = true;
  let okCount = 0, failCount = 0;
  try {
    for (const row of list) {
      try {
        await api.post(`/api/devices/${row.id}/collect/`, {});
        okCount++;
      } catch { failCount++; }
    }
    if (failCount) ElMessage.warning(`采集完成：成功 ${okCount} 台，失败 ${failCount} 台`);
    else okMessage(`采集完成：成功 ${okCount} 台`);
    load();
  } finally { collecting.value = false; }
}

function collectSelected() {
  collect(selected.value);
}

function initStatusSse() {
  if (sse || typeof EventSource === 'undefined') return;
  try {
    sse = new EventSource(api.mediaUrl('/api/devices/status/stream/'));
    sse.onmessage = (e) => {
      try {
        const data = JSON.parse(e.data || '{}');
        if (!data.ok || !Array.isArray(data.devices)) return;
        const map = new Map(data.devices.map((x) => [x.id, x.status]));
        let changed = false;
        rows.value.forEach((r) => {
          if (map.has(r.id) && r.status !== map.get(r.id)) { r.status = map.get(r.id); changed = true; }
        });
        if (changed) {
          // 若启用状态筛选，状态变化后重新拉取以保持筛选一致
          if (statusFilter.value) load();
        }
      } catch { /* 忽略单条心跳解析异常 */ }
    };
  } catch { sse = null; }
}

const scanSummary = computed(() => {
  const total = scanResult.value.length;
  const exists = scanResult.value.filter((r) => r.exists).length;
  return `发现 ${total} 台开放端口 · 新增 ${total - exists} · 已存在 ${exists}`;
});
const selectedScanIps = computed(() => Object.keys(scanSelected).filter((ip) => scanSelected[ip]));

async function runScan() {
  scanning.value = true;
  try {
    const [res, all] = await Promise.all([
      api.post('/api/devices/scan/', scanForm),
      api.get('/api/devices/', { page: 1, size: 1000, all: 1 }),
    ]);
    const existing = new Set((all.devices || []).map((d) => d.ip));
    scanResult.value = (res.results || []).map((r) => ({ ...r, exists: existing.has(r.ip) }));
    Object.keys(scanSelected).forEach((k) => delete scanSelected[k]);
    scanResult.value.forEach((r) => { scanSelected[r.ip] = !r.exists; });
    okMessage(`扫描完成：探测 ${res.scanned} 个，发现 ${res.found} 个开放端口`);
  } finally { scanning.value = false; }
}

function exportScanCsv() {
  const lines = ['ip,username,password,port,device_category,device_type'];
  scanResult.value.forEach((r) => lines.push(`${r.ip},,,,auto,`));
  downloadCsv(`scan_result_${new Date().toISOString().slice(0, 10)}.csv`, lines.join('\n'));
}

async function batchAddFromScan() {
  const ips = selectedScanIps.value;
  if (!ips.length) return ElMessage.warning('请选择至少一台设备');
  if (!batchAdd.username.trim() || !batchAdd.password) return ElMessage.warning('请输入用户名与密码');
  const ok = await confirmBox(`确定添加 ${ips.length} 台设备吗？`, '确认批量添加', { type: 'info' });
  if (!ok) return;
  scanVisible.value = false;
  progressVisible.value = true;
  batchAdding.value = true;
  batchProgress.value = ips.map((ip) => ({ ip, state: 'pending', msg: '等待' }));
  let okCount = 0, failCount = 0;
  const conc = Math.min(3, ips.length);
  let cursor = 0;
  const worker = async () => {
    for (;;) {
      const i = cursor++;
      if (i >= ips.length) return;
      const item = batchProgress.value[i];
      item.state = 'connecting'; item.msg = '连接中…';
      const done = batchProgress.value.filter((p) => p.state === 'done' || p.state === 'failed').length;
      progressText.value = `进度 ${Math.min(i + 1, ips.length)} / ${ips.length}（已处理 ${done} · 成功 ${okCount} · 失败 ${failCount}）`;
      try {
        const r = await api.post('/api/devices/add/', {
          ip: item.ip,
          username: batchAdd.username.trim(),
          password: batchAdd.password,
          port: scanForm.port,
          device_category: batchAdd.device_category,
          device_type: batchAdd.device_type,
        });
        item.state = 'done'; item.msg = r.device?.name || '添加成功';
        okCount++;
      } catch (e) {
        item.state = 'failed'; item.msg = e.message || '失败';
        failCount++;
      }
    }
  };
  await Promise.all(Array.from({ length: conc }, worker));
  progressText.value = `完成：成功 ${okCount} / ${ips.length}，失败 ${failCount}`;
  batchAdding.value = false;
  load(1);
}

function openTerminal(row) { store.openTerminal(row); }

const CSV_HEADER = 'ip,username,password,port,device_category,device_type';
function downloadCsv(filename, text) {
  saveAs(new Blob(['\ufeff' + text], { type: 'text/csv;charset=utf-8' }), filename);
}
function downloadTemplate() {
  downloadCsv('device_template.csv', CSV_HEADER + '\n192.168.1.1,admin,admin,22,auto,huawei\n');
}
async function exportCsv() {
  // 后端分页上限 1000，分页循环拉全，避免超过 1000 台时被静默截断
  const all = [];
  const pageSize = 1000;
  for (let p = 1; p <= 1000; p++) {
    const res = await api.get('/api/devices/', {
      page: p, size: pageSize, all: 1,
      q: keyword.value.trim() || undefined,
      status: statusFilter.value || undefined,
      sort: sortField.value,
      order: sortOrder.value,
    });
    const batch = res.devices || [];
    all.push(...batch);
    if (batch.length < pageSize || all.length >= (res.total || 0)) break;
  }
  const esc = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
  const lines = [CSV_HEADER];
  all.forEach((d) => {
    lines.push([d.ip, d.user, '', d.port || 22, d.type || 'auto', d.netmiko_type || ''].map(esc).join(','));
  });
  downloadCsv('devices.csv', lines.join('\n'));
  okMessage(`已导出 ${all.length} 台设备`);
}
function parseCsvLine(line) {
  const out = []; let cur = '', quoted = false;
  for (let i = 0; i < line.length; i++) {
    const c = line[i];
    if (c === '"') { if (quoted && line[i + 1] === '"') { cur += '"'; i++; } else quoted = !quoted; }
    else if (c === ',' && !quoted) { out.push(cur); cur = ''; }
    else cur += c;
  }
  out.push(cur);
  return out;
}
async function onCsvFileChange(uploadFile) {
  const raw = uploadFile?.raw;
  if (!raw) return;
  try { csvText.value = await raw.text(); }
  catch { ElMessage.warning('CSV 文件读取失败'); }
}
async function runImport() {
  const lines = csvText.value.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  if (lines.length < 2) return ElMessage.warning('请提供表头及至少一行数据');
  const header = parseCsvLine(lines[0]).map((h) => h.trim().toLowerCase());
  const idx = (name) => header.indexOf(name);
  const ii = idx('ip'), ui = idx('username'), pi = idx('password'),
    poi = idx('port'), ci = idx('device_category'), ti = idx('device_type');
  if (ii < 0 || ui < 0 || pi < 0) return ElMessage.warning('表头必须包含 ip,username,password');
  importing.value = true;
  importResults.value = [];
  try {
    for (let i = 1; i < lines.length; i++) {
      const c = parseCsvLine(lines[i]);
      const payload = {
        ip: (c[ii] || '').trim(),
        username: (c[ui] || '').trim(),
        password: (c[pi] || '').trim(),
        port: Number(c[poi] || 22) || 22,
        device_category: (c[ci] || 'auto').trim() || 'auto',
        device_type: (c[ti] || '').trim(),
      };
      if (!payload.ip) { importResults.value.push(`第 ${i + 1} 行：缺少 IP，跳过`); continue; }
      try {
        await api.post('/api/devices/add/', payload);
        importResults.value.push(`第 ${i + 1} 行 ${payload.ip}：成功`);
      } catch (err) {
        importResults.value.push(`第 ${i + 1} 行 ${payload.ip}：失败 ${err.message}`);
      }
    }
    okMessage(`导入结束：成功 ${importResults.value.filter((r) => r.endsWith('成功')).length} / ${lines.length - 1}`);
    load(1);
  } finally { importing.value = false; }
}

useRefresh(() => load());
onMounted(() => { load(1); initStatusSse(); });
onBeforeUnmount(() => { sse?.close(); sse = null; });
</script>

<style scoped lang="scss">
.toolbar-count { font-size: 12px; color: var(--naop-muted); white-space: nowrap; }
.bp-summary { display: flex; align-items: center; justify-content: space-between; font-size: 12px; margin-bottom: 10px; }
.bp-table { margin-top: 14px; }
.status-tag { display: inline-flex; align-items: center; gap: 5px; }
.st-dot { width: 6px; height: 6px; border-radius: 50%; display: inline-block; background: currentColor; }
.scan-result-list { max-height: 220px; overflow: auto; border: 1px solid var(--naop-border); border-radius: 8px; padding: 6px; }
.scan-result-item { display: flex; align-items: center; gap: 10px; padding: 6px 10px; border-radius: 6px; font-size: 12px; }
.scan-result-item:hover { background: var(--naop-bg); }
.scan-result-item.sr-existing { opacity: 0.65; }
.sr-ip { font-family: Consolas, monospace; font-weight: 600; min-width: 140px; }
.sr-port { color: var(--naop-muted); flex: 1; }
</style>
