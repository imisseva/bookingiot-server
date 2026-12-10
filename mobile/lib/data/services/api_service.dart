import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';
import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';
import '../../core/constants/app_constants.dart';
import 'http_client.dart';
import 'websocket_client.dart';

class AgentVoiceException implements Exception {
  final String code;
  final String? replyText;

  const AgentVoiceException(this.code, {this.replyText});

  @override
  String toString() => code;
}

class ApiService {
  String _baseUrl = AppConstants.defaultBaseUrl;
  String? _sessionCookie;
  String? _csrfToken;
  final http.Client _client = createHttpClient();
  bool _isLoggedIn = false;
  String? lastLoginError;

  String get baseUrl => _baseUrl;
  bool get isLoggedIn => _isLoggedIn;

  RealtimeSocket? _ws;
  Timer? _pollingTimer;
  VoidCallback? onRealtimeNotification;

  void startRealtimeSync(VoidCallback onUpdate) {
    onRealtimeNotification = onUpdate;
    _connectWebSocket();
    _pollingTimer?.cancel();
    _pollingTimer = Timer.periodic(const Duration(seconds: 8), (_) {
      if (_isLoggedIn) {
        onRealtimeNotification?.call();
      }
    });
  }

  void stopRealtimeSync() {
    _pollingTimer?.cancel();
    _pollingTimer = null;
    try {
      _ws?.close();
    } catch (_) {}
    _ws = null;
  }

  int? _wsPort;

  Future<void> _connectWebSocket() async {
    if (!_isLoggedIn) return;
    try {
      final baseUri = Uri.parse(_baseUrl);
      final wsScheme = baseUri.scheme == 'https' ? 'wss' : 'ws';
      // If backend explicitly specifies ws_port (e.g. 8001 for Docker SPLIT_SERVICES), use it;
      // otherwise keep the same port as _baseUrl for unified single-port deployments.
      final wsPort = _wsPort ?? (baseUri.hasPort ? baseUri.port : null);
      final uri = Uri(
        scheme: wsScheme,
        host: baseUri.host,
        port: wsPort,
        path: '/ws/notifications/',
      );

      final cookieHeader = !kIsWeb && _sessionCookie != null && _sessionCookie!.isNotEmpty
          ? (_sessionCookie!.startsWith('sessionid=') ? _sessionCookie! : 'sessionid=$_sessionCookie')
          : '';

      _ws = await connectRealtimeSocket(
        uri,
        headers: cookieHeader.isNotEmpty ? {'Cookie': cookieHeader} : null,
      ).timeout(const Duration(seconds: 5));

      _ws?.messages.listen((event) {
        onRealtimeNotification?.call();
      }, onDone: () {
        Future.delayed(const Duration(seconds: 5), () {
          if (_isLoggedIn) _connectWebSocket();
        });
      }, onError: (_) {});
    } catch (_) {}
  }

  Future<void> init() async {
    final prefs = await SharedPreferences.getInstance();
    _baseUrl = prefs.getString('custom_base_url') ?? AppConstants.defaultBaseUrl;
    if (kIsWeb) {
      _sessionCookie = null;
      _csrfToken = null;
      // Chrome owns the session cookie. Confirm it with a protected endpoint
      // instead of restoring a locally stored cookie value.
      final overview = await fetchMobileOverview();
      _isLoggedIn = overview['unauthenticated'] != true && overview['user'] != null;
    } else {
      _sessionCookie = prefs.getString('session_cookie');
      _csrfToken = prefs.getString('csrf_token');
      _isLoggedIn = _sessionCookie != null && _sessionCookie!.isNotEmpty;
    }
  }

  Future<void> setBaseUrl(String url) async {
    _baseUrl = url.endsWith('/') ? url.substring(0, url.length - 1) : url;
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('custom_base_url', _baseUrl);
  }

  Map<String, String> _buildHeaders() {
    final headers = {
      'Accept': 'text/html,application/xhtml+xml,application/json,*/*',
      'X-Requested-With': 'XMLHttpRequest',
    };
    if (!kIsWeb) {
      final cookies = <String>[
        if (_sessionCookie != null && _sessionCookie!.isNotEmpty) _sessionCookie!,
        if (_csrfToken != null && _csrfToken!.isNotEmpty) 'csrftoken=$_csrfToken',
      ];
      if (cookies.isNotEmpty) headers['Cookie'] = cookies.join('; ');
    }
    if (_csrfToken != null && _csrfToken!.isNotEmpty) {
      headers['X-CSRFToken'] = _csrfToken!;
    }
    return headers;
  }

