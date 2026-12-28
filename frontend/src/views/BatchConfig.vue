<template>
  <div>
    <h2 class="page-title">批量采集</h2>
    <p class="page-desc">对多台设备批量执行「采集事件」中的 show 命令，并自动归档为信息采集备份</p>

    <div class="naop-toolbar">
      <DeviceSelect v-model="deviceIds" multiple managed-only placeholder="选择多台设备" width="360px" />
      <el-select v-model="eventId" placeholder="选择采集事件" style="width:240px" @focus="loadEvents">
        <el-option v-for="e in events" :key="e.id" :label="e.name" :value="e.id" />
      </el-select>
      <el-button type="primary" :loading="busy" @click="run">开始执行</el-button>
      <div class="spacer"></div>
      <el-tag type="info" size="small">已选 {{ (deviceIds || []).length }} 台设备</el-tag>
    </div>

    <div v-for="item in results" :key="item.id" class="naop-card" style="margin-bottom:12px">
      <div class="res-head">
        <strong>{{ item.name }}</strong>
        <el-tag :type="item.ok ? 'success' : 'danger'" size="small">{{ item.ok ? '完成' : '失败' }}</el-tag>
        <span class="muted">{{ item.error || item.filename || '' }}</span>
      </div>
      <div v-if="item.commands?.length" class="naop-pre" style="max-height:260px">
        <div v-for="(c, i) in item.commands" :key="i">
          <div style="color:#58a5f2">$ {{ c.command }}</div>
          <div>{{ c.output || c.error || '(无输出)' }}</div>
        </div>
      </div>
    </div>
    <el-empty v-if="!results.length" description="选择设备与采集事件后点击「开始执行」" />
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue';
import { api, okMessage } from '@/api';
import DeviceSelect from '@/components/DeviceSelect.vue';

const deviceIds = ref([]);
const eventId = ref(null);
const events = ref([]);
const results = ref([]);
const busy = ref(false);

async function loadEvents() {
  const res = await api.get('/api/events/');
  events.value = res.events || [];
}

async function run() {
  if (!deviceIds.value?.length || !eventId.value) return;
  busy.value = true;
  results.value = [];
  try {
    const all = await api.get('/api/devices/', { page: 1, size: 1000, all: 1 });
    const byId = Object.fromEntries((all.devices || []).map((d) => [d.id, d]));
    for (const id of deviceIds.value) {
      const d = byId[id];
      try {
        const res = await api.post('/api/collect/exec/', { device_id: id, event_id: eventId.value });
        results.value.push({ id, name: d?.name || `#${id}`, ok: true, filename: res.filename, commands: res.results || [] });
      } catch (e) {
        results.value.push({ id, name: d?.name || `#${id}`, ok: false, error: e.message });
      }
    }
    okMessage('批量执行结束');
  } finally { busy.value = false; }
}

onMounted(loadEvents);
</script>

<style scoped>
.res-head { display: flex; align-items: center; gap: 10px; margin-bottom: 10px; }
.muted { color: var(--naop-muted); font-size: 12px; }
</style>
