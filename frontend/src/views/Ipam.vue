<template>
  <div>
    <h2 class="page-title">IP 地址管理</h2>
    <p class="page-desc">网段与 IP 台账、批量分配、在线扫描与变更审计</p>

    <div class="chart-grid" style="grid-template-columns: minmax(280px, 380px) 1fr">
      <div class="naop-card"><div class="section-title">IP 状态分布</div><EChart :option="pieOption" height="200px" /></div>
      <div class="naop-card">
        <div class="section-title">网段概览</div>
        <el-table :data="subnets" size="small" empty-text="暂无网段">
          <el-table-column prop="cidr" label="网段" width="160" />
          <el-table-column prop="name" label="名称" min-width="120" />
          <el-table-column prop="vlan" label="VLAN" width="80" />
          <el-table-column prop="gateway" label="网关" width="130" />
          <el-table-column prop="usedCount" label="已用" width="80" />
          <el-table-column prop="freeCount" label="空闲" width="80" />
          <el-table-column label="使用率" width="140">
            <template #default="{ row }"><el-progress :percentage="row.usageRate || 0" :stroke-width="8" /></template>
          </el-table-column>
          <el-table-column label="操作" width="150">
            <template #default="{ row }">
              <el-button link type="primary" @click="openSubnet(row)">编辑</el-button>
              <el-button link type="danger" @click="delSubnet(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <el-tabs v-model="tab">
      <el-tab-pane label="IP 记录" name="ips">
        <div class="naop-toolbar">
          <el-select v-model="filters.subnet" clearable placeholder="全部网段" style="width:180px" @change="loadIps(1)">
            <el-option v-for="s in subnets" :key="s.id" :label="s.cidr" :value="s.id" />
          </el-select>
          <el-select v-model="filters.status" clearable placeholder="状态" style="width:120px" @change="loadIps(1)">
            <el-option label="已使用" value="used" /><el-option label="空闲" value="free" />
            <el-option label="保留" value="reserved" /><el-option label="冲突" value="conflict" />
          </el-select>
          <el-input v-model="filters.q" placeholder="搜索 IP / 主机名 / MAC" clearable style="width:220px" @keyup.enter="loadIps(1)" @clear="loadIps(1)" />
          <el-button type="primary" @click="loadIps(1)">查询</el-button>
          <div class="spacer"></div>
          <el-button @click="openSubnet()">新增网段</el-button>
          <el-button @click="openIp()">新增 IP</el-button>
          <el-button @click="batchVisible = true">批量添加</el-button>
          <el-button @click="importVisible = true">CSV 导入</el-button>
          <el-button @click="scanVisible = true">在线扫描</el-button>
          <el-button type="danger" plain :disabled="!ipIds.length" @click="delIps">删除选中</el-button>
        </div>
        <div class="naop-card">
          <el-table :data="ips" size="small" @selection-change="(v) => ipIds = v.map(r => r.id)">
            <el-table-column type="selection" width="42" />
            <el-table-column prop="ip" label="IP 地址" width="145" class-name="naop-mono" />
            <el-table-column prop="subnetCidr" label="所属网段" width="145" />
            <el-table-column label="状态" width="90">
              <template #default="{ row }"><el-tag :type="statusType[row.status] || 'info'" size="small">{{ row.statusLabel }}</el-tag></template>
            </el-table-column>
            <el-table-column prop="deviceName" label="绑定设备" width="140" />
            <el-table-column prop="hostname" label="主机名" width="140" />
            <el-table-column prop="mac" label="MAC" width="150" class-name="naop-mono" />
            <el-table-column prop="user" label="使用者" width="110" />
            <el-table-column prop="description" label="备注" min-width="160" show-overflow-tooltip />
            <el-table-column label="操作" width="120" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" @click="openIp(row)">编辑</el-button>
                <el-button link type="danger" @click="delIps([row.id])">删除</el-button>
              </template>
            </el-table-column>
          </el-table>
          <el-pagination style="margin-top:12px;justify-content:flex-end" background layout="total, prev, pager, next"
            :total="ipTotal" v-model:current-page="ipPage" :page-size="100" @current-change="loadIps" />
        </div>
      </el-tab-pane>
      <el-tab-pane label="变更日志" name="logs">
        <div class="naop-card">
          <el-table :data="logs" size="small" empty-text="暂无变更记录">
            <el-table-column prop="createdAt" label="时间" width="180" />
            <el-table-column prop="ip" label="IP" width="145" />
            <el-table-column prop="action" label="操作" width="100" />
            <el-table-column prop="field" label="字段" width="120" />
            <el-table-column prop="oldValue" label="旧值" min-width="140" />
            <el-table-column prop="newValue" label="新值" min-width="140" />
            <el-table-column prop="note" label="说明" min-width="180" />
          </el-table>
        </div>
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="subnetVisible" :title="subnetForm.id ? '编辑网段' : '新增网段'" width="480px" destroy-on-close>
      <el-form :model="subnetForm" label-width="90px">
        <el-form-item label="CIDR" required><el-input v-model="subnetForm.cidr" placeholder="如 192.168.1.0/24" /></el-form-item>
        <el-form-item label="名称"><el-input v-model="subnetForm.name" /></el-form-item>
        <el-form-item label="VLAN"><el-input v-model="subnetForm.vlan" /></el-form-item>
        <el-form-item label="网关"><el-input v-model="subnetForm.gateway" /></el-form-item>
        <el-form-item label="位置"><el-input v-model="subnetForm.location" /></el-form-item>
        <el-form-item label="备注"><el-input v-model="subnetForm.description" type="textarea" :rows="2" /></el-form-item>
      </el-form>
      <template #footer><el-button @click="subnetVisible = false">取消</el-button><el-button type="primary" @click="saveSubnet">保存</el-button></template>
    </el-dialog>

    <el-dialog v-model="importVisible" title="CSV 导入 IP" width="600px" destroy-on-close>
      <el-form label-width="90px">
        <el-form-item label="目标网段" required>
          <el-select v-model="importForm.subnet_id" style="width:100%">
            <el-option v-for="s in subnets" :key="s.id" :label="s.cidr" :value="s.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="CSV 文件">
          <el-upload :auto-upload="false" :show-file-list="false" accept=".csv,text/csv"
            :on-change="(f) => readCsvFile(f.raw)">
            <el-button>选择 .csv 文件</el-button>
            <template #tip><div class="el-upload__tip">列：ip,status,hostname,mac,user,description</div></template>
          </el-upload>
        </el-form-item>
        <el-form-item label="CSV 内容">
          <el-input v-model="importForm.content" type="textarea" :rows="8"
            placeholder="ip,status,hostname,mac,user,description&#10;192.168.1.10,used,sw01,,网络组,核心交换机" />
        </el-form-item>
        <el-alert v-if="importErrors.length" type="warning" :closable="false" show-icon>
          <div v-for="(err, i) in importErrors" :key="i">{{ err }}</div>
        </el-alert>
      </el-form>
      <template #footer><el-button @click="importVisible = false">取消</el-button><el-button type="primary" :loading="importing" @click="runImport">开始导入</el-button></template>
    </el-dialog>

    <el-dialog v-model="ipVisible" :title="ipForm.id ? '编辑 IP' : '新增 IP'" width="520px" destroy-on-close>
      <el-form :model="ipForm" label-width="90px">
        <el-form-item label="网段" required>
          <el-select v-model="ipForm.subnet_id" style="width:100%" :disabled="!!ipForm.id">
            <el-option v-for="s in subnets" :key="s.id" :label="s.cidr" :value="s.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="IP 地址" required>
          <el-input v-model="ipForm.ip" :disabled="!!ipForm.id" />
        </el-form-item>
        <el-form-item label="状态">
          <el-select v-model="ipForm.status" style="width:100%">
            <el-option label="已使用" value="used" /><el-option label="空闲" value="free" />
            <el-option label="保留" value="reserved" /><el-option label="冲突" value="conflict" />
          </el-select>
        </el-form-item>
        <el-form-item label="主机名"><el-input v-model="ipForm.hostname" /></el-form-item>
        <el-form-item label="MAC"><el-input v-model="ipForm.mac" /></el-form-item>
        <el-form-item label="使用者"><el-input v-model="ipForm.user" /></el-form-item>
        <el-form-item label="绑定设备">
          <DeviceSelect v-model="ipForm.device_id" clearable width="100%" placeholder="可选" />
        </el-form-item>
        <el-form-item label="备注"><el-input v-model="ipForm.description" /></el-form-item>
      </el-form>
      <template #footer><el-button @click="ipVisible = false">取消</el-button><el-button type="primary" @click="saveIp">保存</el-button></template>
    </el-dialog>

    <el-dialog v-model="batchVisible" title="批量添加 IP" width="560px" destroy-on-close>
      <el-form :model="batchForm" label-width="90px">
        <el-form-item label="网段" required>
          <el-select v-model="batchForm.subnet_id" style="width:100%">
            <el-option v-for="s in subnets" :key="s.id" :label="s.cidr" :value="s.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="起止 IP" required>
          <el-input v-model="batchForm.start_ip" style="width:48%" placeholder="起始 IP" />
          <span style="padding:0 8px">~</span>
          <el-input v-model="batchForm.end_ip" style="width:48%" placeholder="结束 IP" />
        </el-form-item>
        <el-form-item label="状态">
          <el-select v-model="batchForm.status" style="width:100%">
            <el-option label="已使用" value="used" /><el-option label="空闲" value="free" /><el-option label="保留" value="reserved" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer><el-button @click="batchVisible = false">取消</el-button><el-button type="primary" @click="saveBatch">生成</el-button></template>
    </el-dialog>

    <el-dialog v-model="scanVisible" title="在线扫描网段" width="520px" destroy-on-close>
      <el-form :model="scanForm" label-width="90px">
        <el-form-item label="网段">
          <el-select v-model="scanForm.subnet_id" style="width:100%">
            <el-option v-for="s in subnets" :key="s.id" :label="s.cidr" :value="s.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="目标" required><el-input v-model="scanForm.targets" placeholder="IP 范围或 CIDR" /></el-form-item>
        <el-form-item label="端口"><el-input-number v-model="scanForm.port" :min="1" :max="65535" /></el-form-item>
        <el-form-item label="并发"><el-input-number v-model="scanForm.concurrency" :min="1" :max="200" /></el-form-item>
      </el-form>
      <template #footer><el-button @click="scanVisible = false">取消</el-button><el-button type="primary" :loading="scanning" @click="runScan">开始扫描</el-button></template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue';