  Future<void> _extractCookies(http.Response res) async {
    if (kIsWeb) {
      final bodyCsrf = RegExp(r'name="csrfmiddlewaretoken"\s+value="([^"]+)"').firstMatch(res.body) ??
          RegExp(r'csrfmiddlewaretoken:\s*"([^"]+)"').firstMatch(res.body);
      if (bodyCsrf != null) _csrfToken = bodyCsrf.group(1);
      return;
    }
    final rawCookie = res.headers['set-cookie'];
    if (rawCookie != null) {
      final sessionMatch = RegExp(r'sessionid=([a-zA-Z0-9_-]+)').firstMatch(rawCookie);
      if (sessionMatch != null) {
        _sessionCookie = 'sessionid=${sessionMatch.group(1)}';
        _isLoggedIn = true;
      }
      final csrfMatch = RegExp(r'csrftoken=([a-zA-Z0-9_-]+)').firstMatch(rawCookie);
      if (csrfMatch != null) {
        _csrfToken = csrfMatch.group(1);
      }
    }
    // Also parse CSRF token from HTML body if present
    final bodyCsrf = RegExp(r'name="csrfmiddlewaretoken"\s+value="([^"]+)"').firstMatch(res.body) ??
        RegExp(r'csrfmiddlewaretoken:\s*"([^"]+)"').firstMatch(res.body);
    if (bodyCsrf != null) {
      _csrfToken = bodyCsrf.group(1);
    }
    try {
      final prefs = await SharedPreferences.getInstance();
      if (_sessionCookie != null) {
        await prefs.setString('session_cookie', _sessionCookie!);
      }
      if (_csrfToken != null) {
        await prefs.setString('csrf_token', _csrfToken!);
      }
    } catch (_) {}
  }

  /// Logs into the Django backend using exact web login flow (/login/)
  Future<bool> login(String username, String password) async {
    lastLoginError = null;
    try {
      // Step 1: GET /login/ to acquire CSRF cookie
      final loginUri = Uri.parse('$_baseUrl/login/');
      final getRes = await _client.get(loginUri).timeout(const Duration(seconds: 6));
      await _extractCookies(getRes);

      // Chrome follows redirects and stores cookies itself. Native retains the
      // existing 302/session-cookie validation flow.
      final postHeaders = _buildHeaders();
      postHeaders['Content-Type'] = 'application/x-www-form-urlencoded';
      if (!kIsWeb) postHeaders['Referer'] = '$_baseUrl/login/';

      late http.Response postRes;
      if (kIsWeb) {
        postRes = await _client.post(
          loginUri,
          headers: postHeaders,
          body: {
            'csrfmiddlewaretoken': _csrfToken ?? '',
            'username': username,
            'password': password,
          },
        ).timeout(const Duration(seconds: 10));
      } else {
        final request = http.Request('POST', loginUri)
          ..followRedirects = false
          ..headers.addAll(postHeaders)
          ..bodyFields = {
            'csrfmiddlewaretoken': _csrfToken ?? '',
            'username': username,
            'password': password,
          };
        final streamedRes = await _client.send(request).timeout(const Duration(seconds: 10));
        postRes = await http.Response.fromStream(streamedRes);
      }

      await _extractCookies(postRes);

      var isSuccess = postRes.statusCode == 302;
      if (kIsWeb && postRes.statusCode < 400) {
        final verify = await _client
            .get(Uri.parse('$_baseUrl${AppConstants.mobileDataEndpoint}'), headers: _buildHeaders())
            .timeout(const Duration(seconds: 10));
        if (verify.statusCode == 200) {
          try {
            final body = json.decode(utf8.decode(verify.bodyBytes));
            isSuccess = body is Map<String, dynamic> && body['unauthenticated'] != true && body['user'] != null;
          } catch (_) {
            isSuccess = false;
          }
        } else {
          isSuccess = false;
        }
      }

      if (isSuccess && (kIsWeb || _sessionCookie != null)) {
        _isLoggedIn = true;
        return true;
      }
      lastLoginError = postRes.statusCode == 200
          ? 'Tài khoản hoặc mật khẩu không chính xác'
          : postRes.statusCode == 403
              ? 'Máy chủ từ chối xác thực phiên đăng nhập. Vui lòng thử lại.'
              : 'Máy chủ trả về lỗi ${postRes.statusCode}. Vui lòng thử lại.';
      return false;
    } catch (e) {
      lastLoginError = 'Lỗi đăng nhập: $e';
      return false;
    }
  }

