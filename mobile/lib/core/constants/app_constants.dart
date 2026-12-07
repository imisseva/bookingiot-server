class AppConstants {
  // Default Backend URL: Django runs on port 8000
  // When running on Android Emulator use 10.0.2.2, on Windows/Web use 127.0.0.1, or device local IP
  static const String defaultBaseUrl = 'http://172.20.10.3:8000';

  // API endpoints
  static const String mobileDataEndpoint = '/api/mobile/data/';
  static const String bookingCreateEndpoint = '/bookings/create/';
  static const String inviteRespondBase = '/bookings/invite/';
  static const String iotControlBase = '/iot/hall/';
  static const String loginEndpoint = '/login/';
  static const String faceEnrollEndpoint = '/face-enroll/';
  static const String agentChatEndpoint = '/api/agent/chat/';
  static const String agentHealthEndpoint = '/api/agent/health/';
}
