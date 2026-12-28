<template>
  <div>
    <h2 class="page-title">备份历史</h2>
    <p class="page-desc">查看配置/信息备份记录、内容预览、版本对比与下载</p>

    <div class="naop-toolbar">
      <DeviceSelect v-model="deviceId" placeholder="选择设备" @update:model-value="load" />
      <el-select v-model="type" style="width:140px" @change="load">
        <el-option label="全部类型" value="" /><el-option label="配置备份" value="config" /><el-option label="信息采集" value="collect" />
      </el-select>
      <el-button type="primary" @click="load">查询</el-button>
      <div class="spacer"></div>
      <el-button :disabled="selected !== 2" type="warning" @click="diffVisible = true">对比选中两条</el-button>
      <el-button type="danger" plain :disabled="!ids.length" @click="remove">删除选中</el-button>
    </div>

    <div class="naop-card">
      <el-table :data="rows" v-loading="loading" size="small" @selection-change="(v) => { selected = v.length; ids = v.map(r => r.id); }">
        <el-table-column type="selection" width="42" />
        <el-table-column prop="createdAt" label="备份时间" width="180" />
        <el-table-column prop="deviceName" label="设备" min-width="140" />
        <el-table-column prop="typeLabel" label="类型" width="100" />
        <el-table-column prop="filename" label="文件名" min-width="220" show-overflow-tooltip />
        <el-table-column label="大小" width="110">
          <template #default="{ row }">{{ (row.size / 1024).toFixed(1) }} KB</template>
        </el-table-column>
        <el-table-column prop="note" label="备注" width="120" />
        <el-table-column label="操作" width="200" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="view(row)">查看</el-button>
            <el-button link type="primary" @click="download(row)">下载</el-button>
            <el-button link type="danger" @click="removeOne(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog v-model="viewVisible" :title="viewTitle" width="950px" top="5vh">
      <div class="naop-pre" style="max-height:62vh">{{ viewContent }}</div>
    </el-dialog>
    <DiffDialog v-model="diffVisible" :id1="ids[0]" :id2="ids[1]" />
  </div>
</template>

<script setup>
import { ref } from 'vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import { api, http, okMessage } from '@/api';
import { saveAs } from 'file-saver';
import DeviceSelect from '@/components/DeviceSelect.vue';
import DiffDialog from '@/components/DiffDialog.vue';

const deviceId = ref(null);
const type = ref('');
const rows = ref([]);
const loading = ref(false);
const ids = ref([]);
const selected = ref(0);
const viewVisible = ref(false);
const viewTitle = ref('');
const viewContent = ref('');
const diffVisible = ref(false);

async function load() {
  if (!deviceId.value) { rows.value = []; return; }
  loading.value = true;
  try {
    const res = await api.get('/api/backups/', { device_id: deviceId.value, type: type.value });
    rows.value = res.records || [];
  } finally { loading.value = false; }
}

async function view(row) {
  const res = await api.get(`/api/backups/${row.id}/`);
  viewTitle.value = row.filename;
  viewContent.value = res.content || '';
  viewVisible.value = true;
}

async function download(row) {
  const blob = await http.get(`/api/backups/${row.id}/download/`, { responseType: 'blob' });
  saveAs(blob, row.filename);
  ElMessage.success('已开始下载');
}

async function remove() {
  await ElMessageBox.confirm(`确认删除 ${ids.value.length} 条备份记录及文件？`, '提示', { type: 'warning' });
  await api.post('/api/backups/delete/', { ids: ids.value });
  okMessage('已删除');
  load();
}

async function removeOne(row) {
  await ElMessageBox.confirm(`确认删除 ${row.filename}？`, '提示', { type: 'warning' });
  await api.post('/api/backups/delete/', { ids: [row.id] });
  okMessage('已删除');
  load();
}
</script>
