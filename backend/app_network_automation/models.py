from cryptography.fernet import Fernet
from django.conf import settings
from django.db import models
from django.utils import timezone


class Device(models.Model):
    DEVICE_CATEGORIES = [
        ('router', '路由器'),
        ('switch', '交换机'),
        ('firewall', '防火墙'),
        ('ac', '无线控制器'),
        ('server', '服务器'),
    ]

    name = models.CharField(max_length=100, verbose_name='设备名称')
    ip_address = models.GenericIPAddressField(
        null=True, blank=True, unique=True, verbose_name='管理IP',
    )
    device_category = models.CharField(
        max_length=20, choices=DEVICE_CATEGORIES,
        default='switch', verbose_name='设备类型',
    )
    username = models.CharField(max_length=50, blank=True, verbose_name='用户名')
    password_enc = models.CharField(
        max_length=500, blank=True, verbose_name='密码密文',
    )
    port = models.PositiveIntegerField(default=22, verbose_name='端口')

    netmiko_type = models.CharField(
        max_length=50, blank=True, verbose_name='Netmiko类型',
    )
    vendor = models.CharField(max_length=50, blank=True, verbose_name='厂商')
    model = models.CharField(max_length=100, blank=True, verbose_name='型号')
    serial_number = models.CharField(
        max_length=100, blank=True, verbose_name='序列号',
    )
    os_type = models.CharField(
        max_length=50, blank=True, verbose_name='系统类型',
    )
    os_version = models.CharField(
        max_length=100, blank=True, verbose_name='系统版本',
    )

    cpu_usage = models.FloatField(
        null=True, blank=True, verbose_name='CPU使用率',
    )
    mem_usage = models.FloatField(
        null=True, blank=True, verbose_name='内存使用率',
    )
    temperature = models.FloatField(
        null=True, blank=True, verbose_name='温度',
    )
    fan_status = models.CharField(
        max_length=20, blank=True, verbose_name='风扇状态',
    )
    power_status = models.CharField(
        max_length=20, blank=True, verbose_name='电源状态',
    )
    uptime = models.CharField(
        max_length=100, blank=True, verbose_name='启动时间',
    )
    monitor_updated = models.DateTimeField(
        null=True, blank=True, verbose_name='监控更新时间',
    )

    asset_code = models.CharField(
        '资产编号', max_length=64, blank=True, db_index=True,
    )
    rack = models.ForeignKey(
        'Rack', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='devices', verbose_name='所在机柜',
    )
    start_u = models.IntegerField('起始U位', null=True, blank=True)
    height_u = models.IntegerField('占用U数', default=1)

    purchase_date = models.DateField('采购日期', null=True, blank=True)
    warranty_until = models.DateField('保修到期', null=True, blank=True)
    price = models.DecimalField(
        '采购价格(元)', max_digits=12, decimal_places=2,
        null=True, blank=True,
    )
    supplier = models.CharField('供应商', max_length=64, blank=True)
    owner = models.CharField('责任人', max_length=32, blank=True)
    department = models.CharField('归属部门', max_length=64, blank=True)

    LIFECYCLE = [
        ('in_use', '在用'),
        ('standby', '备用'),
        ('repair', '维修中'),
        ('retired', '已退役'),
        ('scrapped', '已报废'),
    ]
    lifecycle = models.CharField(
        '生命周期', max_length=16, choices=LIFECYCLE, default='in_use',
    )

    is_managed = models.BooleanField(
        '是否纳管', default=True, db_index=True,
        help_text='True=可 SSH 采集；False=仅台账记录',
    )
    is_simulator = models.BooleanField(
        '模拟器设备', default=False,
        help_text='True=EVE-NG 等模拟器，按 intel 节点目录判断类型；False=真实设备',
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        ip = self.ip_address or '（无IP）'
        return f'{self.name} ({ip})'

    @property
    def password(self):
        """解密密码（Fernet 对称加密，密钥来自本机 userData）。"""
        if not self.password_enc:
            return ''
        try:
            return Fernet(settings.ENCRYPTION_KEY).decrypt(
                self.password_enc.encode('ascii'),
            ).decode('utf-8')
        except Exception:
            # 兼容旧版固定密钥密文：首次读取时自动重加密为当前本机密钥
            from network_automation.keys import LEGACY_ENCRYPTION_KEY
            try:
                plain = Fernet(LEGACY_ENCRYPTION_KEY).decrypt(
                    self.password_enc.encode('ascii'),
                ).decode('utf-8')
            except Exception:
                raise ValueError('设备密码解密失败：密钥已变更或密文损坏，请重新录入该设备密码')
            self.password = plain
            try:
                self.save(update_fields=['password_enc'])
            except Exception:
                pass
            return plain

    @password.setter
    def password(self, value):
        """设置密码时自动加密存储。"""
        if not value:
            self.password_enc = ''
            return
        self.password_enc = Fernet(settings.ENCRYPTION_KEY).encrypt(
            str(value).encode('utf-8'),
        ).decode('ascii')


class CommandTemplate(models.Model):
    VENDOR_CHOICES = [
        ('', '不限'),
        ('cisco', 'Cisco'),
        ('huawei', 'Huawei'),
        ('h3c', 'H3C'),
        ('juniper', 'Juniper'),
        ('linux', 'Linux'),
    ]

    name = models.CharField(max_length=128, verbose_name='命令名称')
    vendor = models.CharField(
        max_length=32, choices=VENDOR_CHOICES,
        default='', blank=True, verbose_name='适用厂商',
    )
    command = models.CharField(max_length=512, verbose_name='命令内容')
    category = models.CharField(max_length=64, blank=True, verbose_name='分类')
    description = models.TextField(blank=True, verbose_name='描述')
    enabled = models.BooleanField(default=True, verbose_name='启用')

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ops_command_template'
        ordering = ['vendor', 'category', 'name']

    def __str__(self):
        return f'{self.name} ({self.command})'


class CollectEvent(models.Model):
    name = models.CharField(max_length=128, verbose_name='事件名称')
    description = models.TextField(blank=True, verbose_name='描述')
    commands = models.ManyToManyField(
        CommandTemplate, related_name='events', verbose_name='包含的命令',
    )
    enabled = models.BooleanField(default=True, verbose_name='启用')

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ops_collect_event'
        ordering = ['-created_at']

    def __str__(self):
        return self.name


class DataCenter(models.Model):
    STATUS = [
        ('active', '在用'),
        ('maintenance', '维护中'),
        ('closed', '已停用'),
    ]

    name = models.CharField('机房名称', max_length=64, unique=True)
    code = models.CharField('机房编号', max_length=32, blank=True)
    location = models.CharField('物理位置', max_length=128, blank=True)
    floor = models.CharField('楼层', max_length=16, blank=True)
    area_sqm = models.FloatField('面积(㎡)', null=True, blank=True)

    rows = models.IntegerField('机柜行数', default=4)
    cols = models.IntegerField('机柜列数', default=6)

    contact = models.CharField('联系人', max_length=32, blank=True)
    phone = models.CharField('联系电话', max_length=32, blank=True)
    status = models.CharField(
        '状态', max_length=16, choices=STATUS, default='active',
    )
    description = models.TextField('备注', blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ops_datacenter'
        ordering = ['id']

    def __str__(self):
        return self.name

    def to_dict(self):
        racks = list(self.racks.all())
        total_u = sum(r.total_u for r in racks)
        used_u = sum(r.used_u() for r in racks)
        return {
            'id': self.id,
            'name': self.name,
            'code': self.code,
            'location': self.location,
            'floor': self.floor,
            'area_sqm': self.area_sqm,
            'rows': self.rows,
            'cols': self.cols,
            'contact': self.contact,
            'phone': self.phone,
            'status': self.status,
            'statusLabel': self.get_status_display(),
            'description': self.description,
            'rackCount': len(racks),
            'deviceCount': sum(r.devices.count() for r in racks),
            'totalU': total_u,
            'usedU': used_u,
            'usageRate': round(used_u / total_u * 100) if total_u else 0,
        }


class Rack(models.Model):
    STATUS = [
        ('active', '在用'),
        ('reserved', '预留'),
        ('fault', '故障'),
        ('retired', '退役'),
    ]

    datacenter = models.ForeignKey(
        DataCenter, on_delete=models.CASCADE,
        related_name='racks', verbose_name='所属机房',
    )
    name = models.CharField('机柜编号', max_length=32)
    row_index = models.IntegerField('行号', default=0)
    col_index = models.IntegerField('列号', default=0)
    total_u = models.IntegerField('总U数', default=42)
    power_kw = models.FloatField('额定功率(kW)', null=True, blank=True)
    status = models.CharField(
        '状态', max_length=16, choices=STATUS, default='active',
    )
    description = models.TextField('备注', blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'ops_rack'
        ordering = ['datacenter', 'row_index', 'col_index', 'name']
        unique_together = [
            ('datacenter', 'name'),
            ('datacenter', 'row_index', 'col_index'),
        ]

    def __str__(self):
        return f'{self.datacenter.name}/{self.name}'

    def used_u(self):
        return sum((d.height_u or 1) for d in self.devices.all())

    def to_dict(self):
        used = self.used_u()
        return {
            'id': self.id,
            'datacenterId': self.datacenter_id,
            'datacenterName': self.datacenter.name,
            'name': self.name,
            'row': self.row_index,
            'col': self.col_index,
            'totalU': self.total_u,
            'usedU': used,
            'usageRate': round(used / self.total_u * 100) if self.total_u else 0,
            'powerKw': self.power_kw,
            'status': self.status,
            'statusLabel': self.get_status_display(),
            'deviceCount': self.devices.count(),
            'description': self.description,
        }


class DevicePort(models.Model):

    STATUS_CHOICES = [
        ('up', 'Up'),
        ('down', 'Down'),
        ('admin_down', '管理关闭'),
        ('unknown', '未知'),
    ]

    device = models.ForeignKey(
        'Device', on_delete=models.CASCADE,
        related_name='ports', verbose_name='所属设备',
    )
    name = models.CharField('端口名', max_length=64)
    port_type = models.CharField('类型', max_length=32, blank=True)
    speed = models.CharField('速率', max_length=32, blank=True)
    status = models.CharField(
        '状态', max_length=16,
        choices=STATUS_CHOICES, default='unknown',
    )
    description = models.CharField('描述', max_length=128, blank=True)

    peer_device = models.ForeignKey(
        'Device', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='peer_ports', verbose_name='对端设备',
    )
    peer_device_text = models.CharField(
        '对端设备名（文本）', max_length=128, blank=True,
        help_text='用户手填或 LLDP 采集的原始对端名，允许未纳管',
    )
    peer_port = models.CharField('对端端口', max_length=64, blank=True)

    is_auto = models.BooleanField('自动采集', default=False)
    extra = models.JSONField('扩展信息', default=dict, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ops_device_port'
        unique_together = ('device', 'name')
        ordering = ['device', 'name']

    def __str__(self):
        return f'{self.device.name}/{self.name}'

    def to_dict(self):
        peer_name = self.peer_device.name if self.peer_device else (self.peer_device_text or '').strip()

        return {
            'id': self.id,
            'deviceId': self.device_id,
            'deviceName': self.device.name,
            'name': self.name,
            'portType': self.port_type,
            'speed': self.speed,
            'status': self.status,
            'statusLabel': self.get_status_display(),
            'description': self.description,
            'peerDeviceId': self.peer_device_id,
            'peerDeviceName': peer_name,
            'peerPort': self.peer_port,
            'isAuto': self.is_auto,
            'extra': self.extra or {},
        }


class Subnet(models.Model):

    cidr = models.CharField(
        '网段', max_length=64, unique=True, db_index=True,
    )
    name = models.CharField('名称', max_length=64, blank=True)
    vlan = models.CharField('VLAN', max_length=32, blank=True)
    gateway = models.CharField('网关', max_length=64, blank=True)
    location = models.CharField('位置', max_length=128, blank=True)
    description = models.TextField('备注', blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ops_subnet'
        ordering = ['cidr']

    def __str__(self):
        return f'{self.name or self.cidr} ({self.cidr})'

    def to_dict(self):
        ips = list(self.ips.all())
        total = len(ips)
        used = sum(1 for i in ips if i.status == 'used')
        free = sum(1 for i in ips if i.status == 'free')
        reserved = sum(1 for i in ips if i.status == 'reserved')
        conflict = sum(1 for i in ips if i.status == 'conflict')
        return {
            'id': self.id,
            'cidr': self.cidr,
            'name': self.name,
            'vlan': self.vlan,
            'gateway': self.gateway,
            'location': self.location,
            'description': self.description,
            'ipCount': total,
            'usedCount': used,
            'freeCount': free,
            'reservedCount': reserved,
            'conflictCount': conflict,
            'usageRate': round(used / total * 100) if total else 0,
        }


class IPRecord(models.Model):
    STATUS_CHOICES = [
        ('used', '已使用'),
        ('free', '空闲'),
        ('reserved', '保留'),
        ('conflict', '冲突'),
    ]

    subnet = models.ForeignKey(
        Subnet, on_delete=models.CASCADE,
        related_name='ips', verbose_name='所属网段',
    )
    ip = models.GenericIPAddressField('IP 地址', unique=True, db_index=True)
    status = models.CharField(
        '状态', max_length=16,
        choices=STATUS_CHOICES, default='free',
    )
    device = models.ForeignKey(
        'Device', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='ip_records', verbose_name='绑定设备',
    )
    mac = models.CharField('MAC', max_length=32, blank=True)
    hostname = models.CharField('主机名', max_length=128, blank=True)
    user = models.CharField('使用者', max_length=64, blank=True)
    description = models.CharField('备注', max_length=255, blank=True)
    last_seen = models.DateTimeField('最后发现', null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ops_ip_record'
        ordering = ['subnet', 'ip']

    def __str__(self):
        return self.ip

    def to_dict(self):
        return {
            'id': self.id,
            'subnetId': self.subnet_id,
            'subnetCidr': self.subnet.cidr,
            'ip': self.ip,
            'status': self.status,
            'statusLabel': self.get_status_display(),
            'deviceId': self.device_id,
            'deviceName': self.device.name if self.device else '',
            'mac': self.mac,
            'hostname': self.hostname,
            'user': self.user,
            'description': self.description,
            'lastSeen': _fmt_dt(self.last_seen),
        }


class IPChangeLog(models.Model):
    ACTION_CHOICES = [
        ('create', '新增'),
        ('update', '修改'),
        ('delete', '删除'),
        ('scan', '扫描更新'),
    ]

    ip_record = models.ForeignKey(
        IPRecord, on_delete=models.CASCADE,
        related_name='logs', verbose_name='IP记录',
    )
    action = models.CharField('操作', max_length=16, choices=ACTION_CHOICES)
    field = models.CharField('字段', max_length=32, blank=True)
    old_value = models.CharField('旧值', max_length=255, blank=True)
    new_value = models.CharField('新值', max_length=255, blank=True)
    note = models.CharField('说明', max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'ops_ip_change_log'
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.ip_record.ip} {self.action} {self.field}'


def _fmt_dt(dt):
    if not dt:
        return ''
    try:
        local = timezone.localtime(dt)
    except (ValueError, AttributeError):
        local = dt
    return local.strftime('%Y-%m-%d %H:%M:%S')


class OidTemplate(models.Model):
    VENDORS = [
        ('', '通用'),
        ('cisco', 'Cisco'),
        ('huawei', 'Huawei'),
        ('h3c', 'H3C'),
        ('juniper', 'Juniper'),
        ('linux', 'Linux'),
    ]

    name = models.CharField('名称', max_length=100)
    oid = models.CharField('OID', max_length=200)
    vendor = models.CharField('厂商', max_length=20, choices=VENDORS,
                              blank=True, default='')
    category = models.CharField('分类', max_length=50, blank=True, default='')
    description = models.CharField('说明', max_length=200, blank=True, default='')
    enabled = models.BooleanField('启用', default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ops_oid_template'
        ordering = ['vendor', 'category', 'name']

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'oid': self.oid,
            'vendor': self.vendor,
            'vendorLabel': self.get_vendor_display(),
            'category': self.category,
            'description': self.description,
            'enabled': self.enabled,
            'updated': _fmt_dt(self.updated_at),
        }


class BackupRecord(models.Model):
    TYPE_CHOICES = [
        ('config', '配置备份'),
        ('collect', '信息采集'),
    ]

    device = models.ForeignKey(
        Device, on_delete=models.CASCADE,
        related_name='backup_records', verbose_name='设备',
    )
    backup_type = models.CharField(
        '类型', max_length=16, choices=TYPE_CHOICES,
        default='config', db_index=True,
    )
    filename = models.CharField('文件名', max_length=200)
    filepath = models.CharField('存储路径', max_length=500)
    size = models.IntegerField('大小(字节)', default=0)
    sha256 = models.CharField('内容哈希', max_length=64, blank=True, db_index=True)
    note = models.CharField('备注', max_length=200, blank=True)

    created_at = models.DateTimeField('备份时间', auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'ops_backup_record'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['device', 'backup_type', '-created_at']),
        ]

    def __str__(self):
        return f'{self.device.name}/{self.filename}'

    def to_dict(self):
        return {
            'id': self.id,
            'deviceId': self.device_id,
            'deviceName': self.device.name,
            'deviceIp': self.device.ip_address or '',
            'type': self.backup_type,
            'typeLabel': self.get_backup_type_display(),
            'filename': self.filename,
            'size': self.size,
            'note': self.note,
            'createdAt': _fmt_dt(self.created_at),
        }


class BpfFilterTemplate(models.Model):
    group = models.CharField('分组', max_length=50, db_index=True)
    group_hint = models.CharField('分组说明', max_length=200, blank=True)
    label = models.CharField('模板名称', max_length=100)
    expr = models.CharField('BPF 表达式', max_length=500)
    desc = models.CharField('功能描述', max_length=300, blank=True)
    order = models.IntegerField('组内排序', default=0)
    enabled = models.BooleanField('启用', default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ops_bpf_filter_template'
        ordering = ['group', 'order', 'id']

    def to_dict(self):
        return {
            'id': self.id,
            'group': self.group,
            'groupHint': self.group_hint,
            'label': self.label,
            'expr': self.expr,
            'desc': self.desc,
            'order': self.order,
            'enabled': self.enabled,
            'updated': _fmt_dt(self.updated_at),
        }


class BpfScene(models.Model):
    title = models.CharField('场景标题', max_length=200)
    desc = models.CharField('场景描述', max_length=500, blank=True)
    steps = models.JSONField('步骤列表', default=list, blank=True)
    order = models.IntegerField('排序', default=0)
    enabled = models.BooleanField('启用', default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ops_bpf_scene'
        ordering = ['order', 'id']

    def to_dict(self):
        return {
            'id': self.id,
            'title': self.title,
            'desc': self.desc,
            'steps': self.steps or [],
            'order': self.order,
            'enabled': self.enabled,
            'updated': _fmt_dt(self.updated_at),
        }


class DeviceMetricsHistory(models.Model):
    device = models.ForeignKey(
        Device, on_delete=models.CASCADE,
        related_name='metrics_history', verbose_name='设备',
    )
    cpu_usage = models.FloatField('CPU使用率', null=True, blank=True)
    mem_usage = models.FloatField('内存使用率', null=True, blank=True)
    temperature = models.FloatField('温度', null=True, blank=True)
    created_at = models.DateTimeField('采集时间', auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'ops_device_metrics_history'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['created_at']),
            models.Index(fields=['device', '-created_at']),
        ]

    def __str__(self):
        return f'{self.device.name} - {_fmt_dt(self.created_at)}'


class OperationLog(models.Model):
    """操作审计日志：只记录摘要与脱敏信息，不保存命令全文与设备原始回显。"""

    CATEGORIES = [
        ('device', '设备管理'),
        ('collect', '数据采集'),
        ('backup', '备份'),
        ('config', '配置下发'),
        ('terminal', '终端'),
        ('topology', '拓扑'),
        ('system', '系统'),
        ('security', '安全'),
        ('frontend', '前端异常'),
    ]
    LEVELS = [('INFO', '信息'), ('WARNING', '警告'), ('ERROR', '错误')]
    RESULTS = [('success', '成功'), ('failure', '失败'), ('denied', '拒绝')]

    created_at = models.DateTimeField('时间', auto_now_add=True, db_index=True)
    category = models.CharField('类别', max_length=24, choices=CATEGORIES, default='system', db_index=True)
    action = models.CharField('操作', max_length=64)
    level = models.CharField('级别', max_length=16, choices=LEVELS, default='INFO', db_index=True)
    result = models.CharField('结果', max_length=16, choices=RESULTS, default='success', db_index=True)
    device = models.ForeignKey(
        Device, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='operation_logs', verbose_name='关联设备',
    )
    device_name = models.CharField('设备名快照', max_length=100, blank=True)
    device_ip = models.CharField('设备IP快照', max_length=64, blank=True)
    duration_ms = models.IntegerField('耗时(ms)', null=True, blank=True)
    detail = models.TextField('摘要', blank=True)

    class Meta:
        db_table = 'ops_operation_log'
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['created_at']),
            models.Index(fields=['category', '-created_at']),
        ]

    def __str__(self):
        return f'{_fmt_dt(self.created_at)} [{self.level}] {self.category}/{self.action}'

    def to_dict(self):
        return {
            'id': self.id,
            'time': _fmt_dt(self.created_at),
            'category': self.category,
            'categoryLabel': self.get_category_display(),
            'action': self.action,
            'level': self.level,
            'result': self.result,
            'deviceName': self.device_name,
            'deviceIp': self.device_ip,
            'durationMs': self.duration_ms,
            'detail': self.detail,
        }
