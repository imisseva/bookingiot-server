from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.models import Account
from apps.equipments.models import Equipment


class EquipmentsPlanCoverageTests(TestCase):
    """Covers I-EQ-02 (bad CSV) and I-EQ-03 (admin-only CRUD)."""

    def setUp(self):
        self.admin = Account.objects.create_user(
            username='eq_admin', password='pw', fullname='Admin', email='eqa@test.vn', role='Admin'
        )
        self.user = Account.objects.create_user(
            username='eq_user', password='pw', fullname='User', email='equ@test.vn', role='User'
        )
        self.client = Client()

    def test_i_eq_03_non_admin_cannot_access_equipment_admin(self):
        self.client.force_login(self.user)
        res = self.client.get(reverse('admin_equipments_list'))
        self.assertIn(res.status_code, (302, 403))

    def test_i_eq_02_invalid_csv_creates_no_garbage(self):
        self.client.force_login(self.admin)
        bad_csv = SimpleUploadedFile('bad.csv', b'wrong_col1,wrong_col2\nfoo,bar\n', content_type='text/csv')
        res = self.client.post(reverse('admin_equipment_import_excel'), {'csv_file': bad_csv})
        self.assertIn(res.status_code, (200, 302))
        self.assertEqual(Equipment.objects.count(), 0)
