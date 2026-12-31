<template>
  <el-select
    :model-value="modelValue"
    @update:model-value="(v) => emit('update:modelValue', v)"
    filterable
    clearable
    :multiple="multiple"
    collapse-tags
    :placeholder="placeholder"
    :style="{ width: width }"
    @focus="load"
  >
    <el-option v-for="d in devices" :key="d.id" :label="`${d.name} (${d.ip || d.ip_address || '无IP'})`" :value="d.id" />
  </el-select>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue';
import { api } from '@/api';
import { useAppStore } from '@/store/app';

const store = useAppStore();

const props = defineProps({
  modelValue: { default: null },
  multiple: { type: Boolean, default: false },
  placeholder: { type: String, default: '选择设备' },
  width: { type: String, default: '240px' },
  managedOnly: { type: Boolean, default: false },
});
const emit = defineEmits(['update:modelValue']);
const devices = ref([]);

async function load() {
  const res = await api.get('/api/devices/', { page: 1, size: 1000, all: 1 });
  store.devices = res.devices || [];
  devices.value = props.managedOnly ? store.devices.filter((d) => d.is_managed) : store.devices;
}
onMounted(load);
defineExpose({ load });
</script>
