import 'dart:async';
import 'package:flutter/material.dart';
import '../../data/models/models.dart';
import '../../data/services/api_service.dart';

class AppViewModel extends ChangeNotifier {
  final ApiService _apiService = ApiService();

  ApiService get apiService => _apiService;
  bool get isLoggedIn => _apiService.isLoggedIn;

  bool _isLoading = false;
  bool get isLoading => _isLoading;

  String? _errorMessage;
  String? get errorMessage => _errorMessage;

  UserModel? _user;
  UserModel? get user => _user;

  List<HallModel> _halls = [];
  List<HallModel> get halls {
    if (_hallFilter == 'ready') {
      return _halls.where((h) => h.isReady).toList();
    } else if (_hallFilter == 'maintenance') {
      return _halls.where((h) => !h.isReady).toList();
    }
    return _halls;
  }

  int get totalHallsCount => _halls.length;
  int get readyHallsCount => _halls.where((h) => h.isReady).length;
  int get maintenanceHallsCount => _halls.where((h) => !h.isReady).length;

  List<BookingModel> _myBookings = [];
  List<BookingModel> get myBookings => _myBookings;

  ActiveMeetingModel? _activeMeeting;
  ActiveMeetingModel? get activeMeeting => _activeMeeting;

  List<InvitationModel> _invitations = [];
  List<InvitationModel> get invitations => _invitations;
  int get pendingInvitationsCount => _invitations.where((i) => i.isPending).length;

  List<CalendarBookingModel> _calendarBookings = [];
  List<CalendarBookingModel> get calendarBookings => _calendarBookings;

  String _hallFilter = 'all';
  String get hallFilter => _hallFilter;

  int _selectedTabIndex = 0;
  int get selectedTabIndex => _selectedTabIndex;
  void switchTab(int index) {
    _selectedTabIndex = index;
    notifyListeners();
  }

  // Real Hardware telemetry states
  double _lightPwm = 0;
  double get lightPwm => _lightPwm;
  double _confirmedLightPwm = 0;

  double _fanPwm = 0;
  double get fanPwm => _fanPwm;
  double _confirmedFanPwm = 0;

  bool _isDoorUnlocked = false;
  bool get isDoorUnlocked => _isDoorUnlocked;
  int _doorSecondsRemaining = 0;
  int get doorSecondsRemaining => _doorSecondsRemaining;
  Timer? _doorTimer;
  Timer? _lightDebounceTimer;
  Timer? _fanDebounceTimer;

  AppViewModel() {
    _init();
  }

  Future<void> _init() async {
    await _apiService.init();
    await refreshData();
    if (_apiService.isLoggedIn) {
      _apiService.startRealtimeSync(() {
        refreshData(silent: true);
        fetchNotifications();
      });
    }
  }

  Future<bool> login(String username, String password) async {
    _isLoading = true;
    _errorMessage = null;
    notifyListeners();

    final success = await _apiService.login(username, password);
    if (success) {
      await refreshData();
      await fetchNotifications();
      _apiService.startRealtimeSync(() {
        refreshData(silent: true);
        fetchNotifications();
      });
    } else {
      _isLoading = false;
      _errorMessage = _apiService.lastLoginError ?? 'Đăng nhập không thành công';
      notifyListeners();
    }
    return success;
  }

  Future<void> logout() async {
    _apiService.stopRealtimeSync();
    await _apiService.logout();
    _user = null;
    _halls = [];
    _myBookings = [];
    _invitations = [];
    _calendarBookings = [];
    _activeMeeting = null;
    notifyListeners();
  }

  void setHallFilter(String filter) {
    _hallFilter = filter;
    notifyListeners();
  }

  void setLightPwm(double val) {
    _lightPwm = val;
    notifyListeners();

    _lightDebounceTimer?.cancel();
    _lightDebounceTimer = Timer(const Duration(milliseconds: 300), () async {
      final hallId = _activeMeeting?.hallId;
      if (hallId != null && (_activeMeeting?.canControl ?? false)) {
        final res = await _apiService.sendIoTCommand(hallId, 'set_light_level', level: val.round());
        if (res['ok'] == true) {
          _confirmedLightPwm = val;
        } else {
          _lightPwm = _confirmedLightPwm;
          _errorMessage = res['error'] ?? res['message'] ?? 'Lỗi điều khiển đèn';
          notifyListeners();
        }
      }
    });
  }

  void setFanPwm(double val) {
    _fanPwm = val;
    notifyListeners();

    _fanDebounceTimer?.cancel();
    _fanDebounceTimer = Timer(const Duration(milliseconds: 300), () async {
      final hallId = _activeMeeting?.hallId;
      if (hallId != null && (_activeMeeting?.canControl ?? false)) {
        final res = await _apiService.sendIoTCommand(hallId, 'set_fan_level', level: val.round());
        if (res['ok'] == true) {
          _confirmedFanPwm = val;
        } else {
          _fanPwm = _confirmedFanPwm;
          _errorMessage = res['error'] ?? res['message'] ?? 'Lỗi điều khiển quạt';
          notifyListeners();
        }
      }
    });
  }

