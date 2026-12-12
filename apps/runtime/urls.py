from django.urls import path, re_path

from . import views

urlpatterns = [
    path('downloads/', views.download_list, name='download_list'),
    path('downloads/events/', views.download_events, name='download_events'),
    re_path(r'^downloads/(?P<task_id>\d{1,18})/(?P<action>pause|resume|cancel)/$', views.download_action,
            name='download_action'),
]
