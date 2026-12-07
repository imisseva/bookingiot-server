import 'package:flutter/material.dart';
import '../../core/theme/app_theme.dart';
import '../../data/models/models.dart';
import '../view_models/app_view_model.dart';
import 'excuse_dialog.dart';

class InvitationDetailSheet extends StatefulWidget {
  final String token;
  final InvitationModel? initialInvitation;
  final AppViewModel viewModel;

  const InvitationDetailSheet({
    super.key,
    required this.token,
    this.initialInvitation,
    required this.viewModel,
  });

  static Future<void> show(
    BuildContext context, {
    required String token,
    InvitationModel? invitation,
    required AppViewModel viewModel,
  }) {
    return showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (ctx) => InvitationDetailSheet(
        token: token,
        initialInvitation: invitation,
        viewModel: viewModel,
      ),
    );
  }

  @override
  State<InvitationDetailSheet> createState() => _InvitationDetailSheetState();
}

class _InvitationDetailSheetState extends State<InvitationDetailSheet> {
  InvitationModel? _invitation;
  bool _isLoading = false;
  bool _isResponding = false;
  String? _errorMessage;

  @override
  void initState() {
    super.initState();
    _invitation = widget.initialInvitation;
    if (_invitation == null) {
      _loadInvitation();
    }
  }

  Future<void> _loadInvitation() async {
    setState(() {
      _isLoading = true;
      _errorMessage = null;
    });

    // Check memory first
    InvitationModel? found;
    try {
      found = widget.viewModel.invitations.firstWhere((i) => i.token == widget.token);
    } catch (_) {}

    if (found != null) {
      if (mounted) {
        setState(() {
          _invitation = found;
          _isLoading = false;
        });
      }
      return;
    }

    // Refresh from backend if not found in memory
    await widget.viewModel.refreshData();
    if (!mounted) return;

    try {
      found = widget.viewModel.invitations.firstWhere((i) => i.token == widget.token);
    } catch (_) {}

    setState(() {
      _isLoading = false;
      if (found != null) {
        _invitation = found;
      } else {
        _errorMessage = 'Lời mời họp không tồn tại hoặc bạn không có quyền xem.';
      }
    });
  }

