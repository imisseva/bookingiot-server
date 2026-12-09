from django.urls import path
from . import views
from . import api_views

urlpatterns = [
    path('bookings/availability/', views.booking_availability, name='booking_availability'),
    path('bookings/<int:booking_id>/reschedule/', views.booking_create, name='booking_reschedule'),
    path('api/mobile/data/', api_views.mobile_data_view, name='api_mobile_data'),
    path('dashboard/', views.dashboard_view, name='dashboard'),
    path('calendar/', views.calendar_view, name='calendar_view'),
    path('my-bookings/', views.my_bookings_view, name='my_bookings'),
    path('invitations/', views.invitations_view, name='invitations_list'),
    path('admin/dashboard/', views.admin_dashboard_view, name='admin_dashboard'),
    path('bookings/create/', views.booking_create, name='booking_create'),
    path('bookings/', views.booking_create, name='booking_store'),
    path('bookings/<int:booking_id>/manage/', views.booking_manage_view, name='booking_manage'),
    path('bookings/<int:booking_id>/cancel/', views.booking_cancel_view, name='booking_cancel'),
    path('bookings/<int:booking_id>/participants/add/', views.booking_add_participants, name='booking_add_participants'),
    path('bookings/<int:booking_id>/participants/<int:participant_id>/remove/', views.booking_remove_participant, name='booking_remove_participant'),
    path('bookings/invite/<str:token>/', views.meeting_invite_respond_view, name='meeting_invite_respond'),
    path('admin/bookings/', views.admin_booking_list, name='admin_bookings_list'),
    path('admin/bookings/<int:booking_id>/', views.admin_booking_update_status, name='admin_booking_update_status'),
]
