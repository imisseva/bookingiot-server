import 'package:flutter/material.dart';
import '../../core/theme/app_theme.dart';
import '../view_models/app_view_model.dart';

class ExcuseDialog extends StatefulWidget {
  final String token;
  final String meetingTitle;
  final AppViewModel viewModel;
  final VoidCallback? onSuccess;

  const ExcuseDialog({
    super.key,
    required this.token,
    required this.meetingTitle,
    required this.viewModel,
    this.onSuccess,
  });

  static Future<void> show(
    BuildContext context, {
    required String token,
    required String meetingTitle,
    required AppViewModel viewModel,
    VoidCallback? onSuccess,
  }) {
    return showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (ctx) => ExcuseDialog(
        token: token,
        meetingTitle: meetingTitle,
        viewModel: viewModel,
        onSuccess: onSuccess,
      ),
    );
  }

  @override
  State<ExcuseDialog> createState() => _ExcuseDialogState();
}

class _ExcuseDialogState extends State<ExcuseDialog> {
  String _excuseKind = 'LATE'; // 'LATE' or 'ABSENT'
  final _reasonController = TextEditingController();
  bool _isSubmitting = false;
  String? _errorMessage;

  final List<String> _quickReasonsLate = [
    'Kẹt xe khoảng 15 phút',
    'Bận đột xuất 10-15 phút',
    'Chưa hoàn tất ca trước',
    'Vấn đề phương tiện đi lại',
  ];

  final List<String> _quickReasonsAbsent = [
    'Bận lịch công tác đột xuất',
    'Trùng lịch họp khẩn cấp',
    'Nghỉ ốm / việc cá nhân',
    'Bận tiếp đoàn khách hàng',
  ];

  @override
  void dispose() {
    _reasonController.dispose();
    super.dispose();
  }

