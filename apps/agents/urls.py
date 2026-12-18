from django.urls import path
from . import views

urlpatterns = [
    path('', views.session_list, name='session_list'),
    path('new/', views.session_create, name='session_create'),
    path('<int:pk>/', views.session_detail, name='session_detail'),
    path('<int:pk>/approve/', views.session_approve, name='session_approve'),
    path('<int:pk>/reject/', views.session_reject, name='session_reject'),
    path('<int:pk>/resume/', views.session_resume, name='session_resume'),
    path('<int:pk>/events/', views.session_events, name='session_events'),
    path('<int:pk>/cancel/', views.session_cancel, name='session_cancel'),
    path('<int:pk>/extend/', views.session_extend, name='session_extend'),
    path('<int:pk>/rollback/', views.session_rollback, name='session_rollback'),
]