  /// Logs out and clears session
  Future<void> logout() async {
    try {
      await _client.post(Uri.parse('$_baseUrl/logout/'), headers: _buildHeaders()).timeout(const Duration(seconds: 4));
    } catch (_) {}
    _sessionCookie = null;
    _csrfToken = null;
    _isLoggedIn = false;
    final prefs = await SharedPreferences.getInstance();
    if (!kIsWeb) {
      await prefs.remove('session_cookie');
      await prefs.remove('csrf_token');
    }
  }

  /// Fetches real overview data from dedicated JSON API endpoint (/api/mobile/data/)
  Future<Map<String, dynamic>> fetchMobileOverview() async {
    try {
      final apiUri = Uri.parse('$_baseUrl${AppConstants.mobileDataEndpoint}');
      final res = await _client.get(apiUri, headers: _buildHeaders()).timeout(const Duration(seconds: 10));
      _extractCookies(res);

      if (res.statusCode == 401 || res.statusCode == 403) {
        _isLoggedIn = false;
        if (!kIsWeb) {
          final prefs = await SharedPreferences.getInstance();
          await prefs.remove('session_cookie');
        }
        return {'unauthenticated': true, 'error': 'Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.'};
      }

      if (res.statusCode == 200) {
        final decoded = json.decode(utf8.decode(res.bodyBytes));
        if (decoded is Map<String, dynamic>) {
          if (decoded['unauthenticated'] == true) {
            _isLoggedIn = false;
            if (!kIsWeb) {
              final prefs = await SharedPreferences.getInstance();
              await prefs.remove('session_cookie');
            }
            return decoded;
          }
          if (decoded['ws_port'] != null) {
            _wsPort = int.tryParse(decoded['ws_port'].toString());
          } else {
            _wsPort = null;
          }

          // Normalize relative URLs to full base URLs
          if (decoded['halls'] is List) {
            for (final h in decoded['halls']) {
              if (h is Map<String, dynamic> && h['image_url'] != null) {
                final img = h['image_url'].toString();
                if (img.startsWith('/')) {
                  h['image_url'] = '$_baseUrl$img';
                }
              }
            }
          }
          if (decoded['user'] is Map<String, dynamic> && decoded['user']['avatar_url'] != null) {
            final avt = decoded['user']['avatar_url'].toString();
            if (avt.startsWith('/')) {
              decoded['user']['avatar_url'] = '$_baseUrl$avt';
            }
          }
          return decoded;
        }
      }
      return {'error': 'Máy chủ phản hồi mã lỗi ${res.statusCode}'};
    } catch (e) {
      return {'error': 'Lỗi kết nối máy chủ: $e'};
    }
  }

  /// Registers a new user account on Django backend
  Future<Map<String, dynamic>> register({
    required String username,
    required String fullname,
    String phone = '',
    required String email,
    required String password,
    required String passwordConfirmation,
  }) async {
    final uri = Uri.parse('$_baseUrl/register/');
    try {
      try {
        final getRes = await _client.get(uri, headers: _buildHeaders()).timeout(const Duration(seconds: 6));
        await _extractCookies(getRes);
      } catch (_) {}

      final headers = _buildHeaders();
      headers['Accept'] = 'application/json';
      headers['Content-Type'] = 'application/json';
      headers['X-CSRFToken'] = _csrfToken ?? '';

      final res = await _client.post(
        uri,
        headers: headers,
        body: json.encode({
          'username': username,
          'fullname': fullname,
          'phone': phone,
          'email': email,
          'password': password,
          'password_confirmation': passwordConfirmation,
          'use_demo_face': '1',
        }),
      ).timeout(const Duration(seconds: 12));
      _extractCookies(res);

      Map<String, dynamic> body = {};
      try {
        body = json.decode(utf8.decode(res.bodyBytes));
      } catch (_) {}

      if (res.statusCode == 200 && (body['success'] == true || body['ok'] == true)) {
        return {'ok': true, 'message': body['message'] ?? 'Đăng ký thành công!'};
      }
      return {'ok': false, 'error': body['error'] ?? 'Đăng ký không thành công (${res.statusCode})'};
    } catch (e) {
      return {'ok': false, 'error': 'Lỗi kết nối máy chủ: $e'};
    }
  }

