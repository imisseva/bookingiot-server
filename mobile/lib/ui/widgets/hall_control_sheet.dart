import 'room_voice_bubble.dart';
import 'dart:async';
import 'package:flutter/material.dart';
import '../../core/services/voice_ai_service.dart';
import '../../core/theme/app_theme.dart';
import '../../data/models/models.dart';
import '../view_models/app_view_model.dart';

class HallControlSheet extends StatefulWidget {
  final int hallId;
  final String hallName;
  final AppViewModel viewModel;

  const HallControlSheet({
    super.key,
    required this.hallId,
    required this.hallName,
    required this.viewModel,
  });

  static Future<void> show(
    BuildContext context, {
    required int hallId,
    required String hallName,
    required AppViewModel viewModel,
  }) {
    return Navigator.of(context).push(
      MaterialPageRoute(
        builder: (ctx) => HallControlSheet(
          hallId: hallId,
          hallName: hallName,
          viewModel: viewModel,
        ),
      ),
    );
  }

  @override
  State<HallControlSheet> createState() => _HallControlSheetState();
}

class _HallControlSheetState extends State<HallControlSheet> {
  bool _isLoading = true;
  bool _isRefreshing = false;
  HallDetailModel? _detail;
  HallModel? _hall;
  bool _canControl = false;
  String? _permissionError;
  DateTime _lastUpdated = DateTime.now();
  Timer? _pollingTimer;

  // Sliders state with debounce and rollback
  double _lightLevel = 0;
  double _confirmedLightLevel = 0;
  bool _isSendingLight = false;
  String _lightStatus = '';
  Timer? _lightDebounceTimer;
  int _lightSeq = 0;

  double _fanLevel = 0;
  double _confirmedFanLevel = 0;
  bool _isSendingFan = false;
  String _fanStatus = '';
  Timer? _fanDebounceTimer;
  int _fanSeq = 0;

  // Door control state
  bool _isSendingDoor = false;
  String _doorStatus = '';

  // Auto Mode
  bool _autoMode = true;
  bool _isTogglingAuto = false;

  // Config parameters
  int _emptyTimeoutMinutes = 3;
  double _tempThreshold = 25.0;
  int _tempStepPercent = 5;

  @override
  void initState() {
    super.initState();
    _findInitialHall();
    _loadHallData();
    // Fallback polling every 10 seconds to keep live sensor telemetry updated
    _pollingTimer = Timer.periodic(const Duration(seconds: 10), (_) {
      if (mounted && !_isLoading && !_isSendingLight && !_isSendingFan) {
        _refreshDataSilent();
      }
    });
  }

  @override
  void dispose() {
    _pollingTimer?.cancel();
    _lightDebounceTimer?.cancel();
    _fanDebounceTimer?.cancel();
    super.dispose();
  }

  void _findInitialHall() {
    try {
      _hall = widget.viewModel.halls.firstWhere((h) => h.id == widget.hallId);
      _canControl = _hall?.userCanControlNow ?? false;
    } catch (_) {}
  }

  Future<void> _loadHallData() async {
    setState(() {
      _isLoading = true;
      _permissionError = null;
    });

    final res = await widget.viewModel.fetchHallDetail(widget.hallId);
    if (!mounted) return;

    if (res != null) {
      setState(() {
        _detail = res;
        _hall = res.hall;
        _canControl = res.canControl;
        _lightLevel = res.lightLevel.toDouble().clamp(0, 100);
        _confirmedLightLevel = _lightLevel;
        _fanLevel = res.fanLevel.toDouble().clamp(0, 100);
        _confirmedFanLevel = _fanLevel;
        _lastUpdated = DateTime.now();
        _isLoading = false;
      });
    } else {
      setState(() {
        _isLoading = false;
        _permissionError = 'Không thể tải thông tin điều khiển phòng.';
      });
    }
  }

