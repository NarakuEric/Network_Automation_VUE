<template>
  <div>
    <h2 class="page-title">SNMP 测试</h2>
    <p class="page-desc">SNMP v1/v2c/v3 探测工具（v1/v2c 内置纯 Python 实现；v3 需本机安装 net-snmp；OID 字典在「信息数据管理」中维护）</p>

    <div class="naop-card" style="margin-bottom:14px">
      <div class="naop-toolbar">
        <el-input v-model="form.ip" placeholder="目标 IP" style="width:170px" />
        <el-select v-model="form.version" style="width:110px">
          <el-option label="v1" value="1" /><el-option label="v2c" value="2c" /><el-option label="v3" value="3" />
        </el-select>
        <el-input v-if="form.version !== '3'" v-model="form.community" placeholder="团体名" style="width:130px" />
        <el-select v-else v-model="form.v3_level" style="width:140px">
          <el-option label="noAuthNoPriv" value="noAuthNoPriv" /><el-option label="authNoPriv" value="authNoPriv" /><el-option label="authPriv" value="authPriv" />
        </el-select>
        <el-input v-if="form.version === '3'" v-model="form.v3_user" placeholder="v3 用户" style="width:130px" />
        <template v-if="form.version === '3' && form.v3_level !== 'noAuthNoPriv'">
          <el-select v-model="form.v3_auth_proto" style="width:100px">
            <el-option label="MD5" value="MD5" /><el-option label="SHA" value="SHA" />
          </el-select>
          <el-input v-model="form.v3_auth_pass" placeholder="认证密码" type="password" style="width:130px" />
        </template>
        <template v-if="form.version === '3' && form.v3_level === 'authPriv'">
          <el-select v-model="form.v3_priv_proto" style="width:100px">
            <el-option label="DES" value="DES" /><el-option label="AES" value="AES" />
          </el-select>
          <el-input v-model="form.v3_priv_pass" placeholder="加密密码" type="password" style="width:130px" />
        </template>
        <el-select v-model="form.operation" style="width:110px">
          <el-option label="GET" value="get" /><el-option label="GETNEXT" value="getnext" /><el-option label="WALK" value="walk" />
        </el-select>
      </div>
      <div class="naop-toolbar">
        <span class="field-label">OID</span>
        <el-select v-model="form.oid" filterable allow-create default-first-option placeholder="选择 OID 字典或直接输入" style="width:420px">
          <el-option v-for="o in oids" :key="o.id" :label="`${o.name} · ${o.oid}`" :value="o.oid" />
        </el-select>
        <el-button type="primary" :loading="busy" @click="run">查询</el-button>
      </div>
      <div v-if="result?.error" class="naop-pre snmp-error">{{ result.error }}</div>
      <div v-else-if="result" class="naop-pre" style="min-height:200px">
        <div v-if="result.results">
          <div v-for="(r, i) in result.results" :key="i">{{ r.oid }} = {{ r.type }}: {{ r.value }}</div>
        </div>
        <div v-else>{{ result.oid || '' }} = {{ result.type || '' }}: {{ result.value }}</div>
      </div>
      <div v-if="result?.elapsed != null" class="snmp-elapsed">耗时 {{ result.elapsed }} ms</div>
      <el-empty v-else description="选择或输入目标与 OID 后点击查询" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue';
import { api } from '@/api';
import { useRefresh } from '@/utils/refresh';

const busy = ref(false);
const result = ref(null);
const oids = ref([]);
const form = reactive({ ip: '', version: '2c', community: 'public', operation: 'get', oid: '1.3.6.1.2.1.1.1.0', v3_level: 'noAuthNoPriv', v3_user: '', v3_auth_proto: 'MD5', v3_auth_pass: '', v3_priv_proto: 'DES', v3_priv_pass: '' });

async function run() {
  if (!form.ip || !form.oid) return;
  busy.value = true;
  try {
    result.value = await api.post('/api/snmp/get/', form);
  } catch {
    result.value = { error: '查询失败，请检查目标地址、团体名与 OID 或查看通知' };
  } finally { busy.value = false; }
}

async function loadOids() {
  try {
    const res = await api.get('/api/oids/');
    oids.value = res.oids || [];
  } catch { /* OID 字典加载失败不影响手工输入 */ }
}

useRefresh(loadOids);
onMounted(loadOids);
</script>

<style scoped lang="scss">
.field-label { color: var(--naop-muted); font-size: 12px; }
.snmp-error { min-height: 120px; color: var(--naop-danger, #ef4444); }
.snmp-elapsed { margin-top: 8px; font-size: 12px; color: var(--naop-muted); }
</style>
