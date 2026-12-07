import json
from urllib.parse import parse_qs
from django.utils import timezone
from channels.generic.websocket import AsyncWebsocketConsumer
from channels.db import database_sync_to_async
from .models import RaspberryNode, DeviceCommand, SensorReading, IoTDevice
from .automation import evaluate_hall_automation, handle_person_exit


class RaspberryNodeConsumer(AsyncWebsocketConsumer):
    """
    WebSocket Consumer 2 chiều dành riêng cho các mạch Raspberry Pi gắn tại mỗi phòng họp:
    Đường dẫn: ws://<domain>/ws/iot/node/?key=<api_key>
    - Nhận từ Raspberry: telemetry (DHT nhiệt độ/độ ẩm), door_exit (nút bấm/cảm biến ra), ack (xác nhận lệnh)
    - Gửi xuống Raspberry: command (bật/tắt 2-3 đèn, điều tốc quạt DC PWM, quay servo mở cửa)
    """
    async def connect(self):
        query_string = self.scope.get('query_string', b'').decode('utf-8')
        params = parse_qs(query_string)
        api_key = params.get('key', [''])[0]

        if not api_key:
            # Kiểm tra header X-Node-Key
            headers = dict(self.scope.get('headers', []))
            api_key = headers.get(b'x-node-key', b'').decode('utf-8')

        self.node_info = await self._authenticate_node(api_key)
        if not self.node_info:
            await self.close(code=4001)
            return

        self.hall_id = self.node_info['hall_id']
        self.node_group = f"iot_node_{self.hall_id}"
        self.ui_group = f"iot_hall_ui_{self.hall_id}"

        await self.channel_layer.group_add(self.node_group, self.channel_name)
        await self.accept()

        await self.send(text_data=json.dumps({
            'type': 'NODE_CONNECTED',
            'hall_id': self.hall_id,
            'hall_name': self.node_info['hall_name'],
            'node_name': self.node_info['node_name'],
            'message': 'Kết nối Raspberry Pi IoT Node thành công!'
        }))

        # Thông báo lên giao diện Dashboard IoT rằng Node đang Online
        await self.channel_layer.group_send(
            self.ui_group,
            {
                'type': 'broadcast_notification',
                'data': {
                    'type': 'NODE_STATUS',
                    'hall_id': self.hall_id,
                    'is_online': True,
                    'timestamp': timezone.localtime(timezone.now()).strftime('%H:%M:%S')
                }
            }
        )

    async def disconnect(self, close_code):
        if hasattr(self, 'node_info') and self.node_info:
            await self._set_node_offline(self.node_info['node_id'])
            await self.channel_layer.group_discard(self.node_group, self.channel_name)
            await self.channel_layer.group_send(
                self.ui_group,
                {
                    'type': 'broadcast_notification',
                    'data': {
                        'type': 'NODE_STATUS',
                        'hall_id': self.hall_id,
                        'is_online': False,
                        'timestamp': timezone.localtime(timezone.now()).strftime('%H:%M:%S')
                    }
                }
            )

    async def receive(self, text_data):
        try:
            data = json.loads(text_data)
            msg_type = data.get('type')

            if msg_type == 'telemetry':
                res = await self._handle_telemetry(data)
                await self.channel_layer.group_send(
                    self.ui_group,
                    {
                        'type': 'broadcast_notification',
                        'data': {
                            'type': 'TELEMETRY_UPDATE',
                            'hall_id': self.hall_id,
                            'temperature': res['temperature'],
                            'humidity': res['humidity'],
                            'occupancy': res['occupancy'],
                            'timestamp': res['timestamp'],
                        }
                    }
                )
            elif msg_type == 'door_exit':
                new_occ = await self._handle_door_exit(data)
                await self.send(text_data=json.dumps({
                    'type': 'DOOR_EXIT_PROCESSED',
                    'occupancy': new_occ
                }))
            elif msg_type == 'ack':
                await self._handle_ack(data)
        except Exception as exc:
            await self.send(text_data=json.dumps({'type': 'ERROR', 'detail': str(exc)}))

    async def broadcast_notification(self, event):
        await self.send(text_data=json.dumps(event['data']))

    @database_sync_to_async
    def _authenticate_node(self, api_key):
        if not api_key:
            return None
        node = RaspberryNode.objects.select_related('hall').filter(api_key=api_key).first()
        if not node:
            return None
        node.is_online = True
        node.last_seen = timezone.now()
        node.save(update_fields=['is_online', 'last_seen'])
        return {
            'node_id': node.id,
            'node_name': node.name,
            'hall_id': node.hall.id,
            'hall_name': node.hall.name,
        }

    @database_sync_to_async
    def _set_node_offline(self, node_id):
        RaspberryNode.objects.filter(id=node_id).update(is_online=False, last_seen=timezone.now())

    @database_sync_to_async
    def _handle_telemetry(self, data):
        from apps.halls.models import Hall
        hall = Hall.objects.get(id=self.hall_id)
        temp = float(data.get('temperature', 26.5))
        hum = float(data.get('humidity', 60.0))
        dist = data.get('distance_cm')

        reading = SensorReading.objects.create(
            hall=hall,
            temperature=temp,
            humidity=hum,
            occupancy=hall.occupancy,
            distance_cm=float(dist) if dist is not None else None
        )

        # Cập nhật state cảm biến DHT
        IoTDevice.objects.filter(hall=hall, code='dht_sensor').update(
            state={'temperature': temp, 'humidity': hum}
        )

        # Chạy Automation Engine theo nhiệt độ mới
        evaluate_hall_automation(hall, current_temp=temp)

        return {
            'temperature': temp,
            'humidity': hum,
            'occupancy': hall.occupancy,
            'timestamp': timezone.localtime(reading.created_at).strftime('%H:%M:%S'),
        }

    @database_sync_to_async
    def _handle_door_exit(self, data):
        from apps.halls.models import Hall
        hall = Hall.objects.get(id=self.hall_id)
        return handle_person_exit(hall, source=data.get('source', 'DOOR_EXIT'))

    @database_sync_to_async
    def _handle_ack(self, data):
        cmd_id = data.get('command_id')
        ok = data.get('ok', True)
        if cmd_id:
            cmd = DeviceCommand.objects.filter(id=cmd_id).first()
            if cmd:
                cmd.status = 'ACKED' if ok else 'FAILED'
                cmd.acked_at = timezone.now()
                cmd.save(update_fields=['status', 'acked_at'])


class HallDashboardConsumer(AsyncWebsocketConsumer):
    """
    WebSocket Consumer cho trình duyệt đang mở trang Dashboard IoT của một phòng họp:
    Đường dẫn: ws://<domain>/ws/iot/hall/<hall_id>/
    """
    async def connect(self):
        self.hall_id = self.scope['url_route']['kwargs']['hall_id']
        self.group_name = f"iot_hall_ui_{self.hall_id}"
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def receive(self, text_data):
        try:
            data = json.loads(text_data)
            if data.get('type') == 'PING':
                await self.send(text_data=json.dumps({'type': 'PONG'}))
        except Exception:
            pass

    async def broadcast_notification(self, event):
        await self.send(text_data=json.dumps(event['data']))
