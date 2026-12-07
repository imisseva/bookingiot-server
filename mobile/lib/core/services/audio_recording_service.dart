import 'dart:async';
import 'dart:io';
import 'package:flutter/foundation.dart';
import 'package:path_provider/path_provider.dart';
import 'package:record/record.dart';

enum RecordingStatus { idle, recording, stopped, error }

abstract class AudioRecordingService {
  RecordingStatus get status;
  bool get isRecording;
  Duration get currentDuration;
  Stream<RecordingStatus> get statusStream;
  Stream<Duration> get durationStream;

  Future<bool> hasPermission();
  Future<String?> startRecording();
  Future<String?> stopRecording();
  Future<void> cancelRecording();
  void dispose();
}

class DefaultAudioRecordingService implements AudioRecordingService {
  final AudioRecorder _audioRecorder;
  final StreamController<RecordingStatus> _statusController =
      StreamController<RecordingStatus>.broadcast();
  final StreamController<Duration> _durationController =
      StreamController<Duration>.broadcast();

  RecordingStatus _status = RecordingStatus.idle;
  Duration _currentDuration = Duration.zero;
  Timer? _durationTimer;
  String? _currentRecordingPath;

  DefaultAudioRecordingService({AudioRecorder? audioRecorder})
      : _audioRecorder = audioRecorder ?? AudioRecorder();

  @override
  RecordingStatus get status => _status;

  @override
  bool get isRecording => _status == RecordingStatus.recording;

  @override
  Duration get currentDuration => _currentDuration;

  @override
  Stream<RecordingStatus> get statusStream => _statusController.stream;

  @override
  Stream<Duration> get durationStream => _durationController.stream;

  void _setStatus(RecordingStatus newStatus) {
    _status = newStatus;
    if (!_statusController.isClosed) {
      _statusController.add(newStatus);
    }
  }

  @override
  Future<bool> hasPermission() async {
    try {
      return await _audioRecorder.hasPermission();
    } catch (e) {
      debugPrint('[AudioRecordingService] Error checking permission: $e');
      return false;
    }
  }

  @override
  Future<String?> startRecording() async {
    try {
      final permitted = await hasPermission();
      if (!permitted) {
        _setStatus(RecordingStatus.error);
        return null;
      }

      final tempDir = await getTemporaryDirectory();
      final timestamp = DateTime.now().millisecondsSinceEpoch;
      final filePath = '${tempDir.path}/voice_ai_$timestamp.m4a';

      const config = RecordConfig(
        encoder: AudioEncoder.aacLc,
        bitRate: 128000,
        sampleRate: 44100,
      );

      await _audioRecorder.start(config, path: filePath);
      _currentRecordingPath = filePath;
      _currentDuration = Duration.zero;
      _setStatus(RecordingStatus.recording);

      _durationTimer?.cancel();
      _durationTimer = Timer.periodic(const Duration(seconds: 1), (timer) {
        _currentDuration += const Duration(seconds: 1);
        if (!_durationController.isClosed) {
          _durationController.add(_currentDuration);
        }
      });

      return filePath;
    } catch (e) {
      debugPrint('[AudioRecordingService] Error starting recording: $e');
      _setStatus(RecordingStatus.error);
      return null;
    }
  }

  @override
  Future<String?> stopRecording() async {
    try {
      _durationTimer?.cancel();
      _durationTimer = null;

      final recordedPath = await _audioRecorder.stop();
      final path = recordedPath ?? _currentRecordingPath;
      _setStatus(RecordingStatus.stopped);
      _currentRecordingPath = null;
      return path;
    } catch (e) {
      debugPrint('[AudioRecordingService] Error stopping recording: $e');
      _setStatus(RecordingStatus.error);
      return null;
    }
  }

  @override
  Future<void> cancelRecording() async {
    try {
      _durationTimer?.cancel();
      _durationTimer = null;

      await _audioRecorder.cancel();
      if (_currentRecordingPath != null) {
        final file = File(_currentRecordingPath!);
        if (await file.exists()) {
          await file.delete();
        }
      }
      _currentRecordingPath = null;
      _setStatus(RecordingStatus.idle);
    } catch (e) {
      debugPrint('[AudioRecordingService] Error cancelling recording: $e');
      _setStatus(RecordingStatus.error);
    }
  }

  @override
  void dispose() {
    _durationTimer?.cancel();
    _audioRecorder.dispose();
    _statusController.close();
    _durationController.close();
  }
}
