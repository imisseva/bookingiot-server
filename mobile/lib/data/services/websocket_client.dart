import 'websocket_client_native.dart'
    if (dart.library.js_interop) 'websocket_client_web.dart' as platform;
import 'realtime_socket.dart';

export 'realtime_socket.dart';

Future<RealtimeSocket> connectRealtimeSocket(
  Uri uri, {
  Map<String, dynamic>? headers,
}) =>
    platform.connectRealtimeSocket(uri, headers: headers);
