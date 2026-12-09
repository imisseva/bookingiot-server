import 'dart:async';
import 'package:audioplayers/audioplayers.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../../core/services/audio_recording_service.dart';
import '../../core/services/voice_ai_service.dart';
import '../../core/theme/app_theme.dart';
import '../view_models/app_view_model.dart';
import 'voice_processing_dots.dart';

class RoomVoiceBubble extends StatefulWidget {
  final int hallId;
  final AppViewModel viewModel;
  final ValueChanged<VoiceAIResponse>? onVoiceResponse;
  final AudioRecordingService? audioService;
  final VoiceAIService? aiService;

  const RoomVoiceBubble({
    super.key,
    required this.hallId,
    required this.viewModel,
    this.onVoiceResponse,
    this.audioService,
    this.aiService,
  });
  @override
  State<RoomVoiceBubble> createState() => _RoomVoiceBubbleState();
}

class _RoomVoiceBubbleState extends State<RoomVoiceBubble> {
  late final AudioRecordingService _audioRecordingService;
  late final VoiceAIService _voiceAIService;
  late final AudioPlayer _audioPlayer;
  late final bool _ownsAudioService;

  static const Duration _maxRecordingDuration = Duration(seconds: 30);

  VoiceInteractionState _voiceState = VoiceInteractionState.idle;
  bool _isDisposed = false;
  int _voiceRequestToken = 0;
  Duration _recordingDuration = Duration.zero;
  StreamSubscription<Duration>? _durationSub;
  StreamSubscription<RecordingStatus>? _statusSub;
  StreamSubscription<void>? _playerCompleteSub;

  bool get _isRecording => _voiceState == VoiceInteractionState.recording;
  bool get _isVoiceProcessing =>
      _voiceState == VoiceInteractionState.transcribing ||
      _voiceState == VoiceInteractionState.thinking ||
      _voiceState == VoiceInteractionState.synthesizing;
  bool get _isSpeaking => _voiceState == VoiceInteractionState.speaking;

  Offset? _position;
  bool _dragging = false;

  @override
  void initState() {
    super.initState();

    _ownsAudioService = widget.audioService == null;
    _audioRecordingService = widget.audioService ?? DefaultAudioRecordingService();
    _voiceAIService = widget.aiService ??
        DefaultVoiceAIService(
          apiService: widget.viewModel.apiService,
        );
    _audioPlayer = AudioPlayer();

    _durationSub = _audioRecordingService.durationStream.listen((dur) {
      if (!_isDisposed && mounted && _isRecording) {
        setState(() {
          _recordingDuration = dur;
        });
        if (dur >= _maxRecordingDuration) {
          _handleMicPressEnd();
        }
      }
    });

    _statusSub = _audioRecordingService.statusStream.listen((status) {
      if (!_isDisposed && mounted) {
        if ((status == RecordingStatus.stopped ||
                status == RecordingStatus.idle) &&
            _isRecording) {
          setState(() {
            _voiceState = VoiceInteractionState.idle;
          });
        }
      }
    });

    _playerCompleteSub = _audioPlayer.onPlayerComplete.listen((_) {
      if (!_isDisposed && mounted && _isSpeaking) {
        setState(() {
          _voiceState = VoiceInteractionState.idle;
        });
      }
    });
  }

  @override
  void dispose() {
    _isDisposed = true;
    _voiceRequestToken++;
    _durationSub?.cancel();
    _statusSub?.cancel();
    _playerCompleteSub?.cancel();

    if (_ownsAudioService) {
      _audioRecordingService.dispose();
    }
    _audioPlayer.dispose();

    super.dispose();
  }

  bool _isStartingRecording = false;
  bool _pendingStop = false;

  String _formatDuration(Duration d) {
    final m = d.inMinutes.remainder(60).toString().padLeft(2, '0');
    final s = d.inSeconds.remainder(60).toString().padLeft(2, '0');
    return '$m:$s';
  }

