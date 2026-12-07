import io
from unittest.mock import patch
from PIL import Image
from django.test import TestCase, Client
from django.urls import reverse
from django.core.files.uploadedfile import SimpleUploadedFile
from apps.accounts.models import Account, FaceProfile, FaceSubmission
from apps.accounts.face_service import generate_deterministic_vector


def _make_dummy_jpeg(name='face.jpg'):
    buf = io.BytesIO()
    Image.new('RGB', (120, 120), color=(200, 180, 170)).save(buf, format='JPEG')
    return SimpleUploadedFile(name, buf.getvalue(), content_type='image/jpeg')


class MobileQrFaceEnrollTests(TestCase):
    def setUp(self):
        self.user = Account.objects.create_user(
            username='qr_user',
            password='password123',
            fullname='QR Test User',
            email='qr@test.vn',
            role='User',
        )
        self.client = Client()

    def test_qr_session_and_mobile_enroll_flow(self):
        self.client.login(username='qr_user', password='password123')

        res_create = self.client.post(reverse('face_qr_session_create'))
        self.assertEqual(res_create.status_code, 200)
        payload = res_create.json()
        self.assertTrue(payload['ok'])
        token = payload['token']

        # Mobile client (anonymous session) opens QR URL
        mobile_client = Client()
        res_get = mobile_client.get(reverse('mobile_face_enroll', args=[token]))
        self.assertEqual(res_get.status_code, 200)
        self.assertContains(res_get, 'SpaceBook Face ID')

        # Check pose endpoint
        with patch('apps.accounts.views.analyze_face_pose', return_value={'yaw': 1.5, 'nose_ratio': 0.5, 'pose': 'FRONT'}):
            res_pose = mobile_client.post(
                reverse('mobile_face_check_pose', args=[token]),
                {'step': 'front', 'image': _make_dummy_jpeg('f.jpg')},
            )
            self.assertEqual(res_pose.status_code, 200)
            self.assertTrue(res_pose.json()['ok'])

        # Submit 3 angles from mobile
        fake_pose = {
            'front': {'yaw': 1.2, 'nose_ratio': 0.5, 'pose': 'FRONT'},
            'left': {'yaw': -24.5, 'nose_ratio': 0.3, 'pose': 'LEFT'},
            'right': {'yaw': 25.0, 'nose_ratio': 0.7, 'pose': 'RIGHT'},
        }
        fake_vec = generate_deterministic_vector('qr_user_real_vec')
        with patch('apps.accounts.views.validate_three_angle_faces', return_value=fake_pose), \
             patch('apps.accounts.views.extract_profile_embedding', return_value=fake_vec), \
             patch('apps.accounts.views.upload_employee_face', return_value='https://example.org/photo.jpg'):
            res_post = mobile_client.post(
                reverse('mobile_face_enroll', args=[token]),
                {
                    'face_front': _make_dummy_jpeg('front.jpg'),
                    'face_left': _make_dummy_jpeg('left.jpg'),
                    'face_right': _make_dummy_jpeg('right.jpg'),
                },
            )
            self.assertEqual(res_post.status_code, 200)
            self.assertTrue(res_post.json()['ok'])

        self.user.refresh_from_db()
        self.assertFalse(self.user.face_enrolled)
        self.assertFalse(FaceProfile.objects.filter(user=self.user).exists())
        pending = FaceSubmission.objects.get(user=self.user)
        reviewer = Client()
        reviewer.force_login(Account.objects.create_superuser('reviewer', email='admin@example.org'))
        url = reverse('review_face_submission', args=[self.user.pk, pending.pk])
        self.assertContains(reviewer.get(reverse('admin_accounts_list')), 'Chờ duyệt')
        self.assertEqual(reviewer.post(url, {'decision': 'approve'}).status_code, 302)
        self.assertEqual(reviewer.post(url, {'decision': 'approve'}).status_code, 404)
        self.user.refresh_from_db()
        self.assertTrue(self.user.face_enrolled)
        self.assertEqual(self.user.face_profile.vector, fake_vec)

        # Desktop status polling observes completed
        res_status = self.client.get(reverse('face_qr_session_status', args=[token]))
        self.assertEqual(res_status.status_code, 200)
        self.assertEqual(res_status.json()['status'], 'completed')

    def test_user_update_and_delete_face_id(self):
        self.client.login(username='qr_user', password='password123')

        FaceProfile.objects.create(user=self.user, vector=generate_deterministic_vector('old'))
        self.user.face_enrolled = True
        self.user.save()

        # 2. Cập nhật lại Face ID bằng 3 góc ảnh mới
        fake_pose = {
            'front': {'yaw': 0.5, 'nose_ratio': 0.5, 'pose': 'FRONT'},
            'left': {'yaw': -26.0, 'nose_ratio': 0.3, 'pose': 'LEFT'},
            'right': {'yaw': 27.0, 'nose_ratio': 0.7, 'pose': 'RIGHT'},
        }
        updated_vec = generate_deterministic_vector('qr_user_updated_v2')
        new_photo_url = 'https://example.supabase.co/storage/v1/object/public/anh_nhan_vien/qr_user/face_2.jpg'

        with patch('apps.accounts.views.validate_three_angle_faces', return_value=fake_pose), \
             patch('apps.accounts.views.extract_profile_embedding', return_value=updated_vec), \
             patch('apps.accounts.views.upload_employee_face', return_value=new_photo_url), \
             patch('apps.accounts.views.delete_supabase_file_by_url') as mock_del:
            res_update = self.client.post(
                reverse('face_enroll'),
                {
                    'face_front': _make_dummy_jpeg('f1.jpg'),
                    'face_left': _make_dummy_jpeg('f2.jpg'),
                    'face_right': _make_dummy_jpeg('f3.jpg'),
                },
            )
            self.assertEqual(res_update.status_code, 302)

        self.user.refresh_from_db()
        profile = FaceProfile.objects.get(user=self.user)
        self.assertNotEqual(profile.vector, updated_vec)
        pending = FaceSubmission.objects.get(user=self.user)
        reviewer = Client()
        reviewer.force_login(Account.objects.create_superuser('reviewer', email='admin@example.org'))
        url = reverse('review_face_submission', args=[self.user.pk, pending.pk])
        self.assertEqual(reviewer.post(url, {'decision': 'reject'}).status_code, 302)
        profile.refresh_from_db()
        self.assertNotEqual(profile.vector, updated_vec)
        self.assertFalse(FaceSubmission.objects.filter(user=self.user).exists())

        # 3. Xóa Face ID cá nhân
        with patch('apps.accounts.views.delete_supabase_file_by_url') as mock_del:
            res_del = self.client.post(reverse('face_delete'))
            self.assertEqual(res_del.status_code, 302)

        self.user.refresh_from_db()
        self.assertFalse(self.user.face_enrolled)
        self.assertIsNone(self.user.face_enrolled_at)
        self.assertIsNone(self.user.avatar_url)
        self.assertFalse(FaceProfile.objects.filter(user=self.user).exists())