  void _handleVoiceResponse(VoiceAIResponse response) {
    if (!mounted) return;
    final data = response.data;
    if (data != null && data['ok'] == true) {
      final code = data['code']?.toString();
      if (code == 'executed' || code == 'already_at_target') {
        final device = data['device']?.toString();
        final rawLevel = data['level'];
        if (rawLevel is num) {
          final lv = rawLevel.toDouble().clamp(0.0, 100.0);
          setState(() {
            if (device == 'light') {
              _lightLevel = lv;
              _confirmedLightLevel = lv;
              _lightStatus = 'Đã cập nhật qua giọng nói (${lv.round()}%)';
            } else if (device == 'fan') {
              _fanLevel = lv;
              _confirmedFanLevel = lv;
              _fanStatus = 'Đã cập nhật qua giọng nói (${lv.round()}%)';
            }
          });
        }
      }
    }
    if (response.action == 'light_control' ||
        response.action == 'fan_control' ||
        response.action == 'door_unlock' ||
        response.action == 'iot_status') {
      _refreshDataSilent();
    }
  }

  Future<void> _refreshDataSilent() async {
    setState(() => _isRefreshing = true);
    final res = await widget.viewModel.fetchHallDetail(widget.hallId);
    if (!mounted) return;

    if (res != null) {
      setState(() {
        _detail = res;
        _canControl = res.canControl;
        // Only update sliders from server if user isn't currently dragging/sending
        if (!_isSendingLight && (_lightDebounceTimer == null || !_lightDebounceTimer!.isActive)) {
          _lightLevel = res.lightLevel.toDouble().clamp(0, 100);
          _confirmedLightLevel = _lightLevel;
        }
        if (!_isSendingFan && (_fanDebounceTimer == null || !_fanDebounceTimer!.isActive)) {
          _fanLevel = res.fanLevel.toDouble().clamp(0, 100);
          _confirmedFanLevel = _fanLevel;
        }
        _lastUpdated = DateTime.now();
        _isRefreshing = false;
      });
    } else {
      setState(() => _isRefreshing = false);
    }
  }

  void _onLightSliderChanged(double val) {
    if (!_canControl) return;
    setState(() {
      _lightLevel = val;
      _lightStatus = 'Đang chờ debounce...';
    });

    _lightDebounceTimer?.cancel();
    _lightDebounceTimer = Timer(const Duration(milliseconds: 350), () async {
      final currentSeq = ++_lightSeq;
      setState(() {
        _isSendingLight = true;
        _lightStatus = 'Đang gửi lệnh...';
      });

      final targetVal = val.round();
      final res = await widget.viewModel.sendHallIoTCommand(
        widget.hallId,
        'set_light_level',
        level: targetVal,
      );

      if (!mounted || currentSeq != _lightSeq) return;

      setState(() => _isSendingLight = false);

      if (res['ok'] == true) {
        setState(() {
          _confirmedLightLevel = targetVal.toDouble();
          _lightStatus = 'Đã gửi lệnh ($targetVal%)';
        });
      } else {
        // Rollback on error
        final isForbidden = res['statusCode'] == 403;
        setState(() {
          _lightLevel = _confirmedLightLevel;
          if (isForbidden) {
            _canControl = false;
            _permissionError = res['error'] ?? 'Hết quyền điều khiển phòng họp.';
            _lightStatus = 'Quyền bị từ chối (403)';
          } else {
            _lightStatus = 'Lỗi gửi lệnh: ${res['error'] ?? ''}';
          }
        });
      }
    });
  }

  void _onFanSliderChanged(double val) {
    if (!_canControl) return;
    setState(() {
      _fanLevel = val;
      _fanStatus = 'Đang chờ debounce...';
    });

    _fanDebounceTimer?.cancel();
    _fanDebounceTimer = Timer(const Duration(milliseconds: 350), () async {
      final currentSeq = ++_fanSeq;
      setState(() {
        _isSendingFan = true;
        _fanStatus = 'Đang gửi lệnh...';
      });

      final targetVal = val.round();
      final res = await widget.viewModel.sendHallIoTCommand(
        widget.hallId,
        'set_fan_level',
        level: targetVal,
      );

      if (!mounted || currentSeq != _fanSeq) return;

      setState(() => _isSendingFan = false);

      if (res['ok'] == true) {
        setState(() {
          _confirmedFanLevel = targetVal.toDouble();
          _fanStatus = 'Đã gửi lệnh ($targetVal%)';
        });
      } else {
        final isForbidden = res['statusCode'] == 403;
        setState(() {
          _fanLevel = _confirmedFanLevel;
          if (isForbidden) {
            _canControl = false;
            _permissionError = res['error'] ?? 'Hết quyền điều khiển phòng họp.';
            _fanStatus = 'Quyền bị từ chối (403)';
          } else {
            _fanStatus = 'Lỗi gửi lệnh: ${res['error'] ?? ''}';
          }
        });
      }
    });
  }

