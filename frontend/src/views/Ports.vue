<template>
  <div>
    <h2 class="page-title">端口管理</h2>
    <p class="page-desc">设备端口台账与 LLDP 对端关系，支持从设备自动采集端口状态</p>

    <div class="naop-toolbar">
      <DeviceSelect v-model="deviceId" placeholder="全部设备 / 按设备筛选" clearable @update:model-value="load" />
      <el-input v-model="kw" placeholder="搜索端口 / 对端 / 描述" clearable style="width:240px" />
      <el-button type="primary" @click="load">查询</el-button>
      <div class="spacer"></div>
      <el-button @click="collect" :loading="collecting">采集所选设备端口</el-button>
      <el-button type="primary" @click="openPort()"><el-icon><Plus /></el-icon> 新增端口</el-button>
      <el-button type="danger" plain :disabled="!ids.length" @click="remove(ids)">批量删除</el-button>
    </div>

    <div class="naop-card">
      <el-table :data="filtered" size="small" @selection-change="(v) => ids = v.map(r => r.id)">
        <el-table-column type="selection" width="42" />
        <el-table-column prop="deviceName" label="所属设备" min-width="150" />
        <el-table-column prop="name" label="端口名" width="130" class-name="naop-mono" />
        <el-table-column prop="portType" label="类型" width="100" />
        <el-table-column prop="speed" label="速率" width="100" />
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="row.status === 'up' ? 'success' : row.status === 'down' ? 'danger' : 'info'" size="small">{{ row.statusLabel }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="description" label="描述" min-width="150" show-overflow-tooltip />
        <el-table-column prop="peerDeviceName" label="对端设备" width="150" />
        <el-table-column prop="peerPort" label="对端端口" width="130" />
        <el-table-column label="来源" width="90">
          <template #default="{ row }"><el-tag :type="row.isAuto ? 'primary' : 'info'" size="small">{{ row.isAuto ? '采集' : '手填' }}</el-tag></template>
        </el-table-column>
        <el-table-column label="操作" width="120" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openPort(row)">编辑</el-button>
            <el-button link type="danger" @click="remove([row.id])">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog v-model="visible" :title="form.id ? '编辑端口' : '新增端口'" width="560px" destroy-on-close>
      <el-form :model="form" label-width="100px">
        <el-form-item label="所属设备" required>
          <DeviceSelect v-model="form.device_id" width="100%" />
        </el-form-item>
        <el-form-item label="端口名" required><el-input v-model="form.name" placeholder="如 GigabitEthernet0/0/1" /></el-form-item>
        <el-form-item label="类型"><el-input v-model="form.port_type" /></el-form-item>
        <el-form-item label="速率"><el-input v-model="form.speed" /></el-form-item>
        <el-form-item label="状态">
          <el-select v-model="form.status" style="width:100%">
            <el-option label="Up" value="up" /><el-option label="Down" value="down" />
            <el-option label="管理关闭" value="admin_down" /><el-option label="未知" value="unknown" />
          </el-select>
        </el-form-item>
        <el-form-item label="描述"><el-input v-model="form.description" /></el-form-item>
        <el-form-item label="对端设备名"><el-input v-model="form.peer_device_name" /></el-form-item>
        <el-form-item label="对端端口"><el-input v-model="form.peer_port" /></el-form-item>
      </el-form>
      <template #footer><el-button @click="visible = false">取消</el-button><el-button type="primary" @click="save">保存</el-button></template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import { api, okMessage } from '@/api';
import DeviceSelect from '@/components/DeviceSelect.vue';

const deviceId = ref(null);
const kw = ref('');
const rows = ref([]);
const ids = ref([]);
const visible = ref(false);
const collecting = ref(false);
const form = reactive({ id: null, device_id: null, name: '', port_type: '', speed: '', status: 'unknown', description: '', peer_device_name: '', peer_port: '' });

const filtered = computed(() => {
  const q = kw.value.trim().toLowerCase();
  return q ? rows.value.filter((p) => [p.name, p.deviceName, p.peerDeviceName, p.peerPort, p.description].some((v) => String(v || '').toLowerCase().includes(q))) : rows.value;
});

async function load() {
  const res = await api.get('/api/ports/', deviceId.value ? { device_id: deviceId.value } : {});
  rows.value = res.ports || [];
}
function openPort(row) {
  Object.assign(form, row ? {
    id: row.id,
    device_id: row.deviceId,
    name: row.name,
    port_type: row.portType || '',
    speed: row.speed || '',
    status: row.status || 'unknown',
    description: row.description || '',
    peer_device_name: row.peerDeviceName || '',
    peer_port: row.peerPort || '',
  } : { id: null, device_id: deviceId.value, name: '', port_type: '', speed: '', status: 'unknown', description: '', peer_device_name: '', peer_port: '' });
  visible.value = true;
}
async function save() {
  const payload = { ...form };
  if (form.id) await api.post(`/api/ports/${form.id}/update/`, payload);
  else await api.post('/api/ports/add/', payload);
  okMessage('已保存'); visible.value = false; load();
}
async function remove(ids) {
  await ElMessageBox.confirm(`确认删除 ${ids.length} 个端口？`, '提示', { type: 'warning' });
  await api.post('/api/ports/delete/', { ids }); okMessage('已删除'); load();
}
async function collect() {
  if (!deviceId.value) return ElMessage.warning('请先选择一台设备');
  collecting.value = true;
  try {
    const res = await api.post(`/api/ports/collect/${deviceId.value}/`, {});
    okMessage(`采集完成：新增 ${res.created ?? 0} / 更新 ${res.updated ?? 0} / 共 ${res.total ?? 0} 个端口`);
    load();
  } finally { collecting.value = false; }
}

onMounted(load);
</script>