  Future<void> _handleMicPressStart() async {
    if (_isVoiceProcessing) return;
    if (_isSpeaking) {
      await _audioPlayer.stop();
      if (mounted) setState(() => _voiceState = VoiceInteractionState.idle);
      return;
    }

    HapticFeedback.heavyImpact();
    _pendingStop = false;
    _isStartingRecording = true;

    if (mounted) {
      setState(() {
        _voiceState = VoiceInteractionState.recording;
        _recordingDuration = Duration.zero;
      });
    }

    final hasPerm = await _audioRecordingService.hasPermission();
    if (!mounted) return;
    if (!hasPerm) {
      _isStartingRecording = false;
      if (mounted) {
        setState(() {
          _voiceState = VoiceInteractionState.idle;
        });
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            behavior: SnackBarBehavior.floating,
            content: Text(
              'Vui lòng cấp quyền micro để sử dụng tính năng ghi âm.',
            ),
          ),
        );
      }
      return;
    }

    final path = await _audioRecordingService.startRecording();
    _isStartingRecording = false;

    if (_pendingStop) {
      _handleMicPressEnd();
    } else if (path == null && mounted) {
      setState(() {
        _voiceState = VoiceInteractionState.idle;
      });
    }
  }

  Future<void> _handleMicPressEnd() async {
    HapticFeedback.mediumImpact();

    if (_isStartingRecording) {
      _pendingStop = true;
      return;
    }

    if (!_isRecording && !_audioRecordingService.isRecording) {
      return;
    }

    final token = ++_voiceRequestToken;
    if (mounted) {
      setState(() {
        _voiceState = VoiceInteractionState.transcribing;
      });
    }

    final path = await _audioRecordingService.stopRecording();
    if (_isDisposed || !mounted || token != _voiceRequestToken) return;

    if (path == null) {
      setState(() => _voiceState = VoiceInteractionState.idle);
      return;
    }

    try {
      final response = await _voiceAIService.processVoiceAudio(
        path,
        hallId: widget.hallId,
        onStateChanged: (nextState) {
          if (!_isDisposed && mounted && token == _voiceRequestToken) {
            setState(() => _voiceState = nextState);
          }
        },
      );
      if (_isDisposed || !mounted || token != _voiceRequestToken) return;

      if (response == null || response.action == 'stt_empty') {
        setState(() => _voiceState = VoiceInteractionState.idle);
        _showVoiceBanner(
          response?.replyText ?? 'Không nhận diện được giọng nói.',
          isError: true,
        );
        return;
      }

      _showVoiceBanner(
        'Bạn: ${response.transcript ?? ''}\nAlexa: ${response.replyText ?? ''}',
      );
      widget.viewModel.syncDeviceLevelFromVoice(widget.hallId, response.data);
      widget.onVoiceResponse?.call(response);

      final audioBytes = response.audioBytes;
      if (audioBytes != null && audioBytes.isNotEmpty) {
        setState(() => _voiceState = VoiceInteractionState.speaking);
        await _audioPlayer.stop();
        if (!mounted || token != _voiceRequestToken) return;
        await _audioPlayer.play(
          BytesSource(audioBytes, mimeType: 'audio/mpeg'),
        );
      } else {
        setState(() => _voiceState = VoiceInteractionState.idle);
      }
    } catch (e) {
      if (_isDisposed || !mounted || token != _voiceRequestToken) return;
      setState(() => _voiceState = VoiceInteractionState.idle);
      _showVoiceBanner(
        'Lỗi Voice AI: ${e.toString().replaceFirst('Exception: ', '')}',
        isError: true,
      );
    }
  }

  void _showVoiceBanner(String message, {bool isError = false}) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).hideCurrentSnackBar();
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        behavior: SnackBarBehavior.floating,
        backgroundColor: isError ? AppColors.danger : AppColors.primary,
        duration: const Duration(seconds: 4),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
        content: Row(
          children: [
            Icon(
              isError ? Icons.error_outline : Icons.auto_awesome,
              color: Colors.white,
              size: 20,
            ),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                message,
                style: const TextStyle(fontSize: 12, color: Colors.white),
              ),
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, constraints) {
      const size = 56.0;
      final right = (constraints.maxWidth - size - 8)
          .clamp(0.0, double.infinity)
          .toDouble();
      final bottom = (constraints.maxHeight - size - 8)
          .clamp(0.0, double.infinity)
          .toDouble();
      Offset bounded(Offset p) => Offset(
        p.dx.clamp(0.0, right).toDouble(),
        p.dy.clamp(0.0, bottom).toDouble(),
      );
      final p = bounded(_position ?? Offset(right, bottom * .80));
      final label = _isRecording
          ? 'Đang nghe ${_formatDuration(_recordingDuration)} · Chạm để gửi'
          : _isVoiceProcessing
          ? 'Đang xử lý…'
          : _isSpeaking
          ? 'Dừng phát'
          : 'Nói với trợ lý';
      return Stack(
        children: [
          AnimatedPositioned(
            left: p.dx,
            top: p.dy,
            duration: Duration(milliseconds: _dragging ? 0 : 180),
            curve: Curves.easeOut,
            child: Semantics(
              button: true,
              label: label,
              child: GestureDetector(
                onTap: _isVoiceProcessing
                    ? null
                    : (_isRecording
                          ? _handleMicPressEnd
                          : _handleMicPressStart),
                onPanStart: (_) => setState(() => _dragging = true),
                onPanUpdate: (event) => setState(
                  () => _position = bounded(
                    (_position == null ? p : bounded(_position!)) + event.delta,
                  ),
                ),
                onPanEnd: (_) => setState(() {
                  final current = bounded(_position ?? p);
                  _position = Offset(
                    current.dx < right / 2 ? 8 : right,
                    current.dy,
                  );
                  _dragging = false;
                }),
                onPanCancel: () => setState(() => _dragging = false),
                child: Material(
                  shape: const CircleBorder(),
                  elevation: 5,
                  color: _isRecording ? AppColors.danger : AppColors.accent,
                  child: SizedBox.square(
                    dimension: size,
                    child: Center(
                      child: _isVoiceProcessing
                          ? const VoiceProcessingDots(dotSize: 5)
                          : Icon(
                              _isRecording
                                  ? Icons.stop_rounded
                                  : _isSpeaking
                                  ? Icons.volume_up_rounded
                                  : Icons.mic_rounded,
                              color: Colors.white,
                            ),
                    ),
                  ),
                ),
              ),
            ),
          ),
        ],
      );
    },
  );
}
