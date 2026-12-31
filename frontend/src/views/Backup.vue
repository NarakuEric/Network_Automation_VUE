<template>
  <div>
    <h2 class="page-title">设备备份</h2>
    <p class="page-desc">通过 SSH 拉取设备当前运行配置并归档（含 SHA-256 校验与历史对比），支持多台批量备份</p>

    <div class="naop-toolbar">
      <DeviceSelect v-model="deviceIds" multiple managed-only placeholder="选择一台或多台设备" width="360px" />
      <el-button type="primary" :loading="busy" @click="run"><el-icon><DocumentCopy /></el-icon> 立即备份配置</el-button>
      <div class="spacer"></div>
      <el-tag type="info" size="small">已选 {{ (deviceIds || []).length }} 台设备</el-tag>
    </div>

    <div v-for="item in results" :key="item.id" class="naop-card" style="margin-bottom:12px">
      <div class="res-head">
        <strong>{{ item.name }}</strong>
        <el-tag :type="item.ok ? 'success' : 'danger'" size="small">{{ item.ok ? '完成' : '失败' }}</el-tag>
        <span v-if="item.ok" class="muted">{{ item.filename }} · {{ item.size }} 字节</span>
        <span v-else class="muted">{{ item.error }}</span>
        <div class="spacer" />
        <el-button v-if="item.ok" size="small" @click="download(item)">下载备份文件</el-button>
      </div>
      <div v-if="item.ok" class="naop-pre" style="min-height:160px;max-height:320px">{{ item.content }}</div>
    </div>
    <el-empty v-if="!results.length" description="选择一台或多台设备后点击「立即备份配置」" />
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue';
import { ElMessage } from 'element-plus';
import { api, okMessage } from '@/api';
import DeviceSelect from '@/components/DeviceSelect.vue';

const deviceIds = ref([]);
const busy = ref(false);
const results = ref([]);

async function run() {
  if (!deviceIds.value?.length) return ElMessage.warning('请先选择设备');
  busy.value = true;
  results.value = [];
  try {
    const all = await api.get('/api/devices/', { page: 1, size: 1000, all: 1 });
    const byId = Object.fromEntries((all.devices || []).map((d) => [d.id, d]));
    for (const id of deviceIds.value) {
      const name = byId[id]?.name || `#${id}`;
      try {
        const res = await api.post('/api/backup/run/', { device_id: id });
        results.value.push({ id, name, ok: true, filename: res.filename, content: res.content, size: res.size });
      } catch (e) {
        results.value.push({ id, name, ok: false, error: e.message });
      }
    }
    const okCount = results.value.filter((r) => r.ok).length;
    okMessage(`备份结束：成功 ${okCount} / ${results.value.length} 台`);
  } finally { busy.value = false; }
}

function download(item) {
  const blob = new Blob([item.content], { type: 'text/plain;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = item.filename || 'backup.cfg';
  a.click();
  URL.revokeObjectURL(a.href);
}
</script>

<style scoped lang="scss">
.res-head { display: flex; gap: 10px; align-items: center; margin-bottom: 10px; flex-wrap: wrap; }
.muted { color: var(--naop-muted); font-size: 12px; }
</style>
