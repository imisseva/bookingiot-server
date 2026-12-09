class UserModel {
  final int id;
  final String username;
  final String fullname;
  final String email;
  final String role;
  final String? avatarUrl;
  final bool faceEnrolled;
  final bool facePending;
  final int unreadNotificationsCount;

  UserModel({
    required this.id,
    required this.username,
    required this.fullname,
    required this.email,
    required this.role,
    this.avatarUrl,
    required this.faceEnrolled,
    this.facePending = false,
    this.unreadNotificationsCount = 0,
  });

  factory UserModel.fromJson(Map<String, dynamic> json) {
    return UserModel(
      id: json['id'] is int ? json['id'] : int.tryParse(json['id']?.toString() ?? '0') ?? 0,
      username: json['username']?.toString() ?? '',
      fullname: json['fullname']?.toString() ?? json['username']?.toString() ?? 'Người dùng',
      email: json['email']?.toString() ?? '',
      role: json['role']?.toString() ?? 'User',
      avatarUrl: json['avatar_url']?.toString(),
      facePending: json['face_pending'] == true,
      faceEnrolled: json['face_enrolled'] == true,
      unreadNotificationsCount: json['unread_notifications_count'] is int
          ? json['unread_notifications_count']
          : int.tryParse(json['unread_notifications_count']?.toString() ?? '0') ?? 0,
    );
  }

  String get displayName => fullname.isNotEmpty ? fullname : username;
  String get initial => displayName.trim().isNotEmpty ? displayName.trim()[0].toUpperCase() : 'U';
}

class HallModel {
  final int id;
  final String name;
  final int capacity;
  final String location;
  final String status;
  final String? imageUrl;
  final String? nodeId;
  final bool nodeOnline;
  final bool userCanControlNow;

  HallModel({
    required this.id,
    required this.name,
    required this.capacity,
    required this.location,
    required this.status,
    this.imageUrl,
    this.nodeId,
    required this.nodeOnline,
    required this.userCanControlNow,
  });

  bool get isReady => status == 'Được sử dụng';

  factory HallModel.fromJson(Map<String, dynamic> json) {
    return HallModel(
      id: json['id'] is int ? json['id'] : int.tryParse(json['id']?.toString() ?? '0') ?? 0,
      name: json['name']?.toString() ?? 'Phòng họp',
      capacity: json['capacity'] is int ? json['capacity'] : int.tryParse(json['capacity']?.toString() ?? '0') ?? 0,
      location: json['location']?.toString() ?? 'Tòa nhà văn phòng',
      status: json['status']?.toString() ?? 'Được sử dụng',
      imageUrl: json['image_url']?.toString(),
      nodeId: json['node_id']?.toString(),
      nodeOnline: json['node_online'] == true,
      userCanControlNow: json['user_can_control_now'] == true,
    );
  }
}

class BookingModel {
  final int id;
  final int? hallId;
  final String title;
  final String hallName;
  final String hallLocation;
  final String startAt;
  final String endAt;
  final String status;
  final bool conflict;
  final bool canCancel;
  final int participantsCount;
  final int attendee;
  final String? content;
  final String? requirement;
  final int lateGraceMinutes;

  BookingModel({
    required this.id,
    this.hallId,
    required this.title,
    required this.hallName,
    this.hallLocation = '',
    required this.startAt,
    required this.endAt,
    required this.status,
    this.conflict = false,
    this.canCancel = false,
    this.participantsCount = 0,
    this.attendee = 1,
    this.content,
    this.requirement,
    this.lateGraceMinutes = 15,
  });

  bool get isApproved => status == 'Duyệt';

