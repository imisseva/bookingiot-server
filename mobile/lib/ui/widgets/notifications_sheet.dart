import '../screens/booking_sheet.dart';
import 'package:flutter/material.dart';
import '../../core/theme/app_theme.dart';
import '../../data/models/models.dart';
import '../view_models/app_view_model.dart';
import 'hall_detail_sheet.dart';
import 'invitation_detail_sheet.dart';
import 'meeting_manage_sheet.dart';

class NotificationsSheet extends StatefulWidget {
  final AppViewModel viewModel;

  const NotificationsSheet({super.key, required this.viewModel});

  static Future<void> show(BuildContext context, AppViewModel viewModel) {
    return showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (ctx) => NotificationsSheet(viewModel: viewModel),
    );
  }

  @override
  State<NotificationsSheet> createState() => _NotificationsSheetState();
}

class _NotificationsSheetState extends State<NotificationsSheet> {
  bool _isLoading = true;
  bool _isNavigating = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() => _isLoading = true);
    await widget.viewModel.fetchNotifications();
    if (mounted) {
      setState(() => _isLoading = false);
    }
  }

  IconData _getIcon(String type) {
    switch (type) {
      case 'BOOKING_APPROVED':
        return Icons.check_circle_outline;
      case 'BOOKING_REJECTED':
        return Icons.cancel_outlined;
      case 'MEETING_INVITE':
        return Icons.mail_outline;
      case 'INVITE_RESPONSE':
        return Icons.how_to_reg_outlined;
      case 'STRANGER_ALERT':
        return Icons.warning_amber_rounded;
      default:
        return Icons.notifications_none;
    }
  }

  Color _getIconColor(String type) {
    switch (type) {
      case 'BOOKING_APPROVED':
        return AppColors.accent;
      case 'BOOKING_REJECTED':
        return AppColors.danger;
      case 'MEETING_INVITE':
        return const Color(0xFF2563EB);
      case 'STRANGER_ALERT':
        return AppColors.warning;
      default:
        return AppColors.textMain;
    }
  }

  Future<void> _handleNotificationTap(NotificationItemModel item) async {
    if (_isNavigating) return;
    _isNavigating = true;

    if (!item.isRead) {
      widget.viewModel.markNotificationsRead(id: item.id);
    }
    final url = item.actionUrl?.trim() ?? '';
    if (url.isEmpty) {
      _isNavigating = false;
      return;
    }

    if (!widget.viewModel.isLoggedIn) {
      _isNavigating = false;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại để mở liên kết.'),
          backgroundColor: AppColors.warning,
        ),
      );
      return;
    }

    final reschedule = RegExp(r'/bookings/(\d+)/reschedule/').firstMatch(url);
    if (reschedule != null) {
      try {
        final vm = widget.viewModel;
        final draft = await vm.apiService.bookingLookup('${reschedule.group(1)}/reschedule', {});
        if (!mounted) return;
        final hall = vm.halls.firstWhere((h) => h.id == draft['hall_id']);
        await BookingBottomSheet.show(context, hall: hall, allHalls: vm.halls, viewModel: vm, draft: draft);
      } catch (e) {
        if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e is FormatException ? e.message : 'Không thể mở yêu cầu đổi lịch.')));
      } finally { _isNavigating = false; }
      return;
    }

    // Check if it's an invitation: /bookings/invite/<token>/ or /invitations/
    final inviteMatch = RegExp(r'/(?:bookings/invite|invitations)/([A-Za-z0-9_-]+)').firstMatch(url);
    if (inviteMatch != null) {
      final token = inviteMatch.group(1)!;
      Navigator.of(context).pop();
      InvitationDetailSheet.show(
        context,
        token: token,
        viewModel: widget.viewModel,
      );
      return;
    }

    if (url.contains('/invite/') || url.contains('invitations')) {
      Navigator.of(context).pop();
      widget.viewModel.switchTab(2);
      widget.viewModel.refreshData();
      return;
    }

    // Check if it's booking management: /bookings/<id>/...
    final bookingMatch = RegExp(r'/bookings/(\d+)').firstMatch(url);
    if (bookingMatch != null) {
      final id = int.tryParse(bookingMatch.group(1)!);
      if (id != null) {
        Navigator.of(context).pop();
        MeetingManageSheet.show(context, bookingId: id, viewModel: widget.viewModel);
        return;
      }
    }

    final hallMatch = RegExp(r'/halls/(\d+)').firstMatch(url);
    if (hallMatch != null) {
      final hallId = int.tryParse(hallMatch.group(1)!);
      if (hallId != null) {
        Navigator.of(context).pop();
        final hall = widget.viewModel.halls.firstWhere(
          (h) => h.id == hallId,
          orElse: () => HallModel(
            id: hallId,
            name: 'Phòng họp #$hallId',
            capacity: 0,
            location: '',
            status: '',
            imageUrl: null,
            nodeId: null,
            nodeOnline: false,
            userCanControlNow: false,
          ),
        );
        HallDetailSheet.show(
          context,
          hall: hall,
          viewModel: widget.viewModel,
          onControl: () {},
        );
        return;
      }
    }

    Navigator.of(context).pop();
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: widget.viewModel,
      builder: (context, _) {
        final notifications = widget.viewModel.notifications;

        return Container(
          height: MediaQuery.of(context).size.height * 0.75,
          decoration: const BoxDecoration(
            color: AppColors.card,
            borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
          ),
          child: Column(
            children: [
              // Drag handle
              Container(
                margin: const EdgeInsets.only(top: 12, bottom: 8),
                width: 40,
                height: 4,
                decoration: BoxDecoration(
                  color: AppColors.border,
                  borderRadius: BorderRadius.circular(2),
                ),
              ),

              // Header
              Padding(
                padding: const EdgeInsets.fromLTRB(20, 8, 16, 12),
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Row(
                      children: [
                        const Text(
                          'Thông báo',
                          style: TextStyle(
                            fontSize: 18,
                            fontWeight: FontWeight.w700,
                            color: AppColors.textMain,
                          ),
                        ),
                        if (widget.viewModel.unreadNotificationsCount > 0) ...[
                          const SizedBox(width: 8),
                          Container(
                            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                            decoration: BoxDecoration(
                              color: AppColors.danger,
                              borderRadius: BorderRadius.circular(999),
                            ),
                            child: Text(
                              '${widget.viewModel.unreadNotificationsCount} mới',
                              style: const TextStyle(
                                fontSize: 11,
                                fontWeight: FontWeight.w700,
                                color: Colors.white,
                              ),
                            ),
                          ),
                        ],
                      ],
                    ),
                    TextButton(
                      onPressed: () async {
                        await widget.viewModel.markNotificationsRead();
                      },
                      child: const Text(
                        'Đã đọc tất cả',
                        style: TextStyle(fontSize: 13, color: AppColors.accent, fontWeight: FontWeight.w600),
                      ),
                    ),
                  ],
                ),
              ),
              const Divider(height: 1, color: AppColors.border),

              // Content
              Expanded(
                child: _isLoading
                    ? const Center(child: CircularProgressIndicator(color: AppColors.accent))
                    : notifications.isEmpty
                        ? Center(
                            child: Column(
                              mainAxisAlignment: MainAxisAlignment.center,
                              children: const [
                                Icon(Icons.notifications_off_outlined, size: 48, color: AppColors.textSubtle),
                                SizedBox(height: 12),
                                Text(
                                  'Chưa có thông báo nào.',
                                  style: TextStyle(fontSize: 14, color: AppColors.textMuted),
                                ),
                              ],
                            ),
                          )
                        : ListView.separated(
                            padding: const EdgeInsets.symmetric(vertical: 8),
                            itemCount: notifications.length,
                            separatorBuilder: (_, index) => const Divider(height: 1, color: AppColors.subtle, indent: 64),
                            itemBuilder: (context, index) {
                              final item = notifications[index];
                              final icon = _getIcon(item.notificationType);
                              final color = _getIconColor(item.notificationType);

                              return InkWell(
                                onTap: () => _handleNotificationTap(item),
                                child: Container(
                                  color: item.isRead ? Colors.transparent : AppColors.accentTint.withValues(alpha: 0.3),
                                  padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 12),
                                  child: Row(
                                    crossAxisAlignment: CrossAxisAlignment.start,
                                    children: [
                                      Container(
                                        width: 38,
                                        height: 38,
                                        decoration: BoxDecoration(
                                          color: color.withValues(alpha: 0.12),
                                          shape: BoxShape.circle,
                                        ),
                                        child: Icon(icon, color: color, size: 20),
                                      ),
                                      const SizedBox(width: 14),
                                      Expanded(
                                        child: Column(
                                          crossAxisAlignment: CrossAxisAlignment.start,
                                          children: [
                                            Row(
                                              mainAxisAlignment: MainAxisAlignment.spaceBetween,
                                              children: [
                                                Expanded(
                                                  child: Text(
                                                    item.subject,
                                                    style: TextStyle(
                                                      fontSize: 13,
                                                      fontWeight: item.isRead ? FontWeight.w600 : FontWeight.w700,
                                                      color: AppColors.textMain,
                                                    ),
                                                    maxLines: 1,
                                                    overflow: TextOverflow.ellipsis,
                                                  ),
                                                ),
                                                Text(
                                                  item.createdAt,
                                                  style: const TextStyle(fontSize: 11, color: AppColors.textSubtle),
                                                ),
                                              ],
                                            ),
                                            const SizedBox(height: 4),
                                            Text(
                                              item.message,
                                              style: const TextStyle(fontSize: 12, color: AppColors.textMuted, height: 1.4),
                                              maxLines: 3,
                                              overflow: TextOverflow.ellipsis,
                                            ),
                                            if (item.actionUrl?.endsWith('/reschedule/') == true)
                                              TextButton(onPressed: () => _handleNotificationTap(item), child: const Text('Đổi giờ hoặc phòng')),
                                          ],
                                        ),
                                      ),
                                    ],
                                  ),
                                ),
                              );
                            },
                          ),
              ),
            ],
          ),
        );
      },
    );
  }
}
