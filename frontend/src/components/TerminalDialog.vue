<template>
  <el-dialog
    v-model="store.terminal.visible"
    :title="`Web SSH 终端 · ${store.terminal.device?.name || ''} (${store.terminal.device?.ip || store.terminal.device?.ip_address || ''})`"
    width="900px"
    top="5vh"
    destroy-on-close
    @closed="close"
  >
    <div ref="termEl" class="term-box"></div>
    <template #footer>
      <el-button @click="close">关闭连接</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { nextTick, ref, watch } from 'vue';
import { Terminal } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';
import { SearchAddon } from '@xterm/addon-search';
import { api } from '@/api';
import { useAppStore } from '@/store/app';

const store = useAppStore();
const termEl = ref(null);
let term = null;
let ws = null;
let fit = null;

function close() {
  if (ws) { try { ws.close(); } catch (_) {} ws = null; }
  store.closeTerminal();
}

watch(() => store.terminal.visible, async (visible) => {
  if (!visible) { close(); return; }
  await nextTick();
  term?.dispose();
  term = new Terminal({
    cursorBlink: true,
    fontSize: 13,
    fontFamily: 'Consolas, "Courier New", monospace',
    theme: { background: '#0d1117', foreground: '#c9d1d9' },
  });
  fit = new FitAddon();
  term.loadAddon(fit);
  term.loadAddon(new SearchAddon());
  term.open(termEl.value);
  fit.fit();
  const device = store.terminal.device;
  const ip = device?.ip || device?.ip_address || '';
  const id = ip || device?.id;
  if (!id) return;
  ws = new WebSocket(api.wsUrl(`/ws/ssh/${id}/`));
  ws.onopen = () => {
    term.writeln(`\r\n[已连接] ${device.name || id} (${ip || id})\r\n`);
    term.focus();
  };
  ws.onmessage = (e) => term.write(e.data);
  ws.onclose = () => term.writeln('\r\n[连接已关闭]\r\n');
  ws.onerror = () => term.writeln('\r\n[WebSocket 连接失败]\r\n');
  term.onData((data) => { if (ws?.readyState === WebSocket.OPEN) ws.send(data); });
  term.onResize(({ cols, rows }) => {
    if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: 'resize', cols, rows }));
  });
});
</script>

<style scoped>
.term-box { height: 520px; background: #0d1117; border-radius: 6px; padding: 8px; }
</style>
