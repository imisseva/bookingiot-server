from django.urls import path
from . import views

urlpatterns = [
    path('api/agent/health/', views.health, name='ai_agent_health'),
    path('api/agent/chat/', views.chat, name='ai_agent_chat'),
]
