import 'package:flutter/material.dart';
import '../../core/theme/app_theme.dart';
import '../../data/models/models.dart';
import '../view_models/app_view_model.dart';

class CalendarTab extends StatefulWidget {
  final AppViewModel viewModel;

  const CalendarTab({super.key, required this.viewModel});

  @override
  State<CalendarTab> createState() => _CalendarTabState();
}

class _CalendarTabState extends State<CalendarTab> {
  Map<String, String> _parseStartAndEnd(String startStr, String endStr) {
    // startStr: e.g. "19:49 20/11" or "2026-11-20 19:49"
    final sParts = startStr.trim().split(RegExp(r'\s+'));
    String time = sParts.isNotEmpty ? sParts[0] : '--:--';
    String date = sParts.length > 1 ? sParts[1] : '';

    if (!time.contains(':') && date.contains(':')) {
      final tmp = time;
      time = date;
      date = tmp;
    }

    String endTimeOnly = '';
    if (endStr.isNotEmpty) {
      final eParts = endStr.trim().split(RegExp(r'\s+'));
      if (eParts.isNotEmpty) {
        endTimeOnly = eParts[0].contains(':')
            ? eParts[0]
            : (eParts.length > 1 ? eParts[1] : eParts[0]);
      }
    }

    return {'time': time, 'date': date, 'endTime': endTimeOnly};
  }

