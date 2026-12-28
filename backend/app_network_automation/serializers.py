"""DRF 序列化层：供 /api/v1/ 资源化接口使用。"""
from rest_framework import serializers
from .models import (
    Device, CommandTemplate, CollectEvent, DataCenter, Rack, DevicePort,
    Subnet, IPRecord, OidTemplate, BackupRecord, BpfFilterTemplate, BpfScene,
)


class DeviceSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, required=False, allow_blank=True)
    status = serializers.SerializerMethodField()

    class Meta:
        model = Device
        exclude = ('password_enc',)
        read_only_fields = ('created_at', 'updated_at', 'monitor_updated')

    def get_status(self, obj):
        from .views.common import _compute_device_status
        return _compute_device_status(obj)[0]

    def create(self, validated_data):
        pwd = validated_data.pop('password', None)
        obj = super().create(validated_data)
        if pwd is not None:
            obj.password = pwd
            obj.save(update_fields=['password_enc'])
        return obj

    def update(self, instance, validated_data):
        pwd = validated_data.pop('password', None)
        obj = super().update(instance, validated_data)
        if pwd is not None:
            obj.password = pwd
            obj.save(update_fields=['password_enc'])
        return obj


class CommandTemplateSerializer(serializers.ModelSerializer):
    class Meta:
        model = CommandTemplate
        fields = '__all__'
        read_only_fields = ('created_at', 'updated_at')


class CollectEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = CollectEvent
        fields = '__all__'
        read_only_fields = ('created_at', 'updated_at')


class DataCenterSerializer(serializers.ModelSerializer):
    rack_count = serializers.SerializerMethodField()
    device_count = serializers.SerializerMethodField()

    class Meta:
        model = DataCenter
        fields = '__all__'
        read_only_fields = ('created_at', 'updated_at')

    def get_rack_count(self, obj):
        return obj.racks.count()

    def get_device_count(self, obj):
        return sum(r.devices.count() for r in obj.racks.all())


class RackSerializer(serializers.ModelSerializer):
    used_u = serializers.SerializerMethodField()

    class Meta:
        model = Rack
        fields = '__all__'
        read_only_fields = ('created_at',)

    def get_used_u(self, obj):
        return obj.used_u()


class DevicePortSerializer(serializers.ModelSerializer):
    class Meta:
        model = DevicePort
        fields = '__all__'
        read_only_fields = ('created_at', 'updated_at')


class SubnetSerializer(serializers.ModelSerializer):
    ip_count = serializers.SerializerMethodField()

    class Meta:
        model = Subnet
        fields = '__all__'
        read_only_fields = ('created_at', 'updated_at')

    def get_ip_count(self, obj):
        return obj.ips.count()


class IPRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = IPRecord
        fields = '__all__'
        read_only_fields = ('created_at', 'updated_at', 'last_seen')


class OidTemplateSerializer(serializers.ModelSerializer):
    class Meta:
        model = OidTemplate
        fields = '__all__'
        read_only_fields = ('created_at', 'updated_at')


class BackupRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = BackupRecord
        fields = '__all__'
        read_only_fields = ('created_at',)


class BpfFilterTemplateSerializer(serializers.ModelSerializer):
    class Meta:
        model = BpfFilterTemplate
        fields = '__all__'
        read_only_fields = ('created_at', 'updated_at')


class BpfSceneSerializer(serializers.ModelSerializer):
    class Meta:
        model = BpfScene
        fields = '__all__'
        read_only_fields = ('created_at', 'updated_at')
