from unittest.mock import patch

from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.face_service import generate_deterministic_vector
from apps.accounts.models import Account, FaceProfile, FaceSubmission
from apps.accounts.views import _discard_submission


class AccountsPlanCoverageTests(TestCase):
    """Covers U-AC-01, U-AC-02, U-AC-05 and I-AC-03..06."""

    def setUp(self):
        self.admin = Account.objects.create_user(
            username='ac_admin', password='pw', fullname='Admin', email='aca@test.vn', role='Admin'
        )
        self.user = Account.objects.create_user(
            username='ac_user', password='pw', fullname='User', email='acu@test.vn', role='User'
        )
        self.vec = generate_deterministic_vector('ac_user')
        self.client = Client()

    def test_u_ac_01_02_rbac_blocks_unauthenticated_and_normal_user(self):
        url = reverse('admin_accounts_list')
        res_anon = self.client.get(url)
        self.assertEqual(res_anon.status_code, 302)

        self.client.force_login(self.user)
        res_user = self.client.get(url)
        self.assertIn(res_user.status_code, (302, 403))

    def test_u_ac_05_discard_submission_removes_record(self):
        FaceSubmission.objects.create(
            user=self.user, vector=self.vec, photo_url='', model_name='test', samples_count=3
        )
        _discard_submission(self.user)
        self.assertFalse(FaceSubmission.objects.filter(user=self.user).exists())

    @patch('apps.accounts.views.delete_supabase_file_by_url')
    def test_i_ac_03_04_05_admin_review_face_submission(self, _mock_del):
        sub = FaceSubmission.objects.create(
            user=self.user, vector=self.vec, photo_url='', model_name='test', samples_count=3
        )
        url = reverse('review_face_submission', args=[self.user.id, sub.id])

        # I-AC-05: normal user blocked
        self.client.force_login(self.user)
        res_u = self.client.post(url, {'decision': 'approve'})
        self.assertIn(res_u.status_code, (302, 403))
        self.assertTrue(FaceSubmission.objects.filter(pk=sub.id).exists())

        # I-AC-04: reject
        self.client.force_login(self.admin)
        self.client.post(url, {'decision': 'reject'})
        self.assertFalse(FaceSubmission.objects.filter(pk=sub.id).exists())
        self.assertFalse(FaceProfile.objects.filter(user=self.user).exists())

        # I-AC-03: approve activates FaceProfile
        sub2 = FaceSubmission.objects.create(
            user=self.user, vector=self.vec, photo_url='', model_name='test', samples_count=3
        )
        url2 = reverse('review_face_submission', args=[self.user.id, sub2.id])
        self.client.post(url2, {'decision': 'approve'})
        self.user.refresh_from_db()
        self.assertTrue(self.user.face_enrolled)
        self.assertTrue(FaceProfile.objects.filter(user=self.user).exists())
        self.assertFalse(FaceSubmission.objects.filter(pk=sub2.id).exists())

    def test_i_ac_06_invalid_qr_token_rejected(self):
        self.client.force_login(self.user)
        res = self.client.get(reverse('face_qr_session_status', args=['nonexistent-qr-token']))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json().get('status'), 'expired')
