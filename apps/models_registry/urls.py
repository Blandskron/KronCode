from django.urls import path, re_path

from . import views

# El prefijo `model_` marca la sección en la barra lateral.
urlpatterns = [
    path("", views.model_list, name="model_list"),
    path("scan/", views.scan, name="model_scan"),
    path("link/", views.link, name="model_link"),
    path("release/", views.release, name="model_release"),
    path("<int:pk>/", views.detail, name="model_detail"),
    path("<int:pk>/load/", views.load, name="model_load"),
    path("<int:pk>/measure/", views.measure, name="model_measure"),
    path("<int:pk>/remove/", views.remove, name="model_remove"),
    path("explore/", views.explore, name="model_explore"),
    path("explore/download/", views.download, name="model_download"),
    path("explore/key/", views.hub_key, name="model_hub_key"),
    re_path(r"^downloads/(?P<task_id>\d{1,18})/(?P<action>pause|resume|cancel)/$", views.download_action,
            name="model_download_action"),
    path("tasks/", views.roles, name="model_roles"),
    path("providers/", views.provider_list, name="model_providers"),
    path("providers/new/", views.provider_edit, name="model_provider_new"),
    path("providers/<int:pk>/", views.provider_edit, name="model_provider"),
    path("providers/<int:pk>/check/", views.provider_check, name="model_provider_check"),
    path("providers/<int:pk>/forget-key/", views.provider_forget_key, name="model_provider_forget_key"),
    path("providers/<int:pk>/remove/", views.provider_remove, name="model_provider_remove"),
]