  /// Submits real booking to Django /bookings/create/
  Future<Map<String, dynamic>> bookingLookup(String path, Map<String, String> params) async {
    final uri = Uri.parse('$_baseUrl/bookings/$path/').replace(queryParameters: {...params, 'format':'json'});
    final response = await _client.get(uri, headers: {..._buildHeaders(), 'Accept':'application/json'}).timeout(const Duration(seconds: 10));
    final result = json.decode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
    if (response.statusCode != 200) throw FormatException(result['error'] ?? 'Không thể tải yêu cầu.');
    return result;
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
    final uri = Uri.parse(bookingId == null ? '$_baseUrl${AppConstants.bookingCreateEndpoint}' : '$_baseUrl/bookings/$bookingId/reschedule/');
    try {
      final headers = _buildHeaders();
      if (!kIsWeb) headers['Referer'] = uri.toString();
      headers['Accept'] = 'application/json';
      headers['Content-Type'] = 'application/json';
      headers['X-CSRFToken'] = _csrfToken ?? '';

      final res = await _client.post(
        uri,
        headers: headers,
        body: json.encode({
          'csrfmiddlewaretoken': _csrfToken ?? '',
          'Id_hall': hallId,
          'Title': title,
          'start_at': startAt,
          'end_at': endAt,
          'Attendee': attendee,
          'Company': company,
          'Content': content,
          'Requirement': requirement,
          'late_grace_minutes': lateGraceMinutes,
        }),
      ).timeout(const Duration(seconds: 10));
      _extractCookies(res);

      if (res.statusCode == 200) {
        final data = json.decode(utf8.decode(res.bodyBytes));
        return {
          'success': true,
          'conflict': data['conflict'] == true,
          'message': data['message'] ?? 'Đăng ký thành công!',
        };
      }
      try {
        final errData = json.decode(utf8.decode(res.bodyBytes));
        return {
          'success': false,
          'conflict': false,
          'state': errData['state'],
          'message': errData['error'] ?? 'Không thể gửi đăng ký (${res.statusCode})',
        };
      } catch (_) {
        return {'success': false, 'conflict': false, 'message': 'Lỗi phản hồi từ máy chủ (${res.statusCode})'};
      }
    } catch (e) {
      return {'success': false, 'conflict': false, 'message': 'Lỗi kết nối máy chủ: $e'};
    }
  }

  /// Enrolls 3-angle face images or demo face profile to /profile/face-enroll/
  Future<Map<String, dynamic>> enrollFace({
    String? frontPath,
    String? leftPath,
    String? rightPath,
    bool useDemo = false,
  }) async {
    final uri = Uri.parse('$_baseUrl/profile/face-enroll/');
    try {
      final getRes = await _client.get(uri, headers: _buildHeaders()).timeout(const Duration(seconds: 6));
      await _extractCookies(getRes);
    } catch (_) {}

    final request = http.MultipartRequest('POST', uri);
    request.headers.addAll(_buildHeaders());
    request.headers['Accept'] = 'application/json';
    request.headers['X-Requested-With'] = 'XMLHttpRequest';
    if (!kIsWeb) request.headers['Referer'] = '$_baseUrl/profile/face-enroll/';

    if (_csrfToken != null && _csrfToken!.isNotEmpty) {
      request.fields['csrfmiddlewaretoken'] = _csrfToken!;
    }

    if (useDemo) {
      request.fields['use_demo_face'] = '1';
    } else {
      if (frontPath != null && frontPath.isNotEmpty) {
        request.files.add(await http.MultipartFile.fromPath('face_front', frontPath));
      }
      if (leftPath != null && leftPath.isNotEmpty) {
        request.files.add(await http.MultipartFile.fromPath('face_left', leftPath));
      }
      if (rightPath != null && rightPath.isNotEmpty) {
        request.files.add(await http.MultipartFile.fromPath('face_right', rightPath));
      }
    }

    try {
      final streamed = await _client.send(request).timeout(const Duration(seconds: 40));
      final res = await http.Response.fromStream(streamed);
      await _extractCookies(res);

      if (res.statusCode == 200 || res.statusCode == 302) {
        try {
          final jsonBody = json.decode(utf8.decode(res.bodyBytes));
          if (jsonBody is Map<String, dynamic>) {
            return jsonBody;
          }
        } catch (_) {}
        return {'ok': true, 'message': 'Đã nạp ảnh khuôn mặt thành công!'};
      }
      try {
        final jsonErr = json.decode(utf8.decode(res.bodyBytes));
        if (jsonErr is Map<String, dynamic> && jsonErr.containsKey('error')) {
          return {'ok': false, 'error': jsonErr['error']};
        }
      } catch (_) {}
      return {'ok': false, 'error': 'Máy chủ trả về mã lỗi ${res.statusCode}'};
    } catch (e) {
      return {'ok': false, 'error': 'Lỗi kết nối máy chủ: $e'};
    }
  }

