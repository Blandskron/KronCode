from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import render
from django.views.decorators.cache import never_cache

from .models import AuditEvent
from .utils import redact_secrets


ACTION_LABELS = {
    "login": "Inicio de sesión",
    "logout": "Cierre de sesión",
    "agent_action": "Herramienta del agente",
    "permission": "Permiso de herramienta",
    "inference": "Envío a un modelo",
    "system": "Evento del sistema",
}


class AuditFilterForm(forms.Form):
    action = forms.ChoiceField(required=False, label="Acción", choices=[("", "Todas"), *ACTION_LABELS.items()])
    user = forms.ModelChoiceField(
        required=False, label="Usuario", empty_label="Todos", queryset=get_user_model().objects.none(),
    )
    start = forms.DateField(
        required=False, label="Desde", widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )
    end = forms.DateField(
        required=False, label="Hasta", widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )

    def __init__(self, *args, can_filter_user=False, **kwargs):
        super().__init__(*args, **kwargs)
        if can_filter_user:
            self.fields["user"].queryset = get_user_model().objects.order_by("username")
        else:
            del self.fields["user"]

    def clean(self):
        filters = super().clean()
        start, end = filters.get("start"), filters.get("end")
        if start and end and start > end:
            self.add_error("end", "La fecha final debe ser igual o posterior a la inicial.")
        return filters


@login_required
@never_cache
def audit_list(request):
    can_filter_user = request.user.is_superuser
    events = AuditEvent.objects.select_related("user").order_by("-created_at", "-pk")
    if not can_filter_user:
        events = events.filter(user=request.user)

    form = AuditFilterForm(request.GET, can_filter_user=can_filter_user)
    if form.is_valid():
        filters = form.cleaned_data
        if filters["action"]:
            events = events.filter(action=filters["action"])
        if filters.get("user"):
            events = events.filter(user=filters["user"])
        if filters["start"]:
            events = events.filter(created_at__date__gte=filters["start"])
        if filters["end"]:
            events = events.filter(created_at__date__lte=filters["end"])
    else:
        events = events.none()

    page = Paginator(events, 25).get_page(request.GET.get("page"))
    for event in page:
        event.description = redact_secrets(event.description)
        event.action_label = ACTION_LABELS.get(event.action, event.get_action_display())
    query = request.GET.copy()
    query.pop("page", None)
    return render(request, "audit/list.html", {
        "filter_form": form, "events_page": page, "filters_query": query.urlencode(),
    })
