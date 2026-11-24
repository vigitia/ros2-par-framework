// Written by Claude Code
//
// The setup wizard's own colours, so they are changed in one place. Most colours come from the theme's colour scheme
// (Theme.of(context).colorScheme), which is derived from themeSeedColor; only colours the scheme has no role for are
// listed here.

import 'package:flutter/material.dart';

class WizardColors {
  /// The colour the dark theme's whole colour scheme is derived from (ColorScheme.fromSeed).
  static const Color themeSeedColor = Colors.green;

  /// Something done or running: a stored calibration, a covered image region, a running sensor node (Material green
  /// 400, readable on the dark theme's surfaces).
  static const Color doneColor = Color(0xFF66BB6A);

  /// The drawn projector's light and lens glass: a pale, only slightly warm white, so the cone reads as a lamp's light
  /// rather than as a yellow shape. Colder still: e.g. 0xFFF2F6FF, a white with a hint of blue.
  static const Color projectorLightColor = Color(0xFFFFF5D1);

  /// The drawn projector's body (Material grey 600).
  static const Color projectorBodyColor = Color(0xFF757575);

  /// The drawn projector's lens barrel and air vents, darker than its body (Material grey 800).
  static const Color projectorLensAndVentsColor = Color(0xFF424242);

  /// The drawn cameras, one colour per camera type (Material 300 shades, readable on the dark theme's surfaces).
  /// Neither yellow nor green, so they stay apart from the projector's light and from doneColor.
  static const List<Color> cameraTypeColors = [
    Color(0xFF4FC3F7), // light blue
    Color(0xFFFFB74D), // orange
    Color(0xFFF06292), // pink
    Color(0xFFBA68C8), // purple
    Color(0xFF4DB6AC), // teal
    Color(0xFFE57373), // red
  ];
}