  /// Deletes Face ID profile from Django backend
  Future<Map<String, dynamic>> deleteFace() async {
    final uri = Uri.parse('$_baseUrl/profile/face-enroll/delete/');
    try {
      final headers = _buildHeaders();
      headers['Accept'] = 'application/json';
      headers['X-Requested-With'] = 'XMLHttpRequest';
      final res = await _client.post(
        uri,
        headers: headers,
        body: {'csrfmiddlewaretoken': _csrfToken ?? ''},
      ).timeout(const Duration(seconds: 8));
      _extractCookies(res);

      if (res.statusCode == 200 || res.statusCode == 302) {
        return {'ok': true};
      }
      return {'ok': false, 'error': 'Lỗi khi xóa Face ID (${res.statusCode})'};
    } catch (e) {
      return {'ok': false, 'error': 'Lỗi kết nối máy chủ: $e'};
    }
  }

  /// Responds to a meeting invitation (Accept or Decline with optional decline_reason)
  Future<bool> respondInvitation(String token, String decision, {String? declineReason}) async {
    final uri = Uri.parse('$_baseUrl${AppConstants.inviteRespondBase}$token/');
    try {
      // Step 1: Ensure CSRF token and refresh cookies via GET
      try {
        final getRes = await _client.get(uri, headers: _buildHeaders()).timeout(const Duration(seconds: 6));
        await _extractCookies(getRes);
      } catch (_) {}

      final headers = _buildHeaders();
      headers['Accept'] = 'application/json';
      headers['X-Requested-With'] = 'XMLHttpRequest';
      headers['Content-Type'] = 'application/x-www-form-urlencoded';

      final res = await _client.post(
        uri,
        headers: headers,
        body: {
          'csrfmiddlewaretoken': _csrfToken ?? '',
          'decision': decision,
          'decline_reason': declineReason ?? '',
        },
      ).timeout(const Duration(seconds: 10));

      await _extractCookies(res);

      if (res.statusCode == 200) {
        try {
          final decoded = json.decode(utf8.decode(res.bodyBytes));
          if (decoded is Map<String, dynamic>) {
            return decoded['success'] == true;
          }
        } catch (_) {
          return true;
        }
      } else if (res.statusCode == 302) {
        final location = res.headers['location'] ?? '';
        if (location.contains('login')) {
          return false;
        }
        return true;
      }
      return false;
    } catch (_) {
      return false;
    }
  }

  /// Controls IoT device (PWM light, DC fan, door relay, auto mode, config) via Django /iot/halls/hallId/control/
  Future<Map<String, dynamic>> sendIoTCommand(
    int hallId,
    String cmdType, {
    int level = 0,
    Map<String, String>? extraParams,
  }) async {
    final uri = Uri.parse('$_baseUrl/iot/halls/$hallId/control/');
    try {
      final headers = _buildHeaders();
      if (!kIsWeb) headers['Referer'] = uri.toString();
      headers['Accept'] = 'application/json';
      headers['X-Requested-With'] = 'XMLHttpRequest';
      final Map<String, String> body = {
        'csrfmiddlewaretoken': _csrfToken ?? '',
        'cmd_type': cmdType,
        'level': level.toString(),
      };
      if (extraParams != null) {
        body.addAll(extraParams);
      }
      final res = await _client.post(
        uri,
        headers: headers,
        body: body,
      ).timeout(const Duration(seconds: 8));
      _extractCookies(res);
      if (res.statusCode == 200) {
        try {
          final data = json.decode(utf8.decode(res.bodyBytes));
          return {
            'ok': true,
            'message': data['message'] ?? 'Thành công',
            'auto_mode': data['auto_mode'],
          };
        } catch (_) {
          return {'ok': true};
        }
      }
      try {
        final data = json.decode(utf8.decode(res.bodyBytes));
        return {
          'ok': false,
          'statusCode': res.statusCode,
          'error': data['error'] ?? 'Lỗi điều khiển (${res.statusCode})',
        };
      } catch (_) {
        return {
          'ok': false,
          'statusCode': res.statusCode,
          'error': 'Lỗi máy chủ (${res.statusCode})',
        };
      }
    } catch (e) {
      return {'ok': false, 'error': 'Lỗi kết nối: $e'};
    }
  }

