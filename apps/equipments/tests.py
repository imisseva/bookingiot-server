from django.test import TestCase, Client
from django.urls import reverse
from django.core.files.uploadedfile import SimpleUploadedFile
from apps.accounts.models import Account
from apps.halls.models import Hall
from apps.equipments.models import Equipment


class EquipmentImportTests(TestCase):
    def setUp(self):
        self.admin = Account.objects.create_superuser(
            username='admin_eq',
            password='password123',
            fullname='Admin Equipment',
            role='Admin',
        )
        self.hall = Hall.objects.create(
            name='Hội trường Excel',
            capacity=100,
            status='Được sử dụng',
        )
        self.client = Client()
        self.client.login(username='admin_eq', password='password123')

    def test_csv_equipment_import(self):
        csv_content = f"Name,Type,Status,ID_Hall\nMicro Shure M1,Micro,1,{self.hall.id}\nLoa JBL L1,Loa,0,\n"
        uploaded = SimpleUploadedFile("equipments.csv", csv_content.encode('utf-8-sig'), content_type="text/csv")

        response = self.client.post(reverse('admin_equipment_import_excel'), {'excel_file': uploaded})
        self.assertEqual(response.status_code, 302)

        eq1 = Equipment.objects.filter(name='Micro Shure M1').first()
        self.assertIsNotNone(eq1)
        self.assertEqual(eq1.type, 'Micro')
        self.assertTrue(eq1.status)
        self.assertEqual(eq1.hall_id, self.hall.id)
