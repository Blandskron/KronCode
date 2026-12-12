from django.urls import path
from .views import design_catalog, health_check, ping

urlpatterns = [
    path('ping/', ping, name='ping'),
    path('health/', health_check, name='health_check'),
    path('design-system/', design_catalog, name='design_catalog'),
]
