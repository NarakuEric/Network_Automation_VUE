<template>
  <el-container class="layout">
    <el-aside :width="store.collapsed ? '68px' : '236px'" class="aside">
      <div class="brand" @click="router.push('/dashboard')">
        <div class="brand-logo"><img src="/favicon.png" alt="logo" /></div>
        <div v-show="!store.collapsed" class="brand-text">
          <strong>Network Automation</strong>
          <span>网络自动化运维平台</span>
        </div>
      </div>

      <div v-if="!store.collapsed" class="menu-search">
        <el-input v-model="keyword" placeholder="搜索功能…" clearable size="small" :prefix-icon="Search" />
      </div>

      <el-menu
        :key="menuVersion"
        :default-active="route.path"
        :default-openeds="openedGroups"
        :collapse="store.collapsed"
        :collapse-transition="false"
        router
        class="menu"
      >
        <el-menu-item v-for="item in filteredTop" :key="item.path" :index="item.path">
          <el-icon><component :is="item.meta.icon" /></el-icon>
          <template #title>{{ item.meta.title }}</template>
        </el-menu-item>

        <el-sub-menu v-for="g in filteredGroups" :key="g.key" :index="g.key">
          <template #title>
            <el-icon><component :is="g.icon" /></el-icon>
            <span>{{ g.title }}</span>
          </template>
          <el-menu-item v-for="item in g.children" :key="item.path" :index="item.path">
            <el-icon><component :is="item.meta.icon" /></el-icon>
            <template #title>{{ item.meta.title }}</template>
          </el-menu-item>
        </el-sub-menu>

        <el-empty v-if="!filteredTop.length && !filteredGroups.length" description="无匹配功能" :image-size="54" />
      </el-menu>

      <div class="aside-foot">
        <span v-show="!store.collapsed" class="status" :title="serviceOk ? '内嵌服务运行正常' : '内嵌服务未响应'">
          <i class="dot" :class="{ offline: !serviceOk }" />{{ serviceOk ? '本机服务已就绪' : '本机服务未响应' }}
        </span>
        <el-button text size="small" @click="store.toggleCollapsed" :title="store.collapsed ? '展开侧边栏' : '收起侧边栏'">
          <el-icon><component :is="store.collapsed ? 'Expand' : 'Fold'" /></el-icon>
        </el-button>
      </div>
    </el-aside>

    <el-container>
      <el-header class="header">
        <div class="header-left">
          <el-breadcrumb separator="/">
            <el-breadcrumb-item>{{ activeGroupTitle }}</el-breadcrumb-item>
            <el-breadcrumb-item>{{ route.meta.title || '网络自动化运维平台' }}</el-breadcrumb-item>
          </el-breadcrumb>
        </div>
        <div class="header-right">
          <el-button text size="small" @click="aboutVisible = true" title="关于 / 许可">
            <el-icon><InfoFilled /></el-icon>
            <span>关于</span>
          </el-button>
          <el-button text size="small" class="version-btn" @click="updateVisible = true" title="打开更新中心">
            <el-icon><UploadFilled /></el-icon>
            <span>v{{ buildMeta.version }}</span>
          </el-button>
          <el-tooltip :content="store.theme === 'dark' ? '切换亮色' : '切换暗色'" placement="bottom">
            <el-button text @click="store.toggleTheme">
              <el-icon><component :is="store.theme === 'dark' ? 'Sunny' : 'Moon'" /></el-icon>
            </el-button>
          </el-tooltip>
          <el-tooltip content="刷新页面数据" placement="bottom">
            <el-button text @click="store.bump">
              <el-icon><Refresh /></el-icon>
            </el-button>
          </el-tooltip>
        </div>
      </el-header>
      <el-main class="main">
        <router-view :key="route.path" />
      </el-main>
    </el-container>
    <TerminalDialog />
    <UpdateDialog v-model="updateVisible" />
    <AboutDialog v-model="aboutVisible" />
  </el-container>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { ElMessage } from 'element-plus';
import { InfoFilled, Search } from '@element-plus/icons-vue';
import { api } from './api';
import { useAppStore } from './store/app';
import TerminalDialog from './components/TerminalDialog.vue';
import UpdateDialog from './components/UpdateDialog.vue';
import AboutDialog from './components/AboutDialog.vue';

const buildMeta = typeof __NAOP_BUILD_META__ !== 'undefined' ? __NAOP_BUILD_META__ : { version: '' };
const updateVisible = ref(false);
const aboutVisible = ref(false);
const serviceOk = ref(true);
let healthTimer = null;

