"""Componentes del Kron Design System para las plantillas de Django.

El marcado vive en `templates/components/`; aquí sólo están las piezas que
necesitan lógica. Ninguna acepta HTML sin escapar.
"""

import json
from functools import lru_cache
from pathlib import Path

from django import template
from django.contrib.staticfiles import finders
from django.contrib.staticfiles.storage import staticfiles_storage
from django.utils.html import format_html
from django.utils.safestring import mark_safe


register = template.Library()
_SPRITE = "vendor/lucide/sprite.svg"
_ICON_SIZES = {"": "", "sm": " icon--sm", "lg": " icon--lg"}
TONES = {
    "info": "info", "success": "circle-check", "warning": "triangle-alert", "danger": "circle-alert",
    "error": "circle-alert",
}


@lru_cache(maxsize=1)
def _sprite():
    # En desarrollo lo resuelve el finder; en el bundle sólo existe STATIC_ROOT.
    path = finders.find(_SPRITE) or staticfiles_storage.path(_SPRITE)
    return Path(path).read_text(encoding="utf-8")


@register.simple_tag
def icon_sprite():
    """Sprite de Lucide incrustado una vez por página, sin peticiones externas."""
    return mark_safe(_sprite())  # Archivo propio, con hash verificado en el manifiesto.


@register.simple_tag
def icon(name, size="", label=""):
    """Icono de Lucide. Es decorativo salvo que reciba `label`."""
    if label:
        return format_html(
            '<svg class="icon{}" role="img" aria-label="{}"><use href="#i-{}"></use></svg>', _ICON_SIZES[size], label, name,
        )
    return format_html('<svg class="icon{}" aria-hidden="true"><use href="#i-{}"></use></svg>', _ICON_SIZES[size], name)


@register.filter
def tone_icon(tone):
    """Icono que acompaña a cada tono, para no comunicar sólo con color."""
    return TONES.get(tone, "info")


@register.filter
def message_tone(message):
    """Tono visual de un mensaje de `django.contrib.messages`."""
    return message.level_tag if message.level_tag in TONES else "info"


@register.filter
def pretty_json(value):
    """Argumentos de herramienta como JSON legible en lugar del `repr` de Python."""
    return json.dumps(value, ensure_ascii=False, indent=2, default=str)
