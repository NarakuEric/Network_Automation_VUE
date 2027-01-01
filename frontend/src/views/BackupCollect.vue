<template>
  <div>
    <h2 class="page-title">信息备份</h2>
    <p class="page-desc">按采集事件批量采集设备运行信息（版本、路由、接口、LLDP 等）并归档，支持多台设备</p>

    <div class="naop-toolbar">
      <DeviceSelect v-model="deviceIds" multiple managed-only placeholder="选择一台或多台设备" width="360px" />
      <el-select v-model="eventId" placeholder="选择采集事件" style="width:240px">
        <el-option v-for="e in events" :key="e.id" :label="e.name" :value="e.id" />
      </el-select>
      <el-button type="primary" :loading="busy" @click="run">执行采集并归档</el-button>
      <div class="spacer"></div>
      <el-tag type="info" size="small">已选 {{ (deviceIds || []).length }} 台设备</el-tag>
    </div>

    <div v-for="item in results" :key="item.id" class="naop-card" style="margin-bottom:12px">
      <div class="res-head">
        <strong>{{ item.name }}</strong>
        <el-tag :type="item.ok ? 'success' : 'danger'" size="small">{{ item.ok ? '完成' : '失败' }}</el-tag>
        <span v-if="!item.ok" class="muted">{{ item.error }}</span>
      </div>
      <div v-if="item.ok" class="naop-pre" style="max-height:360px">
        <div v-for="(r, i) in item.commands" :key="i" style="margin-bottom:14px">
          <div style="color:#58a5f2">$ {{ r.command }} <span style="color:#6b7280">[{{ r.command_name }}]</span></div>
          <div>{{ r.output || r.error || '(无输出)' }}</div>
        </div>
      </div>
    </div>
    <el-empty v-if="!results.length" description="选择设备与采集事件后执行" />
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue';
import { ElMessage } from 'element-plus';
import { api, okMessage } from '@/api';
import { useRefresh } from '@/utils/refresh';
import DeviceSelect from '@/components/DeviceSelect.vue';

const deviceIds = ref([]);
const eventId = ref(null);
const events = ref([]);
const results = ref([]);
const busy = ref(false);

async function loadEvents() {
  const res = await api.get('/api/events/');
  events.value = res.events || [];
  if (!eventId.value && events.value.length) eventId.value = events.value[0].id;
}

async function run() {
  if (!deviceIds.value?.length || !eventId.value) return ElMessage.warning('请选择设备与采集事件');
  busy.value = true;
  results.value = [];
  try {
    const all = await api.get('/api/devices/', { page: 1, size: 1000, all: 1 });
    const byId = Object.fromEntries((all.devices || []).map((d) => [d.id, d]));
    for (const id of deviceIds.value) {
      const name = byId[id]?.name || `#${id}`;
      try {
        const res = await api.post('/api/collect/exec/', { device_id: id, event_id: eventId.value });
        results.value.push({ id, name, ok: true, commands: res.results || [] });
      } catch (e) {
        results.value.push({ id, name, ok: false, error: e.message });
      }
    }
    const okCount = results.value.filter((r) => r.ok).length;
    okMessage(`信息采集结束：成功 ${okCount} / ${results.value.length} 台`);
  } finally { busy.value = false; }
}

useRefresh(loadEvents);
onMounted(loadEvents);
</script>

<style scoped lang="scss">
.res-head { display: flex; gap: 10px; align-items: center; margin-bottom: 10px; }
.muted { color: var(--naop-muted); font-size: 12px; }
</style>
