import 'dart:io';

import 'realtime_socket.dart';

class _NativeRealtimeSocket implements RealtimeSocket {
  _NativeRealtimeSocket(this._socket);

  final WebSocket _socket;

  @override
  Stream<dynamic> get messages => _socket;

  @override
  Future<void> close() => _socket.close();
}

Future<RealtimeSocket> connectRealtimeSocket(
  Uri uri, {
  Map<String, dynamic>? headers,
}) async =>
    _NativeRealtimeSocket(await WebSocket.connect(uri.toString(), headers: headers));
