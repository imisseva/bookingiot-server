import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:spacebook_mobile/core/services/audio_recording_service.dart';
import 'package:spacebook_mobile/core/services/voice_ai_service.dart';
import 'package:spacebook_mobile/ui/view_models/app_view_model.dart';
import 'package:spacebook_mobile/ui/widgets/room_voice_bubble.dart';
import 'package:spacebook_mobile/ui/widgets/voice_interaction_sheet.dart';
import 'package:spacebook_mobile/ui/widgets/voice_processing_dots.dart';

class MockAudioRecordingService implements AudioRecordingService {
  RecordingStatus _status = RecordingStatus.idle;
  final Duration _duration = Duration.zero;

  final StreamController<RecordingStatus> _statusCtrl =
      StreamController<RecordingStatus>.broadcast();
  final StreamController<Duration> _durCtrl =
      StreamController<Duration>.broadcast();

  bool hasPermissionResult = true;
  String? startRecordingResult = '/dummy/path/voice_test.m4a';
  String? stopRecordingResult = '/dummy/path/voice_test.m4a';

  int startRecordingCalls = 0;
  int stopRecordingCalls = 0;

  @override
  RecordingStatus get status => _status;

  @override
  bool get isRecording => _status == RecordingStatus.recording;

  @override
  Duration get currentDuration => _duration;

  @override
  Stream<RecordingStatus> get statusStream => _statusCtrl.stream;

  @override
  Stream<Duration> get durationStream => _durCtrl.stream;

  @override
  Future<bool> hasPermission() async => hasPermissionResult;

  @override
  Future<String?> startRecording() async {
    startRecordingCalls++;
    _status = RecordingStatus.recording;
    _statusCtrl.add(_status);
    return startRecordingResult;
  }

  @override
  Future<String?> stopRecording() async {
    stopRecordingCalls++;
    _status = RecordingStatus.stopped;
    _statusCtrl.add(_status);
    return stopRecordingResult;
  }

  @override
  Future<void> cancelRecording() async {
    _status = RecordingStatus.idle;
    _statusCtrl.add(_status);
  }

  @override
  void dispose() {
    _statusCtrl.close();
    _durCtrl.close();
  }
}

class FakeVoiceAIService implements VoiceAIService {
  int processCalls = 0;
  String? lastProcessedPath;
  Completer<VoiceAIResponse?>? completer;

  @override
  Future<VoiceAIResponse?> processVoiceAudio(
    String audioPath, {
    int? hallId,
    String sessionId = 'mobile-default',
    bool confirmAction = false,
    void Function(VoiceInteractionState)? onStateChanged,
  }) async {
    processCalls++;
    lastProcessedPath = audioPath;
    onStateChanged?.call(VoiceInteractionState.transcribing);
    if (completer != null) {
      return completer!.future;
    }
    onStateChanged?.call(VoiceInteractionState.thinking);
    onStateChanged?.call(VoiceInteractionState.synthesizing);
    return const VoiceAIResponse(
      transcript: 'Chào Alexa, hôm nay khỏe không?',
      replyText: 'Chào bạn, tôi khỏe! Tôi có thể giúp gì cho phòng họp hôm nay?',
      action: 'chat_reply',
    );
  }

  @override
  Future<VoiceAIResponse> sendTextCommand(
    String text, {
    int? hallId,
    String sessionId = 'mobile-default',
    bool confirmAction = false,
    void Function(VoiceInteractionState)? onStateChanged,
  }) async {
    return VoiceAIResponse(
      transcript: text,
      replyText: 'Đã xác nhận.',
      action: 'chat_reply',
    );
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  // Mock audioplayers platform channel so widget tests don't require native plugin.
  const audioChannel = MethodChannel('xyz.luan/audioplayers');
  const globalChannel = MethodChannel('xyz.luan/audioplayers.global');

  setUpAll(() {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(audioChannel, (_) async => null);
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(globalChannel, (_) async => null);
  });

  group('Voice AI Module Tests', () {
    testWidgets(
        'VoiceInteractionSheet shows animated dots while processing and displays transcript + Alexa reply',
        (WidgetTester tester) async {
      final mockAudio = MockAudioRecordingService();
      final mockAi = FakeVoiceAIService()..completer = Completer<VoiceAIResponse?>();

      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: VoiceInteractionSheet(
              audioService: mockAudio,
              aiService: mockAi,
            ),
          ),
        ),
      );

      expect(find.text('Trợ lý giọng nói Alexa'), findsOneWidget);
      expect(find.text('Sẵn sàng lắng nghe'), findsOneWidget);
      expect(find.byIcon(Icons.mic_rounded), findsOneWidget);

      // Start recording
      await tester.tap(find.byIcon(Icons.mic_rounded));
      await tester.pump();
      expect(mockAudio.startRecordingCalls, 1);
      expect(find.byIcon(Icons.stop_rounded), findsOneWidget);

      // Stop recording -> enters processing state with animated dots
      await tester.tap(find.byIcon(Icons.stop_rounded));
      await tester.pump();

      expect(mockAudio.stopRecordingCalls, 1);
      expect(mockAi.processCalls, 1);
      expect(find.byType(VoiceProcessingDots), findsOneWidget);

      // Complete AI response
      mockAi.completer!.complete(const VoiceAIResponse(
        transcript: 'Chào Alexa, hôm nay khỏe không?',
        replyText: 'Chào bạn, tôi khỏe!',
        action: 'chat_reply',
      ));
      await tester.pumpAndSettle();

      expect(find.text('Bạn: Chào Alexa, hôm nay khỏe không?'), findsOneWidget);
      expect(find.text('Alexa: Chào bạn, tôi khỏe!'), findsOneWidget);
      expect(find.byIcon(Icons.mic_rounded), findsOneWidget);
    });

    testWidgets(
        'RoomVoiceBubble notifies parent callback after light_control response',
        (WidgetTester tester) async {
      final mockAudio = MockAudioRecordingService();
      final mockAi = FakeVoiceAIService()..completer = Completer<VoiceAIResponse?>();
      final vm = AppViewModel();
      VoiceAIResponse? received;

      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: RoomVoiceBubble(
              hallId: 1,
              viewModel: vm,
              audioService: mockAudio,
              aiService: mockAi,
              onVoiceResponse: (res) => received = res,
            ),
          ),
        ),
      );

      await tester.tap(find.byIcon(Icons.mic_rounded));
      await tester.pump();
      await tester.tap(find.byIcon(Icons.stop_rounded));
      await tester.pump();

      mockAi.completer!.complete(const VoiceAIResponse(
        transcript: 'Bật đèn lên 100%',
        replyText: 'Đã gửi lệnh điều chỉnh đèn tại Phòng 1 thành 100%.',
        action: 'light_control',
        data: {'ok': true, 'code': 'executed', 'device': 'light', 'level': 100},
      ));
      await tester.pumpAndSettle();

      expect(received?.action, 'light_control');
      expect(received?.data?['level'], 100);
    });
  });
}
