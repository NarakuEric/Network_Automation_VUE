/** 全局业务类型定义（与后端 API 返回结构对齐） */

export interface ApiResponse<T = any> {
  ok: boolean;
  error?: string;
  code?: string;
  data?: T;
}

export type DeviceStatus = 'online' | 'alarm' | 'offline' | 'unknown';
export type DeviceCategory = 'router' | 'switch' | 'firewall' | 'ac' | 'server';

export interface DeviceBrief {
  id: number | string;
  ip?: string;
  ip_address?: string;
  name?: string;
  vendor?: string;
  type?: string;
  port?: number;
  is_managed?: boolean;
}

export interface TerminalSession {
  id: string;
  key: string;
  device: DeviceBrief;
}

export interface TopologyNode {
  id: string;
  name: string;
  type: string;
  vendor: string;
  model: string;
  ip: string;
  status: DeviceStatus;
  x?: number;
  y?: number;
  hidden?: boolean;
}

export interface TopologyAggregation {
  isAggregated: boolean;
  group: string;
  localGroup?: string;
  remoteGroup?: string;
  memberCount: number;
  memberIndex?: number;
}

export interface TopologyLink {
  source: string | TopologyNode;
  target: string | TopologyNode;
  localPort: string;
  remotePort: string;
  util?: number;
  localUtil?: number;
  remoteUtil?: number;
  localInUtil?: number;
  localOutUtil?: number;
  remoteInUtil?: number;
  remoteOutUtil?: number;
  localSpeed?: string;
  remoteSpeed?: string;
  localStatus?: string;
  remoteStatus?: string;
  aggregation?: TopologyAggregation;
  lagOffset?: number;
  _isBundle?: boolean;
  _memberCount?: number;
  _members?: TopologyLink[];
}

export interface TopologyData {
  nodes: TopologyNode[];
  links: TopologyLink[];
  device_neighbors?: Record<string, any>;
}

export interface PortInfo {
  id: number;
  name: string;
  portType?: string;
  speed?: string;
  description?: string;
  status: string;
  statusLabel?: string;
  inUtil?: number | null;
  outUtil?: number | null;
  isAggregated?: boolean;
  lagGroup?: string;
  peerDeviceName?: string;
  peerPort?: string;
}

export interface NeighborInfo {
  peerDeviceId: number;
  peerDeviceName: string;
  peerDeviceIp: string;
  peerStatus: DeviceStatus;
  localPort: string;
  remotePort: string;
}

export interface DeviceDetailSummary {
  portTotal: number;
  portUp: number;
  portDown: number;
  linkCount: number;
  lagCount: number;
  lagMemberCount: number;
}

export interface DeviceBackupSummary {
  lastBackupAt: string;
  backupCount: number;
}

export interface DeviceDetailResponse {
  ok: boolean;
  error?: string;
  device: {
    id: number;
    name: string;
    ip: string;
    port: number;
    type: string;
    vendor: string;
    model: string;
    serial: string;
    os: string;
    version: string;
    uptime: string;
    status: DeviceStatus;
    statusReason: string;
    monitor_updated: string;
    is_managed: boolean;
  };
  metrics: {
    cpu: number | null;
    mem: number | null;
    temp: number | null;
    fan: string;
    power: string;
  };
  ports: PortInfo[];
  portTotal: number;
  portStats: { total: number; up: number; down: number; other: number };
  neighbors: NeighborInfo[];
  summary?: DeviceDetailSummary;
  collectedAt?: string;
  backup?: DeviceBackupSummary;
}
