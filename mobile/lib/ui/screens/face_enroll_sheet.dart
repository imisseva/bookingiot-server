import 'dart:io';
import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
import '../../core/theme/app_theme.dart';
import '../view_models/app_view_model.dart';

class FaceEnrollSheet extends StatefulWidget {
  final AppViewModel viewModel;

  const FaceEnrollSheet({super.key, required this.viewModel});

  static Future<bool?> show(BuildContext context, {required AppViewModel viewModel}) {
    return showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (ctx) => FaceEnrollSheet(viewModel: viewModel),
    );
  }

  @override
  State<FaceEnrollSheet> createState() => _FaceEnrollSheetState();
}

class _FaceEnrollSheetState extends State<FaceEnrollSheet> {
  final ImagePicker _picker = ImagePicker();

  XFile? _frontImage;
  XFile? _leftImage;
  XFile? _rightImage;

  bool _isSubmitting = false;
  String? _errorMessage;

  bool get _canSubmit => (_frontImage != null && _leftImage != null && _rightImage != null);

  Future<void> _captureAngle(String angle, ImageSource source) async {
    try {
      final picked = await _picker.pickImage(
        source: source,
        preferredCameraDevice: CameraDevice.front,
        maxWidth: 1024,
        maxHeight: 1024,
        imageQuality: 88,
      );

      if (picked != null) {
        setState(() {
          _errorMessage = null;
          if (angle == 'front') _frontImage = picked;
          if (angle == 'left') _leftImage = picked;
          if (angle == 'right') _rightImage = picked;
        });
      }
    } catch (e) {
      setState(() {
        _errorMessage = 'Không thể mở máy ảnh hoặc chọn ảnh: $e';
      });
    }
  }

