import 'package:flutter/material.dart';
import '../../core/theme/app_theme.dart';
import '../../data/models/models.dart';
import '../view_models/app_view_model.dart';
import '../widgets/excuse_dialog.dart';
import '../widgets/invitation_detail_sheet.dart';

class InvitationsTab extends StatefulWidget {
  final AppViewModel viewModel;

  const InvitationsTab({super.key, required this.viewModel});

  @override
  State<InvitationsTab> createState() => _InvitationsTabState();
}

class _InvitationsTabState extends State<InvitationsTab> {
  String? _respondingToken;
  String _filter = 'all'; // 'all', 'pending', 'responded'

  @override
  void initState() {
    super.initState();
    widget.viewModel.addListener(_onViewModelUpdate);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) {
        widget.viewModel.refreshData();
      }
    });
  }

  @override
  void dispose() {
    widget.viewModel.removeListener(_onViewModelUpdate);
    super.dispose();
  }

  void _onViewModelUpdate() {
    if (mounted) setState(() {});
  }

  Future<void> _handleDecision(String token, String decision, {String? declineReason}) async {
    setState(() => _respondingToken = token);
    final success = await widget.viewModel.respondInvitation(token, decision, declineReason: declineReason);
    if (!mounted) return;
    setState(() => _respondingToken = null);

    if (success) {
      await widget.viewModel.refreshData();
      if (!mounted) return;
      setState(() {});
    }

    if (!mounted) return;

    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(
          success
              ? (decision == 'ACCEPTED' ? 'Đã đồng ý tham gia cuộc họp!' : 'Đã gửi từ chối lời mời kèm lý do.')
              : 'Thao tác không thành công. Vui lòng kiểm tra quyền và thử lại.',
        ),
        backgroundColor: success ? AppColors.accent : AppColors.danger,
        behavior: SnackBarBehavior.floating,
      ),
    );
  }

  void _showDeclineDialog(InvitationModel inv) {
    final reasonController = TextEditingController();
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
                'Nhập lý do từ chối để thông báo cho người chủ trì (${inv.host}):',
                style: const TextStyle(fontSize: 12, color: AppColors.textMuted),
              ),
              const SizedBox(height: 12),

              // Quick Chips
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: quickReasons.map((r) {
                  final isSelected = reasonController.text == r;
                  return InkWell(
                    onTap: () {
                      setModalState(() {
                        reasonController.text = r;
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

              // Reason text field
              TextField(
                controller: reasonController,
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
                        final reason = reasonController.text.trim();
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
                        _handleDecision(inv.token, 'DECLINED', declineReason: reason);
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

  Widget _buildFilterChip(String label, String value, int count) {
    final isSelected = _filter == value;
    return GestureDetector(
      onTap: () {
        setState(() {
          _filter = value;
        });
      },
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 7),
        decoration: BoxDecoration(
          color: isSelected ? AppColors.primary : AppColors.card,
          borderRadius: BorderRadius.circular(999),
          border: Border.all(
            color: isSelected ? AppColors.primary : AppColors.border,
          ),
        ),
        child: Text(
          '$label ($count)',
          style: TextStyle(
            fontSize: 12,
            fontWeight: FontWeight.w600,
            color: isSelected ? AppColors.primaryText : AppColors.textMuted,
          ),
        ),
      ),
    );
  }

  Widget _buildInvitationCard(InvitationModel inv) {
    final isProcessing = _respondingToken == inv.token;
    final isPending = inv.isPending;
    final isAccepted = inv.status == 'ACCEPTED';
    final hostInitial = inv.host.isNotEmpty ? inv.host[0].toUpperCase() : 'N';

    return Container(
      margin: const EdgeInsets.only(bottom: 14),
      decoration: BoxDecoration(
        color: AppColors.card,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(
          color: isPending ? AppColors.accent.withValues(alpha: 0.35) : AppColors.border,
          width: isPending ? 1.5 : 1,
        ),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withValues(alpha: 0.02),
            blurRadius: 8,
            offset: const Offset(0, 2),
          ),
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // Header: Host avatar, name, and role
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 14, 16, 10),
            child: Row(
              children: [
                CircleAvatar(
                  radius: 18,
                  backgroundColor: AppColors.accentTint,
                  child: Text(
                    hostInitial,
                    style: const TextStyle(
                      fontSize: 13,
                      fontWeight: FontWeight.w700,
                      color: AppColors.accent,
                    ),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        inv.host,
                        style: const TextStyle(
                          fontSize: 13,
                          fontWeight: FontWeight.w700,
                          color: AppColors.textMain,
                        ),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                      const SizedBox(height: 1),
                      const Text(
                        'Chủ trì cuộc họp',
                        style: TextStyle(fontSize: 11, color: AppColors.textMuted),
                      ),
                    ],
                  ),
                ),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                  decoration: BoxDecoration(
                    color: isPending
                        ? const Color(0xFFFFFBEB)
                        : isAccepted
                            ? const Color(0xFFECFDF5)
                            : AppColors.dangerBg,
                    borderRadius: BorderRadius.circular(6),
                    border: Border.all(
                      color: isPending
                          ? const Color(0xFFFDE68A)
                          : isAccepted
                              ? const Color(0xFFA7F3D0)
                              : const Color(0xFFFECDD3),
                    ),
                  ),
                  child: Text(
                    isPending
                        ? 'Chờ phản hồi'
                        : isAccepted
                            ? 'Đã đồng ý'
                            : 'Đã từ chối',
                    style: TextStyle(
                      fontSize: 10,
                      fontWeight: FontWeight.w700,
                      color: isPending
                          ? const Color(0xFFB45309)
                          : isAccepted
                              ? const Color(0xFF047857)
                              : AppColors.danger,
                    ),
                  ),
                ),
              ],
            ),
          ),

          const Divider(height: 1, color: AppColors.border),

          // Body: Meeting Title, Room, Time
          InkWell(
            onTap: () => InvitationDetailSheet.show(
              context,
              token: inv.token,
              invitation: inv,
              viewModel: widget.viewModel,
            ),
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    inv.title,
                    style: const TextStyle(
                      fontSize: 15,
                      fontWeight: FontWeight.w700,
                      color: AppColors.textMain,
                      height: 1.35,
                    ),
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                  ),
                  const SizedBox(height: 10),

                  // Location Row
                  Row(
                    children: [
                      const Icon(Icons.meeting_room_outlined, size: 14, color: AppColors.textMuted),
                      const SizedBox(width: 6),
                      Expanded(
                        child: Text(
                          inv.hallName.isNotEmpty ? inv.hallName : 'Phòng họp cơ quan',
                          style: const TextStyle(fontSize: 12, color: AppColors.textMuted),
                        ),
                      ),
                    ],
                  ),

                  // Time Row (if available)
                  if (inv.startAt.isNotEmpty) ...[
                    const SizedBox(height: 6),
                    Row(
                      children: [
                        const Icon(Icons.access_time_rounded, size: 14, color: AppColors.textMuted),
                        const SizedBox(width: 6),
                        Text(
                          inv.startAt,
                          style: const TextStyle(
                            fontSize: 12,
                            fontWeight: FontWeight.w500,
                            color: AppColors.textMain,
                          ),
                        ),
                      ],
                    ),
                  ],
                ],
              ),
            ),
          ),

          Padding(
            padding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const SizedBox(height: 2),

                // Footer Actions / Status Strip
                if (isPending) ...[
                  Row(
                    children: [
                      Expanded(
                        child: ElevatedButton(
                          onPressed: isProcessing ? null : () => _handleDecision(inv.token, 'ACCEPTED'),
                          style: ElevatedButton.styleFrom(
                            backgroundColor: AppColors.accent,
                            foregroundColor: Colors.white,
                            minimumSize: const Size(0, 42),
                            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                            elevation: 0,
                          ),
                          child: isProcessing
                              ? const SizedBox(
                                  width: 18,
                                  height: 18,
                                  child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                                )
                              : const Row(
                                  mainAxisAlignment: MainAxisAlignment.center,
                                  children: [
                                    Icon(Icons.check, size: 16),
                                    SizedBox(width: 6),
                                    Text(
                                      'Đồng ý tham gia',
                                      style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
                                    ),
                                  ],
                                ),
                        ),
                      ),
                      const SizedBox(width: 10),
                      OutlinedButton(
                        onPressed: isProcessing ? null : () => _showDeclineDialog(inv),
                        style: OutlinedButton.styleFrom(
                          side: const BorderSide(color: AppColors.border),
                          minimumSize: const Size(0, 42),
                          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
                          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                          foregroundColor: AppColors.textMain,
                        ),
                        child: const Text(
                          'Từ chối',
                          style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  SizedBox(
                    width: double.infinity,
                    child: OutlinedButton.icon(
                      onPressed: isProcessing
                          ? null
                          : () => ExcuseDialog.show(
                                context,
                                token: inv.token,
                                meetingTitle: inv.title,
                                viewModel: widget.viewModel,
                              ),
                      icon: const Icon(Icons.schedule_send, size: 15, color: Color(0xFFD97706)),
                      label: const Text(
                        'Báo đi trễ / xin vắng',
                        style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: Color(0xFFD97706)),
                      ),
                      style: OutlinedButton.styleFrom(
                        side: const BorderSide(color: Color(0xFFFDE68A)),
                        backgroundColor: const Color(0xFFFFFBEB),
                        minimumSize: const Size(0, 36),
                        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8)),
                      ),
                    ),
                  ),
                ] else ...[
                  Container(
                    width: double.infinity,
                    padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                    decoration: BoxDecoration(
                      color: isAccepted ? const Color(0xFFECFDF5) : AppColors.dangerBg,
                      borderRadius: BorderRadius.circular(8),
                    ),
                    child: Row(
                      children: [
                        Icon(
                          isAccepted ? Icons.check_circle_rounded : Icons.cancel_rounded,
                          size: 15,
                          color: isAccepted ? const Color(0xFF047857) : AppColors.danger,
                        ),
                        const SizedBox(width: 8),
                        Expanded(
                          child: Text(
                            isAccepted
                                ? 'Đã nhận lời • Face ID sẵn sàng tại cửa'
                                : 'Bạn đã từ chối lời mời này',
                            style: TextStyle(
                              fontSize: 12,
                              fontWeight: FontWeight.w600,
                              color: isAccepted ? const Color(0xFF047857) : AppColors.danger,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                  if (isAccepted) ...[
                    const SizedBox(height: 8),
                    SizedBox(
                      width: double.infinity,
                      child: OutlinedButton.icon(
                        onPressed: () => ExcuseDialog.show(
                          context,
                          token: inv.token,
                          meetingTitle: inv.title,
                          viewModel: widget.viewModel,
                        ),
                        icon: const Icon(Icons.schedule_send, size: 15, color: Color(0xFFD97706)),
                        label: const Text(
                          'Báo đi trễ / xin vắng',
                          style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: Color(0xFFD97706)),
                        ),
                        style: OutlinedButton.styleFrom(
                          side: const BorderSide(color: Color(0xFFFDE68A)),
                          backgroundColor: const Color(0xFFFFFBEB),
                          minimumSize: const Size(0, 36),
                          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8)),
                        ),
                      ),
                    ),
                  ],
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: widget.viewModel,
      builder: (context, _) {
        final allInvitations = widget.viewModel.invitations;
        final pendingCount = allInvitations.where((i) => i.isPending).length;
        final respondedCount = allInvitations.where((i) => !i.isPending).length;

        final filtered = _filter == 'pending'
            ? allInvitations.where((i) => i.isPending).toList()
            : _filter == 'responded'
                ? allInvitations.where((i) => !i.isPending).toList()
                : allInvitations;

        return RefreshIndicator(
          color: AppColors.accent,
          backgroundColor: AppColors.card,
          onRefresh: () async {
            await widget.viewModel.refreshData();
            if (mounted) setState(() {});
          },
      child: ListView(
        padding: const EdgeInsets.fromLTRB(20, 16, 20, 96),
        children: [
          // Header Row
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              const Text(
                'Hộp thư lời mời',
                style: TextStyle(
                  fontSize: 20,
                  fontWeight: FontWeight.w700,
                  color: AppColors.textMain,
                  letterSpacing: -0.02,
                ),
              ),
              if (pendingCount > 0)
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                  decoration: BoxDecoration(
                    color: AppColors.dangerBg,
                    borderRadius: BorderRadius.circular(999),
                    border: Border.all(color: const Color(0xFFFECDD3)),
                  ),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Container(
                        width: 6,
                        height: 6,
                        decoration: const BoxDecoration(
                          color: AppColors.danger,
                          shape: BoxShape.circle,
                        ),
                      ),
                      const SizedBox(width: 5),
                      Text(
                        '$pendingCount mới',
                        style: const TextStyle(
                          fontSize: 11,
                          fontWeight: FontWeight.w700,
                          color: AppColors.danger,
                        ),
                      ),
                    ],
                  ),
                ),
            ],
          ),
          const SizedBox(height: 14),

          // Filter Chips
          if (allInvitations.isNotEmpty) ...[
            SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(
                children: [
                  _buildFilterChip('Tất cả', 'all', allInvitations.length),
                  const SizedBox(width: 8),
                  _buildFilterChip('Chờ phản hồi', 'pending', pendingCount),
                  const SizedBox(width: 8),
                  if (respondedCount > 0)
                    _buildFilterChip('Đã phản hồi', 'responded', respondedCount),
                ],
              ),
            ),
            const SizedBox(height: 16),
          ],

          // Invitation List or Empty State
          if (allInvitations.isEmpty)
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 48),
              alignment: Alignment.center,
              child: Column(
                children: [
                  Container(
                    width: 56,
                    height: 56,
                    decoration: const BoxDecoration(
                      color: AppColors.subtle,
                      shape: BoxShape.circle,
                    ),
                    child: const Icon(Icons.mark_email_read_outlined, size: 28, color: AppColors.textSubtle),
                  ),
                  const SizedBox(height: 14),
                  const Text(
                    'Hộp thư trống',
                    style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700, color: AppColors.textMain),
                  ),
                  const SizedBox(height: 4),
                  const Text(
                    'Hiện không có lời mời họp nào được gửi đến bạn.',
                    textAlign: TextAlign.center,
                    style: TextStyle(fontSize: 12, color: AppColors.textMuted),
                  ),
                ],
              ),
            )
          else if (filtered.isEmpty)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 36),
              child: Center(
                child: Text(
                  'Không có lời mời nào ở mục này.',
                  style: const TextStyle(fontSize: 13, color: AppColors.textMuted),
                ),
              ),
            )
          else
            ...filtered.map((inv) => _buildInvitationCard(inv)),
        ],
      ),
    );
      },
    );
  }
}
