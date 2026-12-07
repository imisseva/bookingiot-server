from django.contrib import admin
from .models import Account, FaceProfile


@admin.register(Account)
class AccountAdmin(admin.ModelAdmin):
    list_display = ('id', 'username', 'fullname', 'email', 'role', 'face_enrolled', 'is_staff')
    list_filter = ('role', 'face_enrolled', 'is_staff')
    search_fields = ('username', 'fullname', 'email')


@admin.register(FaceProfile)
class FaceProfileAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'samples_count', 'model_name', 'updated_at')
    search_fields = ('user__username', 'user__fullname')
