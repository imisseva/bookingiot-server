import 'package:flutter/material.dart';
import '../../core/theme/app_theme.dart';
import '../view_models/app_view_model.dart';
import 'login_screen.dart';
import 'halls_tab.dart';
import 'meetings_tab.dart';
import 'invitations_tab.dart';
import 'calendar_tab.dart';

class MainNavigationScreen extends StatefulWidget {
  const MainNavigationScreen({super.key});

  @override
  State<MainNavigationScreen> createState() => _MainNavigationScreenState();
}

class _MainNavigationScreenState extends State<MainNavigationScreen>
{
  final _viewModel = AppViewModel();
  @override
  void dispose() {
    _viewModel.dispose();
    super.dispose();
  }

  void _onTabSelected(int index) {
    _viewModel.switchTab(index);
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: _viewModel,
      builder: (context, _) {
        if (!_viewModel.isLoggedIn) {
          return LoginScreen(viewModel: _viewModel);
        }

        final currentIndex = _viewModel.selectedTabIndex.clamp(0, 3);
        final tabs = [
          HallsTab(viewModel: _viewModel, onTabSwitch: _onTabSelected),
          MeetingsTab(viewModel: _viewModel),
          InvitationsTab(viewModel: _viewModel),
          CalendarTab(viewModel: _viewModel),
        ];

        return Scaffold(
          body: SafeArea(
            bottom: false,
            child: Stack(
              children: [
                // Active Screen Body
                IndexedStack(
                  index: currentIndex,
                  children: tabs,
                ),

                // Floating Bottom Navigation Bar
                Positioned(
                  left: 0,
                  right: 0,
                  bottom: 0,
                  child: _buildBottomNav(context, currentIndex),
                ),
              ],
            ),
          ),
        );
      },
    );
  }

  Widget _buildBottomNav(BuildContext context, int currentIndex) {
    final bottomInset = MediaQuery.of(context).padding.bottom;
    final effectiveBottom = bottomInset > 0 ? bottomInset : 8.0;
    const barHeight = 58.0;
    final totalHeight = barHeight + effectiveBottom;

    return SizedBox(
      height: totalHeight,
      child: Stack(
        clipBehavior: Clip.none,
        alignment: Alignment.bottomCenter,
        children: [
          // Navigation Bar Background Container
          Container(
            height: barHeight + effectiveBottom,
            decoration: BoxDecoration(
              color: Colors.white.withValues(alpha: 0.98),
              borderRadius: const BorderRadius.vertical(top: Radius.circular(26)),
              border: const Border(
                top: BorderSide(color: AppColors.border, width: 1),
              ),
              boxShadow: const [
                BoxShadow(
                  color: Color.fromRGBO(0, 0, 0, 0.05),
                  blurRadius: 16,
                  offset: Offset(0, -4),
                ),
              ],
            ),
            padding: EdgeInsets.only(
              bottom: effectiveBottom,
              top: 4,
            ),
            child: Row(
              children: [
                // Left 2 items: Phòng họp & Cuộc họp
                Expanded(
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.spaceEvenly,
                    children: [
                      _buildNavItem(0, Icons.grid_view_rounded, 'Phòng họp', currentIndex),
                      _buildNavItem(1, Icons.calendar_today_outlined, 'Cuộc họp', currentIndex),
                    ],
                  ),
                ),



                // Right 2 items: Lời mời & Lịch chung
                Expanded(
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.spaceEvenly,
                    children: [
                      _buildNavItem(2, Icons.mail_outline, 'Lời mời', currentIndex, badgeCount: _viewModel.pendingInvitationsCount),
                      _buildNavItem(3, Icons.calendar_month_outlined, 'Lịch chung', currentIndex),
                    ],
                  ),
                ),
              ],
            ),
          ),

        ],
      ),
    );
  }

  Widget _buildNavItem(int index, IconData icon, String label, int currentIndex, {int badgeCount = 0}) {
    final isActive = currentIndex == index;
    return InkWell(
      onTap: () => _onTabSelected(index),
      borderRadius: BorderRadius.circular(16),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 2),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Stack(
              clipBehavior: Clip.none,
              children: [
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 4),
                  decoration: BoxDecoration(
                    color: isActive ? AppColors.accentTint : Colors.transparent,
                    borderRadius: BorderRadius.circular(14),
                  ),
                  child: Icon(
                    icon,
                    size: 20,
                    color: isActive ? AppColors.accent : AppColors.textSubtle,
                  ),
                ),
                if (badgeCount > 0)
                  Positioned(
                    top: -1,
                    right: 4,
                    child: Container(
                      padding: const EdgeInsets.all(3),
                      decoration: const BoxDecoration(
                        color: AppColors.accent,
                        shape: BoxShape.circle,
                      ),
                      constraints: const BoxConstraints(minWidth: 8, minHeight: 8),
                    ),
                  ),
              ],
            ),
            const SizedBox(height: 2),
            Text(
              label,
              style: TextStyle(
                fontSize: 10,
                fontWeight: isActive ? FontWeight.w700 : FontWeight.w500,
                color: isActive ? AppColors.accent : AppColors.textSubtle,
              ),
            ),
          ],
        ),
      ),
    );
  }
}
