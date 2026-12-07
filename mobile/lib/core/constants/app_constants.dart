class AppConstants {
  // Default production backend URL.
  static const String defaultBaseUrl = 'https://bookingiot-server-production.up.railway.app';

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