  Future<bool> triggerDoorRelay() async {
    if (_isDoorUnlocked) return false;
    final hallId = _activeMeeting?.hallId;
    if (hallId == null || !(_activeMeeting?.canControl ?? false)) {
      _errorMessage = 'Bạn không có quyền điều khiển chốt cửa phòng này';
      notifyListeners();
      return false;
    }

    final res = await _apiService.triggerDoorUnlock(hallId);
    if (res['ok'] == true) {
      _isDoorUnlocked = true;
      _doorSecondsRemaining = 5;
      notifyListeners();

      _doorTimer?.cancel();
      _doorTimer = Timer.periodic(const Duration(seconds: 1), (timer) {
        if (_doorSecondsRemaining > 1) {
          _doorSecondsRemaining--;
          notifyListeners();
        } else {
          _isDoorUnlocked = false;
          _doorSecondsRemaining = 0;
          timer.cancel();
          notifyListeners();
        }
      });
      return true;
    } else {
      _errorMessage = res['error'] ?? res['message'] ?? 'Không thể mở cửa';
      notifyListeners();
      return false;
    }
  }

  Future<void> refreshData({bool silent = false}) async {
    if (!silent) {
      _isLoading = true;
      _errorMessage = null;
      notifyListeners();
    }

    try {
      final data = await _apiService.fetchMobileOverview();
      if (data['unauthenticated'] == true) {
        _user = null;
        _halls = [];
        _myBookings = [];
        _invitations = [];
        _calendarBookings = [];
        _activeMeeting = null;
        _errorMessage = data['error'] ?? 'Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.';
        return;
      }
      if (data.containsKey('error')) {
        _errorMessage = data['error'];
      } else {
        if (data['user'] is Map<String, dynamic>) {
          _user = UserModel.fromJson(data['user']);
        }
        if (data['halls'] is List) {
          _halls = (data['halls'] as List).map((h) => HallModel.fromJson(h)).toList();
        }
        if (data['my_bookings'] is List) {
          _myBookings = (data['my_bookings'] as List).map((b) => BookingModel.fromJson(b)).toList();
        }
        if (data['active_meeting'] is Map<String, dynamic>) {
          _activeMeeting = ActiveMeetingModel.fromJson(data['active_meeting']);
          _confirmedLightPwm = _activeMeeting!.lightLevel.toDouble();
          _lightPwm = _confirmedLightPwm;
          _confirmedFanPwm = _activeMeeting!.fanLevel.toDouble();
          _fanPwm = _confirmedFanPwm;
        } else {
          _activeMeeting = null;
        }
        if (data['invitations'] is List) {
          _invitations = (data['invitations'] as List).map((i) => InvitationModel.fromJson(i)).toList();
        }
        if (data['calendar_bookings'] is List) {
          _calendarBookings = (data['calendar_bookings'] as List).map((c) => CalendarBookingModel.fromJson(c)).toList();
        }
      }
    } catch (e) {
      if (!silent) _errorMessage = 'Lỗi kết nối: $e';
    } finally {
      if (!silent) _isLoading = false;
      notifyListeners();
    }
  }

  Future<Map<String, dynamic>> register({
    required String username,
    required String fullname,
    String phone = '',
    required String email,
    required String password,
    required String passwordConfirmation,
  }) async {
    return await _apiService.register(
      username: username,
      fullname: fullname,
      phone: phone,
      email: email,
      password: password,
      passwordConfirmation: passwordConfirmation,
    );
  }

  Future<Map<String, dynamic>> createBooking({
    int? bookingId,
    required int hallId,
    required String title,
    required String startAt,
    required String endAt,
    int attendee = 5,
    String company = '',
    String content = '',
    String requirement = '',
    int lateGraceMinutes = 15,
  }) async {
    final res = await _apiService.createBooking(
      bookingId: bookingId,
      hallId: hallId,
      title: title,
      startAt: startAt,
      endAt: endAt,
      attendee: attendee,
      company: company,
      content: content,
      requirement: requirement,
      lateGraceMinutes: lateGraceMinutes,
    );
    if (res['success'] == true) {
      await refreshData();
    }
    return res;
  }

  Future<bool> respondInvitation(String token, String decision, {String? declineReason}) async {
    final success = await _apiService.respondInvitation(token, decision, declineReason: declineReason);
    if (success) {
      await refreshData();
    }
    return success;
  }

  Future<Map<String, dynamic>> submitExcuse(String token, String excuseKind, String reasonText) async {
    final res = await _apiService.submitExcuse(
      token: token,
      excuseKind: excuseKind,
      reasonText: reasonText,
    );
    if (res['ok'] == true) {
      await refreshData();
    }
    return res;
  }

  Future<Map<String, dynamic>> sendHallIoTCommand(
    int hallId,
    String cmdType, {
    int level = 0,
    Map<String, String>? extraParams,
  }) async {
    final res = await _apiService.sendIoTCommand(
      hallId,
      cmdType,
      level: level,
      extraParams: extraParams,
    );
    if (res['ok'] == true) {
      refreshData();
    }
    return res;
  }

