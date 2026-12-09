import json
from datetime import timedelta
from unittest.mock import patch

from django.test import Client, SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Account
from apps.bookings.models import Booking
from apps.halls.models import Hall


class AIAgentPlanCoverageTests(TestCase):
    """Covers U-AI-06 (circular import) and I-AI-05, I-AI-06 from TEST_PLAN.md."""

    def setUp(self):
        self.user = Account.objects.create_user(
            username='ai_tester', password='pw', fullname='AI Tester', email='ai@test.vn', role='User'
        )
        self.hall = Hall.objects.create(name='Room A', capacity=15, status='Được sử dụng')
        self.client = Client()
        self.client.force_login(self.user)

    def test_u_ai_06_no_circular_import_between_services_and_graph(self):
        import apps.ai_agent.services as svc
        import apps.ai_agent.graph as grp
        self.assertTrue(hasattr(svc, 'run_agent'))
        self.assertTrue(hasattr(grp, 'get_agent_graph'))

    def test_i_ai_06_health_endpoint(self):
        res = self.client.get(reverse('ai_agent_health'))
        self.assertEqual(res.status_code, 200)

    @patch('apps.ai_agent.views.run_agent')
    def test_i_ai_05_chat_endpoint_returns_agent_reply(self, mock_run_agent):
        now = timezone.now()
        Booking.objects.create(
            user=self.user,
            hall=self.hall,
            start_at=now - timedelta(minutes=10),
            end_at=now + timedelta(minutes=50),
            status='Duyệt',
        )
        mock_run_agent.return_value = {'reply_text': f'Phòng {self.hall.name} hiện đang trống.', 'action': 'halls', 'data': {}}
        res = self.client.post(
            reverse('ai_agent_chat'),
            data=json.dumps({'text': 'Kiểm tra phòng trống', 'hall_id': self.hall.id}),
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn('Phòng Room A', res.json().get('reply_text', ''))
