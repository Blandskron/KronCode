from django.urls import path
from .views import health_check, ping

urlpatterns = [
    path('ping/', ping, name='ping'),
    path('health/', health_check, name='health_check'),
]
