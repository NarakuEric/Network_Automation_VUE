<template>
  <div>
    <h2 class="page-title">信息数据管理</h2>
    <p class="page-desc">维护多厂商命令模板、OID 字典库与采集事件</p>

    <el-tabs v-model="tab">
      <el-tab-pane label="命令模板" name="commands">
        <div class="naop-toolbar">
          <el-input v-model="kw" placeholder="搜索名称 / 命令" clearable style="width:220px" />
          <el-select v-model="vendor" clearable placeholder="厂商" style="width:130px">
            <el-option v-for="(label, k) in vendors" :key="k" :label="label" :value="k" />
          </el-select>
          <div class="spacer"></div>
          <el-button type="primary" @click="openCmd()"><el-icon><Plus /></el-icon> 新增命令</el-button>
          <el-button type="danger" plain :disabled="!cmdIds.length" @click="delCmd(cmdIds)">批量删除</el-button>
        </div>
        <div class="naop-card">
          <el-table :data="filteredCommands" size="small" @selection-change="(v) => cmdIds = v.map(r => r.id)">
            <el-table-column type="selection" width="42" />
            <el-table-column prop="name" label="命令名称" width="160" />
            <el-table-column prop="vendorLabel" label="厂商" width="100" />
            <el-table-column prop="category" label="分类" width="110" />
            <el-table-column prop="command" label="命令内容" min-width="260" class-name="naop-mono" />
            <el-table-column label="启用" width="80">
              <template #default="{ row }"><el-tag :type="row.enabled ? 'success' : 'info'" size="small">{{ row.enabled ? '是' : '否' }}</el-tag></template>
            </el-table-column>
            <el-table-column label="操作" width="140" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" @click="openCmd(row)">编辑</el-button>
                <el-button link type="danger" @click="delCmd([row.id])">删除</el-button>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </el-tab-pane>

      <el-tab-pane label="OID 字典库" name="oids">
        <div class="naop-toolbar">
          <el-input v-model="oidKw" placeholder="搜索名称 / OID / 说明" clearable style="width:240px" />
          <el-select v-model="oidVendor" clearable placeholder="全部厂商" style="width:140px">
            <el-option label="通用" value="__common__" />
            <el-option v-for="(label, k) in vendors" :key="k" :label="label" :value="k" />
          </el-select>
          <div class="spacer"></div>
          <el-button type="primary" @click="openOid()"><el-icon><Plus /></el-icon> 新增 OID</el-button>
          <el-button type="danger" plain :disabled="!oidIds.length" @click="delOids(oidIds)">批量删除</el-button>
        </div>
        <div class="naop-card">
          <el-table :data="filteredOids" size="small" @selection-change="(v) => oidIds = v.map(r => r.id)">
            <el-table-column type="selection" width="42" />
            <el-table-column prop="name" label="名称" min-width="150" />
            <el-table-column prop="oid" label="OID" min-width="220" class-name="naop-mono" />
            <el-table-column prop="vendorLabel" label="厂商" width="100" />
            <el-table-column prop="category" label="分类" width="110" />
            <el-table-column prop="description" label="说明" min-width="180" show-overflow-tooltip />
            <el-table-column label="启用" width="80">
              <template #default="{ row }"><el-tag :type="row.enabled ? 'success' : 'info'" size="small">{{ row.enabled ? '是' : '否' }}</el-tag></template>
            </el-table-column>
            <el-table-column label="操作" width="140" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" @click="openOid(row)">编辑</el-button>
                <el-button link type="danger" @click="delOids([row.id])">删除</el-button>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </el-tab-pane>

      <el-tab-pane label="采集事件" name="events">
        <div class="naop-toolbar">
          <div class="spacer"></div>
          <el-button type="primary" @click="openEvent()"><el-icon><Plus /></el-icon> 新增事件</el-button>
        </div>
        <div class="naop-card">
          <el-table :data="events" size="small">
            <el-table-column prop="name" label="事件名称" min-width="180" />
            <el-table-column prop="description" label="描述" min-width="240" show-overflow-tooltip />
            <el-table-column prop="commandCount" label="命令数" width="90" />
            <el-table-column prop="updated" label="更新时间" width="170" />
            <el-table-column label="操作" width="140" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" @click="openEvent(row)">编辑</el-button>
                <el-button link type="danger" @click="delEvent(row)">删除</el-button>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="cmdVisible" :title="cmdForm.id ? '编辑命令' : '新增命令'" width="520px" destroy-on-close>
      <el-form :model="cmdForm" label-width="90px">
        <el-form-item label="名称" required><el-input v-model="cmdForm.name" /></el-form-item>
        <el-form-item label="适用厂商">
          <el-select v-model="cmdForm.vendor" style="width:100%">
            <el-option label="不限" value="" />
            <el-option v-for="(label, k) in vendors" :key="k" :label="label" :value="k" />
          </el-select>
        </el-form-item>
        <el-form-item label="分类"><el-input v-model="cmdForm.category" /></el-form-item>
        <el-form-item label="命令" required><el-input v-model="cmdForm.command" class="naop-mono" /></el-form-item>
        <el-form-item label="描述"><el-input v-model="cmdForm.description" type="textarea" /></el-form-item>
        <el-form-item label="启用"><el-switch v-model="cmdForm.enabled" /></el-form-item>
      </el-form>
      <template #footer><el-button @click="cmdVisible = false">取消</el-button><el-button type="primary" @click="saveCmd">保存</el-button></template>
    </el-dialog>

    <el-dialog v-model="oidVisible" :title="oidForm.id ? '编辑 OID' : '新增 OID'" width="500px" destroy-on-close>
      <el-form :model="oidForm" label-width="90px">
        <el-form-item label="名称" required><el-input v-model="oidForm.name" /></el-form-item>
        <el-form-item label="OID" required><el-input v-model="oidForm.oid" class="naop-mono" /></el-form-item>
        <el-form-item label="厂商">
          <el-select v-model="oidForm.vendor" style="width:100%">
            <el-option label="通用" value="" />
            <el-option v-for="(label, k) in vendors" :key="k" :label="label" :value="k" />
          </el-select>
        </el-form-item>
        <el-form-item label="分类"><el-input v-model="oidForm.category" /></el-form-item>
        <el-form-item label="说明"><el-input v-model="oidForm.description" /></el-form-item>
        <el-form-item label="启用"><el-switch v-model="oidForm.enabled" /></el-form-item>
      </el-form>
      <template #footer><el-button @click="oidVisible = false">取消</el-button><el-button type="primary" @click="saveOid">保存</el-button></template>
    </el-dialog>

    <el-dialog v-model="eventVisible" :title="eventForm.id ? '编辑事件' : '新增事件'" width="560px" destroy-on-close>
      <el-form :model="eventForm" label-width="90px">
        <el-form-item label="事件名称" required><el-input v-model="eventForm.name" /></el-form-item>
        <el-form-item label="描述"><el-input v-model="eventForm.description" type="textarea" /></el-form-item>
        <el-form-item label="包含命令">
          <el-select v-model="eventForm.command_ids" multiple filterable style="width:100%">
            <el-option v-for="c in commands" :key="c.id" :label="`${c.name} · ${c.vendorLabel} · ${c.command}`" :value="c.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="启用"><el-switch v-model="eventForm.enabled" /></el-form-item>
      </el-form>
      <template #footer><el-button @click="eventVisible = false">取消</el-button><el-button type="primary" @click="saveEvent">保存</el-button></template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue';
