from django.urls import path
from . import views

urlpatterns = [
    path('api/agent/health/', views.health, name='ai_agent_health'),
    path('api/agent/chat/', views.chat, name='ai_agent_chat'),
    path('api/agent/stt/', views.stt, name='ai_agent_stt'),
    path('api/agent/tts/', views.tts, name='ai_agent_tts'),
    path('api/agent/device/chat/', views.device_chat, name='ai_agent_device_chat'),
    path('api/agent/device/voice/', views.device_voice, name='ai_agent_device_voice'),
]
