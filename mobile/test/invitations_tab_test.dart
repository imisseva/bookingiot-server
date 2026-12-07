import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:spacebook_mobile/data/models/models.dart';
import 'package:spacebook_mobile/ui/screens/invitations_tab.dart';
import 'package:spacebook_mobile/ui/view_models/app_view_model.dart';

class MockAppViewModel extends AppViewModel {
  @override
  List<InvitationModel> get invitations => [
    InvitationModel(
      id: 122,
      token: 'test-token-1',
      title: 'Họp Triển Khai Hệ Thống Phòng Họp Thông Minh AIoT',
      hallName: 'Phòng họp thông minh Diamond',
      host: 'Nguyễn Văn Thành',
      startAt: '03:13 18/11',
      status: 'PENDING',
    ),
    InvitationModel(
      id: 6,
      token: 'test-token-2',
      title: 'Họp Triển Khai Kế Hoạch Dự Án Quý 4',
      hallName: 'Phòng họp thông minh Diamond',
      host: 'Nguyễn Văn Thành',
      startAt: '19:49 20/11',
      status: 'ACCEPTED',
    ),
  ];
}

void main() {
  testWidgets('InvitationsTab renders invitation cards', (WidgetTester tester) async {
    final vm = MockAppViewModel();
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: InvitationsTab(viewModel: vm),
        ),
      ),
    );

    await tester.pump();

    // Check header
    expect(find.text('Hộp thư lời mời'), findsOneWidget);
    // Check filter chips
    expect(find.text('Tất cả (2)'), findsOneWidget);
    expect(find.text('Chờ phản hồi (1)'), findsOneWidget);
    expect(find.text('Đã phản hồi (1)'), findsOneWidget);

    // Check cards
    expect(find.text('Họp Triển Khai Hệ Thống Phòng Họp Thông Minh AIoT'), findsOneWidget);
    expect(find.text('Họp Triển Khai Kế Hoạch Dự Án Quý 4'), findsOneWidget);
    expect(find.text('Đồng ý tham gia'), findsOneWidget);
    expect(find.text('Báo đi trễ / xin vắng'), findsWidgets);
  });
}
