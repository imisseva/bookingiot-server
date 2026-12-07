import 'package:flutter_test/flutter_test.dart';
import 'package:spacebook_mobile/main.dart';

void main() {
  testWidgets('SpaceBookApp initial smoke test', (WidgetTester tester) async {
    // Build our app and trigger a frame.
    await tester.pumpWidget(const SpaceBookApp());

    // Verify SpaceBook brand is present in the UI
    expect(find.text('SpaceBook'), findsOneWidget);
    expect(find.text('Đăng nhập tài khoản'), findsOneWidget);
  });
}