import { api, okMessage } from '@/api';
import { confirmBox } from '@/utils/confirm';
import { useRefresh } from '@/utils/refresh';

const vendors = { cisco: 'Cisco', huawei: 'Huawei', h3c: 'H3C', juniper: 'Juniper', linux: 'Linux' };
const tab = ref('commands');
const commands = ref([]);
const events = ref([]);
const oids = ref([]);
const kw = ref('');
const vendor = ref('');
const oidKw = ref('');
const oidVendor = ref('');
const cmdIds = ref([]);
const oidIds = ref([]);
const cmdVisible = ref(false);
const eventVisible = ref(false);
const oidVisible = ref(false);
const cmdForm = reactive({ id: null, name: '', vendor: '', category: '', command: '', description: '', enabled: true });
const eventForm = reactive({ id: null, name: '', description: '', command_ids: [], enabled: true });
const oidForm = reactive({ id: null, name: '', oid: '', vendor: '', category: '', description: '', enabled: true });

const filteredCommands = computed(() => commands.value.filter((c) => {
  if (vendor.value && c.vendor !== vendor.value) return false;
  const q = kw.value.trim().toLowerCase();
  return !q || `${c.name} ${c.command} ${c.category}`.toLowerCase().includes(q);
}));

const filteredOids = computed(() => oids.value.filter((o) => {
  if (oidVendor.value === '__common__' && (o.vendor || '') !== '') return false;
  if (oidVendor.value && oidVendor.value !== '__common__' && (o.vendor || '') !== oidVendor.value) return false;
  const q = oidKw.value.trim().toLowerCase();
  return !q || `${o.name} ${o.oid} ${o.description}`.toLowerCase().includes(q);
}));

