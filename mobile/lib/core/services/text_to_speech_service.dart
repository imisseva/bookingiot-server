import 'dart:convert';
import 'dart:typed_data';

import 'package:http/http.dart' as http;
import '../config/app_config.dart';

class TextToSpeechService {
  final http.Client _client;

  TextToSpeechService({http.Client? client}) : _client = client ?? http.Client();

  /// Calls Hugging Face Space POST /tts and returns MP3 bytes.
  Future<Uint8List> synthesize(
    String text, {
    String voice = 'female',
    String rate = '+0%',
  }) async {
    final cleanText = text.trim();
    if (cleanText.isEmpty) {
      throw Exception('Nội dung đọc TTS trống.');
    }

    final uri = Uri.parse('${AppConfig.hfVoiceApiUrl}/tts');
    final response = await _client
        .post(
          uri,
          headers: const {
            'Content-Type': 'application/json',
            'Accept': 'audio/mpeg, */*',
          },
          body: jsonEncode({
            'text': cleanText,
            'voice': voice,
            'rate': rate,
          }),
        )
        .timeout(const Duration(seconds: 90));

    if (response.statusCode != 200) {
      throw Exception('TTS API error: ${response.statusCode}');
    }

    final contentType = (response.headers['content-type'] ?? '').toLowerCase();
    if (contentType.contains('application/json')) {
      throw Exception('TTS trả về JSON thay vì audio MP3: ${utf8.decode(response.bodyBytes)}');
    }

    if (response.bodyBytes.isEmpty) {
      throw Exception('TTS trả về dữ liệu âm thanh rỗng.');
    }

    return response.bodyBytes;
  }
}
