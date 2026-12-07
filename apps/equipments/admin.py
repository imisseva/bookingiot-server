from django.contrib import admin
from .models import Equipment

@admin.register(Equipment)
class EquipmentAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'type', 'status', 'hall')
    list_filter = ('type', 'status', 'hall')
    search_fields = ('name',)
