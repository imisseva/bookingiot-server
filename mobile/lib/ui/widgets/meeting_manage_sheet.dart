import 'package:flutter/material.dart';
import '../../core/theme/app_theme.dart';
import '../../data/models/models.dart';
import '../view_models/app_view_model.dart';

class MeetingManageSheet extends StatefulWidget {
  final int bookingId;
  final AppViewModel viewModel;

  const MeetingManageSheet({
    super.key,
    required this.bookingId,
    required this.viewModel,
  });

  static Future<void> show(
    BuildContext context, {
    required int bookingId,
    required AppViewModel viewModel,
  }) {
    return Navigator.of(context).push<void>(
      MaterialPageRoute<void>(
        builder: (_) =>
            MeetingManageSheet(bookingId: bookingId, viewModel: viewModel),
      ),
    );
  }

  @override
  State<MeetingManageSheet> createState() => _MeetingManageSheetState();
}

class _MeetingManageSheetState extends State<MeetingManageSheet>
    with SingleTickerProviderStateMixin {
  late TabController _tabController;
  bool _isLoading = true;
  MeetingManageModel? _data;

  @override
  void initState() {
    super.initState();
    _tabController = TabController(length: 2, vsync: this);
    _load();
  }

  @override
  void dispose() {
    _tabController.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() => _isLoading = true);
    final res = await widget.viewModel.fetchMeetingManage(widget.bookingId);
    if (mounted) {
      setState(() {
        _data = res;
        _isLoading = false;
      });
    }
  }

  void _showAddParticipantDialog() {
    if (_data == null || _data!.availableUsers.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Không còn người dùng nào khả dụng để thêm.'),
        ),
      );
      return;
    }

    int? selectedUserId = _data!.availableUsers.first.id;

    showDialog(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (context, setDialogState) => AlertDialog(
          title: const Text(
            'Thêm thành viên',
            style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700),
          ),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                'Chọn người dùng từ hệ thống:',
                style: TextStyle(fontSize: 13, color: AppColors.textMuted),
              ),
              const SizedBox(height: 10),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 12),
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(10),
                  border: Border.all(color: AppColors.border),
                ),
                child: DropdownButtonHideUnderline(
                  child: DropdownButton<int>(
                    value: selectedUserId,
                    isExpanded: true,
                    items: _data!.availableUsers
                        .map(
                          (u) => DropdownMenuItem<int>(
                            value: u.id,
                            child: Text(
                              '${u.fullname} (${u.email})',
                              style: const TextStyle(fontSize: 13),
                            ),
                          ),
                        )
                        .toList(),
                    onChanged: (val) {
                      setDialogState(() => selectedUserId = val);
                    },
                  ),
                ),
              ),
            ],
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx),
              child: const Text(
                'Hủy',
                style: TextStyle(color: AppColors.textMuted),
              ),
            ),
            ElevatedButton(
              onPressed: selectedUserId == null
                  ? null
                  : () async {
                      Navigator.pop(ctx);
                      final messenger = ScaffoldMessenger.of(context);
                      final success = await widget.viewModel.addParticipant(
                        widget.bookingId,
                        selectedUserId!,
                      );
                      if (mounted) {
                        messenger.showSnackBar(
                          SnackBar(
                            content: Text(
                              success
                                  ? 'Đã thêm thành viên thành công!'
                                  : 'Thao tác không thành công.',
                            ),
                          ),
                        );
                        _load();
                      }
                    },
              child: const Text('Thêm vào cuộc họp'),
            ),
          ],
        ),
      ),
    );
  }

  void _confirmRemove(MeetingParticipantDetailModel p) {
    showDialog(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text(
          'Xác nhận xóa',
          style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700),
        ),
        content: Text(
          'Bạn có chắc chắn muốn xóa "${p.name}" khỏi cuộc họp này?',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text(
              'Hủy',
              style: TextStyle(color: AppColors.textMuted),
            ),
          ),
          ElevatedButton(
            style: ElevatedButton.styleFrom(backgroundColor: AppColors.danger),
            onPressed: () async {
              Navigator.pop(ctx);
              final success = await widget.viewModel.removeParticipant(
                widget.bookingId,
                p.participantId,
              );
              if (mounted) {
                ScaffoldMessenger.of(context).showSnackBar(
                  SnackBar(
                    content: Text(
                      success
                          ? 'Đã xóa thành viên.'
                          : 'Không thể xóa thành viên.',
                    ),
                  ),
                );
                _load();
              }
            },
            child: const Text('Xóa', style: TextStyle(color: Colors.white)),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppColors.card,
      appBar: AppBar(
        backgroundColor: AppColors.card,
        title: const Text(
          'Quản lý cuộc họp & Điểm danh',
          style: TextStyle(fontSize: 18),
        ),
      ),
      body: SafeArea(
        top: false,
        child: Column(
          children: [
            if (_data != null)
              Align(
                alignment: Alignment.centerLeft,
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(20, 8, 20, 12),
                  child: Text(
                    '${_data!.booking.title} • ${_data!.booking.hallName}',
                    style: const TextStyle(
                      fontSize: 14,
                      color: AppColors.textMuted,
                    ),
                  ),
                ),
              ),
            if (_isLoading)
              const Expanded(
                child: Center(
                  child: CircularProgressIndicator(color: AppColors.accent),
                ),
              )
            else if (_data == null)
              const Expanded(
                child: Center(child: Text('Không thể tải thông tin cuộc họp.')),
              )
            else ...[
              // Quick stats strip
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 20),
                child: Row(
                  children: [
                    _buildStatItem(
                      'Tổng mời',
                      '${_data!.stats['total_invited'] ?? 0}',
                    ),
                    const SizedBox(width: 6),
                    _buildStatItem(
                      'Đồng ý',
                      '${_data!.stats['accepted'] ?? 0}',
                      color: AppColors.accent,
                    ),
                    const SizedBox(width: 6),
                    _buildStatItem(
                      'Chờ phản hồi',
                      '${_data!.stats['pending'] ?? 0}',
                      color: const Color(0xFFD97706),
                    ),
                    const SizedBox(width: 6),
                    _buildStatItem(
                      'Đã vào',
                      '${_data!.stats['checked_in'] ?? 0}',
                      color: const Color(0xFF2563EB),
                    ),
                    const SizedBox(width: 6),
                    _buildStatItem(
                      'Đi trễ',
                      '${_data!.stats['late_count'] ?? 0}',
                      color: AppColors.danger,
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 12),

              // Tab bar
              TabBar(
                controller: _tabController,
                labelColor: AppColors.accent,
                unselectedLabelColor: AppColors.textMuted,
                indicatorColor: AppColors.accent,
                tabs: const [
                  Tab(text: 'Thành viên & Lời mời'),
                  Tab(text: 'Nhật ký Điểm danh'),
                ],
              ),

              // Tab views
              Expanded(
                child: TabBarView(
                  controller: _tabController,
                  children: [
                    // Tab 1: Participants & Invites
                    _buildParticipantsTab(),

                    // Tab 2: Attendance Logs
                    _buildAttendanceTab(),
                  ],
                ),
              ),

              // Bottom Add Button
              Padding(
                padding: const EdgeInsets.fromLTRB(20, 10, 20, 20),
                child: SizedBox(
                  width: double.infinity,
                  height: 46,
                  child: ElevatedButton.icon(
                    onPressed: _showAddParticipantDialog,
                    icon: const Icon(Icons.person_add_alt_1, size: 18),
                    label: const Text('Thêm thành viên vào cuộc họp'),
                  ),
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _buildStatItem(String label, String value, {Color? color}) {
    return Expanded(
      child: Container(
        padding: const EdgeInsets.symmetric(vertical: 8),
        decoration: BoxDecoration(
          color: AppColors.subtle,
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: AppColors.border),
        ),
        child: Column(
          children: [
            Text(
              value,
              style: TextStyle(
                fontSize: 14,
                fontWeight: FontWeight.w700,
                color: color ?? AppColors.textMain,
              ),
            ),
            const SizedBox(height: 2),
            Text(
              label,
              style: const TextStyle(fontSize: 10, color: AppColors.textSubtle),
              textAlign: TextAlign.center,
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildParticipantsTab() {
    final participants = _data!.participants;
    if (participants.isEmpty) {
      return const Center(child: Text('Chưa có thành viên nào.'));
    }

    return ListView.separated(
      padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 12),
      itemCount: participants.length,
      separatorBuilder: (_, index) =>
          const Divider(height: 1, color: AppColors.border),
      itemBuilder: (context, index) {
        final p = participants[index];
        final isHost = p.role == 'Chủ trì';

        Color statusColor;
        String statusText;
        if (p.isAccepted) {
          statusColor = AppColors.accent;
          statusText = 'Đã đồng ý';
        } else if (p.isDeclined) {
          statusColor = AppColors.danger;
          statusText = 'Đã từ chối';
        } else {
          statusColor = const Color(0xFFD97706);
          statusText = 'Chờ phản hồi';
        }

        return Padding(
          padding: const EdgeInsets.symmetric(vertical: 10),
          child: Row(
            children: [
              CircleAvatar(
                radius: 18,
                backgroundColor: isHost ? AppColors.primary : AppColors.subtle,
                child: Text(
                  p.name.isNotEmpty ? p.name[0].toUpperCase() : 'U',
                  style: TextStyle(
                    fontSize: 13,
                    fontWeight: FontWeight.w700,
                    color: isHost ? Colors.white : AppColors.textMain,
                  ),
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Text(
                          p.name,
                          style: const TextStyle(
                            fontSize: 13,
                            fontWeight: FontWeight.w700,
                            color: AppColors.textMain,
                          ),
                        ),
                        if (isHost) ...[
                          const SizedBox(width: 6),
                          Container(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 6,
                              vertical: 1,
                            ),
                            decoration: BoxDecoration(
                              color: AppColors.accentTint,
                              borderRadius: BorderRadius.circular(4),
                            ),
                            child: const Text(
                              'Host',
                              style: TextStyle(
                                fontSize: 10,
                                color: AppColors.accent,
                                fontWeight: FontWeight.w700,
                              ),
                            ),
                          ),
                        ],
                      ],
                    ),
                    const SizedBox(height: 2),
                    Row(
                      children: [
                        Container(
                          width: 6,
                          height: 6,
                          decoration: BoxDecoration(
                            shape: BoxShape.circle,
                            color: statusColor,
                          ),
                        ),
                        const SizedBox(width: 4),
                        Text(
                          statusText,
                          style: TextStyle(
                            fontSize: 11,
                            fontWeight: FontWeight.w600,
                            color: statusColor,
                          ),
                        ),
                        if (p.declineReason.isNotEmpty) ...[
                          const SizedBox(width: 6),
                          Expanded(
                            child: Text(
                              '(${p.declineReason})',
                              style: const TextStyle(
                                fontSize: 11,
                                color: AppColors.textMuted,
                                fontStyle: FontStyle.italic,
                              ),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                        ],
                      ],
                    ),
                  ],
                ),
              ),
              if (!isHost)
                IconButton(
                  icon: const Icon(
                    Icons.delete_outline,
                    size: 20,
                    color: AppColors.danger,
                  ),
                  onPressed: () => _confirmRemove(p),
                ),
            ],
          ),
        );
      },
    );
  }

  Widget _buildAttendanceTab() {
    final participants = _data!.participants;

    return ListView.separated(
      padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 12),
      itemCount: participants.length,
      separatorBuilder: (_, index) =>
          const Divider(height: 1, color: AppColors.border),
      itemBuilder: (context, index) {
        final p = participants[index];
        final att = p.attendance;
        final hasCheckedIn = att?.checkInAt != null;
        final isDeclined =
            p.inviteStatus == 'DECLINED' ||
            (att?.reason != null &&
                att!.reason!.toLowerCase().contains('vắng'));
        final excuseReason = (att?.reason != null && att!.reason!.isNotEmpty)
            ? att.reason!
            : (p.declineReason.isNotEmpty ? p.declineReason : null);

        return Padding(
          padding: const EdgeInsets.symmetric(vertical: 10),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Container(
                width: 36,
                height: 36,
                decoration: BoxDecoration(
                  color: hasCheckedIn
                      ? (att!.isLate
                            ? const Color(0xFFFEE2E2)
                            : AppColors.accentTint)
                      : (isDeclined && excuseReason != null
                            ? const Color(0xFFFEE2E2)
                            : AppColors.subtle),
                  shape: BoxShape.circle,
                ),
                child: Icon(
                  hasCheckedIn
                      ? (att!.isLate
                            ? Icons.access_time_filled
                            : Icons.check_circle)
                      : (isDeclined && excuseReason != null
                            ? Icons.event_busy
                            : Icons.hourglass_empty),
                  size: 18,
                  color: hasCheckedIn
                      ? (att!.isLate ? AppColors.danger : AppColors.accent)
                      : (isDeclined && excuseReason != null
                            ? AppColors.danger
                            : AppColors.textSubtle),
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      p.name,
                      style: const TextStyle(
                        fontSize: 13,
                        fontWeight: FontWeight.w700,
                        color: AppColors.textMain,
                      ),
                    ),
                    const SizedBox(height: 3),
                    if (hasCheckedIn) ...[
                      Row(
                        children: [
                          Text(
                            'Vào: ${att!.checkInAt}',
                            style: const TextStyle(
                              fontSize: 11,
                              color: AppColors.textMain,
                            ),
                          ),
                          if (att.checkOutAt != null) ...[
                            const SizedBox(width: 8),
                            Text(
                              'Ra: ${att.checkOutAt}',
                              style: const TextStyle(
                                fontSize: 11,
                                color: AppColors.textMuted,
                              ),
                            ),
                          ],
                        ],
                      ),
                      const SizedBox(height: 2),
                      if (att.isLate)
                        Text(
                          'Đến trễ ${att.lateMinutes} phút${att.reason != null && att.reason!.isNotEmpty ? " (Lý do: ${att.reason})" : ""}',
                          style: const TextStyle(
                            fontSize: 11,
                            fontWeight: FontWeight.w700,
                            color: AppColors.danger,
                          ),
                        )
                      else
                        const Text(
                          'Đến đúng giờ qua quét khuôn mặt Face ID',
                          style: TextStyle(
                            fontSize: 11,
                            color: AppColors.accent,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                    ] else if (excuseReason != null) ...[
                      Container(
                        margin: const EdgeInsets.only(top: 2),
                        padding: const EdgeInsets.symmetric(
                          horizontal: 8,
                          vertical: 4,
                        ),
                        decoration: BoxDecoration(
                          color:
                              (isDeclined ||
                                  excuseReason.toLowerCase().contains('vắng'))
                              ? const Color(0xFFFEF2F2)
                              : const Color(0xFFFFFBEB),
                          borderRadius: BorderRadius.circular(6),
                          border: Border.all(
                            color:
                                (isDeclined ||
                                    excuseReason.toLowerCase().contains('vắng'))
                                ? const Color(0xFFFECDD3)
                                : const Color(0xFFFDE68A),
                          ),
                        ),
                        child: Row(
                          children: [
                            Icon(
                              (isDeclined ||
                                      excuseReason.toLowerCase().contains(
                                        'vắng',
                                      ))
                                  ? Icons.event_busy
                                  : Icons.schedule,
                              size: 13,
                              color:
                                  (isDeclined ||
                                      excuseReason.toLowerCase().contains(
                                        'vắng',
                                      ))
                                  ? AppColors.danger
                                  : const Color(0xFFB45309),
                            ),
                            const SizedBox(width: 5),
                            Expanded(
                              child: Text(
                                (isDeclined ||
                                        excuseReason.toLowerCase().contains(
                                          'vắng',
                                        ))
                                    ? 'Vắng mặt có phép: $excuseReason'
                                    : 'Báo đi trễ có phép: $excuseReason',
                                style: TextStyle(
                                  fontSize: 11,
                                  fontWeight: FontWeight.w600,
                                  color:
                                      (isDeclined ||
                                          excuseReason.toLowerCase().contains(
                                            'vắng',
                                          ))
                                      ? AppColors.danger
                                      : const Color(0xFFB45309),
                                ),
                                maxLines: 2,
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ] else
                      const Text(
                        'Chưa điểm danh (Chưa ghi nhận giờ vào)',
                        style: TextStyle(
                          fontSize: 11,
                          color: AppColors.textSubtle,
                          fontStyle: FontStyle.italic,
                        ),
                      ),
                  ],
                ),
              ),
            ],
          ),
        );
      },
    );
  }
}
