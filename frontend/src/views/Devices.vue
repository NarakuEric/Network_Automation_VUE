<template>
  <div>
    <h2 class="page-title">设备列表</h2>
    <p class="page-desc">纳管设备、自动识别厂商型号、批量扫描与 Web SSH 终端</p>

    <div class="naop-toolbar">
      <el-input v-model="keyword" placeholder="搜索名称 / IP / 厂商" clearable style="width:240px" @keyup.enter="load(1)" />
      <el-select v-model="statusFilter" placeholder="状态" clearable style="width:120px" @change="load(1)">
        <el-option label="在线" value="online" /><el-option label="告警" value="alarm" /><el-option label="离线" value="offline" />
      </el-select>
      <el-button type="primary" @click="load(1)"><el-icon><Search /></el-icon> 查询</el-button>
      <div class="spacer"></div>
      <el-button @click="scanVisible = true"><el-icon><Odometer /></el-icon> 扫描发现</el-button>
      <el-button type="primary" @click="openAdd"><el-icon><Plus /></el-icon> 添加设备</el-button>
      <el-button type="danger" plain :disabled="!selected.length" @click="remove(selected.map(r => r.id))">批量删除</el-button>
    </div>

    <div class="naop-card">
      <el-table :data="rows" v-loading="loading" @selection-change="(v) => selected = v" size="small">
        <el-table-column type="selection" width="42" />
        <el-table-column prop="name" label="设备名称" min-width="140" />
        <el-table-column prop="ip" label="管理 IP" width="140" />
        <el-table-column prop="port" label="SSH端口" width="90" />
        <el-table-column prop="type" label="类型" width="90">
          <template #default="{ row }">{{ typeLabel[row.type] || row.type }}</template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag :type="statusType[row.status] || 'info'" size="small">{{ statusLabel[row.status] || row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="vendor" label="厂商" width="110" />
        <el-table-column prop="model" label="型号" min-width="130" show-overflow-tooltip />
        <el-table-column prop="os" label="系统" width="110" />
        <el-table-column prop="version" label="版本" min-width="130" show-overflow-tooltip />
        <el-table-column label="操作" width="240" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openTerminal(row)">终端</el-button>
            <el-button link type="primary" @click="collect(row)">采集</el-button>
            <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
            <el-button link type="danger" @click="remove([row.id])">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-pagination
        style="margin-top:14px;justify-content:flex-end"
        background layout="total, sizes, prev, pager, next"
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
        <el-button type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="scanVisible" title="扫描发现设备" width="560px" destroy-on-close>
      <el-form :model="scanForm" label-width="100px">
        <el-form-item label="目标范围" required>
          <el-input v-model="scanForm.targets" placeholder="如 192.168.1.1-254 或 10.0.0.0/24, 10.0.1.5" />
        </el-form-item>
        <el-form-item label="端口"><el-input-number v-model="scanForm.port" :min="1" :max="65535" /></el-form-item>
        <el-form-item label="并发数"><el-input-number v-model="scanForm.concurrency" :min="1" :max="200" /></el-form-item>
        <el-form-item label="超时(秒)"><el-input-number v-model="scanForm.timeout" :min="0.1" :max="10" :step="0.5" /></el-form-item>
      </el-form>
      <div v-if="scanResult.length" class="naop-pre" style="max-height:200px">{{ scanResult.join('\n') }}</div>
      <template #footer>
        <el-button @click="scanVisible = false">关闭</el-button>
        <el-button type="primary" :loading="scanning" @click="runScan">开始扫描</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import { api, okMessage } from '@/api';
import { useAppStore } from '@/store/app';

const store = useAppStore();
const typeLabel = { router: '路由器', switch: '交换机', firewall: '防火墙', ac: 'AC', ap: 'AP', server: '服务器', terminal: '终端' };
const statusLabel = { online: '在线', alarm: '告警', offline: '离线' };
const statusType = { online: 'success', alarm: 'warning', offline: 'danger' };

const rows = ref([]);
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

async function load(p = page.value) {
  loading.value = true;
  page.value = p;
  try {
    const res = await api.get('/api/devices/', { page: 1, size: 1000, all: 1 });
    let all = res.devices || [];
    const kw = keyword.value.trim().toLowerCase();
    if (kw) all = all.filter((d) => [d.name, d.ip, d.vendor, d.model].some((v) => String(v || '').toLowerCase().includes(kw)));
    if (statusFilter.value) all = all.filter((d) => d.status === statusFilter.value);
    total.value = all.length;
    rows.value = all.slice((p - 1) * size.value, p * size.value);
  } finally { loading.value = false; }
}

function openAdd() {
  editing.value = null;
  Object.assign(form, { ip: '', device_category: 'auto', username: '', password: '', port: 22, has_password: false });
  formVisible.value = true;
}

function openEdit(row) {
  editing.value = row;
  Object.assign(form, { ip: row.ip, device_category: row.type, username: row.user, password: '', port: row.port || 22, has_password: row.has_password });
  formVisible.value = true;
}

async function save() {
  saving.value = true;
  try {
    if (editing.value) {
      await api.post(`/api/devices/${editing.value.id}/update/`, form);
      okMessage('设备已更新');
    } else {
      await api.post('/api/devices/add/', form);
      okMessage('设备已添加，正在后台识别');
    }
    formVisible.value = false;
    load(1);
  } finally { saving.value = false; }
}

async function remove(ids) {
  await ElMessageBox.confirm(`确认删除 ${ids.length} 台设备？`, '提示', { type: 'warning' });
  await api.post('/api/devices/delete/', { ids });
  okMessage('已删除');
  load();
}

async function collect(row) {
  ElMessage.info(`正在采集 ${row.name} ...`);
  const res = await api.post(`/api/devices/${row.id}/collect/`, {});
  okMessage(res.message || `采集完成：${row.name}`);
  load();
}

async function runScan() {
  scanning.value = true;
  try {
    const res = await api.post('/api/devices/scan/', scanForm);
    scanResult.value = (res.results || []).map((r) => `${r.ip}:${r.port} OPEN`);
    okMessage(`扫描完成：探测 ${res.scanned} 个，发现 ${res.found} 个开放端口`);
  } finally { scanning.value = false; }
}

function openTerminal(row) { store.openTerminal(row); }

onMounted(() => load(1));
</script>