  Future<void> _handleDoorUnlock() async {
    if (!_canControl || _isSendingDoor) return;

    setState(() {
      _isSendingDoor = true;
      _doorStatus = 'Đang gửi lệnh mở cửa…';
    });

    final res = await widget.viewModel.sendHallIoTCommand(
      widget.hallId,
      'open_door',
    );

    if (!mounted) return;

    setState(() => _isSendingDoor = false);

    if (res['ok'] == true) {
      setState(() {
        _doorStatus = 'Đã gửi lệnh mở cửa';
      });
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Đã gửi lệnh mở cửa.'),
          backgroundColor: AppColors.accent,
          behavior: SnackBarBehavior.floating,
        ),
      );
    } else {
      final isForbidden = res['statusCode'] == 403;
      setState(() {
        if (isForbidden) {
          _canControl = false;
          _permissionError = res['error'] ?? 'Bạn không có quyền mở cửa phòng họp này.';
          _doorStatus = 'Quyền bị từ chối (403)';
        } else {
          _doorStatus = 'Lỗi: ${res['error'] ?? 'Không thể mở cửa'}';
        }
      });
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(res['error'] ?? 'Không thể kích hoạt mở cửa.'),
          backgroundColor: AppColors.danger,
          behavior: SnackBarBehavior.floating,
        ),
      );
    }
  }

  Future<void> _toggleAutoMode() async {
    if (!_canControl || _isTogglingAuto) return;

    setState(() => _isTogglingAuto = true);

    final res = await widget.viewModel.sendHallIoTCommand(
      widget.hallId,
      'toggle_auto_mode',
    );

    if (!mounted) return;

    setState(() => _isTogglingAuto = false);

    if (res['ok'] == true) {
      setState(() {
        _autoMode = res['auto_mode'] == true ? true : !_autoMode;
      });
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(res['message'] ?? 'Đã chuyển đổi chế độ Tự động hóa IoT.'),
          backgroundColor: AppColors.accent,
          behavior: SnackBarBehavior.floating,
        ),
      );
    } else {
      final isForbidden = res['statusCode'] == 403;
      if (isForbidden) {
        setState(() {
          _canControl = false;
          _permissionError = res['error'];
        });
      }
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(res['error'] ?? 'Không thể đổi chế độ tự động hóa.'),
          backgroundColor: AppColors.danger,
          behavior: SnackBarBehavior.floating,
        ),
      );
    }
  }

  void _showConfigSheet() {
    final timeoutCtrl = TextEditingController(text: _emptyTimeoutMinutes.toString());
    final tempCtrl = TextEditingController(text: _tempThreshold.toString());
    final stepCtrl = TextEditingController(text: _tempStepPercent.toString());
    bool isSaving = false;

    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setSheetState) => Container(
          padding: EdgeInsets.only(
            top: 20,
            left: 20,
            right: 20,
            bottom: MediaQuery.of(ctx).viewInsets.bottom + 24,
          ),
          decoration: const BoxDecoration(
            color: AppColors.card,
            borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Center(
                child: Container(
                  width: 36,
                  height: 4,
                  decoration: BoxDecoration(
                    color: AppColors.border,
                    borderRadius: BorderRadius.circular(2),
                  ),
                ),
              ),
              const SizedBox(height: 16),
              const Row(
                children: [
                  Icon(Icons.tune, size: 20, color: AppColors.primary),
                  SizedBox(width: 8),
                  Text(
                    'Cấu hình Tự Động Hóa IoT',
                    style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: AppColors.textMain),
                  ),
                ],
              ),
              const SizedBox(height: 16),

              // Empty timeout field
              TextField(
                controller: timeoutCtrl,
                keyboardType: TextInputType.number,
                decoration: const InputDecoration(
                  labelText: 'Thời gian tắt khi phòng trống (phút)',
                  helperText: 'Tự động tắt đèn/quạt khi PIR báo không có người',
                ),
              ),
              const SizedBox(height: 12),

              // Temperature threshold field
              TextField(
                controller: tempCtrl,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                decoration: const InputDecoration(
                  labelText: 'Ngưỡng nhiệt độ kích hoạt quạt (°C)',
                  helperText: 'Bật quạt khi nhiệt độ phòng vượt mức này',
                ),
              ),
              const SizedBox(height: 12),

              // Step percent field
              TextField(
                controller: stepCtrl,
                keyboardType: TextInputType.number,
                decoration: const InputDecoration(
                  labelText: 'Bước tăng tốc độ quạt (% / °C)',
                  helperText: 'Tăng tốc độ quạt thêm % cho mỗi độ C tăng thêm',
                ),
              ),
              const SizedBox(height: 20),

              Row(
                children: [
                  Expanded(
                    child: OutlinedButton(
                      onPressed: isSaving ? null : () => Navigator.of(ctx).pop(),
                      child: const Text('Hủy'),
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: ElevatedButton(
                      onPressed: isSaving
                          ? null
                          : () async {
                              final timeout = int.tryParse(timeoutCtrl.text.trim()) ?? 3;
                              final temp = double.tryParse(tempCtrl.text.trim()) ?? 25.0;
                              final step = int.tryParse(stepCtrl.text.trim()) ?? 5;

                              setSheetState(() => isSaving = true);
                              final res = await widget.viewModel.sendHallIoTCommand(
                                widget.hallId,
                                'update_config',
                                extraParams: {
                                  'empty_timeout_minutes': timeout.toString(),
                                  'temp_threshold': temp.toString(),
                                  'temp_step_percent': step.toString(),
                                },
                              );

                              if (ctx.mounted) {
                                Navigator.of(ctx).pop();
                              }

                              if (!mounted) return;

                              if (res['ok'] == true) {
                                setState(() {
                                  _emptyTimeoutMinutes = timeout;
                                  _tempThreshold = temp;
                                  _tempStepPercent = step;
                                });
                                ScaffoldMessenger.of(context).showSnackBar(
                                  const SnackBar(
                                    content: Text('Đã cập nhật thông số cấu hình tự động hóa.'),
                                    backgroundColor: AppColors.accent,
                                  ),
                                );
                              } else {
                                ScaffoldMessenger.of(context).showSnackBar(
                                  SnackBar(
                                    content: Text(res['error'] ?? 'Không thể cập nhật cấu hình.'),
                                    backgroundColor: AppColors.danger,
                                  ),
                                );
                              }
                            },
                      child: isSaving
                          ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
                          : const Text('Lưu cấu hình'),
                    ),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final hallName = _hall?.name ?? widget.hallName;
    final location = _hall?.location ?? 'Tòa nhà chính';
    final nodeOnline = _hall?.nodeOnline ?? false;
    final timeStr =
        '${_lastUpdated.hour.toString().padLeft(2, '0')}:${_lastUpdated.minute.toString().padLeft(2, '0')}:${_lastUpdated.second.toString().padLeft(2, '0')}';

    return Scaffold(
      backgroundColor: AppColors.canvas,
      body: SafeArea(
        child: Column(
          children: [
            // Header Bar
            Container(
              color: AppColors.card,
              padding: const EdgeInsets.fromLTRB(8, 10, 12, 10),
              child: Row(
                children: [
                  IconButton(
                    onPressed: () => Navigator.of(context).pop(),
                    icon: const Icon(Icons.arrow_back, size: 22, color: AppColors.textMain),
                    tooltip: 'Quay lại',
                  ),
                  Container(
                    padding: const EdgeInsets.all(8),
                    decoration: BoxDecoration(
                      color: AppColors.primary.withValues(alpha: 0.1),
                      borderRadius: BorderRadius.circular(10),
                    ),
                    child: const Icon(Icons.settings_remote, size: 20, color: AppColors.primary),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          hallName,
                          style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: AppColors.textMain),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
                        Row(
                          children: [
                            Text(location, style: const TextStyle(fontSize: 11, color: AppColors.textMuted)),
                            const SizedBox(width: 8),
                            Container(
                              width: 6,
                              height: 6,
                              decoration: BoxDecoration(
                                color: nodeOnline ? AppColors.accent : AppColors.textSubtle,
                                shape: BoxShape.circle,
                              ),
                            ),
                            const SizedBox(width: 4),
                            Text(
                              nodeOnline ? 'Node Online' : 'Node Offline',
                              style: TextStyle(
                                fontSize: 11,
                                fontWeight: FontWeight.w600,
                                color: nodeOnline ? AppColors.accent : AppColors.textSubtle,
                              ),
                            ),
                          ],
                        ),
                      ],
                    ),
                  ),
                  if (_isRefreshing)
                    const Padding(
                      padding: EdgeInsets.all(12),
                      child: SizedBox(
                        width: 16,
                        height: 16,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      ),
                    )
                  else
                    IconButton(
                      onPressed: _refreshDataSilent,
                      icon: const Icon(Icons.refresh, size: 20, color: AppColors.textMuted),
                      tooltip: 'Làm mới telemetry',
                    ),
                ],
              ),
            ),
            const Divider(height: 1, color: AppColors.border),

          // Body
          Expanded(
            child: Stack(fit: StackFit.expand, children: [
                _isLoading
                ? const Center(child: CircularProgressIndicator(strokeWidth: 2))
                : ListView(
                    padding: const EdgeInsets.all(20),
                    children: [
                      // Permission Warning Banner if unauthorized
                      if (!_canControl) ...[
                        Container(
                          padding: const EdgeInsets.all(12),
                          decoration: BoxDecoration(
                            color: const Color(0xFFFEF2F2),
                            borderRadius: BorderRadius.circular(12),
                            border: Border.all(color: const Color(0xFFFECDD3)),
                          ),
                          child: Row(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              const Icon(Icons.lock_outline, size: 18, color: AppColors.danger),
                              const SizedBox(width: 10),
                              Expanded(
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    const Text(
                                      'Không có quyền điều khiển thiết bị',
                                      style: TextStyle(
                                        fontSize: 13,
                                        fontWeight: FontWeight.w700,
                                        color: AppColors.danger,
                                      ),
                                    ),
                                    const SizedBox(height: 2),
                                    Text(
                                      _permissionError ??
                                          'Chỉ Người chủ trì cuộc họp (trong khung giờ, sớm tối đa 30 phút) hoặc Admin mới được phép điều khiển phần cứng IoT.',
                                      style: const TextStyle(fontSize: 11, color: AppColors.textMain),
                                    ),
                                  ],
                                ),
                              ),
                            ],
                          ),
                        ),
                        const SizedBox(height: 16),
                      ],

                      // Sensor Telemetry Card
                      _buildSensorsCard(timeStr),
                      const SizedBox(height: 16),

                      // Lighting Slider Card
                      _buildSliderCard(
                        title: 'Đèn Chiếu Sáng PWM',
                        icon: Icons.lightbulb_outline,
                        iconColor: const Color(0xFFF59E0B),
                        value: _lightLevel,
                        statusText: _lightStatus,
                        isSending: _isSendingLight,
                        unit: '%',
                        onChanged: _canControl ? _onLightSliderChanged : null,
                      ),
                      const SizedBox(height: 14),

                      // Fan Slider Card
                      _buildSliderCard(
                        title: 'Quạt Làm Mát DC PWM',
                        icon: Icons.mode_fan_off_outlined,
                        iconColor: const Color(0xFF0284C7),
                        value: _fanLevel,
                        statusText: _fanStatus,
                        isSending: _isSendingFan,
                        unit: '%',
                        onChanged: _canControl ? _onFanSliderChanged : null,
                      ),
                      const SizedBox(height: 14),

                      // Door Lock Relay Card
                      Container(
                        padding: const EdgeInsets.all(16),
                        decoration: BoxDecoration(
                          color: AppColors.card,
                          borderRadius: BorderRadius.circular(16),
                          border: Border.all(color: AppColors.border),
                        ),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Row(
                              mainAxisAlignment: MainAxisAlignment.spaceBetween,
                              children: [
                                const Row(
                                  children: [
                                    Icon(Icons.door_sliding_outlined, size: 20, color: AppColors.primary),
                                    SizedBox(width: 8),
                                    Text(
                                      'Điều khiển cửa',
                                      style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: AppColors.textMain),
                                    ),
                                  ],
                                ),
                                if (_doorStatus.isNotEmpty)
                                  Text(
                                    _doorStatus,
                                    style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w600, color: AppColors.accent),
                                  ),
                              ],
                            ),
                            const SizedBox(height: 12),
                            SizedBox(
                              width: double.infinity,
                              height: 44,
                              child: ElevatedButton.icon(
                                onPressed: (_canControl && !_isSendingDoor) ? _handleDoorUnlock : null,
                                icon: _isSendingDoor
                                    ? const SizedBox(
                                        width: 16,
                                        height: 16,
                                        child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                                      )
                                    : const Icon(Icons.lock_open, size: 18),
                                label: const Text('Mở cửa'),
                                style: ElevatedButton.styleFrom(
                                  backgroundColor: AppColors.primary,
                                  foregroundColor: Colors.white,
                                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(height: 14),

                      // Automation Mode & Config
                      Container(
                        padding: const EdgeInsets.all(16),
                        decoration: BoxDecoration(
                          color: AppColors.card,
                          borderRadius: BorderRadius.circular(16),
                          border: Border.all(color: AppColors.border),
                        ),
                        child: Column(
                          children: [
                            Row(
                              mainAxisAlignment: MainAxisAlignment.spaceBetween,
                              children: [
                                const Row(
                                  children: [
                                    Icon(Icons.auto_awesome, size: 20, color: Color(0xFF8B5CF6)),
                                    SizedBox(width: 8),
                                    Text(
                                      'Tự động hóa IoT',
                                      style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: AppColors.textMain),
                                    ),
                                  ],
                                ),
                                Switch.adaptive(
                                  value: _autoMode,
                                  activeTrackColor: AppColors.accent,
                                  onChanged: _canControl ? (_) => _toggleAutoMode() : null,
                                ),
                              ],
                            ),
                            const SizedBox(height: 6),
                            const Text(
                              'Khi bật, hệ thống sẽ tự động điều chỉnh quạt theo nhiệt độ cảm biến và tự tắt đèn/quạt khi phòng không có người.',
                              style: TextStyle(fontSize: 11, color: AppColors.textMuted),
                            ),
                            const SizedBox(height: 12),
                            SizedBox(
                              width: double.infinity,
                              child: OutlinedButton.icon(
                                onPressed: _canControl ? _showConfigSheet : null,
                                icon: const Icon(Icons.tune, size: 16),
                                label: const Text('Điều chỉnh thông số tự động hóa'),
                                style: OutlinedButton.styleFrom(
                                  side: const BorderSide(color: AppColors.border),
                                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(height: 14),

                      // Real Alerts Section from Backend
                      _buildAlertsSection(),

                      const SizedBox(height: 14),

                      // Real Commands History Section from Backend
                      _buildCommandsSection(),

                      const SizedBox(height: 72),
                    ],
                  ),
                  if (!_isLoading && _detail?.checkedIn == true)
                    RoomVoiceBubble(
                      hallId: widget.hallId,
                      viewModel: widget.viewModel,
                      onVoiceResponse: _handleVoiceResponse,
                    ),
                ]),
          ),
        ],
        ),
      ),
    );
  }

  Widget _buildSensorsCard(String timeStr) {
    final sensors = _detail?.sensors;
    final temp = sensors?.temperature ?? 26.0;
    final hum = sensors?.humidity ?? 60.0;
    final occ = sensors?.occupancy ?? 0;
    final fire = sensors?.fireDetected ?? false;

    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: AppColors.card,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: AppColors.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              const Row(
                children: [
                  Icon(Icons.sensors, size: 18, color: AppColors.primary),
                  SizedBox(width: 8),
                  Text(
                    'Cảm Biến Môi Trường Trực Tiếp',
                    style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: AppColors.textMain),
                  ),
                ],
              ),
              Text(
                'Cập nhật: $timeStr',
                style: const TextStyle(fontSize: 10, color: AppColors.textSubtle),
              ),
            ],
          ),
          const SizedBox(height: 12),
          Row(
            children: [
              _buildSensorMetric(Icons.thermostat, const Color(0xFFEF4444), 'Nhiệt độ', '$temp°C'),
              const SizedBox(width: 8),
              _buildSensorMetric(Icons.water_drop, const Color(0xFF0284C7), 'Độ ẩm', '$hum%'),
              const SizedBox(width: 8),
              _buildSensorMetric(Icons.people_outline, const Color(0xFF10B981), 'Người trong phòng', '$occ'),
              const SizedBox(width: 8),
              _buildSensorMetric(
                Icons.local_fire_department,
                fire ? AppColors.danger : AppColors.accent,
                'Báo cháy',
                fire ? 'CẢNH BÁO' : 'An toàn',
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _buildSensorMetric(IconData icon, Color color, String title, String value) {
    return Expanded(
      child: Container(
        padding: const EdgeInsets.symmetric(vertical: 10, horizontal: 4),
        decoration: BoxDecoration(
          color: AppColors.subtle,
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: AppColors.border),
        ),
        child: Column(
          children: [
            Icon(icon, size: 16, color: color),
            const SizedBox(height: 3),
            Text(
              title,
              style: const TextStyle(fontSize: 9, color: AppColors.textSubtle),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
            const SizedBox(height: 2),
            Text(
              value,
              style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w700, color: AppColors.textMain),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildSliderCard({
    required String title,
    required IconData icon,
    required Color iconColor,
    required double value,
    required String statusText,
    required bool isSending,
    required String unit,
    required ValueChanged<double>? onChanged,
  }) {
    final enabled = onChanged != null;

    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: AppColors.card,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: AppColors.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Row(
                children: [
                  Icon(icon, size: 20, color: iconColor),
                  const SizedBox(width: 8),
                  Text(
                    title,
                    style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: AppColors.textMain),
                  ),
                ],
              ),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                decoration: BoxDecoration(
                  color: enabled ? AppColors.accentTint : AppColors.subtle,
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Text(
                  '${value.round()}$unit',
                  style: TextStyle(
                    fontSize: 13,
                    fontWeight: FontWeight.w700,
                    color: enabled ? AppColors.accent : AppColors.textSubtle,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          SliderTheme(
            data: SliderTheme.of(context).copyWith(
              trackHeight: 6,
              activeTrackColor: enabled ? AppColors.primary : AppColors.border,
              inactiveTrackColor: AppColors.border,
              thumbColor: enabled ? AppColors.primary : AppColors.textSubtle,
              thumbShape: const RoundSliderThumbShape(enabledThumbRadius: 10),
              overlayShape: const RoundSliderOverlayShape(overlayRadius: 20),
            ),
            child: Slider(
              value: value,
              min: 0,
              max: 100,
              onChanged: enabled ? onChanged : null,
            ),
          ),
          if (isSending || statusText.isNotEmpty) Center(
            child: isSending
                ? const SizedBox(
                  width: 12,
                  height: 12,
                  child: CircularProgressIndicator(strokeWidth: 1.5),
                )
              : Text(
                  statusText,
                  style: TextStyle(
                    fontSize: 10,
                    fontWeight: FontWeight.w500,
                    color: statusText.contains('Lỗi') || statusText.contains('403')
                        ? AppColors.danger
                        : AppColors.accent,
                  ),
                ),
          ),
        ],
      ),
    );
  }

  Widget _buildAlertsSection() {
    final alerts = _detail?.alerts ?? [];
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: AppColors.card,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: AppColors.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Icon(Icons.shield_outlined, size: 18, color: AppColors.primary),
              const SizedBox(width: 8),
              const Text(
                'Cảnh báo an toàn',
                style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: AppColors.textMain),
              ),
              const Spacer(),
              if (alerts.isNotEmpty)
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                  decoration: BoxDecoration(
                    color: AppColors.dangerBg,
                    borderRadius: BorderRadius.circular(10),
                    border: Border.all(color: AppColors.danger.withValues(alpha: 0.3)),
                  ),
                  child: Text(
                    '${alerts.length} sự kiện',
                    style: const TextStyle(fontSize: 10, fontWeight: FontWeight.w600, color: AppColors.danger),
                  ),
                ),
            ],
          ),
          const SizedBox(height: 10),
          if (alerts.isEmpty)
            Container(
              width: double.infinity,
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
              decoration: BoxDecoration(
                color: AppColors.subtle,
                borderRadius: BorderRadius.circular(10),
              ),
              child: const Row(
                children: [
                  Icon(Icons.check_circle_outline, size: 16, color: AppColors.accent),
                  SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      'Hệ thống an toàn • Không có cảnh báo bất thường',
                      style: TextStyle(fontSize: 11, color: AppColors.textMuted),
                    ),
                  ),
                ],
              ),
            )
          else
            _historyPages(alerts.map(_buildAlertCard).toList()),
        ],
      ),
    );
  }

  Widget _historyPages(List<Widget> cards) {
    return Column(children: [
      LayoutBuilder(builder: (context, constraints) => SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          for (var start = 0; start < cards.length; start += 4)
            SizedBox(width: constraints.maxWidth,
              child: Column(children: cards.skip(start).take(4).toList())),
        ]),
      )),
      if (cards.length > 4)
        const Text('Vuốt ngang để xem thêm', style: TextStyle(fontSize: 11, color: AppColors.textMuted)),
    ]);
  }

  Widget _buildAlertCard(IoTAlertModel alt) {
    final isCritical = alt.severity.toLowerCase() == 'critical';
    final isWarning = alt.severity.toLowerCase() == 'warning';
    final badgeColor = isCritical ? AppColors.danger : (isWarning ? AppColors.warning : AppColors.accent);
    final badgeBg = isCritical ? AppColors.dangerBg : (isWarning ? AppColors.warningBg : AppColors.accentTint);

    return Container(
      margin: const EdgeInsets.only(bottom: 8),
      padding: const EdgeInsets.all(10),
      decoration: BoxDecoration(
        color: badgeBg,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: badgeColor.withValues(alpha: 0.3)),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(
            isCritical ? Icons.error_outline : Icons.warning_amber_rounded,
            size: 16,
            color: badgeColor,
          ),
          const SizedBox(width: 8),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  alt.message.isNotEmpty ? alt.message : alt.alertType,
                  style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: badgeColor),
                ),
                const SizedBox(height: 2),
                Text(
                  '${alt.detectedAt}${alt.isResolved ? ' • Đã xử lý' : ' • Chưa xử lý'}',
                  style: const TextStyle(fontSize: 10, color: AppColors.textSubtle),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildCommandsSection() {
    final commands = _detail?.commands ?? [];
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: AppColors.card,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: AppColors.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Icon(Icons.history_rounded, size: 18, color: AppColors.primary),
              const SizedBox(width: 8),
              const Text(
                'Lịch sử lệnh điều khiển gần đây',
                style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: AppColors.textMain),
              ),
              const Spacer(),
              if (commands.isNotEmpty)
                Text(
                  '${commands.length} lệnh',
                  style: const TextStyle(fontSize: 11, color: AppColors.textSubtle),
                ),
            ],
          ),
          const SizedBox(height: 10),
          if (commands.isEmpty)
            Container(
              width: double.infinity,
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
              decoration: BoxDecoration(
                color: AppColors.subtle,
                borderRadius: BorderRadius.circular(10),
              ),
              child: const Text(
                'Chưa có lệnh điều khiển nào được ghi nhận gần đây.',
                style: TextStyle(fontSize: 11, color: AppColors.textMuted),
              ),
            )
          else
            _historyPages(commands.map((cmd) {
              final status = cmd.status.toUpperCase();
              final isSuccess = status == 'APPLIED' || status == 'ACKED';
              final isFailed = status == 'FAILED' || status == 'TIMEOUT';
              final statusColor = isSuccess ? AppColors.accent : (isFailed ? AppColors.danger : AppColors.textMuted);
              final statusBg = isSuccess ? AppColors.accentTint : (isFailed ? AppColors.dangerBg : AppColors.subtle);

              return Container(
                margin: const EdgeInsets.only(bottom: 6),
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
                decoration: BoxDecoration(
                  color: AppColors.subtle,
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Row(
                  children: [
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            cmd.description,
                            style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w600, color: AppColors.textMain),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                          ),
                          const SizedBox(height: 2),
                          Text(
                            '${cmd.source} • ${cmd.createdAt}',
                            style: const TextStyle(fontSize: 9, color: AppColors.textSubtle),
                          ),
                        ],
                      ),
                    ),
                    const SizedBox(width: 8),
                    Container(
                      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                      decoration: BoxDecoration(
                        color: statusBg,
                        borderRadius: BorderRadius.circular(4),
                      ),
                      child: Text(
                        status,
                        style: TextStyle(fontSize: 9, fontWeight: FontWeight.w700, color: statusColor),
                      ),
                    ),
                  ],
                ),
              );
            }).toList()),
        ],
      ),
    );
  }
}
