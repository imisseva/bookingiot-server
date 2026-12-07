import 'package:flutter/material.dart';

class AppColors {
  // Nordic Minimal Sage Palette (Phương án 2 Đã Chọn)
  static const Color canvas = Color(0xFFFAFAF9);       // Warm Stone-50
  static const Color card = Color(0xFFFFFFFF);         // Pure Warm White
  static const Color subtle = Color(0xFFF5F5F4);       // Stone-100
  static const Color border = Color(0xFFE7E5E4);       // Stone-200 Hairline
  static const Color borderSubtle = Color(0xFFF0EEEC); // Stone-100 Hairline

  // Typography
  static const Color textMain = Color(0xFF1C1917);     // Deep Stone Charcoal
  static const Color textMuted = Color(0xFF57534E);    // Stone-600
  static const Color textSubtle = Color(0xFFA8A29E);   // Stone-400

  // Actions & Brand Accent
  static const Color primary = Color(0xFF1C1917);      // Deep Stone Dark CTA
  static const Color primaryText = Color(0xFFFAFAF9);
  static const Color accent = Color(0xFF0F766E);       // Deep Nordic Sage (Xanh Rêu Đá Bắc Âu)
  static const Color accentTint = Color(0xFFF0FDFA);   // Soft Sage Tint
  static const Color accentBorder = Color(0xFFCCFBF1); // Sage Border 200

  // Status Colors
  static const Color success = Color(0xFF0F766E);      // Deep Nordic Sage
  static const Color successBg = Color(0xFFF0FDFA);
  static const Color warning = Color(0xFFB45309);      // Warm Amber 700
  static const Color warningBg = Color(0xFFFEFCE8);
  static const Color danger = Color(0xFFBE123C);       // Rose 700
  static const Color dangerBg = Color(0xFFFFF1F2);
}

class AppTheme {
  static ThemeData get lightTheme {
    return ThemeData(
      useMaterial3: true,
      scaffoldBackgroundColor: AppColors.canvas,
      colorScheme: ColorScheme.light(
        surface: AppColors.card,
        primary: AppColors.primary,
        secondary: AppColors.accent,
        outline: AppColors.border,
      ),
      appBarTheme: const AppBarTheme(
        backgroundColor: AppColors.canvas,
        foregroundColor: AppColors.textMain,
        elevation: 0,
        scrolledUnderElevation: 0,
        centerTitle: false,
        titleTextStyle: TextStyle(
          color: AppColors.textMain,
          fontSize: 18,
          fontWeight: FontWeight.w700,
          letterSpacing: -0.02,
        ),
      ),
      cardTheme: CardThemeData(
        color: AppColors.card,
        elevation: 0,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(20),
          side: const BorderSide(color: AppColors.border, width: 1),
        ),
        margin: EdgeInsets.zero,
      ),
      elevatedButtonTheme: ElevatedButtonThemeData(
        style: ElevatedButton.styleFrom(
          backgroundColor: AppColors.primary,
          foregroundColor: AppColors.primaryText,
          elevation: 0,
          minimumSize: const Size.fromHeight(46),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(14),
          ),
          textStyle: const TextStyle(
            fontSize: 13,
            fontWeight: FontWeight.w600,
          ),
        ),
      ),
      outlinedButtonTheme: OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(
          foregroundColor: AppColors.textMain,
          backgroundColor: AppColors.card,
          side: const BorderSide(color: AppColors.border),
          minimumSize: const Size.fromHeight(46),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(14),
          ),
          textStyle: const TextStyle(
            fontSize: 13,
            fontWeight: FontWeight.w600,
          ),
        ),
      ),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: AppColors.card,
        contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(12),
          borderSide: const BorderSide(color: AppColors.border),
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(12),
          borderSide: const BorderSide(color: AppColors.border),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(12),
          borderSide: const BorderSide(color: AppColors.accent, width: 1.5),
        ),
        hintStyle: const TextStyle(color: AppColors.textSubtle, fontSize: 13),
        labelStyle: const TextStyle(
          color: AppColors.textMuted,
          fontSize: 13,
          fontWeight: FontWeight.w500,
        ),
      ),
    );
  }
}
