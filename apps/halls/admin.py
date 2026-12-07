from django.contrib import admin
from .models import Hall

@admin.register(Hall)
class HallAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'capacity', 'location', 'status')
    list_filter = ('status',)
    search_fields = ('name', 'location')
    fields = ('name', 'capacity', 'location', 'description', 'status', 'image', 'auto_mode')