  Widget _buildCalendarCard(CalendarBookingModel b) {
    final parsed = _parseStartAndEnd(b.startAt, b.endAt);

    return Container(
      margin: const EdgeInsets.only(bottom: 12),
      decoration: BoxDecoration(
        color: AppColors.card,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(
          color: AppColors.accent.withValues(alpha: 0.3),
          width: 1,
        ),
        boxShadow: const [
          BoxShadow(
            color: Color.fromRGBO(0, 0, 0, 0.02),
            blurRadius: 8,
            offset: Offset(0, 2),
          ),
        ],
      ),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(16),
        child: IntrinsicHeight(
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              // Left Accent indicator stripe
              Container(width: 4, color: AppColors.accent),

              // Date & Time Box
              Container(
                width: 76,
                padding: const EdgeInsets.symmetric(
                  vertical: 14,
                  horizontal: 6,
                ),
                color: AppColors.accentTint.withValues(alpha: 0.4),
                child: Column(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    Text(
                      parsed['time']!,
                      style: const TextStyle(
                        fontSize: 14,
                        fontWeight: FontWeight.w700,
                        color: AppColors.accent,
                      ),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                    if (parsed['date']!.isNotEmpty) ...[
                      const SizedBox(height: 2),
                      Text(
                        parsed['date']!,
                        style: const TextStyle(
                          fontSize: 11,
                          fontWeight: FontWeight.w600,
                          color: AppColors.textMuted,
                        ),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ],
                    if (parsed['endTime']!.isNotEmpty) ...[
                      const SizedBox(height: 2),
                      Text(
                        'đến ${parsed['endTime']}',
                        style: TextStyle(
                          fontSize: 9,
                          fontWeight: FontWeight.w500,
                          color: AppColors.textMuted.withValues(alpha: 0.8),
                        ),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ],
                  ],
                ),
              ),

              // Meeting Details
              Expanded(
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(14, 12, 14, 12),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      // Meeting Title (Allows 2 full lines)
                      Text(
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
                      const SizedBox(height: 8),

                      // Room Info with icon
                      Row(
                        children: [
                          const Icon(
                            Icons.meeting_room_outlined,
                            size: 13,
                            color: AppColors.accent,
                          ),
                          const SizedBox(width: 5),
                          Expanded(
                            child: Text(
                              b.hallName.isNotEmpty
                                  ? b.hallName
                                  : 'Phòng họp cơ quan',
                              style: const TextStyle(
                                fontSize: 12,
                                fontWeight: FontWeight.w600,
                                color: AppColors.accent,
                              ),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 4),

                      // Host Info
                      Row(
                        children: [
                          const Icon(
                            Icons.person_outline,
                            size: 13,
                            color: AppColors.textMuted,
                          ),
                          const SizedBox(width: 5),
                          Expanded(
                            child: Text(
                              'Chủ trì: ${b.host.isNotEmpty ? b.host : "Ban tổ chức"}',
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
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  DateTime _day = DateUtils.dateOnly(DateTime.now());
  bool _collapsed = false;

  DateTime? _legacyDate(String value) {
    final iso = DateTime.tryParse(value);
    if (iso != null) return DateUtils.dateOnly(iso);
    final parts = RegExp(r'(\d{1,2})/(\d{1,2})$').firstMatch(value);
    if (parts == null) return null;
    return DateTime(
      DateTime.now().year,
      int.parse(parts[2]!),
      int.parse(parts[1]!),
    );
  }

  bool _occursOn(CalendarBookingModel booking, DateTime day) {
    final start = booking.startDate ?? _legacyDate(booking.startAt);
    if (start == null) return false;
    final last = booking.lastDate ?? _legacyDate(booking.endAt) ?? start;
    return !day.isBefore(start) && !day.isAfter(last);
  }

  void _move(int direction) {
    setState(() {
      _day = _collapsed
          ? DateTime(_day.year, _day.month, _day.day + 7 * direction)
          : DateTime(_day.year, _day.month + direction);
    });
  }

  Widget _calendar(List<CalendarBookingModel> bookings) {
    final first = _collapsed ? _day : DateTime(_day.year, _day.month);
    final offset = first.weekday - 1;
    final days = DateUtils.getDaysInMonth(_day.year, _day.month);
    final weeks = _collapsed ? 1 : ((offset + days) / 7).ceil();
    Widget cell(int index) {
      final date = DateTime(
        first.year,
        first.month,
        first.day - offset + index,
      );
      final selected = DateUtils.isSameDay(_day, date);
      final hasMeeting = bookings.any((b) => _occursOn(b, date));
      return Expanded(
        child: Semantics(
          button: true,
          selected: selected,
          label:
              '${date.day}/${date.month}/${date.year}${hasMeeting ? ", có cuộc họp" : ""}',
          child: InkWell(
            onTap: () => setState(() => _day = date),
            child: SizedBox(
              height: 48,
              child: Center(
                child: Container(
                  width: 40,
                  height: 40,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    color: selected ? AppColors.accentTint : null,
                  ),
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      Text(
                        '${date.day}',
                        style: TextStyle(
                          color: date.month == _day.month
                              ? AppColors.textMain
                              : AppColors.textSubtle,
                          fontWeight: selected
                              ? FontWeight.bold
                              : FontWeight.normal,
                        ),
                      ),
                      const SizedBox(height: 2),
                      Container(
                        width: 5,
                        height: 5,
                        decoration: BoxDecoration(
                          shape: BoxShape.circle,
                          color: hasMeeting
                              ? AppColors.accent
                              : Colors.transparent,
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ),
      );
    }

    return Card(
      color: AppColors.card,
      elevation: 3,
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          children: [
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                IconButton(
                  tooltip: _collapsed ? 'Tuần trước' : 'Tháng trước',
                  icon: const Icon(Icons.chevron_left),
                  onPressed: () => _move(-1),
                ),
                Text(
                  'Tháng ${_day.month}, ${_day.year}',
                  style: const TextStyle(
                    fontWeight: FontWeight.bold,
                    color: AppColors.accent,
                  ),
                ),
                IconButton(
                  tooltip: _collapsed ? 'Tuần sau' : 'Tháng sau',
                  icon: const Icon(Icons.chevron_right),
                  onPressed: () => _move(1),
                ),
              ],
            ),
            Row(
              children: [
                for (final label in ['T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN'])
                  Expanded(
                    child: Center(
                      child: Text(
                        label,
                        style: const TextStyle(fontWeight: FontWeight.bold),
                      ),
                    ),
                  ),
              ],
            ),
            for (int week = 0; week < weeks; week++)
              Row(children: List.generate(7, (i) => cell(week * 7 + i))),
            TextButton(
              onPressed: () => setState(() => _collapsed = !_collapsed),
              child: Text(_collapsed ? 'Mở rộng' : 'Thu gọn'),
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final all = widget.viewModel.calendarBookings;
    final daily = all.where((b) => _occursOn(b, _day));
    return RefreshIndicator(
      onRefresh: widget.viewModel.refreshData,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.fromLTRB(16, 16, 16, 96),
        children: [
          const Text(
            'Lịch phòng họp',
            style: TextStyle(fontSize: 20, fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 10),
          _calendar(all),
          const SizedBox(height: 16),
          Text(
            'Lịch ngày ${_day.day}/${_day.month}/${_day.year}',
            style: const TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 8),
          if (daily.isEmpty)
            const Center(child: Text('Ngày này chưa có lịch họp.')),
          ...daily.map(_buildCalendarCard),
        ],
      ),
    );
  }
}