  /// Submits excuse reason (LATE or ABSENT) for a meeting invitation (`/bookings/invite/<token>/`)
  Future<Map<String, dynamic>> submitExcuse({
    required String token,
    required String excuseKind,
    required String reasonText,
  }) async {
    final uri = Uri.parse('$_baseUrl/bookings/invite/$token/');
    try {
      try {
        final getRes = await _client.get(uri, headers: _buildHeaders()).timeout(const Duration(seconds: 6));
        await _extractCookies(getRes);
      } catch (_) {}

      final headers = _buildHeaders();
      headers['Content-Type'] = 'application/x-www-form-urlencoded';
      final res = await _client.post(
        uri,
        headers: headers,
        body: {
          'csrfmiddlewaretoken': _csrfToken ?? '',
          'decision': 'SUBMIT_REASON',
          'excuse_kind': excuseKind,
          'reason_text': reasonText.trim(),
        },
      ).timeout(const Duration(seconds: 10));
      _extractCookies(res);
      if (res.statusCode == 200 || res.statusCode == 302) {
        final bodyStr = utf8.decode(res.bodyBytes);
        if (bodyStr.contains('Vui lòng nhập lý do xin phép') || bodyStr.contains('alert-warning')) {
          return {'ok': false, 'error': 'Vui lòng nhập lý do xin phép trước khi gửi.'};
        }
        return {'ok': true, 'message': 'Đã gửi lý do xin phép thành công.'};
      }
      return {'ok': false, 'error': 'Lỗi máy chủ (${res.statusCode})'};
    } catch (e) {
      return {'ok': false, 'error': 'Lỗi kết nối: $e'};
    }
  }

  /// Cancels a booking (`POST /bookings/{bookingId}/cancel/`)
  Future<Map<String, dynamic>> cancelBooking(int bookingId) async {
    final uri = Uri.parse('$_baseUrl/bookings/$bookingId/cancel/');
    try {
      final headers = _buildHeaders();
      headers['Accept'] = 'application/json';
      final res = await _client.post(uri, headers: headers).timeout(const Duration(seconds: 8));
      if (res.statusCode == 200) {
        return jsonDecode(res.body);
      }
      try {
        final decoded = jsonDecode(res.body);
        return {'ok': false, 'error': decoded['error'] ?? 'Lỗi hủy lịch (${res.statusCode})'};
      } catch (_) {
        return {'ok': false, 'error': 'Lỗi hủy lịch (${res.statusCode})'};
      }
    } catch (e) {
      return {'ok': false, 'error': 'Lỗi kết nối: $e'};
    }
  }

  /// Fetches hall details, equipments, schedule and sensor readings (`/halls/{hallId}/`)
  Future<Map<String, dynamic>> fetchHallDetail(int hallId) async {
    final uri = Uri.parse('$_baseUrl/halls/$hallId/?format=json');
    try {
      final headers = _buildHeaders();
      headers['Accept'] = 'application/json';
      final res = await _client.get(uri, headers: headers).timeout(const Duration(seconds: 8));
      _extractCookies(res);
      if (res.statusCode == 200) {
        final decoded = json.decode(utf8.decode(res.bodyBytes));
        if (decoded is Map<String, dynamic>) {
          if (decoded['hall'] is Map<String, dynamic> && decoded['hall']['image_url'] != null) {
            final img = decoded['hall']['image_url'].toString();
            if (img.startsWith('/')) {
              decoded['hall']['image_url'] = '$_baseUrl$img';
            }
          }
          return decoded;
        }
      }
      return {'error': 'Không thể lấy thông tin phòng (${res.statusCode})'};
    } catch (e) {
      return {'error': 'Lỗi kết nối: $e'};
    }
  }