import { ElMessage } from 'element-plus';
import { api, okMessage } from '@/api';
import { confirmBox } from '@/utils/confirm';
import { useRefresh } from '@/utils/refresh';
import EChart from '@/components/EChart.vue';
import DeviceSelect from '@/components/DeviceSelect.vue';

const tab = ref('ips');
const subnets = ref([]);
const ips = ref([]);
const ipTotal = ref(0);
const ipPage = ref(1);
const logs = ref([]);
const ipIds = ref([]);
const filters = reactive({ subnet: '', status: '', q: '' });
const subnetVisible = ref(false);
const ipVisible = ref(false);
const batchVisible = ref(false);
const importVisible = ref(false);
const scanVisible = ref(false);
const scanning = ref(false);
const importing = ref(false);
const importErrors = ref([]);
const statusType = { used: 'success', free: 'info', reserved: 'warning', conflict: 'danger' };
const subnetForm = reactive({ id: null, cidr: '', name: '', vlan: '', gateway: '', location: '', description: '' });
const importForm = reactive({ subnet_id: null, content: '' });
const ipForm = reactive({ id: null, subnet_id: null, ip: '', status: 'used', hostname: '', mac: '', user: '', device_id: null, description: '' });
const batchForm = reactive({ subnet_id: null, start_ip: '', end_ip: '', status: 'used' });
const scanForm = reactive({ subnet_id: null, targets: '', port: 22, concurrency: 50 });

