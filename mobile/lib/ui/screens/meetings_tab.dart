import 'package:flutter/material.dart';
import '../../core/theme/app_theme.dart';
import '../../data/models/models.dart';
import '../view_models/app_view_model.dart';
import '../widgets/hall_control_sheet.dart';
import '../widgets/meeting_manage_sheet.dart';
import 'booking_sheet.dart';

class MeetingsTab extends StatefulWidget {
  final AppViewModel viewModel;

  const MeetingsTab({super.key, required this.viewModel});

  @override
  State<MeetingsTab> createState() => _MeetingsTabState();
}

class _MeetingsTabState extends State<MeetingsTab> {
  String _filter = 'all'; // 'all', 'approved', 'pending'

  void _openBookingSheet(BuildContext context) {
    if (widget.viewModel.halls.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text(
            'Đang tải danh sách phòng họp, vui lòng thử lại sau giây lát.',
          ),
        ),
      );
      return;
    }
    BookingBottomSheet.show(
      context,
      hall: widget.viewModel.halls.first,
      allHalls: widget.viewModel.halls,
      viewModel: widget.viewModel,
    );
  }

  Map<String, String> _splitTimeAndDate(String raw) {
    final trimmed = raw.trim();
    if (trimmed.isEmpty) return {'time': '--:--', 'date': ''};
    final parts = trimmed.split(RegExp(r'\s+'));
    if (parts.length >= 2) {
      if (parts[0].contains(':')) {
        return {'time': parts[0], 'date': parts.sublist(1).join(' ')};
      } else {
        return {'time': parts.sublist(1).join(' '), 'date': parts[0]};
      }
    }
    return {'time': trimmed, 'date': ''};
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

  Widget _buildSingleStatusBadge(BookingModel b) {
    final status = b.status;
    final isApproved = status == 'Duyệt';
    final isRejected = status == 'Từ Chối';
    final isCancelled = status == 'Đã Hủy';
    final isConflict = !isApproved && !isRejected && !isCancelled && b.conflict;

    final String label = isApproved
        ? 'Đã duyệt'
        : isRejected
            ? 'Từ chối'
            : isCancelled
                ? 'Đã hủy'
                : isConflict
                    ? 'Trùng lịch'
                    : 'Chờ duyệt';

    final Color bg = isApproved
        ? const Color(0xFFECFDF5)
        : (isRejected || isConflict)
            ? AppColors.dangerBg
            : isCancelled
                ? AppColors.subtle
                : const Color(0xFFFFFBEB);
    final Color border = isApproved
        ? const Color(0xFFA7F3D0)
        : (isRejected || isConflict)
            ? const Color(0xFFFECDD3)
            : isCancelled
                ? AppColors.border
                : const Color(0xFFFDE68A);
    final Color text = isApproved
        ? const Color(0xFF047857)
        : (isRejected || isConflict)
            ? AppColors.danger
            : isCancelled
                ? AppColors.textMuted
                : const Color(0xFFB45309);
    final IconData icon = isApproved
        ? Icons.check_circle_outline_rounded
        : isRejected || isCancelled
            ? Icons.cancel_outlined
            : isConflict
                ? Icons.warning_amber_rounded
                : Icons.schedule_rounded;

    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
      decoration: BoxDecoration(
        color: bg,
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: border),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 11, color: text),
          const SizedBox(width: 3),
          Text(
            label,
            style: TextStyle(
              fontSize: 10,
              fontWeight: FontWeight.w700,
              color: text,
            ),
          ),
        ],
      ),
    );
  }

  Future<void> _confirmAndCancelBooking(BookingModel b) async {
    final confirm = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Hủy lịch họp?'),
        content: Text('Bạn có chắc chắn muốn hủy cuộc họp "${b.title}" không?'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('Đóng'),
          ),
          ElevatedButton(
            style: ElevatedButton.styleFrom(backgroundColor: AppColors.danger, foregroundColor: Colors.white),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Xác nhận hủy'),
          ),
        ],
      ),
    );
    if (confirm != true || !mounted) return;
    final res = await widget.viewModel.cancelBooking(b.id);
    if (!mounted) return;
    final ok = res['ok'] == true || res['success'] == true;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(ok ? (res['message'] ?? 'Đã hủy lịch họp.') : (res['error'] ?? 'Không thể hủy lịch họp.')),
        backgroundColor: ok ? AppColors.accent : AppColors.danger,
      ),
    );
  }

  void _showBookingDetailSheet(BookingModel b) {
    final canCancel = b.canCancel || b.status == 'Chưa Duyệt' || b.status == 'Duyệt';
    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (ctx) => Container(
        padding: const EdgeInsets.fromLTRB(20, 16, 20, 24),
        decoration: const BoxDecoration(
          color: AppColors.card,
          borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
        ),
        child: SafeArea(
          top: false,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Center(
                child: Container(
                  width: 36,
                  height: 4,
                  decoration: BoxDecoration(color: AppColors.border, borderRadius: BorderRadius.circular(2)),
                ),
              ),
              const SizedBox(height: 16),
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(
                    child: Text(
                      b.title,
                      style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700, color: AppColors.textMain),
                    ),
                  ),
                  const SizedBox(width: 8),
                  _buildSingleStatusBadge(b),
                ],
              ),
              const SizedBox(height: 12),
              _detailRow(Icons.meeting_room_outlined, 'Phòng họp', b.hallLocation.isNotEmpty ? '${b.hallName} (${b.hallLocation})' : b.hallName),
              _detailRow(Icons.schedule_outlined, 'Thời gian', '${b.startAt} – ${b.endAt}'),
              _detailRow(Icons.people_outline, 'Thành viên', '${b.participantsCount} đã mời · dự kiến ${b.attendee} người'),
              if (b.content != null && b.content!.trim().isNotEmpty)
                _detailRow(Icons.notes_outlined, 'Nội dung', b.content!.trim()),
              if (b.requirement != null && b.requirement!.trim().isNotEmpty)
                _detailRow(Icons.handyman_outlined, 'Yêu cầu', b.requirement!.trim()),
              const SizedBox(height: 18),
              Row(
                children: [
                  if (canCancel)
                    Expanded(
                      child: OutlinedButton.icon(
                        style: OutlinedButton.styleFrom(
                          foregroundColor: AppColors.danger,
                          side: const BorderSide(color: Color(0xFFFECDD3)),
                          padding: const EdgeInsets.symmetric(vertical: 12),
                        ),
                        onPressed: () {
                          Navigator.pop(ctx);
                          _confirmAndCancelBooking(b);
                        },
                        icon: const Icon(Icons.cancel_outlined, size: 18),
                        label: const Text('Hủy lịch'),
                      ),
                    ),
                  if (canCancel && b.isApproved) const SizedBox(width: 10),
                  if (b.isApproved)
                    Expanded(
                      child: ElevatedButton.icon(
                        style: ElevatedButton.styleFrom(
                          backgroundColor: AppColors.primary,
                          foregroundColor: AppColors.primaryText,
                          padding: const EdgeInsets.symmetric(vertical: 12),
                        ),
                        onPressed: () {
                          Navigator.pop(ctx);
                          MeetingManageSheet.show(
                            context,
                            bookingId: b.id,
                            viewModel: widget.viewModel,
                          );
                        },
                        icon: const Icon(Icons.manage_accounts_outlined, size: 18),
                        label: const Text('Quản lý họp'),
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

  Widget _detailRow(IconData icon, String label, String value) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, size: 16, color: AppColors.textMuted),
          const SizedBox(width: 8),
          Expanded(
            child: RichText(
              text: TextSpan(
                style: const TextStyle(fontSize: 13, color: AppColors.textMain),
                children: [
                  TextSpan(text: '$label: ', style: const TextStyle(fontWeight: FontWeight.w600, color: AppColors.textMuted)),
                  TextSpan(text: value),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildBookingItem(BookingModel b) {
    final isApproved = b.isApproved;
    final timeDate = _splitTimeAndDate(b.startAt);

    return InkWell(
      onTap: () => _showBookingDetailSheet(b),
      borderRadius: BorderRadius.circular(16),
      child: Container(
      margin: const EdgeInsets.only(bottom: 12),
      decoration: BoxDecoration(
        color: AppColors.card,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(
          color: b.conflict ? const Color(0xFFFECDD3) : AppColors.border,
          width: b.conflict ? 1.4 : 1.0,
        ),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withValues(alpha: 0.02),
            blurRadius: 6,
            offset: const Offset(0, 2),
          ),
        ],
      ),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(16),
        child: IntrinsicHeight(
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              // Left Color Stripe indicator
              Container(
                width: 4,
                color: b.conflict
                    ? AppColors.danger
                    : (isApproved ? AppColors.primary : AppColors.warning),
              ),

              // Date & Time Box
              Container(
                width: 62,
                padding: const EdgeInsets.symmetric(
                  vertical: 14,
                  horizontal: 4,
                ),
                color: isApproved
                    ? AppColors.subtle.withValues(alpha: 0.35)
                    : AppColors.subtle,
                child: Column(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    Text(
                      timeDate['time']!,
                      style: TextStyle(
                        fontSize: 13,
                        fontWeight: FontWeight.w700,
                        color: isApproved
                            ? AppColors.primary
                            : AppColors.textMain,
                      ),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                    if (timeDate['date']!.isNotEmpty) ...[
                      const SizedBox(height: 3),
                      Text(
                        timeDate['date']!,
                        style: const TextStyle(
                          fontSize: 10,
                          fontWeight: FontWeight.w600,
                          color: AppColors.textMuted,
                        ),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ],
                  ],
                ),
              ),

              // Content Section
              Expanded(
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(14, 12, 14, 12),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      // Status and Title
                      Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Expanded(
                            child: Text(
                              b.title,
                              style: const TextStyle(
                                fontSize: 14,
                                fontWeight: FontWeight.w700,
                                color: AppColors.textMain,
                                height: 1.35,
                              ),
                              maxLines: 2,
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                          const SizedBox(width: 8),
                          _buildSingleStatusBadge(b),
                        ],
                      ),
                      const SizedBox(height: 8),

                      // Room Info
                      Row(
                        children: [
                          const Icon(
                            Icons.meeting_room_outlined,
                            size: 13,
                            color: AppColors.textMuted,
                          ),
                          const SizedBox(width: 4),
                          Expanded(
                            child: Text(
                              b.hallName.isNotEmpty ? b.hallName : 'Phòng họp',
                              style: const TextStyle(
                                fontSize: 12,
                                fontWeight: FontWeight.w500,
                                color: AppColors.textMuted,
                              ),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                        ],
                      ),

                      // Requirement if available
                      if (b.requirement != null &&
                          b.requirement!.isNotEmpty) ...[
                        const SizedBox(height: 4),
                        Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            const Icon(
                              Icons.handyman_outlined,
                              size: 12,
                              color: AppColors.textMuted,
                            ),
                            const SizedBox(width: 4),
                            Expanded(
                              child: Text(
                                'Yêu cầu: ${b.requirement}',
                                style: const TextStyle(
                                  fontSize: 11,
                                  color: AppColors.textMuted,
                                ),
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                          ],
                        ),
                      ],

                      // Late grace minutes if available
                      if (b.lateGraceMinutes > 0) ...[
                        const SizedBox(height: 3),
                        Row(
                          children: [
                            const Icon(
                              Icons.timer_outlined,
                              size: 12,
                              color: AppColors.textMuted,
                            ),
                            const SizedBox(width: 4),
                            Text(
                              'Thời gian cho phép đến muộn: ${b.lateGraceMinutes} phút',
                              style: const TextStyle(
                                fontSize: 11,
                                color: AppColors.textMuted,
                              ),
                            ),
                          ],
                        ),
                      ],

                      if (isApproved) ...[
                        const SizedBox(height: 8),
                        Align(
                          alignment: Alignment.centerRight,
                          child: InkWell(
                            onTap: () => MeetingManageSheet.show(
                              context,
                              bookingId: b.id,
                              viewModel: widget.viewModel,
                            ),
                            borderRadius: BorderRadius.circular(6),
                            child: Container(
                              padding: const EdgeInsets.symmetric(
                                horizontal: 10,
                                vertical: 4,
                              ),
                              decoration: BoxDecoration(
                                color: AppColors.subtle,
                                borderRadius: BorderRadius.circular(6),
                                border: Border.all(color: AppColors.border),
                              ),
                              child: Row(
                                mainAxisSize: MainAxisSize.min,
                                children: const [
                                  Icon(
                                    Icons.people_outline,
                                    size: 13,
                                    color: AppColors.primary,
                                  ),
                                  SizedBox(width: 4),
                                  Text(
                                    'Thành viên & điểm danh',
                                    style: TextStyle(
                                      fontSize: 11,
                                      fontWeight: FontWeight.w600,
                                      color: AppColors.primary,
                                    ),
                                  ),
                                ],
                              ),
                            ),
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
      ),
    );
  }

  Widget _buildActiveConsole(BuildContext context) {
    final active = widget.viewModel.activeMeeting!;

    return Container(
      decoration: BoxDecoration(
        color: AppColors.card,
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: AppColors.border),
      ),
      padding: const EdgeInsets.all(18),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Expanded(
                child: Text(
                  active.title,
                  style: const TextStyle(
                    fontSize: 16,
                    fontWeight: FontWeight.w700,
                    color: AppColors.textMain,
                  ),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                decoration: BoxDecoration(
                  color: AppColors.subtle,
                  borderRadius: BorderRadius.circular(6),
                ),
                child: Text(
                  active.status,
                  style: const TextStyle(
                    fontSize: 11,
                    fontWeight: FontWeight.w600,
                    color: AppColors.primary,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 4),
          Text(
            '${active.hallName} • ${active.startAt} - ${active.endAt}',
            style: const TextStyle(fontSize: 12, color: AppColors.textMuted),
          ),
          const SizedBox(height: 16),

          if (active.canControl)
            SizedBox(
              width: double.infinity,
              height: 44,
              child: ElevatedButton.icon(
                onPressed: () => HallControlSheet.show(
                  context,
                  hallId: active.hallId,
                  hallName: active.hallName,
                  viewModel: widget.viewModel,
                ),
                icon: const Icon(Icons.tune, size: 18),
                label: const Text('Điều khiển thiết bị'),
                style: ElevatedButton.styleFrom(
                  backgroundColor: AppColors.primary,
                  foregroundColor: Colors.white,
                ),
              ),
            ),
          if (active.canControl || active.isHost) ...[
            const SizedBox(height: 14),

            // Button to Manage & Attendance
            SizedBox(
              width: double.infinity,
              height: 44,
              child: OutlinedButton.icon(
                onPressed: () => MeetingManageSheet.show(
                  context,
                  bookingId: active.id,
                  viewModel: widget.viewModel,
                ),
                icon: const Icon(Icons.people_alt_outlined, size: 16),
                label: const Text('Thành viên & điểm danh'),
                style: OutlinedButton.styleFrom(
                  foregroundColor: AppColors.primary,
                  side: const BorderSide(color: AppColors.primary),
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(12),
                  ),
                ),
              ),
            ),
          ],
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final allBookings = widget.viewModel.myBookings;
    final approvedCount = allBookings.where((b) => b.isApproved).length;
    final pendingCount = allBookings.where((b) => !b.isApproved).length;
    final conflictedCount = allBookings.where((b) => b.conflict).length;

    final filteredBookings = _filter == 'approved'
        ? allBookings.where((b) => b.isApproved).toList()
        : _filter == 'pending'
        ? allBookings.where((b) => !b.isApproved).toList()
        : _filter == 'conflict'
        ? allBookings.where((b) => b.conflict).toList()
        : allBookings;

    return RefreshIndicator(
      color: AppColors.primary,
      backgroundColor: AppColors.card,
      onRefresh: widget.viewModel.refreshData,
      child: ListView(
        padding: const EdgeInsets.fromLTRB(20, 16, 20, 96),
        children: [
          // Header Row
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              const Text(
                'Cuộc họp của bạn',
                style: TextStyle(
                  fontSize: 20,
                  fontWeight: FontWeight.w700,
                  color: AppColors.textMain,
                  letterSpacing: -0.02,
                ),
              ),
              ElevatedButton.icon(
                onPressed: () => _openBookingSheet(context),
                icon: const Icon(Icons.add, size: 16),
                label: const Text('Tạo cuộc họp'),
                style: ElevatedButton.styleFrom(
                  backgroundColor: AppColors.primary,
                  foregroundColor: Colors.white,
                  padding: const EdgeInsets.symmetric(
                    horizontal: 12,
                    vertical: 8,
                  ),
                  textStyle: const TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w600,
                  ),
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(10),
                  ),
                  minimumSize: const Size(0, 36),
                ),
              ),
            ],
          ),
          const SizedBox(height: 14),

          // ACTIVE MEETING CONSOLE (IF RUNNING)
          if (widget.viewModel.activeMeeting != null) ...[
            _buildActiveConsole(context),
            const SizedBox(height: 20),
          ],

          // Filter Chips Row
          if (allBookings.isNotEmpty) ...[
            SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(
                children: [
                  _buildFilterChip('Tất cả', 'all', allBookings.length),
                  const SizedBox(width: 8),
                  _buildFilterChip('Đã duyệt', 'approved', approvedCount),
                  const SizedBox(width: 8),
                  if (pendingCount > 0) ...[
                    _buildFilterChip('Chờ duyệt', 'pending', pendingCount),
                    const SizedBox(width: 8),
                  ],
                  if (conflictedCount > 0)
                    _buildFilterChip(
                      'Trùng lịch ($conflictedCount)',
                      'conflict',
                      conflictedCount,
                    ),
                ],
              ),
            ),
            const SizedBox(height: 16),
          ],

          // Conflict Alert Banner
          if (conflictedCount > 0) ...[
            Container(
              margin: const EdgeInsets.only(bottom: 16),
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
              decoration: BoxDecoration(
                color: AppColors.dangerBg,
                borderRadius: BorderRadius.circular(14),
                border: Border.all(color: const Color(0xFFFECDD3)),
              ),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Icon(
                    Icons.warning_amber_rounded,
                    size: 20,
                    color: AppColors.danger,
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const Text(
                          'Cảnh báo xung đột lịch phòng',
                          style: TextStyle(
                            fontSize: 13,
                            fontWeight: FontWeight.w700,
                            color: AppColors.danger,
                          ),
                        ),
                        const SizedBox(height: 2),
                        Text(
                          'Có $conflictedCount cuộc họp của bạn đang bị trùng khung giờ với cuộc họp khác. Vui lòng kiểm tra và dời khung giờ phù hợp!',
                          style: const TextStyle(
                            fontSize: 11,
                            color: AppColors.danger,
                            height: 1.35,
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
          ],

          // List of bookings
          if (allBookings.isEmpty)
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 36),
              alignment: Alignment.center,
              child: Column(
                children: [
                  Container(
                    width: 52,
                    height: 52,
                    decoration: const BoxDecoration(
                      color: AppColors.subtle,
                      shape: BoxShape.circle,
                    ),
                    child: const Icon(
                      Icons.calendar_today_outlined,
                      size: 24,
                      color: AppColors.textSubtle,
                    ),
                  ),
                  const SizedBox(height: 12),
                  const Text(
                    'Bạn chưa đăng ký cuộc họp nào',
                    style: TextStyle(
                      fontSize: 14,
                      fontWeight: FontWeight.w600,
                      color: AppColors.textMain,
                    ),
                  ),
                  const SizedBox(height: 4),
                  const Text(
                    'Đặt phòng họp mới để bắt đầu phiên làm việc AIoT',
                    textAlign: TextAlign.center,
                    style: TextStyle(fontSize: 12, color: AppColors.textMuted),
                  ),
                  const SizedBox(height: 16),
                  ElevatedButton.icon(
                    onPressed: () => _openBookingSheet(context),
                    icon: const Icon(Icons.add, size: 16),
                    label: const Text('Tạo cuộc họp mới'),
                    style: ElevatedButton.styleFrom(
                      backgroundColor: AppColors.primary,
                      foregroundColor: Colors.white,
                      padding: const EdgeInsets.symmetric(
                        horizontal: 16,
                        vertical: 10,
                      ),
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(12),
                      ),
                    ),
                  ),
                ],
              ),
            )
          else if (filteredBookings.isEmpty)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 36),
              child: Center(
                child: Text(
                  'Không có cuộc họp nào ở mục này.',
                  style: const TextStyle(
                    fontSize: 13,
                    color: AppColors.textMuted,
                  ),
                ),
              ),
            )
          else
            ...filteredBookings.map((b) => _buildBookingItem(b)),
        ],
      ),
    );
  }
}
