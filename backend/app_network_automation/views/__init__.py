"""按业务域拆分的视图层，统一通过 DRF @api_view 暴露给前端。"""
from rest_framework.decorators import api_view

from .common import index, _to_bool, _safe_int, _metric_fail_check, _metric_fail_on_auth, _metric_fail_on_success, _compute_device_status, _managed_devices, device_to_dict, _ip_sort_key, _make_device_sort_key, _apply_device_sort, _guess_device_category
from .devices import api_device_list, api_device_add, api_device_update, api_device_delete, api_device_collect, api_device_scan, _expand_targets, _check_port, api_device_status_list, api_device_status_stream, api_device_detail
from .monitor import _refresh_device_metrics, api_monitor_list, api_monitor_history, api_dashboard_monitor_summary
from .config import api_config_connect, api_config_exec, api_config_save, api_config_disconnect
from .backup import _save_backup_to_disk, _read_backup_content, _delete_backup_file, api_backup_run, api_backup_list, api_backup_detail, api_backup_download, api_backup_delete, api_backup_diff
from .network import api_snmp_get, api_icmp_ping, api_tcp_probe, api_traceroute, api_ssh_probe, api_telnet_probe, _probe_device_alive
from .topology import _refresh_node_status, _cleanup_old_topo_tasks, _run_topo_task, api_lldp_topology, api_lldp_topology_status
from .dashboard import api_dashboard_stats
from .commands import api_command_list, api_command_add, api_command_update, api_command_delete, api_event_list, api_event_add, api_event_update, api_event_delete, _exec_show_command, api_collect_exec
from .assets import api_datacenter_list, api_datacenter_add, api_datacenter_update, api_datacenter_delete, api_datacenter_detail, api_rack_add, api_rack_update, api_rack_detail, api_rack_delete, api_asset_list, api_asset_update, api_asset_assign, api_asset_unassign, api_asset_create, api_asset_delete
from .ports import _clean_speed, _clean_extra, api_port_list, api_port_add, api_port_update, api_port_delete, _get_collect_lock, api_port_collect
from .ipam import api_subnet_list, api_subnet_add, api_subnet_update, api_subnet_delete, api_ip_list, _log_ip_change, api_ip_add, api_ip_update, api_ip_delete, api_ip_batch_add, api_ip_import, api_ip_scan, api_ip_logs
from .oids import api_oid_list, api_oid_add, api_oid_update, api_oid_delete
from .bpf import api_bpf_template_list, api_bpf_template_add, api_bpf_template_update, api_bpf_template_delete, api_bpf_scene_list, api_bpf_scene_add, api_bpf_scene_update, api_bpf_scene_delete, api_bpf_bootstrap

_API_METHODS = ('GET', 'POST', 'PUT', 'PATCH', 'DELETE')
for _name, _fn in list(globals().items()):
    if _name != 'api_view' and _name.startswith('api_') and getattr(_fn, '__module__', '').startswith('app_network_automation.views.'):
        globals()[_name] = api_view(list(_API_METHODS))(_fn)
