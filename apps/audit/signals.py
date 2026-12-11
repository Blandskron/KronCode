from ipaddress import ip_address

from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.dispatch import receiver

from .models import AuditEvent


def _record_session_event(request, user, action, description):
    if user is None:
        return
    address = request.META.get("REMOTE_ADDR", "") if request is not None else ""
    try:
        source_ip = str(ip_address(address))
    except ValueError:
        source_ip = None
    AuditEvent.objects.create(user=user, action=action, description=description, ip_address=source_ip)


@receiver(user_logged_in, dispatch_uid="audit.record_login")
def record_login(sender, request, user, **kwargs):
    _record_session_event(request, user, "login", "Inicio de sesión.")


@receiver(user_logged_out, dispatch_uid="audit.record_logout")
def record_logout(sender, request, user, **kwargs):
    _record_session_event(request, user, "logout", "Cierre de sesión.")
