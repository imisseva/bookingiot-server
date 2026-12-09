import 'package:flutter/services.dart' show HapticFeedback;
import 'package:flutter/material.dart';
import 'package:intl/intl.dart';
import '../../core/theme/app_theme.dart';
import '../../data/models/models.dart';
import '../view_models/app_view_model.dart';

class BookingBottomSheet extends StatefulWidget {
  final Map<String, dynamic>? draft;
  final HallModel initialHall;
  final List<HallModel> allHalls;
  final AppViewModel viewModel;

  const BookingBottomSheet({
    super.key,
    this.draft,
    required this.initialHall,
    required this.allHalls,
    required this.viewModel,
  });

  static Future<void> show(
    BuildContext context, {
    Map<String, dynamic>? draft,
    required HallModel hall,
    required List<HallModel> allHalls,
    required AppViewModel viewModel,
  }) {
    return Navigator.of(context).push(
      MaterialPageRoute(
        builder: (ctx) => BookingBottomSheet(
          draft: draft,
          initialHall: hall,
          allHalls: allHalls,
          viewModel: viewModel,
        ),
      ),
    );
  }

  @override
  State<BookingBottomSheet> createState() => _BookingBottomSheetState();
}

class _BookingBottomSheetState extends State<BookingBottomSheet> {
  final _formKey = GlobalKey<FormState>();

  late int _selectedHallId;
  bool _roomsExpanded = false;
  late TextEditingController _titleController;
  late TextEditingController _attendeeController;
  late TextEditingController _companyController;
  late TextEditingController _contentController;
  late TextEditingController _dateController;
  late TextEditingController _startTimeController;
  late TextEditingController _endTimeController;

  int _lateGraceMinutes = 15;
  late DateTime _selectedDate;
  late TimeOfDay _startTime;
  late TimeOfDay _endTime;
  bool _isSubmitting = false;
  String _availability = 'loading';
  String _availabilityMessage = 'Đang kiểm tra lịch…';
  int _lookupVersion = 0;

  static const _opening = 7 * 60;
  static const _closing = 22 * 60;

  int _minutes(TimeOfDay time) => time.hour * 60 + time.minute;
  TimeOfDay _time(int minutes) =>
      TimeOfDay(hour: minutes ~/ 60, minute: minutes % 60);

  int _firstStart(DateTime day, DateTime now) {
    final cutoff = now.add(const Duration(minutes: 30));
    final delta = cutoff.difference(DateUtils.dateOnly(day)).inMicroseconds;
    return (delta / (Duration.microsecondsPerSecond * 60)).ceil().clamp(
      _opening,
      _closing,
    );
  }

  DateTime _firstDay(DateTime now) => _firstStart(now, now) < _closing
      ? DateUtils.dateOnly(now)
      : DateTime(now.year, now.month, now.day + 1);

  String? _timeError() {
    final start = _minutes(_startTime);
    final end = _minutes(_endTime);
    if (start < _opening || end > _closing) {
      return 'Vui lòng chọn giờ họp trong khoảng 07:00–22:00.';
    }
    if (start < _firstStart(_selectedDate, DateTime.now())) {
      return 'Giờ bắt đầu phải cách hiện tại ít nhất 30 phút.';
    }
    if (end <= start) return 'Giờ kết thúc phải sau giờ bắt đầu.';
    return null;
  }

  void _syncTimes(int start, int end) {
    _startTime = _time(start);
    _endTime = _time(
      end <= start
          ? (start + 60).clamp(start + 1, _closing)
          : end.clamp(start + 1, _closing),
    );
    _startTimeController.text = _formatTimeOfDay(_startTime);
    _endTimeController.text = _formatTimeOfDay(_endTime);
  }