async function checkHealth() {
  try {
    const res = await api.get('/api/health/', undefined, { silent: true } as any);
    serviceOk.value = !!res?.ok;
  } catch {
    serviceOk.value = false;
  }
}
const route = useRoute();
const router = useRouter();
const store = useAppStore();

const GROUP_DEFS = [
  { key: 'device', title: '设备管理', icon: 'Monitor' },
  { key: 'backup', title: '备份中心', icon: 'FolderOpened' },
  { key: 'resource', title: '数据管理', icon: 'Coin' },
  { key: 'tool', title: '诊断工具', icon: 'Tools' },
];

const allRoutes = computed(() => router.getRoutes().filter((r) => r.meta?.title));
const keyword = ref('');
const menuVersion = ref(0);

const filteredTop = computed(() => {
  const q = keyword.value.trim().toLowerCase();
  return allRoutes.value.filter((r) => r.meta.group === 'overview' && (!q || r.meta.title.toLowerCase().includes(q)));
});

const filteredGroups = computed(() => {
  const q = keyword.value.trim().toLowerCase();
  return GROUP_DEFS.map((g) => ({
    ...g,
    children: allRoutes.value.filter((r) => r.meta.group === g.key && (!q || r.meta.title.toLowerCase().includes(q))),
  })).filter((g) => g.children.length);
});

const openedGroups = computed(() => {
  if (keyword.value.trim()) return filteredGroups.value.map((g) => g.key);
  const active = route.meta?.group;
  return [...new Set(['device', 'backup', active])].filter((k) => GROUP_DEFS.some((g) => g.key === k));
});

const activeGroupTitle = computed(() => {
  const g = GROUP_DEFS.find((x) => x.key === route.meta?.group);
  return g ? g.title : '概览';
});

watch(keyword, () => { menuVersion.value += 1; });
let offBackendRestart: (() => void) | undefined;
onMounted(() => {
  checkHealth();
  healthTimer = setInterval(checkHealth, 30000);
  offBackendRestart = window.naop?.onBackendRestart?.(() => {
    serviceOk.value = false;
    ElMessage.warning('本机服务异常退出，正在自动重启…');
  });
});
onBeforeUnmount(() => {
  clearInterval(healthTimer);
  offBackendRestart?.();
});
</script>

<style scoped lang="scss">
.layout { height: 100vh; }
.aside {
  display: flex;
  flex-direction: column;
  background: var(--naop-panel);
  border-right: 1px solid var(--naop-border);
  transition: width 0.2s;
  overflow: hidden;
}
.brand {
  height: 62px;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 16px;
  cursor: pointer;
  border-bottom: 1px solid var(--naop-border);
  white-space: nowrap;
  flex-shrink: 0;
}
.brand-logo {
  width: 34px;
  height: 34px;
  border-radius: 9px;
  display: grid;
  place-items: center;
  color: #fff;
  background: linear-gradient(135deg, #409eff, #2563eb);
  flex-shrink: 0;
}
.brand-logo img { width: 100%; height: 100%; border-radius: 9px; display: block; }
.brand-text { display: flex; flex-direction: column; line-height: 1.25; overflow: hidden; }
.brand-text strong { font-size: 13.5px; font-weight: 600; letter-spacing: 0.1px; }
.brand-text span { font-size: 11px; color: var(--naop-muted); }
.menu-search { padding: 12px 12px 6px; flex-shrink: 0; }
.menu { flex: 1; border-right: none; overflow-y: auto; padding: 0 6px; }
.menu :deep(.el-menu-item), .menu :deep(.el-sub-menu__title) { height: 40px; line-height: 40px; border-radius: 6px; margin: 2px 0; }
.menu :deep(.el-menu-item.is-active) { background: var(--el-color-primary-light-9); font-weight: 600; }
.aside-foot {
  border-top: 1px solid var(--naop-border);
  padding: 6px 10px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-shrink: 0;
}
.status { display: inline-flex; align-items: center; gap: 6px; color: var(--naop-muted); font-size: 11px; padding-left: 6px; }
.dot { width: 7px; height: 7px; border-radius: 50%; background: #10b981; display: inline-block; }
.dot.offline { background: #ef4444; }
.header {
  height: 62px;
  background: var(--naop-panel);
  border-bottom: 1px solid var(--naop-border);
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.header-left, .header-right { display: flex; align-items: center; gap: 10px; }
.version-btn { color: var(--naop-muted); gap: 4px; }
.main { padding: 18px 20px; overflow-y: auto; background: var(--naop-bg); }
</style>
