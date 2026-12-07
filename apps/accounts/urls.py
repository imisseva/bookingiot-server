from django.urls import path
from . import views

urlpatterns = [
    path('login/', views.login_view, name='login'),
    path('register/', views.register_view, name='register'),
    path('accounts/login/', views.login_view, name='accounts_login'),
    path('accounts/register/', views.register_view, name='accounts_register'),
    path('accounts/logout/', views.logout_view, name='accounts_logout'),
    path('logout/', views.logout_view, name='logout'),
    path('profile/face-enroll/', views.face_enroll_view, name='face_enroll'),
    path('profile/face-enroll/delete/', views.face_delete_view, name='face_delete'),
    path('profile/face-enroll/qr-session/', views.face_qr_session_create, name='face_qr_session_create'),
    path('profile/face-enroll/qr-status/<str:token>/', views.face_qr_session_status, name='face_qr_session_status'),
    path('profile/face-enroll/mobile/<str:token>/', views.mobile_face_enroll_view, name='mobile_face_enroll'),
    path('profile/face-enroll/mobile/<str:token>/check-pose/', views.mobile_face_check_pose, name='mobile_face_check_pose'),
    path('admin/accounts/', views.admin_accounts_list, name='admin_accounts_list'),
    path('admin/accounts/<int:account_id>/face-review/<int:submission_id>/', views.review_face_submission, name='review_face_submission'),
    path('admin/accounts/<int:account_id>/delete/', views.admin_account_delete, name='admin_account_delete'),
]
