"""Run with: python manage.py test apps.ai_agent"""
import json
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory, SimpleTestCase
from django.urls import resolve, Resolver404

from apps.ai_agent import views
from apps.ai_agent.graph.builder import get_agent_graph
from apps.ai_agent.graph.router import chat_reply, classify, classify_claimed_control, heuristic_route
from apps.ai_agent.services.llm_service import LLMTimeoutError
from apps.ai_agent.services.agent_service import run_agent
from apps.ai_agent.tools.iot_tools import is_iot_execution_enabled, issue_door_unlock_command, issue_level_command
from apps.ai_agent.tools.device_tools import device_set_level


class RouterAndGraphTests(SimpleTestCase):
    def test_vietnamese_light_on(self):
        self.assertEqual(heuristic_route('Bật đèn lên')['intent'], 'light')
        self.assertEqual(heuristic_route('Bật đèn lên')['level'], 100)

    @patch('apps.ai_agent.graph.router.complete_chat')
    @patch('apps.ai_agent.graph.router.llm_configured', return_value=True)
    def test_explicit_light_skips_llm(self, _configured, mock_llm):
        route, latency = classify('Bật đèn lên')
        self.assertEqual((route['intent'], route['level'], latency), ('light', 100, 0))
        mock_llm.assert_not_called()

    @patch('apps.ai_agent.graph.router.complete_chat', return_value=(
        '{"intent":"chat","level":null,"control_evidence":null,"hall_name":null}', 7))
    @patch('apps.ai_agent.graph.router.llm_configured', return_value=True)
    def test_llm_can_decline_ambiguous_request(self, _configured, _llm):
        route, _ = classify('Phòng hơi tối, cậu có thể làm gì được không?')
        self.assertEqual(route['intent'], 'chat')

    @patch('apps.ai_agent.graph.router.complete_chat', return_value=(
        '{"intent":"light","level":100,"control_evidence":"phòng hơi tối","hall_name":null}', 7))
    @patch('apps.ai_agent.graph.router.llm_configured', return_value=True)
    def test_llm_handles_indirect_light_request(self, _configured, mock_llm):
        route, _ = classify('Phòng hơi tối, cậu có thể làm gì được không?')
        self.assertEqual((route['intent'], route['level']), ('light', 100))
        prompt = json.loads(mock_llm.call_args.args[0][1]['content'])
        self.assertEqual(prompt['rule_suggestion']['intent'], 'chat')

    def test_light_level(self):
        self.assertEqual(heuristic_route('Giảm đèn xuống 35%')['level'], 35)

    @patch('apps.ai_agent.graph.router.complete_chat', return_value=(
        '{"intent":"light","level":100,"control_evidence":"phòng tối quá","hall_name":null}', 5))
    @patch('apps.ai_agent.graph.router.llm_configured', return_value=True)
    def test_llm_understands_dark_room(self, _configured, _llm):
        route, _ = classify('Phòng tối quá.')
        self.assertEqual((route['intent'], route['level']), ('light', 100))

    @patch('apps.ai_agent.graph.router.complete_chat', return_value=(
        '{"intent":"fan","level":100,"control_evidence":"trời nóng quá","hall_name":null}', 5))
    @patch('apps.ai_agent.graph.router.llm_configured', return_value=True)
    def test_llm_understands_hot_room(self, _configured, _llm):
        route, _ = classify('Trời nóng quá.')
        self.assertEqual((route['intent'], route['level']), ('fan', 100))

    def test_negated_discomfort_does_not_control_device(self):
        self.assertEqual(heuristic_route('Phòng không tối.')['intent'], 'chat')
        self.assertEqual(heuristic_route('Trời không nóng.')['intent'], 'chat')

    @patch('apps.ai_agent.graph.router.complete_chat', return_value=(
        '{"intent":"light","level":100,"control_evidence":"phòng tối quá","hall_name":null}', 5))
    @patch('apps.ai_agent.graph.router.llm_configured', return_value=True)
    def test_llm_must_quote_actual_control_evidence(self, _configured, _llm):
        route, _ = classify('Câu hỏi chung về phòng họp')
        self.assertEqual(route['intent'], 'chat')

    @patch('apps.ai_agent.graph.router.complete_chat', return_value=(
        '{"intent":"light","level":100,"control_evidence":"lên một trăm phần trăm"}', 5))
    @patch('apps.ai_agent.graph.router.llm_configured', return_value=True)
    def test_claimed_control_can_recover_stt_device_typo(self, _configured, _llm):
        route, _ = classify_claimed_control(
            'hẹn lên một trăm phần trăm', 'Đã gửi lệnh đặt đèn thành 100%.')
        self.assertEqual(route, {'intent': 'light', 'level': 100})

    @patch('apps.ai_agent.graph.router.complete_chat', return_value=(
        '{"intent":"light","level":100,"control_evidence":"phòng không tối","hall_name":null}', 5))
    @patch('apps.ai_agent.graph.router.llm_configured', return_value=True)
    def test_negative_environment_statement_is_vetoed(self, _configured, mock_llm):
        route, _ = classify('Phòng không tối.')
        self.assertEqual(route['intent'], 'chat')
        mock_llm.assert_not_called()

    @patch('apps.ai_agent.graph.router.llm_configured', return_value=False)
    def test_implicit_control_needs_llm(self, _configured):
        route, _ = classify('Phòng tối quá.')
        self.assertEqual(route['intent'], 'chat')

    def test_negative_command_not_executed(self):
        self.assertEqual(heuristic_route('Đừng bật đèn phòng họp')['intent'], 'chat')

    def test_late_attendance_question_with_khong(self):
        self.assertEqual(heuristic_route('Hiện tại có ai đi trễ không?')['intent'], 'meeting_info')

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
    @patch.dict('os.environ', {}, clear=True)
    def test_iot_enabled_by_default(self):
        self.assertTrue(is_iot_execution_enabled())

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


