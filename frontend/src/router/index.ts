import { createRouter, createWebHashHistory, type RouteRecordRaw } from 'vue-router';

const routes: RouteRecordRaw[] = [
  { path: '/', redirect: '/dashboard' },
  { path: '/dashboard', name: 'dashboard', component: () => import('@/views/Dashboard.vue'), meta: { title: '仪表盘', icon: 'DataBoard', group: 'overview' } },
  { path: '/topology', name: 'topology', component: () => import('@/views/Topology.vue'), meta: { title: '网络拓扑', icon: 'Share', group: 'overview' } },
  { path: '/devices', name: 'devices', component: () => import('@/views/Devices.vue'), meta: { title: '设备列表', icon: 'Monitor', group: 'device' } },
  { path: '/monitor', name: 'monitor', component: () => import('@/views/Monitor.vue'), meta: { title: '设备监控', icon: 'TrendCharts', group: 'device' } },
  { path: '/batch_config', name: 'batch_config', component: () => import('@/views/BatchConfig.vue'), meta: { title: '批量配置下发', icon: 'Tickets', group: 'device' } },
  { path: '/backup', name: 'backup', component: () => import('@/views/Backup.vue'), meta: { title: '设备备份', icon: 'DocumentCopy', group: 'backup' } },
  { path: '/backup_collect', name: 'backup_collect', component: () => import('@/views/BackupCollect.vue'), meta: { title: '信息备份', icon: 'Collection', group: 'backup' } },
  { path: '/backup_history', name: 'backup_history', component: () => import('@/views/BackupHistory.vue'), meta: { title: '备份历史', icon: 'Clock', group: 'backup' } },
  { path: '/commands', name: 'commands', component: () => import('@/views/Commands.vue'), meta: { title: '信息数据管理', icon: 'List', group: 'resource' } },
  { path: '/ipam', name: 'ipam', component: () => import('@/views/Ipam.vue'), meta: { title: 'IP地址管理', icon: 'Connection', group: 'resource' } },
  { path: '/ports', name: 'ports', component: () => import('@/views/Ports.vue'), meta: { title: '端口管理', icon: 'Grid', group: 'resource' } },
  { path: '/snmp', name: 'snmp', component: () => import('@/views/Snmp.vue'), meta: { title: 'SNMP测试', icon: 'Cpu', group: 'tool' } },
  { path: '/network_conn', name: 'network_conn', component: () => import('@/views/NetworkConn.vue'), meta: { title: '网络连通性测试', icon: 'Link', group: 'tool' } },
  { path: '/logs', name: 'logs', component: () => import('@/views/Logs.vue'), meta: { title: '日志中心', icon: 'Document', group: 'tool' } },
];

export default createRouter({
  history: createWebHashHistory(),
  routes,
});
