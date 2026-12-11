from django.urls import path
from . import desktop_auth, views

urlpatterns = [
    path('login/', views.LoginView.as_view(), name='login'),
    path('desktop-handshake/', desktop_auth.desktop_handshake, name='desktop_handshake'),
    path('logout/', views.LogoutView.as_view(), name='logout'),
    path('register/', views.register, name='register'),
    path('profile/', views.profile, name='profile'),
    path('settings/', views.account_settings, name='account_settings'),
    path('settings/theme/', views.save_theme, name='save_theme'),
    path('settings/password/', views.PasswordChangeView.as_view(), name='password_change'),
]