  factory BookingModel.fromJson(Map<String, dynamic> json) {
    return BookingModel(
      id: json['id'] is int ? json['id'] : int.tryParse(json['id']?.toString() ?? '0') ?? 0,
      hallId: json['hall_id'] is int ? json['hall_id'] : int.tryParse(json['hall_id']?.toString() ?? ''),
      title: json['title']?.toString() ?? 'Cuộc họp',
      hallName: json['hall_name']?.toString() ?? '',
      hallLocation: json['hall_location']?.toString() ?? '',
      startAt: json['start_at']?.toString() ?? '',
      endAt: json['end_at']?.toString() ?? '',
      status: json['status']?.toString() ?? 'Chờ duyệt',
      conflict: json['conflict'] == true,
      canCancel: json['can_cancel'] == true,
      participantsCount: json['participants_count'] is int ? json['participants_count'] : 0,
      attendee: json['attendee'] is int ? json['attendee'] : int.tryParse(json['attendee']?.toString() ?? '1') ?? 1,
      content: json['content']?.toString(),
      requirement: json['requirement']?.toString(),
      lateGraceMinutes: json['late_grace_minutes'] is int
          ? json['late_grace_minutes']
          : int.tryParse(json['late_grace_minutes']?.toString() ?? '15') ?? 15,
    );
  }
}

class InvitationModel {
  final int id;
  final String token;
  final String title;
  final String hallName;
  final String host;
  final String startAt;
  final String status;

  InvitationModel({
    required this.id,
    required this.token,
    required this.title,
    required this.hallName,
    required this.host,
    required this.startAt,
    required this.status,
  });

  bool get isPending => status == 'PENDING';

  factory InvitationModel.fromJson(Map<String, dynamic> json) {
    return InvitationModel(
      id: json['id'] is int ? json['id'] : int.tryParse(json['id']?.toString() ?? '0') ?? 0,
      token: json['token']?.toString() ?? '',
      title: json['title']?.toString() ?? 'Lời mời họp',
      hallName: json['hall_name']?.toString() ?? '',
      host: json['host']?.toString() ?? 'Đồng nghiệp',
      startAt: json['start_at']?.toString() ?? '',
      status: json['status']?.toString() ?? 'PENDING',
    );
  }
}

class CalendarBookingModel {
  final DateTime? startDate;
  final DateTime? lastDate;
  final DateTime? startIso;
  final DateTime? endIso;
  final int id;
  final String title;
  final String hallName;
  final String host;
  final String startAt;
  final String endAt;

  CalendarBookingModel({
    this.startDate,
    this.lastDate,
    this.startIso,
    this.endIso,
    required this.id,
    required this.title,
    required this.hallName,
    required this.host,
    required this.startAt,
    required this.endAt,
  });

  factory CalendarBookingModel.fromJson(Map<String, dynamic> json) {
    return CalendarBookingModel(
      startDate: DateTime.tryParse(json['start_date']?.toString() ?? ''),
      lastDate: DateTime.tryParse(json['last_date']?.toString() ?? ''),
      startIso: DateTime.tryParse(json['start_iso']?.toString() ?? ''),
      endIso: DateTime.tryParse(json['end_iso']?.toString() ?? ''),
      id: json['id'] is int ? json['id'] : int.tryParse(json['id']?.toString() ?? '0') ?? 0,
      title: json['title']?.toString() ?? 'Lịch họp',
      hallName: json['hall_name']?.toString() ?? '',
      host: json['host']?.toString() ?? '',
      startAt: json['start_at']?.toString() ?? '',
      endAt: json['end_at']?.toString() ?? '',
    );
  }
}

class ActiveMeetingModel {
  final int id;
  final String title;
  final String hallName;
  final int hallId;
  final String startAt;
  final String endAt;
  final String status;
  final bool isHost;
  final bool canControl;
  final bool nodeOnline;
  final int? lightLevel;
  final int? fanLevel;
  final List<ParticipantModel> participants;
  final SensorDataModel? sensors;

  ActiveMeetingModel({
    required this.id,
    required this.title,
    required this.hallName,
    required this.hallId,
    required this.startAt,
    required this.endAt,
    required this.status,
    this.isHost = false,
    this.canControl = false,
    this.nodeOnline = false,
    this.lightLevel,
    this.fanLevel,
    required this.participants,
    this.sensors,
  });

