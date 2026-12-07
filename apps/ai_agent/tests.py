"""Run with: python manage.py test apps.ai_agent"""
import json
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory, SimpleTestCase

from apps.ai_agent import views
from apps.ai_agent.graph.builder import get_agent_graph
from apps.ai_agent.graph.router import chat_reply, heuristic_route
from apps.ai_agent.services.llm_service import LLMTimeoutError
from apps.ai_agent.tools.iot_tools import is_iot_execution_enabled, issue_door_unlock_command, issue_level_command


class RouterAndGraphTests(SimpleTestCase):
    def test_vietnamese_light_on(self):
        self.assertEqual(heuristic_route('Bật đèn lên')['intent'], 'light')
        self.assertEqual(heuristic_route('Bật đèn lên')['level'], 100)

    def test_light_level(self):
        self.assertEqual(heuristic_route('Giảm đèn xuống 35%')['level'], 35)

    def test_negative_command_not_executed(self):
        self.assertEqual(heuristic_route('Đừng bật đèn phòng họp')['intent'], 'chat')

    def test_door_unlock_routed_to_confirmation(self):
        self.assertEqual(heuristic_route('Mở cửa phòng họp')['intent'], 'door_unlock')

    def test_graph_structure_has_expected_nodes(self):
        graph = get_agent_graph()
        node_names = set(graph.get_graph().nodes.keys())
        self.assertTrue({'route', 'iot_tool', 'hall_tool', 'booking_tool', 'meeting_tool', 'chat', 'synthesize'}.issubset(node_names))

    @patch('apps.ai_agent.graph.nodes.list_halls', return_value={'ok': True, 'count': 0, 'halls': []})
    def test_graph_halls_branch(self, _mock):
        state = get_agent_graph().invoke({'text': 'Danh sách phòng họp', 'user_id': 1})
        self.assertEqual(state['action'], 'list_halls')
        self.assertTrue(state['success'])

    @patch('apps.ai_agent.graph.nodes.issue_level_command', return_value={'ok': True, 'simulated': True, 'message': '[Chế độ mô phỏng] Dry run', 'code': 'dry_run'})
    def test_graph_light_dry_run_branch(self, mock_command):
        state = get_agent_graph().invoke({'text': 'Bật đèn lên', 'user_id': 1, 'hall_id': 3})
        self.assertEqual(state['action'], 'light_dry_run')
        self.assertFalse(mock_command.call_args.kwargs['confirmed'])
        self.assertIn('mô phỏng', state['reply_text'].lower())

    @patch('apps.ai_agent.graph.nodes.get_my_bookings', return_value={'ok': True, 'count': 0, 'bookings': []})
    def test_graph_bookings_branch(self, _mock):
        state = get_agent_graph().invoke({'text': 'Lịch họp sắp tới của tôi', 'user_id': 1})
        self.assertEqual(state['action'], 'my_bookings')
        self.assertTrue(state['success'])

    @patch('apps.ai_agent.graph.nodes.get_meeting_participants_and_attendance', return_value={'ok': True, 'found': True, 'title': 'Sprint', 'hall_name': 'A1', 'participants': [], 'late_members': []})
    def test_graph_meeting_branch(self, _mock):
        state = get_agent_graph().invoke({'text': 'Cuộc họp hiện tại có ai đi muộn không', 'user_id': 1})
        self.assertEqual(state['action'], 'meeting_info')
        self.assertTrue(state['success'])


class ToolValidationAndPermissionsTests(SimpleTestCase):
    @patch.dict('os.environ', {'AI_AGENT_IOT_ENABLED': 'false'})
    def test_iot_disabled_by_default(self):
        self.assertFalse(is_iot_execution_enabled())

    def test_invalid_device_and_level_rejected(self):
        res_dev = issue_level_command(user_id=1, hall_id=1, device_code='door', level=50)
        self.assertFalse(res_dev['ok'])
        self.assertEqual(res_dev['code'], 'invalid_device')

        res_lvl = issue_level_command(user_id=1, hall_id=1, device_code='light', level=150)
        self.assertFalse(res_lvl['ok'])
        self.assertEqual(res_lvl['code'], 'invalid_level')

    @patch('apps.ai_agent.tools.iot_tools._get_user_hall_control_context', return_value={'can_control': False})
    @patch('apps.ai_agent.tools.iot_tools.resolve_hall')
    @patch('apps.ai_agent.tools.iot_tools.Account.objects')
    def test_permission_denied_blocks_iot_control(self, mock_acc, mock_hall, _mock_ctx):
        mock_acc.filter.return_value.first.return_value = type('User', (), {'id': 2, 'role': 'User'})()
        mock_hall.return_value = type('Hall', (), {'id': 1, 'name': 'Phòng A'})()
        res = issue_level_command(user_id=2, hall_id=1, device_code='light', level=100)
        self.assertFalse(res['ok'])
        self.assertEqual(res['code'], 'permission_denied')

    @patch('apps.ai_agent.tools.iot_tools._get_user_hall_control_context', return_value={'can_control': True})
    @patch('apps.ai_agent.tools.iot_tools.resolve_hall')
    @patch('apps.ai_agent.tools.iot_tools.Account.objects')
    def test_door_unlock_requires_confirmation(self, mock_acc, mock_hall, _mock_ctx):
        mock_acc.filter.return_value.first.return_value = type('User', (), {'id': 1, 'role': 'Admin'})()
        mock_hall.return_value = type('Hall', (), {'id': 1, 'name': 'Phòng A'})()
        res = issue_door_unlock_command(user_id=1, hall_id=1, confirmed=False)
        self.assertFalse(res['ok'])
        self.assertEqual(res['code'], 'confirmation_required')
        self.assertTrue(res['requires_confirmation'])


class APIValidationTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def test_chat_unauthenticated(self):
        request = self.factory.post('/api/agent/chat/', data=json.dumps({'text': 'hi'}), content_type='application/json')
        request.user = AnonymousUser()
        response = views.chat(request)
        self.assertEqual(response.status_code, 401)

    def test_chat_valid(self):
        request = self.factory.post(
            '/api/agent/chat/',
            data=json.dumps({'text': 'xin chào', 'session_id': 's-1'}),
            content_type='application/json',
        )
        request.user = type('User', (), {'is_authenticated': True, 'is_active': True, 'pk': 1})()
        with patch('apps.ai_agent.views.run_agent', return_value={'success': True, 'action': 'chat_reply', 'reply_text': 'Xin chào!', 'data': {}}):
            response = views.chat(request)
        self.assertEqual(response.status_code, 200)
        body = json.loads(response.content)
        self.assertTrue(body['success'])
        self.assertEqual(body['reply_text'], 'Xin chào!')
        self.assertEqual(body['session_id'], 's-1')

    def test_chat_rejects_boolean_hall(self):
        request = self.factory.post('/api/agent/chat/', data=json.dumps({'text': 'hi', 'hall_id': True}), content_type='application/json')
        request.user = type('User', (), {'is_authenticated': True, 'is_active': True, 'pk': 1})()
        self.assertEqual(views.chat(request).status_code, 400)

    def test_chat_llm_timeout_returns_504(self):
        request = self.factory.post('/api/agent/chat/', data=json.dumps({'text': 'xin chào'}), content_type='application/json')
        request.user = type('User', (), {'is_authenticated': True, 'is_active': True, 'pk': 1})()
        with patch('apps.ai_agent.views.run_agent', side_effect=LLMTimeoutError('timeout')):
            response = views.chat(request)
        self.assertEqual(response.status_code, 504)
        self.assertEqual(json.loads(response.content)['error'], 'llm_timeout')


class ModalQwenConfigTests(SimpleTestCase):
    @patch.dict('os.environ', {
        'ALEX_API_KEY': 'test-secret',
        'AI_AGENT_LLM_MODEL': 'Qwen/Qwen3-8B',
        'AI_AGENT_LLM_BASE_URL': 'https://example.modal.run/v1',
        'AI_AGENT_LLM_TIMEOUT': '600',
    })
    @patch('apps.ai_agent.services.llm_service._get_openai_client')
    def test_qwen_non_thinking_body(self, fake_client):
        fake_client.return_value.chat.completions.create.return_value.choices = [
            type('Choice', (), {'message': type('Message', (), {'content': 'Xin chào!'})()})()
        ]
        reply, _ = chat_reply('Xin chào Alex')
        self.assertEqual(reply, 'Xin chào!')
        kwargs = fake_client.return_value.chat.completions.create.call_args.kwargs
        self.assertEqual(kwargs['model'], 'Qwen/Qwen3-8B')
        self.assertFalse(kwargs['extra_body']['chat_template_kwargs']['enable_thinking'])
        self.assertEqual(kwargs['max_tokens'], 150)

    @patch.dict('os.environ', {'ALEX_API_KEY': ''}, clear=True)
    def test_missing_key_uses_demo_mode(self):
        from apps.ai_agent.services.llm_service import llm_configured
        self.assertFalse(llm_configured())
        reply, _ = chat_reply('Xin chào Alex')
        self.assertIn('Bạn vừa nói', reply)