async function load() {
  const [c, e, o] = await Promise.all([api.get('/api/commands/'), api.get('/api/events/'), api.get('/api/oids/')]);
  commands.value = c.commands || [];
  events.value = e.events || [];
  oids.value = o.oids || [];
}

function openCmd(row: any = null) {
  Object.assign(cmdForm, row ? { ...row } : { id: null, name: '', vendor: '', category: '', command: '', description: '', enabled: true });
  cmdVisible.value = true;
}
async function saveCmd() {
  if (cmdForm.id) await api.post(`/api/commands/${cmdForm.id}/update/`, cmdForm);
  else await api.post('/api/commands/add/', cmdForm);
  okMessage('已保存'); cmdVisible.value = false; load();
}
async function delCmd(ids) {
  if (!(await confirmBox(`确认删除 ${ids.length} 条命令模板？`))) return;
  await api.post('/api/commands/delete/', { ids }); okMessage('已删除'); load();
}

function openOid(row: any = null) {
  Object.assign(oidForm, row ? { ...row } : { id: null, name: '', oid: '', vendor: '', category: '', description: '', enabled: true });
  oidVisible.value = true;
}
async function saveOid() {
  if (oidForm.id) await api.post(`/api/oids/${oidForm.id}/update/`, oidForm);
  else await api.post('/api/oids/add/', oidForm);
  okMessage('已保存'); oidVisible.value = false; load();
}
async function delOids(ids) {
  if (!(await confirmBox(`确认删除 ${ids.length} 条 OID 模板？`))) return;
  await api.post('/api/oids/delete/', { ids }); okMessage('已删除'); load();
}

function openEvent(row: any = null) {
  Object.assign(eventForm, row ? { ...row, command_ids: row.commandIds || [] } : { id: null, name: '', description: '', command_ids: [], enabled: true });
  eventVisible.value = true;
}
async function saveEvent() {
  const payload = { ...eventForm, command_ids: eventForm.command_ids };
  if (eventForm.id) await api.post(`/api/events/${eventForm.id}/update/`, payload);
  else await api.post('/api/events/add/', payload);
  okMessage('已保存'); eventVisible.value = false; load();
}
async function delEvent(row) {
  if (!(await confirmBox(`确认删除事件「${row.name}」？`))) return;
  await api.post('/api/events/delete/', { ids: [row.id] }); okMessage('已删除'); load();
}

// OID 已在 onMounted 时随 load() 一次加载，切换标签不再重复请求三个接口
useRefresh(load);
onMounted(load);
</script>
