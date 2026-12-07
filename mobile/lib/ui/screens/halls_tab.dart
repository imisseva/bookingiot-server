import 'package:flutter/material.dart';
import '../../core/theme/app_theme.dart';
import '../view_models/app_view_model.dart';
import '../widgets/hall_card.dart';
import '../widgets/hall_control_sheet.dart';
import '../widgets/hall_detail_sheet.dart';
import '../widgets/notifications_sheet.dart';
import 'booking_sheet.dart';
import 'profile_tab.dart';

class HallsTab extends StatelessWidget {
  final AppViewModel viewModel;
  final Function(int) onTabSwitch;

  const HallsTab({
    super.key,
    required this.viewModel,
    required this.onTabSwitch,
  });

  @override
  Widget build(BuildContext context) {
    return RefreshIndicator(
      color: AppColors.accent,
      backgroundColor: AppColors.card,
      onRefresh: viewModel.refreshData,
      child: CustomScrollView(
        slivers: [
          // App Header
          SliverToBoxAdapter(
            child: Padding(
              padding: const EdgeInsets.fromLTRB(20, 16, 20, 8),
              child: Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: const [
                      Text(
                        'SpaceBook',
                        style: TextStyle(
                          fontSize: 20,
                          fontWeight: FontWeight.w700,
                          color: AppColors.textMain,
                          letterSpacing: -0.02,
                        ),
                      ),
                    ],
                  ),
                  Row(
                    children: [
                      // Notification Bell
                      IconButton(
                        onPressed: () => NotificationsSheet.show(context, viewModel),
                        icon: Stack(
                          clipBehavior: Clip.none,
                          children: [
                            const Icon(Icons.notifications_outlined, color: AppColors.textMain, size: 24),
                            if (viewModel.unreadNotificationsCount > 0)
                              Positioned(
                                top: -2,
                                right: -2,
                                child: Container(
                                  padding: const EdgeInsets.all(4),
                                  decoration: const BoxDecoration(
                                    color: AppColors.danger,
                                    shape: BoxShape.circle,
                                  ),
                                  constraints: const BoxConstraints(minWidth: 16, minHeight: 16),
                                  alignment: Alignment.center,
                                  child: Text(
                                    '${viewModel.unreadNotificationsCount}',
                                    style: const TextStyle(color: Colors.white, fontSize: 9, fontWeight: FontWeight.bold),
                                  ),
                                ),
                              ),
                          ],
                        ),
                      ),
                      const SizedBox(width: 4),
                      InkWell(
                        onTap: () {
                          Navigator.push(
                            context,
                            MaterialPageRoute(
                              builder: (context) => Scaffold(
                                backgroundColor: AppColors.canvas,
                                appBar: AppBar(
                                  backgroundColor: AppColors.canvas,
                                  elevation: 0,
                                  leading: IconButton(
                                    icon: const Icon(Icons.arrow_back_ios_new,
                                        size: 18, color: AppColors.textMain),
                                    onPressed: () => Navigator.pop(context),
                                  ),
                                  title: const Text(
                                    'Trang cá nhân',
                                    style: TextStyle(
                                      fontSize: 18,
                                      fontWeight: FontWeight.w700,
                                      color: AppColors.textMain,
                                    ),
                                  ),
                                ),
                                body: ProfileTab(viewModel: viewModel),
                              ),
                            ),
                          );
                        },
                        borderRadius: BorderRadius.circular(999),
                        child: Container(
                          width: 38,
                          height: 38,
                          decoration: BoxDecoration(
                            shape: BoxShape.circle,
                            color: AppColors.subtle,
                            border: Border.all(color: AppColors.border),
                          ),
                          alignment: Alignment.center,
                          child: Text(
                            viewModel.user?.initial ?? 'U',
                            style: const TextStyle(
                              fontSize: 14,
                              fontWeight: FontWeight.w700,
                              color: AppColors.accent,
                            ),
                          ),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),

          // Filter Chips
          SliverToBoxAdapter(
            child: SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 8),
              child: Row(
                children: [
                  _buildChip('Tất cả (${viewModel.totalHallsCount})', 'all'),
                  const SizedBox(width: 8),
                  _buildChip('Sẵn sàng (${viewModel.readyHallsCount})', 'ready'),
                  const SizedBox(width: 8),
                  if (viewModel.maintenanceHallsCount > 0)
                    _buildChip('Bảo trì (${viewModel.maintenanceHallsCount})', 'maintenance'),
                ],
              ),
            ),
          ),

          // Halls List
          if (viewModel.isLoading && viewModel.totalHallsCount == 0)
            const SliverFillRemaining(
              child: Center(
                child: CircularProgressIndicator(color: AppColors.accent),
              ),
            )
          else if (viewModel.halls.isEmpty)
            const SliverFillRemaining(
              child: Center(
                child: Text('Không tìm thấy phòng họp nào.', style: TextStyle(color: AppColors.textMuted)),
              ),
            )
          else
            SliverList(
              delegate: SliverChildBuilderDelegate(
                (context, index) {
                  final hall = viewModel.halls[index];
                  return HallCard(
                    hall: hall,
                    onDetail: () {
                      HallDetailSheet.show(
                        context,
                        hall: hall,
                        viewModel: viewModel,
                        onControl: () {
                          HallControlSheet.show(
                            context,
                            hallId: hall.id,
                            hallName: hall.name,
                            viewModel: viewModel,
                          );
                        },
                      );
                    },
                    onBook: () {
                      BookingBottomSheet.show(
                        context,
                        hall: hall,
                        allHalls: viewModel.halls,
                        viewModel: viewModel,
                      );
                    },
                    onControl: () {
                      HallControlSheet.show(
                        context,
                        hallId: hall.id,
                        hallName: hall.name,
                        viewModel: viewModel,
                      );
                    },
                  );
                },
                childCount: viewModel.halls.length,
              ),
            ),

          // Bottom Spacing for Floating Navbar
          const SliverToBoxAdapter(
            child: SizedBox(height: 96),
          ),
        ],
      ),
    );
  }

  Widget _buildChip(String label, String key) {
    final isSelected = viewModel.hallFilter == key;
    return InkWell(
      onTap: () => viewModel.setHallFilter(key),
      borderRadius: BorderRadius.circular(999),
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 180),
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 7),
        decoration: BoxDecoration(
          color: isSelected ? AppColors.primary : AppColors.card,
          borderRadius: BorderRadius.circular(999),
          border: Border.all(color: isSelected ? AppColors.primary : AppColors.border),
        ),
        child: Text(
          label,
          style: TextStyle(
            fontSize: 12,
            fontWeight: FontWeight.w600,
            color: isSelected ? AppColors.primaryText : AppColors.textMuted,
          ),
        ),
      ),
    );
  }
}
