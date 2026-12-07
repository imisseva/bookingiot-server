import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:spacebook_mobile/ui/screens/profile_tab.dart';
import 'package:spacebook_mobile/ui/view_models/app_view_model.dart';

void main() {
  testWidgets('ProfileTab renders user and actions with ListenableBuilder',
      (tester) async {
    final vm = AppViewModel();
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          appBar: AppBar(title: const Text('Trang cá nhân')),
          body: ProfileTab(viewModel: vm),
        ),
      ),
    );
    await tester.pump();
    expect(find.text('Hồ sơ của bạn'), findsOneWidget);
    expect(find.text('Nhận diện khuôn mặt mở cửa'), findsOneWidget);
    expect(find.text('Đăng xuất tài khoản'), findsOneWidget);
  });
}
