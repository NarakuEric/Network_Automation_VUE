<template>
  <el-dialog v-model="visible" title="配置差异对比" width="1000px" top="4vh">
    <div v-if="loading" style="text-align:center;padding:40px"><el-icon class="is-loading"><Loading /></el-icon> 加载中...</div>
    <div v-else class="diff-wrap">
      <div class="diff-head">
        <el-tag type="info">旧：{{ leftName }}</el-tag>
        <el-tag type="success">新：{{ rightName }}</el-tag>
      </div>
      <div class="naop-pre diff-body">
        <div v-for="(line, i) in lines" :key="i" :class="line.cls">{{ line.prefix }} {{ line.text }}</div>
      </div>
    </div>
  </el-dialog>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue';
import { diffLines } from 'diff';
import { api } from '@/api';

const props = defineProps({ modelValue: Boolean, id1: [Number, String], id2: [Number, String] });
const emit = defineEmits(['update:modelValue']);
const visible = ref(false);
const loading = ref(false);
const lines = ref([]);
const leftName = ref('');
const rightName = ref('');

watch(() => props.modelValue, async (v) => {
  visible.value = v;
  if (!v || !props.id1 || !props.id2) return;
  loading.value = true;
  try {
    const d = await api.get(`/api/backups/${props.id1}/diff/${props.id2}/`);
    leftName.value = `${d.from?.time || ''} (${d.from?.size || 0} B)`;
    rightName.value = `${d.to?.time || ''} (${d.to?.size || 0} B)`;
    const parts = diffLines(d.old_content || '', d.new_content || '');
    const out = [];
    for (const part of parts) {
      const cls = part.added ? 'add' : part.removed ? 'del' : '';
      const prefix = part.added ? '+' : part.removed ? '-' : ' ';
      for (const text of String(part.value ?? '').replace(/\n$/, '').split('\n')) {
        out.push({ text, prefix, cls });
      }
    }
    lines.value = out;
  } finally {
    loading.value = false;
  }
});
watch(visible, (v) => emit('update:modelValue', v));
</script>

<style scoped lang="scss">
.diff-head { display: flex; gap: 8px; margin-bottom: 10px; }
.diff-body { max-height: 60vh; }
.add { background: rgba(16, 185, 129, 0.18); color: #6ee7b7; }
.del { background: rgba(239, 68, 68, 0.18); color: #fca5a5; }
</style>