  /// Fetches meeting manage details, attendance logs, participants and available users (`/bookings/{bookingId}/manage/`)
  Future<Map<String, dynamic>> fetchBookingManage(int bookingId) async {
    final uri = Uri.parse('$_baseUrl/bookings/$bookingId/manage/?format=json');
    try {
      final headers = _buildHeaders();
      headers['Accept'] = 'application/json';
      final res = await _client.get(uri, headers: headers).timeout(const Duration(seconds: 8));
      _extractCookies(res);
      if (res.statusCode == 200) {
        final decoded = json.decode(utf8.decode(res.bodyBytes));
        if (decoded is Map<String, dynamic>) {
          return decoded;
        }
      }
      return {'error': 'Không thể lấy thông tin quản lý cuộc họp (${res.statusCode})'};
    } catch (e) {
      return {'error': 'Lỗi kết nối: $e'};
    }
  }

  /// Adds a participant to a meeting (`/bookings/{bookingId}/participants/add/`)
  Future<bool> addMeetingParticipant(int bookingId, int userId) async {
    final uri = Uri.parse('$_baseUrl/bookings/$bookingId/participants/add/');
    try {
      final headers = _buildHeaders();
      headers['Accept'] = 'application/json';
      headers['X-Requested-With'] = 'XMLHttpRequest';
      final res = await _client.post(
        uri,
        headers: headers,
        body: {
          'csrfmiddlewaretoken': _csrfToken ?? '',
          'user_id': userId.toString(),
        },
      ).timeout(const Duration(seconds: 8));
      _extractCookies(res);

      if (res.statusCode == 200) {
        try {
          final data = json.decode(utf8.decode(res.bodyBytes));
          if (data is Map<String, dynamic>) {
            return data['success'] == true || data['ok'] == true;
          }
        } catch (_) {}
        return true;
      }
      return false;
    } catch (_) {
      return false;
    }
  }

  /// Removes a participant from a meeting (`/bookings/{bookingId}/participants/{participantId}/remove/`)
  Future<bool> removeMeetingParticipant(int bookingId, int participantId) async {
    final uri = Uri.parse('$_baseUrl/bookings/$bookingId/participants/$participantId/remove/');
    try {
      final headers = _buildHeaders();
      headers['Accept'] = 'application/json';
      headers['X-Requested-With'] = 'XMLHttpRequest';
      final res = await _client.post(
        uri,
        headers: headers,
        body: {
          'csrfmiddlewaretoken': _csrfToken ?? '',
        },
      ).timeout(const Duration(seconds: 8));
      _extractCookies(res);
      return res.statusCode == 200 || res.statusCode == 302;
    } catch (_) {
      return false;
    }
  }

  /// Fetches user notifications (/api/notifications/)
  Future<Map<String, dynamic>> fetchNotifications() async {
    final uri = Uri.parse('$_baseUrl/api/notifications/');
    try {
      final headers = _buildHeaders();
      headers['Accept'] = 'application/json';
      final res = await _client.get(uri, headers: headers).timeout(const Duration(seconds: 8));
      _extractCookies(res);
      if (res.statusCode == 200) {
        final decoded = json.decode(utf8.decode(res.bodyBytes));
        if (decoded is Map<String, dynamic>) {
          return decoded;
        }
      }
      return {'error': 'Không thể lấy thông báo (${res.statusCode})'};
    } catch (e) {
      return {'error': 'Lỗi kết nối: $e'};
    }
  }

  /// Marks notifications as read (single or all) (/api/notifications/mark-read/)
  Future<bool> markNotificationsRead({int? id}) async {
    final uri = Uri.parse('$_baseUrl/api/notifications/mark-read/');
    try {
      final headers = _buildHeaders();
      headers['Accept'] = 'application/json';
      headers['X-Requested-With'] = 'XMLHttpRequest';
      final body = <String, String>{
        'csrfmiddlewaretoken': _csrfToken ?? '',
      };
      if (id != null) {
        body['id'] = id.toString();
      }
      final res = await _client.post(
        uri,
        headers: headers,
        body: body,
      ).timeout(const Duration(seconds: 6));
      return res.statusCode == 200;
    } catch (_) {
      return false;
    }
  }

  Future<void> _ensureAgentCsrf() async {
    if (_csrfToken != null && _csrfToken!.isNotEmpty) return;
    final res = await _client.get(
      Uri.parse('$_baseUrl${AppConstants.agentHealthEndpoint}'),
      headers: _buildHeaders(),
    ).timeout(const Duration(seconds: 6));
    await _extractCookies(res);
  }

