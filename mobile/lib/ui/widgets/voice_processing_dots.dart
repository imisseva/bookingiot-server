import 'package:flutter/material.dart';

/// Animated three-dot indicator shown inside the circular mic button while AI processes.
class VoiceProcessingDots extends StatefulWidget {
  final double dotSize;
  final Color color;

  const VoiceProcessingDots({
    super.key,
    this.dotSize = 7.0,
    this.color = Colors.white,
  });

  @override
  State<VoiceProcessingDots> createState() => _VoiceProcessingDotsState();
}

class _VoiceProcessingDotsState extends State<VoiceProcessingDots>
    with SingleTickerProviderStateMixin {
  late final AnimationController _controller;

  @override
  void initState() {
    super.initState();
    _controller = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 900),
    )..repeat();
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: _controller,
      builder: (context, _) {
        return Row(
          mainAxisSize: MainAxisSize.min,
          mainAxisAlignment: MainAxisAlignment.center,
          children: List.generate(3, (index) {
            final phase = (_controller.value - index * 0.22) % 1.0;
            final active = phase < 0.45;
            final opacity = active ? 1.0 : 0.38;
            final scale = active ? 1.2 : 0.85;
            return Padding(
              padding: EdgeInsets.symmetric(horizontal: widget.dotSize * 0.28),
              child: Transform.scale(
                scale: scale,
                child: Opacity(
                  opacity: opacity,
                  child: Container(
                    width: widget.dotSize,
                    height: widget.dotSize,
                    decoration: BoxDecoration(
                      color: widget.color,
                      shape: BoxShape.circle,
                    ),
                  ),
                ),
              ),
            );
          }),
        );
      },
    );
  }
}
