from django.http import JsonResponse
import psutil

def health_check(request):
    """Basic health check endpoint returning system metrics"""
    return JsonResponse({
        'status': 'ok',
        'service': 'Blandskron AI Web',
        'metrics': {
            'cpu_percent': psutil.cpu_percent(),
            'ram_percent': psutil.virtual_memory().percent,
        }
    })