class DeviceGraphTests(SimpleTestCase):
    @patch('apps.ai_agent.graph.nodes.device_set_level', return_value={
        'ok': True, 'code': 'executed', 'command_id': 'cmd_1',
        'message': 'Đã gửi lệnh đặt đèn thành 100%.'})
    @patch('apps.ai_agent.graph.nodes.classify_claimed_control', return_value=(
        {'intent': 'light', 'level': 100}, 5))
    @patch('apps.ai_agent.graph.nodes.chat_reply', return_value=(
        'Đã gửi lệnh đặt đèn thành 100%.', 5))
    def test_llm_control_proposal_executes_tool(self, _chat, _proposal, mock_tool):
        state = get_agent_graph().invoke({
            'text': 'hen len mot tram phan tram', 'device_node_id': 5, 'hall_id': 1,
        })
        self.assertEqual(state['action'], 'light_control')
        self.assertEqual(state['tool_result']['command_id'], 'cmd_1')
        mock_tool.assert_called_once_with(5, 'light', 100)

    @patch('apps.ai_agent.graph.nodes.classify_claimed_control', return_value=(None, 5))
    @patch('apps.ai_agent.graph.nodes.chat_reply', return_value=(
        'Đã gửi lệnh đặt đèn thành 100%.', 5))
    def test_unverified_llm_control_proposal_does_not_execute(self, _chat, _proposal):
        state = get_agent_graph().invoke({
            'text': 'cau hoi khong ro', 'device_node_id': 5, 'hall_id': 1,
        })
        self.assertEqual(state['action'], 'control_not_executed')

    @patch('apps.ai_agent.services.agent_service.cache')
    @patch('apps.ai_agent.graph.builder.get_agent_graph')
    def test_chat_cannot_claim_mqtt_command_was_sent(self, mock_graph, mock_cache):
        mock_cache.get.return_value = []
        mock_graph.return_value.invoke.return_value = {
            'success': True, 'action': 'chat_reply',
            'reply_text': 'Đã gửi lệnh đặt đèn tại phòng thành 100%.',
            'data': {},
        }
        result = run_agent(text='hẹn lên một trăm phần trăm', device_node_id=5, hall_id=1)
        self.assertEqual(result['action'], 'control_not_executed')
        self.assertFalse(result['success'])
        self.assertNotIn('Đã gửi lệnh', result['reply_text'])

    @patch('apps.ai_agent.services.agent_service.cache')
    @patch('apps.ai_agent.graph.builder.get_agent_graph')
    def test_executed_tool_keeps_command_reply(self, mock_graph, mock_cache):
        mock_cache.get.return_value = []
        mock_graph.return_value.invoke.return_value = {
            'success': True, 'action': 'light_control',
            'reply_text': 'Đã gửi lệnh đặt đèn tại phòng thành 100%.',
            'tool_result': {'ok': True, 'code': 'executed', 'command_id': 'cmd_1'},
        }
        result = run_agent(text='bật đèn', device_node_id=5, hall_id=1)
        self.assertEqual(result['action'], 'light_control')
        self.assertTrue(result['success'])

    @patch('apps.ai_agent.graph.nodes.device_set_level', return_value={
        'ok': True, 'code': 'dry_run', 'message': 'Chưa gửi lệnh thật.'})
    def test_device_simulation_has_dry_run_action(self, mock_tool):
        state = get_agent_graph().invoke({'text': 'Bat den', 'device_node_id': 5, 'hall_id': 7})
        self.assertEqual(state['action'], 'light_dry_run')
        mock_tool.assert_called_once()

    @patch('apps.ai_agent.graph.nodes.device_meeting_info', return_value={
        'ok': True, 'found': False, 'message': 'No meeting'})
    def test_device_uses_same_graph_with_scoped_meeting_tool(self, mock_tool):
        state = get_agent_graph().invoke({
            'text': 'Ai di tre', 'device_node_id': 5, 'hall_id': 7,
        })
        self.assertEqual(state['action'], 'meeting_info')
        mock_tool.assert_called_once_with(5)

    @patch('apps.ai_agent.graph.nodes.device_meeting_info')
    def test_device_control_does_not_query_meeting(self, mock_tool):
        state = get_agent_graph().invoke({
            'text': 'Mo cua phong hop', 'device_node_id': 5, 'hall_id': 7,
        })
        self.assertEqual(state['action'], 'permission_denied')
        self.assertFalse(state['success'])
        mock_tool.assert_not_called()

    @patch('apps.ai_agent.graph.nodes.device_set_level', return_value={
        'ok': True, 'code': 'executed', 'message': 'Đã gửi lệnh đặt đèn.'})
    def test_device_light_command_uses_same_graph(self, mock_tool):
        state = get_agent_graph().invoke({
            'text': 'Bat den', 'device_node_id': 5, 'hall_id': 7,
        })
        self.assertEqual(state['action'], 'light_control')
        mock_tool.assert_called_once_with(5, 'light', 100)

    @patch('apps.ai_agent.tools.device_tools.send_device_command')
    @patch('apps.ai_agent.tools.device_tools.is_iot_execution_enabled', return_value=True)
    @patch('apps.ai_agent.tools.device_tools.IoTDevice.objects')
    @patch('apps.ai_agent.tools.device_tools._hall')
    def test_device_command_is_bound_to_node_hall(self, mock_hall, mock_devices,
                                                   _enabled, mock_send):
        hall = type('Hall', (), {'pk': 7, 'name': 'Room 7'})()
        mock_hall.return_value = hall
        mock_devices.filter.return_value.first.return_value = type('Device', (), {
            'state': {'level': 0}, 'reported_state': {}, 'desired_state': {},
        })()
        mock_send.return_value.command_id = 'cmd_1'
        result = device_set_level(5, 'light', 100)
        self.assertTrue(result['ok'])
        self.assertIs(mock_devices.filter.call_args.kwargs['hall'], hall)
        self.assertEqual(mock_send.call_args.kwargs['source'], 'LLM')
        self.assertIsNone(mock_send.call_args.kwargs['issued_by'])


class APIValidationTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def test_chat_unauthenticated(self):
        request = self.factory.post('/api/agent/chat/', data=json.dumps({'text': 'hi'}), content_type='application/json')
        request.user = AnonymousUser()
        response = views.chat(request)
        self.assertEqual(response.status_code, 401)

    @patch('apps.ai_agent.views.can_use_agent_in_hall', return_value=True)
    def test_chat_valid(self, _access):
        request = self.factory.post(
            '/api/agent/chat/',
            data=json.dumps({'text': 'xin chào', 'session_id': 's-1', 'hall_id': 1}),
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

    def test_chat_requires_hall(self):
        request = self.factory.post('/api/agent/chat/', data=json.dumps({'text': 'hi'}), content_type='application/json')
        request.user = type('User', (), {'is_authenticated': True, 'is_active': True, 'pk': 1})()
        self.assertEqual(views.chat(request).status_code, 400)

    @patch('apps.ai_agent.views.can_use_agent_in_hall', return_value=False)
    @patch('apps.ai_agent.views.run_agent')
    def test_chat_rejects_wrong_room_before_graph(self, mock_agent, _access):
        request = self.factory.post('/api/agent/chat/', data=json.dumps({'text': 'meeting schedule', 'hall_id': 2}), content_type='application/json')
        request.user = type('User', (), {'is_authenticated': True, 'is_active': True, 'pk': 1})()
        response = views.chat(request)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(json.loads(response.content)['reply_text'], 'Tôi không thể trả lời câu hỏi của bạn.')
        mock_agent.assert_not_called()

    def test_chat_rejects_boolean_hall(self):
        request = self.factory.post('/api/agent/chat/', data=json.dumps({'text': 'hi', 'hall_id': True}), content_type='application/json')
        request.user = type('User', (), {'is_authenticated': True, 'is_active': True, 'pk': 1})()
        self.assertEqual(views.chat(request).status_code, 400)

    @patch('apps.ai_agent.views.can_use_agent_in_hall', return_value=True)
    def test_chat_llm_timeout_returns_504(self, _access):
        request = self.factory.post('/api/agent/chat/', data=json.dumps({'text': 'xin chào', 'hall_id': 1}), content_type='application/json')
        request.user = type('User', (), {'is_authenticated': True, 'is_active': True, 'pk': 1})()
        with patch('apps.ai_agent.views.run_agent', side_effect=LLMTimeoutError('timeout')):
            response = views.chat(request)
        self.assertEqual(response.status_code, 504)
        self.assertEqual(json.loads(response.content)['error'], 'llm_timeout')

    @patch('apps.ai_agent.views.can_use_agent_in_hall', return_value=False)
    @patch('apps.ai_agent.views.transcribe_audio')
    def test_stt_rejects_wrong_room_before_upload_processing(self, mock_stt, _access):
        request = self.factory.post('/api/agent/stt/', {'hall_id': '2'})
        request.user = type('User', (), {'is_authenticated': True, 'is_active': True, 'pk': 1})()
        response = views.stt(request)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(json.loads(response.content)['reply_text'], 'Tôi không thể trả lời câu hỏi của bạn.')
        mock_stt.assert_not_called()

    @patch('apps.ai_agent.views.synthesize_speech', return_value=b'mp3')
    def test_tts_returns_audio(self, mock_tts):
        request = self.factory.post('/api/agent/tts/', data=json.dumps({'text': 'Xin chào'}),
                                    content_type='application/json')
        request.user = type('User', (), {'is_authenticated': True, 'is_active': True, 'pk': 1})()
        response = views.tts(request)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b'mp3')
        mock_tts.assert_called_once()

    def test_device_chat_requires_token(self):
        request = self.factory.post('/api/agent/device/chat/', data=json.dumps({'text': 'Xin chào'}),
                                    content_type='application/json')
        self.assertEqual(views.device_chat(request).status_code, 401)

    @patch('apps.ai_agent.views.run_agent')
    @patch('apps.ai_agent.views.RaspberryNode.objects')
    def test_device_chat_uses_token_room(self, mock_nodes, mock_agent):
        node = type('Node', (), {'pk': 5, 'hall_id': 2, 'effective_room_id': 'room-02'})()
        mock_nodes.select_related.return_value.filter.return_value.first.return_value = node
        mock_agent.return_value = {'success': True, 'action': 'hall_info', 'reply_text': 'Phòng B', 'data': {}}
        request = self.factory.post('/api/agent/device/chat/', data=json.dumps({'text': 'Thông tin phòng'}),
                                    content_type='application/json', HTTP_AUTHORIZATION='Bearer secret')
        response = views.device_chat(request)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)['room_id'], 'room-02')
        self.assertEqual(mock_agent.call_args.kwargs['device_node_id'], 5)
        self.assertEqual(mock_agent.call_args.kwargs['hall_id'], 2)

    @patch('apps.ai_agent.views.run_agent')
    @patch('apps.ai_agent.views.RaspberryNode.objects')
    def test_device_cannot_override_room(self, mock_nodes, mock_agent):
        mock_nodes.select_related.return_value.filter.return_value.first.return_value = object()
        request = self.factory.post('/api/agent/device/chat/', data=json.dumps({'text': 'Lịch họp', 'hall_id': 99}),
                                    content_type='application/json', HTTP_AUTHORIZATION='Bearer secret')
        self.assertEqual(views.device_chat(request).status_code, 400)
        mock_agent.assert_not_called()

    @patch('apps.ai_agent.views.synthesize_speech')
    @patch('apps.ai_agent.views.transcribe_audio')
    @patch('apps.ai_agent.views.run_agent')
    @patch('apps.ai_agent.views.RaspberryNode.objects')
    def test_device_chat_does_not_call_stt_or_tts(self, mock_nodes, mock_agent, mock_stt, mock_tts):
        node = type('Node', (), {'pk': 5, 'hall_id': 2, 'effective_room_id': 'room-02'})()
        mock_nodes.select_related.return_value.filter.return_value.first.return_value = node
        mock_agent.return_value = {'success': True, 'action': 'meeting_info', 'reply_text': 'Không có ai đi trễ.', 'data': {}}
        request = self.factory.post('/api/agent/device/chat/', data=json.dumps({'text': 'Ai đi trễ?'}),
                                    content_type='application/json', HTTP_AUTHORIZATION='Bearer secret')
        response = views.device_chat(request)
        body = json.loads(response.content)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(body['transcript'], 'Ai đi trễ?')
        self.assertEqual(body['reply_text'], 'Không có ai đi trễ.')
        self.assertNotIn('audio_base64', body)
        mock_stt.assert_not_called()
        mock_tts.assert_not_called()

    def test_device_voice_route_is_removed(self):
        with self.assertRaises(Resolver404):
            resolve('/api/agent/device/voice/')


