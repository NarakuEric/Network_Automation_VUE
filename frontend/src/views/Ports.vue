<template>
  <div>
    <h2 class="page-title">端口管理</h2>
    <p class="page-desc">设备端口台账与 LLDP 对端关系，支持从设备自动采集端口状态</p>

    <div class="naop-toolbar">
      <DeviceSelect v-model="deviceId" placeholder="全部设备 / 按设备筛选" clearable @update:model-value="load(1)" />
      <el-input v-model="kw" placeholder="搜索端口 / 对端 / 描述" clearable style="width:240px" @keyup.enter="load(1)" @clear="load(1)" />
      <el-button type="primary" @click="load(1)">查询</el-button>
      <div class="spacer"></div>
      <el-button @click="collect" :loading="collecting">采集该设备端口</el-button>
      <el-button type="primary" @click="openPort()"><el-icon><Plus /></el-icon> 新增端口</el-button>
      <el-button type="danger" plain :disabled="!ids.length" @click="remove(ids)">批量删除</el-button>
    </div>

    <div class="naop-card">
      <el-table :data="rows" size="small" @selection-change="(v) => ids = v.map(r => r.id)">
        <el-table-column type="selection" width="42" />
        <el-table-column prop="deviceName" label="所属设备" min-width="150" />
        <el-table-column prop="name" label="端口名" width="130" class-name="naop-mono" />
        <el-table-column prop="portType" label="类型" width="100" />
        <el-table-column prop="speed" label="速率" width="100" />
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="row.status === 'up' ? 'success' : row.status === 'down' ? 'danger' : row.status === 'admin_down' ? 'warning' : 'info'" size="small">{{ row.statusLabel }}</el-tag>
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
      <el-pagination style="margin-top:12px;justify-content:flex-end" background
        layout="total, prev, pager, next" :total="total" v-model:current-page="page"
        :page-size="pageSize" @current-change="load" />
    </div>

    <el-dialog v-model="visible" :title="form.id ? '编辑端口' : '新增端口'" width="560px" destroy-on-close>
      <el-form :model="form" label-width="100px">
        <el-form-item label="所属设备" required>
          <DeviceSelect v-model="form.device_id" width="100%" />
        </el-form-item>
        <el-form-item label="端口名" required><el-input v-model="form.name" placeholder="如 GigabitEthernet0/0/1" /></el-form-item>
        <el-form-item label="类型">
          <el-select v-model="form.port_type" style="width:100%" filterable allow-create clearable placeholder="选择或自定义">
            <el-option label="电口" value="电口" /><el-option label="光口" value="光口" />
            <el-option label="VLAN口" value="VLAN口" /><el-option label="环回口" value="环回口" />
            <el-option label="串口" value="串口" /><el-option label="堆叠口" value="堆叠口" />
            <el-option label="聚合口" value="聚合口" /><el-option label="聚合成员" value="聚合成员" />
          </el-select>
        </el-form-item>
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

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue';
import { ElMessage } from 'element-plus';
import { api, okMessage } from '@/api';
import { confirmBox } from '@/utils/confirm';
import { useRefresh } from '@/utils/refresh';
import DeviceSelect from '@/components/DeviceSelect.vue';

const deviceId = ref(null);
const kw = ref('');
const rows = ref([]);
const ids = ref([]);
const visible = ref(false);
const collecting = ref(false);
const page = ref(1);
const pageSize = 100;
const total = ref(0);
const form = reactive({ id: null, device_id: null, name: '', port_type: '', speed: '', status: 'unknown', description: '', peer_device_name: '', peer_port: '' });

async function load(p = page.value) {
  page.value = p;
  try {
    const res = await api.get('/api/ports/', {
      device_id: deviceId.value || undefined, q: kw.value.trim() || undefined,
      page: p, size: pageSize,
    });
    rows.value = res.ports || [];
    total.value = res.total || 0;
  } catch { rows.value = []; }
}
function openPort(row: any = null) {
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
  if (!(await confirmBox(`确认删除 ${ids.length} 个端口？`))) return;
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

useRefresh(() => load());
onMounted(load);
</script>
