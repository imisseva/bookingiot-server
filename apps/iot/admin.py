from django.contrib import admin
from .models import RaspberryNode, IoTDevice, DeviceCommand, SensorReading, AutomationConfig, AccessEvent


@admin.register(RaspberryNode)
class RaspberryNodeAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'hall', 'api_key', 'is_online', 'last_seen', 'ip_address')
    list_filter = ('is_online',)
    search_fields = ('name', 'hall__name', 'api_key')


@admin.register(IoTDevice)
class IoTDeviceAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'code', 'hall', 'device_type', 'state', 'is_online')
    list_filter = ('device_type', 'hall', 'is_online')
    search_fields = ('name', 'code')


@admin.register(DeviceCommand)
class DeviceCommandAdmin(admin.ModelAdmin):
    list_display = ('id', 'device', 'action', 'source', 'issued_by', 'status', 'created_at', 'acked_at')
    list_filter = ('status', 'source', 'action')


@admin.register(SensorReading)
class SensorReadingAdmin(admin.ModelAdmin):
    list_display = ('id', 'hall', 'temperature', 'humidity', 'occupancy', 'created_at')
    list_filter = ('hall',)


@admin.register(AutomationConfig)
class AutomationConfigAdmin(admin.ModelAdmin):
    list_display = ('id', 'hall', 'empty_timeout_minutes', 'temp_threshold', 'temp_step_percent')


@admin.register(AccessEvent)
class AccessEventAdmin(admin.ModelAdmin):
    list_display = ('id', 'hall', 'booking', 'matched_user', 'similarity', 'result', 'approved_by', 'created_at')
    list_filter = ('result', 'hall')