  Future<void> _handleDecision(String decision, {String? declineReason}) async {
    if (_invitation == null) return;
    setState(() => _isResponding = true);

    final success = await widget.viewModel.respondInvitation(
      _invitation!.token,
      decision,
      declineReason: declineReason,
    );

    if (!mounted) return;
    setState(() => _isResponding = false);

    if (success) {
      // Find updated invitation
      InvitationModel? updated;
      try {
        updated = widget.viewModel.invitations.firstWhere((i) => i.token == widget.token);
      } catch (_) {}

      setState(() {
        if (updated != null) {
          _invitation = updated;
        } else if (_invitation != null) {
          _invitation = InvitationModel(
            id: _invitation!.id,
            token: _invitation!.token,
            title: _invitation!.title,
            hallName: _invitation!.hallName,
            host: _invitation!.host,
            startAt: _invitation!.startAt,
            status: decision,
          );
        }
      });

      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            decision == 'ACCEPTED'
                ? 'Đã đồng ý tham gia cuộc họp! Face ID của bạn đã sẵn sàng tại cửa.'
                : 'Đã từ chối tham gia cuộc họp.',
          ),
          backgroundColor: decision == 'ACCEPTED' ? AppColors.accent : AppColors.danger,
          behavior: SnackBarBehavior.floating,
        ),
      );
    } else {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Thao tác không thành công. Vui lòng thử lại.'),
          backgroundColor: AppColors.danger,
          behavior: SnackBarBehavior.floating,
        ),
      );
    }
  }

  void _showDeclineSheet() {
    if (_invitation == null) return;
    final reasonCtrl = TextEditingController();
    final quickReasons = ['Bận công tác', 'Trùng lịch họp khác', 'Nghỉ phép', 'Lý do cá nhân'];

    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setModalState) => Container(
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
                  Icon(Icons.cancel_outlined, size: 20, color: AppColors.danger),
                  SizedBox(width: 8),
                  Text(
                    'Từ chối lời mời họp',
                    style: TextStyle(fontSize: 17, fontWeight: FontWeight.w700, color: AppColors.textMain),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              Text(
                'Nhập lý do từ chối để thông báo cho người chủ trì (${_invitation!.host}):',
                style: const TextStyle(fontSize: 12, color: AppColors.textMuted),
              ),
              const SizedBox(height: 12),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: quickReasons.map((r) {
                  final isSelected = reasonCtrl.text == r;
                  return InkWell(
                    onTap: () {
                      setModalState(() => reasonCtrl.text = r);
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
              TextField(
                controller: reasonCtrl,
                maxLines: 3,
                decoration: const InputDecoration(
                  hintText: 'Nhập chi tiết lý do từ chối (bắt buộc)...',
                  contentPadding: EdgeInsets.all(12),
                ),
                style: const TextStyle(fontSize: 13),
              ),
              const SizedBox(height: 20),
              Row(
                children: [
                  Expanded(
                    child: OutlinedButton(
                      onPressed: () => Navigator.of(ctx).pop(),
                      style: OutlinedButton.styleFrom(
                        minimumSize: const Size(0, 44),
                        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                      ),
                      child: const Text('Quay lại'),
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: ElevatedButton(
                      onPressed: () {
                        final reason = reasonCtrl.text.trim();
                        if (reason.isEmpty) {
                          ScaffoldMessenger.of(context).showSnackBar(
                            const SnackBar(
                              content: Text('Vui lòng nhập lý do từ chối.'),
                              backgroundColor: AppColors.warning,
                            ),
                          );
                          return;
                        }
                        Navigator.of(ctx).pop();
                        _handleDecision('DECLINED', declineReason: reason);
                      },
                      style: ElevatedButton.styleFrom(
                        backgroundColor: AppColors.danger,
                        foregroundColor: Colors.white,
                        minimumSize: const Size(0, 44),
                        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                      ),
                      child: const Text('Xác nhận từ chối'),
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

  void _showExcuseSheet() {
    if (_invitation == null) return;
    ExcuseDialog.show(
      context,
      token: _invitation!.token,
      meetingTitle: _invitation!.title,
      viewModel: widget.viewModel,
      onSuccess: () {
        _loadInvitation();
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    return Container(
      decoration: const BoxDecoration(
        color: AppColors.card,
        borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
      ),
      padding: EdgeInsets.only(
        top: 20,
        left: 20,
        right: 20,
        bottom: MediaQuery.of(context).padding.bottom + 20,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // Drag handle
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

          // Header
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                decoration: BoxDecoration(
                  color: AppColors.accentTint,
                  borderRadius: BorderRadius.circular(999),
                ),
                child: const Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Icon(Icons.mail_outline, size: 14, color: AppColors.accent),
                    SizedBox(width: 5),
                    Text(
                      'Lời Mời Cuộc Họp',
                      style: TextStyle(fontSize: 11, fontWeight: FontWeight.w700, color: AppColors.accent),
                    ),
                  ],
                ),
              ),
              InkWell(
                onTap: () => Navigator.of(context).pop(),
                borderRadius: BorderRadius.circular(999),
                child: Container(
                  padding: const EdgeInsets.all(4),
                  decoration: const BoxDecoration(
                    color: AppColors.subtle,
                    shape: BoxShape.circle,
                  ),
                  child: const Icon(Icons.close, size: 16, color: AppColors.textMuted),
                ),
              ),
            ],
          ),
          const SizedBox(height: 14),

          if (_isLoading)
            const Padding(
              padding: EdgeInsets.symmetric(vertical: 40),
              child: Center(child: CircularProgressIndicator(strokeWidth: 2)),
            )
          else if (_errorMessage != null)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 30),
              child: Column(
                children: [
                  const Icon(Icons.error_outline, size: 40, color: AppColors.danger),
                  const SizedBox(height: 12),
                  Text(
                    _errorMessage!,
                    textAlign: TextAlign.center,
                    style: const TextStyle(fontSize: 14, color: AppColors.textMain, fontWeight: FontWeight.w600),
                  ),
                  const SizedBox(height: 16),
                  ElevatedButton(
                    onPressed: _loadInvitation,
                    child: const Text('Thử lại'),
                  ),
                ],
              ),
            )
          else if (_invitation != null) ...[
            Text(
              _invitation!.title,
              style: const TextStyle(
                fontSize: 17,
                fontWeight: FontWeight.w700,
                color: AppColors.textMain,
                height: 1.3,
              ),
            ),
            const SizedBox(height: 4),
            Text(
              'Chủ trì: ${_invitation!.host}',
              style: const TextStyle(fontSize: 13, color: AppColors.textMuted),
            ),
            const SizedBox(height: 16),

            // Meeting info card
            Container(
              padding: const EdgeInsets.all(14),
              decoration: BoxDecoration(
                color: AppColors.subtle,
                borderRadius: BorderRadius.circular(14),
                border: Border.all(color: AppColors.border),
              ),
              child: Column(
                children: [
                  Row(
                    children: [
                      const Icon(Icons.meeting_room_outlined, size: 16, color: AppColors.textSubtle),
                      const SizedBox(width: 8),
                      const Text('Phòng họp:', style: TextStyle(fontSize: 12, color: AppColors.textSubtle)),
                      const Spacer(),
                      Text(
                        _invitation!.hallName,
                        style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w700, color: AppColors.textMain),
                      ),
                    ],
                  ),
                  const Divider(height: 16, color: AppColors.border),
                  Row(
                    children: [
                      const Icon(Icons.access_time, size: 16, color: AppColors.textSubtle),
                      const SizedBox(width: 8),
                      const Text('Bắt đầu:', style: TextStyle(fontSize: 12, color: AppColors.textSubtle)),
                      const Spacer(),
                      Text(
                        _invitation!.startAt,
                        style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w700, color: AppColors.primary),
                      ),
                    ],
                  ),
                ],
              ),
            ),
            const SizedBox(height: 16),

            // Status banner
            Container(
              width: double.infinity,
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
              decoration: BoxDecoration(
                color: _invitation!.isPending
                    ? const Color(0xFFFFFBEB)
                    : (_invitation!.status == 'ACCEPTED' ? const Color(0xFFECFDF5) : AppColors.dangerBg),
                borderRadius: BorderRadius.circular(10),
                border: Border.all(
                  color: _invitation!.isPending
                      ? const Color(0xFFFDE68A)
                      : (_invitation!.status == 'ACCEPTED' ? const Color(0xFFA7F3D0) : const Color(0xFFFECDD3)),
                ),
              ),
              child: Row(
                children: [
                  Icon(
                    _invitation!.isPending
                        ? Icons.hourglass_top
                        : (_invitation!.status == 'ACCEPTED' ? Icons.check_circle : Icons.cancel),
                    size: 16,
                    color: _invitation!.isPending
                        ? const Color(0xFFB45309)
                        : (_invitation!.status == 'ACCEPTED' ? const Color(0xFF047857) : AppColors.danger),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      _invitation!.isPending
                          ? 'Trạng thái: Đang chờ bạn xác nhận tham gia'
                          : (_invitation!.status == 'ACCEPTED'
                              ? 'Trạng thái: Đã đồng ý • Được cấp quyền Face ID tại cửa'
                              : 'Trạng thái: Bạn đã từ chối tham gia cuộc họp'),
                      style: TextStyle(
                        fontSize: 12,
                        fontWeight: FontWeight.w600,
                        color: _invitation!.isPending
                            ? const Color(0xFFB45309)
                            : (_invitation!.status == 'ACCEPTED' ? const Color(0xFF047857) : AppColors.danger),
                      ),
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 20),

            // Action buttons
            if (_isResponding)
              const Center(
                child: Padding(
                  padding: EdgeInsets.symmetric(vertical: 12),
                  child: CircularProgressIndicator(strokeWidth: 2),
                ),
              )
            else ...[
              if (_invitation!.isPending) ...[
                SizedBox(
                  width: double.infinity,
                  height: 44,
                  child: ElevatedButton.icon(
                    onPressed: () => _handleDecision('ACCEPTED'),
                    icon: const Icon(Icons.check, size: 18),
                    label: const Text('Đồng ý tham gia cuộc họp'),
                    style: ElevatedButton.styleFrom(
                      backgroundColor: AppColors.accent,
                      foregroundColor: Colors.white,
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                    ),
                  ),
                ),
                const SizedBox(height: 10),
              ],

              Row(
                children: [
                  Expanded(
                    child: OutlinedButton.icon(
                      onPressed: _showExcuseSheet,
                      icon: const Icon(Icons.schedule_send, size: 16, color: Color(0xFFD97706)),
                      label: const Text(
                        'Báo trễ / vắng',
                        style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: Color(0xFFD97706)),
                      ),
                      style: OutlinedButton.styleFrom(
                        side: const BorderSide(color: Color(0xFFFDE68A)),
                        backgroundColor: const Color(0xFFFFFBEB),
                        minimumSize: const Size(0, 42),
                        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                      ),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: OutlinedButton.icon(
                      onPressed: _showDeclineSheet,
                      icon: const Icon(Icons.close, size: 16, color: AppColors.danger),
                      label: Text(
                        _invitation!.status == 'DECLINED' ? 'Đã từ chối' : 'Từ chối',
                        style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: AppColors.danger),
                      ),
                      style: OutlinedButton.styleFrom(
                        side: const BorderSide(color: Color(0xFFFECDD3)),
                        backgroundColor: const Color(0xFFFEF2F2),
                        minimumSize: const Size(0, 42),
                        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                      ),
                    ),
                  ),
                ],
              ),
            ],
          ],
        ],
      ),
    );
  }
}
