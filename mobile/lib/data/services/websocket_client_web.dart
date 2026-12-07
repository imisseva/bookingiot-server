import 'dart:async';
import 'dart:html' as html;

import 'realtime_socket.dart';

class _WebRealtimeSocket implements RealtimeSocket {
  _WebRealtimeSocket(Uri uri) : _socket = html.WebSocket(uri.toString());

  final html.WebSocket _socket;

  @override
  Stream<dynamic> get messages => _socket.onMessage.map((event) => event.data);

  @override
  Future<void> close() {
    _socket.close();
    return Future.value();
  }
}

Future<RealtimeSocket> connectRealtimeSocket(
  Uri uri, {
  Map<String, dynamic>? headers,
}) async =>
    _WebRealtimeSocket(uri);
