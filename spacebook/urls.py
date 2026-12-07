from django.contrib import admin
from django.urls import path, include
from django.shortcuts import redirect
from django.conf import settings
from django.conf.urls.static import static


def root_redirect(request):
    if request.user.is_authenticated:
        if request.user.role == 'Admin':
            return redirect('admin_dashboard')
        return redirect('halls_list')
    return redirect('login')


urlpatterns = [
    path('django-admin/', admin.site.urls),
    path('', root_redirect, name='root'),
    path('', include('apps.accounts.urls')),
    path('', include('apps.bookings.urls')),
    path('', include('apps.halls.urls')),
    path('', include('apps.equipments.urls')),
    path('', include('apps.notifications.urls')),
    path('', include('apps.iot.urls')),
    path('', include('apps.ai_agent.urls')),
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
