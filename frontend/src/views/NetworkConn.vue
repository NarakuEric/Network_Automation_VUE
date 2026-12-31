<template>
  <div>
    <h2 class="page-title">网络连通性测试</h2>
    <p class="page-desc">Ping、TCP 端口与 Banner、路由追踪、SSH/Telnet 服务探测</p>

    <div class="naop-card" style="margin-bottom:14px">
      <el-tabs v-model="tab">
        <el-tab-pane label="ICMP Ping" name="ping" />
        <el-tab-pane label="TCP 端口" name="tcp" />
        <el-tab-pane label="路由追踪" name="trace" />
        <el-tab-pane label="SSH / Telnet" name="svc" />
      </el-tabs>

      <div class="naop-toolbar" style="margin-bottom:0">
        <el-input v-model="host" placeholder="目标 IP 或域名" style="width:240px" />
        <template v-if="tab === 'ping'">
          <el-input-number v-model="ping.count" :min="1" :max="20" title="次数" />
          <el-input-number v-model="ping.size" :min="8" :max="65500" :step="8" title="包大小" />
          字节
        </template>
        <template v-else-if="tab === 'tcp'">
          <el-input v-model="tcp.ports" placeholder="端口，如 22,80,443 或 20-30" style="width:220px" />
          <el-switch v-model="tcp.grab_banner" active-text="抓取 Banner" />
        </template>
        <template v-else-if="tab === 'trace'">
          <el-input-number v-model="trace.max_hops" :min="1" :max="60" title="最大跳数" />
        </template>
        <template v-else>
          <el-select v-model="svc.protocol" style="width:120px">
            <el-option label="SSH" value="ssh" /><el-option label="Telnet" value="telnet" />
          </el-select>
          <el-input-number v-model="svc.port" :min="1" :max="65535" controls-position="right" style="width:110px" />
          <span class="naop-muted">默认 {{ svc.protocol === 'ssh' ? '22' : '23' }}，可修改</span>
        </template>
        <el-button type="primary" :loading="busy" @click="run">开始测试</el-button>
      </div>
    </div>

    <div class="naop-card">
      <div v-if="output" class="naop-pre" style="min-height:280px">{{ output }}</div>
      <el-empty v-else description="选择测试方式并输入目标地址" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref, watch } from 'vue';
import { ElMessage } from 'element-plus';
import { api } from '@/api';

const tab = ref('ping');
const host = ref('');
const busy = ref(false);
const output = ref('');
const ping = reactive({ count: 4, size: 56 });
const tcp = reactive({ ports: '22,80,443', grab_banner: true });
const trace = reactive({ max_hops: 30 });
const svc = reactive({ protocol: 'ssh', port: 22 });
watch(() => svc.protocol, (p) => { svc.port = p === 'ssh' ? 22 : 23; });

function format(res, mode) {
  if (typeof res === 'string') return res;
  if (res.output) return res.output;
  if (mode === 'ping') {
    const times = (res.times || []).map((t) => (t === null ? '*' : `${t}ms`)).join('  ');
    return [
      `目标：${res.ip || host.value}${res.is_domain ? '（域名解析）' : ''}`,
      `发送 ${res.sent ?? 0} / 接收 ${res.recv ?? 0} / 丢包 ${res.loss ?? 0}%`,
      res.min !== undefined ? `最小 ${res.min}ms / 平均 ${res.avg}ms / 最大 ${res.max}ms` : '',
      `逐包：${times}`,
      `耗时：${res.elapsed ?? 0}ms`,
    ].filter(Boolean).join('\n');
  }
  if (mode === 'tcp') {
    const lines = (res.results || []).map((r) =>
      `端口 ${r.port}：${r.open ? '开放' : '关闭'}${r.banner ? `  Banner: ${r.banner}` : ''} (${r.elapsed ?? 0}ms)`);
    return [`目标：${res.ip || host.value}`, ...lines, `耗时：${res.elapsed ?? 0}ms`].join('\n');
  }
  if (mode === 'trace') {
    const lines = (res.hops || []).map((h) =>
      `${String(h.hop).padStart(2, ' ')}  ${h.host || '*'}${h.rtt !== null && h.rtt !== undefined ? `  ${h.rtt}ms` : ''}`);
    return [`目标：${res.ip || host.value}`, ...lines, `耗时：${res.elapsed ?? 0}ms`].join('\n');
  }
  return [
    `目标：${res.ip || host.value}:${res.port ?? ''}`,
    `端口：${res.open ? '开放' : '不可达'}`,
    res.banner ? `Banner：${res.banner}` : '',
    res.error || '',
    `耗时：${res.elapsed ?? 0}ms`,
  ].filter(Boolean).join('\n');
}

async function run() {
  if (!host.value.trim()) return ElMessage.warning('请输入目标地址');
  busy.value = true;
  output.value = '测试中，请稍候...\n';
  try {
    let res;
    if (tab.value === 'ping') {
      res = await api.post('/api/icmp/ping/', { host: host.value, count: ping.count, timeout: 1000, size: ping.size });
    } else if (tab.value === 'tcp') {
      res = await api.post('/api/net/tcp/', { host: host.value, ports: tcp.ports, timeout: 2000, grab_banner: tcp.grab_banner });
    } else if (tab.value === 'trace') {
      res = await api.post('/api/net/traceroute/', { host: host.value, max_hops: trace.max_hops, timeout: 2000 });
    } else {
      const path = svc.protocol === 'ssh' ? '/api/net/ssh/' : '/api/net/telnet/';
      res = await api.post(path, { host: host.value, port: svc.port, timeout: 5000 });
    }
    output.value = format(res, tab.value);
  } catch (e) {
    output.value = `[失败] ${e.message}`;
  } finally { busy.value = false; }
}
</script>
