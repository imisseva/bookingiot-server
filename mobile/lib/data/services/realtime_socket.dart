abstract class RealtimeSocket {
  Stream<dynamic> get messages;
  Future<void> close();
}
