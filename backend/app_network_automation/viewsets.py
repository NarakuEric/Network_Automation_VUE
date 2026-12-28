"""DRF ViewSet 层：提供统一 REST 资源接口 /api/v1/。"""
from rest_framework import viewsets, filters
from .models import (
    Device, CommandTemplate, CollectEvent, DataCenter, Rack, DevicePort,
    Subnet, IPRecord, OidTemplate, BackupRecord, BpfFilterTemplate, BpfScene,
)
from . import serializers as s


class DeviceViewSet(viewsets.ModelViewSet):
    queryset = Device.objects.all().order_by('id')
    serializer_class = s.DeviceSerializer
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ('name', 'ip_address', 'vendor', 'asset_code')
    ordering_fields = ('id', 'name', 'ip_address', 'created_at')


class CommandTemplateViewSet(viewsets.ModelViewSet):
    queryset = CommandTemplate.objects.all()
    serializer_class = s.CommandTemplateSerializer
    filter_backends = [filters.SearchFilter]
    search_fields = ('name', 'command', 'vendor', 'category')


class CollectEventViewSet(viewsets.ModelViewSet):
    queryset = CollectEvent.objects.all()
    serializer_class = s.CollectEventSerializer


class DataCenterViewSet(viewsets.ModelViewSet):
    queryset = DataCenter.objects.all()
    serializer_class = s.DataCenterSerializer


class RackViewSet(viewsets.ModelViewSet):
    queryset = Rack.objects.all()
    serializer_class = s.RackSerializer


class DevicePortViewSet(viewsets.ModelViewSet):
    queryset = DevicePort.objects.all()
    serializer_class = s.DevicePortSerializer
    filter_backends = [filters.SearchFilter]
    search_fields = ('name', 'peer_device_text', 'description')


class SubnetViewSet(viewsets.ModelViewSet):
    queryset = Subnet.objects.all()
    serializer_class = s.SubnetSerializer


class IPRecordViewSet(viewsets.ModelViewSet):
    queryset = IPRecord.objects.all()
    serializer_class = s.IPRecordSerializer
    filter_backends = [filters.SearchFilter]
    search_fields = ('ip', 'hostname', 'mac', 'user')


class OidTemplateViewSet(viewsets.ModelViewSet):
    queryset = OidTemplate.objects.all()
    serializer_class = s.OidTemplateSerializer


class BackupRecordViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = BackupRecord.objects.all()
    serializer_class = s.BackupRecordSerializer


class BpfFilterTemplateViewSet(viewsets.ModelViewSet):
    queryset = BpfFilterTemplate.objects.all()
    serializer_class = s.BpfFilterTemplateSerializer
    filter_backends = [filters.SearchFilter]
    search_fields = ('label', 'expr', 'group', 'desc')


class BpfSceneViewSet(viewsets.ModelViewSet):
    queryset = BpfScene.objects.all()
    serializer_class = s.BpfSceneSerializer