  Future<void> _checkAvailability() async {
    final version = ++_lookupVersion;
    final date = DateFormat('yyyy-MM-dd').format(_selectedDate);
    final error = _timeError();
    if (error != null) {
      setState(() {
        _availability = 'invalid';
        _availabilityMessage = error;
      });
      return;
    }
    setState(() {
      _availability = 'loading';
      _availabilityMessage = 'Đang kiểm tra lịch…';
    });
    try {
      final result = await widget.viewModel.apiService
          .bookingLookup('availability', {
            'hall_id': '$_selectedHallId',
            'start_at': '${date}T${_formatTimeOfDay(_startTime)}',
            'end_at': '${date}T${_formatTimeOfDay(_endTime)}',
            if (widget.draft != null)
              'booking_id': widget.draft!['id'].toString(),
          });
      if (!mounted || version != _lookupVersion) return;
      setState(() {
        _availability = result['state'];
        _availabilityMessage = result['message'];
      });
    } catch (_) {
      if (!mounted || version != _lookupVersion) return;
      setState(() {
        _availability = 'error';
        _availabilityMessage = 'Chưa kiểm tra được lịch.';
      });
    }
  }

  final DateFormat _dateFormat = DateFormat('yyyy-MM-ddTHH:mm');
  final DateFormat _dateDisplayFormat = DateFormat('dd/MM/yyyy');

  @override
  void initState() {
    super.initState();
    _selectedHallId = widget.initialHall.id;
    widget.viewModel.addListener(_refreshSchedule);
    _titleController = TextEditingController();
    _attendeeController = TextEditingController(text: '5');
    _companyController = TextEditingController();
    _contentController = TextEditingController();

    final now = DateTime.now();
    _selectedDate = _firstDay(now);
    final first = _firstStart(_selectedDate, now);
    _startTime = _time(first);
    _endTime = _time((first + 60).clamp(first + 1, _closing));

    final draft = widget.draft;
    if (draft != null) {
      final start = DateTime.parse(draft['start_at']);
      _selectedDate = DateUtils.dateOnly(start);
      _startTime = TimeOfDay.fromDateTime(start);
      _endTime = TimeOfDay.fromDateTime(DateTime.parse(draft['end_at']));
      _titleController.text = draft['title'];
      _contentController.text = draft['content'];
      _companyController.text = draft['company'];
      _attendeeController.text = draft['attendee'].toString();
      _lateGraceMinutes = draft['late_grace_minutes'];
    }
    _checkAvailability();
    _dateController = TextEditingController(
      text: _dateDisplayFormat.format(_selectedDate),
    );
    _startTimeController = TextEditingController(
      text: _formatTimeOfDay(_startTime),
    );
    _endTimeController = TextEditingController(
      text: _formatTimeOfDay(_endTime),
    );
  }

  @override
  void dispose() {
    widget.viewModel.removeListener(_refreshSchedule);
    _titleController.dispose();
    _attendeeController.dispose();
    _companyController.dispose();
    _contentController.dispose();
    _dateController.dispose();
    _startTimeController.dispose();
    _endTimeController.dispose();
    super.dispose();
  }

  void _refreshSchedule() => setState(() {});

  String _formatTimeOfDay(TimeOfDay time) =>
      '${time.hour.toString().padLeft(2, '0')}:${time.minute.toString().padLeft(2, '0')}';

  List<({String title, int start, int end})> _roomSchedule(String hallName) {
    final slots = <({String title, int start, int end})>[];
    for (final booking in widget.viewModel.calendarBookings.where(
      (b) => b.hallName == hallName,
    )) {
      final startParts = booking.startAt.split(' ');
      final endParts = booking.endAt.split(' ');
      if (startParts.length != 2 || endParts.length != 2) continue;
      final day = DateFormat('dd/MM').format(_selectedDate);
      final first = booking.startDate;
      final last = booking.lastDate;
      if (first != null && last != null) {
        if (_selectedDate.isBefore(first) || _selectedDate.isAfter(last)) {
          continue;
        }
      } else if (day != startParts.last && day != endParts.last) {
        continue;
      }
      int minutes(String hhmm) {
        final parts = hhmm.split(':');
        return int.parse(parts.first) * 60 + int.parse(parts.last);
      }

      final start = day == startParts.last ? minutes(startParts.first) : 0;
      final end = day == endParts.last ? minutes(endParts.first) : 1440;
      if (start < end) {
        slots.add((title: booking.title, start: start, end: end));
      }
    }
    slots.sort((a, b) => a.start.compareTo(b.start));
    return slots;
  }

