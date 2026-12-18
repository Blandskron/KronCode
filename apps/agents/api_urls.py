from django.urls import path

from . import views

urlpatterns = [
    path('sessions/<int:pk>/cancel/', views.api_session_cancel, name='api_session_cancel'),
]
