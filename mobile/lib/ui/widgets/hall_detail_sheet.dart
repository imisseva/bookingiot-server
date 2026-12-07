import 'package:flutter/material.dart';
import '../../core/theme/app_theme.dart';
import '../../data/models/models.dart';
import '../screens/booking_sheet.dart';
import '../view_models/app_view_model.dart';

class HallDetailSheet extends StatefulWidget {
  final HallModel hall;
  final AppViewModel viewModel;
  final VoidCallback onControl;

  const HallDetailSheet({
    super.key,
    required this.hall,
    required this.viewModel,
    required this.onControl,
  });

  static Future<void> show(
    BuildContext context, {
    required HallModel hall,
    required AppViewModel viewModel,
    required VoidCallback onControl,
  }) {
    return showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (ctx) => HallDetailSheet(
        hall: hall,
        viewModel: viewModel,
        onControl: onControl,
      ),
    );
  }

  @override
  State<HallDetailSheet> createState() => _HallDetailSheetState();
}

class _HallDetailSheetState extends State<HallDetailSheet> {
  bool _isLoading = true;
  HallDetailModel? _detail;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() => _isLoading = true);
    final res = await widget.viewModel.fetchHallDetail(widget.hall.id);
    if (mounted) {
      setState(() {
        _detail = res;
        _isLoading = false;
      });
    }
  }

  IconData _getEquipmentIcon(String type) {
    final lower = type.toLowerCase();
    if (lower.contains('chiếu')) return Icons.videocam_outlined;
    if (lower.contains('micro')) return Icons.mic_none;
    if (lower.contains('loa')) return Icons.speaker_outlined;
    if (lower.contains('bảng')) return Icons.dashboard_customize_outlined;
    if (lower.contains('cắm')) return Icons.power_outlined;
    return Icons.devices_other;
  }

  @override
  Widget build(BuildContext context) {
    final hall = _detail?.hall ?? widget.hall;

    return Container(
      height: MediaQuery.of(context).size.height * 0.85,
      decoration: const BoxDecoration(
        color: AppColors.card,
        borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
      ),
      clipBehavior: Clip.antiAlias,
      child: Column(
        children: [
          // Header Image & Close
          SizedBox(
            height: 180,
            width: double.infinity,
            child: Stack(
              fit: StackFit.expand,
              children: [
                if (hall.imageUrl != null && hall.imageUrl!.isNotEmpty)
                  Image.network(hall.imageUrl!, fit: BoxFit.cover, errorBuilder: (_, _, _) => _buildFallback())
                else
                  _buildFallback(),

                Positioned(
                  top: 14,
                  right: 14,
                  child: InkWell(
                    onTap: () => Navigator.pop(context),
                    borderRadius: BorderRadius.circular(999),
                    child: Container(
                      width: 32,
                      height: 32,
                      decoration: const BoxDecoration(
                        color: Colors.black54,
                        shape: BoxShape.circle,
                      ),
                      child: const Icon(Icons.close, color: Colors.white, size: 18),
                    ),
                  ),
                ),

                Positioned(
                  bottom: 12,
                  left: 16,
                  child: Container(
                    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                    decoration: BoxDecoration(
                      color: Colors.black87,
                      borderRadius: BorderRadius.circular(999),
                    ),
                    child: Row(
                      children: [
                        const Icon(Icons.people_outline, size: 13, color: Colors.white),
                        const SizedBox(width: 4),
                        Text(
                          '${hall.capacity} chỗ ngồi',
                          style: const TextStyle(fontSize: 12, color: Colors.white, fontWeight: FontWeight.w600),
                        ),
                      ],
                    ),
                  ),
                ),
              ],
            ),
          ),

          // Scrollable Body
          Expanded(
            child: _isLoading
                ? const Center(child: CircularProgressIndicator(color: AppColors.accent))
                : ListView(
                    padding: const EdgeInsets.fromLTRB(20, 16, 20, 24),
                    children: [
                      // Title & Location
                      Text(
                        hall.name,
                        style: const TextStyle(
                          fontSize: 20,
                          fontWeight: FontWeight.w700,
                          color: AppColors.textMain,
                        ),
                      ),
                      const SizedBox(height: 4),
                      Row(
                        children: [
                          const Icon(Icons.location_on_outlined, size: 14, color: AppColors.textMuted),
                          const SizedBox(width: 4),
                          Text(hall.location, style: const TextStyle(fontSize: 13, color: AppColors.textMuted)),
                          const SizedBox(width: 12),
                          Container(
                            width: 6,
                            height: 6,
                            decoration: BoxDecoration(
                              shape: BoxShape.circle,
                              color: hall.isReady ? AppColors.accent : AppColors.warning,
                            ),
                          ),
                          const SizedBox(width: 4),
                          Text(
                            hall.status,
                            style: TextStyle(
                              fontSize: 12,
                              fontWeight: FontWeight.w600,
                              color: hall.isReady ? AppColors.accent : AppColors.warning,
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 16),

                      // IoT Telemetry strip (Real Sensor Data)
                      if (_detail != null) ...[
                        const Text(
                          'Dữ liệu cảm biến thời gian thực',
                          style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: AppColors.textMain),
                        ),
                        const SizedBox(height: 10),
                        Row(
                          children: [
                            _buildSensorBox(
                              icon: Icons.thermostat,
                              iconColor: const Color(0xFFEF4444),
                              title: 'Nhiệt độ',
                              value: '${_detail!.sensors.temperature}°C',
                            ),
                            const SizedBox(width: 8),
                            _buildSensorBox(
                              icon: Icons.water_drop_outlined,
                              iconColor: const Color(0xFF0284C7),
                              title: 'Độ ẩm',
                              value: '${_detail!.sensors.humidity}%',
                            ),
                            const SizedBox(width: 8),
                            _buildSensorBox(
                              icon: _detail!.sensors.fireDetected ? Icons.local_fire_department : Icons.shield_outlined,
                              iconColor: _detail!.sensors.fireDetected ? AppColors.danger : AppColors.accent,
                              title: 'Báo cháy',
                              value: _detail!.sensors.fireDetected ? 'CẢNH BÁO' : 'An toàn',
                            ),
                            const SizedBox(width: 8),
                            _buildSensorBox(
                              icon: Icons.group_outlined,
                              iconColor: const Color(0xFF8B5CF6),
                              title: 'Hiện tại',
                              value: '${_detail!.sensors.occupancy} người',
                            ),
                          ],
                        ),
                        const SizedBox(height: 20),
                      ],

                      // Equipments List
                      const Text(
                        'Trang thiết bị phòng họp',
                        style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: AppColors.textMain),
                      ),
                      const SizedBox(height: 10),
                      if (_detail?.equipments.isEmpty ?? true)
                        const Text('Chưa có thông tin thiết bị.', style: TextStyle(fontSize: 13, color: AppColors.textSubtle))
                      else
                        Wrap(
                          spacing: 8,
                          runSpacing: 8,
                          children: _detail!.equipments.map<Widget>((eq) {
                            final icon = _getEquipmentIcon(eq.type);
                            return Container(
                              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                              decoration: BoxDecoration(
                                color: AppColors.subtle,
                                borderRadius: BorderRadius.circular(12),
                                border: Border.all(color: AppColors.border),
                              ),
                              child: Row(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                                  Icon(icon, size: 16, color: eq.status ? AppColors.accent : AppColors.warning),
                                  const SizedBox(width: 8),
                                  Text(
                                    eq.name,
                                    style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: AppColors.textMain),
                                  ),
                                  const SizedBox(width: 6),
                                  Container(
                                    padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                                    decoration: BoxDecoration(
                                      color: eq.status ? AppColors.accentTint : const Color(0xFFFEF3C7),
                                      borderRadius: BorderRadius.circular(6),
                                    ),
                                    child: Text(
                                      eq.status ? 'Tốt' : 'Bảo trì',
                                      style: TextStyle(
                                        fontSize: 10,
                                        fontWeight: FontWeight.w600,
                                        color: eq.status ? AppColors.accent : const Color(0xFFD97706),
                                      ),
                                    ),
                                  ),
                                ],
                              ),
                            );
                          }).toList(),
                        ),
                      const SizedBox(height: 20),

                      // Schedule (Lịch đã đặt)
                      const Text(
                        'Lịch đã đặt trước của phòng',
                        style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: AppColors.textMain),
                      ),
                      const SizedBox(height: 4),
                      const Text(
                        'Kiểm tra các khung giờ đã có cuộc họp để tránh trùng lịch:',
                        style: TextStyle(fontSize: 12, color: AppColors.textMuted),
                      ),
                      const SizedBox(height: 10),
                      if (_detail?.schedule.isEmpty ?? true)
                        Container(
                          padding: const EdgeInsets.all(14),
                          decoration: BoxDecoration(
                            color: AppColors.subtle,
                            borderRadius: BorderRadius.circular(12),
                          ),
                          child: const Text(
                            'Phòng đang trống lịch trong các ngày tới, bạn có thể tự do đặt phòng.',
                            style: TextStyle(fontSize: 13, color: AppColors.textMuted),
                          ),
                        )
                      else
                        ..._detail!.schedule.map((b) => Container(
                              margin: const EdgeInsets.only(bottom: 8),
                              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                              decoration: BoxDecoration(
                                color: AppColors.card,
                                borderRadius: BorderRadius.circular(12),
                                border: Border.all(color: AppColors.border),
                              ),
                              child: Row(
                                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                                children: [
                                  Expanded(
                                    child: Column(
                                      crossAxisAlignment: CrossAxisAlignment.start,
                                      children: [
                                        Text(
                                          b.title,
                                          style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: AppColors.textMain),
                                          maxLines: 1,
                                          overflow: TextOverflow.ellipsis,
                                        ),
                                        Text('Chủ trì: ${b.host}', style: const TextStyle(fontSize: 11, color: AppColors.textMuted)),
                                      ],
                                    ),
                                  ),
                                  Container(
                                    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                                    decoration: BoxDecoration(
                                      color: const Color(0xFFEFF6FF),
                                      borderRadius: BorderRadius.circular(8),
                                    ),
                                    child: Text(
                                      '${b.startAt} - ${b.endAt}',
                                      style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w600, color: Color(0xFF2563EB)),
                                    ),
                                  ),
                                ],
                              ),
                            )),
                    ],
                  ),
          ),

          // Bottom Action
          Padding(
            padding: const EdgeInsets.fromLTRB(20, 8, 20, 20),
            child: SizedBox(
              width: double.infinity,
              height: 48,
              child: (_detail?.canControl ?? hall.userCanControlNow)
                  ? ElevatedButton.icon(
                      onPressed: () {
                        Navigator.pop(context);
                        widget.onControl();
                      },
                      icon: const Icon(Icons.tune, size: 18),
                      label: const Text('Điều khiển thiết bị IoT ngay'),
                    )
                  : ElevatedButton(
                      onPressed: hall.isReady
                          ? () {
                              Navigator.pop(context);
                              BookingBottomSheet.show(
                                context,
                                hall: hall,
                                allHalls: widget.viewModel.halls,
                                viewModel: widget.viewModel,
                              );
                            }
                          : null,
                      style: ElevatedButton.styleFrom(
                        backgroundColor: hall.isReady ? AppColors.primary : AppColors.subtle,
                        foregroundColor: hall.isReady ? AppColors.primaryText : AppColors.textSubtle,
                      ),
                      child: Text(hall.isReady ? 'Đặt phòng họp này' : 'Phòng đang bảo trì'),
                    ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildSensorBox({
    required IconData icon,
    required Color iconColor,
    required String title,
    required String value,
  }) {
    return Expanded(
      child: Container(
        padding: const EdgeInsets.symmetric(vertical: 10, horizontal: 6),
        decoration: BoxDecoration(
          color: AppColors.subtle,
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: AppColors.border),
        ),
        child: Column(
          children: [
            Icon(icon, size: 18, color: iconColor),
            const SizedBox(height: 4),
            Text(title, style: const TextStyle(fontSize: 10, color: AppColors.textSubtle)),
            const SizedBox(height: 2),
            Text(
              value,
              style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w700, color: AppColors.textMain),
              textAlign: TextAlign.center,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildFallback() {
    return Container(
      color: const Color(0xFF1E293B),
      alignment: Alignment.center,
      child: const Icon(Icons.meeting_room_outlined, size: 48, color: Colors.white54),
    );
  }
}