  factory ActiveMeetingModel.fromJson(Map<String, dynamic> json) {
    var rawParticipants = json['participants'];
    List<ParticipantModel> participantsList = [];
    if (rawParticipants is List) {
      participantsList = rawParticipants.map((p) => ParticipantModel.fromJson(p)).toList();
    }

    SensorDataModel? sensorObj;
    if (json['sensors'] is Map<String, dynamic>) {
      sensorObj = SensorDataModel.fromJson(json['sensors']);
    }

    return ActiveMeetingModel(
      id: json['id'] is int ? json['id'] : int.tryParse(json['id']?.toString() ?? '0') ?? 0,
      title: json['title']?.toString() ?? '',
      hallName: json['hall_name']?.toString() ?? '',
      hallId: json['hall_id'] is int ? json['hall_id'] : int.tryParse(json['hall_id']?.toString() ?? '0') ?? 0,
      startAt: json['start_at']?.toString() ?? '',
      endAt: json['end_at']?.toString() ?? '',
      status: json['status']?.toString() ?? '',
      isHost: json['is_host'] == true,
      canControl: json['can_control'] == true,
      nodeOnline: json['node_online'] == true,
      lightLevel: json['light_level'] is int
          ? json['light_level']
          : int.tryParse(json['light_level']?.toString() ?? ''),
      fanLevel: json['fan_level'] is int
          ? json['fan_level']
          : int.tryParse(json['fan_level']?.toString() ?? ''),
      participants: participantsList,
      sensors: sensorObj,
    );
  }
}

class SensorDataModel {
  final double? temperature;
  final double? humidity;
  final bool fireDetected;
  final int? occupancy;

  SensorDataModel({
    this.temperature,
    this.humidity,
    required this.fireDetected,
    this.occupancy,
  });

  factory SensorDataModel.fromJson(Map<String, dynamic> json) {
    return SensorDataModel(
      temperature: (json['temperature'] is num) ? (json['temperature'] as num).toDouble() : null,
      humidity: (json['humidity'] is num) ? (json['humidity'] as num).toDouble() : null,
      fireDetected: json['fire_detected'] == true,
      occupancy: (json['occupancy'] is int)
          ? json['occupancy']
          : int.tryParse(json['occupancy']?.toString() ?? ''),
    );
  }
}

class EquipmentModel {
  final int id;
  final String name;
  final String type;
  final bool status;

  EquipmentModel({
    required this.id,
    required this.name,
    required this.type,
    required this.status,
  });

  factory EquipmentModel.fromJson(Map<String, dynamic> json) {
    return EquipmentModel(
      id: json['id'] is int ? json['id'] : int.tryParse(json['id']?.toString() ?? '0') ?? 0,
      name: json['name']?.toString() ?? '',
      type: json['type']?.toString() ?? 'Thiết bị',
      status: json['status'] == true,
    );
  }
}

class IoTCommandLogModel {
  final int id;
  final String device;
  final String action;
  final String status;
  final String source;
  final String createdAt;

  final Map<String, dynamic> payload;

  String get description {
    final target = {'light': 'đèn', 'fan': 'quạt', 'door': 'cửa'}[device] ?? 'thiết bị';
    final level = payload['value'] ?? payload['level'] ?? payload['speed'];
    switch (action) {
      case 'unlock':
      case 'open':
      case 'open_door':
        return 'Mở cửa';
      case 'lock':
      case 'close':
      case 'close_door':
        return 'Khóa cửa';
      case 'set_level':
      case 'set_power':
      case 'set_speed':
        if (level == 0) return 'Tắt $target';
        final label = device == 'light' ? 'Chỉnh độ sáng đèn' : device == 'fan' ? 'Chỉnh tốc độ quạt' : 'Chỉnh mức $target';
        return level == null ? label : '$label $level%';
      case 'on':
      case 'turn_on':
        return 'Bật $target';
      case 'off':
      case 'turn_off':
        return 'Tắt $target';
      default:
        return 'Điều khiển $target';
    }
  }

  IoTCommandLogModel({
    this.payload = const {},
    required this.id,
    required this.device,
    required this.action,
    required this.status,
    required this.source,
    required this.createdAt,
  });

  factory IoTCommandLogModel.fromJson(Map<String, dynamic> json) {
    return IoTCommandLogModel(
      payload: json['payload'] is Map<String, dynamic> ? json['payload'] : const {},
      id: json['id'] is int ? json['id'] : int.tryParse(json['id']?.toString() ?? '0') ?? 0,
      device: json['device']?.toString() ?? '',
      action: json['action']?.toString() ?? '',
      status: json['status']?.toString() ?? '',
      source: json['source']?.toString() ?? '',
      createdAt: json['created_at']?.toString() ?? '',
    );
  }
}

