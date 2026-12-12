from django import forms
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_safe
from django.views.decorators.cache import never_cache
import psutil

from apps.inference.gateway import InferenceGateway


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
        'service': 'KronCode',
        'metrics': {
            'cpu_percent': psutil.cpu_percent(),
            'ram_percent': psutil.virtual_memory().percent,
        },
        'inference': InferenceGateway(request.user).describe(),
    })


class _SampleForm(forms.Form):
    """Estados de un campo para el catálogo; no guarda nada."""

    name = forms.CharField(label="Nombre", help_text="La ayuda explica el formato esperado.")
    kind = forms.ChoiceField(label="Opción", choices=[("a", "Primera"), ("b", "Segunda")])
    path = forms.CharField(label="Campo con error")


@login_required
@require_safe
def design_catalog(request):
    if not settings.DESIGN_CATALOG:
        raise Http404
    return render(request, "design_system/catalog.html", {
        "form": _SampleForm({"name": "kron-demo", "kind": "a", "path": ""}),
        "tones": [("info", "Información"), ("success", "Correcto"), ("warning", "Advertencia"), ("danger", "Error")],
    })
