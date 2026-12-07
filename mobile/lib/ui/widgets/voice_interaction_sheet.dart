import 'dart:async';
import 'package:audioplayers/audioplayers.dart';
import 'package:flutter/material.dart';
import '../../core/services/audio_recording_service.dart';
import '../../core/services/voice_ai_service.dart';
import '../../core/theme/app_theme.dart';
import '../../data/services/api_service.dart';
import 'voice_processing_dots.dart';

class VoiceInteractionSheet extends StatefulWidget {
  final AudioRecordingService? audioService;
  final VoiceAIService? aiService;
  final ApiService? apiService;
  final int? hallId;
  final AudioPlayer? audioPlayer;

  const VoiceInteractionSheet({
    super.key,
    this.audioService,
    this.aiService,
    this.apiService,
    this.hallId,
    this.audioPlayer,
  });

  static Future<void> show(
    BuildContext context, {
    AudioRecordingService? audioService,
    VoiceAIService? aiService,
    ApiService? apiService,
    int? hallId,
  }) {
    return showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (context) => VoiceInteractionSheet(
        audioService: audioService,
        aiService: aiService,
        apiService: apiService,
        hallId: hallId,
      ),
    );
  }

  @override
  State<VoiceInteractionSheet> createState() => _VoiceInteractionSheetState();
}

