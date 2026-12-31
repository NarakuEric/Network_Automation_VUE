<template>
  <div ref="el" :style="{ height: height, width: '100%' }"></div>
</template>

<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref, watch } from 'vue';
import * as echarts from 'echarts';
import { useAppStore } from '@/store/app';

const props = defineProps({
  option: { type: Object, required: true },
  height: { type: String, default: '280px' },
});
const store = useAppStore();
const el = ref(null);
let chart = null;
let ro = null;

function isDark() {
  return store.theme === 'dark';
}

function render() {
  if (!el.value) return;
  if (!chart) {
    chart = echarts.init(el.value, isDark() ? 'dark' : undefined);
  }
  const dark = isDark();
  const themed = dark ? {
    backgroundColor: 'transparent',
    textStyle: { color: '#e5e7eb' },
    tooltip: { backgroundColor: '#1f2937', borderColor: '#374151', textStyle: { color: '#e5e7eb' } },
    legend: { textStyle: { color: '#cbd5e1' } },
  } : {};
  chart.setOption({ ...themed, ...props.option }, true);
}

onMounted(() => {
  render();
  ro = new ResizeObserver(() => chart && chart.resize());
  ro.observe(el.value);
});
onBeforeUnmount(() => {
  ro && ro.disconnect();
  chart && chart.dispose();
  chart = null;
});
watch(() => props.option, render, { deep: true });
// 主题切换时重建实例，确保坐标轴/图例/Tooltip 全部切换到暗色
watch(() => store.theme, () => {
  if (chart) { chart.dispose(); chart = null; }
  render();
});
</script>
