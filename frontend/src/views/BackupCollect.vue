<template>
  <div>
    <h2 class="page-title">信息备份</h2>
    <p class="page-desc">按采集事件批量采集设备运行信息（版本、路由、接口、LLDP 等）并归档</p>

    <div class="naop-toolbar">
      <DeviceSelect v-model="deviceId" managed-only placeholder="选择设备" />
      <el-select v-model="eventId" placeholder="选择采集事件" style="width:240px">
        <el-option v-for="e in events" :key="e.id" :label="e.name" :value="e.id" />
      </el-select>
      <el-button type="primary" :loading="busy" @click="run">执行采集并归档</el-button>
    </div>

    <div v-if="results.length" class="naop-card">
      <div class="section-title">采集结果 · {{ events.find(e => e.id === eventId)?.name || '' }}</div>
      <div class="naop-pre" style="max-height:520px">
        <div v-for="(r, i) in results" :key="i" style="margin-bottom:14px">
          <div style="color:#58a5f2">$ {{ r.command }} <span style="color:#6b7280">[{{ r.command_name }}]</span></div>
          <div>{{ r.output || r.error || '(无输出)' }}</div>
        </div>
      </div>
    </div>
    <el-empty v-else description="选择设备与采集事件后执行" />
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue';
import { ElMessage } from 'element-plus';
import { api, okMessage } from '@/api';
import DeviceSelect from '@/components/DeviceSelect.vue';

const deviceId = ref(null);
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
  if (!deviceId.value || !eventId.value) return ElMessage.warning('请选择设备与采集事件');
  busy.value = true;
  try {
    const res = await api.post('/api/collect/exec/', { device_id: deviceId.value, event_id: eventId.value });
    results.value = res.results || [];
    okMessage('信息采集已归档');
  } finally { busy.value = false; }
}

onMounted(loadEvents);
</script>

<style scoped>
.section-title { font-size: 14px; font-weight: 600; margin-bottom: 10px; }
</style>