  void syncDeviceLevelFromVoice(int hallId, Map<String, dynamic>? data) {
    if (data == null || data['ok'] != true) return;
    final code = data['code']?.toString();
    if (code != 'executed' && code != 'already_at_target') return;

    final device = data['device']?.toString();
    final rawLevel = data['level'];
    if (rawLevel is num && _activeMeeting != null && _activeMeeting!.hallId == hallId) {
      final lv = rawLevel.toDouble().clamp(0.0, 100.0);
      if (device == 'light') {
        _lightPwm = lv;
        _confirmedLightPwm = lv;
        notifyListeners();
      } else if (device == 'fan') {
        _fanPwm = lv;
        _confirmedFanPwm = lv;
        notifyListeners();
      }
    }
    refreshData(silent: true);
  }

  Future<Map<String, dynamic>> enrollFace({
    String? frontPath,
    String? leftPath,
    String? rightPath,
    bool useDemo = false,
  }) async {
    _isLoading = true;
    notifyListeners();
    try {
      final res = await _apiService.enrollFace(
        frontPath: frontPath,
        leftPath: leftPath,
        rightPath: rightPath,
        useDemo: useDemo,
      );
      if (res['ok'] == true) {
        await refreshData();
      }
      return res;
    } finally {
      _isLoading = false;
      notifyListeners();
    }
  }

  Future<Map<String, dynamic>> deleteFace() async {
    _isLoading = true;
    notifyListeners();
    try {
      final res = await _apiService.deleteFace();
      if (res['ok'] == true) {
        await refreshData();
      }
      return res;
    } finally {
      _isLoading = false;
      notifyListeners();
    }
  }

  List<NotificationItemModel> _notifications = [];
  List<NotificationItemModel> get notifications => _notifications;
  int get unreadNotificationsCount => _user?.unreadNotificationsCount ?? 0;

  Future<void> fetchNotifications() async {
    final res = await _apiService.fetchNotifications();
    if (res['notifications'] is List) {
      _notifications = (res['notifications'] as List)
          .map((n) => NotificationItemModel.fromJson(n))
          .toList();
      notifyListeners();
    }
  }

  Future<void> markNotificationsRead({int? id}) async {
    final success = await _apiService.markNotificationsRead(id: id);
    if (success) {
      if (id != null) {
        final idx = _notifications.indexWhere((n) => n.id == id);
        if (idx != -1 && !_notifications[idx].isRead) {
          final n = _notifications[idx];
          _notifications[idx] = NotificationItemModel(
            id: n.id,
            subject: n.subject,
            message: n.message,
            actionUrl: n.actionUrl,
            notificationType: n.notificationType,
            isRead: true,
            createdAt: n.createdAt,
          );
          if (_user != null && _user!.unreadNotificationsCount > 0) {
            _user = UserModel(
              id: _user!.id,
              username: _user!.username,
              fullname: _user!.fullname,
              email: _user!.email,
              role: _user!.role,
              avatarUrl: _user!.avatarUrl,
              facePending: _user!.facePending,
              faceEnrolled: _user!.faceEnrolled,
              unreadNotificationsCount: _user!.unreadNotificationsCount - 1,
            );
          }
        }
      } else {
        if (_user != null) {
          _user = UserModel(
            id: _user!.id,
            username: _user!.username,
            fullname: _user!.fullname,
            email: _user!.email,
            role: _user!.role,
            avatarUrl: _user!.avatarUrl,
            facePending: _user!.facePending,
            faceEnrolled: _user!.faceEnrolled,
            unreadNotificationsCount: 0,
          );
        }
        for (var i = 0; i < _notifications.length; i++) {
          final n = _notifications[i];
          _notifications[i] = NotificationItemModel(
            id: n.id,
            subject: n.subject,
            message: n.message,
            actionUrl: n.actionUrl,
            notificationType: n.notificationType,
            isRead: true,
            createdAt: n.createdAt,
          );
        }
      }
      notifyListeners();
    }
  }

  Future<HallDetailModel?> fetchHallDetail(int hallId) async {
    final res = await _apiService.fetchHallDetail(hallId);
    if (!res.containsKey('error')) {
      return HallDetailModel.fromJson(res);
    }
    return null;
  }

  Future<MeetingManageModel?> fetchMeetingManage(int bookingId) async {
    final res = await _apiService.fetchBookingManage(bookingId);
    if (!res.containsKey('error')) {
      return MeetingManageModel.fromJson(res);
    }
    return null;
  }

  Future<bool> addParticipant(int bookingId, int userId) async {
    final success = await _apiService.addMeetingParticipant(bookingId, userId);
    if (success) {
      await refreshData();
    }
    return success;
  }

  Future<bool> removeParticipant(int bookingId, int participantId) async {
    final success = await _apiService.removeMeetingParticipant(bookingId, participantId);
    if (success) {
      await refreshData();
    }
    return success;
  }

  @override
  void dispose() {
    _apiService.stopRealtimeSync();
    _doorTimer?.cancel();
    _lightDebounceTimer?.cancel();
    _fanDebounceTimer?.cancel();
    super.dispose();
  }
}
