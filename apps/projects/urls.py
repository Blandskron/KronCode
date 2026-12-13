from django.urls import path
from . import views

urlpatterns = [
    path('', views.project_list, name='project_list'),
    path('<int:pk>/', views.project_detail, name='project_detail'),
    path('<int:pk>/layout/', views.project_layout, name='project_layout'),
    path('<int:pk>/privacy/', views.project_privacy, name='project_privacy'),
    path('<int:pk>/delete/', views.project_delete, name='project_delete'),
]
