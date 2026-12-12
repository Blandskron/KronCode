from django.urls import path
from .views import design_catalog, hardware_profile, health_check, ping

urlpatterns = [
    path('ping/', ping, name='ping'),
    path('health/', health_check, name='health_check'),
    path('hardware/', hardware_profile, name='hardware_profile'),
    path('design-system/', design_catalog, name='design_catalog'),
]