class _VoiceInteractionSheetState extends State<VoiceInteractionSheet>
    with SingleTickerProviderStateMixin {
  static const Duration _maxRecordingDuration = Duration(seconds: 30);

  late final AudioRecordingService _audioService;
  late final VoiceAIService _aiService;
  late final AudioPlayer _audioPlayer;
  late final bool _ownsPlayer;

  VoiceInteractionState _uiState = VoiceInteractionState.idle;
  Duration _duration = Duration.zero;
  VoiceAIResponse? _aiResponse;
  String? _errorMessage;
  bool _isDisposed = false;
  int _requestToken = 0;

  StreamSubscription<RecordingStatus>? _statusSub;
  StreamSubscription<Duration>? _durationSub;
  StreamSubscription<void>? _playerCompleteSub;

  late final AnimationController _pulseController;
  late final Animation<double> _pulseAnimation;

  bool get _isProcessing =>
      _uiState == VoiceInteractionState.transcribing ||
      _uiState == VoiceInteractionState.thinking ||
      _uiState == VoiceInteractionState.synthesizing;

  @override
  void initState() {
    super.initState();
    _audioService = widget.audioService ?? DefaultAudioRecordingService();
    _aiService = widget.aiService ??
        DefaultVoiceAIService(apiService: widget.apiService);
    _ownsPlayer = widget.audioPlayer == null;
    _audioPlayer = widget.audioPlayer ?? AudioPlayer();

    _pulseController = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 1200),
    )..repeat(reverse: true);

    _pulseAnimation = Tween<double>(begin: 1.0, end: 1.25).animate(
      CurvedAnimation(parent: _pulseController, curve: Curves.easeInOut),
    );

    _statusSub = _audioService.statusStream.listen((status) {
      if (!_isDisposed && mounted && status == RecordingStatus.error) {
        setState(() {
          _uiState = VoiceInteractionState.error;
          _errorMessage = 'Không thể ghi âm. Vui lòng cấp quyền micro.';
        });
      }
    });

    _durationSub = _audioService.durationStream.listen((dur) {
      if (!_isDisposed && mounted) {
        setState(() {
          _duration = dur;
        });
        if (dur >= _maxRecordingDuration &&
            _uiState == VoiceInteractionState.recording) {
          _stopRecording();
        }
      }
    });

    _playerCompleteSub = _audioPlayer.onPlayerComplete.listen((_) {
      if (!_isDisposed &&
          mounted &&
          _uiState == VoiceInteractionState.speaking) {
        setState(() {
          _uiState = VoiceInteractionState.idle;
        });
      }
    });
  }

  @override
  void dispose() {
    _isDisposed = true;
    _requestToken++;
    _statusSub?.cancel();
    _durationSub?.cancel();
    _playerCompleteSub?.cancel();
    _pulseController.dispose();
    if (_audioService.isRecording) {
      _audioService.cancelRecording();
    }
    if (widget.audioService == null) {
      _audioService.dispose();
    }
    if (_ownsPlayer) {
      _audioPlayer.dispose();
    }
    super.dispose();
  }

  Future<void> _toggleRecording() async {
    if (_isProcessing) return;

    if (_uiState == VoiceInteractionState.speaking) {
      await _audioPlayer.stop();
      if (mounted) {
        setState(() => _uiState = VoiceInteractionState.idle);
      }
      return;
    }

    if (_uiState == VoiceInteractionState.recording) {
      await _stopRecording();
    } else {
      await _startRecording();
    }
  }

  Future<void> _startRecording() async {
    await _audioPlayer.stop();
    final hasPerm = await _audioService.hasPermission();
    if (!hasPerm) {
      if (mounted) {
        setState(() {
          _uiState = VoiceInteractionState.error;
          _errorMessage = 'Ứng dụng cần quyền micro để ghi âm giọng nói.';
        });
      }
      return;
    }

    if (mounted) {
      setState(() {
        _uiState = VoiceInteractionState.recording;
        _duration = Duration.zero;
        _aiResponse = null;
        _errorMessage = null;
      });
    }

    final path = await _audioService.startRecording();
    if (path == null && mounted) {
      setState(() {
        _uiState = VoiceInteractionState.error;
        _errorMessage = 'Khởi động ghi âm thất bại.';
      });
    }
  }

  Future<void> _stopRecording() async {
    final token = ++_requestToken;
    setState(() {
      _uiState = VoiceInteractionState.transcribing;
    });

    final path = await _audioService.stopRecording();
    if (_isDisposed || !mounted || token != _requestToken) return;

    if (path == null) {
      setState(() {
        _uiState = VoiceInteractionState.error;
        _errorMessage = 'Không tìm thấy file âm thanh sau khi dừng.';
      });
      return;
    }

    try {
      final response = await _aiService.processVoiceAudio(
        path,
        hallId: widget.hallId,
        onStateChanged: (nextState) {
          if (!_isDisposed && mounted && token == _requestToken) {
            setState(() {
              _uiState = nextState;
            });
          }
        },
      );
      if (_isDisposed || !mounted || token != _requestToken) return;

      await _handleAIResponse(response, token);
    } catch (e) {
      if (_isDisposed || !mounted || token != _requestToken) return;
      setState(() {
        _uiState = VoiceInteractionState.error;
        _errorMessage = 'Lỗi xử lý Voice AI: ${e.toString().replaceFirst('Exception: ', '')}';
      });
    }
  }

  Future<void> _confirmPendingAction() async {
    final transcript = _aiResponse?.transcript;
    if (transcript == null || transcript.trim().isEmpty || _isProcessing) return;

    final token = ++_requestToken;
    setState(() {
      _uiState = VoiceInteractionState.thinking;
      _errorMessage = null;
    });

    try {
      final response = await _aiService.sendTextCommand(
        transcript,
        hallId: widget.hallId,
        confirmAction: true,
        onStateChanged: (nextState) {
          if (!_isDisposed && mounted && token == _requestToken) {
            setState(() => _uiState = nextState);
          }
        },
      );
      if (_isDisposed || !mounted || token != _requestToken) return;
      await _handleAIResponse(response, token);
    } catch (e) {
      if (_isDisposed || !mounted || token != _requestToken) return;
      setState(() {
        _uiState = VoiceInteractionState.error;
        _errorMessage = 'Không thể xác nhận thao tác: $e';
      });
    }
  }

  Future<void> _handleAIResponse(VoiceAIResponse? response, int token) async {
    if (response == null) {
      setState(() {
        _uiState = VoiceInteractionState.idle;
      });
      return;
    }

    setState(() {
      _aiResponse = response;
    });

    if (response.action == 'stt_empty') {
      setState(() {
        _uiState = VoiceInteractionState.error;
        _errorMessage = response.replyText ?? 'Không nhận diện được giọng nói.';
      });
      return;
    }

    final audioBytes = response.audioBytes;
    if (audioBytes != null && audioBytes.isNotEmpty) {
      try {
        setState(() {
          _uiState = VoiceInteractionState.speaking;
        });
        await _audioPlayer.stop();
        await _audioPlayer.play(BytesSource(audioBytes, mimeType: 'audio/mpeg'));
        return;
      } catch (e) {
        if (_isDisposed || !mounted || token != _requestToken) return;
        setState(() {
          _uiState = VoiceInteractionState.error;
          _errorMessage = 'Không thể phát âm thanh phản hồi: $e';
        });
        return;
      }
    }

    setState(() {
      _uiState = VoiceInteractionState.idle;
    });
  }

  String _formatDuration(Duration d) {
    final minutes = d.inMinutes.remainder(60).toString().padLeft(2, '0');
    final seconds = d.inSeconds.remainder(60).toString().padLeft(2, '0');
    return '$minutes:$seconds';
  }

  @override
  Widget build(BuildContext context) {
    return Container(
      decoration: const BoxDecoration(
        color: AppColors.card,
        borderRadius: BorderRadius.vertical(top: Radius.circular(28)),
        boxShadow: [
          BoxShadow(
            color: Color.fromRGBO(0, 0, 0, 0.12),
            blurRadius: 24,
            offset: Offset(0, -6),
          ),
        ],
      ),
      padding: EdgeInsets.only(
        top: 16,
        left: 24,
        right: 24,
        bottom: MediaQuery.of(context).padding.bottom + 24,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Container(
            width: 40,
            height: 4,
            decoration: BoxDecoration(
              color: AppColors.border,
              borderRadius: BorderRadius.circular(2),
            ),
          ),
          const SizedBox(height: 16),
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Row(
                children: [
                  Container(
                    padding: const EdgeInsets.all(8),
                    decoration: BoxDecoration(
                      color: AppColors.accentTint,
                      borderRadius: BorderRadius.circular(10),
                    ),
                    child: const Icon(
                      Icons.auto_awesome,
                      color: AppColors.accent,
                      size: 20,
                    ),
                  ),
                  const SizedBox(width: 10),
                  const Text(
                    'Trợ lý giọng nói Alex',
                    style: TextStyle(
                      fontSize: 18,
                      fontWeight: FontWeight.w700,
                      color: AppColors.textMain,
                    ),
                  ),
                ],
              ),
              IconButton(
                icon: const Icon(Icons.close, color: AppColors.textSubtle),
                onPressed: () => Navigator.pop(context),
              ),
            ],
          ),
          const SizedBox(height: 20),
          _buildStatusDisplay(),
          const SizedBox(height: 24),
          _buildMicButton(),
          const SizedBox(height: 20),
          _buildResultDetails(),
        ],
      ),
    );
  }

  Widget _buildStatusDisplay() {
    switch (_uiState) {
      case VoiceInteractionState.idle:
        return const Column(
          children: [
            Text(
              'Sẵn sàng lắng nghe',
              style: TextStyle(
                fontSize: 16,
                fontWeight: FontWeight.w600,
                color: AppColors.textMain,
              ),
            ),
            SizedBox(height: 6),
            Text(
              'Chạm micro để nói chuyện với Alex (tối đa 30 giây)',
              style: TextStyle(fontSize: 13, color: AppColors.textMuted),
            ),
          ],
        );

      case VoiceInteractionState.recording:
        return Column(
          children: [
            Row(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                Container(
                  width: 10,
                  height: 10,
                  decoration: const BoxDecoration(
                    color: AppColors.danger,
                    shape: BoxShape.circle,
                  ),
                ),
                const SizedBox(width: 8),
                const Text(
                  'Đang thu âm...',
                  style: TextStyle(
                    fontSize: 15,
                    fontWeight: FontWeight.w600,
                    color: AppColors.danger,
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            Text(
              _formatDuration(_duration),
              style: const TextStyle(
                fontSize: 28,
                fontWeight: FontWeight.w700,
                fontFamily: 'monospace',
                color: AppColors.textMain,
                letterSpacing: 2,
              ),
            ),
            const SizedBox(height: 4),
            const Text(
              'Chạm lại vào micro để gửi',
              style: TextStyle(fontSize: 13, color: AppColors.textMuted),
            ),
          ],
        );

      case VoiceInteractionState.transcribing:
        return const Column(
          children: [
            Text(
              'Đang nhận diện giọng nói...',
              style: TextStyle(
                fontSize: 15,
                fontWeight: FontWeight.w600,
                color: AppColors.textMain,
              ),
            ),
            SizedBox(height: 4),
            Text(
              'PhoWhisper STT đang chuyển âm thanh thành văn bản',
              style: TextStyle(fontSize: 12, color: AppColors.textMuted),
            ),
          ],
        );

      case VoiceInteractionState.thinking:
        return const Column(
          children: [
            Text(
              'Alex đang suy nghĩ...',
              style: TextStyle(
                fontSize: 15,
                fontWeight: FontWeight.w600,
                color: AppColors.textMain,
              ),
            ),
            SizedBox(height: 4),
            Text(
              'Đang xử lý yêu cầu qua LangGraph & Qwen3-8B',
              style: TextStyle(fontSize: 12, color: AppColors.textMuted),
            ),
          ],
        );

      case VoiceInteractionState.synthesizing:
        return const Column(
          children: [
            Text(
              'Đang tạo giọng nói phản hồi...',
              style: TextStyle(
                fontSize: 15,
                fontWeight: FontWeight.w600,
                color: AppColors.textMain,
              ),
            ),
            SizedBox(height: 4),
            Text(
              'Đang tổng hợp âm thanh tiếng Việt',
              style: TextStyle(fontSize: 12, color: AppColors.textMuted),
            ),
          ],
        );

      case VoiceInteractionState.speaking:
        return Container(
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
          decoration: BoxDecoration(
            color: AppColors.accentTint,
            borderRadius: BorderRadius.circular(20),
            border: Border.all(color: AppColors.accentBorder),
          ),
          child: const Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(Icons.volume_up_rounded, size: 18, color: AppColors.accent),
              SizedBox(width: 8),
              Text(
                'Alex đang nói... (chạm để dừng)',
                style: TextStyle(
                  fontSize: 13,
                  fontWeight: FontWeight.w600,
                  color: AppColors.accent,
                ),
              ),
            ],
          ),
        );

      case VoiceInteractionState.error:
        return Column(
          children: [
            const Icon(Icons.error_outline, color: AppColors.danger, size: 28),
            const SizedBox(height: 8),
            Text(
              _errorMessage ?? 'Đã xảy ra lỗi khi xử lý giọng nói',
              textAlign: TextAlign.center,
              style: const TextStyle(
                fontSize: 14,
                color: AppColors.danger,
                fontWeight: FontWeight.w500,
              ),
            ),
          ],
        );
    }
  }

  Widget _buildMicButton() {
    final isRecording = _uiState == VoiceInteractionState.recording;
    final isSpeaking = _uiState == VoiceInteractionState.speaking;
    final isProcessing = _isProcessing;

    return Center(
      child: GestureDetector(
        onTap: isProcessing ? null : _toggleRecording,
        child: AnimatedBuilder(
          animation: _pulseAnimation,
          builder: (context, child) {
            final scale = isRecording ? _pulseAnimation.value : 1.0;
            return Stack(
              alignment: Alignment.center,
              children: [
                if (isRecording) ...[
                  Transform.scale(
                    scale: scale * 1.3,
                    child: Container(
                      width: 80,
                      height: 80,
                      decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        color: AppColors.danger.withValues(alpha: 0.15),
                      ),
                    ),
                  ),
                  Transform.scale(
                    scale: scale * 1.15,
                    child: Container(
                      width: 80,
                      height: 80,
                      decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        color: AppColors.danger.withValues(alpha: 0.25),
                      ),
                    ),
                  ),
                ],
                Container(
                  width: 80,
                  height: 80,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    gradient: LinearGradient(
                      colors: isRecording
                          ? [AppColors.danger, const Color(0xFFE11D48)]
                          : [AppColors.accent, const Color(0xFF0D9488)],
                      begin: Alignment.topLeft,
                      end: Alignment.bottomRight,
                    ),
                    boxShadow: [
                      BoxShadow(
                        color: (isRecording ? AppColors.danger : AppColors.accent)
                            .withValues(alpha: 0.35),
                        blurRadius: 18,
                        offset: const Offset(0, 6),
                      ),
                    ],
                  ),
                  child: Center(
                    child: AnimatedSwitcher(
                      duration: const Duration(milliseconds: 220),
                      child: isProcessing
                          ? const VoiceProcessingDots(
                              key: ValueKey('processing_dots'),
                              dotSize: 8,
                            )
                          : Icon(
                              isRecording
                                  ? Icons.stop_rounded
                                  : (isSpeaking
                                      ? Icons.volume_up_rounded
                                      : Icons.mic_rounded),
                              key: ValueKey('icon_$_uiState'),
                              color: Colors.white,
                              size: 38,
                            ),
                    ),
                  ),
                ),
              ],
            );
          },
        ),
      ),
    );
  }

  Widget _buildResultDetails() {
    final res = _aiResponse;
    if (res == null) {
      return const SizedBox.shrink();
    }

    return Container(
      width: double.infinity,
      margin: const EdgeInsets.only(top: 4),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: AppColors.subtle,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: AppColors.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if ((res.transcript ?? '').isNotEmpty) ...[
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Icon(Icons.record_voice_over_outlined,
                    size: 16, color: AppColors.textMuted),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    'Bạn: ${res.transcript}',
                    style: const TextStyle(
                      fontSize: 13,
                      fontWeight: FontWeight.w600,
                      color: AppColors.textMain,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
          ],
          if ((res.replyText ?? '').isNotEmpty)
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Icon(Icons.psychology_outlined,
                    size: 16, color: AppColors.accent),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    'Alex: ${res.replyText}',
                    style: const TextStyle(
                      fontSize: 13,
                      color: AppColors.textMain,
                    ),
                  ),
                ),
              ],
            ),
          if (res.requiresConfirmation && !_isProcessing) ...[
            const SizedBox(height: 10),
            Align(
              alignment: Alignment.centerRight,
              child: FilledButton.icon(
                onPressed: _confirmPendingAction,
                icon: const Icon(Icons.check, size: 16),
                label: const Text('Xác nhận thực hiện'),
              ),
            ),
          ],
        ],
      ),
    );
  }
}
