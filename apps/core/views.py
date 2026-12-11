from django.http import JsonResponse
from django.views.decorators.http import require_safe
from django.views.decorators.cache import never_cache
import psutil


@require_safe
def ping(request):
    return JsonResponse({"status": "ok"})


@require_safe
@never_cache
def health_check(request):
    if not request.user.is_authenticated:
        return JsonResponse({"detail": "Se requiere iniciar sesión."}, status=401)
    return JsonResponse({
        'status': 'ok',
        'service': 'Blandskron AI Web',
        'metrics': {
            'cpu_percent': psutil.cpu_percent(),
            'ram_percent': psutil.virtual_memory().percent,
        }
    })
