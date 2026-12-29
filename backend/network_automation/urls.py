"""network_automation URL 配置：仅提供本机内嵌 API 服务（纯 Electron 桌面端）。"""
from django.http import JsonResponse
from django.urls import include, path


def health(request):
    return JsonResponse({'ok': True, 'service': 'network_automation', 'mode': 'desktop-embedded'})


urlpatterns = [
    path('api/health/', health),
    path('', include('app_network_automation.urls')),
]
