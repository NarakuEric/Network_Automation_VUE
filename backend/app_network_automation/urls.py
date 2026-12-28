

from django.urls import path

from . import views

urlpatterns = [

    path('', views.index, name='index'),

    path('api/devices/', views.api_device_list, name='api_device_list'),
    path('api/devices/add/', views.api_device_add, name='api_device_add'),
    path('api/devices/delete/', views.api_device_delete, name='api_device_delete'),
    path('api/devices/scan/', views.api_device_scan, name='api_device_scan'),
    path('api/devices/status/', views.api_device_status_list, name='api_device_status_list'),
    path('api/devices/<int:device_id>/collect/', views.api_device_collect, name='api_device_collect'),
    path('api/devices/<int:device_id>/update/', views.api_device_update, name='api_device_update'),

    path('api/monitor/', views.api_monitor_list, name='api_monitor_list'),
    path('api/monitor/history/', views.api_monitor_history, name='api_monitor_history'),

    path('api/config/connect/', views.api_config_connect, name='api_config_connect'),
    path('api/config/exec/', views.api_config_exec, name='api_config_exec'),
    path('api/config/save/', views.api_config_save, name='api_config_save'),
    path('api/config/disconnect/', views.api_config_disconnect, name='api_config_disconnect'),

    path('api/backup/run/', views.api_backup_run, name='api_backup_run'),
    path('api/backups/', views.api_backup_list, name='api_backup_list'),
    path('api/backups/delete/', views.api_backup_delete, name='api_backup_delete'),
    path('api/backups/<int:backup_id>/', views.api_backup_detail, name='api_backup_detail'),
    path('api/backups/<int:backup_id>/download/', views.api_backup_download, name='api_backup_download'),
    path('api/backups/<int:id1>/diff/<int:id2>/', views.api_backup_diff, name='api_backup_diff'),

    path('api/snmp/get/', views.api_snmp_get, name='api_snmp_get'),
    path('api/icmp/ping/', views.api_icmp_ping, name='api_icmp_ping'),
    path('api/net/tcp/', views.api_tcp_probe, name='api_tcp_probe'),
    path('api/net/traceroute/', views.api_traceroute, name='api_traceroute'),
    path('api/net/ssh/', views.api_ssh_probe, name='api_ssh_probe'),
    path('api/net/telnet/', views.api_telnet_probe, name='api_telnet_probe'),

    path('api/lldp/topology/', views.api_lldp_topology, name='api_lldp_topology'),
    path('api/lldp/topology/status/', views.api_lldp_topology_status, name='api_lldp_topology_status'),
    path('api/dashboard/stats/', views.api_dashboard_stats, name='api_dashboard_stats'),

    path('api/commands/', views.api_command_list, name='api_command_list'),
    path('api/commands/add/', views.api_command_add, name='api_command_add'),
    path('api/commands/delete/', views.api_command_delete, name='api_command_delete'),
    path('api/commands/<int:pk>/update/', views.api_command_update, name='api_command_update'),

    path('api/events/', views.api_event_list, name='api_event_list'),
    path('api/events/add/', views.api_event_add, name='api_event_add'),
    path('api/events/delete/', views.api_event_delete, name='api_event_delete'),
    path('api/events/<int:pk>/update/', views.api_event_update, name='api_event_update'),

    path('api/collect/exec/', views.api_collect_exec, name='api_collect_exec'),

    path('api/datacenters/', views.api_datacenter_list, name='api_datacenter_list'),
    path('api/datacenters/add/', views.api_datacenter_add, name='api_datacenter_add'),
    path('api/datacenters/delete/', views.api_datacenter_delete, name='api_datacenter_delete'),
    path('api/datacenters/<int:dc_id>/', views.api_datacenter_detail, name='api_datacenter_detail'),
    path('api/datacenters/<int:dc_id>/update/', views.api_datacenter_update, name='api_datacenter_update'),

    path('api/racks/add/', views.api_rack_add, name='api_rack_add'),
    path('api/racks/delete/', views.api_rack_delete, name='api_rack_delete'),
    path('api/racks/<int:rack_id>/', views.api_rack_detail, name='api_rack_detail'),
    path('api/racks/<int:rack_id>/update/', views.api_rack_update, name='api_rack_update'),

    path('api/assets/', views.api_asset_list, name='api_asset_list'),
    path('api/assets/create/', views.api_asset_create, name='api_asset_create'),
    path('api/assets/<int:device_id>/update/', views.api_asset_update, name='api_asset_update'),
    path('api/assets/<int:device_id>/assign/', views.api_asset_assign, name='api_asset_assign'),
    path('api/assets/<int:device_id>/unassign/', views.api_asset_unassign, name='api_asset_unassign'),
    path('api/assets/<int:device_id>/delete/', views.api_asset_delete, name='api_asset_delete'),

    path('api/ports/', views.api_port_list, name='api_port_list'),
    path('api/ports/add/', views.api_port_add, name='api_port_add'),
    path('api/ports/delete/', views.api_port_delete, name='api_port_delete'),
    path('api/ports/<int:port_id>/update/', views.api_port_update, name='api_port_update'),
    path('api/ports/collect/<int:device_id>/', views.api_port_collect, name='api_port_collect'),

    path('api/subnets/', views.api_subnet_list, name='api_subnet_list'),
    path('api/subnets/add/', views.api_subnet_add, name='api_subnet_add'),
    path('api/subnets/delete/', views.api_subnet_delete, name='api_subnet_delete'),
    path('api/subnets/<int:subnet_id>/update/', views.api_subnet_update, name='api_subnet_update'),

    path('api/ips/', views.api_ip_list, name='api_ip_list'),
    path('api/ips/add/', views.api_ip_add, name='api_ip_add'),
    path('api/ips/batch_add/', views.api_ip_batch_add, name='api_ip_batch_add'),
    path('api/ips/import/', views.api_ip_import, name='api_ip_import'),
    path('api/ips/delete/', views.api_ip_delete, name='api_ip_delete'),
    path('api/ips/scan/', views.api_ip_scan, name='api_ip_scan'),
    path('api/ips/logs/', views.api_ip_logs, name='api_ip_logs'),
    path('api/ips/<int:ip_id>/update/', views.api_ip_update, name='api_ip_update'),

    path('api/oids/',                  views.api_oid_list,   name='api_oid_list'),
    path('api/oids/add/',              views.api_oid_add,    name='api_oid_add'),
    path('api/oids/<int:pk>/update/',  views.api_oid_update, name='api_oid_update'),
    path('api/oids/delete/',           views.api_oid_delete, name='api_oid_delete'),

    path('api/bpf/templates/', views.api_bpf_template_list, name='api_bpf_template_list'),
    path('api/bpf/templates/add/', views.api_bpf_template_add, name='api_bpf_template_add'),
    path('api/bpf/templates/<int:pk>/update/', views.api_bpf_template_update, name='api_bpf_template_update'),
    path('api/bpf/templates/delete/', views.api_bpf_template_delete, name='api_bpf_template_delete'),


    path('api/bpf/scenes/', views.api_bpf_scene_list, name='api_bpf_scene_list'),
    path('api/bpf/scenes/add/', views.api_bpf_scene_add, name='api_bpf_scene_add'),
    path('api/bpf/scenes/<int:pk>/update/', views.api_bpf_scene_update, name='api_bpf_scene_update'),
    path('api/bpf/scenes/delete/', views.api_bpf_scene_delete, name='api_bpf_scene_delete'),

    path('api/bpf/bootstrap/', views.api_bpf_bootstrap, name='api_bpf_bootstrap'),


    path('api/devices/status/stream/', views.api_device_status_stream, name='api_device_status_stream'),

    path('api/dashboard/monitor_summary/', views.api_dashboard_monitor_summary, name='api_dashboard_monitor_summary'),

]