  Future<void> _handleSubmit() async {
    final reason = _reasonController.text.trim();
    if (reason.isEmpty) {
      setState(() {
        _errorMessage = 'Vui lòng nhập lý do cụ thể trước khi gửi.';
      });
      return;
    }

    setState(() {
      _isSubmitting = true;
      _errorMessage = null;
    });

    final res = await widget.viewModel.submitExcuse(
      widget.token,
      _excuseKind,
      reason,
    );

    if (!mounted) return;

    setState(() => _isSubmitting = false);

    if (res['ok'] == true) {
      Navigator.of(context).pop();
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            _excuseKind == 'ABSENT'
                ? 'Đã gửi lý do xin phép vắng mặt thành công.'
                : 'Đã gửi lý do xin phép đi trễ thành công.',
          ),
          backgroundColor: AppColors.accent,
          behavior: SnackBarBehavior.floating,
        ),
      );
      widget.onSuccess?.call();
    } else {
      setState(() {
        _errorMessage = res['error'] ?? 'Không thể gửi lý do. Vui lòng thử lại.';
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final quickReasons = _excuseKind == 'LATE' ? _quickReasonsLate : _quickReasonsAbsent;

    return Container(
      padding: EdgeInsets.only(
        top: 20,
        left: 20,
        right: 20,
        bottom: MediaQuery.of(context).viewInsets.bottom + 24,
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
          Row(
            children: [
              Container(
                padding: const EdgeInsets.all(8),
                decoration: BoxDecoration(
                  color: const Color(0xFFFEF3C7),
                  borderRadius: BorderRadius.circular(10),
                ),
                child: const Icon(Icons.schedule_send, size: 20, color: Color(0xFFD97706)),
              ),
              const SizedBox(width: 10),
              const Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Báo đi trễ / Xin phép vắng',
                      style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: AppColors.textMain),
                    ),
                    Text(
                      'Thông tin sẽ được ghi nhận vào biên bản điểm danh',
                      style: TextStyle(fontSize: 11, color: AppColors.textMuted),
                    ),
                  ],
                ),
              ),
            ],
          ),
          const SizedBox(height: 16),

          // Selection segment: LATE vs ABSENT
          Container(
            padding: const EdgeInsets.all(4),
            decoration: BoxDecoration(
              color: AppColors.subtle,
              borderRadius: BorderRadius.circular(12),
              border: Border.all(color: AppColors.border),
            ),
            child: Row(
              children: [
                Expanded(
                  child: InkWell(
                    onTap: _isSubmitting
                        ? null
                        : () {
                            setState(() {
                              _excuseKind = 'LATE';
                              _errorMessage = null;
                            });
                          },
                    borderRadius: BorderRadius.circular(8),
                    child: Container(
                      padding: const EdgeInsets.symmetric(vertical: 9),
                      decoration: BoxDecoration(
                        color: _excuseKind == 'LATE' ? Colors.white : Colors.transparent,
                        borderRadius: BorderRadius.circular(8),
                        boxShadow: _excuseKind == 'LATE'
                            ? [
                                BoxShadow(
                                  color: Colors.black.withValues(alpha: 0.05),
                                  blurRadius: 4,
                                  offset: const Offset(0, 2),
                                ),
                              ]
                            : null,
                      ),
                      child: Row(
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          Icon(
                            Icons.access_time_filled,
                            size: 15,
                            color: _excuseKind == 'LATE' ? const Color(0xFFD97706) : AppColors.textMuted,
                          ),
                          const SizedBox(width: 6),
                          Text(
                            'Xin phép đi trễ',
                            style: TextStyle(
                              fontSize: 12,
                              fontWeight: _excuseKind == 'LATE' ? FontWeight.w700 : FontWeight.w500,
                              color: _excuseKind == 'LATE' ? AppColors.textMain : AppColors.textMuted,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
                Expanded(
                  child: InkWell(
                    onTap: _isSubmitting
                        ? null
                        : () {
                            setState(() {
                              _excuseKind = 'ABSENT';
                              _errorMessage = null;
                            });
                          },
                    borderRadius: BorderRadius.circular(8),
                    child: Container(
                      padding: const EdgeInsets.symmetric(vertical: 9),
                      decoration: BoxDecoration(
                        color: _excuseKind == 'ABSENT' ? Colors.white : Colors.transparent,
                        borderRadius: BorderRadius.circular(8),
                        boxShadow: _excuseKind == 'ABSENT'
                            ? [
                                BoxShadow(
                                  color: Colors.black.withValues(alpha: 0.05),
                                  blurRadius: 4,
                                  offset: const Offset(0, 2),
                                ),
                              ]
                            : null,
                      ),
                      child: Row(
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          Icon(
                            Icons.event_busy,
                            size: 15,
                            color: _excuseKind == 'ABSENT' ? AppColors.danger : AppColors.textMuted,
                          ),
                          const SizedBox(width: 6),
                          Text(
                            'Xin phép vắng mặt',
                            style: TextStyle(
                              fontSize: 12,
                              fontWeight: _excuseKind == 'ABSENT' ? FontWeight.w700 : FontWeight.w500,
                              color: _excuseKind == 'ABSENT' ? AppColors.textMain : AppColors.textMuted,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 14),

          // Quick suggestion chips
          Text(
            'Gợi ý lý do nhanh:',
            style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w600, color: AppColors.textSubtle),
          ),
          const SizedBox(height: 6),
          Wrap(
            spacing: 8,
            runSpacing: 6,
            children: quickReasons.map((r) {
              final isSelected = _reasonController.text == r;
              return InkWell(
                onTap: _isSubmitting
                    ? null
                    : () {
                        setState(() {
                          _reasonController.text = r;
                          _errorMessage = null;
                        });
                      },
                borderRadius: BorderRadius.circular(999),
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
                  decoration: BoxDecoration(
                    color: isSelected ? AppColors.accentTint : AppColors.subtle,
                    borderRadius: BorderRadius.circular(999),
                    border: Border.all(
                      color: isSelected ? AppColors.accent : AppColors.border,
                    ),
                  ),
                  child: Text(
                    r,
                    style: TextStyle(
                      fontSize: 11,
                      fontWeight: FontWeight.w600,
                      color: isSelected ? AppColors.accent : AppColors.textMain,
                    ),
                  ),
                ),
              );
            }).toList(),
          ),
          const SizedBox(height: 12),

          // Reason TextField
          TextField(
            controller: _reasonController,
            enabled: !_isSubmitting,
            maxLines: 3,
            decoration: InputDecoration(
              hintText: _excuseKind == 'LATE'
                  ? 'Nhập lý do đi trễ (ví dụ: Kẹt xe khoảng 15 phút...)'
                  : 'Nhập lý do vắng mặt (ví dụ: Bận lịch công tác đột xuất...)',
              contentPadding: const EdgeInsets.all(12),
            ),
            style: const TextStyle(fontSize: 13),
            onChanged: (_) {
              if (_errorMessage != null) {
                setState(() => _errorMessage = null);
              }
            },
          ),

          if (_errorMessage != null) ...[
            const SizedBox(height: 8),
            Row(
              children: [
                const Icon(Icons.error_outline, size: 14, color: AppColors.danger),
                const SizedBox(width: 6),
                Expanded(
                  child: Text(
                    _errorMessage!,
                    style: const TextStyle(fontSize: 12, color: AppColors.danger, fontWeight: FontWeight.w500),
                  ),
                ),
              ],
            ),
          ],
          const SizedBox(height: 20),

          // Action buttons
          Row(
            children: [
              Expanded(
                child: OutlinedButton(
                  onPressed: _isSubmitting ? null : () => Navigator.of(context).pop(),
                  style: OutlinedButton.styleFrom(
                    minimumSize: const Size(0, 44),
                    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                  ),
                  child: const Text('Hủy'),
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: ElevatedButton(
                  onPressed: _isSubmitting ? null : _handleSubmit,
                  style: ElevatedButton.styleFrom(
                    backgroundColor: _excuseKind == 'ABSENT' ? AppColors.danger : const Color(0xFFD97706),
                    foregroundColor: Colors.white,
                    minimumSize: const Size(0, 44),
                    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                  ),
                  child: _isSubmitting
                      ? const SizedBox(
                          width: 18,
                          height: 18,
                          child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                        )
                      : Text(
                          _excuseKind == 'ABSENT' ? 'Gửi báo vắng' : 'Gửi báo trễ',
                          style: const TextStyle(fontWeight: FontWeight.w700),
                        ),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}