  Future<String> transcribeAgentAudio(String audioPath, {required int hallId}) async {
    await _ensureAgentCsrf();
    final request = http.MultipartRequest('POST', Uri.parse('$_baseUrl/api/agent/stt/'));
    request.headers.addAll(_buildHeaders());
    request.headers['Accept'] = 'application/json';
    if (!kIsWeb) request.headers['Referer'] = '$_baseUrl/';
    request.fields['hall_id'] = '$hallId';
    request.files.add(await http.MultipartFile.fromPath('file', audioPath));
    final streamed = await _client.send(request).timeout(const Duration(minutes: 3));
    final response = await http.Response.fromStream(streamed);
    final decoded = json.decode(utf8.decode(response.bodyBytes));
    if (decoded is! Map<String, dynamic>) throw Exception('STT trả về dữ liệu không hợp lệ.');
    if (response.statusCode != 200) {
      throw AgentVoiceException(
        decoded['error']?.toString() ?? 'stt_unavailable',
        replyText: decoded['reply_text'] as String?,
      );
    }
    return (decoded['text'] as String? ?? '').trim();
  }

  Future<Uint8List> synthesizeAgentSpeech(String text) async {
    await _ensureAgentCsrf();
    final headers = _buildHeaders();
    headers['Content-Type'] = 'application/json';
    headers['Accept'] = 'audio/mpeg';
    if (!kIsWeb) headers['Referer'] = '$_baseUrl/';
    final response = await _client.post(
      Uri.parse('$_baseUrl/api/agent/tts/'),
      headers: headers,
      body: json.encode({'text': text}),
    ).timeout(const Duration(seconds: 90));
    if (response.statusCode != 200 || response.bodyBytes.isEmpty) {
      throw Exception('TTS server error: ${response.statusCode}');
    }
    return response.bodyBytes;
  }

  /// Sends transcribed voice/text command to Django LangGraph AI Agent (/api/agent/chat/)
  Future<Map<String, dynamic>> sendAgentChat({
    required String text,
    int? hallId,
    String sessionId = 'mobile-default',
    bool confirmAction = false,
  }) async {
    try {
      if (_csrfToken == null || _csrfToken!.isEmpty) {
        try {
          final healthUri = Uri.parse('$_baseUrl${AppConstants.agentHealthEndpoint}');
          final healthRes = await _client
              .get(healthUri, headers: _buildHeaders())
              .timeout(const Duration(seconds: 6));
          await _extractCookies(healthRes);
        } catch (_) {}
      }

      final uri = Uri.parse('$_baseUrl${AppConstants.agentChatEndpoint}');
      final headers = _buildHeaders();
      headers['Accept'] = 'application/json';
      headers['Content-Type'] = 'application/json';
      headers['X-CSRFToken'] = _csrfToken ?? '';
      if (!kIsWeb) headers['Referer'] = '$_baseUrl/';

      final payload = <String, dynamic>{
        'text': text,
        'session_id': sessionId,
        'confirm_action': confirmAction,
        if (hallId != null) 'hall_id': hallId,
      };

      final res = await _client
          .post(uri, headers: headers, body: json.encode(payload))
          .timeout(const Duration(seconds: 120));
      await _extractCookies(res);

      if (res.statusCode == 401) {
        return {
          'success': false,
          'error': 'auth_required',
          'reply_text': 'Phiên đăng nhập đã hết hạn hoặc thiếu xác thực. Vui lòng đăng nhập lại.',
        };
      }

      Map<String, dynamic> decoded = {};
      try {
        final raw = json.decode(utf8.decode(res.bodyBytes));
        if (raw is Map<String, dynamic>) decoded = raw;
      } catch (_) {}

      if (res.statusCode == 200) {
        return decoded;
      }

      return {
        'success': false,
        'error': decoded['error'] ?? 'http_${res.statusCode}',
        'reply_text': decoded['reply_text'] ??
            (res.statusCode == 504
                ? 'Trợ lý AI phản hồi quá thời gian chờ. Vui lòng thử lại.'
                : 'Không thể kết nối trợ lý AI (${res.statusCode}).'),
        'action': decoded['action'] ?? 'agent_error',
        'data': decoded['data'] ?? const <String, dynamic>{},
      };
    } on TimeoutException {
      return {
        'success': false,
        'error': 'timeout',
        'reply_text': 'Máy chủ Django phản hồi quá lâu. Vui lòng thử lại.',
        'action': 'agent_timeout',
      };
    } catch (e) {
      return {
        'success': false,
        'error': 'network_error',
        'reply_text': 'Lỗi kết nối máy chủ: $e',
        'action': 'network_error',
      };
    }
  }
}