class ModalQwenConfigTests(SimpleTestCase):
    @patch.dict('os.environ', {
        'ALEXA_API_KEY': 'test-secret',
        'AI_AGENT_LLM_MODEL': 'Qwen/Qwen3-8B',
        'AI_AGENT_LLM_BASE_URL': 'https://example.modal.run/v1',
        'AI_AGENT_LLM_TIMEOUT': '600',
    })
    @patch('apps.ai_agent.services.llm_service._get_openai_client')
    def test_qwen_non_thinking_body(self, fake_client):
        fake_client.return_value.chat.completions.create.return_value.choices = [
            type('Choice', (), {'message': type('Message', (), {'content': 'Xin chào!'})()})()
        ]
        reply, _ = chat_reply('Xin chào Alexa')
        self.assertEqual(reply, 'Xin chào!')
        kwargs = fake_client.return_value.chat.completions.create.call_args.kwargs
        self.assertEqual(kwargs['model'], 'Qwen/Qwen3-8B')
        self.assertFalse(kwargs['extra_body']['chat_template_kwargs']['enable_thinking'])
        self.assertEqual(kwargs['max_tokens'], 150)

    @patch.dict('os.environ', {'ALEXA_API_KEY': ''}, clear=True)
    def test_missing_key_uses_demo_mode(self):
        from apps.ai_agent.services.llm_service import llm_configured
        self.assertFalse(llm_configured())
        reply, _ = chat_reply('Xin chào Alexa')
        self.assertEqual(reply, 'Tôi không nghe rõ, cậu có thể nói lại được không?')
