from django.urls import path

from . import api

urlpatterns = [
    path('sessions/', api.create, name='api_session_create'),
    path('sessions/<int:pk>/', api.detail, name='api_session_detail'),
    path('sessions/<int:pk>/approve/', api.approve, name='api_session_approve'),
    path('sessions/<int:pk>/reject/', api.reject, name='api_session_reject'),
    path('sessions/<int:pk>/cancel/', api.cancel, name='api_session_cancel'),
    path('sessions/<int:pk>/resume/', api.resume, name='api_session_resume'),
    path('sessions/<int:pk>/extend/', api.extend, name='api_session_extend'),
    path('sessions/<int:pk>/rollback/', api.rollback, name='api_session_rollback'),
    path('sessions/<int:pk>/plan/', api.plan, name='api_session_plan'),
    path('sessions/<int:pk>/plan/execute/', api.execute_plan, name='api_session_execute_plan'),
    path('sessions/<int:pk>/steps/<int:step_id>/change/', api.change, name='api_step_change'),
]
