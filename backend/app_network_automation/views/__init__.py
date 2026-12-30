"""按业务域拆分的视图层，通过原生 Django 视图 + HTTP 方法守卫暴露给前端。"""
from .common import index
from .devices import (
    api_device_list, api_device_add, api_device_update, api_device_delete,
    api_device_collect, api_device_scan, api_device_status_list,
    api_device_status_stream, api_device_detail,
)
from .monitor import api_monitor_list, api_monitor_history, api_dashboard_monitor_summary, _refresh_device_metrics
from .config import api_config_connect, api_config_exec, api_config_save, api_config_disconnect
from .backup import (
    api_backup_run, api_backup_list, api_backup_detail,
    api_backup_download, api_backup_delete, api_backup_diff,
)
from .network import (
    api_snmp_get, api_icmp_ping, api_tcp_probe, api_traceroute,
    api_ssh_probe, api_telnet_probe, _probe_device_alive,
)
from .topology import api_lldp_topology, api_lldp_topology_status
from .dashboard import api_dashboard_stats, api_report_inspection
from .commands import (
    api_command_list, api_command_add, api_command_update, api_command_delete,
    api_event_list, api_event_add, api_event_update, api_event_delete,
    api_collect_exec,
)
from .ports import (
    api_port_list, api_port_add, api_port_update, api_port_delete, api_port_collect,
)
from .ipam import (
    api_subnet_list, api_subnet_add, api_subnet_update, api_subnet_delete,
    api_ip_list, api_ip_add, api_ip_update, api_ip_delete, api_ip_batch_add,
    api_ip_import, api_ip_scan, api_ip_logs,
)
from .oids import api_oid_list, api_oid_add, api_oid_update, api_oid_delete
from .logs import api_logs_list, api_logs_clear, api_logs_export, api_logs_frontend

__all__ = [
    'index',
    'api_device_list', 'api_device_add', 'api_device_update', 'api_device_delete',
    'api_device_collect', 'api_device_scan', 'api_device_status_list',
    'api_device_status_stream', 'api_device_detail',
    'api_monitor_list', 'api_monitor_history', 'api_dashboard_monitor_summary',
    'api_config_connect', 'api_config_exec', 'api_config_save', 'api_config_disconnect',
    'api_backup_run', 'api_backup_list', 'api_backup_detail',
    'api_backup_download', 'api_backup_delete', 'api_backup_diff',
    'api_snmp_get', 'api_icmp_ping', 'api_tcp_probe', 'api_traceroute',
    'api_ssh_probe', 'api_telnet_probe',
    'api_lldp_topology', 'api_lldp_topology_status',
    'api_dashboard_stats', 'api_report_inspection',
    'api_command_list', 'api_command_add', 'api_command_update', 'api_command_delete',
    'api_event_list', 'api_event_add', 'api_event_update', 'api_event_delete',
    'api_collect_exec',
    'api_port_list', 'api_port_add', 'api_port_update', 'api_port_delete', 'api_port_collect',
    'api_subnet_list', 'api_subnet_add', 'api_subnet_update', 'api_subnet_delete',
    'api_ip_list', 'api_ip_add', 'api_ip_update', 'api_ip_delete', 'api_ip_batch_add',
    'api_ip_import', 'api_ip_scan', 'api_ip_logs',
    'api_oid_list', 'api_oid_add', 'api_oid_update', 'api_oid_delete',
    'api_logs_list', 'api_logs_clear', 'api_logs_export', 'api_logs_frontend',
    '_probe_device_alive', '_refresh_device_metrics',
]
