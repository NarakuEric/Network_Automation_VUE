<template>
  <div
    v-if="visible"
    class="topo-context topo-context-vue"
    :style="{ left: `${pos.x}px`, top: `${pos.y}px` }"
    @click.stop
  >
    <template v-for="(item, i) in items" :key="i">
      <el-divider v-if="item === '-'" class="ctx-divider" />
      <el-button v-else text class="ctx-item" @click="choose(item)">
        {{ item.label }}
      </el-button>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import type { TopoContextItem } from '@/assets/topology-engine';

const props = defineProps<{
  visible: boolean;
  x: number;
  y: number;
  items: (TopoContextItem | '-')[];
}>();
const emit = defineEmits<{
  (e: 'select', item: TopoContextItem): void;
}>();

const pos = computed(() => ({
  x: Math.max(4, Math.min(props.x, (window.innerWidth || 1200) - 220)),
  y: Math.max(4, Math.min(props.y, (window.innerHeight || 800) - 360)),
}));

function choose(item: TopoContextItem) {
  emit('select', item);
}
</script>

<style scoped lang="scss">
.topo-context-vue {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 2px;
  min-width: 158px;
  padding: 5px;
  z-index: 40;
  background: var(--naop-panel);
  border: 1px solid var(--naop-border);
  border-radius: $radius-md;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.18);
}
.ctx-item {
  justify-content: flex-start;
  width: 100%;
  height: 28px;
  padding: 0 10px;
  font-size: 12.5px;
}
.ctx-divider { margin: 3px 0; }
</style>