  void _showSourceChoice(String angle, String title) {
    showModalBottomSheet(
      context: context,
      backgroundColor: Colors.white,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
      ),
      builder: (ctx) => SafeArea(
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: 16),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                'Chụp ảnh $title',
                style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: AppColors.textMain),
              ),
              const SizedBox(height: 12),
              ListTile(
                leading: const CircleAvatar(
                  backgroundColor: AppColors.accentTint,
                  child: Icon(Icons.camera_alt, color: AppColors.accent),
                ),
                title: const Text('Mở camera trước chụp trực tiếp', style: TextStyle(fontWeight: FontWeight.w600)),
                subtitle: const Text('Khuyến nghị để AI đo đúng góc quay', style: TextStyle(fontSize: 12)),
                onTap: () {
                  Navigator.pop(ctx);
                  _captureAngle(angle, ImageSource.camera);
                },
              ),
              ListTile(
                leading: const CircleAvatar(
                  backgroundColor: AppColors.subtle,
                  child: Icon(Icons.photo_library, color: AppColors.textMain),
                ),
                title: const Text('Chọn từ thư viện ảnh', style: TextStyle(fontWeight: FontWeight.w600)),
                subtitle: const Text('Tải ảnh chân dung có sẵn trên máy', style: TextStyle(fontSize: 12)),
                onTap: () {
                  Navigator.pop(ctx);
                  _captureAngle(angle, ImageSource.gallery);
                },
              ),
            ],
          ),
        ),
      ),
    );
  }

  Future<void> _submit() async {
    if (!_canSubmit || _isSubmitting) return;

    setState(() {
      _isSubmitting = true;
      _errorMessage = null;
    });

    final res = await widget.viewModel.enrollFace(
      frontPath: _frontImage?.path,
      leftPath: _leftImage?.path,
      rightPath: _rightImage?.path,
    );

    if (!mounted) return;

    if (res['ok'] == true) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(res['message'] ?? 'Đã gửi Face ID để duyệt.'),
          backgroundColor: AppColors.accent,
          behavior: SnackBarBehavior.floating,
        ),
      );
      Navigator.of(context).pop(true);
    } else {
      setState(() {
        _isSubmitting = false;
        _errorMessage = res['error'] ?? 'Không thể đăng ký nhận diện khuôn mặt.';
      });
    }
  }

  Widget _buildAngleSlot({
    required String angle,
    required String title,
    required String instruction,
    required XFile? image,
    required IconData icon,
  }) {
    final hasImage = image != null;

    return Container(
      margin: const EdgeInsets.only(bottom: 12),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: hasImage ? AppColors.accentTint.withValues(alpha: 0.25) : AppColors.subtle,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(
          color: hasImage ? AppColors.accent : AppColors.border,
          width: hasImage ? 1.5 : 1,
        ),
      ),
      child: Row(
        children: [
          // Thumbnail / Icon
          GestureDetector(
            onTap: () => _showSourceChoice(angle, title),
            child: ClipRRect(
              borderRadius: BorderRadius.circular(10),
              child: Container(
                width: 64,
                height: 64,
                color: Colors.white,
                child: hasImage
                    ? Stack(
                        fit: StackFit.expand,
                        children: [
                          Image.file(File(image.path), fit: BoxFit.cover),
                          Positioned(
                            right: 4,
                            bottom: 4,
                            child: Container(
                              padding: const EdgeInsets.all(2),
                              decoration: const BoxDecoration(
                                color: AppColors.accent,
                                shape: BoxShape.circle,
                              ),
                              child: const Icon(Icons.check, size: 12, color: Colors.white),
                            ),
                          ),
                        ],
                      )
                    : Icon(icon, size: 28, color: AppColors.textMuted),
              ),
            ),
          ),
          const SizedBox(width: 12),

          // Title & instruction
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Text(
                      title,
                      style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: AppColors.textMain),
                    ),
                    const SizedBox(width: 6),
                    if (hasImage)
                      const Text(
                        'Đã chụp',
                        style: TextStyle(fontSize: 11, fontWeight: FontWeight.w600, color: AppColors.accent),
                      ),
                  ],
                ),
                const SizedBox(height: 2),
                Text(
                  instruction,
                  style: const TextStyle(fontSize: 11, color: AppColors.textMuted, height: 1.3),
                ),
              ],
            ),
          ),

          // Action Button
          OutlinedButton(
            onPressed: () => _showSourceChoice(angle, title),
            style: OutlinedButton.styleFrom(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
              minimumSize: Size.zero,
              side: BorderSide(color: hasImage ? AppColors.accent : AppColors.border),
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8)),
            ),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Icon(
                  hasImage ? Icons.refresh : Icons.camera_alt,
                  size: 14,
                  color: hasImage ? AppColors.accent : AppColors.textMain,
                ),
                const SizedBox(width: 4),
                Text(
                  hasImage ? 'Đổi' : 'Chụp',
                  style: TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w600,
                    color: hasImage ? AppColors.accent : AppColors.textMain,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Container(
      decoration: const BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
      ),
      padding: EdgeInsets.fromLTRB(20, 16, 20, MediaQuery.of(context).viewInsets.bottom + 24),
      constraints: BoxConstraints(
        maxHeight: MediaQuery.of(context).size.height * 0.9,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          // Drag handle
          Center(
            child: Container(
              width: 36,
              height: 4,
              decoration: BoxDecoration(
                color: AppColors.border,
                borderRadius: BorderRadius.circular(2),
              ),
            ),
          ),
          const SizedBox(height: 14),

          // Header
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              const Text(
                'Nạp ảnh Face ID',
                style: TextStyle(
                  fontSize: 18,
                  fontWeight: FontWeight.w700,
                  color: AppColors.textMain,
                  letterSpacing: -0.02,
                ),
              ),
              IconButton(
                onPressed: () => Navigator.pop(context),
                icon: const Icon(Icons.close, size: 20),
                color: AppColors.textMuted,
                padding: EdgeInsets.zero,
                constraints: const BoxConstraints(),
              ),
            ],
          ),
          const SizedBox(height: 12),

          // Scrollable content
          Flexible(
            child: ListView(
              shrinkWrap: true,
              children: [
                // Error message banner
                if (_errorMessage != null)
                  Container(
                    margin: const EdgeInsets.only(bottom: 14),
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(
                      color: AppColors.dangerBg,
                      borderRadius: BorderRadius.circular(10),
                      border: Border.all(color: const Color(0xFFFECDD3)),
                    ),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const Icon(Icons.error_outline, size: 18, color: AppColors.danger),
                        const SizedBox(width: 8),
                        Expanded(
                          child: Text(
                            _errorMessage!,
                            style: const TextStyle(fontSize: 12, color: AppColors.danger, height: 1.4),
                          ),
                        ),
                      ],
                    ),
                  ),

                ...[
                  _buildAngleSlot(
                    angle: 'front',
                    title: '1. Nhìn chính diện',
                    instruction: 'Mặt hướng thẳng vào camera, đủ sáng, không đeo khẩu trang.',
                    image: _frontImage,
                    icon: Icons.face,
                  ),
                  _buildAngleSlot(
                    angle: 'left',
                    title: '2. Nghiêng sang trái',
                    instruction: 'Quay mặt nhẹ sang bên trái khoảng 20° – 30°.',
                    image: _leftImage,
                    icon: Icons.turn_left,
                  ),
                  _buildAngleSlot(
                    angle: 'right',
                    title: '3. Nghiêng sang phải',
                    instruction: 'Quay mặt nhẹ sang bên phải khoảng 20° – 30°.',
                    image: _rightImage,
                    icon: Icons.turn_right,
                  ),
                ],

                const SizedBox(height: 12),

                // Submit Button
                SizedBox(
                  width: double.infinity,
                  height: 48,
                  child: ElevatedButton(
                    onPressed: _canSubmit && !_isSubmitting ? _submit : null,
                    style: ElevatedButton.styleFrom(
                      backgroundColor: AppColors.accent,
                      foregroundColor: Colors.white,
                      disabledBackgroundColor: AppColors.border,
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                      elevation: 0,
                    ),
                    child: _isSubmitting
                        ? const SizedBox(
                            width: 20,
                            height: 20,
                            child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                          )
                        : Text(
                            _canSubmit
                                    ? 'Gửi Face ID để duyệt'
                                    : 'Vui lòng chụp đủ 3 góc ảnh',
                            style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w600),
                          ),
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
