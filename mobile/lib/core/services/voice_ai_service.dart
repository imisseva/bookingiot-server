import 'dart:io';

import 'package:flutter/foundation.dart';
import '../../data/services/api_service.dart';

enum VoiceInteractionState {
  idle,
  recording,
  transcribing,
  thinking,
  synthesizing,
  speaking,
  error,
}

/// Kết quả phản hồi từ chuỗi Voice AI (STT -> LangGraph -> TTS)
class VoiceAIResponse {
  final String? transcript;
  final String? replyText;
  final String? action;
  final Map<String, dynamic>? data;
  final Uint8List? audioBytes;
  final String? sessionId;
  final bool requiresConfirmation;

  const VoiceAIResponse({
    this.transcript,
    this.replyText,
    this.action,
    this.data,
    this.audioBytes,
    this.sessionId,
    this.requiresConfirmation = false,
  });

  @override
  String toString() =>
      'VoiceAIResponse(transcript: $transcript, reply: $replyText, action: $action)';
}

/// Interface xử lý giọng nói
abstract class VoiceAIService {
  Future<VoiceAIResponse?> processVoiceAudio(
    String audioPath, {
    int? hallId,
    String sessionId = 'mobile-default',
    bool confirmAction = false,
    void Function(VoiceInteractionState)? onStateChanged,
  });

  Future<VoiceAIResponse> sendTextCommand(
    String text, {
    int? hallId,
    String sessionId = 'mobile-default',
    bool confirmAction = false,
    void Function(VoiceInteractionState)? onStateChanged,
  });
}

/// Orchestrator: server STT -> Django LangGraph Agent -> server TTS.
class DefaultVoiceAIService implements VoiceAIService {
  final ApiService _apiService;

  DefaultVoiceAIService({
    ApiService? apiService,
  }) : _apiService = apiService ?? ApiService();

  @override
  Future<VoiceAIResponse?> processVoiceAudio(
    String audioPath, {
    int? hallId,
    String sessionId = 'mobile-default',
    bool confirmAction = false,
    void Function(VoiceInteractionState)? onStateChanged,
  }) async {
    final totalWatch = Stopwatch()..start();
    debugPrint('======================================');
    debugPrint('[VOICE AI] Bắt đầu xử lý giọng nói');
    debugPrint('[VOICE AI] Audio path: $audioPath');

    try {
      final audioFile = File(audioPath);
      if (!await audioFile.exists()) {
        throw Exception('Không tìm thấy file audio: $audioPath');
      }

      if (hallId == null) throw Exception('Chưa chọn phòng họp.');

      // 1. STT via Django server.
      onStateChanged?.call(VoiceInteractionState.transcribing);
      final sttWatch = Stopwatch()..start();
      debugPrint('[VOICE AI] Đang gọi server STT...');
      final transcript = await _apiService.transcribeAgentAudio(audioPath, hallId: hallId);
      sttWatch.stop();
      debugPrint('[VOICE AI] STT thành công (${sttWatch.elapsedMilliseconds} ms): $transcript');

      if (transcript.trim().isEmpty) {
        totalWatch.stop();
        return const VoiceAIResponse(
          transcript: '',
          replyText: 'Tôi không nghe rõ, cậu có thể nói lại được không?',
          action: 'stt_empty',
        );
      }

      // 2 & 3. Django LangGraph + Hugging Face TTS
      final response = await sendTextCommand(
        transcript,
        hallId: hallId,
        sessionId: sessionId,
        confirmAction: confirmAction,
        onStateChanged: onStateChanged,
      );

      totalWatch.stop();
      debugPrint('[VOICE AI] Tổng thời gian xử lý: ${totalWatch.elapsedMilliseconds} ms');
      debugPrint('======================================');
      return response;
    } on AgentVoiceException catch (e) {
      if (e.replyText != null && e.replyText!.isNotEmpty) {
        Uint8List? audioBytes;
        try {
          audioBytes = await _apiService.synthesizeAgentSpeech(e.replyText!);
        } catch (_) {}
        return VoiceAIResponse(replyText: e.replyText, action: e.code, audioBytes: audioBytes);
      }
      rethrow;
    } catch (e, stackTrace) {
      totalWatch.stop();
      debugPrint('[VOICE AI] ERROR: $e');
      debugPrint('[VOICE AI] STACK TRACE: $stackTrace');
      debugPrint('======================================');
      rethrow;
    }
  }

  @override
  Future<VoiceAIResponse> sendTextCommand(
    String text, {
    int? hallId,
    String sessionId = 'mobile-default',
    bool confirmAction = false,
    void Function(VoiceInteractionState)? onStateChanged,
  }) async {
    final cleanText = text.trim();
    if (cleanText.isEmpty) {
      return const VoiceAIResponse(
        transcript: '',
        replyText: 'Không có nội dung để xử lý.',
        action: 'stt_empty',
      );
    }

    // 2. Django LangGraph Agent
    onStateChanged?.call(VoiceInteractionState.thinking);
    final agentWatch = Stopwatch()..start();
    debugPrint('[VOICE AI] Đang gọi Django LangGraph /api/agent/chat/...');
    final agentRes = await _apiService.sendAgentChat(
      text: cleanText,
      hallId: hallId,
      sessionId: sessionId,
      confirmAction: confirmAction,
    );
    agentWatch.stop();
    debugPrint('[VOICE AI] Django Agent (${agentWatch.elapsedMilliseconds} ms): ${agentRes['action']}');

    if (agentRes['success'] != true &&
        agentRes['error'] != null &&
        (agentRes['reply_text'] as String? ?? '').isEmpty) {
      throw Exception(agentRes['error'].toString());
    }

    final replyText = (agentRes['reply_text'] as String? ?? '').trim().isNotEmpty
        ? (agentRes['reply_text'] as String).trim()
        : 'Tôi không nghe rõ, cậu có thể nói lại được không?';

    final action = agentRes['action'] as String? ?? 'chat_reply';
    final data = agentRes['data'] is Map<String, dynamic>
        ? agentRes['data'] as Map<String, dynamic>
        : <String, dynamic>{};
    final requiresConfirmation = data['requires_confirmation'] == true;

    // 3. TTS via Django server.
    Uint8List? audioBytes;
    onStateChanged?.call(VoiceInteractionState.synthesizing);
    final ttsWatch = Stopwatch()..start();
    try {
      debugPrint('[VOICE AI] Đang gọi server TTS...');
      audioBytes = await _apiService.synthesizeAgentSpeech(replyText);
      ttsWatch.stop();
      debugPrint('[VOICE AI] TTS thành công (${ttsWatch.elapsedMilliseconds} ms, ${audioBytes.length} bytes)');
    } catch (e) {
      ttsWatch.stop();
      debugPrint('[VOICE AI] TTS lỗi (vẫn trả text): $e');
    }

    return VoiceAIResponse(
      transcript: cleanText,
      replyText: replyText,
      action: action,
      data: data,
      audioBytes: audioBytes,
      sessionId: agentRes['session_id'] as String? ?? sessionId,
      requiresConfirmation: requiresConfirmation,
    );
  }
}