class IoTAlertModel {
  final int id;
  final String alertType;
  final String severity;
  final String message;
  final String detectedAt;
  final bool isResolved;

  IoTAlertModel({
    required this.id,
    required this.alertType,
    required this.severity,
    required this.message,
    required this.detectedAt,
    required this.isResolved,
  });

  factory IoTAlertModel.fromJson(Map<String, dynamic> json) {
    return IoTAlertModel(
      id: json['id'] is int ? json['id'] : int.tryParse(json['id']?.toString() ?? '0') ?? 0,
      alertType: json['alert_type']?.toString() ?? '',
      severity: json['severity']?.toString() ?? 'info',
      message: json['message']?.toString() ?? '',
      detectedAt: json['detected_at']?.toString() ?? '',
      isResolved: json['is_resolved'] == true,
    );
  }
}

class HallDetailModel {
  final bool checkedIn;
  final HallModel hall;
  final bool canControl;
  final List<EquipmentModel> equipments;
  final SensorDataModel sensors;
  final int? lightLevel;
  final int? fanLevel;
  final List<CalendarBookingModel> schedule;
  final List<IoTCommandLogModel> commands;
  final List<IoTAlertModel> alerts;

  HallDetailModel({
    this.checkedIn = false,
    required this.hall,
    required this.canControl,
    required this.equipments,
    required this.sensors,
    this.lightLevel,
    this.fanLevel,
    required this.schedule,
    this.commands = const [],
    this.alerts = const [],
  });

  factory HallDetailModel.fromJson(Map<String, dynamic> json) {
    final hallJson = json['hall'] is Map<String, dynamic> ? json['hall'] : <String, dynamic>{};
    final rawEq = json['equipments'];
    List<EquipmentModel> eqList = [];
    if (rawEq is List) {
      eqList = rawEq.map((e) => EquipmentModel.fromJson(e)).toList();
    }

    final rawSched = json['schedule'];
    List<CalendarBookingModel> schedList = [];
    if (rawSched is List) {
      schedList = rawSched.map((s) => CalendarBookingModel.fromJson(s)).toList();
    }

    final rawCmds = json['commands'];
    List<IoTCommandLogModel> cmdList = [];
    if (rawCmds is List) {
      cmdList = rawCmds.map((c) => IoTCommandLogModel.fromJson(c)).toList();
    }

    final rawAlerts = json['alerts'];
    List<IoTAlertModel> alertList = [];
    if (rawAlerts is List) {
      alertList = rawAlerts.map((a) => IoTAlertModel.fromJson(a)).toList();
    }

    return HallDetailModel(
      checkedIn: json['checked_in'] == true,
      hall: HallModel.fromJson(hallJson),
      canControl: json['can_control'] == true,
      equipments: eqList,
      sensors: json['sensors'] is Map<String, dynamic>
          ? SensorDataModel.fromJson(json['sensors'])
          : SensorDataModel(fireDetected: false),
      lightLevel: json['light_level'] is int
          ? json['light_level']
          : int.tryParse(json['light_level']?.toString() ?? ''),
      fanLevel: json['fan_level'] is int
          ? json['fan_level']
          : int.tryParse(json['fan_level']?.toString() ?? ''),
      schedule: schedList,
      commands: cmdList,
      alerts: alertList,
    );
  }
}

class AttendanceModel {
  final String? checkInAt;
  final String? checkOutAt;
  final bool isLate;
  final int lateMinutes;
  final String? reason;

  AttendanceModel({
    this.checkInAt,
    this.checkOutAt,
    required this.isLate,
    required this.lateMinutes,
    this.reason,
  });

  factory AttendanceModel.fromJson(Map<String, dynamic> json) {
    return AttendanceModel(
      checkInAt: json['check_in_at']?.toString(),
      checkOutAt: json['check_out_at']?.toString(),
      isLate: json['is_late'] == true,
      lateMinutes: json['late_minutes'] is int ? json['late_minutes'] : 0,
      reason: json['reason']?.toString(),
    );
  }
}

class MeetingParticipantDetailModel {
  final int participantId;
  final int userId;
  final String name;
  final String email;
  final String role;
  final String inviteStatus;
  final String declineReason;
  final AttendanceModel? attendance;

