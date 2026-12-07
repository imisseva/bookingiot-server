import json
from channels.generic.websocket import AsyncWebsocketConsumer

class NotificationConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        user = self.scope.get('user')
        self.groups_joined = ['global_notifications']

        # Tham gia group thông báo toàn hệ thống
        await self.channel_layer.group_add('global_notifications', self.channel_name)

        if user and user.is_authenticated:
            # Tham gia group thông báo cá nhân theo user id
            user_group = f"user_{user.id}"
            self.groups_joined.append(user_group)
            await self.channel_layer.group_add(user_group, self.channel_name)

            # Nếu là Admin, tham gia group thông báo của Ban Quản Trị
            if getattr(user, 'role', '') == 'Admin':
                self.groups_joined.append('admin_notifications')
                await self.channel_layer.group_add('admin_notifications', self.channel_name)

        await self.accept()

        # Gửi lời chào kết nối thành công
        await self.send(text_data=json.dumps({
            'type': 'CONNECTED',
            'message': 'Đã kết nối thành công kênh thông báo thời gian thực WebSocket (SpaceBook Realtime Notification).'
        }))

    async def disconnect(self, close_code):
        for group in getattr(self, 'groups_joined', []):
            await self.channel_layer.group_discard(group, self.channel_name)

    async def receive(self, text_data):
        # Có thể nhận ping/pong từ client
        try:
            data = json.loads(text_data)
            if data.get('type') == 'PING':
                await self.send(text_data=json.dumps({'type': 'PONG'}))
        except Exception:
            pass

    async def broadcast_notification(self, event):
        # Đẩy dữ liệu thông báo xuống client
        await self.send(text_data=json.dumps(event['data']))
