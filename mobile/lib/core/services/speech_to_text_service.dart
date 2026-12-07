import 'dart:convert';

import 'package:http/http.dart' as http;
import '../config/app_config.dart';

class SpeechToTextService {
  final http.Client _client;

  SpeechToTextService({http.Client? client}) : _client = client ?? http.Client();

  Future<String> transcribe(String audioPath) async {
    final uri = Uri.parse('${AppConfig.hfVoiceApiUrl}/stt');
    final request = http.MultipartRequest('POST', uri);

    request.files.add(
      await http.MultipartFile.fromPath('file', audioPath),
    );

    final streamedResponse = await _client.send(request).timeout(
      const Duration(minutes: 3),
    );
    final response = await http.Response.fromStream(streamedResponse);

    if (response.statusCode != 200) {
      throw Exception(
        'PhoWhisper API error: ${response.statusCode} - ${response.body}',
      );
    }

    final data = jsonDecode(
      utf8.decode(response.bodyBytes),
    ) as Map<String, dynamic>;

    return (data['text'] as String? ?? '').trim();
  }
}