  String _clock(int minutes) =>
      "${(minutes ~/ 60).toString().padLeft(2, '0')}:${(minutes % 60).toString().padLeft(2, '0')}";

  Future<void> _pickDate() async {
    FocusScope.of(context).unfocus();
    final now = DateTime.now();
    final firstDate = _firstDay(now);
    final lastDate = DateTime(now.year + 2, 12, 31);
    final safeInitialDate = _selectedDate.isBefore(firstDate)
        ? firstDate
        : _selectedDate;

    final picked = await showDatePicker(
      context: context,
      initialDate: safeInitialDate,
      firstDate: firstDate,
      lastDate: lastDate,
      helpText: 'Chọn ngày họp',
      cancelText: 'Hủy',
      confirmText: 'Xác nhận',
    );

    if (picked != null && mounted) {
      setState(() {
        final now = DateTime.now();
        _selectedDate = picked.isBefore(_firstDay(now))
            ? _firstDay(now)
            : picked;
        final first = _firstStart(_selectedDate, now);
        _syncTimes(
          _minutes(_startTime).clamp(first, _closing - 1),
          _minutes(_endTime),
        );
        _dateController.text = _dateDisplayFormat.format(_selectedDate);
      });
      _checkAvailability();
    }
  }

  Future<void> _pickTime(bool isStart) async {
    FocusScope.of(context).unfocus();
    final first = _firstStart(_selectedDate, DateTime.now());
    if (first >= _closing) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text(
            'Ngày này đã hết giờ đặt phòng. Vui lòng chọn ngày khác.',
          ),
        ),
      );
      return;
    }
    final start = _minutes(_startTime);
    if (!isStart && (start < first || start >= _closing)) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Vui lòng chọn lại giờ bắt đầu.')),
      );
      return;
    }
    final min = isStart ? first : start + 1;
    final max = isStart ? _closing - 1 : _closing;
    var selected = _minutes(isStart ? _startTime : _endTime).clamp(min, max);
    final picked = await showModalBottomSheet<int>(
      context: context,
      builder: (sheet) => StatefulBuilder(
        builder: (context, update) {
          final hour = selected ~/ 60;
          final minute = selected % 60;
          final firstMinute = hour == min ~/ 60 ? min % 60 : 0;
          final lastMinute = hour == max ~/ 60 ? max % 60 : 59;
          return SafeArea(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text(
                    isStart ? 'Chọn giờ bắt đầu' : 'Chọn giờ kết thúc',
                    style: Theme.of(context).textTheme.titleLarge,
                  ),
                  const SizedBox(height: 18),
                  Row(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      _BookingWheel(
                        label: 'Giờ',
                        first: min ~/ 60,
                        last: max ~/ 60,
                        value: hour,
                        onChanged: (value) => update(() {
                          selected = (value * 60 + minute).clamp(min, max);
                        }),
                      ),
                      const Text(':', style: TextStyle(fontSize: 32)),
                      _BookingWheel(
                        key: ValueKey(hour),
                        label: 'Phút',
                        first: firstMinute,
                        last: lastMinute,
                        value: minute,
                        onChanged: (value) =>
                            update(() => selected = hour * 60 + value),
                      ),
                    ],
                  ),
                  const SizedBox(height: 18),
                  Row(
                    children: [
                      Expanded(
                        child: TextButton(
                          onPressed: () => Navigator.pop(sheet),
                          child: const Text('Hủy'),
                        ),
                      ),
                      Expanded(
                        child: FilledButton(
                          onPressed: () => Navigator.pop(sheet, selected),
                          child: const Text('Xong'),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          );
        },
      ),
    );
    if (!mounted || picked == null) return;
    setState(
      () => _syncTimes(
        isStart ? picked : start,
        isStart ? _minutes(_endTime) : picked,
      ),
    );
    _checkAvailability();
  }

  Widget _roomOptions() => Padding(
    padding: const EdgeInsets.only(top: 6),
    child: Material(
      color: Colors.white,
      elevation: 2,
      shadowColor: const Color(0x28000000),
      clipBehavior: Clip.antiAlias,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(14),
        side: const BorderSide(color: AppColors.border),
      ),
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxHeight: 260),
        child: ListView.separated(
          primary: false,
          shrinkWrap: true,
          padding: const EdgeInsets.all(5),
          itemCount: widget.allHalls.length,
          separatorBuilder: (_, _) => const SizedBox(height: 2),
          itemBuilder: (_, index) {
            final hall = widget.allHalls[index];
            final selected = hall.id == _selectedHallId;
            return ListTile(
              dense: true,
              contentPadding: const EdgeInsets.symmetric(horizontal: 12),
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(9),
              ),
              selected: selected,
              selectedTileColor: AppColors.accentTint,
              selectedColor: AppColors.accent,
              title: Text(
                hall.name,
                style: const TextStyle(
                  fontSize: 14,
                  fontWeight: FontWeight.w600,
                ),
              ),
              subtitle: Text(
                [
                  '${hall.capacity} chỗ',
                  if (hall.location.isNotEmpty) hall.location,
                ].join(' • '),
                style: const TextStyle(
                  fontSize: 12,
                  color: AppColors.textMuted,
                ),
              ),
              trailing: selected
                  ? const Icon(Icons.check_rounded, size: 20)
                  : null,
              onTap: () {
                setState(() {
                  _selectedHallId = hall.id;
                  _roomsExpanded = false;
                });
                _checkAvailability();
              },
            );
          },
        ),
      ),
    ),
  );

  Future<void> _submitForm() async {
    if (!_formKey.currentState!.validate()) return;

    final startDt = DateTime(
      _selectedDate.year,
      _selectedDate.month,
      _selectedDate.day,
      _startTime.hour,
      _startTime.minute,
    );
    final endDt = DateTime(
      _selectedDate.year,
      _selectedDate.month,
      _selectedDate.day,
      _endTime.hour,
      _endTime.minute,
    );

    if (_timeError() != null) {
      await _checkAvailability();
      return;
    }

    setState(() => _isSubmitting = true);

    final res = await widget.viewModel.createBooking(
      bookingId: widget.draft?['id'],
      hallId: _selectedHallId,
      title: _titleController.text.trim(),
      startAt: _dateFormat.format(startDt),
      endAt: _dateFormat.format(endDt),
      attendee: int.tryParse(_attendeeController.text) ?? 5,
      company: _companyController.text.trim(),
      content: _contentController.text.trim(),
      lateGraceMinutes: _lateGraceMinutes,
    );

    if (!mounted) return;
    setState(() => _isSubmitting = false);

    if (res['success'] == true) {
      Navigator.of(context).pop();
      final hasConflict = res['conflict'] == true;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            hasConflict
                ? '⚠️ Đã gửi yêu cầu đăng ký (Chờ duyệt), nhưng lưu ý: Khung giờ này đang TRÙNG LỊCH với cuộc họp khác!'
                : 'Đã gửi yêu cầu đăng ký phòng họp thành công!',
          ),
          backgroundColor: hasConflict ? AppColors.warning : AppColors.accent,
          duration: Duration(seconds: hasConflict ? 5 : 3),
        ),
      );
    } else {
      if (res['state'] == 'booked') {
        setState(() {
          _availability = 'booked';
          _availabilityMessage = res['message'];
        });
      }
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            res['message'] ??
                'Không thể gửi đăng ký. Vui lòng kiểm tra kết nối mạng và thử lại.',
          ),
          backgroundColor: AppColors.danger,
        ),
      );
    }
  }

  Widget _requiredLabel(String label) => Text.rich(
    TextSpan(
      text: label,
      children: const [
        TextSpan(
          text: ' *',
          style: TextStyle(color: AppColors.danger),
        ),
      ],
    ),
    style: const TextStyle(
      fontSize: 12,
      fontWeight: FontWeight.w600,
      color: AppColors.textMuted,
    ),
  );

  Widget _sectionCard(String title, List<Widget> fields) => Card(
    color: Colors.white,
    surfaceTintColor: Colors.transparent,
    margin: const EdgeInsets.only(bottom: 14),
    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
    child: Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            title,
            style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 14),
          ...fields,
        ],
      ),
    ),
  );

  @override
  Widget build(BuildContext context) {
    final selectedHall = widget.allHalls.firstWhere(
      (h) => h.id == _selectedHallId,
      orElse: () => widget.initialHall,
    );

    final slots = _roomSchedule(selectedHall.name);
    final canSubmit =
        _availability == 'available' || _availability == 'pending_overlap';
    final statusColor = switch (_availability) {
      'available' => AppColors.accent,
      'pending_overlap' => AppColors.warning,
      'loading' => AppColors.textMuted,
      _ => AppColors.danger,
    };
    return Scaffold(
      backgroundColor: AppColors.canvas,
      appBar: AppBar(
        backgroundColor: AppColors.card,
        surfaceTintColor: Colors.transparent,
        elevation: 0,
        title: const Text(
          'Đăng ký phòng họp',
          style: TextStyle(
            fontSize: 18,
            fontWeight: FontWeight.w700,
            color: AppColors.textMain,
          ),
        ),
        bottom: const PreferredSize(
          preferredSize: Size.fromHeight(1),
          child: Divider(height: 1, color: AppColors.border),
        ),
      ),
      bottomNavigationBar: Material(
        color: Colors.white,
        elevation: 6,
        child: SafeArea(
          top: false,
          child: Padding(
            padding: const EdgeInsets.fromLTRB(18, 8, 18, 12),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                // Submit Button
                SizedBox(
                  width: double.infinity,
                  height: 48,
                  child: ElevatedButton(
                    onPressed: _isSubmitting || !canSubmit ? null : _submitForm,
                    child: _isSubmitting
                        ? const SizedBox(
                            width: 20,
                            height: 20,
                            child: CircularProgressIndicator(
                              strokeWidth: 2,
                              color: Colors.white,
                            ),
                          )
                        : Text(
                            widget.draft == null
                                ? 'Gửi yêu cầu đăng ký'
                                : 'Lưu thay đổi',
                          ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
      body: SafeArea(
        bottom: false,
        child: Form(
          key: _formKey,
          child: SingleChildScrollView(
            padding: const EdgeInsets.fromLTRB(20, 18, 20, 28),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                _sectionCard('Phòng & Thời gian', [
                  // Hall Selector Dropdown
                  _requiredLabel('Không gian phòng họp'),
                  const SizedBox(height: 6),
                  InkWell(
                    onTap: () {
                      FocusScope.of(context).unfocus();
                      setState(() => _roomsExpanded = !_roomsExpanded);
                    },
                    borderRadius: BorderRadius.circular(12),
                    child: Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 14,
                        vertical: 10,
                      ),
                      decoration: BoxDecoration(
                        color: const Color(0xFFFAFAF9),
                        borderRadius: BorderRadius.circular(12),
                        border: Border.all(color: AppColors.border),
                      ),
                      child: Row(
                        children: [
                          const Icon(
                            Icons.meeting_room_outlined,
                            size: 18,
                            color: AppColors.accent,
                          ),
                          const SizedBox(width: 10),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  selectedHall.name,
                                  style: const TextStyle(
                                    fontWeight: FontWeight.w600,
                                  ),
                                ),
                                Text(
                                  [
                                    "${selectedHall.capacity} người",
                                    if (selectedHall.location.isNotEmpty)
                                      selectedHall.location,
                                  ].join(' • '),
                                  style: const TextStyle(
                                    fontSize: 12,
                                    color: AppColors.textMuted,
                                  ),
                                ),
                              ],
                            ),
                          ),
                          Icon(
                            _roomsExpanded
                                ? Icons.expand_less_rounded
                                : Icons.expand_more_rounded,
                            size: 20,
                            color: AppColors.textMuted,
                          ),
                        ],
                      ),
                    ),
                  ),
                  AnimatedSize(
                    duration: const Duration(milliseconds: 160),
                    alignment: Alignment.topCenter,
                    child: _roomsExpanded
                        ? _roomOptions()
                        : const SizedBox.shrink(),
                  ),
                  const SizedBox(height: 14),

                  // Meeting Date
                  _requiredLabel('Ngày họp'),
                  const SizedBox(height: 6),
                  TextFormField(
                    controller: _dateController,
                    readOnly: true,
                    onTap: _pickDate,
                    style: const TextStyle(
                      fontSize: 14,
                      fontWeight: FontWeight.w600,
                      color: AppColors.textMain,
                    ),
                    decoration: const InputDecoration(
                      filled: true,
                      fillColor: Color(0xFFFAFAF9),
                      contentPadding: EdgeInsets.symmetric(
                        horizontal: 14,
                        vertical: 12,
                      ),
                      suffixIcon: Icon(
                        Icons.calendar_today_outlined,
                        size: 18,
                        color: AppColors.textMuted,
                      ),
                    ),
                  ),
                  const SizedBox(height: 14),

                  if (slots.isNotEmpty)
                    Container(
                      width: double.infinity,
                      padding: const EdgeInsets.all(14),
                      decoration: BoxDecoration(
                        color: AppColors.accentTint,
                        borderRadius: BorderRadius.circular(14),
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Row(
                            children: [
                              Icon(
                                Icons.event_note_outlined,
                                color: AppColors.accent,
                                size: 19,
                              ),
                              SizedBox(width: 8),
                              Text(
                                'Lịch phòng trong ngày',
                                style: TextStyle(fontWeight: FontWeight.w700),
                              ),
                            ],
                          ),
                          for (final slot in slots)
                            Container(
                              margin: const EdgeInsets.only(top: 8),
                              padding: const EdgeInsets.all(10),
                              decoration: BoxDecoration(
                                color: AppColors.card,
                                borderRadius: BorderRadius.circular(10),
                              ),
                              child: Row(
                                children: [
                                  Expanded(
                                    child: Column(
                                      crossAxisAlignment:
                                          CrossAxisAlignment.start,
                                      children: [
                                        Text(
                                          '${_clock(slot.start)} – ${_clock(slot.end)}',
                                          style: const TextStyle(
                                            fontWeight: FontWeight.w700,
                                          ),
                                        ),
                                        Text(slot.title),
                                      ],
                                    ),
                                  ),
                                  const SizedBox(width: 8),
                                  const Text(
                                    'Đã duyệt',
                                    style: TextStyle(
                                      fontSize: 12,
                                      color: AppColors.accent,
                                    ),
                                  ),
                                ],
                              ),
                            ),
                        ],
                      ),
                    ),
                  const SizedBox(height: 14),
                  // Start & End Time
                  Row(
                    children: [
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            _requiredLabel('Giờ bắt đầu'),
                            const SizedBox(height: 6),
                            TextFormField(
                              controller: _startTimeController,
                              readOnly: true,
                              onTap: () => _pickTime(true),
                              style: const TextStyle(
                                fontSize: 15,
                                fontWeight: FontWeight.w700,
                                color: AppColors.textMain,
                              ),
                              decoration: const InputDecoration(
                                filled: true,
                                fillColor: Color(0xFFFAFAF9),
                                contentPadding: EdgeInsets.symmetric(
                                  horizontal: 14,
                                  vertical: 12,
                                ),
                                suffixIcon: Icon(
                                  Icons.access_time_rounded,
                                  size: 18,
                                  color: AppColors.textMuted,
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(width: 12),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            _requiredLabel('Giờ kết thúc'),
                            const SizedBox(height: 6),
                            TextFormField(
                              controller: _endTimeController,
                              readOnly: true,
                              onTap: () => _pickTime(false),
                              style: const TextStyle(
                                fontSize: 15,
                                fontWeight: FontWeight.w700,
                                color: AppColors.textMain,
                              ),
                              decoration: const InputDecoration(
                                filled: true,
                                fillColor: Color(0xFFFAFAF9),
                                contentPadding: EdgeInsets.symmetric(
                                  horizontal: 14,
                                  vertical: 12,
                                ),
                                suffixIcon: Icon(
                                  Icons.access_time_rounded,
                                  size: 18,
                                  color: AppColors.textMuted,
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 14),

                  Row(
                    children: [
                      Icon(
                        _availability == 'available'
                            ? Icons.check_circle_outline
                            : Icons.info_outline,
                        size: 18,
                        color: statusColor,
                      ),
                      const SizedBox(width: 6),
                      Expanded(
                        child: Text(
                          _availabilityMessage,
                          style: TextStyle(color: statusColor),
                        ),
                      ),
                      if (_availability == 'error')
                        TextButton(
                          onPressed: _checkAvailability,
                          child: const Text('Thử lại'),
                        ),
                    ],
                  ),
                  const SizedBox(height: 14),
                ]),
                _sectionCard('Nội dung chính', [
                  // Meeting Title
                  _requiredLabel('Chủ đề cuộc họp'),
                  const SizedBox(height: 6),
                  TextFormField(
                    controller: _titleController,
                    decoration: const InputDecoration(
                      filled: true,
                      fillColor: Color(0xFFFAFAF9),
                      hintText: 'ví dụ: Họp R&D Triển Khai IoT',
                    ),
                    style: const TextStyle(fontSize: 14),
                    validator: (val) {
                      if (val == null || val.trim().isEmpty) {
                        return 'Vui lòng nhập chủ đề cuộc họp';
                      }
                      return null;
                    },
                  ),
                  const SizedBox(height: 14),

                  // Attendees & Company
                  Row(
                    children: [
                      Expanded(
                        flex: 1,
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            _requiredLabel('Số người'),
                            const SizedBox(height: 6),
                            TextFormField(
                              controller: _attendeeController,
                              keyboardType: TextInputType.number,
                              decoration: const InputDecoration(
                                filled: true,
                                fillColor: Color(0xFFFAFAF9),
                                hintText: '5',
                              ),
                              style: const TextStyle(fontSize: 14),
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        flex: 2,
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            const Text(
                              'Đơn vị / Ban dự án',
                              style: TextStyle(
                                fontSize: 12,
                                fontWeight: FontWeight.w600,
                                color: AppColors.textMuted,
                              ),
                            ),
                            const SizedBox(height: 6),
                            TextFormField(
                              controller: _companyController,
                              decoration: const InputDecoration(
                                filled: true,
                                fillColor: Color(0xFFFAFAF9),
                                hintText: 'Nhóm R&D',
                              ),
                              style: const TextStyle(fontSize: 14),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 14),
                ]),
                _sectionCard('Bổ sung & Điểm danh', [
                  // Content / Description
                  const Text(
                    'Nội dung cuộc họp',
                    style: TextStyle(
                      fontSize: 12,
                      fontWeight: FontWeight.w600,
                      color: AppColors.textMuted,
                    ),
                  ),
                  const SizedBox(height: 6),
                  TextFormField(
                    controller: _contentController,
                    maxLines: 2,
                    decoration: const InputDecoration(
                      filled: true,
                      fillColor: Color(0xFFFAFAF9),
                      hintText: 'Tóm tắt mục tiêu phiên họp...',
                    ),
                    style: const TextStyle(fontSize: 13),
                  ),
                  const SizedBox(height: 14),

                  // Late Grace Period
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      const Text(
                        'Thời gian cho phép đến muộn',
                        style: TextStyle(
                          fontSize: 12,
                          fontWeight: FontWeight.w600,
                          color: AppColors.textMuted,
                        ),
                      ),
                      Text(
                        '$_lateGraceMinutes phút',
                        style: const TextStyle(
                          fontSize: 12,
                          fontWeight: FontWeight.w700,
                          color: AppColors.accent,
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 6),
                  Row(
                    children: [5, 10, 15, 30].map((mins) {
                      final isSelected = _lateGraceMinutes == mins;
                      return Expanded(
                        child: Padding(
                          padding: const EdgeInsets.only(right: 6),
                          child: InkWell(
                            onTap: () =>
                                setState(() => _lateGraceMinutes = mins),
                            borderRadius: BorderRadius.circular(8),
                            child: Container(
                              height: 36,
                              decoration: BoxDecoration(
                                color: isSelected
                                    ? AppColors.accentTint
                                    : AppColors.subtle,
                                borderRadius: BorderRadius.circular(8),
                                border: Border.all(
                                  color: isSelected
                                      ? AppColors.accent
                                      : AppColors.border,
                                  width: isSelected ? 1.5 : 1.0,
                                ),
                              ),
                              alignment: Alignment.center,
                              child: Text(
                                '$mins phút',
                                style: TextStyle(
                                  fontSize: 11,
                                  fontWeight: isSelected
                                      ? FontWeight.w700
                                      : FontWeight.w500,
                                  color: isSelected
                                      ? AppColors.accent
                                      : AppColors.textMain,
                                ),
                              ),
                            ),
                          ),
                        ),
                      );
                    }).toList(),
                  ),
                ]),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _BookingWheel extends StatefulWidget {
  const _BookingWheel({
    super.key,
    required this.label,
    required this.first,
    required this.last,
    required this.value,
    required this.onChanged,
  });
  final String label;
  final int first, last, value;
  final ValueChanged<int> onChanged;

  @override
  State<_BookingWheel> createState() => _BookingWheelState();
}

class _BookingWheelState extends State<_BookingWheel> {
  late final controller = FixedExtentScrollController(
    initialItem: widget.value - widget.first,
  );

  @override
  void dispose() {
    controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Semantics(
    label: widget.label,
    child: SizedBox(
      width: 90,
      height: 156,
      child: ListWheelScrollView.useDelegate(
        controller: controller,
        itemExtent: 52,
        perspective: 0.003,
        diameterRatio: 1.5,
        physics: const FixedExtentScrollPhysics(),
        useMagnifier: true,
        magnification: 1.15,
        overAndUnderCenterOpacity: 0.35,
        onSelectedItemChanged: (index) {
          HapticFeedback.selectionClick();
          widget.onChanged(widget.first + index);
        },
        childDelegate: ListWheelChildBuilderDelegate(
          childCount: widget.last - widget.first + 1,
          builder: (_, index) {
            final value = widget.first + index;
            final selected = value == widget.value;
            return Center(
              child: Text(
                value.toString().padLeft(2, '0'),
                style: TextStyle(
                  fontSize: selected ? 36 : 22,
                  fontWeight: selected ? FontWeight.w800 : FontWeight.w500,
                ),
              ),
            );
          },
        ),
      ),
    ),
  );
}
