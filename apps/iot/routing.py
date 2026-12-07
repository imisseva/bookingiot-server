from django.urls import re_path
from . import consumers

websocket_urlpatterns = [
    re_path(r'^ws/iot/node/$', consumers.RaspberryNodeConsumer.as_asgi()),
    re_path(r'^ws/iot/hall/(?P<hall_id>\d+)/$', consumers.HallDashboardConsumer.as_asgi()),
]
