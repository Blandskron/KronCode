from django.urls import path
from . import views

urlpatterns = [
    path('', views.chat_list, name='chat_list'),
    path('new/', views.create_thread, name='create_thread'),
    path('models/', views.chat_models, name='chat_models'),
    path('<int:thread_id>/', views.chat_room, name='chat_room'),
    path('<int:thread_id>/delete/', views.delete_thread, name='delete_thread'),
    path('<int:thread_id>/settings/', views.edit_thread, name='edit_thread'),
    path('<int:thread_id>/messages/delete/', views.delete_message, name='delete_message'),
    path('<int:thread_id>/stream/', views.chat_stream, name='chat_stream'),
    path('<int:thread_id>/cancel/<uuid:request_id>/', views.cancel_reply, name='cancel_reply'),
]
