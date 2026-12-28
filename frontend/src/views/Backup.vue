<template>
  <div>
    <h2 class="page-title">设备备份</h2>
    <p class="page-desc">通过 SSH 拉取设备当前运行配置并归档（含 SHA-256 校验与历史对比）</p>

    <div class="naop-toolbar">
      <DeviceSelect v-model="deviceId" managed-only placeholder="选择设备" />
      <el-button type="primary" :loading="busy" @click="run"><el-icon><DocumentCopy /></el-icon> 立即备份配置</el-button>
      <div class="spacer"></div>
      <el-button v-if="content" @click="download">下载备份文件</el-button>
    </div>

    <div class="naop-card">
      <div v-if="filename" class="res-head">
        <el-tag type="success">{{ filename }}</el-tag>
        <span class="muted">{{ size }} 字节</span>
      </div>
      <div class="naop-pre" style="min-height:360px">{{ content || '// 备份内容将显示在这里' }}</div>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue';
import { ElMessage } from 'element-plus';
import { api, okMessage } from '@/api';
import DeviceSelect from '@/components/DeviceSelect.vue';

const deviceId = ref(null);
const busy = ref(false);
const filename = ref('');
const content = ref('');
const size = ref(0);

async function run() {
  if (!deviceId.value) return ElMessage.warning('请先选择设备');
  busy.value = true;
  try {
    const res = await api.post('/api/backup/run/', { device_id: deviceId.value });
    filename.value = res.filename;
    content.value = res.content;
    size.value = res.size;
    okMessage(`备份完成：${res.filename}`);
  } finally { busy.value = false; }
}

function download() {
  const blob = new Blob([content.value], { type: 'text/plain;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename.value || 'backup.cfg';
  a.click();
  URL.revokeObjectURL(a.href);
}
</script>

<style scoped>
.res-head { display: flex; gap: 10px; align-items: center; margin-bottom: 12px; }
.muted { color: var(--naop-muted); font-size: 12px; }
</style>
