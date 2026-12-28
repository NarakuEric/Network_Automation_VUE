"""network_automation URL 配置：仅提供本机内嵌 API 服务（纯 Electron 桌面端）。"""
from django.conf import settings
from django.conf.urls.static import static
from django.http import JsonResponse
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from app_network_automation import viewsets as vs


def health(request):
    return JsonResponse({'ok': True, 'service': 'network_automation', 'mode': 'desktop-embedded'})


router = DefaultRouter()
router.register('devices', vs.DeviceViewSet)
router.register('commands', vs.CommandTemplateViewSet)
router.register('events', vs.CollectEventViewSet)
router.register('datacenters', vs.DataCenterViewSet)
router.register('racks', vs.RackViewSet)
router.register('ports', vs.DevicePortViewSet)
router.register('subnets', vs.SubnetViewSet)
router.register('ips', vs.IPRecordViewSet)
router.register('oids', vs.OidTemplateViewSet)
router.register('backups', vs.BackupRecordViewSet, basename='backuprecord')
router.register('bpf/templates', vs.BpfFilterTemplateViewSet)
router.register('bpf/scenes', vs.BpfSceneViewSet)

urlpatterns = [
    path('api/health/', health),
    path('api/v1/', include(router.urls)),
    path('', include('app_network_automation.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