async function loadSubnets() {
  const res = await api.get('/api/subnets/');
  subnets.value = res.subnets || [];
}
async function loadIps(p = 1) {
  ipPage.value = p;
  const res = await api.get('/api/ips/', { page: p, size: 100, subnet: filters.subnet, status: filters.status, q: filters.q });
  ips.value = res.items || [];
  ipTotal.value = res.total || 0;
}
async function loadLogs() {
  const res = await api.get('/api/ips/logs/');
  logs.value = res.logs || res.items || [];
}
async function loadAll() { await Promise.all([loadSubnets(), loadIps(), loadLogs()]); }

function openSubnet(row: any = null) {
  Object.assign(subnetForm, row ? {
    id: row.id, cidr: row.cidr, name: row.name || '', vlan: row.vlan || '',
    gateway: row.gateway || '', location: row.location || '', description: row.description || '',
  } : { id: null, cidr: '', name: '', vlan: '', gateway: '', location: '', description: '' });
  subnetVisible.value = true;
}
async function saveSubnet() {
  const payload = {
    cidr: subnetForm.cidr, name: subnetForm.name, vlan: subnetForm.vlan,
    gateway: subnetForm.gateway, location: subnetForm.location, description: subnetForm.description,
  };
  if (subnetForm.id) await api.post(`/api/subnets/${subnetForm.id}/update/`, payload);
  else await api.post('/api/subnets/add/', payload);
  subnetVisible.value = false; loadAll(); okMessage('网段已保存');
}
async function delSubnet(row) {
  if (!(await confirmBox(`确认删除网段 ${row.cidr}？`))) return;
  await api.post('/api/subnets/delete/', { ids: [row.id] }); loadAll(); okMessage('已删除');
}
function openIp(row: any = null) {
  Object.assign(ipForm, row ? {
    id: row.id, subnet_id: row.subnetId, ip: row.ip, status: row.status,
    hostname: row.hostname || '', mac: row.mac || '', user: row.user || '',
    device_id: row.deviceId || null, description: row.description || '',
  } : { id: null, subnet_id: subnets.value[0]?.id || null, ip: '', status: 'used', hostname: '', mac: '', user: '', device_id: null, description: '' });
  ipVisible.value = true;
}
async function saveIp() {
  const payload = {
    subnet_id: ipForm.subnet_id,
    ip: ipForm.ip,
    status: ipForm.status,
    hostname: ipForm.hostname || '',
    mac: ipForm.mac || '',
    user: ipForm.user || '',
    device_id: ipForm.device_id || null,
    description: ipForm.description || '',
  };
  if (ipForm.id) await api.post(`/api/ips/${ipForm.id}/update/`, payload);
  else await api.post('/api/ips/add/', payload);
  ipVisible.value = false; loadAll(); okMessage('已保存');
}
async function readCsvFile(file) {
  if (!file) return;
  try { importForm.content = await file.text(); }
  catch { importForm.content = ''; }
}
async function runImport() {
  if (!importForm.subnet_id || !importForm.content.trim()) return ElMessage.warning('请选择网段并填入 CSV 内容');
  importing.value = true;
  importErrors.value = [];
  try {
    const res = await api.post('/api/ips/import/', importForm);
    importErrors.value = res.errors || [];
    importVisible.value = false;
    loadAll();
    okMessage(`导入完成：新增 ${res.created || 0}，更新 ${res.updated || 0}，错误 ${(res.errors || []).length}`);
  } catch { /* 错误由拦截器统一提示 */ }
  finally { importing.value = false; }
}
async function delIps(ids = ipIds.value) {
  if (!(await confirmBox(`确认删除 ${ids.length} 条 IP 记录？`))) return;
  await api.post('/api/ips/delete/', { ids }); loadAll(); okMessage('已删除');
}
async function saveBatch() {
  await api.post('/api/ips/batch_add/', batchForm);
  batchVisible.value = false; loadAll(); okMessage('批量生成完成');
}
async function runScan() {
  scanning.value = true;
  try {
    const res = await api.post('/api/ips/scan/', scanForm);
    okMessage(`扫描 ${res.scanned} 个，发现 ${res.found} 个在线，新增 ${res.created} 条`);
    scanVisible.value = false; loadAll();
  } finally { scanning.value = false; }
}

const pieOption = computed(() => {
  const sum = { used: 0, free: 0, reserved: 0, conflict: 0 };
  for (const s of subnets.value) {
    sum.used += s.usedCount || 0; sum.free += s.freeCount || 0;
    sum.reserved += s.reservedCount || 0; sum.conflict += s.conflictCount || 0;
  }
  return {
    tooltip: { trigger: 'item' },
    legend: { bottom: 0, icon: 'circle' },
    series: [{
      type: 'pie', radius: ['48%', '70%'], center: ['50%', '44%'],
      data: [
        { value: sum.used, name: '已使用', itemStyle: { color: '#10b981' } },
        { value: sum.free, name: '空闲', itemStyle: { color: '#94a3b8' } },
        { value: sum.reserved, name: '保留', itemStyle: { color: '#f59e0b' } },
        { value: sum.conflict, name: '冲突', itemStyle: { color: '#ef4444' } },
      ],
    }],
  };
});

useRefresh(loadAll);
onMounted(loadAll);
</script>

<style scoped lang="scss">
.section-title { font-size: 14px; font-weight: 600; margin-bottom: 10px; }
</style>
