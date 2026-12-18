from django.urls import path

from . import editor_api

urlpatterns = [
    path('tree/', editor_api.tree, name='fs_tree'),
    path('paths/', editor_api.paths, name='fs_paths'),
    path('file/', editor_api.file, name='fs_file'),
    path('create/', editor_api.create, name='fs_create'),
    path('rename/', editor_api.rename, name='fs_rename'),
    path('delete/', editor_api.delete, name='fs_delete'),
    path('search/', editor_api.search, name='fs_search'),
    path('replace/', editor_api.replace, name='fs_replace'),
    path('context/suggest/', editor_api.context_suggest, name='fs_context_suggest'),
    path('context/preview/', editor_api.context_preview, name='fs_context_preview'),
]
