import 'package:flutter_dotenv/flutter_dotenv.dart';

class AppConfig {
  static String get hfVoiceApiUrl {
    final url = dotenv.env['HF_VOICE_API_URL'] ?? '';

    if (url.isEmpty) {
      throw StateError('HF_VOICE_API_URL chưa được cấu hình');
    }

    return url.replaceAll(RegExp(r'/$'), '');
  }
}