  MeetingParticipantDetailModel({
    required this.participantId,
    required this.userId,
    required this.name,
    required this.email,
    required this.role,
    required this.inviteStatus,
    required this.declineReason,
    this.attendance,
  });

  bool get isAccepted => inviteStatus == 'ACCEPTED';
  bool get isPending => inviteStatus == 'PENDING';
  bool get isDeclined => inviteStatus == 'DECLINED';

  factory MeetingParticipantDetailModel.fromJson(Map<String, dynamic> json) {
    AttendanceModel? att;
    if (json['attendance'] is Map<String, dynamic>) {
      att = AttendanceModel.fromJson(json['attendance']);
    }

    return MeetingParticipantDetailModel(
      participantId: json['participant_id'] is int ? json['participant_id'] : 0,
      userId: json['user_id'] is int ? json['user_id'] : 0,
      name: json['name']?.toString() ?? '',
      email: json['email']?.toString() ?? '',
      role: json['role']?.toString() ?? 'Thành viên',
      inviteStatus: json['invite_status']?.toString() ?? 'PENDING',
      declineReason: json['decline_reason']?.toString() ?? '',
      attendance: att,
    );
  }
}

class AvailableUserModel {
  final int id;
  final String fullname;
  final String email;

  AvailableUserModel({
    required this.id,
    required this.fullname,
    required this.email,
  });

  factory AvailableUserModel.fromJson(Map<String, dynamic> json) {
    return AvailableUserModel(
      id: json['id'] is int ? json['id'] : 0,
      fullname: json['fullname']?.toString() ?? '',
      email: json['email']?.toString() ?? '',
    );
  }
}

class MeetingManageModel {
  final BookingModel booking;
  final Map<String, dynamic> stats;
  final List<MeetingParticipantDetailModel> participants;
  final List<AvailableUserModel> availableUsers;

  MeetingManageModel({
    required this.booking,
    required this.stats,
    required this.participants,
    required this.availableUsers,
  });

  factory MeetingManageModel.fromJson(Map<String, dynamic> json) {
    final bJson = json['booking'] is Map<String, dynamic> ? json['booking'] : <String, dynamic>{};
    final rawP = json['participants'];
    List<MeetingParticipantDetailModel> pList = [];
    if (rawP is List) {
      pList = rawP.map((p) => MeetingParticipantDetailModel.fromJson(p)).toList();
    }

    final rawU = json['available_users'];
    List<AvailableUserModel> uList = [];
    if (rawU is List) {
      uList = rawU.map((u) => AvailableUserModel.fromJson(u)).toList();
    }

    return MeetingManageModel(
      booking: BookingModel.fromJson(bJson),
      stats: json['stats'] is Map<String, dynamic> ? json['stats'] : {},
      participants: pList,
      availableUsers: uList,
    );
  }
}

class NotificationItemModel {
  final int id;
  final String subject;
  final String message;
  final String? actionUrl;
  final String notificationType;
  final bool isRead;
  final String createdAt;

  NotificationItemModel({
    required this.id,
    required this.subject,
    required this.message,
    this.actionUrl,
    required this.notificationType,
    required this.isRead,
    required this.createdAt,
  });

  factory NotificationItemModel.fromJson(Map<String, dynamic> json) {
    return NotificationItemModel(
      id: json['id'] is int ? json['id'] : 0,
      subject: json['subject']?.toString() ?? 'Thông báo',
      message: json['message']?.toString() ?? '',
      actionUrl: json['action_url']?.toString(),
      notificationType: json['notification_type']?.toString() ?? 'GENERAL',
      isRead: json['is_read'] == true,
      createdAt: json['created_at']?.toString() ?? '',
    );
  }
}

class ParticipantModel {
  final String name;
  final String role;
  final String status;

  ParticipantModel({
    required this.name,
    required this.role,
    required this.status,
  });

  factory ParticipantModel.fromJson(Map<String, dynamic> json) {
    return ParticipantModel(
      name: json['name']?.toString() ?? '',
      role: json['role']?.toString() ?? 'Khách mời',
      status: json['status']?.toString() ?? 'Chờ phản hồi',
    );
  }
}
